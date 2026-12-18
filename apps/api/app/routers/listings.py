"""Listing requests router (Fase 8).

M-1037 (17/12/2026): as rotas /api/listings (lista, ver, editar, apagar e o POST import) eram só
da tela Produtos › Anúncios, que saiu. Fica o /api/listing-requests; o job `import_listings_run`
continua no worker.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission, user_scope
from app.models import (
    IntegrationPlatform,
    ListingRequest,
    ListingRequestStatus,
    User,
)
from app.schemas.listings import (
    ListingRequestCreate,
    ListingRequestOut,
    ListingRequestPatch,
)

logger = structlog.get_logger()
router = APIRouter(prefix="/api", tags=["listings"])


# ------------------------------------------------------------- listing_requests

@router.get("/listing-requests", response_model=list[ListingRequestOut])
async def list_listing_requests(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("anuncios", "view"))],
    status_filter: str | None = Query(None, alias="status"),
) -> list[ListingRequestOut]:
    stmt = select(ListingRequest).where(user_scope(ListingRequest, user))
    if status_filter:
        try:
            s_enum = ListingRequestStatus(status_filter)
        except ValueError as e:
            raise HTTPException(400, detail={"code": "invalid_status"}) from e
        stmt = stmt.where(ListingRequest.status == s_enum)
    rows = (
        await session.execute(stmt.order_by(ListingRequest.created_at.desc()))
    ).scalars().all()
    return [ListingRequestOut.model_validate(r) for r in rows]


@router.post(
    "/listing-requests",
    response_model=ListingRequestOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_listing_request(
    body: ListingRequestCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("anuncios", "edit"))],
) -> ListingRequestOut:
    try:
        platform = IntegrationPlatform(body.platform)
    except ValueError as e:
        raise HTTPException(400, detail={"code": "invalid_platform"}) from e
    row = ListingRequest(
        user_id=user.id,
        platform=platform,
        sku=body.sku,
        product_name=body.product_name,
        description=body.description,
        requested_price=body.requested_price,
        category=body.category,
        notes=body.notes,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ListingRequestOut.model_validate(row)


@router.patch("/listing-requests/{request_id}", response_model=ListingRequestOut)
async def patch_listing_request(
    request_id: UUID,
    body: ListingRequestPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("anuncios", "edit"))],
) -> ListingRequestOut:
    row = (
        await session.execute(
            select(ListingRequest).where(
                and_(
                    ListingRequest.id == request_id,
                    user_scope(ListingRequest, user),
                )
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "listing_request_not_found"})
    data = body.model_dump(exclude_unset=True)
    if "status" in data and data["status"] is not None:
        try:
            data["status"] = ListingRequestStatus(data["status"])
        except ValueError as e:
            raise HTTPException(400, detail={"code": "invalid_status"}) from e
    for k, v in data.items():
        setattr(row, k, v)
    await session.commit()
    await session.refresh(row)
    return ListingRequestOut.model_validate(row)


@router.delete(
    "/listing-requests/{request_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_listing_request(
    request_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("anuncios", "delete"))],
) -> None:
    res = await session.execute(
        delete(ListingRequest).where(
            and_(
                ListingRequest.id == request_id,
                user_scope(ListingRequest, user),
            )
        )
    )
    if res.rowcount == 0:
        raise HTTPException(404, detail={"code": "listing_request_not_found"})
    await session.commit()
    return None
