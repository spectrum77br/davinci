"""M-1065 (Prévia 156, 17/12/2026) — Valuation › Resumo › Margem operacional por CATEGORIA: o Giro%
(passava de 100% com pouco estoque ou reposição) vira "% vendido" e entra "Meses p/ vender".

Regra do dono: "mostrar quantos % daquele produto foi vendido no estoque. Com isso eu consigo ter
uma estimativa de quantos meses eu preciso para vender totalmente o estoque".
  % vendido = vendido ÷ (vendido + estoque que sobrou no fim do mês) × 100 (nunca acima de 100%);
  Meses p/ vender = estoque que sobrou ÷ vendido do mês (no mês em andamento, o vendido é
  projetado: vendido até hoje ÷ dias passados × dias do mês).
Estoque: de 12/2026 em diante, o do Estoque do DaVinci por centro de custo (Celular/Mala/Eletro);
antes, a foto do Bling. ERP fora: "—" no mês, sem derrubar o Resumo. Só dados FALSOS.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.routers.financeiro import (
    _agg_to_secoes,
    _projecao_do_mes,
    _val_window_months,
    _vendido_e_meses,
)
from app.services import centro_custo_acesso, valuation_estoque_erp
from tests.test_valuation_margem import _admin, _estoque_snapshot, _headers, _pedido

SP = ZoneInfo("America/Sao_Paulo")
CENTRO = {"dg1": "Celular", "dg2": "Celular", "b7": "Mala", "e3": "Eletro", "i9": "Insumos"}


@pytest.fixture
def erp(monkeypatch):
    estado = {"valores": {"dg1": "1200", "dg2": "800", "b7": "500", "i9": "300", "x0": None}}
    estado["lidos"] = []

    async def valores(ate):
        estado["lidos"].append(ate)
        if estado["valores"] is None:
            return None
        return {n: (None if v is None else Decimal(v)) for n, v in estado["valores"].items()}

    async def centros(_session, skus):
        return {s: (SimpleNamespace(nome=CENTRO[s]) if s in CENTRO else None) for s in skus}

    monkeypatch.setattr(valuation_estoque_erp, "valores_do_estoque", valores)
    monkeypatch.setattr(centro_custo_acesso, "centros_em_lotes", centros)
    return estado


def _secao(body: dict, mes: date) -> dict:
    return next(s for s in body["por_categoria"] if s["mes"] == mes.isoformat())


def _linha(secao: dict, grp: str) -> dict:
    return next(linha for linha in secao["linhas"] if linha["grp"] == grp)


def test_vendido_e_meses_regra():
    # Nunca passa de 100%: o Giro antigo daria 900 ÷ 100 = 900%.
    pct, meses = _vendido_e_meses(Decimal(900), Decimal(100), Decimal(1))
    assert pct == 90 and meses == Decimal(100) / Decimal(900)
    # Vendido 0: % = 0 e Meses "—"; sem estoque: os dois "—".
    assert _vendido_e_meses(Decimal(0), Decimal(500), Decimal(1)) == (0, None)
    assert _vendido_e_meses(Decimal(10), None, Decimal(1)) == (None, None)
    # Nada vendido e nada em estoque: sem conta.
    assert _vendido_e_meses(Decimal(0), Decimal(0), Decimal(1)) == (None, None)
    # Mês em andamento: 17 de 31 dias.
    assert _projecao_do_mes(date(2026, 12, 1), date(2026, 12, 17)) == Decimal(31) / Decimal(17)
    assert _projecao_do_mes(date(2026, 11, 1), date(2026, 12, 17)) == 1


def test_agg_to_secoes_mes_passado_com_foto_e_mes_em_andamento():
    nov, dez = date(2026, 11, 1), date(2026, 12, 1)
    linhas = [
        {"mes": nov, "grp": "Celular", "fat_margem": 1000, "custo_margem": 600, "custo_giro": 300},
        {"mes": dez, "grp": "Mala", "fat_margem": 500, "custo_margem": 200, "custo_giro": 170},
        {"mes": dez, "grp": "Outra", "fat_margem": 100, "custo_margem": 50, "custo_giro": 30},
    ]
    estoque = {nov: {"Celular": Decimal(1200)}, dez: {"Mala": Decimal(500)}}
    out = _agg_to_secoes(linhas, [nov, dez], estoque, hoje=date(2026, 12, 17))
    cel = out[0].linhas[0]
    assert (cel.pct_vendido, cel.meses_vender) == (20.0, 4.0)  # 300 ÷ 1500; 1200 ÷ 300
    mala = out[1].linhas[0]
    assert mala.pct_vendido == round(170 / 670 * 100, 2)
    # Projetado: 170 até o dia 17 → 170 ÷ 17 × 31 = 310 no mês; 500 ÷ 310.
    assert mala.meses_vender == round(500 / 310, 2)
    # Categoria fora de Celular/Mala/Eletro: "—"; o Total soma o vendido de TODAS as linhas.
    assert (out[1].linhas[1].pct_vendido, out[1].linhas[1].meses_vender) == (None, None)
    assert out[1].total_pct_vendido == round(200 / 700 * 100, 2)
    assert out[1].total_meses_vender == round(500 / (200 / 17 * 31), 2)
    # Sem o estoque (o bloco por plataforma): os dois vazios.
    sem = _agg_to_secoes(linhas, [nov, dez])
    assert sem[0].linhas[0].pct_vendido is None and sem[0].total_pct_vendido is None


@pytest.mark.asyncio
async def test_resumo_usa_o_estoque_do_davinci_por_centro(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], erp
):
    meses = _val_window_months()
    atual = meses[-1]
    if atual < date(2026, 12, 1):  # pragma: no cover — o relógio voltou
        pytest.skip("o mês corrente é de antes do Estoque do DaVinci")
    # Celular: vendido 600 (fat 1000); Mala: vendido 100 (fat 300).
    await _pedido(db, bling_id=8101, situacao="83953", categoria="Celular",
                  total=1000, preco_custo=100, qtd=6)
    await _pedido(db, bling_id=8102, situacao="83953", categoria="Mala",
                  total=300, preco_custo=50, qtd=2)
    auth_as(await _admin(db))
    r = await client.get("/api/financeiro/valuation", headers=_headers())
    assert r.status_code == 200, r.text
    hoje = datetime.now(SP).date()
    ultimo = date(atual.year, atual.month, calendar.monthrange(atual.year, atual.month)[1])
    assert ultimo in erp["lidos"], "o estoque do último dia do mês (o de agora, no mês corrente)"
    dias_do_mes = calendar.monthrange(atual.year, atual.month)[1]
    proj = dias_do_mes / hoje.day if hoje.replace(day=1) == atual else 1
    secao = _secao(r.json(), atual)
    cel, mala = _linha(secao, "Celular"), _linha(secao, "Mala")
    # Celular = dg1 + dg2 = 2000 (Insumos e o sem centro ficam fora; o desconhecido soma 0).
    assert cel["pct_vendido"] == round(600 / 2600 * 100, 2)
    assert cel["meses_vender"] == round(2000 / (600 * proj), 2)
    assert mala["pct_vendido"] == round(100 / 600 * 100, 2)
    assert mala["meses_vender"] == round(500 / (100 * proj), 2)
    assert secao["total_pct_vendido"] == round(700 / 3200 * 100, 2)
    assert secao["total_meses_vender"] == round(2500 / (700 * proj), 2)
    assert "total_giro" not in secao
    # O bloco por plataforma não tem nada disso.
    plat = next(s for s in r.json()["por_marketplace"] if s["mes"] == atual.isoformat())
    assert plat["total_pct_vendido"] is None


@pytest.mark.asyncio
async def test_resumo_erp_fora_fica_traco_sem_derrubar(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], erp
):
    erp["valores"] = None
    atual = _val_window_months()[-1]
    await _pedido(db, bling_id=8201, situacao="83953", categoria="Celular",
                  total=1000, preco_custo=100, qtd=6)
    auth_as(await _admin(db))
    r = await client.get("/api/financeiro/valuation", headers=_headers())
    assert r.status_code == 200, r.text
    secao = _secao(r.json(), atual)
    cel = _linha(secao, "Celular")
    assert (cel["pct_vendido"], cel["meses_vender"]) == (None, None)
    assert cel["rentabilidade"] == 400.0, "a margem segue"
    assert (secao["total_pct_vendido"], secao["total_meses_vender"]) == (None, None)


@pytest.mark.asyncio
async def test_resumo_mes_antes_de_dezembro_usa_a_foto_do_bling(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], erp
):
    primeiro = _val_window_months()[0]
    if primeiro >= date(2026, 12, 1):
        pytest.skip("a janela de 3 meses já não tem mês da foto do Bling")
    from sqlalchemy import text

    await _estoque_snapshot(db, por_local={"SP": {"qtd": 1, "valor": 1200}})
    await db.execute(
        text("UPDATE valuation_estoque_bling_diario SET data = :d"),
        {"d": date(primeiro.year, primeiro.month, 28)},
    )
    await db.commit()
    from app.models import BlingOrder

    db.add(BlingOrder(
        bling_id=8301, numero="8301", item_codigo="sku-8301", item_index=0, situacao="83953",
        data=datetime(primeiro.year, primeiro.month, 10, 12, tzinfo=SP), loja="5001",
        categoria_nome="Celular", preco_custo=100, item_quantidade=3, total=Decimal("1000"),
    ))
    await db.commit()
    auth_as(await _admin(db))
    r = await client.get("/api/financeiro/valuation", headers=_headers())
    assert r.status_code == 200, r.text
    cel = _linha(_secao(r.json(), primeiro), "Celular")
    assert (cel["pct_vendido"], cel["meses_vender"]) == (20.0, 4.0)  # 300 ÷ 1500; 1200 ÷ 300
    assert primeiro not in erp["lidos"]
