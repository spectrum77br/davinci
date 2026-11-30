"""Agenda de envio do ML e o prazo real do pedido de agência (dono, 30/11/2026).

No Controle de estoque › Pedidos o "envio dd/mm hh:mm" dos pedidos ML de agência mostrava 23:59
(o `/sla` lido uma vez só, +1 dia). O horário certo é a agenda da conta no ML
(`/users/{id}/shipping/schedule/xd_drop_off`: `cutoff` = vendido até, `from` = envie até).

Tudo com dublês do ML (nada fala com o Mercado Livre). As respostas e os pedidos abaixo são os
de produção lidos em 30/11 (só GET), com os dados pessoais de fora.
"""

from __future__ import annotations

import copy
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Alert,
    BlingOrder,
    Company,
    Integration,
    IntegrationPlatform,
    Marketplace,
    MlAgendaEnvio,
    MlPrazoAgenda,
    Store,
    StoreStatus,
    User,
    UserRole,
    UserStatus,
)
from app.security.cipher import encrypt_json
from app.services import chamados_atraso
from app.services import marketplace_shipment_check as check
from app.services import ml_agenda_envio as ag

BRT = ZoneInfo("America/Sao_Paulo")


def _brt(*args: int) -> datetime:
    return datetime(*args, tzinfo=BRT)


# ─── a resposta do ML (estrutura real, marquezini, 30/11/2026) ───────────────


def _detalhe(cutoff: str, envie: str, tipo: str = "xd_drop_off") -> dict:
    return {
        "milkrun_same_day": False,
        "from": envie,
        "to": "",
        "cutoff": cutoff,
        "carrier": {"id": "", "name": ""},
        "vehicle": {
            "id": "", "license_plate": "", "vehicle_type": "",
            "only_for_today": False, "new_driver": False,
        },
        "driver": {"id": "", "name": ""},
        "facility_id": "CAMPINAS",
        "sla": "",
        "logistic_type": tipo,
    }


def _resposta(por_dia: dict[str, tuple[str, str] | None], tipo: str = "xd_drop_off") -> dict:
    """A resposta do `/shipping/schedule` (dia sem trabalho = None)."""
    schedule = {}
    for dia in ag.DIAS_ML:
        h = por_dia.get(dia)
        schedule[dia] = (
            {"work": True, "is_past": False, "date": "", "detail": [_detalhe(*h, tipo)]}
            if h
            else {"work": False, "is_past": False, "date": "", "detail": None}
        )
    return {"seller_id": "1593540211", "node_id": "", "schedule": schedule}


_SEG_SEX = ("monday", "tuesday", "wednesday", "thursday", "friday")
MARQUEZINI = _resposta(dict.fromkeys(_SEG_SEX, ("08:00", "13:00")))
MARQUEZINI_16H = _resposta(dict.fromkeys(_SEG_SEX, ("08:00", "16:00")))
FORPAPER = _resposta(dict.fromkeys(_SEG_SEX, ("09:00", "13:00")))
ATLAS = _resposta(dict.fromkeys(_SEG_SEX, ("13:30", "16:00")))
KFA = _resposta(
    {
        "monday": ("08:00", "13:00"),
        "tuesday": ("10:00", "13:00"),
        "wednesday": ("10:00", "13:00"),
        "thursday": ("08:00", "13:00"),
        "friday": ("08:00", "13:00"),
    }
)


def _agenda(resposta: dict) -> ag.Agenda:
    a = ag.interpretar(resposta, "xd_drop_off")
    assert a is not None
    return a


# ─── pedidos reais (só as datas) ──────────────────────────────────────────────

# 310351 (marquezini): vendido ter 24/11 16:37; o ML segurou a etiqueta (buffered) e só liberou
# dom 29/11 20:32 com buffering 30/11; SLA de agora 30/11 13:00. O banco tinha 30/11 23:59.
PEDIDO_310351 = {
    "status": "paid",
    "date_created": "2026-11-24T15:37:35.000-04:00",
    "date_closed": "2026-11-24T15:37:38.000-04:00",
    "payments": [{"status": "approved", "date_approved": "2026-11-24T15:37:38.000-04:00"}],
    "shipping": {"status": "ready_to_ship", "id": 4600000001},
}
ENVIO_310351 = {
    "status": "ready_to_ship",
    "substatus": "printed",
    "logistic_type": "xd_drop_off",
    "mode": "me2",
    "status_history": {
        "date_handling": "2026-11-24T15:37:46.000-04:00",
        "date_ready_to_ship": "2026-11-29T19:32:12.000-04:00",
    },
    "shipping_option": {
        "buffering": {"date": "2026-11-30T00:00:00.000Z"},
        "estimated_delivery_time": {"handling": 0},
    },
}
SLA_310351 = "2026-11-30T13:00:00-03:00"

# Os outros 4 da tela do dono (vendidos 25–27/11, todos liberados em 29/11 com buffering 30/11).
_CINCO_VENDAS = {
    "310351": "2026-11-24T15:37:38.000-04:00",
    "310489": "2026-11-25T15:07:19.000-04:00",
    "310591": "2026-11-26T11:19:01.000-04:00",
    "310736": "2026-11-27T07:44:06.000-04:00",
    "310854": "2026-11-27T14:17:31.000-04:00",
}

# forpaper 311188: vendido sáb 28/11 22:48, sem buffering (pronto na hora). SLA seg 30/11 13:00.
PEDIDO_311188 = {
    "date_closed": "2026-11-28T21:48:10.000-04:00",
    "payments": [{"status": "approved", "date_approved": "2026-11-28T21:48:09.000-04:00"}],
}
ENVIO_311188 = {
    "status": "ready_to_ship",
    "substatus": "printed",
    "logistic_type": "xd_drop_off",
    "status_history": {"date_ready_to_ship": "2026-11-28T21:48:12.000-04:00"},
    "shipping_option": {"buffering": {"date": None}},
}

# kfa 311455: vendido seg 30/11 12:36 (depois do corte de segunda, 08:00); o ML deu quinta 13:00.
ENVIO_311455 = {
    "status": "ready_to_ship",
    "substatus": "invoice_pending",
    "logistic_type": "xd_drop_off",
    "status_history": {"date_ready_to_ship": "2026-11-30T11:36:23.000-04:00"},
    "shipping_option": {"buffering": {"date": None}},
}

# 311420 (marquezini): vendido seg 30/11 10:28, ainda "buffered" até qua 02/12; SLA 02/12 23:59.
ENVIO_311420 = {
    "status": "pending",
    "substatus": "buffered",
    "logistic_type": "xd_drop_off",
    "status_history": {"date_ready_to_ship": None},
    "shipping_option": {"buffering": {"date": "2026-12-02T00:00:00.000Z"}},
}
PEDIDO_311420 = {"date_closed": "2026-11-30T09:28:00.000-04:00"}


# ─── 1. a leitura da agenda ───────────────────────────────────────────────────


def test_interpreta_a_resposta_real_do_ml():
    a = _agenda(MARQUEZINI)
    assert len(a) == 7
    for i in range(5):
        assert a[i] == ag.DiaAgenda(True, time(8, 0), time(13, 0))
    assert a[5] == ag.DiaAgenda(False) and a[6] == ag.DiaAgenda(False)
    k = _agenda(KFA)
    assert [d.vendido_ate for d in k[:5]] == [time(8), time(10), time(10), time(8), time(8)]
    assert {d.envie_ate for d in k[:5]} == {time(13)}


def test_interpreta_ignora_outro_tipo_e_recusa_dia_sem_horario():
    r = copy.deepcopy(MARQUEZINI)
    # Janela de outro tipo no mesmo dia: não conta.
    r["schedule"]["monday"]["detail"].insert(0, _detalhe("06:00", "09:00", "cross_docking"))
    assert ag.interpretar(r, "xd_drop_off")[0] == ag.DiaAgenda(True, time(8), time(13))
    # Duas janelas do tipo: guarda a do corte mais cedo (o vendido entre os cortes volta para o
    # mesmo dia pelo teto do SLA: ver test_teto_do_sla_*).
    r["schedule"]["tuesday"]["detail"].append(_detalhe("12:00", "17:00"))
    assert ag.interpretar(r, "xd_drop_off")[1] == ag.DiaAgenda(True, time(8), time(13))
    # Dia de trabalho sem "envie até": a agenda não dá para usar.
    r["schedule"]["wednesday"]["detail"][0]["from"] = ""
    assert ag.interpretar(r, "xd_drop_off") is None
    assert ag.interpretar({"seller_id": "1"}, "xd_drop_off") is None
    assert ag.interpretar(None, "xd_drop_off") is None


class _FakeAgendaML:
    """Dublê do cliente ML só para a agenda: tipo → resposta | None (404) | exceção."""

    def __init__(self, respostas: dict[str, Any]):
        self.respostas = respostas
        self.chamadas: list[str] = []

    async def get_shipping_schedule(self, tipo: str):
        self.chamadas.append(tipo)
        r = self.respostas.get(tipo)
        if isinstance(r, BaseException):
            raise r
        return copy.deepcopy(r) if r is not None else None


