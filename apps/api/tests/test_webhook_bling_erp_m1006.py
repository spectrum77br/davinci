"""M-1006 (Prévia 177, Fase 1, item 2): com BLING_API_BASE preenchido (o dia da troca, quando o
"Bling" é o ERP próprio), a rota /api/webhooks/bling só aceita o aviso do ERP ("erp-" + número,
assinado com o BLING_WEBHOOK_SECRET); o resto é ignorado sem gastar o dedupe. Sem a chave (hoje)
tudo segue igual.

O Redis é um de mentira em memória (o dedupe, o contador do alarme e o saldo do ERP): estes
testes não dependem de um Redis de verdade."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.redis_client as redis_client
from app.config import get_settings
from app.models import (
    BackgroundJob,
    BackgroundJobType,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    ProductLink,
    StockMovement,
    User,
    UserRole,
    UserStatus,
)
from app.routers import webhooks
from app.security.cipher import encrypt_json

SEGREDO = "segredo-de-teste-do-erp-m1006"
ERP_BASE = "http://127.0.0.1:8765/api/erp-local/bling/v3"


class RedisDeMentira:
    def __init__(self) -> None:
        self.dados: dict[str, Any] = {}

    async def set(self, key, value, nx=False, ex=None):  # noqa: ARG002
        if nx and key in self.dados:
            return None
        self.dados[key] = value
        return True

    async def get(self, key):
        return self.dados.get(key)

    async def incr(self, key):
        self.dados[key] = int(self.dados.get(key) or 0) + 1
        return self.dados[key]

    async def expire(self, key, ttl):  # noqa: ARG002
        return True

    async def hget(self, key, field):  # noqa: ARG002
        return None

    def dedupe(self) -> list[str]:
        return [k for k in self.dados if k.startswith("webhook:bling:dedupe:")]


@pytest.fixture(autouse=True)
def redis_falso(monkeypatch) -> RedisDeMentira:
    falso = RedisDeMentira()
    monkeypatch.setattr(webhooks, "redis", falso)
    monkeypatch.setattr(redis_client, "redis", falso)
    monkeypatch.setattr(get_settings(), "bling_webhook_secret", SEGREDO)
    return falso


@pytest.fixture
def troca(monkeypatch) -> None:
    """A chave do dia da troca: o cliente do Bling aponta para a API compatível do ERP."""
    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_BASE)


@pytest.fixture
def fila():
    pool = AsyncMock()
    pool.enqueue_job = AsyncMock(return_value=type("J", (), {"job_id": "arq-m1006"}))
    with (
        patch("app.routers.webhooks.get_arq_pool", return_value=pool),
        patch("app.routers.webhooks.get_arq_sync_pool", return_value=pool),
    ):
        yield pool


@pytest_asyncio.fixture
async def user(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:m1006-{uuid.uuid4().hex[:8]}@davinci-test.com",
        email=f"m1006-{uuid.uuid4().hex[:8]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions={},
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def produto(db: AsyncSession, user: User) -> Product:
    integ = Integration(
        user_id=user.id,
        platform=IntegrationPlatform.BLING,
        name="bling-m1006",
        credentials=encrypt_json({"access_token": "x", "expires_at": 9999999999}),
    )
    db.add(integ)
    await db.flush()
    bling_id = uuid.uuid4().int % 10**9
    p = Product(
        user_id=user.id,
        sku=f"m1006-{uuid.uuid4().hex[:6]}",
        name="produto do aviso",
        stock=10,
        bling_product_id=bling_id,
    )
    db.add(p)
    await db.flush()
    db.add(
        ProductLink(
            user_id=user.id,
            product_id=p.id,
            integration_id=integ.id,
            platform=IntegrationPlatform.BLING,
            external_id=str(bling_id),
            stock=10,
            last_sync_status=LinkSyncStatus.OK,
        )
    )
    await db.commit()
    await db.refresh(p)
    return p


def _assinar(corpo: bytes, segredo: str = SEGREDO) -> str:
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def _estoque(p: Product, saldo: int = 0) -> bytes:
    """O aviso de estoque como o ERP o monta (erp_local/bling_compat.py)."""
    return json.dumps(
        {
            "event": "estoque.alteracao",
            "dados": {
                "id": p.bling_product_id,
                "codigo": p.sku,
                "estoque": {"saldoVirtualTotal": float(saldo)},
                "produto": {"id": p.bling_product_id, "codigo": p.sku},
                "operacao": "S",
                "quantidade": 10.0,
                "saldoFisicoTotal": float(saldo),
                "saldoVirtualTotal": float(saldo),
                "observacao": "",
            },
        },
        sort_keys=True,
    ).encode()


def _pedido(numero: int) -> bytes:
    return json.dumps({"event": "pedido.alteracao", "dados": {"id": numero}}, sort_keys=True).encode()


async def _avisar(client: AsyncClient, corpo: bytes, *, entrega: str | None, assinatura=None):
    headers = {"Content-Type": "application/json"}
    if entrega is not None:
        headers["X-Bling-Delivery"] = entrega
    if assinatura is not None:
        headers["X-Bling-Signature"] = assinatura
    return await client.post("/api/webhooks/bling", content=corpo, headers=headers)


async def _jobs(db: AsyncSession, user: User) -> list[BackgroundJob]:
    return list(
        (await db.execute(select(BackgroundJob).where(BackgroundJob.created_by == user.id)))
        .scalars()
        .all()
    )


async def _movimentos(db: AsyncSession, p: Product) -> list[StockMovement]:
    return list(
        (await db.execute(select(StockMovement).where(StockMovement.sku == p.sku))).scalars().all()
    )


async def _estoque_de(db: AsyncSession, p: Product) -> int:
    await db.refresh(p)
    return p.stock


@pytest.mark.asyncio
async def test_com_a_troca_aviso_fora_do_erp_e_ignorado_sem_job_sem_estoque_e_sem_alarme(
    db, client, user, produto, redis_falso, fila, troca
):
    corpo = _estoque(produto, saldo=0)
    for entrega in (uuid.uuid4().hex, None, "bling-7"):
        r = await _avisar(client, corpo, entrega=entrega, assinatura=_assinar(corpo))
        assert r.status_code == 200, r.text
        assert r.json() == {"ack": True, "ignored": "fora_do_erp"}
    fila.enqueue_job.assert_not_awaited()
    assert await _jobs(db, user) == []
    assert await _movimentos(db, produto) == []
    assert await _estoque_de(db, produto) == 10
    assert redis_falso.dedupe() == []
    assert webhooks.SIG_FAIL_COUNTER_KEY not in redis_falso.dados


@pytest.mark.asyncio
async def test_com_a_troca_erp_com_assinatura_errada_leva_401_e_sobe_o_alarme(
    db, client, user, produto, redis_falso, fila, troca
):
    corpo = _estoque(produto, saldo=0)
    r = await _avisar(client, corpo, entrega="erp-7", assinatura="sha256=" + "0" * 64)
    assert r.status_code == 401
    assert redis_falso.dados[webhooks.SIG_FAIL_COUNTER_KEY] == 1
    ultimo = json.loads(redis_falso.dados[webhooks.SIG_FAIL_SNAPSHOT_KEY])
    assert ultimo["reason"] == "erp_assinatura_invalida" and ultimo["delivery"] == "erp-7"
    assert "signature" not in json.dumps(ultimo["bling_headers"]).lower()
    assert redis_falso.dedupe() == []
    assert await _movimentos(db, produto) == [] and await _estoque_de(db, produto) == 10
    fila.enqueue_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_com_a_troca_erp_sem_assinatura_leva_401(client, produto, redis_falso, fila, troca):
    corpo = _estoque(produto, saldo=0)
    r = await _avisar(client, corpo, entrega="erp-7")
    assert r.status_code == 401
    assert redis_falso.dados[webhooks.SIG_FAIL_COUNTER_KEY] == 1
    assert redis_falso.dedupe() == []


@pytest.mark.asyncio
async def test_com_a_troca_sem_segredo_todo_aviso_do_erp_leva_401(
    client, produto, redis_falso, fila, troca, monkeypatch
):
    monkeypatch.setattr(get_settings(), "bling_webhook_secret", "")
    corpo = _estoque(produto, saldo=0)
    for assinatura in (_assinar(corpo), _assinar(corpo, ""), None):
        r = await _avisar(client, corpo, entrega="erp-7", assinatura=assinatura)
        assert r.status_code == 401
    assert redis_falso.dados[webhooks.SIG_FAIL_COUNTER_KEY] == 3
    assert redis_falso.dedupe() == []


@pytest.mark.asyncio
async def test_com_a_troca_o_aviso_falso_nao_gasta_a_vaga_do_verdadeiro(
    db, client, user, produto, redis_falso, fila, troca
):
    corpo = _pedido(4401)
    falso = await _avisar(client, corpo, entrega="erp-7", assinatura=_assinar(corpo, "outro"))
    assert falso.status_code == 401
    certo = await _avisar(client, corpo, entrega="erp-7", assinatura=_assinar(corpo))
    assert certo.status_code == 200, certo.text
    assert certo.json()["kind"] == "pedido" and certo.json()["bling_order_id"] == 4401
    (job,) = await _jobs(db, user)
    assert job.type == BackgroundJobType.INGEST_BLING_ORDER
    # O mesmo aviso de novo é repetido do ERP: o dedupe de hoje vale.
    de_novo = await _avisar(client, corpo, entrega="erp-7", assinatura=_assinar(corpo))
    assert de_novo.json().get("duplicate") is True
    assert len(await _jobs(db, user)) == 1


@pytest.mark.asyncio
async def test_com_a_troca_o_aviso_certo_do_erp_segue_o_fluxo_de_hoje(
    db, client, user, produto, redis_falso, fila, troca
):
    # Pedido: vira o job de ler o pedido, como hoje.
    corpo = _pedido(4402)
    r = await _avisar(client, corpo, entrega="erp-8", assinatura=_assinar(corpo))
    assert r.status_code == 200, r.text
    (job,) = await _jobs(db, user)
    assert job.type == BackgroundJobType.INGEST_BLING_ORDER
    assert job.payload["bling_order_id"] == 4402 and job.payload["delivery_id"] == "erp-8"
    args = fila.enqueue_job.await_args.args
    assert args[0] == "ingest_bling_order_run" and args[1] == 4402
    # Estoque: o produto, o diário e a ida às lojas, como hoje.
    corpo = _estoque(produto, saldo=0)
    r = await _avisar(client, corpo, entrega="erp-9", assinatura=_assinar(corpo))
    assert r.status_code == 200, r.text
    assert r.json()["product_id"] == str(produto.id) and r.json()["delivery_id"] == "erp-9"
    assert await _estoque_de(db, produto) == 0
    (mov,) = await _movimentos(db, produto)
    assert (mov.tipo, mov.quantidade) == ("S", 10)
    assert fila.enqueue_job.await_args.args[0] == "sync_product_run"
    assert {j.type for j in await _jobs(db, user)} == {
        BackgroundJobType.INGEST_BLING_ORDER,
        BackgroundJobType.SYNC_PRODUCT,
    }
    assert webhooks.SIG_FAIL_COUNTER_KEY not in redis_falso.dados


@pytest.mark.asyncio
async def test_sem_a_troca_nada_muda_assinatura_errada_e_aviso_sem_erp_seguem_aceitos(
    db, client, user, produto, redis_falso, fila
):
    assert not get_settings().bling_api_base
    corpo = _estoque(produto, saldo=0)
    r = await _avisar(client, corpo, entrega=uuid.uuid4().hex, assinatura="sha256=" + "0" * 64)
    assert r.status_code == 200, r.text
    assert r.json()["product_id"] == str(produto.id)
    assert await _estoque_de(db, produto) == 0
    # A assinatura errada só conta no alarme, como sempre.
    assert redis_falso.dados[webhooks.SIG_FAIL_COUNTER_KEY] == 1
    assert len(redis_falso.dedupe()) == 1
    sem = await _avisar(client, _pedido(4403), entrega=None)
    assert sem.status_code == 200 and sem.json()["kind"] == "pedido"
