"""Marketing module HTTP API.

Endpoints (all under /api/marketing):
  accounts, metrics (summary + per-account), schedules CRUD, horarios (a aba
  Horário da Conferência), horarios/contas (a lista antiga dela),
  agents/status, decisions, intensity, patterns, chart-data, seed, trigger.

Auth: require_permission("marketing", view/edit) — GETs pedem view,
mutações pedem edit; admin tem bypass. Os dados não são user-scoped
(dashboard single-tenant da operação). Endpoints /agent/* M2M usam
X-Agent-Token e ficam fora do sistema de permissões.
"""
from __future__ import annotations

import random
import secrets
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
import sqlalchemy as sa
from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_permission
from app.models import User
from app.models.marketing import (
    AGENTE_LOGISTICA_PREFIXO,
    MarketingAccount,
    MarketingAgentHeartbeat,
    MarketingCampaign,
    MarketingCommand,
    MarketingDecision,
    MarketingMetric,
    MarketingPattern,
    MarketingSchedule,
)
from app.services import centro_custo_acesso
from app.services.conferencia_shopee import cerca as cerca_ads
from app.services.marketing import horarios_contas as horarios_contas_svc
from app.services.marketing.agent import (
    agent_decision_cycle,
    calculate_intensity,
    collect_signals,
)
from app.services.marketing.scheduling import describe_state

logger = structlog.get_logger()
router = APIRouter(prefix="/api/marketing", tags=["marketing"])


# ─── schemas ──────────────────────────────────────────────────────────


class AccountOut(BaseModel):
    id: UUID
    name: str
    platform: str
    department: str
    acos_target: float
    daily_budget: float | None
    agent_enabled: bool
    flash_duplicate_enabled: bool
    status: str
    current_intensity: int
    credit_balance: float | None
    spend_today: float
    revenue_today: float
    impressions_today: int
    # Última coleta de Ads pela API (ML/Amazon): 'ok' | 'erro' |
    # 'sem_permissao'; None = conta fora da coleta (Shopee) ou ainda não rodou.
    sync_status: str | None = None
    sync_erro: str | None = None
    sync_em: datetime | None = None
    sync_ok_em: datetime | None = None


class ScheduleIn(BaseModel):
    day_of_week: int = Field(ge=0, le=6)
    start_hour: int = Field(ge=0, le=23)
    end_hour: int = Field(ge=0, le=23)


class ScheduleOut(BaseModel):
    id: UUID
    account_id: UUID
    day_of_week: int
    start_hour: int
    end_hour: int


class CopyScheduleIn(BaseModel):
    target_account_id: UUID


class DecisionOut(BaseModel):
    id: UUID
    account_id: UUID
    account_name: str
    platform: str
    department: str
    timestamp: str
    action: str
    reasoning: str
    market_intensity: int
    in_base_window: bool
    acos_at_time: float | None


class PatternOut(BaseModel):
    id: UUID
    account_id: UUID
    pattern_type: str
    description: str
    confidence: float
    active: bool
    discovered_at: str


class IntensityOut(BaseModel):
    account_id: UUID
    name: str
    platform: str
    department: str
    intensity: int
    assessment: str
    status: str


class AgentStatusOut(BaseModel):
    platform: str
    running: bool
    last_decision_at: str | None
    last_decision_minutes_ago: int | None
    decisions_today: int


class CreditAlertOut(BaseModel):
    account_id: UUID
    name: str
    department: str
    credit_balance: float
    daily_spend_avg: float
    days_remaining: float
    severity: str  # "ok" | "warning" | "critical"


class CommandIn(BaseModel):
    action: str  # "pause" | "resume" | "set_budget" | "adjust_budget_pct"
    campaign_external_id: str | None = None  # None = all campaigns
    payload: dict = Field(default_factory=dict)


class CommandOut(BaseModel):
    id: UUID
    account_id: UUID
    campaign_external_id: str | None
    platform: str
    action: str
    payload: dict
    status: str
    result: str | None
    attempts: int
    source: str
    executor: str
    created_at: str
    completed_at: str | None


class SchedulePatchIn(BaseModel):
    schedule_enabled: bool | None = None
    # Liga/desliga a duplicação diária da Oferta Relâmpago (01:00 BRT) pra conta.
    flash_duplicate_enabled: bool | None = None
    # 'pause' | 'resume' | None. Sentinel handling: the field being present
    # (even as None) clears the override; absent leaves it untouched —
    # disambiguated in the handler via `model_fields_set`.
    override_action: str | None = None
    override_until: datetime | None = None


# flash_duplicate: só Shopee (executor 'browser') — duplica a Oferta Relâmpago
# 'Em andamento' pro próximo dia; payload {commit: bool, target_day?: int}.
_VALID_COMMAND_ACTIONS = frozenset(
    {"pause", "resume", "set_budget", "adjust_budget_pct", "flash_duplicate"}
)


def _command_out(c: MarketingCommand) -> CommandOut:
    return CommandOut(
        id=c.id, account_id=c.account_id,
        campaign_external_id=c.campaign_external_id,
        platform=c.platform, action=c.action, payload=c.payload or {},
        status=c.status, result=c.result, attempts=c.attempts, source=c.source,
        executor=c.executor,
        created_at=c.created_at.isoformat(),
        completed_at=c.completed_at.isoformat() if c.completed_at else None,
    )


# ─── helpers ──────────────────────────────────────────────────────────


def _account_out(a: MarketingAccount) -> AccountOut:
    return AccountOut(
        id=a.id, name=a.name, platform=a.platform, department=a.department,
        acos_target=a.acos_target, daily_budget=a.daily_budget,
        agent_enabled=a.agent_enabled,
        flash_duplicate_enabled=a.flash_duplicate_enabled, status=a.status,
        current_intensity=a.current_intensity, credit_balance=a.credit_balance,
        spend_today=a.spend_today, revenue_today=a.revenue_today,
        impressions_today=a.impressions_today,
        sync_status=a.sync_status, sync_erro=a.sync_erro,
        sync_em=a.sync_em, sync_ok_em=a.sync_ok_em,
    )


# Conta arquivada (marketing_accounts.arquivada_em, 0379) some de TODAS as
# listas/somas do Marketing — é como as contas de demonstração da Amazon
# ficam fora sem apagar nenhuma linha.
_ATIVA = MarketingAccount.arquivada_em.is_(None)


def _assessment(intensity: int) -> str:
    if intensity > 80:
        return "pico"
    if intensity > 60:
        return "aquecido"
    if intensity > 30:
        return "normal"
    if intensity > 15:
        return "fraco"
    return "morto"


# ─── ACCOUNTS / METRICS ───────────────────────────────────────────────


@router.get("/accounts")
async def list_accounts(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
    department: str | None = Query(None),
    platform: str | None = Query(None),
) -> list[AccountOut]:
    stmt = select(MarketingAccount).where(_ATIVA)
    if department:
        stmt = stmt.where(MarketingAccount.department == department)
    if platform:
        stmt = stmt.where(MarketingAccount.platform == platform)
    rows = (
        await session.execute(stmt.order_by(MarketingAccount.platform, MarketingAccount.name))
    ).scalars().all()
    return [_account_out(a) for a in rows]


