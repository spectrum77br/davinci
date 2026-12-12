"""M-778 (11/12/2026) — Sync logs › filtro Plataforma com todas as do cadastro.

A tela oferece todas as plataformas do cadastro (Cadastros › Contas › Plataforma), e a coluna
`sync_logs.platform` só aceita os tipos de integração (enum `integration_platform`). Escolher uma
que não é tipo de integração (AliExpress, Netshoes, Site, plataforma nova) dá a tabela vazia, como
o texto pede — não o erro do banco (500). As do enum filtram como antes.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserRole, UserStatus
from app.models.enums import IntegrationPlatform, LinkSyncStatus, SyncLogAction
from app.models.sync_log import SyncLog


async def _admin(db: AsyncSession) -> User:
    email = f"m778-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}", email=email,
        role=UserRole.ADMIN, status=UserStatus.ACTIVE,
        permissions={}, sales_teams=None,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.mark.asyncio
async def test_plataforma_sem_log_da_lista_vazia_e_nao_500(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None],
) -> None:
    admin = await _admin(db)
    agora = datetime.now(UTC)
    for i, plat in enumerate([IntegrationPlatform.ML, IntegrationPlatform.ML, IntegrationPlatform.SHOPEE, IntegrationPlatform.BLING]):
        db.add(SyncLog(
            user_id=admin.id, created_at=agora - timedelta(minutes=i), platform=plat,
            action=SyncLogAction.UPDATE_STOCK, status=LinkSyncStatus.OK,
        ))
    await db.commit()
    auth_as(admin)

    # As do enum filtram como antes.
    r = await client.get("/api/sync-logs", params={"platform": "ml"})
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 2
    assert {x["platform"] for x in r.json()["items"]} == {"ml"}
    r = await client.get("/api/sync-logs", params={"platform": "bling"})
    assert r.status_code == 200 and r.json()["total"] == 1
    # Sem filtro: todos.
    r = await client.get("/api/sync-logs")
    assert r.status_code == 200 and r.json()["total"] == 4

    # Do cadastro, mas não é tipo de integração (e plataforma nova): tabela vazia.
    for codigo in ("aliexpress", "netshoes", "site", "plataforma-teste"):
        r = await client.get("/api/sync-logs", params={"platform": codigo})
        assert r.status_code == 200, (codigo, r.text)
        assert r.json()["total"] == 0 and r.json()["items"] == [], codigo