async def _conta(db: AsyncSession, nome: str = " marquezini") -> Integration:
    dono = User(
        open_id=f"email:ag-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"ag-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    db.add(dono)
    await db.flush()
    integ = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform.ML,
        name=nome,
        credentials=encrypt_json({"access_token": "x", "user_id": 7, "expires_at": 9999999999}),
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    # Solta da sessão: o expire_all dos testes não apaga os campos (nem faz IO escondido).
    db.expunge(integ)
    return integ


async def _linhas(db: AsyncSession, integ: Integration) -> list[MlAgendaEnvio]:
    iid = integ.id
    db.expire_all()
    return list(
        (
            await db.execute(
                select(MlAgendaEnvio)
                .where(MlAgendaEnvio.integration_id == iid)
                .order_by(MlAgendaEnvio.logistic_type, MlAgendaEnvio.dia_semana)
            )
        ).scalars().all()
    )


@pytest.mark.asyncio
async def test_le_e_guarda_por_conta_tipo_e_dia(db: AsyncSession):
    integ = await _conta(db)
    cli = _FakeAgendaML({"xd_drop_off": MARQUEZINI, "drop_off": None})
    agora = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    res = await ag.atualizar_conta(integ, cli, agora=agora)
    assert res == {"xd_drop_off": "nova", "drop_off": "sem_agenda"}
    assert cli.chamadas == ["xd_drop_off", "drop_off"]
    linhas = await _linhas(db, integ)
    assert len(linhas) == 7  # só o tipo que a conta tem
    seg = linhas[0]
    assert (seg.logistic_type, seg.dia_semana, seg.trabalha) == ("xd_drop_off", 0, True)
    assert (seg.vendido_ate, seg.envie_ate) == (time(8), time(13))
    assert seg.lida_em == agora
    sab = linhas[5]
    assert (sab.trabalha, sab.vendido_ate, sab.envie_ate) == (False, None, None)

    # A mesma agenda lida de novo: só o "quando foi lida" anda; nada de aviso.
    depois = agora + timedelta(hours=1)
    assert (await ag.atualizar_conta(integ, cli, tipos=["xd_drop_off"], agora=depois)) == {
        "xd_drop_off": "ok"
    }
    linhas = await _linhas(db, integ)
    assert {r.lida_em for r in linhas} == {depois}
    assert {r.mudou_em for r in linhas} == {agora}
    assert (await db.execute(select(Alert))).first() is None


@pytest.mark.asyncio
async def test_falha_ao_ler_usa_a_ultima_agenda_boa_e_nao_derruba(db: AsyncSession):
    integ = await _conta(db)
    velho = datetime.now(UTC) - timedelta(hours=2)
    await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": MARQUEZINI}), tipos=["xd_drop_off"], agora=velho
    )
    quebrado = _FakeAgendaML(
        {"xd_drop_off": RuntimeError("ml fora do ar"), "drop_off": RuntimeError("idem")}
    )
    res = await ag.atualizar_conta(integ, quebrado)
    assert res == {"xd_drop_off": "falha", "drop_off": "falha"}
    # O robô segue com a última boa (guardada no banco).
    assert await ag.agendas_para_o_robo(integ.id) == {"xd_drop_off": _agenda(MARQUEZINI)}
    linhas = await _linhas(db, integ)
    assert len(linhas) == 7 and {r.lida_em for r in linhas} == {velho}  # nada apagado
    # Depois da falha, a leitura seguinte (cron) espera um pouco antes de perguntar de novo.
    assert ag._esperando(integ.id, "xd_drop_off")

    # Resposta que não dá para usar também não apaga a boa.
    ag._espera.clear()
    ruim = copy.deepcopy(MARQUEZINI)
    ruim["schedule"]["monday"]["detail"] = []
    res = await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": ruim}), tipos=["xd_drop_off"]
    )
    assert res == {"xd_drop_off": "invalida"}
    assert len(await _linhas(db, integ)) == 7

    # Sem conta (ou o banco fora): {} e o robô segue como antes.
    assert await ag.agendas_para_o_robo(None) == {}


@pytest.mark.asyncio
async def test_robo_so_le_o_banco_e_a_leitura_no_ml_tem_limite(db: AsyncSession, monkeypatch):
    """Revisão de 30/11: a leitura no ML saiu da varredura de envio (cron próprio) e cada
    chamada tem limite — um ML lento não segura a varredura nem o cron."""
    import asyncio
    import time as relogio

    integ = await _conta(db)
    # Nada guardado: o robô não pergunta ao ML (não recebe nem cliente).
    assert await ag.agendas_para_o_robo(integ.id) == {}
    await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": MARQUEZINI}), tipos=["xd_drop_off"]
    )
    assert await ag.agendas_para_o_robo(integ.id) == {"xd_drop_off": _agenda(MARQUEZINI)}

    class _Lento:
        chamadas = 0

        async def get_shipping_schedule(self, tipo: str):
            _Lento.chamadas += 1
            await asyncio.sleep(5)  # no ML real: até 30 s de timeout por tentativa

    monkeypatch.setattr(ag, "LIMITE_LEITURA_S", 0.05, raising=False)
    t0 = relogio.monotonic()
    res = await ag.atualizar_conta(integ, _Lento())
    assert relogio.monotonic() - t0 < 2
    assert res == {"xd_drop_off": "falha", "drop_off": "falha"} and _Lento.chamadas == 2
    assert await ag.agendas_para_o_robo(integ.id) == {"xd_drop_off": _agenda(MARQUEZINI)}


def test_cron_proprio_le_a_agenda_a_cada_15_min():
    from app import worker

    (job,) = [
        c for c in worker.WorkerSettingsMarketplace.cron_jobs
        if c.coroutine is worker.ml_agenda_envio_leitura
    ]
    assert job.minute == {14, 29, 44, 59} and job.hour is None
    # Fora dos minutos dos outros crons com hora marcada do worker de marketplace.
    outros = set()
    for c in worker.WorkerSettingsMarketplace.cron_jobs:
        if c is not job and isinstance(c.minute, set):
            outros |= c.minute
    assert not (job.minute & outros)


# ─── 2. o prazo ──────────────────────────────────────────────────────────────


def _prazo(agenda: ag.Agenda, ref: datetime, piso: date | None = None) -> datetime:
    calc = ag.calcular_prazo(agenda, ref, piso=piso)
    assert calc is not None
    return calc[0].astimezone(BRT)


def test_antes_e_depois_do_corte():
    a = _agenda(MARQUEZINI)  # seg–sex, vendido até 08:00 → envie até 13:00
    # 30/11/2026 é segunda.
    assert _prazo(a, _brt(2026, 11, 30, 7, 59)) == _brt(2026, 11, 30, 13, 0)
    assert _prazo(a, _brt(2026, 11, 30, 8, 0, 59)) == _brt(2026, 11, 30, 13, 0)  # 08:00 é do dia
    assert _prazo(a, _brt(2026, 11, 30, 8, 1)) == _brt(2026, 12, 1, 13, 0)
    assert _prazo(a, _brt(2026, 11, 30, 23, 30)) == _brt(2026, 12, 1, 13, 0)
    assert _prazo(a, _brt(2026, 12, 1, 0, 5)) == _brt(2026, 12, 1, 13, 0)  # madrugada = o dia


def test_sexta_depois_do_corte_e_fim_de_semana_vao_para_segunda():
    a = _agenda(MARQUEZINI)
    assert _prazo(a, _brt(2026, 11, 27, 7, 0)) == _brt(2026, 11, 27, 13, 0)  # sexta antes
    assert _prazo(a, _brt(2026, 11, 27, 8, 44)) == _brt(2026, 11, 30, 13, 0)  # sexta depois
    assert _prazo(a, _brt(2026, 11, 28, 6, 0)) == _brt(2026, 11, 30, 13, 0)  # sábado cedo
    assert _prazo(a, _brt(2026, 11, 29, 23, 59)) == _brt(2026, 11, 30, 13, 0)  # domingo
    at = _agenda(ATLAS)  # 13:30 → 16:00
    assert _prazo(at, _brt(2026, 11, 27, 13, 30)) == _brt(2026, 11, 27, 16, 0)
    assert _prazo(at, _brt(2026, 11, 27, 13, 31)) == _brt(2026, 11, 30, 16, 0)


def test_corte_que_muda_por_dia_kfa():
    k = _agenda(KFA)  # seg/qui/sex 08:00, ter/qua 10:00 — envie até 13:00
    assert _prazo(k, _brt(2026, 11, 30, 9, 0)) == _brt(2026, 12, 1, 13, 0)  # seg depois de 8h
    assert _prazo(k, _brt(2026, 12, 1, 9, 0)) == _brt(2026, 12, 1, 13, 0)  # ter antes de 10h
    assert _prazo(k, _brt(2026, 12, 2, 10, 30)) == _brt(2026, 12, 3, 13, 0)  # qua depois


def test_piso_do_sla_nunca_deixa_o_prazo_antes_do_dia_do_ml():
    a = _agenda(MARQUEZINI)
    seg_cedo = _brt(2026, 11, 30, 7, 0)
    # Fabricação / promessa folgada: o ML dá quarta → quarta 13:00.
    assert _prazo(a, seg_cedo, piso=date(2026, 12, 2)) == _brt(2026, 12, 2, 13, 0)
    # Piso num sábado (agência fechada) → segunda seguinte.
    assert _prazo(a, seg_cedo, piso=date(2026, 12, 5)) == _brt(2026, 12, 7, 13, 0)
    # Piso antes do dia da agenda: não puxa o prazo para trás.
    assert _prazo(a, _brt(2026, 11, 30, 10, 0), piso=date(2026, 11, 30)) == _brt(2026, 12, 1, 13, 0)
    # Agenda sem dia de trabalho: sem prazo (fica o de antes).
    assert ag.calcular_prazo((ag.DiaAgenda(False),) * 7, seg_cedo) is None


