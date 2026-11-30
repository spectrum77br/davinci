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

LEITURA: `run_ler_agendas`, cron próprio do worker de marketplace a cada 15 min (revisão de
30/11: fora da varredura de envio, com limite de `LIMITE_LEITURA_S` por chamada — um ML lento
não segura nem cancela a varredura). O robô de envio só LÊ o banco (`agendas_para_o_robo`).
Guarda por conta, tipo e dia da semana em `ml_agenda_envio`. Falha ao ler = vale a última
agenda boa; nada aqui derruba o robô de envio. Agenda que MUDOU = aviso no sino (escopo
"equipe" da loja: os administradores, quem não tem equipe — a logística e os CDs — e a equipe
de vendas da loja, cujos vendedores têm a permissão Logística), um por conta + mudança; a
agenda nova e o aviso entram juntos (aviso que falha = tenta de novo na próxima leitura).

AGENDA SEM LEITURA (30/11): a "última agenda boa" vale em silêncio — com a credencial quebrada o
prazo dos pedidos seguiria uma agenda que ninguém confere. A cada leitura do cron, a conta ML
ativa (não arquivada) com agenda guardada de agência cuja ÚLTIMA leitura boa (`lida_em`) passou
de `SEM_LEITURA_APOS` (24 h) ganha um aviso no sino, no mesmo escopo do aviso de mudança, um por
conta e por dia (Brasília). Conta sem agenda guardada (nunca lida) e tipo que o ML respondeu 404
na última leitura (a conta não tem esse tipo) não avisam. O aviso que falha nunca derruba a
leitura (a próxima leitura tenta de novo).

PRAZO DO PEDIDO (`prazo_do_pedido`): vale o momento em que o ML passou a contar o pedido:

  1. `shipping_option.buffering.date` — o ML segurou a etiqueta ("buffered") até esse dia; é
     nesse DIA que ele espera o envio (os 5 pedidos da marquezini de 24–27/11 foram liberados
     em 29/11 20:30 com buffering 30/11 e SLA 30/11 13:00). Vale o começo do dia, mesmo se
     vier com hora;
  2. `status_history.date_ready_to_ship` — quando o envio ficou pronto (no pedido comum é o
     próprio instante do pagamento: forpaper 311188, vendido 28/11 22:48, pronto 22:48);
  3. `payments[].date_approved` (o último pagamento aprovado);
  4. `date_closed` / `date_created` do pedido.

