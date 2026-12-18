"""Consulta da trilha de auditoria de ações na página Margem.

Lista quem (ou sistema) mudou situação, Saldo Final ou Observação de pedidos,
quando e de qual valor para qual. Só registra ações feitas PELO app — ver
`app/services/margem_audit.py`. Restrito ao dono da conta (require_owner).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_owner
from app.models import BlingOrder, MargemAudit, StoreInfo, User
from app.schemas.margem_audit import MargemAuditOut, MargemAuditPage
from app.services.quem_fez import nome_do_usuario

router = APIRouter(prefix="/api", tags=["margem-audit"])


@router.get("/margem-audit", response_model=MargemAuditPage)
async def list_margem_audit(
    session: Annotated[AsyncSession, Depends(get_session)],
    _owner: Annotated[User, Depends(require_owner)],
    pedido_bling: str | None = Query(None),
    acao: str | None = Query(None),
    origem: str | None = Query(None),
    mudado_por: UUID | None = Query(None),
    since: datetime | None = Query(None),
    until: datetime | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> MargemAuditPage:
    where = []
    if pedido_bling:
        # Aceita os dois números: o de hoje (chave da auditoria) ou o nº do
        # pedido NA PLATAFORMA (bling_orders.numeroloja, com índice). Os nº de
        # hoje com esse nº da plataforma vêm antes, numa consulta só, para o
        # filtro ser um IN simples (usa o índice de margem_audit.pedido_bling).
        pela_plataforma = (
            (
                await session.execute(
                    select(BlingOrder.numero)
                    .where(BlingOrder.numeroloja == pedido_bling, BlingOrder.numero.is_not(None))
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        where.append(
            MargemAudit.pedido_bling.in_(sorted({pedido_bling, *map(str, pela_plataforma)}))
        )
    if acao:
        where.append(MargemAudit.acao == acao)
    if origem:
        where.append(MargemAudit.origem == origem)
    if mudado_por:
        where.append(MargemAudit.mudado_por == mudado_por)
    if since:
        where.append(MargemAudit.created_at >= since)
    if until:
        where.append(MargemAudit.created_at < until)

    total = (
        await session.execute(
            select(func.count()).select_from(MargemAudit).where(and_(*where))
        )
    ).scalar_one()

    # Nº na plataforma e código da loja do pedido, por subconsultas ESCALARES
    # (uma linha do pedido por item no espelho: escalar não duplica a linha
    # nem muda o total). Junta por `numero`, não por bling_id (tipos diferentes).
    pedido_plataforma = (
        select(func.max(BlingOrder.numeroloja))
        .where(BlingOrder.numero == MargemAudit.pedido_bling)
        .correlate(MargemAudit)
        .scalar_subquery()
    )
    plataforma = (
        select(func.max(func.lower(StoreInfo.platform)))
        .select_from(BlingOrder)
        .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
        .where(BlingOrder.numero == MargemAudit.pedido_bling)
        .correlate(MargemAudit)
        .scalar_subquery()
    )

    rows = (
        await session.execute(
            select(
                MargemAudit,
                User,
                pedido_plataforma.label("pedido_plataforma"),
                plataforma.label("plataforma"),
            )
            .outerjoin(User, User.id == MargemAudit.mudado_por)
            .where(and_(*where))
            .order_by(MargemAudit.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()

    items = [
        MargemAuditOut(
            id=r.id,
            created_at=r.created_at,
            acao=r.acao,
            pedido_bling=r.pedido_bling,
            pedido_plataforma=numero_plataforma or None,
            plataforma=loja or None,
            bling_id=r.bling_id,
            sku=r.sku,
            valor_antigo=r.valor_antigo,
            valor_novo=r.valor_novo,
            origem=r.origem,
            mudado_por=r.mudado_por,
            mudado_por_nome=nome_do_usuario(quem) if quem is not None else None,
        )
        for r, quem, numero_plataforma, loja in rows
    ]
    return MargemAuditPage(items=items, total=int(total), limit=limit, offset=offset)