@router.get("/metrics/summary")
async def metrics_summary(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
    department: str | None = Query(None),
    platform: str | None = Query(None),
    period1_days: int = Query(7, ge=1, le=365),
    period2_days: int = Query(30, ge=1, le=365),
) -> dict:
    stmt = select(MarketingAccount).where(_ATIVA)
    if department:
        stmt = stmt.where(MarketingAccount.department == department)
    if platform:
        stmt = stmt.where(MarketingAccount.platform == platform)
    accounts = (
        await session.execute(stmt.order_by(MarketingAccount.platform, MarketingAccount.name))
    ).scalars().all()

    now = datetime.now(UTC)

    async def aggregate(days: int) -> dict[str, dict]:
        since = now - timedelta(days=days)
        out: dict[str, dict] = {}
        for acc in accounts:
            row = (
                await session.execute(
                    select(
                        func.coalesce(func.sum(MarketingMetric.spend), 0.0).label("spend"),
                        func.coalesce(func.sum(MarketingMetric.revenue), 0.0).label("revenue"),
                        func.coalesce(func.sum(MarketingMetric.impressions), 0).label("impressions"),
                        func.coalesce(func.sum(MarketingMetric.clicks), 0).label("clicks"),
                        func.coalesce(func.sum(MarketingMetric.orders), 0).label("orders"),
                    ).where(
                        and_(
                            MarketingMetric.account_id == acc.id,
                            MarketingMetric.timestamp >= since,
                        )
                    )
                )
            ).first()
            spend = float(row.spend or 0)
            revenue = float(row.revenue or 0)
            # ACOS = GASTO ÷ Faturamento × 100 (definição do operador). Usa os
            # SOMATÓRIOS da janela (Σgasto/Σfaturamento), NÃO a média dos ACOS
            # diários — média de razões ≠ razão das somas e distorce o número.
            out[str(acc.id)] = {
                "credit": acc.credit_balance if acc.platform == "shopee" else None,
                "spend": round(spend, 2),
                "revenue": round(revenue, 2),
                "impressions": int(row.impressions or 0),
                "clicks": int(row.clicks or 0),
                "orders": int(row.orders or 0),
                "acos": round(spend / revenue * 100, 1) if revenue > 0 else None,
                "status": acc.status,
            }
        return out

    return {
        "accounts": [_account_out(a) for a in accounts],
        "period_1": {"days": period1_days, "data": await aggregate(period1_days)},
        "period_2": {"days": period2_days, "data": await aggregate(period2_days)},
    }


@router.get("/metrics/{account_id}")
async def metrics_by_account(
    account_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
    start: date | None = Query(None),
    end: date | None = Query(None),
) -> list[dict]:
    now = datetime.now(UTC)
    start_dt = (
        datetime.combine(start, time.min, tzinfo=UTC)
        if start else now - timedelta(days=7)
    )
    end_dt = (
        datetime.combine(end, time.max, tzinfo=UTC) if end else now
    )
    rows = (
        await session.execute(
            select(MarketingMetric)
            .where(
                and_(
                    MarketingMetric.account_id == account_id,
                    MarketingMetric.timestamp >= start_dt,
                    MarketingMetric.timestamp <= end_dt,
                )
            )
            .order_by(MarketingMetric.timestamp.asc())
        )
    ).scalars().all()
    return [
        {
            "timestamp": m.timestamp.isoformat(),
            "spend": float(m.spend), "revenue": float(m.revenue),
            "impressions": m.impressions, "clicks": m.clicks, "orders": m.orders,
            "acos": float(m.acos) if m.acos is not None else None,
            "intensity": m.intensity,
        }
        for m in rows
    ]


@router.get("/timeseries")
async def metrics_timeseries(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
    days: int = Query(7, ge=1, le=90),
    department: str | None = Query(None),
    platform: str | None = Query(None),
) -> dict:
    """Per-account daily time series for the chart on the Métricas tab.
    Returns one row per (account, day) pre-aggregated so the frontend can
    plot N accounts × M days without further client-side groupBy."""
    stmt = select(MarketingAccount).where(_ATIVA)
    if department:
        stmt = stmt.where(MarketingAccount.department == department)
    if platform:
        stmt = stmt.where(MarketingAccount.platform == platform)
    accounts = (
        await session.execute(stmt.order_by(MarketingAccount.platform, MarketingAccount.name))
    ).scalars().all()

    now = datetime.now(UTC)
    since = now - timedelta(days=days)

    series: dict[str, list[dict]] = {}
    if accounts:
        ids = [a.id for a in accounts]
        # One query: group by account + day. Postgres date_trunc gives a
        # midnight-UTC timestamp; we cast to ISO date string client-side.
        agg = (
            await session.execute(
                select(
                    MarketingMetric.account_id,
                    func.date_trunc("day", MarketingMetric.timestamp).label("day"),
                    func.coalesce(func.sum(MarketingMetric.spend), 0.0).label("spend"),
                    func.coalesce(func.sum(MarketingMetric.revenue), 0.0).label("revenue"),
                    func.coalesce(func.sum(MarketingMetric.impressions), 0).label("impressions"),
                    func.coalesce(func.sum(MarketingMetric.clicks), 0).label("clicks"),
                    func.avg(MarketingMetric.acos).label("acos"),
                ).where(
                    and_(
                        MarketingMetric.account_id.in_(ids),
                        MarketingMetric.timestamp >= since,
                    )
                ).group_by(MarketingMetric.account_id, "day").order_by("day")
            )
        ).all()
        for row in agg:
            aid = str(row.account_id)
            series.setdefault(aid, []).append({
                "day": row.day.date().isoformat(),
                "spend": round(float(row.spend or 0), 2),
                "revenue": round(float(row.revenue or 0), 2),
                "impressions": int(row.impressions or 0),
                "clicks": int(row.clicks or 0),
                "acos": round(float(row.acos), 2) if row.acos is not None else None,
            })

    return {
        "days": days,
        "accounts": [_account_out(a) for a in accounts],
        "series": series,
    }


# ─── SCHEDULES ────────────────────────────────────────────────────────

# M-1000 (Prévia 179, 17/12/2026): quem tem a cerca dos centros de custo
# (centro_custo_acesso.da_pessoa) só vê e mexe no horário das contas com tabela
# em Contas num centro dela (services/conferencia_shopee/cerca.py); administrador,
# NULL e todos os centros: como antes.
_PLATAFORMAS_HORARIO = ("shopee", "ml", "amazon", "tiktok")


async def _contas_de_ads_dela(
    session: AsyncSession, user: User, plataforma: str
) -> frozenset[UUID] | None:
    """As contas de Ads (horario_id) que a cerca deixa ver; None = sem cerca."""
    dela = await centro_custo_acesso.da_pessoa(session, user)
    if dela is None:
        return None
    raizes = await cerca_ads.raizes(session, dela)
    return await horarios_contas_svc.contas_de_ads_dos_centros(session, plataforma, raizes)


