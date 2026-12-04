"""O Resumo da Conferência (M-426): 10 linhas nos 4 últimos períodos fechados, por centro de custo.

  • os períodos dos 4 modos (virada de ano, domingo) e a variação (anterior 0, menos de 0,05%);
  • Shopee semanal: soma conta a conta dos relatórios semanais (o mais novo; parcial não vale);
    conta lida em parte dos períodos, lida só antes, nunca lida; semana ainda sem relatório;
  • ML e Amazon: venda dos pedidos (antes de 24/10, Celular e Eletro juntos), Ads por dia do ML,
    conta sem Mercado Ads = 0;
  • o histórico por dia liga sozinho (Shopee por dia, TikTok); período com parte dos dias = null;
  • eletro que o relatório não separou, conta sem loja do Bling e Bling parado = null, nunca 0;
  • conversão: pedidos ÷ cliques conta a conta, só de quem teve clique;
  • centro novo, nenhum centro, 403.
Só dados FALSOS.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.config import get_settings
from app.models import (
    BlingOrder,
    ConferenciaShopeeColeta,
    ConferenciaShopeeConta,
    ConferenciaShopeeExecucao,
    MarketingAccount,
    MarketingMetric,
    Segment,
    UserRole,
)
from app.routers import marketing_conferencia as mc
from app.services.conferencia_shopee import fila, historico, periodos, resumo
from tests.test_conferencia_m423 import _loja, _pedido
from tests.test_conferencia_shopee_fila import em_contas

pytestmark = pytest.mark.asyncio

API = "/api/marketing/conferencia-shopee"
AGORA = datetime(2026, 12, 3, 16, 30, tzinfo=UTC)
NADA = [None] * 4


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    from app.main import app

    if not any(getattr(r, "path", "").startswith(API) for r in app.routes):
        app.include_router(mc.router)


@pytest.fixture
async def admin(db, make_user, auth_as, monkeypatch):
    monkeypatch.setattr(mc, "_agora", lambda: AGORA)
    monkeypatch.setattr(get_settings(), "conferencia_shopee_threema", False)
    # O Bling está em dia: há pedido de ontem, de uma loja qualquer.
    await _pedido(db, 999, "outra", "1.00", ("dg053.sp", "1.00", 1), dia=date(2026, 12, 2))
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


def _numeros(
    *, vendas=1000.0, ads=(5000, 100, 50.0, 400.0, 4), afiliados=(300.0, 20.0, 3, 60), eletro=0.0
) -> Callable[[int], dict]:
    """Os números de uma semana (0 = a mais nova). `ads` = impressões, cliques, gasto, vendas e
    pedidos; `afiliados` = vendas, comissão, pedidos e cliques; `eletro` = quanto da venda é de
    air fryer."""

    def secao(chaves: str, valores: tuple | None) -> dict | None:
        return valores and dict(zip(chaves.split(), valores, strict=True))

    def semana(i: int) -> dict:
        itens = [{"item_id": "2", "nome": "Capinha", "categoria_id": 100013, "pedidos": 1}]
        itens[0]["valor"] = vendas - eletro
        if eletro:
            itens.append(
                {"item_id": "1", "nome": "Air Fryer", "categoria_id": 100010, "valor": eletro}
            )
        return {
            "vendas": {"valor": vendas, "pedidos": 10},
            "vendas_itens": itens,
            "ads": secao("impressoes cliques gasto vendas pedidos", ads),
            "afiliados": secao("vendas comissao pedidos cliques", afiliados),
            "avisos": [],
        }

    return semana


async def _rodada(db, plataforma: str, agora: datetime, tipo="semanal", sem_ads=(), **contas):
    """Uma rodada pronta. {conta: números da semana i}; texto = a coleta falhou com esse erro."""
    semanas = periodos.semanas(tipo, agora.date())
    ex = ConferenciaShopeeExecucao(
        plataforma=plataforma,
        tipo=tipo,
        origem="manual",
        semanas=semanas,
        afiliados_ate=date.fromisoformat(semanas[0]["fim"]),
        esperar_afiliados_ate=agora,
        corte=agora,
        prazo=agora,
        criado_em=agora,
    )
    db.add(ex)
    await db.flush()
    for nome, numeros in contas.items():
        conta = (
            await db.execute(
                select(ConferenciaShopeeConta).where(
                    ConferenciaShopeeConta.plataforma == plataforma,
                    ConferenciaShopeeConta.nome == nome,
                )
            )
        ).scalar_one()
        falhou = isinstance(numeros, str)
        dados = None
        if not falhou:
            dados = {
                "versao": 1,
                "sem_ads": nome in sem_ads,
                "semanas": [{**s, **numeros(i)} for i, s in enumerate(semanas)],
                "avisos": [],
            }
        db.add(
            ConferenciaShopeeColeta(
                execucao_id=ex.id,
                conta_id=conta.id,
                nome=nome,
                grupo=conta.grupo,
                status="erro" if falhou else "ok",
                erro=numeros if falhou else None,
                dados=dados,
                concluido_em=agora,
            )
        )
    await db.flush()
    await fila.finalizar(db, ex, agora)
    await db.commit()


async def _ver(db, plataforma="shopee", modo="semanal", *centros: str, agora=AGORA) -> dict:
    """O Resumo com os centros pelo nome: `linha["vendas_periodo"]["Celular"]` = os 4 períodos."""
    ids = dict((await db.execute(select(Segment.name, Segment.id))).all())
    r = await resumo.montar(
        db, plataforma, modo, ",".join(str(ids[c]) for c in centros) if centros else None, agora
    )
    colunas = {**{c["nome"]: c["id"] for c in r["centros"]}, "Geral": "geral"}
    r["linha"] = {
        x["chave"]: {nome: [p[c] for p in x["valores"]] for nome, c in colunas.items()}
        for x in r["linhas"]
    }
    r["var"] = {
        x["chave"]: {nome: x["variacao"]["valores"][c] for nome, c in colunas.items()}
        for x in r["linhas"]
    }
    return r


# ───────────────────────────────────────────────────────────── contas puras


@pytest.mark.parametrize(
    ("modo", "hoje", "rotulos"),
    [
        ("diario", date(2026, 12, 3), ["29/11", "30/11", "01/12", "02/12"]),
        (
            "semanal",
            date(2026, 12, 3),
            ["01/11 a 07/11", "08/11 a 14/11", "15/11 a 21/11", "22/11 a 28/11"],
        ),
        (
            "quinzenal",
            date(2026, 12, 3),
            ["01/10 a 15/10", "16/10 a 31/10", "01/11 a 15/11", "16/11 a 30/11"],
        ),
        ("mensal", date(2026, 12, 3), ["ago/2026", "set/2026", "out/2026", "nov/2026"]),
        # Domingo fecha a semana que acabou ontem.
        (
            "semanal",
            date(2026, 12, 6),
            ["08/11 a 14/11", "15/11 a 21/11", "22/11 a 28/11", "29/11 a 05/12"],
        ),
        # Virada de ano; dia 16 abre a segunda quinzena.
        ("diario", date(2027, 1, 2), ["29/12", "30/12", "31/12", "01/01"]),
        (
            "semanal",
            date(2027, 1, 3),
            ["06/12 a 12/12", "13/12 a 19/12", "20/12 a 26/12", "27/12 a 02/01"],
        ),
        (
            "quinzenal",
            date(2027, 1, 16),
            ["16/11 a 30/11", "01/12 a 15/12", "16/12 a 31/12", "01/01 a 15/01"],
        ),
        ("mensal", date(2027, 1, 2), ["set/2026", "out/2026", "nov/2026", "dez/2026"]),
    ],
)
async def test_periodos_fechados(modo, hoje, rotulos):
    saida = resumo.periodos_fechados(modo, hoje)
    assert [p.rotulo for p in saida] == rotulos
    # Colados um no outro e todos antes de hoje.
    assert all(
        a.fim + timedelta(days=1) == b.inicio for a, b in zip(saida, saida[1:], strict=False)
    )
    assert saida[-1].fim < hoje


@pytest.mark.parametrize(
    ("ultimo", "anterior", "tipo", "esperado"),
    [
        ("85710.67", "64451.33", "dinheiro", 33.0),
        ("0.14", "0", "porcentagem", 0.14),  # em taxa, anterior 0 vale
        ("10", "0", "dinheiro", None),
        ("0", "10", "inteiro", -100.0),
        ("9999", "10000", "dinheiro", 0.0),  # menos de 0,05%
        ("1.234", "1.238", "porcentagem", 0.0),  # menos de 0,005 p.p.
        (None, "10", "dinheiro", None),
        ("10", None, "porcentagem", None),
    ],
)
async def test_variacao(ultimo, anterior, tipo, esperado):
    v = resumo.variacao(ultimo and Decimal(ultimo), anterior and Decimal(anterior), tipo)
    assert v == esperado
    assert str(v) != "-0.0"


# ───────────────────────────────────────────────────────────── Shopee


async def test_shopee_semanal_soma_conta_a_conta(client, db, admin):
    await _loja(db, admin, "shopee", "Barbosa", "Celular", "Eletro")
    await _loja(db, admin, "shopee", "Kia", "Celular")
    await _loja(db, admin, "shopee", "Vortan", "Mala")
    await _loja(db, admin, "shopee", "Desmarcada", "Celular", ativo=False)
    await _rodada(
        db,
        "shopee",
        datetime(2026, 12, 2, 17, 2, tzinfo=UTC),
        Barbosa=_numeros(vendas=2000.0, eletro=600.0),
        Kia=lambda i: _numeros(vendas=1000.0 if i == 0 else 500.0)(i),
        Vortan=_numeros(vendas=300.0, ads=(100, 0, 0.0, 0.0, 0)),
        Desmarcada=_numeros(vendas=9999.0),
    )
    # A parcial mais nova não entra.
    await _rodada(db, "shopee", AGORA, "parcial", Kia=_numeros(vendas=7.0))

    r = await _ver(db)
    assert [c["nome"] for c in r["centros"]] == ["Celular", "Eletro", "Mala"]
    vendas = r["linha"]["vendas_periodo"]
    assert vendas == {
        "Celular": [1900.0, 1900.0, 1900.0, 2400.0],
        "Eletro": [600.0] * 4,
        "Mala": [300.0] * 4,
        "Geral": [2800.0, 2800.0, 2800.0, 3300.0],
    }
    assert r["var"]["vendas_periodo"] == {
        "Celular": 26.3,
        "Eletro": 0.0,
        "Mala": 0.0,
        "Geral": 17.9,
    }
    assert r["linha"]["invest_ads"]["Geral"] == [100.0] * 4
    # (3 contas × 20 de afiliados + 100 de Ads) ÷ 3.300
    assert r["linha"]["pct_investimento"]["Geral"][-1] == 4.85
    # A Vortan não teve clique no Ads: "—" na Mala e fora da conta do Geral (8 ÷ 200).
    assert r["linha"]["conversao_ads"]["Mala"] == NADA
    assert r["linha"]["conversao_ads"]["Geral"] == [4.0] * 4
    assert r["linha"]["conversao_afiliados"]["Geral"] == [5.0] * 4
    # O relatório da Shopee não tem impressões de afiliados.
    assert r["linha"]["impressoes_afiliados"]["Geral"] == NADA
    assert r["fora"] == []

    so_celular = await _ver(db, "shopee", "semanal", "Celular")
    assert so_celular["linha"]["vendas_periodo"]["Geral"] == vendas["Celular"]

    corpo = (await client.get(f"{API}/resumo")).json()
    assert corpo == {k: v for k, v in r.items() if k not in ("linha", "var")}
    assert corpo["periodos"][-1] == {
        "inicio": "2026-11-22",
        "fim": "2026-11-28",
        "rotulo": "22/11 a 28/11",
    }
    assert corpo["variacao_rotulo"] == "Variação (22/11–28/11 × 15/11–21/11)"
    assert [x["tipo"] for x in corpo["linhas"]].count("porcentagem") == 3


async def test_shopee_conta_que_faltou_e_conta_de_fora(db, admin):
    for nome in ("Kia", "Eron", "Luno", "Nova"):
        await _loja(db, admin, "shopee", nome, "Celular")
    await _loja(db, admin, "shopee", "Vortan", "Mala")
    # A Luno só foi lida antes dos 4 períodos.
    await _rodada(db, "shopee", datetime(2026, 10, 28, 17, tzinfo=UTC), Luno=_numeros())
    await _rodada(
        db,
        "shopee",
        datetime(2026, 11, 25, 17, tzinfo=UTC),
        Kia=_numeros(),
        Eron=_numeros(),
        Vortan=_numeros(),
    )
    await _rodada(
        db,
        "shopee",
        datetime(2026, 12, 2, 17, tzinfo=UTC),
        Kia=_numeros(vendas=1100.0),
        Eron="sessão deslogada",
        Luno="sessão deslogada",
        Vortan=_numeros(vendas=200.0),
    )
    r = await _ver(db)
    # A semana 22–28/11 da Eron não existe: "—" no centro dela e no Geral. Nas outras, o relatório
    # novo manda na Kia e o antigo serve à Eron.
    assert r["linha"]["vendas_periodo"] == {
        "Celular": [2100.0, 2100.0, 2100.0, None],
        "Mala": [200.0] * 4,
        "Geral": [2300.0, 2300.0, 2300.0, None],
    }
    assert r["var"]["vendas_periodo"] == {"Celular": None, "Mala": 0.0, "Geral": None}
    assert r["fora"] == [
        {"conta": "Luno", "motivo": "sessão deslogada"},
        {"conta": "Nova", "motivo": None},
    ]
    assert r["atualizado_texto"] == "Atualizado em 02/12/2026 às 14:00"

    # Domingo: a semana que fechou ontem ainda não tem relatório.
    dia_6 = datetime(2026, 12, 6, 15, tzinfo=UTC)
    domingo = await _ver(db, "shopee", "semanal", "Mala", agora=dia_6)
    assert domingo["linha"]["vendas_periodo"]["Mala"] == [200.0, 200.0, 200.0, None]


def _itens_ads(eletro: dict, **resto) -> list[dict]:
    return [
        {"item_id": "1", "nome": "Air Fryer", "categoria_id": 100010, **eletro},
        {"item_id": "2", "nome": "Capinha", "categoria_id": 100013, **resto},
    ]


async def test_shopee_eletro_que_o_relatorio_nao_separou(db, admin):
    await _loja(db, admin, "shopee", "Barbosa", "Celular", "Eletro")

    def semana(i, *sem_itens):
        s = _numeros(vendas=1000.0, eletro=300.0, afiliados=None)(i)
        s["ads_itens"] = _itens_ads({"gasto": 20.0, "vendas": 100.0, "impressoes": 0})
        return {**s, **dict.fromkeys(sem_itens)}

    # Na semana mais nova, os itens do Ads não vieram.
    quarta = datetime(2026, 12, 2, 17, tzinfo=UTC)
    await _rodada(db, "shopee", quarta, Barbosa=lambda i: semana(i, *([] if i else ["ads_itens"])))
    r = await _ver(db)
    assert r["linha"]["invest_ads"] == {
        "Celular": [30.0, 30.0, 30.0, None],
        "Eletro": [20.0, 20.0, 20.0, None],
        "Geral": [50.0] * 4,
    }
    assert r["var"]["invest_ads"] == {"Celular": None, "Eletro": None, "Geral": 0.0}
    assert r["linha"]["pct_investimento"]["Eletro"] == [6.67, 6.67, 6.67, None]
    assert r["linha"]["pct_investimento"]["Geral"] == [5.0] * 4
    # Semana nenhuma com itens: a conta fica sem a linha Eletro no relatório.
    await _rodada(
        db,
        "shopee",
        quarta + timedelta(hours=1),
        Barbosa=lambda i: semana(i, "ads_itens", "vendas_itens"),
    )
    r = await _ver(db)
    for chave, total in (("vendas_periodo", 1000.0), ("invest_ads", 50.0)):
        assert r["linha"][chave] == {"Celular": NADA, "Eletro": NADA, "Geral": [total] * 4}


async def test_shopee_conta_dos_tres_centros_so_separa_o_eletro(db, admin):
    await _loja(db, admin, "shopee", "Barbosa", "Celular", "Eletro", "Mala")
    await _rodada(
        db,
        "shopee",
        datetime(2026, 12, 2, 17, tzinfo=UTC),
        Barbosa=_numeros(vendas=1000.0, eletro=300.0),
    )
    assert (await _ver(db))["linha"]["vendas_periodo"] == {
        "Celular": NADA,
        "Eletro": [300.0] * 4,
        "Mala": NADA,
        "Geral": [1000.0] * 4,
    }


async def test_shopee_conversao_conta_a_conta(db, admin):
    for nome in ("Barbosa", "Aguiar", "Kia"):
        await _loja(db, admin, "shopee", nome, "Celular", "Eletro")

    def semana(pedidos, cliques, eletro):
        s = _numeros(ads=(5000, cliques, 50.0, 400.0, pedidos), afiliados=None)(0)
        return lambda i: {**s, "ads_itens": _itens_ads(eletro)}

    quarta = datetime(2026, 12, 2, 17, tzinfo=UTC)
    # 2 pedidos de eletro sem clique: no Geral contam, a conta teve clique.
    barbosa = semana(4, 100, {"gasto": 1.0, "cliques": 0, "pedidos": 2})
    await _rodada(db, "shopee", quarta, Barbosa=barbosa)
    r = await _ver(db)
    assert r["linha"]["conversao_ads"] == {
        "Celular": [2.0] * 4,
        "Eletro": NADA,
        "Geral": [4.0] * 4,
    }
    # Mais pedidos de eletro que o total da conta: só o Geral sabe.
    await _rodada(
        db,
        "shopee",
        quarta + timedelta(hours=1),
        Aguiar=semana(1, 100, {"gasto": 1.0, "cliques": 10, "pedidos": 9}),
        Kia=semana(5, 10, {"gasto": 0.0, "cliques": 0, "pedidos": 0}),
        Barbosa=semana(0, 0, {"gasto": 0.0, "cliques": 0, "pedidos": 0}),
    )
    r = await _ver(db)
    assert r["linha"]["conversao_ads"] == {"Celular": NADA, "Eletro": NADA, "Geral": [5.45] * 4}


async def test_shopee_por_dia_espera_o_historico(db, admin):
    await _loja(db, admin, "shopee", "Barbosa", "Celular", "Eletro")
    await _rodada(db, "shopee", datetime(2026, 12, 2, 17, tzinfo=UTC), Barbosa=_numeros())
    vazio = await _ver(db, "shopee", "diario")
    assert all(v == NADA for linha in vazio["linha"].values() for v in linha.values())
    assert vazio["fora"] == [{"conta": "Barbosa", "motivo": None}]

    conta = (await db.execute(select(ConferenciaShopeeConta))).scalar_one()
    celular = (await db.execute(select(Segment.id).where(Segment.name == "Celular"))).scalar_one()

    def dia(n, canal, centro=celular, **metricas):
        return historico.Linha(
            plataforma="shopee", conta_id=conta.id, dia=date(2026, 12, n), centro=centro,
            canal=canal, lido_em=AGORA, fonte="teste", **metricas,
        )  # fmt: skip

    await historico.gravar(
        db,
        [
            dia(1, historico.PERIODO, vendas=Decimal("64451.33")),
            dia(2, historico.PERIODO, vendas=Decimal("85710.67")),
            dia(2, historico.ADS, vendas=10, investimento=Decimal("2000")),
            # Só da conta inteira: não se divide entre Celular e Eletro.
            dia(
                2,
                historico.AFILIADOS,
                historico.CENTRO_SO_CONTA,
                investimento=Decimal("1042.94"),
                cliques=50,
                pedidos=0,
            ),
            dia(2, historico.AFILIADOS, historico.CENTRO_FORA, investimento=999),
        ],
    )
    await db.commit()
    r = await _ver(db, "shopee", "diario")
    assert r["linha"]["vendas_periodo"] == {
        "Celular": [None, None, 64451.33, 85710.67],
        "Eletro": NADA,  # centro sem linha não foi lido; a conta inteira, sim
        "Geral": [None, None, 64451.33, 85710.67],
    }
    assert r["var"]["vendas_periodo"]["Geral"] == 33.0
    assert r["linha"]["invest_afiliados"]["Celular"] == NADA
    assert r["linha"]["invest_afiliados"]["Geral"] == [None, None, None, 1042.94]
    assert r["linha"]["pct_investimento"]["Geral"] == [None, None, None, 3.55]
    assert r["linha"]["conversao_afiliados"]["Geral"] == [None, None, None, 0.0]
    assert r["fora"] == []
    # A linha vazia é igual a nenhuma; com 0 gravado, é zero.
    eletro = (await db.execute(select(Segment.id).where(Segment.name == "Eletro"))).scalar_one()
    for vendas, esperado in ((None, None), (0, 0.0)):
        linha = dia(2, historico.PERIODO, eletro, vendas=vendas)
        await historico.gravar(db, [linha], so_lidas=False)
        await db.commit()
        ultimo = (await _ver(db, "shopee", "diario"))["linha"]["vendas_periodo"]
        assert ultimo["Eletro"][-1] == esperado
        assert ultimo["Celular"][-1] == ultimo["Geral"][-1] == 85710.67
    # Quinzena com parte dos dias: sem número.
    quinzena = await _ver(db, "shopee", "quinzenal", agora=datetime(2026, 12, 16, 15, tzinfo=UTC))
    assert quinzena["linha"]["vendas_periodo"]["Geral"] == NADA


# ───────────────────────────────────────────────────────────── ML, Amazon e TikTok


async def _ads_por_dia(db, loja, nome, **dias) -> None:
    """d29=(gasto, impressões, cliques) → a linha diária do Marketing."""
    conta = MarketingAccount(
        integration_id=loja.integration_id,
        name=nome,
        platform="ml",
        department="geral",
        acos_target=7.0,
        sync_ok_em=datetime(2026, 12, 3, 13, 35, tzinfo=UTC),
    )
    db.add(conta)
    await db.flush()
    for quando, (gasto, impressoes, cliques) in dias.items():
        n = int(quando[1:])
        db.add(
            MarketingMetric(
                account_id=conta.id,
                timestamp=datetime(2026, 11 if n > 20 else 12, n, 12, tzinfo=UTC),
                spend=gasto,
                impressions=impressoes,
                clicks=cliques,
                revenue=123.0,
                intensity=0,
            )
        )
    await db.commit()


async def test_ml_por_dia(db, admin):
    fiore = await _loja(db, admin, "ml", "Fiore", "Celular", "Eletro", bling="L1")
    await _loja(db, admin, "ml", "Atlas", "Celular", bling="L2")
    poofy = await _loja(db, admin, "ml", "Poofy", "Mala", bling="L3")
    await _loja(db, admin, "ml", "Parada", "Mala", bling="L4")
    await _rodada(
        db,
        "ml",
        datetime(2026, 12, 2, 17, tzinfo=UTC),
        sem_ads=("Atlas",),
        Fiore=_numeros(afiliados=None),
        Atlas=_numeros(ads=None, afiliados=None),
        Poofy=_numeros(afiliados=None),
        Parada="conta sem acesso",
    )
    await _ads_por_dia(
        db,
        fiore,
        "Fiore",
        d29=(0, 0, 0),
        d30=(153.37, 900, 9),
        d1=(217.29, 800, 8),
        d2=(239.66, 700, 7),
    )
    await _ads_por_dia(db, poofy, "Poofy", d30=(10, 100, 1), d1=(20, 200, 2), d2=(30, 300, 3))
    await _pedido(db, 1, "L1", "1000.00", ("dg053.sp", "1000.00", 1), dia=date(2026, 12, 2))
    await _pedido(db, 2, "L2", "500.00", ("dg053.sp", "500.00", 1), dia=date(2026, 12, 2))
    await _pedido(db, 3, "L3", "300.00", ("b001.24", "300.00", 1), dia=date(2026, 12, 1))
    await _pedido(db, 4, "L4", "777.00", ("b001.24", "777.00", 1), dia=date(2026, 12, 2))

    r = await _ver(db, "ml", "diario")
    assert r["linha"]["vendas_periodo"] == {
        "Celular": [0.0, 0.0, 0.0, 1500.0],
        "Eletro": [0.0] * 4,
        "Mala": [0.0, 0.0, 300.0, 0.0],  # a Parada, nunca lida, fica de fora
        "Geral": [0.0, 0.0, 300.0, 1500.0],
    }
    # O gasto da Fiore é da conta inteira: 0 é 0 nos dois centros; o resto, só com os dois juntos.
    # A Poofy não tem o dia 29/11.
    assert r["linha"]["invest_ads"] == {
        "Celular": [0.0, None, None, None],
        "Eletro": [0.0, None, None, None],
        "Mala": [None, 10.0, 20.0, 30.0],
        "Geral": [None, 163.37, 237.29, 269.66],
    }
    sem_mala = await _ver(db, "ml", "diario", "Celular", "Eletro")
    assert sem_mala["linha"]["invest_ads"]["Geral"] == [0.0, 153.37, 217.29, 239.66]
    # Venda 0 = null; 239,66 ÷ 1.500.
    assert sem_mala["linha"]["pct_investimento"]["Geral"] == [None, None, None, 15.98]
    # O Ads por dia do ML não tem venda nem unidade; afiliados esperam o histórico.
    for chave in ("vendas_ads", "conversao_ads", "vendas_afiliados", "invest_afiliados"):
        assert r["linha"][chave]["Geral"] == NADA
    assert r["fora"] == [{"conta": "Parada", "motivo": "conta sem acesso"}]
    assert r["atualizado_texto"] == "Atualizado em 03/12/2026 às 10:35"


async def test_ml_semanal_usa_o_ads_do_relatorio(db, admin):
    await _loja(db, admin, "ml", "Kia", "Celular", bling="L1")
    await _loja(db, admin, "ml", "Atlas", "Celular", bling="L2")
    await _rodada(
        db,
        "ml",
        datetime(2026, 12, 2, 17, tzinfo=UTC),
        sem_ads=("Atlas",),
        Kia=lambda i: _numeros(
            ads=(0, 0, 0.0, 0.0, 0) if i else (5000, 700, 50.0, 400.0, 1), afiliados=None
        )(i),
        Atlas=_numeros(ads=None, afiliados=None),
    )
    await _pedido(db, 1, "L1", "1000.00", ("dg053.sp", "1000.00", 1))
    await _pedido(db, 2, "L2", "500.00", ("dg053.sp", "500.00", 1))
    r = await _ver(db, "ml")
    assert r["linha"]["invest_ads"]["Celular"] == [0.0, 0.0, 0.0, 50.0]
    assert r["var"]["invest_ads"]["Celular"] is None  # anterior 0
    assert r["linha"]["impressoes_ads"]["Celular"] == [0, 0, 0, 5000]
    assert r["linha"]["conversao_ads"]["Celular"] == [None, None, None, 0.14]
    # A venda é a dos pedidos, não a do relatório.
    assert r["linha"]["vendas_periodo"]["Celular"] == [0.0, 0.0, 0.0, 1500.0]
    assert r["linha"]["pct_investimento"]["Celular"] == [None, None, None, 3.33]


async def test_ml_conta_sem_leitura_do_ads_fica_com_traco(db, admin):
    """Sem Ads lido não é 0; só a conta sem Mercado Ads vale 0."""
    await _loja(db, admin, "ml", "Kia", "Celular", bling="L1")
    await _rodada(
        db,
        "ml",
        datetime(2026, 12, 2, 17, tzinfo=UTC),
        Kia=_numeros(ads=None, afiliados=None),
    )
    for modo in resumo.MODOS:
        r = await _ver(db, "ml", modo)
        assert r["linha"]["invest_ads"]["Celular"] == NADA
        assert r["linha"]["pct_investimento"]["Celular"] == NADA


async def test_ml_conta_que_perdeu_o_ads_vale_0_dali_em_diante(db, admin):
    kia = await _loja(db, admin, "ml", "Kia", "Celular", bling="L1")
    luno = await _loja(db, admin, "ml", "Luno", "Celular", bling="L2")
    com_ads = _numeros(afiliados=None)
    await _rodada(db, "ml", datetime(2026, 11, 25, 17, tzinfo=UTC), Kia=com_ads, Luno=com_ads)
    await _rodada(
        db,
        "ml",
        datetime(2026, 12, 2, 17, tzinfo=UTC),
        sem_ads=("Kia",),
        Kia=_numeros(ads=None, afiliados=None),
        Luno=com_ads,
    )
    assert (await _ver(db, "ml"))["linha"]["invest_ads"]["Geral"] == [100.0, 100.0, 100.0, 50.0]
    # Por dia: o gasto até 30/11 fica; antes dele, dia sem linha não é zero.
    await _ads_por_dia(db, kia, "Kia", d30=(7, 70, 1))
    um = (1, 10, 1)
    await _ads_por_dia(db, luno, "Luno", d29=um, d30=um, d1=um, d2=um)
    assert (await _ver(db, "ml", "diario"))["linha"]["invest_ads"]["Geral"] == [None, 8.0, 1.0, 1.0]


async def test_ml_linha_zerada_de_conta_sem_ads_nao_trava(db, admin):
    conta = await _loja(db, admin, "ml", "Marquezini", "Celular", bling="L1")
    await _rodada(
        db,
        "ml",
        datetime(2026, 12, 2, 17, tzinfo=UTC),
        sem_ads=("Marquezini",),
        Marquezini=_numeros(ads=None, afiliados=None),
    )
    await _ads_por_dia(db, conta, "Marquezini", d30=(0, 0, 0))
    for modo in resumo.MODOS:
        assert (await _ver(db, "ml", modo))["linha"]["invest_ads"]["Celular"] == [0.0] * 4


async def test_ads_deslogado_nao_tira_a_conta_das_vendas(db, admin):
    """A leitura diária do Ads (M-436) falhou; a rodada, que é das vendas, não."""
    await _loja(db, admin, "amazon", "Kia", "Celular", bling="L1")
    rodada = datetime(2026, 12, 2, 17, tzinfo=UTC)
    await _rodada(db, "amazon", rodada, Kia=_numeros(ads=None, afiliados=None))
    await _pedido(db, 1, "L1", "1000.00", ("dg053.sp", "1000.00", 1), dia=date(2026, 12, 1))
    antes = await _ver(db, "amazon", "diario")
    conta = (await db.execute(select(ConferenciaShopeeConta))).scalar_one()
    for dia, status in ((20, "ok"), (27, "deslogada")):
        dia = date(2026, 11, dia)
        db.add(
            ConferenciaShopeeColeta(
                leitura="diaria", conta_id=conta.id, nome="Kia", grupo="celular", de=dia, ate=dia,
                status=status, concluido_em=datetime(2026, 11, dia.day, tzinfo=UTC),
            )
        )
    await db.commit()
    depois = await _ver(db, "amazon", "diario")
    assert depois == antes
    assert depois["linha"]["vendas_periodo"]["Geral"] == [0.0, 0.0, 1000.0, 0.0]
    assert depois["atualizado_em"] == "2026-12-02T14:00:00-03:00"


async def test_venda_sem_loja_do_bling_ou_com_o_bling_parado(db, admin):
    await _loja(db, admin, "ml", "Kia", "Celular", bling="L1")
    await _loja(db, admin, "ml", "Vortan", "Mala", bling="L2")
    lida = _numeros(afiliados=None)
    await _rodada(db, "ml", datetime(2026, 12, 2, 17, tzinfo=UTC), Kia=lida, Vortan=lida)
    await _pedido(db, 1, "L1", "1000.00", ("dg053.sp", "1000.00", 1), dia=date(2026, 12, 1))
    r = await _ver(db, "ml", "diario")
    assert r["linha"]["vendas_periodo"]["Geral"] == [0.0, 0.0, 1000.0, 0.0]
    # A Luno é lida, mas a loja dela não tem o número do Bling: não dá para somar.
    await _loja(db, admin, "ml", "Luno", "Celular")
    await _rodada(db, "ml", AGORA, Kia=lida, Vortan=lida, Luno=lida)
    r = await _ver(db, "ml")
    assert r["linha"]["vendas_periodo"] == {"Celular": NADA, "Mala": [0.0] * 4, "Geral": NADA}
    assert r["linha"]["pct_investimento"]["Celular"] == NADA
    assert r["fora"] == []
    # O último pedido que o Bling mandou é de 01/12, de loja nenhuma depois.
    await db.execute(delete(BlingOrder).where(BlingOrder.bling_id == 999))
    await db.commit()
    r = await _ver(db, "ml", "diario", "Mala")
    assert r["linha"]["vendas_periodo"]["Geral"] == [0.0, 0.0, 0.0, None]
    assert r["var"]["vendas_periodo"]["Geral"] is None
    await db.execute(delete(BlingOrder))
    await db.commit()
    assert (await _ver(db, "ml", "diario", "Mala"))["linha"]["vendas_periodo"]["Mala"] == NADA


async def _ads_da_amazon(db, conta: str, centro: str, *dias: int, **metricas) -> None:
    """O Ads da Amazon no histórico; `centro` "0" = só da conta. Dia 29 e 30 são de novembro."""
    c = ConferenciaShopeeConta
    conta_id = (await db.execute(select(c.id).where(c.nome == conta))).scalar_one()
    ids = dict((await db.execute(select(Segment.name, Segment.id))).all())
    await historico.gravar(
        db,
        [
            historico.Linha(
                plataforma="amazon",
                conta_id=conta_id,
                dia=date(2026, 11 if n > 20 else 12, n),
                centro=ids.get(centro, centro),
                canal=historico.ADS,
                lido_em=AGORA,
                fonte="teste",
                **metricas,
            )
            for n in dias
        ],
    )
    await db.commit()


async def test_amazon_anuncio_sem_sku_conta_uma_vez_na_conversao(db, admin):
    await _loja(db, admin, "amazon", "Kia", "Celular", "Eletro", bling="A1")
    dias = (29, 30, 1, 2)
    await _ads_da_amazon(db, "Kia", "Celular", *dias, cliques=30, pedidos=1)
    await _ads_da_amazon(db, "Kia", "Eletro", *dias, cliques=20, pedidos=1)
    await _ads_da_amazon(db, "Kia", historico.CENTRO_SO_CONTA, *dias, cliques=5, pedidos=1)
    await _ads_da_amazon(db, "Kia", historico.CENTRO_SO_CONTA, 2, cliques=5, pedidos=0)
    r = await _ver(db, "amazon", "diario")
    assert r["linha"]["conversao_ads"] == {
        "Celular": NADA,
        "Eletro": NADA,
        "Geral": [5.45, 5.45, 5.45, 3.64],
    }


async def test_amazon_ads_lido_pela_metade(db, admin):
    for nome in ("KFA", "Poofy"):
        await _loja(db, admin, "amazon", nome, "Mala", bling=nome)
    # Sem Ads nenhum: não trava.
    await _loja(db, admin, "amazon", "VR", "Mala", bling="VR")
    await _rodada(db, "amazon", AGORA, VR=_numeros(ads=None, afiliados=None))
    inteira = {"vendas": 1000, "impressoes": 9000, "cliques": 100, "pedidos": 3}
    await _ads_da_amazon(db, "KFA", "Mala", 29, 30, 1, 2, 3, investimento=50, **inteira)
    await _ads_da_amazon(db, "Poofy", "Mala", 29, investimento=20, **inteira)
    await _ads_da_amazon(db, "Poofy", "Mala", 30, 1, 2, 3, investimento=20)
    metade = ("vendas_ads", "impressoes_ads", "conversao_ads")
    for agora, completo in ((AGORA, 1), (AGORA + timedelta(days=1), 0)):
        r = await _ver(db, "amazon", "diario", agora=agora)
        assert r["linha"]["invest_ads"]["Geral"] == [70.0] * 4
        for chave in metade:
            valores = r["linha"][chave]["Geral"]
            assert valores == r["linha"][chave]["Mala"]
            assert [v is None for v in valores] == [not completo, True, True, True]


async def test_venda_antes_de_24_10_junta_celular_e_eletro(db, admin):
    await _loja(db, admin, "amazon", "Atlas", "Celular", "Eletro", bling="A1")
    await _loja(db, admin, "amazon", "Vortan", "Mala", bling="A2")
    await _rodada(
        db,
        "amazon",
        datetime(2026, 12, 2, 17, tzinfo=UTC),
        Atlas=_numeros(ads=None, afiliados=None),
        Vortan=_numeros(ads=None, afiliados=None),
    )
    for mes, total in ((8, "100.00"), (9, "0.00"), (10, "300.00"), (11, "400.00")):
        await _pedido(db, mes, "A1", total, ("dg053.sp", total, 1), dia=date(2026, mes, 10))
        await _pedido(db, 20 + mes, "A2", "50.00", ("b001.24", "50.00", 1), dia=date(2026, mes, 10))
    r = await _ver(db, "amazon", "mensal")
    assert r["linha"]["vendas_periodo"] == {
        "Celular": [None, None, None, 400.0],
        "Eletro": [None, None, None, 0.0],
        "Mala": [50.0] * 4,
        "Geral": [150.0, 50.0, 350.0, 450.0],
    }
    # Um centro só, ou um dos dois com a Mala: "—".
    for centros in (("Celular",), ("Eletro", "Mala")):
        um = await _ver(db, "amazon", "mensal", *centros)
        assert um["linha"]["vendas_periodo"]["Geral"][0] is None
    # A Amazon ainda não tem Ads nem afiliados: "—", sem travar as vendas.
    assert r["linha"]["invest_ads"]["Geral"] == NADA
    assert r["linha"]["pct_investimento"]["Geral"] == NADA


async def test_venda_antes_de_24_10_nao_depende_dos_centros_pedidos(db, admin):
    await _loja(db, admin, "amazon", "Atlas", "Celular", bling="A1")
    await _loja(db, admin, "amazon", "Vita", "Eletro", bling="A2")
    lida = _numeros(ads=None, afiliados=None)
    await _rodada(db, "amazon", datetime(2026, 12, 2, 17, tzinfo=UTC), Atlas=lida, Vita=lida)
    for mes in (10, 11):
        await _pedido(db, mes, "A1", "100.00", ("dg053.sp", "1.00", 1), dia=date(2026, mes, 10))
        await _pedido(db, 20 + mes, "A2", "50.00", ("uaf1", "1.00", 1), dia=date(2026, mes, 10))
    for centros in ((), ("Celular",), ("Celular", "Eletro")):
        vendas = (await _ver(db, "amazon", "mensal", *centros))["linha"]["vendas_periodo"]
        assert vendas["Celular"][2:] == [None, 100.0]
        assert vendas["Geral"][2:] == ([None, 100.0] if len(centros) == 1 else [150.0, 150.0])


async def test_centro_novo(client, db, admin):
    atlas = await _loja(db, admin, "amazon", "Atlas", "Celular", bling="A1")
    await _rodada(
        db,
        "amazon",
        datetime(2026, 12, 2, 17, tzinfo=UTC),
        Atlas=_numeros(ads=None, afiliados=None),
    )
    await _pedido(db, 1, "A1", "100.00", ("dg053.sp", "100.00", 1))
    # Entra sozinho na lista; sem conta, "—" nele e o Geral segue. "Catálogo" e os desativados, não.
    db.add_all(
        [
            Segment(name="Áudio", slug="audio"),
            Segment(name="Catálogo", slug="catalogo"),
            Segment(name="Antigo", slug="antigo", active=False),
        ]
    )
    await db.commit()
    r = await _ver(db, "amazon")
    assert [c["nome"] for c in r["centros"]] == ["Áudio", "Celular"]
    assert r["linha"]["vendas_periodo"] == {
        "Áudio": NADA,
        "Celular": [0.0, 0.0, 0.0, 100.0],
        "Geral": [0.0, 0.0, 0.0, 100.0],
    }
    # A Atlas ganha tabela num centro novo: o pedido não separa a venda dele, que segue no Celular.
    await em_contas(
        db,
        admin,
        "amazon",
        "Atlas",
        "Brinquedos",
        store_info_id=atlas.id,
        integration_id=atlas.integration_id,
    )
    r = await _ver(db, "amazon", "semanal", "Celular", "Brinquedos")
    assert r["linha"]["vendas_periodo"] == {
        "Brinquedos": NADA,
        "Celular": [0.0, 0.0, 0.0, 100.0],
        "Geral": [0.0, 0.0, 0.0, 100.0],
    }
    # Conta marcada e nunca lida: o centro dela sem número e o Geral também.
    await _loja(db, admin, "amazon", "Kia", "Mala", bling="A2")
    r = await _ver(db, "amazon")
    assert r["linha"]["vendas_periodo"]["Mala"] == NADA
    assert r["linha"]["vendas_periodo"]["Geral"] == NADA
    assert r["linha"]["vendas_periodo"]["Celular"] == [0.0, 0.0, 0.0, 100.0]

    # Nenhum centro pedido; id que não é centro ativo não conta.
    for centros in ("", "nada", "00000000-0000-0000-0000-000000000000"):
        corpo = (
            await client.get(f"{API}/resumo", params={"plataforma": "amazon", "centros": centros})
        ).json()
        assert (corpo["centros"], corpo["fora"]) == ([], [])
        assert all(x["valores"] == [{"geral": None}] * 4 for x in corpo["linhas"])


async def test_tiktok_tudo_null(client, db, admin):
    await _loja(db, admin, "tiktok", "Mini", "Celular", cadastro=False)
    for modo in resumo.MODOS:
        r = await client.get(f"{API}/resumo", params={"plataforma": "tiktok", "modo": modo})
        assert r.status_code == 200
        corpo = r.json()
        assert corpo["plataforma_nome"] == "TikTok"
        assert corpo["atualizado_texto"] == "Atualizado em —"
        assert corpo["fora"] == [{"conta": "Mini", "motivo": None}]
        assert {v for x in corpo["linhas"] for p in x["valores"] for v in p.values()} == {None}


async def test_parametros_e_permissao(client, db, admin, make_user, auth_as):
    assert (await client.get(f"{API}/resumo?modo=anual")).status_code == 422
    assert (await client.get(f"{API}/resumo?plataforma=temu")).status_code == 422
    auth_as(await make_user(role=UserRole.USER, permissions={"marketing": {"view": True}}))
    assert (await client.get(f"{API}/resumo")).status_code == 200
    auth_as(await make_user(role=UserRole.USER, permissions={}))
    assert (await client.get(f"{API}/resumo")).status_code == 403
