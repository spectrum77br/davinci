"""O CEP da entrega que a loja diz (dono, 30/11/2026 — pedido 311099).

O cliente mudou o endereço na Shopee depois da compra; o Bling ficou com o CEP
antigo (02730-020) e a etiqueta saiu com o novo (02849-020). O shipment check
passa a ler o CEP do destinatário na MESMA leitura em que já vê o Flex e o
prazo (ML: `receiver_address.zip_code` do `/shipments`; Shopee:
`recipient_address.zipcode` do `get_order_detail` em lote) e guarda SÓ o CEP.

Aqui: a leitura nas duas plataformas sem chamada a mais; nenhum outro dado
pessoal (nome, rua, telefone, CPF) chega ao banco ou ao log; o robô de envio
segue igual quando ler o CEP falha; o `tracken.alvos` manda os dois CEPs.
Nenhuma chamada real: clientes falsos e respx.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import date, datetime
from types import SimpleNamespace

import httpx
import pytest
import respx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.models import (
    BlingOrder,
    Company,
    FlexPedido,
    Integration,
    IntegrationPlatform,
    Logistica,
    Marketplace,
    PedidoCepLoja,
    Store,
    StoreStatus,
    User,
    UserRole,
    UserStatus,
)
from app.security.cipher import encrypt_json
from app.services import cep_loja
from app.services import marketplace_shipment_check as check
from app.services.marketplaces import shopee as shopee_mod
from app.services.marketplaces.shopee import ShopeeClient

# Dados pessoais de mentira: nenhum pode chegar ao banco nem ao log.
_NOME = "Fulana Cliente Teste"
_RUA = "Rua das Hortensias Teste"
_COMPLEMENTO = "Apto 12 Bloco Teste"
_FONE = "5511987654321"
_CPF = "12345678909"
_PESSOAIS = (_NOME, _RUA, _COMPLEMENTO, _FONE, _CPF)

# O envio do ML como o sweep recebe (formato antigo, sem `x-format-new`).
_ML_ENVIO = {
    "status": "ready_to_ship",
    "substatus": "printed",
    "logistic": {"mode": "me2", "type": "self_service"},
    "receiver_address": {
        "address_line": f"{_RUA} 123",
        "street_name": _RUA,
        "street_number": "123",
        "comment": _COMPLEMENTO,
        "zip_code": "02849020",
        "city": {"name": "São Paulo"},
        "state": {"id": "BR-SP"},
        "receiver_name": _NOME,
        "receiver_phone": _FONE,
    },
}
# O pedido da Shopee como o get_order_detail devolve com `recipient_address`.
_SHOPEE_311099 = {
    "order_sn": "261129H3YNSY25",
    "order_status": "READY_TO_SHIP",
    "update_time": 1764500000,
    "ship_by_date": 1764557998,
    "shipping_carrier": "Shopee Entrega Direta",
    "package_list": [{"package_number": "P1", "logistics_channel_id": 90022}],
    "recipient_address": {
        "name": _NOME,
        "phone": _FONE,
        "town": "",
        "district": "Vila Teste",
        "city": "São Paulo",
        "state": "São Paulo",
        "region": "BR",
        "zipcode": "02849-020",
        "full_address": f"{_RUA}, 123, {_COMPLEMENTO}, Vila Teste, São Paulo, SP, 02849-020",
    },
    "buyer_cpf_id": _CPF,
}


def _sem_dado_pessoal(coisa) -> None:
    texto = json.dumps(coisa, default=str, ensure_ascii=False)
    for dado in _PESSOAIS:
        assert dado not in texto, f"dado pessoal vazou: {dado}"


# ─── o CEP em si ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("02849020", "02849020"),
        ("02849-020", "02849020"),
        (" 02849 020 ", "02849020"),
        ("0284*-***", None),  # a Shopee mascara depois de PROCESSED
        ("*****", None),
        ("2849020", None),  # 7 dígitos (zero da frente perdido)
        ("028490201", None),
        ("", None),
        (None, None),
        ({"zip": "02849020"}, None),
    ],
)
def test_normalizar(valor, esperado):
    assert cep_loja.normalizar(valor) == esperado


def test_formatar():
    assert cep_loja.formatar("02849020") == "02849-020"
    assert cep_loja.formatar("02730-020") == "02730-020"
    assert cep_loja.formatar("123") is None


def test_cep_do_envio_ml_nos_dois_formatos():
    assert cep_loja.do_envio_ml(_ML_ENVIO) == "02849020"
    novo = {"destination": {"shipping_address": {"zip_code": "02849-020", "street_name": _RUA}}}
    assert cep_loja.do_envio_ml(novo) == "02849020"
    assert cep_loja.do_envio_ml({"receiver_address": {"zip_code": "*****"}}) is None
    assert cep_loja.do_envio_ml({"receiver_address": None}) is None
    assert cep_loja.do_envio_ml({}) is None
    assert cep_loja.do_envio_ml(None) is None


def test_cep_do_pedido_shopee():
    assert cep_loja.do_pedido_shopee(_SHOPEE_311099) == "02849020"
    mascarado = {"recipient_address": {"zipcode": "0****020", "name": "F****"}}
    assert cep_loja.do_pedido_shopee(mascarado) is None
    assert cep_loja.do_pedido_shopee({"order_sn": "X"}) is None


# ─── Shopee: o CEP vem no MESMO lote, e só ele sai do cliente ───────────────


def _cliente_shopee() -> ShopeeClient:
    return ShopeeClient(
        {"shop_id": 99, "access_token": "tok", "expires_at": int(time.time()) + 3600}
    )


@pytest.fixture(autouse=True)
def _sem_pausa_do_cep():
    """A pausa da loja que recusou o endereço é do processo: cada teste começa
    sem ela."""
    shopee_mod._CEP_RECUSADO_ATE.clear()
    yield
    shopee_mod._CEP_RECUSADO_ATE.clear()


@pytest.mark.asyncio
async def test_shopee_status_map_com_cep_devolve_so_o_cep():
    client = _cliente_shopee()
    corpo = {"error": "", "response": {"order_list": [_SHOPEE_311099]}}
    with capture_logs() as logs, respx.mock(base_url=client._base) as router:
        rota = router.get("/api/v2/order/get_order_detail").mock(
            return_value=httpx.Response(200, json=corpo)
        )
        out = await client.get_order_status_map(["261129H3YNSY25"], com_cep=True)
    assert rota.call_count == 1  # uma chamada só, a de sempre
    campos = rota.calls.last.request.url.params["response_optional_fields"].split(",")
    assert "recipient_address" in campos
    assert {"order_status", "ship_by_date", "package_list", "shipping_carrier"} <= set(campos)
    assert out["261129H3YNSY25"] == {
        "status": "READY_TO_SHIP",
        "update_time": 1764500000,
        "ship_by_date": 1764557998,
        "logistics_channel_id": 90022,
        "package_list": [{"logistics_channel_id": 90022}],
        "shipping_carrier": "Shopee Entrega Direta",
        "cep": "02849020",
    }
    _sem_dado_pessoal(out)
    _sem_dado_pessoal(logs)


@pytest.mark.asyncio
async def test_shopee_status_map_sem_cep_nao_pede_o_endereco():
    """Os outros usos (Logística, atendimento) seguem sem pedir o endereço."""
    client = _cliente_shopee()
    corpo = {"error": "", "response": {"order_list": [_SHOPEE_311099]}}
    with respx.mock(base_url=client._base) as router:
        rota = router.get("/api/v2/order/get_order_detail").mock(
            return_value=httpx.Response(200, json=corpo)
        )
        out = await client.get_order_status_map(["261129H3YNSY25"])
    campos = rota.calls.last.request.url.params["response_optional_fields"].split(",")
    assert "recipient_address" not in campos
    assert "cep" not in out["261129H3YNSY25"]
    _sem_dado_pessoal(out)


@pytest.mark.asyncio
async def test_shopee_recusa_o_endereco_e_o_lote_sai_como_sempre():
    """Pedir o CEP nunca custa o resto: a Shopee recusou o lote com o
    `recipient_address` → o mesmo lote vai de novo sem ele (status, prazo e
    canal do Flex continuam chegando), sem CEP desta vez."""
    client = _cliente_shopee()
    pedido = {k: v for k, v in _SHOPEE_311099.items() if k != "recipient_address"}

    def _responder(request: httpx.Request) -> httpx.Response:
        if "recipient_address" in request.url.params["response_optional_fields"]:
            return httpx.Response(200, json={"error": "error_param", "message": "campo"})
        return httpx.Response(200, json={"error": "", "response": {"order_list": [pedido]}})

    with respx.mock(base_url=client._base) as router:
        rota = router.get("/api/v2/order/get_order_detail").mock(side_effect=_responder)
        out = await client.get_order_status_map(["261129H3YNSY25"], com_cep=True)
    assert rota.call_count == 2
    assert out["261129H3YNSY25"]["status"] == "READY_TO_SHIP"
    assert out["261129H3YNSY25"]["ship_by_date"] == 1764557998
    assert out["261129H3YNSY25"]["logistics_channel_id"] == 90022
    assert out["261129H3YNSY25"]["cep"] is None
    assert client.shop_id in shopee_mod._CEP_RECUSADO_ATE  # foi o campo: pausa


@pytest.mark.parametrize("codigo", ["error_permission", "error_auth"])
@pytest.mark.asyncio
async def test_shopee_recusa_o_endereco_como_credencial_e_o_lote_sai_como_sempre(codigo):
    """Revisão de 30/11: a Shopee pode negar o `recipient_address` com um
    código que o cliente trata como de credencial (`error_permission`,
    `error_auth`). Antes: renovava o token, pedia de novo COM o endereço e
    perdia o lote inteiro (sem status, prazo e Flex da Shopee toda). Agora:
    o lote vai de novo sem o endereço, sem renovar o token, e a loja fica uma
    hora sem pedir o endereço (sem dobrar chamada nem warning por minuto)."""
    client = _cliente_shopee()
    renovacoes: list[int] = []

    async def _refresh():
        renovacoes.append(1)

    client.refresh = _refresh  # type: ignore[method-assign]
    pedido = {k: v for k, v in _SHOPEE_311099.items() if k != "recipient_address"}

    def _responder(request: httpx.Request) -> httpx.Response:
        if "recipient_address" in request.url.params["response_optional_fields"]:
            return httpx.Response(200, json={"error": codigo, "message": "no permission"})
        return httpx.Response(200, json={"error": "", "response": {"order_list": [pedido]}})

    with capture_logs() as logs, respx.mock(base_url=client._base) as router:
        rota = router.get("/api/v2/order/get_order_detail").mock(side_effect=_responder)
        out = await client.get_order_status_map(["261129H3YNSY25"], com_cep=True)
        assert rota.call_count == 2  # com o endereço (recusado) + sem ele
        assert renovacoes == []  # o token não era o problema
        assert out["261129H3YNSY25"]["status"] == "READY_TO_SHIP"
        assert out["261129H3YNSY25"]["ship_by_date"] == 1764557998
        assert out["261129H3YNSY25"]["logistics_channel_id"] == 90022
        assert out["261129H3YNSY25"]["cep"] is None
        assert [e for e in logs if e["event"] == "shopee_cep_recusado_pausa"]

        # A próxima rodada (1 min depois): a loja está na pausa → uma chamada
        # só, a de sempre, sem o endereço.
        out2 = await client.get_order_status_map(["261129H3YNSY25"], com_cep=True)
        assert rota.call_count == 3
        campos = rota.calls.last.request.url.params["response_optional_fields"]
        assert "recipient_address" not in campos
        assert out2["261129H3YNSY25"]["status"] == "READY_TO_SHIP"
        assert out2["261129H3YNSY25"]["cep"] is None

        # Vencida a pausa, tenta o endereço de novo.
        shopee_mod._CEP_RECUSADO_ATE[client.shop_id] = time.monotonic() - 1
        await client.get_order_status_map(["261129H3YNSY25"], com_cep=True)
        assert rota.call_count == 5
        assert "recipient_address" in rota.calls[3].request.url.params["response_optional_fields"]
    assert renovacoes == []


@pytest.mark.asyncio
async def test_shopee_token_vencido_com_o_endereco_renova_e_nao_pausa_o_cep():
    """Credencial vencida de verdade: o pedido COM o endereço volta
    `error_auth` (sem renovar), o SEM ele também → renova UMA vez e o lote
    chega. Não foi o campo: a loja não entra na pausa e a rodada seguinte
    (token novo) já lê o CEP."""
    client = _cliente_shopee()
    estado = {"token_novo": False, "renovacoes": 0}

    async def _refresh():
        estado["renovacoes"] += 1
        estado["token_novo"] = True

    client.refresh = _refresh  # type: ignore[method-assign]

    def _responder(request: httpx.Request) -> httpx.Response:
        if not estado["token_novo"]:
            return httpx.Response(200, json={"error": "error_auth", "message": "expired"})
        return httpx.Response(
            200, json={"error": "", "response": {"order_list": [_SHOPEE_311099]}}
        )

    with respx.mock(base_url=client._base) as router:
        rota = router.get("/api/v2/order/get_order_detail").mock(side_effect=_responder)
        out = await client.get_order_status_map(["261129H3YNSY25"], com_cep=True)
        # com o endereço (error_auth) + sem (error_auth) → renova + sem de novo
        assert rota.call_count == 3
        assert estado["renovacoes"] == 1
        assert out["261129H3YNSY25"]["status"] == "READY_TO_SHIP"
        assert out["261129H3YNSY25"]["cep"] is None
        assert client.shop_id not in shopee_mod._CEP_RECUSADO_ATE

        out2 = await client.get_order_status_map(["261129H3YNSY25"], com_cep=True)
        assert rota.call_count == 4
        assert "recipient_address" in rota.calls.last.request.url.params["response_optional_fields"]
        assert out2["261129H3YNSY25"]["cep"] == "02849020"
    _sem_dado_pessoal(out2)


@pytest.mark.asyncio
async def test_check_shopee_le_o_cep_do_lote(monkeypatch):
    pedidos_feitos: list[bool] = []

    class _Cliente:
        def __init__(self, creds, on_token_refresh=None):
            pass

        async def get_order_status_map(self, sns, com_cep=False, com_itens=False):
            pedidos_feitos.append(com_cep)
            base = {
                "status": "READY_TO_SHIP",
                "update_time": None,
                "ship_by_date": 1764557998,
                "logistics_channel_id": 90022,
                "package_list": [{"logistics_channel_id": 90022}],
                "shipping_carrier": "Shopee Entrega Direta",
            }
            return {
                "S1": {**base, "cep": "02849020"} if com_cep else base,
                "S2": {**base, "cep": None} if com_cep else base,  # mascarado
            }

    monkeypatch.setattr(check, "ShopeeClient", _Cliente)
    monkeypatch.setattr(check, "decrypt_json", lambda b: {})
    integ = SimpleNamespace(
        id=uuid.uuid4(), name="barbosa", platform=IntegrationPlatform.SHOPEE, credentials=b""
    )
    pedidos = [
        SimpleNamespace(numeroloja="S1", bling_id=11),
        SimpleNamespace(numeroloja="S2", bling_id=12),
    ]
    envios: dict[int, dict] = {}
    ceps: dict[int, str] = {}
    prazos: dict[int, datetime] = {}
    await check._check_marketplace_shipped(None, integ, pedidos, prazos, envios=envios, ceps=ceps)
    assert pedidos_feitos == [True]  # uma chamada, a de sempre, com o CEP
    assert ceps == {11: "02849020"}  # mascarado = não sei
    assert set(envios) == {11, 12} and set(prazos) == {11, 12}

    # Sem `ceps` (quem não pede): a chamada de antes, sem o endereço.
    pedidos_feitos.clear()
    await check._check_marketplace_shipped(None, integ, pedidos, {}, envios={})
    assert pedidos_feitos == [False]


# ─── ML: o CEP sai do /shipments que o passe 2 já lê ────────────────────────


class _FakeML:
    def __init__(self, envio: dict):
        self.envio = envio
        self.chamadas: list[str] = []

    async def get_order(self, order_id):
        self.chamadas.append("order")
        return {"status": "paid", "shipping": {"status": "ready_to_ship", "id": 777}}

    async def get_shipment(self, shipment_id):
        self.chamadas.append("shipment")
        return self.envio

    async def get_shipment_sla(self, shipment_id):
        self.chamadas.append("sla")
        return {"expected_date": "2026-12-01T13:00:00.000-03:00"}


@pytest.mark.asyncio
async def test_ml_le_o_cep_sem_chamada_a_mais():
    check._ml_pack_real_order.clear()
    check._not_found_until.clear()
    client = _FakeML(_ML_ENVIO)
    o = SimpleNamespace(numeroloja="2000001", bling_id=501, marketplace_ship_deadline=None)
    ceps: dict[int, str] = {}
    envios: dict[int, dict] = {}
    prazos: dict[int, datetime] = {}
    with capture_logs() as logs:
        res = await check._ml_shipped_for(client, o, prazos, envios=envios, ceps=ceps)
    assert res is None  # não saiu
    assert ceps == {501: "02849020"}
    assert envios == {501: {"envio_tipo": "self_service", "envio_flex": True}}
    assert 501 in prazos
    assert client.chamadas == ["order", "shipment", "sla"]  # as mesmas de antes
    _sem_dado_pessoal(logs)


@pytest.mark.asyncio
async def test_ml_ler_o_cep_falhando_nao_muda_o_envio(monkeypatch):
    """Robô de envio igual com a leitura do CEP quebrada: mesmo resultado,
    mesmo Flex, mesmo prazo — só sem o CEP."""
    check._ml_pack_real_order.clear()
    check._not_found_until.clear()
    o = SimpleNamespace(numeroloja="2000001", bling_id=501, marketplace_ship_deadline=None)

    async def _rodar(envio):
        prazos, envios, ceps = {}, {}, {}
        res = await check._ml_shipped_for(_FakeML(envio), o, prazos, envios=envios, ceps=ceps)
        return res, prazos, envios, ceps

    antes = await _rodar(_ML_ENVIO)

    def _quebra(envio):
        raise RuntimeError("leitura do CEP quebrou")

    monkeypatch.setattr(cep_loja, "do_envio_ml", _quebra)
    depois = await _rodar(_ML_ENVIO)
    assert depois[:3] == antes[:3]
    assert depois[3] == {}
    # E o pedido enviado continua enviado.
    enviado = {**_ML_ENVIO, "status": "shipped", "last_updated": "2026-11-30T12:00:00Z"}
    res = await check._ml_shipped_for(_FakeML(enviado), o, {}, envios={}, ceps={})
    assert res == (501, date(2026, 11, 30))


# ─── registro no banco ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_registrar_so_regrava_o_que_mudou(db: AsyncSession):
    lido = cep_loja.CepLido(bling_id=27544911874, numero="311099", cep="02849020")
    assert await cep_loja.registrar(db, [lido, lido]) == 1  # repetido no lote: um só
    await db.commit()
    primeira = (await db.execute(select(PedidoCepLoja))).scalar_one()
    assert (primeira.bling_id, primeira.numero, primeira.cep) == (27544911874, "311099", "02849020")
    lido_em = primeira.lido_em
    # O minuto seguinte lê o mesmo CEP: nada é regravado.
    assert await cep_loja.registrar(db, [lido]) == 0
    await db.commit()
    # O cliente muda de novo: regrava e o relógio recomeça.
    assert await cep_loja.registrar(db, [cep_loja.CepLido(27544911874, "311099", "01001000")]) == 1
    await db.commit()
    db.expire_all()
    linha = (await db.execute(select(PedidoCepLoja))).scalar_one()
    assert linha.cep == "01001000" and linha.lido_em >= lido_em
    # CEP inválido nunca entra (nem apaga o bom).
    assert await cep_loja.registrar(db, [cep_loja.CepLido(27544911874, "311099", "0100****")]) == 0


@pytest.mark.asyncio
async def test_a_tabela_so_tem_o_cep(db: AsyncSession):
    colunas = (
        (
            await db.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = current_schema() AND table_name = 'pedido_cep_loja' "
                    "ORDER BY column_name"
                )
            )
        )
        .scalars()
        .all()
    )
    assert colunas == ["bling_id", "cep", "lido_em", "numero"]


# ─── a varredura inteira (uma loja ML) ──────────────────────────────────────


async def _loja_ml(db: AsyncSession, monkeypatch, envio: dict) -> Integration:
    dono = User(
        open_id=f"email:cep-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"cep-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    db.add(dono)
    await db.flush()
    empresa = Company(razao_social="Cep Co", apelido=f"cep-{uuid.uuid4().hex[:6]}")
    db.add(empresa)
    await db.flush()
    loja = Store(
        company_id=empresa.id,
        marketplace=Marketplace.ML,
        status=StoreStatus.ACTIVE,
        bling_store_id=203041,
    )
    db.add(loja)
    await db.flush()
    integ = Integration(
        user_id=dono.id,
        store_id=loja.id,
        platform=IntegrationPlatform.ML,
        name="marquezini",
        credentials=encrypt_json({"access_token": "x", "user_id": 7, "expires_at": 9999999999}),
    )
    bling = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform.BLING,
        name="bling",
        credentials=encrypt_json({"access_token": "x"}),
    )
    db.add_all([integ, bling])
    await db.flush()
    loja.integration_id = integ.id
    db.add(
        BlingOrder(
            bling_id=9301,
            numero="9301",
            numeroloja="2000009301",
            item_codigo="dg053.ci",
            item_index=0,
            situacao="6",
            loja="203041",
            cep_destino="02730020",
            nome_destinatario=_NOME,
        )
    )
    db.add(Logistica(pedido_bling="9301", plataforma="Mercado Livre", meli_status={}))
    await db.commit()
    fake = _FakeML(envio)
    monkeypatch.setattr(check, "MercadoLivreClient", lambda creds, on_token_refresh=None: fake)
    check._ml_pack_real_order.clear()
    check._not_found_until.clear()
    return integ


@pytest.mark.asyncio
async def test_sweep_grava_o_cep_junto_com_o_prazo_e_nada_mais(db: AsyncSession, monkeypatch):
    await _loja_ml(db, monkeypatch, _ML_ENVIO)
    with capture_logs() as logs:
        summary = await check.run_check_marketplace_shipped_orders()
    assert summary["cep_loja"] == 1
    assert summary["deadlines_updated"] == 1 and summary["flex_pedidos"] == 1
    db.expire_all()
    linha = (await db.execute(select(PedidoCepLoja))).scalar_one()
    assert (linha.bling_id, linha.numero, linha.cep) == (9301, "9301", "02849020")
    # Mesma transação do prazo: quem vê o prazo vê o CEP.
    prazo = (
        await db.execute(
            select(BlingOrder.marketplace_ship_deadline).where(BlingOrder.bling_id == 9301)
        )
    ).scalar_one()
    assert prazo is not None
    # Nada de nome, rua, telefone no banco novo nem no log da varredura.
    _sem_dado_pessoal([dict(r._mapping) for r in (await db.execute(select(PedidoCepLoja))).all()])
    _sem_dado_pessoal(logs)
    # O minuto seguinte: nada regravado.
    summary = await check.run_check_marketplace_shipped_orders()
    assert "cep_loja" not in summary


@pytest.mark.asyncio
async def test_sweep_com_a_gravacao_do_cep_quebrada_segue_igual(db: AsyncSession, monkeypatch):
    await _loja_ml(db, monkeypatch, _ML_ENVIO)

    async def _quebra(session, lidos):
        await session.execute(text("SELECT 1/0"))  # erro de banco no meio do savepoint

    monkeypatch.setattr(cep_loja, "registrar", _quebra)
    summary = await check.run_check_marketplace_shipped_orders()
    assert summary["deadlines_updated"] == 1 and summary["flex_pedidos"] == 1
    assert summary["errors"] == 0 and "cep_loja" not in summary
    db.expire_all()
    assert (await db.execute(select(PedidoCepLoja))).first() is None
    p = (await db.execute(select(FlexPedido))).scalar_one()
    assert p.bling_id == 9301 and p.prazo is not None
    prazo = (
        await db.execute(
            select(BlingOrder.marketplace_ship_deadline).where(BlingOrder.bling_id == 9301)
        )
    ).scalar_one()
    assert prazo == p.prazo
