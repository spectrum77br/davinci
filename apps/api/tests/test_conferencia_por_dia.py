"""A Shopee por dia no histórico da Conferência (M-434): a divisão por centro de custo, a soma dos
dias com a semana do relatório, a leitura diária, a convivência com a rodada e a carga. Números
inventados."""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

import app.services.conferencia_shopee.por_dia as por_dia
from app import worker
from app.config import get_settings
from app.db import session_scope
from app.models import ConferenciaDia, ConferenciaShopeeExecucao, PricingAccount, Segment
from app.routers import marketing_conferencia as mc
from app.services import faturamento_conferencia
from app.services.conferencia_shopee import atualizar, fila, historico, threema_aviso
from app.services.marketing import horarios_contas
from tests.test_conferencia_shopee_fila import AGORA, coletas_de, dados_loja, em_contas

pytestmark = pytest.mark.asyncio

API = "/api/marketing/conferencia-shopee"
S1 = [date(2026, 9, 27) + timedelta(days=i) for i in range(7)]
DOMINGO = date(2026, 10, 4)  # o dia anterior da rodada de segunda (AGORA)
TERCA = AGORA + timedelta(days=1)


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    from app.main import app

    if not any(getattr(r, "path", "").startswith(API) for r in app.routes):
        app.include_router(mc.router)


@pytest.fixture
def liga(monkeypatch):
    def f(nome: str, valor) -> None:
        for cfg in {id(c): c for c in (get_settings(), worker._settings)}.values():
            monkeypatch.setattr(cfg, nome, valor)

    return f


@pytest.fixture
async def contas(db, make_user):
    """Ana só de Mala; Bia de Celular e Eletro."""
    from tests.test_conferencia_shopee_fila import semear_contas

    duas = await semear_contas(
        db, (("k-ana", "Ana", "mala", True, 0), ("k-bia", "Bia", "celular", True, 1))
    )
    dono = await make_user()
    await em_contas(db, dono, "shopee", "Ana", "Mala")
    await em_contas(db, dono, "shopee", "Bia", "Celular", "Eletro")
    return duas


def _ad(nome: str, gasto: float, vendas: float, item: str | None = None) -> dict:
    return {"item_id": item, "nome": nome, "tipo": "x", "impressoes": 100, "cliques": 10,
            "gasto": gasto, "vendas": vendas, "pedidos": 1}  # fmt: skip


def _produto(item: str, nome: str, vendas: float, cliques: int, categoria: int = 100013) -> dict:
    return {"item_id": item, "nome": nome, "categoria_id": categoria, "vendas": vendas,
            "comissao": round(vendas / 10, 2), "pedidos": 1, "cliques": cliques}  # fmt: skip


def _dia(dia: date, *, ads=(), produtos=(), vendidos=(), avisos=(), **secoes) -> dict:
    """Um dia do robô; os totais são a soma dos itens. `secoes`: o que trocar (None = não veio)."""

    def soma(itens, *campos):
        return {c: round(sum(i[c] for i in itens), 2) for c in campos}

    return {
        "inicio": dia.isoformat(),
        "fim": dia.isoformat(),
        "afiliados": soma(produtos, "vendas", "comissao", "pedidos", "cliques"),
        "afiliados_itens": list(produtos),
        "ads": soma(ads, "impressoes", "cliques", "gasto", "vendas", "pedidos"),
        "ads_itens": list(ads),
        "vendas": soma(vendidos, "valor", "pedidos"),
        "vendas_itens": list(vendidos),
        "avisos": list(avisos),
        **secoes,
    }


def _vendido(item: str, nome: str, valor: float) -> dict:
    return {"item_id": item, "nome": nome, "valor": valor, "pedidos": 1}


async def _lease(db, agora=AGORA, *, le_dias=True) -> dict | None:
    job, _ = await fila.lease(db, "mac", agora, le_dias=le_dias)
    await db.commit()
    return job


async def _entregar(db, job, dados, agora=AGORA, status="ok", erro=None):
    c = await fila.registrar_resultado(
        db, uuid.UUID(job["coleta_id"]), status, erro, dados, agora
    )
    await db.commit()
    return c