def test_referencia_que_o_ml_usa():
    # 1) buffering: o dia em que o ML libera a etiqueta (vence o pronto e o pagamento).
    ref, campo = ag.referencia_do_pedido(PEDIDO_310351, ENVIO_310351)
    assert (ref, campo) == (_brt(2026, 11, 30, 0, 0), "liberacao_etiqueta")
    # 2) sem buffering: quando o envio ficou pronto (= o pagamento, no pedido comum).
    ref, campo = ag.referencia_do_pedido(PEDIDO_311188, ENVIO_311188)
    assert campo == "pronto_para_envio" and ref.astimezone(BRT) == _brt(2026, 11, 28, 22, 48, 12)
    # 3) sem o envio pronto: o último pagamento aprovado.
    pedido = {
        "date_closed": "2026-11-30T09:00:00.000-04:00",
        "payments": [
            {"status": "approved", "date_approved": "2026-11-30T08:00:00.000-04:00"},
            {"status": "approved", "date_approved": "2026-11-30T08:30:00.000-04:00"},
            {"status": "rejected", "date_approved": "2026-11-30T11:00:00.000-04:00"},
        ],
    }
    ref, campo = ag.referencia_do_pedido(pedido, {"status_history": {}})
    assert campo == "pagamento" and ref.astimezone(BRT) == _brt(2026, 11, 30, 9, 30)
    # 4) nem pagamento: o fechamento do pedido.
    ref, campo = ag.referencia_do_pedido({"date_closed": pedido["date_closed"]}, {})
    assert campo == "venda" and ref.astimezone(BRT) == _brt(2026, 11, 30, 10, 0)
    assert ag.referencia_do_pedido({}, {}) is None


def test_os_cinco_pedidos_da_tela_do_dono_saem_30_11_13h():
    a = _agenda(MARQUEZINI)
    for numero, venda in _CINCO_VENDAS.items():
        pedido = {**PEDIDO_310351, "date_closed": venda,
                  "payments": [{"status": "approved", "date_approved": venda}]}
        p = ag.prazo_do_pedido(
            a, "xd_drop_off", pedido=pedido, envio=ENVIO_310351,
            prazo_sla=datetime.fromisoformat(SLA_310351),
        )
        assert p is not None, numero
        assert p.prazo.astimezone(BRT) == _brt(2026, 11, 30, 13, 0), numero
        assert (p.vendido_ate, p.envie_ate) == (time(8), time(13))
        assert p.referencia_campo == "liberacao_etiqueta"


def test_outros_casos_reais_batem_com_o_ml():
    # forpaper 311188 (sáb 22:48, sem buffering) → seg 13:00 (o SLA do ML diz o mesmo).
    p = ag.prazo_do_pedido(
        _agenda(FORPAPER), "xd_drop_off", pedido=PEDIDO_311188, envio=ENVIO_311188,
        prazo_sla=datetime.fromisoformat("2026-11-30T13:00:00-03:00"),
    )
    assert p.prazo.astimezone(BRT) == _brt(2026, 11, 30, 13, 0)
    # kfa 311455 (seg 12:36): pela agenda seria ter 13:00; o ML deu qui → qui 13:00.
    p = ag.prazo_do_pedido(
        _agenda(KFA), "xd_drop_off", pedido={}, envio=ENVIO_311455,
        prazo_sla=datetime.fromisoformat("2026-12-03T13:00:00-03:00"),
    )
    assert p.prazo.astimezone(BRT) == _brt(2026, 12, 3, 13, 0)
    # 311420 ainda buffered até 02/12 (SLA 02/12 23:59) → 02/12 13:00 (era 23:59).
    p = ag.prazo_do_pedido(
        _agenda(MARQUEZINI), "xd_drop_off", pedido=PEDIDO_311420, envio=ENVIO_311420,
        prazo_sla=datetime.fromisoformat("2026-12-02T23:59:59-03:00"),
    )
    assert p.prazo.astimezone(BRT) == _brt(2026, 12, 2, 13, 0)
    # Sem SLA (o /sla falhou): só a agenda.
    p = ag.prazo_do_pedido(
        _agenda(MARQUEZINI), "xd_drop_off", pedido=PEDIDO_311420, envio=ENVIO_311420,
        prazo_sla=None,
    )
    assert p.prazo.astimezone(BRT) == _brt(2026, 12, 2, 13, 0) and p.prazo_sla is None


def _pronto(quando: str, *, pago: str | None = None) -> tuple[dict, dict]:
    """(pedido, envio) de um pedido de agência liberado (ready_to_ship) sem buffering."""
    pedido = {"payments": [{"status": "approved", "date_approved": pago or quando}]}
    envio = {
        "status": "ready_to_ship", "substatus": "ready_to_print", "logistic_type": "xd_drop_off",
        "status_history": {"date_ready_to_ship": quando},
        "shipping_option": {"buffering": {"date": None}},
    }
    return pedido, envio


def test_teto_do_sla_com_hora_nunca_deixa_o_prazo_depois_do_ml():
    """Revisão de 30/11: o envio liberado traz no /sla a hora que o ML cobra (é por ela que ele
    marca "delayed"). A agenda guardada nunca deixa o prazo mais folgado que ela."""
    seg_16h = datetime.fromisoformat("2026-11-30T16:00:00-03:00")
    seg_13h = datetime.fromisoformat("2026-11-30T13:00:00-03:00")
    # (a) "vendido até" mudado DEPOIS da venda (atlas 13:30 → 08:00): o pedido pronto seg 10:00
    # já tinha prazo seg 16:00 no ML; não volta a ficar "no prazo" até terça.
    pedido, envio = _pronto("2026-11-30T10:00:00.000-03:00")
    nova = _agenda(_resposta(dict.fromkeys(_SEG_SEX, ("08:00", "16:00"))))
    p = ag.prazo_do_pedido(nova, "xd_drop_off", pedido=pedido, envio=envio, prazo_sla=seg_16h)
    assert p.prazo.astimezone(BRT) == _brt(2026, 11, 30, 16, 0)
    # (b) agenda guardada velha (16:00) e o ML já cobra 13:00 (forpaper 311077/311078, kfa
    # 311066, Poofy 311079 em 30/11: o ML marcou "delayed" na postagem das 13:19).
    pedido, envio = _pronto("2026-11-28T20:48:57.000-03:00")
    velha = _agenda(_resposta(dict.fromkeys(_SEG_SEX, ("09:00", "16:00"))))
    p = ag.prazo_do_pedido(velha, "xd_drop_off", pedido=pedido, envio=envio, prazo_sla=seg_13h)
    assert p.prazo.astimezone(BRT) == _brt(2026, 11, 30, 13, 0)
    # (c) referência diferente da do ML: pago 07:59:40, pronto 08:01:05; o ML cobra seg 13:00.
    pedido, envio = _pronto(
        "2026-11-30T08:01:05.000-03:00", pago="2026-11-30T07:59:40.000-03:00"
    )
    p = ag.prazo_do_pedido(
        _agenda(MARQUEZINI), "xd_drop_off", pedido=pedido, envio=envio, prazo_sla=seg_13h
    )
    assert p.prazo.astimezone(BRT) == _brt(2026, 11, 30, 13, 0)
    # O SLA de 23:59 (pending/buffered: só o dia) não é teto: a agenda põe a hora.
    p = ag.prazo_do_pedido(
        _agenda(MARQUEZINI), "xd_drop_off", pedido=PEDIDO_311420, envio=ENVIO_311420,
        prazo_sla=datetime.fromisoformat("2026-12-02T23:59:59-03:00"),
    )
    assert p.prazo.astimezone(BRT) == _brt(2026, 12, 2, 13, 0)
    # SLA com hora DEPOIS da agenda (handling): continua o piso (kfa 311455 → quinta 13:00).
    p = ag.prazo_do_pedido(
        _agenda(KFA), "xd_drop_off", pedido={}, envio=ENVIO_311455,
        prazo_sla=datetime.fromisoformat("2026-12-03T13:00:00-03:00"),
    )
    assert p.prazo.astimezone(BRT) == _brt(2026, 12, 3, 13, 0)


def test_buffering_com_hora_vale_o_dia():
    """`buffering.date` com hora depois do corte não empurra para o dia seguinte: é o DIA em que
    o ML libera a etiqueta (o SLA do buffered diz o mesmo dia, 23:59)."""
    envio = {
        **ENVIO_311420,
        "shipping_option": {"buffering": {"date": "2026-11-30T10:00:00.000-03:00"}},
    }
    ref, campo = ag.referencia_do_pedido({}, envio)
    assert (ref, campo) == (_brt(2026, 11, 30, 0, 0), "liberacao_etiqueta")
    p = ag.prazo_do_pedido(
        _agenda(MARQUEZINI), "xd_drop_off", pedido={}, envio=envio,
        prazo_sla=datetime.fromisoformat("2026-11-30T23:59:59-03:00"),
    )
    assert p.prazo.astimezone(BRT) == _brt(2026, 11, 30, 13, 0)


