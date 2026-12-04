"""O Ads do Mercado Livre por dia e por centro de custo (continuação da M-426, migration 0564).

  • o exemplo do pedido (prévia, foto 4), da coleta ao Resumo;
  • a conta de um centro não pede anúncio;
  • a soma que não fecha vai para "0" (só da conta) e vira "—" nos dois centros;
  • a divisão que falhou deixa o dia nulo, e só ele é pedido de novo;
  • o dia regravado com outro total não usa a divisão velha;
  • banco sem a 0564: coleta, gasto e Resumo como antes;
  • a carga do que passou só simula, e o `gasto_ads` nunca muda.
Rede falsa (a de test_conferencia_coletores, no formato da doc do ML); valores inventados.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text

import app.services.marketing.ml_sync as ml_sync
import app.services.ml_ads as ml_ads_mod
from app.models import (
    Base,
    IntegrationPlatform,
    MarketingAccount,
    MarketingGastoDia,
    Product,
    ProductLink,
    Segment,
    UserRole,
)
from app.services.conferencia_shopee import ads_ml
from tests.test_conferencia_coletores import FakeML, _AsyncClientReal, _grupo, _metr
from tests.test_conferencia_m423 import _loja, _pedido
from tests.test_conferencia_resumo import NADA, _numeros, _rodada, _ver
from tests.test_conferencia_shopee_migration import _VERSOES, _carregar

pytestmark = pytest.mark.asyncio

AGORA = datetime(2026, 12, 3, 16, 30, tzinfo=UTC)
D29, D30, D1, D2 = (date(2026, 11, 29) + timedelta(days=i) for i in range(4))
VAZIO = _metr(0, 0, 0.0, 0.0, 0)


@pytest.fixture
async def fake_ml(db, monkeypatch):
    await db.execute(delete(MarketingAccount))
    await db.commit()
    fake = FakeML()
    fake.diario, fake.grupos, fake.anuncios = {}, {}, {}

    def fabrica(*args, **kwargs):
        return _AsyncClientReal(*args, **{**kwargs, "transport": httpx.MockTransport(fake)})

    monkeypatch.setattr(httpx, "AsyncClient", fabrica)
    monkeypatch.setattr(ml_ads_mod, "_RATE_LIMIT_SECONDS", 0)
    creds = {"access_token": "tok", "refresh_token": "rt", "expires_at": 4102444800}
    monkeypatch.setattr(ml_sync, "decrypt_json", lambda blob: dict(creds))
    yield fake
    await db.rollback()
    await db.execute(delete(MarketingAccount))
    await db.commit()


def _dia(fake: FakeML, dia: date, total: dict, *grupos: dict) -> None:
    fake.diario[dia.isoformat()] = {"date": dia.isoformat(), **total}
    fake.grupos[dia.isoformat()] = list(grupos)


def _capinha(*numeros) -> dict:
    return _grupo(11, "ITEM", "MLB1", "Capinha", _metr(*numeros))


def _kit(*numeros) -> dict:
    """Grupo de variações: o título não diz que é eletro, o produto diz."""
    return _grupo(12, "FAMILY", "777", "Kit Cozinha", _metr(*numeros))


@pytest.fixture
async def fiore(db, make_user, fake_ml):
    """A Fiore (Celular e Eletro) com os 4 dias do exemplo no Mercado Livre."""
    dono = await make_user(role=UserRole.ADMIN)
    loja = await _loja(db, dono, "ml", "Fiore", "Celular", "Eletro", bling="L1")
    await _rodada(db, "ml", datetime(2026, 12, 2, 17, tzinfo=UTC), Fiore=_numeros(afiliados=None))
    produto = Product(user_id=dono.id, sku="uaf001", name="Air Fryer")
    db.add(produto)
    await db.flush()
    db.add(
        ProductLink(
            user_id=dono.id,
            product_id=produto.id,
            integration_id=loja.integration_id,
            platform=IntegrationPlatform.ML,
            external_id="MLB2",
        )
    )
    for n, dia in enumerate((D29, D30, D1, D2)):
        await _pedido(db, n + 1, "L1", "1000.00", ("dg053.sp", "1000.00", 1), dia=dia)
    fake_ml.anuncios["12"] = [{"item_id": "MLB2", "title": "Kit Cozinha"}]
    _dia(fake_ml, D29, VAZIO, _capinha(0, 0, 0.0, 0.0, 0))
    _dia(
        fake_ml, D30, _metr(900, 100, 50.0, 300.0, 3),
        _capinha(700, 80, 40.0, 200.0, 2), _kit(200, 20, 10.0, 100.0, 1),
    )  # fmt: skip
    _dia(
        fake_ml, D1, _metr(5100, 510, 60.5, 80.0, 1),
        _capinha(5000, 500, 50.25, 0.0, 0), _kit(100, 10, 10.25, 80.0, 1),
    )  # fmt: skip
    _dia(
        fake_ml, D2, _metr(7100, 710, 80.0, 150.0, 1),
        _capinha(7000, 700, 70.0, 150.0, 1), _kit(100, 10, 10.0, 0.0, 0),
    )  # fmt: skip
    return loja


async def _coletar(db, loja) -> None:
    """A coleta normal do Marketing (a de 30 em 30 min)."""
    r = await ml_sync.sync_ml_integration(db, loja.integration_id, agora=AGORA)
    assert r["status"] == "ok", r


async def _dias(db) -> dict[date, MarketingGastoDia]:
    linhas = await db.execute(
        select(MarketingGastoDia).execution_options(populate_existing=True)
    )
    return {linha.dia: linha for linha in linhas.scalars()}


async def _celular_e_eletro(db) -> tuple[str, str]:
    ids = dict((await db.execute(select(Segment.name, Segment.id))).all())
    return str(ids["Celular"]), str(ids["Eletro"])


def _dias_pedidos(fake: FakeML) -> list[str]:
    return [r.url.params["date_from"] for r in fake.chamadas("ad_groups/search")]


async def test_exemplo_do_pedido(db, fiore, fake_ml):
    await _coletar(db, fiore)
    assert fake_ml.chamadas("ad_groups") == []  # a coleta não ganha chamada
    antes = await _ver(db, "ml", "diario")
    assert antes["linha"]["vendas_ads"] == {
        "Celular": [0.0, None, None, None],
        "Eletro": [0.0, None, None, None],
        "Geral": [0.0, 300.0, 80.0, 150.0],
    }

    (r,) = await ads_ml.atualizar(agora=AGORA)
    assert (r["conta"], r["faltavam"], r["divididos"], r["so_da_conta"]) == ("Fiore", 3, 3, 0)
    # O dia zerado não é pedido; os itens do kit, uma vez só.
    assert _dias_pedidos(fake_ml) == ["2026-11-30", "2026-12-01", "2026-12-02"]
    assert r["chamadas"] == 5
    r = await _ver(db, "ml", "diario")
    celular = {chave: colunas["Celular"] for chave, colunas in r["linha"].items()}
    assert celular["invest_ads"] == [0.0, 40.0, 50.25, 70.0]
    assert celular["impressoes_ads"] == [0, 700, 5000, 7000]
    assert celular["conversao_ads"] == [None, 2.5, 0.0, 0.14]
    assert celular["pct_investimento"] == [0.0, 4.0, 5.03, 7.0]
    assert r["var"]["conversao_ads"]["Celular"] == 0.14
    assert r["linha"]["vendas_ads"] == {
        "Celular": [0.0, 200.0, 0.0, 150.0],
        "Eletro": [0.0, 100.0, 80.0, 0.0],
        "Geral": [0.0, 300.0, 80.0, 150.0],
    }
    assert r["linha"]["conversao_ads"]["Eletro"] == [None, 5.0, 10.0, 0.0]
    assert r["linha"]["conversao_ads"]["Geral"] == [None, 3.0, 0.2, 0.14]

    # Nada mudou: a rodada seguinte não chama o ML.
    feitas = len(fake_ml.feitos)
    assert (await ads_ml.atualizar(agora=AGORA))[0]["chamadas"] == 0
    assert len(fake_ml.feitos) == feitas


async def test_conta_de_um_centro_nao_pede_os_anuncios(db, make_user, fake_ml):
    dono = await make_user(role=UserRole.ADMIN)
    kia = await _loja(db, dono, "ml", "Kia", "Celular", bling="L1")
    await _rodada(db, "ml", datetime(2026, 12, 2, 17, tzinfo=UTC), Kia=_numeros(afiliados=None))
    for dia in (D29, D30, D1, D2):
        _dia(fake_ml, dia, _metr(1000, 100, 10.0, 90.0, 2))
    await _coletar(db, kia)
    assert await ads_ml.atualizar(agora=AGORA) == []
    assert fake_ml.chamadas("ad_groups") == []
    r = await _ver(db, "ml", "diario")
    assert r["linha"]["vendas_ads"]["Celular"] == [90.0] * 4
    assert r["linha"]["conversao_ads"]["Celular"] == [2.0] * 4


async def test_soma_que_nao_fecha_fica_so_na_conta(db, fiore, fake_ml):
    # 30/11: os anúncios somam 1 centavo a menos (arredondamento) e 5 cliques a menos.
    fake_ml.grupos["2026-11-30"] = [
        _capinha(700, 75, 39.99, 200.0, 2), _kit(200, 20, 10.0, 100.0, 1),
    ]  # fmt: skip
    # 01/12: os anúncios somam mais unidades que o dia.
    fake_ml.grupos["2026-12-01"] = [
        _capinha(5000, 500, 50.25, 0.0, 1), _kit(100, 10, 10.25, 80.0, 1),
    ]  # fmt: skip
    await _coletar(db, fiore)
    await ads_ml.atualizar(agora=AGORA)
    celular, eletro = await _celular_e_eletro(db)
    dias = await _dias(db)
    assert dias[D30].por_centro == {
        celular: {
            "gasto_ads": 40.0, "vendas_ads": 200.0, "impressoes": 700, "cliques": 75, "unidades": 2,
        },
        eletro: {
            "gasto_ads": 10.0, "vendas_ads": 100.0, "impressoes": 200, "cliques": 20, "unidades": 1,
        },
        "0": {"cliques": 5},
    }  # fmt: skip
    assert dias[D1].por_centro["0"] == {"unidades": 1}
    assert dias[D1].por_centro[celular]["unidades"] == dias[D1].por_centro[eletro]["unidades"] == 0
    r = await _ver(db, "ml", "diario")
    assert r["linha"]["invest_ads"]["Celular"] == [0.0, 40.0, 50.25, 70.0]
    assert r["linha"]["conversao_ads"] == {
        "Celular": [None, None, None, 0.14],
        "Eletro": [None, None, None, 0.0],
        "Geral": [None, 3.0, 0.2, 0.14],
    }


async def test_falha_na_divisao_deixa_o_dia_nulo(db, fiore, fake_ml):
    fake_ml.grupos_erro["2026-12-01"] = (500, {"error": "internal_error"})
    await _coletar(db, fiore)
    (r,) = await ads_ml.atualizar(agora=AGORA)
    assert (r["faltavam"], r["divididos"]) == (3, 2)
    dia = (await _dias(db))[D1]
    assert (dia.por_centro, dia.separado_em) == (None, None)
    assert (dia.gasto_ads, dia.vendas_ads, dia.unidades) == (Decimal("60.50"), Decimal(80), 1)
    r = await _ver(db, "ml", "diario")
    assert r["linha"]["invest_ads"]["Celular"] == [0.0, 40.0, None, 70.0]
    assert r["linha"]["invest_ads"]["Geral"] == [0.0, 50.0, 60.5, 80.0]

    # API fora do ar: a conta vira erro e nada é mexido. Na volta, só o dia que faltou.
    fake_ml.anunciante, certo = (500, {"error": "internal_error"}), fake_ml.anunciante
    assert (await ads_ml.atualizar(agora=AGORA))[0] == {
        "conta": "Fiore", "erro": "500 internal_error",
    }  # fmt: skip
    fake_ml.anunciante = certo
    fake_ml.grupos_erro.clear()
    fake_ml.feitos.clear()
    await ads_ml.atualizar(agora=AGORA)
    assert _dias_pedidos(fake_ml) == ["2026-12-01"]
    r = await _ver(db, "ml", "diario")
    assert r["linha"]["invest_ads"]["Celular"] == [0.0, 40.0, 50.25, 70.0]


async def test_dia_regravado_refaz_a_divisao(db, fiore, fake_ml):
    await _coletar(db, fiore)
    await ads_ml.atualizar(agora=AGORA)
    # O ML reviu a venda de 30/11: mais uma, de R$ 50,00.
    _dia(
        fake_ml, D30, _metr(900, 100, 50.0, 350.0, 4),
        _capinha(700, 80, 40.0, 250.0, 3), _kit(200, 20, 10.0, 100.0, 1),
    )  # fmt: skip
    await _coletar(db, fiore)
    r = await _ver(db, "ml", "diario")
    assert r["linha"]["vendas_ads"]["Celular"] == [0.0, None, 0.0, 150.0]
    assert r["linha"]["vendas_ads"]["Geral"] == [0.0, 350.0, 80.0, 150.0]
    assert r["linha"]["invest_ads"]["Celular"] == [0.0, 40.0, 50.25, 70.0]  # o gasto não mudou
    fake_ml.feitos.clear()
    await ads_ml.atualizar(agora=AGORA)
    assert _dias_pedidos(fake_ml) == ["2026-11-30"]
    r = await _ver(db, "ml", "diario")
    assert r["linha"]["vendas_ads"]["Celular"] == [0.0, 250.0, 0.0, 150.0]


async def _colunas(db) -> list[tuple]:
    linhas = await db.execute(
        text(
            "SELECT column_name, udt_name, is_nullable, column_default, numeric_precision,"
            " numeric_scale FROM information_schema.columns"
            " WHERE table_schema = :s AND table_name = 'marketing_gasto_dia' ORDER BY 1"
        ),
        {"s": Base.metadata.schema},
    )
    return [tuple(linha) for linha in linhas]


async def test_codigo_novo_com_o_banco_antigo(db, fiore, fake_ml):
    migration = _carregar(_VERSOES / "0564_ads_ml_dia.py")
    migration.SCHEMA = Base.metadata.schema

    async def rodar(passo: str) -> None:
        def _rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(migration, passo)()

        await (await db.connection()).run_sync(_rodar)
        await db.commit()

    do_model = await _colunas(db)
    await rodar("downgrade")
    try:
        assert len(await _colunas(db)) == len(do_model) - 6
        await _coletar(db, fiore)
        assert (await ads_ml.atualizar(agora=AGORA))[0]["dias"] == 0
        assert (await ads_ml.atualizar(90, reler=True, agora=AGORA))[0]["dias"] == 0
        assert fake_ml.chamadas("ad_groups") == []
        r = await _ver(db, "ml", "diario")
        assert r["linha"]["invest_ads"]["Geral"] == [0.0, 50.0, 60.5, 80.0]
        assert r["linha"]["invest_ads"]["Celular"] == [0.0, None, None, None]
        assert r["linha"]["vendas_ads"]["Geral"] == NADA
    finally:
        await db.rollback()
        await rodar("upgrade")
    assert await _colunas(db) == do_model
    assert (await _dias(db))[D1].gasto_ads == Decimal("60.50")


async def test_carga_do_que_passou(db, fiore, fake_ml):
    conta = MarketingAccount(
        integration_id=fiore.integration_id, name="Fiore", platform="ml", department="geral",
        acos_target=7.0,
    )  # fmt: skip
    db.add(conta)
    await db.flush()
    velho, sem_linha = date(2026, 10, 10), date(2026, 10, 11)
    # O que a coleta de antes gravou: só o gasto. O ML de hoje diz 12,00.
    for dia, gasto in ((velho, "11.00"), (D30, "50.00")):
        db.add(
            MarketingGastoDia(
                marketing_account_id=conta.id, dia=dia, gasto_ads=Decimal(gasto), origem="ml_ads"
            )
        )
    await db.commit()
    for dia in (velho, sem_linha):
        _dia(fake_ml, dia, _metr(100, 10, 12.0, 30.0, 1), _capinha(100, 10, 12.0, 30.0, 1))

    (simulado,) = await ads_ml.atualizar(90, reler=True, gravar=False, agora=AGORA)
    assert (simulado["dias"], simulado["divididos"]) == (2, 2)
    assert {d.vendas_ads for d in (await _dias(db)).values()} == {None}

    assert await ads_ml.atualizar(90, reler=True, agora=AGORA) == [simulado]
    dias = await _dias(db)
    assert sorted(dias) == [velho, D30]  # dia sem linha não é criado
    assert [dias[d].gasto_ads for d in (velho, D30)] == [Decimal("11.00"), Decimal("50.00")]
    assert [dias[d].vendas_ads for d in (velho, D30)] == [Decimal(30), Decimal(300)]
    celular, _ = await _celular_e_eletro(db)
    assert dias[velho].por_centro["0"] == {"gasto_ads": 11.0}  # não fecha com o gasto gravado
    assert dias[velho].por_centro[celular]["vendas_ads"] == 30.0
    # De novo: relê o total e não divide nada.
    assert (await ads_ml.atualizar(90, reler=True, agora=AGORA))[0]["faltavam"] == 0


async def test_rodada_do_worker(db, fiore, monkeypatch):
    from app import worker

    (rodada,) = [c for c in worker.WorkerSettings.cron_jobs if "ads_ml_centros" in c.name]
    # Longe da coleta (:05/:35) e da renovação do token do ML (:00/:30).
    assert (rodada.hour, rodada.minute) == ({13, 16, 20}, 47)
    monkeypatch.setattr(ads_ml, "hoje_brt", lambda agora: AGORA.date())
    await _coletar(db, fiore)
    for ligado in (False, True):
        monkeypatch.setattr(worker._settings, "enable_marketing", ligado)
        await worker.marketing_ads_ml_centros({})
        assert ((await _dias(db))[D2].por_centro is not None) == ligado
