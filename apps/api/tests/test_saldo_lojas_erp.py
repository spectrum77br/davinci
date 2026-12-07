"""Saldo das lojas pelo ERP (07/12/2026): o número das lojas sai do Disponível do ERP quando a
chave vale; sem a chave (ou sem o ERP) tudo segue com o número do Bling, como sempre foi.

O ERP destes testes é o app de verdade (erp_local) num SQLite temporário, ligado no lugar da rede;
o Redis é o de teste, em chaves só deste teste; a fila do arq é falsa.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.config import get_settings
from app.erp_local import saldo_lojas
from app.erp_local.api import create_app
from app.models import (
    BackgroundJob,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    ProductLink,
    User,
    UserRole,
    UserStatus,
)
from app.redis_client import redis
from app.routers import webhooks
from app.security.cipher import encrypt_json
from app.services import saldo_lojas_erp as svc
from app.services.marketplaces.base import SyncResult, SyncStatus
from app.services.marketplaces.bling import BlingClient
from app.services.sync_orchestrator import SyncOrchestrator

# --------------------------------------------------------------------------- cenário


@pytest_asyncio.fixture(autouse=True)
async def _chaves_do_teste(monkeypatch):
    marca = uuid.uuid4().hex[:8]
    monkeypatch.setattr(svc, "POR_SKU", f"teste:{marca}:saldo_lojas:sku")
    monkeypatch.setattr(svc, "POR_BLING", f"teste:{marca}:saldo_lojas:bling")
    yield
    await redis.delete(svc.POR_SKU, svc.POR_BLING)


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O ERP com o cenário de demonstração: demo.aparelho 8, demo.fone 5, demo.kit = 5."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


def _ligar(base, reserva="ligada", fisico="ligada"):
    with base.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado=? WHERE id=1", (reserva,))
        db.execute("UPDATE baixa_pedidos_meta SET estado=? WHERE id=1", (fisico,))
    if reserva == fisico == "ligada":
        saldo_lojas.ligar(base, "teste")


def _reservar(base, sku, quantidade):
    with base.connection() as db:
        db.execute(
            "UPDATE balances SET reserved=? WHERE sku=? AND depot='geral'", (str(quantidade), sku)
        )


@pytest.fixture
def fila():
    falsa = AsyncMock()
    falsa.enqueue_job = AsyncMock(return_value=type("J", (), {"job_id": "arq-1"}))
    with (
        patch("app.worker_pool.get_arq_sync_pool", AsyncMock(return_value=falsa)),
        patch("app.routers.webhooks.get_arq_sync_pool", AsyncMock(return_value=falsa)),
    ):
        yield falsa


@pytest_asyncio.fixture
async def user(db) -> User:
    u = User(
        open_id=f"email:sl-{uuid.uuid4().hex[:8]}@davinci-test.com",
        email=f"sl-{uuid.uuid4().hex[:8]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions={},
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _conta(db, user, platform) -> Integration:
    integ = Integration(
        user_id=user.id,
        platform=platform,
        name=f"conta-{uuid.uuid4().hex[:6]}",
        credentials=encrypt_json(
            {"access_token": "x", "shop_id": 1, "user_id": 1, "expires_at": 9999999999}
        ),
        status="active",
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


async def _produto(db, user, sku, *, stock, bling_id=None, situacao="A", loja=None, bling=None):
    """Um produto do DaVinci com o espelho em `stock`; `loja`/`bling` = contas para os vínculos."""
    p = Product(
        user_id=user.id,
        sku=sku,
        name=f"nome {sku}",
        situacao=situacao,
        stock=stock,
        bling_product_id=bling_id,
    )
    db.add(p)
    await db.flush()
    for integ in (bling, loja):
        if integ is None:
            continue
        db.add(
            ProductLink(
                user_id=user.id,
                product_id=p.id,
                integration_id=integ.id,
                platform=integ.platform,
                external_id=str(bling_id or uuid.uuid4().int % 10**9),
                external_sku=sku,
                stock=stock,
                last_sync_status=LinkSyncStatus.OK,
            )
        )
    await db.commit()
    await db.refresh(p)
    return p


async def _reler(db, produto) -> Product:
    return (
        await db.execute(
            select(Product)
            .where(Product.id == produto.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _jobs(db, produto) -> list[BackgroundJob]:
    todos = (await db.execute(select(BackgroundJob))).scalars().all()
    return [j for j in todos if (j.payload or {}).get("product_id") == str(produto.id)]


# --------------------------------------------------------------------------- regras puras


def test_o_limite_da_venda_e_o_mesmo_do_aviso_do_bling():
    assert svc.LIMITE_VENDA == webhooks.WEBHOOK_LOW_STOCK_LIMIT


@pytest.mark.parametrize(
    ("anterior", "novo", "vai"),
    [
        (10, 10, False),  # igual
        (0, 0, False),
        (10, 0, True),  # zerou: sempre
        (3, 9, True),  # subiu: sempre
        (0, 1, True),
        (20, 12, False),  # desceu com saldo alto: fica para a sincronização do dia
        (20, 6, False),
        (20, 5, True),  # desceu com saldo baixo: vai
        (4, 1, True),
    ],
)
def test_propaga_como_o_aviso_do_bling(anterior, novo, vai):
    assert svc.propaga(anterior, novo) is vai


def test_numero_vai_e_volta_do_redis_e_nunca_publica_negativo():
    assert svc.Numero.de_texto(svc.Numero(3, 5, 2).texto()) == svc.Numero(3, 5, 2)
    assert svc.Numero.de_texto(svc.Numero(4).texto()) == svc.Numero(4, None, None)
    assert svc.Numero.de_texto(None) is None and svc.Numero.de_texto("x|y|z") is None
    negativo = svc.Numero(-2, 3, 5)
    assert (negativo.publicar, negativo.reserva_do_espelho) == (0, 3)
    assert svc.Numero(4).reserva_do_espelho is None  # kit: não mexe na reserva do espelho


def test_casa_pelo_id_do_bling_antes_do_codigo():
    saldos = svc.saldos_da_leitura(
        {
            "saldos": {
                "a1": {"disponivel": 3, "fisico": 4, "reservado": 1, "bling_id": "77"},
                "b2": {"disponivel": 9, "fisico": None, "reservado": None, "bling_id": None},
                "ruim": {"disponivel": None},
                "": {"disponivel": 1},
            }
        }
    )
    assert len(saldos) == 2
    assert saldos.de("B2").disponivel == 9
    assert saldos.de("outro-codigo", 77).disponivel == 3  # renomeado no DaVinci: vale o id
    assert saldos.de("b2", 999).disponivel == 9  # id desconhecido: cai no código
    assert saldos.de("nao-tem", 999) is None and saldos.de(None) is None


# --------------------------------------------------------------------------- a rodada


@pytest.mark.asyncio
async def test_chave_desligada_nao_mexe_em_nada(db, user, erp, fila):
    p = await _produto(db, user, "demo.fone", stock=9)
    resumo = await svc.rodada(db)
    assert resumo == {"valendo": False, "chave": "desligada"}
    assert (await _reler(db, p)).stock == 9
    assert await svc.numero("demo.fone") is None and not await svc.todos()
    fila.enqueue_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_motor_pausado_tira_os_numeros_do_ar(db, user, erp, fila):
    _ligar(erp)
    await svc.rodada(db)
    assert (await svc.numero("demo.fone")).disponivel == 5
    _ligar(erp, reserva="pausada")
    assert (await svc.rodada(db))["valendo"] is False
    assert await svc.numero("demo.fone") is None


@pytest.mark.asyncio
async def test_ligada_acerta_o_espelho_e_manda_as_lojas_pela_regra(db, user, erp, fila):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    bling = await _conta(db, user, IntegrationPlatform.BLING)
    _reservar(erp, "demo.fone", 2)  # Disponível 3 (Físico 5 − Reservado 2)
    _ligar(erp)
    venda_baixa = await _produto(db, user, "demo.fone", stock=5, loja=ml, bling=bling)
    venda_alta = await _produto(db, user, "demo.aparelho", stock=12, loja=ml)  # ERP 8: adia
    reposicao = await _produto(db, user, "DEMO.KIT", stock=1, loja=ml)  # ERP 3, caixa diferente
    sem_anuncio = await _produto(db, user, "demo.fone", stock=9, bling=bling)
    excluido = await _produto(db, user, "demo.aparelho", stock=4, situacao="E", loja=ml)
    fora_do_erp = await _produto(db, user, "nao.existe.no.erp", stock=7, loja=ml)

    resumo = await svc.rodada(db)

    assert resumo["valendo"] is True and resumo["mudaram"] == 4
    assert (resumo["enviados"], resumo["adiados"], resumo["sem_anuncio"]) == (2, 1, 1)
    lido = await _reler(db, venda_baixa)
    assert (lido.stock, lido.reserved_stock) == (3, 2)  # espelho + reserva = Físico 5
    assert (await _reler(db, venda_alta)).stock == 8
    kit = await _reler(db, reposicao)
    assert (kit.stock, kit.reserved_stock) == (3, 0)  # kit: a reserva do espelho fica como está
    assert (await _reler(db, sem_anuncio)).stock == 3
    assert (await _reler(db, excluido)).stock == 4  # excluído já publica 0: não mexe
    assert (await _reler(db, fora_do_erp)).stock == 7  # o ERP não conhece: segue o Bling

    (job,) = await _jobs(db, venda_baixa)
    assert job.payload["trigger"] == "saldo_erp"
    assert (job.payload["anterior"], job.payload["stock"], job.total) == (5, 3, 2)
    assert job.arq_job_id == "arq-1"
    assert len(await _jobs(db, reposicao)) == 1
    assert not await _jobs(db, venda_alta) and not await _jobs(db, sem_anuncio)
    chamadas = [c.args for c in fila.enqueue_job.await_args_list]
    assert {c[0] for c in chamadas} == {"sync_product_run"}
    assert {c[3] for c in chamadas} == {str(venda_baixa.id), str(reposicao.id)}
    assert sorted(next(c[4] for c in chamadas if c[3] == str(venda_baixa.id))) == sorted(
        job.payload["link_ids"]
    )

    # Rodada seguinte sem mudança no ERP: nada de novo.
    fila.enqueue_job.reset_mock()
    de_novo = await svc.rodada(db)
    assert (de_novo["mudaram"], de_novo["so_reserva"]) == (0, 0)
    fila.enqueue_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_casa_o_produto_pelo_id_do_bling(db, user, erp, fila):
    with erp.connection() as banco:
        banco.execute(
            "INSERT INTO catalog_origin VALUES (?,?)",
            ("demo.fone", json.dumps({"bling_product_id": "55", "stock_state": "known"})),
        )
    _ligar(erp)
    renomeado = await _produto(db, user, "codigo.antigo", stock=0, bling_id=55)
    await svc.rodada(db)
    assert (await _reler(db, renomeado)).stock == 5
    assert (await svc.numero("qualquer", 55)).disponivel == 5


@pytest.mark.asyncio
async def test_so_a_reserva_mudou_acerta_o_espelho_sem_mandar(db, user, erp, fila):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _ligar(erp)
    p = await _produto(db, user, "demo.aparelho", stock=8, loja=ml)
    p.reserved_stock = 4
    await db.commit()
    resumo = await svc.rodada(db)
    assert (resumo["mudaram"], resumo["so_reserva"]) == (0, 1)
    assert (await _reler(db, p)).reserved_stock == 0
    fila.enqueue_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_teto_da_rodada_deixa_o_resto_para_a_seguinte(db, user, erp, fila, monkeypatch):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _ligar(erp)
    monkeypatch.setattr(svc, "MAX_POR_RODADA", 1)
    with erp.connection() as banco:
        banco.execute("UPDATE balances SET physical='0' WHERE sku='demo.fone'")
    zerou = await _produto(db, user, "demo.fone", stock=4, loja=ml)  # ERP 0
    subiu = await _produto(db, user, "demo.aparelho", stock=2, loja=ml)  # ERP 8

    primeira = await svc.rodada(db)
    assert (primeira["enviados"], primeira["para_a_proxima"]) == (1, 1)
    assert (await _reler(db, zerou)).stock == 0  # o zerado vai primeiro
    assert (await _reler(db, subiu)).stock == 2  # o espelho fica: a próxima rodada vê de novo

    segunda = await svc.rodada(db)
    assert (segunda["enviados"], segunda["para_a_proxima"]) == (1, 0)
    assert (await _reler(db, subiu)).stock == 8


@pytest.mark.asyncio
async def test_erp_fora_do_ar_nao_mexe_e_guarda_o_que_tinha(db, user, erp, fila, monkeypatch):
    _ligar(erp)
    await svc.rodada(db)
    p = await _produto(db, user, "demo.fone", stock=9)

    def _fora(_request):
        raise httpx.ConnectError("erp fora")

    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(_fora))
    assert await svc.rodada(db) == {"erp": "sem resposta"}
    assert (await _reler(db, p)).stock == 9
    assert (await svc.numero("demo.fone")).disponivel == 5  # vale até vencer (VALIDADE_S)
    assert 0 < await redis.ttl(svc.POR_SKU) <= svc.VALIDADE_S

    monkeypatch.setattr(
        svc, "_TRANSPORTE_ERP", httpx.MockTransport(lambda _r: httpx.Response(200, json={"x": 1}))
    )
    assert await svc.rodada(db) == {"erp": "sem resposta"}  # resposta que não dá para ler


# --------------------------------------------------------------------------- quem ainda lê o Bling


def _aviso(sku, bling_id, stock) -> bytes:
    return json.dumps(
        {
            "evento": "produto.estoque.alterado",
            "dados": {"id": bling_id, "codigo": sku, "estoque": {"saldoVirtualTotal": stock}},
        }
    ).encode()


async def _mandar_aviso(client, corpo: bytes):
    segredo = get_settings().bling_webhook_secret or "x"
    assinatura = "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return await client.post(
        "/api/webhooks/bling",
        content=corpo,
        headers={
            "X-Bling-Signature": assinatura,
            "X-Bling-Event": "produto.estoque.alterado",
            "X-Bling-Delivery": uuid.uuid4().hex,
            "Content-Type": "application/json",
        },
    )


@pytest.mark.asyncio
async def test_aviso_do_bling_usa_o_numero_do_erp_quando_a_chave_vale(db, client, user, fila):
    bling_id = uuid.uuid4().int % 10**9
    sku = f"sl-{uuid.uuid4().hex[:6]}"
    p = await _produto(db, user, sku, stock=3, bling_id=bling_id)
    await svc._guardar(svc.Saldos({sku: svc.Numero(3, 5, 2)}, {str(bling_id): svc.Numero(3, 5, 2)}))

    # O Bling diz 42; o ERP diz 3, igual ao espelho: nada vai às lojas e o espelho não vira 42.
    r = await _mandar_aviso(client, _aviso(sku, bling_id, 42))
    assert r.status_code == 200 and r.json().get("ignored") == "stock_unchanged"
    lido = await _reler(db, p)
    assert (lido.stock, lido.reserved_stock) == (3, 2)
    fila.enqueue_job.assert_not_awaited()

    # O ERP passou a dizer 0: o aviso seguinte zera o espelho e manda, com o número do ERP.
    await svc._guardar(svc.Saldos({sku: svc.Numero(0, 5, 5)}, {}))
    r = await _mandar_aviso(client, _aviso(sku, bling_id, 42))
    assert r.status_code == 200 and r.json().get("job_id")
    assert (await _reler(db, p)).stock == 0
    (job,) = await _jobs(db, p)
    assert (job.payload["stock"], job.payload["saldo"], job.payload["stock_bling"]) == (
        0,
        "erp",
        42,
    )


@pytest.mark.asyncio
async def test_aviso_do_bling_sem_a_chave_segue_o_bling(db, client, user, fila):
    bling_id = uuid.uuid4().int % 10**9
    sku = f"sl-{uuid.uuid4().hex[:6]}"
    p = await _produto(db, user, sku, stock=3, bling_id=bling_id)
    r = await _mandar_aviso(client, _aviso(sku, bling_id, 42))
    assert r.status_code == 200 and r.json().get("job_id")
    assert (await _reler(db, p)).stock == 42
    (job,) = await _jobs(db, p)
    assert job.payload["stock"] == 42 and "saldo" not in job.payload


class _Bling(BlingClient):
    """Bling falso: o produto está vivo e o saldo virtual de lá é `saldo`."""

    def __init__(self, saldo: int):
        super().__init__({"access_token": "t", "refresh_token": "r", "expires_at": 9999999999})
        self.saldo = saldo

    async def get_product_stock_smart(self, bling_product_id, sku=None):  # noqa: ANN001
        return {"stock": self.saldo, "raw": {"id": bling_product_id, "situacao": "A"}}


class _Loja:
    def __init__(self) -> None:
        self.envios: list[int] = []

    async def update_stock(self, link, qty, *, bling_store_id=None, force=False, **kw):
        self.envios.append(qty)
        return SyncResult(status=SyncStatus.OK, qty_before=link.stock, qty_after=qty)


@pytest.mark.asyncio
@pytest.mark.parametrize(("chave_vale", "esperado"), [(True, 3), (False, 42)])
async def test_envio_as_lojas_le_o_bling_mas_publica_o_do_erp(
    db, user, monkeypatch, chave_vale, esperado
):
    loja, bling = _Loja(), _Bling(42)
    monkeypatch.setattr(
        "app.services.sync_orchestrator.client_for",
        lambda platform, *a, **k: bling if platform == IntegrationPlatform.BLING else loja,
    )
    conta_loja = await _conta(db, user, IntegrationPlatform.SHOPEE)
    conta_bling = await _conta(db, user, IntegrationPlatform.BLING)
    bling_id = uuid.uuid4().int % 10**9
    sku = f"sl-{uuid.uuid4().hex[:6]}"
    p = await _produto(
        db, user, sku, stock=10, bling_id=bling_id, loja=conta_loja, bling=conta_bling
    )
    if chave_vale:
        await svc._guardar(svc.Saldos({sku: svc.Numero(3, 5, 2)}, {}))

    await SyncOrchestrator(db, user_id=user.id, force=True, force_bling_refresh=True).run([p])

    assert (await _reler(db, p)).stock == esperado
    assert loja.envios == [esperado]


@pytest.mark.asyncio
@pytest.mark.parametrize(("chave_vale", "esperado"), [(True, 3), (False, 14)])
async def test_carrefour_confirma_no_bling_mas_usa_o_numero_do_erp(
    db, user, monkeypatch, chave_vale, esperado
):
    from app.services.carrefour_stock_source import refresh_carrefour_stock_target

    sku = f"sl-{uuid.uuid4().hex[:6]}"
    bling_id = uuid.uuid4().int % 10**9
    conta_bling = await _conta(db, user, IntegrationPlatform.BLING)
    conta_loja = await _conta(db, user, IntegrationPlatform.CARREFOUR)
    p = await _produto(db, user, sku, stock=999, bling_id=bling_id, bling=conta_bling)
    alvo = ProductLink(
        user_id=user.id,
        product_id=p.id,
        integration_id=conta_loja.id,
        platform=IntegrationPlatform.CARREFOUR,
        external_id="123",
        external_sku=sku,
    )
    db.add(alvo)
    await db.commit()

    async def _produto_no_bling(self, ident):
        return {
            "id": bling_id,
            "codigo": sku,
            "situacao": "A",
            "estoque": {"saldoVirtualTotal": 14},
        }

    async def _cliente(self, integration):
        return BlingClient({})

    monkeypatch.setattr(BlingClient, "get_product", _produto_no_bling)
    monkeypatch.setattr(SyncOrchestrator, "_client", _cliente)
    if chave_vale:
        await svc._guardar(svc.Saldos({sku: svc.Numero(3, 5, 2)}, {}))

    assert await refresh_carrefour_stock_target(alvo.id) == esperado
    assert (await _reler(db, p)).stock == esperado