def test_teto_do_sla_com_duas_janelas_no_dia():
    """Duas janelas no dia (08:00→13:00 e 13:00→18:00): o vendido seg 10:00 sai seg 18:00 (a 2ª
    janela), como o ML cobra — não ter 13:00."""
    dia = {"work": True, "is_past": False, "date": "",
           "detail": [_detalhe("08:00", "13:00"), _detalhe("13:00", "18:00")]}
    r = copy.deepcopy(MARQUEZINI)
    for nome in _SEG_SEX:
        r["schedule"][nome] = copy.deepcopy(dia)
    a = _agenda(r)
    pedido, envio = _pronto("2026-11-30T10:00:00.000-03:00")
    p = ag.prazo_do_pedido(
        a, "xd_drop_off", pedido=pedido, envio=envio,
        prazo_sla=datetime.fromisoformat("2026-11-30T18:00:00-03:00"),
    )
    assert p.prazo.astimezone(BRT) == _brt(2026, 11, 30, 18, 0)
    # Vendido cedo (antes do 1º corte): a 1ª janela, igual ao ML.
    pedido, envio = _pronto("2026-11-30T07:30:00.000-03:00")
    p = ag.prazo_do_pedido(
        a, "xd_drop_off", pedido=pedido, envio=envio,
        prazo_sla=datetime.fromisoformat("2026-11-30T13:00:00-03:00"),
    )
    assert p.prazo.astimezone(BRT) == _brt(2026, 11, 30, 13, 0)


# ─── 3. o robô de envio (passe 2 do ML) ───────────────────────────────────────


class _FakeMLEnvio:
    """O ML do robô de envio: pedido pago, envio não saiu, /sla com contagem."""

    def __init__(self, envio: dict, pedido: dict | None = None, sla: Any = SLA_310351):
        self.envio = envio
        self.pedido = pedido or PEDIDO_310351
        self.sla = sla
        self.sla_calls = 0

    async def get_order(self, order_id: str) -> dict:
        return {**self.pedido, "status": "paid", "shipping": {"status": "ready_to_ship", "id": 555}}

    async def get_shipment(self, shipment_id: str) -> dict:
        return copy.deepcopy(self.envio)

    async def get_shipment_sla(self, shipment_id: str) -> dict:
        self.sla_calls += 1
        if isinstance(self.sla, BaseException):
            raise self.sla
        return {"expected_date": self.sla}


def _pedido(bling_id: int, prazo: datetime | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        numeroloja=f"20000{bling_id}", bling_id=bling_id, marketplace_ship_deadline=prazo
    )


@pytest.fixture(autouse=True)
def _caches_limpos():
    check._ml_pack_real_order.clear()
    check._not_found_until.clear()
    check._ml_sla_cache.clear()
    getattr(check, "_ml_sla_falha", {}).clear()
    ag._espera.clear()
    getattr(ag, "_falhas_aviso", {}).clear()
    getattr(ag, "_sem_tipo", set()).clear()
    yield
    check._ml_sla_cache.clear()
    getattr(check, "_ml_sla_falha", {}).clear()
    ag._espera.clear()
    getattr(ag, "_falhas_aviso", {}).clear()
    getattr(ag, "_sem_tipo", set()).clear()


@pytest.mark.asyncio
async def test_robo_troca_o_2359_pelo_envie_ate_e_recalcula_com_prazo_no_banco():
    antigo = _brt(2026, 11, 30, 23, 59, 59)  # o que o banco tinha para o 310351
    o = _pedido(27501361193, antigo)
    prazos: dict[int, datetime] = {}
    calc: dict[int, ag.PrazoAgenda] = {}
    res = await check._ml_shipped_for(
        _FakeMLEnvio(ENVIO_310351), o, prazos,
        agendas={"xd_drop_off": _agenda(MARQUEZINI)}, prazos_agenda=calc,
    )
    assert res is None  # não saiu
    assert prazos == {27501361193: _brt(2026, 11, 30, 13, 0).astimezone(UTC)}
    assert calc[27501361193].prazo_sla == datetime.fromisoformat(SLA_310351)
    assert calc[27501361193].referencia_campo == "liberacao_etiqueta"


@pytest.mark.asyncio
async def test_robo_recalcula_quando_a_agenda_muda():
    o = _pedido(311420, _brt(2026, 12, 2, 13, 0).astimezone(UTC))
    cli = _FakeMLEnvio(ENVIO_311420, PEDIDO_311420, sla="2026-12-02T23:59:59-03:00")
    prazos: dict[int, datetime] = {}
    await check._ml_shipped_for(cli, o, prazos, agendas={"xd_drop_off": _agenda(MARQUEZINI_16H)})
    assert prazos[311420] == _brt(2026, 12, 2, 16, 0).astimezone(UTC)
    prazos = {}
    await check._ml_shipped_for(cli, o, prazos, agendas={"xd_drop_off": _agenda(MARQUEZINI)})
    assert prazos[311420] == _brt(2026, 12, 2, 13, 0).astimezone(UTC)
    # O /sla (só o piso) foi lido uma vez: cache curto pelo estado do envio.
    assert cli.sla_calls == 1
    liberado = {**ENVIO_311420, "status": "ready_to_ship", "substatus": "ready_to_print"}
    cli.envio = liberado
    await check._ml_shipped_for(cli, o, {}, agendas={"xd_drop_off": _agenda(MARQUEZINI)})
    assert cli.sla_calls == 2  # o envio mudou de estado → relê


@pytest.mark.asyncio
async def test_robo_com_sla_fora_do_ar_nunca_puxa_o_prazo_para_antes_do_ml():
    """Revisão de 30/11: o /sla falhando com a memória vazia (todo deploy) não pode trocar o
    prazo bom (handling de 48 h: qua 02/12 16:00) por um da agenda sem o piso (seg 30/11)."""
    pedido = {
        "date_closed": "2026-11-29T15:00:00.000-03:00",
        "payments": [{"status": "approved", "date_approved": "2026-11-29T15:00:00.000-03:00"}],
    }
    envio = {
        "status": "ready_to_ship", "substatus": "invoice_pending", "logistic_type": "xd_drop_off",
        "status_history": {"date_ready_to_ship": "2026-11-29T15:00:03.000-03:00"},
        "shipping_option": {"buffering": {"date": None}},
    }
    bom = _brt(2026, 12, 2, 16, 0)
    agendas = {"xd_drop_off": _agenda(ATLAS)}
    cli = _FakeMLEnvio(envio, pedido=pedido, sla=RuntimeError("503 no /sla"))
    o = _pedido(99, bom)
    # Sem SLA nenhum (nem lido, nem guardado): o prazo gravado fica como está — e a falha
    # fica guardada: as passadas seguintes (1/min) não martelam o /sla.
    for _ in range(3):
        prazos: dict[int, datetime] = {}
        await check._ml_shipped_for(cli, o, prazos, agendas=agendas)
        assert prazos == {}
    assert cli.sla_calls == 1
    # Com o último SLA guardado (`ml_prazo_agenda.prazo_sla`): é o piso/teto.
    prazos = {}
    await check._ml_shipped_for(
        cli, o, prazos, agendas=agendas, slas_gravados={99: bom.astimezone(UTC)}
    )
    assert prazos == {99: bom.astimezone(UTC)}
    # Pedido novo, sem prazo e sem SLA: nada gravado (como antes: o /sla também falhava).
    prazos = {}
    check._ml_sla_falha.clear()
    await check._ml_shipped_for(cli, _pedido(98), prazos, agendas=agendas)
    assert prazos == {}


@pytest.mark.asyncio
async def test_cache_do_sla_vence_espalhado(monkeypatch):
    """149 envios lidos na mesma passada (deploy) não vencem todos juntos 30 min depois."""
    agora = [1000.0]
    monkeypatch.setattr(check.time, "monotonic", lambda: agora[0])

    class _Cli:
        n = 0

        async def get_shipment_sla(self, sid):
            _Cli.n += 1
            return {"expected_date": "2026-11-30T13:00:00-03:00"}

    cli = _Cli()
    ids = [str(46_000_000_000 + i * 7919) for i in range(149)]

    async def _passada() -> int:
        antes = _Cli.n
        for sid in ids:
            await check._ml_sla_do_envio(cli, sid, "ready_to_ship/printed")
        return _Cli.n - antes

    assert await _passada() == 149
    agora[0] += 60
    assert await _passada() == 0
    agora[0] += 30 * 60 - 60  # 30 min depois da 1ª
    rajada = await _passada()
    assert 0 < rajada < 149 * 0.8
    agora[0] += 6 * 60  # 36 min: todos já releram
    await _passada()
    assert _Cli.n == 149 * 2


@pytest.mark.asyncio
async def test_conta_sem_agenda_fica_como_hoje():
    hoje_2359 = datetime.now(BRT).replace(hour=23, minute=59, second=59, microsecond=0)
    cli = _FakeMLEnvio(ENVIO_311188, PEDIDO_311188, sla=hoje_2359.isoformat())
    prazos: dict[int, datetime] = {}
    await check._ml_shipped_for(cli, _pedido(1), prazos, agendas={})
    assert prazos == {1: (hoje_2359 + timedelta(days=1)).astimezone(UTC)}  # SLA + 1 dia
    # E só quando o banco ainda não tem prazo (como antes).
    prazos = {}
    await check._ml_shipped_for(cli, _pedido(1, hoje_2359), prazos, agendas=None)
    assert prazos == {}


@pytest.mark.asyncio
async def test_flex_e_coleta_nao_mudam_mesmo_com_agenda():
    sla = "2026-11-30T16:30:00-03:00"
    agendas = {"xd_drop_off": _agenda(MARQUEZINI)}
    for tipo in ("self_service", "cross_docking"):
        envio = {**ENVIO_311188, "logistic_type": tipo}
        cli = _FakeMLEnvio(envio, PEDIDO_311188, sla=sla)
        prazos: dict[int, datetime] = {}
        calc: dict[int, ag.PrazoAgenda] = {}
        await check._ml_shipped_for(cli, _pedido(2), prazos, agendas=agendas, prazos_agenda=calc)
        assert prazos == {2: datetime.fromisoformat(sla).astimezone(UTC)}, tipo  # hora real
        assert calc == {}, tipo
        prazos = {}
        await check._ml_shipped_for(
            cli, _pedido(2, datetime.fromisoformat(sla)), prazos, agendas=agendas
        )
        assert prazos == {}, tipo  # com prazo no banco: não relê (como antes)


