"""M-333 (03/12/2026): o preço da Shopee no anúncio misto/trava da Tabela de Preços.

O envio grava o preço do "Desconto de Loja" uma variação por chamada (update_discount_item; se a
variação não está no desconto, add_discount_item). No anúncio misto/trava (`recusa_por_variacao`)
a resposta 200 que recusa a variação por dentro (`response.error_list`/`failure_list`, ou `count`
0) é "não enviada", com o motivo da Shopee no detalhe; no anúncio comum, como sempre (só o
`error` de cima). Oferta Relâmpago continua pulando. Só respx (nenhuma rede).
"""

from __future__ import annotations

import json
import time

import httpx
import respx

from app.services.marketplaces.base import SyncStatus
from app.services.marketplaces.shopee import ShopeeClient, _recusa_da_variacao

ITEM = 58270127108
MODELO_KIT1 = 228816745976
MODELO_KIT8 = 239451860101
DESCONTO = {"promotion_type": "Discount Promotions", "promotion_id": 777}
RELAMPAGO = {"promotion_type": "Flash Sale", "promotion_id": 888}


def _cliente() -> ShopeeClient:
    return ShopeeClient(
        {
            "shop_id": 99,
            "access_token": "tok",
            "refresh_token": "ref",
            "expires_at": int(time.time()) + 3600,
            "partner_id": 1,
            "partner_key": "chave",
        }
    )


def _promocoes(*promos: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "error": "",
            "response": {"success_list": [{"item_id": ITEM, "promotion": list(promos)}]},
        },
    )


def _ok(**resposta) -> httpx.Response:
    return httpx.Response(200, json={"error": "", "message": "", "response": resposta})


def _recusa(model_id: int | None, motivo: str = "price is higher than original price"):
    entrada = {"item_id": ITEM, "fail_error": "error_param", "fail_message": motivo}
    if model_id is not None:
        entrada["model_id"] = model_id
    return _ok(discount_id=777, count=0, error_list=[entrada])


def _corpo(rota) -> dict:
    return json.loads(rota.calls.last.request.content)


async def test_update_por_variacao_ok_cada_modelo_com_o_seu_preco():
    cliente = _cliente()
    with respx.mock(base_url=cliente._base) as router:
        router.get("/api/v2/product/get_item_promotion").mock(return_value=_promocoes(DESCONTO))
        update = router.post("/api/v2/discount/update_discount_item").mock(
            return_value=_ok(discount_id=777, count=1, error_list=[])
        )
        um = await cliente.update_price(
            str(ITEM), 1177.0, variation_id=str(MODELO_KIT1), recusa_por_variacao=True
        )
        corpo_um = _corpo(update)
        oito = await cliente.update_price(
            str(ITEM), 1780.0, variation_id=str(MODELO_KIT8), recusa_por_variacao=True
        )
        corpo_oito = _corpo(update)
    assert (um.status, um.payload["via"], um.payload["price"]) == (
        SyncStatus.OK,
        "update_discount_item",
        1177.0,
    )
    assert oito.status == SyncStatus.OK
    assert corpo_um["item_list"] == [
        {
            "item_id": ITEM,
            "purchase_limit": 0,
            "model_list": [{"model_id": MODELO_KIT1, "model_promotion_price": 1177}],
        }
    ]
    assert corpo_oito["item_list"][0]["model_list"] == [
        {"model_id": MODELO_KIT8, "model_promotion_price": 1780}
    ]


async def test_recusa_no_update_cai_no_add_que_aceita():
    cliente = _cliente()
    with respx.mock(base_url=cliente._base) as router:
        router.get("/api/v2/product/get_item_promotion").mock(return_value=_promocoes(DESCONTO))
        router.post("/api/v2/discount/update_discount_item").mock(
            return_value=_recusa(MODELO_KIT1, "model not in discount")
        )
        add = router.post("/api/v2/discount/add_discount_item").mock(
            return_value=_ok(discount_id=777, count=1, error_list=[])
        )
        r = await cliente.update_price(
            str(ITEM), 1177.0, variation_id=str(MODELO_KIT1), recusa_por_variacao=True
        )
    assert (r.status, r.payload["via"]) == (SyncStatus.OK, "add_discount_item")
    assert _corpo(add)["item_list"][0]["model_list"] == [
        {"model_id": MODELO_KIT1, "model_promotion_price": 1177}
    ]