async def _diaria(db, conta: str, *dias: dict, agora=TERCA, status="ok"):
    """Uma leitura diária inteira em que `conta` devolve estes dias."""
    ex = await por_dia.abrir_diaria(db, agora)
    await db.commit()
    feita = None
    while job := await _lease(db, agora):
        meus = list(dias) if job["conta"] == conta else []
        dados = dados_loja(ex.semanas) | {"semanas": [], "por_dia": meus}
        coleta = await _entregar(db, job, dados, agora, status)
        feita = coleta if job["conta"] == conta else feita
    await fila.fechar_se_terminou(db, ex.id, agora)
    await db.commit()
    return feita


async def _historico(db, conta) -> dict:
    """{(dia, canal, centro): linha} da conta."""
    nomes = {str(s.id): s.name for s in (await db.execute(select(Segment))).scalars()}
    linhas = await historico.ler(db, "shopee", [conta.id], date(2026, 8, 1), date(2026, 12, 31))
    return {(x.dia, x.canal, nomes[x.centro]): x for x in linhas}


# ───────────────────────────────────────────────────────────── a divisão


async def test_so_mala_e_celular_com_eletro(db, contas):
    dia = date(2026, 10, 5)
    anuncios = [
        _ad("Eletro - grupo", 10, 100),
        _ad("Celular G1 - 5 anuncios", 20, 200),
        _ad("Air Fryer 5L", 5, 50),
        _ad("Promoção", 1, 10),  # sem sinal no nome: Celular
        _ad("Anúncio do produto", 4, 40, item="900"),  # o item 900 é Eletro pela categoria
    ]
    produtos = [
        _produto("900", "Panela", 300, 30, categoria=100010),
        _produto("901", "Capinha", 100, 90),
    ]
    lido = _dia(
        dia,
        ads=anuncios,
        produtos=produtos,
        vendidos=[_vendido("900", "Panela", 80), _vendido("901", "Capinha", 20)],
        # A Shopee conta os cliques da loja de outro jeito: dividem na proporção dos produtos.
        afiliados={"vendas": 400, "comissao": 40, "pedidos": 2, "cliques": 60},
    )
    await _diaria(db, "Bia", lido)
    bia = await _historico(db, contas["Bia"])

    def numeros(canal, centro):
        x = bia[(dia, canal, centro)]
        return x.vendas, x.investimento, x.impressoes, x.cliques, x.pedidos

    assert numeros("ads", "Eletro") == (Decimal(190), Decimal(19), 300, 30, 3)
    assert numeros("ads", "Celular") == (Decimal(210), Decimal(21), 200, 20, 2)
    # Impressões de afiliados a Shopee não dá: nulo, nunca zero.
    assert numeros("afiliados", "Eletro") == (Decimal(300), Decimal(30), None, 15, 1)
    assert numeros("afiliados", "Celular") == (Decimal(100), Decimal(10), None, 45, 1)
    assert numeros("periodo", "Eletro") == (Decimal(80), None, None, None, None)
    assert numeros("periodo", "Celular")[0] == Decimal(20)
    assert len(bia) == 6

    # A mesma leitura numa conta só de Mala: tudo nela, sem olhar os itens.
    await _diaria(db, "Ana", lido | {"ads_itens": None, "afiliados_itens": None},
                  agora=TERCA + timedelta(days=1))  # fmt: skip
    ana = await _historico(db, contas["Ana"])
    assert {k[2] for k in ana} == {"Mala"}
    assert ana[(dia, "ads", "Mala")].investimento == Decimal(40)
    assert ana[(dia, "afiliados", "Mala")].cliques == 60
    assert ana[(dia, "periodo", "Mala")].vendas == Decimal(100)


async def test_conta_fora_da_aba_contas_segue_o_grupo(db, make_user, contas):
    from app.models import ConferenciaShopeeConta

    caio = ConferenciaShopeeConta(
        adspower_user_id="k-caio", nome="Caio", grupo="celular", ativo=True, conta_key="caio"
    )
    db.add(caio)
    await db.commit()
    await _diaria(db, "Caio", _dia(DOMINGO, ads=[_ad("Eletro", 3, 30), _ad("Celular", 2, 20)]))
    lido = await _historico(db, caio)
    assert lido[(DOMINGO, "ads", "Eletro")].vendas == Decimal(30)
    assert lido[(DOMINGO, "ads", "Celular")].vendas == Decimal(20)


