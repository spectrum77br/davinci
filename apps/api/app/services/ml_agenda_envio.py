"""Agenda de envio das contas do Mercado Livre e o prazo real do pedido de agência.

O PROBLEMA (dono, 30/11/2026). No Controle de estoque › Pedidos o "envio dd/mm hh:mm" dos
pedidos ML de agência (`xd_drop_off`) mostrava 23:59. O shipment check guardava o
`/shipments/{id}/sla expected_date` UMA vez só (quando ainda NULL) e somava +1 dia
(`_ml_corte_agencia`). Na primeira leitura o envio quase sempre está "pending/buffered" e o
SLA diz só o DIA (23:59); quando o ML libera a etiqueta ele passa a dar a hora de verdade
(30/11: "2026-11-30T13:00:00-03:00"), mas o banco já tinha o 23:59 e nunca regravava. A equipe
seguia esse horário e postava atrasada.

O HORÁRIO CERTO é a agenda da conta no ML ("Meus horários máximos de envios nas agências":
"13:00h — Envie o que tiver vendido até as 08:00h"):

    GET /users/{seller_id}/shipping/schedule/{logistic_type}
    → schedule.{monday..sunday} = {work, detail: [{cutoff, from, logistic_type, ...}]}

`cutoff` = "vendido até"; `from` = "ENVIE ATÉ" (hora máxima de postar na agência). Lida em
produção em 30/11 (xd_drop_off, seg–sex; sáb/dom sem trabalho): marquezini 08:00→13:00,
forpaper 09:00→13:00, atlas e fiore 13:30→16:00, Poofy 10:30→13:00, kfa 08:00→13:00 (seg,
qui, sex) e 10:00→13:00 (ter, qua). `drop_off`, `cross_docking` e `self_service` dão 404 nas
seis contas ativas (as contas arquivadas usavam `drop_off`, a agência dos Correios).

LEITURA: todo dia (`run_ler_agendas`, worker de marketplace) e quando o robô de envio precisa
(`agendas_para_o_robo`, cache de `TTL_ROBO`). Guarda por conta, tipo e dia da semana em
`ml_agenda_envio`. Falha ao ler = vale a última agenda boa; nada aqui derruba o robô de envio.
Agenda que MUDOU = aviso no sino (escopo da equipe da loja: administradores e a logística),
um por conta + mudança.

PRAZO DO PEDIDO (`prazo_do_pedido`): vale o momento em que o ML passou a contar o pedido:

  1. `shipping_option.buffering.date` — o ML segurou a etiqueta ("buffered") até esse dia; é
     nesse dia que ele espera o envio (os 5 pedidos da marquezini de 24–27/11 foram liberados
     em 29/11 20:30 com buffering 30/11 e SLA 30/11 13:00);
  2. `status_history.date_ready_to_ship` — quando o envio ficou pronto (no pedido comum é o
     próprio instante do pagamento: forpaper 311188, vendido 28/11 22:48, pronto 22:48);
  3. `payments[].date_approved` (o último pagamento aprovado);
  4. `date_closed` / `date_created` do pedido.

Até o "vendido até" de um dia de trabalho → sai nesse dia até o "envie até"; depois do corte ou
em dia sem trabalho → no PRÓXIMO dia de trabalho até o "envie até" dele. Nunca antes do DIA que
o próprio ML dá no SLA (piso): produto com prazo de fabricação/handling ou promessa de entrega
folgada sai depois (atlas 311309: vendido domingo, handling 48 h, SLA quarta 16:00; kfa
311455: vendido seg 12:36, SLA quinta 13:00). Sem agenda conhecida para o tipo, fica como
antes (SLA + regra de agência). Flex (`self_service`) e coleta (`cross_docking`) não passam
por aqui.
"""

from __future__ import annotations

import hashlib
import time as _relogio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as _db
from app.models import (
    AlertSeverity,
    AlertType,
    Integration,
    IntegrationPlatform,
    MlAgendaEnvio,
    MlPrazoAgenda,
)

logger = structlog.get_logger()

BRT = ZoneInfo("America/Sao_Paulo")

