"""M-1062 (Prévia 156, 17/12/2026) — Valuation › Dashboard: GET /api/financeiro/valuation/dashboard.

A régua é a da Margem operacional do Resumo (situações _VAL_SIT_MARGEM, sem as lojas internas,
Faturamento = valorbase ou total; Rentabilidade = Faturamento − custo − frete − comissão), com o
rateio do pedido de vários itens pelo peso itemvalor × quantidade (0113). O estoque que sobrou vem
do Estoque do DaVinci (services/valuation_estoque_erp, aqui dublê). Só dados FALSOS.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, Company, Store, User, UserRole, UserStatus
from app.models.enums import Marketplace
from app.routers.financeiro import _make_valuation_token
from app.services import centro_custo_acesso, custo_do_estoque, valuation_dashboard
from app.services.valuation_estoque_erp import valores_do_estoque as valores_de_verdade

SP = ZoneInfo("America/Sao_Paulo")
CELULAR = uuid.UUID("00000000-0000-0000-0000-0000000000c1")
MALA = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
NOMES = {
    "dg1.sp": "Uranyx F109S 24.256 - Preto",
    "dg1": "Uranyx F109S 24.256 - Azul",
    "a001.sp": "Capa Silicone",
    "a001": "Capa Silicone",
    "dg2.pi": "Uranyx A17 + Capa",
    "dg2": "Uranyx A17",
    "b7.cd": "Mala Onda SALVADO*",
    "b7": "Mala Onda",
}
CENTROS = {
    "dg1.sp": CELULAR,
    "dg1": CELULAR,
    "dg2.pi": CELULAR,
    "dg2": CELULAR,
    "b7.cd": MALA,
    "b7": MALA,
}
NOME_CENTRO = {CELULAR: "Celular", MALA: "Mala"}
URL = "/api/financeiro/valuation/dashboard"
PERIODO = {"inicio": "2026-12-01", "fim": "2026-12-17"}


@pytest.fixture
def dubles(monkeypatch):
    """O nome do Estoque, o centro de custo e o estoque do ERP, dublês."""
    estado = {"estoque": {"dg1": "1000", "dg2": "260", "a001": "40", "x9": None}, "lidos": []}

    async def nomes(_session, skus):
        return {s: NOMES[s] for s in skus if s in NOMES}

    async def centros(_session, skus):
        if estado.get("centro_fora"):
            raise RuntimeError("sem leitura")
        return {
            s: (
                SimpleNamespace(id=CENTROS[s], nome=NOME_CENTRO[CENTROS[s]])
                if s in CENTROS
                else None
            )
            for s in skus
        }

    async def valores(ate):
        estado["lidos"].append(ate)
        bruto = estado["estoque"]
        if bruto is None:
            return None
        return {n: (None if v is None else Decimal(v)) for n, v in bruto.items()}

    monkeypatch.setattr(custo_do_estoque, "nomes_dos_codigos", nomes)
    monkeypatch.setattr(centro_custo_acesso, "centros_em_lotes", centros)
    monkeypatch.setattr(valuation_dashboard, "valores_do_estoque", valores)
    return estado


async def _admin(db: AsyncSession, role=UserRole.ADMIN) -> User:
    email = f"dash-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        role=role,
        status=UserStatus.ACTIVE,
        permissions={},
        sales_teams=None,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


def _headers() -> dict[str, str]:
    token, _ = _make_valuation_token()
    return {"X-Valuation-Token": token}


async def _lojas(db: AsyncSession) -> None:
    for i, (mkt, loja) in enumerate(((Marketplace.SHOPEE, 7001), (Marketplace.ML, 7002))):
        c = Company(razao_social=f"EMPRESA {i}", apelido=f"emp-{uuid.uuid4().hex[:6]}")
        db.add(c)
        await db.flush()
        db.add(Store(company_id=c.id, marketplace=mkt, bling_store_id=loja))
    await db.commit()


async def _pedido(
    db: AsyncSession,
    bling_id: int,
    dia: str,
    itens: list[dict],
    *,
    situacao: str = "83953",
    loja: str = "7001",
    valorbase: float | None = None,
    total: float = 0,
    frete: float = 0,
    comissao: float = 0,
) -> None:
    quando = datetime.fromisoformat(f"{dia}T12:00:00").replace(tzinfo=SP)
    for i, it in enumerate(itens):
        db.add(
            BlingOrder(
                bling_id=bling_id,
                numero=str(bling_id),
                item_index=i,
                situacao=situacao,
                data=quando,
                loja=loja,
                valorbase=None if valorbase is None else Decimal(str(valorbase)),
                total=Decimal(str(total)),
                custofrete=Decimal(str(frete)),
                taxacomissao=Decimal(str(comissao)),
                item_codigo=it["codigo"],
                item_descricao=it.get("descricao"),
                itemvalor=None if it.get("valor") is None else Decimal(str(it["valor"])),
                item_quantidade=it.get("qtd", 1),
                preco_custo=it.get("custo", 0),
                categoria_nome=it.get("categoria"),
            )
        )
    await db.commit()


async def _base(db: AsyncSession) -> None:
    """A: Shopee, 2 itens (pesos 300×2 e 100×4: 60% e 40%); B: ML, 1 item sem valorbase (vale o
    total); C (Em aberto), D (loja interna) e E (fora do período) ficam de fora."""
    await _lojas(db)
    await _pedido(
        db,
        9001,
        "2026-12-10",
        [
            {"codigo": "dg1.sp", "valor": 300, "qtd": 2, "custo": 200, "categoria": "Celular"},
            {
                "codigo": "a001.sp",
                "valor": 100,
                "qtd": 4,
                "custo": 10,
                "categoria": "Acessórios Celular",
            },
        ],
        valorbase=1000,
        frete=100,
        comissao=100,
    )
    await _pedido(
        db,
        9002,
        "2026-12-11",
        [{"codigo": "dg2.pi", "valor": 500, "custo": 300, "categoria": "Celular"}],
        situacao="15",
        loja="7002",
        valorbase=0,
        total=500,
        comissao=50,
    )
    await _pedido(
        db, 9003, "2026-12-12", [{"codigo": "dg1.sp", "custo": 1}], situacao="6", total=9999
    )
    await _pedido(
        db, 9004, "2026-12-12", [{"codigo": "dg1.sp", "custo": 1}], loja="205632678", total=9999
    )
    await _pedido(db, 9005, "2026-11-20", [{"codigo": "dg1.sp", "custo": 1}], total=9999)


async def _get(client: AsyncClient, **params):
    return await client.get(URL, params={**PERIODO, **params}, headers=_headers())


def test_produto_base_tira_cor_kit_e_salvado():
    pb = valuation_dashboard.produto_base
    assert pb("Uranyx F109S 24.256 - Preto") == "Uranyx F109S 24.256"
    assert pb("Uranyx A17 + Capa - Azul") == "Uranyx A17"
    assert pb("Mala Onda SALVADO*") == "Mala Onda"
    assert pb("Celular  AVULSO X1 sucata *") == "Celular X1"
    assert pb(None) == ""
    assert valuation_dashboard.acessorio("Acessórios Celular")
    assert valuation_dashboard.acessorio("acessorio")
    assert not valuation_dashboard.acessorio("Celular")


@pytest.mark.asyncio
async def test_dashboard_totais_rateio_e_estoque(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], dubles
):
    await _base(db)
    auth_as(await _admin(db))
    r = await _get(client)
    assert r.status_code == 200, r.text
    body = r.json()
    t = body["totais"]
    # A: fat 1000, custo 200×2 + 10×4 + 100 + 100 = 640 → rent 360; B: fat 500, custo 300 + 50.
    assert t["faturamento"] == 1500.0
    assert t["rentabilidade"] == 510.0
    assert t["rentabilidade_pct"] == 34.0
    assert t["custo_vendido"] == 740.0
    assert t["pedidos"] == 2
    # Estoque: 1000 + 260 + 40 (x9 desconhecido soma 0); 17 dias = 1 mês (mínimo).
    assert t["estoque_fim"] == 1300.0
    assert t["pct_vendido"] == round(740 / 2040 * 100, 2)
    assert t["meses_para_vender"] == round(1300 / 740, 2)
    assert dubles["lidos"] == [datetime(2026, 12, 17).date()]
    # Sem Comparar: uma série, "total", com um ponto por dia.
    assert [s["chave"] for s in body["series"]] == ["total"]
    pontos = body["series"][0]["pontos"]
    assert len(pontos) == 17 and pontos[0]["data"] == "2026-12-01"
    dia10 = next(p for p in pontos if p["data"] == "2026-12-10")
    assert dia10 == {
        "data": "2026-12-10",
        "faturamento": 1000.0,
        "rentabilidade": 360.0,
        "base": 1000.0,
        "custo_vendido": 440.0,
        "pedidos": 1,
    }
    # As opções: o que vendeu no período (plataforma na ordem do cadastro, produto sem cor/kit).
    assert body["opcoes"]["plataformas"] == [
        {"codigo": "ml", "nome": "ML"},
        {"codigo": "shopee", "nome": "Shopee"},
    ]
    assert body["opcoes"]["produtos"] == ["Capa Silicone", "Uranyx A17", "Uranyx F109S 24.256"]
    assert body["opcoes"]["centros"] == [
        {"id": str(CELULAR), "nome": "Celular"},
        {"id": "", "nome": "Sem centro de custo"},
    ]


@pytest.mark.asyncio
async def test_dashboard_por_mes(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], dubles
):
    await _base(db)
    auth_as(await _admin(db))
    r = await _get(client, agrupar="mes")
    assert r.status_code == 200, r.text
    pontos = r.json()["series"][0]["pontos"]
    assert [p["data"] for p in pontos] == ["2026-12-01"]
    assert pontos[0]["faturamento"] == 1500.0 and pontos[0]["pedidos"] == 2


@pytest.mark.asyncio
async def test_dashboard_comparar_produto_e_estoque_da_serie(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], dubles
):
    await _base(db)
    auth_as(await _admin(db))
    r = await _get(client, comparar="produto")
    assert r.status_code == 200, r.text
    series = {s["nome"]: s for s in r.json()["series"]}
    assert [s["nome"] for s in r.json()["series"]] == [
        "Uranyx F109S 24.256",
        "Uranyx A17",
        "Capa Silicone",
    ]
    f109 = series["Uranyx F109S 24.256"]
    assert f109["chave"] == "produto=Uranyx F109S 24.256"
    # O valor fica em cada item; o pedido conta para o 1º item que não é Acessório.
    assert f109["faturamento"] == 600.0 and f109["pedidos"] == 1
    assert series["Capa Silicone"]["faturamento"] == 400.0
    assert series["Capa Silicone"]["pedidos"] == 0
    # Estoque da série = o do produto dela (dg1 = 1000).
    assert f109["estoque_fim"] == 1000.0
    assert f109["pct_vendido"] == round(400 / 1400 * 100, 2)
    assert f109["meses_para_vender"] == 2.5
    assert series["Uranyx A17"]["estoque_fim"] == 260.0


@pytest.mark.asyncio
async def test_dashboard_comparar_produto_e_plataforma_nome_e_ordem(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], dubles
):
    await _base(db)
    auth_as(await _admin(db))
    r = await client.get(
        URL,
        params=[*PERIODO.items(), ("comparar", "produto"), ("comparar", "plataforma")],
        headers=_headers(),
    )
    assert r.status_code == 200, r.text
    primeira = r.json()["series"][0]
    assert primeira["nome"] == "Uranyx F109S 24.256 · Shopee"
    assert primeira["chave"] == "produto=Uranyx F109S 24.256|plataforma=shopee"
    assert r.json()["comparar"] == ["produto", "plataforma"]


@pytest.mark.asyncio
async def test_dashboard_filtros(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], dubles
):
    await _base(db)
    auth_as(await _admin(db))
    r = await _get(client, produtos="Uranyx F109S 24.256")
    t = r.json()["totais"]
    assert (t["faturamento"], t["pedidos"], t["estoque_fim"]) == (600.0, 1, 1000.0)
    # Plataforma não separa o estoque: vale o conjunto.
    r = await _get(client, plataformas="shopee")
    t = r.json()["totais"]
    assert (t["faturamento"], t["pedidos"], t["estoque_fim"]) == (1000.0, 1, 1300.0)
    r = await _get(client, centros=str(CELULAR))
    t = r.json()["totais"]
    assert (t["faturamento"], t["pedidos"], t["estoque_fim"]) == (1100.0, 2, 1260.0)
    # Os dois produtos, como chave repetida.
    r = await client.get(
        URL,
        params=[*PERIODO.items(), ("produtos", "Uranyx A17"), ("produtos", "Capa Silicone")],
        headers=_headers(),
    )
    t = r.json()["totais"]
    assert (t["faturamento"], t["pedidos"], t["estoque_fim"]) == (900.0, 1, 300.0)
    # As opções não mudam com o filtro.
    assert len(r.json()["opcoes"]["produtos"]) == 3


@pytest.mark.asyncio
async def test_dashboard_cinco_series_e_outros(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], dubles
):
    await _lojas(db)
    estoque = {}
    for i in range(7):
        codigo = f"p{i}"
        NOMES[codigo] = f"Produto {i}"
        estoque[codigo] = str(100 * (i + 1))
        await _pedido(
            db, 9100 + i, "2026-12-05", [{"codigo": codigo, "custo": 10}], valorbase=1000 - i * 100
        )
    dubles["estoque"] = estoque
    try:
        auth_as(await _admin(db))
        r = await _get(client, comparar="produto")
        assert r.status_code == 200, r.text
        series = r.json()["series"]
        assert [s["chave"] for s in series] == [
            *(f"produto=Produto {i}" for i in range(5)),
            "outros",
        ]
        outros = series[-1]
        assert outros["nome"] == "Outros"
        assert outros["faturamento"] == 900.0 and outros["pedidos"] == 2
        # Estoque dos Outros = o conjunto (2800) − as 5 (100+200+300+400+500).
        assert outros["estoque_fim"] == 1300.0
    finally:
        for i in range(7):
            NOMES.pop(f"p{i}", None)


@pytest.mark.asyncio
async def test_dashboard_estoque_null_antes_de_0312_e_erp_fora(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], dubles
):
    await _base(db)
    auth_as(await _admin(db))
    r = await client.get(
        URL, params={"inicio": "2026-11-01", "fim": "2026-11-30"}, headers=_headers()
    )
    t = r.json()["totais"]
    assert t["faturamento"] == 9999.0
    assert (t["estoque_fim"], t["pct_vendido"], t["meses_para_vender"]) == (None, None, None)
    assert dubles["lidos"] == [], "antes de 03/12 nem lê o ERP"
    dubles["estoque"] = None
    r = await _get(client)
    assert r.status_code == 200
    t = r.json()["totais"]
    assert (t["estoque_fim"], t["pct_vendido"], t["meses_para_vender"]) == (None, None, None)
    assert t["faturamento"] == 1500.0


@pytest.mark.asyncio
async def test_dashboard_acesso_parametros_e_centro_fora(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None], dubles
):
    auth_as(await _admin(db))
    assert (await client.get(URL, params=PERIODO)).status_code == 401
    for ruim in (
        {"inicio": "2026-12-10", "fim": "2026-12-01"},
        {"agrupar": "semana"},
        {"comparar": "conta"},
        {"inicio": "17/12/2026"},
        {"inicio": "2020-01-01", "fim": "2026-12-01"},
    ):
        r = await client.get(URL, params=ruim, headers=_headers())
        assert r.status_code == 422, (ruim, r.text)
    dubles["centro_fora"] = True
    await _base(db)
    r = await _get(client)
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "centro_indisponivel"
    auth_as(await _admin(db, role=UserRole.USER))
    assert (await _get(client)).status_code == 403


@pytest.mark.asyncio
async def test_valores_do_estoque_le_a_rota_do_erp(tmp_path, monkeypatch):
    """O serviço lê a rota de verdade do ERP (pela rede interna, como pedidos_consulta._ler); ERP
    fora = None (a tela mostra "—", nunca zero)."""
    from urllib.parse import urlsplit

    import httpx

    from app.config import get_settings
    from app.erp_local import estoque_valores
    from app.erp_local.api import create_app
    from app.services import pedidos_consulta, valuation_estoque_erp

    # Revisão da M-1062: a rota do ERP só deixa ler, além de admin e Compras, o ator do DaVinci;
    # é o que pedidos_consulta._ler manda (o portão está ligado abaixo: um ator diferente = 403).
    assert estoque_valores.ATOR_DAVINCI == pedidos_consulta.ATOR_ERP

    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    with base.connection() as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("INSERT INTO products VALUES ('dg77','dg77','simple','[]')")
        db.execute("INSERT INTO product_pricing VALUES ('dg77',NULL,'12.5')")
        db.execute("INSERT INTO balances VALUES ('dg77','geral','4','0')")
    monkeypatch.setattr(pedidos_consulta, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    # O conftest troca o serviço por "ERP fora" (sem rede); aqui vale o de verdade.
    monkeypatch.setattr(valuation_estoque_erp, "valores_do_estoque", valores_de_verdade)
    lidos = await valuation_estoque_erp.valores_do_estoque(datetime(2026, 12, 17).date())
    assert lidos["dg77"] == Decimal("50.00")

    def fora(_request):
        raise httpx.ConnectError("sem rede")

    monkeypatch.setattr(pedidos_consulta, "_TRANSPORTE_ERP", httpx.MockTransport(fora))
    assert await valuation_estoque_erp.valores_do_estoque(datetime(2026, 12, 17).date()) is None
