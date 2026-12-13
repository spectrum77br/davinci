"""TikTok Shop client (full implementation).

Implements `MarketplaceClient` for TikTok Shop using API v202309.
Supports: test_connection, update_stock, update_price, activate_product,
search_products, update_price_with_activation, OAuth (authorize/exchange/
refresh), and lazy access_token refresh before each request.

Auth: HMAC-SHA256 signing per TikTok v202309 spec.
Credentials shape stored in `integrations.credentials`:
    {
      "app_key":                 str,
      "app_secret":              str,
      "service_id":              str,   # filled at integration creation
      "access_token":            str,
      "refresh_token":           str,
      "shop_cipher":             str,
      "shop_name":               str,
      "open_id":                 str,
      "seller_name":             str,
      "seller_base_region":      str,
      "token_expires_at":        int,   # epoch seconds
      "refresh_token_expires_at": int,  # epoch seconds
    }
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from collections.abc import AsyncIterator, Iterable
from typing import TYPE_CHECKING, Any

import httpx
import structlog

from app.services.marketplaces.base import SyncResult, SyncStatus, TestResult

if TYPE_CHECKING:
    from app.models import ProductLink

logger = structlog.get_logger()

# Leitura da lista (botão Atualizar): as mesmas proteções do Vincular
# (auto_link.TIKTOK_PAGE_TIMEOUT_SECONDS e MAX_PAGES do _link_tiktok_integration).
LISTA_PAGINA_TIMEOUT_S = 45.0
LISTA_MAX_PAGINAS = 200

# Erro de envio que quer dizer "o produto não aceita mais estoque" (congelado,
# excluído, desativado pela plataforma) — inclusive depois da tentativa de
# reativar.
_TIKTOK_STATUS_BLOQUEADO = (
    "must be in one of these statuses",
    "change the product to one of these statuses",
    "não foi possível reativá-lo",
)
_TIKTOK_PASSAGEIRO = ("internal error", "retry later", "service unavailable", "timeout", "busy")

TIKTOK_BASE_URL = "https://open-api.tiktokglobalshop.com"
TIKTOK_AUTH_BASE = "https://auth.tiktok-shops.com"
TIKTOK_AUTHORIZE_BASE = "https://services.tiktokshop.com/open/authorize"
TOKEN_REFRESH_BUFFER_SEC = 300  # refresh if expiring within 5 min

# M-333 (03/12/2026): no anúncio com variações de preços diferentes (misto/trava da Tabela de
# Preços), a promoção que grava o preço no PRODUTO (nível PRODUCT) levaria o último preço a todas
# as variações. O envio não manda nada nesse anúncio e diz isto.
MOTIVO_PROMOCAO_ANUNCIO_INTEIRO = (
    "Promoção do TikTok no anúncio inteiro: não dá para mandar preço diferente por variação"
)
_NIVEL_POR_SKU = "VARIATION"

# TikTok returns `access_token_expire_in` / `refresh_token_expire_in` as an
# ABSOLUTE epoch timestamp (the instant of expiry), not a relative duration —
# e.g. an access token issued now comes back as `now + 604800` (7 days). The
# old code did `now + expire_in`, doubling it to ~year 2083, which made every
# refresh path (lazy, cron, column) believe the token was valid for decades
# and never refresh it — so tokens silently died at their real 7-day expiry
# and all pushes failed with 105002 "Expired credentials". Normalise both
# conventions defensively: a value already in the future is treated as an
# absolute expiry; a small value is treated as a duration from `now`.
_EXPIRED_CREDS_CODES = {105002, 36009005}


def _norm_expiry(value: Any, now: int) -> int:
    v = int(value or 0)
    if v <= 0:
        return 0
    return v if v > now else now + v

# Explicit connect+read timeout for every product/search/inventory call. The
# bare `timeout=15.0` used before is a single number httpx spreads across all
# phases, but its read timeout is *per socket read* (it resets on each byte),
# so a TikTok endpoint dribbling bytes could keep a request alive far past 15s
# and wedge the auto-link job — which was the "TikTok trava e não vincula"
# symptom. A tighter, explicit connect + a bounded read is the floor; the
# auto-link loop stacks an asyncio.wait_for wall on top as belt-and-suspenders.
TIKTOK_DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0)


class TikTokClient:
    def __init__(
        self,
        creds: dict,
        on_token_refresh=None,
        *,
        timeout: httpx.Timeout | float | None = None,
    ):
        self.creds = dict(creds)
        self._on_refresh = on_token_refresh
        self._timeout = timeout if timeout is not None else TIKTOK_DEFAULT_TIMEOUT
        # Per-instance memo for promotion lookups so a product with several
        # variations doesn't re-search + re-fetch the shop's activities on
        # every variation during one price push.
        self._promo_search_cache: list[dict] | None = None
        self._promo_activity_cache: dict[str, dict | None] = {}

    @property
    def app_key(self) -> str:
        return str(self.creds.get("app_key") or "").strip()

    @property
    def app_secret(self) -> str:
        return str(self.creds.get("app_secret") or "").strip()

    @property
    def access_token(self) -> str:
        return str(self.creds.get("access_token") or "").strip()

    @property
    def shop_cipher(self) -> str:
        return str(self.creds.get("shop_cipher") or "").strip()

    @property
    def refresh_token_value(self) -> str:
        return str(self.creds.get("refresh_token") or "").strip()

    @property
    def token_expires_at(self) -> int:
        return int(self.creds.get("token_expires_at") or 0)

    # ---------------------------------------------------------------- OAuth (static)

    @staticmethod
    def authorize_url(service_id: str, state: str) -> str:
        """Builds TikTok Partner authorize URL. The TikTok Partner Center
        receives the user, then redirects back to the app's configured
        callback with `?code=...&state=...`.
        """
        if not service_id:
            raise ValueError("service_id is required to build a TikTok authorize URL")
        return (
            f"{TIKTOK_AUTHORIZE_BASE}"
            f"?service_id={service_id}&state={state}"
        )

    @staticmethod
    async def exchange_code(code: str, app_key: str, app_secret: str) -> dict:
        """Exchange an auth code for access+refresh tokens.

        Returns the raw `data` dict from TikTok's response, augmented with
        absolute expiry timestamps.
        """
        async with httpx.AsyncClient(timeout=15.0) as c:
            r = await c.get(
                f"{TIKTOK_AUTH_BASE}/api/v2/token/get",
                params={
                    "app_key": app_key,
                    "app_secret": app_secret,
                    "auth_code": code,
                    "grant_type": "authorized_code",
                },
            )
        r.raise_for_status()
        body = r.json()
        if body.get("code") != 0:
            raise RuntimeError(f"TikTok token/get failed: {body.get('message')}")
        data = body.get("data") or {}
        now = int(time.time())
        data["token_expires_at"] = _norm_expiry(
            data.get("access_token_expire_in"), now
        )
        data["refresh_token_expires_at"] = _norm_expiry(
            data.get("refresh_token_expire_in"), now
        )
        return data

    @staticmethod
    async def refresh_access_token(
        refresh_token: str, app_key: str, app_secret: str
    ) -> dict:
        """Use a refresh_token to obtain a new access_token."""
        async with httpx.AsyncClient(timeout=15.0) as c:
            r = await c.get(
                f"{TIKTOK_AUTH_BASE}/api/v2/token/refresh",
                params={
                    "app_key": app_key,
                    "app_secret": app_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        r.raise_for_status()
        body = r.json()
        if body.get("code") != 0:
            raise RuntimeError(f"TikTok token/refresh failed: {body.get('message')}")
        data = body.get("data") or {}
        now = int(time.time())
        data["token_expires_at"] = _norm_expiry(
            data.get("access_token_expire_in"), now
        )
        data["refresh_token_expires_at"] = _norm_expiry(
            data.get("refresh_token_expire_in"), now
        )
        return data

    @staticmethod
    async def fetch_shop_info(
        access_token: str, app_key: str, app_secret: str
    ) -> dict:
        """Fetches the authorized shop record (shop_cipher, shop_name, region).

        Calls `/authorization/202309/shops` *without* a shop_cipher (the
        endpoint that returns the cipher itself). Returns the first shop
        in the response or an empty dict.
        """
        path = "/authorization/202309/shops"
        ts = int(time.time())
        params: dict[str, str] = {"app_key": app_key, "timestamp": str(ts)}
        sign = _sign(app_secret, path, params)
        params["sign"] = sign
        params["access_token"] = access_token
        async with httpx.AsyncClient(timeout=15.0) as c:
            r = await c.get(
                f"{TIKTOK_BASE_URL}{path}",
                params=params,
                headers={
                    "x-tts-access-token": access_token,
                    "content-type": "application/json",
                },
            )
        r.raise_for_status()
        body = r.json()
        if body.get("code") != 0:
            raise RuntimeError(f"TikTok shops fetch failed: {body.get('message')}")
        shops = (body.get("data") or {}).get("shops") or []
        return shops[0] if shops else {}

    # ---------------------------------------------------------------- token freshness

    async def refresh(self) -> None:
        """Force a token refresh via the refresh_token and persist the new
        tokens through the `on_token_refresh` callback. Used by the periodic
        token-refresh cron and as the self-heal on an expired-credentials
        response. No-op when the refresh_token / app creds are missing."""
        rt = self.refresh_token_value
        if not rt or not self.app_key or not self.app_secret:
            return
        data = await TikTokClient.refresh_access_token(
            rt, self.app_key, self.app_secret
        )
        self.creds.update(
            {
                "access_token": data.get("access_token") or self.creds.get("access_token"),
                "refresh_token": data.get("refresh_token") or rt,
                "token_expires_at": data["token_expires_at"],
                "refresh_token_expires_at": data["refresh_token_expires_at"],
            }
        )
        if self._on_refresh is not None:
            try:
                await self._on_refresh(self.creds)
            except Exception as e:  # noqa: BLE001
                logger.warning("tiktok_refresh_callback_failed", err=str(e))

    async def _ensure_fresh_token(self, *, force: bool = False) -> None:
        """Refresh access_token before requests if it's near expiry (or when
        `force` is set, e.g. after an expired-credentials response).

        Skipped when refresh_token is missing (e.g. legacy creds). When not
        forcing, also skipped if the stored expiry is still comfortably ahead.
        """
        rt = self.refresh_token_value
        if not rt or not self.app_key or not self.app_secret:
            return
        if not force:
            exp = self.token_expires_at
            if not exp:
                return
            if exp - int(time.time()) > TOKEN_REFRESH_BUFFER_SEC:
                return
        try:
            await self.refresh()
        except Exception as e:  # noqa: BLE001
            logger.warning("tiktok_refresh_failed", err=str(e))

    # ---------------------------------------------------------------- signing

    def _timestamp(self) -> int:
        return int(time.time())

    def _generate_sign(
        self,
        path: str,
        query_params: dict[str, str],
        body: str | None = None,
    ) -> str:
        """HMAC-SHA256 signature per TikTok v202309 spec.

        Steps:
        1. Filter out 'sign' and 'access_token' from query params
        2. Sort remaining params alphabetically by key
        3. Concatenate: path + sorted {key}{value} pairs
        4. Append body if present (POST with JSON body)
        5. Wrap with secret on both sides: secret + string + secret
        6. HMAC-SHA256(secret, wrapped_string) → hex
        """
        filtered = {
            k: v
            for k, v in query_params.items()
            if k not in ("sign", "access_token")
        }
        sorted_keys = sorted(filtered.keys())

        sign_string = path
        for key in sorted_keys:
            sign_string += key + filtered[key]

        if body:
            sign_string += body

        wrapped = self.app_secret + sign_string + self.app_secret
        return hmac.new(
            self.app_secret.encode(), wrapped.encode(), hashlib.sha256
        ).hexdigest()

    def _build_get_params(
        self, path: str, extra_params: dict[str, str] | None = None
    ) -> dict[str, str]:
        """Build query params for a GET request (no body)."""
        ts = self._timestamp()
        params: dict[str, str] = {
            "app_key": self.app_key,
            "timestamp": str(ts),
        }
        if self.shop_cipher:
            params["shop_cipher"] = self.shop_cipher
        if extra_params:
            params.update(extra_params)

        sign = self._generate_sign(path, params)
        return {**params, "sign": sign, "access_token": self.access_token}

    def _build_post_params(
        self,
        path: str,
        body: str,
        extra_params: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """Build query params for a POST request (with body in signature)."""
        ts = self._timestamp()
        params: dict[str, str] = {
            "app_key": self.app_key,
            "timestamp": str(ts),
        }
        if self.shop_cipher:
            params["shop_cipher"] = self.shop_cipher
        if extra_params:
            params.update(extra_params)

        sign = self._generate_sign(path, params, body)
        return {**params, "sign": sign, "access_token": self.access_token}

    # ---------------------------------------------------------------- HTTP helpers

    @staticmethod
    def _expired_creds(resp: dict) -> bool:
        """True when a 200-OK TikTok body signals an expired access token
        (code 105002 / 36009005) — the trigger to force-refresh and retry."""
        return resp.get("code") in _EXPIRED_CREDS_CODES

    async def _get(
        self,
        path: str,
        extra_params: dict[str, str] | None = None,
        *,
        _retried: bool = False,
    ) -> dict:
        await self._ensure_fresh_token()
        params = self._build_get_params(path, extra_params)
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            r = await c.get(
                f"{TIKTOK_BASE_URL}{path}",
                params=params,
                headers={
                    "x-tts-access-token": self.access_token,
                    "content-type": "application/json",
                },
            )
        if r.status_code == 200:
            body = r.json()
            if self._expired_creds(body) and not _retried:
                await self._ensure_fresh_token(force=True)
                return await self._get(path, extra_params, _retried=True)
            return body
        return {"code": r.status_code, "message": r.text[:500]}

    async def _post(
        self,
        path: str,
        body: dict | None = None,
        extra_params: dict[str, str] | None = None,
        *,
        _retried: bool = False,
    ) -> dict:
        await self._ensure_fresh_token()
        body_str = json.dumps(body or {}, separators=(",", ":"), ensure_ascii=False)
        params = self._build_post_params(path, body_str, extra_params)
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            r = await c.post(
                f"{TIKTOK_BASE_URL}{path}",
                content=body_str,
                params=params,
                headers={
                    "x-tts-access-token": self.access_token,
                    "content-type": "application/json",
                },
            )
        if r.status_code == 200:
            resp = r.json()
            if self._expired_creds(resp) and not _retried:
                await self._ensure_fresh_token(force=True)
                return await self._post(path, body, extra_params, _retried=True)
            return resp
        return {"code": r.status_code, "message": r.text[:500]}

    async def _put(
        self,
        path: str,
        body: dict | None = None,
        extra_params: dict[str, str] | None = None,
        *,
        _retried: bool = False,
    ) -> dict:
        await self._ensure_fresh_token()
        body_str = json.dumps(body or {}, separators=(",", ":"), ensure_ascii=False)
        params = self._build_post_params(path, body_str, extra_params)
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            r = await c.put(
                f"{TIKTOK_BASE_URL}{path}",
                content=body_str,
                params=params,
                headers={
                    "x-tts-access-token": self.access_token,
                    "content-type": "application/json",
                },
            )
        if r.status_code == 200:
            resp = r.json()
            if self._expired_creds(resp) and not _retried:
                await self._ensure_fresh_token(force=True)
                return await self._put(path, body, extra_params, _retried=True)
            return resp
        return {"code": r.status_code, "message": r.text[:500]}

    # ---------------------------------------------------------------- MarketplaceClient interface

    async def test_connection(self) -> TestResult:
        required = ("app_key", "app_secret", "access_token", "shop_cipher")
        missing = [k for k in required if not self.creds.get(k)]
        if missing:
            return TestResult(
                ok=False, detail=f"missing_credentials: {','.join(missing)}"
            )
        try:
            # Get Authorized Shops — validates token
            path = "/authorization/202309/shops"
            ts = self._timestamp()
            params: dict[str, str] = {
                "app_key": self.app_key,
                "timestamp": str(ts),
            }
            sign = self._generate_sign(path, params)
            params["sign"] = sign
            params["access_token"] = self.access_token

            async with httpx.AsyncClient(timeout=15.0) as c:
                r = await c.get(
                    f"{TIKTOK_BASE_URL}{path}",
                    params=params,
                    headers={
                        "x-tts-access-token": self.access_token,
                        "content-type": "application/json",
                    },
                )

            data = r.json() if r.status_code == 200 else {}
            if data.get("code") == 0:
                shops = data.get("data", {}).get("shops", [])
                names = ", ".join(
                    (s.get("name") or s.get("shop_name") or "?") for s in shops
                )
                return TestResult(
                    ok=True,
                    detail=f"Lojas: {names or 'N/A'}",
                    info={"shops": shops},
                )
            return TestResult(
                ok=False,
                detail=f"TikTok error: {data.get('message', 'Unknown')}",
            )
        except httpx.HTTPError as e:
            return TestResult(ok=False, detail=f"http_error: {e}")
        except Exception as e:  # noqa: BLE001
            return TestResult(ok=False, detail=f"error: {e}")

    async def get_order_settlements(self, order_id: str) -> dict:
        """Settlement / statement transactions for one order.

        TikTok v202309 Finance API:
            GET /finance/202309/orders/{order_id}/statement_transactions

        The old V1 path (/api/finance/order/settlements) was retired and now
        answers HTTP 410. This endpoint also requires the app to hold the
        Finance access scope; without it TikTok returns 401 code 105005.
        `_get` adds shop_cipher + signing + access_token automatically.
        """
        return await self._get(
            f"/finance/202309/orders/{order_id}/statement_transactions"
        )

    async def get_unsettled_orders(
        self,
        *,
        search_time_ge: int,
        search_time_lt: int,
        page_size: int = 100,
        page_token: str | None = None,
    ) -> dict:
        """Pedidos AINDA NÃO liquidados, com a estimativa oficial de repasse.

        TikTok Finance API v202507 (validado ao vivo em 01/09/26):
            GET /finance/202507/orders/unsettled

        É o número que a Central do Vendedor mostra na hora ("to settle"):
        cada linha traz `order_id`, `est_settlement_amount` (líquido estimado),
        `est_revenue_amount`, `est_fee_tax_amount`, `est_shipping_cost_amount`,
        `type` (ORDER | ajuste com `adjustment_id`) e `unsettled_reason`
        (ex.: WAITING_FOR_PACKAGE_DELIVERY) — disponível já no dia do pedido,
        muito antes do statement real (que só sai dias após a entrega e é o
        que `get_order_settlements` consulta). `search_time_*` em epoch (s);
        paginação via `next_page_token`. `_get` injeta shop_cipher +
        assinatura + access_token.
        """
        params = {
            "search_time_ge": str(search_time_ge),
            "search_time_lt": str(search_time_lt),
            "sort_field": "order_create_time",
            "sort_order": "DESC",
            "page_size": str(page_size),
        }
        if page_token:
            params["page_token"] = page_token
        return await self._get("/finance/202507/orders/unsettled", params)

    async def get_order_detail(self, order_id: str) -> dict:
        """Detalhe de UM pedido (Order API 202309). Traz `status`
        (UNPAID/IN_TRANSIT/DELIVERED/COMPLETED/CANCELLED/...), `tracking_number`
        e `recipient_address.district_info` (destino). Best-effort: devolve o
        1º pedido de `data.orders` ou {} se a TikTok não achar.

            GET /order/202309/orders?ids={order_id}

        `_get` injeta shop_cipher + assinatura + access_token."""
        resp = await self._get("/order/202309/orders", {"ids": str(order_id)})
        if resp.get("code") not in (0, None):
            return {}
        orders = (resp.get("data") or {}).get("orders") or []
        return orders[0] if orders else {}

    async def get_order_status_map(self, order_ids: list[str]) -> dict[str, dict]:
        """Batch: `status` + `update_time` de até 50 pedidos por chamada.

            GET /order/202309/orders?ids=id1,id2,...

        Retorna `{order_id: {"status": STR_UPPER, "update_time": int | None}}`
        só pros pedidos que a TikTok devolveu — ausentes ficam fora do mapa.
        Espelha `ShopeeClient.get_order_status_map` pra que o sweep de envio
        (`marketplace_shipment_check`) resolva TikTok em lote em vez de 1
        request por pedido.

        `update_time` é epoch (UTC) da última mudança de estado — usado pra
        carimbar `em_andamento_data` com a data real do envio.
        """
        if not order_ids:
            return {}
        out: dict[str, dict] = {}
        chunk_size = 50  # máximo da TikTok por chamada.
        for i in range(0, len(order_ids), chunk_size):
            chunk = [str(o) for o in order_ids[i : i + chunk_size]]
            try:
                resp = await self._get("/order/202309/orders", {"ids": ",".join(chunk)})
            except httpx.HTTPError as e:
                logger.warning("tiktok_get_order_status_http_error", err=str(e)[:200])
                continue
            if resp.get("code") not in (0, None):
                logger.warning(
                    "tiktok_get_order_status_api_error",
                    code=resp.get("code"), msg=str(resp.get("message"))[:200],
                )
                continue
            for o in (resp.get("data") or {}).get("orders") or []:
                oid = str((o or {}).get("id") or "").strip()
                if not oid:
                    continue
                update_time = o.get("update_time")
                rts_sla = o.get("rts_sla_time")  # "despachar até" (epoch UTC)
                out[oid] = {
                    "status": str(o.get("status") or "").strip().upper(),
                    "update_time": int(update_time) if update_time else None,
                    "rts_sla_time": int(rts_sla) if rts_sla else None,
                }
        return out

    # ---- listagem de pedidos por período (Ouvidoria › Vigia de importação) --

    async def search_orders(
        self,
        *,
        create_time_ge: int,
        create_time_lt: int,
        page_size: int = 100,
        page_token: str | None = None,
        order_status: str | None = None,
    ) -> dict:
        """UMA página dos pedidos CRIADOS na janela (epoch UTC, `ge` inclusivo
        e `lt` exclusivo).

            POST /order/202309/orders/search

        Filtros vão no body (`create_time_ge`/`create_time_lt` [+
        `order_status`]); paginação e ordem na query (`page_size`,
        `page_token`, `sort_field=create_time`, `sort_order=DESC` — mais
        novo primeiro). `_post` injeta shop_cipher + assinatura + access_token.

        Formato validado em produção (21/09): devolve o `data` cru —

          * `orders[]` — cada um com `id` (número do pedido na TikTok, o
            `numeroLoja` do Bling), `status` (UNPAID = não pago; ON_HOLD =
            retenção de 24 h da TikTok, o Bling só importa quando sai;
            AWAITING_SHIPMENT/AWAITING_COLLECTION/IN_TRANSIT/DELIVERED/
            COMPLETED = pago e seguindo; CANCELLED), `create_time` e
            `paid_time` (epoch UTC — `paid_time` é a hora que conta pra
            tolerância do vigia), além dos demais campos do pedido;
          * `next_page_token` — vazio na última página.

        Erro de API (code != 0) ou HTTP fora do 200 LEVANTA RuntimeError em
        vez do best-effort do `_search_returns`: o vigia precisa saber que a
        conta está sem acesso, senão trataria "erro" como "zero pedidos" e
        fecharia as ocorrências da conta como se tivessem sumido.
        """
        body: dict[str, Any] = {
            "create_time_ge": int(create_time_ge),
            "create_time_lt": int(create_time_lt),
        }
        if order_status:
            body["order_status"] = order_status
        extra = {
            "page_size": str(page_size),
            "sort_field": "create_time",
            "sort_order": "DESC",
        }
        if page_token:
            extra["page_token"] = page_token
        resp = await self._post("/order/202309/orders/search", body, extra)
        if resp.get("code") not in (0, None):
            raise RuntimeError(
                f"tiktok_search_orders {resp.get('code')}: {str(resp.get('message'))[:200]}"
            )
        data = resp.get("data")
        return data if isinstance(data, dict) else {}

    async def iter_orders(
        self,
        *,
        create_time_ge: int,
        create_time_lt: int,
        page_size: int = 100,
        order_status: str | None = None,
    ) -> AsyncIterator[dict]:
        """Todos os pedidos criados na janela, um por vez, seguindo o
        `next_page_token` até vir vazio (teto de 50 páginas, como o
        `_search_returns`). Erro levanta — ver `search_orders`."""
        token: str | None = None
        paginas = 0
        while True:
            data = await self.search_orders(
                create_time_ge=create_time_ge,
                create_time_lt=create_time_lt,
                page_size=page_size,
                page_token=token,
                order_status=order_status,
            )
            for o in data.get("orders") or []:
                if isinstance(o, dict):
                    yield o
            token = data.get("next_page_token") or None
            paginas += 1
            if not token or paginas >= 50:
                break

    # Máximo de `order_ids` por chamada do returns/search (mesmo teto de 50 do
    # `ids` do Order API — a doc do returns/search não fixa outro).
    _RETURNS_ORDER_IDS_LOTE = 50

    async def get_return_list(
        self,
        *,
        update_time_from: int | None = None,
        update_time_to: int | None = None,
        page_size: int = 50,
        order_ids: list[str] | None = None,
    ) -> list[dict]:
        """Devoluções da loja (returns/search). Dois modos de busca:

        - janela: `update_time_from`/`update_time_to` (epoch UTC) → casos cuja
          situação MUDOU na janela (o sweep de pós-venda usa 15 dias);
        - `order_ids`: casos DESSES pedidos, SEM filtro de tempo — acha a
          devolução aberta meses atrás e nunca mais mexida, que a janela
          perderia (aba Acompanhamento de Devoluções). Lotes de até 50 ids por
          chamada; ids vazios/duplicados são descartados.

            POST /return_refund/202309/returns/search

        Formato medido ao vivo (28/08 e 03/09): filtros no body
        (`update_time_ge`/`update_time_lt` ou `order_ids`), `page_size`/
        `page_token` na query; itens em `data.return_orders[]` com `order_id`/
        `return_id`/`return_status` (RETURN_OR_REFUND_REQUEST_PENDING,
        AWAITING_BUYER_SHIP, BUYER_SHIPPED_ITEM, ..._COMPLETE, ..._CANCEL)/
        `return_type` (REFUND | RETURN_AND_REFUND | REPLACEMENT)/
        `return_tracking_number`/`return_provider_name`/`create_time`/
        `update_time`; paginação por `next_page_token`. Best-effort: erro loga
        e devolve o que já juntou — não derruba quem chamou.
        """
        if order_ids is not None:
            ids = [str(o or "").strip() for o in order_ids]
            ids = list(dict.fromkeys(i for i in ids if i))  # dedup, mantém a ordem
            out: list[dict] = []
            lote = self._RETURNS_ORDER_IDS_LOTE
            for i in range(0, len(ids), lote):
                out.extend(
                    await self._search_returns({"order_ids": ids[i : i + lote]}, page_size)
                )
            return out
        if update_time_from is None or update_time_to is None:
            raise ValueError(
                "get_return_list: informe order_ids ou update_time_from/update_time_to"
            )
        return await self._search_returns(
            {"update_time_ge": update_time_from, "update_time_lt": update_time_to},
            page_size,
        )

    async def _search_returns(self, body: dict, page_size: int) -> list[dict]:
        """Uma busca do returns/search com o `body` dado, seguindo o
        `next_page_token` até acabar (teto de 50 páginas). Erro HTTP/API loga e
        devolve o que já juntou."""
        path = "/return_refund/202309/returns/search"
        out: list[dict] = []
        token: str | None = None
        pages = 0
        while True:
            # `locale` pt-BR: sem ele a TikTok devolve os textos do caso
            # (`return_reason_text`) em inglês — o mesmo motivo pelo qual o
            # get_return_records já pede pt-BR.
            extra = {"page_size": str(page_size), "locale": "pt-BR"}
            if token:
                extra["page_token"] = token
            try:
                resp = await self._post(path, body, extra)
            except httpx.HTTPError as e:
                logger.warning("tiktok_get_return_list_http_error", err=str(e)[:200])
                break
            if resp.get("code") not in (0, None):
                logger.warning(
                    "tiktok_get_return_list_api_error",
                    code=resp.get("code"), msg=str(resp.get("message"))[:200],
                )
                break
            data = resp.get("data") or {}
            out.extend(data.get("return_orders") or [])
            token = data.get("next_page_token")
            pages += 1
            if not token or pages > 50:
                break
        return out

    # ---- devolução recebida com problema (recusa do pacote) -----------------

    async def _post_multipart(
        self,
        path: str,
        *,
        files: dict,
        data: dict | None = None,
        extra_params: dict[str, str] | None = None,
        shop_cipher: bool = True,
        _retried: bool = False,
    ) -> dict:
        """POST multipart/form-data (upload de imagem). Pela regra de assinatura
        da TikTok o corpo multipart NÃO entra na string assinada — só path +
        query ordenada, como no GET. `shop_cipher=False` pros endpoints de
        nível vendedor (Upload Product Image): com o cipher a TikTok responde
        36009004 "The 'shop_cipher' query parameter is not required"."""
        await self._ensure_fresh_token()
        if shop_cipher:
            params = self._build_get_params(path, extra_params)
        else:
            base: dict[str, str] = {"app_key": self.app_key, "timestamp": str(self._timestamp())}
            if extra_params:
                base.update(extra_params)
            params = {**base, "sign": self._generate_sign(path, base), "access_token": self.access_token}
        # upload pode demorar: timeout próprio (o self._timeout é um httpx.Timeout)
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=30.0)) as c:
            r = await c.post(
                f"{TIKTOK_BASE_URL}{path}",
                params=params,
                files=files,
                data=data or {},
                headers={"x-tts-access-token": self.access_token},
            )
        if r.status_code == 200:
            resp = r.json()
            if self._expired_creds(resp) and not _retried:
                await self._ensure_fresh_token(force=True)
                return await self._post_multipart(
                    path, files=files, data=data, extra_params=extra_params,
                    shop_cipher=shop_cipher, _retried=True,
                )
            return resp
        return {"code": r.status_code, "message": r.text[:500]}

    async def upload_image(
        self,
        filename: str,
        content: bytes,
        mime: str = "image/jpeg",
        *,
        use_case: str = "DESCRIPTION_IMAGE",
    ) -> dict:
        """Sobe uma imagem (evidência da devolução) — POST /product/202309/images/upload,
        form `data`. Devolve `{uri, url, width, height}`; o `uri` é o `image_id`
        que entra no `reject_return`. JPG/PNG/WEBP ≤ 10 MB. Levanta com o erro da API."""
        resp = await self._post_multipart(
            "/product/202309/images/upload",
            files={"data": (filename, content, mime)},
            data={"use_case": use_case},
            shop_cipher=False,
        )
        if resp.get("code") not in (0, None):
            raise RuntimeError(
                f"tiktok_upload_image code={resp.get('code')} msg={str(resp.get('message'))[:300]}"
            )
        d = resp.get("data") or {}
        if not d.get("uri"):
            raise RuntimeError(f"tiktok_upload_image sem uri: {str(resp)[:300]}")
        return d

    async def get_return_records(self, return_id: str, *, locale: str = "pt-BR") -> list[dict]:
        """Linha do tempo da devolução (GET /return_refund/202309/returns/{id}/records):
        eventos com `role` (BUYER/SELLER/OPERATOR/SYSTEM), `create_time`, notas e
        mídias. [] em erro (o acompanhamento é best-effort)."""
        resp = await self._get(
            f"/return_refund/202309/returns/{return_id}/records", {"locale": locale}
        )
        if resp.get("code") not in (0, None):
            logger.info(
                "tiktok_return_records_error",
                code=resp.get("code"), msg=str(resp.get("message"))[:200],
            )
            return []
        d = resp.get("data") or {}
        lista = d.get("records") or d.get("return_records") or []
        return [r for r in lista if isinstance(r, dict)]

    async def get_return_records_strict(
        self, return_id: str, *, locale: str = "pt-BR"
    ) -> list[dict]:
        """A mesma linha do tempo do `get_return_records`, mas LEVANTA em erro
        da API (aquele devolve [] e não separa "sem eventos" de "falhou"). Só
        leitura (GET). É de onde o atendimento tira o MOTIVO do caso
        (`atendimento.reclamacoes_devolucoes`): a TikTok não tem GET do
        detalhe da devolução (`returns/{id}` = 404, medido em 02/10/2026), e o
        evento do comprador que abre o caso (`ORDER_RETURN`/`ORDER_REFUND`)
        traz o `reason_text` — o rótulo da TikTok, em pt-BR com o `locale`."""
        resp = await self._get(
            f"/return_refund/202309/returns/{return_id}/records", {"locale": locale}
        )
        if resp.get("code") not in (0, None):
            raise RuntimeError(
                f"tiktok_return_records code={resp.get('code')} "
                f"msg={str(resp.get('message'))[:200]}"
            )
        d = resp.get("data") or {}
        lista = d.get("records") or d.get("return_records") or []
        return [r for r in lista if isinstance(r, dict)]

    async def get_reject_reasons(self, return_id: str, *, locale: str = "pt-BR") -> list[dict]:
        """Motivos de recusa válidos pra ESSA devolução no estado atual
        (GET /return_refund/202309/reject_reasons?return_or_cancel_id=…) →
        `[{name, text}]`. [] em erro (quem chama decide)."""
        resp = await self._get(
            "/return_refund/202309/reject_reasons",
            {"return_or_cancel_id": str(return_id), "locale": locale},
        )
        if resp.get("code") not in (0, None):
            logger.warning(
                "tiktok_reject_reasons_error",
                code=resp.get("code"), msg=str(resp.get("message"))[:200],
            )
            return []
        d = resp.get("data") or {}
        lista = d.get("reasons") or d.get("reject_reasons") or []
        return [r for r in lista if isinstance(r, dict)]

    async def reject_return(
        self,
        return_id: str,
        *,
        decision: str,
        reject_reason: str,
        comment: str,
        images: list[dict] | None = None,
        idempotency_key: str | None = None,
    ) -> dict:
        """Recusa da devolução — POST /return_refund/202309/returns/{return_id}/reject.
        `decision`: REJECT_RECEIVED_PACKAGE (pacote chegou com problema; exige
        return_status=BUYER_SHIPPED_ITEM) | REJECT_REFUND | REJECT_RETURN.
        `reject_reason`: name de `get_reject_reasons` (pacote recebido:
        reverse_reject_return_parcel_reason_1..5). `images`: até 6
        `{image_id: uri, mime_type, width, height}` do `upload_image`.
        Levanta com o erro da API (25011025 quick refund, 25011010 arbitragem…)."""
        body: dict = {"decision": decision, "reject_reason": reject_reason, "comment": comment}
        if images:
            body["images"] = images
        extra = {"idempotency_key": idempotency_key} if idempotency_key else None
        resp = await self._post(f"/return_refund/202309/returns/{return_id}/reject", body, extra)
        if resp.get("code") not in (0, None):
            raise RuntimeError(
                f"tiktok_reject_return code={resp.get('code')} msg={str(resp.get('message'))[:300]}"
            )
        return resp.get("data") or {}

    async def approve_return(
        self,
        return_id: str,
        *,
        decision: str,
        idempotency_key: str | None = None,
    ) -> dict:
        """Aprovação da loja — POST /return_refund/202309/returns/{return_id}/approve
        (documentação oficial 202309, lida em 18/11/2026). `decision`:
        APPROVE_RETURN (o pedido de devolução + reembolso), APPROVE_REFUND (o
        pedido de só reembolso) ou APPROVE_RECEIVED_PACKAGE (o pacote que o
        comprador já mandou de volta). Sem `buyer_keep_item` nem `partial_refund`:
        o atendimento só aprova o que o comprador pediu. `idempotency_key` na
        query: a mesma chave na nova tentativa não vira duas decisões. Levanta
        com o erro da API (25011012/25011013 status, 25020004 tipo, 25011010
        arbitragem…), como o `reject_return`."""
        extra = {"idempotency_key": idempotency_key} if idempotency_key else None
        resp = await self._post(
            f"/return_refund/202309/returns/{return_id}/approve", {"decision": decision}, extra
        )
        if resp.get("code") not in (0, None):
            raise RuntimeError(
                f"tiktok_approve_return code={resp.get('code')} "
                f"msg={str(resp.get('message'))[:300]}"
            )
        return resp.get("data") or {}

    async def get_tracking(self, order_id: str) -> dict:
        """Eventos de rastreio de UM pedido (Fulfillment API 202309). Retorna o
        `data` com `tracking` = lista de eventos (`description` em inglês,
        `update_time_millis`). {} se a TikTok não devolver.

            GET /fulfillment/202309/orders/{order_id}/tracking

        `_get` injeta shop_cipher + assinatura + access_token."""
        resp = await self._get(f"/fulfillment/202309/orders/{order_id}/tracking")
        if resp.get("code") not in (0, None):
            return {}
        return resp.get("data") or {}

    # ---- chat com o comprador (Customer Service API 202309) -----------------
    #
    # Para a caixa `/atendimento` (services/atendimento/tiktok.py). Em 25/09/2026
    # as 8 lojas respondem `401 · 105005 Access denied`: o app ainda NÃO tem o
    # escopo `seller.customer_service` (pedido manual no Partner Center). Os
    # métodos devolvem o corpo CRU (`code`/`message`/`data`) — é quem chama que
    # decide que 401/105005 é "sem escopo" e não erro a cada rodada. Formato
    # pela documentação oficial (não medido). Nenhum método de LEITURA aqui
    # chama o `Read Message`: ler pelo DaVinci apagaria o "não lido" da equipe.
    # 14/10/2026 (decisão do dono): o `cs_read_message` existe, mas só a
    # PESSOA que mexe na caixa marca, ao ABRIR a conversa de uma loja em que o
    # DaVinci responde (`services/atendimento/lida.py`).

    async def cs_conversations(
        self, page_size: int = 20, page_token: str | None = None
    ) -> dict:
        """Uma página das conversas da loja com compradores.

            GET /customer_service/202309/conversations

        `data.conversations[]`: `id`, `participants[]` (`role` BUYER/SHOP/
        CUSTOMER_SERVICE, `user_id` — o mesmo da Order API —, `im_user_id`,
        `nickname`), `latest_message` (mesmo formato das mensagens),
        `unread_count`, `can_send_message`, `create_time` (s).
        `data.next_page_token` vazio = acabou. Máximo de 20 por página (doc).
        `locale=pt-BR`: as mensagens do SISTEMA vêm em português."""
        params = {"page_size": str(min(max(1, int(page_size)), 20)), "locale": "pt-BR"}
        if page_token:
            params["page_token"] = str(page_token)
        return await self._get("/customer_service/202309/conversations", params)

    async def cs_messages(
        self,
        conversation_id: str,
        page_size: int = 10,
        page_token: str | None = None,
    ) -> dict:
        """Uma página das mensagens de UMA conversa, das mais novas para as
        mais antigas (`sort_order=DESC` por `create_time`). Não marca como lida
        (quem marca é o `cs_read_message`, só pela pessoa — 14/10/2026).

            GET /customer_service/202309/conversations/{conversation_id}/messages

        `data.messages[]`: `id`, `type` (TEXT, IMAGE, PRODUCT_CARD, ORDER_CARD,
        NOTIFICATION, ...), `content` (JSON EM TEXTO — `{"content": "..."}` no
        TEXT), `create_time` (s), `is_visible`, `sender.role` (BUYER/SHOP/
        CUSTOMER_SERVICE/SYSTEM/ROBOT), `index`. A doc limita a 10 por página
        (o de conversas é 20) — acima disso a chamada é recusada, por isso o
        teto aqui."""
        params = {
            "page_size": str(min(max(1, int(page_size)), 10)),
            "locale": "pt-BR",
            "sort_order": "DESC",
            "sort_field": "create_time",
        }
        if page_token:
            params["page_token"] = str(page_token)
        return await self._get(
            f"/customer_service/202309/conversations/{conversation_id}/messages", params
        )

    async def cs_send_text(self, conversation_id: str, texto: str) -> dict:
        """Manda UMA mensagem de texto na conversa (até 2.000 caracteres, sem
        link — a TikTok recusa "conteúdo sensível" com 45101006).

            POST /customer_service/202309/conversations/{conversation_id}/messages
            body {"type": "TEXT", "content": "{\\"content\\": \\"...\\"}"}

        O `content` é JSON serializado DENTRO do JSON (é assim na doc). Devolve
        o corpo cru; sucesso traz `data.message_id`."""
        corpo = {"type": "TEXT", "content": json.dumps({"content": texto}, ensure_ascii=False)}
        return await self._post(
            f"/customer_service/202309/conversations/{conversation_id}/messages", corpo
        )

    async def cs_create_conversation(self, buyer_user_id: str) -> dict:
        """Abre (ou reabre) a conversa com um comprador. Nunca chamado em produção até
        05/11/2026: só atrás de `atendimento_tiktok_criar_conversa`.

            POST /customer_service/202309/conversations
            body {"buyer_user_id": "..."}

        Pela doc oficial: `buyer_user_id` é o `user_id` da Order API; `data.conversation_id`
        volta; a conversa que já existe é reaberta com o mesmo id; 45109003 = o comprador
        não atende aos critérios (conversa em 30 dias, pedido em 60 ou devolução). Devolve
        o corpo cru."""
        return await self._post(
            "/customer_service/202309/conversations", {"buyer_user_id": str(buyer_user_id)}
        )

    async def cs_upload_image(
        self, filename: str, content: bytes, mime: str = "image/jpeg"
    ) -> dict:
        """Sobe a imagem que vai numa mensagem do chat (foto na resposta, 01/10/2026).

            POST /customer_service/202309/images/upload   (multipart, campo `data`)

        Devolve o `data` cru: `{url, width, height}` — o que a mensagem
        `IMAGE` leva. Não fala com o comprador (só hospeda a imagem). Levanta
        com o código da API. Formato pela documentação oficial (não medido
        numa loja: as lojas ainda estão sem o escopo de envio) [confirmar]."""
        resp = await self._post_multipart(
            "/customer_service/202309/images/upload",
            files={"data": (filename, content, mime)},
        )
        if resp.get("code") not in (0, None):
            raise RuntimeError(
                f"tiktok_cs_upload code={resp.get('code')} msg={str(resp.get('message'))[:200]}"
            )
        d = resp.get("data") or {}
        if not d.get("url"):
            raise RuntimeError("tiktok_cs_upload sem url")
        return d

    async def cs_send_image(
        self, conversation_id: str, url: str, width: Any = None, height: Any = None
    ) -> dict:
        """Manda UMA imagem na conversa (a `url` do `cs_upload_image`).

            POST /customer_service/202309/conversations/{conversation_id}/messages
            body {"type": "IMAGE", "content": "{\\"url\\": ..., \\"width\\": .., \\"height\\": ..}"}

        Como no texto, o `content` é JSON dentro do JSON. Devolve o corpo cru;
        sucesso traz `data.message_id`."""

        def _inteiro(v: Any) -> int:
            try:
                return int(v)
            except (TypeError, ValueError):
                return 0

        conteudo = {"url": url, "width": _inteiro(width), "height": _inteiro(height)}
        corpo = {"type": "IMAGE", "content": json.dumps(conteudo, ensure_ascii=False)}
        return await self._post(
            f"/customer_service/202309/conversations/{conversation_id}/messages", corpo
        )

    async def cs_read_message(self, conversation_id: str) -> dict:
        """Marca TODAS as mensagens da conversa como lidas (`Read Message`).

            POST /customer_service/202309/conversations/{conversation_id}/messages/read
            (sem corpo — o `_post` assina e manda `{}`)

        Devolve o corpo cru (`code` 0 = marcou; 401/105005 = o app sem
        `seller.customer_service`, como hoje em todas as lojas). Formato pela
        documentação (o mesmo caminho do SDK EcomPHP), não medido numa loja.

        14/10/2026: SÓ o `services/atendimento/lida.py` chama isto — a PESSOA
        que mexe na caixa abriu a conversa de uma loja em que o DaVinci
        responde. A leitura (`cs_conversations`, `cs_messages`) continua sem
        marcar nada."""
        return await self._post(
            f"/customer_service/202309/conversations/{conversation_id}/messages/read"
        )

    async def update_stock(
        self,
        link: "ProductLink",
        qty: int,
        *,
        bling_store_id: int | None = None,
        force: bool = False,
    ) -> SyncResult:
        """Push stock to a TikTok product SKU.

        `force` accepted for ABC parity (manual sync bypass). TikTok has no
        zero-stock guard, so the flag is a no-op here.

        link.external_id = TikTok product_id
        link.variation_id = TikTok sku_id

        On a "current status is not available" error (product deactivated on
        TikTok side), the product is reactivated and the stock push retried
        once after a 2-second delay.
        """
        del bling_store_id, force
        qty_before = link.stock
        product_id = (link.external_id or "").strip()
        sku_id = (link.variation_id or "").strip()

        if not product_id or not sku_id:
            return SyncResult(
                status=SyncStatus.FATAL,
                qty_before=qty_before,
                error_code="tiktok_missing_ids",
                error_detail=f"product_id={product_id!r}, sku_id={sku_id!r}",
            )

        try:
            await self._update_product_stock_with_activation(product_id, sku_id, qty)
            return SyncResult(
                status=SyncStatus.OK,
                qty_before=qty_before,
                qty_after=qty,
                payload={"product_id": product_id, "sku_id": sku_id},
            )
        except httpx.HTTPError as e:
            return _http_error_to_result(e, qty_before)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            baixo = msg.lower()
            if any(k in baixo for k in _TIKTOK_STATUS_BLOQUEADO):
                # Produto congelado/excluído no TikTok: definitivo (vira
                # "morto" no vínculo e para de ser tentado).
                return SyncResult(
                    status=SyncStatus.REQUIRES_REVIEW,
                    qty_before=qty_before,
                    error_code="tiktok_status_bloqueado",
                    error_detail=msg[:500],
                )
            if any(k in baixo for k in _TIKTOK_PASSAGEIRO):
                # "Internal error. Retry later", 503 etc.: tenta de novo.
                return SyncResult(
                    status=SyncStatus.RETRYABLE,
                    qty_before=qty_before,
                    error_code="tiktok_temporario",
                    error_detail=msg[:500],
                )
            return SyncResult(
                status=SyncStatus.FATAL,
                qty_before=qty_before,
                error_code="tiktok_exception",
                error_detail=msg[:500],
            )

    async def _update_product_stock_with_activation(
        self, product_id: str, sku_id: str, quantity: int
    ) -> bool:
        """Wraps `_update_product_stock` with auto-activation retry, mirroring
        `update_price_with_activation`. TikTok rejects stock writes on
        deactivated SKUs with a "current status is not available" message;
        reactivating the product and waiting 2s usually unblocks the write.
        """
        try:
            return await self._update_product_stock(product_id, sku_id, quantity)
        except RuntimeError as e:
            msg = str(e).lower()
            deactivated_keywords = (
                "current status is not available",
                "seller_deactivated",
                "platform_deactivated",
                "change the product to one of these statuses",
            )
            if not any(kw in msg for kw in deactivated_keywords):
                raise
            logger.info(
                "tiktok_stock_retry_after_activate",
                product_id=product_id,
                sku_id=sku_id,
            )
            activated = await self.activate_product(product_id)
            if not activated:
                raise RuntimeError(
                    f"Produto {product_id} desativado no TikTok e não foi possível reativá-lo."
                ) from e
            import asyncio

            await asyncio.sleep(2)
            return await self._update_product_stock(product_id, sku_id, quantity)

    # ---------------------------------------------------------------- stock operations

    async def _update_product_stock(
        self, product_id: str, sku_id: str, quantity: int, warehouse_id: str | None = None
    ) -> bool:
        """Update inventory for a single SKU within a product."""
        path = f"/product/202309/products/{product_id}/inventory/update"
        inventory_item: dict[str, Any] = {"quantity": quantity}
        if warehouse_id:
            inventory_item["warehouse_id"] = warehouse_id

        body = {"skus": [{"id": sku_id, "inventory": [inventory_item]}]}
        resp = await self._post(path, body)

        if resp.get("code") != 0:
            msg = resp.get("message", "Unknown error")
            logger.error(
                "tiktok_update_stock_failed",
                product_id=product_id,
                sku_id=sku_id,
                code=resp.get("code"),
                message=msg,
            )
            raise RuntimeError(f"TikTok API error: {msg}")

        logger.info(
            "tiktok_stock_updated",
            product_id=product_id,
            sku_id=sku_id,
            quantity=quantity,
        )
        return True

    # ---------------------------------------------------------------- price operations

    async def update_price(
        self,
        product_id: str,
        sku_ids: str | list[str],
        price: float,
    ) -> bool:
        """Update price for one or more SKUs within a product — SSH parity.

        Uses POST /product/202309/products/{product_id}/prices/update — the
        dedicated price endpoint. TikTok expects:
          - amount and sale_price as strings with 2 decimal places ("299.00"),
            not integer cents,
          - currency "BRL",
          - both amount AND sale_price must be present.

        Empty / falsy sku_ids are dropped before the call; if nothing remains
        we surface that loudly so the caller can mark the link as needing
        attention instead of pushing into nowhere.
        """
        ids_in: list[str] = [sku_ids] if isinstance(sku_ids, str) else list(sku_ids)
        ids = [sid for sid in ids_in if sid]
        if not ids:
            raise RuntimeError(
                f"SKU ID não encontrado no vínculo para produto {product_id}"
            )
        path = f"/product/202309/products/{product_id}/prices/update"
        price_str = f"{price:.2f}"
        body = {
            "skus": [
                {
                    "id": sid,
                    "price": {
                        "amount": price_str,
                        "currency": "BRL",
                        "sale_price": price_str,
                    },
                }
                for sid in ids
            ]
        }
        resp = await self._post(path, body)

        if resp.get("code") != 0:
            msg = resp.get("message", "Unknown error")
            logger.error(
                "tiktok_update_price_failed",
                product_id=product_id,
                sku_ids=ids,
                code=resp.get("code"),
                message=msg,
            )
            raise RuntimeError(f"TikTok API error: {msg}")

        logger.info(
            "tiktok_price_updated",
            product_id=product_id,
            sku_ids=ids,
            price=price,
        )
        return True

    async def get_listing_price(self, link) -> float | None:
        """Read the current price from GET /product/202309/products/{id}.
        Each SKU under skus[] has its own price object; we look up the one
        matching link.variation_id, or fall back to the first one when the
        listing has no variations stored on the link."""
        path = f"/product/202309/products/{link.external_id}"
        try:
            resp = await self._get(path)
        except Exception:  # noqa: BLE001
            return None
        if not isinstance(resp, dict) or resp.get("code") != 0:
            return None
        data = resp.get("data") or {}
        skus = data.get("skus") or []
        if not skus:
            return None
        target = (link.variation_id or "").strip()
        chosen = None
        if target:
            for sku in skus:
                if str(sku.get("id") or "") == target:
                    chosen = sku
                    break
        chosen = chosen or skus[0]
        price = chosen.get("price") or {}
        # TikTok responds with amount as a string in cents OR in reais
        # depending on version — try both.
        amount = price.get("sale_price") or price.get("tax_exclusive_price") or price.get("amount")
        if amount is None:
            return None
        try:
            v = float(amount)
        except (TypeError, ValueError):
            return None
        # Heuristic: if the value is "large and integer-shaped" assume cents.
        # Real prices in BRL are typically < 100000.
        if v > 100000 and v == int(v):
            return v / 100.0
        return v

    async def get_listing_snapshot(self, link: "ProductLink") -> dict | None:
        """Current seller_sku + title for the SKU this link points to
        (product_id=external_id, sku_id=variation_id). Returns
        ``{"sku", "title"}`` or None when the listing/SKU can't be read.

        Used by the on-demand reconcile (link_reconcile) to detect that the
        operator changed the seller_sku ON the TikTok listing — TikTok keeps
        the internal sku_id stable across a seller_sku edit, so we match by
        sku_id and read the (possibly new) seller_sku off it. No fall back to
        the first SKU: if the stored sku_id is gone we can't safely reconcile."""
        product_id = (link.external_id or "").strip()
        sku_id = (link.variation_id or "").strip()
        if not product_id:
            return None
        try:
            resp = await self._get(f"/product/202309/products/{product_id}")
        except Exception:  # noqa: BLE001
            return None
        if not isinstance(resp, dict) or resp.get("code") != 0:
            return None
        data = resp.get("data") or {}
        title = data.get("title")
        skus = data.get("skus") or []
        chosen = None
        if sku_id:
            for s in skus:
                if str(s.get("id") or "") == sku_id:
                    chosen = s
                    break
        elif len(skus) == 1:
            chosen = skus[0]
        if chosen is None:
            return None
        return {"sku": (chosen.get("seller_sku") or "").strip() or None, "title": title}

    async def get_product(self, product_id: str) -> dict | None:
        """Detalhe cru de UM produto (title + skus com seller_sku/estoque/
        atributos) ou None quando não deu pra ler. GET
        /product/202309/products/{id} é shop-scoped (assinado com o
        shop_cipher): produto de OUTRA loja volta erro → None, então a sonda
        de contas do anuncio_lookup não vaza anúncio alheio."""
        pid = (product_id or "").strip()
        if not pid:
            return None
        try:
            resp = await self._get(f"/product/202309/products/{pid}")
        except Exception as e:  # noqa: BLE001
            logger.info("tiktok_get_product_failed", product_id=pid, err=str(e)[:200])
            return None
        if not isinstance(resp, dict) or resp.get("code") != 0:
            logger.info(
                "tiktok_get_product_denied",
                product_id=pid,
                code=(resp or {}).get("code") if isinstance(resp, dict) else None,
                message=str((resp or {}).get("message") if isinstance(resp, dict) else "")[:120],
            )
            return None
        return resp.get("data") or {}

    async def produto_bruto(self, product_id: str) -> dict:
        """A resposta INTEIRA do GET /product/202309/products/{id} (`code`,
        `message`, `data` com `title`, `description` em HTML,
        `product_attributes`, `brand`) — sem engolir o erro, para quem chama
        separar "a loja diz que não existe/sem acesso" de "falhou agora".
        Shop-scoped como o `get_product` (o `_get` assina com o shop_cipher
        DESTA loja). Levanta só em erro de rede. SÓ LEITURA.

        A ficha do anúncio da IA (services/atendimento/ficha_loja.py)."""
        return await self._get(f"/product/202309/products/{str(product_id).strip()}")

    async def activate_product(self, product_id: str) -> bool:
        """Activate a deactivated product.

        Endpoint: POST /product/202309/products/activate
        """
        path = "/product/202309/products/activate"
        body = {"product_ids": [product_id]}
        resp = await self._post(path, body)

        if resp.get("code") != 0:
            logger.warning(
                "tiktok_activate_failed",
                product_id=product_id,
                code=resp.get("code"),
                message=resp.get("message"),
            )
            return False

        logger.info("tiktok_product_activated", product_id=product_id)
        return True

    async def update_price_with_activation(
        self,
        product_id: str,
        sku_ids: str | list[str],
        price: float,
    ) -> bool:
        """Update price with auto-activation retry.

        If the product is deactivated (seller/platform), activate it first
        and retry the price update.
        """
        try:
            return await self.update_price(product_id, sku_ids, price)
        except RuntimeError as e:
            msg = str(e).lower()
            deactivated_keywords = (
                "current status is not available",
                "seller_deactivated",
                "platform_deactivated",
                "change the product to one of these statuses",
            )
            if any(kw in msg for kw in deactivated_keywords):
                logger.info(
                    "tiktok_price_retry_after_activate",
                    product_id=product_id,
                )
                activated = await self.activate_product(product_id)
                if activated:
                    import asyncio
                    await asyncio.sleep(2)
                    return await self.update_price(product_id, sku_ids, price)
                raise RuntimeError(
                    f"Produto {product_id} desativado no TikTok e não foi possível reativá-lo."
                )
            raise

    # ------------------------------------------------------- discount (promotion) price

    async def update_discount_price(
        self,
        product_id: str,
        sku_id: str,
        price: float,
        *,
        exigir_sku: bool = False,
    ) -> SyncResult:
        """Push price to a TikTok listing via its ACTIVE PROMOTION, mirroring
        Shopee.update_price.

        Like Shopee (which never touches the base price and edits the active
        "Desconto de Loja" instead), TikTok's displayed deal price comes from
        an ONGOING Fixed-Price promotion activity. We locate the ongoing
        FIXED_PRICE activity that already carries this product/SKU and update
        its `activity_price_amount`. If the product isn't enrolled yet but a
        single ongoing FIXED_PRICE activity exists, we add it (parity with
        Shopee's add_discount_item fallback). No active fixed-price promotion
        -> FATAL so the user knows to create one. A FLASHSALE promotion is
        surfaced as SKIPPED (its price can't be edited mid-run), matching the
        Shopee flash-sale behaviour. The base price is never written.

        M-333 (03/12/2026): `exigir_sku` (só o vínculo de anúncio misto/trava da
        Tabela de Preços) — logo antes do PUT, a promoção que vai receber tem de
        ser de nível VARIATION (preço no SKU) e o vínculo tem de ter o SKU; senão
        SKIPPED com `MOTIVO_PROMOCAO_ANUNCIO_INTEIRO` e nada é gravado. É a trava
        contra a promoção mudar entre a leitura do envio e a gravação.
        """
        if price <= 0:
            return SyncResult(
                status=SyncStatus.SKIPPED,
                error_code="invalid_price",
                error_detail=f"price={price}",
            )
        product_id = (product_id or "").strip()
        sku_id = (sku_id or "").strip()
        if not product_id:
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="tiktok_missing_ids",
                error_detail=f"product_id={product_id!r}",
            )

        try:
            activity, entry, kind = await self._find_product_activity(
                product_id, sku_id
            )
        except Exception as e:  # noqa: BLE001
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="tiktok_activity_lookup_failed",
                error_detail=str(e)[:500],
            )

        if kind == "flash":
            return SyncResult(
                status=SyncStatus.SKIPPED,
                error_code="tiktok_flashsale_active",
                error_detail=(
                    f"Produto {product_id} está em Promoção Relâmpago (Flash "
                    "Deal); o preço só pode ser alterado após o fim da flash sale."
                ),
            )
        if kind == "ambiguous":
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="tiktok_multiple_activities",
                error_detail=(
                    f"Produto {product_id} não está em nenhuma Promoção de "
                    "Preço Fixo e há mais de uma ativa — adicione o produto à "
                    "promoção certa no painel do TikTok antes de empurrar preço."
                ),
            )
        if kind == "none" or activity is None:
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="tiktok_no_active_activity",
                error_detail=(
                    f"Produto {product_id} sem Promoção de Preço Fixo ativa. "
                    "Crie uma Promoção (Fixed Price / Preço Fixo) no painel do "
                    "TikTok antes de tentar empurrar preço."
                ),
            )
        if exigir_sku and (
            not sku_id
            or str(activity.get("product_level") or "").upper() != _NIVEL_POR_SKU
        ):
            return SyncResult(
                status=SyncStatus.SKIPPED,
                error_code=MOTIVO_PROMOCAO_ANUNCIO_INTEIRO,
                error_detail=f"{MOTIVO_PROMOCAO_ANUNCIO_INTEIRO}: não enviado",
            )

        try:
            ok = await self._update_activity_product_price(
                activity, entry, product_id, sku_id, price
            )
        except Exception as e:  # noqa: BLE001
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="tiktok_discount_push_failed",
                error_detail=str(e)[:500],
            )
        if not ok:
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="tiktok_discount_push_failed",
                error_detail="update-activity-product returned non-zero",
            )
        return SyncResult(
            status=SyncStatus.OK,
            payload={
                "product_id": product_id,
                "sku_id": sku_id,
                "price": price,
                "via": "update_activity_product"
                if kind == "update"
                else "add_activity_product",
                "activity_id": activity.get("activity_id") or activity.get("id"),
            },
        )

    async def _search_ongoing_activities(self) -> list[dict]:
        """Return the shop's ONGOING promotion activities (metadata only).

        POST /promotion/202309/activities/search with status=ONGOING, paged.
        Cached on the instance for the lifetime of this client so a multi-
        variation price push doesn't re-search per variation.
        """
        if self._promo_search_cache is not None:
            return self._promo_search_cache
        activities: list[dict] = []
        page_token = ""
        for _ in range(10):  # hard page cap
            body: dict[str, Any] = {"status": "ONGOING", "page_size": 100}
            if page_token:
                body["page_token"] = page_token
            resp = await self._post(
                "/promotion/202309/activities/search", body
            )
            if resp.get("code") != 0:
                raise RuntimeError(
                    f"TikTok search-activities error: {resp.get('message', 'Unknown')}"
                )
            data = resp.get("data") or {}
            activities.extend(data.get("activities") or [])
            page_token = data.get("next_page_token") or ""
            if not page_token:
                break
        self._promo_search_cache = activities
        return activities

    async def _get_activity(self, activity_id: str) -> dict | None:
        """GET /promotion/202309/activities/{id} -> the activity `data`
        (with products[]), or None. Cached per instance."""
        if activity_id in self._promo_activity_cache:
            return self._promo_activity_cache[activity_id]
        resp = await self._get(f"/promotion/202309/activities/{activity_id}")
        full = resp.get("data") if isinstance(resp, dict) and resp.get("code") == 0 else None
        self._promo_activity_cache[activity_id] = full
        return full

    @staticmethod
    def _match_product_entry(
        full: dict, product_id: str, sku_id: str
    ) -> dict | None:
        """Return the product entry from a get-activity payload that carries
        `product_id` (and, for VARIATION-level activities, `sku_id`), else
        None."""
        level = (full.get("product_level") or "").upper()
        for p in full.get("products") or []:
            if str(p.get("id") or "") != str(product_id):
                continue
            if level == "VARIATION":
                if not sku_id:
                    continue
                for s in p.get("skus") or []:
                    if str(s.get("id") or "") == str(sku_id):
                        return p
                continue
            return p
        return None

    async def _find_product_activity(
        self, product_id: str, sku_id: str
    ) -> tuple[dict | None, dict | None, str]:
        """Locate the ongoing promotion that governs `product_id`/`sku_id`.

        Returns (activity_full, product_entry, kind) where kind is:
          - "update": product already in an ongoing FIXED_PRICE activity;
          - "add":    product not enrolled, but exactly one ongoing FIXED_PRICE
                      activity exists -> safe to add it there;
          - "flash":  product is in an ongoing FLASHSALE activity (skip);
          - "ambiguous": product not enrolled and >1 ongoing FIXED_PRICE;
          - "none":   no ongoing FIXED_PRICE activity at all.
        """
        activities = await self._search_ongoing_activities()
        fixed = [a for a in activities if (a.get("activity_type") or "") == "FIXED_PRICE"]
        flash = [a for a in activities if (a.get("activity_type") or "") == "FLASHSALE"]

        # 1) already enrolled in a FIXED_PRICE activity -> update
        for a in fixed:
            full = await self._get_activity(str(a.get("id") or ""))
            if not full:
                continue
            entry = self._match_product_entry(full, product_id, sku_id)
            if entry is not None:
                return full, entry, "update"

        # 2) enrolled in a FLASHSALE activity -> skip (can't edit)
        for a in flash:
            full = await self._get_activity(str(a.get("id") or ""))
            if not full:
                continue
            if self._match_product_entry(full, product_id, sku_id) is not None:
                return full, None, "flash"

        # 3) not enrolled anywhere: add only if a single FIXED_PRICE exists
        if len(fixed) == 1:
            full = await self._get_activity(str(fixed[0].get("id") or ""))
            if full:
                return full, None, "add"
            return None, None, "none"
        if len(fixed) > 1:
            return None, None, "ambiguous"
        return None, None, "none"

    async def _update_activity_product_price(
        self,
        activity: dict,
        entry: dict | None,
        product_id: str,
        sku_id: str,
        price: float,
    ) -> bool:
        """PUT /promotion/202309/activities/{id}/products — set the deal price
        (`activity_price_amount`) for the product/SKU. Handles both adding and
        editing (TikTok's update endpoint does both). Raises on API error."""
        activity_id = str(activity.get("activity_id") or activity.get("id") or "")
        level = (activity.get("product_level") or "").upper()
        price_str = f"{price:.2f}"

        product_obj: dict[str, Any] = {"id": str(product_id)}
        if level == "VARIATION":
            # Spec: at VARIATION level product-level and sku-level quantity
            # fields must be -1; the deal price lives on the SKU.
            product_obj["quantity_limit"] = -1
            product_obj["quantity_per_user"] = -1
            product_obj["skus"] = [
                {
                    "id": str(sku_id),
                    "activity_price_amount": price_str,
                    "quantity_limit": -1,
                    "quantity_per_user": -1,
                }
            ]
        else:
            # PRODUCT level: deal price on the product, skus must be [].
            # Preserve existing quantity limits (they can't be decreased);
            # default to -1 (unlimited) when adding a fresh product.
            ql = (entry or {}).get("quantity_limit")
            qpu = (entry or {}).get("quantity_per_user")
            product_obj["activity_price_amount"] = price_str
            product_obj["quantity_limit"] = ql if isinstance(ql, int) and ql != 0 else -1
            product_obj["quantity_per_user"] = (
                qpu if isinstance(qpu, int) and qpu != 0 else -1
            )
            product_obj["skus"] = []

        body = {"products": [product_obj], "activity_id": activity_id}
        resp = await self._put(
            f"/promotion/202309/activities/{activity_id}/products", body
        )
        if resp.get("code") != 0:
            msg = resp.get("message", "Unknown error")
            logger.error(
                "tiktok_update_activity_product_failed",
                product_id=product_id,
                sku_id=sku_id,
                activity_id=activity_id,
                code=resp.get("code"),
                message=msg,
            )
            raise RuntimeError(f"TikTok API error: {msg}")
        logger.info(
            "tiktok_discount_price_updated",
            product_id=product_id,
            sku_id=sku_id,
            activity_id=activity_id,
            price=price,
        )
        return True

    async def promocoes_em_andamento(
        self, *, espera_s: float = 1.0
    ) -> list[tuple[dict, dict | None]]:
        """As promoções EM ANDAMENTO da loja, cada uma com o detalhe (os
        `products`), na ordem da busca — a mesma leitura (e o mesmo cache) que
        o envio do preço faz para achar a promoção do produto
        (`_find_product_activity`). Todos os tipos, não só os que o envio
        usa: quem lê precisa saber também do produto em desconto percentual.

        Cada item: (resumo da busca, detalhe ou None quando o detalhe não
        veio). Levanta se a BUSCA falhar — sem ela, nenhum SKU da loja tem
        como ser conferido. O detalhe de UMA promoção que falha (rede,
        timeout, HTTP 429/5xx, corpo estranho) não derruba a loja: vira None
        (quem lê não confere o que pode estar nela), com uma nova tentativa
        `espera_s` depois quando a falha é passageira, e não fica no cache.
        SÓ LEITURA: a Conferência de preços da Tabela
        (services/pricing/conferencia_tiktok.py)."""
        import asyncio

        http_limite = 429
        erros_do_servidor = range(500, 600)

        async def _detalhe(activity_id: str) -> dict | None:
            # O mesmo GET (e o mesmo cache) do `_get_activity`; a exceção e a
            # falha passageira não ficam no cache (a recusa de vez fica None, como lá).
            if activity_id in self._promo_activity_cache:
                return self._promo_activity_cache[activity_id]
            falha = ""
            for espera in (0.0, espera_s):
                if espera:
                    await asyncio.sleep(espera)
                try:
                    resp = await self._get(f"/promotion/202309/activities/{activity_id}")
                except httpx.TransportError as e:  # rede, timeout: passageira
                    falha = f"{type(e).__name__}: {e}"
                    continue
                except Exception as e:  # noqa: BLE001 — corpo estranho etc.: não insiste
                    falha = f"{type(e).__name__}: {e}"
                    break
                codigo = resp.get("code") if isinstance(resp, dict) else None
                if codigo == http_limite or codigo in erros_do_servidor:
                    falha = f"HTTP {codigo}"
                    continue
                detalhe = resp.get("data") if codigo == 0 else None
                self._promo_activity_cache[activity_id] = detalhe
                return detalhe
            logger.info(
                "tiktok_promocao_detalhe_falhou", activity_id=activity_id, erro=falha[:200]
            )
            return None

        saida: list[tuple[dict, dict | None]] = []
        for resumo in await self._search_ongoing_activities():
            if not isinstance(resumo, dict):
                continue
            activity_id = str(resumo.get("id") or resumo.get("activity_id") or "")
            detalhe = await _detalhe(activity_id) if activity_id else None
            saida.append((resumo, detalhe))
        return saida

    async def promocao_por_sku(self, product_ids: Iterable[str]) -> dict[str, str | None]:
        """M-333 (03/12/2026), SÓ LEITURA: antes de gravar preços diferentes nas
        variações de um produto (anúncio misto/trava da Tabela de Preços), a
        promoção que vai receber o preço grava por SKU? Para cada produto: None =
        sim (ou o envio já não grava: Oferta Relâmpago pula, nenhuma/várias
        Preço Fixo na loja dão erro por vínculo, como hoje); senão o porquê de
        não mandar nada nele.

        A mesma leitura (e o mesmo cache) do envio (`promocoes_em_andamento`) e
        a mesma régua de tipo (`_find_product_activity`, "FIXED_PRICE" exato):
          - produto em mais de uma promoção em andamento → não;
          - numa só: Preço Fixo de nível VARIATION → sim; Oferta Relâmpago →
            sim (o envio pula); nível PRODUCT, vazio ou outro tipo → não;
          - em nenhuma: o envio entra na ÚNICA Preço Fixo da loja — o nível dela
            decide;
          - a busca que falha ou o detalhe de qualquer promoção não lido → não
            (nível não lido)."""
        ids = list(dict.fromkeys(str(p or "").strip() for p in product_ids))
        try:
            promocoes = await self.promocoes_em_andamento()
        except Exception as e:  # noqa: BLE001 — sem a leitura, nada vai
            return dict.fromkeys(ids, f"promoções não lidas: {str(e)[:120]}")
        if any(detalhe is None for _resumo, detalhe in promocoes):
            return dict.fromkeys(ids, "detalhe de promoção não lido")

        def _nivel(detalhe: dict) -> str:
            return str(detalhe.get("product_level") or "").upper()

        fixas = [
            (r, d) for r, d in promocoes if (r.get("activity_type") or "") == "FIXED_PRICE"
        ]
        saida: dict[str, str | None] = {}
        for pid in ids:
            nas = [
                (r, d)
                for r, d in promocoes
                if any(
                    isinstance(p, dict) and str(p.get("id") or "") == pid
                    for p in (d or {}).get("products") or []
                )
            ]
            if not pid:
                saida[pid] = "produto sem id"
            elif len(nas) > 1:
                saida[pid] = "mais de uma promoção ativa no produto"
            elif nas:
                resumo, detalhe = nas[0]
                tipo = resumo.get("activity_type") or ""
                if tipo == "FLASHSALE" or (
                    tipo == "FIXED_PRICE" and _nivel(detalhe) == _NIVEL_POR_SKU
                ):
                    saida[pid] = None
                else:
                    nivel = _nivel(detalhe) or "vazio"
                    saida[pid] = f"promoção {tipo or 'sem tipo'} de nível {nivel}"
            elif len(fixas) == 1:
                nivel = _nivel(fixas[0][1] or {})
                saida[pid] = (
                    None
                    if nivel == _NIVEL_POR_SKU
                    else f"a Preço Fixo da loja é de nível {nivel or 'vazio'}"
                )
            else:
                saida[pid] = None
        return saida

    # ---------------------------------------------------------------- product search

    async def search_products(
        self,
        page_size: int = 20,
        page_token: str | None = None,
        update_time_ge: int | None = None,
    ) -> tuple[list[dict], str | None]:
        """Search products. Returns (products, next_page_token).

        M-815 (13/12/2026), "Anúncios novos" do Atualizar: `update_time_ge` (epoch UTC) traz só
        os produtos criados ou alterados desde então. Sem ele, tudo como antes."""
        path = "/product/202309/products/search"
        extra_params: dict[str, str] = {"page_size": str(page_size)}
        if page_token:
            extra_params["page_token"] = page_token

        body: dict[str, Any] = {}
        if update_time_ge is not None:
            body["update_time_ge"] = int(update_time_ge)
        resp = await self._post(path, body, extra_params)

        if resp.get("code") != 0:
            raise RuntimeError(
                f"TikTok search error: {resp.get('message', 'Unknown')}"
            )

        raw_products = resp.get("data", {}).get("products", [])
        next_token = resp.get("data", {}).get("next_page_token") or None

        products = []
        for p in raw_products:
            skus = []
            for sku in p.get("skus", []):
                inv = sku.get("inventory") or []
                stock = inv[0].get("quantity", 0) if inv else 0
                skus.append(
                    {
                        "id": sku.get("id", ""),
                        "seller_sku": sku.get("seller_sku", ""),
                        "stock": stock,
                    }
                )
            products.append(
                {
                    "product_id": p.get("id", ""),
                    "title": p.get("title", ""),
                    "status": p.get("status", ""),
                    "skus": skus,
                }
            )

        return products, next_token

    # ---------------------------------------------------------------- listings interface

    async def list_listings(
        self,
        *,
        page_size: int = 100,
        max_pages: int | None = LISTA_MAX_PAGINAS,
        page_timeout: float | None = LISTA_PAGINA_TIMEOUT_S,
    ) -> AsyncIterator[dict]:
        """Async generator yielding normalized listing dicts for the import service.

        Páginas de 100 (o máximo da busca, o mesmo do Vincular): com 20 a conta
        grande pedia 5x mais chamadas (17/11/2026, botão Atualizar).

        As mesmas proteções do Vincular (auto_link._link_tiktok_integration):
        teto de páginas e prazo POR PÁGINA — a resposta do TikTok já chegou aos
        pingos, passando do read-timeout do httpx, e travou a leitura. Página
        que estoura levanta TimeoutError (a conta vira 'falha' no Atualizar);
        o teto de páginas devolve o que leu com `listagem_completa=False`."""
        self.listagem_completa = True
        page_token: str | None = None
        page_idx = 0
        while True:
            if max_pages is not None and page_idx >= max_pages:
                self.listagem_completa = False
                logger.warning("tiktok_list_listings_max_pages", pages=page_idx)
                return
            busca = self.search_products(page_size=page_size, page_token=page_token)
            try:
                products, page_token = (
                    await asyncio.wait_for(busca, timeout=page_timeout)
                    if page_timeout
                    else await busca
                )
            except TimeoutError:
                raise TimeoutError(
                    f"a busca do TikTok passou de {page_timeout:.0f} s na página {page_idx + 1}"
                ) from None
            if not products:
                return
            for p in products:
                for sku in p.get("skus", []):
                    yield {
                        "external_id": p["product_id"],
                        "variation_id": sku["id"],
                        "sku": sku.get("seller_sku") or None,
                        "title": p.get("title", ""),
                        "stock": sku.get("stock"),
                        "status": _tiktok_status_to_listing(p.get("status")),
                        "raw": p,
                    }
            if not page_token:
                return
            page_idx += 1


