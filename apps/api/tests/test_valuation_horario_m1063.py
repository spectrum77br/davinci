"""M-1063 (Prévia 156, 17/12/2026) — Valuation › Dashboard: GET
/api/financeiro/valuation/dashboard/horario, a soma das vendas por hora do dia (para escolher o
horário dos Ads), com as MESMAS séries do Dashboard (chave e nome). As vendas com hora vêm do ERP
(POST /api/erp-local/store-sales/por-hora, aqui dublê ou o ERP de verdade). Só dados FALSOS.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.services import pedidos_consulta
from tests.test_valuation_dashboard_m1062 import PERIODO, _admin, _base, _headers
from tests.test_valuation_dashboard_m1062 import dubles as dubles  # noqa: PLC0414 (o fixture)

URL = "/api/financeiro/valuation/dashboard/horario"


def _venda(hora, channel, valor, sku, categoria="Celular", descricao=""):
    return {
        "hora": hora,
        "channel": channel,
        "valor": str(valor),
        "itens": [{"sku": sku, "descricao": descricao, "categoria": categoria}],
    }


VENDAS = [
    _venda(12, "shopee", 300, "dg1.sp"),
    _venda(12, "shopee", 100, "dg1.sp"),
    _venda(13, "mercadolivre", 500, "dg2.pi"),
    _venda(22, "tiktok", 50, "zz9", descricao="Fone Qualquer - Preto"),
    # O 1º item que não é Acessório decide (a capa vem antes).
    {
        "hora": 18,
        "channel": "shopee",
        "valor": "70",
        "itens": [
            {"sku": "a001.sp", "descricao": "", "categoria": "Acessórios Celular"},
            {"sku": "dg2.pi", "descricao": "", "categoria": "Celular"},
        ],
    },
]


@pytest.fixture
def erp_vendas(monkeypatch):
    estado = {"vendas": list(VENDAS), "corpos": [], "fora": False}

    async def postar(rota, corpo):
        estado["corpos"].append((rota, corpo))
        if estado["fora"]:
            raise pedidos_consulta.ErpForaError
        return {"vendas": estado["vendas"]}

    monkeypatch.setattr(pedidos_consulta, "_postar", postar)
    return estado


@pytest.mark.asyncio
async def test_horario_conjunto_fortes_e_fracas(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    dubles,
    erp_vendas,
):
    await _base(db)
    auth_as(await _admin(db))
    r = await client.get(URL, params=PERIODO, headers=_headers())
    assert r.status_code == 200, r.text
    body = r.json()
    assert erp_vendas["corpos"] == [
        (
            "/api/erp-local/store-sales/por-hora",
            {"data_de": "2026-12-01", "data_ate": "2026-12-17"},
        )
    ]
    assert body["pedidos"] == 5
    horas = {h["hora"]: h for h in body["horas"]}
    assert len(body["horas"]) == 24
    assert horas[12] == {
        "hora": 12,
        "valor": 400.0,
        "pedidos": 2,
        "pct": round(400 / 1020 * 100, 2),
    }
    assert horas[13]["valor"] == 500.0
    # As 6 mais fortes, em ordem de hora (só as que venderam: 4 aqui); as 5 mais fracas.
    assert body["fortes"] == [12, 13, 18, 22]
    assert body["pct_fortes"] == 100.0
    assert body["fracas"] == [0, 1, 2, 3, 4]
    # Sem Comparar: uma série, a "total" do Dashboard.
    assert [(s["chave"], s["nome"]) for s in body["series"]] == [("total", "Total")]
    assert body["series"][0]["melhores"] == [12, 13, 18]


@pytest.mark.asyncio
async def test_horario_mesmas_series_do_dashboard(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    dubles,
    erp_vendas,
):
    await _base(db)
    auth_as(await _admin(db))
    params = {**PERIODO, "comparar": "produto"}
    dash = (
        await client.get("/api/financeiro/valuation/dashboard", params=params, headers=_headers())
    ).json()
    r = await client.get(URL, params=params, headers=_headers())
    assert r.status_code == 200, r.text
    series = r.json()["series"]
    # As mesmas chaves e nomes, na mesma ordem (o ranking é o do Dashboard, não o da hora); a venda
    # de um produto fora delas ("Fone Qualquer") vai para "Outros".
    assert [(s["chave"], s["nome"]) for s in series[:3]] == [
        (s["chave"], s["nome"]) for s in dash["series"]
    ]
    assert series[-1]["chave"] == "outros"
    por = {s["chave"]: s for s in series}
    a17 = {h["hora"]: h for h in por["produto=Uranyx A17"]["horas"]}
    assert (a17[13]["valor"], a17[18]["valor"]) == (500.0, 70.0)
    assert por["produto=Uranyx A17"]["melhores"] == [13, 18]
    assert {h["hora"] for h in por["outros"]["horas"] if h["valor"]} == {22}
    # O filtro vale igual: só a Shopee.
    r = await client.get(URL, params={**params, "plataformas": "shopee"}, headers=_headers())
    assert r.json()["pedidos"] == 3


@pytest.mark.asyncio
async def test_horario_sem_venda_e_erp_fora(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    dubles,
    erp_vendas,
):
    await _base(db)
    auth_as(await _admin(db))
    erp_vendas["vendas"] = []
    r = await client.get(URL, params=PERIODO, headers=_headers())
    body = r.json()
    assert body["pedidos"] == 0 and body["fortes"] == [] and body["fracas"] == []
    assert body["pct_fortes"] == 0.0
    assert all(h["valor"] == 0 and h["pct"] == 0 for h in body["horas"])
    assert body["series"][0]["melhores"] == []
    erp_vendas["fora"] = True
    r = await client.get(URL, params=PERIODO, headers=_headers())
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "erp_fora"
    assert (await client.get(URL, params=PERIODO)).status_code == 401
    erp_vendas["fora"] = False
    r = await client.get(URL, params={"agrupar": "x", **PERIODO}, headers=_headers())
    assert r.status_code == 200, "o agrupar não é parâmetro desta rota"


@pytest.mark.asyncio
async def test_horario_le_o_erp_de_verdade(
    tmp_path,
    monkeypatch,
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    dubles,
):
    """Ponta a ponta com a rota do ERP (a venda lida direto da conta, a hora em Brasília)."""
    import json
    from urllib.parse import urlsplit

    import httpx

    from app.config import get_settings
    from app.erp_local.api import create_app

    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    pedido = {
        "id": "S9",
        "status": "READY_TO_SHIP",
        "created_at": "2026-12-10T15:30:00+00:00",
        "total": {"amount": "321.00", "currency": "BRL"},
        "items": [
            {
                "line_id": "0",
                "listing_id": "L0",
                "variation_id": "0",
                "seller_sku": "dg1.sp",
                "quantity": 1,
                "unit_price": {"amount": "321.00", "currency": "BRL"},
            }
        ],
    }
    with base.connection() as edb:
        edb.execute("PRAGMA foreign_keys=OFF")
        edb.execute(
            "INSERT INTO native_order_observations VALUES (?,?,?,?,?,?,?,?)",
            ("S9-0", None, "shopee", "loja-x", "S9", "x", pedido["created_at"], json.dumps(pedido)),
        )
    monkeypatch.setattr(pedidos_consulta, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    auth_as(await _admin(db))
    r = await client.get(URL, params=PERIODO, headers=_headers())
    assert r.status_code == 200, r.text
    horas = {h["hora"]: h for h in r.json()["horas"]}
    assert horas[12]["valor"] == 321.0 and r.json()["pedidos"] == 1