# Os tipos de logística de AGÊNCIA (o vendedor leva o pacote): `xd_drop_off` = agência do
# Mercado Livre (as seis contas ativas em 30/11), `drop_off` = agência dos Correios (as contas
# arquivadas). Coleta (`cross_docking`) e Flex (`self_service`) já têm hora real no SLA.
TIPOS_AGENCIA: tuple[str, ...] = ("xd_drop_off", "drop_off")
# Índice = `date.weekday()` (0 = segunda).
DIAS_ML: tuple[str, ...] = (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
)
DIAS_PT: tuple[str, ...] = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")

# O robô de envio relê a agenda da conta quando a guardada tem mais que isto.
TTL_ROBO = timedelta(minutes=30)
# 404 ("a conta não tem esse tipo"): não pergunta de novo tão cedo. Falha: espera um pouco.
ESPERA_SEM_AGENDA_S = 6 * 3600
ESPERA_FALHA_S = 5 * 60

# (integration_id, tipo) → relógio monotônico até quando não perguntar ao ML de novo.
_espera: dict[tuple[UUID, str], float] = {}

CAMPO_LIBERACAO = "liberacao_etiqueta"
CAMPO_PRONTO = "pronto_para_envio"
CAMPO_PAGAMENTO = "pagamento"
CAMPO_VENDA = "venda"


@dataclass(frozen=True)
class DiaAgenda:
    """Um dia da agenda. Dia sem trabalho não tem horários."""

    trabalha: bool
    vendido_ate: time | None = None
    envie_ate: time | None = None


# 7 dias, índice = weekday (0 = segunda).
Agenda = tuple[DiaAgenda, ...]


@dataclass(frozen=True)
class PrazoAgenda:
    """O prazo de um pedido de agência calculado pela agenda (e de onde ele saiu)."""

    prazo: datetime  # UTC
    logistic_type: str
    referencia: datetime
    referencia_campo: str
    prazo_sla: datetime | None
    vendido_ate: time
    envie_ate: time


# ─── a agenda do ML ────────────────────────────────────────────────────────────


def _hora(v: Any) -> time | None:
    """'08:00' → time(8, 0). Vazio ou lixo → None."""
    s = str(v or "").strip()
    if not s:
        return None
    try:
        partes = s.split(":")
        h, m = int(partes[0]), int(partes[1]) if len(partes) > 1 else 0
        return time(h, m)
    except (TypeError, ValueError, IndexError):
        return None


def interpretar(corpo: Mapping[str, Any] | None, tipo: str) -> Agenda | None:
    """A resposta do `/users/{id}/shipping/schedule/{tipo}` → 7 dias. None = resposta que não
    dá para usar (sem `schedule`, ou dia de trabalho sem "vendido até"/"envie até")."""
    if not isinstance(corpo, Mapping):
        return None
    agenda = corpo.get("schedule")
    if not isinstance(agenda, Mapping):
        return None
    dias: list[DiaAgenda] = []
    for nome in DIAS_ML:
        d = agenda.get(nome)
        if not isinstance(d, Mapping) or not d.get("work"):
            dias.append(DiaAgenda(False))
            continue
        janelas = []
        for x in d.get("detail") or []:
            if not isinstance(x, Mapping):
                continue
            lt = str(x.get("logistic_type") or "").strip().lower()
            if lt and lt != tipo:
                continue
            corte, envie = _hora(x.get("cutoff")), _hora(x.get("from"))
            if corte is not None and envie is not None:
                janelas.append((corte, envie))
        if not janelas:
            logger.warning("ml_agenda_dia_sem_horario", tipo=tipo, dia=nome)
            return None
        if len(janelas) > 1:
            # Hoje (30/11) nenhuma conta tem duas janelas no dia. Se vier, vale a do corte
            # mais cedo (o prazo mais curto: ninguém posta atrasado por causa disto).
            logger.warning("ml_agenda_varias_janelas", tipo=tipo, dia=nome, janelas=len(janelas))
        corte, envie = min(janelas)
        dias.append(DiaAgenda(True, corte, envie))
    return tuple(dias)


def assinatura(agenda: Agenda) -> str:
    """Texto curto e estável da agenda (chave do aviso)."""
    return "|".join(
        f"{i}:{int(d.trabalha)}:{_hm(d.vendido_ate)}:{_hm(d.envie_ate)}"
        for i, d in enumerate(agenda)
    )


