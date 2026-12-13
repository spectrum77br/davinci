"""M-813: excluir anúncios na aba Estoque › Anúncios do ERP, só do DaVinci, com lixeira.

Cobre o que sai (variação, vínculo, a linha da LISTA quando não sobra nada), as recusas (vinculado,
produto excluído que a loja ainda não zerou), cada caminho que traria o anúncio de volta (Atualizar,
lista da Shopee de 1h30, importação, varredura das 10h, promoção das 23h/11h, relink, Sincronizar
anúncio, vínculo manual), o restaurar (volta como estava), as rotas e a permissão, a base sem a
migration e a migration 0630. Nenhum marketplace é chamado: leitores falsos.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AnuncioLixeira,
    Base,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Listing,
    ListingStatus,
    ListingVariation,
    Product,
    ProductLink,
    User,
    UserRole,
)
from app.services import anuncios_lixeira as lx
from app.services import auto_link as al
from app.services import erp_acesso
from app.services import listings_import as li
from tests.test_anuncios_variacoes import _integ, _item, _job

pytestmark = pytest.mark.asyncio

P = IntegrationPlatform
AGORA = datetime.now(UTC)
_MIGRATION = (
    Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0630_anuncios_lixeira.py"
)


@pytest_asyncio.fixture
async def user(make_user) -> User:
    return await make_user()


# --------------------------------------------------------------------------- montagem


def _chave(integ: Integration, ext: str, var: str = "") -> str:
    """O chave_id da linha da aba (o do ERP)."""
    return f"{integ.id}|{integ.platform.value}|{ext}|{var}"


async def _produto(db: AsyncSession, user: User, sku: str, *, situacao: str = "A") -> Product:
    p = Product(user_id=user.id, sku=sku, name=sku, stock=4, min_stock=0)
    p.situacao = situacao
    db.add(p)
    await db.commit()
    return p


async def _lista(
    db: AsyncSession, integ: Integration, ext: str, *, sku: str | None = None, **campos
) -> Listing:
    x = Listing(
        user_id=integ.user_id,
        integration_id=integ.id,
        platform=integ.platform,
        external_id=ext,
        sku=sku or f"sku-{ext}",
        title=f"anúncio {ext}",
        **{
            "status": ListingStatus.ACTIVE,
            "raw_data": {"lido": True},
            "imported_at": AGORA,
            **campos,
        },
    )
    db.add(x)
    await db.commit()
    return x


async def _variacao(
    db: AsyncSession, integ: Integration, ext: str, var: str | None, *, sku: str | None = None
) -> ListingVariation:
    x = ListingVariation(
        integration_id=integ.id,
        platform=integ.platform,
        external_id=ext,
        variation_id=var,
        sku_loja=sku or f"sku-{ext}-{var or ''}",
        titulo=f"anúncio {ext}",
        status="active",
        visto_em=AGORA,
    )
    db.add(x)
    await db.commit()
    return x


async def _vinculo(
    db: AsyncSession,
    integ: Integration,
    produto: Product,
    ext: str,
    var: str | None,
    *,
    stock: int = 0,
    status: LinkSyncStatus = LinkSyncStatus.OK,
    **campos,
) -> ProductLink:
    link = ProductLink(
        user_id=integ.user_id,
        product_id=produto.id,
        integration_id=integ.id,
        platform=integ.platform,
        external_id=ext,
        variation_id=var,
        external_sku=produto.sku,
        stock=stock,
        last_sync_status=status,
        **campos,
    )
    db.add(link)
    await db.commit()
    return link


async def _chaves(db: AsyncSession, modelo, integ: Integration) -> set[tuple[str, str]]:
    rows = await db.execute(
        select(modelo.external_id, modelo.variation_id).where(modelo.integration_id == integ.id)
    )
    return {(e, v or "") for e, v in rows.all()}


async def _listas(db: AsyncSession, integ: Integration) -> set[str]:
    rows = await db.execute(select(Listing.external_id).where(Listing.integration_id == integ.id))
    return {e for (e,) in rows.all()}


async def _lixeira(db: AsyncSession, integ: Integration) -> dict[tuple[str, str], AnuncioLixeira]:
    rows = await db.execute(
        select(AnuncioLixeira)
        .where(AnuncioLixeira.integration_id == integ.id)
        .execution_options(populate_existing=True)
    )
    return {(x.external_id, x.variation_id): x for x in rows.scalars()}


async def _excluir(db: AsyncSession, user: User, chave: str) -> str | None:
    nota = await lx.excluir_um(db, user, chave)
    await db.commit()
    return nota


async def _recusa(db: AsyncSession, user: User, chave: str) -> tuple[int, str]:
    # Num savepoint, como o rollback por item do lote (sem expirar o que o teste já carregou).
    with pytest.raises(HTTPException) as e:
        async with db.begin_nested():
            await lx.excluir_um(db, user, chave)
    return e.value.status_code, e.value.detail["message"]


async def _restaurar(db: AsyncSession, user: User, x: AnuncioLixeira) -> None:
    await lx.restaurar_um(db, user, str(x.id))
    await db.commit()


async def _linha(db: AsyncSession, tabela: str, integ: Integration, ext: str) -> list[dict]:
    """As linhas inteiras (todas as colunas), para comparar antes e depois de restaurar."""
    rows = await db.execute(
        text(
            f"SELECT to_jsonb(t) FROM {tabela} t WHERE t.integration_id = :i"
            " AND t.external_id = :e ORDER BY t.id"
        ),
        {"i": integ.id, "e": ext},
    )
    return [r for (r,) in rows.all()]


def _lista_shopee(monkeypatch, *itens: dict) -> None:
    from app.services.marketplaces.shopee import ShopeeClient

    async def _ler_tudo(self, **kw):
        for it in itens:
            yield it
        self.leitura_inteira = self.revisao_lida = True

    monkeypatch.setattr(ShopeeClient, "list_listings", _ler_tudo)


# --------------------------------------------------------------------------- o que sai


async def test_exclui_a_variacao_sem_vinculo_e_a_lista_fica_enquanto_sobra_outra(
    db: AsyncSession, user: User
):
    integ = await _integ(db, user, P.SHOPEE)
    await _lista(db, integ, "100")
    await _variacao(db, integ, "100", "1")
    await _variacao(db, integ, "100", "2")

    assert await lx.conferir(db, _chave(integ, "100", "1")) == lx.DETALHE_SEM_VINCULO
    assert await _excluir(db, user, _chave(integ, "100", "1")) is None
    assert await _chaves(db, ListingVariation, integ) == {("100", "2")}
    # Sobrou a variação 2: a linha da lista fica (o Flex continua vendo o anúncio como hoje).
    assert await _listas(db, integ) == {"100"}
    x = (await _lixeira(db, integ))[("100", "1")]
    assert (x.sku, x.titulo, x.anuncio_inteiro, x.excluido_por) == (
        "sku-100-1",
        "anúncio 100",
        False,
        user.id,
    )
    assert [d["tabela"] for d in x.dados] == ["listing_variations"]

    # A última variação: a linha da lista sai junto (sem ela o robô do Flex desligaria o Flex) e
    # as duas ficam marcadas como o anúncio inteiro.
    assert await _excluir(db, user, _chave(integ, "100", "2")) is None
    assert await _chaves(db, ListingVariation, integ) == set()
    assert await _listas(db, integ) == set()
    lixo = await _lixeira(db, integ)
    assert {k: x.anuncio_inteiro for k, x in lixo.items()} == {
        ("100", "1"): True,
        ("100", "2"): True,
    }
    assert [d["tabela"] for d in lixo[("100", "2")].dados] == ["listing_variations", "listings"]

    # De novo: nada a fazer, a nota diz que já estava lá.
    assert await _excluir(db, user, _chave(integ, "100", "2")) == lx.NOTA_JA_NA_LIXEIRA
    assert await lx.conferir(db, _chave(integ, "100", "2")) == lx.NOTA_JA_NA_LIXEIRA


async def test_recusa_o_vinculado_e_o_excluido_que_a_loja_nao_zerou(db: AsyncSession, user: User):
    assert lx.EXCLUI_VINCULADO is False  # a chave nasce desligada
    integ = await _integ(db, user, P.AMAZON)
    ativo = await _produto(db, user, "a017")
    excluido = await _produto(db, user, "b033.18.24", situacao="E")
    await _vinculo(db, integ, ativo, "a017", "B0A", stock=3)
    await _vinculo(db, integ, excluido, "b033.18.24", "B0B", stock=2)
    await _vinculo(db, integ, excluido, "b033.10", "B0C", stock=0, status=LinkSyncStatus.RETRYABLE)
    await _vinculo(db, integ, excluido, "b033.12", "B0D", stock=0)

    assert await _recusa(db, user, _chave(integ, "a017", "B0A")) == (409, lx.MOTIVO_VINCULADO)
    assert await _recusa(db, user, _chave(integ, "b033.18.24", "B0B")) == (409, lx.MOTIVO_SEM_ZERO)
    assert await _recusa(db, user, _chave(integ, "b033.10", "B0C")) == (409, lx.MOTIVO_SEM_ZERO)
    assert await _recusa(db, user, _chave(integ, "nada", "B0Z")) == (404, lx.MOTIVO_NAO_ENCONTRADO)
    assert await _recusa(db, user, "lixo") == (404, lx.MOTIVO_NAO_ENCONTRADO)
    outra = await _integ(db, user, P.ML)
    falsa = f"{outra.id}|amazon|a017|B0A"  # conta de outra plataforma
    assert await _recusa(db, user, falsa) == (404, lx.MOTIVO_NAO_ENCONTRADO)

    # O excluído que a loja já recebeu zero sai (com o vínculo: a loja fica no zero).
    assert await _excluir(db, user, _chave(integ, "b033.12", "B0D")) is None
    assert await _chaves(db, ProductLink, integ) == {
        ("a017", "B0A"),
        ("b033.18.24", "B0B"),
        ("b033.10", "B0C"),
    }
    [x] = (await _lixeira(db, integ)).values()
    assert (x.sku, x.anuncio_inteiro) == ("b033.18.24", True)
    assert [d["tabela"] for d in x.dados] == ["product_links"]


async def test_com_a_chave_ligada_o_vinculado_sai(db: AsyncSession, user: User, monkeypatch):
    monkeypatch.setattr(lx, "EXCLUI_VINCULADO", True)
    integ = await _integ(db, user, P.ML)
    ativo = await _produto(db, user, "a017")
    await _vinculo(db, integ, ativo, "MLB1", None, stock=3)
    assert await lx.conferir(db, _chave(integ, "MLB1")) == lx.DETALHE_VINCULADO
    assert await _excluir(db, user, _chave(integ, "MLB1")) is None
    assert await _chaves(db, ProductLink, integ) == set()


async def test_o_vinculo_morto_da_chave_sai_junto(db: AsyncSession, user: User):
    """Senão a varredura das 10h o reviveria quando o anúncio voltasse a vender."""
    integ = await _integ(db, user, P.ML)
    ativo = await _produto(db, user, "a017")
    await _variacao(db, integ, "MLB2", "11")
    await _vinculo(db, integ, ativo, "MLB2", "11", stock=3, morto_desde=AGORA)
    assert await lx.conferir(db, _chave(integ, "MLB2", "11")) == lx.DETALHE_SEM_VINCULO
    assert await _excluir(db, user, _chave(integ, "MLB2", "11")) is None
    assert await _chaves(db, ProductLink, integ) == set()
    [x] = (await _lixeira(db, integ)).values()
    assert sorted(d["tabela"] for d in x.dados) == ["listing_variations", "product_links"]


async def test_linha_so_da_lista_e_a_antiga_item_modelo_da_shopee(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.SHOPEE)
    await _lista(db, integ, "500")  # etapa (a): só a lista conhece
    await _lista(db, integ, "600_7")  # a linha antiga da lista: UM modelo
    await _lista(db, integ, "600")
    await _variacao(db, integ, "600", "8")

    assert await _excluir(db, user, _chave(integ, "500")) is None
    assert await _excluir(db, user, _chave(integ, "600_7")) is None
    assert await _listas(db, integ) == {"600"}
    lixo = await _lixeira(db, integ)
    assert {k: x.anuncio_inteiro for k, x in lixo.items()} == {
        ("500", "0"): True,  # a chave como o vínculo grava (Shopee sem modelo = "0")
        ("600", "7"): False,
    }
    trava = await lx.lixeira_da_conta(db, integ.id)
    assert trava.tem(P.SHOPEE, "600", "7") and trava.tem(P.SHOPEE, "600_7", None)
    assert not trava.tem(P.SHOPEE, "600", "8") and not trava.fora_da_lista(P.SHOPEE, "600", "8")
    assert trava.tem(P.SHOPEE, "500", "0") and trava.fora_da_lista(P.SHOPEE, "500", "3")


# --------------------------------------------------------------------------- não volta


async def test_nada_traz_de_volta_e_restaurar_devolve_como_estava(
    db: AsyncSession, user: User, monkeypatch
):
    """Atualizar e a lista da Shopee de 1h30 (importar_anuncios_conta), a importação
    (run_import_listings), a varredura das 10h (Vincular de todas as contas), a promoção das 23h e
    11h, o relink ao criar ou alterar produto — com o anúncio ATIVO na loja e o SKU casando."""
    from app import worker

    integ = await _integ(db, user, P.SHOPEE)
    await _produto(db, user, "s-1")
    await _produto(db, user, "s-2")
    await _produto(db, user, "s-3")
    await _lista(db, integ, "100", sku="s-1")
    await _variacao(db, integ, "100", "0", sku="s-1")
    await _lista(db, integ, "200", sku="s-2", raw_data={"model": True})
    await _variacao(db, integ, "200", "1", sku="s-2")
    await _variacao(db, integ, "200", "2", sku="s-3")
    antes = {t: await _linha(db, t, integ, "100") for t in ("listings", "listing_variations")}
    assert await _excluir(db, user, _chave(integ, "100", "0")) is None
    assert await _excluir(db, user, _chave(integ, "200", "1")) is None
    _lista_shopee(
        monkeypatch,
        _item("100", "0", sku="s-1"),
        # Com modelo: a linha da lista do anúncio 200 não é promovida (regra de sempre).
        _item("200", "1", sku="s-2", raw={"model": {"model_id": 1}}),
        _item("200", "2", sku="s-3", raw={"model": {"model_id": 2}}),
    )

    async def _ler_tudo() -> tuple:
        await li.importar_anuncios_conta(db, integ)
        await li.importar_anuncios_shopee_sweep()
        job = await _job(db, user)
        await li.run_import_listings(db, job_id=job.id, user_id=user.id, integration_id=integ.id)
        await worker.varredura_vinculos({})
        await li.run_auto_import_link(db)
        await worker.user_relink_run({}, str(user.id))
        await db.commit()
        return (
            await _listas(db, integ),
            await _chaves(db, ListingVariation, integ),
            await _chaves(db, ProductLink, integ),
        )

    assert await _ler_tudo() == ({"200"}, {("200", "2")}, {("200", "2")})
    assert await _ler_tudo() == ({"200"}, {("200", "2")}, {("200", "2")})

    # Restaurar devolve como estava (todas as colunas); a leitura seguinte já o trata como sempre.
    lixo = await _lixeira(db, integ)
    await _restaurar(db, user, lixo[("100", "0")])
    depois = {t: await _linha(db, t, integ, "100") for t in ("listings", "listing_variations")}
    assert depois == antes
    x = (await _lixeira(db, integ))[("100", "0")]
    assert (x.restaurado_por, x.restaurado_em is not None) == (user.id, True)
    await _restaurar(db, user, lixo[("200", "1")])
    listas, variacoes, vinculos = await _ler_tudo()
    assert listas == {"100", "200"}
    assert variacoes == {("100", "0"), ("200", "1"), ("200", "2")}
    assert vinculos == {("100", "0"), ("200", "1"), ("200", "2")}
    # Restaurar de novo: nota, sem erro.
    assert await lx.restaurar_um(db, user, str(x.id)) == lx.NOTA_JA_RESTAURADO


async def test_promocao_nao_vincula_a_linha_que_voltou_por_fora(db: AsyncSession, user: User):
    """A linha da lista que reapareça por um caminho sem barreira não vira vínculo."""
    integ = await _integ(db, user, P.CARREFOUR)
    produto = await _produto(db, user, "c-1")
    await _lista(db, integ, "7", sku="c-1", product_id=produto.id)
    assert await _excluir(db, user, _chave(integ, "7")) is None
    await _lista(db, integ, "7", sku="c-1", product_id=produto.id)
    assert (await li.run_auto_import_link(db))["product_links"] == 0
    assert await _chaves(db, ProductLink, integ) == set()
    [x] = (await _lixeira(db, integ)).values()
    await db.execute(text("DELETE FROM listings WHERE integration_id = :i"), {"i": integ.id})
    await db.commit()
    await _restaurar(db, user, x)
    await li.run_auto_import_link(db)
    await db.commit()
    assert await _chaves(db, ProductLink, integ) == {("7", "")}


@pytest.mark.parametrize("plataforma", [P.AMAZON, P.TIKTOK, P.ML])
async def test_vincular_automatico_nao_cria_o_vinculo(
    db: AsyncSession, user: User, monkeypatch, plataforma: IntegrationPlatform
):
    from app.services.marketplaces.amazon import AmazonClient
    from app.services.marketplaces.ml import MercadoLivreClient
    from app.services.marketplaces.tiktok import TikTokClient

    integ = await _integ(db, user, plataforma)
    await _produto(db, user, "z-1")
    await _produto(db, user, "z-2")
    await _produto(db, user, "z-3")
    await _variacao(db, integ, "9", "91", sku="z-1")
    await _variacao(db, integ, "9", "92", sku="z-2")  # a outra variação fica: só a 91 sai
    assert await _excluir(db, user, _chave(integ, "9", "91")) is None
    # O anúncio 8 sai inteiro (a única variação que o DaVinci conhecia): a variação nova dele
    # (ou o ASIN novo da Amazon) também não volta.
    await _variacao(db, integ, "8", "81", sku="z-3")
    assert await _excluir(db, user, _chave(integ, "8", "81")) is None

    async def _ler_tudo(self, **kw):
        yield _item("9", "91", sku="z-1")
        yield _item("9", "92", sku="z-2")
        yield _item("8", "82", sku="z-3")

    async def _busca(self, **kw):
        skus = [{"id": "91", "seller_sku": "z-1", "stock": 1}, {"id": "92", "seller_sku": "z-2"}]
        outro = [{"id": "82", "seller_sku": "z-3", "stock": 1}]
        return [
            {"product_id": "9", "title": "t", "status": "ACTIVATE", "skus": skus},
            {"product_id": "8", "title": "u", "status": "ACTIVATE", "skus": outro},
        ], None

    monkeypatch.setattr(AmazonClient, "list_listings", _ler_tudo)
    monkeypatch.setattr(MercadoLivreClient, "list_listings", _ler_tudo)
    monkeypatch.setattr(TikTokClient, "search_products", _busca)
    job = await _job(db, user)
    await al.run_auto_link(db, job_id=job.id, integration_ids=[integ.id])
    assert await _chaves(db, ProductLink, integ) == {("9", "92")}
    lidas = await _chaves(db, ListingVariation, integ)
    assert ("9", "91") not in lidas and ("8", "82") not in lidas


async def test_sincronizar_anuncio_e_vinculo_manual_nao_trazem(
    db: AsyncSession, user: User, monkeypatch
):
    from app.services import vinculo_manual as vm
    from app.services.anuncio_lookup import vincular_anuncio
    from app.services.marketplaces import shopee as shopee_mod

    integ = await _integ(db, user, P.SHOPEE)
    p1 = await _produto(db, user, "sku-ok")
    await _produto(db, user, "sku-2")
    await _variacao(db, integ, "555002", "1", sku="sku-ok")
    await _variacao(db, integ, "555002", "2", sku="sku-2")  # fica: só o modelo 1 sai
    assert await _excluir(db, user, _chave(integ, "555002", "1")) is None

    async def _base(self, item_ids, status_filter):
        yield {
            "external_id": "555002",
            "variation_id": "1",
            "sku": "sku-ok",
            "title": "B",
            "stock": 3,
        }
        yield {
            "external_id": "555002",
            "variation_id": "2",
            "sku": "sku-2",
            "title": "B",
            "stock": 1,
        }

    monkeypatch.setattr(shopee_mod.ShopeeClient, "_fetch_base_info", _base)
    out = await vincular_anuncio(db, user, external_id="555002", integration_id=integ.id)
    assert out["criados"] == 1
    assert await _chaves(db, ProductLink, integ) == {("555002", "2")}

    for ext, var in (("555002", "1"), ("555002_1", None)):
        with pytest.raises(vm.VinculoError) as e:
            await vm.vincular(
                db,
                user,
                integration_id=integ.id,
                external_id=ext,
                variation_id=var,
                product_id=p1.id,
            )
        assert (e.value.status, e.value.code) == (409, "na_lixeira")
    await db.rollback()


# --------------------------------------------------------------------------- rotas


async def test_rotas_so_para_quem_pode_excluir_produto(
    db: AsyncSession, make_user, client, auth_as, monkeypatch
):
    dono = await make_user()
    integ = await _integ(db, dono, P.ML)
    ativo = await _produto(db, dono, "a017")
    await _variacao(db, integ, "MLB1", "11")
    await _variacao(db, integ, "MLB1", "12")
    await _vinculo(db, integ, ativo, "MLB1", "12", stock=3)
    ids = [_chave(integ, "MLB1", "11"), _chave(integ, "MLB1", "12"), _chave(integ, "MLB9", "1")]

    comum = await make_user(role=UserRole.ADMIN)
    auth_as(comum)
    for metodo, rota, corpo in (
        ("post", "/api/anuncios-lixeira/excluir-varios", {"ids": ids}),
        ("get", "/api/anuncios-lixeira", None),
        ("post", "/api/anuncios-lixeira/restaurar-varios", {"ids": ["x"]}),
    ):
        kw = {"json": corpo} if corpo is not None else {}
        r = await getattr(client, metodo)(rota, **kw)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "sem_permissao", rota

    admin = await make_user(role=UserRole.ADMIN)
    monkeypatch.setattr(erp_acesso, "liberado", lambda u: u.id == admin.id)
    auth_as(admin)
    r = await client.post(
        "/api/anuncios-lixeira/excluir-varios", json={"ids": ids, "so_conferir": True}
    )
    assert r.status_code == 200, r.text
    assert r.json()["detalhes"] == {ids[0]: lx.DETALHE_SEM_VINCULO}
    motivos = {x["id"]: x["motivo"] for x in r.json()["recusados"]}
    assert motivos == {ids[1]: lx.MOTIVO_VINCULADO, ids[2]: lx.MOTIVO_NAO_ENCONTRADO}
    assert await _chaves(db, ListingVariation, integ) == {("MLB1", "11"), ("MLB1", "12")}

    # Sem a confirmação da janela (o detalhe que ela mostrou), nada sai (contrato da M-550).
    r = await client.post("/api/anuncios-lixeira/excluir-varios", json={"ids": ids})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == []
    assert {x["id"]: x["motivo"] for x in r.json()["recusados"]}[ids[0]] == lx.MOTIVO_MUDOU
    visto = {"ids": ids, "confirmados": ids, "vistos": {ids[0]: lx.DETALHE_VINCULADO}}
    r = await client.post("/api/anuncios-lixeira/excluir-varios", json=visto)
    assert {x["id"]: x["motivo"] for x in r.json()["recusados"]}[ids[0]] == lx.MOTIVO_MUDOU
    assert await _chaves(db, ListingVariation, integ) == {("MLB1", "11"), ("MLB1", "12")}

    visto = {"ids": ids, "confirmados": ids, "vistos": {ids[0]: lx.DETALHE_SEM_VINCULO}}
    r = await client.post("/api/anuncios-lixeira/excluir-varios", json=visto)
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [ids[0]]
    nomes = {x["id"]: (x["nome"], x["motivo"]) for x in r.json()["recusados"]}
    assert nomes == {
        ids[1]: ("MLB1 · 12", lx.MOTIVO_VINCULADO),
        ids[2]: ("MLB9 · 1", lx.MOTIVO_NAO_ENCONTRADO),
    }
    assert await _chaves(db, ListingVariation, integ) == {("MLB1", "12")}

    r = await client.get("/api/anuncios-lixeira")
    assert r.status_code == 200, r.text
    [item] = r.json()["itens"]
    assert (item["anuncio"], item["variacao"], item["conta"], item["plataforma"]) == (
        "MLB1",
        "11",
        integ.name,
        "ml",
    )
    r = await client.post("/api/anuncios-lixeira/restaurar-varios", json={"ids": [item["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["restaurados"] == [item["id"]]
    assert await _chaves(db, ListingVariation, integ) == {("MLB1", "11"), ("MLB1", "12")}
    assert (await client.get("/api/anuncios-lixeira")).json() == {"itens": [], "total": 0}

    mil_e_um = {"ids": [f"x{i}" for i in range(1001)]}
    r = await client.post("/api/anuncios-lixeira/excluir-varios", json=mil_e_um)
    assert r.status_code == 200 and len(r.json()["recusados"]) == 1001 and not r.json()["excluidos"]


# --------------------------------------------------------------------------- sem a migration


async def test_sem_a_migration_tudo_segue_igual_e_excluir_recusa(
    db: AsyncSession, user: User, monkeypatch
):
    await _produto(db, user, "s-100")
    _lista_shopee(monkeypatch, _item("100", "0", sku="s-100"), _item("200", "3", sku="s-100"))

    async def _ler_tudo() -> tuple:
        integ = await _integ(db, user, P.SHOPEE)
        resumo = await li.importar_anuncios_conta(db, integ)
        job = await _job(db, user)
        await al.run_auto_link(db, job_id=job.id, integration_ids=[integ.id])
        await li.run_auto_import_link(db)
        contas = [len(await _chaves(db, m, integ)) for m in (ListingVariation, ProductLink)]
        return resumo, len(await _listas(db, integ)), contas, integ

    *vazia, _ = await _ler_tudo()
    await db.execute(text("ALTER TABLE anuncios_lixeira RENAME TO fora"))
    await db.commit()
    try:
        *sem, integ = await _ler_tudo()
        assert sem == vazia
        assert not await lx.tem_na_lixeira(db)
        assert await lx.listar(db) == {"itens": [], "total": 0}
        assert await _recusa(db, user, _chave(integ, "100", "0")) == (409, lx.MOTIVO_SEM_TABELA)
    finally:
        await db.rollback()
        await db.execute(text("ALTER TABLE fora RENAME TO anuncios_lixeira"))
        await db.commit()


# --------------------------------------------------------------------------- migration


async def test_migration_0630_igual_ao_modelo(db: AsyncSession, user: User):
    spec = importlib.util.spec_from_file_location("m0630", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = modelo = Base.metadata.schema

    async def _passo(nome: str) -> None:
        def _rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(_rodar)

    async def _estrutura() -> tuple:
        colunas = await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default"
                " FROM information_schema.columns WHERE table_schema = :s"
                " AND table_name = 'anuncios_lixeira' ORDER BY 1"
            ),
            {"s": modelo},
        )
        travas = await db.execute(
            text(
                "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE contype <> 'n'"
                " AND conrelid = CAST('anuncios_lixeira' AS regclass) ORDER BY 1"
            )
        )
        indices = await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s"
                " AND tablename = 'anuncios_lixeira' ORDER BY 1"
            ),
            {"s": modelo},
        )
        return colunas.all(), travas.all(), indices.all()

    do_modelo = await _estrutura()
    integ = await _integ(db, user, P.SHOPEE)
    db.add(AnuncioLixeira(integration_id=integ.id, external_id="1", platform=P.SHOPEE))
    await db.flush()
    with pytest.raises(RuntimeError, match="A 0630 não desce: há 1 anúncio"):
        await _passo("downgrade")
    await db.rollback()
    await _passo("downgrade")
    await _passo("upgrade")
    assert await _estrutura() == do_modelo
    await db.commit()


# --------------------------------------------------------------------------- revisão independente
# (13/12/2026): a exclusão no meio de uma leitura, a linha que voltou mesmo assim, a chave exata da
# linha sem variação, a linha antiga "item_modelo", o Bling, e restaurar com o que mudou no banco.


def _no_meio(user: User, chave: str):
    """A pessoa exclui pela tela (outra sessão) depois que a leitura da loja começou."""
    feito: list[bool] = []

    async def _excluir_agora() -> None:
        if feito:
            return
        feito.append(True)
        from app.db import session_scope

        async with session_scope() as outra:
            await lx.excluir_um(outra, user, chave)

    return _excluir_agora


@pytest.mark.parametrize("plataforma", [P.AMAZON, P.TIKTOK, P.ML])
async def test_quem_exclui_no_meio_da_leitura_nao_ve_voltar(
    db: AsyncSession, user: User, monkeypatch, plataforma: IntegrationPlatform
):
    from app.services.marketplaces.amazon import AmazonClient
    from app.services.marketplaces.ml import MercadoLivreClient
    from app.services.marketplaces.tiktok import TikTokClient

    monkeypatch.setattr(lx, "RELER_A_CADA_S", 0.0)
    integ = await _integ(db, user, plataforma)
    await _produto(db, user, "m-1")
    await _produto(db, user, "m-2")
    await _variacao(db, integ, "5", "51", sku="m-1")
    await _variacao(db, integ, "5", "52", sku="m-2")
    excluir = _no_meio(user, _chave(integ, "5", "51"))

    async def _ler_tudo(self, **kw):
        await excluir()  # a lixeira que a leitura leu no começo estava vazia
        yield _item("5", "51", sku="m-1")
        yield _item("5", "52", sku="m-2")

    async def _busca(self, **kw):
        await excluir()
        skus = [{"id": "51", "seller_sku": "m-1", "stock": 1}, {"id": "52", "seller_sku": "m-2"}]
        return [{"product_id": "5", "title": "t", "status": "ACTIVATE", "skus": skus}], None

    monkeypatch.setattr(AmazonClient, "list_listings", _ler_tudo)
    monkeypatch.setattr(MercadoLivreClient, "list_listings", _ler_tudo)
    monkeypatch.setattr(TikTokClient, "search_products", _busca)
    job = await _job(db, user)
    await al.run_auto_link(db, job_id=job.id, integration_ids=[integ.id])
    assert ("5", "51") in await _lixeira(db, integ)
    assert await _chaves(db, ProductLink, integ) == {("5", "52")}
    assert ("5", "51") not in await _chaves(db, ListingVariation, integ)


async def test_quem_exclui_no_meio_do_atualizar_nao_ve_a_lista_voltar(
    db: AsyncSession, user: User, monkeypatch
):
    from app.services.marketplaces.ml import MercadoLivreClient

    monkeypatch.setattr(lx, "RELER_A_CADA_S", 0.0)
    integ = await _integ(db, user, P.ML)
    await _lista(db, integ, "MLB7")
    await _variacao(db, integ, "MLB7", "71")
    excluir = _no_meio(user, _chave(integ, "MLB7", "71"))

    async def _ler_tudo(self, **kw):
        await excluir()
        yield _item("MLB7", "71")

    monkeypatch.setattr(MercadoLivreClient, "list_listings", _ler_tudo)
    job = await _job(db, user)
    await li.run_import_listings(db, job_id=job.id, user_id=user.id, integration_id=integ.id)
    assert (await _lixeira(db, integ))[("MLB7", "71")].anuncio_inteiro
    assert await _listas(db, integ) == set()
    assert await _chaves(db, ListingVariation, integ) == set()


async def test_a_linha_que_voltou_mesmo_assim_sai_de_novo(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.ML)
    await _variacao(db, integ, "MLB8", "81", sku="velho")
    await _variacao(db, integ, "MLB8", "82")
    chave = _chave(integ, "MLB8", "81")
    assert await _excluir(db, user, chave) is None
    await _variacao(db, integ, "MLB8", "81", sku="novo")  # gravou no instante da exclusão
    assert await _excluir(db, user, chave) == lx.NOTA_SAIU_DE_NOVO
    assert await _chaves(db, ListingVariation, integ) == {("MLB8", "82")}
    lixo = await _lixeira(db, integ)
    assert list(lixo) == [("MLB8", "81")]
    await _restaurar(db, user, lixo[("MLB8", "81")])
    sku = (
        await db.execute(
            select(ListingVariation.sku_loja).where(
                ListingVariation.integration_id == integ.id,
                ListingVariation.variation_id == "81",
            )
        )
    ).scalar_one()
    assert sku == "velho", "volta a cópia de antes"


async def test_a_linha_sem_variacao_leva_so_ela_e_o_bling_nunca_sai(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.ML)
    await _lista(db, integ, "MLB2")
    await _variacao(db, integ, "MLB2", None)
    await _variacao(db, integ, "MLB2", "21")
    await _variacao(db, integ, "MLB2", "22")
    assert await _excluir(db, user, _chave(integ, "MLB2")) is None
    assert await _chaves(db, ListingVariation, integ) == {("MLB2", "21"), ("MLB2", "22")}
    assert await _listas(db, integ) == {"MLB2"}
    x = (await _lixeira(db, integ))[("MLB2", "")]
    assert x.anuncio_inteiro is False and len(x.dados) == 1
    trava = await lx.lixeira_da_conta(db, integ.id)
    assert trava.tem(P.ML, "MLB2", None) and not trava.tem(P.ML, "MLB2", "21")

    # Shopee: a linha antiga "item_modelo" de OUTRO modelo fica (e o anúncio não sai inteiro).
    sh = await _integ(db, user, P.SHOPEE)
    await _lista(db, sh, "700_1")
    await _lista(db, sh, "700_2")
    assert await _excluir(db, user, _chave(sh, "700_1")) is None
    assert await _listas(db, sh) == {"700_2"}
    assert not (await _lixeira(db, sh))[("700", "1")].anuncio_inteiro
    assert not (await lx.lixeira_da_conta(db, sh.id)).tem(P.SHOPEE, "700", "2")

    # O vínculo do Bling (do produto, não de anúncio) não sai por aqui, nem montado à mão.
    bling = await _integ(db, user, P.BLING)
    produto = await _produto(db, user, "b-1", situacao="E")
    await _vinculo(db, bling, produto, "123", None)
    assert await _recusa(db, user, _chave(bling, "123")) == (404, lx.MOTIVO_NAO_ENCONTRADO)
    assert await _chaves(db, ProductLink, bling) == {("123", "")}


async def test_restaurar_com_leitura_apagada_produto_apagado_e_coluna_nova(
    db: AsyncSession, user: User
):
    integ = await _integ(db, user, P.ML)
    p = await _produto(db, user, "r-1")
    leitura = (
        await db.execute(
            text(
                "INSERT INTO listing_leituras (integration_id, platform, origem)"
                " VALUES (:i, 'ml', 'teste') RETURNING id"
            ),
            {"i": integ.id},
        )
    ).scalar_one()
    v31 = await _variacao(db, integ, "MLB3", "31")
    v31.leitura_id = leitura
    await db.commit()
    await _vinculo(db, integ, p, "MLB3", "31", morto_desde=AGORA)
    await _variacao(db, integ, "MLB3", "32")
    await _variacao(db, integ, "MLB3", "33")  # fica: o anúncio não sai inteiro
    assert await _excluir(db, user, _chave(integ, "MLB3", "31")) is None
    assert await _excluir(db, user, _chave(integ, "MLB3", "32")) is None
    # Depois: a leitura passou dos 90 dias e saiu; o produto foi apagado de vez.
    await db.execute(text("DELETE FROM listing_leituras WHERE id = :l"), {"l": leitura})
    await db.execute(text("DELETE FROM products WHERE id = :p"), {"p": p.id})
    await db.commit()

    lixo = await _lixeira(db, integ)
    assert await lx.restaurar_um(db, user, str(lixo[("MLB3", "31")].id)) == lx.NOTA_VOLTOU_EM_PARTE
    await db.commit()
    volta = (
        await db.execute(
            text(
                "SELECT leitura_id FROM listing_variations"
                " WHERE integration_id = :i AND variation_id = '31'"
            ),
            {"i": integ.id},
        )
    ).one()
    assert volta.leitura_id is None, "a variação volta, sem a leitura que não existe mais"
    assert await _chaves(db, ProductLink, integ) == set(), "o vínculo do produto apagado não volta"

    # Uma migration nova criou coluna obrigatória com valor padrão: a cópia velha volta com ele.
    # (DDL dentro do savepoint: some ao desfazer.)
    sp = await db.begin_nested()
    await db.execute(
        text("ALTER TABLE listing_variations ADD COLUMN extra_m813 integer NOT NULL DEFAULT 7")
    )
    assert await lx.restaurar_um(db, user, str(lixo[("MLB3", "32")].id)) is None
    extra = (
        await db.execute(
            text(
                "SELECT extra_m813 FROM listing_variations"
                " WHERE integration_id = :i AND variation_id = '32'"
            ),
            {"i": integ.id},
        )
    ).scalar_one()
    assert extra == 7
    await sp.rollback()


async def test_um_anuncio_e_so_vincular_da_m815_nao_trazem(
    db: AsyncSession, user: User, monkeypatch
):
    """Os caminhos novos do Atualizar (M-815, publicados junto): "Um anúncio" lê na loja, grava a
    linha da aba (lista avulsa) e vincula; "Só vincular" vincula o que já foi lido."""
    from app.services import anuncios_variacoes as av
    from app.services import atualizar_um as au
    from app.services import produtos_botoes
    from app.services import vincular_lidos as vl

    integ = await _integ(db, user, P.ML)
    await _produto(db, user, "u-1")
    await _produto(db, user, "u-2")
    await _variacao(db, integ, "MLB77777", "V1", sku="u-1")
    await _variacao(db, integ, "MLB77777", "V2", sku="u-2")
    assert await _excluir(db, user, _chave(integ, "MLB77777", "V1")) is None
    linhas = [
        {"external_id": "MLB77777", "variation_id": v, "sku": s, "title": "F", "stock": 2,
         "status": "active"}
        for v, s in (("V1", "u-1"), ("V2", "u-2"))
    ]

    async def _contas(session, quem, plataformas):
        return [integ]

    async def _busca(session, conta, numero):
        return [dict(x) for x in linhas] if numero == "MLB77777" else []

    monkeypatch.setattr(produtos_botoes, "contas_do_botao", _contas)
    monkeypatch.setattr(au, "_busca_no_marketplace", _busca)
    out = await au.atualizar_um(db, user, "MLB77777")
    assert out["encontrado"] is True and out["vinculados"] == 1
    assert await _chaves(db, ProductLink, integ) == {("MLB77777", "V2")}
    assert await _chaves(db, ListingVariation, integ) == {("MLB77777", "V2")}

    # "Só vincular" (as variações guardadas) e o miolo dele com a linha da loja na mão.
    regra = await vl.montar_regra(db)
    await vl.vincular_conta(db, integ, regra)
    r = await vl.vincular_linhas(db, integ, regra, [dict(linhas[0])])
    assert (r["vistos"], r["created"]) == (0, 0)
    assert await _chaves(db, ProductLink, integ) == {("MLB77777", "V2")}
    assert await av.gravar_linhas_avulsas(integ.id, P.ML, [{**linhas[0], "sku_loja": "u-1"}]) == 0
    assert await _chaves(db, ListingVariation, integ) == {("MLB77777", "V2")}


async def test_excluir_de_novo_guarda_a_lista_e_restaurar_sem_nada_que_volte_recusa(
    db: AsyncSession, user: User
):
    integ = await _integ(db, user, P.ML)
    await _lista(db, integ, "MLB4")
    await _variacao(db, integ, "MLB4", "41")
    await _variacao(db, integ, "MLB4", "42")
    assert await _excluir(db, user, _chave(integ, "MLB4", "41")) is None
    await _variacao(db, integ, "MLB4", "41")  # uma leitura gravou no instante da exclusão
    assert await _excluir(db, user, _chave(integ, "MLB4", "42")) is None
    assert await _listas(db, integ) == {"MLB4"}, "a 41 voltou: a lista fica"
    # Sai de novo a 41, agora sem sobrar nada: a lista sai e a cópia dela fica na entrada de antes.
    assert await _excluir(db, user, _chave(integ, "MLB4", "41")) == lx.NOTA_SAIU_DE_NOVO
    assert await _listas(db, integ) == set()
    lixo = await _lixeira(db, integ)
    assert any(d["tabela"] == "listings" for d in lixo[("MLB4", "41")].dados)
    await _restaurar(db, user, lixo[("MLB4", "41")])
    assert await _listas(db, integ) == {"MLB4"}
    assert await _chaves(db, ListingVariation, integ) == {("MLB4", "41")}

    # Nada tem como voltar (o produto do vínculo foi apagado de vez): recusa e segue na lixeira.
    x = lixo[("MLB4", "42")]
    x.dados = [
        {
            "tabela": "product_links",
            "linha": {
                "id": str(uuid4()),
                "integration_id": str(integ.id),
                "external_id": "MLB4",
                "variation_id": "42",
                "product_id": str(uuid4()),
            },
        }
    ]
    await db.commit()
    with pytest.raises(HTTPException) as e:
        async with db.begin_nested():
            await lx.restaurar_um(db, user, str(x.id))
    assert (e.value.status_code, e.value.detail["message"]) == (409, lx.MOTIVO_NAO_VOLTOU)
    assert (await _lixeira(db, integ))[("MLB4", "42")].restaurado_em is None