Até o "vendido até" de um dia de trabalho → sai nesse dia até o "envie até"; depois do corte ou
em dia sem trabalho → no PRÓXIMO dia de trabalho até o "envie até" dele. Nunca antes do DIA que
o próprio ML dá no SLA (piso): produto com prazo de fabricação/handling ou promessa de entrega
folgada sai depois (atlas 311309: vendido domingo, handling 48 h, SLA quarta 16:00; kfa
311455: vendido seg 12:36, SLA quinta 13:00). E nunca DEPOIS do SLA quando ele já traz a hora
de verdade (teto, revisão de 30/11): o envio liberado (`ready_to_ship`) tem no `/sla` a hora
que o próprio ML cobra (102 de 102 em 30/11) — é por ela que ele marca "delayed". Só o envio
"pending/buffered" vem 23:59 (o dia, sem a hora): é aí que a agenda põe a hora. Assim, agenda
guardada velha, "vendido até" mudado depois da venda, duas janelas no dia ou um momento de
referência diferente do do ML nunca deixam o prazo mais folgado que o do ML. Sem agenda
conhecida para o tipo, fica como antes (SLA + regra de agência). Flex (`self_service`) e
coleta (`cross_docking`) não passam por aqui.
"""

from __future__ import annotations

import asyncio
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

# Cada leitura no ML tem este limite (a leitura é um cron próprio, fora da varredura de envio).
# Seguro cancelar: o cliente vem de `cliente_da_integracao`, que blinda a renovação do token.
LIMITE_LEITURA_S = 20.0
# 404 ("a conta não tem esse tipo"): não pergunta de novo tão cedo. Falha: espera um pouco.
ESPERA_SEM_AGENDA_S = 6 * 3600
ESPERA_FALHA_S = 5 * 60
# Agenda que mudou e cujo aviso não gravou: a mudança inteira (agenda + aviso) volta atrás e a
# próxima leitura tenta de novo. Depois de tantas tentativas, grava sem o aviso (log de erro):
# o sino quebrado não pode prender a agenda velha para sempre.
TENTATIVAS_AVISO = 3

# (integration_id, tipo) → relógio monotônico até quando não perguntar ao ML de novo.
_espera: dict[tuple[UUID, str], float] = {}
# (integration_id, tipo) → avisos de mudança que falharam em seguida.
_falhas_aviso: dict[tuple[UUID, str], int] = {}
# (integration_id, tipo) que o ML respondeu 404 na última leitura: a conta não tem esse tipo e a
# agenda guardada dele (se houver) não conta para o aviso de agenda sem leitura. Sai na próxima
# leitura boa. A memória some no deploy, mas a 1ª leitura depois dele pergunta todos os tipos de
# novo (sem `_espera`) antes de conferir o aviso (com a credencial quebrada não dá para saber o
# 404 — e aí o aviso da conta é justamente o que se quer).
_sem_tipo: set[tuple[UUID, str]] = set()
# A última leitura boa da conta mais velha que isto = aviso no sino (um por conta e por dia).
SEM_LEITURA_APOS = timedelta(hours=24)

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
            # Hoje (30/11) nenhuma conta tem duas janelas no dia. Se vier, guarda a do corte
            # mais cedo: certa para o envio liberado de manhã e para o "buffered" (o dia todo
            # conta da meia-noite). O vendido ENTRE os cortes daria o dia seguinte por ela — é
            # o teto do SLA (`prazo_do_pedido`) que o traz de volta para o mesmo dia: o envio
            # liberado sempre tem no `/sla` a hora que o ML cobra.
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
    ("2026-11-30T00:00:00.000Z"): vale o começo desse dia em Brasília. Com hora também vale o
    DIA (revisão de 30/11): é o dia em que o ML libera a etiqueta e espera o envio; com a hora,
    uma liberação depois do corte empurraria o prazo para o dia seguinte, um dia depois do SLA
    (que no "buffered" diz só o dia). O piso do SLA continua valendo."""
    dt = _iso(v)
    if dt is None:
        return None
    return datetime.combine(dt.date(), time(0, 0), tzinfo=BRT)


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


def sla_tem_hora(prazo_sla: datetime | None) -> bool:
    """O `/sla` traz a HORA que o ML cobra (envio liberado: 13:00, 16:00…)? 23:59 = só o dia
    (envio "pending/buffered")."""
    if prazo_sla is None:
        return False
    h = prazo_sla.astimezone(BRT)
    return (h.hour, h.minute) != (23, 59)


def prazo_do_pedido(
    agenda: Agenda,
    tipo: str,
    *,
    pedido: Mapping[str, Any] | None,
    envio: Mapping[str, Any] | None,
    prazo_sla: datetime | None,
) -> PrazoAgenda | None:
    """O prazo pela agenda de UM pedido de agência (None = não dá para calcular: fica o de
    antes). O dia do SLA é o piso; o SLA com hora (envio liberado) é também o teto."""
    ref = referencia_do_pedido(pedido, envio)
    if ref is None:
        return None
    piso = prazo_sla.astimezone(BRT).date() if prazo_sla is not None else None
    calc = calcular_prazo(agenda, ref[0], piso=piso)
    if calc is None:
        return None
    prazo, dia = calc
    if prazo_sla is not None and sla_tem_hora(prazo_sla) and prazo_sla < prazo:
        # TETO (revisão de 30/11): o ML já deu a hora e ela é ANTES da agenda guardada (agenda
        # velha, "vendido até" mudado depois da venda, duas janelas no dia, referência
        # diferente) — vale a do ML: é por ela que ele marca "delayed".
        prazo = prazo_sla.astimezone(UTC)
        do_sla = agenda[prazo_sla.astimezone(BRT).weekday()]
        if do_sla.trabalha and do_sla.vendido_ate is not None and do_sla.envie_ate is not None:
            dia = do_sla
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


