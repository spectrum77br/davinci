"""anuncio_lookup — buscar UM anúncio pelo ID e vincular só as variações dele.

Cenário real: anúncio novo na Shopee com dezenas de variações. Antes era
preciso rodar "Vincular Automático"/"Sincronizar Todos" da conta inteira; aqui
a busca é por ID (1-2 chamadas) e o vínculo sai só pro que casou por SKU.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Company,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Marketplace,
    Product,
    ProductLink,
    Store,
    StoreStatus,
    User,
    UserRole,
    UserStatus,
)
from app.schemas.sync import AnuncioLookupOut
from app.security.cipher import encrypt_json
from app.services import anuncio_lookup as anuncio_lookup_mod
from app.services.anuncio_lookup import (
    _grava_marca_catalogo,
    _status_como_varredura,
    lookup_anuncio,
    parece_id_anuncio,
    plataforma_do_id,
    vincular_anuncio,
)
from app.services.auto_link import _marca_catalogo_ml
from app.services.marketplaces.ml import _iter_ml_variants
from app.services.pricing.anuncios import info_celula_catalogo, resolver_anuncios


@pytest_asyncio.fixture
async def user(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:an-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"an-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _make_integration(
    db: AsyncSession, user: User, platform: IntegrationPlatform, marketplace: Marketplace
) -> Integration:
    company = Company(razao_social="ACME", apelido=f"acme-{uuid.uuid4().hex[:6]}")
    db.add(company)
    await db.flush()
    store = Store(company_id=company.id, marketplace=marketplace, status=StoreStatus.ACTIVE)
    db.add(store)
    await db.flush()
    creds = (
        {"access_token": "x", "shop_id": 1, "expires_at": 9999999999}
        if platform == IntegrationPlatform.SHOPEE
        else {"access_token": "x", "user_id": 7, "expires_at": 9999999999}
    )
    integ = Integration(
        user_id=user.id,
        store_id=store.id,
        platform=platform,
        name="conta-teste",
        credentials=encrypt_json(creds),
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


def _fake_base_info(linhas: list[dict]):
    async def _fake(self, item_ids, status_filter):  # noqa: ANN001
        for it in linhas:
            yield it

    return _fake


# ---------------------------------------------------------------- unidade


def test_parece_id_e_plataforma():
    assert parece_id_anuncio("MLB1234567") is True
    assert parece_id_anuncio(" mlb1234567 ") is True
    assert parece_id_anuncio("123456789") is True
    assert parece_id_anuncio("camiseta preta") is False
    assert parece_id_anuncio("1234") is False  # curto demais: é SKU/nome
    assert parece_id_anuncio(None) is False

    assert plataforma_do_id("MLB999999") == IntegrationPlatform.ML
    assert plataforma_do_id("223344556") == IntegrationPlatform.SHOPEE
    # Numérico longo é TikTok (Shopee usa 11 dígitos; TikTok, 19 — medido em
    # prod 2026-08-24). O corte está em 15.
    assert plataforma_do_id("55500112233") == IntegrationPlatform.SHOPEE
    assert plataforma_do_id("1735492803373729494") == IntegrationPlatform.TIKTOK
    assert parece_id_anuncio("1735492803373729494") is True
    assert plataforma_do_id("abc") is None


# ---------------------------------------------------------------- shopee


@pytest.mark.asyncio
async def test_lookup_shopee_agrupa_variacoes_e_classifica(
    db: AsyncSession, user: User, monkeypatch
):
    integ = await _make_integration(
        db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE
    )
    ok = Product(user_id=user.id, sku="sku-ok", name="Camiseta P", stock=12, min_stock=0)
    dup_a = Product(user_id=user.id, sku="sku-dup", name="a", stock=1, min_stock=0)
    dup_b = Product(user_id=user.id, sku="SKU-DUP", name="b", stock=2, min_stock=0)
    db.add_all([ok, dup_a, dup_b])
    await db.commit()

    from app.services.marketplaces import shopee as shopee_mod

    monkeypatch.setattr(
        shopee_mod.ShopeeClient,
        "_fetch_base_info",
        _fake_base_info([
            {"external_id": "555001", "variation_id": "1", "sku": " SKU-OK ",
             "title": "Camiseta - P", "stock": 3},
            {"external_id": "555001", "variation_id": "2", "sku": "sku-dup",
             "title": "Camiseta - M", "stock": 1},
            {"external_id": "555001", "variation_id": "3", "sku": "",
             "title": "Camiseta - G", "stock": 0},
            {"external_id": "555001", "variation_id": "4", "sku": "fantasma",
             "title": "Camiseta - GG", "stock": 5},
        ]),
    )

    dados = await lookup_anuncio(db, user, external_id="555001")

    assert dados["encontrado"] is True
    assert dados["origem"] == "marketplace"
    assert dados["plataforma"] == "shopee"
    assert dados["integration_id"] == str(integ.id)
    assert dados["titulo"] == "Camiseta"  # o " - Variação" some do título do anúncio
    assert dados["resumo"] == {
        "total": 4,
        "prontos": 1,
        "ja_vinculados": 0,
        "sem_sku": 1,
        "sku_ambiguo": 1,
        "sem_produto": 1,
        "trocados": 0,
    }
    por_var = {v["variation_id"]: v for v in dados["variacoes"]}
    assert por_var["1"]["estado"] == "pronto"
    assert por_var["1"]["variacao"] == "P"
    assert por_var["1"]["produto_nome"] == "Camiseta P"
    assert por_var["1"]["estoque_bling"] == 12
    assert por_var["1"]["estoque_anuncio"] == 3
    assert por_var["2"]["estado"] == "sku_ambiguo"
    assert por_var["3"]["estado"] == "sem_sku"
    assert por_var["4"]["estado"] == "sem_produto"


@pytest.mark.asyncio
async def test_vincular_anuncio_cria_so_o_que_casou(
    db: AsyncSession, user: User, monkeypatch
):
    integ = await _make_integration(
        db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE
    )
    ok = Product(user_id=user.id, sku="sku-ok", name="ok", stock=9, min_stock=0)
    db.add(ok)
    await db.commit()

    from app.services.marketplaces import shopee as shopee_mod

    monkeypatch.setattr(
        shopee_mod.ShopeeClient,
        "_fetch_base_info",
        _fake_base_info([
            {"external_id": "555002", "variation_id": "1", "sku": "sku-ok",
             "title": "Bermuda - P", "stock": 3},
            {"external_id": "555002", "variation_id": "2", "sku": "fantasma",
             "title": "Bermuda - M", "stock": 1},
        ]),
    )

    out = await vincular_anuncio(
        db, user, external_id="555002", integration_id=integ.id
    )
    assert out["criados"] == 1
    assert len(out["link_ids"]) == 1

    links = (
        await db.execute(
            select(ProductLink).where(ProductLink.external_id == "555002")
        )
    ).scalars().all()
    assert len(links) == 1
    assert links[0].product_id == ok.id
    assert links[0].variation_id == "1"
    assert links[0].external_sku == "sku-ok"
    assert links[0].store_id == integ.store_id
    assert links[0].last_sync_status == LinkSyncStatus.OK

    # Rodar de novo não duplica: a variação já vinculada vira estado "vinculado".
    de_novo = await vincular_anuncio(
        db, user, external_id="555002", integration_id=integ.id
    )
    assert de_novo["criados"] == 0
    assert de_novo["resumo"]["ja_vinculados"] == 1
    assert len(de_novo["link_ids"]) == 1


@pytest.mark.asyncio
async def test_vincular_anuncio_apaga_vinculo_de_variacao_extinta(
    db: AsyncSession, user: User, monkeypatch
):
    """Caso real (23994153133, 2026-09-02): variações apagadas do anúncio na
    Shopee deixavam o vínculo pra trás — todo sync empurrava estoque pro model
    extinto e levava "model ID not exist in sku". Com a lista fresca do canal,
    o vincular apaga o vínculo morto e o tira do escopo do sync."""
    integ = await _make_integration(
        db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE
    )
    vivo = Product(user_id=user.id, sku="sku-vivo", name="vivo", stock=5, min_stock=0)
    morto = Product(user_id=user.id, sku="sku-morto", name="morto", stock=3, min_stock=0)
    db.add_all([vivo, morto])
    await db.flush()
    link_vivo = ProductLink(
        user_id=user.id, product_id=vivo.id, integration_id=integ.id,
        store_id=integ.store_id, platform=IntegrationPlatform.SHOPEE,
        external_id="555003", variation_id="1", external_sku="sku-vivo",
        last_sync_status=LinkSyncStatus.OK,
    )
    zumbi = ProductLink(
        user_id=user.id, product_id=morto.id, integration_id=integ.id,
        store_id=integ.store_id, platform=IntegrationPlatform.SHOPEE,
        external_id="555003", variation_id="99", external_sku="sku-morto",
        last_sync_status=LinkSyncStatus.REQUIRES_REVIEW,
    )
    db.add_all([link_vivo, zumbi])
    await db.commit()
    zumbi_id, vivo_id = zumbi.id, link_vivo.id

    from app.services.marketplaces import shopee as shopee_mod

    # O anúncio hoje só tem a variação "1" — a "99" foi apagada na Shopee.
    monkeypatch.setattr(
        shopee_mod.ShopeeClient,
        "_fetch_base_info",
        _fake_base_info([
            {"external_id": "555003", "variation_id": "1", "sku": "sku-vivo",
             "title": "Caneca - P", "stock": 2},
        ]),
    )

    out = await vincular_anuncio(
        db, user, external_id="555003", integration_id=integ.id
    )
    assert out["removidos"] == 1
    assert out["remocoes"] == [{"variation_id": "99", "sku": "sku-morto"}]
    # O zumbi saiu do banco e do escopo do sync; o vivo ficou intacto.
    assert out["link_ids"] == [str(vivo_id)]
    restam = (
        await db.execute(select(ProductLink).where(ProductLink.external_id == "555003"))
    ).scalars().all()
    assert [lk.id for lk in restam] == [vivo_id]
    assert zumbi_id not in {lk.id for lk in restam}


@pytest.mark.asyncio
async def test_vincular_anuncio_nao_apaga_no_fallback_local(
    db: AsyncSession, user: User, monkeypatch
):
    """Canal fora do ar → origem "local": a lista de variações sai dos próprios
    vínculos, então NÃO dá pra saber o que morreu — nada de apagar."""
    integ = await _make_integration(
        db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE
    )
    p = Product(user_id=user.id, sku="p-x", name="px", stock=1, min_stock=0)
    db.add(p)
    await db.flush()
    db.add(ProductLink(
        user_id=user.id, product_id=p.id, integration_id=integ.id,
        store_id=integ.store_id, platform=IntegrationPlatform.SHOPEE,
        external_id="555004", variation_id="7", external_sku="p-x",
        last_sync_status=LinkSyncStatus.OK,
    ))
    await db.commit()

    from app.services.marketplaces import shopee as shopee_mod

    def _explode(self, item_ids, status_filter):  # noqa: ANN001
        raise RuntimeError("shopee fora do ar")

    monkeypatch.setattr(shopee_mod.ShopeeClient, "_fetch_base_info", _explode)

    out = await vincular_anuncio(
        db, user, external_id="555004", integration_id=integ.id
    )
    assert out["origem"] == "local"
    assert out["removidos"] == 0
    restam = (
        await db.execute(select(ProductLink).where(ProductLink.external_id == "555004"))
    ).scalars().all()
    assert len(restam) == 1


@pytest.mark.asyncio
async def test_vincular_anuncio_move_link_quando_sku_trocou_no_anuncio(
    db: AsyncSession, user: User, monkeypatch
):
    """Caso real (Eduardo, 2026-08-21): o .sa ficou sem estoque, então ele
    trocou o seller_sku DENTRO do anúncio Shopee pra .sp. O vínculo antigo
    (→ produto .sa) tem que SEGUIR o SKU atual: o lookup marca "trocado" e o
    vincular MOVE o mesmo link pro produto novo. SKU novo que não existe no
    DaVinci NÃO move (fica "vinculado" como está, sem quebrar o sync)."""
    integ = await _make_integration(
        db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE
    )
    sa = Product(user_id=user.id, sku="i222.sa", name="Macbook SA", stock=40, min_stock=0)
    sp = Product(user_id=user.id, sku="i222.sp", name="Macbook SP", stock=19, min_stock=0)
    db.add_all([sa, sp])
    await db.flush()

    link_velho = ProductLink(
        user_id=user.id,
        product_id=sa.id,
        integration_id=integ.id,
        store_id=integ.store_id,
        platform=IntegrationPlatform.SHOPEE,
        external_id="58207423113",
        variation_id="m1",
        external_sku="i222.sa",
        last_sync_status=LinkSyncStatus.OK,
    )
    link_sem_destino = ProductLink(
        user_id=user.id,
        product_id=sa.id,
        integration_id=integ.id,
        store_id=integ.store_id,
        platform=IntegrationPlatform.SHOPEE,
        external_id="58207423113",
        variation_id="m2",
        external_sku="i225.sa",
        last_sync_status=LinkSyncStatus.OK,
    )
    db.add_all([link_velho, link_sem_destino])
    await db.commit()

    from app.services.marketplaces import shopee as shopee_mod

    monkeypatch.setattr(
        shopee_mod.ShopeeClient,
        "_fetch_base_info",
        _fake_base_info([
            {"external_id": "58207423113", "variation_id": "m1", "sku": "i222.sp",
             "title": "Macbook - Amarelo", "stock": 40},
            {"external_id": "58207423113", "variation_id": "m2", "sku": "i225.xx",
             "title": "Macbook - Azul", "stock": 37},
        ]),
    )

    dados = await lookup_anuncio(
        db, user, external_id="58207423113", integration_id=integ.id
    )
    por_var = {v["variation_id"]: v for v in dados["variacoes"]}
    m1, m2 = por_var["m1"], por_var["m2"]
    assert m1["estado"] == "trocado"
    assert m1["sku_anterior"] == "i222.sa"
    assert m1["product_id"] == str(sp.id)  # a tela já mostra o produto NOVO
    assert m1["estoque_bling"] == 19
    assert m2["estado"] == "vinculado"  # SKU novo sem produto: não há pra onde mover
    assert m2["sku_anterior"] is None
    assert dados["resumo"]["trocados"] == 1
    assert dados["resumo"]["ja_vinculados"] == 1

    out = await vincular_anuncio(
        db, user, external_id="58207423113", integration_id=integ.id
    )
    assert out["criados"] == 0
    assert out["movidos"] == 1
    assert out["movimentos"] == [
        {"variation_id": "m1", "variacao": "Amarelo",
         "de_sku": "i222.sa", "para_sku": "i222.sp"}
    ]
    assert sorted(out["link_ids"]) == sorted(
        [str(link_velho.id), str(link_sem_destino.id)]
    )

    await db.refresh(link_velho)
    assert link_velho.product_id == sp.id  # MOVEU: mesmo registro, produto novo
    assert link_velho.external_sku == "i222.sp"
    await db.refresh(link_sem_destino)
    assert link_sem_destino.product_id == sa.id  # intocado
    assert link_sem_destino.external_sku == "i225.sa"

    # Rodar de novo: nada mais a mover — o link já segue o SKU do anúncio.
    de_novo = await vincular_anuncio(
        db, user, external_id="58207423113", integration_id=integ.id
    )
    assert de_novo["movidos"] == 0
    assert de_novo["resumo"]["trocados"] == 0
    assert de_novo["resumo"]["ja_vinculados"] == 2


# ---------------------------------------------------------------- tiktok


@pytest.mark.asyncio
async def test_lookup_tiktok_busca_ao_vivo_e_detecta_sku_trocado(
    db: AsyncSession, user: User, monkeypatch
):
    """Caso Eduardo 2026-08-24 (anúncio 1735492803373729494, conta Mini): o
    lookup não tinha ramo TikTok — ID de 19 dígitos caía como "Shopee",
    nenhuma conta reconhecia o item e a tela mostrava "o marketplace não
    respondeu" com os vínculos velhos. No fallback local o SKU sai do próprio
    vínculo, então SKU trocado DENTRO do anúncio nunca era detectado e o
    "Vincular e sincronizar" não atualizava nada."""
    integ = await _make_integration(
        db, user, IntegrationPlatform.TIKTOK, Marketplace.TIKTOK
    )
    novo = Product(user_id=user.id, sku="dg054.sp", name="Hotwav Branco", stock=276, min_stock=0)
    velho = Product(user_id=user.id, sku="dg054.ci", name="Hotwav antigo", stock=9, min_stock=0)
    db.add_all([novo, velho])
    await db.flush()
    link = ProductLink(
        user_id=user.id,
        product_id=velho.id,
        integration_id=integ.id,
        store_id=integ.store_id,
        platform=IntegrationPlatform.TIKTOK,
        external_id="1735492803373729494",
        variation_id="111",
        external_sku="dg054.ci",
        last_sync_status=LinkSyncStatus.OK,
    )
    db.add(link)
    await db.commit()

    from app.services.marketplaces import tiktok as tiktok_mod

    async def _fake_get_product(self, product_id):  # noqa: ANN001
        assert product_id == "1735492803373729494"
        return {
            "id": "1735492803373729494",
            "title": "Uranyx Hotwav A17",
            "skus": [
                {
                    "id": "111",
                    "seller_sku": "dg054.sp",
                    "inventory": [{"quantity": 84}],
                    "sales_attributes": [{"value_name": "Branco"}],
                },
                {
                    "id": "222",
                    "seller_sku": "sem-produto",
                    "inventory": [],
                    "sales_attributes": [],
                },
            ],
        }

    monkeypatch.setattr(tiktok_mod.TikTokClient, "get_product", _fake_get_product)

    dados = await lookup_anuncio(db, user, external_id="1735492803373729494")

    assert dados["encontrado"] is True
    assert dados["origem"] == "marketplace"  # veio da API, não do fallback
    assert dados["plataforma"] == "tiktok"
    assert dados["integration_id"] == str(integ.id)
    por_var = {v["variation_id"]: v for v in dados["variacoes"]}
    assert por_var["111"]["estado"] == "trocado"  # SKU editado no anúncio
    assert por_var["111"]["variacao"] == "Branco"
    assert por_var["111"]["sku_anterior"] == "dg054.ci"
    assert por_var["111"]["estoque_anuncio"] == 84
    assert por_var["222"]["estado"] == "sem_produto"

    out = await vincular_anuncio(
        db, user, external_id="1735492803373729494", integration_id=integ.id
    )
    assert out["movidos"] == 1
    await db.refresh(link)
    assert link.product_id == novo.id  # o link seguiu o SKU atual do anúncio
    assert link.external_sku == "dg054.sp"


@pytest.mark.asyncio
async def test_vinculo_fantasma_de_outra_conta_nao_engana_o_lookup(
    db: AsyncSession, user: User, monkeypatch
):
    """Reprodução do 58207423113 (2026-08-21): a mega é dona do anúncio, mas
    existiam vínculos-fantasma do MESMO external_id + MESMOS variation_ids na
    Vortan (lixo antigo). O fantasma desviava a conta, roubava o casamento por
    variação (o "trocado" movia o link errado) e entrava no push de estoque
    com item_not_found. Agora: a conta que RECONHECE o anúncio manda; só os
    vínculos dela casam por variação e entram no sync."""
    mega = await _make_integration(db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE)
    vortan = await _make_integration(db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE)
    vortan.name = "vortan"
    vortan.credentials = encrypt_json(
        {"access_token": "x", "shop_id": 2, "expires_at": 9999999999}
    )
    sa = Product(user_id=user.id, sku="i222.sa", name="Macbook SA", stock=40, min_stock=0)
    sp = Product(user_id=user.id, sku="i222.sp", name="Macbook SP", stock=19, min_stock=0)
    db.add_all([sa, sp])
    await db.flush()

    link_mega = ProductLink(
        user_id=user.id,
        product_id=sa.id,
        integration_id=mega.id,
        store_id=mega.store_id,
        platform=IntegrationPlatform.SHOPEE,
        external_id="58207423113",
        variation_id="m1",
        external_sku="i222.sa",
        last_sync_status=LinkSyncStatus.OK,
    )
    fantasma = ProductLink(  # mesmo anúncio/variação, conta errada (lixo antigo)
        user_id=user.id,
        product_id=sp.id,
        integration_id=vortan.id,
        store_id=vortan.store_id,
        platform=IntegrationPlatform.SHOPEE,
        external_id="58207423113",
        variation_id="m1",
        external_sku="i222.sp",
        last_sync_status=LinkSyncStatus.OK,
    )
    db.add_all([link_mega, fantasma])
    await db.commit()

    from app.services.marketplaces import shopee as shopee_mod

    async def _fake_por_loja(self, item_ids, status_filter):  # noqa: ANN001
        # Como na Shopee real: só a loja DONA (shop_id=1, mega) devolve o item.
        if int(self.creds.get("shop_id") or 0) == 1:
            yield {"external_id": "58207423113", "variation_id": "m1",
                   "sku": "i222.sp", "title": "Macbook - Amarelo", "stock": 40}

    monkeypatch.setattr(shopee_mod.ShopeeClient, "_fetch_base_info", _fake_por_loja)

    # Busca sem escolher conta: tem que achar a mega (dona), não a Vortan.
    dados = await lookup_anuncio(db, user, external_id="58207423113")
    assert dados["origem"] == "marketplace"
    assert dados["integration_id"] == str(mega.id)
    assert dados["resumo"]["total"] == 1
    m1 = dados["variacoes"][0]
    assert m1["estado"] == "trocado"  # casou com o link da MEGA, não o fantasma
    assert m1["sku_anterior"] == "i222.sa"
    assert m1["link_id"] == str(link_mega.id)

    # Vincular pedindo a conta ERRADA (como a tela desviada fazia): a conta
    # que reconheceu o anúncio manda mesmo assim.
    out = await vincular_anuncio(
        db, user, external_id="58207423113", integration_id=vortan.id
    )
    assert out["movidos"] == 1
    assert out["link_ids"] == [str(link_mega.id)]  # fantasma FORA do sync

    await db.refresh(link_mega)
    assert link_mega.product_id == sp.id  # o link CERTO moveu
    assert link_mega.external_sku == "i222.sp"
    await db.refresh(fantasma)
    assert fantasma.integration_id == vortan.id  # fantasma intocado


@pytest.mark.asyncio
async def test_fallback_local_usa_so_a_conta_com_mais_vinculos(
    db: AsyncSession, user: User, monkeypatch
):
    """Canal fora do ar + vínculos em 2 contas: o painel não pode misturar
    contas (mostrava 8 linhas "conta Vortan" pro anúncio da mega). Local
    escolhe UMA conta — a com mais vínculos deste anúncio."""
    mega = await _make_integration(db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE)
    vortan = await _make_integration(db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE)
    p1 = Product(user_id=user.id, sku="p-1", name="p1", stock=1, min_stock=0)
    p2 = Product(user_id=user.id, sku="p-2", name="p2", stock=2, min_stock=0)
    db.add_all([p1, p2])
    await db.flush()
    db.add_all([
        ProductLink(
            user_id=user.id, product_id=p1.id, integration_id=mega.id,
            store_id=mega.store_id, platform=IntegrationPlatform.SHOPEE,
            external_id="660001112", variation_id="a", external_sku="p-1",
            last_sync_status=LinkSyncStatus.OK,
        ),
        ProductLink(
            user_id=user.id, product_id=p2.id, integration_id=mega.id,
            store_id=mega.store_id, platform=IntegrationPlatform.SHOPEE,
            external_id="660001112", variation_id="b", external_sku="p-2",
            last_sync_status=LinkSyncStatus.OK,
        ),
        ProductLink(  # fantasma solitário na outra conta
            user_id=user.id, product_id=p1.id, integration_id=vortan.id,
            store_id=vortan.store_id, platform=IntegrationPlatform.SHOPEE,
            external_id="660001112", variation_id="a", external_sku="p-1",
            last_sync_status=LinkSyncStatus.OK,
        ),
    ])
    await db.commit()

    from app.services.marketplaces import shopee as shopee_mod

    def _explode(self, item_ids, status_filter):  # noqa: ANN001
        raise RuntimeError("shopee fora do ar")

    monkeypatch.setattr(shopee_mod.ShopeeClient, "_fetch_base_info", _explode)

    dados = await lookup_anuncio(db, user, external_id="660001112")
    assert dados["encontrado"] is True
    assert dados["origem"] == "local"
    assert dados["integration_id"] == str(mega.id)  # a conta com MAIS vínculos
    assert dados["resumo"]["total"] == 2  # sem misturar o fantasma da outra
    assert dados["resumo"]["ja_vinculados"] == 2


# -------------------------------------------------------------------- ml


@pytest.mark.asyncio
async def test_lookup_ml_ignora_anuncio_de_outro_vendedor(
    db: AsyncSession, user: User, monkeypatch
):
    await _make_integration(db, user, IntegrationPlatform.ML, Marketplace.ML)

    from app.services.marketplaces import ml as ml_mod

    async def _fake_get_item(self, item_id):  # noqa: ANN001
        # `/items/{id}` é público — sem a conferência de seller_id o anúncio de
        # um concorrente apareceria como se fosse da conta.
        return {
            "id": item_id,
            "seller_id": 999,
            "title": "Anúncio do vizinho",
            "available_quantity": 4,
            "attributes": [{"id": "SELLER_SKU", "value_name": "sku-ok"}],
        }

    monkeypatch.setattr(ml_mod.MercadoLivreClient, "get_item", _fake_get_item)

    dados = await lookup_anuncio(db, user, external_id="MLB123456")
    assert dados["encontrado"] is False
    assert dados["motivo"] == "nao_encontrado"


@pytest.mark.asyncio
async def test_lookup_ml_traz_variacoes_do_dono(db: AsyncSession, user: User, monkeypatch):
    integ = await _make_integration(db, user, IntegrationPlatform.ML, Marketplace.ML)
    p = Product(user_id=user.id, sku="ml-1", name="Caneca", stock=7, min_stock=0)
    db.add(p)
    await db.commit()

    from app.services.marketplaces import ml as ml_mod

    async def _fake_get_item(self, item_id):  # noqa: ANN001
        return {
            "id": item_id,
            "seller_id": 7,  # bate com creds["user_id"]
            "title": "Caneca Térmica",
            "listing_type_id": "gold_special",
            "available_quantity": 5,
            "price": 10.0,
            "status": "active",
            "attributes": [{"id": "SELLER_SKU", "value_name": "ml-1"}],
        }

    monkeypatch.setattr(ml_mod.MercadoLivreClient, "get_item", _fake_get_item)

    dados = await lookup_anuncio(db, user, external_id="mlb987654")
    assert dados["encontrado"] is True
    assert dados["external_id"] == "MLB987654"  # normalizado pra maiúsculo
    assert dados["integration_id"] == str(integ.id)
    assert dados["resumo"]["prontos"] == 1
    assert dados["variacoes"][0]["listing_type"] == "gold_special"


# ------------------------------------------------------------- fallback


@pytest.mark.asyncio
async def test_lookup_cai_no_local_quando_o_canal_nao_responde(
    db: AsyncSession, user: User, monkeypatch
):
    integ = await _make_integration(
        db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE
    )
    p = Product(user_id=user.id, sku="sku-ok", name="ok", stock=4, min_stock=0)
    db.add(p)
    await db.flush()
    db.add(
        ProductLink(
            user_id=user.id,
            product_id=p.id,
            integration_id=integ.id,
            store_id=integ.store_id,
            platform=IntegrationPlatform.SHOPEE,
            external_id="555003",
            variation_id="1",
            external_sku="sku-ok",
            listing_title="Boné",
            stock=2,
        )
    )
    await db.commit()

    from app.services.marketplaces import shopee as shopee_mod

    def _explode(self, item_ids, status_filter):  # noqa: ANN001
        raise RuntimeError("shopee fora do ar")

    monkeypatch.setattr(shopee_mod.ShopeeClient, "_fetch_base_info", _explode)

    dados = await lookup_anuncio(db, user, external_id="555003")
    assert dados["encontrado"] is True
    assert dados["origem"] == "local"  # montado dos vínculos gravados
    assert dados["resumo"]["ja_vinculados"] == 1
    assert dados["variacoes"][0]["estado"] == "vinculado"


@pytest.mark.asyncio
async def test_endpoint_lookup_e_sync_sem_vinculo(
    client, make_user, auth_as, db: AsyncSession, monkeypatch
):
    """A rota devolve o anúncio agrupado; sem SKU casado, o sync recusa em vez
    de rodar um push vazio."""
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    integ = await _make_integration(db, u, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE)

    from app.services.marketplaces import shopee as shopee_mod

    monkeypatch.setattr(
        shopee_mod.ShopeeClient,
        "_fetch_base_info",
        _fake_base_info([
            {"external_id": "556001", "variation_id": "1", "sku": "nao-existe",
             "title": "Tênis - 38", "stock": 2},
        ]),
    )

    r = await client.get("/api/anuncio/lookup", params={"id": "556001"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["encontrado"] is True
    assert body["conta"] == "conta-teste"
    assert body["resumo"]["sem_produto"] == 1
    assert body["variacoes"][0]["estado"] == "sem_produto"

    r2 = await client.post(
        "/api/anuncio/sync",
        json={"external_id": "556001", "integration_id": str(integ.id), "vincular": True},
    )
    assert r2.status_code == 400
    assert r2.json()["detail"]["code"] == "anuncio_sem_vinculos"

    r3 = await client.post(
        "/api/anuncio/sync",
        json={"external_id": "000000", "integration_id": str(integ.id)},
    )
    assert r3.status_code == 404
    assert r3.json()["detail"]["code"] == "anuncio_nao_encontrado"


@pytest.mark.asyncio
async def test_lookup_id_desconhecido_nao_encontra(db: AsyncSession, user: User, monkeypatch):
    await _make_integration(db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE)

    from app.services.marketplaces import shopee as shopee_mod

    monkeypatch.setattr(shopee_mod.ShopeeClient, "_fetch_base_info", _fake_base_info([]))

    dados = await lookup_anuncio(db, user, external_id="555999")
    assert dados["encontrado"] is False
    assert dados["motivo"] == "nao_encontrado"
    assert dados["plataforma"] == "shopee"


# ------------------------------------------- M-342: marca de catálogo do ML

# Os campos que a marca grava (a varredura grava os mesmos).
_CAMPOS_MARCA = (
    "catalog_listing",
    "catalog_product_id",
    "catalogo_relacionado",
    "catalogo_lido_em",
    "anuncio_status",
)

# As chaves de cada variação na resposta — nada de "raw" nem campo novo.
_CHAVES_VARIACAO = {
    "variation_id", "variacao", "sku", "estado", "listing_type", "product_id",
    "produto_nome", "estoque_bling", "estoque_anuncio", "link_id", "sku_anterior",
}

_SEM_CHAVE = object()


def _corpo_ml(
    item_id: str,
    *,
    sku: str,
    status: str = "active",
    listing_type_id: str = "gold_pro",
    catalogo: object = True,
    relacoes: object = _SEM_CHAVE,
) -> dict:
    """Item do ML como o /items/{id} devolve (sem variações). `catalogo` =
    _SEM_CHAVE tira a chave catalog_listing do item."""
    body: dict = {
        "id": item_id,
        "seller_id": 7,  # bate com creds["user_id"]
        "title": "C58 PRO 6.256 AVULSO",
        "listing_type_id": listing_type_id,
        "available_quantity": 5,
        "price": 1009.0,
        "status": status,
        "attributes": [{"id": "SELLER_SKU", "value_name": sku}],
    }
    if catalogo is not _SEM_CHAVE:
        body["catalog_listing"] = catalogo
        body["catalog_product_id"] = "MLB24310450" if catalogo is True else None
    if relacoes is not _SEM_CHAVE:
        body["item_relations"] = relacoes
    return body


def _fake_ml(monkeypatch, body: dict) -> list[str]:
    """Simula o /items/{id}; devolve a lista das chamadas feitas."""
    from app.services.marketplaces import ml as ml_mod

    chamadas: list[str] = []

    async def _fake_get_item(self, item_id):  # noqa: ANN001
        chamadas.append(item_id)
        return dict(body)

    monkeypatch.setattr(ml_mod.MercadoLivreClient, "get_item", _fake_get_item)
    return chamadas


def _marca_da_varredura(body: dict) -> ProductLink:
    """O que a varredura (Vincular Automático) grava para o mesmo item."""
    ref = ProductLink()
    _marca_catalogo_ml(ref, next(iter(_iter_ml_variants(body))))
    return ref


async def _link_do_anuncio(db: AsyncSession, ext: str) -> ProductLink:
    links = (
        await db.execute(select(ProductLink).where(ProductLink.external_id == ext))
    ).scalars().all()
    assert len(links) == 1
    await db.refresh(links[0])
    return links[0]


def _confere_resposta(out: dict) -> None:
    assert "raw" not in out
    for v in out["variacoes"]:
        assert set(v) == _CHAVES_VARIACAO
    AnuncioLookupOut.model_validate(out)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["active", "paused"])
async def test_vincular_ml_grava_marca_de_catalogo_no_vinculo_novo(
    db: AsyncSession, user: User, monkeypatch, status: str
):
    """Caso do dono (03/12, fiore, C58 PRO): o vínculo criado pelo botão de
    Produtos nascia sem a marca, e a coluna ML Catálogo mostrava "Sem anúncio
    vinculado nesta conta" até o Vincular das 12:12. Agora sai marcado na hora,
    com os mesmos campos da varredura (fora a hora da leitura)."""
    integ = await _make_integration(db, user, IntegrationPlatform.ML, Marketplace.ML)
    p = Product(user_id=user.id, sku="dg1049.pi", name="C58 PRO", stock=7, min_stock=0)
    db.add(p)
    await db.commit()
    body = _corpo_ml("MLB5646844281", sku="dg1049.pi", status=status)
    chamadas = _fake_ml(monkeypatch, body)

    out = await vincular_anuncio(
        db, user, external_id="MLB5646844281", integration_id=integ.id
    )
    assert out["criados"] == 1
    assert chamadas == ["MLB5646844281"]  # nenhuma leitura nova no ML
    _confere_resposta(out)

    link = await _link_do_anuncio(db, "MLB5646844281")
    ref = _marca_da_varredura(body)
    assert link.catalog_listing is True
    assert link.catalog_product_id == "MLB24310450"
    assert link.catalogo_relacionado is None
    assert link.catalogo_lido_em is not None
    assert link.anuncio_status == status  # ativo = active; pausado = paused
    for campo in ("catalog_listing", "catalog_product_id", "catalogo_relacionado",
                  "anuncio_status"):
        assert getattr(link, campo) == getattr(ref, campo), campo
    # O resto do vínculo, como hoje.
    assert link.listing_type == "gold_pro"
    assert link.external_sku == "dg1049.pi"
    assert link.last_sync_status == LinkSyncStatus.OK
    assert link.last_sync_at is not None
    assert link.morto_desde is None


@pytest.mark.asyncio
async def test_vincular_ml_grava_marca_no_vinculo_movido_sem_trocar_o_tipo(
    db: AsyncSession, user: User, monkeypatch
):
    integ = await _make_integration(db, user, IntegrationPlatform.ML, Marketplace.ML)
    velho = Product(user_id=user.id, sku="dg1049.sa", name="C58 velho", stock=1, min_stock=0)
    novo = Product(user_id=user.id, sku="dg1049.pi", name="C58 PRO", stock=7, min_stock=0)
    db.add_all([velho, novo])
    await db.flush()
    link = ProductLink(
        user_id=user.id, product_id=velho.id, integration_id=integ.id,
        store_id=integ.store_id, platform=IntegrationPlatform.ML,
        external_id="MLB5646846115", variation_id=None, external_sku="dg1049.sa",
        listing_type="gold_special", last_sync_status=LinkSyncStatus.OK,
    )
    db.add(link)
    await db.commit()
    body = _corpo_ml(
        "MLB5646846115", sku="dg1049.pi", status="paused", listing_type_id="gold_pro"
    )
    chamadas = _fake_ml(monkeypatch, body)

    out = await vincular_anuncio(
        db, user, external_id="MLB5646846115", integration_id=integ.id
    )
    assert out["criados"] == 0
    assert out["movidos"] == 1
    assert chamadas == ["MLB5646846115"]
    _confere_resposta(out)

    await db.refresh(link)
    assert link.product_id == novo.id
    assert link.external_sku == "dg1049.pi"
    ref = _marca_da_varredura(body)
    for campo in ("catalog_listing", "catalog_product_id", "catalogo_relacionado",
                  "anuncio_status"):
        assert getattr(link, campo) == getattr(ref, campo), campo
    assert link.catalog_listing is True
    assert link.anuncio_status == "paused"
    assert link.catalogo_lido_em is not None
    # A função trocaria o tipo para gold_pro; o vínculo fica como era.
    assert link.listing_type == "gold_special"


@pytest.mark.asyncio
async def test_vincular_ml_nao_mexe_no_vinculo_que_ja_existe_no_mesmo_produto(
    db: AsyncSession, user: User, monkeypatch
):
    integ = await _make_integration(db, user, IntegrationPlatform.ML, Marketplace.ML)
    p = Product(user_id=user.id, sku="dg1049.pi", name="C58 PRO", stock=7, min_stock=0)
    db.add(p)
    await db.flush()
    link = ProductLink(
        user_id=user.id, product_id=p.id, integration_id=integ.id,
        store_id=integ.store_id, platform=IntegrationPlatform.ML,
        external_id="MLB5646800001", external_sku="dg1049.pi",
        listing_type="gold_pro", last_sync_status=LinkSyncStatus.OK,
    )
    db.add(link)
    await db.commit()
    _fake_ml(monkeypatch, _corpo_ml("MLB5646800001", sku="dg1049.pi"))

    out = await vincular_anuncio(
        db, user, external_id="MLB5646800001", integration_id=integ.id
    )
    assert out["criados"] == 0 and out["movidos"] == 0
    await db.refresh(link)
    assert link.catalog_listing is None  # como hoje: só a varredura marca
    assert link.anuncio_status is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("catalogo", "relacoes", "cat_esperado", "rel_esperado"),
    [
        (False, _SEM_CHAVE, False, None),  # anúncio comum
        (True, None, True, None),  # item_relations null
        (True, [], True, None),  # item_relations []
        (True, [{"id": "MLB9"}, {"id": "MLB8"}], True, "MLB9,MLB8"),  # sincronizado
        (True, "estranho", True, None),  # a função ignora o que não é dict
        (True, 5, None, None),  # a função dá erro: sem marca
    ],
)
async def test_vincular_ml_marca_como_a_funcao_da_varredura(
    db: AsyncSession, user: User, monkeypatch,
    catalogo, relacoes, cat_esperado, rel_esperado,
):
    integ = await _make_integration(db, user, IntegrationPlatform.ML, Marketplace.ML)
    p = Product(user_id=user.id, sku="dg1049.pi", name="C58 PRO", stock=7, min_stock=0)
    db.add(p)
    await db.commit()
    _fake_ml(
        monkeypatch,
        _corpo_ml("MLB5646800002", sku="dg1049.pi", catalogo=catalogo, relacoes=relacoes),
    )

    out = await vincular_anuncio(
        db, user, external_id="MLB5646800002", integration_id=integ.id
    )
    assert out["criados"] == 1
    _confere_resposta(out)
    link = await _link_do_anuncio(db, "MLB5646800002")
    assert link.catalog_listing is cat_esperado
    assert link.catalogo_relacionado == rel_esperado
    if cat_esperado is None:
        # Erro na função: os cinco ficam como antes (vínculo novo = vazios).
        for campo in _CAMPOS_MARCA:
            assert getattr(link, campo) is None, campo
    assert link.listing_type == "gold_pro"
    assert link.last_sync_status == LinkSyncStatus.OK


@pytest.mark.asyncio
async def test_vincular_ml_sem_a_chave_catalog_listing_fica_como_estava(
    db: AsyncSession, user: User, monkeypatch
):
    integ = await _make_integration(db, user, IntegrationPlatform.ML, Marketplace.ML)
    p = Product(user_id=user.id, sku="dg1049.pi", name="C58 PRO", stock=7, min_stock=0)
    db.add(p)
    await db.commit()
    _fake_ml(
        monkeypatch, _corpo_ml("MLB5646800003", sku="dg1049.pi", catalogo=_SEM_CHAVE)
    )

    out = await vincular_anuncio(
        db, user, external_id="MLB5646800003", integration_id=integ.id
    )
    assert out["criados"] == 1
    _confere_resposta(out)
    link = await _link_do_anuncio(db, "MLB5646800003")
    assert link.catalog_listing is None  # não sabido, como a função faz
    assert link.catalogo_lido_em is None
    assert link.anuncio_status == "active"  # o status a função grava mesmo assim


def test_marca_com_raw_estranho_ou_ausente_faz_o_que_a_funcao_faz():
    for item in ({"raw": "lixo", "status": "active"}, {"status": "active"}, None):
        link = ProductLink(listing_type="gold_pro")
        _grava_marca_catalogo(link, item)
        assert link.catalog_listing is None
        assert link.catalogo_lido_em is None
        assert link.listing_type == "gold_pro"
    link = ProductLink(listing_type="gold_pro")
    _grava_marca_catalogo(link, {"raw": "lixo", "status": "active"})
    assert link.anuncio_status == "active"


def test_status_no_formato_da_varredura():
    assert _status_como_varredura({"status": "paused", "raw": {"status": "active"}}) == "paused"
    assert _status_como_varredura({"status": "Active", "raw": {"status": "ACTIVE"}}) == "active"
    assert _status_como_varredura({"status": "PAUSADO", "raw": {"status": "Paused"}}) == "paused"
    # Nenhum dos dois no formato: não inventa 'inactive'.
    assert _status_como_varredura({"status": "Ativo", "raw": {"status": "x"}}) is None
    assert _status_como_varredura({"status": None, "raw": "lixo"}) is None


@pytest.mark.asyncio
async def test_vincular_ml_funcao_com_erro_devolve_os_cinco_campos(
    db: AsyncSession, user: User, monkeypatch
):
    """Tudo ou nada: a função escreve parte e dá erro → o vínculo movido volta
    com os cinco campos de antes; o movimento acontece como hoje."""
    integ = await _make_integration(db, user, IntegrationPlatform.ML, Marketplace.ML)
    velho = Product(user_id=user.id, sku="dg1049.sa", name="velho", stock=1, min_stock=0)
    novo = Product(user_id=user.id, sku="dg1049.pi", name="C58 PRO", stock=7, min_stock=0)
    db.add_all([velho, novo])
    await db.flush()
    lido_em = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
    link = ProductLink(
        user_id=user.id, product_id=velho.id, integration_id=integ.id,
        store_id=integ.store_id, platform=IntegrationPlatform.ML,
        external_id="MLB5646800004", external_sku="dg1049.sa",
        listing_type="gold_pro", last_sync_status=LinkSyncStatus.OK,
        catalog_listing=False, catalog_product_id="MLBX", catalogo_relacionado="MLB1",
        catalogo_lido_em=lido_em, anuncio_status="under_review",
    )
    db.add(link)
    await db.commit()
    _fake_ml(monkeypatch, _corpo_ml("MLB5646800004", sku="dg1049.pi"))

    def _quebra(lk, listing):  # noqa: ANN001
        lk.catalog_listing = True
        lk.catalog_product_id = "MLB-MEIO"
        lk.anuncio_status = "active"
        lk.listing_type = "gold_special"
        raise RuntimeError("falhou no meio")

    monkeypatch.setattr(anuncio_lookup_mod, "_marca_catalogo_ml", _quebra)

    out = await vincular_anuncio(
        db, user, external_id="MLB5646800004", integration_id=integ.id
    )
    assert out["movidos"] == 1
    await db.refresh(link)
    assert link.product_id == novo.id
    assert link.catalog_listing is False
    assert link.catalog_product_id == "MLBX"
    assert link.catalogo_relacionado == "MLB1"
    assert link.catalogo_lido_em == lido_em
    assert link.anuncio_status == "under_review"
    assert link.listing_type == "gold_pro"


@pytest.mark.asyncio
async def test_vincular_outra_plataforma_nao_chama_a_marca(
    db: AsyncSession, user: User, monkeypatch
):
    integ = await _make_integration(
        db, user, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE
    )
    db.add(Product(user_id=user.id, sku="sku-ok", name="ok", stock=9, min_stock=0))
    await db.commit()
    from app.services.marketplaces import shopee as shopee_mod

    monkeypatch.setattr(
        shopee_mod.ShopeeClient,
        "_fetch_base_info",
        _fake_base_info([
            {"external_id": "555777", "variation_id": "1", "sku": "sku-ok",
             "title": "Bermuda - P", "stock": 3, "status": "active"},
        ]),
    )
    chamadas: list = []
    monkeypatch.setattr(
        anuncio_lookup_mod, "_marca_catalogo_ml", lambda *a: chamadas.append(a)
    )

    out = await vincular_anuncio(db, user, external_id="555777", integration_id=integ.id)
    assert out["criados"] == 1
    assert chamadas == []
    link = await _link_do_anuncio(db, "555777")
    assert link.catalog_listing is None and link.anuncio_status is None


@pytest.mark.asyncio
async def test_lookup_ml_resposta_igual_sem_o_item_cru(
    db: AsyncSession, user: User, monkeypatch
):
    await _make_integration(db, user, IntegrationPlatform.ML, Marketplace.ML)
    db.add(Product(user_id=user.id, sku="dg1049.pi", name="C58 PRO", stock=7, min_stock=0))
    await db.commit()
    chamadas = _fake_ml(monkeypatch, _corpo_ml("MLB5646800005", sku="dg1049.pi"))

    dados = await lookup_anuncio(db, user, external_id="MLB5646800005")
    assert chamadas == ["MLB5646800005"]
    _confere_resposta(dados)
    dump = AnuncioLookupOut.model_validate(dados).model_dump()
    assert "raw" not in dump
    assert "raw" not in dump["variacoes"][0]
    assert dump["variacoes"][0]["estado"] == "pronto"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "relacoes"),
    [
        ("paused", _SEM_CHAVE),
        ("under_review", _SEM_CHAVE),
        ("closed", _SEM_CHAVE),
        ("active", [{"id": "MLB9"}]),  # sincronizado com o comum
    ],
)
async def test_sync_do_anuncio_ml_envia_estoque_como_hoje(
    client, make_user, auth_as, db: AsyncSession, monkeypatch, status, relacoes
):
    """Pausado, em revisão, fechado e sincronizado: o vínculo nasce marcado e
    entra no envio de estoque do botão como hoje (mesmos vínculos, vivo)."""
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    integ = await _make_integration(db, u, IntegrationPlatform.ML, Marketplace.ML)
    p = Product(user_id=u.id, sku="dg1049.pi", name="C58 PRO", stock=7, min_stock=0)
    db.add(p)
    await db.commit()
    _fake_ml(
        monkeypatch,
        _corpo_ml("MLB5646800006", sku="dg1049.pi", status=status, relacoes=relacoes),
    )

    from app.routers import sync as sync_router

    envios: list[dict] = []

    async def _fake_envio(self, product_ids, *, only_link_ids=None, **kw):  # noqa: ANN001
        envios.append({
            "produtos": list(product_ids),
            "links": list(only_link_ids or []),
            "incluir_mortos": self.incluir_mortos,
        })

    monkeypatch.setattr(sync_router.SyncOrchestrator, "run_with_retry", _fake_envio)

    r = await client.post(
        "/api/anuncio/sync",
        json={"external_id": "MLB5646800006", "integration_id": str(integ.id),
              "vincular": True},
    )
    assert r.status_code == 200, r.text
    assert r.json()["result"]["anuncio"]["vinculos_criados"] == 1

    link = await _link_do_anuncio(db, "MLB5646800006")
    assert link.catalog_listing is True
    assert link.anuncio_status == status
    assert link.morto_desde is None  # a marca não mata o vínculo
    assert envios == [{"produtos": [p.id], "links": [link.id], "incluir_mortos": True}]


@pytest.mark.asyncio
async def test_celula_de_catalogo_com_o_vinculo_novo_nao_fica_sem_anuncio(
    db: AsyncSession, user: User, monkeypatch
):
    integ = await _make_integration(db, user, IntegrationPlatform.ML, Marketplace.ML)
    p = Product(user_id=user.id, sku="dg1049.pi", name="C58 PRO", stock=7, min_stock=0)
    db.add(p)
    await db.commit()
    _fake_ml(monkeypatch, _corpo_ml("MLB5646800007", sku="dg1049.pi"))

    await vincular_anuncio(db, user, external_id="MLB5646800007", integration_id=integ.id)
    link = await _link_do_anuncio(db, "MLB5646800007")

    res = resolver_anuncios(
        [link], {p.id: p.sku}, pricing_sku="dg1049.pi", dept="celular",
        plataforma="ml", canal="catalogo", listing_type_conta="premium",
    )
    info = info_celula_catalogo(res, sem_preco=False)
    assert info["bloqueio"] != "sem_anuncio"
    assert [a["external_id"] for a in info["anuncios"]] == ["MLB5646800007"]
    # E sai da coluna de Kit (regra de hoje para o marcado).
    kit = resolver_anuncios(
        [link], {p.id: p.sku}, pricing_sku="dg1049.pi", dept="celular",
        plataforma="ml", canal="kit", listing_type_conta="premium",
    )
    assert kit.links == []