# ─── 4. o aviso de mudança ───────────────────────────────────────────────────


def test_texto_da_mudanca_resume_os_dias_iguais():
    antes, depois = _agenda(MARQUEZINI_16H), _agenda(MARQUEZINI)
    assert ag.texto_mudanca("marquezini", "xd_drop_off", antes, depois) == (
        "ML marquezini: a agenda de envio mudou — seg a sex: vendido até 08:00, "
        "envie até 16:00→13:00"
    )
    k2 = _resposta(
        {
            "monday": ("08:00", "13:00"),
            "tuesday": ("09:00", "13:00"),
            "wednesday": ("09:00", "13:00"),
            "thursday": ("08:00", "13:00"),
            "friday": ("08:00", "13:00"),
            "saturday": ("10:00", "12:00"),
        }
    )
    assert ag.texto_mudanca("kfa", "xd_drop_off", _agenda(KFA), _agenda(k2)) == (
        "ML kfa: a agenda de envio mudou — ter e qua: vendido até 10:00→09:00, envie até "
        "13:00; sáb: passou a ter envio — vendido até 10:00, envie até 12:00"
    )
    sem_sexta = _resposta(dict.fromkeys(_SEG_SEX[:4], ("08:00", "13:00")))
    assert ag.texto_mudanca("x", "drop_off", _agenda(MARQUEZINI), _agenda(sem_sexta)) == (
        "ML x: a agenda de envio (drop_off) mudou — sex: deixou de ter envio "
        "(era vendido até 08:00, envie até 13:00)"
    )
    tres = _resposta({"monday": ("09:00", "13:00"), "thursday": ("09:00", "13:00"),
                      "friday": ("09:00", "13:00"), "tuesday": ("08:00", "13:00"),
                      "wednesday": ("08:00", "13:00")})
    assert "seg, qui e sex: vendido até 08:00→09:00" in ag.texto_mudanca(
        "x", "xd_drop_off", _agenda(MARQUEZINI), _agenda(tres)
    )


@pytest.mark.asyncio
async def test_aviso_no_sino_quando_o_ml_muda_a_agenda_com_dedupe(db: AsyncSession):
    integ = await _conta(db)
    t0 = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
    # 1ª leitura: não é mudança, não avisa.
    await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": MARQUEZINI_16H}), tipos=["xd_drop_off"], agora=t0
    )
    assert (await db.execute(select(Alert))).first() is None
    # O ML mudou o "envie até" de 16:00 para 13:00.
    t1 = t0 + timedelta(days=3)
    res = await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": MARQUEZINI}), tipos=["xd_drop_off"], agora=t1
    )
    assert res == {"xd_drop_off": "mudou"}
    db.expire_all()
    alertas = list((await db.execute(select(Alert))).scalars().all())
    assert len(alertas) == 1
    a = alertas[0]
    assert a.title == "ML marquezini: a agenda de envio mudou"
    assert a.message == (
        "ML marquezini: a agenda de envio mudou — seg a sex: vendido até 08:00, "
        "envie até 16:00→13:00"
    )
    assert (a.escopo, a.integration_id, a.plataforma) == ("equipe", integ.id, "ml")
    linhas = await _linhas(db, integ)
    assert {r.envie_ate for r in linhas if r.trabalha} == {time(13)}
    assert {r.mudou_em for r in linhas if r.trabalha} == {t1}
    assert {r.mudou_em for r in linhas if not r.trabalha} == {t0}  # sáb/dom não mudaram

    # Dois leitores ao mesmo tempo (deploy: o worker velho e o novo) acham a MESMA mudança —
    # o segundo leu a agenda de antes (16:00, valendo desde t0) antes do primeiro gravar: um
    # aviso só.
    await db.execute(
        update(MlAgendaEnvio)
        .where(MlAgendaEnvio.trabalha.is_(True))
        .values(envie_ate=time(16), mudou_em=t0)
    )
    await db.commit()
    await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": MARQUEZINI}), tipos=["xd_drop_off"], agora=t1
    )
    db.expire_all()
    assert len((await db.execute(select(Alert))).scalars().all()) == 1
    # Mudança NOVA (corte 08:00 → 09:00): outro aviso.
    await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": FORPAPER}), tipos=["xd_drop_off"], agora=t1
    )
    db.expire_all()
    msgs = [a.message for a in (await db.execute(select(Alert))).scalars().all()]
    assert len(msgs) == 2
    assert any(m.endswith("seg a sex: vendido até 08:00→09:00, envie até 13:00") for m in msgs)


@pytest.mark.asyncio
async def test_a_mesma_mudanca_que_volta_avisa_de_novo(db: AsyncSession):
    """A→B, B→A, A→B (a sexta fechada no Natal e de novo no Ano-Novo): três mudanças, três
    avisos — o dedupe é da mudança DESDE a agenda anterior, não para sempre."""
    integ = await _conta(db)
    t = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    res = []
    for i, resp in enumerate([MARQUEZINI_16H, MARQUEZINI, MARQUEZINI_16H, MARQUEZINI]):
        ag._espera.clear()
        r = await ag.atualizar_conta(
            integ, _FakeAgendaML({"xd_drop_off": resp}), tipos=["xd_drop_off"],
            agora=t + timedelta(days=7 * i),
        )
        res.append(r["xd_drop_off"])
    assert res == ["nova", "mudou", "mudou", "mudou"]
    db.expire_all()
    msgs = sorted(a.message for a in (await db.execute(select(Alert))).scalars().all())
    assert len(msgs) == 3
    assert msgs.count(
        "ML marquezini: a agenda de envio mudou — seg a sex: vendido até 08:00, "
        "envie até 16:00→13:00"
    ) == 2


@pytest.mark.asyncio
async def test_aviso_que_falha_tenta_de_novo_com_a_agenda(db: AsyncSession, monkeypatch):
    """O aviso e a agenda nova entram juntos: aviso que falha desfaz a agenda nova (o robô segue
    com a última boa) e a próxima leitura tenta os dois de novo. O sino quebrado de vez não
    prende a agenda velha: depois de `TENTATIVAS_AVISO`, grava sem o aviso."""
    from app.services import alerts as alerts_mod

    integ = await _conta(db)
    t = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": MARQUEZINI_16H}), tipos=["xd_drop_off"], agora=t
    )
    original = alerts_mod.emit_alert
    falhas = {"n": 1}

    async def _emit(*a, **k):
        if falhas["n"]:
            falhas["n"] -= 1
            raise RuntimeError("banco ocupado")
        return await original(*a, **k)

    monkeypatch.setattr(alerts_mod, "emit_alert", _emit)
    r1 = await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": MARQUEZINI}), tipos=["xd_drop_off"],
        agora=t + timedelta(hours=1),
    )
    assert r1 == {"xd_drop_off": "falha_aviso"}
    assert await ag.agendas_para_o_robo(integ.id) == {"xd_drop_off": _agenda(MARQUEZINI_16H)}
    ag._espera.clear()
    r2 = await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": MARQUEZINI}), tipos=["xd_drop_off"],
        agora=t + timedelta(hours=2),
    )
    assert r2 == {"xd_drop_off": "mudou"}
    assert await ag.agendas_para_o_robo(integ.id) == {"xd_drop_off": _agenda(MARQUEZINI)}
    db.expire_all()
    (alerta,) = (await db.execute(select(Alert))).scalars().all()
    assert alerta.message.endswith("envie até 16:00→13:00")

    # Sino quebrado de vez: tenta TENTATIVAS_AVISO vezes e grava a agenda sem o aviso.
    falhas["n"] = 99
    res = []
    for i in range(ag.TENTATIVAS_AVISO):
        ag._espera.clear()
        r = await ag.atualizar_conta(
            integ, _FakeAgendaML({"xd_drop_off": FORPAPER}), tipos=["xd_drop_off"],
            agora=t + timedelta(hours=3 + i),
        )
        res.append(r["xd_drop_off"])
    assert res == ["falha_aviso"] * (ag.TENTATIVAS_AVISO - 1) + ["mudou_sem_aviso"]
    assert await ag.agendas_para_o_robo(integ.id) == {"xd_drop_off": _agenda(FORPAPER)}


# ─── 5. a varredura inteira (uma loja ML, banco de verdade) ───────────────────


class _FakeMLConta(_FakeMLEnvio):
    """O cliente que a varredura monta: envio + agenda."""

    def __init__(self, envio: dict, agenda: Any = MARQUEZINI, **kw):
        super().__init__(envio, **kw)
        self.agenda = agenda
        self.agenda_calls: list[str] = []

    async def get_shipping_schedule(self, tipo: str):
        self.agenda_calls.append(tipo)
        if tipo != "xd_drop_off":
            return None
        if isinstance(self.agenda, BaseException):
            raise self.agenda
        return copy.deepcopy(self.agenda)


