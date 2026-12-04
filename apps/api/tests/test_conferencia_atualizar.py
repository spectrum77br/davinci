"""Conferência — o botão Atualizar (M-424): POST e GET /atualizar.

O que fica travado: cada plataforma põe só a SUA rodada, com o Tipo decidido
sozinho (semanal sem a semana fechada pronta ou num domingo; parcial depois);
já coletando, sem leitura e erro respondem 200 com a mensagem pronta; no Geral
uma não segura a outra; o TikTok não grava nada com a leitura desligada e, com
ela ligada, põe também a leitura do robô do Mac; a Amazon só põe a rodada (sem
mexer no Ads); as permissões; a agenda e o "Gerar agora" como antes.

O aviso no Threema uma vez por rodada está em test_conferencia_shopee_threema.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app import worker, worker_pool
from app.config import get_settings
from app.models import (
    ConferenciaShopeeColeta,
    ConferenciaShopeeExecucao,
    MarketingMetric,
    User,
    UserRole,
    UserStatus,
)
from app.routers import marketing_conferencia as mc
from app.services.conferencia_shopee import atualizar, fila, periodos, servidor
from tests.test_conferencia_plataformas import contas_servidor
from tests.test_conferencia_shopee_fila import coletas_de, semear_contas

pytestmark = pytest.mark.asyncio

API = "/api/marketing/conferencia-shopee"
SP = ZoneInfo("America/Sao_Paulo")
# Sexta 04/12/2026, 10:00 em São Paulo (o exemplo do pedido).
SEXTA = datetime(2026, 12, 4, 10, 0, tzinfo=SP)


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    from app.main import app

    if not any(getattr(r, "path", "").startswith(API) for r in app.routes):
        app.include_router(mc.router)


@pytest.fixture(autouse=True)
def relogio(monkeypatch):
    """`relogio(quando)` muda a hora das rotas; começa na sexta do exemplo."""

    def _em(quando: datetime) -> None:
        monkeypatch.setattr(mc, "_agora", lambda: quando.astimezone(UTC))

    _em(SEXTA)
    return _em


@pytest.fixture(autouse=True)
def jobs(monkeypatch) -> list[tuple]:
    """O pool do arq de mentira: guarda (job, rodada) do que foi enfileirado."""
    postos: list[tuple] = []

    class _Pool:
        async def enqueue_job(self, nome, *args, **kw):
            postos.append((nome, *args))

    async def _pool():
        return _Pool()

    monkeypatch.setattr(worker_pool, "get_arq_pool", _pool)
    return postos


@pytest.fixture
async def editor(make_user, auth_as) -> User:
    u = await make_user(permissions={"marketing": {"view": True, "edit": True}})
    auth_as(u)
    return u


@pytest.fixture
async def contas(db) -> None:
    """Conta ativa em três plataformas; o TikTok fica sem nenhuma."""
    dono = User(
        open_id="email:conf-atualizar@davinci-test.com",
        email="conf-atualizar@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    db.add(dono)
    await db.commit()
    await semear_contas(db, (("k-ana", "Ana", "mala", True, 0),))
    await contas_servidor(db, dono, "ml")
    await contas_servidor(db, dono, "amazon")


async def _pronta(
    db, plataforma: str, criada: datetime, tipo: str = "semanal"
) -> ConferenciaShopeeExecucao:
    """Uma rodada pronta da plataforma, fechada meia hora depois de criada."""
    plano = periodos.planejar(tipo, criada)
    ex = ConferenciaShopeeExecucao(
        plataforma=plataforma,
        origem="agenda",
        status="pronto",
        criado_em=criada,
        finalizado_em=criada + timedelta(minutes=30),
        **plano,
    )
    db.add(ex)
    await db.commit()
    return ex


async def _rodadas(db) -> list[ConferenciaShopeeExecucao]:
    return list(
        (
            await db.execute(
                select(ConferenciaShopeeExecucao)
                .where(ConferenciaShopeeExecucao.origem == "manual")
                .order_by(ConferenciaShopeeExecucao.plataforma)
            )
        ).scalars()
    )


async def _clicar(client, plataforma: str) -> list[dict]:
    r = await client.post(f"{API}/atualizar", json={"plataforma": plataforma})
    assert r.status_code == 200, r.text
    return r.json()


# ───────────────────────────────────────────────────────────── uma plataforma


@pytest.mark.parametrize(
    ("plataforma", "mensagem", "nomes"),
    [
        ("amazon", "Atualização da Amazon iniciada.", ["Kia", "KFA"]),
        ("ml", "Atualização do Mercado Livre iniciada.", ["Kia", "KFA"]),
        ("shopee", "Atualização da Shopee iniciada.", ["Ana"]),
    ],
)
async def test_cada_plataforma_poe_so_a_sua_rodada(
    client, db, contas, editor, jobs, plataforma, mensagem, nomes
):
    (linha,) = await _clicar(client, plataforma)
    (ex,) = await _rodadas(db)
    assert linha == {
        "plataforma": plataforma,
        "situacao": "iniciada",
        "execucao_id": str(ex.id),
        "mensagem": mensagem,
    }
    assert (ex.plataforma, ex.status, ex.criado_por) == (plataforma, "coletando", editor.email)
    assert [c.nome for c in await coletas_de(db, ex.id)] == nomes
    # Os prazos do "Gerar agora": 17:30 não começa loja, 18:00 expira.
    assert ex.corte == datetime(2026, 12, 4, 17, 30, tzinfo=SP)
    assert ex.prazo == datetime(2026, 12, 4, 18, 0, tzinfo=SP)
    # ML e Amazon: só o job da rodada no worker; a Shopee é do robô do Mac.
    no_worker = [] if plataforma == "shopee" else [(servidor.JOB, str(ex.id))]
    assert jobs == no_worker


async def test_amazon_nao_grava_ads(client, db, contas, editor):
    (linha,) = await _clicar(client, "amazon")
    resumo = await servidor.coletar_execucao(linha["execucao_id"], relogio=lambda: SEXTA)
    assert (resumo["contas"], resumo["fechou"]) == (2, True)
    assert (await db.execute(select(func.count()).select_from(MarketingMetric))).scalar() == 0


async def test_tiktok_sem_leitura_nao_grava_nada(client, db, contas, editor, jobs):
    """Com as contas cadastradas ou não: sem a hora da leitura no .env, a rodada nasceria vazia."""
    for com_contas in (False, True):
        if com_contas:
            await contas_servidor(db, editor, "tiktok")
        assert await _clicar(client, "tiktok") == [
            {
                "plataforma": "tiktok",
                "situacao": "sem_leitura",
                "execucao_id": None,
                "mensagem": "O TikTok ainda não tem leitura.",
            }
        ]
        r = await client.post(f"{API}/execucoes", json={"tipo": "semanal", "plataforma": "tiktok"})
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "conferencia_sem_leitura")
        assert await _rodadas(db) == [] and jobs == []


async def test_tiktok_poe_a_rodada_e_a_leitura_do_robo(
    client, db, contas, editor, jobs, monkeypatch
):
    """M-435: a rodada espera a leitura que nasceu com ela, dos 31 dias até ontem."""
    monkeypatch.setattr(get_settings(), "conferencia_leituras", "tiktok=15:15")
    (linha,) = await _clicar(client, "tiktok")
    assert (linha["situacao"], linha["mensagem"]) == (
        "erro",
        "O TikTok não tem conta ativa na Conferência.",
    )
    await contas_servidor(db, editor, "tiktok")
    (linha,) = await _clicar(client, "tiktok")
    (ex,) = await _rodadas(db)
    assert (linha["situacao"], linha["mensagem"], linha["execucao_id"]) == (
        "iniciada",
        "Atualização do TikTok iniciada.",
        str(ex.id),
    )
    assert jobs == [(servidor.JOB, str(ex.id))]
    c = ConferenciaShopeeColeta
    lidas = (await db.execute(select(c).where(c.leitura == "diaria").order_by(c.nome))).scalars()
    assert [(x.nome, x.de, x.ate) for x in lidas] == [
        ("KFA", date(2026, 11, 3), date(2026, 12, 3)),
        ("Kia", date(2026, 11, 3), date(2026, 12, 3)),
    ]
    # Uma rodada do TikTok por vez.
    assert (await _clicar(client, "tiktok"))[0]["situacao"] == "ja_atualizando"


async def test_plataforma_desconhecida_422(client, db, editor):
    r = await client.post(f"{API}/atualizar", json={"plataforma": "magalu"})
    assert r.status_code == 422


# ───────────────────────────────────────────────────────────── o Tipo


@pytest.mark.parametrize(
    ("agora", "pronta_em", "tipo", "inicio", "fim"),
    [
        # Sexta com a semana 22–28/11 pronta: domingo até ontem.
        (SEXTA, datetime(2026, 12, 2, 13, 30, tzinfo=SP), "parcial", "2026-11-29", "2026-12-03"),
        # A mesma sexta só com a semana anterior (15–21/11) pronta.
        (SEXTA, datetime(2026, 11, 25, 13, 30, tzinfo=SP), "semanal", "2026-11-22", "2026-11-28"),
        (SEXTA, None, "semanal", "2026-11-22", "2026-11-28"),
        # Sábado 22:00 (já é domingo em UTC): ainda é a semana corrente.
        (
            datetime(2026, 12, 5, 22, 0, tzinfo=SP),
            datetime(2026, 12, 2, 13, 30, tzinfo=SP),
            "parcial",
            "2026-11-29",
            "2026-12-04",
        ),
        # Domingo: semanal, mesmo com a semana que acabou ontem já pronta.
        (
            datetime(2026, 12, 6, 10, 0, tzinfo=SP),
            datetime(2026, 12, 6, 8, 0, tzinfo=SP),
            "semanal",
            "2026-11-29",
            "2026-12-05",
        ),
        # Segunda 07/12 sem a semana 29/11–05/12 pronta (só a de antes).
        (
            datetime(2026, 12, 7, 10, 0, tzinfo=SP),
            datetime(2026, 12, 2, 13, 30, tzinfo=SP),
            "semanal",
            "2026-11-29",
            "2026-12-05",
        ),
    ],
    ids=["sexta_pronta", "sexta_so_a_anterior", "sexta_nada", "sabado_noite", "domingo", "segunda"],
)
async def test_tipo_sai_sozinho(
    client, db, contas, editor, relogio, agora, pronta_em, tipo, inicio, fim
):
    if pronta_em is not None:
        await _pronta(db, "shopee", pronta_em)
    relogio(agora)
    await _clicar(client, "shopee")
    (ex,) = await _rodadas(db)
    assert (ex.tipo, ex.semanas[0]) == (tipo, {"inicio": inicio, "fim": fim})


async def test_so_conta_a_semanal_pronta_da_propria_plataforma(client, db, contas, editor):
    """Semana pronta no ML, parcial pronta e semanal cancelada na Shopee: a
    semana fechada da Shopee continua sem rodada pronta."""
    quarta = datetime(2026, 12, 2, 13, 30, tzinfo=SP)
    await _pronta(db, "ml", quarta)
    await _pronta(db, "shopee", quarta, "parcial")
    cancelada = await _pronta(db, "shopee", quarta)
    cancelada.status = "cancelado"
    await db.commit()
    await _clicar(client, "shopee")
    (ex,) = await _rodadas(db)
    assert ex.tipo == "semanal"


# ───────────────────────────────────────────────────────────── já atualizando e Geral


async def test_exemplo_do_pedido(client, db, contas, editor, jobs):
    await _pronta(db, "shopee", datetime(2026, 12, 2, 13, 30, tzinfo=SP))
    (shopee,) = await _clicar(client, "shopee")
    assert shopee["situacao"] == "iniciada"
    de_novo = {
        "plataforma": "shopee",
        "situacao": "ja_atualizando",
        "execucao_id": shopee["execucao_id"],
        "mensagem": "A Shopee já está atualizando.",
    }
    assert await _clicar(client, "shopee") == [de_novo]

    geral = await _clicar(client, "geral")
    assert [(x["plataforma"], x["situacao"], x["mensagem"]) for x in geral] == [
        ("amazon", "iniciada", "Atualização da Amazon iniciada."),
        ("ml", "iniciada", "Atualização do Mercado Livre iniciada."),
        ("shopee", "ja_atualizando", "A Shopee já está atualizando."),
        ("tiktok", "sem_leitura", "O TikTok ainda não tem leitura."),
    ]
    assert geral[2] == de_novo
    rodadas = await _rodadas(db)
    assert [(e.plataforma, e.tipo) for e in rodadas] == [
        ("amazon", "semanal"),
        ("ml", "semanal"),
        ("shopee", "parcial"),
    ]
    assert jobs == [(servidor.JOB, str(e.id)) for e in rodadas[:2]]
    # Tudo coletando: o Geral de novo não cria nada.
    assert [x["situacao"] for x in await _clicar(client, "geral")] == [
        "ja_atualizando",
        "ja_atualizando",
        "ja_atualizando",
        "sem_leitura",
    ]
    assert len(await _rodadas(db)) == 3


async def test_dois_cliques_ao_mesmo_tempo(client, db, contas, editor):
    um, outro = await asyncio.gather(_clicar(client, "geral"), _clicar(client, "geral"))
    assert len(await _rodadas(db)) == 3
    for a, b in zip(um[:3], outro[:3], strict=True):
        assert {a["situacao"], b["situacao"]} == {"iniciada", "ja_atualizando"}
        assert a["execucao_id"] == b["execucao_id"]


async def test_geral_com_uma_falhando_as_outras_seguem(client, db, contas, editor, monkeypatch):
    criar = fila.criar_execucao

    async def _cai_no_ml(session, *args, plataforma, **kw):
        ex = await criar(session, *args, plataforma=plataforma, **kw)
        if plataforma == "ml":
            raise RuntimeError("banco piscou")
        return ex

    monkeypatch.setattr(fila, "criar_execucao", _cai_no_ml)
    geral = await _clicar(client, "geral")
    assert [x["situacao"] for x in geral] == ["iniciada", "erro", "iniciada", "sem_leitura"]
    assert (geral[1]["execucao_id"], geral[1]["mensagem"]) == (
        None,
        "Não deu para atualizar o Mercado Livre. Tente de novo.",
    )
    assert [e.plataforma for e in await _rodadas(db)] == ["amazon", "shopee"]


async def test_gerar_agora_e_a_mesma_fila(client, db, contas, editor):
    """O "Gerar agora" da tela de hoje segue igual: 409 com a rodada do
    Atualizar coletando, e a dele também segura o Atualizar."""
    await _clicar(client, "shopee")
    r = await client.post(f"{API}/execucoes", json={"tipo": "semanal"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "conferencia_em_andamento")
    r = await client.post(f"{API}/execucoes?plataforma=ml", json={"tipo": "parcial"})
    assert r.status_code == 200 and r.json()["execucao"]["tipo"] == "parcial"
    (ml,) = await _clicar(client, "ml")
    assert (ml["situacao"], ml["execucao_id"]) == ("ja_atualizando", r.json()["execucao"]["id"])


# ───────────────────────────────────────────────────────────── GET, permissões, agenda


async def test_situacao_das_quatro_plataformas(client, db, contas, editor):
    nunca = [
        {"plataforma": p, "em_andamento": False, "atualizado_em": None}
        for p in ("amazon", "ml", "shopee", "tiktok")
    ]
    assert (await client.get(f"{API}/atualizar")).json() == nunca

    await _pronta(db, "ml", datetime(2026, 11, 30, 13, 30, tzinfo=SP))
    # A parcial, mais nova, também conta.
    await _pronta(db, "ml", datetime(2026, 12, 3, 9, 0, tzinfo=SP), "parcial")
    await _pronta(db, "shopee", datetime(2026, 12, 2, 13, 30, tzinfo=SP))
    await _clicar(client, "shopee")
    r = (await client.get(f"{API}/atualizar")).json()
    assert [(x["plataforma"], x["em_andamento"]) for x in r] == [
        ("amazon", False),
        ("ml", False),
        ("shopee", True),
        ("tiktok", False),
    ]
    fim = [x["atualizado_em"] and datetime.fromisoformat(x["atualizado_em"]) for x in r]
    assert fim == [
        None,
        datetime(2026, 12, 3, 9, 30, tzinfo=SP),
        datetime(2026, 12, 2, 14, 0, tzinfo=SP),
        None,
    ]


async def test_permissoes(client, db, contas, make_user, auth_as):
    auth_as(await make_user(permissions={"marketing": {"view": True}}))
    assert (await client.get(f"{API}/atualizar")).status_code == 200
    for plataforma in (*atualizar.NOMES, atualizar.GERAL):
        r = await client.post(f"{API}/atualizar", json={"plataforma": plataforma})
        assert r.status_code == 403
        assert r.json()["detail"] == {
            "code": "forbidden",
            "resource": "marketing",
            "action": "edit",
        }
    assert await _rodadas(db) == []
    auth_as(await make_user(permissions={}))
    assert (await client.get(f"{API}/atualizar")).status_code == 403
    auth_as(None)
    assert (await client.get(f"{API}/atualizar")).status_code == 401
    r = await client.post(f"{API}/atualizar", json={"plataforma": "geral"})
    assert r.status_code == 401


async def test_agenda_continua_shopee_ml_e_amazon():
    """Segunda e quarta, 13:30 em São Paulo (16:30 UTC), as três semanais."""
    agenda = {
        c.name: (c.weekday, c.hour, c.minute)
        for c in worker.WorkerSettings.cron_jobs
        if c.name.startswith("cron:conferencia_") and c.name.endswith("_agenda")
    }
    agenda.pop("cron:conferencia_leituras_agenda")  # não é rodada: leituras do robô do Mac
    assert agenda == {
        f"cron:conferencia_{p}_agenda": ({0, 2}, 16, 30) for p in ("shopee", "ml", "amazon")
    }
    assert [periodos.tipo_da_agenda(date(2026, 12, 7 + d)) for d in range(7)] == [
        "semanal", None, "semanal", None, None, None, None,
    ]  # fmt: skip