async def test_centro_sem_regra_fica_sem_numero_e_o_resto_segue(db, make_user, contas):
    await em_contas(db, await make_user(), "shopee", "Bia", "Áudio")
    c = await _diaria(db, "Bia", _dia(DOMINGO, ads=[_ad("Eletro", 3, 30), _ad("Celular", 2, 20)]))
    bia = await _historico(db, contas["Bia"])
    assert {k[2] for k in bia} == {"Celular", "Eletro"}
    assert bia[(DOMINGO, "ads", "Celular")].vendas == Decimal(20)
    assert "sem regra para separar Áudio" in c.erro


async def test_conta_que_muda_de_centro_nao_soma_o_dia_relido_duas_vezes(db, contas):
    antes = DOMINGO - timedelta(days=1)
    anuncios = [_ad("Eletro", 3, 30), _ad("Celular", 2, 20)]
    await _diaria(db, "Bia", _dia(antes, ads=anuncios), _dia(DOMINGO, ads=anuncios))
    eletro = (await db.execute(select(Segment.id).where(Segment.name == "Eletro"))).scalar_one()
    await db.execute(
        delete(PricingAccount).where(
            PricingAccount.name == "Bia", PricingAccount.segment_id == eletro
        )
    )
    await db.commit()
    # Relido só o domingo, e só o Ads dele.
    relido = _dia(DOMINGO, ads=anuncios, afiliados=None, vendas=None)
    await _diaria(db, "Bia", relido, agora=TERCA + timedelta(days=1))
    bia = await _historico(db, contas["Bia"])
    ads = {(dia, centro): x.vendas for (dia, canal, centro), x in bia.items() if canal == "ads"}
    assert ads == {
        (DOMINGO, "Celular"): Decimal(50),
        (antes, "Celular"): Decimal(20),
        (antes, "Eletro"): Decimal(30),
    }
    assert (DOMINGO, "afiliados", "Eletro") in bia  # o que não foi relido fica


async def test_o_que_nao_veio_fica_nulo_e_nao_apaga_o_que_ja_estava(db, contas):
    """Dia nunca lido = sem linha; seção que falhou = como estava; o motivo no erro da coleta."""
    lido = _dia(DOMINGO, ads=[_ad("Celular", 2, 20)], produtos=[_produto("901", "Capinha", 100, 9)])
    await _diaria(db, "Bia", lido)
    falhou = _dia(
        DOMINGO,
        ads=[_ad("Celular", 3, 30)],
        afiliados=None,
        afiliados_itens=None,
        avisos=["afiliados: HTTP 500"],
    )
    # A segunda não traz os anúncios: sem eles não dá para dividir.
    sem_itens = _dia(
        DOMINGO - timedelta(days=1), ads=[_ad("Celular", 9, 90)], ads_itens=None, vendas=None
    )
    amanha = TERCA + timedelta(days=1)
    c = await _diaria(db, "Bia", falhou, sem_itens, agora=amanha, status="parcial")
    assert c.erro == "Por dia: 04/10, afiliados: HTTP 500"
    bia = await _historico(db, contas["Bia"])
    assert bia[(DOMINGO, "ads", "Celular")].vendas == Decimal(30)
    assert bia[(DOMINGO, "afiliados", "Celular")].vendas == Decimal(100)
    assert {k[1] for k in bia if k[0] < DOMINGO} == {"afiliados"}  # leu, e foi zero
    # Bloqueada antes de ler qualquer dia: tudo como estava.
    depois = amanha + timedelta(days=1)
    c = await _diaria(db, "Bia", agora=depois, status="bloqueada")
    assert await _historico(db, contas["Bia"]) == bia


async def test_dia_torto_nao_derruba_a_loja(db, contas):
    ex = await fila.criar_execucao(db, "semanal", "agenda", None, AGORA)
    await db.commit()
    for torto in ([{"inicio": "ontem"}], "x"):
        job = await _lease(db)
        c = await _entregar(db, job, dados_loja(ex.semanas) | {"por_dia": torto})
        assert c.status == "ok" and fila.ERRO_DIAS in c.erro and len(c.dados["semanas"]) == 4
    assert (await db.execute(select(ConferenciaDia))).first() is None
    assert (await fila.fechar_se_terminou(db, ex.id, AGORA)).relatorio["geral"]["sem_dados"] == 0