def _hm(t: time | None) -> str:
    return t.strftime("%H:%M") if t is not None else "—"


# ─── o prazo ───────────────────────────────────────────────────────────────────


def proximo_dia_de_trabalho(agenda: Agenda, a_partir: date) -> date | None:
    """O primeiro dia de trabalho a partir de `a_partir` (inclusive). None = a agenda não tem
    dia de trabalho nenhum."""
    for i in range(7):
        d = a_partir + timedelta(days=i)
        if agenda[d.weekday()].trabalha:
            return d
    return None


def calcular_prazo(
    agenda: Agenda, referencia: datetime, *, piso: date | None = None
) -> tuple[datetime, DiaAgenda] | None:
    """O prazo (UTC) e o dia da agenda que valeu.

    Até o "vendido até" (minuto incluído: 08:00 em ponto ainda é do dia) de um dia de trabalho
    → nesse dia, até o "envie até"; depois do corte ou em dia sem trabalho → no próximo dia de
    trabalho, até o "envie até" dele. `piso` = o dia (BRT) que o ML dá no SLA: o prazo nunca
    fica antes dele (vai para o primeiro dia de trabalho a partir do piso)."""
    if len(agenda) != 7:
        return None
    ref = referencia.astimezone(BRT)
    dia = ref.date()
    hoje = agenda[dia.weekday()]
    no_dia = (
        hoje.trabalha
        and hoje.vendido_ate is not None
        and (ref.hour, ref.minute) <= (hoje.vendido_ate.hour, hoje.vendido_ate.minute)
    )
    alvo = dia if no_dia else proximo_dia_de_trabalho(agenda, dia + timedelta(days=1))
    if alvo is None:
        return None
    if piso is not None and piso > alvo:
        alvo = proximo_dia_de_trabalho(agenda, piso)
        if alvo is None:
            return None
    d = agenda[alvo.weekday()]
    if d.envie_ate is None or d.vendido_ate is None:
        return None
    return datetime.combine(alvo, d.envie_ate, tzinfo=BRT).astimezone(UTC), d


def _iso(v: Any) -> datetime | None:
    if not v:
        return None
    try:
        s = str(v)
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _inicio_do_buffering(v: Any) -> datetime | None:
    """`shipping_option.buffering.date`. O ML manda a DATA à meia-noite
    ("2026-11-30T00:00:00.000Z"): vale o começo desse dia em Brasília. Com hora de verdade,
    vale o instante."""
    dt = _iso(v)
    if dt is None:
        return None
    if (dt.hour, dt.minute, dt.second) == (0, 0, 0):
        return datetime.combine(dt.date(), time(0, 0), tzinfo=BRT)
    return dt


def referencia_do_pedido(
    pedido: Mapping[str, Any] | None, envio: Mapping[str, Any] | None
) -> tuple[datetime, str] | None:
    """O momento em que o ML passou a contar o pedido para o corte da agenda, e o campo."""
    envio = envio if isinstance(envio, Mapping) else {}
    pedido = pedido if isinstance(pedido, Mapping) else {}
    opcao = envio.get("shipping_option")
    buffering = opcao.get("buffering") if isinstance(opcao, Mapping) else None
    inicio = _inicio_do_buffering(
        buffering.get("date") if isinstance(buffering, Mapping) else None
    )
    if inicio is not None:
        return inicio, CAMPO_LIBERACAO
    historico = envio.get("status_history")
    pronto = _iso(historico.get("date_ready_to_ship")) if isinstance(historico, Mapping) else None
    if pronto is not None:
        return pronto, CAMPO_PRONTO
    aprovados = [
        dt
        for p in pedido.get("payments") or []
        if isinstance(p, Mapping) and str(p.get("status") or "").lower() == "approved"
        if (dt := _iso(p.get("date_approved"))) is not None
    ]
    if aprovados:
        return max(aprovados), CAMPO_PAGAMENTO
    for campo in ("date_closed", "date_created"):
        dt = _iso(pedido.get(campo))
        if dt is not None:
            return dt, CAMPO_VENDA
    return None