def chave_aviso(
    integration_id: UUID, tipo: str, anterior: Agenda, nova: Agenda, desde: datetime | None
) -> str:
    """Um aviso por conta + mudança. `desde` = o `mudou_em` da agenda ANTERIOR (desde quando ela
    valia): dois leitores que acham a mesma mudança veem o mesmo `desde` (um aviso só); a mesma
    mudança que volta a acontecer depois (A→B, B→A, A→B: a sexta fechada no Natal e de novo no
    Ano-Novo) parte de outro `desde` e avisa de novo (revisão de 30/11)."""
    marco = desde.astimezone(UTC).isoformat() if desde is not None else "-"
    h = hashlib.sha1(  # noqa: S324 — só chave de dedupe
        f"{assinatura(anterior)}>{assinatura(nova)}@{marco}".encode()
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
    anterior: AgendaGuardada,
    nova: Agenda,
) -> bool:
    """Sino da equipe da loja: os administradores, quem não tem equipe (a logística e os CDs
    veem todas as lojas) e a equipe de vendas da loja (os vendedores das equipes têm a
    permissão Logística). Num SAVEPOINT; a falha LEVANTA (quem chama decide: `atualizar_conta`
    desfaz a agenda junto e tenta de novo na próxima leitura). True = aviso novo; False = a
    mesma mudança já avisada (dedupe)."""
    from app.models.alert import ESCOPO_EQUIPE
    from app.services.alerts import emit_alert

    conta = _nome_conta(integration)
    texto = texto_mudanca(conta, tipo, anterior.agenda, nova)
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
                "antes": assinatura(anterior.agenda),
                "depois": assinatura(nova),
            },
            dedupe_key=chave_aviso(
                integration.id, tipo, anterior.agenda, nova, anterior.mudou_em
            ),
            escopo=ESCOPO_EQUIPE,
            integration_id=integration.id,
            plataforma="ml",
            conta=conta,
        )
    return criado is not None


# ─── banco ─────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class AgendaGuardada:
    agenda: Agenda
    lida_em: datetime  # a leitura mais velha entre os 7 dias
    mudou_em: datetime  # a última mudança (desde quando a agenda é esta)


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
        out[tipo] = AgendaGuardada(
            agenda,
            min(d.lida_em for d in dias.values()),
            max(d.mudou_em for d in dias.values()),
        )
    return out


async def gravar(
    session: AsyncSession, integration_id: UUID, tipo: str, nova: Agenda, agora: datetime
) -> AgendaGuardada | None:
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
    return anterior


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


async def slas_gravados(bling_ids: Iterable[int]) -> dict[int, datetime]:
    """O último SLA do ML guardado por pedido (`ml_prazo_agenda.prazo_sla`) — o piso/teto
    quando o `/sla` falha e o cache em memória está vazio (todo deploy). Sessão própria;
    nunca levanta ({} = nada guardado)."""
    ids = sorted({int(b) for b in bling_ids if b})
    if not ids:
        return {}
    try:
        async with _db.session_scope() as s:
            rows = (
                await s.execute(
                    select(MlPrazoAgenda.bling_id, MlPrazoAgenda.prazo_sla).where(
                        MlPrazoAgenda.bling_id.in_(ids), MlPrazoAgenda.prazo_sla.is_not(None)
                    )
                )
            ).all()
    except Exception as e:  # noqa: BLE001 — sem o guardado o robô só não recalcula
        logger.warning("ml_agenda_slas_gravados_falhou", err=type(e).__name__)
        return {}
    return {int(b): p for b, p in rows}