async def _exigir_conta_de_ads(session: AsyncSession, user: User, account_id: UUID) -> None:
    """M-1000: o horário de uma conta de Ads de fora dos centros de custo da pessoa, 403."""
    if await centro_custo_acesso.da_pessoa(session, user) is None:
        return
    acc = await session.get(MarketingAccount, account_id)
    if acc is None or acc.platform not in _PLATAFORMAS_HORARIO:
        raise centro_custo_acesso.recusa()
    if account_id not in (await _contas_de_ads_dela(session, user, acc.platform) or ()):
        raise centro_custo_acesso.recusa()


@router.get("/horarios/contas")
async def horarios_contas(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("marketing", "view"))],
    platform: Literal["shopee", "ml"] = Query(...),
) -> dict:
    """As contas de Ads de Conferência › Horários dos anúncios (13/10/2026):
    cada uma com o segmento (mala | celular, o grupo da conta da Conferência),
    se vende eletro (a última rodada pronta da Conferência) e, só na Shopee, o
    último saldo de Ads lido pela Conferência (`saldo`, `saldo_em`; null =
    sem leitura). No ML não há saldo (cobra depois). Contas arquivadas ficam
    fora, como em /accounts. Regras: services/marketing/horarios_contas.py.
    Com a cerca dos centros de custo (M-1000), só as contas dos centros da pessoa."""
    corpo = await horarios_contas_svc.contas_dos_horarios(session, platform)
    dela = await _contas_de_ads_dela(session, user, platform)
    if dela is not None:
        corpo["contas"] = [c for c in corpo["contas"] if c["id"] in dela]
    return corpo


@router.get("/horarios")
async def horarios_da_plataforma(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("marketing", "view"))],
    platform: Literal["shopee", "ml", "amazon", "tiktok"] = Query(...),
) -> dict:
    """A aba Horário da Conferência (M-428, 04/12/2026): as contas com tabela na
    aba Contas da Tabela de Preços, com os centros de custo, o último saldo de
    Ads (só Shopee) e o `horario_id`, que é o `account_id` das rotas /schedules.
    Sem horário = null. Com a cerca dos centros de custo (M-1000), só as contas
    com tabela num centro da pessoa."""
    corpo = await horarios_contas_svc.horarios_da_plataforma(session, platform)
    dela = await centro_custo_acesso.da_pessoa(session, user)
    if dela is not None:
        raizes = await cerca_ads.raizes(session, dela)
        corpo["contas"] = [
            c for c in corpo["contas"] if any(x["id"] in raizes for x in c["centros"])
        ]
    return corpo


@router.get("/schedules/{account_id}")
async def get_schedules(
    account_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("marketing", "view"))],
) -> list[ScheduleOut]:
    await _exigir_conta_de_ads(session, user, account_id)
    rows = (
        await session.execute(
            select(MarketingSchedule)
            .where(MarketingSchedule.account_id == account_id)
            .order_by(MarketingSchedule.day_of_week, MarketingSchedule.start_hour)
        )
    ).scalars().all()
    return [
        ScheduleOut(
            id=s.id, account_id=s.account_id,
            day_of_week=s.day_of_week, start_hour=s.start_hour, end_hour=s.end_hour,
        )
        for s in rows
    ]


@router.put("/schedules/{account_id}")
async def replace_schedules(
    account_id: UUID,
    schedules: list[ScheduleIn],
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> list[ScheduleOut]:
    await _exigir_conta_de_ads(session, user, account_id)
    acc = await session.get(MarketingAccount, account_id)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "account_not_found"})
    await session.execute(
        delete(MarketingSchedule).where(MarketingSchedule.account_id == account_id)
    )
    rows: list[MarketingSchedule] = []
    for s in schedules:
        row = MarketingSchedule(
            account_id=account_id, day_of_week=s.day_of_week,
            start_hour=s.start_hour, end_hour=s.end_hour,
        )
        session.add(row)
        rows.append(row)
    await session.commit()
    for r in rows:
        await session.refresh(r)
    return [
        ScheduleOut(
            id=r.id, account_id=r.account_id,
            day_of_week=r.day_of_week, start_hour=r.start_hour, end_hour=r.end_hour,
        )
        for r in rows
    ]


@router.get("/schedules/{account_id}/heatmap")
async def schedule_heatmap(
    account_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("marketing", "view"))],
    days: int = Query(30, ge=1, le=180),
) -> dict:
    """7×24 ACOS heatmap. Aggregates the last N days of MarketingMetric by
    (weekday, hour). Returns {acos_target, cells: {"<dow>-<hour>": {...}}}
    so the schedule UI can colour each cell by ACOS without re-aggregating
    on the client. Cells with no metrics in the window are simply absent."""
    await _exigir_conta_de_ads(session, user, account_id)
    acc = await session.get(MarketingAccount, account_id)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "account_not_found"})
    since = datetime.now(UTC) - timedelta(days=days)
    rows = (
        await session.execute(
            select(
                func.extract("dow", MarketingMetric.timestamp).label("pg_dow"),
                func.extract("hour", MarketingMetric.timestamp).label("hour"),
                func.coalesce(func.sum(MarketingMetric.spend), 0.0).label("spend"),
                func.coalesce(func.sum(MarketingMetric.revenue), 0.0).label("revenue"),
                func.coalesce(func.sum(MarketingMetric.impressions), 0).label("impressions"),
            )
            .where(
                and_(
                    MarketingMetric.account_id == account_id,
                    MarketingMetric.timestamp >= since,
                )
            )
            .group_by("pg_dow", "hour")
        )
    ).all()
    # Postgres EXTRACT(dow): 0=Sun..6=Sat. Convert to py weekday (0=Mon..6=Sun)
    # so it matches the UI's days = ['Seg','Ter','Qua','Qui','Sex','Sáb','Dom'].
    cells: dict[str, dict] = {}
    for r in rows:
        py_dow = (int(r.pg_dow) - 1) % 7
        spend = float(r.spend or 0)
        revenue = float(r.revenue or 0)
        acos = round(spend / revenue * 100, 1) if revenue > 0 else None
        cells[f"{py_dow}-{int(r.hour)}"] = {
            "spend": round(spend, 2),
            "revenue": round(revenue, 2),
            "impressions": int(r.impressions or 0),
            "acos": acos,
        }
    return {"acos_target": acc.acos_target, "cells": cells}


@router.post("/schedules/{account_id}/copy")
async def copy_schedules(
    account_id: UUID,
    body: CopyScheduleIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> list[ScheduleOut]:
    await _exigir_conta_de_ads(session, user, account_id)
    await _exigir_conta_de_ads(session, user, body.target_account_id)
    src = await session.get(MarketingAccount, account_id)
    tgt = await session.get(MarketingAccount, body.target_account_id)
    if src is None or tgt is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "account_not_found"})
    src_rows = (
        await session.execute(
            select(MarketingSchedule).where(MarketingSchedule.account_id == src.id)
        )
    ).scalars().all()
    await session.execute(
        delete(MarketingSchedule).where(MarketingSchedule.account_id == tgt.id)
    )
    copied: list[MarketingSchedule] = []
    for s in src_rows:
        row = MarketingSchedule(
            account_id=tgt.id, day_of_week=s.day_of_week,
            start_hour=s.start_hour, end_hour=s.end_hour,
        )
        session.add(row)
        copied.append(row)
    await session.commit()
    for r in copied:
        await session.refresh(r)
    return [
        ScheduleOut(
            id=r.id, account_id=r.account_id,
            day_of_week=r.day_of_week, start_hour=r.start_hour, end_hour=r.end_hour,
        )
        for r in copied
    ]


