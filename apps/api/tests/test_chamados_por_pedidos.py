"""Pedidos 2 › coluna e filtro Chamado (M-175 item 4, contrato §7.5): POST /api/chamados/por-pedidos

Pelo número do sistema OU do marketplace devolve o chamado de cada pedido (aberto vence; entre
resolvidos, o mais recente), com número, origem e o nome da origem da aba Chamados; sem números,
todos os pedidos com chamado. A cerca da equipe é a de sempre (`_clausula_do_usuario`). Só lê.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlingOrder,
    Chamado,
    ChamadoPedido,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)

pytestmark = pytest.mark.asyncio

ROTA = "/api/chamados/por-pedidos"
AGORA = datetime(2026, 11, 29, 19, 0, tzinfo=UTC)


async def _user(db: AsyncSession, nome: str, *, role=UserRole.USER, equipes=None, perm=True):
    email = f"{nome}-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        name=nome,
        role=role,
        status=UserStatus.ACTIVE,
        permissions={"chamados": {"view": True}} if perm else {},
        sales_teams=equipes,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


def _pedido(numero: str, loja: str) -> BlingOrder:
    return BlingOrder(
        bling_id=int(numero),
        numero=numero,
        numeroloja=f"MK{numero}",
        loja=loja,
        situacao="6",
        item_index=0,
        item_codigo=f"sku{numero}",
        item_descricao=f"produto {numero}",
        item_quantidade=1,
        data=AGORA - timedelta(days=2),
    )


def _chamado(pedido, mk, plataforma, conta, origem, protocolo, *, resolvido=None, dias=1):
    return Chamado(
        data=(AGORA - timedelta(days=dias)).date(),
        pedido_bling=pedido,
        pedido_marketplace=mk,
        plataforma=plataforma,
        conta=conta,
        origem=origem,
        canal="manual",
        chamado=protocolo,
        resolvido=resolvido is not None,
        resolvido_at=None if resolvido is None else AGORA - timedelta(days=resolvido),
        created_at=AGORA - timedelta(days=dias),
    )


@pytest_asyncio.fixture
async def cenario(db: AsyncSession) -> dict:
    """A  876001 (ML aguiar, Londres) aberto, devolução — e A2 resolvido antes (A vence)
    B  876002 (Shopee vortan, Israel) resolvido há 1 dia — e B2 resolvido há 5 dias (B vence)
    C  lote da Logística: 876090 (fora do espelho) + 876003 (ML aguiar) + 876004, aberto
    D  sem pedido no sistema, só o do marketplace MKSOLO, conta "Shopee vortan" (Israel)"""
    admin = await _user(db, "admin", role=UserRole.ADMIN)
    for plataforma, conta, loja, equipe in (
        ("ml", "aguiar", "8821", 101),
        ("shopee", "vortan", "8824", 102),
    ):
        db.add(
            StoreInfo(
                user_id=admin.id,
                platform=plataforma,
                account_name=conta,
                bling_store_id=loja,
                sales_team=equipe,
            )
        )
    db.add_all([_pedido("876001", "8821"), _pedido("876002", "8824"), _pedido("876003", "8821")])
    linhas = {
        "A": _chamado("876001", "MK876001", "ml", "aguiar", "devolucao", "2611070MEUH6DQQ"),
        "A2": _chamado(
            "876001", "MK876001", "ml", "aguiar", "margem", "VELHO", resolvido=3, dias=9
        ),
        "B": _chamado(
            "876002", "MK876002", "shopee", "vortan", "margem", None, resolvido=1, dias=8
        ),
        "B2": _chamado(
            "876002", "MK876002", "shopee", "vortan", "vendas", "B2", resolvido=5, dias=7
        ),
        "C": _chamado("876090", None, "ml", "aguiar", "logistica", "LOTE-1"),
        "D": _chamado(None, "MKSOLO", None, "Shopee vortan", "melhor_envio", "ME-77"),
    }
    db.add_all(linhas.values())
    await db.flush()
    db.add_all(
        [
            ChamadoPedido(
                chamado_id=linhas["C"].id, pedido_bling="876003", pedido_marketplace="MK876003"
            ),
            ChamadoPedido(chamado_id=linhas["C"].id, pedido_bling="876004"),
        ]
    )
    await db.commit()
    return {
        "admin": admin,
        "londres": await _user(db, "londres", equipes=[101]),
        "israel": await _user(db, "israel", equipes=[102]),
        "sem_permissao": await _user(db, "sem-permissao", perm=False),
    }


async def _pedidos(client: AsyncClient, numeros) -> dict:
    r = await client.post(ROTA, json={"numeros": numeros})
    assert r.status_code == 200, r.text
    return r.json()["pedidos"]


async def test_por_numero_do_sistema_ou_do_marketplace(
    client: AsyncClient, auth_as: Callable, cenario: dict, db: AsyncSession
):
    antes = (await db.execute(select(func.count()).select_from(Chamado))).scalar_one()
    auth_as(cenario["admin"])
    pedidos = await _pedidos(client, ["876001", "MK876002", "876003", " 876004", "999", "MKSOLO"])
    assert set(pedidos) == {"876001", "MK876002", "876003", " 876004", "MKSOLO"}
    assert pedidos["876001"] == {
        "estado": "aberto",
        "chamado": "2611070MEUH6DQQ",
        "origem": "devolucao",
        "origem_nome": "Devolução",
        "pedido_bling": "876001",
        "pedido_marketplace": "MK876001",
    }
    # Entre resolvidos, o mais recente.
    assert pedidos["MK876002"]["estado"] == "resolvido"
    assert pedidos["MK876002"]["chamado"] is None and pedidos["MK876002"]["origem_nome"] == "Margem"
    # Chamado em lote: cada pedido do lote, com os números dele.
    assert pedidos["876003"] == {
        "estado": "aberto",
        "chamado": "LOTE-1",
        "origem": "logistica",
        "origem_nome": "Logística",
        "pedido_bling": "876003",
        "pedido_marketplace": "MK876003",
    }
    assert pedidos[" 876004"]["chamado"] == "LOTE-1"
    assert pedidos[" 876004"]["pedido_marketplace"] is None
    assert pedidos["MKSOLO"]["origem_nome"] == "Melhor Envio"
    assert pedidos["MKSOLO"]["pedido_bling"] is None
    assert await _pedidos(client, []) == {}
    depois = (await db.execute(select(func.count()).select_from(Chamado))).scalar_one()
    assert depois == antes


async def test_sem_numeros_todos_os_pedidos_com_chamado_na_cerca_da_equipe(
    client: AsyncClient, auth_as: Callable, cenario: dict
):
    auth_as(cenario["admin"])
    todos = await _pedidos(client, None)
    assert set(todos) == {"876001", "876002", "876090", "876003", "876004", "MKSOLO"}
    assert todos["876001"]["chamado"] == "2611070MEUH6DQQ"
    assert todos["876002"]["chamado"] is None  # B: resolvido há 1 dia, mais recente que B2
    auth_as(cenario["londres"])
    assert set(await _pedidos(client, None)) == {"876001", "876090", "876003", "876004"}
    assert set(await _pedidos(client, ["876002", "MKSOLO", "876001"])) == {"876001"}
    auth_as(cenario["israel"])
    assert set(await _pedidos(client, None)) == {"876002", "MKSOLO"}
    assert await _pedidos(client, ["876001", "876003"]) == {}


async def test_permissao_e_tamanho(client: AsyncClient, auth_as: Callable, cenario: dict):
    auth_as(cenario["sem_permissao"])
    assert (await client.post(ROTA, json={"numeros": None})).status_code == 403
    auth_as(cenario["admin"])
    r = await client.post(ROTA, json={"numeros": ["1"] * 20001})
    assert r.status_code == 422
    r = await client.post(ROTA, json={"numeros": ["9" * 61]})
    assert r.status_code == 422
    assert (await client.post(ROTA, json={"numeros": ["1"] * 20000})).status_code == 200