def prazo_do_pedido(
    agenda: Agenda,
    tipo: str,
    *,
    pedido: Mapping[str, Any] | None,
    envio: Mapping[str, Any] | None,
    prazo_sla: datetime | None,
) -> PrazoAgenda | None:
    """O prazo pela agenda de UM pedido de agência (None = não dá para calcular: fica o de
    antes)."""
    ref = referencia_do_pedido(pedido, envio)
    if ref is None:
        return None
    piso = prazo_sla.astimezone(BRT).date() if prazo_sla is not None else None
    calc = calcular_prazo(agenda, ref[0], piso=piso)
    if calc is None:
        return None
    prazo, dia = calc
    assert dia.vendido_ate is not None and dia.envie_ate is not None  # noqa: S101 — calcular_prazo garante
    return PrazoAgenda(
        prazo=prazo,
        logistic_type=tipo,
        referencia=ref[0].astimezone(UTC),
        referencia_campo=ref[1],
        prazo_sla=prazo_sla,
        vendido_ate=dia.vendido_ate,
        envie_ate=dia.envie_ate,
    )


# ─── o aviso de mudança ────────────────────────────────────────────────────────


def _dias_txt(indices: Iterable[int]) -> str:
    """[0,1,2,3,4] → "seg a sex"; [0,3,4] → "seg, qui e sex"; [5] → "sáb"."""
    blocos: list[list[int]] = []
    for i in sorted(set(indices)):
        if blocos and i == blocos[-1][1] + 1:
            blocos[-1][1] = i
        else:
            blocos.append([i, i])
    partes: list[str] = []
    for a, b in blocos:
        if a == b:
            partes.append(DIAS_PT[a])
        elif b == a + 1:
            partes.extend([DIAS_PT[a], DIAS_PT[b]])
        else:
            partes.append(f"{DIAS_PT[a]} a {DIAS_PT[b]}")
    if len(partes) == 1:
        return partes[0]
    return ", ".join(partes[:-1]) + " e " + partes[-1]


def _seta(a: time | None, b: time | None) -> str:
    return _hm(a) if a == b else f"{_hm(a)}→{_hm(b)}"


def _mudanca_do_dia(a: DiaAgenda, b: DiaAgenda) -> str:
    if a.trabalha and b.trabalha:
        return (
            f"vendido até {_seta(a.vendido_ate, b.vendido_ate)}, "
            f"envie até {_seta(a.envie_ate, b.envie_ate)}"
        )
    if b.trabalha:
        return (
            f"passou a ter envio — vendido até {_hm(b.vendido_ate)}, "
            f"envie até {_hm(b.envie_ate)}"
        )
    return (
        f"deixou de ter envio (era vendido até {_hm(a.vendido_ate)}, "
        f"envie até {_hm(a.envie_ate)})"
    )


def texto_mudanca(conta: str, tipo: str, anterior: Agenda, nova: Agenda) -> str:
    """ "ML marquezini: a agenda de envio mudou — seg a sex: vendido até 08:00, envie até
    16:00→13:00" (dias com a MESMA mudança juntos)."""
    grupos: dict[str, list[int]] = {}
    for i in range(7):
        if anterior[i] != nova[i]:
            grupos.setdefault(_mudanca_do_dia(anterior[i], nova[i]), []).append(i)
    partes = [
        f"{_dias_txt(dias)}: {mudanca}"
        for mudanca, dias in sorted(grupos.items(), key=lambda kv: kv[1][0])
    ]
    rotulo = "" if tipo == "xd_drop_off" else f" ({tipo})"
    return f"ML {conta}: a agenda de envio{rotulo} mudou — " + "; ".join(partes)


def chave_aviso(integration_id: UUID, tipo: str, anterior: Agenda, nova: Agenda) -> str:
    """Um aviso por conta + mudança (a mesma mudança lida duas vezes não repete)."""
    h = hashlib.sha1(  # noqa: S324 — só chave de dedupe
        f"{assinatura(anterior)}>{assinatura(nova)}".encode()
    ).hexdigest()[:16]
    return f"ml_agenda_mudou:{integration_id}:{tipo}:{h}"


def _nome_conta(integration: Integration) -> str:
    return (getattr(integration, "name", None) or "").strip() or str(
        getattr(integration, "id", "")
    )


