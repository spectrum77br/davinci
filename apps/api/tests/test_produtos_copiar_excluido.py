# ruff: noqa: F811 — fixtures importadas do teste da M-230
"""Produtos 2 › Copiar produto: código que só existe excluído (M-244, 02/12/2026).

"Criar mesmo assim": nenhum ou só excluído no cadastro, a cópia nasce com número novo e a linha
antiga do DaVinci com o código vira a dela numa gravação só (número e vínculo do cadastro novos,
ativa, dados da origem, sem custo manual, estoque, imagem e observações antigas); os anúncios
antigos ficam com o vínculo e com estoque virtual 0 desde o "enviando" (voltam se a cópia não
nascer); kit, Transferir e entrada de estoque não usam a linha até lá; a limpeza que parou termina
sozinha, uma vez só. Recusa com ativo ("Já existe a001.us.") ou inativo ("... (inativo)."). Prévia
sem tag confere no cadastro só as linhas inativas ou vazias. O Bling é sempre falso aqui (o
`FakeBling` da M-230) e nada é gravado no excluído."""

from __future__ import annotations

import copy
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import (
    BlingKitComponent,
    FlexAnuncioEstado,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    ProductLink,
)
from app.security.cipher import encrypt_json
from app.services import bling_kit_create, estoque_entrada, estoque_transferencia, estoque_virtual
from app.services import produto_copiar as svc
from app.services import produto_copiar_linha as linha_svc
from tests.test_produtos_copiar import (  # noqa: F401 — fixtures
    PREVIA,
    _copia,
    _copiar,
    _limpa,
    _msg,
    _produto_ativo,
    admin,
    bling,
    cenario,
    dono,
)

pytestmark = pytest.mark.asyncio

MSG_CONFERIR = "Não consegui conferir agora. Tente de novo."


# ── Semente ───────────────────────────────────────────────────────────────


async def _dono_id(db: AsyncSession):
    return (await _produto_ativo(db, "a001.cd")).user_id


async def _linha(
    db: AsyncSession, sku: str, *, situacao: str | None = "E", bid: int | None = None, **kw
) -> Product:
    """A linha antiga no DaVinci (o produto do excluído, com o que ele carregava)."""
    formato = kw.pop("formato", "S")
    campos = {
        "name": "Fone velho",
        "cost_price": Decimal("7"),
        "bling_cost_price": Decimal("6"),
        "price": Decimal("1"),
        "stock": 5,
        "reserved_stock": 1,
        "saldo_fisico": 6,
        "saldo_virtual_total": 5,
        "min_stock": 3,
        "category": "111",
        "image_url": "https://img/velha.jpg",
        "observation": "obs velha",
        "observation2": "obs2",
        **kw,
    }
    p = Product(
        user_id=await _dono_id(db),
        sku=sku,
        situacao=situacao,
        bling_product_id=bid,
        formato=formato,
        **campos,
    )
    db.add(p)
    await db.commit()
    await db.refresh(p)
    db.expunge(p)  # fora da sessão: o expire_all dos ajudantes não o apaga
    return p