# ───────────────────────────────────────────────────────────── a rodada


async def test_a_soma_dos_dias_da_rodada_e_a_semana_do_relatorio(db, contas):
    """E o relatório é o mesmo de uma rodada sem os dias."""
    ex = await fila.criar_execucao(db, "semanal", "agenda", None, AGORA)
    await db.commit()
    # Dinheiro que arredonda torto por dia e cliques que não fecham com os dos produtos.
    dias = [
        _dia(
            d,
            ads=[_ad("Eletro - grupo", 3.33, 33.33), _ad("Celular G1", 1.11, 11.11)],
            produtos=[
                _produto("900", "Panela", 10.01, 7, categoria=100010),
                _produto("901", "Capa", 5.55, 4),
            ],
            vendidos=[_vendido("900", "Panela", 9.99), _vendido("901", "Capa", 1.01 + i)],
            afiliados={"vendas": 15.56, "comissao": 1.56, "pedidos": 2, "cliques": 5},
        )
        for i, d in enumerate(S1)
    ]
    semana = _dia(
        S1[0],
        ads=[_ad("Eletro - grupo", 23.34, 233.35), _ad("Celular G1", 7.79, 77.75)],
        produtos=[
            _produto("900", "Panela", 70.09, 49, categoria=100010),
            _produto("901", "Capa", 38.84, 28),
        ],
        vendidos=[_vendido("900", "Panela", 69.93), _vendido("901", "Capa", 28.07)],
        afiliados={"vendas": 108.93, "comissao": 10.9, "pedidos": 2, "cliques": 35},
    ) | ex.semanas[0]
    cheios = dados_loja(ex.semanas)
    cheios["semanas"][0] = semana
    leituras = {}
    while job := await _lease(db):
        assert [x["dia"] for x in job["por_dia"]] == [
            d.isoformat() for d in (DOMINGO, *reversed(S1))
        ]
        assert len(job["semanas"]) == 4
        leituras[job["conta"]] = job["por_item"]
        extra = _dia(DOMINGO, avisos=["afiliados: a Shopee não publicou"], afiliados=None)
        c = await _entregar(db, job, cheios | {"por_dia": [*dias, extra]})
        assert "por_dia" not in c.dados
        assert c.status == "ok" and c.erro == "Por dia: 04/10, afiliados: a Shopee não publicou"
    assert leituras == {"Ana": False, "Bia": True}  # conta de um centro não lê item

    relatorio = (await fila.fechar_se_terminou(db, ex.id, AGORA)).relatorio
    do_relatorio = {}
    for grupo in relatorio["grupos"]:
        for linha in grupo["linhas"]:
            assert linha["erro"] is None  # o motivo do dia não aparece no relatório
            do_relatorio[(linha["conta"], grupo["rotulo"])] = linha["semanas"][0]
    assert set(do_relatorio) == {("Ana", "Mala"), ("Bia", "Celular"), ("Bia", "Eletro")}

    somas = defaultdict(Decimal)
    for nome, conta in contas.items():
        for (dia, canal, centro), linha in (await _historico(db, conta)).items():
            if dia in S1:
                for medida in historico.METRICAS:
                    somas[(nome, centro, canal, medida)] += getattr(linha, medida) or 0
    for (nome, centro), numeros in do_relatorio.items():
        for metrica, (canal, medida) in por_dia._MEDIDAS.items():
            assert float(somas[(nome, centro, canal, medida)]) == numeros[metrica], (
                nome, centro, metrica,
            )  # fmt: skip


async def _rodada(db, dias: list[dict], semana: dict) -> dict:
    """Uma rodada inteira com estes dias; {centro: semana da Bia no relatório}."""
    ex = await fila.criar_execucao(db, "semanal", "agenda", None, AGORA)
    await db.commit()
    dados = dados_loja(ex.semanas)
    dados["semanas"][0] = semana | ex.semanas[0]
    while job := await _lease(db):
        await _entregar(db, job, dados | {"por_dia": dias})
    relatorio = (await fila.fechar_se_terminou(db, ex.id, AGORA)).relatorio
    await db.commit()
    return {
        g["rotulo"]: x["semanas"][0]
        for g in relatorio["grupos"]
        for x in g["linhas"]
        if x["conta"] == "Bia"
    }