async def _loja_ml(db: AsyncSession, monkeypatch, fake: _FakeMLConta) -> Integration:
    integ = await _conta(db)
    empresa = Company(razao_social="Agenda Co", apelido=f"ag-{uuid.uuid4().hex[:6]}")
    db.add(empresa)
    await db.flush()
    loja = Store(
        company_id=empresa.id,
        marketplace=Marketplace.ML,
        status=StoreStatus.ACTIVE,
        bling_store_id=204782511,
        integration_id=integ.id,
    )
    bling = Integration(
        user_id=integ.user_id,
        platform=IntegrationPlatform.BLING,
        name="bling",
        credentials=encrypt_json({"access_token": "x"}),
    )
    db.add_all([loja, bling])
    db.add(
        BlingOrder(
            bling_id=27501361193,
            numero="310351",
            numeroloja="2000016239224593",
            item_codigo="a001.ci",
            item_index=0,
            situacao="21",
            loja="204782511",
            marketplace_ship_deadline=_brt(2026, 11, 30, 23, 59, 59),
        )
    )
    await db.commit()
    monkeypatch.setattr(check, "MercadoLivreClient", lambda creds, on_token_refresh=None: fake)
    return integ


async def _guarda_agenda(integ: Integration, resposta: dict, agora: datetime | None = None):
    """A leitura do cron (a única que fala com o ML) já guardou a agenda da conta."""
    res = await ag.atualizar_conta(
        integ, _FakeAgendaML({"xd_drop_off": resposta}), tipos=["xd_drop_off"], agora=agora
    )
    assert res["xd_drop_off"] in ("nova", "ok", "mudou")


@pytest.mark.asyncio
async def test_varredura_usa_a_agenda_guardada_grava_o_prazo_e_a_origem(
    db: AsyncSession, monkeypatch
):
    fake = _FakeMLConta(ENVIO_310351)
    integ = await _loja_ml(db, monkeypatch, fake)
    await _guarda_agenda(integ, MARQUEZINI)
    summary = await check.run_check_marketplace_shipped_orders()
    assert summary["deadlines_updated"] == 1 and summary["prazos_agenda"] == 1
    # A varredura NÃO fala com a agenda do ML (revisão de 30/11: cron próprio).
    assert fake.agenda_calls == []
    db.expire_all()
    prazo = (
        await db.execute(
            select(BlingOrder.marketplace_ship_deadline).where(BlingOrder.numero == "310351")
        )
    ).scalar_one()
    assert prazo.astimezone(BRT) == _brt(2026, 11, 30, 13, 0)
    linha = (await db.execute(select(MlPrazoAgenda))).scalar_one()
    assert (linha.bling_id, linha.integration_id, linha.logistic_type) == (
        27501361193, integ.id, "xd_drop_off",
    )
    assert (linha.vendido_ate, linha.envie_ate, linha.referencia_campo) == (
        time(8), time(13), "liberacao_etiqueta",
    )
    assert linha.prazo == prazo and linha.prazo_sla == datetime.fromisoformat(SLA_310351)
    assert len(await _linhas(db, integ)) == 7

    # O minuto seguinte: nada regravado, e o /sla vem do cache.
    summary = await check.run_check_marketplace_shipped_orders()
    assert summary["deadlines_updated"] == 0 and "prazos_agenda" not in summary
    assert fake.agenda_calls == [] and fake.sla_calls == 1


@pytest.mark.asyncio
async def test_varredura_sem_agenda_guardada_nao_pergunta_ao_ml(db: AsyncSession, monkeypatch):
    """Conta sem agenda no banco (o cron ainda não leu): fica como antes, sem chamada da agenda
    dentro da varredura (um ML lento somava até 30 s por conta e tipo)."""
    fake = _FakeMLConta(ENVIO_310351)
    await _loja_ml(db, monkeypatch, fake)
    summary = await check.run_check_marketplace_shipped_orders()
    assert fake.agenda_calls == []
    assert summary["deadlines_updated"] == 0 and "prazos_agenda" not in summary
    db.expire_all()
    prazo = (await db.execute(select(BlingOrder.marketplace_ship_deadline))).scalar_one()
    assert prazo.astimezone(BRT) == _brt(2026, 11, 30, 23, 59, 59)  # o de antes


@pytest.mark.asyncio
async def test_varredura_com_agenda_guardada_velha_nao_passa_do_sla_do_ml(
    db: AsyncSession, monkeypatch
):
    """A leitura da agenda falhando (vale a última boa, 16:00) e o ML já cobrando 13:00 no SLA do
    envio liberado: o prazo é 13:00 (o do ML), sem a dica da agenda (a hora não é a dela)."""
    fake = _FakeMLConta(ENVIO_310351, agenda=RuntimeError("503"))
    integ = await _loja_ml(db, monkeypatch, fake)
    await _guarda_agenda(integ, MARQUEZINI_16H, datetime.now(UTC) - timedelta(days=1))
    summary = await check.run_check_marketplace_shipped_orders()
    assert summary["errors"] == 0 and summary["deadlines_updated"] == 1
    db.expire_all()
    prazo = (
        await db.execute(
            select(BlingOrder.marketplace_ship_deadline).where(BlingOrder.numero == "310351")
        )
    ).scalar_one()
    assert prazo.astimezone(BRT) == _brt(2026, 11, 30, 13, 0)
    assert await ag.dicas_dos_prazos(db, {27501361193: prazo}) == {}

    # Envio ainda "buffered" (o SLA diz só o dia, 23:59): aí vale a hora da agenda guardada.
    check._ml_sla_cache.clear()
    fake.envio = ENVIO_311420
    fake.pedido = PEDIDO_311420
    fake.sla = "2026-12-02T23:59:59-03:00"
    await check.run_check_marketplace_shipped_orders()
    db.expire_all()
    prazo = (await db.execute(select(BlingOrder.marketplace_ship_deadline))).scalar_one()
    assert prazo.astimezone(BRT) == _brt(2026, 12, 2, 16, 0)
    assert await ag.dicas_dos_prazos(db, {27501361193: prazo}) == {
        27501361193: {"vendido_ate": "08:00", "envie_ate": "16:00"}
    }


@pytest.mark.asyncio
async def test_varredura_com_sla_fora_e_memoria_vazia_usa_o_sla_gravado(
    db: AsyncSession, monkeypatch
):
    """Depois de um deploy (memória do /sla vazia) com o /sla dando 503: o piso é o último SLA
    gravado em `ml_prazo_agenda`; o prazo bom (handling, qua 02/12 16:00) não vira seg 30/11."""
    envio = {
        "status": "ready_to_ship", "substatus": "invoice_pending", "logistic_type": "xd_drop_off",
        "status_history": {"date_ready_to_ship": "2026-11-29T15:00:03.000-03:00"},
        "shipping_option": {"buffering": {"date": None}},
    }
    fake = _FakeMLConta(envio, agenda=ATLAS, sla="2026-12-02T16:00:00-03:00")
    integ = await _loja_ml(db, monkeypatch, fake)
    await _guarda_agenda(integ, ATLAS)
    await check.run_check_marketplace_shipped_orders()
    db.expire_all()
    bom = (await db.execute(select(BlingOrder.marketplace_ship_deadline))).scalar_one()
    assert bom.astimezone(BRT) == _brt(2026, 12, 2, 16, 0)
    # Deploy: a memória zera; o /sla cai.
    check._ml_sla_cache.clear()
    fake.sla = RuntimeError("503")
    summary = await check.run_check_marketplace_shipped_orders()
    assert summary["deadlines_updated"] == 0
    db.expire_all()
    prazo = (await db.execute(select(BlingOrder.marketplace_ship_deadline))).scalar_one()
    assert prazo == bom
    # Sem nem o gravado: o prazo do banco não muda.
    await db.execute(update(MlPrazoAgenda).values(prazo_sla=None))
    await db.commit()
    check._ml_sla_cache.clear()
    check._ml_sla_falha.clear()
    await check.run_check_marketplace_shipped_orders()
    db.expire_all()
    assert (await db.execute(select(BlingOrder.marketplace_ship_deadline))).scalar_one() == bom


@pytest.mark.asyncio
async def test_varredura_sem_agenda_e_sem_prazo_grava_o_sla_como_antes(
    db: AsyncSession, monkeypatch
):
    fake = _FakeMLConta(ENVIO_310351, agenda=None, sla="2026-12-04T23:59:59-03:00")
    await _loja_ml(db, monkeypatch, fake)
    await db.execute(update(BlingOrder).values(marketplace_ship_deadline=None))
    await db.commit()
    summary = await check.run_check_marketplace_shipped_orders()
    assert summary["deadlines_updated"] == 1 and "prazos_agenda" not in summary
    db.expire_all()
    prazo = (await db.execute(select(BlingOrder.marketplace_ship_deadline))).scalar_one()
    assert prazo.astimezone(BRT) == _brt(2026, 12, 4, 23, 59, 59)  # data futura: como veio
    assert (await db.execute(select(MlPrazoAgenda))).first() is None


