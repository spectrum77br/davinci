"""M-258: cada tag vê só a sua movimentação.

O ✓ da aba Estoque (POST /api/estoque/check section=estoque) só aceita SKU das tags de quem não é
administrador (a mesma cláusula da lista), e o /api/auth/me traz `erp_movimentacao` (o segundo nível
do Estoque), que fica false enquanto a chave única estiver ligada.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import select

from app.models import Product, StockCheck, User, UserRole, UserStatus
from app.services import estoque_movimentacao

DIA = date(2026, 12, 1)
EDITA = {"controle_estoque": {"view": True, "edit": True, "delete": False}}


async def _usuario(db, role=UserRole.USER, tags=("pi",), perms=EDITA) -> User:
    sufixo = uuid.uuid4().hex[:6]
    u = User(
        open_id=f"email:m258-{sufixo}@davinci-test.com",
        email=f"m258-{sufixo}@davinci-test.com",
        role=role,
        status=UserStatus.ACTIVE,
        permissions=perms,
        stock_tags=list(tags),
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _produtos(db, dono: User) -> None:
    for sku in ("m258a.pi", "m258a.ci"):
        db.add(
            Product(
                user_id=dono.id, sku=sku, name=sku, stock=5, min_stock=0, situacao="A",
                formato="S",
            )
        )
    await db.commit()


async def _ticar(client, sku):
    return await client.post(
        "/api/estoque/check",
        params={
            "section": "estoque", "reference_id": sku, "reference_date": DIA.isoformat(),
            "conferido": "true",
        },
    )


@pytest.mark.asyncio
async def test_operador_so_confere_sku_da_sua_tag(db, client, auth_as):
    pi = await _usuario(db)
    await _produtos(db, pi)
    auth_as(pi)
    assert (await _ticar(client, "m258a.pi")).status_code == 200
    r = await _ticar(client, "m258a.ci")
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"})
    # SKU que nem existe também não entra.
    assert (await _ticar(client, "naoexiste.pi")).status_code == 403
    gravados = (
        await db.execute(select(StockCheck.reference_id).where(StockCheck.user_id == pi.id))
    ).scalars().all()
    assert gravados == ["m258a.pi"]


@pytest.mark.asyncio
async def test_administrador_confere_qualquer_sku(db, client, auth_as):
    adm = await _usuario(db, role=UserRole.ADMIN, tags=())
    await _produtos(db, adm)
    auth_as(adm)
    assert (await _ticar(client, "m258a.ci")).status_code == 200
    assert (await _ticar(client, "m258a.pi")).status_code == 200


@pytest.mark.asyncio
async def test_me_traz_erp_movimentacao_so_com_a_chave_desligada(
    db, client, auth_as, monkeypatch
):
    pi = await _usuario(db)
    auth_as(pi)
    # A chave foi ligada (03/12); desligada de novo, ninguém entra pela tag.
    monkeypatch.setattr(estoque_movimentacao, "SO_ADMINISTRADOR", True)
    me = (await client.get("/api/auth/me")).json()
    assert me["erp"] is False and me["erp_movimentacao"] is False
    monkeypatch.setattr(estoque_movimentacao, "SO_ADMINISTRADOR", False)
    me = (await client.get("/api/auth/me")).json()
    assert me["erp"] is False and me["erp_movimentacao"] is True
    sem_tag = await _usuario(db, tags=())
    auth_as(sem_tag)
    assert (await client.get("/api/auth/me")).json()["erp_movimentacao"] is False
    adm = await _usuario(db, role=UserRole.ADMIN)
    auth_as(adm)
    assert (await client.get("/api/auth/me")).json()["erp_movimentacao"] is False