async def _cliques(db, conta, dias=S1) -> dict[str, list[int]]:
    """{centro: os cliques de afiliados de cada dia}."""
    lidos = await _historico(db, conta)
    return {c: [lidos[(d, "afiliados", c)].cliques for d in dias] for c in ("Celular", "Eletro")}


def _do_dia(cliques: int, *produtos: dict) -> dict:
    """Os afiliados de um dia (ou da semana), com os cliques da loja no total."""
    return {
        "afiliados": {
            "vendas": sum(p["vendas"] for p in produtos),
            "comissao": sum(p["comissao"] for p in produtos),
            "pedidos": len(produtos),
            "cliques": cliques,
        },
        "afiliados_itens": list(produtos),
    }


def _panela(cliques: int) -> dict:
    return _produto("900", "Panela", 100, cliques, categoria=100010)


def _capa(cliques: int) -> dict:
    return _produto("901", "Capa", 100, cliques)


@pytest.mark.parametrize(
    ("da_loja", "produtos", "na_semana", "eletro"),
    [
        # Um pedido só na semana, de Eletro: cada dia fica com os cliques dele.
        ([20, 20, 20, 20, 20, 20, 19], {3: [_panela(5)]}, [_panela(20)], [20] * 6 + [19]),
        # O dia do pedido de Eletro não leva os cliques todos da loja.
        (
            [195] * 6 + [196],
            {0: [_capa(12)], 2: [_panela(1)], 4: [_capa(31)]},
            [_capa(293), _panela(4)],
            [3, 3, 3, 2, 2, 2, 3],
        ),
        # Vendeu Eletro num dia sem clique nele (o clique foi antes).
        (
            [195] * 6 + [196],
            {i: [_capa(30), *([_panela(0)] if i == 2 else [])] for i in range(7)},
            [_capa(210), _panela(91)],
            [59] * 7,
        ),
        # Poucos cliques por dia: nenhum fica negativo.
        (
            [9] * 7,
            {i: [_capa(90), _panela(6)] for i in range(7)},
            [_capa(630), _panela(42)],
            [1, 1, 1, 1, 0, 0, 0],
        ),
    ],
)
async def test_cliques_de_afiliados_por_dia(db, contas, da_loja, produtos, na_semana, eletro):
    """A lista de produtos de um dia só traz os que tiveram pedido: a divisão é a da semana."""
    dias = [
        _dia(d, **_do_dia(n, *produtos.get(i, ())))
        for i, (d, n) in enumerate(zip(S1, da_loja, strict=True))
    ]
    # O domingo depois da semana segue a proporção dela.
    dias.append(_dia(DOMINGO, **_do_dia(100, _panela(5))))
    relatorio = await _rodada(db, dias, _dia(S1[0], **_do_dia(sum(da_loja), *na_semana)))
    lidos = await _cliques(db, contas["Bia"])
    assert [sum(par) for par in zip(*lidos.values(), strict=True)] == da_loja
    assert lidos["Eletro"] == eletro
    assert min(lidos["Celular"]) >= 0
    assert sum(lidos["Eletro"]) == relatorio["Eletro"]["cliques_afiliados"]
    assert sum(lidos["Celular"]) == relatorio["Celular"]["cliques_afiliados"]

    domingo = await _cliques(db, contas["Bia"], [DOMINGO])
    da_semana = round(100 * sum(eletro) / sum(da_loja))
    assert domingo == {"Celular": [100 - da_semana], "Eletro": [da_semana]}
    # A leitura diária não traz a semana: segue o que a conta tem gravado.
    segunda = DOMINGO + timedelta(days=1)
    await _diaria(db, "Bia", _dia(segunda, **_do_dia(100, _panela(5))))
    assert await _cliques(db, contas["Bia"], [segunda]) == domingo


