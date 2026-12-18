"""Sync router (Fase 4a).

Endpoints:
    POST /api/jobs/sync-all       — enqueue full sync run
    GET  /api/sync-logs           — paginated logs
    GET  /api/sync-logs/stats     — last-window aggregates
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, false, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user, require_permission, user_scope
from app.deps.team_scope import resolve_team_scope
from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    SyncLog,
    User,
)
from app.schemas.products import JobCreatedOut
from app.schemas.sync import (
    SyncAllIn,
    SyncLogOut,
    SyncLogPage,
    SyncLogStats,
)
from app.services.advisory_lock import (
    SYNC_NAMESPACE,
    _user_lock_key,
    recusar_se_massa_em_andamento,
)
from app.worker_pool import get_arq_pool, get_arq_sync_pool

logger = structlog.get_logger()
router = APIRouter(prefix="/api", tags=["sync"])


@router.post(
    "/jobs/sync-all",
    response_model=JobCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
async def enqueue_sync_all(
    body: SyncAllIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "edit"))],
) -> JobCreatedOut:
    # Exclusividade "só outro massa", GLOBAL (17/11/2026): recusa se já há
    # Sincronizar, Vincular, Atualizar, a noturna ou a varredura das 10h em
    # andamento, de QUALQUER pessoa. O sync individual por SKU NÃO passa por
    # aqui (continua livre).
    await recusar_se_massa_em_andamento(session)
    # Usuário de equipe (Londres/Israel/Marrocos) só envia para as contas da
    # equipe: o que veio no corpo é cortado pelo escopo, e "nenhuma" (null)
    # vira o escopo inteiro. Admin e quem não tem equipe: igual a antes (null =
    # todas as contas).
    integration_ids = body.integration_ids
    escopo = await resolve_team_scope(session, user)
    if not escopo.unrestricted:
        integration_ids = (
            [i for i in integration_ids if i in escopo.integration_ids]
            if integration_ids
            else sorted(escopo.integration_ids, key=str)
        )
        if not integration_ids:
            raise HTTPException(400, detail={"code": "sem_contas"})
    job = BackgroundJob(
        type=BackgroundJobType.SYNC_ALL,
        status=BackgroundJobStatus.PENDING,
        created_by=user.id,
        payload={
            "integration_ids": [str(i) for i in (integration_ids or [])],
            "product_ids": [str(p) for p in (body.product_ids or [])],
            "include_all_stock": bool(body.include_all_stock),
            "force": bool(body.force),
        },
    )
    session.add(job)
    await session.flush()

    pool = await get_arq_sync_pool()
    arq = await pool.enqueue_job(
        "sync_all_run",
        str(job.id),
        str(user.id),
        body.product_ids and [str(p) for p in body.product_ids],
        bool(body.include_all_stock),
        integration_ids and [str(i) for i in integration_ids],
        bool(body.force),
    )
    if arq is not None:
        job.arq_job_id = arq.job_id
    await session.commit()
    return JobCreatedOut(job_id=job.id)


@router.post("/sync/reset-lock")
async def reset_sync_lock(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "edit"))],
    force: bool = Query(False, description="If true, pg_terminate_backend on holders"),
) -> dict:
    """Inspect (and optionally clear) the per-user sync advisory lock.

    Mirrors SSH's `POST /api/sync/reset-lock`: in DaVinci the lock is a
    Postgres advisory lock keyed on `(SYNC_NAMESPACE, hash(user_id))`. It
    auto-releases when the holding session is checked back into the pool,
    so a stuck lock usually means a wedged worker connection. With
    `force=true`, we `pg_terminate_backend` the holders — last resort.
    """
    key = _user_lock_key(user.id)
    row = await session.execute(
        text(
            "SELECT pid, granted, mode FROM pg_locks "
            "WHERE locktype = 'advisory' "
            "AND classid = :ns AND objid = ((:k)::bigint & 4294967295)::int"
        ),
        {"ns": SYNC_NAMESPACE, "k": key},
    )
    holders = [{"pid": r.pid, "granted": r.granted, "mode": r.mode} for r in row.all()]

    terminated: list[int] = []
    if force and holders:
        for h in holders:
            try:
                await session.execute(
                    text("SELECT pg_terminate_backend(:pid)"), {"pid": h["pid"]}
                )
                terminated.append(h["pid"])
            except Exception as e:  # noqa: BLE001
                logger.warning("reset_sync_lock_term_failed", pid=h["pid"], err=str(e))

    return {
        "user_id": str(user.id),
        "key": key,
        "holders": holders,
        "forced": force,
        "terminated": terminated,
    }


@router.post(
    "/jobs/backfill-ml-stock",
    response_model=JobCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
async def enqueue_backfill_ml_stock(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "edit"))],
) -> JobCreatedOut:
    """One-shot repair (B2): re-fetch ML stock for links with stock=0 or
    last_sync_at=NULL. No outbound push."""
    job = BackgroundJob(
        type=BackgroundJobType.BACKFILL_ML_STOCK,
        status=BackgroundJobStatus.PENDING,
        created_by=user.id,
        payload={},
    )
    session.add(job)
    await session.flush()

    pool = await get_arq_pool()
    arq = await pool.enqueue_job("ml_backfill_run", str(job.id), str(user.id))
    if arq is not None:
        job.arq_job_id = arq.job_id
    await session.commit()
    return JobCreatedOut(job_id=job.id)


@router.post(
    "/jobs/refresh-bling-stock",
    response_model=JobCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
async def enqueue_refresh_bling_stock(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "edit"))],
) -> JobCreatedOut:
    """Manual quick path: pull stock from Bling /produtos page-by-page (100)
    and write to local products + product_links. No marketplace push.

    Gated on controle_estoque:edit (same as the "Recarregar"/sync-stocks
    button) so the stock-conferência operators can trigger it — não só admin."""
    job = BackgroundJob(
        type=BackgroundJobType.REFRESH_BLING_STOCK,
        status=BackgroundJobStatus.PENDING,
        created_by=user.id,
        payload={},
    )
    session.add(job)
    await session.flush()

    pool = await get_arq_sync_pool()
    arq = await pool.enqueue_job("refresh_bling_stock_run", str(job.id))
    if arq is not None:
        job.arq_job_id = arq.job_id
    await session.commit()
    return JobCreatedOut(job_id=job.id)


@router.get("/sync-logs", response_model=SyncLogPage)
async def list_sync_logs(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
    platform: str | None = Query(None),
    status_: str | None = Query(None, alias="status"),
    sku: str | None = Query(None),
    product_id: UUID | None = Query(None),
    since: datetime | None = Query(None),
    until: datetime | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> SyncLogPage:
    where = [user_scope(SyncLog, user)]
    # Escopo por equipe: não-admin com equipe(s) só vê os logs das integrações
    # das lojas da sua equipe (admin / sem-equipe = irrestrito).
    scope = await resolve_team_scope(session, user)
    if not scope.unrestricted:
        where.append(SyncLog.integration_id.in_(scope.integration_ids))
    if platform:
        # M-778 (11/12/2026): o filtro da tela oferece todas as plataformas do cadastro, e a coluna
        # só aceita os tipos de integração (enum integration_platform). Código que não é tipo de
        # integração (aliexpress, netshoes, site, plataforma nova) não tem log: lista vazia, em
        # vez do erro do banco.
        if platform in {p.value for p in IntegrationPlatform}:
            where.append(SyncLog.platform == platform)
        else:
            where.append(false())
    if status_:
        where.append(SyncLog.status == status_)
    if product_id:
        where.append(SyncLog.product_id == product_id)
    if since:
        where.append(SyncLog.created_at >= since)
    if until:
        where.append(SyncLog.created_at < until)
    if sku:
        where.append(
            SyncLog.product_id.in_(
                select(Product.id).where(
                    and_(user_scope(Product, user), Product.sku == sku)
                )
            )
        )

    total = (
        await session.execute(select(func.count()).select_from(SyncLog).where(and_(*where)))
    ).scalar_one()
    rows = (
        await session.execute(
            select(SyncLog)
            .where(and_(*where))
            .order_by(SyncLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return SyncLogPage(
        items=[SyncLogOut.model_validate(r, from_attributes=True) for r in rows],
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.get("/sync-logs/stats", response_model=SyncLogStats)
async def sync_logs_stats(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
    window_hours: int = Query(24, ge=1, le=168),
) -> SyncLogStats:
    cutoff = datetime.now(UTC) - timedelta(hours=window_hours)
    stats_where = [user_scope(SyncLog, user), SyncLog.created_at >= cutoff]
    scope = await resolve_team_scope(session, user)
    if not scope.unrestricted:
        stats_where.append(SyncLog.integration_id.in_(scope.integration_ids))
    rows = (
        await session.execute(
            select(SyncLog.platform, SyncLog.status, func.count())
            .where(and_(*stats_where))
            .group_by(SyncLog.platform, SyncLog.status)
        )
    ).all()

    totals = {s.value: 0 for s in LinkSyncStatus}
    by_platform: dict[str, dict[str, int]] = {}
    for plat, st, n in rows:
        plat_key = plat.value if plat is not None else "unknown"
        st_key = st.value
        totals[st_key] = totals.get(st_key, 0) + int(n)
        by_platform.setdefault(plat_key, {})[st_key] = int(n)

    return SyncLogStats(
        window_hours=window_hours,
        ok=totals.get("ok", 0),
        skipped=totals.get("skipped", 0),
        retryable=totals.get("retryable", 0),
        fatal=totals.get("fatal", 0),
        requires_review=totals.get("requires_review", 0),
        by_platform=by_platform,
    )


__all__ = ["router", "session_scope"]
