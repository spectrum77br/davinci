"""product_links router: batch delete (Item 4). M-1037 (17/12/2026): o POST /api/sync/product/{id}
(o recarregar da tela Produtos, Item 2) saiu com a tela; o `link_reconcile` tem os testes dele."""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Company,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Marketplace,
    Product,
    ProductLink,
    Store,
    StoreStatus,
    User,
    UserRole,
    UserStatus,
)
from app.security.cipher import encrypt_json


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:pl-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"pl-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _integration(
    db: AsyncSession, user: User, platform: IntegrationPlatform, marketplace: Marketplace
) -> Integration:
    company = Company(razao_social="ACME", apelido=f"acme-{uuid.uuid4().hex[:6]}")
    db.add(company)
    await db.flush()
    store = Store(
        company_id=company.id, marketplace=marketplace,
        status=StoreStatus.ACTIVE, bling_store_id=1,
    )
    db.add(store)
    await db.flush()
    integ = Integration(
        user_id=user.id,
        store_id=store.id,
        platform=platform,
        name=f"{platform.value}-acc",
        credentials=encrypt_json({"access_token": "x", "expires_at": 9999999999}),
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


# ------------------------------------------------------------ Item 4: bulk delete


@pytest.mark.asyncio
async def test_bulk_delete_product_links(
    db: AsyncSession, admin: User, client: AsyncClient, auth_as
):
    auth_as(admin)
    integ = await _integration(db, admin, IntegrationPlatform.SHOPEE, Marketplace.SHOPEE)
    p = Product(user_id=admin.id, sku="sku-bulk", name="p", stock=0, min_stock=0)
    db.add(p)
    await db.flush()
    links = [
        ProductLink(
            user_id=admin.id, product_id=p.id, integration_id=integ.id,
            store_id=integ.store_id, platform=IntegrationPlatform.SHOPEE,
            external_id=f"{i}", variation_id=f"{i}0", external_sku="sku-bulk",
            last_sync_status=LinkSyncStatus.OK,
        )
        for i in range(3)
    ]
    db.add_all(links)
    await db.commit()
    for link in links:
        await db.refresh(link)

    to_delete = [str(links[0].id), str(links[1].id)]
    r = await client.post("/api/product-links/bulk-delete", json={"link_ids": to_delete})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["deleted"] == 2
    assert set(body["deleted_ids"]) == set(to_delete)

    remaining = (await db.execute(select(ProductLink.id))).scalars().all()
    assert [str(x) for x in remaining] == [str(links[2].id)]


@pytest.mark.asyncio
async def test_bulk_delete_empty_list_rejected(
    db: AsyncSession, admin: User, client: AsyncClient, auth_as
):
    auth_as(admin)
    r = await client.post("/api/product-links/bulk-delete", json={"link_ids": []})
    assert r.status_code == 422  # min_length=1