async def test_cliques_da_carga_dividem_pelos_produtos_de_todos_os_dias_dela(db, contas):
    dias = [
        _dia(S1[0], **_do_dia(10, _panela(10))),
        _dia(S1[1], **_do_dia(30, _capa(30))),
        _dia(S1[2], **_do_dia(40)),
        _dia(S1[3], afiliados=None, afiliados_itens=None),
    ]
    await _diaria(db, "Bia", *dias)
    assert await _cliques(db, contas["Bia"], S1[:3]) == {
        "Celular": [7, 23, 30],
        "Eletro": [3, 7, 10],
    }
    assert (S1[3], "afiliados", "Celular") not in await _historico(db, contas["Bia"])


async def test_robo_antigo_recebe_o_job_de_sempre(db, contas):
    await fila.criar_execucao(db, "semanal", "agenda", None, AGORA)
    job = await _lease(db, le_dias=False)
    assert set(job) == {
        "coleta_id", "execucao_id", "conta", "adspower_user_id", "grupo", "semanas",
        "afiliados_ate", "esperar_afiliados_ate", "corte", "login_auto", "tentativa",
    }  # fmt: skip


async def test_rodada_passa_na_frente_da_leitura_dos_dias(db, contas):
    lendo = await por_dia.abrir_diaria(db, TERCA)
    await db.commit()
    with pytest.raises(fila.FilaError, match="conferencia_em_andamento"):
        await por_dia.abrir_diaria(db, TERCA)
    ex = await fila.criar_execucao(db, "parcial", "manual", "quem@davinci-test.com", TERCA)
    await db.commit()
    await db.refresh(lendo)
    assert (lendo.status, ex.status) == ("cancelado", "coletando")
    # E a leitura dos dias não passa na frente da rodada.
    with pytest.raises(fila.FilaError, match="conferencia_em_andamento"):
        await por_dia.abrir_diaria(db, TERCA)


async def test_atualizar_no_instante_em_que_a_leitura_dos_dias_fecha(db, contas):
    """A rota do robô já fechou a leitura, mas o clique chega antes do commit dela."""
    lendo = await por_dia.abrir_diaria(db, TERCA)
    await db.commit()
    while job := await _lease(db, TERCA):
        await _entregar(db, job, None, TERCA, "deslogada")

    async def clique():
        async with session_scope() as s:
            return await atualizar.atualizar(s, "shopee", "quem@davinci-test.com", TERCA)

    async with session_scope() as rota:
        assert await fila.fechar_se_terminou(rota, lendo.id, TERCA)
        clicou = asyncio.create_task(clique())
        await asyncio.sleep(0.5)
        assert not clicou.done()  # espera a trava
        await rota.commit()
    assert [x["situacao"] for x in await clicou] == ["iniciada"]
    await db.refresh(lendo)
    assert lendo.status == "pronto"


# ───────────────────────────────────────────────────────────── a leitura diária


async def test_diaria_sem_relatorio_threema_tela_nem_faturamento(
    db, contas, client, make_user, auth_as, liga
):
    ex = await por_dia.abrir_diaria(db, TERCA)
    await db.commit()
    assert (ex.tipo, ex.corte) == ("parcial", datetime(2026, 10, 6, 20, 30, tzinfo=UTC))
    assert ex.esperar_afiliados_ate == datetime(2026, 10, 6, 18, 0, tzinfo=UTC)
    auth_as(await make_user(permissions={"marketing": {"view": True}}))

    async def na_tela() -> dict:
        r = await client.get(f"{API}/atualizar")
        return next(x for x in r.json() if x["plataforma"] == "shopee")

    nunca = {"plataforma": "shopee", "em_andamento": False, "atualizado_em": None}
    assert await na_tela() == nunca
    assert await _lease(db, TERCA, le_dias=False) is None  # o robô antigo não sabe ler dias
    while job := await _lease(db, TERCA):
        assert job["semanas"] == [] and job["afiliados_ate"] == "2026-10-05"
        # O domingo também: ninguém leu ainda.
        assert [x["dia"] for x in job["por_dia"]] == ["2026-10-05", "2026-10-04"]
        lido = _dia(date(2026, 10, 5), ads=[_ad("Celular", 2, 20)])
        await _entregar(db, job, dados_loja([ex.semanas[0]]) | {"semanas": [], "por_dia": [lido]})
    pronta = await fila.fechar_se_terminou(db, ex.id, TERCA)
    await db.commit()
    assert (pronta.status, pronta.relatorio) == ("pronto", None)
    assert await _historico(db, contas["Bia"])

    liga("conferencia_shopee_threema", True)
    r = await threema_aviso.enviar_pendente(db, pronta, TERCA)
    assert r == {"enviado": False, "motivo": "sem relatório"}
    with pytest.raises(fila.FilaError, match="conferencia_nao_pronta"):
        await fila.recalcular(db, pronta, TERCA)
    assert await horarios_contas.ultima_execucao(db, "shopee") is None
    assert await na_tela() == nunca
    r = await client.get(f"{API}/execucoes")
    assert r.status_code == 200 and r.json() == []
    loja = uuid.uuid4()
    conta = faturamento_conferencia.ContaConferencia(contas["Bia"].id, "shopee")
    gasto = await faturamento_conferencia.gasto_da_conferencia(
        db, {loja: [conta]}, date(2026, 10, 1), date(2026, 10, 31)
    )
    assert gasto[loja].ads is None