async def _conta(db: AsyncSession, platform: IntegrationPlatform) -> Integration:
    integ = Integration(
        user_id=await _dono_id(db),
        platform=platform,
        name=f"{platform.value}-{uuid.uuid4().hex[:6]}",
        credentials=encrypt_json({"access_token": "x", "expires_at": 9999999999}),
        status="active",
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    db.expunge(integ)
    return integ


async def _vinculo(db: AsyncSession, produto: Product, integ: Integration, ext: str, **kw):
    link = ProductLink(
        user_id=produto.user_id,
        product_id=produto.id,
        integration_id=integ.id,
        platform=integ.platform,
        external_id=ext,
        external_sku=produto.sku,
        stock=kw.pop("stock", 3),
        last_sync_status=LinkSyncStatus.OK,
        **kw,
    )
    db.add(link)
    await db.commit()
    await db.refresh(link)
    db.expunge(link)
    return link


async def _get(db: AsyncSession, model, ident):
    db.expire_all()
    return await db.get(model, ident)


async def _linhas(db: AsyncSession, sku: str) -> list[Product]:
    db.expire_all()
    return list(
        (
            await db.execute(
                select(Product).where(func.lower(func.btrim(Product.sku)) == sku.lower())
            )
        )
        .scalars()
        .all()
    )


async def _anuncios_da(db: AsyncSession, produto_id) -> list[ProductLink]:
    db.expire_all()
    return list(
        (
            await db.execute(
                select(ProductLink)
                .where(ProductLink.product_id == produto_id)
                .order_by(ProductLink.platform, ProductLink.external_id)
            )
        )
        .scalars()
        .all()
    )


def _sem_tocar(bling, pid: int, antes: dict) -> None:
    """Nada gravado no excluído: o cadastro dele igual e nenhuma chamada com o número dele (a não
    ser consulta por código)."""
    assert bling.produtos[pid] == antes
    assert not [c for c in bling.chamadas if pid in c[1:]]
    assert str(pid) not in json.dumps(bling.posts)


# ── Item 1: só excluído = cria com número novo ───────────────────────────


async def test_so_excluido_cria_com_numero_novo_e_a_linha_antiga_vira_a_da_copia(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.add(880060, "a001.us", nome="Fone velho", situacao="E", custo=6.0)
    excluido = copy.deepcopy(bling.produtos[880060])
    linha = await _linha(db, "a001.us", situacao="E", bid=880060)
    cadastro = await _conta(db, IntegrationPlatform.BLING)
    shopee = await _conta(db, IntegrationPlatform.SHOPEE)
    vb = await _vinculo(db, linha, cadastro, "880060", stock=5)
    anuncio = await _vinculo(db, linha, shopee, "22499563693", variation_id="2196", stock=0)
    db.add(
        FlexAnuncioEstado(
            integration_id=shopee.id,
            external_id="22499563693",
            plataforma="shopee",
            desejado="ligado",
            observado="ligado",
        )
    )
    await db.commit()

    # Prévia sem tag: só a linha excluída = "livre", sem consultar.
    r = await client.post(PREVIA, json={"sku": "a001.cd"})
    us = next(t for t in r.json()["tags"] if t["tag"] == ".us")
    assert us == {"tag": ".us", "codigo": "a001.us", "situacao": "livre"}
    assert not any("a001.us" in str(c) for c in bling.chamadas)
    # Com tag: confere no cadastro (só E) e libera.
    r = await client.post(PREVIA, json={"sku": "a001.cd", "tag": ".us"})
    assert r.status_code == 200, r.text
    assert r.json()["codigo"] == "a001.us"

    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    assert r.json() == {"codigo": "a001.us", "pecas_criadas": [], "avisos": [], "prazo_min": 15}
    assert [b["codigo"] for b in bling.posts] == ["a001.us"]
    novo = max(bling.com_codigo("a001.us"))
    assert novo != 880060 and bling.produtos[novo]["situacao"] == "A"
    _sem_tocar(bling, 880060, excluido)

    # A linha antiga virou a da cópia (uma linha só, a mesma).
    linhas = await _linhas(db, "a001.us")
    assert [p.id for p in linhas] == [linha.id]
    p = linhas[0]
    assert (p.bling_product_id, p.situacao, p.formato) == (novo, "A", "S")
    assert p.name == "Uranyx Fone com fio UFF001" and p.category == "555"
    assert p.cost_price is None and p.bling_cost_price == Decimal("20")
    assert p.price == Decimal("99.9")
    assert (p.stock, p.reserved_stock, p.saldo_fisico, p.saldo_virtual_total) == (0, 0, None, None)
    assert (p.min_stock, p.image_url, p.observation, p.observation2) == (0, None, None, None)
    # Um vínculo do cadastro só, com o número novo.
    links = await _anuncios_da(db, linha.id)
    do_cadastro = [ln for ln in links if ln.platform == IntegrationPlatform.BLING]
    assert [(ln.id, ln.external_id, ln.stock) for ln in do_cadastro] == [(vb.id, str(novo), 0)]
    # O anúncio antigo: o mesmo vínculo, estoque virtual 0 ligado (não volta à venda).
    a = next(ln for ln in links if ln.platform == IntegrationPlatform.SHOPEE)
    assert (a.id, a.product_id, a.external_id, a.variation_id) == (
        anuncio.id,
        linha.id,
        "22499563693",
        "2196",
    )
    assert (a.estoque_virtual_ligado, a.estoque_virtual, a.estoque_virtual_por) == (
        True,
        0,
        admin.id,
    )
    assert estoque_virtual.limitar(1222, a) == 0
    # O Flex: nada mudou.
    flex = await _get(db, FlexAnuncioEstado, (shopee.id, "22499563693"))
    assert (flex.desejado, flex.observado, flex.aguardando_aprovacao) == ("ligado", "ligado", False)

    c = await _copia(db)
    assert c.estado == "pronta" and c.linhas_antigas == []
    passo = c.codigos[0]
    assert passo["numeros_antes"] == [880060] and passo["limpeza"] == "feita"
    assert passo["linha"]["id"] == str(linha.id)
    assert passo["linha"]["bling_product_id"] == 880060 and passo["linha"]["situacao"] == "E"
    assert passo["linha"]["cost_price"] == "7.0000" and passo["linha"]["stock"] == 5
    assert passo["vinculos"] == [
        {"id": str(anuncio.id), "ligado": False, "numero": None, "por": None, "em": None}
    ]


async def test_codigo_da_linha_como_esta_gravado(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    """Maiúscula conta: a cópia usa o código da linha antiga (uma linha só no DaVinci e no ERP)."""
    bling.add(880060, "A001.us", situacao="E")
    linha = await _linha(db, "A001.us", situacao="E", bid=880060)
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    assert r.json()["codigo"] == "A001.us"
    assert [b["codigo"] for b in bling.posts] == ["A001.us"]
    assert [p.id for p in await _linhas(db, "a001.us")] == [linha.id]
    assert (await _copia(db)).codigo == "A001.us"


# ── Item 2: recusa mesmo havendo excluído ────────────────────────────────


async def test_recusa_com_ativo_ou_inativo_mesmo_havendo_excluido(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.add(880060, "a001.us", situacao="E")
    bling.add(880061, "a001.us", situacao="A")
    for r in (
        await client.post(PREVIA, json={"sku": "a001.cd", "tag": ".us"}),
        await _copiar(client, "a001.cd", ".us"),
    ):
        assert (r.status_code, _msg(r)) == (409, "Já existe a001.us.")
    bling.produtos[880061]["situacao"] = "I"
    for r in (
        await client.post(PREVIA, json={"sku": "a001.cd", "tag": ".us"}),
        await _copiar(client, "a001.cd", ".us", chave="chave-inativo-001"),
    ):
        assert (r.status_code, _msg(r)) == (409, "Já existe a001.us (inativo).")
    bling.consulta_falha.add("a001.us")
    r = await _copiar(client, "a001.cd", ".us", chave="chave-erro-00001")
    assert (r.status_code, _msg(r)) == (409, MSG_CONFERIR)
    assert bling.posts == []


# ── Item 3: a linha do DaVinci ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("situacao", "bid", "esperado"),
    [
        ("E", None, None),  # excluída, sem número: é a do excluído
        ("E", 880099, None),  # excluída, com outro número
        ("A", 880060, None),  # o número dela veio como E
        ("I", 880060, None),
        (None, 880060, None),  # vazia, número E
        ("A", None, "Já existe a001.us."),  # sem número
        ("A", 880077, "Já existe a001.us."),
        ("I", 880077, "Já existe a001.us (inativo)."),
        (None, 880077, "Já existe a001.us."),  # vazia = A
        (None, None, "Já existe a001.us."),
    ],
)
async def test_linha_a_i_e_vazia_e_sem_numero(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, situacao, bid, esperado
):
    bling.add(880060, "a001.us", situacao="E")
    linha = await _linha(db, "a001.us", situacao=situacao, bid=bid)
    r = await _copiar(client, "a001.cd", ".us")
    if esperado:
        assert (r.status_code, _msg(r)) == (409, esperado)
        assert bling.posts == []
        p = (await _linhas(db, "a001.us"))[0]
        assert (p.situacao, p.bling_product_id, p.stock) == (situacao, bid, 5)
        return
    assert r.status_code == 200, r.text
    novo = max(bling.com_codigo("a001.us"))
    p = (await _linhas(db, "a001.us"))[0]
    assert (p.id, p.bling_product_id, p.situacao, p.stock) == (linha.id, novo, "A", 0)


# ── Item 4: peça do kit ──────────────────────────────────────────────────


async def test_peca_so_excluida_sera_criada_e_reaproveita_a_linha(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.add(880090, "dg002.cd", nome="Peça velha com outro nome", situacao="E")
    excluido = copy.deepcopy(bling.produtos[880090])
    linha = await _linha(db, "dg002.cd", situacao="E", bid=880090, name="Peça velha")
    r = await client.post(PREVIA, json={"sku": "dg002.pi+a001.pi", "tag": ".cd"})
    assert r.status_code == 200, r.text
    assert r.json()["pecas"][0] == {
        "hoje": "dg002.pi",
        "nova": "dg002.cd",
        "quantidade": 1,
        "existe": False,
    }
    assert r.json()["avisos"] == []  # sem o aviso de outro nome
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r.status_code == 200, r.text
    assert r.json()["pecas_criadas"] == ["dg002.cd"]
    assert bling.criados() == ["dg002.cd", "dg002.cd+a001.cd"]
    peca = max(bling.com_codigo("dg002.cd"))
    assert peca != 880090
    # O kit leva o número da criação, nunca o da linha.
    comps = bling.posts[1]["estrutura"]["componentes"]
    assert comps[0] == {"produto": {"id": peca}, "quantidade": 1.0}
    _sem_tocar(bling, 880090, excluido)
    p = (await _linhas(db, "dg002.cd"))[0]
    assert (p.id, p.bling_product_id, p.situacao, p.name) == (linha.id, peca, "A", "Celular DG002")


async def test_peca_so_inativa_recusa_e_gemea_ativa_vale_o_numero_da_consulta(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    # Só inativa (com excluída junto): recusa.
    bling.add(880090, "dg002.cd", situacao="E")
    bling.add(880091, "dg002.cd", situacao="I")
    r = await client.post(PREVIA, json={"sku": "dg002.pi+a001.pi", "tag": ".cd"})
    assert (r.status_code, _msg(r)) == (422, "dg002.cd está inativo.")
    # Gêmea ativa (só maiúscula) e a linha do DaVinci com o número do excluído: vale a ativa.
    del bling.produtos[880091]
    bling.add(880092, "DG002.CD", nome="Celular DG002", situacao="A", custo=301.0)
    linha = await _linha(db, "dg002.cd", situacao="E", bid=880090)
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r.status_code == 200, r.text
    assert r.json()["pecas_criadas"] == []
    assert bling.criados() == ["dg002.cd+a001.cd"]
    comps = bling.posts[0]["estrutura"]["componentes"]
    assert comps[0] == {"produto": {"id": 880092}, "quantidade": 1.0}
    # A linha da gêmea não é desta cópia: fica como estava.
    p = await _get(db, Product, linha.id)
    assert (p.bling_product_id, p.situacao, p.stock) == (880090, "E", 5)
    assert (await _copia(db)).codigos[0].get("linha") is None


async def test_kit_com_codigo_excluido_reaproveita_a_linha_do_kit(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    """Código com "+": o kit dg002.cd+a001.cd existiu e foi excluído; a peça dg002.cd é ativa."""
    bling.add(880050, "dg002.cd", nome="Celular DG002", custo=305.0)
    db.add(
        Product(
            user_id=await _dono_id(db),
            sku="dg002.cd",
            name="Celular DG002",
            situacao="A",
            formato="S",
            bling_product_id=880050,
        )
    )
    await db.commit()
    bling.add(880095, "dg002.cd+a001.cd", formato="E", situacao="E", componentes=[(880050, 1)])
    kit = await _linha(db, "dg002.cd+a001.cd", situacao="E", bid=880095, formato="E")
    shopee = await _conta(db, IntegrationPlatform.SHOPEE)
    anuncio = await _vinculo(db, kit, shopee, "kit-001")
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r.status_code == 200, r.text
    assert r.json()["codigo"] == "dg002.cd+a001.cd"
    novo = max(bling.com_codigo("dg002.cd+a001.cd"))
    assert novo != 880095 and bling.criados() == ["dg002.cd+a001.cd"]
    p = (await _linhas(db, "dg002.cd+a001.cd"))[0]
    assert (p.id, p.bling_product_id, p.situacao, p.formato) == (kit.id, novo, "A", "E")
    assert p.name == "Kit DG002 com fone"
    comps = (
        await db.execute(
            select(BlingKitComponent.component_bling_product_id).where(
                BlingKitComponent.kit_bling_product_id == novo
            )
        )
    ).scalars()
    assert sorted(comps) == [880001, 880050]
    a = await _get(db, ProductLink, anuncio.id)
    assert (a.product_id, a.estoque_virtual_ligado, a.estoque_virtual) == (kit.id, True, 0)


# ── Bling recusa / não nasceu: tudo volta ─────────────────────────────────


async def test_bling_recusa_os_anuncios_voltam_e_a_linha_fica_livre(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, make_user
):
    bling.add(880060, "a001.us", situacao="E")
    excluido = copy.deepcopy(bling.produtos[880060])
    linha = await _linha(db, "a001.us", situacao="E", bid=880060)
    shopee = await _conta(db, IntegrationPlatform.SHOPEE)
    outra_id = (await make_user()).id
    quando = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    anuncio = await _vinculo(
        db,
        linha,
        shopee,
        "item-1",
        estoque_virtual_ligado=True,
        estoque_virtual=5,
        estoque_virtual_por=outra_id,
        estoque_virtual_em=quando,
    )
    bling.post_falha["a001.us"] = ["recusa"]
    r = await _copiar(client, "a001.cd", ".us")
    assert (r.status_code, _msg(r)) == (409, "A cópia não foi criada. Tente de novo.")
    a = await _get(db, ProductLink, anuncio.id)
    assert (a.estoque_virtual_ligado, a.estoque_virtual, a.estoque_virtual_por) == (
        True,
        5,
        outra_id,
    )
    assert a.estoque_virtual_em == quando
    p = await _get(db, Product, linha.id)
    assert (p.bling_product_id, p.situacao, p.stock, p.name) == (880060, "E", 5, "Fone velho")
    c = await _copia(db)
    assert c.linhas_antigas == [] and c.codigos[0]["vinculos_estado"] == "restaurados"
    # A mesma chave manda de novo: nasce, a linha vira a da cópia e o anúncio vai a 0.
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    a = await _get(db, ProductLink, anuncio.id)
    assert (a.estoque_virtual_ligado, a.estoque_virtual) == (True, 0)
    assert (await _get(db, Product, linha.id)).situacao == "A"
    _sem_tocar(bling, 880060, excluido)


# ── Falha entre o Bling e a linha: termina sozinha, uma vez ──────────────


@pytest.mark.parametrize(
    "robo",
    [
        # sync_orchestrator._ler_bling: o 'E' reconferido acha o ativo pelo código, troca o
        # número, grava o estoque dele e revive a linha (reserva e saldos ficam como estavam).
        "sync_orchestrator",
        # refresh_bling_stock._reconcile_excluidos: linha A (ou vazia) cujo número veio como E;
        # cura só o número (nada é relido).
        "refresh_bling_stock",
    ],
)
async def test_falha_entre_o_bling_e_a_linha_termina_sozinha_uma_vez(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, monkeypatch, robo
):
    situacao = "E" if robo == "sync_orchestrator" else "A"
    bling.add(880060, "a001.us", situacao="E")
    linha = await _linha(db, "a001.us", situacao=situacao, bid=880060)
    original = linha_svc.reaproveitar
    vezes = {"n": 0}

    async def cai(*a, **kw):
        vezes["n"] += 1
        raise RuntimeError("o banco caiu no meio")

    monkeypatch.setattr(linha_svc, "reaproveitar", cai)
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text  # a cópia nasceu; a linha fica para o robô
    novo = max(bling.com_codigo("a001.us"))
    c = await _copia(db)
    assert c.linhas_antigas == [linha.id] and c.codigos[0]["limpeza"] == "pendente"
    assert any(f["oque"] == "linha" for f in c.falhas)
    p = await _get(db, Product, linha.id)
    assert (p.bling_product_id, p.situacao) == (880060, situacao)

    # Até lá, Transferir, entrada de estoque e kit não a usam — nem se o robô de estoque já
    # tiver trocado o número (achou o ativo pelo código), como cada robô faz de verdade.
    if robo == "sync_orchestrator":
        p.bling_product_id, p.situacao, p.stock = novo, "A", 7
    else:
        p.bling_product_id = novo
    await db.commit()
    db.expire_all()
    assert await estoque_transferencia.produtos_por_sku(db, {"a001.us"}) == {}
    with pytest.raises(estoque_entrada.EntradaInvalidaError):
        await estoque_entrada.produto_para_entrada(db, "a001.us")
    _ok, faltam = await bling_kit_create._resolve_component_bling_ids(db, ["a001.us"])
    assert faltam == ["a001.us"]

    # Com a cópia rodando (a trava do código), o robô não mexe.
    monkeypatch.setattr(linha_svc, "reaproveitar", original)
    trava = await _db.engine.connect()
    await trava.execute(text("SELECT pg_advisory_lock(hashtext('produto_copia:a001.us'))"))
    try:
        assert (await svc.terminar_limpezas())["ocupadas"] == 1
    finally:
        await trava.close()
    out = await svc.terminar_limpezas()
    assert out["limpas"] == 1
    p = await _get(db, Product, linha.id)
    assert (p.bling_product_id, p.situacao, p.name) == (novo, "A", "Uranyx Fone com fio UFF001")
    # Estoque e reserva 0 (nenhum robô relê reserva e saldos; a próxima leitura traz o do número
    # novo), sem custo manual nem imagem antigos.
    assert (p.stock, p.reserved_stock, p.saldo_fisico, p.saldo_virtual_total) == (0, 0, None, None)
    assert (p.cost_price, p.image_url) == (None, None)
    c = await _copia(db)
    assert c.linhas_antigas == [] and c.codigos[0]["limpeza"] == "feita"
    # Uma vez só: de novo, nada (nem 1 SELECT além do de pendência).
    async with _db.SessionLocal() as s:
        assert await svc.ha_limpeza_pendente(s) is False
    assert (await svc.terminar_limpezas())["limpas"] == 0
    db.expire_all()
    assert set(await estoque_transferencia.produtos_por_sku(db, {"a001.us"})) == {"a001.us"}
    assert vezes["n"] == 1


# ── Sem resposta: só o número novo é desta cópia ─────────────────────────


async def test_sem_resposta_nunca_adota_o_excluido(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.add(880060, "a001.us", situacao="E")
    linha = await _linha(db, "a001.us", situacao="E", bid=880060)
    shopee = await _conta(db, IntegrationPlatform.SHOPEE)
    anuncio = await _vinculo(db, linha, shopee, "item-1")
    bling.post_falha["a001.us"] = ["duvida_nao_criou"]
    r = await _copiar(client, "a001.cd", ".us")
    assert (r.status_code, _msg(r)) == (409, "A cópia ainda está sendo feita. Tente de novo.")
    c = await _copia(db)
    assert c.codigos[0]["estado"] == "enviando" and c.codigos[0]["numeros_antes"] == [880060]
    assert c.linhas_antigas == [linha.id]  # presa desde o "enviando"
    assert (await _get(db, ProductLink, anuncio.id)).estoque_virtual == 0
    # Alguém restaura o excluído no cadastro: não é desta cópia (estava na lista).
    bling.produtos[880060]["situacao"] = "A"
    c = await _copia(db)
    passos = copy.deepcopy(c.codigos)
    passos[0]["enviado_em"] = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    c.codigos = passos
    await db.commit()
    r = await _copiar(client, "a001.cd", ".us")
    assert (r.status_code, _msg(r)) == (409, "Já existe a001.us.")
    assert len(bling.posts) == 1
    p = await _get(db, Product, linha.id)
    assert p.bling_product_id == 880060  # nada adotado


async def test_sem_resposta_mas_criou_adota_o_numero_novo_e_limpa_a_linha(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.add(880060, "a001.us", situacao="E")
    linha = await _linha(db, "a001.us", situacao="E", bid=880060)
    bling.post_falha["a001.us"] = ["duvida_criou"]
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    novo = max(bling.com_codigo("a001.us"))
    assert novo != 880060 and len(bling.posts) == 1
    p = await _get(db, Product, linha.id)
    assert (p.bling_product_id, p.situacao, p.stock) == (novo, "A", 0)


async def test_sem_resposta_e_nao_nasceu_o_robo_volta_os_anuncios(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.add(880060, "a001.us", situacao="E")
    linha = await _linha(db, "a001.us", situacao="E", bid=880060)
    shopee = await _conta(db, IntegrationPlatform.SHOPEE)
    anuncio = await _vinculo(db, linha, shopee, "item-1")
    bling.post_falha["a001.us"] = ["duvida_nao_criou"]
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 409
    # Antes dos 3 minutos o robô espera.
    conexao = svc.Conexao(client=bling, user_id=None, integration_id=None)

    async def fabrica():
        return conexao

    assert (await svc.terminar_limpezas(fabrica))["voltaram"] == 0
    c = await _copia(db)
    passos = copy.deepcopy(c.codigos)
    passos[0]["enviado_em"] = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    c.codigos = passos
    await db.commit()
    out = await svc.terminar_limpezas(fabrica)
    assert out["voltaram"] == 1
    a = await _get(db, ProductLink, anuncio.id)
    assert (a.estoque_virtual_ligado, a.estoque_virtual) == (False, None)
    c = await _copia(db)
    assert c.linhas_antigas == [] and c.codigos[0]["estado"] == "falhou"
    # A mesma chave da tela manda de novo, uma vez, e nasce.
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    assert len(bling.posts) == 2 and len(bling.com_codigo("a001.us")) == 2  # o excluído + o novo
    assert (await _get(db, Product, linha.id)).situacao == "A"
    assert (await _get(db, ProductLink, anuncio.id)).estoque_virtual == 0


async def _voltou_e_surgiu(client: AsyncClient, db: AsyncSession, bling):
    """Mandado sem resposta, o robô deu como não nascida (os anúncios voltaram); depois o número
    novo aparece no cadastro (990777, fora da lista do "enviando")."""
    bling.add(880060, "a001.us", situacao="E")
    linha = await _linha(db, "a001.us", situacao="E", bid=880060)
    shopee = await _conta(db, IntegrationPlatform.SHOPEE)
    anuncio = await _vinculo(db, linha, shopee, "item-1")
    bling.post_falha["a001.us"] = ["duvida_nao_criou"]
    assert (await _copiar(client, "a001.cd", ".us")).status_code == 409
    conexao = svc.Conexao(client=bling, user_id=None, integration_id=None)

    async def fabrica():
        return conexao

    c = await _copia(db)
    passos = copy.deepcopy(c.codigos)
    passos[0]["enviado_em"] = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    c.codigos = passos
    await db.commit()
    assert (await svc.terminar_limpezas(fabrica))["voltaram"] == 1
    a = await _get(db, ProductLink, anuncio.id)
    assert (a.estoque_virtual_ligado, a.estoque_virtual) == (False, None)
    bling.add(990777, "a001.us", situacao="A")
    return linha, anuncio, fabrica


async def _linha_e_anuncio(db: AsyncSession, linha, anuncio) -> tuple:
    db.expire_all()
    p = await db.get(Product, linha.id)
    a = await db.get(ProductLink, anuncio.id)
    return (
        (p.bling_product_id, p.situacao, p.cost_price, p.image_url, p.stock),
        (a.estoque_virtual_ligado, a.estoque_virtual),
    )


async def test_voltou_e_surgiu_com_a_gravacao_unica_caindo_a_linha_fica_presa_e_o_robo_termina(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, monkeypatch
):
    linha, anuncio, fabrica = await _voltou_e_surgiu(client, db, bling)
    original = linha_svc.reaproveitar

    async def cai(*a, **kw):
        raise RuntimeError("o banco caiu no meio")

    monkeypatch.setattr(linha_svc, "reaproveitar", cai)
    # A mesma chave: adota o número novo; a gravação única cai.
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    assert len(bling.posts) == 1  # nada mandado de novo
    c = await _copia(db)
    passo = c.codigos[0]
    assert (passo["estado"], passo["bling_id"]) == ("ok", 990777)
    # A linha fica presa (o robô a vê) e os anúncios voltaram a 0 na adoção.
    assert c.linhas_antigas == [linha.id] and passo["limpeza"] == "pendente"
    assert passo["vinculos_estado"] == "zerados"
    assert await _linha_e_anuncio(db, linha, anuncio) == (
        (880060, "E", Decimal("7"), "https://img/velha.jpg", 5),
        (True, 0),
    )
    db.expire_all()
    assert await estoque_transferencia.produtos_por_sku(db, {"a001.us"}) == {}
    # O robô termina a limpeza, uma vez.
    monkeypatch.setattr(linha_svc, "reaproveitar", original)
    assert (await svc.terminar_limpezas(fabrica))["limpas"] == 1
    assert await _linha_e_anuncio(db, linha, anuncio) == ((990777, "A", None, None, 0), (True, 0))
    c = await _copia(db)
    assert c.linhas_antigas == [] and c.codigos[0]["limpeza"] == "feita"
    assert (await svc.terminar_limpezas(fabrica))["limpas"] == 0


async def test_voltou_e_surgiu_com_o_commit_da_gravacao_unica_caindo_os_anuncios_ficam_em_0(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, monkeypatch
):
    linha, anuncio, fabrica = await _voltou_e_surgiu(client, db, bling)
    original = svc._Execucao._gravar
    caiu = {"n": 0}

    async def gravar(self, s, **campos):
        if caiu["n"] == 0 and self.passos[0].get("limpeza") == "feita":
            caiu["n"] += 1
            raise RuntimeError("deadlock detected")
        return await original(self, s, **campos)

    monkeypatch.setattr(svc._Execucao, "_gravar", gravar)
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    assert caiu["n"] == 1
    c = await _copia(db)
    assert c.linhas_antigas == [linha.id] and c.codigos[0]["limpeza"] == "pendente"
    assert (await _linha_e_anuncio(db, linha, anuncio))[1] == (True, 0)
    assert (await svc.terminar_limpezas(fabrica))["limpas"] == 1
    assert await _linha_e_anuncio(db, linha, anuncio) == ((990777, "A", None, None, 0), (True, 0))


async def test_gravacao_unica_que_cai_nao_grava_os_anuncios_como_zerados(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, monkeypatch
):
    """Passo criado com a linha presa e os anúncios devolvidos (`restaurados`): a gravação única
    zera os anúncios na mesma transação; se ela cai, o passo volta ao que era — nunca fica gravado
    como "zerados" com os anúncios vendendo — e o robô termina depois."""
    linha, anuncio, fabrica = await _voltou_e_surgiu(client, db, bling)
    c = await _copia(db)
    passos = copy.deepcopy(c.codigos)
    passos[0].update(estado="ok", bling_id=990777, criado=True, duvida=False, limpeza="pendente")
    assert passos[0]["vinculos_estado"] == "restaurados"
    c.codigos = passos
    c.linhas_antigas = [linha.id]
    await db.commit()
    original = svc._Execucao._gravar
    caiu = {"n": 0}

    async def gravar(self, s, **campos):
        if caiu["n"] == 0 and self.passos[0].get("limpeza") == "feita":
            caiu["n"] += 1
            raise RuntimeError("deadlock detected")
        return await original(self, s, **campos)

    monkeypatch.setattr(svc._Execucao, "_gravar", gravar)
    assert (await svc.terminar_limpezas(fabrica))["limpas"] == 0
    c = await _copia(db)
    passo = c.codigos[0]
    assert (passo["limpeza"], passo["vinculos_estado"]) == ("pendente", "restaurados")
    assert c.linhas_antigas == [linha.id] and any(f["oque"] == "linha" for f in c.falhas)
    assert (await _linha_e_anuncio(db, linha, anuncio))[1] == (False, None)
    assert (await svc.terminar_limpezas(fabrica))["limpas"] == 1
    assert await _linha_e_anuncio(db, linha, anuncio) == ((990777, "A", None, None, 0), (True, 0))
    c = await _copia(db)
    assert c.codigos[0]["vinculos_estado"] == "zerados" and c.linhas_antigas == []


# ── Item 5: prévia sem tag ───────────────────────────────────────────────


async def test_previa_sem_tag_confere_so_inativa_ou_vazia_numa_consulta(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, monkeypatch
):
    # a001.us: linha vazia com o número do excluído → livre (conferido). a001.ra: inativa → já
    # existe (conferido). a001.ci/.pi/.sp: ativas → já existe, sem consultar.
    bling.add(880060, "a001.us", situacao="E")
    await _linha(db, "a001.us", situacao=None, bid=880060)

    def situacoes(r):
        return {t["tag"]: t["situacao"] for t in r.json()["tags"]}

    r = await client.post(PREVIA, json={"sku": "a001.cd"})
    assert r.status_code == 200, r.text
    assert situacoes(r) == {
        ".cd": "tag de hoje",
        ".ci": "já existe",
        ".pi": "já existe",
        ".ra": "já existe",
        ".sp": "já existe",
        ".us": "livre",
    }
    assert bling.chamadas == [("varios", ["a001.ra", "a001.us"])]
    # Sem a consulta de vários: um por um.
    bling.chamadas.clear()
    bling.varios_falha = True
    r = await client.post(PREVIA, json={"sku": "a001.cd"})
    assert situacoes(r)[".ra"] == "já existe" and situacoes(r)[".us"] == "livre"
    assert ("consulta", "a001.ra") in bling.chamadas and ("consulta", "a001.us") in bling.chamadas
    # Erro num código: aquele fica "livre" (a conferência com a tag decide).
    bling.consulta_falha.add("a001.ra")
    r = await client.post(PREVIA, json={"sku": "a001.cd"})
    assert situacoes(r)[".ra"] == "livre"
    # Sem resposta em 5 s: "livre".
    bling.consulta_falha.clear()
    bling.varios_falha = False
    bling.atraso = 1.0
    monkeypatch.setattr(linha_svc, "PREVIA_ESPERA_S", 0.2)
    r = await client.post(PREVIA, json={"sku": "a001.cd"})
    assert r.status_code == 200, r.text
    assert situacoes(r)[".ra"] == "livre" and situacoes(r)[".ci"] == "já existe"
    assert await _copia(db) is None and bling.posts == []


async def test_previa_confere_ate_6_codigos(db: AsyncSession, cenario, bling):
    dono_id = await _dono_id(db)
    codigos = {f".t{i}": f"z{i}.t{i}" for i in range(8)}
    db.add_all(
        Product(user_id=dono_id, sku=c, name=c, situacao="I", bling_product_id=None)
        for c in codigos.values()
    )
    await db.commit()

    async def cliente():
        return bling

    out = await linha_svc.situacao_das_tags(db, codigos, "z.cd", cliente)
    assert bling.chamadas == [("varios", sorted(codigos[t] for t in sorted(codigos)[:6]))]
    assert [out[t] for t in sorted(codigos)] == ["já existe"] * 6 + ["livre"] * 2


async def test_previa_sem_conexao_e_livre(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, monkeypatch
):
    async def sem(_session):
        return None

    monkeypatch.setattr(svc, "obter_conexao", sem)
    r = await client.post(PREVIA, json={"sku": "a001.cd"})
    assert r.status_code == 200, r.text
    assert {t["tag"]: t["situacao"] for t in r.json()["tags"]}[".ra"] == "livre"


async def test_previa_o_teto_de_5s_corta_so_a_consulta(
    db: AsyncSession, cenario, bling, monkeypatch
):
    """A ligação com o banco (obter o cliente) fica fora do teto: lenta, não é cortada no meio e a
    consulta ainda roda; a consulta lenta é cortada ("livre")."""
    import asyncio

    monkeypatch.setattr(linha_svc, "PREVIA_ESPERA_S", 0.1)
    dono_id = await _dono_id(db)
    db.add(Product(user_id=dono_id, sku="z1.ra", name="z1", situacao="I", bling_product_id=None))
    await db.commit()
    bling.add(880070, "z1.ra", situacao="I")

    async def cliente_lento():
        await asyncio.sleep(0.3)  # mais que o teto
        return bling

    out = await linha_svc.situacao_das_tags(db, {".ra": "z1.ra"}, "z1.cd", cliente_lento)
    assert out == {".ra": "já existe"} and bling.chamadas == [("varios", ["z1.ra"])]
    bling.atraso = 0.3
    out = await linha_svc.situacao_das_tags(db, {".ra": "z1.ra"}, "z1.cd", cliente_lento)
    assert out == {".ra": "livre"}


async def test_obter_conexao_blinda_a_renovacao_e_so_espelha_o_token(
    db: AsyncSession, dono, monkeypatch
):
    """O cliente da Cópia (prévia e envio): a renovação do token nunca é cortada pelo teto de quem
    espera (o cadastro troca o refresh token a cada renovação) e o token novo só é espelhado na
    integração desta sessão — gravado pelo próprio cliente numa sessão dele, nunca por um commit
    da sessão da tela. Sem chamar o cadastro."""
    import asyncio

    from sqlalchemy.orm.attributes import instance_state

    from app.security.cipher import decrypt_json
    from app.services.marketplaces.bling import BlingClient

    velhas = {"access_token": "velho", "refresh_token": "rt-velho", "expires_at": 1}
    integ = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform.BLING,
        name="bling-copiar",
        credentials=encrypt_json(velhas),
        status="active",
    )
    db.add(integ)
    await db.commit()
    passos: list[str] = []

    async def renovacao_lenta(self):
        passos.append("começou")
        await asyncio.sleep(0.2)
        passos.append("gravou")

    monkeypatch.setattr(BlingClient, "refresh", renovacao_lenta)
    conexao = await svc.obter_conexao(db)
    assert conexao is not None and conexao.integration_id == integ.id
    client = conexao.client
    assert isinstance(client, BlingClient) and client._integration_id == integ.id
    # Cortada a espera (o teto da prévia), a renovação segue até o fim.
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(client.refresh(), 0.05)
    await asyncio.sleep(0.3)
    assert passos == ["começou", "gravou"]
    # O token novo: espelhado na integração da sessão, sem marcá-la como alterada.
    novas = {"access_token": "novo", "refresh_token": "rt-novo", "expires_at": 2000000000}
    await client._on_refresh(novas)
    assert decrypt_json(integ.credentials) == novas
    assert not instance_state(integ).modified and integ not in db.dirty
    async with _db.SessionLocal() as outra:
        no_banco = await outra.get(Integration, integ.id)
        assert decrypt_json(no_banco.credentials) == velhas
