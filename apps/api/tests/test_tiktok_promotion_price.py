"""TikTok discount-price tests.

Parity with Shopee: TikTok's `update_discount_price` must never write the base
listing price. It locates the ONGOING Fixed-Price promotion activity that
carries the product/SKU and updates its `activity_price_amount`
(POST /promotion/202309/activities/search -> GET .../activities/{id} ->
PUT .../activities/{id}/products). No active fixed-price promotion is a FATAL
telling the user to create one; a flash-deal is SKIPPED; the base price is
never touched.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest
import respx

from app.services.marketplaces.base import SyncStatus
from app.services.marketplaces.tiktok import (
    TIKTOK_AUTH_BASE,
    TIKTOK_BASE_URL,
    TikTokClient,
    _norm_expiry,
)


def _creds() -> dict[str, Any]:
    return {
        "app_key": "ak",
        "app_secret": "as",
        "access_token": "tok",
        "refresh_token": "ref",
        "shop_cipher": "cipher",
        # far-future expiry so _ensure_fresh_token never fires a refresh call
        "token_expires_at": int(time.time()) + 3600,
    }


def _search_body(activities: list[dict]) -> dict:
    return {"code": 0, "message": "Success", "data": {"activities": activities, "next_page_token": ""}}


def _activity_body(activity: dict) -> dict:
    return {"code": 0, "message": "Success", "data": activity}


PROD = "P100"
SKU = "S200"


# ---------------------------------------------------------------- happy path (VARIATION)


@pytest.mark.asyncio
async def test_update_variation_activity_price_ok() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL) as router:
        router.post("/promotion/202309/activities/search").mock(
            return_value=httpx.Response(
                200,
                json=_search_body(
                    [{"id": "A1", "activity_type": "FIXED_PRICE", "status": "ONGOING"}]
                ),
            )
        )
        router.get("/promotion/202309/activities/A1").mock(
            return_value=httpx.Response(
                200,
                json=_activity_body(
                    {
                        "activity_id": "A1",
                        "product_level": "VARIATION",
                        "products": [
                            {"id": PROD, "skus": [{"id": SKU, "activity_price": {"amount": "999.00", "currency": "BRL"}}]}
                        ],
                    }
                ),
            )
        )
        put_route = router.put("/promotion/202309/activities/A1/products").mock(
            return_value=httpx.Response(200, json={"code": 0, "message": "Success", "data": {"activity_id": "A1"}})
        )
        result = await client.update_discount_price(PROD, SKU, 299.0)

    assert result.status == SyncStatus.OK
    assert result.payload["via"] == "update_activity_product"
    assert result.payload["activity_id"] == "A1"
    assert put_route.called
    body = put_route.calls.last.request.content
    assert b'"activity_price_amount":"299.00"' in body
    assert b'"id":"S200"' in body
    # VARIATION level forces product- and sku-level quantities to -1
    assert b'"quantity_limit":-1' in body


# ---------------------------------------------------------------- happy path (PRODUCT)


@pytest.mark.asyncio
async def test_update_product_level_activity_price_ok() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL) as router:
        router.post("/promotion/202309/activities/search").mock(
            return_value=httpx.Response(
                200,
                json=_search_body([{"id": "A2", "activity_type": "FIXED_PRICE"}]),
            )
        )
        router.get("/promotion/202309/activities/A2").mock(
            return_value=httpx.Response(
                200,
                json=_activity_body(
                    {
                        "activity_id": "A2",
                        "product_level": "PRODUCT",
                        "products": [
                            {"id": PROD, "activity_price": {"amount": "999.00"}, "quantity_limit": 50, "quantity_per_user": 5}
                        ],
                    }
                ),
            )
        )
        put_route = router.put("/promotion/202309/activities/A2/products").mock(
            return_value=httpx.Response(200, json={"code": 0, "data": {}})
        )
        result = await client.update_discount_price(PROD, "", 150.0)

    assert result.status == SyncStatus.OK
    body = put_route.calls.last.request.content
    assert b'"activity_price_amount":"150.00"' in body
    # PRODUCT level: skus must be [] and existing quantity limits preserved
    assert b'"skus":[]' in body
    assert b'"quantity_limit":50' in body
    assert b'"quantity_per_user":5' in body


# ---------------------------------------------------------------- add fallback


@pytest.mark.asyncio
async def test_add_to_single_fixed_price_activity() -> None:
    """Product not enrolled, but exactly one ongoing FIXED_PRICE activity
    exists -> add it (parity with Shopee add_discount_item)."""
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL) as router:
        router.post("/promotion/202309/activities/search").mock(
            return_value=httpx.Response(
                200, json=_search_body([{"id": "A3", "activity_type": "FIXED_PRICE"}])
            )
        )
        router.get("/promotion/202309/activities/A3").mock(
            return_value=httpx.Response(
                200,
                json=_activity_body(
                    {"activity_id": "A3", "product_level": "VARIATION", "products": []}
                ),
            )
        )
        put_route = router.put("/promotion/202309/activities/A3/products").mock(
            return_value=httpx.Response(200, json={"code": 0, "data": {}})
        )
        result = await client.update_discount_price(PROD, SKU, 88.0)

    assert result.status == SyncStatus.OK
    assert result.payload["via"] == "add_activity_product"
    assert put_route.called


# ---------------------------------------------------------------- no active promotion


@pytest.mark.asyncio
async def test_no_active_fixed_price_is_fatal() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        router.post("/promotion/202309/activities/search").mock(
            return_value=httpx.Response(200, json=_search_body([]))
        )
        result = await client.update_discount_price(PROD, SKU, 100.0)

    assert result.status == SyncStatus.FATAL
    assert result.error_code == "tiktok_no_active_activity"


# ---------------------------------------------------------------- flash sale -> skipped


@pytest.mark.asyncio
async def test_flashsale_is_skipped() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        router.post("/promotion/202309/activities/search").mock(
            return_value=httpx.Response(
                200, json=_search_body([{"id": "F1", "activity_type": "FLASHSALE"}])
            )
        )
        router.get("/promotion/202309/activities/F1").mock(
            return_value=httpx.Response(
                200,
                json=_activity_body(
                    {
                        "activity_id": "F1",
                        "product_level": "VARIATION",
                        "products": [{"id": PROD, "skus": [{"id": SKU}]}],
                    }
                ),
            )
        )
        result = await client.update_discount_price(PROD, SKU, 100.0)

    assert result.status == SyncStatus.SKIPPED
    assert result.error_code == "tiktok_flashsale_active"


# ---------------------------------------------------------------- ambiguous


@pytest.mark.asyncio
async def test_multiple_fixed_price_not_enrolled_is_ambiguous() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        router.post("/promotion/202309/activities/search").mock(
            return_value=httpx.Response(
                200,
                json=_search_body(
                    [
                        {"id": "A4", "activity_type": "FIXED_PRICE"},
                        {"id": "A5", "activity_type": "FIXED_PRICE"},
                    ]
                ),
            )
        )
        router.get("/promotion/202309/activities/A4").mock(
            return_value=httpx.Response(
                200, json=_activity_body({"activity_id": "A4", "product_level": "VARIATION", "products": []})
            )
        )
        router.get("/promotion/202309/activities/A5").mock(
            return_value=httpx.Response(
                200, json=_activity_body({"activity_id": "A5", "product_level": "VARIATION", "products": []})
            )
        )
        result = await client.update_discount_price(PROD, SKU, 100.0)

    assert result.status == SyncStatus.FATAL
    assert result.error_code == "tiktok_multiple_activities"


# ---------------------------------------------------------------- invalid price


@pytest.mark.asyncio
async def test_invalid_price_is_skipped_no_http() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        result = await client.update_discount_price(PROD, SKU, 0.0)
        assert len(router.calls) == 0
    assert result.status == SyncStatus.SKIPPED
    assert result.error_code == "invalid_price"


# ---------------------------------------------------------------- token expiry


def test_norm_expiry_absolute_vs_duration() -> None:
    now = 1_000_000
    # TikTok returns the field as an ABSOLUTE epoch -> kept as-is (not doubled).
    assert _norm_expiry(now + 604800, now) == now + 604800
    # A small value that reads as a duration is added to now.
    assert _norm_expiry(3600, now) == now + 3600
    assert _norm_expiry(0, now) == 0
    assert _norm_expiry(None, now) == 0


@pytest.mark.asyncio
async def test_refresh_treats_expire_in_as_absolute_epoch() -> None:
    """Regression: `access_token_expire_in` is an absolute epoch, so the
    stored expiry must equal it — not `now + it` (which pushed it to ~2083 and
    disabled every refresh path)."""
    now = int(time.time())
    abs_exp = now + 604800  # +7 days, as TikTok actually sends it
    with respx.mock(base_url=TIKTOK_AUTH_BASE) as router:
        router.get("/api/v2/token/refresh").mock(
            return_value=httpx.Response(
                200,
                json={
                    "code": 0,
                    "message": "success",
                    "data": {
                        "access_token": "new",
                        "refresh_token": "newref",
                        "access_token_expire_in": abs_exp,
                        "refresh_token_expire_in": now + 5_000_000,
                    },
                },
            )
        )
        data = await TikTokClient.refresh_access_token("ref", "ak", "as")
    assert data["token_expires_at"] == abs_exp
    assert abs(data["token_expires_at"] - now - 604800) < 5


@pytest.mark.asyncio
async def test_expired_creds_forces_refresh_and_retries() -> None:
    """A 200-OK body carrying code 105002 (expired token) must force a refresh
    and retry the call once, transparently — the self-heal for the silent
    token death."""
    now = int(time.time())
    persisted: dict = {}

    async def _on_refresh(c: dict) -> None:
        persisted.update(c)

    client = TikTokClient(_creds(), on_token_refresh=_on_refresh)
    with respx.mock(assert_all_called=False) as router:
        router.post(f"{TIKTOK_BASE_URL}/promotion/202309/activities/search").mock(
            side_effect=[
                httpx.Response(200, json={"code": 105002, "message": "Expired credentials"}),
                httpx.Response(200, json=_search_body([])),
            ]
        )
        router.get(f"{TIKTOK_AUTH_BASE}/api/v2/token/refresh").mock(
            return_value=httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "access_token": "fresh",
                        "refresh_token": "r2",
                        "access_token_expire_in": now + 604800,
                        "refresh_token_expire_in": now + 5_000_000,
                    },
                },
            )
        )
        resp = await client._post(
            "/promotion/202309/activities/search",
            {"status": "ONGOING", "page_size": 100},
        )
    assert resp["code"] == 0
    assert client.access_token == "fresh"
    assert persisted.get("access_token") == "fresh"


# ================================================================ M-333 (03/12/2026)
#
# Envio por variação (anúncio misto/trava da Tabela de Preços): antes de gravar, o envio lê o
# nível da promoção (`promocao_por_sku`, SÓ LEITURA) e só manda preços diferentes no produto
# cuja promoção grava por SKU (VARIATION). Na gravação, `exigir_sku` confere de novo logo antes
# do PUT: fora do VARIATION, ou sem o SKU, nada é gravado (SKIPPED com o motivo).

from app.services.marketplaces.tiktok import MOTIVO_PROMOCAO_ANUNCIO_INTEIRO  # noqa: E402

SKU2 = "S300"


def _promo(aid: str, tipo: str, nivel: str, produtos: list[dict]) -> tuple[dict, dict]:
    return (
        {"id": aid, "activity_type": tipo},
        {"activity_id": aid, "product_level": nivel, "products": produtos},
    )


def _rotas(router, promocoes: list[tuple[dict, dict | None]]) -> None:
    router.post("/promotion/202309/activities/search").mock(
        return_value=httpx.Response(200, json=_search_body([r for r, _d in promocoes]))
    )
    for resumo, detalhe in promocoes:
        corpo = (
            _activity_body(detalhe)
            if detalhe is not None
            else {"code": 17000001, "message": "no permission"}
        )
        router.get(f"/promotion/202309/activities/{resumo['id']}").mock(
            return_value=httpx.Response(200, json=corpo)
        )


def _no_produto(*skus: str) -> list[dict]:
    return [{"id": PROD, "skus": [{"id": s} for s in skus]}]


@pytest.mark.asyncio
async def test_m333_variation_dois_skus_do_mesmo_produto_com_precos_diferentes() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL) as router:
        _rotas(router, [_promo("A1", "FIXED_PRICE", "VARIATION", _no_produto(SKU, SKU2))])
        put_route = router.put("/promotion/202309/activities/A1/products").mock(
            return_value=httpx.Response(200, json={"code": 0, "data": {"activity_id": "A1"}})
        )
        assert await client.promocao_por_sku([PROD]) == {PROD: None}
        um = await client.update_discount_price(PROD, SKU, 1177.0, exigir_sku=True)
        corpo_um = put_route.calls.last.request.content
        oito = await client.update_discount_price(PROD, SKU2, 1780.0, exigir_sku=True)
        corpo_oito = put_route.calls.last.request.content

    assert (um.status, oito.status) == (SyncStatus.OK, SyncStatus.OK)
    assert put_route.call_count == 2
    assert b'"id":"S200","activity_price_amount":"1177.00"' in corpo_um
    assert b'"id":"S300","activity_price_amount":"1780.00"' in corpo_oito


@pytest.mark.asyncio
async def test_m333_product_nao_grava_nada() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        _rotas(router, [_promo("A2", "FIXED_PRICE", "PRODUCT", [{"id": PROD}])])
        put_route = router.put("/promotion/202309/activities/A2/products")
        niveis = await client.promocao_por_sku([PROD])
        result = await client.update_discount_price(PROD, SKU, 1177.0, exigir_sku=True)

    assert niveis == {PROD: "promoção FIXED_PRICE de nível PRODUCT"}
    assert (result.status, result.error_code, result.error_detail) == (
        SyncStatus.SKIPPED,
        MOTIVO_PROMOCAO_ANUNCIO_INTEIRO,
        f"{MOTIVO_PROMOCAO_ANUNCIO_INTEIRO}: não enviado",
    )
    assert not put_route.called


@pytest.mark.asyncio
async def test_m333_nivel_vazio_conta_como_anuncio_inteiro() -> None:
    """Sem `product_level` a gravação cairia no ramo PRODUCT: não grava."""
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        _rotas(router, [_promo("A2", "FIXED_PRICE", "", [{"id": PROD}])])
        put_route = router.put("/promotion/202309/activities/A2/products")
        assert (await client.promocao_por_sku([PROD]))[PROD] is not None
        result = await client.update_discount_price(PROD, SKU, 1177.0, exigir_sku=True)
    assert result.status == SyncStatus.SKIPPED
    assert not put_route.called


@pytest.mark.asyncio
async def test_m333_duas_promocoes_no_produto() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        _rotas(
            router,
            [
                _promo("A1", "FIXED_PRICE", "VARIATION", _no_produto(SKU)),
                _promo("F1", "FLASHSALE", "VARIATION", _no_produto(SKU2)),
            ],
        )
        niveis = await client.promocao_por_sku([PROD, "OUTRO"])
    assert niveis == {PROD: "mais de uma promoção ativa no produto", "OUTRO": None}


@pytest.mark.asyncio
async def test_m333_sem_promocao_no_produto_vale_a_preco_fixo_da_loja() -> None:
    """Fora de promoção, o envio entra na ÚNICA Preço Fixo da loja: o nível dela decide.
    Nenhuma (ou várias): o envio já não grava (erro por vínculo, como hoje)."""
    for nivel, esperado in (
        ("PRODUCT", "a Preço Fixo da loja é de nível PRODUCT"),
        ("VARIATION", None),
    ):
        client = TikTokClient(_creds())
        with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
            _rotas(router, [_promo("A9", "FIXED_PRICE", nivel, [])])
            put_route = router.put("/promotion/202309/activities/A9/products").mock(
                return_value=httpx.Response(200, json={"code": 0, "data": {}})
            )
            assert await client.promocao_por_sku([PROD]) == {PROD: esperado}
            result = await client.update_discount_price(PROD, SKU, 100.0, exigir_sku=True)
        assert put_route.called is (esperado is None), nivel
        assert result.status == (SyncStatus.OK if esperado is None else SyncStatus.SKIPPED)

    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        _rotas(router, [])
        assert await client.promocao_por_sku([PROD]) == {PROD: None}
        result = await client.update_discount_price(PROD, SKU, 100.0, exigir_sku=True)
    assert (result.status, result.error_code) == (SyncStatus.FATAL, "tiktok_no_active_activity")


@pytest.mark.asyncio
async def test_m333_nivel_nao_lido() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        _rotas(
            router,
            [
                _promo("A1", "FIXED_PRICE", "VARIATION", _no_produto(SKU)),
                ({"id": "A7", "activity_type": "DIRECT_DISCOUNT"}, None),
            ],
        )
        assert await client.promocao_por_sku([PROD]) == {PROD: "detalhe de promoção não lido"}

    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        router.post("/promotion/202309/activities/search").mock(
            return_value=httpx.Response(200, json={"code": 36009004, "message": "busy"})
        )
        (porque,) = (await client.promocao_por_sku([PROD])).values()
    assert porque.startswith("promoções não lidas")


@pytest.mark.asyncio
async def test_m333_sem_sku_nao_grava() -> None:
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL, assert_all_called=False) as router:
        _rotas(router, [_promo("A1", "FIXED_PRICE", "VARIATION", _no_produto(SKU))])
        put_route = router.put("/promotion/202309/activities/A1/products")
        result = await client.update_discount_price(PROD, "", 1177.0, exigir_sku=True)
    assert (result.status, result.error_code) == (
        SyncStatus.SKIPPED,
        MOTIVO_PROMOCAO_ANUNCIO_INTEIRO,
    )
    assert not put_route.called


@pytest.mark.asyncio
async def test_m333_sem_exigir_sku_o_product_continua_como_hoje() -> None:
    """O anúncio comum (sem `exigir_sku`) segue gravando no produto, como antes."""
    client = TikTokClient(_creds())
    with respx.mock(base_url=TIKTOK_BASE_URL) as router:
        _rotas(router, [_promo("A2", "FIXED_PRICE", "PRODUCT", [{"id": PROD}])])
        put_route = router.put("/promotion/202309/activities/A2/products").mock(
            return_value=httpx.Response(200, json={"code": 0, "data": {}})
        )
        result = await client.update_discount_price(PROD, "", 150.0)
    assert result.status == SyncStatus.OK
    assert b'"skus":[]' in put_route.calls.last.request.content