async def dicas_dos_prazos(
    session: AsyncSession, prazos: Mapping[int, datetime | None]
) -> dict[int, dict[str, str]]:
    """{bling_id: {"vendido_ate": "08:00", "envie_ate": "13:00"}} dos pedidos cujo prazo
    gravado SAIU da agenda (o `ml_prazo_agenda.prazo` é o mesmo do pedido e a hora dele é o
    "envie até" do dia — quando o teto do SLA deu outra hora, sem dica). A tela usa na dica
    do "envio dd/mm hh:mm"."""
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
        if prazos.get(int(bid)) != prazo or prazo is None:
            continue
        if _hm(prazo.astimezone(BRT).time()) != _hm(envie):
            continue
        out[int(bid)] = {"vendido_ate": _hm(vendido), "envie_ate": _hm(envie)}
    return out


# ─── leitura no ML ─────────────────────────────────────────────────────────────


def _esperando(integration_id: UUID, tipo: str) -> bool:
    ate = _espera.get((integration_id, tipo))
    return ate is not None and _relogio.monotonic() < ate


def _esperar(integration_id: UUID, tipo: str, segundos: float) -> None:
    _espera[(integration_id, tipo)] = _relogio.monotonic() + segundos


class _AvisoNaoGravouError(Exception):
    """O aviso da mudança falhou: a gravação da agenda volta atrás junto."""


async def atualizar_conta(
    integration: Integration,
    cliente: Any,
    *,
    tipos: Iterable[str] = TIPOS_AGENCIA,
    agora: datetime | None = None,
) -> dict[str, str]:
    """Lê no ML a agenda da conta para cada tipo e grava (sessão própria, commit na hora).
    Mudou = aviso no sino, na MESMA transação: aviso que falha desfaz a agenda nova e a próxima
    leitura tenta os dois de novo (depois de `TENTATIVAS_AVISO`, grava sem o aviso). Cada
    chamada ao ML tem `LIMITE_LEITURA_S`. Nunca levanta: `{tipo: "ok" | "mudou" | "nova" |
    "sem_agenda" | "invalida" | "falha" | "falha_aviso" | "mudou_sem_aviso"}`."""
    agora = agora or datetime.now(UTC)
    out: dict[str, str] = {}
    for tipo in tipos:
        chave = (integration.id, tipo)
        try:
            # Limite por chamada: o cliente vem de `cliente_da_integracao`, que blinda a
            # renovação do token (cancelar aqui não perde o refresh token novo).
            corpo = await asyncio.wait_for(
                cliente.get_shipping_schedule(tipo), timeout=LIMITE_LEITURA_S
            )
        except Exception as e:  # noqa: BLE001 — falha (ou demora) = vale a última agenda boa
            logger.warning(
                "ml_agenda_leitura_falhou",
                conta=_nome_conta(integration), tipo=tipo, err=type(e).__name__,
            )
            _esperar(integration.id, tipo, ESPERA_FALHA_S)
            out[tipo] = "falha"
            continue
        if corpo is None:
            _esperar(integration.id, tipo, ESPERA_SEM_AGENDA_S)
            _sem_tipo.add(chave)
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
                if anterior is None:
                    out[tipo] = "nova"
                elif anterior.agenda == nova:
                    out[tipo] = "ok"
                else:
                    out[tipo] = "mudou"
                    try:
                        await avisar_mudanca(s, integration, tipo, anterior, nova)
                    except Exception as e:  # noqa: BLE001
                        falhas = _falhas_aviso.get(chave, 0) + 1
                        _falhas_aviso[chave] = falhas
                        logger.warning(
                            "ml_agenda_aviso_falhou",
                            conta=_nome_conta(integration), tipo=tipo,
                            err=type(e).__name__, tentativa=falhas,
                        )
                        if falhas < TENTATIVAS_AVISO:
                            raise _AvisoNaoGravouError from e  # desfaz a agenda nova junto
                        logger.error(
                            "ml_agenda_mudou_sem_aviso",
                            conta=_nome_conta(integration), tipo=tipo,
                        )
                        out[tipo] = "mudou_sem_aviso"
        except _AvisoNaoGravouError:
            _esperar(integration.id, tipo, ESPERA_FALHA_S)
            out[tipo] = "falha_aviso"
            continue
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "ml_agenda_gravar_falhou",
                conta=_nome_conta(integration), tipo=tipo, err=type(e).__name__,
            )
            _esperar(integration.id, tipo, ESPERA_FALHA_S)
            out[tipo] = "falha"
            continue
        _espera.pop(chave, None)
        _falhas_aviso.pop(chave, None)
        _sem_tipo.discard(chave)
        if out[tipo] == "mudou":
            logger.info("ml_agenda_mudou", conta=_nome_conta(integration), tipo=tipo)
    return out