# ─── 6. os consumidores do prazo ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_aba_pedidos_manda_a_dica_da_agenda(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None]
):
    admin = User(
        open_id=f"email:agp-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"agp-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
        permissions={"controle_estoque": {"view": True, "edit": False, "delete": False}},
    )
    db.add(admin)
    hoje = datetime.now(BRT).date()
    prazo = datetime.combine(hoje, time(13), tzinfo=BRT)
    for bid in (801, 802, 803):
        db.add(
            BlingOrder(
                bling_id=bid, numero=str(bid), item_codigo="a001.ci", item_index=0,
                situacao="21", em_andamento_data=hoje, marketplace_ship_deadline=prazo,
            )
        )
    db.add(
        MlPrazoAgenda(
            bling_id=801, logistic_type="xd_drop_off", referencia=prazo,
            referencia_campo="pronto_para_envio", prazo=prazo,
            vendido_ate=time(8), envie_ate=time(13),
        )
    )
    # 804: previsão (Em aberto, sem etiqueta) com o "envie até" de AMANHÃ: entra na janela
    # hoje/amanhã da aba pelo prazo novo, com a dica.
    amanha = prazo + timedelta(days=1)
    db.add(
        BlingOrder(
            bling_id=804, numero="804", item_codigo="a001.ci", item_index=0,
            situacao="6", marketplace_ship_deadline=amanha,
        )
    )
    db.add(
        MlPrazoAgenda(
            bling_id=804, logistic_type="xd_drop_off", referencia=prazo,
            referencia_campo="liberacao_etiqueta", prazo=amanha,
            vendido_ate=time(8), envie_ate=time(13),
        )
    )
    # 802: a linha da agenda é de um prazo que não é mais o do pedido → sem dica.
    db.add(
        MlPrazoAgenda(
            bling_id=802, logistic_type="xd_drop_off", referencia=prazo,
            referencia_campo="pronto_para_envio", prazo=prazo + timedelta(days=1),
            vendido_ate=time(8), envie_ate=time(13),
        )
    )
    await db.commit()
    auth_as(admin)
    r = await client.get(f"/api/estoque/pedidos?data_inicio={hoje}&data_fim={hoje}")
    assert r.status_code == 200, r.text
    por = {p["pedido_bling"]: p for p in r.json()["data"]}
    assert por["801"]["ship_deadline_agenda"] == {"vendido_ate": "08:00", "envie_ate": "13:00"}
    assert por["802"]["ship_deadline_agenda"] is None
    assert por["803"]["ship_deadline_agenda"] is None
    assert por["804"]["status"] == "previsao"
    assert por["804"]["ship_deadline_agenda"] == {"vendido_ate": "08:00", "envie_ate": "13:00"}
    assert datetime.fromisoformat(por["801"]["ship_deadline"]) == prazo


@pytest.mark.asyncio
async def test_aba_pedidos_sem_dica_quando_o_teto_do_sla_deu_outra_hora_e_sem_a_tabela(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None]
):
    """A dica só aparece quando a hora do prazo é o "envie até" da agenda; e a dica é só texto:
    sem a tabela (a 0536 que não subiu no deploy) a aba Pedidos responde, sem dica."""
    from sqlalchemy import text

    admin = User(
        open_id=f"email:agq-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"agq-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
        permissions={"controle_estoque": {"view": True, "edit": False, "delete": False}},
    )
    db.add(admin)
    hoje = datetime.now(BRT).date()
    prazo = datetime.combine(hoje, time(13), tzinfo=BRT)  # o SLA do ML (teto)
    db.add(
        BlingOrder(
            bling_id=811, numero="811", item_codigo="a001.ci", item_index=0,
            situacao="21", em_andamento_data=hoje, marketplace_ship_deadline=prazo,
        )
    )
    db.add(
        MlPrazoAgenda(
            bling_id=811, logistic_type="xd_drop_off", referencia=prazo,
            referencia_campo="pronto_para_envio", prazo=prazo,
            vendido_ate=time(8), envie_ate=time(16),  # a agenda guardada dizia 16:00
        )
    )
    await db.commit()
    auth_as(admin)
    url = f"/api/estoque/pedidos?data_inicio={hoje}&data_fim={hoje}"
    r = await client.get(url)
    assert r.status_code == 200, r.text
    (linha,) = [p for p in r.json()["data"] if p["pedido_bling"] == "811"]
    assert linha["ship_deadline_agenda"] is None
    assert datetime.fromisoformat(linha["ship_deadline"]) == prazo

    await db.execute(text("ALTER TABLE ml_prazo_agenda RENAME TO ml_prazo_agenda_fora"))
    await db.commit()
    try:
        r = await client.get(url)
        assert r.status_code == 200, r.text
        (linha,) = [p for p in r.json()["data"] if p["pedido_bling"] == "811"]
        assert linha["ship_deadline_agenda"] is None
        assert datetime.fromisoformat(linha["ship_deadline"]) == prazo
    finally:
        await db.rollback()
        await db.execute(text("ALTER TABLE ml_prazo_agenda_fora RENAME TO ml_prazo_agenda"))
        await db.commit()


def test_chamado_de_atraso_com_o_prazo_da_agenda():
    """atraso = postagem − prazo. Com o 23:59 + 1 dia, postar na manhã seguinte era "no prazo";
    com o "envie até" 13:00, é atraso de verdade (o que o ML mede)."""
    prazo = _brt(2026, 11, 30, 13, 0)
    hoje = _brt(2026, 11, 30, 18, 0)
    assert chamados_atraso.classificar(
        corte=prazo, postagem=_brt(2026, 11, 30, 13, 40), etiqueta_gerada=True, hoje=hoje
    )[0] == "fila"
    assert chamados_atraso.classificar(
        corte=prazo, postagem=_brt(2026, 11, 30, 16, 0), etiqueta_gerada=True, hoje=hoje
    )[0] == "energia"
    assert chamados_atraso.classificar(
        corte=prazo, postagem=_brt(2026, 12, 1, 9, 0), etiqueta_gerada=True, hoje=hoje
    )[0] == "dia_seguinte"
    antigo = _brt(2026, 12, 1, 23, 59, 59)  # o que o banco tinha (30/11 23:59 + 1 dia)
    assert chamados_atraso.classificar(
        corte=antigo, postagem=_brt(2026, 12, 1, 9, 0), etiqueta_gerada=True, hoje=hoje
    )[0] == "no_prazo"
    # Não postado, SEM etiqueta, prazo HOJE 13:00 (ainda às 09:00): a regra do dono "corte hoje
    # sem etiqueta = problema para emitir etiqueta" (marcado) passa a valer para o ML de agência
    # — como já valia para a coleta do ML e para a Shopee. Antes (23:59 + 1 dia) era "corte
    # futuro". Com etiqueta: "etiqueta_gerada", desmarcado.
    cedo = _brt(2026, 11, 30, 9, 0)
    assert chamados_atraso.classificar(
        corte=prazo, postagem=None, etiqueta_gerada=False, hoje=cedo
    )[:2] == ("etiqueta", True)
    assert chamados_atraso.classificar(
        corte=antigo, postagem=None, etiqueta_gerada=False, hoje=cedo
    )[:2] == ("corte_futuro", False)
    assert chamados_atraso.classificar(
        corte=prazo, postagem=None, etiqueta_gerada=True, hoje=cedo
    )[:2] == ("etiqueta_gerada", False)


@pytest.mark.asyncio
async def test_leitura_do_dia_passa_por_todas_as_contas_ativas(db: AsyncSession, monkeypatch):
    marq = await _conta(db, " marquezini")
    atlas = await _conta(db, "atlas")
    quebrada = await _conta(db, "kfa")
    arquivada = await _conta(db, "aguiar")
    await db.execute(
        update(Integration)
        .where(Integration.id == arquivada.id)
        .values(archived_at=datetime.now(UTC))
    )
    await db.commit()
    clientes = {
        marq.id: _FakeAgendaML({"xd_drop_off": MARQUEZINI, "drop_off": None}),
        atlas.id: _FakeAgendaML({"xd_drop_off": ATLAS, "drop_off": None}),
        quebrada.id: _FakeAgendaML({"xd_drop_off": RuntimeError("401"), "drop_off": None}),
    }

    async def _cliente(integ):
        if integ.id not in clientes:
            raise AssertionError(f"conta arquivada não é lida: {integ.name}")
        return clientes[integ.id]

    monkeypatch.setattr(ag, "_cliente_da_conta", _cliente)
    resumo = await ag.run_ler_agendas()
    assert resumo == {"contas": 3, "lidas": 2, "mudaram": 0, "sem_agenda": 3, "falhas": 1}
    assert len(await _linhas(db, marq)) == 7 and len(await _linhas(db, atlas)) == 7
    assert await _linhas(db, quebrada) == []
    # No dia seguinte o ML mudou a agenda da atlas: conta como mudança e avisa.
    clientes[atlas.id] = _FakeAgendaML({"xd_drop_off": MARQUEZINI, "drop_off": None})
    ag._espera.clear()
    resumo = await ag.run_ler_agendas()
    assert resumo["mudaram"] == 1
    db.expire_all()
    (alerta,) = (await db.execute(select(Alert))).scalars().all()
    assert alerta.message == (
        "ML atlas: a agenda de envio mudou — seg a sex: vendido até 13:30→08:00, "
        "envie até 16:00→13:00"
    )


# ─── 7. o aviso de agenda sem leitura ────────────────────────────────────────


def _clientes_fixos(monkeypatch, clientes: dict[uuid.UUID, Any]) -> None:
    """`_cliente_da_conta` → o dublê da conta (exceção = credencial quebrada: nem cliente)."""

    async def _cliente(integ):
        c = clientes[integ.id]
        if isinstance(c, BaseException):
            raise c
        return c

    monkeypatch.setattr(ag, "_cliente_da_conta", _cliente)


async def _avisos_sem_leitura(db: AsyncSession) -> list[Alert]:
    db.expire_all()
    return list(
        (
            await db.execute(
                select(Alert)
                .where(Alert.dedupe_key.like("ml_agenda_sem_leitura:%"))
                .order_by(Alert.created_at, Alert.conta)
            )
        ).scalars().all()
    )


_T0 = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)  # 30/11 09:00 em Brasília
_MSG_MARQUEZINI = (
    "O DaVinci não consegue ler a agenda de envio da conta marquezini no Mercado Livre desde "
    "30/11 09:00. O prazo dos pedidos segue a última agenda lida (seg a sex: vendido até 08:00 "
    "→ envie até 13:00). Confira a credencial da conta em Integrações."
)