async def avisar_mudanca(
    session: AsyncSession,
    integration: Integration,
    tipo: str,
    anterior: Agenda,
    nova: Agenda,
) -> bool:
    """Sino da equipe da loja (administradores e quem vê a loja — a logística sem equipe vê
    todas). Num SAVEPOINT: o aviso que falhar não desfaz a agenda gravada."""
    from app.models.alert import ESCOPO_EQUIPE
    from app.services.alerts import emit_alert

    conta = _nome_conta(integration)
    texto = texto_mudanca(conta, tipo, anterior, nova)
    try:
        async with session.begin_nested():
            criado = await emit_alert(
                session,
                type=AlertType.GENERIC,
                severity=AlertSeverity.WARNING,
                title=f"ML {conta}: a agenda de envio mudou"[:300],
                message=texto,
                payload={
                    "origem": "ml_agenda_envio",
                    "logistic_type": tipo,
                    "antes": assinatura(anterior),
                    "depois": assinatura(nova),
                },
                dedupe_key=chave_aviso(integration.id, tipo, anterior, nova),
                escopo=ESCOPO_EQUIPE,
                integration_id=integration.id,
                plataforma="ml",
                conta=conta,
            )
    except Exception as e:  # noqa: BLE001 — o aviso nunca derruba a leitura
        logger.warning("ml_agenda_aviso_falhou", conta=conta, err=type(e).__name__)
        return False
    return criado is not None


# ─── banco ─────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class AgendaGuardada:
    agenda: Agenda
    lida_em: datetime


async def carregar(session: AsyncSession, integration_id: UUID) -> dict[str, AgendaGuardada]:
    """As agendas guardadas da conta, por tipo (só as completas: 7 dias)."""
    rows = (
        await session.execute(
            select(MlAgendaEnvio).where(MlAgendaEnvio.integration_id == integration_id)
        )
    ).scalars().all()
    por_tipo: dict[str, dict[int, MlAgendaEnvio]] = {}
    for r in rows:
        por_tipo.setdefault(r.logistic_type, {})[int(r.dia_semana)] = r
    out: dict[str, AgendaGuardada] = {}
    for tipo, dias in por_tipo.items():
        if set(dias) != set(range(7)):
            continue
        agenda = tuple(
            DiaAgenda(True, dias[i].vendido_ate, dias[i].envie_ate)
            if dias[i].trabalha
            else DiaAgenda(False)
            for i in range(7)
        )
        out[tipo] = AgendaGuardada(agenda, min(d.lida_em for d in dias.values()))
    return out


async def gravar(
    session: AsyncSession, integration_id: UUID, tipo: str, nova: Agenda, agora: datetime
) -> Agenda | None:
    """Grava a agenda lida (a linha igual só ganha o `lida_em`; a que mudou ganha também o
    `mudou_em`). Devolve a agenda que estava guardada antes (None = primeira leitura)."""
    anterior = (await carregar(session, integration_id)).get(tipo)
    valores = [
        {
            "id": uuid4(),
            "integration_id": integration_id,
            "logistic_type": tipo,
            "dia_semana": i,
            "trabalha": d.trabalha,
            "vendido_ate": d.vendido_ate,
            "envie_ate": d.envie_ate,
            "lida_em": agora,
            "mudou_em": agora,
        }
        for i, d in enumerate(nova)
    ]
    stmt = pg_insert(MlAgendaEnvio).values(valores)
    novo = stmt.excluded
    mudou_dia = or_(
        MlAgendaEnvio.trabalha.is_distinct_from(novo.trabalha),
        MlAgendaEnvio.vendido_ate.is_distinct_from(novo.vendido_ate),
        MlAgendaEnvio.envie_ate.is_distinct_from(novo.envie_ate),
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[
            MlAgendaEnvio.integration_id,
            MlAgendaEnvio.logistic_type,
            MlAgendaEnvio.dia_semana,
        ],
        set_={
            "trabalha": novo.trabalha,
            "vendido_ate": novo.vendido_ate,
            "envie_ate": novo.envie_ate,
            "lida_em": novo.lida_em,
            "mudou_em": case((mudou_dia, novo.lida_em), else_=MlAgendaEnvio.mudou_em),
        },
    )
    await session.execute(stmt)
    return anterior.agenda if anterior is not None else None


