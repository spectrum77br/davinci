"""listing_requests router (Fase 8). M-1037 (17/12/2026): as rotas /api/listings saíram com a tela
Produtos › Anúncios; fica o /api/listing-requests."""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    User,
    UserRole,
    UserStatus,
)

PERM_VIEW = {"anuncios": {"view": True, "edit": False, "delete": False}}
PERM_EDIT = {"anuncios": {"view": True, "edit": True, "delete": False}}
PERM_FULL = {"anuncios": {"view": True, "edit": True, "delete": True}}


@pytest_asyncio.fixture
async def user_full(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:lst-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"lst-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions=PERM_FULL,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


# ------------------------------------------------------------------- requests


@pytest.mark.asyncio
async def test_listing_request_crud(client, auth_as, db, user_full):
    auth_as(user_full)
    r = await client.post(
        "/api/listing-requests",
        json={
            "platform": "shopee",
            "product_name": "New Widget",
            "sku": "NEW-1",
            "requested_price": 1990,
        },
    )
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["status"] == "pending"

    r = await client.get("/api/listing-requests")
    assert len(r.json()) == 1

    r = await client.patch(
        f"/api/listing-requests/{rid}", json={"status": "completed"}
    )
    assert r.status_code == 200
    assert r.json()["status"] == "completed"

    r = await client.get("/api/listing-requests?status=pending")
    assert r.json() == []

    r = await client.delete(f"/api/listing-requests/{rid}")
    assert r.status_code == 204


@pytest.mark.asyncio
async def test_listing_request_invalid_platform(client, auth_as, user_full):
    auth_as(user_full)
    r = await client.post(
        "/api/listing-requests",
        json={"platform": "bogus", "product_name": "x"},
    )
    assert r.status_code == 400


# ------------------------------------------------------------- permissions gate


@pytest.mark.asyncio
async def test_listing_requests_view_requires_anuncios_permission(
    client, auth_as, db
):
    u = User(
        open_id=f"email:np-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"np-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions={},
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)

    auth_as(u)
    r = await client.get("/api/listing-requests")
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_listing_requests_require_auth(client):
    r = await client.get("/api/listing-requests")
    assert r.status_code == 401