async def test_dia_perdido_volta_na_leitura_seguinte(db, contas):
    """A leitura de terça foi cancelada por uma rodada que também não terminou: a de quarta traz a
    segunda-feira junto. Só o que falta, e só desde domingo."""

    async def pedidos(agora) -> dict[str, list[str]]:
        job = await _lease(db, agora)
        assert job["conta"] == "Ana"
        lidos = [
            _dia(date.fromisoformat(x["dia"]), ads=[_ad("x", 1, 10)])
            | ({} if "afiliados" in x["canais"] else {"afiliados": None})
            for x in job["por_dia"]
        ]
        if agora == TERCA:  # os afiliados de segunda ainda não saíram
            lidos[0]["afiliados"] = None
        await _entregar(db, job, {"semanas": [], "por_dia": lidos}, agora)
        return {x["dia"]: list(x["canais"]) for x in job["por_dia"]}

    tudo = list(por_dia.CANAIS)
    await por_dia.abrir_diaria(db, TERCA)
    assert await pedidos(TERCA) == {"2026-10-05": tudo, "2026-10-04": tudo}
    quarta = TERCA + timedelta(days=1)
    rodada = await fila.criar_execucao(db, "semanal", "agenda", None, quarta)
    na_quarta = await pedidos(quarta)
    assert na_quarta == {
        "2026-10-06": tudo,
        "2026-10-05": ["afiliados"],
        **{d.isoformat(): tudo for d in reversed(S1)},
    }
    await fila.cancelar(db, rodada, quarta)
    # Na quinta não falta nada: só a quarta-feira.
    quinta = quarta + timedelta(days=1)
    await por_dia.abrir_diaria(db, quinta)
    assert await pedidos(quinta) == {"2026-10-07": tudo}
    # A Bia ninguém leu a semana inteira.
    bia = await _lease(db, quinta)
    assert [x["dia"] for x in bia["por_dia"]] == [f"2026-10-0{n}" for n in (7, 6, 5, 4)]


async def test_agenda_diaria_so_nos_dias_sem_rodada_e_com_a_chave(db, contas, liga):
    (diaria,) = [
        c for c in worker.WorkerSettings.cron_jobs if c.name == "cron:conferencia_shopee_diaria"
    ]
    (rodada,) = [
        c for c in worker.WorkerSettings.cron_jobs if c.name == "cron:conferencia_shopee_agenda"
    ]
    assert diaria.weekday | rodada.weekday == set(range(7))
    assert not diaria.weekday & rodada.weekday  # segunda e quarta: só a rodada
    assert (diaria.hour, diaria.minute) == (rodada.hour, rodada.minute) == (16, 30)

    liga("enable_marketing", True)
    await worker.conferencia_shopee_diaria({})
    execucoes = select(ConferenciaShopeeExecucao)
    assert (await db.execute(execucoes)).first() is None  # nasce desligada
    liga("conferencia_shopee_diaria", True)
    await worker.conferencia_shopee_diaria({})
    await worker.conferencia_shopee_diaria({})  # já está lendo: pula
    (ex,) = (await db.execute(execucoes)).scalars()
    assert fila.so_dias(ex) and ex.status == "coletando"


