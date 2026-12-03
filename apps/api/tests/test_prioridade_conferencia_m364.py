"""M-364 (03/12/2026): a conferência do que as regras de prioridade mudariam nos pedidos.

GET /api/produto-regras/prioridade-regras/conferencia: só administrador e só leitura. O registro é
semeado como o robô da prioridade o grava (as tags sem o ponto). Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import io
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.main import app
from app.models import (
    BlingOrder,
    HistoricoAlteracao,
    PrioridadeRegraRegistro,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoPrioridadeRegra,
    ProdutoRegra,
    StoreInfo,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from app.services import prioridade_conferencia as conf

ROTA = "/api/produto-regras/prioridade-regras/conferencia"
SP = ZoneInfo("America/Sao_Paulo")
HOJE = date(2026, 12, 3)
MANHA, TARDE = "Seg a Sex 00:00–11:59", "Seg a Sex 12:00–23:59"
PERIODO_INVALIDO = {
    "code": "periodo_invalido",
    "message": "Período inválido. Escolha até 60 dias.",
}
ZERO = {"pedidos_vistos": 0, "pedidos_que_mudariam": 0, "itens_que_mudariam": 0, "mudancas": []}
TABELAS = ("prioridade_regras_registro", "produto_prioridade_regras")


def _em(quando: str) -> datetime:
    return datetime.fromisoformat(quando).replace(tzinfo=SP)


def _registro(bling_id: int, entrada: str | datetime, **campos) -> PrioridadeRegraRegistro:
    """Um dg054.ci que a conta de hoje deixa em .sp e a das regras em .ci."""
    return PrioridadeRegraRegistro(
        **{
            "bling_id": bling_id,
            "numero": str(bling_id)[-6:],
            "sku_base": "dg054",
            "sku": "dg054.ci",
            "quantidade": 1,
            "entrada_em": _em(entrada) if isinstance(entrada, str) else entrada,
            "tag_hoje": "sp",
            "tag_regras": "ci",
            "regra": TARDE,
            "visto_em": _em("2026-12-03T15:02:30"),
            **campos,
        }
    )


@pytest_asyncio.fixture
async def admin(db: AsyncSession, make_user, auth_as, monkeypatch):
    monkeypatch.setattr(conf, "hoje", lambda: HOJE)
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in (".cd", ".ci", ".ra", ".sp"))
    await db.commit()
    user = await make_user(role=UserRole.ADMIN)
    auth_as(user)
    return user


async def _semear(db: AsyncSession, *linhas) -> None:
    db.add_all(linhas)
    await db.commit()


async def _ler(client: AsyncClient, **filtros) -> dict:
    r = await client.get(ROTA, params=filtros)
    assert r.status_code == 200, r.text
    return r.json()


async def _excel(client: AsyncClient, **filtros):
    r = await client.get(ROTA, params={"formato": "xlsx", **filtros})
    assert r.status_code == 200, r.text
    return load_workbook(io.BytesIO(r.content)), r


def _valores(aba) -> list[tuple]:
    return list(aba.iter_rows(values_only=True))


def _pedidos(d: dict) -> list[str]:
    return [linha["pedido"] for linha in d["linhas"]]


async def _exemplo(db: AsyncSession, admin) -> None:
    """O EXEMPLO do pedido: dois dg054.ci de 03/12, das 10:15 e das 14:20. O segundo tem duas linhas
    em bling_orders e a loja dele repete (a arquivada)."""
    loja = {"user_id": admin.id, "bling_store_id": "9001"}
    await _semear(
        db,
        _registro(
            17000312001,
            "2026-12-03T10:15",
            tag_regras="sp",
            regra=MANHA,
            visto_em=_em("2026-12-03"),
        ),
        _registro(17000312002, "2026-12-03T14:20:59"),
        *(
            BlingOrder(
                bling_id=17000312002,
                numero="312002",
                numeroloja="2000018792949872",
                loja="9001",
                item_index=i,
                item_codigo=sku,
                nome_destinatario="Comprador Falso",
            )
            for i, sku in enumerate(("dg054.ci", "a003.ci"))
        ),
        StoreInfo(platform="ml", account_name="fiore", **loja),
        StoreInfo(platform="ml", account_name="velha", archived_at=datetime.now(UTC), **loja),
        ProdutoRegra(sku_base="dg054", prioridade_estoque="sp"),
        ProdutoPrioridadeRegra(sku_base="dg054", tipo="geral", tags=["ci"]),
        *(
            ProdutoPrioridadeRegra(
                sku_base="dg054",
                tipo="especifica",
                tags=[tag],
                dias=[0, 1, 2, 3, 4],
                hora_inicio=_em(f"2026-12-03T{das}").time(),
                hora_fim=_em(f"2026-12-03T{ate}").time(),
            )
            for tag, das, ate in (("ci", "12:00", "23:59"), ("sp", "00:00", "11:59"))
        ),
        # Só o 1º (geral sem 2º): fora da aba Regras.
        ProdutoRegra(sku_base="dg001", prioridade_estoque="sp"),
        ProdutoPrioridadeRegra(sku_base="dg001", tipo="geral", tags=["sp"]),
    )


# ================================================================ quem vê e a rota


@pytest.mark.asyncio
async def test_so_administrador(client, auth_as, admin, make_user):
    auth_as(await make_user(permissions={"tabela_precos_produtos": {"view": True, "edit": True}}))
    for formato in ("json", "xlsx"):
        assert (await client.get(ROTA, params={"formato": formato})).status_code == 403


@pytest.mark.asyncio
async def test_administrador_abre_no_navegador_e_nao_cai_na_rota_do_sku(client, make_user):
    """Só com o cookie da sessão, como um endereço aberto no navegador; e antes do {sku}."""
    caminhos = [getattr(r, "path", "") for r in app.routes]
    assert caminhos.index(ROTA) < caminhos.index("/api/produto-regras/{sku}")
    assert (await client.get(ROTA)).status_code == 401
    user = await make_user(role=UserRole.ADMIN)
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    d = await _ler(client)
    assert "linhas" in d and "sku_base" not in d
    assert (await client.get(ROTA, params={"formato": "xlsx"})).status_code == 200


# ================================================================ o exemplo


@pytest.mark.asyncio
async def test_exemplo_do_pedido(client, db, admin):
    await _exemplo(db, admin)
    d = await _ler(client)
    dia = {
        "pedidos_vistos": 2,
        "pedidos_que_mudariam": 1,
        "itens_que_mudariam": 1,
        "mudancas": [{"mudanca": ".sp → .ci", "itens": 1, "unidades": 1}],
    }
    das_14h20 = {
        "entrada": "03/12/2026 14:20",
        "pedido": "312002",
        "pedido_marketplace": "2000018792949872",
        "plataforma": "Mercado Livre",
        "conta": "fiore",
        "produto": "dg054.ci",
        "qtd": 1,
        "hoje": ".sp",
        "com_regras": ".ci",
        "regra": TARDE,
    }
    regras = await client.get("/api/produto-regras/dg054.sp/prioridade-regras")
    assert d == {
        "modo": regras.json()["modo"],
        "periodo": {"de": "2026-11-27", "ate": "2026-12-03"},
        "entrada_mais_antiga": "03/12/2026 10:15",
        "ultimo_visto_em": "03/12/2026 15:02",
        "resumo": dia,
        "dias": [{"dia": "2026-12-03", **dia}],
        "total": 1,
        "linhas": [das_14h20],
    }
    assert list(d["linhas"][0]) == list(conf.COLUNAS)  # na ordem do pedido
    assert "Comprador" not in str(d)
    # Com so_mudanca desligado aparece a das 10:15; o pedido não está em bling_orders: "—".
    todas = await _ler(client, so_mudanca=False)
    assert (todas["resumo"], todas["total"]) == (dia, 2)
    assert todas["linhas"] == [
        das_14h20,
        {
            "entrada": "03/12/2026 10:15",
            "pedido": "312001",
            "pedido_marketplace": "—",
            "plataforma": "—",
            "conta": "—",
            "produto": "dg054.ci",
            "qtd": 1,
            "hoje": ".sp",
            "com_regras": ".sp",
            "regra": MANHA,
        },
    ]


@pytest.mark.asyncio
async def test_excel(client, db, admin):
    await _exemplo(db, admin)
    wb, r = await _excel(client)
    assert r.headers["content-disposition"] == (
        'attachment; filename="conferencia-prioridade-2026-12-03.xlsx"'
    )
    assert wb.sheetnames == ["Resumo", "Pedidos", "Regras"]
    assert _valores(wb["Resumo"]) == [
        ("Dia", "Pedidos vistos", "Pedidos que mudariam", "Itens que mudariam", "Mudanças"),
        (datetime(2026, 12, 3), 2, 1, 1, ".sp → .ci: 1 item, 1 un."),
        ("Total", 2, 1, 1, ".sp → .ci: 1 item, 1 un."),
    ]
    cabecalho, linha = _valores(wb["Pedidos"])
    assert " | ".join(cabecalho) == (
        "Entrada | Pedido | Pedido Marketplace | Plataforma | Conta | Produto | Qtd | Hoje | "
        "Com as regras | Regra"
    )
    assert linha == (
        datetime(2026, 12, 3, 14, 20),  # data de verdade, escrita dd/mm/aaaa hh:mm
        "312002",
        "2000018792949872",
        "Mercado Livre",
        "fiore",
        "dg054.ci",
        1,
        ".sp",
        ".ci",
        TARDE,
    )
    assert wb["Pedidos"]["A2"].number_format == "DD/MM/YYYY HH:MM"
    assert _valores(wb["Regras"]) == [
        ("Código", "Geral", "Específicas"),
        ("dg054", "1º .sp · 2º .ci", f"{MANHA} .sp; {TARDE} .ci"),
    ]
    # Os mesmos filtros; a aba Regras é de todos os números.
    wb, _ = await _excel(client, so_mudanca=False)
    assert len(_valores(wb["Pedidos"])) == 3
    wb, _ = await _excel(client, produto="a019")
    assert [len(_valores(aba)) for aba in wb] == [1, 1, 2]


@pytest.mark.asyncio
async def test_sem_registro_e_sem_as_tabelas(client, db, admin):
    vazio = {
        "modo": "desligado",
        "periodo": {"de": "2026-11-27", "ate": "2026-12-03"},
        "entrada_mais_antiga": None,
        "ultimo_visto_em": None,
        "resumo": ZERO,
        "dias": [],
        "total": 0,
        "linhas": [],
    }

    async def conferir_vazio():
        assert await _ler(client) == vazio
        wb, _ = await _excel(client)
        assert [len(_valores(aba)) for aba in wb] == [1, 1, 1]

    await conferir_vazio()
    try:
        for t in TABELAS:
            await db.execute(text(f"ALTER TABLE {t} RENAME TO {t}_fora"))
        await db.commit()
        await conferir_vazio()
    finally:
        await db.rollback()
        for t in TABELAS:
            await db.execute(text(f"ALTER TABLE IF EXISTS {t}_fora RENAME TO {t}"))
        await db.commit()


@pytest.mark.asyncio
async def test_modo_e_o_do_get_das_regras(client, admin, monkeypatch):
    """Com a chave do robô (M-360) em qualquer valor, e também antes de ela existir no código."""
    for valor in ("desligado", "observar", "ativo"):
        monkeypatch.setitem(get_settings().__dict__, "prioridade_regras_modo", valor)
        regras = await client.get("/api/produto-regras/dg054.sp/prioridade-regras")
        assert (await _ler(client))["modo"] == regras.json()["modo"], valor


# ================================================================ os filtros


@pytest.mark.asyncio
async def test_o_dia_e_o_de_sao_paulo(client, db, admin):
    """23:59 de 03/12 já é 04/12 em UTC; 00:00 de 03/12 ainda é 03:00 de UTC."""
    await _semear(
        db,
        _registro(1, "2026-12-02T23:59:59"),
        _registro(2, "2026-12-03T00:00:00"),
        _registro(3, "2026-12-03T23:59:59"),
        _registro(4, "2026-12-04T00:00:00"),
    )
    d = await _ler(client, de="2026-12-03", ate="2026-12-03")
    assert [linha["entrada"] for linha in d["linhas"]] == ["03/12/2026 23:59", "03/12/2026 00:00"]
    assert [(x["dia"], x["pedidos_vistos"]) for x in d["dias"]] == [("2026-12-03", 2)]
    assert d["entrada_mais_antiga"] == "02/12/2026 23:59"  # a do registro inteiro
    # Do mais novo ao mais antigo.
    d = await _ler(client, de="2026-12-02", ate="2026-12-04")
    assert [(x["dia"], x["pedidos_vistos"]) for x in d["dias"]] == [
        ("2026-12-04", 1),
        ("2026-12-03", 2),
        ("2026-12-02", 1),
    ]
    assert d["resumo"]["pedidos_vistos"] == 4


@pytest.mark.asyncio
async def test_periodo(client, admin):
    async def periodo(**filtros) -> tuple[str, str]:
        return tuple((await _ler(client, **filtros))["periodo"].values())

    assert await periodo() == ("2026-11-27", "2026-12-03")
    assert await periodo(de="2026-12-01") == ("2026-12-01", "2026-12-03")
    assert await periodo(ate="2026-11-30") == ("2026-11-24", "2026-11-30")
    assert await periodo(de="2026-10-05", ate="2026-12-03") == ("2026-10-05", "2026-12-03")  # 60
    for filtros in (
        {"de": "2026-10-04", "ate": "2026-12-03"},  # 61 dias
        {"de": "2026-12-03", "ate": "2026-12-02"},
        {"de": "2026-12-04"},  # amanhã, sem fim
        {"de": "03/12/2026"},
        {"ate": "2026-02-30"},
        {"ate": "20261203"},
        {"ate": "0001-01-02"},
    ):
        for formato in ("json", "xlsx"):
            r = await client.get(ROTA, params={"formato": formato, **filtros})
            assert (r.status_code, r.json()) == (400, {"detail": PERIODO_INVALIDO}), filtros


@pytest.mark.asyncio
async def test_produto_com_e_sem_a_tag_kit_e_pedido_de_dois_produtos(client, db, admin):
    kit = {"sku_base": "dg054+a003", "sku": "dg054.ci+a003.ci", "quantidade": 3}
    await _semear(
        db,
        _registro(1, "2026-12-03T14:20"),
        _registro(1, "2026-12-03T14:20", sku_base="a019", sku="a019.ci", quantidade=2),
        _registro(2, "2026-12-03T14:30", **kit),
        _registro(3, "2026-12-03T14:40", sku_base="a019", sku="a019.sp", tag_regras="ra"),
    )
    d = await _ler(client)
    # Pedidos são contados uma vez; as mudanças, da maior para a menor.
    assert d["resumo"] == {
        "pedidos_vistos": 3,
        "pedidos_que_mudariam": 3,
        "itens_que_mudariam": 4,
        "mudancas": [
            {"mudanca": ".sp → .ci", "itens": 3, "unidades": 6},
            {"mudanca": ".sp → .ra", "itens": 1, "unidades": 1},
        ],
    }
    # ".us" não está na lista de Cadastros; o robô tira a tag mesmo assim.
    for produto in ("dg054", "dg054.sp", "DG054.CI", " dg054.cd ", "dg054.us"):
        d = await _ler(client, produto=produto)
        assert (_pedidos(d), d["resumo"]["pedidos_vistos"], d["total"]) == (["1"], 1, 1), produto
    for endereco in ("dg054%2Ba003", "dg054+a003", "dg054.sp+a003.sp", "dg054.ci%20%2B%20a003.ci"):
        d = (await client.get(f"{ROTA}?produto={endereco}")).json()
        assert [linha["produto"] for linha in d["linhas"]] == ["dg054.ci+a003.ci"], endereco
    assert (await _ler(client, produto="dg05"))["resumo"] == ZERO


@pytest.mark.asyncio
async def test_linha_incompleta_e_as_tags_do_robo(client, db, admin):
    """Tag vazia: o pedido foi visto, mas não é mudança. Duas tags do mesmo número: ".sp, .ci"."""
    await _semear(
        db,
        _registro(1, "2026-12-03T10:00", tag_hoje=None, tag_regras=None, regra=None, numero=None),
        _registro(2, "2026-12-03T11:00", tag_regras=None),
        _registro(3, "2026-12-03T12:00", tag_hoje=""),
        _registro(4, "2026-12-03T13:00", tag_hoje="sp, ci", tag_regras=".ci"),
    )
    d = await _ler(client)
    assert d["resumo"] == {
        "pedidos_vistos": 4,
        "pedidos_que_mudariam": 1,
        "itens_que_mudariam": 1,
        "mudancas": [{"mudanca": ".sp, .ci → .ci", "itens": 1, "unidades": 1}],
    }
    assert _pedidos(d) == ["4"]
    d = await _ler(client, so_mudanca=False)
    assert [(x["pedido"], x["hoje"], x["com_regras"], x["regra"]) for x in d["linhas"]] == [
        ("4", ".sp, .ci", ".ci", TARDE),
        ("3", "—", ".ci", TARDE),
        ("2", ".sp", "—", TARDE),
        ("—", "—", "—", "—"),
    ]


@pytest.mark.asyncio
async def test_paginas_de_500(client, db, admin):
    inicio = _em("2026-12-03T08:00")
    await _semear(db, *(_registro(i, inicio + timedelta(seconds=i)) for i in range(1, 502)))
    primeira, segunda = await _ler(client), await _ler(client, pagina=2)
    assert _pedidos(primeira) == [str(i) for i in range(501, 1, -1)]
    assert _pedidos(segunda) == ["1"]
    assert primeira["total"] == segunda["total"] == 501
    assert (await _ler(client, pagina=3))["linhas"] == []
    wb, _ = await _excel(client)
    assert len(_valores(wb["Pedidos"])) == 502


# ================================================================ nada gravado


@pytest.mark.asyncio
async def test_nada_gravado(client, db, admin, monkeypatch):
    await _exemplo(db, admin)
    tabelas = (
        *TABELAS,
        "produto_regras",
        "bling_orders",
        HistoricoAlteracao.__tablename__,
        "alerts",
    )

    async def retrato() -> list:
        return [
            (await db.execute(text(f"SELECT t::text FROM {t} t ORDER BY 1"))).scalars().all()  # noqa: S608
            for t in tabelas
        ]

    antes = await retrato()
    await _ler(client, so_mudanca=False)
    await _excel(client)
    assert await retrato() == antes

    # E o banco recusaria: a transação da rota é somente-leitura.
    async def gravar(session, *_a, **_k):
        await session.execute(text("DELETE FROM prioridade_regras_registro"))

    monkeypatch.setattr(conf, "conferir", gravar)
    with pytest.raises(DBAPIError, match="read-only"):
        await client.get(ROTA)