# ─── AGENTS ───────────────────────────────────────────────────────────


@router.get("/agents/status")
async def agents_status(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
) -> list[AgentStatusOut]:
    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    out: list[AgentStatusOut] = []
    for platform in ("shopee", "ml", "amazon"):
        last = (
            await session.execute(
                select(MarketingDecision)
                .join(
                    MarketingAccount,
                    MarketingAccount.id == MarketingDecision.account_id,
                )
                .where(MarketingAccount.platform == platform, _ATIVA)
                .order_by(MarketingDecision.timestamp.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        n_today = (
            await session.execute(
                select(func.count())
                .select_from(MarketingDecision)
                .join(
                    MarketingAccount,
                    MarketingAccount.id == MarketingDecision.account_id,
                )
                .where(
                    and_(
                        MarketingAccount.platform == platform,
                        MarketingDecision.timestamp >= today_start,
                        _ATIVA,
                    )
                )
            )
        ).scalar_one()
        out.append(
            AgentStatusOut(
                platform=platform,
                running=True,
                last_decision_at=last.timestamp.isoformat() if last else None,
                last_decision_minutes_ago=(
                    int((now - last.timestamp).total_seconds() / 60) if last else None
                ),
                decisions_today=int(n_today),
            )
        )
    return out


@router.get("/decisions")
async def list_decisions(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
    account_id: UUID | None = Query(None),
    platform: str | None = Query(None),
    department: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
) -> list[DecisionOut]:
    stmt = (
        select(MarketingDecision, MarketingAccount)
        .join(MarketingAccount, MarketingAccount.id == MarketingDecision.account_id)
        .where(_ATIVA)
    )
    if account_id:
        stmt = stmt.where(MarketingDecision.account_id == account_id)
    if platform:
        stmt = stmt.where(MarketingAccount.platform == platform)
    if department:
        stmt = stmt.where(MarketingAccount.department == department)
    stmt = stmt.order_by(MarketingDecision.timestamp.desc()).limit(limit)
    rows = (await session.execute(stmt)).all()
    return [
        DecisionOut(
            id=d.id, account_id=d.account_id, account_name=acc.name,
            platform=acc.platform, department=acc.department,
            timestamp=d.timestamp.isoformat(), action=d.action,
            reasoning=d.reasoning, market_intensity=d.market_intensity,
            in_base_window=d.in_base_window,
            acos_at_time=float(d.acos_at_time) if d.acos_at_time is not None else None,
        )
        for d, acc in rows
    ]


@router.get("/intensity")
async def get_intensity(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
    department: str | None = Query(None),
    platform: str | None = Query(None),
) -> list[IntensityOut]:
    stmt = select(MarketingAccount).where(_ATIVA)
    if department:
        stmt = stmt.where(MarketingAccount.department == department)
    if platform:
        stmt = stmt.where(MarketingAccount.platform == platform)
    rows = (
        await session.execute(stmt.order_by(MarketingAccount.platform, MarketingAccount.name))
    ).scalars().all()
    out: list[IntensityOut] = []
    for acc in rows:
        signals = await collect_signals(acc)
        intensity = calculate_intensity(
            signals["sales_last_hour"], signals["avg_sales_this_hour"],
            signals["impressions_last_hour"], signals["avg_impressions_this_hour"],
        )
        out.append(
            IntensityOut(
                account_id=acc.id, name=acc.name, platform=acc.platform,
                department=acc.department, intensity=intensity,
                assessment=_assessment(intensity), status=acc.status,
            )
        )
    return out


@router.get("/patterns")
async def list_patterns(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
    account_id: UUID | None = Query(None),
    active: bool | None = Query(True),
) -> list[PatternOut]:
    stmt = select(MarketingPattern).join(
        MarketingAccount, MarketingAccount.id == MarketingPattern.account_id
    ).where(_ATIVA)
    if account_id:
        stmt = stmt.where(MarketingPattern.account_id == account_id)
    if active is not None:
        stmt = stmt.where(MarketingPattern.active.is_(active))
    rows = (
        await session.execute(stmt.order_by(MarketingPattern.confidence.desc()))
    ).scalars().all()
    return [
        PatternOut(
            id=p.id, account_id=p.account_id,
            pattern_type=p.pattern_type, description=p.description,
            confidence=p.confidence, active=p.active,
            discovered_at=p.discovered_at.isoformat(),
        )
        for p in rows
    ]


@router.get("/credit-alerts")
async def list_credit_alerts(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
) -> list[CreditAlertOut]:
    """Per Shopee account: credit / avg-daily-spend → days_remaining. Severity:
    critical ≤2, warning ≤4, ok otherwise."""
    rows = (
        await session.execute(
            select(MarketingAccount).where(MarketingAccount.platform == "shopee", _ATIVA)
        )
    ).scalars().all()
    now = datetime.now(UTC)
    week_ago = now - timedelta(days=7)
    out: list[CreditAlertOut] = []
    for acc in rows:
        if acc.credit_balance is None:
            continue
        avg = (
            await session.execute(
                select(func.coalesce(func.sum(MarketingMetric.spend), 0.0)).where(
                    and_(
                        MarketingMetric.account_id == acc.id,
                        MarketingMetric.timestamp >= week_ago,
                    )
                )
            )
        ).scalar() or 0
        daily_avg = float(avg) / 7 if avg else 0.0
        if daily_avg <= 0:
            continue
        days = acc.credit_balance / daily_avg
        severity = "critical" if days <= 2 else "warning" if days <= 4 else "ok"
        out.append(
            CreditAlertOut(
                account_id=acc.id, name=acc.name, department=acc.department,
                credit_balance=float(acc.credit_balance), daily_spend_avg=round(daily_avg, 2),
                days_remaining=round(days, 1), severity=severity,
            )
        )
    return out


# Explicit platform ordering for the spreadsheet header — Amazon → ML →
# Shopee. Mirrors how the pricing grid groups columns. Anything outside the
# trio falls back to 9 so it lands last.
_PLATFORM_ORDER = sa.case(
    (MarketingAccount.platform == "amazon", 0),
    (MarketingAccount.platform == "ml", 1),
    (MarketingAccount.platform == "shopee", 2),
    else_=9,
)


@router.get("/campaigns")
async def list_campaigns(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
    department: str | None = Query(None),
    platform: str | None = Query(None),
    account_id: UUID | None = Query(None),
) -> list[dict]:
    """List campaigns joined to their account so the grid can build per-column
    headers (Name / Platform / Account / DEPARTMENT). Filter by any of the
    selectors the UI exposes. Columns are ordered Amazon → ML → Shopee,
    then by account name, then department, then campaign name."""
    stmt = select(MarketingCampaign, MarketingAccount).join(
        MarketingAccount, MarketingAccount.id == MarketingCampaign.account_id
    ).where(_ATIVA)
    if account_id is not None:
        stmt = stmt.where(MarketingCampaign.account_id == account_id)
    if department:
        stmt = stmt.where(MarketingAccount.department == department)
    if platform:
        stmt = stmt.where(MarketingAccount.platform == platform)
    stmt = stmt.order_by(
        _PLATFORM_ORDER,
        MarketingAccount.name,
        MarketingAccount.department,
        MarketingCampaign.name,
    )
    rows = (await session.execute(stmt)).all()
    return [_campaign_out(c, a) for c, a in rows]


@router.get("/campaigns/{campaign_id}")
async def get_campaign(
    campaign_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
) -> dict:
    row = (
        await session.execute(
            select(MarketingCampaign, MarketingAccount)
            .join(MarketingAccount, MarketingAccount.id == MarketingCampaign.account_id)
            .where(MarketingCampaign.id == campaign_id)
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "campaign_not_found"})
    camp, acc = row
    return _campaign_out(camp, acc)


def _campaign_out(camp: MarketingCampaign, acc: MarketingAccount) -> dict:
    return {
        "id": str(camp.id),
        "account_id": str(camp.account_id),
        "account_name": acc.name,
        "platform": acc.platform,
        "department": acc.department,
        "name": camp.name,
        "external_id": camp.external_id,
        "status": camp.status,
        "credit": float(camp.credit) if camp.credit is not None else None,
        "spend": round(float(camp.spend), 2),
        "revenue": round(float(camp.revenue), 2),
        "impressions": camp.impressions,
        "acos": round(float(camp.acos), 1) if camp.acos is not None else None,
        "acos_target": acc.acos_target,
    }


# ─── ACTIONS / COMMANDS + SCHEDULE ────────────────────────────────────


@router.post("/accounts/{account_id}/commands")
async def create_command(
    account_id: UUID,
    body: CommandIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> CommandOut:
    """Enqueue a manual ad action (pause/resume/set_budget/adjust_budget_pct).
    Inserts a `pending` command; the dedicated agent node executes it. Returns
    the row so the UI can poll its status."""
    acc = await session.get(MarketingAccount, account_id)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "account_not_found"})
    if body.action not in _VALID_COMMAND_ACTIONS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "invalid_action", "action": body.action},
        )
    payload = dict(body.payload or {})
    if body.action == "set_budget" and "budget" not in payload:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "budget_required"}
        )
    if body.action == "adjust_budget_pct" and "pct" not in payload:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "pct_required"}
        )
    # flash_duplicate só roda no executor de navegador (Shopee); numa conta 'api'
    # o comando ficaria preso (o consumidor interno não sabe duplicar oferta).
    if body.action == "flash_duplicate" and acc.platform != "shopee":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "flash_duplicate_shopee_only"},
        )
    cmd = MarketingCommand(
        account_id=acc.id,
        campaign_external_id=body.campaign_external_id,
        platform=acc.platform,
        action=body.action,
        payload=payload,
        status="pending",
        source="manual",
        # Channel routing: Shopee has no working Ads API (partner quota), so its
        # commands run on the LOCAL browser executor (marionete/AdsPower) via
        # /agent/lease. Everything else goes to the internal 'api' consumer.
        executor="browser" if acc.platform == "shopee" else "api",
        created_by_user_id=user.id,
    )
    session.add(cmd)
    await session.commit()
    await session.refresh(cmd)
    return _command_out(cmd)


