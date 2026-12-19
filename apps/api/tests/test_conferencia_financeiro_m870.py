"""M-870 e M-872 (14/12/2026): o Financeiro da Estoque › Conferência, no servidor.

Cada armazém (tag de envio) tem um valor de envio; o Lançar gera UMA conta a pagar por armazém
(pedidos conferidos × valor de envio, do fornecedor da Tag de envio) e guarda cada armazém × pedido
como pago. O ERP é o de verdade, com a mesma cena da M-633 (tests/test_estoque_conferencia_m633.py):
dia 1 → .ci 350100; .pi 350100 e 350101; dia 2 → .pi 350102. Nada chama o Bling.
"""
# ruff: noqa: S608, F811, I001  (schema de teste; `cena` e `erp` são fixtures importadas)

from __future__ import annotations

import importlib.util
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, func, select, text

from app.historico import sql as hsql
from app.models import (
    Base,
    Company,
    ConferenciaPagamento,
    ConfiguracaoSegura,
    ProdutoCadastro,
    ProdutoTagFornecedor,
    UserRole,
)
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.services import conferencia_financeiro as cfin
from tests.test_estoque_conferencia_m633 import DIA3, _cena_m633
from tests.test_estoque_movimentacao import DIA, DIA2, SO_NO_ERP, VER
from tests.test_estoque_movimentacao import cena, erp  # noqa: F401 (fixtures)
from tests import financeiro_categoria_apoio as cat_apoio

pytestmark = pytest.mark.asyncio

CONF = "/api/estoque/conferencia"
FIN = f"{CONF}/financeiro"
PERIODO = {"de": DIA, "ate": DIA3}


@pytest.fixture
async def pronto(db, erp, cena):
    """A cena da M-633 + o fornecedor de .ci ("mega") e de .pi ("Armazém Piauí")."""
    await _cena_m633(db, erp, cena)
    # A regra é uma linha de `configuracoes_seguras`, que a limpeza entre os testes não apaga.
    await db.execute(delete(ConfiguracaoSegura).where(ConfiguracaoSegura.chave == cfin.CHAVE_REGRA))
    forn = {
        ".ci": FinanceiroAgente(papel="fornecedor", nome="mega"),
        ".pi": FinanceiroAgente(papel="fornecedor", nome="Armazém Piauí"),
    }
    db.add_all(forn.values())
    await db.flush()
    tags = dict(
        (
            await db.execute(
                select(ProdutoCadastro.nome, ProdutoCadastro.id).where(
                    ProdutoCadastro.nome.in_(forn)
                )
            )
        ).all()
    )
    db.add_all(
        ProdutoTagFornecedor(produto_cadastro_id=tags[t], fornecedor_id=a.id)
        for t, a in forn.items()
    )
    await db.commit()
    return {t: a.id for t, a in forn.items()}


@pytest.fixture
async def sem_tabela(db):
    """O banco antes da migration 0647: a tabela sai do caminho e volta no fim."""
    tabela = f'"{Base.metadata.schema}".conferencia_pagamentos'
    await db.execute(text(f"ALTER TABLE {tabela} RENAME TO conferencia_pagamentos_fora"))
    await db.commit()
    yield
    await db.rollback()
    await db.execute(text(f"ALTER TABLE {tabela}_fora RENAME TO conferencia_pagamentos"))
    await db.commit()


async def _dias(client) -> dict[str, dict]:
    r = await client.get(CONF, params=PERIODO)
    assert r.status_code == 200, r.text
    return {d["data"]: d for d in r.json()["dias"]}


async def _contas(db) -> list[FinanceiroConta]:
    q = select(FinanceiroConta).order_by(FinanceiroConta.observacao)
    return list((await db.execute(q)).scalars().all())


async def _regra(client, valores: dict) -> dict:
    r = await client.put(f"{FIN}/regra", json={"valores_envio": valores})
    assert r.status_code == 200, r.text
    return r.json()["valores_envio"]


# ================================================================ a regra


