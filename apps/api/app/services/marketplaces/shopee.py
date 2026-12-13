"""Shopee Open Platform v2 client (Fase 4b.Shopee).

Implements `MarketplaceClient` for Shopee. Resolves bug B5 — distinguish 403
"product banned" from real auth errors and map every Shopee error code into
the right `LinkSyncStatus` so the UI can route alerts correctly.

Auth model: Shopee Open Platform uses partner-signed requests. Every call
carries `partner_id`, `timestamp`, and HMAC-SHA256 signature. Tokens are
shop-scoped and refreshed via /auth/access_token/get.

Credentials shape stored in `integrations.credentials`:
    {
      "shop_id":       int,
      "access_token":  str,
      "refresh_token": str,
      "expires_at":    int (epoch seconds),
    }

Stock update endpoint: POST /api/v2/product/update_stock
  body: {"item_id": int, "stock_list": [{"model_id": int,
        "seller_stock": [{"stock": int}]}]}
  Note: `normal_stock` was deprecated; Shopee now rejects it with
  "invalid field seller_stock, value must Not Null".
For listings without variations, `model_id=0` writes to the master.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Collection
from contextlib import aclosing
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

import httpx
import structlog

from app.config import get_settings
from app.services import cep_loja
from app.services.marketplaces import flex_api
from app.services.marketplaces.base import SyncResult, SyncStatus, TestResult

if TYPE_CHECKING:
    from app.models import ProductLink

logger = structlog.get_logger()

SHOPEE_LIVE_BASE = "https://partner.shopeemobile.com"
SHOPEE_TEST_BASE = "https://partner.test-stable.shopeemobile.com"

# `business_type` do chat (sellerchat): 0 = chat com COMPRADOR (o padrão da
# Shopee, quando o parâmetro não vai); 11 = chat de AFILIADO (o criador de
# conteúdo que divulga a loja). Medido em produção em 15/10/2026 (só
# leitura, Barbosa e Marquezini): SEM o parâmetro a conversa de afiliado não
# existe para a API — fora da `get_conversation_list` (all e unread), fora
# do `get_unread_conversation_count`, e `get_one_conversation`/`get_message`
# respondem `param_error` ("Error or loss in request parameter"); COM
# `business_type=11` as quatro respondem, no mesmo formato (o item não traz
# o campo — quem pediu sabe de que lista é). O envio
# (`send_message`) pede `business_type` + `conversation_id` (EcomPHP/
# shopee-php, PR 7 e 9, nov/2024). 29/10/2026: a PESSOA responde o chat de
# afiliado pelo DaVinci com os dois (`chat_send_message`); ainda NÃO medido
# em produção — a resposta que voltar com OUTRO `conversation_id` (a Shopee
# ignorou o parâmetro e mandou no chat de comprador da mesma pessoa) vira
# `revisar` (`atendimento/shopee.foi_para_outro_chat`).
NEGOCIO_COMPRADOR = 0
NEGOCIO_AFILIADO = 11


def _com_negocio(params: dict[str, Any], business_type: int) -> dict[str, Any]:
    """`business_type` só quando não é o padrão: o pedido do chat do comprador
    continua byte a byte o de antes."""
    if business_type:
        params["business_type"] = int(business_type)
    return params


# Error codes that mean the listing has been removed/banned/suspended by
# Shopee (operational state) — not a transient or auth problem. These map to
# REQUIRES_REVIEW so a human routes them to the "produto banido" channel.
_BANNED_CODES: frozenset[str] = frozenset(
    {
        "error_item_deleted",
        "error_item_banned",
        "error_item_unlist",
        "product.error_status",
        "error_listing_banned",
        "error_item_off_shelf",
    }
)

# Error codes that mean Shopee rejected our token (refresh/reconnect needed).
_AUTH_CODES: frozenset[str] = frozenset(
    {
        "error_auth",
        "error_token_invalid",
        "error_token_expired",
        "error_permission",
    }
)

# O CEP da entrega no lote do shipment check (dono, 30/11/2026): a loja cuja
# Shopee recusou o campo `recipient_address` — o MESMO lote sem ele deu certo
# com o MESMO token — fica até este instante (`time.monotonic`) sem pedir o
# endereço: uma recusa permanente não dobra as chamadas nem os warnings a cada
# minuto. Por processo (some no restart do worker); o lote segue igual, só sem
# o CEP.
_CEP_RECUSADO_ATE: dict[int, float] = {}
_CEP_RECUSA_PAUSA_S = 3600.0


def _cep_recusado(shop_id: int) -> bool:
    ate = _CEP_RECUSADO_ATE.get(shop_id)
    if ate is None:
        return False
    if time.monotonic() >= ate:
        _CEP_RECUSADO_ATE.pop(shop_id, None)
        return False
    return True


def _itens_do_pedido(pedido: dict) -> list[str]:
    """Os `item_id` (anúncios) do `item_list` do pedido, sem repetir — só o id:
    nome, preço e variação ficam aqui (revisão de 07/12/2026)."""
    out: list[str] = []
    for item in pedido.get("item_list") or ():
        if not isinstance(item, dict):
            continue
        ext = str(item.get("item_id") or "").strip()
        if ext and ext not in out:
            out.append(ext)
    return out


def _corpo_json(r: httpx.Response, what: str) -> dict:
    """Corpo da resposta como dict — ou erro LEGÍVEL quando a Shopee responde
    fora do JSON (07/09: o nginx do convert_image devolveu 413 em HTML e o
    `.json()` estourava com "Expecting value: line 1 column 1")."""
    ctype = (r.headers.get("content-type") or "").lower()
    if r.status_code >= 400 and "json" not in ctype:
        raise RuntimeError(f"{what} HTTP {r.status_code}: {r.text[:120].strip()}")
    try:
        body = r.json()
    except ValueError as exc:
        raise RuntimeError(
            f"{what} HTTP {r.status_code} resposta não-JSON: {r.text[:120].strip()}"
        ) from exc
    return body if isinstance(body, dict) else {}


def _corpo_ou_none(r: httpx.Response) -> dict | None:
    """Corpo JSON como dict, ou None quando não é JSON (o Flex classifica,
    não levanta)."""
    try:
        corpo = r.json()
    except ValueError:
        return None
    return corpo if isinstance(corpo, dict) else None


# M-157: a passada "em revisão" (REVIEWING) que só o coletor das variações lê.
REVISAO_TIMEOUT_S = 120.0
REVISAO_MAX_PAGINAS = 40


class ShopeeClient:
    def __init__(self, creds: dict, on_token_refresh=None):
        self.creds = dict(creds)
        self._on_refresh = on_token_refresh

    @property
    def access_token(self) -> str:
        return str(self.creds.get("access_token") or "")

    @property
    def shop_id(self) -> int:
        return int(self.creds.get("shop_id") or 0)

    @property
    def expires_at(self) -> int:
        return int(self.creds.get("expires_at") or 0)

    def _expired(self, skew: int = 30) -> bool:
        return self.expires_at - skew <= int(time.time())

    @property
    def _base(self) -> str:
        s = get_settings()
        return SHOPEE_TEST_BASE if s.shopee_use_sandbox else SHOPEE_LIVE_BASE

    def _partner(self) -> tuple[int, bytes]:
        """Per-integration partner_id/partner_key when present, else env fallback."""
        s = get_settings()
        pid = int(self.creds.get("partner_id") or s.shopee_partner_id or 0)
        pkey = str(self.creds.get("partner_key") or s.shopee_partner_key or "").encode()
        return pid, pkey

    def _sign(self, path: str, timestamp: int) -> tuple[str, int]:
        """Returns (signature, partner_id) for the given path. Signed shape:
        partner_id|path|timestamp|access_token|shop_id  (HMAC-SHA256 hex)."""
        partner_id, partner_key = self._partner()
        msg = f"{partner_id}{path}{timestamp}{self.access_token}{self.shop_id}".encode()
        sig = hmac.new(partner_key, msg, hashlib.sha256).hexdigest()
        return sig, partner_id

    # ------------------------------------------------------------------ OAuth
    # Shopee's "auth_partner" login flow — the integration-bound OAuth mirrored
    # by the integrations router (same shape as TikTok/ML). Both endpoints below
    # are *public* (pre-token) APIs, so the signature base string is only
    # partner_id + path + timestamp — no access_token, no shop_id — the same
    # shape `refresh()` uses.

    @staticmethod
    def _public_sign(partner_id: int, partner_key: str, path: str, timestamp: int) -> str:
        msg = f"{partner_id}{path}{timestamp}".encode()
        return hmac.new(str(partner_key).encode(), msg, hashlib.sha256).hexdigest()

    @staticmethod
    def authorize_url(
        *,
        partner_id: str | int,
        partner_key: str,
        redirect: str,
        use_sandbox: bool = False,
    ) -> str:
        """Build the Shopee `auth_partner` authorize URL.

        The seller logs into Shopee, authorizes the app, and is redirected to
        `redirect` with `?code=...&shop_id=...` appended. The link is only valid
        for 5 minutes on Shopee's side. `redirect` must already carry the CSRF
        `state` as a path segment (see the router) — Shopee has no native
        `state` param and may clobber a pre-existing query string.
        """
        base = SHOPEE_TEST_BASE if use_sandbox else SHOPEE_LIVE_BASE
        path = "/api/v2/shop/auth_partner"
        ts = int(time.time())
        pid = int(partner_id)
        sign = ShopeeClient._public_sign(pid, partner_key, path, ts)
        params = {"partner_id": pid, "timestamp": ts, "sign": sign, "redirect": redirect}
        return f"{base}{path}?{urlencode(params)}"

    @staticmethod
    async def exchange_code(
        code: str,
        shop_id: str | int,
        *,
        partner_id: str | int,
        partner_key: str,
        use_sandbox: bool = False,
    ) -> dict:
        """Exchange the `code` + `shop_id` from the redirect for tokens.

        Returns a creds fragment ready to merge into `integrations.credentials`:
        `{access_token, refresh_token, expires_at, shop_id}`. The shop-scoped
        access_token lasts 4h; the refresh_token lasts 30d (rotated on refresh).
        """
        base = SHOPEE_TEST_BASE if use_sandbox else SHOPEE_LIVE_BASE
        path = "/api/v2/auth/token/get"
        ts = int(time.time())
        pid = int(partner_id)
        sid = int(shop_id)
        sign = ShopeeClient._public_sign(pid, partner_key, path, ts)
        params = {"partner_id": pid, "timestamp": ts, "sign": sign}
        async with httpx.AsyncClient(timeout=20.0) as c:
            r = await c.post(
                f"{base}{path}",
                params=params,
                json={"code": code, "shop_id": sid, "partner_id": pid},
            )
            r.raise_for_status()
            payload = r.json() or {}
        if payload.get("error"):
            raise RuntimeError(
                f"shopee_token_get_error {payload.get('error')}: {payload.get('message')}"
            )
        access_token = str(payload.get("access_token") or "").strip()
        if not access_token:
            raise RuntimeError(f"shopee_token_get_no_access_token: {payload}")
        expire_in = int(payload.get("expire_in") or 14400)
        return {
            "access_token": access_token,
            "refresh_token": payload.get("refresh_token"),
            "expires_at": int(time.time()) + expire_in,
            "shop_id": sid,
        }

    async def refresh(self) -> None:
        rt = self.creds.get("refresh_token")
        if not rt:
            raise RuntimeError("missing refresh_token")
        path = "/api/v2/auth/access_token/get"
        ts = int(time.time())
        partner_id, partner_key = self._partner()
        # Refresh sign uses partner_id|path|timestamp (no token, no shop_id).
        msg = f"{partner_id}{path}{ts}".encode()
        sig = hmac.new(partner_key, msg, hashlib.sha256).hexdigest()
        params = {"partner_id": partner_id, "timestamp": ts, "sign": sig}
        async with httpx.AsyncClient(timeout=20.0) as c:
            r = await c.post(
                f"{self._base}{path}",
                params=params,
                json={
                    "refresh_token": rt,
                    "shop_id": self.shop_id,
                    "partner_id": partner_id,
                },
            )
            r.raise_for_status()
            payload = r.json() or {}
        self.creds["access_token"] = payload["access_token"]
        if "refresh_token" in payload:
            self.creds["refresh_token"] = payload["refresh_token"]
        expires_in = int(payload.get("expire_in") or 14400)
        self.creds["expires_at"] = int(time.time()) + expires_in
        self.creds["_obtained_at"] = datetime.now(UTC).isoformat()
        if self._on_refresh:
            await self._on_refresh(self.creds)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: Any = None,
    ) -> httpx.Response:
        if self._expired():
            await self.refresh()
        ts = int(time.time())
        sig, partner_id = self._sign(path, ts)
        q = {
            "partner_id": partner_id,
            "timestamp": ts,
            "access_token": self.access_token,
            "shop_id": self.shop_id,
            "sign": sig,
        }
        if params:
            q.update(params)
        async with httpx.AsyncClient(timeout=30.0) as c:
            return await c.request(method, f"{self._base}{path}", params=q, json=json)

    async def test_connection(self) -> TestResult:
        try:
            r = await self._request("GET", "/api/v2/shop/get_shop_info")
            if r.status_code == 200:
                body = r.json() or {}
                if not body.get("error"):
                    return TestResult(
                        ok=True, info={"shop_id": self.shop_id, "name": body.get("shop_name")}
                    )
                return TestResult(ok=False, detail=f"{body.get('error')}: {body.get('message')}")
            return TestResult(ok=False, detail=f"status={r.status_code} body={r.text[:200]}")
        except httpx.HTTPError as e:
            return TestResult(ok=False, detail=f"http_error: {e}")
        except Exception as e:  # noqa: BLE001
            return TestResult(ok=False, detail=f"error: {e}")

    async def get_escrow_detail(self, order_sn: str) -> dict:
        """Fetch Shopee accounting details for one order."""
        path = "/api/v2/payment/get_escrow_detail"
        r = await self._request("GET", path, params={"order_sn": order_sn})
        r.raise_for_status()
        body = r.json() or {}
        if body.get("error") in _AUTH_CODES:
            await self.refresh()
            r = await self._request("GET", path, params={"order_sn": order_sn})
            r.raise_for_status()
            body = r.json() or {}
        if body.get("error"):
            raise RuntimeError(
                f"shopee_escrow_error {body.get('error')}: {body.get('message')}"
            )
        response = body.get("response")
        return response if isinstance(response, dict) else {}

    async def get_order_status_map(
        self, order_sns: list[str], *, com_cep: bool = False, com_itens: bool = False
    ) -> dict[str, dict]:
        """Batch-fetch order_status + update_time for up to 50 order_sns at a time.

        Endpoint: GET /api/v2/order/get_order_detail with `order_sn_list`
        (comma-separated). Returns `{order_sn: {"status": str_upper,
        "update_time": int | None, "ship_by_date": int | None,
        "logistics_channel_id": int | None, "package_list": [...],
        "shipping_carrier": str | None}}` for every order Shopee returned;
        orders Shopee didn't return are simply absent from the map.

        `update_time` is the unix-epoch (UTC) at which the order last
        changed state on Shopee's side — used by the shipment sweep to
        stamp em_andamento_data with the actual ship date instead of
        "today" (matters when the sweep runs days late after a weekend).

        Canal e transportadora (Flex, 02/10/2026): a "Shopee Entrega Direta"
        se reconhece pelo `package_list[].logistics_channel_id` (90022) ou pelo
        `shipping_carrier` — vêm na MESMA chamada, pedindo os dois campos
        opcionais. `logistics_channel_id` é o do primeiro pacote que tiver;
        `package_list` guarda só o canal de cada pacote (ver
        services/flex_envio).

        `com_cep` (dono, 30/11/2026 — só o shipment check pede): soma o campo
        opcional `recipient_address` e devolve SÓ o CEP da entrega em `"cep"`
        (8 dígitos, ou None quando vem vazio/mascarado). A Shopee não deixa
        pedir só o CEP: o resto do endereço (nome, rua, telefone…) é descartado
        aqui mesmo, antes de devolver — nunca chega ao banco nem ao log (ver
        services/cep_loja e o comentário dos campos do atendimento, abaixo).

        `com_itens` (revisão de 07/12/2026 — só o shipment check pede): soma o
        campo opcional `item_list` e devolve só os ids dos anúncios em
        `"itens"` (o pedido Flex sem peça no local desliga o Flex deles).

        Pedir o CEP nunca custa o resto: QUALQUER recusa do lote com o
        endereço (inclusive `error_permission`/`error_auth`, que a Shopee pode
        dar só pelo campo) faz o mesmo lote ir de novo como sempre foi, sem o
        CEP — e só essa 2ª tentativa renova o token. Se ela deu certo sem
        renovar, foi o campo: a loja fica `_CEP_RECUSA_PAUSA_S` sem pedir o
        endereço (`"cep"` None).
        """
        if not order_sns:
            return {}
        out: dict[str, dict] = {}
        chunk_size = 50  # Shopee max per call.
        path = "/api/v2/order/get_order_detail"
        # ship_by_date = "despachar até" (epoch UTC) — vira o horário de corte
        # do pedido na aba Pedidos do Controle de Estoque. package_list +
        # shipping_carrier = o canal de envio (Flex). item_list (`com_itens`)
        # = os anúncios que venderam — só o `item_id` sai daqui.
        campos = "order_status,update_time,ship_by_date,package_list,shipping_carrier"
        if com_itens:
            campos += ",item_list"

        renovacoes = 0

        async def _pedir(
            params: dict, *, renovar: bool = True, com_endereco: bool = False
        ) -> tuple[dict | None, Any]:
            """(corpo, None) quando deu certo; (None, código) no erro da API;
            (None, None) no erro de rede. `renovar=False`: erro de credencial
            volta como erro, sem renovar o token (o pedido COM o endereço)."""
            nonlocal renovacoes
            try:
                r = await self._request("GET", path, params=params)
            except httpx.HTTPError as e:
                logger.warning("shopee_get_order_status_http_error", err=str(e)[:200])
                return None, None
            body = r.json() or {}
            if renovar and body.get("error") in _AUTH_CODES:
                renovacoes += 1
                await self.refresh()
                try:
                    r = await self._request("GET", path, params=params)
                except httpx.HTTPError as e:
                    logger.warning("shopee_get_order_status_retry_failed", err=str(e)[:200])
                    return None, None
                body = r.json() or {}
            if body.get("error"):
                logger.warning(
                    "shopee_get_order_status_api_error",
                    err=body.get("error"), msg=body.get("message"), com_cep=com_endereco,
                )
                return None, body.get("error")
            return body, None

        for i in range(0, len(order_sns), chunk_size):
            chunk = order_sns[i : i + chunk_size]
            params = {"order_sn_list": ",".join(chunk), "response_optional_fields": campos}
            com_cep_lote = com_cep and not _cep_recusado(self.shop_id)
            if com_cep_lote:
                body, erro = await _pedir(
                    {**params, "response_optional_fields": f"{campos},recipient_address"},
                    renovar=False,
                    com_endereco=True,
                )
                if body is None and erro:
                    # Pedir o CEP nunca pode custar o resto (status, prazo,
                    # Flex): a Shopee recusou o lote COM o endereço — QUALQUER
                    # código, inclusive os de credencial (`error_permission`
                    # pode ser só o campo negado) → vai de novo como sempre
                    # foi, sem o CEP desta vez; só esta 2ª tentativa renova o
                    # token. (Rede fora: a 2ª tentativa daria no mesmo.)
                    com_cep_lote = False
                    antes = renovacoes
                    body, _erro = await _pedir(params)
                    if body is not None and renovacoes == antes:
                        # Sem o endereço deu certo com o MESMO token: foi o
                        # campo. A loja fica um tempo sem pedir o endereço.
                        _CEP_RECUSADO_ATE[self.shop_id] = time.monotonic() + _CEP_RECUSA_PAUSA_S
                        logger.warning(
                            "shopee_cep_recusado_pausa",
                            shop_id=self.shop_id, err=erro, pausa_s=int(_CEP_RECUSA_PAUSA_S),
                        )
            else:
                body, erro = await _pedir(params)
            if body is None:
                continue
            order_list = ((body.get("response") or {}).get("order_list") or [])
            for o in order_list:
                sn = o.get("order_sn")
                status = o.get("order_status")
                if sn and status:
                    pacotes = [
                        {"logistics_channel_id": p.get("logistics_channel_id")}
                        for p in (o.get("package_list") or [])
                        if isinstance(p, dict)
                    ]
                    canal = next(
                        (
                            p["logistics_channel_id"]
                            for p in pacotes
                            if p["logistics_channel_id"] not in (None, "", 0)
                        ),
                        None,
                    )
                    out[str(sn)] = {
                        "status": str(status).upper(),
                        "update_time": o.get("update_time"),
                        "ship_by_date": o.get("ship_by_date"),
                        "logistics_channel_id": canal,
                        "package_list": pacotes,
                        "shipping_carrier": o.get("shipping_carrier") or None,
                    }
                    if com_itens:
                        out[str(sn)]["itens"] = _itens_do_pedido(o)
                    if com_cep:
                        # SÓ o CEP: o endereço inteiro não sai daqui.
                        out[str(sn)]["cep"] = (
                            cep_loja.do_pedido_shopee(o) if com_cep_lote else None
                        )
        return out

    # ---- listagem de pedidos por período (Ouvidoria › Vigia de importação) --

    # Teto da Shopee pra janela do get_order_list (time_to - time_from): acima
    # disso a API recusa com erro de parâmetro, igual ao get_return_list.
    _ORDER_LIST_JANELA_MAX = 15 * 24 * 3600

    async def get_order_list(
        self,
        *,
        time_from: int,
        time_to: int,
        time_range_field: str = "create_time",
        page_size: int = 100,
        cursor: str = "",
        order_status: str | None = None,
    ) -> dict:
        """UMA página dos pedidos da loja numa janela (epoch UTC).

        Endpoint: GET /api/v2/order/get_order_list, com
        `response_optional_fields=order_status` pra situação vir junto sem
        precisar do get_order_detail. Formato validado em produção (21/09):
        devolve o `response` cru —

          * `order_list[]` — cada item com `order_sn` (número do pedido na
            Shopee, o mesmo `numeroLoja` do Bling) e `order_status`
            (UNPAID = ainda não pago; READY_TO_SHIP/PROCESSED/SHIPPED/
            COMPLETED = pago e seguindo; IN_CANCEL/CANCELLED = cancelando ou
            cancelado; INVOICE_PENDING = aguardando NF);
          * `more` — True quando há outra página;
          * `next_cursor` — o `cursor` da próxima chamada (a 1ª manda "").

        `time_range_field` escolhe se a janela é por criação (`create_time`,
        "pedidos feitos entre") ou por alteração (`update_time`, "pedidos que
        mudaram entre"). A janela não pode passar de 15 dias; `page_size`
        máximo 100; `order_status` filtra por UMA situação (opcional).

        Ao contrário do get_return_list (best-effort), erro de API LEVANTA
        RuntimeError: quem chama (o vigia) precisa distinguir "conta sem
        pedidos" de "conta sem acesso à API" — engolir o erro faria o robô
        fechar as ocorrências da conta como se tivessem sumido.
        """
        if int(time_to) - int(time_from) > self._ORDER_LIST_JANELA_MAX:
            raise ValueError("get_order_list: janela maior que 15 dias")
        params: dict[str, Any] = {
            "time_range_field": time_range_field,
            "time_from": int(time_from),
            "time_to": int(time_to),
            "page_size": int(page_size),
            "cursor": cursor or "",
            "response_optional_fields": "order_status",
        }
        if order_status:
            params["order_status"] = order_status
        return await self._call(
            "GET", "/api/v2/order/get_order_list", params=params, what="shopee_order_list"
        )

    async def iter_orders(
        self,
        *,
        time_from: int,
        time_to: int,
        time_range_field: str = "create_time",
        page_size: int = 100,
        order_status: str | None = None,
    ) -> AsyncIterator[dict]:
        """Todos os pedidos da janela, um por vez (`{order_sn, order_status}`),
        seguindo `next_cursor` enquanto `more` for True. Janela maior que 15
        dias é fatiada em pedaços encostados que a Shopee aceita — quem chama
        não precisa saber do teto. Teto de 100 páginas por fatia (10 mil
        pedidos) pra um cursor que nunca acaba não travar a rodada."""
        ini = int(time_from)
        fim = int(time_to)
        # Fatia um pouco menor que o teto (mesma folga de 5 min do
        # logistica_shopee.returns_por_pedido) pra não bater na borda.
        passo = self._ORDER_LIST_JANELA_MAX - 300
        while ini <= fim:
            sub_fim = min(fim, ini + passo)
            cursor = ""
            paginas = 0
            while True:
                resp = await self.get_order_list(
                    time_from=ini,
                    time_to=sub_fim,
                    time_range_field=time_range_field,
                    page_size=page_size,
                    cursor=cursor,
                    order_status=order_status,
                )
                for o in resp.get("order_list") or []:
                    if isinstance(o, dict):
                        yield o
                cursor = str(resp.get("next_cursor") or "")
                paginas += 1
                if not resp.get("more") or not cursor or paginas >= 100:
                    break
            ini = sub_fim + 1

    async def get_return_list(
        self,
        *,
        update_time_from: int | None = None,
        update_time_to: int | None = None,
        create_time_from: int | None = None,
        create_time_to: int | None = None,
        page_size: int = 100,
    ) -> list[dict]:
        """Devoluções da loja numa janela (epoch UTC) — por `update_time_*`
        (situação MUDOU na janela) e/ou por `create_time_*` (devolução ABERTA
        na janela). Pelo menos um par é obrigatório.

        Endpoint: GET /api/v2/returns/get_return_list. Peculiaridades medidas
        ao vivo (28/08): `page_no` começa em 0 (com 1 a primeira página some),
        os itens vêm em `response.return[]` com `order_sn`/`return_sn`/
        `status`/`update_time`, e a janela update_time_from→to não pode passar
        de 15 dias (a Shopee recusa com erro de parâmetro). A janela por
        create_time tem o mesmo teto de 15 dias (doc v2.returns.get_return_list)
        — é o que `logistica_shopee.returns_por_pedido` varre em fatias pra
        achar a devolução de pedidos antigos.

        Best-effort no estilo do get_order_status_map: erro de API loga e
        devolve o que já juntou — não derruba o sweep de pós-venda.
        """
        janela: dict[str, int] = {}
        if update_time_from is not None and update_time_to is not None:
            janela["update_time_from"] = int(update_time_from)
            janela["update_time_to"] = int(update_time_to)
        if create_time_from is not None and create_time_to is not None:
            janela["create_time_from"] = int(create_time_from)
            janela["create_time_to"] = int(create_time_to)
        if not janela:
            raise ValueError(
                "get_return_list: informe update_time_from/to ou create_time_from/to"
            )
        path = "/api/v2/returns/get_return_list"
        out: list[dict] = []
        page_no = 0
        while True:
            params = {"page_no": page_no, "page_size": page_size, **janela}
            try:
                r = await self._request("GET", path, params=params)
            except httpx.HTTPError as e:
                logger.warning("shopee_get_return_list_http_error", err=str(e)[:200])
                break
            body = r.json() or {}
            if body.get("error") in _AUTH_CODES:
                await self.refresh()
                try:
                    r = await self._request("GET", path, params=params)
                except httpx.HTTPError as e:
                    logger.warning("shopee_get_return_list_retry_failed", err=str(e)[:200])
                    break
                body = r.json() or {}
            if body.get("error"):
                logger.warning(
                    "shopee_get_return_list_api_error",
                    err=body.get("error"), msg=body.get("message"),
                )
                break
            resp = body.get("response") or {}
            out.extend(resp.get("return") or [])
            if not resp.get("more") or page_no > 50:
                break
            page_no += 1
        return out

    # ---- devolução recebida com problema (disputa) -----------------------

    async def _call(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: Any = None,
        what: str = "shopee",
    ) -> dict:
        """`_request` + tratamento padrão: refresh em token vencido, levanta em
        `error` não vazio, devolve `response` (dict)."""
        r = await self._request(method, path, params=params, json=json)
        body = _corpo_json(r, what)
        if body.get("error") in _AUTH_CODES:
            await self.refresh()
            r = await self._request(method, path, params=params, json=json)
            body = _corpo_json(r, what)
        if body.get("error"):
            raise RuntimeError(f"{what} {body.get('error')}: {body.get('message')}")
        resp = body.get("response")
        return resp if isinstance(resp, dict) else {}

    async def _request_multipart(
        self, path: str, *, files: dict, data: dict | None = None
    ) -> httpx.Response:
        """POST multipart/form-data com a MESMA assinatura do `_request` (a
        Shopee assina partner_id|path|timestamp|token|shop_id, nunca o corpo)."""
        if self._expired():
            await self.refresh()
        ts = int(time.time())
        sig, partner_id = self._sign(path, ts)
        q = {
            "partner_id": partner_id,
            "timestamp": ts,
            "access_token": self.access_token,
            "shop_id": self.shop_id,
            "sign": sig,
        }
        async with httpx.AsyncClient(timeout=120.0) as c:
            return await c.post(f"{self._base}{path}", params=q, files=files, data=data or {})

    async def get_return_detail(self, return_sn: str) -> dict:
        """Detalhe de UMA devolução (GET /api/v2/returns/get_return_detail):
        status (REQUESTED/PROCESSING/ACCEPTED/JUDGING/SELLER_DISPUTE/CLOSED/
        CANCELLED), return_solution (0 devolução+reembolso | 1 só reembolso),
        needs_logistics, validation_type, reverse_logistics_status, tracking_number,
        seller_compensation{seller_compensation_status, …}, dispute_reason…"""
        return await self._call(
            "GET", "/api/v2/returns/get_return_detail",
            params={"return_sn": return_sn}, what="shopee_return_detail",
        )

    async def get_reverse_tracking_info(self, return_sn: str) -> dict:
        """Rastreio do pacote de VOLTA de UMA devolução
        (GET /api/v2/returns/get_reverse_tracking_info, API de 11/10/2025):
        `reverse_logistics_status`, `tracking_number` e `tracking_info[]`
        (`update_time`, `tracking_description` — o mesmo texto da linha do
        tempo da devolução no Seller Center). Validação no armazém da Shopee
        traz a 2ª perna (armazém → loja) em `rts_tracking_number` +
        `post_return_logistics_tracking_info[]`. Levanta em erro de negócio
        (`returns.error_reverse_logistics` = caso sem perna reversa)."""
        return await self._call(
            "GET", "/api/v2/returns/get_reverse_tracking_info",
            params={"return_sn": return_sn}, what="shopee_reverse_tracking",
        )

    async def get_return_dispute_reason(self, return_sn: str) -> list[dict]:
        """Motivos de disputa VÁLIDOS pra essa devolução
        (GET /api/v2/returns/get_return_dispute_reason) — cada um com o id
        (`dispute_reason`, int/str), o texto (`dispute_reason_text` /
        `reason_text`) e `evidence_module_list[] {module_index, requirement,
        is_required}` (fotos obrigatórias por módulo). A lista muda por
        devolução/região — casar pelo texto, nunca fixar o id."""
        resp = await self._call(
            "GET", "/api/v2/returns/get_return_dispute_reason",
            params={"return_sn": return_sn}, what="shopee_dispute_reason",
        )
        lista = resp.get("dispute_reason") or resp.get("dispute_reason_list") or []
        return [r for r in lista if isinstance(r, dict)]

    async def convert_image(
        self, return_sn: str, filename: str, content: bytes, mime: str = "image/jpeg"
    ) -> str:
        """Sobe UMA foto de evidência (POST multipart /api/v2/returns/convert_image,
        campos `return_sn` + `upload_image`) e devolve a URL hospedada pela
        Shopee que entra em `dispute.image_list[].image_url`. jpg/png ≤ 10 MB,
        1 imagem por chamada."""
        r = await self._request_multipart(
            "/api/v2/returns/convert_image",
            files={"upload_image": (filename, content, mime)},
            data={"return_sn": return_sn},
        )
        body = _corpo_json(r, "shopee_convert_image")
        if body.get("error") in _AUTH_CODES:
            await self.refresh()
            r = await self._request_multipart(
                "/api/v2/returns/convert_image",
                files={"upload_image": (filename, content, mime)},
                data={"return_sn": return_sn},
            )
            body = _corpo_json(r, "shopee_convert_image")
        if body.get("error"):
            raise RuntimeError(f"shopee_convert_image {body.get('error')}: {body.get('message')}")
        resp = body.get("response") or {}
        url = str(resp.get("url") or "").strip()
        if not url:
            raise RuntimeError(f"shopee_convert_image sem url: {str(body)[:300]}")
        return url

    # ---- chat com o comprador (sellerchat) ---------------------------------
    #
    # Medido 22/09/2026 nas 14 lojas: `get_conversation_list` responde 200 e
    # `send_message`/`upload_image` com corpo vazio respondem `param_error`
    # (e não `api_suspended`), ou seja, o módulo Chat está concedido — é o que
    # a doc da Shopee promete pro tipo de app "Seller In-house System".
    # Teto oficial no BR: 6.000 mensagens/dia por loja.

    async def get_order_buyer(self, order_sn: str) -> dict:
        """Comprador do pedido: `{"buyer_user_id": int, "buyer_username": str}`.
        É de onde sai o `to_id` do chat — a devolução não traz o id numérico, só
        o username mascarado. Funciona com o pedido já COMPLETED/CANCELLED
        (medido). `{}` quando a Shopee não devolve o pedido."""
        resp = await self._call(
            "GET",
            "/api/v2/order/get_order_detail",
            params={
                "order_sn_list": order_sn,
                "response_optional_fields": "buyer_user_id,buyer_username,order_status",
            },
            what="shopee_order_buyer",
        )
        lista = resp.get("order_list") or []
        for o in lista:
            if isinstance(o, dict):
                return o
        return {}

    async def chat_send_message(
        self,
        to_id: int | str,
        *,
        text: str = "",
        image_url: str = "",
        order_sn: str = "",
        sticker_id: str = "",
        sticker_package_id: str = "",
        video: dict | None = None,
        business_type: int = NEGOCIO_COMPRADOR,
        conversation_id: int | str | None = None,
    ) -> dict:
        """Manda UMA mensagem pro comprador no chat da loja
        (POST /api/v2/sellerchat/send_message). `text` → `message_type=text`;
        `image_url` (vindo do `chat_upload_image`) → `message_type=image`;
        `order_sn` → `message_type=order` (o CARTÃO do pedido); `sticker_id` +
        `sticker_package_id` → `message_type=sticker` (a FIGURINHA).
        Devolve o corpo da Shopee, que traz `message_id` e `conversation_id` —
        o `conversation_id` é a ÚNICA forma de reler a conversa depois (a API
        não busca conversa por comprador). Medido em produção (05/10/2026, os
        envios da senha da devolução): os dois ids voltam numéricos e são os
        mesmos que a leitura grava.

        O cartão e a figurinha (05/10/2026, motor de automações) no formato que
        o Duoke manda e a leitura grava (`atendimento_mensagens.payload`, 7
        dias: 1.940 cartões `{"order_sn"}` e 969 figurinhas
        `{"sticker_id": "0007", "sticker_package_id": "br_shoppito"}`, os dois
        `source=openapi`, `status=normal`).

        Chat de AFILIADO (29/10/2026): `business_type=NEGOCIO_AFILIADO` com o
        `conversation_id` da conversa (sem ele, `ValueError` antes de sair —
        pelo `to_id` sozinho a mensagem iria ao chat de comprador da mesma
        pessoa). No chat do comprador o corpo é byte a byte o de antes.

        VÍDEO (19/11/2026, `video` = o `content` pronto, montado de
        `chat_video_upload_result`): `message_type=video` com `{"vid",
        "video_url" (o caminho RELATIVO do resultado), "thumb_url" (o id da
        capa), "thumb_width", "thumb_height", "duration_seconds"}`. Conferido
        num envio real (Barbosa, 19/11): só o `vid` → `invalid_content`;
        URL inteira no `video_url`/`thumb_url` → `param_error`."""
        tipos = [bool(text), bool(image_url), bool(order_sn), bool(sticker_id), bool(video)]
        if sum(tipos) != 1:
            raise ValueError(
                "chat_send_message: mande texto OU imagem OU pedido OU figurinha OU vídeo"
            )
        negocio: dict[str, Any] = {}
        if business_type:
            conversa = str(conversation_id or "").strip()
            if not conversa.isdigit():
                raise ValueError("chat_send_message: chat de afiliado sem o conversation_id")
            negocio = {"business_type": int(business_type), "conversation_id": int(conversa)}
        if image_url:
            corpo = {"message_type": "image", "content": {"image_url": image_url}}
        elif video:
            corpo = {"message_type": "video", "content": dict(video)}
        elif order_sn:
            corpo = {"message_type": "order", "content": {"order_sn": str(order_sn)}}
        elif sticker_id:
            if not sticker_package_id:
                raise ValueError("chat_send_message: figurinha sem o pacote")
            corpo = {
                "message_type": "sticker",
                "content": {
                    "sticker_id": str(sticker_id),
                    "sticker_package_id": str(sticker_package_id),
                },
            }
        else:
            corpo = {"message_type": "text", "content": {"text": text}}
        return await self._call(
            "POST",
            "/api/v2/sellerchat/send_message",
            json={"to_id": int(to_id), **corpo, **negocio},
            what="shopee_chat_send",
        )

    async def chat_delete_message(self, message_id: int | str, message_type: str) -> dict:
        """APAGA uma mensagem que a loja mandou (POST /api/v2/sellerchat/delete_message):
        o comprador deixa de ver, e a Shopee troca o texto por "This message was
        deleted" no `get_message` (o mesmo `message_id`, com o bit 0x200000 no
        `message_option` — medido em produção nas que o Duoke apagou).

        03/11/2026, o botão "apagar" do Atendimento (o "Retirar" do Duoke). O
        corpo é JSON `{"message_id": "<o id, em TEXTO, como a Shopee devolveu no
        send_message>", "message_type": "text" | "image" | "order" | "item" |
        "sticker"}` — o formato do cliente EcomPHP (`deleteMessage($message_id,
        $message_type)`).

        11/12/2026: o id ia como NÚMERO (`int`) e a Shopee recusou todo uso
        real com `param_error` (HTTP 491, "Error or loss in request
        parameter"): o vídeo de 19/11 e a imagem de 11/12 — nenhuma mensagem
        foi apagada pelo DaVinci até aqui. A Shopee devolve o `message_id`
        como TEXTO no `send_message` e no `get_message`, e a chamada irmã que
        funciona em produção (`read_conversation`) manda o
        `last_read_message_id` como texto: agora vai como veio. Continua NÃO
        CONFIRMADO na doc oficial (a API Reference é restrita ao login de
        parceiro), e o prazo da Shopee também (o Duoke recusa depois de
        3 min): o primeiro uso real confirma — a recusa agora vai inteira
        para o log (`atendimento_shopee_apagar_recusado`). Conta na leitura:
        a mensagem JÁ apagada responde o mesmo `param_error`, com o id em
        número ou em texto (medido em 11/12), então ela não serve de teste.
        Id não numérico ou tipo vazio → `ValueError` antes de sair."""
        mid = str(message_id or "").strip()
        tipo = str(message_type or "").strip().lower()
        if not mid.isdigit() or not tipo:
            raise ValueError("chat_delete_message: message_id numérico e message_type")
        return await self._call(
            "POST",
            "/api/v2/sellerchat/delete_message",
            json={"message_id": mid, "message_type": tipo},
            what="shopee_chat_delete",
        )

    async def chat_send_autoreply_message(self, to_id: int | str, *, text: str) -> dict:
        """Manda um texto como RESPOSTA AUTOMÁTICA (`status=auto_reply`)
        (POST /api/v2/sellerchat/send_autoreply_message).

        É como o Duoke manda as campanhas (pedido recebido, entregue, pós,
        convite, "ficou alguma dúvida"): medido em 05/10/2026, 7 dias, todas
        `source=openapi`, `status=auto_reply`, `message_option=129` — não
        contam como resposta da loja na Shopee. O formato do corpo é o mesmo do
        `send_message` (`to_id`, `message_type`, `content`) — NÃO medido: a
        permissão é o roteiro de produção 4a e o corpo só se confirma num envio
        real (roteiro 4c, para uma conta da equipe). Só é chamado com
        `ATENDIMENTO_AUTOMACOES_SHOPEE_AUTO_REPLY` ligado. Se o corpo estiver
        errado, a Shopee responde `error_param` e ESTE texto não sai — mas no
        pedido recebido e no entregue o cartão do pedido vai ANTES (mensagem
        normal) e já saiu: o motor deixa a linha em `revisar` e o disjuntor
        volta a regra para simular (uma vez por loja, não em todo pedido)."""
        if not text:
            raise ValueError("chat_send_autoreply_message: texto vazio")
        return await self._call(
            "POST",
            "/api/v2/sellerchat/send_autoreply_message",
            json={"to_id": int(to_id), "message_type": "text", "content": {"text": text}},
            what="shopee_chat_autoreply",
        )

    async def chat_upload_image(
        self, filename: str, content: bytes, mime: str = "image/jpeg"
    ) -> str:
        """Sobe a imagem do chat (POST multipart /api/v2/sellerchat/upload_image)
        e devolve a `url` que entra no `chat_send_message(image_url=...)`.
        O nome do campo multipart é `file` (o que o SDK oficial usa); a Shopee
        não publica o teto de tamanho do chat, então quem chama reduz antes."""
        path = "/api/v2/sellerchat/upload_image"
        r = await self._request_multipart(path, files={"file": (filename, content, mime)})
        body = _corpo_json(r, "shopee_chat_upload")
        if body.get("error") in _AUTH_CODES:
            await self.refresh()
            r = await self._request_multipart(path, files={"file": (filename, content, mime)})
            body = _corpo_json(r, "shopee_chat_upload")
        if body.get("error"):
            raise RuntimeError(f"shopee_chat_upload {body.get('error')}: {body.get('message')}")
        resp = body.get("response") or {}
        url = str(resp.get("url") or "").strip()
        if not url:
            raise RuntimeError(f"shopee_chat_upload sem url: {str(body)[:300]}")
        return url

    async def chat_upload_video(
        self, filename: str, content: bytes, mime: str = "video/mp4"
    ) -> str:
        """Sobe o VÍDEO do chat (POST multipart /api/v2/sellerchat/upload_video, campo
        `file`) e devolve o `vid` — o processamento é assíncrono
        (`chat_video_upload_result`). Não fala com o comprador.

        A doc do sellerchat não abre nem logada (o módulo some do menu): conferido
        numa leitura real (Barbosa, 19/11/2026) — `{"response": {"vid": "br-…"}}`."""
        path = "/api/v2/sellerchat/upload_video"
        r = await self._request_multipart(path, files={"file": (filename, content, mime)})
        body = _corpo_json(r, "shopee_chat_upload_video")
        if body.get("error") in _AUTH_CODES:
            await self.refresh()
            r = await self._request_multipart(path, files={"file": (filename, content, mime)})
            body = _corpo_json(r, "shopee_chat_upload_video")
        if body.get("error"):
            raise RuntimeError(
                f"shopee_chat_upload_video {body.get('error')}: {body.get('message')}"
            )
        vid = str((body.get("response") or {}).get("vid") or "").strip()
        if not vid:
            raise RuntimeError(f"shopee_chat_upload_video sem vid: {str(body)[:300]}")
        return vid

    async def chat_video_upload_result(self, vid: str) -> dict:
        """O processamento do vídeo subido (GET /api/v2/sellerchat/get_video_upload_result).

        Leitura real (19/11/2026): `{"status": "successful", "video":
        "api/v4/…/mms/<vid>.<n>.mp4" (RELATIVO), "thumbnail": "<vid>_cover" (id da
        capa), "duration": 3018 (ms), "width": 540, "height": 960, "size": …}` uns 8 s
        depois do upload de um vídeo de 3 s; `status="not_found"` para id desconhecido
        — e o resultado EXPIRA (o mesmo `vid` voltou `not_found` ~15 min depois)."""
        return await self._call(
            "GET",
            "/api/v2/sellerchat/get_video_upload_result",
            params={"vid": str(vid)},
            what="shopee_chat_video_resultado",
        )

    async def chat_messages(self, conversation_id: str, *, page_size: int = 20) -> list[dict]:
        """Mensagens de UMA conversa (GET /api/v2/sellerchat/get_message), das
        mais novas pras mais antigas. NUNCA chamar `read_conversation` junto: a
        conversa ficaria marcada como lida e a equipe perderia o sinal no
        Duoke/Seller Center (14/10/2026: marcar é só da pessoa que ABRE a
        conversa, pelo `chat_read_conversation` — `atendimento/lida.py`).
        Quem mandou se decide por
        `from_shop_id == shop_id` — `from_shop_id != 0` NÃO serve, o comprador
        também vem com um (medido 22/09)."""
        resp = await self._call(
            "GET",
            "/api/v2/sellerchat/get_message",
            params={"conversation_id": str(conversation_id), "page_size": min(page_size, 50)},
            what="shopee_chat_mensagens",
        )
        msgs = resp.get("messages") or []
        return [m for m in msgs if isinstance(m, dict)]

    # ---- leitura do chat para a caixa de atendimento (25/09/2026) ------------
    #
    # A caixa `/atendimento` (services/atendimento/shopee.py) lê por CONSULTA
    # periódica. Formato medido em produção em 25/09 (só leitura). Nenhum
    # método de LEITURA daqui marca nada como lido: enquanto o Duoke estiver
    # ligado, é o "não lido" da Shopee que avisa a equipe, e ler pelo DaVinci
    # apagaria o aviso. 14/10/2026 (decisão do dono): o `chat_read_conversation`
    # existe, mas só a PESSOA que mexe na caixa marca, ao ABRIR a conversa de
    # uma loja em que o DaVinci responde (`services/atendimento/lida.py`).

    async def chat_conversation_list(
        self,
        *,
        direction: str = "older",
        tipo: str = "all",
        page_size: int = 25,
        next_timestamp_nano: int | str | None = None,
        business_type: int = NEGOCIO_COMPRADOR,
    ) -> dict:
        """Uma página da lista de conversas da loja
        (GET /api/v2/sellerchat/get_conversation_list). Devolve o `response`
        como veio: `{conversations: [...], page_result: {page_size, more,
        next_cursor: {next_message_time_nano, conversation_id}}}`.

        O SENTIDO, medido em produção em 28/09 (só leitura, loja kfa):
          - `older` sem horário → as MAIS NOVAS primeiro, decrescente (o topo
            da caixa). É o padrão daqui.
          - `latest` SEM horário → as MAIS ANTIGAS (2023), crescente — a
            armadilha: parece funcionar e lê o fundo do baú.
          - `latest` com `next_timestamp_nano=X` → as que têm mensagem depois
            de X, crescente.

        Cada conversa traz `conversation_id`, `to_id`/`to_name` (o comprador),
        `shop_id`, `unread_count`, `pinned`, `latest_message_id`/`_type`/
        `_content`/`_from_id` e `last_message_timestamp` (NANOssegundos). A
        próxima página vem de `next_cursor.next_message_time_nano` (texto de
        19 dígitos) — quem pagina manda de volta em `next_timestamp_nano`.
        `tipo` vai no parâmetro `type` (all | pinned | unread). `page_size`
        acima de 25 é cortado: 60 devolveu lista VAZIA em algumas lojas
        (medido em 28/09) — o que pareceria "sem conversa nova".

        `business_type=NEGOCIO_AFILIADO` (15/10/2026) lista SÓ os chats de
        afiliado — que a lista padrão não traz (ver `NEGOCIO_AFILIADO`)."""
        params: dict[str, Any] = {
            "direction": direction,
            "type": tipo,
            "page_size": max(1, min(25, int(page_size))),
        }
        if next_timestamp_nano not in (None, ""):
            params["next_timestamp_nano"] = int(next_timestamp_nano)
        return await self._call(
            "GET",
            "/api/v2/sellerchat/get_conversation_list",
            params=_com_negocio(params, business_type),
            what="shopee_chat_conversas",
        )

    async def chat_one_conversation(
        self, conversation_id: str, *, business_type: int = NEGOCIO_COMPRADOR
    ) -> dict:
        """UMA conversa (GET /api/v2/sellerchat/get_one_conversation), no
        mesmo formato de cada item da `chat_conversation_list`. Não marca como
        lida. A de afiliado só com `business_type=NEGOCIO_AFILIADO` (sem ele,
        `param_error` — medido em 15/10/2026)."""
        return await self._call(
            "GET",
            "/api/v2/sellerchat/get_one_conversation",
            params=_com_negocio({"conversation_id": str(conversation_id)}, business_type),
            what="shopee_chat_conversa",
        )

    async def chat_unread_count(self, *, business_type: int = NEGOCIO_COMPRADOR) -> int:
        """Quantas conversas a Shopee diz estarem não lidas na loja
        (GET /api/v2/sellerchat/get_unread_conversation_count →
        `total_unread_count`). É o termômetro da caixa: se aqui diz 5 e a
        leitura do DaVinci não mostra nada, a leitura está incompleta. O
        padrão NÃO conta o chat de afiliado: esse é o mesmo pedido com
        `business_type=NEGOCIO_AFILIADO` (medido em 15/10/2026: Barbosa 10 + 1,
        Marquezini 4 + 3)."""
        resp = await self._call(
            "GET",
            "/api/v2/sellerchat/get_unread_conversation_count",
            params=_com_negocio({}, business_type) or None,
            what="shopee_chat_nao_lidas",
        )
        try:
            return int(resp.get("total_unread_count") or 0)
        except (TypeError, ValueError):
            return 0

    async def chat_mensagens_pagina(
        self,
        conversation_id: str,
        *,
        offset: str | None = None,
        page_size: int = 25,
        business_type: int = NEGOCIO_COMPRADOR,
    ) -> dict:
        """Uma página das mensagens de UMA conversa
        (GET /api/v2/sellerchat/get_message), das mais novas para as mais
        antigas, com a paginação que o `chat_messages` não expõe. Devolve o
        `response` como veio: `{messages: [...], page_result: {next_offset,
        page_size}}` — a página seguinte (mais antiga) sai de `offset=
        next_offset`. Não marca como lida (ver `chat_messages` para quem
        mandou: `from_shop_id == shop_id`). A conversa de afiliado só com
        `business_type=NEGOCIO_AFILIADO` (sem ele, `param_error` — medido em
        15/10/2026); a mensagem vem no formato de sempre, SEM o campo
        `business_type`."""
        params: dict[str, Any] = {
            "conversation_id": str(conversation_id),
            "page_size": min(max(1, int(page_size)), 50),
        }
        if offset not in (None, ""):
            params["offset"] = str(offset)
        return await self._call(
            "GET",
            "/api/v2/sellerchat/get_message",
            params=_com_negocio(params, business_type),
            what="shopee_chat_mensagens",
        )

    async def chat_read_conversation(
        self, conversation_id: int | str, last_read_message_id: int | str
    ) -> dict:
        """Marca a conversa como LIDA até `last_read_message_id`
        (POST /api/v2/sellerchat/read_conversation, corpo `{conversation_id`
        (int64), `last_read_message_id` (texto)}`; o `response` volta vazio).
        Levanta com o código da Shopee, como todo `_call`.

        14/10/2026 (Eduardo: "ao passar também tem que marcar como visto,
        igual lá no Duoke quando clicar na conversa"): SÓ o
        `services/atendimento/lida.py` chama isto — a PESSOA que mexe na caixa
        abriu a conversa de uma loja em que o DaVinci responde. A leitura
        (lista, `get_message`, reconferência, importação) continua sem
        marcar nada."""
        return await self._call(
            "POST",
            "/api/v2/sellerchat/read_conversation",
            json={
                "conversation_id": int(conversation_id),
                "last_read_message_id": str(last_read_message_id),
            },
            what="shopee_chat_lida",
        )

    async def dispute(
        self,
        return_sn: str,
        *,
        email: str,
        dispute_reason_id: int | str,
        image_list: list[dict] | None,
        text: str,
    ) -> dict:
        """Abre a disputa/contestação da devolução (POST /api/v2/returns/dispute).
        `email` = operador (obrigatório pra Shopee), `dispute_reason_id` de
        `get_return_dispute_reason`, `image_list` = `[{module_index, requirement,
        image_url: [até 3 URLs do convert_image]}]` (obrigatório em todo motivo
        exceto "não recebi"), `text` = dispute_text_reason. Levanta com o erro
        da API (returnsn.illegal = estado não permite; mandatory module…)."""
        body: dict = {
            "return_sn": return_sn,
            "email": email,
            "dispute_reason_id": int(dispute_reason_id),
            "dispute_text_reason": text,
        }
        if image_list:
            body["image_list"] = image_list
        return await self._call("POST", "/api/v2/returns/dispute", json=body, what="shopee_dispute")

    async def upload_proof(
        self,
        return_sn: str,
        *,
        proof_text: list[str] | None = None,
        proof_image: list[str] | None = None,
        proof_video: list[str] | None = None,
    ) -> dict:
        """Prova ADICIONAL pedida pela Shopee numa disputa já aberta
        (`seller_proof.seller_proof_status == PENDING` no get_return_detail,
        com `seller_evidence_deadline`). POST /api/v2/returns/upload_proof:
        `proof_text` (lista de textos), `proof_image` (URLs do convert_image),
        `proof_video` (URLs). Levanta com o erro da API."""
        body: dict = {"return_sn": return_sn}
        if proof_text:
            body["proof_text"] = [str(t)[:1000] for t in proof_text if str(t or "").strip()]
        if proof_image:
            body["proof_image"] = [str(u) for u in proof_image if u]
        if proof_video:
            body["proof_video"] = [str(u) for u in proof_video if u]
        return await self._call(
            "POST", "/api/v2/returns/upload_proof", json=body, what="shopee_upload_proof"
        )

    async def query_proof(self, return_sn: str) -> dict:
        """O que já foi enviado como prova adicional (GET /api/v2/returns/query_proof)."""
        return await self._call(
            "GET", "/api/v2/returns/query_proof",
            params={"return_sn": return_sn}, what="shopee_query_proof",
        )

    async def get_tracking_number(self, order_sn: str) -> str | None:
        """Número de rastreio de UM pedido.

        Endpoint: GET /api/v2/logistics/get_tracking_number. Best-effort:
        pedido ainda sem envio (UNPAID/READY_TO_SHIP) ou erro de API devolve
        None — não derruba o enriquecimento.
        """
        path = "/api/v2/logistics/get_tracking_number"
        params = {"order_sn": str(order_sn)}
        try:
            r = await self._request("GET", path, params=params)
        except httpx.HTTPError as e:
            logger.warning("shopee_get_tracking_number_http_error", err=str(e)[:200])
            return None
        body = r.json() or {}
        if body.get("error") in _AUTH_CODES:
            await self.refresh()
            try:
                r = await self._request("GET", path, params=params)
            except httpx.HTTPError as e:
                logger.warning("shopee_get_tracking_number_retry_failed", err=str(e)[:200])
                return None
            body = r.json() or {}
        if body.get("error"):
            return None
        tn = ((body.get("response") or {}).get("tracking_number") or "").strip()
        return tn or None

    async def get_tracking_info(self, order_sn: str) -> dict:
        """Eventos de rastreio (SPX) de UM pedido.

        Endpoint: GET /api/v2/logistics/get_tracking_info. Retorna o `response`
        (`logistics_status` + `tracking_info[]`, cada evento com `description`,
        `logistics_status`, `update_time`) ou `{}` (best-effort).
        """
        path = "/api/v2/logistics/get_tracking_info"
        params = {"order_sn": str(order_sn)}
        try:
            r = await self._request("GET", path, params=params)
        except httpx.HTTPError as e:
            logger.warning("shopee_get_tracking_info_http_error", err=str(e)[:200])
            return {}
        body = r.json() or {}
        if body.get("error") in _AUTH_CODES:
            await self.refresh()
            try:
                r = await self._request("GET", path, params=params)
            except httpx.HTTPError as e:
                logger.warning("shopee_get_tracking_info_retry_failed", err=str(e)[:200])
                return {}
            body = r.json() or {}
        if body.get("error"):
            return {}
        return body.get("response") or {}

    # ---- pedido e produto para a caixa de atendimento (28/09/2026) -----------
    #
    # O painel "Pedido" da caixa (services/atendimento/enriquecer.py) mostra o
    # que o Duoke mostra: status, itens com foto, valores, pagamento e
    # logística. SÓ LEITURA (GET). O rastreio usa `get_tracking_number` e
    # `get_tracking_info` (acima). Formato medido em produção em 28/09/2026.

    # Os campos opcionais do pedido que o painel usa — escolhidos a dedo: NADA
    # de `recipient_address`, `buyer_username` nem `buyer_cpf_id`. O que não
    # se pede não chega, nem por engano, ao banco. `buyer_user_id` é o ID
    # numérico do comprador (o mesmo `to_id` do chat, não nome nem contato):
    # vai só para o índice de pedidos do cartão "Cliente", nunca ao retrato.
    # `pickup_done_time` é a "Hora de envio" do painel (P4, como no Duoke).
    _CAMPOS_PEDIDO_ATENDIMENTO = (
        "item_list,total_amount,payment_method,pay_time,shipping_carrier,package_list,"
        "order_status,create_time,update_time,actual_shipping_fee,estimated_shipping_fee,"
        "invoice_data,buyer_user_id,pickup_done_time"
    )

    async def get_order_detail_completo(self, order_sn: str) -> dict:
        """UM pedido com itens (foto em `item_list[].image_info.image_url`),
        valores, pagamento, pacotes e NF (GET /api/v2/order/get_order_detail).

        Devolve o pedido (o item de `order_list`) ou `{}` quando a Shopee não o
        devolve. Levanta `RuntimeError` com o código da Shopee em erro de API
        (e `httpx.HTTPError` em erro de rede) — quem chama decide o que fazer."""
        resp = await self._call(
            "GET",
            "/api/v2/order/get_order_detail",
            params={
                "order_sn_list": str(order_sn),
                "response_optional_fields": self._CAMPOS_PEDIDO_ATENDIMENTO,
            },
            what="shopee_order_detail",
        )
        for o in resp.get("order_list") or []:
            if isinstance(o, dict):
                return o
        return {}

    # As outras compras do comprador no painel (06/11/2026,
    # `enriquecer.retratos_da_loja`): os mesmos campos e o motivo do cancelamento,
    # que o retrato da conversa não pede. O que não se pede não chega.
    _CAMPOS_PEDIDO_OUTRAS_COMPRAS = (
        f"{_CAMPOS_PEDIDO_ATENDIMENTO},cancel_reason,buyer_cancel_reason"
    )

    async def get_order_detail_lote(self, order_sns: list[str]) -> list[dict]:
        """Até 50 pedidos numa chamada só (GET /api/v2/order/get_order_detail,
        `order_sn_list`), no formato de `get_order_detail_completo`.

        Devolve só os pedidos que a Shopee achou. Levanta `RuntimeError` com o
        código da Shopee em erro de API (e `httpx.HTTPError` em erro de rede)."""
        lote = [str(sn).strip() for sn in order_sns if str(sn or "").strip()][:50]
        if not lote:
            return []
        resp = await self._call(
            "GET",
            "/api/v2/order/get_order_detail",
            params={
                "order_sn_list": ",".join(lote),
                "response_optional_fields": self._CAMPOS_PEDIDO_OUTRAS_COMPRAS,
            },
            what="shopee_order_detail_lote",
        )
        return [o for o in resp.get("order_list") or [] if isinstance(o, dict)]

    async def get_item_base_info(self, item_ids: list[int | str]) -> list[dict]:
        """Título, fotos (`image.image_url_list`) e, no anúncio SEM variação,
        o preço (`price_info`) de até 50 anúncios
        (GET /api/v2/product/get_item_base_info). Levanta em erro de API.

        Anúncio com variação (`has_model`) não traz preço aqui: o preço de
        cada variação sai do `get_model_list`."""
        ids = [str(int(x)) for x in item_ids][:50]
        if not ids:
            return []
        resp = await self._call(
            "GET",
            "/api/v2/product/get_item_base_info",
            params={"item_id_list": ",".join(ids)},
            what="shopee_item_base_info",
        )
        return [it for it in resp.get("item_list") or [] if isinstance(it, dict)]

    async def get_model_list(self, item_id: int | str) -> dict:
        """As variações de UM anúncio com o preço de cada uma
        (GET /api/v2/product/get_model_list → `{tier_variation, model: [{model_id,
        model_name, model_sku, price_info: [{current_price, original_price}]}]}`).
        Levanta em erro de API — diferente do `_get_model_list` da importação,
        que engole o erro e devolve lista vazia."""
        return await self._call(
            "GET",
            "/api/v2/product/get_model_list",
            params={"item_id": int(item_id)},
            what="shopee_model_list",
        )

    async def gravar_gtin_variacoes(self, item_id: int | str, modelos: list[dict]) -> dict:
        """ESCREVE o código de barras de até 50 variações
        (POST /api/v2/product/update_model; cada uma `{model_id, model_sku,
        gtin_code, weight?, dimension?}` — o `model_sku` é obrigatório na doc).
        Só o preenchimento do GTIN do Flex chama (services/flex_gtin), dentro
        da escrita do Flex da Shopee. Levanta em erro de API."""
        return await self._call(
            "POST",
            "/api/v2/product/update_model",
            json={"item_id": int(item_id), "model": list(modelos)[:50]},
            what="shopee_gtin_variacoes",
        )

    async def gravar_gtin_anuncio(self, item_id: int | str, gtin: str) -> dict:
        """ESCREVE o código de barras de um anúncio SEM variação
        (POST /api/v2/product/update_item com só `item_id` e `gtin_code`).
        Mesmo uso do `gravar_gtin_variacoes`. Levanta em erro de API."""
        return await self._call(
            "POST",
            "/api/v2/product/update_item",
            json={"item_id": int(item_id), "gtin_code": str(gtin)},
            what="shopee_gtin_anuncio",
        )

    async def promocoes_dos_anuncios(
        self, item_ids: list[int | str]
    ) -> tuple[dict[int, list[dict]], dict[int, str]]:
        """As promoções de até 50 anúncios por chamada
        (GET /api/v2/product/get_item_promotion — o endpoint que o envio do
        preço consulta um a um no `get_item_promotion`). Devolve
        (`{item_id: [promoção]}`, `{item_id: failed_reason}`), cada promoção
        como a Shopee manda (`promotion_type`, `promotion_id`, `model_id`,
        `promotion_staging`, `start_time`, `end_time`). Levanta em erro de API
        — diferente do `get_item_promotion`, que engole o erro e devolve None.

        SÓ LEITURA: a Conferência de preços da Tabela
        (services/pricing/conferencia_shopee.py)."""
        ids = [str(int(x)) for x in item_ids][:50]
        if not ids:
            return {}, {}
        resp = await self._call(
            "GET",
            "/api/v2/product/get_item_promotion",
            params={"item_id_list": ",".join(ids)},
            what="shopee_item_promotion",
        )
        promocoes: dict[int, list[dict]] = {}
        for it in resp.get("success_list") or []:
            if isinstance(it, dict) and str(it.get("item_id") or "").isdigit():
                promocoes[int(it["item_id"])] = [
                    p for p in it.get("promotion") or [] if isinstance(p, dict)
                ]
        recusas: dict[int, str] = {}
        for it in resp.get("failure_list") or []:
            if isinstance(it, dict) and str(it.get("item_id") or "").isdigit():
                recusas[int(it["item_id"])] = str(it.get("failed_reason") or "")[:200]
        return promocoes, recusas

    # ---- Flex por anúncio: Shopee Entrega Direta (projeto Flex, etapa 3) ----
    #
    # O canal é por ANÚNCIO (`logistic_info` do item; as variações não têm
    # campo de logística). Os dois métodos NUNCA levantam: devolvem
    # `ResultadoFlex` (flex_api) — o motor decide o que fazer.

    async def ler_canais_flex(
        self, item_ids: list[int | str], canais_flex: Collection[str]
    ) -> dict[str, flex_api.ResultadoFlex]:
        """Estado do canal Flex de até 50 anúncios por chamada
        (`get_item_base_info`). Cada resultado leva a lista `logistic_info`
        inteira em `canais` — a escrita é montada a partir dela.

        Anúncio que a Shopee não devolveu: fica de fora do dict. Erro da
        chamada inteira: todos os pedidos recebem o mesmo resultado de erro."""
        ids: list[str] = []
        for x in item_ids:
            try:
                ids.append(str(int(x)))
            except (TypeError, ValueError):
                continue
        out: dict[str, flex_api.ResultadoFlex] = {}
        for inicio in range(0, len(ids), 50):
            lote = ids[inicio : inicio + 50]
            try:
                itens = await self.get_item_base_info(lote)
            except Exception as exc:  # noqa: BLE001 — erro de API/rede
                texto = str(exc)[:300]
                tipo = (
                    flex_api.REPETIR
                    if isinstance(exc, httpx.HTTPError) or "429" in texto
                    else flex_api.ERRO
                )
                falha = flex_api.ResultadoFlex(tipo, detalhe=texto)
                out.update(dict.fromkeys(lote, falha))
                continue
            for it in itens:
                iid = str(it.get("item_id") or "").strip()
                if not iid:
                    continue
                bruto = it.get("logistic_info")
                canais = (
                    tuple(dict(e) for e in bruto if isinstance(e, dict))
                    if isinstance(bruto, list)
                    else None
                )
                ligado = flex_api.flex_nos_canais(canais, canais_flex)
                # O status do anúncio vem de graça na mesma chamada: anúncio
                # não ativo não ocupa vaga da família nem pede aprovação.
                status = flex_api.status_shopee(it.get("item_status"))
                if ligado is None:
                    out[iid] = flex_api.ResultadoFlex(
                        flex_api.ERRO,
                        detalhe="a Shopee não mandou logistic_info",
                        status_anuncio=status,
                    )
                else:
                    out[iid] = flex_api.ResultadoFlex(
                        flex_api.OK, has_flex=ligado, canais=canais, status_anuncio=status
                    )
        return out

    async def ler_canal_loja_flex(self, canais_flex: Collection[str]) -> flex_api.AssinaturaFlex:
        """O canal Flex (Entrega Direta) está ligado NA LOJA?
        (`GET /api/v2/logistics/get_channel_list`). Sem ele ligado na loja,
        ligar o canal no anúncio não adianta — quem liga é a pessoa, no Seller
        Center. Nunca levanta: erro = `ativo` None (vale a resposta anterior)."""
        try:
            resp = await self._call(
                "GET", "/api/v2/logistics/get_channel_list", what="shopee_channel_list"
            )
        except Exception as exc:  # noqa: BLE001 — erro de API/rede: não se sabe
            return flex_api.assinatura_erro(exc)
        return flex_api.classificar_canal_loja_shopee(resp, canais_flex)

    async def atualizar_canal_flex(
        self,
        item_id: int | str,
        logistic_info: list[dict] | tuple[dict, ...],
        *,
        ligar: bool,
        canais_flex: Collection[str],
    ) -> flex_api.ResultadoFlex:
        """Liga/desliga o canal Flex do anúncio pelo `update_item`, mandando a
        lista COMPLETA de canais (`logistic_info` lida antes), só com o
        `enabled` do canal Flex trocado. Nunca lista parcial: a doc não diz
        se canal ausente é desligado. Quem chama confere com nova leitura."""
        try:
            payload = flex_api.payload_canais(logistic_info, canais_flex, ligar)
        except ValueError as exc:
            if not ligar and "canal Flex não aparece" in str(exc):
                # Desligar um canal que o anúncio nem tem: já está como se quer.
                return flex_api.ResultadoFlex(flex_api.OK, has_flex=False, detalhe=str(exc))
            return flex_api.ResultadoFlex(flex_api.INELEGIVEL, detalhe=str(exc))
        try:
            corpo_req = {"item_id": int(item_id), "logistic_info": payload}
        except (TypeError, ValueError):
            return flex_api.ResultadoFlex(flex_api.ERRO, detalhe=f"item_id inválido: {item_id!r}")
        path = "/api/v2/product/update_item"
        try:
            r = await self._request("POST", path, json=corpo_req)
            corpo = _corpo_ou_none(r)
            if corpo is not None and corpo.get("error") in _AUTH_CODES:
                await self.refresh()
                r = await self._request("POST", path, json=corpo_req)
                corpo = _corpo_ou_none(r)
        except Exception as exc:  # noqa: BLE001
            return flex_api.erro_de_rede(exc)
        falha = flex_api.classificar_shopee(r, corpo)
        if falha is not None:
            return falha
        return flex_api.ResultadoFlex(flex_api.OK, has_flex=bool(ligar), status_http=r.status_code)

    # ---- índice de pedidos e avaliações do comprador (atendimento, 28/09/2026) --
    #
    # O cartão "Cliente" da caixa (services/atendimento/cliente.py) diz se quem
    # escreve já comprou, quanto, se cancelou ou devolveu e como avaliou. A
    # Shopee NÃO filtra pedido por comprador: o DaVinci monta um índice próprio
    # (`atendimento_pedidos_comprador`, `atendimento_avaliacoes_loja`) com o job
    # `atendimento_indexar_pedidos` e a importação do histórico. SÓ LEITURA.

    # Só o que o índice guarda: o `buyer_user_id` é o id numérico do comprador
    # (o mesmo `to_id` do chat) — id, não dado pessoal. Nada de
    # `buyer_username`, endereço nem CPF: o que não se pede não chega.
    _CAMPOS_PEDIDO_INDICE = "buyer_user_id,order_status,total_amount,create_time,item_list"

    async def get_order_list_janela(
        self,
        *,
        time_from: int,
        time_to: int,
        time_range_field: str = "update_time",
        maximo: int = 500,
    ) -> tuple[list[str], bool]:
        """Os `order_sn` dos pedidos que MUDARAM (ou nasceram) na janela (epoch UTC).

        `(pedidos, completo)`: `completo=False` quando o teto `maximo` cortou a
        lista — quem chama sabe que a janela não foi lida inteira. Janela maior
        que 15 dias é fatiada pelo `iter_orders`. Por `update_time` (padrão), um
        pedido novo e um pedido que passou a COMPLETED/CANCELLED entram do mesmo
        jeito. Levanta `RuntimeError` em erro de API (ver `get_order_list`)."""
        vistos: dict[str, None] = {}
        async for o in self.iter_orders(
            time_from=time_from, time_to=time_to, time_range_field=time_range_field
        ):
            sn = str(o.get("order_sn") or "").strip()
            if not sn or sn in vistos:
                continue
            if len(vistos) >= max(1, int(maximo)):
                return list(vistos), False
            vistos[sn] = None
        return list(vistos), True

    async def get_order_detail_indice(self, order_sns: list[str]) -> list[dict]:
        """Até 50 pedidos com o mínimo do índice do atendimento
        (GET /api/v2/order/get_order_detail, `order_sn_list`):
        `order_sn`, `buyer_user_id`, `order_status`, `total_amount`,
        `create_time` e `item_list` (nome e quantidade de cada item).

        Os campos padrão da Shopee vêm junto (a resposta sempre traz alguns);
        o índice só lê os acima. Levanta em erro de API."""
        lote = [str(sn).strip() for sn in order_sns if str(sn or "").strip()][:50]
        if not lote:
            return []
        resp = await self._call(
            "GET",
            "/api/v2/order/get_order_detail",
            params={
                "order_sn_list": ",".join(lote),
                "response_optional_fields": self._CAMPOS_PEDIDO_INDICE,
            },
            what="shopee_order_detail_indice",
        )
        return [o for o in resp.get("order_list") or [] if isinstance(o, dict)]

    async def get_comments(
        self,
        *,
        cursor: str = "",
        page_size: int = 50,
        item_id: int | str | None = None,
        comment_id: int | str | None = None,
    ) -> dict:
        """UMA página das avaliações da loja (GET /api/v2/product/get_comment).

        Devolve o `response` como veio (formato medido em 28/09/2026):
        `{item_comment_list: [{comment_id, comment, buyer_username, order_sn,
        item_id, model_id, create_time (s), rating_star (1-5), editable, hidden,
        comment_reply: {reply, hidden, create_time}, media}], more,
        next_cursor}`. A página seguinte sai de `cursor=next_cursor` (a 1ª
        manda ""). Filtros opcionais por anúncio (`item_id`) ou avaliação
        (`comment_id`). Levanta em erro de API."""
        params: dict[str, Any] = {
            "cursor": str(cursor or ""),
            "page_size": min(max(1, int(page_size)), 100),
        }
        if item_id not in (None, ""):
            params["item_id"] = int(item_id)
        if comment_id not in (None, ""):
            params["comment_id"] = int(comment_id)
        return await self._call(
            "GET", "/api/v2/product/get_comment", params=params, what="shopee_comentarios"
        )

    async def reply_comment(self, comment_id: int | str, texto: str) -> dict:
        """RESPONDE uma avaliação (POST /api/v2/product/reply_comment) — resposta PÚBLICA.

        Avaliações no atendimento (RF8, 02/10/2026). ESCREVE na Shopee: só o
        envio do atendimento chama (`services/atendimento/shopee.
        responder_avaliacao`), atrás de `atendimento_envio_ativo`, do modo da
        loja e do validador. Uma avaliação por chamada (a API aceita até 100
        em `comment_list`): o resultado é de UMA resposta, como o chat.

        Devolve o `response` como veio — `{result_list: [{comment_id,
        fail_error, fail_message}], warning}` pela documentação (nunca
        chamado em produção até aqui). Levanta em `error` não vazio
        (`RuntimeError`) e em erro HTTP."""
        corpo = {"comment_list": [{"comment_id": int(comment_id), "comment": str(texto)}]}
        return await self._call(
            "POST", "/api/v2/product/reply_comment", json=corpo, what="shopee_responder_avaliacao"
        )

    async def update_stock(
        self,
        link: ProductLink,
        qty: int,
        *,
        bling_store_id: int | None = None,  # ignored for Shopee
        force: bool = False,
    ) -> SyncResult:
        # `force` is accepted for ABC parity (manual sync bypass). Shopee has
        # no zero-stock guard of its own, so the flag is a no-op here.
        del bling_store_id, force
        qty_before = link.stock
        try:
            item_id = int(link.external_id)
        except (TypeError, ValueError):
            return SyncResult(
                status=SyncStatus.FATAL,
                qty_before=qty_before,
                error_code="invalid_external_id",
                error_detail=f"external_id={link.external_id!r}",
            )
        try:
            model_id = int(link.variation_id) if link.variation_id else 0
        except (TypeError, ValueError):
            model_id = 0

        body = {
            "item_id": item_id,
            "stock_list": [
                {"model_id": model_id, "seller_stock": [{"stock": qty}]}
            ],
        }
        try:
            r = await self._request("POST", "/api/v2/product/update_stock", json=body)
        except httpx.HTTPError as e:
            return _http_error_to_result(e, qty_before)

        return _classify_response(r, qty_before, qty_after=qty, model_id=model_id)

    async def update_price(
        self,
        item_id: str,
        price: float,
        *,
        variation_id: str | None = None,
        recusa_por_variacao: bool = False,
    ) -> SyncResult:
        """Push price to a single Shopee listing via the SHOP DISCOUNT.

        SSH spec: Shopee never updates base price — the displayed price comes
        from an active "Discount Promotions" (Desconto de Loja). We try
        update_discount_item first (item already attached to the discount),
        then fall back to add_discount_item (activate the item in that
        discount). If no active shop discount exists, push errors out so the
        user knows to create one. Items in Flash Sale are also surfaced as a
        distinct error code.

        M-333 (03/12/2026): `recusa_por_variacao` (só o vínculo de anúncio
        misto/trava da Tabela de Preços) — a resposta 200 com a variação recusada
        por dentro (`_recusa_da_variacao`) também é "não enviada", e o motivo da
        Shopee vai no detalhe. Sem ele, como sempre (só o `error` de cima).
        """
        if price <= 0:
            return SyncResult(
                status=SyncStatus.SKIPPED,
                error_code="invalid_price",
                error_detail=f"price={price}",
            )
        try:
            iid = int(item_id)
        except (TypeError, ValueError):
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="invalid_item_id",
                error_detail=f"item_id={item_id!r}",
            )

        model_id = 0
        if variation_id:
            try:
                model_id = int(variation_id)
            except (TypeError, ValueError):
                model_id = 0

        promo = await self.get_item_promotion(iid)
        if promo is None:
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="shopee_no_active_discount",
                error_detail=(
                    f"Item {iid} sem 'Desconto de Loja' ativo. Crie um Desconto "
                    "no painel da Shopee antes de tentar empurrar preço."
                ),
            )
        ptype = (promo.get("discount_info") or {}).get("promotion_type") or ""
        if "flash" in ptype.lower():
            return SyncResult(
                status=SyncStatus.SKIPPED,
                error_code="shopee_flash_sale_active",
                error_detail=(
                    f"Item {iid} está em Promoção Relâmpago; preço só pode "
                    "ser alterado após o fim da flash sale."
                ),
            )
        promo_id = promo.get("promotion_id")
        if not promo_id:
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="shopee_no_promo_id",
                error_detail=f"item={iid} promotion present but missing promotion_id",
            )

        # M-333: as recusas dentro do 200 (update e add), só com `recusa_por_variacao`.
        recusas: list[str] | None = [] if recusa_por_variacao else None
        kw_recusas = {"recusas": recusas} if recusas is not None else {}

        # 1) Try update first — item already in the discount.
        ok_update = False
        try:
            ok_update = await self.update_promotion_price(
                promo_id, iid, model_id, price, **kw_recusas
            )
        except Exception as e:  # noqa: BLE001
            logger.debug("shopee_update_discount_item_failed", err=str(e)[:200])
        if ok_update:
            return SyncResult(
                status=SyncStatus.OK,
                payload={
                    "item_id": item_id,
                    "model_id": model_id,
                    "price": price,
                    "via": "update_discount_item",
                    "promotion_id": promo_id,
                },
            )

        # 2) Fall back to add — activate the item in this discount.
        try:
            ok_add = await self.add_discount_item(
                promo_id, iid, model_id, price, **kw_recusas
            )
        except Exception as e:  # noqa: BLE001
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="shopee_add_discount_item_failed",
                error_detail=str(e)[:500],
            )
        if ok_add:
            return SyncResult(
                status=SyncStatus.OK,
                payload={
                    "item_id": item_id,
                    "model_id": model_id,
                    "price": price,
                    "via": "add_discount_item",
                    "promotion_id": promo_id,
                },
            )
        detalhe = f"update+add both failed for item={iid}"
        if recusas:
            # M-333: o motivo que a Shopee deu (antes se perdia neste texto).
            detalhe += " — recusado pela Shopee: " + "; ".join(recusas)
        return SyncResult(
            status=SyncStatus.FATAL,
            error_code="shopee_discount_push_failed",
            error_detail=detalhe[:500],
        )

    async def add_discount_item(
        self,
        discount_id: int,
        item_id: int,
        model_id: int,
        price: float,
        *,
        recusas: list[str] | None = None,
    ) -> bool:
        """Attach item to the discount (activates the toggle and sets price).

        Uses /api/v2/discount/add_discount_item — the SSH spec's "add"
        path that fires when update fails because the item wasn't yet in
        the discount.

        M-333: com `recusas` (uma lista), a variação recusada dentro da
        resposta 200 também é False, e o motivo entra na lista.
        """
        rounded = round(float(price))
        item_entry: dict[str, Any] = {"item_id": item_id, "purchase_limit": 0}
        if model_id > 0:
            item_entry["model_list"] = [
                {"model_id": model_id, "model_promotion_price": rounded}
            ]
        else:
            item_entry["item_promotion_price"] = rounded
        body = {"discount_id": discount_id, "item_list": [item_entry]}
        try:
            r = await self._request(
                "POST", "/api/v2/discount/add_discount_item", json=body
            )
        except Exception:  # noqa: BLE001
            return False
        if r.status_code != 200:
            return False
        resp = r.json() or {}
        if resp.get("error"):
            return False
        return not _anotar_recusa(recusas, resp, item_id, model_id)

    async def get_model_stock(
        self, item_id: int, model_id: int = 0
    ) -> int:
        """Get current stock for a specific model of an item.

        Uses /api/v2/product/get_item_base_info to read stock_info_v2.
        For items with variations, reads model-level stock.
        """
        r = await self._request(
            "GET",
            "/api/v2/product/get_item_base_info",
            params={"item_id_list": str(item_id)},
        )
        if r.status_code != 200:
            raise RuntimeError(f"shopee_get_item_failed status={r.status_code}")

        body = r.json() or {}
        if body.get("error"):
            raise RuntimeError(f"shopee_get_item_error: {body.get('message')}")

        items = (body.get("response") or {}).get("item_list") or []
        if not items:
            raise RuntimeError(f"shopee_item_not_found: {item_id}")

        item = items[0]

        # If model_id == 0, return item-level stock
        if model_id == 0:
            stock_info = (item.get("stock_info_v2") or {}).get("summary_info") or {}
            return int(stock_info.get("total_available_stock") or 0)

        # For variations, need to get model-level stock
        r2 = await self._request(
            "GET",
            "/api/v2/product/get_model_list",
            params={"item_id": item_id},
        )
        if r2.status_code != 200:
            # Fallback to item-level stock
            stock_info = (item.get("stock_info_v2") or {}).get("summary_info") or {}
            return int(stock_info.get("total_available_stock") or 0)

        body2 = r2.json() or {}
        models = (body2.get("response") or {}).get("model") or []
        for m in models:
            if int(m.get("model_id") or 0) == model_id:
                stock_info_list = (m.get("stock_info_v2") or {}).get("seller_stock") or []
                for s in stock_info_list:
                    return int(s.get("stock") or 0)

        # Model not found, return item-level
        stock_info = (item.get("stock_info_v2") or {}).get("summary_info") or {}
        return int(stock_info.get("total_available_stock") or 0)

    async def get_item_promotion(
        self, item_id: int
    ) -> dict | None:
        """Returns the active promotion (discount or flash sale) for an item,
        or None if none. Prefers shop-discount over flash-sale so the caller
        can update the discount price; falls back to flash-sale so the caller
        still surfaces the "flash sale active" SKIPPED status correctly.

        Uses /api/v2/product/get_item_promotion (matches SSH): one call, keyed
        by item_id_list, no paging through every shop discount.
        """
        try:
            r = await self._request(
                "GET",
                "/api/v2/product/get_item_promotion",
                params={"item_id_list": str(item_id)},
            )
            if r.status_code != 200:
                return None

            body = r.json() or {}
            if body.get("error"):
                return None

            # Endpoint returns `success_list` here (not `success_item_list` —
            # that key belongs to discount/add_discount_item).
            success_list = (body.get("response") or {}).get("success_list") or []
            for item in success_list:
                if int(item.get("item_id") or 0) != item_id:
                    continue
                promos = item.get("promotion") or []
                # 1) shop discount wins — that's what update_promotion_price patches
                for p in promos:
                    ptype = (p.get("promotion_type") or "").lower()
                    if ptype in ("discount promotions", "discount", "shop_discount"):
                        return {
                            "promotion_id": p.get("promotion_id"),
                            "item_id": item_id,
                            "discount_info": {"promotion_type": p.get("promotion_type")},
                        }
                # 2) flash sale fallback — caller will SKIP it
                for p in promos:
                    ptype = (p.get("promotion_type") or "").lower()
                    if "flash" in ptype:
                        return {
                            "promotion_id": p.get("promotion_id"),
                            "item_id": item_id,
                            "discount_info": {"promotion_type": p.get("promotion_type")},
                        }
            return None
        except Exception:  # noqa: BLE001
            return None

    async def update_promotion_price(
        self,
        discount_id: int,
        item_id: int,
        model_id: int,
        price: float,
        *,
        recusas: list[str] | None = None,
    ) -> bool:
        """Updates a single item/variation's discount price.

        M-333: com `recusas` (uma lista), a variação recusada dentro da
        resposta 200 também é False, e o motivo entra na lista.

        Three things had to be right for Shopee to accept the call (matches SSH):
          1. Top-level key is `item_list`, not `items`.
          2. Price is rounded to int — Shopee rejects decimals on this endpoint.
          3. For variations (model_id > 0) send ONLY `model_list`; for the
             master listing send ONLY `item_promotion_price`. Sending both at
             once returns 200 with `error == ""` but silently drops the update.
        """
        rounded = round(float(price))

        item_entry: dict[str, Any] = {
            "item_id": item_id,
            "purchase_limit": 0,
        }
        if model_id > 0:
            item_entry["model_list"] = [
                {"model_id": model_id, "model_promotion_price": rounded}
            ]
        else:
            item_entry["item_promotion_price"] = rounded

        body = {"discount_id": discount_id, "item_list": [item_entry]}
        try:
            r = await self._request(
                "POST", "/api/v2/discount/update_discount_item", json=body
            )
            if r.status_code != 200:
                return False
            resp = r.json() or {}
            # Shopee returns error="" on success; treat truthy non-empty as fail.
            err = resp.get("error")
            if err and err != "":
                return False
            return not _anotar_recusa(recusas, resp, item_id, model_id)
        except Exception:  # noqa: BLE001
            return False

    async def list_listings(
        self,
        *,
        item_status: tuple[str, ...] = ("NORMAL", "UNLIST", "BANNED"),
        page_size: int = 50,
        max_pages: int | None = None,
        ao_ler_em_revisao: Callable[[dict], Awaitable[None]] | None = None,
        update_time_from: int | None = None,
    ) -> AsyncIterator[dict]:
        """Yields one normalized listing dict per Shopee model (or per item
        when has_model=False, with variation_id="0").

        M-815 (13/12/2026), "Anúncios novos" do Atualizar: com `update_time_from` (epoch UTC),
        o `get_item_list` traz só os anúncios criados ou alterados desde então (até agora), e a
        leitura nunca é inteira (`leitura_inteira` False). Sem ele, tudo como antes.

        Three-step flow mirroring SSH:
          1. GET /api/v2/product/get_item_list   → item_ids
          2. GET /api/v2/product/get_item_base_info  → has_model / item_sku / stock
          3. for each has_model=True item: GET /api/v2/product/get_model_list → models

        Rate-limit: 500ms after each get_model_list, 1000ms between pages
        (matches SSH's getProductsWithVariations).

        M-157 (29/11/2026), só para o coletor das variações — o que sai daqui
        não muda: `leitura_inteira` diz se a leitura foi até o fim sem buraco
        (False se o `get_item_base_info` ou o `get_model_list` falhou, se o
        detalhe não devolveu algum anúncio da lista, ou se o `max_pages`
        cortou) e `itens_sem_modelos` lista os anúncios com
        variação cujos modelos não vieram (falha ou lista vazia).
        `ao_ler_em_revisao`: antes da leitura de sempre, uma passada pelos
        anúncios "em revisão" (REVIEWING, que a lista de hoje não lê) entregue
        SÓ a essa função, nunca a quem itera; erro ou demora nela não levanta
        (fica `revisao_lida=False`).
        """
        self.leitura_inteira = False
        # M-815: leu todas as páginas PEDIDAS (no "só os novos" não é a conta inteira).
        self.paginas_ate_o_fim = False
        self.revisao_lida = False
        self.itens_sem_modelos: list[dict] = []
        self._leitura_buraco = False
        if ao_ler_em_revisao is not None:
            await self._ler_em_revisao(ao_ler_em_revisao, page_size=page_size)
        cortada = False
        for status_filter in item_status:
            offset = 0
            page_idx = 0
            while True:
                if max_pages is not None and page_idx >= max_pages:
                    cortada = True
                    break
                params = {
                    "offset": offset,
                    "page_size": page_size,
                    "item_status": status_filter,
                }
                if update_time_from is not None:
                    params["update_time_from"] = int(update_time_from)
                    params["update_time_to"] = int(time.time())
                r = await self._request(
                    "GET", "/api/v2/product/get_item_list", params=params
                )
                if r.status_code != 200:
                    raise RuntimeError(
                        f"shopee_list_failed status={r.status_code} body={r.text[:200]}"
                    )
                body = r.json() or {}
                if body.get("error"):
                    raise RuntimeError(
                        f"shopee_list_error {body.get('error')}: {body.get('message')}"
                    )
                resp = body.get("response") or {}
                items = resp.get("item") or []
                if not items:
                    break
                ids = [int(it["item_id"]) for it in items if it.get("item_id")]
                async for norm in self._fetch_base_info(ids, status_filter):
                    yield norm
                if not resp.get("has_next_page"):
                    break
                offset = int(resp.get("next_offset") or (offset + len(items)))
                page_idx += 1
                await asyncio.sleep(1.0)
        self.paginas_ate_o_fim = not cortada and not self._leitura_buraco
        self.leitura_inteira = self.paginas_ate_o_fim and update_time_from is None

    async def _ler_em_revisao(
        self, ao_ler: Callable[[dict], Awaitable[None]], *, page_size: int
    ) -> None:
        """M-157: os anúncios "em revisão" (REVIEWING) só para o coletor das
        variações ("em revisão nunca sumiu"). Mesmo caminho da lista
        (get_item_list → base_info → modelos), com prazo; nunca levanta."""

        async def _passada() -> None:
            offset = 0
            for _ in range(REVISAO_MAX_PAGINAS):
                r = await self._request(
                    "GET",
                    "/api/v2/product/get_item_list",
                    params={"offset": offset, "page_size": page_size, "item_status": "REVIEWING"},
                )
                if r.status_code != 200:
                    raise RuntimeError(f"shopee_list_failed status={r.status_code}")
                body = r.json() or {}
                if body.get("error"):
                    raise RuntimeError(f"shopee_list_error {body.get('error')}")
                resp = body.get("response") or {}
                items = resp.get("item") or []
                if not items:
                    return
                ids = [int(it["item_id"]) for it in items if it.get("item_id")]
                async with aclosing(self._fetch_base_info(ids, "REVIEWING")) as lidos:
                    async for norm in lidos:
                        await ao_ler(norm)
                if not resp.get("has_next_page"):
                    return
                offset = int(resp.get("next_offset") or (offset + len(items)))
                await asyncio.sleep(1.0)
            raise RuntimeError(f"mais de {REVISAO_MAX_PAGINAS} páginas em revisão")

        try:
            await asyncio.wait_for(_passada(), timeout=REVISAO_TIMEOUT_S)
            self.revisao_lida = True
        except Exception as e:  # noqa: BLE001 — inclusive TimeoutError; nunca derruba a lista
            self._leitura_buraco = True
            logger.warning("shopee_revisao_nao_lida", err=f"{type(e).__name__}: {e}"[:200])

    async def get_listing_snapshot(self, link: ProductLink) -> dict | None:
        """Current SKU + title for the item/model this link points to
        (item_id=external_id, model_id=variation_id). Returns ``{"sku",
        "title"}`` or None when it can't be read. For a variation link we read
        model_sku off the matching model; if the model is gone we return None
        rather than guess. Used by the on-demand reconcile."""
        try:
            item_id = int(link.external_id)
        except (TypeError, ValueError):
            return None
        model_id = 0
        if link.variation_id:
            try:
                model_id = int(link.variation_id)
            except (TypeError, ValueError):
                model_id = 0
        try:
            r = await self._request(
                "GET",
                "/api/v2/product/get_item_base_info",
                params={"item_id_list": str(item_id)},
            )
        except Exception:  # noqa: BLE001
            return None
        if r.status_code != 200:
            return None
        body = r.json() or {}
        if body.get("error"):
            return None
        items = (body.get("response") or {}).get("item_list") or []
        if not items:
            return None
        it = items[0]
        title = it.get("item_name")
        if model_id and it.get("has_model"):
            try:
                models = await self._get_model_list(item_id)
            except Exception:  # noqa: BLE001
                return None
            for m in models:
                if int(m.get("model_id") or 0) == model_id:
                    model_name = (m.get("model_name") or "").strip()
                    t = f"{title} - {model_name}" if (title and model_name) else title
                    return {"sku": (m.get("model_sku") or "").strip() or None, "title": t}
            return None
        return {"sku": (it.get("item_sku") or "").strip() or None, "title": title}

    async def get_listing_price(self, link: ProductLink) -> float | None:
        """Read the current price from /api/v2/product/get_item_base_info.

        Shopee quotes one current_price entry per model under price_info.
        For an item without variations (model_id=0) the first entry is what
        we want. For a specific model_id, walk price_info looking for it.
        Returns the price in reais (Shopee stores it as int "cents").
        """
        try:
            item_id = int(link.external_id)
        except (TypeError, ValueError):
            return None
        try:
            r = await self._request(
                "GET",
                "/api/v2/product/get_item_base_info",
                params={"item_id_list": str(item_id)},
            )
        except Exception:  # noqa: BLE001
            return None
        if r.status_code != 200:
            return None
        body = r.json() or {}
        if body.get("error"):
            return None
        items = (body.get("response") or {}).get("item_list") or []
        if not items:
            return None
        price_info = items[0].get("price_info") or []

        target_model: int | None = None
        if link.variation_id:
            try:
                target_model = int(link.variation_id)
            except (TypeError, ValueError):
                target_model = None

        for pi in price_info:
            if target_model is not None:
                if int(pi.get("model_id") or 0) != target_model:
                    continue
            raw = pi.get("current_price") or pi.get("original_price")
            if raw is None:
                continue
            try:
                # Shopee quotes the price as a float in reais (e.g. 129.90).
                # _normalize_shopee_item multiplies by 100 elsewhere to store
                # as integer cents; we want the raw display value here.
                return float(raw)
            except (TypeError, ValueError):
                return None
        return None

    async def _fetch_base_info(
        self, item_ids: list[int], status_filter: str
    ) -> AsyncIterator[dict]:
        for i in range(0, len(item_ids), 50):
            chunk = item_ids[i : i + 50]
            r = await self._request(
                "GET",
                "/api/v2/product/get_item_base_info",
                params={"item_id_list": ",".join(str(x) for x in chunk)},
            )
            if r.status_code != 200:
                logger.warning(
                    "shopee_get_item_base_info_failed",
                    status=r.status_code,
                    body=r.text[:200],
                )
                self._leitura_buraco = True
                continue
            body = r.json() or {}
            if body.get("error"):
                logger.warning(
                    "shopee_get_item_base_info_error",
                    error=body.get("error"),
                    msg=body.get("message"),
                )
                self._leitura_buraco = True
                continue
            resp = body.get("response") or {}
            vieram = {
                str(it.get("item_id")) for it in resp.get("item_list") or [] if it.get("item_id")
            }
            if any(str(x) not in vieram for x in chunk):
                # Anúncio da lista que o detalhe não devolveu: sem ele a
                # leitura não é inteira (o coletor não marca "sumiu").
                self._leitura_buraco = True
            for it in resp.get("item_list") or []:
                if it.get("has_model"):
                    try:
                        models = await self._get_model_list(int(it["item_id"]))
                    except Exception as e:  # noqa: BLE001
                        logger.warning(
                            "shopee_get_model_list_failed",
                            item_id=it.get("item_id"),
                            err=str(e)[:200],
                        )
                        models = []
                        self._leitura_buraco = True
                    sem_modelos = getattr(self, "itens_sem_modelos", None)
                    if not models and sem_modelos is not None:
                        # Só o `list_listings` prepara a lista (o
                        # anuncio_lookup chama este leitor direto).
                        sem_modelos.append({**it, "_status_busca": status_filter})
                    for model in models:
                        yield _normalize_shopee_model(it, model, status_filter)
                    await asyncio.sleep(0.5)
                else:
                    yield _normalize_shopee_item(it, status_filter)

    async def _get_model_list(self, item_id: int) -> list[dict]:
        r = await self._request(
            "GET",
            "/api/v2/product/get_model_list",
            params={"item_id": item_id},
        )
        if r.status_code != 200:
            # M-157: a Shopee não respondeu — a leitura em curso não é inteira
            # (o `list_listings` zera a marca no começo; [] como sempre).
            self._leitura_buraco = True
            return []
        body = r.json() or {}
        if body.get("error"):
            self._leitura_buraco = True
            return []
        resp = body.get("response") or {}
        return resp.get("model") or []


def _shopee_status_to_listing(item_status: str | None) -> str:
    s = (item_status or "").upper()
    if s == "NORMAL":
        return "active"
    if s == "UNLIST":
        return "paused"
    if s == "BANNED":
        return "under_review"
    if s == "DELETED":
        return "closed"
    return "inactive"


def _normalize_shopee_item(it: dict, fallback_status: str) -> dict:
    """Normalize a Shopee item WITHOUT models. variation_id is "0" (string)
    so the stock/price update API can target model_id=0."""
    price_info = (it.get("price_info") or [{}])[0] if it.get("price_info") else {}
    stock_info = (it.get("stock_info_v2") or {}).get("summary_info") or {}
    raw_price = price_info.get("current_price") or price_info.get("original_price")
    price_cents: int | None = None
    if raw_price is not None:
        try:
            price_cents = int(round(float(raw_price) * 100))
        except (TypeError, ValueError):
            price_cents = None
    images = it.get("image") or {}
    img_list = images.get("image_url_list") or []
    return {
        "external_id": str(it.get("item_id") or ""),
        "variation_id": "0",
        "sku": (it.get("item_sku") or "").strip() or None,
        "title": it.get("item_name") or "",
        "description": it.get("description"),
        "price": price_cents,
        "stock": stock_info.get("total_available_stock"),
        "status": _shopee_status_to_listing(it.get("item_status") or fallback_status),
        "category": str(it.get("category_id")) if it.get("category_id") else None,
        "thumbnail_url": img_list[0] if img_list else None,
        "raw": it,
    }


def _normalize_shopee_model(it: dict, model: dict, fallback_status: str) -> dict:
    """Normalize a Shopee model (variation). One product_link per model.
    Stock comes from the model's stock_info_v2 (falls back to stock_info)."""
    price_info_list = model.get("price_info") or [{}]
    price_info = price_info_list[0] if price_info_list else {}
    raw_price = price_info.get("current_price") or price_info.get("original_price")
    price_cents: int | None = None
    if raw_price is not None:
        try:
            price_cents = int(round(float(raw_price) * 100))
        except (TypeError, ValueError):
            price_cents = None
    stock_v2 = (model.get("stock_info_v2") or {}).get("summary_info") or {}
    stock_v1 = model.get("stock_info") or {}
    stock = stock_v2.get("total_available_stock")
    if stock is None:
        stock = stock_v1.get("total_available_stock") or 0
    images = it.get("image") or {}
    img_list = images.get("image_url_list") or []
    base_title = it.get("item_name") or ""
    model_name = (model.get("model_name") or "").strip()
    title = f"{base_title} - {model_name}" if model_name else base_title
    return {
        "external_id": str(it.get("item_id") or ""),
        "variation_id": str(model.get("model_id") or "") or "0",
        "sku": (model.get("model_sku") or "").strip() or None,
        "title": title,
        "description": it.get("description"),
        "price": price_cents,
        "stock": stock,
        "status": _shopee_status_to_listing(it.get("item_status") or fallback_status),
        "category": str(it.get("category_id")) if it.get("category_id") else None,
        "thumbnail_url": img_list[0] if img_list else None,
        "raw": {"item": it, "model": model},
    }


# ---------------------------------------------------------------- helpers


# Substrings in a per-model `failed_reason` that mean the listing is in an
# operational dead state (deleted/banned/abnormal) — route those to
# REQUIRES_REVIEW so a human unlinks/fixes the anúncio instead of the sync
# retrying it forever. Anything else that failed is treated as transient.
_STOCK_REVIEW_KEYWORDS: tuple[str, ...] = (
    "ban",
    "delist",
    "removed",
    "off-shelf",
    "off_shelf",
    "abnormal",
    "delete",
    "not exist",
    "does not exist",
    "prohibit",
)


def _find_pushed_model(entries: list[dict], model_id: int | None) -> dict | None:
    """Locate the success/failure entry for the model we pushed. update_stock
    sends exactly one model per call, so when model_id is unknown we take the
    sole entry."""
    if not entries:
        return None
    if model_id is None:
        return entries[0]
    for e in entries:
        try:
            if int(e.get("model_id") or 0) == int(model_id):
                return e
        except (TypeError, ValueError):
            continue
    return None


def _stock_failure_result(reason: str, qty_before: int | None) -> SyncResult:
    """Turn a per-model `failed_reason` into a non-OK result. Deliberately never
    OK — the point is that link.stock must NOT be mirrored for a push Shopee
    rejected."""
    if any(kw in reason.lower() for kw in _STOCK_REVIEW_KEYWORDS):
        return SyncResult(
            status=SyncStatus.REQUIRES_REVIEW,
            qty_before=qty_before,
            error_code="shopee_stock_rejected",
            error_detail=reason[:500] or None,
            payload={"shopee_classification": "banned"},
        )
    return SyncResult(
        status=SyncStatus.RETRYABLE,
        qty_before=qty_before,
        error_code="shopee_stock_failed",
        error_detail=reason[:500] or None,
    )


def _classify_response(
    r: httpx.Response,
    qty_before: int | None,
    *,
    qty_after: int,
    model_id: int | None = None,
) -> SyncResult:
    """Shopee returns 200 even when the request was rejected; the JSON body
    carries `error` + `message`. B5 hinges on reading the body, not the HTTP
    code, before deciding the bucket."""
    if r.status_code in {429, 502, 503, 504}:
        return SyncResult(
            status=SyncStatus.RETRYABLE,
            qty_before=qty_before,
            error_code=f"http_{r.status_code}",
            error_detail=r.text[:500],
        )

    try:
        payload = r.json() or {}
    except ValueError:
        return SyncResult(
            status=SyncStatus.FATAL,
            qty_before=qty_before,
            error_code="shopee_invalid_json",
            error_detail=r.text[:500],
        )

    err = (payload.get("error") or "").strip()
    msg = (payload.get("message") or payload.get("msg") or "").strip()

    if not err:
        # update_stock is a *batch* endpoint (stock_list is a list of models):
        # it returns HTTP 200 with an empty top-level `error` even when the
        # model we pushed was rejected. The rejected model lands in
        # `response.failure_list` (with `failed_reason`) while accepted models
        # land in `response.success_list`. Reading only the top-level `error`
        # reported OK for a push that never applied — the orchestrator then
        # mirrored the new qty into link.stock and the panel showed "enviado N"
        # while Shopee kept the old stock (the dup-listing bug on conta mega:
        # i215.sa showed enviado=1 while Shopee held 0). Confirm the model we
        # pushed actually succeeded before declaring OK.
        resp = payload.get("response")
        if isinstance(resp, dict) and ("failure_list" in resp or "success_list" in resp):
            failed = _find_pushed_model(resp.get("failure_list") or [], model_id)
            if failed is not None:
                return _stock_failure_result(
                    (failed.get("failed_reason") or "").strip(), qty_before
                )
            if _find_pushed_model(resp.get("success_list") or [], model_id) is None:
                # Not explicitly failed, but also not confirmed applied — retry
                # instead of mirroring an unconfirmed quantity into link.stock.
                return SyncResult(
                    status=SyncStatus.RETRYABLE,
                    qty_before=qty_before,
                    error_code="shopee_stock_not_confirmed",
                    error_detail=(
                        f"model_id {model_id} absent from success_list "
                        "and failure_list"
                    ),
                )
        return SyncResult(
            status=SyncStatus.OK,
            qty_before=qty_before,
            qty_after=qty_after,
            payload={"request_id": payload.get("request_id")} if payload.get("request_id") else {},
        )

    err_lower = err.lower()
    # "product … status is abnormal" (anúncio excluído/bloqueado) e "model ID
    # not exist" são definitivos: antes caíam em "desconhecido" → RETRYABLE e
    # eram repetidos para sempre (e faziam o produto inteiro repetir a rodada).
    if err in _BANNED_CODES or any(
        kw in err_lower or kw in msg.lower()
        for kw in ("ban", "delisted", "removed", "off-shelf", "off_shelf", "abnormal", "not exist")
    ):
        return SyncResult(
            status=SyncStatus.REQUIRES_REVIEW,
            qty_before=qty_before,
            error_code=err or "shopee_banned",
            error_detail=msg[:500] if msg else None,
            payload={"shopee_classification": "banned"},
        )

    if err in _AUTH_CODES:
        return SyncResult(
            status=SyncStatus.FATAL,
            qty_before=qty_before,
            error_code=err,
            error_detail=msg[:500] if msg else None,
            payload={"shopee_classification": "auth"},
        )

    if err.startswith("error_param") or err.startswith("error_data"):
        return SyncResult(
            status=SyncStatus.FATAL,
            qty_before=qty_before,
            error_code=err,
            error_detail=msg[:500] if msg else None,
        )

    if err.startswith("error_server") or err == "error_inner":
        return SyncResult(
            status=SyncStatus.RETRYABLE,
            qty_before=qty_before,
            error_code=err,
            error_detail=msg[:500] if msg else None,
        )

    # Unknown error code — be conservative: mark RETRYABLE so we don't FATAL
    # and silently lose retries on a code we haven't classified yet.
    # Shopee also returns product.error_busi_update_stock_failed alongside a
    # per-model failure_list. Keep the top-level code/classification, but show
    # the actual rejection for the model we sent instead of "check failure_list".
    # Auth/validation/server classifications above retain their own diagnostics.
    detail = msg[:500] if msg else None
    result_payload: dict[str, Any] = {"shopee_classification": "unknown"}
    resp = payload.get("response")
    failures = resp.get("failure_list") if isinstance(resp, dict) else None
    if isinstance(failures, list):
        failed = _find_pushed_model(
            [
                entry for entry in failures
                if isinstance(entry, dict) and entry.get("model_id") is not None
            ],
            model_id,
        )
        reason = failed.get("failed_reason") if failed is not None else None
        if failed is not None and isinstance(reason, str) and reason.strip():
            detail = reason.strip()[:500]
            result_payload.update({
                "failed_model_id": failed.get("model_id"),
                "failed_reason": detail,
                "shopee_message": msg[:500],
            })
    return SyncResult(
        status=SyncStatus.RETRYABLE,
        qty_before=qty_before,
        error_code=err or "shopee_unknown_error",
        error_detail=detail,
        payload=result_payload,
    )


def _classify_price_response(
    r: httpx.Response, item_id: str, model_id: int, price: float
) -> SyncResult:
    """Classify Shopee price update response."""
    if r.status_code in {429, 502, 503, 504}:
        return SyncResult(
            status=SyncStatus.RETRYABLE,
            error_code=f"http_{r.status_code}",
            error_detail=r.text[:500],
        )
    try:
        payload = r.json() or {}
    except ValueError:
        return SyncResult(
            status=SyncStatus.FATAL,
            error_code="shopee_invalid_json",
            error_detail=r.text[:500],
        )
    err = (payload.get("error") or "").strip()
    if not err:
        return SyncResult(
            status=SyncStatus.OK,
            payload={"item_id": item_id, "model_id": model_id, "price": price},
        )
    msg = (payload.get("message") or "").strip()
    if err in _AUTH_CODES:
        return SyncResult(
            status=SyncStatus.FATAL,
            error_code=err,
            error_detail=msg[:500] if msg else None,
        )
    return SyncResult(
        status=SyncStatus.RETRYABLE,
        error_code=err or "shopee_price_error",
        error_detail=msg[:500] if msg else None,
    )


def _http_error_to_result(e: httpx.HTTPError, qty_before: int | None) -> SyncResult:
    response = getattr(e, "response", None)
    code = response.status_code if response is not None else None
    if code in {429, 502, 503, 504} or code is None:
        return SyncResult(
            status=SyncStatus.RETRYABLE,
            qty_before=qty_before,
            error_code=f"shopee_http_{code or 'network'}",
            error_detail=str(e)[:500],
        )
    return SyncResult(
        status=SyncStatus.FATAL,
        qty_before=qty_before,
        error_code=f"shopee_http_{code}",
        error_detail=str(e)[:500],
    )


# M-333 (03/12/2026): onde a Shopee põe, dentro da resposta 200 do
# update_discount_item/add_discount_item, o que recusou (pela documentação v2:
# `error_list`; aceita também `failure_list`, como no estoque) e o motivo.
_LISTAS_DE_RECUSA = ("error_list", "failure_list")
_MOTIVOS_DA_RECUSA = ("fail_message", "fail_error", "failed_reason", "message", "error")


def _numero(valor: Any) -> int | None:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _recusa_da_variacao(resp: dict, item_id: int, model_id: int) -> str | None:
    """M-333: o motivo de a Shopee ter recusado ESTA variação dentro da resposta
    200, ou None. Recusa: uma entrada de `error_list`/`failure_list` com o
    model_id dela, ou sem model_id (o anúncio inteiro) — a de outro anúncio ou de
    outro modelo não conta; ou `count` 0. Na dúvida (entrada sem item_id),
    recusada."""
    corpo = resp.get("response") if isinstance(resp.get("response"), dict) else {}
    for lista in _LISTAS_DE_RECUSA:
        for entrada in corpo.get(lista) or []:
            if not isinstance(entrada, dict):
                continue
            item = _numero(entrada.get("item_id"))
            modelo = _numero(entrada.get("model_id"))
            if item is not None and item != item_id:
                continue
            if modelo and modelo != model_id:
                continue
            motivo = next(
                (
                    str(entrada[k]).strip()
                    for k in _MOTIVOS_DA_RECUSA
                    if str(entrada.get(k) or "").strip()
                ),
                "variação recusada",
            )
            return motivo[:200]
    if "count" in corpo and _numero(corpo.get("count")) == 0:
        return "a Shopee não aplicou o preço (count 0)"
    return None


def _anotar_recusa(
    recusas: list[str] | None, resp: dict, item_id: int, model_id: int
) -> bool:
    """M-333: com `recusas` (o envio por variação pediu), True quando a variação
    foi recusada dentro do 200 — o motivo entra na lista. Sem a lista: False
    (como sempre)."""
    if recusas is None:
        return False
    motivo = _recusa_da_variacao(resp, item_id, model_id)
    if motivo is None:
        return False
    recusas.append(motivo)
    return True