@router.get("/accounts/{account_id}/commands")
async def list_commands(
    account_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
    limit: int = Query(20, ge=1, le=100),
) -> list[CommandOut]:
    """Recent commands for an account (newest first) so the UI can show the
    pending→executando→feito/erro badge."""
    rows = (
        await session.execute(
            select(MarketingCommand)
            .where(MarketingCommand.account_id == account_id)
            .order_by(MarketingCommand.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [_command_out(c) for c in rows]


@router.get("/accounts/{account_id}/schedule")
async def get_schedule_state(
    account_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
) -> dict:
    """Current desired state (computed in BRT) + override info + next flip,
    for the agenda panel's "Agora: LIGADO até 15:00" hint."""
    acc = await session.get(MarketingAccount, account_id)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "account_not_found"})
    schedules = (
        await session.execute(
            select(MarketingSchedule).where(MarketingSchedule.account_id == account_id)
        )
    ).scalars().all()
    return describe_state(acc, list(schedules), datetime.now(UTC))


@router.patch("/accounts/{account_id}/schedule")
async def patch_schedule(
    account_id: UUID,
    body: SchedulePatchIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> dict:
    """Toggle the automatic agenda and/or set a manual override. Only fields
    present in the request are touched (so a pure override change doesn't
    flip schedule_enabled, and vice-versa)."""
    acc = await session.get(MarketingAccount, account_id)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "account_not_found"})
    fields = body.model_fields_set
    if "schedule_enabled" in fields and body.schedule_enabled is not None:
        acc.schedule_enabled = body.schedule_enabled
    if (
        "flash_duplicate_enabled" in fields
        and body.flash_duplicate_enabled is not None
    ):
        acc.flash_duplicate_enabled = body.flash_duplicate_enabled
    if "override_action" in fields:
        if body.override_action not in (None, "pause", "resume"):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "invalid_override_action"},
            )
        acc.override_action = body.override_action
        # Clearing the override clears its expiry too unless one is supplied.
        acc.override_until = body.override_until if body.override_action else None
    elif "override_until" in fields:
        acc.override_until = body.override_until
    await session.commit()
    schedules = (
        await session.execute(
            select(MarketingSchedule).where(MarketingSchedule.account_id == account_id)
        )
    ).scalars().all()
    return describe_state(acc, list(schedules), datetime.now(UTC))


# ─── AGENT (external browser executor / marionete) ────────────────────
#
# Machine-to-machine surface for the LOCAL executor that drives Shopee via
# AdsPower — the official Shopee Ads API is blocked by the partner quota, so
# DaVinci is only the control plane (UI + BRT schedule + outbox) and the Mac
# behind NAT does the actual clicking. The executor POLLS /agent/lease, applies
# the pause/resume in the browser, then reports via /agent/commands/{id}/result
# and /agent/heartbeat. Those three are gated by the shared X-Agent-Token;
# /agent/status uses normal user auth so the dashboard can show ONLINE/OFFLINE.


async def _require_agent_token(
    x_agent_token: Annotated[str | None, Header(alias="X-Agent-Token")] = None,
) -> None:
    """Guard the /agent/* M2M endpoints. An empty token in settings means the
    integration is disabled → the endpoints stay CLOSED (401)."""
    expected = get_settings().marketing_agent_token
    if (
        not expected
        or not x_agent_token
        or not secrets.compare_digest(x_agent_token, expected)
    ):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, detail={"code": "agent_unauthorized"}
        )


class AgentLeaseIn(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)


class AgentCommandOut(BaseModel):
    id: UUID
    account_id: UUID
    account_name: str
    adspower_user_id: str | None
    platform: str
    action: str
    payload: dict
    campaign_external_id: str | None


class AgentResultIn(BaseModel):
    status: str  # "done" | "failed"
    result: str | None = None


class AgentHeartbeatIn(BaseModel):
    agent_name: str = "marionete"
    version: str | None = None
    adspower_ok: bool | None = None
    accounts_online: int | None = None
    info: dict = Field(default_factory=dict)