async def gravar_prazos(
    session: AsyncSession, integration_id: UUID | None, prazos: Mapping[int, PrazoAgenda]
) -> int:
    """Upsert do prazo pela agenda de cada pedido (só o que mudou). Devolve quantas linhas
    mudaram."""
    if not prazos:
        return 0
    valores = [
        {
            "bling_id": int(bid),
            "integration_id": integration_id,
            "logistic_type": p.logistic_type,
            "referencia": p.referencia,
            "referencia_campo": p.referencia_campo,
            "prazo_sla": p.prazo_sla,
            "prazo": p.prazo,
            "vendido_ate": p.vendido_ate,
            "envie_ate": p.envie_ate,
        }
        for bid, p in prazos.items()
    ]
    stmt = pg_insert(MlPrazoAgenda).values(valores)
    novo = stmt.excluded
    campos = (
        "integration_id", "logistic_type", "referencia", "referencia_campo",
        "prazo_sla", "prazo", "vendido_ate", "envie_ate",
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[MlPrazoAgenda.bling_id],
        set_={**{c: getattr(novo, c) for c in campos}, "calculado_em": func.now()},
        where=or_(*(getattr(MlPrazoAgenda, c).is_distinct_from(getattr(novo, c)) for c in campos)),
    )
    res = await session.execute(stmt)
    return res.rowcount or 0


async def dicas_dos_prazos(
    session: AsyncSession, prazos: Mapping[int, datetime | None]
) -> dict[int, dict[str, str]]:
    """{bling_id: {"vendido_ate": "08:00", "envie_ate": "13:00"}} dos pedidos cujo prazo
    gravado SAIU da agenda (o `ml_prazo_agenda.prazo` é o mesmo do pedido). A tela usa na
    dica do "envio dd/mm hh:mm"."""
    ids = [int(b) for b, p in prazos.items() if b and p is not None]
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(
                MlPrazoAgenda.bling_id,
                MlPrazoAgenda.prazo,
                MlPrazoAgenda.vendido_ate,
                MlPrazoAgenda.envie_ate,
            ).where(MlPrazoAgenda.bling_id.in_(ids))
        )
    ).all()
    out: dict[int, dict[str, str]] = {}
    for bid, prazo, vendido, envie in rows:
        if prazos.get(int(bid)) == prazo:
            out[int(bid)] = {"vendido_ate": _hm(vendido), "envie_ate": _hm(envie)}
    return out


# ─── leitura no ML ─────────────────────────────────────────────────────────────


def _esperando(integration_id: UUID, tipo: str) -> bool:
    ate = _espera.get((integration_id, tipo))
    return ate is not None and _relogio.monotonic() < ate


def _esperar(integration_id: UUID, tipo: str, segundos: float) -> None:
    _espera[(integration_id, tipo)] = _relogio.monotonic() + segundos


async def atualizar_conta(
    integration: Integration,
    cliente: Any,
    *,
    tipos: Iterable[str] = TIPOS_AGENCIA,
    agora: datetime | None = None,
) -> dict[str, str]:
    """Lê no ML a agenda da conta para cada tipo e grava (sessão própria, commit na hora).
    Mudou = aviso no sino. Nunca levanta: `{tipo: "ok" | "mudou" | "nova" | "sem_agenda" |
    "invalida" | "falha"}`."""
    agora = agora or datetime.now(UTC)
    out: dict[str, str] = {}
    for tipo in tipos:
        try:
            # Sem wait_for de propósito: cancelar a chamada no meio de uma renovação de token
            # perderia o refresh token novo (o ML troca a cada renovação). O cliente já tem
            # timeout próprio (30 s por tentativa).
            corpo = await cliente.get_shipping_schedule(tipo)
        except Exception as e:  # noqa: BLE001 — falha = vale a última agenda boa
            logger.warning(
                "ml_agenda_leitura_falhou",
                conta=_nome_conta(integration), tipo=tipo, err=type(e).__name__,
            )
            _esperar(integration.id, tipo, ESPERA_FALHA_S)
            out[tipo] = "falha"
            continue
        if corpo is None:
            _esperar(integration.id, tipo, ESPERA_SEM_AGENDA_S)
            out[tipo] = "sem_agenda"
            continue
        nova = interpretar(corpo, tipo)
        if nova is None:
            logger.warning("ml_agenda_invalida", conta=_nome_conta(integration), tipo=tipo)
            _esperar(integration.id, tipo, ESPERA_FALHA_S)
            out[tipo] = "invalida"
            continue
        try:
            async with _db.session_scope() as s:
                anterior = await gravar(s, integration.id, tipo, nova, agora)
                if anterior is not None and anterior != nova:
                    await avisar_mudanca(s, integration, tipo, anterior, nova)
                    out[tipo] = "mudou"
                else:
                    out[tipo] = "nova" if anterior is None else "ok"
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "ml_agenda_gravar_falhou",
                conta=_nome_conta(integration), tipo=tipo, err=type(e).__name__,
            )
            _esperar(integration.id, tipo, ESPERA_FALHA_S)
            out[tipo] = "falha"
            continue
        _espera.pop((integration.id, tipo), None)
        if out[tipo] == "mudou":
            logger.info("ml_agenda_mudou", conta=_nome_conta(integration), tipo=tipo)
    return out


