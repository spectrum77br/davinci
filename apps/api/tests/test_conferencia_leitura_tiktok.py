"""Conferência do TikTok (M-435, 04/12/2026): da leitura do robô do Mac até o relatório da rodada.

O que fica travado:
  • as 9 contas com perfil, centros e loja do Bling, pelo script;
  • o exemplo do pedido (22–28/11, VR e Inova fora) e o Ads de 08–14/11, por centro de custo;
  • cada dia: centros + "outros" = afiliados da conta, ao centavo; os dias somam a semana;
  • Jlas e Poofy sem Ads: coleta ok; VR e Inova deslogadas: erro, e nada gravado;
  • a rodada de segunda e de quarta espera a leitura; a diária não tem rodada nem Threema;
  • a página de outra loja não grava número; nada com a Shopee coletando; Faturamento sem TikTok.
Os números da Mini são os do painel (04/12/2026); os das outras só completam os totais da foto 6.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app import worker
from app.config import get_settings
from app.models import (
    BlingOrder,
    ConferenciaShopeeColeta,
    ConferenciaShopeeConta,
    ConferenciaShopeeExecucao,
    Integration,
    IntegrationPlatform,
    Segment,
    StoreInfo,
)
from app.routers.marketing_conferencia_leituras import ResultadoIn
from app.security.cipher import encrypt_json
from app.services import faturamento_conferencia, threema_envios
from app.services.conferencia_shopee import fila, historico, leituras, servidor
from app.services.conferencia_shopee.coletores import tiktok
from app.services.conferencia_shopee.contas_tabela import contas_com_tabela
from app.services.marketplaces.tiktok import TikTokClient
from scripts import conferencia_leituras as script
from tests.test_conferencia_shopee_fila import coletas_de, em_contas, semear_contas

pytestmark = pytest.mark.asyncio

# Segunda 30/11/2026, 15:15 em Brasília: a semana fechada é 22–28/11.
SEGUNDA = datetime(2026, 11, 30, 18, 15, tzinfo=UTC)
MIN = timedelta(minutes=1)
CELULAR_ELETRO, MALA = ("Celular", "Eletro"), ("Mala",)
NOVE = {
    "Atv": ("k1docw54", CELULAR_ELETRO),
    "Barbosa": ("k1doawhd", CELULAR_ELETRO),
    "Eron": ("k1dob6ck", CELULAR_ELETRO),
    "Injox": ("k1dodnlm", CELULAR_ELETRO),
    "Inova": ("k1dkfe65", MALA),
    "Jlas": ("k1dkfg0l", CELULAR_ELETRO),
    "Mini": ("k1do62dn", CELULAR_ELETRO),
    "Poofy": ("k1dohvrh", MALA),
    "VR": ("k1hnnefy", CELULAR_ELETRO),
}

METRICAS = ("vendas", "investimento", "pedidos", "impressoes", "cliques")
# A Mini no painel do TikTok, na ordem de METRICAS.
MINI_AFILIADOS = {
    date(2026, 11, 22): (6334.54, 262.14, 3, 55426, 6889),
    date(2026, 11, 23): (1611.57, 74.16, 2, 41261, 4894),
    date(2026, 11, 24): (6751.76, 293.29, 7, 54584, 5421),
    date(2026, 11, 25): (6391.23, 289.39, 7, 36219, 4268),
    date(2026, 11, 26): (2160.30, 0, 1, 34862, 3964),
    date(2026, 11, 27): (17166.67, 574.05, 17, 55276, 5884),
    date(2026, 11, 28): (8529.49, 336.64, 8, 61187, 6790),
}
# A venda do Ads só foi lida somada: vai toda no último dia.
MINI_ADS = {
    date(2026, 11, 9): (0, 12.98, 0, 517, 31),
    date(2026, 11, 10): (0, 18.57, 4, 1213, 86),
    date(2026, 11, 11): (0, 20, 3, 1493, 103),
    date(2026, 11, 12): (0, 16.48, 0, 1890, 124),
    date(2026, 11, 13): (0, 20, 3, 1752, 98),
    date(2026, 11, 14): (17083.34, 20, 1, 2671, 106),
}
SABADO = date(2026, 11, 28)
# conta → (afiliados por dia, categoria da venda, Ads por dia ou None = sem conta de Ads)
PAINEL = {
    "Barbosa": ({SABADO: (21871.51, 1086.93, 20, 724377, 80000)}, "601739", {}),
    "Eron": ({SABADO: (3740.74, 220.67, 9, 0, 0)}, "600942", {}),
    "Jlas": ({}, None, None),
    "Mini": (MINI_AFILIADOS, "601739", MINI_ADS),
    "Poofy": ({SABADO: (2227.45, 167, 5, 11045, 900)}, "824584", None),
}
DESLOGADAS = ("Inova", "VR")


@pytest.fixture(autouse=True)
def lojas(monkeypatch) -> dict[str, str]:
    """A leitura ligada, e o que a API do TikTok responde: a loja de cada conta (None = caiu)."""
    monkeypatch.setattr(get_settings(), "conferencia_leituras", "tiktok=15:15")
    numeros = {nome: f"loja-{nome}" for nome in NOVE}

    async def fetch_shop_info(token: str, app_key: str, app_secret: str) -> dict:
        if numeros[token] is None:
            raise RuntimeError(f"https://open-api.teste/shops?access_token={token}")
        return {"id": numeros[token]}

    monkeypatch.setattr(TikTokClient, "fetch_shop_info", staticmethod(fetch_shop_info))
    return numeros


@pytest.fixture
async def nove(db, make_user) -> dict[str, ConferenciaShopeeConta]:
    """As 9 contas da aba Contas, com loja, um pedido por semana e o cadastro feito pelo script."""
    dono = await make_user()
    for i, (nome, (_, centros)) in enumerate(NOVE.items()):
        integracao = Integration(
            user_id=dono.id,
            platform=IntegrationPlatform.TIKTOK,
            name=nome,
            credentials=encrypt_json({"access_token": nome, "app_key": "k", "app_secret": "s"}),
        )
        db.add(integracao)
        await db.flush()
        loja = StoreInfo(
            user_id=dono.id,
            platform="tiktok",
            account_name=nome.lower(),
            bling_store_id=f"30{i}",
            integration_id=integracao.id,
        )
        db.add(loja)
        await db.flush()
        for semana in range(5):
            db.add(
                BlingOrder(
                    bling_id=100 * i + semana,
                    item_index=0,
                    numero=f"{i}-{semana}",
                    loja=loja.bling_store_id,
                    data=datetime(2026, 11, 29, 12, tzinfo=UTC) - timedelta(weeks=semana, days=1),
                    situacao="6",
                    total=Decimal(100),
                    item_codigo="dg053.sp",
                    itemvalor=Decimal(100),
                    item_quantidade=1,
                )
            )
        await em_contas(
            db, dono, "tiktok", nome, *centros, store_info_id=loja.id, integration_id=integracao.id
        )
    await script.rodar(["contas", "--gravar"])
    return {c.nome: c for c in (await db.execute(select(ConferenciaShopeeConta))).scalars()}


def _bloco(numeros: tuple | None, categoria: str | None, por_item: bool) -> dict:
    total = dict(zip(METRICAS, numeros or (0,) * len(METRICAS), strict=True))
    itens = [{"chave": categoria, "vendas": total["vendas"]}] if numeros else []
    return {"total": total, "itens": itens if por_item else None}


async def entregar(db, job: dict, agora: datetime, **corpo) -> ConferenciaShopeeColeta:
    """O resultado pelo mesmo contrato da porta."""
    corpo = ResultadoIn(**{"status": "ok", **corpo}).model_dump()
    return await leituras.registrar(db, job["coleta_id"], **corpo, agora=agora)


async def robo(db, agora: datetime, painel: dict = PAINEL) -> list[ConferenciaShopeeColeta]:
    """O robô do Mac: lê as contas da fila, uma a uma, no painel de mentira."""
    feitas = []
    while job := await leituras.lease(db, "mac", agora):
        nome = job["conta"]
        afiliados, categoria, ads = painel.get(nome, ({}, None, {}))
        periodo = [job["ate"] - timedelta(days=i) for i in range((job["ate"] - job["de"]).days + 1)]
        fora = nome in DESLOGADAS
        dias = [
            {
                "dia": dia,
                "afiliados": _bloco(afiliados.get(dia), categoria, job["por_item"]),
                "ads": None if ads is None else _bloco(ads.get(dia), None, False),
            }
            for dia in periodo
        ]
        corpo = (
            {"status": "deslogada", "erro": "conta deslogada no perfil"}
            if fora
            else {"sem_ads": ads is None, "dias": dias, "loja": f"loja-{nome}"}
        )
        feitas.append(await entregar(db, job, agora, **corpo))
    await db.commit()
    return feitas


async def rodadas(db) -> list[ConferenciaShopeeExecucao]:
    ex = ConferenciaShopeeExecucao
    return list((await db.execute(select(ex).order_by(ex.criado_em))).scalars())


async def somas(db, contas: dict, canal: str, de: date, ate: date, *metricas: str) -> dict:
    """Como o Resumo soma: cada centro de custo, e o Geral sem o que ficou fora ("-1")."""
    nomes = {str(i): n for i, n in await db.execute(select(Segment.id, Segment.name))}
    total: dict = defaultdict(lambda: [0] * len(metricas))
    ids = [c.id for c in contas.values()]
    for linha in await historico.ler(db, "tiktok", ids, de, ate):
        if linha.canal != canal or linha.centro == historico.CENTRO_FORA:
            continue
        for i, metrica in enumerate(metricas):
            valor = getattr(linha, metrica) or 0
            total["Geral"][i] += valor
            if linha.centro in nomes:
                total[nomes[linha.centro]][i] += valor
    return {nome: tuple(float(v) for v in valores) for nome, valores in total.items()}


# ───────────────────────────────────────────────────────────── as contas


async def test_as_nove_contas_com_perfil_centros_e_loja(db, nove, capsys):
    tabelas = await contas_com_tabela(db, "tiktok")
    assert {t.nome: (t.conta.adspower_user_id, len(t.centros)) for t in tabelas} == {
        nome: (perfil, len(centros)) for nome, (perfil, centros) in NOVE.items()
    }
    assert all(t.marcada and t.conta.bling_loja_id and t.conta.integration_id for t in tabelas)
    assert {n: c.grupo for n, c in nove.items() if c.grupo == "mala"} == {
        "Inova": "mala",
        "Poofy": "mala",
    }
    capsys.readouterr()
    await script.rodar(["contas", "--gravar"])
    saida = capsys.readouterr().out
    assert all(f"tiktok · {n}: já estava certa, loja loja-{n}\n" in saida for n in NOVE)


# ───────────────────────────────────────────────────────────── a agenda


async def test_rodada_na_segunda_e_na_quarta_e_a_diaria_sem_threema(db, nove, monkeypatch):
    mandados = []

    async def enviar(*a, **kw):
        mandados.append(a)
        return {"sent": ["x"], "failed": []}

    monkeypatch.setattr(threema_envios, "enviar", enviar)
    assert await leituras.abrir_do_dia(db, SEGUNDA - 10 * MIN) == {}
    assert await leituras.abrir_do_dia(db, SEGUNDA) == {"tiktok": 9}
    assert await leituras.abrir_do_dia(db, SEGUNDA + 10 * MIN) == {}
    (segunda,) = await rodadas(db)
    assert (segunda.plataforma, segunda.tipo, segunda.origem) == ("tiktok", "semanal", "agenda")
    assert segunda.semanas[0] == {"inicio": "2026-11-22", "fim": "2026-11-28"}
    await fila.cancelar(db, segunda, SEGUNDA + 20 * MIN)

    # Terça: só a leitura, que não tem o que mandar no Threema.
    terca = SEGUNDA + timedelta(days=1)
    assert await leituras.abrir_do_dia(db, terca) == {"tiktok": 9}
    assert len(await robo(db, terca)) == 9
    await worker.conferencia_shopee_varrer({})
    assert len(await rodadas(db)) == 1 and mandados == []

    assert await leituras.abrir_do_dia(db, SEGUNDA + timedelta(days=2)) == {"tiktok": 9}
    assert [r.tipo for r in await rodadas(db)] == ["semanal", "semanal"]


async def test_nada_com_a_shopee_coletando(db, nove):
    """Atualizar › Geral põe as duas: o robô só lê o TikTok depois da última loja da Shopee."""
    await semear_contas(db, (("k-ana", "Ana", "mala", True, 0),))
    for plataforma in ("shopee", "tiktok"):
        ex = await fila.criar_execucao(
            db, "semanal", "manual", None, SEGUNDA, plataforma=plataforma
        )
        if plataforma == "shopee":
            shopee = ex
    assert await leituras.lease(db, "mac", SEGUNDA) is None
    await fila.cancelar(db, shopee, SEGUNDA)
    assert (await leituras.lease(db, "mac", SEGUNDA))["conta"] == "Atv"
    assert await leituras.lease(db, "mac", SEGUNDA) is None  # uma conta por vez


# ───────────────────────────────────────────────────────────── os números


async def test_exemplo_do_pedido(db, nove):
    await leituras.abrir(db, "tiktok", SEGUNDA)
    feitas = {c.nome: (c.status, c.erro) for c in await robo(db, SEGUNDA)}
    assert {n: feitas.pop(n) for n in DESLOGADAS} == dict.fromkeys(
        DESLOGADAS, ("deslogada", "conta deslogada no perfil")
    )
    assert set(feitas.values()) == {("ok", None)}

    semana = (date(2026, 11, 22), SABADO)
    assert await somas(db, nove, historico.AFILIADOS, *semana, "vendas", "investimento") == {
        "Celular": (70817.07, 2916.60),
        "Eletro": (3740.74, 220.67),
        "Mala": (2227.45, 167.00),
        "Geral": (76785.26, 3304.27),
    }
    # Só existem por conta: de quem tem Celular e Eletro, vão só no Geral.
    impressoes = await somas(db, nove, historico.AFILIADOS, *semana, "impressoes")
    assert (impressoes["Mala"], impressoes["Geral"]) == ((11045,), (1074237,))
    assert impressoes["Celular"] == impressoes["Eletro"] == (0,)

    ads = (historico.ADS, date(2026, 11, 8), date(2026, 11, 14))
    assert (await somas(db, nove, *ads, "investimento", "vendas"))["Geral"] == (108.03, 17083.34)
    com_ads = {x.conta_id for x in await historico.ler(
        db, "tiktok", [c.id for c in nove.values()], *ads[1:]
    ) if x.canal == historico.ADS}
    assert com_ads == {nove[n].id for n in ("Atv", "Barbosa", "Eron", "Injox", "Mini")}


async def test_centros_mais_outros_somam_os_afiliados_do_dia(db, nove):
    """Categoria que a conta não tem, ou que ninguém conhece, fica fora — e nada some."""
    await leituras.abrir(db, "tiktok", SEGUNDA)
    job = await leituras.lease(db, "mac", SEGUNDA)
    vendas = [("601739", 3333.33), ("600942", 1111.11), ("824584", 777.77), ("999", 0.01)]
    dias = {date(2026, 11, 28): vendas, date(2026, 11, 27): vendas[:2], date(2026, 11, 26): []}
    corpo = [
        {
            "dia": dia,
            "afiliados": {
                "total": {"vendas": 6334.54, "investimento": 262.14},
                "itens": [{"chave": c, "vendas": v} for c, v in itens],
            },
        }
        for dia, itens in dias.items()
    ]
    await entregar(db, job, SEGUNDA, dias=corpo)
    por_dia: dict = defaultdict(lambda: [Decimal(0), Decimal(0)])
    fora = {}
    for x in await historico.ler(db, "tiktok", [nove["Atv"].id], min(dias), max(dias)):
        por_dia[x.dia][0] += x.vendas
        por_dia[x.dia][1] += x.investimento
        if x.centro == historico.CENTRO_FORA:
            fora[x.dia] = x.vendas
    assert dict(por_dia) == dict.fromkeys(dias, [Decimal("6334.54"), Decimal("262.14")])
    assert fora == {
        date(2026, 11, 28): Decimal("1890.10"),
        date(2026, 11, 27): Decimal("1890.10"),
        date(2026, 11, 26): Decimal("6334.54"),
    }


async def test_pagina_de_outra_loja_nao_grava_numero(db, nove, lojas):
    """Já na primeira leitura: a loja certa é a da integração da conta."""

    async def ler(dia: int, loja: str, venda: float) -> tuple:
        agora = SEGUNDA + timedelta(days=dia)
        await leituras.abrir(db, "tiktok", agora)
        job = await leituras.lease(db, "mac", agora)
        dias = [{"dia": SABADO, "afiliados": {"total": {"vendas": venda}, "itens": []}}]
        c = await entregar(db, job, agora, sem_ads=True, loja=loja, dias=dias)
        linhas = await historico.ler(db, "tiktok", [nove["Atv"].id], SABADO, SABADO)
        gravado = [x.vendas for x in linhas if x.vendas]
        return c.nome, c.status, c.erro, c.dados.get("loja"), c.dados["sem_ads"], gravado

    trocada = ("Atv", "erro", "o perfil abriu a loja de outra conta", None, False)
    assert await ler(0, "loja-Mini", 10) == (*trocada, [])
    lojas["Atv"] = None
    sem_conferir = "não deu para conferir se a loja do perfil é a da conta"
    assert await ler(1, "loja-Atv", 20) == ("Atv", "erro", sem_conferir, None, False, [])
    lojas["Atv"] = "loja-Atv"
    assert await ler(2, "loja-Atv", 30) == ("Atv", "ok", None, "loja-Atv", True, [30])
    # Conferida uma vez, a API fora do ar não segura a leitura; outra loja continua não passando.
    lojas["Atv"] = None
    assert await ler(3, "loja-Atv", 40) == ("Atv", "ok", None, "loja-Atv", True, [40])
    assert await ler(4, "loja-Mini", 50) == ("Atv", "erro", sem_conferir, None, False, [40])


# ───────────────────────────────────────────────────────────── a rodada


async def _rodar(execucao, agora: datetime, monkeypatch) -> dict:
    monkeypatch.setattr(tiktok, "_agora", lambda: agora)
    return await servidor.coletar_execucao(execucao.id, relogio=lambda: agora)


async def test_rodada_espera_a_leitura_e_soma_os_dias(db, nove, monkeypatch):
    await leituras.abrir_do_dia(db, SEGUNDA)
    await db.commit()
    (ex,) = await rodadas(db)
    assert (await _rodar(ex, SEGUNDA + MIN, monkeypatch))["fechou"] is False
    assert {(c.status, c.erro) for c in await coletas_de(db, ex.id)} == {
        ("pendente", tiktok.ESPERANDO)
    }
    assert ex.id in await fila.execucoes_servidor_paradas(db, SEGUNDA + 12 * MIN)

    await robo(db, SEGUNDA + 12 * MIN)
    assert (await _rodar(ex, SEGUNDA + 12 * MIN, monkeypatch))["fechou"] is True
    coletas = {c.nome: c for c in await coletas_de(db, ex.id)}
    # VR e Inova: erro com o motivo. Jlas e Poofy, sem Ads: ok.
    for nome in DESLOGADAS:
        c = coletas.pop(nome)
        assert (c.status, c.erro, c.dados) == ("erro", "conta deslogada no perfil", None)
    assert {n: (c.status, c.erro) for n, c in coletas.items()} == dict.fromkeys(
        coletas, ("ok", None)
    )
    assert {n for n, c in coletas.items() if c.dados.get("sem_ads")} == {"Jlas", "Poofy"}

    await db.refresh(ex)
    s1, _, s3, _ = ex.relatorio["geral"]["semanas"]
    assert (s1["vendas_afiliados"], s1["invest_afiliados"]) == (76785.26, 3304.27)
    assert (s3["invest_ads"], s3["vendas_ads"]) == (108.03, 17083.34)
    mini = next(
        linha
        for g in ex.relatorio["grupos"]
        if g["chave"] == "celular"
        for linha in g["linhas"]
        if linha["conta"] == "Mini"
    )["semanas"][0]
    # Os 7 dias da Mini = a semana do painel.
    assert (mini["vendas_afiliados"], mini["invest_afiliados"], mini["cliques_afiliados"]) == (
        48945.56,
        1829.67,
        38110,
    )
    assert [d["conta"] for d in ex.relatorio["contas_sem_dados"]] == ["Inova", "VR"]


async def test_sem_a_leitura_a_rodada_usa_o_que_ja_tem_antes_do_corte(db, nove, monkeypatch):
    """O robô parou: às 17:00 (o corte é 17:30) a rodada fecha com o que leu no sábado."""
    await leituras.abrir(db, "tiktok", SEGUNDA - timedelta(days=1))
    await robo(db, SEGUNDA - timedelta(days=1))
    await leituras.abrir_do_dia(db, SEGUNDA)
    await db.commit()
    (ex,) = await rodadas(db)
    cinco = ex.corte - 30 * MIN
    assert (await _rodar(ex, cinco - MIN, monkeypatch))["fechou"] is False
    assert (await _rodar(ex, cinco + 10 * MIN, monkeypatch))["fechou"] is True
    await db.refresh(ex)
    assert ex.relatorio["geral"]["semanas"][0]["vendas_afiliados"] == 76785.26


async def test_dia_sem_leitura_deixa_a_semana_com_traco_e_o_motivo(db, nove, monkeypatch):
    await leituras.abrir_do_dia(db, SEGUNDA)
    await robo(db, SEGUNDA)
    (ex,) = await rodadas(db)
    d = historico.ConferenciaDia
    linhas = select(d).where(d.conta_id == nove["Mini"].id, d.dia == date(2026, 11, 24))
    for linha in (await db.execute(linhas)).scalars():
        await db.delete(linha)
    await db.commit()
    await _rodar(ex, SEGUNDA + MIN, monkeypatch)
    mini = next(c for c in await coletas_de(db, ex.id) if c.nome == "Mini")
    assert mini.status == "parcial"
    s1, s2, *_ = mini.dados["semanas"]
    assert s1["avisos"] == [
        "Afiliados: falta dia lido na semana",
        "Ads: falta dia lido na semana",
    ]
    assert (s1.get("afiliados"), s2["avisos"]) == (None, [])


async def test_ontem_ainda_aberto_no_tiktok_sai_com_traco(db, nove, monkeypatch):
    """Atualizar na quarta: domingo a terça, e os afiliados de terça só saem amanhã."""
    quarta = SEGUNDA + timedelta(days=2)
    ex = await fila.criar_execucao(db, "parcial", "manual", None, quarta, plataforma="tiktok")
    while job := await leituras.lease(db, "mac", quarta):
        dias = [job["de"] + timedelta(days=i) for i in range((job["ate"] - job["de"]).days + 1)]
        corpo = [
            {
                "dia": dia,
                "afiliados": _bloco(None, None, True) if dia < job["ate"] else None,
                "ads": _bloco(None, None, False),
            }
            for dia in dias
        ]
        await entregar(db, job, quarta, dias=corpo, loja=f"loja-{job['conta']}")
    await db.commit()
    await _rodar(ex, quarta + MIN, monkeypatch)
    mini = next(c for c in await coletas_de(db, ex.id) if c.nome == "Mini")
    s1, s2, *_ = mini.dados["semanas"]
    assert (s1["inicio"], s1["fim"]) == ("2026-11-29", "2026-12-01")
    assert (s1.get("afiliados"), s1["ads"]["vendas"]) == (None, 0)
    # O outro aviso é das Vendas: aqui não há pedido do Bling nesta semana.
    assert s1["avisos"][1:] == ["Afiliados: o TikTok ainda não fechou o último dia"]
    assert (s2["afiliados"]["vendas"], s2["avisos"]) == (0, [])


async def test_faturamento_nao_soma_o_tiktok(db, nove, monkeypatch):
    await leituras.abrir_do_dia(db, SEGUNDA)
    await robo(db, SEGUNDA)
    (ex,) = await rodadas(db)
    await _rodar(ex, SEGUNDA + MIN, monkeypatch)
    assert await db.scalar(select(func.count()).where(ConferenciaShopeeExecucao.status == "pronto"))
    loja, mini = uuid4(), nove["Mini"]
    gasto = await faturamento_conferencia.gasto_da_conferencia(
        db,
        {loja: [faturamento_conferencia.ContaConferencia(id=mini.id, plataforma="tiktok")]},
        date(2026, 11, 22),
        SABADO,
    )
    sem_conta = await faturamento_conferencia.gasto_da_conferencia(
        db, {loja: []}, date(2026, 11, 22), SABADO
    )
    assert gasto == sem_conta