@router.post("/agent/lease", dependencies=[Depends(_require_agent_token)])
async def agent_lease(
    body: AgentLeaseIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """Claim up to `limit` pending 'browser' commands (FOR UPDATE SKIP LOCKED),
    flip them to 'claimed', and return each enriched with the AdsPower profile
    the executor must open. Safe under concurrency: two pollers never get the
    same row."""
    claimed = (
        await session.execute(
            select(MarketingCommand)
            .where(
                MarketingCommand.status == "pending",
                MarketingCommand.executor == "browser",
            )
            .order_by(MarketingCommand.created_at.asc())
            .limit(body.limit)
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()

    out: list[AgentCommandOut] = []
    if claimed:
        now = datetime.now(UTC)
        acc_ids = {c.account_id for c in claimed}
        accounts = {
            a.id: a
            for a in (
                await session.execute(
                    select(MarketingAccount).where(MarketingAccount.id.in_(acc_ids))
                )
            ).scalars().all()
        }
        for cmd in claimed:
            cmd.status = "claimed"
            cmd.claimed_at = now
            cmd.attempts += 1
            acc = accounts.get(cmd.account_id)
            out.append(
                AgentCommandOut(
                    id=cmd.id,
                    account_id=cmd.account_id,
                    account_name=acc.name if acc else "",
                    adspower_user_id=acc.adspower_user_id if acc else None,
                    platform=cmd.platform,
                    action=cmd.action,
                    payload=cmd.payload or {},
                    campaign_external_id=cmd.campaign_external_id,
                )
            )
        await session.commit()

    logger.info("marketing_agent_lease", leased=len(out))
    return {"commands": [o.model_dump(mode="json") for o in out]}


@router.post(
    "/agent/commands/{command_id}/result",
    dependencies=[Depends(_require_agent_token)],
)
async def agent_command_result(
    command_id: UUID,
    body: AgentResultIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """Report a leased command's outcome. On 'done' for a whole-account
    pause/resume we mirror the resulting on/off onto the account's
    `applied_state` — the ACTUAL state the schedule reconciler compares against
    (Shopee has no synced campaigns to read)."""
    cmd = await session.get(MarketingCommand, command_id)
    if cmd is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"code": "command_not_found"}
        )
    new_status = "done" if body.status == "done" else "failed"
    cmd.status = new_status
    cmd.result = (body.result or "")[:2000] or None
    cmd.completed_at = datetime.now(UTC)

    if (
        new_status == "done"
        and cmd.campaign_external_id is None
        and cmd.action in ("pause", "resume")
    ):
        acc = await session.get(MarketingAccount, cmd.account_id)
        if acc is not None:
            acc.applied_state = "on" if cmd.action == "resume" else "off"

    await session.commit()
    logger.info(
        "marketing_agent_result", command_id=str(command_id), status=new_status
    )
    return {"ok": True, "status": new_status}


@router.post("/agent/heartbeat", dependencies=[Depends(_require_agent_token)])
async def agent_heartbeat(
    body: AgentHeartbeatIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """Upsert the executor's presence row (keyed by agent_name). The dashboard
    reads it via /agent/status to show ONLINE/OFFLINE + AdsPower health."""
    hb = (
        await session.execute(
            select(MarketingAgentHeartbeat).where(
                MarketingAgentHeartbeat.agent_name == body.agent_name
            )
        )
    ).scalar_one_or_none()
    info = dict(body.info or {})
    if body.version:
        info.setdefault("version", body.version)
    if hb is None:
        hb = MarketingAgentHeartbeat(agent_name=body.agent_name)
        session.add(hb)
    hb.last_seen_at = datetime.now(UTC)
    hb.adspower_ok = body.adspower_ok
    hb.accounts_online = body.accounts_online
    hb.info = info
    await session.commit()
    return {"ok": True}


@router.get("/agent/horarios", dependencies=[Depends(_require_agent_token)])
async def agent_horarios(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """Os horários dos anúncios da Shopee para o robô do Mac (marionete,
    28/10/2026): o mapa de Conferência › Horários dos anúncios passa a mandar
    no robô, que lê isto de 5 em 5 min e liga/pausa por perfil do AdsPower.
    Só leitura — não cria comando nem mexe em `schedule_enabled`. A agenda
    própria do DaVinci não age mais na Shopee (reconcile.py tirou a Shopee):
    seriam dois robôs nos mesmos perfis.

    `dia` 0=segunda … 6=domingo; `fim` 24 = meia-noite (a tela grava a hora
    das 23h como 23→0). Conta arquivada ou sem perfil fica fora; conta sem
    hora marcada vem com `blocos` vazio (o robô decide o que fazer)."""
    accounts = (
        await session.execute(
            select(MarketingAccount).where(
                MarketingAccount.platform == "shopee",
                MarketingAccount.arquivada_em.is_(None),
                MarketingAccount.adspower_user_id.is_not(None),
            )
        )
    ).scalars().all()
    blocos: dict[UUID, list[dict]] = {a.id: [] for a in accounts}
    alterado: dict[UUID, datetime] = {}
    if accounts:
        rows = (
            await session.execute(
                select(MarketingSchedule)
                .where(MarketingSchedule.account_id.in_(list(blocos)))
                .order_by(MarketingSchedule.day_of_week, MarketingSchedule.start_hour)
            )
        ).scalars().all()
        for s in rows:
            blocos[s.account_id].append(
                {
                    "dia": s.day_of_week,
                    "inicio": s.start_hour,
                    "fim": 24 if s.end_hour == 0 else s.end_hour,
                }
            )
            quando = s.updated_at or s.created_at
            if quando and (s.account_id not in alterado or quando > alterado[s.account_id]):
                alterado[s.account_id] = quando
    contas = [
        {
            "adspower_user_id": a.adspower_user_id,
            "nome": (a.name or "").strip(),
            "blocos": blocos[a.id],
            "alterado_em": alterado[a.id].isoformat() if a.id in alterado else None,
        }
        for a in sorted(accounts, key=lambda a: (a.name or "").strip().lower())
    ]
    logger.info("marketing_agent_horarios", contas=len(contas))
    return {"gerado_em": datetime.now(UTC).isoformat(), "contas": contas}


@router.get("/agent/status")
async def agent_status(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "view"))],
) -> dict:
    """Executor presence for the dashboard. `online` = a heartbeat within the
    last 120s. Returns the most-recently-seen agent row (singleton in practice)."""
    hb = (
        await session.execute(
            select(MarketingAgentHeartbeat)
            .where(~MarketingAgentHeartbeat.agent_name.startswith(AGENTE_LOGISTICA_PREFIXO))
            .order_by(MarketingAgentHeartbeat.last_seen_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if hb is None or hb.last_seen_at is None:
        return {
            "online": False, "agent_name": None, "last_seen_at": None,
            "adspower_ok": None, "accounts_online": None, "info": {},
        }
    age = (datetime.now(UTC) - hb.last_seen_at).total_seconds()
    return {
        "online": age <= 120,
        "agent_name": hb.agent_name,
        "last_seen_at": hb.last_seen_at.isoformat(),
        "age_seconds": int(age),
        "adspower_ok": hb.adspower_ok,
        "accounts_online": hb.accounts_online,
        "info": hb.info or {},
    }


@router.post("/sync-shopee/{integration_id}")
async def sync_shopee(
    integration_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> dict:
    """Manually pull live Shopee Ads data for one integration. Persists to
    MarketingAccount + MarketingMetric + MarketingCampaign so the dashboard
    reads from DB right after the call returns."""
    from app.services.marketing.shopee_sync import sync_shopee_integration

    return await sync_shopee_integration(session, integration_id)


@router.post("/sync-shopee-all")
async def sync_shopee_all(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> list[dict]:
    """Loop over every active Shopee integration and sync each one. Each
    failure is recorded inline so a single bad shop doesn't abort the run."""
    from app.services.marketing.shopee_sync import sync_all_shopee_integrations

    return await sync_all_shopee_integrations(session)


@router.post("/sync-ml/{integration_id}")
async def sync_ml(
    integration_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> dict:
    """Manually pull live ML Product Ads data for one integration."""
    from app.services.marketing.ml_sync import sync_ml_integration

    return await sync_ml_integration(session, integration_id)


@router.post("/sync-ml-all")
async def sync_ml_all(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> list[dict]:
    """Loop over every ads-enabled ML integration."""
    from app.services.marketing.ml_sync import sync_all_ml_integrations

    return await sync_all_ml_integrations(session)


@router.post("/sync-amazon/{integration_id}")
async def sync_amazon(
    integration_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> dict:
    """Manually pull live Amazon Sponsored Products data for one integration."""
    from app.services.marketing.amazon_sync import sync_amazon_integration

    return await sync_amazon_integration(session, integration_id)


@router.post("/sync-amazon-all")
async def sync_amazon_all(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> list[dict]:
    """Loop over every ads-enabled Amazon integration."""
    from app.services.marketing.amazon_sync import sync_all_amazon_integrations

    return await sync_all_amazon_integrations(session)


@router.post("/sync-all")
async def sync_all_platforms(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> dict:
    """Sync every ads-enabled integration across Shopee + ML + Amazon. Each
    platform runs sequentially so a slow Amazon report doesn't block Shopee;
    each platform's failure is contained in its own block of the response."""
    from app.services.marketing.amazon_sync import sync_all_amazon_integrations
    from app.services.marketing.ml_sync import sync_all_ml_integrations
    from app.services.marketing.shopee_sync import sync_all_shopee_integrations

    shopee_results = await sync_all_shopee_integrations(session)
    ml_results = await sync_all_ml_integrations(session)
    amazon_results = await sync_all_amazon_integrations(session)
    return {
        "shopee": shopee_results,
        "mercadolivre": ml_results,
        "amazon": amazon_results,
    }


@router.post("/trigger-cycle/{account_id}")
async def trigger_cycle(
    account_id: UUID,
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> dict:
    result = await agent_decision_cycle(account_id)
    if result:
        return result
    if not get_settings().marketing_agente_simulado:
        return {"status": "skipped", "reason": "agente_simulado_desligado"}
    return {"status": "skipped", "reason": "agent_disabled"}


@router.post("/trigger-all")
async def trigger_all(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> list[dict]:
    rows = (
        await session.execute(
            select(MarketingAccount).where(
                MarketingAccount.agent_enabled.is_(True), _ATIVA
            )
        )
    ).scalars().all()
    out: list[dict] = []
    for acc in rows:
        r = await agent_decision_cycle(acc.id)
        if r:
            out.append(r)
    return out


# ─── SEED ──────────────────────────────────────────────────────────────


_MOCK_ACCOUNTS = [
    ("Poofy", "shopee", "celular", 6.0, 150, 342.50),
    ("Minas", "shopee", "celular", 7.0, 100, 128.30),
    ("Poofy", "shopee", "mala", 5.0, 200, 342.50),
    ("Minas", "shopee", "mala", 6.0, 120, 128.30),
    ("Poofy", "shopee", "eletro", 6.5, 100, 342.50),
    ("Inova", "ml", "celular", 7.0, 180, None),
    ("Nexus", "ml", "mala", 6.0, 150, None),
    ("Inova", "ml", "eletro", 7.5, 130, None),
    ("Kfa", "amazon", "celular", 8.0, 120, None),
    ("Kfa", "amazon", "mala", 7.0, 100, None),
]

_MOCK_PATTERNS = [
    ("peak_hour", "Sexta 19h-23h: vendas 60% acima da média", 0.95, {"dow": 4, "hour": 20}),
    ("slow_hour", "Segunda 8h-11h: ACOS 3x maior que a média", 0.87, {"dow": 0, "hour": 9}),
    ("peak_day", "Sábado: melhor dia da semana para Shopee", 0.82, {"dow": 5}),
    ("correlation", "Quando Shopee aquece, ML aquece 2h depois", 0.68, {}),
]

# (account_name, platform, department, campaign_name, status)
_MOCK_CAMPAIGNS = [
    # Kfa — Amazon — celular
    ("Kfa", "amazon", "celular", "SP - iPhone 15 Case", "active"),
    ("Kfa", "amazon", "celular", "SP - Screen Protector", "active"),
    ("Kfa", "amazon", "celular", "SP - Fast Charger", "paused"),
    # Kfa — Amazon — mala
    ("Kfa", "amazon", "mala", "SP - Mala Viagem G", "active"),
    ("Kfa", "amazon", "mala", "SP - Mochila Executiva", "active"),
    # Inova — ML — celular
    ("Inova", "ml", "celular", "Product Ads - Celulares", "active"),
    ("Inova", "ml", "celular", "Product Ads - Acessórios", "active"),
    # Inova — ML — eletro
    ("Inova", "ml", "eletro", "Product Ads - Eletrônicos", "active"),
    ("Inova", "ml", "eletro", "Product Ads - Informática", "reduced"),
    # Nexus — ML — mala
    ("Nexus", "ml", "mala", "Product Ads - Malas", "active"),
    ("Nexus", "ml", "mala", "Product Ads - Mochilas", "active"),
    # Minas — Shopee — celular
    ("Minas", "shopee", "celular", "Fone Bluetooth TWS", "active"),
    ("Minas", "shopee", "celular", "Smartwatch Fitness", "active"),
    # Poofy — Shopee — celular
    ("Poofy", "shopee", "celular", "Capinha Silicone Premium", "active"),
    ("Poofy", "shopee", "celular", "Película Vidro 3D", "active"),
    ("Poofy", "shopee", "celular", "Carregador Turbo 65W", "reduced"),
    # Poofy — Shopee — mala
    ("Poofy", "shopee", "mala", "Mala Bordo Rígida", "active"),
    ("Poofy", "shopee", "mala", "Mochila Notebook 15pol", "active"),
    # Minas — Shopee — mala
    ("Minas", "shopee", "mala", "Necessaire Viagem", "active"),
]


def _mock_campaign_metrics(platform: str, status: str) -> dict:
    """Mock 7d metrics matching the spec ranges:
      - active: spend R$100–600, revenue 10–20x spend (ACOS 5–10%),
        impressions 3k–15k.
      - reduced: same model but at ~55% scale.
      - paused/off: all zero.
      - credit only on Shopee (R$100–400); null otherwise."""
    if status in ("paused", "off"):
        return {
            "spend": 0.0, "revenue": 0.0, "impressions": 0, "acos": None,
            "credit": round(random.uniform(100, 400), 2) if platform == "shopee" else None,
        }
    spend = round(random.uniform(100, 600), 2)
    if status == "reduced":
        spend = round(spend * 0.55, 2)
    rev_multiplier = random.uniform(10, 20)
    revenue = round(spend * rev_multiplier, 2)
    acos = round(spend / revenue * 100, 1) if revenue > 0 else None
    impressions = random.randint(3000, 15000)
    if status == "reduced":
        impressions = int(impressions * 0.6)
    return {
        "spend": spend,
        "revenue": revenue,
        "impressions": impressions,
        "acos": acos,
        "credit": round(random.uniform(100, 400), 2) if platform == "shopee" else None,
    }


@router.post("/seed")
async def seed(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("marketing", "edit"))],
) -> dict:
    """Idempotent: accounts + base schedules + 30 days of metrics + recent
    decisions + 4 learned patterns per account. Re-runs are no-ops once
    the accounts exist.

    DEMONSTRAÇÃO: tudo aqui é inventado (random). Foi daqui que nasceram as 2
    contas "Kfa" falsas da Amazon. Desde 07/10/2026 só funciona com
    MARKETING_AGENTE_SIMULADO=true; desligado responde 409."""
    if not get_settings().marketing_agente_simulado:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "seed_desligado",
                "message": "Dados de demonstração desligados (MARKETING_AGENTE_SIMULADO).",
            },
        )
    existing = (
        await session.execute(select(func.count()).select_from(MarketingAccount))
    ).scalar_one()
    if existing == 0:
        for name, platform, dept, target, budget, credit in _MOCK_ACCOUNTS:
            session.add(
                MarketingAccount(
                    name=name, platform=platform, department=dept,
                    acos_target=target, daily_budget=float(budget),
                    agent_enabled=True, status="active",
                    credit_balance=credit, current_intensity=50,
                )
            )
        await session.commit()
        # Default schedules: 11–13 + 18–22 every day.
        accounts = (
            await session.execute(select(MarketingAccount))
        ).scalars().all()
        for acc in accounts:
            for dow in range(7):
                session.add(MarketingSchedule(account_id=acc.id, day_of_week=dow, start_hour=11, end_hour=13))
                session.add(MarketingSchedule(account_id=acc.id, day_of_week=dow, start_hour=18, end_hour=22))
        await session.commit()

    accounts = (
        await session.execute(
            select(MarketingAccount).order_by(MarketingAccount.platform, MarketingAccount.name)
        )
    ).scalars().all()

    # 30d metrics (4 snapshots per day) — skip accounts that already have >20 rows.
    now = datetime.now(UTC)
    metrics_created = 0
    for acc in accounts:
        n = (
            await session.execute(
                select(func.count())
                .select_from(MarketingMetric)
                .where(MarketingMetric.account_id == acc.id)
            )
        ).scalar_one()
        if n > 20:
            continue
        for days_back in range(30, 0, -1):
            for h in (9, 13, 18, 22):
                ts = (now - timedelta(days=days_back)).replace(
                    hour=h, minute=0, second=0, microsecond=0
                )
                dow = ts.weekday()
                base = 5.0 if h in (13, 18, 22) else 2.5
                if dow in (4, 5):
                    base *= 1.4
                elif dow == 0:
                    base *= 0.7
                if acc.department == "mala":
                    base *= 0.85
                elif acc.department == "eletro":
                    base *= 1.15
                sales = max(0.0, base + random.gauss(0, base * 0.3))
                impressions = int(sales * random.uniform(80, 150))
                clicks = int(impressions * random.uniform(0.02, 0.08))
                spend = round(clicks * random.uniform(0.3, 1.2), 2)
                revenue = round(sales * random.uniform(80, 200), 2)
                acos = round(spend / revenue * 100, 1) if revenue > 0 else None
                intensity = min(100, int(40 + (sales / max(1, base)) * 30))
                session.add(
                    MarketingMetric(
                        account_id=acc.id, timestamp=ts,
                        spend=spend, revenue=revenue,
                        impressions=impressions, clicks=clicks,
                        orders=int(sales), acos=acos, intensity=intensity,
                    )
                )
                metrics_created += 1
    await session.commit()

    # Patterns + recent decisions
    patterns_created = 0
    decisions_created = 0
    for acc in accounts:
        n_patt = (
            await session.execute(
                select(func.count())
                .select_from(MarketingPattern)
                .where(MarketingPattern.account_id == acc.id)
            )
        ).scalar_one()
        if n_patt == 0:
            for ptype, desc, conf, data in _MOCK_PATTERNS:
                session.add(
                    MarketingPattern(
                        account_id=acc.id, pattern_type=ptype, description=desc,
                        confidence=conf, data=data,
                        discovered_at=now - timedelta(days=random.randint(3, 30)),
                    )
                )
                patterns_created += 1
        n_dec = (
            await session.execute(
                select(func.count())
                .select_from(MarketingDecision)
                .where(MarketingDecision.account_id == acc.id)
            )
        ).scalar_one()
        if n_dec < 5:
            for hours_back in (1, 4, 7, 12, 22):
                ts = now - timedelta(hours=hours_back)
                intensity = random.randint(15, 95)
                if intensity > 75:
                    action = "increase_budget"
                    reasoning = f"Mercado em pico ({intensity}%). Aumentando budget."
                elif intensity < 25:
                    action = "disable_all"
                    reasoning = f"Mercado fraco ({intensity}%). Desligando para economizar."
                else:
                    action = "no_action"
                    reasoning = f"Mercado normal ({intensity}%). Mantendo configuração."
                session.add(
                    MarketingDecision(
                        account_id=acc.id, timestamp=ts, action=action,
                        reasoning=reasoning, params={},
                        market_intensity=intensity,
                        in_base_window=random.choice([True, False]),
                        acos_at_time=round(random.uniform(2, 14), 1),
                    )
                )
                decisions_created += 1
    await session.commit()

    # Campaigns + their 7d roll-up metrics. Skip accounts that already have a
    # campaign with the same name so re-running seed doesn't duplicate them.
    by_key: dict[tuple[str, str, str], MarketingAccount] = {
        (a.name, a.platform, a.department): a for a in accounts
    }
    campaigns_created = 0
    for name, platform, dept, camp_name, status_ in _MOCK_CAMPAIGNS:
        acc = by_key.get((name, platform, dept))
        if acc is None:
            continue
        already = (
            await session.execute(
                select(func.count())
                .select_from(MarketingCampaign)
                .where(
                    and_(
                        MarketingCampaign.account_id == acc.id,
                        MarketingCampaign.name == camp_name,
                    )
                )
            )
        ).scalar_one()
        if already:
            continue
        metrics_blob = _mock_campaign_metrics(platform, status_)
        session.add(
            MarketingCampaign(
                account_id=acc.id,
                name=camp_name,
                status=status_,
                **metrics_blob,
            )
        )
        campaigns_created += 1
    await session.commit()

    return {
        "status": "ok",
        "accounts": len(accounts),
        "metrics_created": metrics_created,
        "patterns_created": patterns_created,
        "decisions_created": decisions_created,
        "campaigns_created": campaigns_created,
    }