def test_resumo_curto_da_agenda_guardada():
    assert ag.resumo_agenda(_agenda(MARQUEZINI)) == "seg a sex: vendido até 08:00 → envie até 13:00"
    assert ag.resumo_agenda(_agenda(KFA)) == (
        "seg, qui e sex: vendido até 08:00 → envie até 13:00; "
        "ter e qua: vendido até 10:00 → envie até 13:00"
    )
    assert ag.resumo_agenda(_agenda(_resposta({}))) == "sem dia de envio"
    g = ag.AgendaGuardada(_agenda(ATLAS), _T0, _T0)
    assert "(drop_off — seg a sex: vendido até 13:30 → envie até 16:00)" in ag.texto_sem_leitura(
        "x", "drop_off", g
    )


@pytest.mark.asyncio
async def test_avisa_agenda_sem_leitura_com_25h_e_nao_com_23h(db: AsyncSession, monkeypatch):
    integ = await _conta(db)
    await _guarda_agenda(integ, MARQUEZINI, agora=_T0)
    # O caso de produção: o tipo da conta dá 401 (credencial) e o `drop_off` dá 404.
    _clientes_fixos(
        monkeypatch,
        {integ.id: _FakeAgendaML({"xd_drop_off": RuntimeError("401"), "drop_off": None})},
    )
    # 23 h sem leitura: ainda não avisa.
    resumo = await ag.run_ler_agendas(agora=_T0 + timedelta(hours=23))
    assert resumo == {"contas": 1, "lidas": 0, "mudaram": 0, "sem_agenda": 1, "falhas": 1}
    assert await _avisos_sem_leitura(db) == []
    # 25 h: avisa, no escopo do aviso de mudança.
    ag._espera.clear()
    resumo = await ag.run_ler_agendas(agora=_T0 + timedelta(hours=25))
    assert resumo == {"contas": 1, "lidas": 0, "mudaram": 0, "sem_agenda": 1, "falhas": 1}
    (a,) = await _avisos_sem_leitura(db)
    assert a.title == "ML marquezini: agenda de envio sem leitura"
    assert a.message == _MSG_MARQUEZINI
    assert (a.escopo, a.integration_id, a.plataforma, a.conta) == (
        "equipe", integ.id, "ml", "marquezini"
    )
    assert a.severity.value == "warning"
    # A agenda guardada segue valendo para o robô (o aviso não mexe nela).
    assert await ag.agendas_para_o_robo(integ.id) == {"xd_drop_off": _agenda(MARQUEZINI)}


@pytest.mark.asyncio
async def test_aviso_sem_leitura_um_por_conta_e_por_dia_de_brasilia(
    db: AsyncSession, monkeypatch
):
    integ = await _conta(db)
    outra = await _conta(db, "atlas")
    await _guarda_agenda(integ, MARQUEZINI, agora=_T0)
    await _guarda_agenda(outra, ATLAS, agora=_T0)
    _clientes_fixos(
        monkeypatch, {integ.id: RuntimeError("invalid_grant"), outra.id: RuntimeError("401")}
    )
    for agora in (
        _T0 + timedelta(hours=25),  # 01/12 10:00 em Brasília
        _T0 + timedelta(hours=30),  # 01/12 15:00
        datetime(2026, 12, 2, 1, 0, tzinfo=UTC),  # 01/12 22:00 (em UTC já é 02/12)
    ):
        await ag.run_ler_agendas(agora=agora)
    avisos = await _avisos_sem_leitura(db)
    assert sorted(a.conta for a in avisos) == ["atlas", "marquezini"]  # um por conta
    # Passou da meia-noite em Brasília: avisa de novo.
    await ag.run_ler_agendas(agora=datetime(2026, 12, 2, 3, 30, tzinfo=UTC))  # 02/12 00:30
    avisos = await _avisos_sem_leitura(db)
    assert sorted(a.conta for a in avisos) == ["atlas", "atlas", "marquezini", "marquezini"]
    assert {a.message for a in avisos if a.conta == "marquezini"} == {_MSG_MARQUEZINI}

    # A credencial voltou: a leitura grava e o aviso para (mesmo no dia seguinte).
    _clientes_fixos(
        monkeypatch,
        {
            integ.id: _FakeAgendaML({"xd_drop_off": MARQUEZINI, "drop_off": None}),
            outra.id: _FakeAgendaML({"xd_drop_off": ATLAS, "drop_off": None}),
        },
    )
    ag._espera.clear()
    resumo = await ag.run_ler_agendas(agora=datetime(2026, 12, 3, 13, 0, tzinfo=UTC))
    assert resumo["lidas"] == 2
    assert len(await _avisos_sem_leitura(db)) == 4


@pytest.mark.asyncio
async def test_sem_aviso_para_conta_sem_agenda_guardada_ou_que_da_404(
    db: AsyncSession, monkeypatch
):
    nunca_lida = await _conta(db, "kfa")
    sem_tipo = await _conta(db, "forpaper")
    # A forpaper tinha agenda guardada, mas o ML passou a responder 404 (não tem mais o tipo).
    await _guarda_agenda(sem_tipo, FORPAPER, agora=_T0)
    cli_404 = _FakeAgendaML({"xd_drop_off": None, "drop_off": None})
    _clientes_fixos(
        monkeypatch, {nunca_lida.id: RuntimeError("invalid_grant"), sem_tipo.id: cli_404}
    )
    resumo = await ag.run_ler_agendas(agora=_T0 + timedelta(days=3))
    assert resumo == {"contas": 2, "lidas": 0, "mudaram": 0, "sem_agenda": 2, "falhas": 1}
    assert await _avisos_sem_leitura(db) == []
    # Nas leituras seguintes o 404 fica em espera (não pergunta de novo tão cedo) e continua
    # sem aviso.
    await ag.run_ler_agendas(agora=_T0 + timedelta(days=4))
    assert cli_404.chamadas == ["xd_drop_off", "drop_off"]
    assert await _avisos_sem_leitura(db) == []

    # O tipo voltou (leitura boa): sai do 404 e, se parar de ler de novo, avisa.
    ag._espera.clear()
    _clientes_fixos(
        monkeypatch,
        {
            nunca_lida.id: RuntimeError("invalid_grant"),
            sem_tipo.id: _FakeAgendaML({"xd_drop_off": FORPAPER, "drop_off": None}),
        },
    )
    await ag.run_ler_agendas(agora=_T0 + timedelta(days=5))
    _clientes_fixos(
        monkeypatch,
        {nunca_lida.id: RuntimeError("invalid_grant"), sem_tipo.id: RuntimeError("401")},
    )
    await ag.run_ler_agendas(agora=_T0 + timedelta(days=6, hours=1))
    (a,) = await _avisos_sem_leitura(db)
    assert a.conta == "forpaper"


@pytest.mark.asyncio
async def test_aviso_sem_leitura_que_falha_nao_derruba_a_leitura(db: AsyncSession, monkeypatch):
    from app.services import alerts as alerts_mod

    parada = await _conta(db)
    outra_parada = await _conta(db, "kfa")
    viva = await _conta(db, "atlas")
    await _guarda_agenda(parada, MARQUEZINI, agora=_T0)
    await _guarda_agenda(outra_parada, KFA, agora=_T0)
    _clientes_fixos(
        monkeypatch,
        {
            parada.id: RuntimeError("401"),
            outra_parada.id: RuntimeError("401"),
            viva.id: _FakeAgendaML({"xd_drop_off": ATLAS, "drop_off": None}),
        },
    )
    original = alerts_mod.emit_alert

    async def _emit(*a, **k):
        if k.get("conta") == "marquezini":
            raise RuntimeError("sino fora do ar")
        return await original(*a, **k)

    monkeypatch.setattr(alerts_mod, "emit_alert", _emit)
    agora = _T0 + timedelta(hours=25)
    resumo = await ag.run_ler_agendas(agora=agora)
    assert resumo == {"contas": 3, "lidas": 1, "mudaram": 0, "sem_agenda": 1, "falhas": 2}
    # A leitura da conta que responde ficou gravada.
    assert {r.lida_em for r in await _linhas(db, viva)} == {agora}
    # O aviso que falhou não leva os outros junto.
    (a,) = await _avisos_sem_leitura(db)
    assert a.conta == "kfa"
    assert a.message == (
        "O DaVinci não consegue ler a agenda de envio da conta kfa no Mercado Livre desde "
        "30/11 09:00. O prazo dos pedidos segue a última agenda lida (seg, qui e sex: vendido "
        "até 08:00 → envie até 13:00; ter e qua: vendido até 10:00 → envie até 13:00). "
        "Confira a credencial da conta em Integrações."
    )
    # O sino voltou: a próxima leitura avisa o que faltou (e não repete o que já foi).
    monkeypatch.setattr(alerts_mod, "emit_alert", original)
    await ag.run_ler_agendas(agora=agora + timedelta(minutes=15))
    assert sorted(a.conta for a in await _avisos_sem_leitura(db)) == ["kfa", "marquezini"]

    # Nem o banco fora na hora do aviso derruba a leitura.
    async def _carregar_quebrado(*a, **k):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(ag, "carregar", _carregar_quebrado)
    ag._espera.clear()
    resumo = await ag.run_ler_agendas(agora=agora + timedelta(days=1))
    # (a gravação da conta viva também usa o banco: vira falha dela, sem levantar)
    assert resumo == {"contas": 3, "lidas": 0, "mudaram": 0, "sem_agenda": 1, "falhas": 3}