async def agendas_para_o_robo(integration_id: UUID | None) -> dict[str, Agenda]:
    """As agendas guardadas da conta para o robô de envio. Só o BANCO (revisão de 30/11): a
    leitura no ML é o cron `run_ler_agendas` — nada de chamada externa dentro da varredura
    (um ML lento somava minutos e o cancelamento da varredura desfazia tudo). Nunca levanta
    (sem agenda = {} e o robô segue como antes)."""
    if integration_id is None:
        return {}
    try:
        async with _db.session_scope() as s:
            guardadas = await carregar(s, integration_id)
    except Exception as e:  # noqa: BLE001 — a agenda nunca derruba o robô de envio
        logger.warning("ml_agenda_robo_falhou", err=type(e).__name__)
        return {}
    return {t: g.agenda for t, g in guardadas.items() if t in TIPOS_AGENCIA}


async def _cliente_da_conta(integration: Integration) -> Any:
    """Cliente do ML com a renovação de token segura (o mesmo do atendimento e do Flex). Os
    testes trocam esta função por dublês."""
    from app.services.atendimento.clientes import cliente_da_integracao

    return await cliente_da_integracao(integration)


# ─── o aviso de agenda sem leitura ─────────────────────────────────────────────


def resumo_agenda(agenda: Agenda) -> str:
    """ "seg a sex: vendido até 08:00 → envie até 13:00" (dias com os mesmos horários juntos;
    kfa: "seg, qui e sex: vendido até 08:00 → envie até 13:00; ter e qua: vendido até 10:00 →
    envie até 13:00")."""
    grupos: dict[tuple[str, str], list[int]] = {}
    for i, d in enumerate(agenda):
        if d.trabalha:
            grupos.setdefault((_hm(d.vendido_ate), _hm(d.envie_ate)), []).append(i)
    if not grupos:
        return "sem dia de envio"
    return "; ".join(
        f"{_dias_txt(dias)}: vendido até {vendido} → envie até {envie}"
        for (vendido, envie), dias in sorted(grupos.items(), key=lambda kv: kv[1][0])
    )


def texto_sem_leitura(conta: str, tipo: str, guardada: AgendaGuardada) -> str:
    desde = guardada.lida_em.astimezone(BRT).strftime("%d/%m %H:%M")
    rotulo = "" if tipo == "xd_drop_off" else f"{tipo} — "
    return (
        f"O DaVinci não consegue ler a agenda de envio da conta {conta} no Mercado Livre "
        f"desde {desde}. O prazo dos pedidos segue a última agenda lida "
        f"({rotulo}{resumo_agenda(guardada.agenda)}). Confira a credencial da conta em "
        "Integrações."
    )


def chave_sem_leitura(integration_id: UUID, agora: datetime) -> str:
    """Um aviso por conta e por dia (Brasília)."""
    dia = agora.astimezone(BRT).date().isoformat()
    return f"ml_agenda_sem_leitura:{integration_id}:{dia}"


