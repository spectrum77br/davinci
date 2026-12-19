"""M-753 (Prévia 143, 11/12/2026): Compras — o Fornecedor no lote e o pagamento ao fechar o lote
(Planilha de frete ou Contas › Pagar, à vista ou parcelado).

Os exemplos reais do pedido, com os itens do AG299 de produção (Celular, king, Frete 18%, Taxa 5,6,
Adicional 12: realizado R$ 59.359,92, US$ 8.865,00, frete US$ 1.595,70) e o EL06 (Eletro, sem Frete
%, realizado 0,00, 2 produtos, 2.045 peças). O Estoque (a Entrada das peças) é o da M-739 e tem os
testes dele (test_compras_fechar_lote_m739): aqui ele responde "entra" sem rede e as Entradas não
são lançadas.

M-875 (14/12/2026, pedido do dono): com Planilha de frete o Fornecedor não é obrigatório; na
Contas › Pagar (e no lote sem Frete %, que vai sempre para ela) continua.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
import pytest_asyncio
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Base,
    Company,
    ImportLote,
    ImportLoteDivisao,
    ImportLoteItem,
    ImportProduct,
    ImportResumo,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    UserRole,
)
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import financeiro_lancar, importacao_estoque, importacao_fechar
from app.services import importacao_pagamento as svc
from tests import financeiro_categoria_apoio as cat_apoio

pytestmark = pytest.mark.asyncio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0623_import_lote_fornecedor_pagamento.py"

API = "/api/importacao"
TAGS = (".cd", ".ci", ".pi", ".sp")
HOJE = "2026-12-11"
# Os itens do AG299 em produção (11/12/2026): (código, quantidade, valor US$).
AG299 = (
    ("dg053.ci", 2, "90.00"),
    ("dg056.ci", 0, "75.00"),
    ("dg057.ci", 0, "75.00"),
    ("dg087.ci", 40, "162.00"),
    ("dg101.pi", 20, "99.00"),
    ("dg114.ci", 3, "75.00"),
    ("dg115.ci", 0, "90.00"),
)


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user, monkeypatch):
    async def _sem_vista(_session):
        return None

    async def _entra(*_a, **_k):
        return None

    async def _nada_a_lancar(*_a, **_k):
        return []

    monkeypatch.setattr(importacao_estoque, "vista_do_estoque", _sem_vista)
    monkeypatch.setattr(importacao_fechar, "conferir_no_estoque", _entra)
    monkeypatch.setattr(importacao_fechar, "lancar", _nada_a_lancar)

    admin = await make_user(role=UserRole.ADMIN)
    compras = await make_user(
        role=UserRole.USER,
        permissions={"importacao": {"view": True, "edit": True, "delete": False}},
    )
    so_ve = await make_user(role=UserRole.USER, permissions={"importacao": {"view": True}})
    vendedor = await make_user(role=UserRole.USER)
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    centros = {n: CentroCusto(nome=n) for n in ("Celular", "Eletro", "Mala")}
    db.add_all(centros.values())
    king = FinanceiroAgente(papel="fornecedor", nome="King Trading", documento="12345678000199")
    zeta = FinanceiroAgente(papel="fornecedor", nome="zeta importados")
    alfa = FinanceiroAgente(papel="fornecedor", nome="Alfa Malas")
    cliente = FinanceiroAgente(papel="cliente", nome="Shopee")
    db.add_all([king, zeta, alfa, cliente])
    await db.commit()

    async def lote(nome, categoria, itens, **kw):
        row = ImportLote(nome=nome, categoria=categoria, abertura=date(2026, 11, 26), **kw)
        db.add(row)
        await db.flush()
        ids = {}
        for sku, quantidade, usd in itens:
            produto = ImportProduct(categoria=categoria, sku=sku, custo_bling=Decimal("0"))
            db.add(produto)
            await db.flush()
            item = ImportLoteItem(
                lote_id=row.id,
                product_id=produto.id,
                quantidade=quantidade,
                valor_usd=Decimal(usd) if usd is not None else None,
            )
            db.add(item)
            await db.flush()
            ids[sku] = str(item.id)
        await db.commit()
        return SimpleNamespace(id=str(row.id), itens=ids, nome=nome)

    async def ag299():
        return await lote(
            "AG299",
            "celular",
            AG299,
            transportadora="king",
            frete_pct=Decimal("0.18"),
            taxa=Decimal("5.6"),
            adicional=Decimal("12"),
        )

    async def el06():
        return await lote("EL06", "eletro", (("uaf001", 1535, None), ("uaf002", 510, None)))

    return SimpleNamespace(
        admin=admin,
        compras=compras,
        so_ve=so_ve,
        vendedor=vendedor,
        king=king,
        zeta=zeta,
        alfa=alfa,
        cliente=cliente,
        centros=centros,
        lote=lote,
        ag299=ag299,
        el06=el06,
    )


async def _tudo_no(client, lote, armazem=".sp"):
    """A divisão do lote com tudo num armazém (a prévia diz os itens com peças)."""
    previa = (await client.get(f"{API}/lotes/{lote.id}/fechar")).json()
    return [
        {"item_id": i["item_id"], "armazem": armazem, "quantidade": i["quantidade"]}
        for i in previa["itens"]
    ]


async def _fechar(client, lote, pagamento, fechamento=HOJE, **extra):
    corpo = {"fechamento": fechamento, "divisao": await _tudo_no(client, lote), **extra}
    if pagamento is not ...:
        corpo["pagamento"] = pagamento
    return await client.post(f"{API}/lotes/{lote.id}/fechar", json=corpo)


async def _contas(db: AsyncSession) -> list[FinanceiroConta]:
    return list(
        (
            await db.execute(
                select(FinanceiroConta)
                .order_by(FinanceiroConta.vencimento, FinanceiroConta.parcela_numero)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


async def _lote(db: AsyncSession, lote) -> ImportLote:
    return (
        await db.execute(
            select(ImportLote)
            .where(ImportLote.id == lote.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _nada_gravado(db: AsyncSession, lote) -> None:
    row = await _lote(db, lote)
    assert (row.fechamento, row.pagamento_destino) == (None, None)
    for modelo in (FinanceiroConta, ImportLoteDivisao, ImportResumo):
        n = (await db.execute(select(func.count()).select_from(modelo))).scalar_one()
        assert n == 0, modelo.__name__


# ─── a prévia da janela ──────────────────────────────────────────────────────


async def test_previa_do_ag299_traz_o_pagamento(client, auth_as, cena, db):
    lote = await cena.ag299()
    auth_as(cena.compras)
    r = await client.patch(f"{API}/lotes/{lote.id}", json={"fornecedor_id": str(cena.king.id)})
    assert (r.status_code, r.json()["fornecedor"]) == (200, "King Trading")
    previa = (await client.get(f"{API}/lotes/{lote.id}/fechar")).json()
    assert previa["pagamento"] == {
        "fornecedor_id": str(cena.king.id),
        "fornecedor": "King Trading",
        "frete_pct": "0.1800",
        "tem_frete": True,
        "transportadora": "king",
        "realizado": "59359.92",
        "frete_usd": "1595.70",
        "total_usd": "8865.00",
        "centro_custo": "Celular",
        "observacao": "Lote AG299",
        "conta_lancada": False,
        "pagamento_destino": None,
    }
    # O Valor realizado do painel é o mesmo.
    lista = (await client.get(f"{API}/lotes", params={"categoria": "celular"})).json()
    assert [(x["nome"], x["realizado"], x["fornecedor"]) for x in lista] == [
        ("AG299", "59359.92", "King Trading")
    ]
    # Sem permissão de Compras: 403.
    auth_as(cena.vendedor)
    assert (await client.get(f"{API}/lotes/{lote.id}/fechar")).status_code == 403


async def test_previa_das_contas_a_vista_e_em_3x(client, auth_as, cena):
    lote = await cena.ag299()
    auth_as(cena.so_ve)  # só ver: a prévia não grava
    url = f"{API}/lotes/{lote.id}/fechar/contas-previa"
    tres = await client.post(url, json={"parcelas": 3, "vencimento": "2027-01-10"})
    assert tres.status_code == 200, tres.text
    assert tres.json() == [
        {"parcela": "1/3", "vencimento": "2027-01-10", "valor": "19786.64"},
        {"parcela": "2/3", "vencimento": "2027-02-10", "valor": "19786.64"},
        {"parcela": "3/3", "vencimento": "2027-03-10", "valor": "19786.64"},
    ]
    uma = await client.post(url, json={"parcelas": 1, "vencimento": HOJE})
    assert uma.json() == [{"parcela": "—", "vencimento": HOJE, "valor": "59359.92"}]
    # Os centavos na última: 59.359,92 / 7.
    sete = (await client.post(url, json={"parcelas": 7, "vencimento": "2027-01-31"})).json()
    assert [x["valor"] for x in sete] == ["8479.98"] * 6 + ["8480.04"]
    assert [x["vencimento"] for x in sete][:3] == ["2027-01-31", "2027-02-28", "2027-03-31"]
    for corpo, codigo in (
        ({"parcelas": 0, "vencimento": HOJE}, "Parcelas: de 1 a 120."),
        ({"parcelas": 121, "vencimento": HOJE}, "Parcelas: de 1 a 120."),
        ({"parcelas": "3", "vencimento": HOJE}, "Parcelas: de 1 a 120."),
        ({"parcelas": True, "vencimento": HOJE}, "Parcelas: de 1 a 120."),
        ({"parcelas": 2, "vencimento": "31/12/2026"}, "Informe o vencimento."),
        ({"parcelas": 2}, "Informe o vencimento."),
    ):
        r = await client.post(url, json=corpo)
        assert (r.status_code, r.json()["detail"]["message"]) == (400, codigo), corpo
    el = await cena.el06()
    r = await client.post(
        f"{API}/lotes/{el.id}/fechar/contas-previa", json={"parcelas": 1, "vencimento": HOJE}
    )
    assert (r.status_code, r.json()["detail"]) == (
        400,
        {"code": "sem_realizado", "message": "Preencha o Valor realizado do lote antes de fechar."},
    )
    auth_as(cena.vendedor)
    assert (await client.post(url, json={"parcelas": 1, "vencimento": HOJE})).status_code == 403


# ─── fechar ──────────────────────────────────────────────────────────────────


async def test_ag299_contas_em_3x_sai_da_aba_frete(client, auth_as, cena, db):
    lote = await cena.ag299()
    antigo = await cena.lote(
        "AG200", "celular", (("dg200.ci", 10, "100.00"),), transportadora="king",
        frete_pct=Decimal("0.18"), fechamento=date(2026, 11, 1),
    )
    auth_as(cena.compras)  # quem fecha é quem tem importacao.edit (não precisa ser admin)
    frete_antes = (await client.get(f"{API}/frete", params={"categoria": "celular"})).json()
    assert {x["lote_nome"] for x in frete_antes["rows"]} == {"AG299", "AG200"}
    r = await _fechar(
        client,
        lote,
        {
            "fornecedor_id": str(cena.king.id),
            "destino": "contas",
            "prazo": {"parcelas": 3, "vencimento": "2027-01-10"},
        },
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["fechamento"], corpo["pagamento_destino"], corpo["fornecedor"]) == (
        HOJE,
        "contas",
        "King Trading",
    )
    contas = await _contas(db)
    # M-1107: origem 'compras' + o id do lote (antes, 'importacao_lote:<id>').
    assert [
        (c.tipo, c.agente_id, c.valor, c.vencimento, c.parcela_tipo, c.parcela_numero,
         c.parcela_total, c.centro_custo_id, c.observacao, c.emissao, c.origem, str(c.origem_id),
         c.created_by)
        for c in contas
    ] == [
        ("pagar", cena.king.id, Decimal("19786.64"), date(2027, m, 10), "parcelamento", n, 3,
         cena.centros["Celular"].id, "Lote AG299", date(2026, 12, 11),
         "compras", str(lote.id), cena.compras.id)
        for n, m in ((1, 1), (2, 2), (3, 3))
    ]
    assert len({c.grupo_id for c in contas}) == 1 and contas[0].grupo_id is not None
    # A Contas › Pagar mostra as três (Parcela 1/3…, Fornecedor, centro).
    auth_as(cena.admin)
    pagar = (await client.get("/api/financeiro/contas/pagar")).json()
    assert [(x["parcela"], x["agente"], x["centro_custo"], x["valor"]) for x in pagar] == [
        (f"{n}/3", "King Trading", "Celular", "19786.64") for n in (1, 2, 3)
    ]
    # O lote sai da aba Frete (não é cobrado duas vezes); o fechado antes da mudança fica.
    frete = (await client.get(f"{API}/frete", params={"categoria": "celular"})).json()
    assert {x["lote_nome"] for x in frete["rows"]} == {"AG200"}
    assert Decimal(frete["saldo_a_pagar"]) == Decimal("180.00")
    assert (await _lote(db, antigo)).pagamento_destino is None, "lote fechado antes não muda"
    # A linha do Resumo nasce como sempre.
    resumo = (await db.execute(select(ImportResumo.lote_nome))).scalars().all()
    assert resumo == ["AG299"]

    # Reabrir e fechar de novo: não lança outra conta e não muda o destino (nem pede o pagamento).
    assert (
        await client.patch(f"{API}/lotes/{lote.id}", json={"fechamento": None})
    ).status_code == 200
    previa = (await client.get(f"{API}/lotes/{lote.id}/fechar")).json()
    assert (previa["pagamento"]["conta_lancada"], previa["pagamento"]["pagamento_destino"]) == (
        True,
        "contas",
    )
    de_novo = await _fechar(client, lote, ...)
    assert (de_novo.status_code, de_novo.json()["pagamento_destino"]) == (200, "contas")
    outro = await client.patch(f"{API}/lotes/{lote.id}", json={"fechamento": None})
    assert outro.status_code == 200
    de_novo = await _fechar(
        client, lote, {"fornecedor_id": str(cena.zeta.id), "destino": "frete"}
    )
    assert (de_novo.status_code, de_novo.json()["pagamento_destino"]) == (200, "contas")
    assert len(await _contas(db)) == 3, "nada em dobro"
    assert (await _lote(db, lote)).fornecedor_id == cena.king.id


async def test_ag299_a_vista(client, auth_as, cena, db):
    lote = await cena.ag299()
    auth_as(cena.admin)
    r = await _fechar(
        client,
        lote,
        {
            "fornecedor_id": str(cena.king.id),
            "destino": "contas",
            "prazo": {"parcelas": 1, "vencimento": HOJE},
        },
    )
    assert r.status_code == 200, r.text
    (conta,) = await _contas(db)
    assert (conta.valor, conta.vencimento, conta.parcela_tipo, conta.grupo_id) == (
        Decimal("59359.92"),
        date(2026, 12, 11),
        "so_conta",
        None,
    )
    pagar = (await client.get("/api/financeiro/contas/pagar")).json()
    assert [(x["parcela"], x["observacao"]) for x in pagar] == [("—", "Lote AG299")]


async def test_ag299_planilha_de_frete_nada_mais_muda(client, auth_as, cena, db):
    lote = await cena.ag299()
    auth_as(cena.compras)
    r = await _fechar(client, lote, {"fornecedor_id": str(cena.king.id), "destino": "frete"})
    assert r.status_code == 200, r.text
    assert (r.json()["pagamento_destino"], r.json()["fornecedor_id"]) == (
        "frete",
        str(cena.king.id),
    )
    assert await _contas(db) == []
    frete = (await client.get(f"{API}/frete", params={"categoria": "celular"})).json()
    assert {x["lote_nome"] for x in frete["rows"]} == {"AG299"}
    assert Decimal(frete["saldo_a_pagar"]) == Decimal("1595.70"), "o frete segue no Saldo a pagar"
    # Reaberto e fechado de novo indo para a Contas: aí sim lança (não havia conta).
    await client.patch(f"{API}/lotes/{lote.id}", json={"fechamento": None})
    r = await _fechar(
        client,
        lote,
        {
            "fornecedor_id": str(cena.king.id),
            "destino": "contas",
            "prazo": {"parcelas": 1, "vencimento": HOJE},
        },
    )
    assert (r.status_code, r.json()["pagamento_destino"]) == (200, "contas")
    assert len(await _contas(db)) == 1


async def test_planilha_de_frete_fecha_sem_fornecedor(client, auth_as, cena, db):
    """M-875: 'frete' sem Fornecedor (ausente, null ou vazio) fecha; nada vai para a Contas e o
    frete segue no Saldo a pagar da aba Frete, como com Fornecedor."""
    auth_as(cena.compras)
    casos = ({"destino": "frete"}, {"fornecedor_id": None, "destino": "frete"},
             {"fornecedor_id": "", "destino": "frete"}, {"fornecedor_id": " ", "destino": "frete"})
    for n, pagamento in enumerate(casos):
        lote = await cena.lote(
            f"AG300-{n}", "celular", ((f"dg30{n}.ci", 156, "10.00"),), transportadora="king",
            frete_pct=Decimal("0.14"),
        )
        r = await _fechar(client, lote, pagamento)
        assert r.status_code == 200, (pagamento, r.text)
        corpo = r.json()
        assert (corpo["fechamento"], corpo["pagamento_destino"]) == (HOJE, "frete")
        assert (corpo["fornecedor_id"], corpo["fornecedor"]) == (None, None)
        row = await _lote(db, lote)
        assert (row.fornecedor_id, row.pagamento_destino) == (None, "frete")
    assert await _contas(db) == []
    frete = (await client.get(f"{API}/frete", params={"categoria": "celular"})).json()
    assert {x["lote_nome"] for x in frete["rows"]} == {f"AG300-{n}" for n in range(len(casos))}
    assert Decimal(frete["saldo_a_pagar"]) == Decimal("218.40") * len(casos)  # 14% de US$ 1.560,00
    # O Fornecedor continua podendo ser posto depois, no painel.
    r = await client.patch(f"{API}/lotes/{lote.id}", json={"fornecedor_id": str(cena.zeta.id)})
    assert (r.status_code, r.json()["fornecedor"]) == (200, "zeta importados")


async def test_planilha_sem_fornecedor_nao_apaga_o_do_lote(client, auth_as, cena, db):
    """M-875: o Fornecedor que o lote já tinha (do painel) fica como está quando a Planilha de frete
    fecha sem um; vindo um válido, ele é gravado."""
    lote = await cena.ag299()
    auth_as(cena.compras)
    url = f"{API}/lotes/{lote.id}"
    assert (
        await client.patch(url, json={"fornecedor_id": str(cena.king.id)})
    ).status_code == 200
    r = await _fechar(client, lote, {"fornecedor_id": None, "destino": "frete"})
    assert r.status_code == 200, r.text
    assert (r.json()["pagamento_destino"], r.json()["fornecedor"]) == ("frete", "King Trading")
    assert (await _lote(db, lote)).fornecedor_id == cena.king.id
    # Reaberto e fechado com outro: grava o outro.
    assert (await client.patch(url, json={"fechamento": None})).status_code == 200
    r = await _fechar(client, lote, {"fornecedor_id": str(cena.zeta.id), "destino": "frete"})
    assert (r.status_code, r.json()["fornecedor"]) == (200, "zeta importados")
    assert (await _lote(db, lote)).fornecedor_id == cena.zeta.id
    assert await _contas(db) == []


async def test_contas_pagar_continua_pedindo_o_fornecedor(client, auth_as, cena, db):
    """M-875: na Contas (escolhida, ou o lote sem Frete %) o Fornecedor é obrigatório, mesmo que o
    lote já tenha um no painel: é ele quem recebe, e vem no pedido. Nada é gravado."""
    ag299 = await cena.ag299()
    sem_frete = await cena.lote(
        "ML30", "mala", (("b057.24", 5, None),), realizado=Decimal("500"), frete_pct=Decimal("0")
    )
    auth_as(cena.compras)
    for lote in (ag299, sem_frete):
        r = await client.patch(
            f"{API}/lotes/{lote.id}", json={"fornecedor_id": str(cena.king.id)}
        )
        assert r.status_code == 200, r.text
    prazo = {"parcelas": 1, "vencimento": HOJE}
    casos = (
        (ag299, {"destino": "contas", "prazo": prazo}),
        (ag299, {"fornecedor_id": None, "destino": "contas", "prazo": prazo}),
        (ag299, {"fornecedor_id": "x", "destino": "contas", "prazo": prazo}),
        (sem_frete, {"destino": "contas", "prazo": prazo}),
        (sem_frete, {"fornecedor_id": "", "prazo": prazo}),  # sem destino: vai para a Contas
    )
    for lote, pagamento in casos:
        r = await _fechar(client, lote, pagamento)
        assert (r.status_code, r.json()["detail"]) == (
            400,
            {"code": "fornecedor", "message": "Escolha o parceiro do lote."},
        ), pagamento
    await _nada_gravado(db, ag299)
    await _nada_gravado(db, sem_frete)


async def test_el06_sem_realizado_e_recusado_e_nada_e_gravado(client, auth_as, cena, db):
    lote = await cena.el06()
    auth_as(cena.compras)
    previa = (await client.get(f"{API}/lotes/{lote.id}/fechar")).json()
    assert sum(i["quantidade"] for i in previa["itens"]) == 2045
    assert {k: previa["pagamento"][k] for k in ("tem_frete", "realizado", "frete_usd")} == {
        "tem_frete": False,
        "realizado": "0.00",
        "frete_usd": None,
    }
    assert previa["pagamento"]["centro_custo"] == "Eletro"
    pagamento = {
        "fornecedor_id": str(cena.alfa.id),
        "destino": "contas",
        "prazo": {"parcelas": 1, "vencimento": HOJE},
    }
    r = await _fechar(client, lote, pagamento)
    assert (r.status_code, r.json()["detail"]) == (
        400,
        {"code": "sem_realizado", "message": "Preencha o Valor realizado do lote antes de fechar."},
    )
    await _nada_gravado(db, lote)
    # Sem destino (lote sem Frete %): vai para a Contas; o mesmo 'sem_realizado'.
    r = await _fechar(client, lote, {"fornecedor_id": str(cena.alfa.id)})
    assert r.json()["detail"]["code"] == "sem_realizado"
    # Com o Valor realizado digitado, fecha e lança na Contas (centro Eletro).
    assert (
        await client.patch(f"{API}/lotes/{lote.id}", json={"realizado": "12345.67"})
    ).status_code == 200
    r = await _fechar(client, lote, pagamento)
    assert (r.status_code, r.json()["pagamento_destino"]) == (200, "contas")
    (conta,) = await _contas(db)
    assert (conta.valor, conta.centro_custo_id, conta.observacao, conta.agente_id) == (
        Decimal("12345.67"),
        cena.centros["Eletro"].id,
        "Lote EL06",
        cena.alfa.id,
    )


async def test_recusas_do_pagamento_nada_gravado(client, auth_as, cena, db):
    lote = await cena.ag299()
    sem_frete = await cena.lote(
        "ML30", "mala", (("b057.24", 5, None),), realizado=Decimal("500"), frete_pct=Decimal("0")
    )
    king = str(cena.king.id)
    prazo = {"parcelas": 2, "vencimento": "2027-01-10"}
    auth_as(cena.compras)
    casos = (
        (lote, ..., "fornecedor", "Escolha o parceiro do lote."),
        (lote, None, "fornecedor", "Escolha o parceiro do lote."),
        # M-875: em 'frete' o Fornecedor é opcional; preenchido errado continua recusado. Sem
        # Fornecedor e sem destino, a 1ª pergunta é o destino.
        (lote, {}, "destino",
         "O lote tem Frete %: escolha Planilha de frete ou Contas › Pagar."),
        (sem_frete, {"destino": "frete"}, "destino",
         "O lote não tem Frete %: o pagamento vai para Contas › Pagar."),
        (lote, {"fornecedor_id": "x", "destino": "frete"}, "fornecedor",
         "Escolha o parceiro do lote."),
        # M-1099 (18/12/2026): o Cliente virou Parceiro e é aceito; o que não existe, não.
        (lote, {"fornecedor_id": "00000000-0000-4000-8000-000000000999", "destino": "frete"},
         "fornecedor", "Escolha um parceiro de Cadastros › Financeiro › Parceiro."),
        (lote, {"fornecedor_id": king}, "destino",
         "O lote tem Frete %: escolha Planilha de frete ou Contas › Pagar."),
        (lote, {"fornecedor_id": king, "destino": "outro"}, "destino",
         "O lote tem Frete %: escolha Planilha de frete ou Contas › Pagar."),
        (lote, {"fornecedor_id": king, "destino": "contas"}, "prazo",
         "Escolha o prazo de pagamento."),
        (lote, {"fornecedor_id": king, "destino": "contas", "prazo": {"parcelas": 121,
         "vencimento": HOJE}}, "parcelas", "Parcelas: de 1 a 120."),
        (lote, {"fornecedor_id": king, "destino": "contas", "prazo": {"parcelas": 1}},
         "vencimento", "Informe o vencimento."),
        (sem_frete, {"fornecedor_id": king, "destino": "frete"}, "destino",
         "O lote não tem Frete %: o pagamento vai para Contas › Pagar."),
    )
    for alvo, pagamento, codigo, mensagem in casos:
        r = await _fechar(client, alvo, pagamento)
        assert (r.status_code, r.json()["detail"]) == (
            400,
            {"code": codigo, "message": mensagem},
        ), pagamento
    await _nada_gravado(db, lote)
    await _nada_gravado(db, sem_frete)
    # Valor que não dá para dividir (menos de 1 centavo por parcela).
    centavo = await cena.lote("EL07", "eletro", (), realizado=Decimal("0.05"))
    r = await _fechar(
        client, centavo, {"fornecedor_id": king, "destino": "contas", "prazo": {"parcelas": 10,
                          "vencimento": HOJE}}
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "valor_pequeno")
    # Sem o centro de custo do departamento: recusa com o que fazer.
    await db.delete(cena.centros["Mala"])
    await db.commit()
    r = await _fechar(
        client, sem_frete, {"fornecedor_id": king, "destino": "contas", "prazo": prazo}
    )
    assert (r.status_code, r.json()["detail"]) == (
        400,
        {
            "code": "centro_custo",
            "message": "Cadastre o centro de custo Mala em Cadastros › Centro de custo.",
        },
    )
    await _nada_gravado(db, sem_frete)
    # Lote já fechado: a recusa de sempre vem antes da do pagamento.
    fechado = await cena.lote("AG100", "celular", (), fechamento=date(2026, 11, 1))
    r = await _fechar(client, fechado, ...)
    assert r.json()["detail"]["message"] == "Lote já fechado."
    # Só ver: 403.
    auth_as(cena.so_ve)
    assert (await _fechar(client, lote, {"fornecedor_id": king})).status_code == 403


# ─── o campo Fornecedor do lote ──────────────────────────────────────────────


async def test_fornecedor_no_painel_patch_lista_e_permissoes(client, auth_as, cena, db):
    lote = await cena.ag299()
    url = f"{API}/lotes/{lote.id}"
    # A lista do campo: os Parceiros ATIVOS (M-1099, 18/12/2026: o Cliente também; o inativo
    # não), A–Z, só id e nome — também para quem não é administrador (a rota do cadastro
    # Financeiro é só do administrador).
    cena.alfa.ativo = False
    await db.commit()
    auth_as(cena.so_ve)
    r = await client.get(f"{API}/fornecedores")
    assert r.status_code == 200
    assert r.json() == [
        {"id": str(cena.king.id), "nome": "King Trading"},
        {"id": str(cena.cliente.id), "nome": "Shopee"},
        {"id": str(cena.zeta.id), "nome": "zeta importados"},
    ]
    assert (await client.get("/api/financeiro/agentes/fornecedor")).status_code == 403
    assert (
        await client.patch(url, json={"fornecedor_id": str(cena.king.id)})
    ).status_code == 403, "só ver não grava"
    auth_as(cena.vendedor)
    assert (await client.get(f"{API}/fornecedores")).status_code == 403

    auth_as(cena.compras)
    r = await client.patch(url, json={"fornecedor_id": str(cena.king.id)})
    assert (r.status_code, r.json()["fornecedor_id"], r.json()["fornecedor"]) == (
        200,
        str(cena.king.id),
        "King Trading",
    )
    # A transportadora é outro campo e não muda.
    assert r.json()["transportadora"] == "king"
    # M-1099: o que não existe é recusado e nada muda; o Cliente virou Parceiro e o inativo
    # escolhido antes continua valendo (basta existir).
    r = await client.patch(url, json={"fornecedor_id": "00000000-0000-4000-8000-000000000999"})
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "fornecedor")
    assert (await _lote(db, lote)).fornecedor_id == cena.king.id
    for outro in (cena.cliente, cena.alfa):
        r = await client.patch(url, json={"fornecedor_id": str(outro.id)})
        assert (r.status_code, r.json()["fornecedor"]) == (200, outro.nome), r.text
    r = await client.patch(url, json={"fornecedor_id": str(cena.king.id)})
    assert r.status_code == 200
    # Outros campos não mexem no Fornecedor.
    r = await client.patch(url, json={"obs": "x"})
    assert r.json()["fornecedor"] == "King Trading"
    # O resumo dos lotes também traz o nome.
    resumo = (await client.get(f"{API}/lotes/resumo")).json()
    assert [(x["nome"], x["fornecedor"]) for x in resumo["items"]] == [("AG299", "King Trading")]
    # null tira.
    r = await client.patch(url, json={"fornecedor_id": None})
    assert (r.status_code, r.json()["fornecedor_id"], r.json()["fornecedor"]) == (200, None, None)


async def test_excluir_o_fornecedor_so_tira_o_nome_do_lote(client, auth_as, cena, db):
    lote = await cena.ag299()
    auth_as(cena.admin)
    await client.patch(f"{API}/lotes/{lote.id}", json={"fornecedor_id": str(cena.zeta.id)})
    r = await client.delete(f"/api/financeiro/agentes/fornecedor/{cena.zeta.id}")
    assert r.status_code == 204, r.text
    assert (await _lote(db, lote)).fornecedor_id is None
    # Com conta lançada pelo lote, o cadastro fica (em uso), como toda conta.
    await client.patch(f"{API}/lotes/{lote.id}", json={"fornecedor_id": str(cena.king.id)})
    r = await _fechar(
        client,
        lote,
        {
            "fornecedor_id": str(cena.king.id),
            "destino": "contas",
            "prazo": {"parcelas": 1, "vencimento": HOJE},
        },
    )
    assert r.status_code == 200, r.text
    r = await client.delete(f"/api/financeiro/agentes/fornecedor/{cena.king.id}")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "em_uso")


async def test_fornecedor_nao_muda_depois_das_contas_lancadas(client, auth_as, cena, db):
    """Revisão: as contas são do Fornecedor de quando fechou; trocar no painel deixaria o lote com
    um nome e as contas com outro. Recusa e nada muda; na Planilha de frete (sem conta) troca."""
    lote = await cena.ag299()
    auth_as(cena.compras)
    url = f"{API}/lotes/{lote.id}"
    r = await _fechar(
        client,
        lote,
        {
            "fornecedor_id": str(cena.king.id),
            "destino": "contas",
            "prazo": {"parcelas": 1, "vencimento": HOJE},
        },
    )
    assert r.status_code == 200, r.text
    for novo in (str(cena.zeta.id), None):
        r = await client.patch(url, json={"fornecedor_id": novo})
        assert (r.status_code, r.json()["detail"]) == (
            400,
            {
                "code": "fornecedor_lancado",
                "message": "As contas deste lote já foram lançadas na Contas › Pagar: o "
                "Parceiro não muda mais.",
            },
        )
    assert (await _lote(db, lote)).fornecedor_id == cena.king.id
    # O mesmo Fornecedor (o painel grava junto com outros campos) e os outros campos passam.
    r = await client.patch(url, json={"fornecedor_id": str(cena.king.id), "obs": "ok"})
    assert (r.status_code, r.json()["fornecedor"]) == (200, "King Trading")
    assert {c.agente_id for c in await _contas(db)} == {cena.king.id}

    frete = await cena.lote(
        "AG302", "celular", (("dg302.ci", 2, "50.00"),), transportadora="king",
        frete_pct=Decimal("0.18"), realizado=Decimal("100"),
    )
    r = await _fechar(client, frete, {"fornecedor_id": str(cena.king.id), "destino": "frete"})
    assert r.status_code == 200, r.text
    r = await client.patch(f"{API}/lotes/{frete.id}", json={"fornecedor_id": str(cena.zeta.id)})
    assert (r.status_code, r.json()["fornecedor"]) == (200, "zeta importados")


async def test_m1107_pela_porta_e_cada_parcela_sai_sozinha(client, auth_as, cena, db):
    """M-1107: as contas do Fechar lote saem pela porta única — a Empresa compradora do lote, o
    centro do lote, o Mês de referência = o da emissão (o fechamento) e a origem 'compras' + o id
    do lote. M-1121 (19/12/2026): SEM categoria, mesmo com a linha antiga da Regra de lançamento
    ainda preenchida. Excluir em Financeiro › Contas: cada
    parcela sai sozinha; com uma ainda lá, o lote segue lançado (o Fornecedor não muda); sem
    nenhuma, o Fornecedor volta a mudar. O 2º lançamento do mesmo lote é recusado pela porta."""
    empresa = Company(razao_social="EMPRESA FALSA M1107 LTDA", apelido="m1107-compras")
    categoria = FinanceiroCategoria(
        nome="m1107 compras", tipo_id=await cat_apoio.tipo_id(db, "despesa")
    )
    db.add_all([empresa, categoria])
    await db.flush()
    emp, cat = empresa.id, categoria.id
    db.add(
        FinanceiroJuncao(
            chave="compras", nome="Compras", regra={}, empresa_origem="lote", categoria_id=cat
        )
    )
    await db.commit()
    try:
        lote = await cena.ag299()
        lote_id = UUID(lote.id)
        await db.execute(update(ImportLote).where(ImportLote.id == lote_id).values(company_id=emp))
        await db.commit()
        auth_as(cena.compras)
        r = await _fechar(
            client,
            lote,
            {
                "fornecedor_id": str(cena.king.id),
                "destino": "contas",
                "prazo": {"parcelas": 2, "vencimento": "2027-01-10"},
            },
        )
        assert r.status_code == 200, r.text
        contas = await _contas(db)
        assert [
            (
                c.company_id,
                c.categoria_id,
                c.centro_custo_id,
                c.emissao,
                c.competencia,
                c.origem,
                c.origem_id,
                c.parcela_numero,
            )
            for c in contas
        ] == [
            (
                emp,
                None,
                cena.centros["Celular"].id,
                date(2026, 12, 11),
                date(2026, 12, 1),
                "compras",
                lote_id,
                n,
            )
            for n in (1, 2)
        ]
        assert await svc.conta_lancada(db, lote_id)
        ids, zeta = [c.id for c in contas], cena.zeta.id
        # A porta não lança o mesmo lote de novo (o par origem + id; o teste da porta é o M-1107).
        assert await financeiro_lancar.ja_lancado(db, "compras", lote_id)

        auth_as(cena.admin)
        url = f"{API}/lotes/{lote.id}"
        r = await client.delete(f"/api/financeiro/contas/pagar/{ids[0]}")
        assert r.status_code == 204, r.text
        assert [c.parcela_numero for c in await _contas(db)] == [2]
        r = await client.patch(url, json={"fornecedor_id": str(zeta)})
        assert (r.status_code, r.json()["detail"]["code"]) == (400, "fornecedor_lancado")
        r = await client.delete(f"/api/financeiro/contas/pagar/{ids[1]}")
        assert r.status_code == 204, r.text
        assert await _contas(db) == []
        assert not await svc.conta_lancada(db, lote_id)
        r = await client.patch(url, json={"fornecedor_id": str(zeta)})
        assert (r.status_code, r.json()["fornecedor"]) == (200, "zeta importados")
    finally:
        await db.rollback()
        await db.execute(text("DELETE FROM financeiro_juncoes"))
        await db.execute(text("DELETE FROM financeiro_contas"))
        await db.execute(text("UPDATE import_lotes SET company_id = NULL"))
        await db.execute(text("DELETE FROM financeiro_categorias WHERE id = :i"), {"i": cat})
        await db.commit()


async def test_lote_fechado_antes_e_reaberto_fecha_como_antes(client, auth_as, cena, db):
    """Revisão: o lote fechado antes da M-753 (sem destino) e reaberto não pode ficar preso aberto
    (sem Valor realizado) nem lançar em dobro o que já foi pago: ao reabrir fica 'antes' e fecha de
    novo como sempre fechou, sem pedir o pagamento e sem conta; segue na aba Frete."""
    el04 = await cena.lote(
        "EL04", "eletro", (("uaf004", 10, None),), fechamento=date(2026, 11, 2)
    )
    ag200 = await cena.lote(
        "AG200", "celular", (("dg200.ci", 10, "100.00"),), transportadora="king",
        frete_pct=Decimal("0.18"), fechamento=date(2026, 11, 1),
    )
    auth_as(cena.compras)
    for lote in (el04, ag200):
        r = await client.patch(f"{API}/lotes/{lote.id}", json={"fechamento": None})
        assert (r.status_code, r.json()["pagamento_destino"]) == (200, "antes"), r.text
        previa = (await client.get(f"{API}/lotes/{lote.id}/fechar")).json()
        assert "pagamento" not in previa, "sem a seção Pagamento"
        r = await _fechar(client, lote, ...)
        assert (r.status_code, r.json()["pagamento_destino"]) == (200, "antes"), r.text
        # Mandar o pagamento não muda nada (como o lote com as contas já lançadas).
        assert (
            await client.patch(f"{API}/lotes/{lote.id}", json={"fechamento": None})
        ).status_code == 200
        r = await _fechar(
            client, lote, {"fornecedor_id": str(cena.king.id), "destino": "contas",
                           "prazo": {"parcelas": 1, "vencimento": HOJE}},
        )
        assert (r.status_code, r.json()["pagamento_destino"]) == (200, "antes"), r.text
    assert await _contas(db) == [], "nada lançado na Contas › Pagar"
    frete = (await client.get(f"{API}/frete", params={"categoria": "celular"})).json()
    assert {x["lote_nome"] for x in frete["rows"]} == {"AG200"}, "segue na aba Frete"

    # O lote fechado DEPOIS da M-753 e reaberto continua pedindo (com o destino de antes).
    novo = await cena.ag299()
    r = await _fechar(client, novo, {"fornecedor_id": str(cena.king.id), "destino": "frete"})
    assert r.status_code == 200, r.text
    r = await client.patch(f"{API}/lotes/{novo.id}", json={"fechamento": None})
    assert (r.status_code, r.json()["pagamento_destino"]) == (200, "frete")
    previa = (await client.get(f"{API}/lotes/{novo.id}/fechar")).json()
    assert previa["pagamento"]["pagamento_destino"] == "frete"
    r = await _fechar(client, novo, ...)
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "fornecedor"), "pede de novo"
    r = await _fechar(client, novo, {"fornecedor_id": str(cena.king.id), "destino": "frete"})
    assert (r.status_code, r.json()["pagamento_destino"]) == (200, "frete")


async def test_centro_recusado_pela_contas_vira_recusa_com_frase(client, auth_as, cena, db,
                                                                  monkeypatch):
    """Revisão: a recusa do centro de custo da Contas ({code, mensagem}, 422) chega à tela com a
    frase (a janela lê `message`) e nada é gravado."""
    from fastapi import HTTPException

    from app.services import financeiro_contas

    async def _recusa(_session, _centro_id):
        raise HTTPException(422, detail={"code": "centro_custo", "mensagem": "Centro X inativo."})

    monkeypatch.setattr(financeiro_contas, "conferir_centro", _recusa)
    lote = await cena.ag299()
    auth_as(cena.compras)
    r = await _fechar(
        client,
        lote,
        {
            "fornecedor_id": str(cena.king.id),
            "destino": "contas",
            "prazo": {"parcelas": 1, "vencimento": HOJE},
        },
    )
    assert (r.status_code, r.json()["detail"]) == (
        400,
        {"code": "centro_custo", "message": "Centro X inativo."},
    )
    await _nada_gravado(db, lote)


async def test_regras_puras():
    assert svc.tem_frete(Decimal("0.18")) and not svc.tem_frete(Decimal("0"))
    assert not svc.tem_frete(None)
    assert svc.departamento("celular") == "Celular"
    assert svc.origem_do_lote("abc") == "importacao_lote:abc"
    # M-875: 'frete' não pede o Fornecedor nem o Valor realizado.
    assert svc.conferir({"destino": "frete"}, Decimal("0.14"), Decimal("0")) == svc.Pagamento(
        None, "frete"
    )
    p = svc.conferir(
        {"fornecedor_id": "00000000-0000-0000-0000-000000000001", "destino": "CONTAS ",
         "prazo": {"parcelas": 2, "vencimento": "2027-01-31"}},
        Decimal("0.18"),
        Decimal("100"),
    )
    assert (p.destino, p.prazo) == ("contas", svc.Prazo(2, date(2027, 1, 31)))
    assert [(x.vencimento, x.valor) for x in svc.lancamentos(Decimal("100.01"), p.prazo)] == [
        (date(2027, 1, 31), Decimal("50.00")),
        (date(2027, 2, 28), Decimal("50.01")),
    ]


# ─── a migration ─────────────────────────────────────────────────────────────


async def test_migration_0623_so_cria_as_duas_colunas(db: AsyncSession):
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    (ponta,) = script.get_heads()
    assert "0623_import_lote_fornecedor_pagamento" in {
        r.revision for r in script.iterate_revisions(ponta, "base")
    }
    spec = importlib.util.spec_from_file_location("migration_0623", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0623"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".financeiro_agentes (id uuid PRIMARY KEY, papel text)'
        )
    )
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".import_lotes (id uuid PRIMARY KEY, nome text,'
            " frete_pct numeric)"
        )
    )
    await db.execute(
        text(
            f"INSERT INTO \"{rascunho}\".import_lotes VALUES"
            " ('00000000-0000-0000-0000-000000000001', 'AG299', 0.18)"
        )
    )
    await db.commit()

    def _rodar(passo):
        def _f(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, passo)()

        return _f

    async def _colunas() -> list[tuple]:
        r = await db.execute(
            text(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns"
                " WHERE table_schema = :s AND table_name = 'import_lotes' ORDER BY column_name"
            ),
            {"s": rascunho},
        )
        return [tuple(x) for x in r.all()]

    original = mod.SCHEMA
    mod.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar("upgrade"))
        await db.commit()
        assert await _colunas() == [
            ("fornecedor_id", "uuid", "YES"),
            ("frete_pct", "numeric", "YES"),
            ("id", "uuid", "NO"),
            ("nome", "text", "YES"),
            ("pagamento_destino", "text", "YES"),
        ]
        consulta = f'SELECT nome, fornecedor_id, pagamento_destino FROM "{rascunho}".import_lotes'
        linha = (await db.execute(text(consulta))).all()
        assert [tuple(x) for x in linha] == [("AG299", None, None)], "o lote de hoje não muda"
        # 'antes' = o lote fechado antes da M-753 e reaberto (gravado ao reabrir).
        for valor in ("frete", "contas", "antes"):
            await db.execute(
                text(f"UPDATE \"{rascunho}\".import_lotes SET pagamento_destino = '{valor}'")
            )
        with pytest.raises(Exception, match="pagamento_destino_valido"):
            await db.execute(
                text(f"UPDATE \"{rascunho}\".import_lotes SET pagamento_destino = 'outro'")
            )
        await db.rollback()
        conn = await db.connection()
        await conn.run_sync(_rodar("downgrade"))
        await db.commit()
        assert await _colunas() == [
            ("frete_pct", "numeric", "YES"),
            ("id", "uuid", "NO"),
            ("nome", "text", "YES"),
        ]
    finally:
        mod.SCHEMA = original
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
