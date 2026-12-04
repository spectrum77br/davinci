"""As leituras do robô do Mac (M-435 a M-437, 04/12/2026): a fila, a porta e a gravação.

O que fica travado:
  • abrir: a agenda abre uma vez por dia, mesmo com reinício; Atualizar duas vezes = uma leitura;
    plataforma fora da chave CONFERENCIA_LEITURAS não abre nem sai; conta sem perfil = erro;
  • a entrega: uma por vez, também com dois robôs; nada com a Shopee coletando nem nas pausas; a
    carga só de noite e depois das diárias; o robô da Shopee nunca recebe leitura;
  • o resultado: falha não apaga, releitura não duplica, só o gasto lido preserva as vendas; a conta
    que passa do total para os centros (ML) não soma em dobro; perfil em uso volta 3 vezes;
  • a leitura não aparece na tela, no varredor nem no Faturamento, e não prende rodada do ML;
  • as semanas do histórico têm o formato dos coletores.
A divisão por centro de custo está em test_conferencia_leituras_centros. Só dados FALSOS.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

import app.db as _db
from app import worker
from app.config import get_settings
from app.models import (
    ConferenciaShopeeColeta,
    ConferenciaShopeeConta,
    Integration,
    IntegrationPlatform,
    PricingAccount,
    PricingPlatform,
    Product,
    ProductLink,
    Segment,
    UserRole,
)
from app.routers import marketing_conferencia as mc
from app.routers import marketing_conferencia_leituras as porta
from app.services import faturamento_conferencia
from app.services.conferencia_shopee import dados, fila, historico, leituras
from app.services.conferencia_shopee.coletores import Semana
from app.services.conferencia_shopee.contas_lidas import situacao_das_contas
from scripts import conferencia_leituras as script
from tests.test_conferencia_shopee_fila import em_contas, semear_contas

pytestmark = pytest.mark.asyncio

API = "/api/marketing/conferencia-shopee"
TOKEN = {"X-Agent-Token": "t0k"}
# Sexta 04/12/2026, 08:10 em Brasília.
AGORA = datetime(2026, 12, 4, 11, 10, tzinfo=UTC)
ONTEM = date(2026, 12, 3)
MIN = timedelta(minutes=1)


def as_(hora: int, minuto: int = 0) -> datetime:
    """04/12/2026 nessa hora de Brasília."""
    return datetime(2026, 12, 4, 3, tzinfo=UTC) + timedelta(hours=hora, minutes=minuto)


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    from app.main import app

    if not any(getattr(r, "path", "").startswith(API + "/agent/leituras") for r in app.routes):
        app.include_router(porta.router)
    if not any(getattr(r, "path", "") == f"{API}/agent/lease" for r in app.routes):
        app.include_router(mc.router)


@pytest.fixture(autouse=True)
def chave(monkeypatch):
    """A chave ligada nas três, e a hora da porta parada em AGORA."""

    def por(valor: str) -> None:
        monkeypatch.setattr(get_settings(), "conferencia_leituras", valor)

    por("amazon=08:00; tiktok=15:15; ml=15:30")
    monkeypatch.setattr(get_settings(), "marketing_agent_token", TOKEN["X-Agent-Token"])
    monkeypatch.setattr(porta, "_agora", lambda: AGORA)
    return por


@pytest.fixture
async def contas(db, make_user) -> dict[str, ConferenciaShopeeConta]:
    """Kia (Celular e Eletro) e KFA (Mala) na Amazon, Poofy (Mala) no ML; Vita sem a caixinha e
    Nexus sem tabela em Contas ficam de fora."""
    dono = await make_user()
    contas = {
        nome: ConferenciaShopeeConta(
            plataforma=plataforma, nome=nome, conta_key=nome.lower(), grupo="celular",
            ativo=ativo, adspower_user_id=f"k-{plataforma}-{nome}",
        )
        for plataforma, nome, ativo in (
            ("amazon", "Kia", True),
            ("amazon", "KFA", True),
            ("amazon", "Vita", False),
            ("amazon", "Nexus", True),
            ("ml", "Poofy", True),
        )
    }
    db.add_all(contas.values())
    await db.commit()
    await em_contas(db, dono, "amazon", "Kia", "Celular", "Eletro")
    await em_contas(db, dono, "amazon", "KFA", "Mala")
    await em_contas(db, dono, "amazon", "Vita")
    await em_contas(db, dono, "ml", "Poofy", "Celular", "Eletro")
    return contas


async def lidas(db, **filtro) -> list[ConferenciaShopeeColeta]:
    return list(
        (
            await db.execute(
                select(ConferenciaShopeeColeta)
                .filter_by(**filtro)
                .where(ConferenciaShopeeColeta.leitura.is_not(None))
                .order_by(ConferenciaShopeeColeta.criado_em)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )


async def centros_por_nome(db) -> dict[str, str]:
    return {n: str(i) for i, n in await db.execute(select(Segment.id, Segment.slug))}


async def no_historico(db, conta, canal: str = historico.ADS) -> dict[tuple, historico.Linha]:
    linhas = await historico.ler(
        db, conta.plataforma, [conta.id], date(2026, 8, 1), date(2026, 12, 31)
    )
    return {(x.dia, x.centro): x for x in linhas if x.canal == canal}


def numeros(**campos) -> dict:
    vazio = dict.fromkeys(
        ("vendas", "impressoes", "cliques", "pedidos", "unidades", "investimento")
    )
    return {**vazio, **campos}


def bloco(itens=None, **total) -> dict:
    return {"total": numeros(**total), "itens": itens}


def item(chave, titulo=None, **campos) -> dict:
    return {"chave": chave, "titulo": titulo, **numeros(**campos)}


# ───────────────────────────────────────────────────────────── a porta


async def test_porta_entrega_recebe_e_grava(db, client, contas):
    await leituras.abrir(db, "amazon", AGORA)
    await db.commit()
    assert (await client.post(f"{API}/agent/leituras/lease", json={})).status_code == 401

    r = await client.post(f"{API}/agent/leituras/lease", json={"agente": "mac"}, headers=TOKEN)
    assert r.status_code == 200, r.text
    job = r.json()["job"]
    kfa = (await lidas(db, nome="KFA"))[0]
    assert job == {
        "coleta_id": str(kfa.id),
        "plataforma": "amazon",
        "conta": "KFA",
        "adspower_user_id": "k-amazon-KFA",
        "de": "2026-11-20",
        "ate": "2026-12-03",
        "por_item": False,
    }
    assert (kfa.status, kfa.agente, kfa.tentativas) == ("coletando", "mac", 1)

    url = f"{API}/agent/leituras/{job['coleta_id']}/resultado"
    corpo = {
        "status": "ok",
        "dias": [
            {"dia": "2026-12-03", "ads": {"total": {"investimento": 10.5, "vendas": 0}}},
            {"dia": "2026-12-02", "afiliados": None, "ads": None},
        ],
    }
    assert (await client.post(url, json=corpo)).status_code == 401
    r = await client.post(url, json=corpo, headers=TOKEN)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "ok": True, "status": "ok", "reagendada": False, "disponivel_apos": None,
    }
    mala = (await centros_por_nome(db))["mala"]
    gravadas = await no_historico(db, contas["KFA"])
    assert set(gravadas) == {(ONTEM, mala), (ONTEM, "0")}
    linha = gravadas[ONTEM, mala]
    assert (linha.investimento, linha.vendas, linha.impressoes) == (Decimal("10.50"), 0, None)
    assert linha.fonte == "robo_mac"

    # Já terminou, não existe, e o que não é do contrato.
    r = await client.post(url, json=corpo, headers=TOKEN)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "coleta_ja_concluida")
    r = await client.post(f"{API}/agent/leituras/{uuid4()}/resultado", json=corpo, headers=TOKEN)
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "coleta_nao_encontrada")


@pytest.mark.parametrize(
    "corpo",
    [
        b"isto nao e json",
        b'{"status": "ok", "dias": [{"dia": "2026-12-03", "ads": {"total": {"vendas": NaN}}}]}',
        b'{"status": "aguardando_afiliados"}',
        b'{"status": "ok", "dias": [{"dia": "2026-12-04"}]}',  # hoje não foi pedido
        # O mesmo dia duas vezes: o histórico recusa.
        b'{"status": "ok", "dias": [{"dia": "2026-12-03", "ads": {"total": {"pedidos": 1}}},'
        b' {"dia": "2026-12-03", "ads": {"total": {"pedidos": 2}}}]}',
    ],
)
async def test_porta_recusa_e_nao_grava_nada(db, client, contas, corpo):
    await leituras.abrir(db, "amazon", AGORA)
    job = await leituras.lease(db, "mac", AGORA)
    await db.commit()
    url = f"{API}/agent/leituras/{job['coleta_id']}/resultado"
    r = await client.post(url, content=corpo, headers=TOKEN)
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "conferencia_payload_invalido")
    assert not await no_historico(db, contas["KFA"])
    assert (await lidas(db, nome="KFA"))[0].status == "coletando"
    # O robô fecha a leitura mandando só o status e o erro.
    r = await client.post(url, json={"status": "erro", "erro": "recusado"}, headers=TOKEN)
    assert (r.status_code, r.json()["status"]) == (200, "erro")


async def test_porta_recusa_corpo_grande(client):
    r = await client.post(
        f"{API}/agent/leituras/{uuid4()}/resultado",
        content=b"x" * (mc.MAX_CORPO + 1),
        headers=TOKEN,
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (413, "conferencia_payload_grande")


# ───────────────────────────────────────────────────────────── abrir


async def test_agenda_abre_uma_vez_por_dia(db, contas):
    assert await leituras.abrir_do_dia(db, as_(7, 50)) == {}
    assert await leituras.abrir_do_dia(db, as_(8, 0)) == {"amazon": 2}
    # Worker reiniciado, 10 min depois, e depois de lidas.
    assert await leituras.abrir_do_dia(db, as_(8, 0)) == {}
    for coleta in await lidas(db):
        coleta.status = "ok"
    assert await leituras.abrir_do_dia(db, as_(8, 10)) == {}
    assert await leituras.abrir_do_dia(db, as_(15, 40)) == {"tiktok": 0, "ml": 1}
    assert await leituras.abrir_do_dia(db, as_(15, 50)) == {"tiktok": 0}  # sem conta nenhuma
    assert await leituras.abrir_do_dia(db, as_(8) + timedelta(days=1)) == {"amazon": 2}

    primeira = (await lidas(db, nome="Kia"))[0]
    assert (primeira.leitura, primeira.execucao_id) == ("diaria", None)
    assert (primeira.de, primeira.ate) == (ONTEM - timedelta(days=13), ONTEM)
    assert {c.nome for c in await lidas(db)} == {"Kia", "KFA", "Poofy"}


async def test_chave_vazia_ou_torta_nao_abre_nada(db, contas, chave):
    for valor in ("", "shopee=08:00;amazon;ml=25:00"):
        chave(valor)
        assert await leituras.abrir_do_dia(db, as_(23)) == {}
        assert await leituras.abrir(db, "amazon", AGORA) == 0
    # Aberta antes de desligar: não sai para o robô.
    chave("amazon=08:00")
    await leituras.abrir(db, "amazon", AGORA)
    chave("ml=15:30")
    assert await leituras.lease(db, "mac", AGORA) is None


async def test_atualizar_duas_vezes_e_uma_leitura(db, contas):
    for minuto in (0, 5):
        ex = await fila.criar_execucao(
            db, "semanal", "manual", None, AGORA + minuto * MIN, plataforma="amazon"
        )
        await fila.cancelar(db, ex, AGORA + minuto * MIN)
    assert [c.nome for c in await lidas(db)] == ["KFA", "Kia"]
    assert (await lidas(db))[0].criado_em == AGORA + 5 * MIN

    # A que já está em andamento fica como está.
    job = await leituras.lease(db, "mac", AGORA + 6 * MIN)
    assert await leituras.abrir(db, "amazon", AGORA + 7 * MIN) == 1
    em_andamento = (await lidas(db, status="coletando"))[0]
    assert em_andamento.id == job["coleta_id"]
    assert len(await lidas(db)) == 2

    # A rodada da agenda não pede leitura.
    await fila.criar_execucao(db, "semanal", "agenda", None, as_(13, 30), plataforma="ml")
    assert not await lidas(db, nome="Poofy")


async def test_conta_sem_perfil_vira_erro(db, contas):
    contas["Kia"].adspower_user_id = None
    await leituras.abrir(db, "amazon", AGORA)
    kia = (await lidas(db, nome="Kia"))[0]
    assert (kia.status, kia.erro) == ("erro", "conta sem perfil do AdsPower")
    assert kia.concluido_em is not None


async def test_carga_por_conta_e_mes_nao_repete(db, contas):
    de, ate = date(2026, 8, 1), date(2026, 10, 15)
    assert await leituras.abrir_carga(db, "amazon", de, ate, AGORA) == 6
    kia = await lidas(db, nome="Kia")
    assert [(c.de.isoformat(), c.ate.isoformat()) for c in kia] == [
        ("2026-08-01", "2026-08-31"),
        ("2026-09-01", "2026-09-30"),
        ("2026-10-01", "2026-10-15"),
    ]
    assert await leituras.abrir_carga(db, "amazon", de, ate, AGORA) == 0
    kia[0].status, kia[1].status = "ok", "deslogada"
    await db.flush()
    assert await leituras.abrir_carga(db, "amazon", de, ate, AGORA) == 1  # a deslogada
    assert await leituras.abrir_carga(db, "amazon", de, ate, AGORA, refazer=True) == 1  # a pronta
    for plataforma, fim in (("shopee", ate), ("amazon", date(2026, 12, 4))):
        with pytest.raises(ValueError):
            await leituras.abrir_carga(db, plataforma, de, fim, AGORA)


# ───────────────────────────────────────────────────────────── a entrega


async def test_uma_por_vez_e_a_largada_volta(db, contas):
    await leituras.abrir(db, "amazon", AGORA)
    primeira = await leituras.lease(db, "mac", AGORA)
    assert primeira["conta"] == "KFA"
    assert await leituras.lease(db, "mac 2", AGORA + 19 * MIN) is None
    # Largada há 20 min: sai de novo; na 3ª vez que isso acontece, desiste e passa para a outra.
    for i in (1, 2):
        job = await leituras.lease(db, "mac", AGORA + i * 21 * MIN)
        assert job["coleta_id"] == primeira["coleta_id"]
    job = await leituras.lease(db, "mac", AGORA + 63 * MIN)
    assert (job["conta"], job["por_item"]) == ("Kia", True)
    kfa = (await lidas(db, nome="KFA"))[0]
    assert (kfa.status, kfa.erro) == ("erro", fila.ERRO_MUITAS_TENTATIVAS)


async def test_dois_robos_ao_mesmo_tempo_levam_uma(db, contas):
    await leituras.abrir(db, "amazon", AGORA)
    await db.commit()

    async def pedir(agente: str):
        async with _db.SessionLocal() as s:
            job = await leituras.lease(s, agente, AGORA)
            await asyncio.sleep(0.05)
            await s.commit()
            return job

    jobs = await asyncio.gather(*(pedir(f"mac {i}") for i in range(4)))
    assert sum(j is not None for j in jobs) == 1


async def test_nada_nas_pausas_e_a_carga_so_de_noite(db, contas):
    await leituras.abrir_carga(db, "ml", date(2026, 11, 1), date(2026, 11, 30), as_(0))
    await leituras.abrir(db, "amazon", as_(8))
    await db.commit()

    async def sai(quando: datetime) -> str | None:
        job = await leituras.lease(db, "mac", quando)
        await db.rollback()
        return job and job["conta"]

    for hora, minuto in ((13, 15), (13, 34), (17, 30), (18, 29)):
        assert await sai(as_(hora, minuto)) is None
    for hora, minuto in ((13, 14), (13, 35), (18, 30), (20, 0)):
        assert await sai(as_(hora, minuto)) == "KFA"
    for coleta in await lidas(db, leitura="diaria"):
        coleta.status = "ok"
    await db.commit()
    for hora in (5, 12, 18.9):
        assert await sai(as_(0) + timedelta(hours=hora)) is None
    for hora in (19, 23, 28.9):
        assert await sai(as_(0) + timedelta(hours=hora)) == "Poofy"


async def test_nada_com_a_shopee_coletando_e_ela_nunca_recebe_leitura(db, contas):
    await leituras.abrir(db, "amazon", AGORA)
    await db.flush()
    assert await fila.lease(db, "mac", AGORA) == (None, set())  # só há leitura na fila
    await semear_contas(db)
    ex = await fila.criar_execucao(db, "semanal", "agenda", None, AGORA)
    assert await leituras.lease(db, "mac", AGORA) is None
    assert (await fila.lease(db, "mac", AGORA))[0]["conta"] == "Caio"
    assert not await lidas(db, status="coletando")
    await fila.cancelar(db, ex, AGORA)
    assert (await leituras.lease(db, "mac", AGORA))["conta"] == "KFA"


async def test_conta_desmarcada_depois_de_aberta_nao_sai(db, contas):
    await leituras.abrir(db, "amazon", AGORA)
    contas["KFA"].ativo = False
    await db.flush()
    assert (await leituras.lease(db, "mac", AGORA))["conta"] == "Kia"
    kfa = (await lidas(db, nome="KFA"))[0]
    assert (kfa.status, kfa.erro) == ("erro", "conta fora da conferência")


# ───────────────────────────────────────────────────────────── o resultado


async def ler(db, plataforma: str, dias: list[dict], status: str = "ok", erro=None, **campos):
    """Abre, entrega e registra a leitura da 1ª conta da fila da plataforma."""
    await leituras.abrir(db, plataforma, AGORA)
    job = await leituras.lease(db, "mac", AGORA)
    return await leituras.registrar(
        db,
        job["coleta_id"],
        status=status,
        erro=erro,
        sem_ads=campos.get("sem_ads", False),
        avisos=campos.get("avisos", []),
        dias=[{"afiliados": None, "ads": None, **d} for d in dias],
        agora=AGORA,
    )


async def test_releitura_nao_duplica_e_falha_nao_apaga(db, contas, chave):
    kfa = contas["KFA"]
    contas["Kia"].ativo = False
    await db.flush()
    mala = (await centros_por_nome(db))["mala"]
    coleta = await ler(
        db, "amazon", [{"dia": ONTEM, "ads": bloco(vendas=100, investimento=10, cliques=7)}]
    )
    assert (coleta.status, coleta.erro) == ("ok", None)
    assert coleta.dados == {"sem_ads": False, "avisos": []}
    antes = await no_historico(db, kfa)

    # Falhou sem ler dia nenhum, e falhou depois de ler só o gasto.
    coleta = await ler(db, "amazon", [], "deslogada", "conta deslogada no perfil")
    assert (coleta.status, coleta.erro) == ("deslogada", "conta deslogada no perfil")
    assert await no_historico(db, kfa) == antes
    await ler(db, "amazon", [{"dia": ONTEM, "ads": bloco(investimento=12)}], "deslogada")
    depois = await no_historico(db, kfa)
    assert set(depois) == set(antes) == {(ONTEM, mala), (ONTEM, "0")}
    linha = depois[ONTEM, mala]
    assert (linha.vendas, linha.investimento, linha.cliques) == (100, 12, 7)

    # Sem Ads na plataforma não é erro.
    coleta = await ler(db, "amazon", [], sem_ads=True, avisos=["sem conta de Ads"])
    assert coleta.dados == {"sem_ads": True, "avisos": ["sem conta de Ads"]}


async def test_amazon_kia_pelo_sku_com_os_numeros_do_exemplo(db, contas):
    """M-436: dg = Celular; uaf e usl = Eletro, mesmo sem o produto cadastrado."""
    contas["KFA"].ativo = False
    await db.flush()
    itens = [
        item("dg017.pi", investimento=421.22, vendas=2995),
        item("dg093.ra", investimento=124.09, vendas=0),
        item("uaf002m1.110", investimento=53.6, vendas=855),
        item("usl001m1.110", investimento=27.3, vendas=2930),
    ]
    coleta = await ler(
        db, "amazon", [{"dia": ONTEM, "ads": bloco(itens, investimento=626.21, vendas=6780)}]
    )
    assert (coleta.nome, coleta.status, coleta.erro) == ("Kia", "ok", None)
    ids = await centros_por_nome(db)
    lido = {
        centro: (x.investimento, x.vendas)
        for (_, centro), x in (await no_historico(db, contas["Kia"])).items()
    }
    assert lido == {
        ids["celular"]: (Decimal("545.31"), 2995),
        ids["eletro"]: (Decimal("80.90"), 3785),
        "0": (0, 0),
    }


async def test_ml_passa_do_total_para_os_centros_e_volta_sem_somar_em_dobro(db, contas):
    poofy = contas["Poofy"]
    ids = await centros_por_nome(db)
    itens = [
        item("MLB1", "Celular", vendas=200, investimento=0),
        item("MLB2", "Air fryer", vendas=100, investimento=0),
    ]
    for lista, esperado, erro in (
        ([], {"celular": None, "eletro": None, "0": 300}, True),
        (itens, {"celular": 200, "eletro": 100, "0": 0}, False),
        ([], {"celular": None, "eletro": None, "0": 300}, True),
    ):
        coleta = await ler(
            db, "ml", [{"dia": ONTEM, "afiliados": bloco(lista, vendas=300, investimento=0)}]
        )
        assert (coleta.erro or "").endswith(": 03/12") is erro
        gravado = await no_historico(db, poofy, historico.AFILIADOS)
        assert {c: gravado[ONTEM, ids.get(c, c)].vendas for c in esperado} == esperado
        assert len(gravado) == 3

    # Nada lido não grava nada.
    antes = await no_historico(db, poofy, historico.AFILIADOS)
    await ler(db, "ml", [{"dia": ONTEM, "afiliados": bloco(itens)}])
    assert await no_historico(db, poofy, historico.AFILIADOS) == antes

    # Um número que faltou na releitura não apaga o que está gravado, mesmo mudando a divisão.
    itens = [{**i, "investimento": i["vendas"]} for i in itens]
    await ler(db, "ml", [{"dia": ONTEM, "afiliados": bloco(itens, vendas=300, investimento=10)}])
    await ler(db, "ml", [{"dia": ONTEM, "afiliados": bloco([], vendas=90)}])
    gravado = await no_historico(db, poofy, historico.AFILIADOS)
    assert {c: (x.vendas, x.investimento) for (_, c), x in gravado.items()} == {
        ids["celular"]: (None, Decimal("6.67")), ids["eletro"]: (None, Decimal("3.33")),
        "0": (90, 0),
    }


async def tabela_de(db, conta, centro: str) -> PricingAccount:
    """A tabela da conta num centro de custo, na aba Contas."""
    return (
        await db.execute(
            select(PricingAccount)
            .join(Segment, Segment.id == PricingAccount.segment_id)
            .where(PricingAccount.name == conta.nome, Segment.slug == centro)
            .where(PricingAccount.platform == PricingPlatform[conta.plataforma.upper()])
        )
    ).scalar_one()


async def somas(db, conta, canal: str = historico.ADS) -> tuple:
    """(investimento, vendas, impressões) do dia, somando os centros."""
    linhas = (await no_historico(db, conta, canal)).values()
    return tuple(
        sum(getattr(x, m) or 0 for x in linhas) for m in ("investimento", "vendas", "impressoes")
    )


async def test_conta_que_muda_de_centro_nao_soma_em_dobro(db, make_user, contas):
    kia, kfa = contas["Kia"], contas["KFA"]
    ids = await centros_por_nome(db)
    itens = [
        item("dg053", investimento=60, vendas=600, impressoes=6),
        item("uaf001", investimento=40, vendas=400, impressoes=4),
    ]
    dia = {"dia": ONTEM, "ads": bloco(itens, investimento=100, vendas=1000, impressoes=10)}

    # KFA: de Mala para Celular.
    contas["Kia"].ativo = False
    await ler(db, "amazon", [dia])
    (await tabela_de(db, kfa, "mala")).segment_id = UUID(ids["celular"])
    await ler(db, "amazon", [dia])
    assert await somas(db, kfa) == (100, 1000, 10)
    assert (await no_historico(db, kfa))[ONTEM, ids["celular"]].investimento == 100

    # Kia: perde o Eletro, que sai também da Tabela de Preços.
    kia.ativo, kfa.ativo = True, False
    await ler(db, "amazon", [dia])
    await db.delete(await tabela_de(db, kia, "eletro"))
    (await db.get_one(Segment, UUID(ids["eletro"]))).active = False
    # Só o gasto lido: o resto fica onde estava.
    await ler(db, "amazon", [{"dia": ONTEM, "ads": bloco(investimento=120)}])
    assert await somas(db, kia) == (120, 1000, 10)
    await ler(db, "amazon", [dia])
    assert await somas(db, kia) == (100, 1000, 10)
    assert (await no_historico(db, kia))[ONTEM, ids["celular"]].vendas == 1000
    semana = Semana(ONTEM, ONTEM)
    secoes = (await leituras.semanas_do_historico(db, "amazon", kia.id, [semana]))[semana]
    assert (secoes["ads"]["gasto"], secoes["ads"]["vendas"]) == (100, 1000)


async def test_tiktok_que_ganha_um_centro_nao_soma_em_dobro(db, make_user):
    dono = await make_user()
    mini = ConferenciaShopeeConta(
        plataforma="tiktok", nome="Mini", conta_key="mini", grupo="celular", ativo=True,
        adspower_user_id="k1",
    )
    db.add(mini)
    await em_contas(db, dono, "tiktok", "Mini", "Celular")
    dia = {
        "dia": ONTEM,
        "ads": bloco(investimento=100, vendas=1000, impressoes=10),
        "afiliados": bloco([item("601739", vendas=500)], investimento=50, vendas=500, impressoes=5),
    }
    await ler(db, "tiktok", [dia])
    await em_contas(db, dono, "tiktok", "Mini", "Eletro")
    await ler(db, "tiktok", [dia])
    assert await somas(db, mini) == (100, 1000, 10)
    assert await somas(db, mini, historico.AFILIADOS) == (50, 500, 5)
    # O Ads agora só existe para a conta inteira.
    ids = await centros_por_nome(db)
    assert (await no_historico(db, mini))[ONTEM, ids["celular"]].investimento is None


async def test_ml_eletro_pelo_produto_vinculado_ao_anuncio(db, make_user, contas):
    """M-437: a Central de afiliados não diz o domínio; o título do eletro não ajuda."""
    dono = await make_user()
    produto = Product(user_id=dono.id, sku="uaf001m1.110", name="Air fryer")
    integracao = Integration(
        user_id=dono.id, platform=IntegrationPlatform.ML, name="atlas", credentials=b"x"
    )
    db.add_all([produto, integracao])
    await db.flush()
    db.add(
        ProductLink(
            user_id=dono.id, product_id=produto.id, integration_id=integracao.id,
            platform=IntegrationPlatform.ML, external_id="MLB8014766578",
        )
    )
    itens = [
        item("MLB5550296301", "Oukitel Wp60 Celular Robusto", vendas=2660, pedidos=1),
        item("MLB8014766578", "Uranyx 6 Litros Vidro", vendas=500, pedidos=2),
    ]
    coleta = await ler(
        db, "ml", [{"dia": ONTEM, "afiliados": bloco(itens, vendas=3160, pedidos=3)}]
    )
    assert (coleta.ate - coleta.de).days == 29
    gravado = await no_historico(db, contas["Poofy"], historico.AFILIADOS)
    ids = await centros_por_nome(db)
    assert {c: (x.vendas, x.pedidos) for (_, c), x in gravado.items()} == {
        ids["celular"]: (2660, 1), ids["eletro"]: (500, 2), "0": (0, 0),
    }


async def test_dia_sem_os_itens_nao_grava_e_diz_o_motivo(db, contas):
    coleta = await ler(
        db,
        "ml",
        [
            {"dia": ONTEM, "afiliados": bloco(vendas=1)},
            {"dia": ONTEM - timedelta(days=1), "afiliados": bloco(vendas=1)},
        ],
        erro="página mudou",
    )
    assert coleta.erro.startswith("página mudou; a leitura veio sem os itens")
    assert coleta.erro.endswith("03/12, 02/12")
    assert not await no_historico(db, contas["Poofy"], historico.AFILIADOS)

    # Não está pronta: `erro` sem dia nenhum gravado, `parcial` com algum.
    coleta = await ler(db, "ml", [{"dia": ONTEM, "afiliados": bloco(vendas=1)}])
    assert coleta.status == "erro"
    com_itens = {"dia": ONTEM - timedelta(days=1), "afiliados": bloco([], vendas=0)}
    coleta = await ler(db, "ml", [{"dia": ONTEM, "afiliados": bloco(vendas=1)}, com_itens])
    assert coleta.status == "parcial"


async def test_situacao_da_conta_olha_a_rodada_e_a_leitura_diaria(db, contas):
    """O item 2 do desenho: o Ads deslogado não deixa a conta "em dia", e não a tira do Resumo."""
    kia, kfa = contas["Kia"], contas["KFA"]
    ex = await fila.criar_execucao(db, "semanal", "agenda", None, AGORA, plataforma="amazon")
    for coleta in (
        await db.execute(select(ConferenciaShopeeColeta).filter_by(execucao_id=ex.id))
    ).scalars():
        coleta.status, coleta.concluido_em, coleta.dados = "parcial", AGORA, {}
    ex.status = "pronto"

    def diaria(conta, dias: int, status: str, erro=None, leitura="diaria", **dados_) -> datetime:
        quando = AGORA - timedelta(days=dias)
        db.add(
            ConferenciaShopeeColeta(
                leitura=leitura, conta_id=conta.id, nome=conta.nome, grupo="celular", de=ONTEM,
                ate=ONTEM, status=status, erro=erro, concluido_em=quando, dados=dados_,
            )
        )
        return quando

    async def ver(conta):
        return (await situacao_das_contas(db, "amazon", [kia.id, kfa.id], AGORA.date()))[conta.id]

    completa = diaria(kia, 5, "ok")
    diaria(kia, 2, "parcial", "28/11: o console não trouxe vendas")
    diaria(kia, 1, "deslogada", "conta deslogada no perfil")
    diaria(kfa, 9, "deslogada", "conta deslogada no perfil", leitura="carga")
    s = await ver(kia)
    assert (s.em_dia, s.lida_em, s.motivo) == (False, completa, "conta deslogada no perfil")
    assert (s.na_rodada, s.rodada_em) == (True, AGORA)
    s = await ver(kfa)
    assert (s.em_dia, s.lida_em, s.motivo, s.sem_ads) == (True, AGORA, None, False)

    # A leitura de hoje fecha a falha; a de uma conta sem Ads não é falha.
    diaria(kia, 0, "ok")
    diaria(kfa, 1, "ok", sem_ads=True)
    diaria(kfa, 0, "erro", "conta sem perfil do AdsPower", sem_ads=False)
    assert (await ver(kia)).em_dia
    s = await ver(kfa)
    assert (s.em_dia, s.sem_ads, s.motivo) == (False, True, "conta sem perfil do AdsPower")


async def test_ads_do_ml_e_recusado(db, contas):
    with pytest.raises(ValueError, match="Ads do Mercado Livre"):
        await ler(db, "ml", [{"dia": ONTEM, "ads": bloco([], vendas=0)}])


async def test_perfil_em_uso_volta_tres_vezes(db, contas):
    await leituras.abrir(db, "ml", AGORA)
    agora = AGORA
    for volta in range(4):
        job = await leituras.lease(db, "mac", agora)
        coleta = await leituras.registrar(
            db, job["coleta_id"], "perfil_em_uso", None, False, [], [], agora
        )
        if volta < 3:
            assert (coleta.status, coleta.tentativas) == ("pendente", 0)
            assert await leituras.lease(db, "mac", agora + 9 * MIN) is None
            agora += 10 * MIN
    assert coleta.status == "perfil_em_uso"


async def test_leitura_nao_aparece_na_rodada_nem_a_prende(db, client, make_user, auth_as, contas):
    """O Atualizar do ML: a rodada fecha sozinha e a leitura continua na fila."""
    ex = await fila.criar_execucao(db, "semanal", "manual", None, AGORA, plataforma="ml")
    assert len(await lidas(db, status="pendente")) == 1
    coleta, _ = await fila.lease_servidor(db, ex.id, AGORA)
    assert coleta.leitura is None
    assert (await fila.lease_servidor(db, ex.id, AGORA))[0] is None
    await fila.registrar_resultado(db, coleta.id, "erro", "x", None, AGORA)
    assert [e.id for e in await fila.varrer(db, AGORA)] == [ex.id]
    assert await fila.execucoes_servidor_paradas(db, AGORA + timedelta(hours=1)) == []
    await db.commit()
    assert len(await lidas(db, status="pendente")) == 1

    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.get(f"{API}/execucoes", params={"plataforma": "ml"})
    assert r.status_code == 200 and [e["id"] for e in r.json()] == [str(ex.id)]
    r = await client.get(f"{API}/execucoes/{ex.id}")
    assert len(r.json()["coletas"]) == 1

    # Nem lida ela entra no Faturamento, que soma as rodadas.
    poofy = contas["Poofy"]
    job = await leituras.lease(db, "mac", AGORA)
    await leituras.registrar(db, job["coleta_id"], "ok", None, False, [], [], AGORA)
    loja = uuid4()
    gasto = await faturamento_conferencia.gasto_da_conferencia(
        db,
        {loja: [faturamento_conferencia.ContaConferencia(id=poofy.id, plataforma="ml")]},
        date(2026, 11, 1),
        ONTEM,
    )
    assert (gasto[loja].afiliados, gasto[loja].ads, gasto[loja].desde) == (None, None, None)


# ───────────────────────────────────────────────────────────── as rodadas


async def test_semanas_do_historico_no_formato_dos_coletores(db, contas):
    kia = contas["Kia"]
    ids = await centros_por_nome(db)
    s1, s2, s3 = (
        Semana(date(2026, 11, 22) - timedelta(weeks=i), date(2026, 11, 28) - timedelta(weeks=i))
        for i in range(3)
    )

    def linha(dia: date, centro: str, **numeros) -> historico.Linha:
        return historico.Linha(
            plataforma="amazon", conta_id=kia.id, dia=dia, centro=centro, canal=historico.ADS,
            lido_em=AGORA, fonte="teste", **numeros,
        )

    linhas = []
    for i in range(7):
        dia = s1.inicio + timedelta(days=i)
        linhas += [
            linha(dia, ids["celular"], vendas=10, investimento=1, impressoes=5 if i else None),
            linha(dia, ids["eletro"], vendas=2, investimento=0),
            linha(dia, "0", vendas=0, investimento=Decimal("0.5")),
            linha(dia, "-1", vendas=1000),
        ]
    linhas.append(linha(s2.fim, ids["celular"], vendas=10))  # um dia só
    await historico.gravar(db, linhas)

    saida = await leituras.semanas_do_historico(db, "amazon", kia.id, [s1, s2, s3])
    assert saida[s2] == saida[s3] == {}
    vazio = dict.fromkeys(("impressoes", "cliques", "pedidos", "unidades"))
    assert saida[s1]["ads"] == {**vazio, "vendas": 84, "gasto": 10.5}
    assert sorted(saida[s1]["ads_itens"], key=lambda i: i["nome"]) == [
        {**vazio, "item_id": ids["celular"], "nome": "celular", "eletro": False, "vendas": 70,
         "gasto": 7},
        {**vazio, "item_id": ids["eletro"], "nome": "eletro", "eletro": True, "vendas": 14,
         "gasto": 0},
    ]
    dados.confere_coleta_dados(
        {"versao": 1, "semanas": [{**s.chave(), **secoes} for s, secoes in saida.items()]}
    )


# ───────────────────────────────────────────────────────────── script e worker


async def test_script_perfis_e_contas_do_tiktok(db, make_user, contas, capsys):
    dono = await make_user()
    await em_contas(db, dono, "tiktok", "Mini", "Celular", "Eletro")
    await script.rodar(["contas"])
    assert "Nada foi gravado" in capsys.readouterr().out
    await db.refresh(contas["Kia"])
    assert contas["Kia"].adspower_user_id == "k-amazon-Kia"

    await script.rodar(["contas", "--gravar"])
    saida = capsys.readouterr().out
    assert "amazon · Kia: perfil k-amazon-Kia → k1dkfmrf" in saida
    assert "tiktok · Mini: cadastrada, perfil k1do62dn" in saida
    assert "tiktok · Atv: FORA da aba Contas" in saida
    mini = (await db.execute(select(ConferenciaShopeeConta).filter_by(nome="Mini"))).scalar_one()
    assert (mini.plataforma, mini.ativo, mini.grupo) == ("tiktok", True, "celular")
    assert (mini.integration_id, mini.bling_loja_id) == (None, None)

    await script.rodar(["contas", "--gravar"])
    assert "tiktok · Mini: já estava certa" in capsys.readouterr().out
    await script.rodar(["carga", "tiktok", "2026-08-01", "2026-09-30"])
    assert "2 leitura(s)" in capsys.readouterr().out
    assert len(await lidas(db, leitura="carga", nome="Mini")) == 2


async def test_worker_so_abre_com_a_chave(db, contas, chave, monkeypatch):
    chamadas = []

    async def abrir(session, agora):
        chamadas.append(agora)

    monkeypatch.setattr(leituras, "abrir_do_dia", abrir)
    monkeypatch.setattr(worker._settings, "enable_marketing", True)
    chave("")
    await worker.conferencia_leituras_agenda({})
    assert not chamadas
    chave("amazon=08:00")
    await worker.conferencia_leituras_agenda({})
    assert len(chamadas) == 1
    cron = next(
        c for c in worker.WorkerSettings.cron_jobs
        if c.name == "cron:conferencia_leituras_agenda"
    )
    assert cron.minute == {0, 10, 20, 30, 40, 50} and cron.hour is None