async def avisar_sem_leitura(integration: Integration, *, agora: datetime) -> bool:
    """A conta usa agência (tem agenda guardada de `xd_drop_off`/`drop_off`) e a ÚLTIMA leitura
    boa dela (o `lida_em` mais novo entre os tipos) passou de `SEM_LEITURA_APOS` → aviso no
    sino, no escopo do aviso de mudança (`avisar_mudanca`), um por conta e por dia (Brasília).
    Sem agenda guardada (nunca lida) e tipo que deu 404 na última leitura (`_sem_tipo`) não
    contam. Sessão própria; a falha LEVANTA (quem chama segura). True = aviso novo."""
    from app.models.alert import ESCOPO_EQUIPE
    from app.services.alerts import emit_alert

    async with _db.session_scope() as s:
        guardadas = {
            t: g
            for t, g in (await carregar(s, integration.id)).items()
            if t in TIPOS_AGENCIA and (integration.id, t) not in _sem_tipo
        }
        if not guardadas:
            return False
        tipo, ultima = max(guardadas.items(), key=lambda kv: kv[1].lida_em)
        if agora - ultima.lida_em <= SEM_LEITURA_APOS:
            return False
        conta = _nome_conta(integration)
        criado = await emit_alert(
            s,
            type=AlertType.GENERIC,
            severity=AlertSeverity.WARNING,
            title=f"ML {conta}: agenda de envio sem leitura"[:300],
            message=texto_sem_leitura(conta, tipo, ultima),
            payload={
                "origem": "ml_agenda_envio",
                "aviso": "sem_leitura",
                "logistic_type": tipo,
                "lida_em": ultima.lida_em.astimezone(UTC).isoformat(),
                "agenda": assinatura(ultima.agenda),
            },
            dedupe_key=chave_sem_leitura(integration.id, agora),
            escopo=ESCOPO_EQUIPE,
            integration_id=integration.id,
            plataforma="ml",
            conta=conta,
        )
    return criado is not None


async def run_ler_agendas(*, agora: datetime | None = None) -> dict[str, int]:
    """A leitura (cron a cada 15 min): todas as contas ML ativas, os tipos de agência (o que
    deu 404 espera `ESPERA_SEM_AGENDA_S`). Depois das leituras, o aviso de agenda sem leitura
    (`avisar_sem_leitura`) de cada conta — a falha dele só vai para o log. Nunca levanta."""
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
        logger.warning("ml_agenda_leitura_falhou_contas", err=type(e).__name__)
        return resumo
    for integ in contas:
        resumo["contas"] += 1
        tipos = [t for t in TIPOS_AGENCIA if not _esperando(integ.id, t)]
        if not tipos:
            continue
        try:
            cliente = await _cliente_da_conta(integ)
        except Exception as e:  # noqa: BLE001 — credencial quebrada: segue para a próxima
            logger.warning(
                "ml_agenda_cliente_falhou", conta=_nome_conta(integ), err=type(e).__name__
            )
            resumo["falhas"] += 1
            continue
        for v in (await atualizar_conta(integ, cliente, tipos=tipos, agora=agora)).values():
            if v in ("ok", "nova"):
                resumo["lidas"] += 1
            elif v in ("mudou", "mudou_sem_aviso"):
                resumo["lidas"] += 1
                resumo["mudaram"] += 1
            elif v == "sem_agenda":
                resumo["sem_agenda"] += 1
            else:
                resumo["falhas"] += 1
    # O aviso de agenda sem leitura: depois de TODAS as leituras (a conta que acabou de ler não
    # avisa; o 404 desta leitura já está em `_sem_tipo`), inclusive da conta cuja credencial
    # quebrou (sem cliente) ou cujos tipos estão em espera.
    quando = agora or datetime.now(UTC)
    avisos = 0
    for integ in contas:
        try:
            if await avisar_sem_leitura(integ, agora=quando):
                avisos += 1
        except Exception as e:  # noqa: BLE001 — o aviso nunca derruba a leitura
            logger.warning(
                "ml_agenda_aviso_sem_leitura_falhou",
                conta=_nome_conta(integ), err=type(e).__name__,
            )
    logger.info("ml_agenda_leitura", **resumo, avisos_sem_leitura=avisos)
    return resumo