async def test_regra_grava_por_cima_tira_e_recusa(client, auth_as, db, pronto, cena):
    auth_as(cena.admin)
    assert (await client.get(f"{FIN}/regra")).json() == {"valores_envio": {}}
    assert await _regra(client, {".pi": 4.5, ".ci": "3,20"}) == {".ci": 3.2, ".pi": 4.5}
    # Só o mandado muda; null (ou vazio) tira o do armazém.
    assert await _regra(client, {".cd": 7}) == {".cd": 7.0, ".ci": 3.2, ".pi": 4.5}
    assert await _regra(client, {".ci": None, ".cd": ""}) == {".pi": 4.5}
    assert (await client.get(f"{FIN}/regra")).json() == {"valores_envio": {".pi": 4.5}}
    # M-1105: a regra mora na Regra de lançamento (a junção "conferencia"); a linha de antes em
    # `configuracoes_seguras` não é mais escrita.
    row = await db.get(FinanceiroJuncao, "conferencia", populate_existing=True)
    assert (row.regra, row.atualizado_por) == ({".pi": 4.5}, "harry potter")
    assert (row.nome, row.empresa_origem) == ("Conferência", "tag")
    assert await db.get(ConfiguracaoSegura, cfin.CHAVE_REGRA) is None
    assert cfin.CHAVE_REGRA == "financeiro_regras:conferencia"
    for ruim in (0, -1, 1.234, "abc", True, 100000):
        r = await client.put(f"{FIN}/regra", json={"valores_envio": {".pi": ruim}})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "valor_envio", ruim
    assert (await client.get(f"{FIN}/regra")).json() == {"valores_envio": {".pi": 4.5}}


async def test_so_administrador(client, auth_as, make_user, pronto):
    auth_as(await make_user(role=UserRole.USER, permissions=VER))
    corpo = {**PERIODO, "dias": [DIA]}
    for metodo, rota, json in (
        ("get", f"{FIN}/regra", None),
        ("put", f"{FIN}/regra", {"valores_envio": {".pi": 1}}),
        ("post", f"{FIN}/previa", corpo),
        ("post", f"{FIN}/lancar", {**corpo, "vencimento": "2026-12-20"}),
    ):
        r = await client.request(metodo, rota, json=json)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only", rota


# ================================================================ a prévia