async def test_rota_so_entrega_dias_com_a_chave_e_o_robo_novo(db, contas, client, liga):
    liga("marketing_agent_token", "tok")
    await fila.criar_execucao(db, "semanal", "agenda", None, datetime.now(UTC))
    await db.commit()
    for chave, corpo, vem in (
        (False, {"por_dia": True}, False),
        (True, {}, False),
    ):
        liga("conferencia_shopee_diaria", chave)
        r = await client.post(f"{API}/agent/lease", json=corpo, headers={"X-Agent-Token": "tok"})
        assert ("por_dia" in r.json()["job"]) is vem
    await fila.varrer(db, datetime.now(UTC) + timedelta(days=1))
    await fila.criar_execucao(db, "semanal", "agenda", None, datetime.now(UTC))
    await db.commit()
    r = await client.post(
        f"{API}/agent/lease", json={"por_dia": True}, headers={"X-Agent-Token": "tok"}
    )
    assert r.json()["job"]["por_dia"][0]["canais"] == ["ads", "afiliados", "periodo"]


# ───────────────────────────────────────────────────────────── a carga


async def test_carga_em_partes_so_de_noite_e_so_o_que_falta(db, contas):
    noite = datetime(2026, 10, 6, 1, 30, tzinfo=UTC)  # 22:30 de segunda em Brasília
    for cedo in (AGORA, noite - timedelta(minutes=1)):
        with pytest.raises(fila.FilaError, match="carga_so_de_noite"):
            await por_dia.abrir_carga(db, cedo)
    # A Bia já tem o Ads de ontem.
    raiz = (await db.execute(select(Segment.id).where(Segment.name == "Celular"))).scalar_one()
    await historico.gravar(
        db,
        [
            historico.Linha(
                plataforma="shopee", conta_id=contas["Bia"].id, dia=DOMINGO, centro=raiz,
                canal="ads", lido_em=noite, fonte="teste", vendas=1,
            )  # fmt: skip
        ],
    )
    # 01/08 a 04/10 = 65 dias, de 15 em 15: 5 partes por conta.
    assert await por_dia.abrir_carga(db, noite) == 10
    await db.commit()
    (ex,) = (await db.execute(select(ConferenciaShopeeExecucao))).scalars()
    assert ex.corte == datetime(2026, 10, 6, 8, 0, tzinfo=UTC)  # 05:00
    assert len(await coletas_de(db, ex.id)) == 10
    ana, bia = await _lease(db, noite), await _lease(db, noite)
    assert (ana["conta"], bia["conta"], ana["semanas"]) == ("Ana", "Bia", [])
    assert ana["por_dia"][0] == {
        "dia": "2026-10-04", "canais": ["ads", "afiliados", "periodo"],
    }  # fmt: skip
    assert bia["por_dia"][0]["canais"] == ["afiliados", "periodo"]
    pedidos = [x for c in await coletas_de(db, ex.id) if c.nome == "Ana" for x in c.dados["pedido"]]
    desde = {k: min(x["dia"] for x in pedidos if k in x["canais"]) for k in por_dia.CANAIS}
    assert desde == {"ads": "2026-08-01", "afiliados": "2026-09-01", "periodo": "2026-09-05"}
    assert len({x["dia"] for x in pedidos}) == len(pedidos) == 65

    # Cada conta tem um perfil só: a parte seguinte espera a que está sendo lida...
    assert await _lease(db, noite) is None
    lido = _dia(DOMINGO, ads=[_ad("x", 1, 1)])
    dados = dados_loja([ex.semanas[0]]) | {"semanas": [], "por_dia": [lido]}
    await _entregar(db, ana, dados, noite)
    assert (await _lease(db, noite))["conta"] == "Ana"
    # ...e a que o Mac largou volta para a fila.
    assert (await _lease(db, noite + timedelta(minutes=21)))["coleta_id"] == bia["coleta_id"]

    # O dia lido sai da próxima carga.
    await fila.cancelar(db, ex, noite)
    await por_dia.abrir_carga(db, noite)
    await db.commit()
    ana = await _lease(db, noite)
    assert ana["por_dia"][0]["dia"] == "2026-10-03"