async def agendas_para_o_robo(
    integration: Integration, cliente: Any, *, agora: datetime | None = None
) -> dict[str, Agenda]:
    """As agendas da conta para o robô de envio: a guardada, relida no ML quando tem mais que
    `TTL_ROBO`. Nunca levanta (sem agenda = {} e o robô segue como antes)."""
    agora = agora or datetime.now(UTC)
    try:
        async with _db.session_scope() as s:
            guardadas = await carregar(s, integration.id)
        vencidos = [
            t
            for t in TIPOS_AGENCIA
            if not _esperando(integration.id, t)
            and (t not in guardadas or guardadas[t].lida_em < agora - TTL_ROBO)
        ]
        if vencidos:
            res = await atualizar_conta(integration, cliente, tipos=vencidos, agora=agora)
            if any(v in ("ok", "mudou", "nova") for v in res.values()):
                async with _db.session_scope() as s:
                    guardadas = await carregar(s, integration.id)
        return {t: g.agenda for t, g in guardadas.items()}
    except Exception as e:  # noqa: BLE001 — a agenda nunca derruba o robô de envio
        logger.warning(
            "ml_agenda_robo_falhou", conta=_nome_conta(integration), err=type(e).__name__
        )
        return {}


async def _cliente_da_conta(integration: Integration) -> Any:
    """Cliente do ML com a renovação de token segura (o mesmo do atendimento e do Flex). Os
    testes trocam esta função por dublês."""
    from app.services.atendimento.clientes import cliente_da_integracao

    return await cliente_da_integracao(integration)


async def run_ler_agendas(*, agora: datetime | None = None) -> dict[str, int]:
    """A leitura do dia: todas as contas ML ativas, os tipos de agência. Nunca levanta."""
    resumo = {"contas": 0, "lidas": 0, "mudaram": 0, "sem_agenda": 0, "falhas": 0}
    try:
        async with _db.session_scope() as s:
            contas = list(
                (
                    await s.execute(
                        select(Integration).where(
                            Integration.platform == IntegrationPlatform.ML,
                            Integration.archived_at.is_(None),
                            Integration.status == "active",
                        )
                    )
                ).scalars().all()
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("ml_agenda_diaria_falhou", err=type(e).__name__)
        return resumo
    for integ in contas:
        resumo["contas"] += 1
        try:
            cliente = await _cliente_da_conta(integ)
        except Exception as e:  # noqa: BLE001 — credencial quebrada: segue para a próxima
            logger.warning(
                "ml_agenda_cliente_falhou", conta=_nome_conta(integ), err=type(e).__name__
            )
            resumo["falhas"] += 1
            continue
        for v in (await atualizar_conta(integ, cliente, agora=agora)).values():
            if v in ("ok", "nova"):
                resumo["lidas"] += 1
            elif v == "mudou":
                resumo["lidas"] += 1
                resumo["mudaram"] += 1
            elif v == "sem_agenda":
                resumo["sem_agenda"] += 1
            else:
                resumo["falhas"] += 1
    logger.info("ml_agenda_diaria", **resumo)
    return resumo