async def test_recusa_dentro_do_200_nos_dois_e_nao_enviada_com_o_motivo():
    cliente = _cliente()
    with respx.mock(base_url=cliente._base) as router:
        router.get("/api/v2/product/get_item_promotion").mock(return_value=_promocoes(DESCONTO))
        router.post("/api/v2/discount/update_discount_item").mock(
            return_value=_recusa(MODELO_KIT1, "price is higher than original price")
        )
        router.post("/api/v2/discount/add_discount_item").mock(
            return_value=_recusa(None, "item already in discount")
        )
        r = await cliente.update_price(
            str(ITEM), 1900.0, variation_id=str(MODELO_KIT1), recusa_por_variacao=True
        )
    assert (r.status, r.error_code) == (SyncStatus.FATAL, "shopee_discount_push_failed")
    assert "price is higher than original price" in r.error_detail
    assert "item already in discount" in r.error_detail


async def test_anuncio_comum_segue_como_sempre_mesmo_com_error_list():
    """Sem `recusa_por_variacao` (o anúncio comum), só o `error` de cima conta — como hoje."""
    cliente = _cliente()
    with respx.mock(base_url=cliente._base, assert_all_called=False) as router:
        router.get("/api/v2/product/get_item_promotion").mock(return_value=_promocoes(DESCONTO))
        router.post("/api/v2/discount/update_discount_item").mock(return_value=_recusa(MODELO_KIT1))
        add = router.post("/api/v2/discount/add_discount_item")
        r = await cliente.update_price(str(ITEM), 1780.0, variation_id=str(MODELO_KIT1))
    assert (r.status, r.payload["via"]) == (SyncStatus.OK, "update_discount_item")
    assert not add.called


async def test_oferta_relampago_continua_pulando():
    cliente = _cliente()
    with respx.mock(base_url=cliente._base, assert_all_called=False) as router:
        router.get("/api/v2/product/get_item_promotion").mock(return_value=_promocoes(RELAMPAGO))
        update = router.post("/api/v2/discount/update_discount_item")
        r = await cliente.update_price(
            str(ITEM), 1177.0, variation_id=str(MODELO_KIT1), recusa_por_variacao=True
        )
    assert (r.status, r.error_code) == (SyncStatus.SKIPPED, "shopee_flash_sale_active")
    assert not update.called


def test_qual_entrada_recusa_a_variacao():
    def resp(**corpo):
        return {"error": "", "response": corpo}

    # A da variação, a do anúncio inteiro (sem model_id ou 0) e a sem item_id (na dúvida).
    for entrada in (
        {"item_id": ITEM, "model_id": MODELO_KIT1, "fail_message": "x"},
        {"item_id": ITEM, "fail_message": "x"},
        {"item_id": ITEM, "model_id": 0, "fail_message": "x"},
        {"model_id": MODELO_KIT1, "fail_message": "x"},
    ):
        for lista in ("error_list", "failure_list"):
            assert _recusa_da_variacao(resp(**{lista: [entrada]}), ITEM, MODELO_KIT1) == "x"
    # A de outro modelo ou de outro anúncio não conta; lista vazia e count ≥ 1 também não.
    assert (
        _recusa_da_variacao(
            resp(
                error_list=[
                    {"item_id": ITEM, "model_id": MODELO_KIT8, "fail_message": "x"},
                    {"item_id": 1, "fail_message": "y"},
                ],
                count=1,
            ),
            ITEM,
            MODELO_KIT1,
        )
        is None
    )
    assert _recusa_da_variacao(resp(error_list=[], count=1), ITEM, MODELO_KIT1) is None
    assert _recusa_da_variacao({"error": ""}, ITEM, MODELO_KIT1) is None
    # count 0: não aplicou.
    assert _recusa_da_variacao(resp(count=0), ITEM, MODELO_KIT1) == (
        "a Shopee não aplicou o preço (count 0)"
    )
    # Sem texto do motivo: "variação recusada"; o fail_error serve.
    assert _recusa_da_variacao(resp(error_list=[{"item_id": ITEM}]), ITEM, 5) == (
        "variação recusada"
    )
    assert (
        _recusa_da_variacao(resp(error_list=[{"item_id": ITEM, "fail_error": "e1"}]), ITEM, 5)
        == "e1"
    )
