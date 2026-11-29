"""Pedidos 2 › resumo do pedido: Frete da plataforma (M-179 item 8, contrato §7.4).

GET /api/pedidos-venda/{numero}/frete devolve o `venda_frete` da Conciliação pelo `pedido_bling`
(310854 → 135,75 e 310526 → 203,63 na produção em 29/11/2026), `null` sem linha ou sem cálculo,
422 fora de `^[0-9]{1,20}$` e 403 `erp_sem_acesso` para quem não vê o Pedidos 2. Só leitura.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ConciliacaoPedido,
    Integration,
    IntegrationPlatform,
    User,
    UserRole,
    UserStatus,
)
from app.security.cipher import encrypt_json
from app.services import erp_acesso

pytestmark = pytest.mark.asyncio


async def _user(db: AsyncSession, nome: str, role: UserRole) -> User:
    email = f"{nome}-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, name=nome, role=role, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _conciliacao(db: AsyncSession, dono: User) -> None:
    integ = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform.ML,
        name="marquezini",
        status="active",
        credentials=encrypt_json({"access_token": "x"}),
    )
    db.add(integ)
    await db.flush()
    for pedido, frete in (
        ("310854", Decimal("135.75")),
        ("310526", Decimal("203.63")),
        ("311299", None),
    ):
        db.add(
            ConciliacaoPedido(
                integration_id=integ.id,
                platform=IntegrationPlatform.ML,
                pedido_bling=pedido,
                venda_frete=frete,
            )
        )
    await db.commit()


async def test_frete_da_plataforma_pela_conciliacao(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, monkeypatch
):
    admin = await _user(db, "harry", UserRole.ADMIN)
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({admin.email}))
    await _conciliacao(db, admin)
    antes = (await db.execute(select(func.count()).select_from(ConciliacaoPedido))).scalar_one()
    auth_as(admin)
    for numero, frete in (("310854", 135.75), ("310526", 203.63), ("311299", None), ("1", None)):
        r = await client.get(f"/api/pedidos-venda/{numero}/frete")
        assert r.status_code == 200, r.text
        assert r.json() == {"numero": numero, "frete_plataforma": frete}
    for ruim in ("31a854", "1" * 21, "%20310854"):
        r = await client.get(f"/api/pedidos-venda/{ruim}/frete")
        assert r.status_code == 422, (ruim, r.text)
        assert r.json()["detail"]["code"] == "numero_invalido"
        assert "Bling" not in r.json()["detail"]["message"]
    depois = (await db.execute(select(func.count()).select_from(ConciliacaoPedido))).scalar_one()
    assert depois == antes


async def test_so_quem_ve_o_pedidos_2(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, monkeypatch
):
    liberado = await _user(db, "liberado", UserRole.ADMIN)
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({liberado.email}))
    for fora in (await _user(db, "admin", UserRole.ADMIN), await _user(db, "user", UserRole.USER)):
        auth_as(fora)
        r = await client.get("/api/pedidos-venda/310854/frete")
        assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}