async def test_previa_um_armazem_por_linha_so_o_que_falta_pagar(client, auth_as, pronto, cena):
    auth_as(cena.admin)
    await _regra(client, {".pi": 4.5})
    r = await client.post(f"{FIN}/previa", json={**PERIODO, "dias": [DIA, DIA2, DIA3]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["dias"] == [DIA, DIA2, DIA3] and corpo["disponivel"] is True
    assert corpo["armazens"] == [
        {
            "tag": ".ci",
            "fornecedor_id": str(pronto[".ci"]),
            "fornecedor": "mega",
            "quantidade": 1,
            "valor_envio": None,
            "valor": None,
        },
        {
            "tag": ".pi",
            "fornecedor_id": str(pronto[".pi"]),
            "fornecedor": "Armazém Piauí",
            "quantidade": 3,
            "valor_envio": 4.5,
            "valor": 13.5,
        },
    ]
    assert corpo["pedidos"] == 4 and corpo["valores_envio"] == {".pi": 4.5}
    # Só o dia 2; só um armazém (`tags`); dia fora do período; sem dia.
    r = await client.post(f"{FIN}/previa", json={**PERIODO, "dias": [DIA2]})
    assert [(a["tag"], a["quantidade"]) for a in r.json()["armazens"]] == [(".pi", 1)]
    r = await client.post(f"{FIN}/previa", json={**PERIODO, "dias": [DIA], "tags": [".ci"]})
    assert [(a["tag"], a["quantidade"]) for a in r.json()["armazens"]] == [(".ci", 1)]
    for dias in ([], ["2026-11-30"], ["ontem"]):
        r = await client.post(f"{FIN}/previa", json={**PERIODO, "dias": dias})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "dias", dias


# ================================================================ o lançamento


async def test_lancar_recusa_sem_fornecedor_sem_valor_e_nada_grava(
    client,
    auth_as,
    db,
    pronto,
    cena,
):
    auth_as(cena.admin)
    corpo = {**PERIODO, "dias": [DIA, DIA2], "vencimento": "2026-12-20"}
    r = await client.post(f"{FIN}/lancar", json=corpo)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sem_valor_envio"
    assert r.json()["detail"]["message"] == "Falta o valor de envio de .ci e .pi."
    await _regra(client, {".pi": 4.5, ".ci": 3})
    # O fornecedor da .ci sai da Tag de envio.
    await db.execute(
        text(
            f'DELETE FROM "{Base.metadata.schema}".produto_tag_fornecedores'
            " WHERE fornecedor_id = :f"
        ),
        {"f": pronto[".ci"]},
    )
    await db.commit()
    r = await client.post(f"{FIN}/lancar", json=corpo)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sem_fornecedor"
    assert r.json()["detail"]["message"].startswith(
        "Falta o fornecedor de .ci: escolha em Cadastros"
    )
    for ruim in ({**corpo, "vencimento": ""}, {**corpo, "vencimento": "20/12"}):
        r = await client.post(f"{FIN}/lancar", json=ruim)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "vencimento"
    r = await client.post(f"{FIN}/lancar", json={**corpo, "valores_envio": {".pi": -1}})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "valor_envio"
    assert await _contas(db) == []
    assert (await db.execute(select(func.count()).select_from(ConferenciaPagamento))).scalar() == 0


async def test_lancar_uma_conta_por_armazem_e_os_dias_recebem_a_data(
    client,
    auth_as,
    db,
    pronto,
    cena,
):
    auth_as(cena.admin)
    await _regra(client, {".pi": 4.5, ".ci": 3})
    hoje = cfin.hoje().isoformat()
    antes = await _dias(client)
    assert all(d["financeiro"] == {} and d["lancado"] is None for d in antes.values())

    # A janela mostrou outra quantidade (alguém conferiu mais um pedido): recusa, nada grava.
    corpo = {**PERIODO, "dias": [DIA, DIA2, DIA3], "vencimento": "2026-12-20"}
    r = await client.post(f"{FIN}/lancar", json={**corpo, "quantidades": {".ci": 1, ".pi": 2}})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "mudou"
    assert await _contas(db) == []

    r = await client.post(
        f"{FIN}/lancar",
        json={**corpo, "quantidades": {".ci": 1, ".pi": 3}, "valores_envio": {".ci": "3,10"}},
    )
    assert r.status_code == 200, r.text
    saida = r.json()
    assert (saida["lancado_em"], saida["vencimento"], saida["pedidos"]) == (hoje, "2026-12-20", 4)
    assert [
        (c["tag"], c["fornecedor"], c["quantidade"], c["valor_envio"], c["valor"])
        for c in saida["contas"]
    ] == [
        (".ci", "mega", 1, 3.1, 3.1),  # o valor da janela vale por cima da regra, só agora
        (".pi", "Armazém Piauí", 3, 4.5, 13.5),
    ]
    contas = await _contas(db)
    assert [
        (c.tipo, c.agente_id, c.valor, c.vencimento.isoformat(), c.origem, c.observacao)
        for c in contas
    ] == [
        (
            "pagar",
            pronto[".ci"],
            Decimal("3.10"),
            "2026-12-20",
            "conferencia",
            "Conferência 01/12 a 03/12 · .ci · 1 pedido",
        ),
        (
            "pagar",
            pronto[".pi"],
            Decimal("13.50"),
            "2026-12-20",
            "conferencia",
            "Conferência 01/12 a 03/12 · .pi · 3 pedidos",
        ),
    ]
    assert all(
        (c.emissao.isoformat(), c.parcela_tipo, c.centro_custo_id, c.created_by)
        == (hoje, "so_conta", None, cena.admin.id)
        for c in contas
    )
    assert (await client.get(f"{FIN}/regra")).json() == {"valores_envio": {".ci": 3.0, ".pi": 4.5}}
    pagos = (
        await db.execute(
            select(
                ConferenciaPagamento.tag,
                ConferenciaPagamento.pedido_numero,
                ConferenciaPagamento.dia,
                ConferenciaPagamento.financeiro_conta_id,
                ConferenciaPagamento.user_id,
            ).order_by(ConferenciaPagamento.tag, ConferenciaPagamento.pedido_numero)
        )
    ).all()
    ci, pi = contas[0].id, contas[1].id
    assert [(t, n, d.isoformat(), c, u) for t, n, d, c, u in pagos] == [
        (".ci", "350100", DIA, ci, cena.admin.id),
        (".pi", "350100", DIA, pi, cena.admin.id),
        (".pi", "350101", DIA, pi, cena.admin.id),
        (".pi", "350102", DIA2, pi, cena.admin.id),
    ]

    # A Conferência: os dias com pedido mostram a data; o dia 3 (sem pedido) não.
    dias = await _dias(client)
    assert (dias[DIA]["financeiro"], dias[DIA]["lancado"], dias[DIA]["lancados"]) == (
        {".ci": hoje, ".pi": hoje},
        hoje,
        [hoje],
    )
    assert (dias[DIA2]["financeiro"], dias[DIA2]["lancado"]) == ({".pi": hoje}, hoje)
    assert (dias[DIA3]["financeiro"], dias[DIA3]["lancado"], dias[DIA3]["lancados"]) == (
        {},
        None,
        [],
    )
    # Os pedidos de cada dia não mudam.
    assert {d: x["pedidos"] for d, x in dias.items()} == {d: x["pedidos"] for d, x in antes.items()}

    # A Movimentação (M-872): a data nas linhas com pedido conferido pago; "—" (null) nas outras.
    r = await client.get("/api/estoque/movimentacao", params=PERIODO)
    linhas = {x["sku"]: x for x in r.json()["data"]}
    assert {
        s: (x["financeiro"], x["financeiro_datas"], x["financeiro_pagos"])
        for s, x in linhas.items()
    } == {
        "a001.ci": (hoje, [hoje], 1),
        "a001.pi": (hoje, [hoje], 3),
        "a002.pi": (hoje, [hoje], 1),
        "b009.pi": (None, [], 0),
        "z2825": (None, [], 0),  # conferido, mas sem armazém: a Conferência não paga
        **dict.fromkeys(SO_NO_ERP, (None, [], 0)),  # 17/12/2026: só no ERP, sem pedido
    }

    # De novo: nada a pagar (ninguém paga duas vezes), nenhuma conta a mais.
    r = await client.post(f"{FIN}/lancar", json=corpo)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_pago"
    r = await client.post(f"{FIN}/previa", json={**PERIODO, "dias": [DIA, DIA2]})
    assert r.json()["armazens"] == [] and r.json()["pedidos"] == 0
    assert len(await _contas(db)) == 2


async def test_lancar_um_dia_so_e_o_periodo_seguinte_nao_paga_de_novo(
    client,
    auth_as,
    db,
    pronto,
    cena,
):
    auth_as(cena.admin)
    await _regra(client, {".pi": 4.5, ".ci": 3})
    hoje = cfin.hoje().isoformat()
    r = await client.post(
        f"{FIN}/lancar", json={**PERIODO, "dias": [DIA], "vencimento": "2026-12-20"}
    )
    assert r.status_code == 200, r.text
    assert [c.observacao for c in await _contas(db)] == [
        "Conferência 01/12 · .ci · 1 pedido",
        "Conferência 01/12 · .pi · 2 pedidos",
    ]
    dias = await _dias(client)
    assert dias[DIA]["lancado"] == hoje and dias[DIA2]["lancado"] is None
    # Só o dia 2 na tela: o 350101 (pago no dia 1) aparece no dia 2 e continua pago; falta só o
    # 350102 — o dia não está todo lançado, e o Lançar paga só o que falta.
    so2 = {"de": DIA2, "ate": DIA2}
    r = await client.get(CONF, params=so2)
    (dia2,) = r.json()["dias"]
    assert dia2["pedidos"][".pi"] == ["350101", "350102"]
    assert (dia2["financeiro"], dia2["lancado"], dia2["lancados"]) == ({".pi": hoje}, None, [hoje])
    r = await client.post(f"{FIN}/previa", json={**so2, "dias": [DIA2]})
    assert [(a["tag"], a["quantidade"], a["valor"]) for a in r.json()["armazens"]] == [
        (".pi", 1, 4.5)
    ]
    r = await client.post(f"{FIN}/lancar", json={**so2, "dias": [DIA2], "vencimento": "2026-12-21"})
    assert r.status_code == 200, r.text
    assert [(c["tag"], c["quantidade"], c["valor"]) for c in r.json()["contas"]] == [
        (".pi", 1, 4.5)
    ]
    (dia2,) = (await client.get(CONF, params=so2)).json()["dias"]
    assert dia2["lancado"] == hoje
    assert len(await _contas(db)) == 3


async def test_m1107_pela_porta_com_a_empresa_da_tag(client, auth_as, db, pronto, cena):
    """M-1107: a conta de cada armazém sai pela porta única — a Empresa pagadora da Tag de envio
    (a tag sem empresa grava vazia), a emissão de hoje e o Mês de referência dela; sem origem_id
    (segue pela conferencia_pagamentos). M-1121 (19/12/2026): SEM categoria e SEM centro de custo,
    mesmo com a linha antiga da Regra de lançamento ainda preenchida; o valor de envio é o da
    janela."""
    auth_as(cena.admin)
    await _regra(client, {".pi": 4.5, ".ci": 3})
    empresa = Company(razao_social="EMPRESA FALSA M1107 LTDA", apelido="m1107-conf")
    categoria = FinanceiroCategoria(
        nome="m1107 conferência", tipo_id=await cat_apoio.tipo_id(db, "despesa")
    )
    centro = CentroCusto(nome="Centro M1107 conf")
    db.add_all([empresa, categoria, centro])
    await db.flush()
    emp, cat, cc = empresa.id, categoria.id, centro.id
    linha = await db.get(FinanceiroJuncao, "conferencia")
    linha.categoria_id, linha.centro_custo_id = cat, cc
    pi = await db.scalar(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == ".pi"))
    tag = await db.get(ProdutoTagFornecedor, pi)
    tag.company_id = emp
    await db.commit()
    try:
        r = await client.post(
            f"{FIN}/lancar", json={**PERIODO, "dias": [DIA, DIA2], "vencimento": "2026-12-20"}
        )
        assert r.status_code == 200, r.text
        hoje = cfin.hoje()
        contas = await _contas(db)
        assert [
            (
                c.observacao.split(" · ")[1],
                c.company_id,
                c.categoria_id,
                c.centro_custo_id,
                c.emissao,
                c.competencia,
                c.origem,
                c.origem_id,
            )
            for c in contas
        ] == [
            (".ci", None, None, None, hoje, hoje.replace(day=1), "conferencia", None),
            (".pi", emp, None, None, hoje, hoje.replace(day=1), "conferencia", None),
        ]
    finally:
        await db.rollback()
        await db.execute(text("UPDATE produto_tag_fornecedores SET company_id = NULL"))
        await db.execute(text("DELETE FROM conferencia_pagamentos"))
        await db.execute(text("DELETE FROM financeiro_contas"))
        await db.execute(text("DELETE FROM financeiro_juncoes"))
        await db.execute(text("DELETE FROM financeiro_categorias WHERE id = :i"), {"i": cat})
        await db.commit()


async def test_excluir_a_conta_libera_os_pedidos(client, auth_as, db, pronto, cena):
    auth_as(cena.admin)
    await _regra(client, {".pi": 4.5, ".ci": 3})
    hoje = cfin.hoje().isoformat()
    corpo = {**PERIODO, "dias": [DIA, DIA2], "vencimento": "2026-12-20"}
    r = await client.post(f"{FIN}/lancar", json=corpo)
    assert r.status_code == 200, r.text
    da_pi = next(c["conta_id"] for c in r.json()["contas"] if c["tag"] == ".pi")
    # Excluir a conta da .pi em Financeiro › Contas: os pedidos da .pi voltam a não pagos.
    r = await client.delete(f"/api/financeiro/contas/pagar/{da_pi}")
    assert r.status_code == 204, r.text
    dias = await _dias(client)
    assert (dias[DIA]["financeiro"], dias[DIA]["lancado"]) == ({".ci": hoje}, None)
    assert (dias[DIA2]["financeiro"], dias[DIA2]["lancado"]) == ({}, None)
    r = await client.get("/api/estoque/movimentacao", params=PERIODO)
    assert {x["sku"]: x["financeiro"] for x in r.json()["data"]} == {
        "a001.ci": hoje,
        "a001.pi": None,
        "a002.pi": None,
        "b009.pi": None,
        "z2825": None,
        **dict.fromkeys(SO_NO_ERP),  # 17/12/2026: só no ERP, sem pedido
    }
    # Lançar de novo paga só a .pi (a .ci continua paga), aproveitando as linhas liberadas.
    r = await client.post(f"{FIN}/lancar", json=corpo)
    assert r.status_code == 200, r.text
    assert [(c["tag"], c["quantidade"]) for c in r.json()["contas"]] == [(".pi", 3)]
    assert (await db.execute(select(func.count()).select_from(ConferenciaPagamento))).scalar() == 4
    livres = select(func.count()).where(ConferenciaPagamento.financeiro_conta_id.is_(None))
    assert (await db.execute(livres)).scalar() == 0
    dias = await _dias(client)
    assert dias[DIA]["lancado"] == hoje and dias[DIA2]["lancado"] == hoje
    assert len(await _contas(db)) == 2


async def test_sem_a_tabela_nada_pago_e_o_lancar_recusa(
    client,
    auth_as,
    db,
    pronto,
    cena,
    sem_tabela,
):
    auth_as(cena.admin)
    await _regra(client, {".pi": 4.5, ".ci": 3})
    r = await client.get(CONF, params=PERIODO)
    assert r.status_code == 200 and r.json()["financeiro_ativo"] is False
    assert all(d["financeiro"] == {} and d["lancado"] is None for d in r.json()["dias"])
    r = await client.get("/api/estoque/movimentacao", params=PERIODO)
    assert r.status_code == 200 and all(x["financeiro"] is None for x in r.json()["data"])
    r = await client.post(f"{FIN}/previa", json={**PERIODO, "dias": [DIA]})
    assert r.status_code == 200 and r.json()["disponivel"] is False
    r = await client.post(
        f"{FIN}/lancar", json={**PERIODO, "dias": [DIA], "vencimento": "2026-12-20"}
    )
    assert r.status_code == 503 and r.json()["detail"]["code"] == "financeiro_indisponivel"
    assert await _contas(db) == []


# ================================================================ contas soltas


async def test_do_dia_e_da_linha_com_datas_diferentes():
    from datetime import date

    d1, d2 = date(2026, 12, 8), date(2026, 12, 9)
    p12, p14 = date(2026, 12, 12), date(2026, 12, 14)
    primeiro = {(".cd", "1"): d1, (".cd", "2"): d1, (".sp", "1"): d1, (".cd", "3"): d2}
    pagos = {(".cd", "1"): p12, (".cd", "2"): p14, (".sp", "1"): p12}
    assert cfin.do_dia(primeiro, pagos) == {
        d1: {
            "financeiro": {".cd": "2026-12-14", ".sp": "2026-12-12"},
            "a_pagar": {},
            "lancado": "2026-12-14",
            "lancados": ["2026-12-12", "2026-12-14"],
        },
        d2: {"financeiro": {}, "a_pagar": {".cd": 1}, "lancado": None, "lancados": []},
    }
    # A linha da Movimentação: a mais nova, com todas as datas; só os pagos do armazém do código.
    assert cfin.da_linha(".cd", ["1", "2", "3"], pagos) == {
        "financeiro": "2026-12-14",
        "financeiro_datas": ["2026-12-12", "2026-12-14"],
        "financeiro_pagos": 2,
    }
    vazio = {"financeiro": None, "financeiro_datas": [], "financeiro_pagos": 0}
    assert cfin.da_linha(".dv", ["1"], pagos) == vazio
    assert cfin.da_linha(None, ["1"], pagos) == vazio
    assert cfin.a_pagar(primeiro, pagos, [d1, d2]) == {".cd": [("3", d2)]}
    assert cfin.a_pagar(primeiro, {}, [d1], [".sp"]) == {".sp": [("1", d1)]}
    assert cfin.observacao([d1, d2 + timedelta(days=3)], ".cd", 317) == (
        "Conferência 08/12 a 12/12 · .cd · 317 pedidos"
    )


async def test_a_tabela_dos_pagamentos_fica_fora_do_historico():
    assert hsql.a_cobrir(["conferencia_pagamentos", "financeiro_contas"]) == ["financeiro_contas"]
    # A regra de antes não mudou de alcance.
    assert hsql.a_cobrir(["prioridade_regras_registro", "prioridade_regras_registro_x"]) == [
        "prioridade_regras_registro_x"
    ]


# ================================================================ migration 0647


async def _catalogo(db, schema: str) -> dict:
    consultas = {
        "colunas": "SELECT column_name, udt_name, is_nullable, column_default "
        "FROM information_schema.columns "
        "WHERE table_schema = :s AND table_name = 'conferencia_pagamentos' ORDER BY column_name",
        "constraints": "SELECT co.conname, replace(pg_get_constraintdef(co.oid), :s || '.', '') "
        "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
        "JOIN pg_namespace n ON n.oid = cl.relnamespace "
        "WHERE n.nspname = :s AND cl.relname = 'conferencia_pagamentos' ORDER BY co.conname",
        "indices": "SELECT indexname, replace(indexdef, :s || '.', '') FROM pg_indexes "
        "WHERE schemaname = :s AND tablename = 'conferencia_pagamentos' ORDER BY indexname",
    }
    return {n: (await db.execute(text(q), {"s": schema})).all() for n, q in consultas.items()}


async def test_0647_igual_ao_modelo_e_desce(db):
    versoes = Path(__file__).resolve().parent.parent / "alembic" / "versions"
    spec = importlib.util.spec_from_file_location(
        "m0647", versoes / "0647_conferencia_pagamentos.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.down_revision == "0646_tag_envio_fornecedor"

    do_modelo, rascunho = Base.metadata.schema, f"{Base.metadata.schema}_m0647"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".financeiro_contas (id uuid PRIMARY KEY)'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY)'))
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        for _volta in range(2):
            await (await db.connection()).run_sync(_rodar, "upgrade")
            await db.commit()
            novo = await _catalogo(db, rascunho)
            assert novo["colunas"] and novo["indices"]
            assert novo == await _catalogo(db, do_modelo)
            await (await db.connection()).run_sync(_rodar, "downgrade")
            await db.commit()
            assert (await _catalogo(db, rascunho))["colunas"] == []
        # Com pagamento gravado, o downgrade para e avisa.
        await (await db.connection()).run_sync(_rodar, "upgrade")
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".conferencia_pagamentos (id, tag, pedido_numero, dia)'
                " VALUES (gen_random_uuid(), '.cd', '1', '2026-12-08')"
            )
        )
        await db.commit()
        with pytest.raises(RuntimeError, match="1 pagamento"):
            await (await db.connection()).run_sync(_rodar, "downgrade")
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