# ---------------------------------------------------------------- helpers

def _sign(
    app_secret: str,
    path: str,
    query_params: dict[str, str],
    body: str | None = None,
) -> str:
    """Module-level HMAC-SHA256 signer — also used by the OAuth helpers
    that operate without an instantiated TikTokClient."""
    filtered = {
        k: v for k, v in query_params.items() if k not in ("sign", "access_token")
    }
    sign_string = path
    for key in sorted(filtered.keys()):
        sign_string += key + filtered[key]
    if body:
        sign_string += body
    wrapped = app_secret + sign_string + app_secret
    return hmac.new(
        app_secret.encode(), wrapped.encode(), hashlib.sha256
    ).hexdigest()


def _tiktok_status_to_listing(status: str | None) -> str:
    # A busca de produtos manda ACTIVATE (no ar) e FREEZE (congelado); antes os
    # dois caíam em "inactive" (17/11/2026). LIVE/ACTIVE/FROZEN ficam por
    # compatibilidade. Congelado e desativado pelo TikTok = encerrado, a mesma
    # régua do Vincular (auto_link._MORTO_POR_STATUS): o Atualizar não cria
    # linha nova de produto que o Vincular dá como morto, e o Organizar
    # ('anuncio_encerrado') consegue esconder o que já existia. Desativado pelo
    # vendedor continua pausado.
    s = (status or "").upper()
    if s in ("LIVE", "ACTIVE", "ACTIVATE"):
        return "active"
    if s == "SELLER_DEACTIVATED":
        return "paused"
    if s == "PENDING":  # em revisão no TikTok (M-465)
        return "under_review"
    if s in ("FROZEN", "FREEZE", "PLATFORM_DEACTIVATED", "DELETED"):
        return "closed"
    return "inactive"


def _http_error_to_result(e: httpx.HTTPError, qty_before: int | None) -> SyncResult:
    response = getattr(e, "response", None)
    code = response.status_code if response is not None else None
    if code in {429, 502, 503, 504} or code is None:
        return SyncResult(
            status=SyncStatus.RETRYABLE,
            qty_before=qty_before,
            error_code=f"tiktok_http_{code or 'network'}",
            error_detail=str(e)[:500],
        )
    return SyncResult(
        status=SyncStatus.FATAL,
        qty_before=qty_before,
        error_code=f"tiktok_http_{code}",
        error_detail=str(e)[:500],
    )
