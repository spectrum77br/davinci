"""Envios Melhor Envio → Amazon: avisar que o pedido saiu (14/12/2026).

Quando a etiqueta era comprada no Bling, a integração Amazon do Bling confirmava o envio sozinha
(com a transportadora "MelhorEnvio", que o job `amazon_transportadora` troca por "Correios"). Com a
etiqueta comprada pelo DaVinci, o Bling não fica sabendo: quem avisa a Amazon é o DaVinci, com o
rastreio dos Correios, a transportadora "Correios" e o serviço SEDEX (Eduardo, 14/12: "1").

O aviso é o `confirmShipment` da SP-API v0 (o mesmo POST que o job de 16/11 usa), com os cuidados:

* o pedido da Amazon é relido antes: tem de ser o mesmo pedido, MFN, sem Easy Ship (a Amazon
  coleta o Easy Ship e não aceita esse aviso) e ainda "Unshipped"/"PartiallyShipped". Já
  "Shipped" → nada é mandado (alguém já avisou); cancelado ou pendente → nada;
* os itens vão como a Amazon devolve (`getOrderItems`): a quantidade que falta enviar de cada
  um; item sem id ou quantidade, ou 2ª página → nada;
* só rastreio dos Correios (2 letras + 9 dígitos + "BR");
* 429 espera e tenta de novo (2 s, 4 s); qualquer outra recusa volta como mensagem, sem exceção.

Quem chama (o roteador) decide SE pode avisar: só no servidor, fora do sandbox e com o interruptor
`MELHOR_ENVIO_AVISAR_AMAZON` ligado (`liberado`).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import structlog

from app.config import get_settings
from app.services.amazon_transportadora import MARKETPLACE_BR, RASTREIO_CORREIOS, TRANSPORTADORA

logger = structlog.get_logger()

SERVICO = "SEDEX"
PEDIDO_AMAZON = re.compile(r"^\d{3}-\d{7}-\d{7}$")
TENTATIVAS_429 = 2
ESPERA_429_S = 2.0

Dormir = Callable[[float], Awaitable[Any]]

# Resultados (gravados no histórico do envio pela mensagem).
AVISADO = "avisado"
JA_ENVIADO = "ja_enviado"


@dataclass(frozen=True)
class Aviso:
    codigo: str
    mensagem: str

    @property
    def ok(self) -> bool:
        return self.codigo == AVISADO


def liberado() -> tuple[bool, str | None]:
    """Se o DaVinci pode avisar a Amazon agora; senão, a frase do porquê (a tela mostra)."""
    s = get_settings()
    if not s.melhor_envio_avisar_amazon:
        return False, "Aviso à Amazon desligado no DaVinci: avise pela Upseller (Programar Envio)."
    if s.melhor_envio_sandbox:
        return False, "Envio de teste (sandbox): a Amazon não é avisada."
    if not s.is_prod:
        return False, "Só o servidor do DaVinci avisa a Amazon."
    return True, None


def corpo_aviso(rastreio: str, enviado_em: datetime, itens: list[dict]) -> dict:
    return {
        "marketplaceId": MARKETPLACE_BR,
        "packageDetail": {
            "packageReferenceId": "1",
            "carrierCode": TRANSPORTADORA,
            "carrierName": TRANSPORTADORA,
            "shippingMethod": SERVICO,
            "trackingNumber": rastreio,
            "shipDate": enviado_em.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "orderItems": itens,
        },
    }


def _corpo(resp: httpx.Response) -> dict:
    try:
        corpo = resp.json()
    except ValueError:
        return {}
    return corpo if isinstance(corpo, dict) else {}


def _recusa(resp: httpx.Response) -> str:
    erros = _corpo(resp).get("errors")
    if isinstance(erros, list) and erros and isinstance(erros[0], dict):
        texto = erros[0].get("message") or erros[0].get("code")
        if texto:
            return str(texto)[:200]
    return (resp.text or "")[:200] or "sem mensagem"


async def _chamar(
    client: Any, metodo: str, caminho: str, dormir: Dormir, *, json: Any = None
) -> httpx.Response:
    r: httpx.Response | None = None
    for tentativa in range(TENTATIVAS_429 + 1):
        r = await client._request(metodo, caminho, json=json)
        if r.status_code != 429 or tentativa == TENTATIVAS_429:
            return r
        await dormir(ESPERA_429_S * (tentativa + 1))
    assert r is not None
    return r


def itens_a_enviar(payload: Any) -> list[dict] | None:
    """`[{"orderItemId", "quantity"}]` com o que falta enviar de cada item (getOrderItems).
    None = não dá para ter certeza (2ª página, item sem id ou quantidade)."""
    payload = payload if isinstance(payload, dict) else {}
    if payload.get("NextToken"):
        return None
    itens: list[dict] = []
    for it in payload.get("OrderItems") or []:
        if not isinstance(it, dict) or not it.get("OrderItemId"):
            return None
        try:
            pedida = int(it.get("QuantityOrdered"))
            enviada = int(it.get("QuantityShipped") or 0)
        except (TypeError, ValueError):
            return None
        if pedida - enviada > 0:
            itens.append({"orderItemId": str(it["OrderItemId"]), "quantity": pedida - enviada})
    return itens or None


async def avisar(
    client: Any,
    pedido: str,
    rastreio: str,
    enviado_em: datetime,
    *,
    dormir: Dormir = asyncio.sleep,
) -> Aviso:
    """Confirma o envio do `pedido` na Amazon com o `rastreio` dos Correios. Nunca levanta: o
    que der errado volta como Aviso com a frase para a tela."""
    rastreio = (rastreio or "").strip().upper()
    if not PEDIDO_AMAZON.match(pedido or ""):
        return Aviso("pedido_invalido", f"“{pedido}” não é um número de pedido da Amazon.")
    if not RASTREIO_CORREIOS.fullmatch(rastreio):
        return Aviso("rastreio_invalido", f"“{rastreio}” não é um rastreio dos Correios.")
    try:
        r = await _chamar(client, "GET", f"/orders/v0/orders/{pedido}", dormir)
        if r.status_code != 200:
            return Aviso("leitura_falhou", f"A Amazon não devolveu o pedido ({r.status_code}).")
        dados = _corpo(r).get("payload")
        dados = dados if isinstance(dados, dict) else {}
        if str(dados.get("AmazonOrderId") or "") != pedido:
            return Aviso("pedido_trocado", "A Amazon devolveu outro pedido: nada foi mandado.")
        if str(dados.get("FulfillmentChannel") or "").upper() != "MFN":
            return Aviso("nao_mfn", "Pedido enviado pela própria Amazon: nada a avisar.")
        if dados.get("EasyShipShipmentStatus"):
            return Aviso("easy_ship", "Pedido Easy Ship (a Amazon coleta): nada foi mandado.")
        situacao = str(dados.get("OrderStatus") or "")
        if situacao == "Shipped":
            return Aviso(JA_ENVIADO, "A Amazon já mostra o pedido como enviado: nada foi mandado.")
        if situacao not in ("Unshipped", "PartiallyShipped"):
            return Aviso(
                "situacao", f"O pedido está “{situacao or '?'}” na Amazon: nada foi mandado."
            )
        r = await _chamar(client, "GET", f"/orders/v0/orders/{pedido}/orderItems", dormir)
        if r.status_code != 200:
            return Aviso("itens_falhou", f"A Amazon não devolveu os itens ({r.status_code}).")
        itens = itens_a_enviar(_corpo(r).get("payload"))
        if not itens:
            return Aviso("sem_itens", "Não deu para ler os itens do pedido: nada foi mandado.")
        r = await _chamar(
            client,
            "POST",
            f"/orders/v0/orders/{pedido}/shipmentConfirmation",
            dormir,
            json=corpo_aviso(rastreio, enviado_em, itens),
        )
    except Exception as exc:  # noqa: BLE001 — a etiqueta já está paga: o aviso nunca derruba a tela
        logger.warning("melhor_envio_amazon_falhou", pedido=pedido, err=str(exc)[:300])
        return Aviso("erro", f"Falha ao falar com a Amazon: {type(exc).__name__}.")
    if r.status_code // 100 != 2:
        logger.warning(
            "melhor_envio_amazon_recusou", pedido=pedido, http=r.status_code, corpo=r.text[:300]
        )
        return Aviso("recusado", f"A Amazon recusou o aviso ({r.status_code}): {_recusa(r)}")
    logger.info("melhor_envio_amazon_avisada", pedido=pedido, rastreio=rastreio)
    return Aviso(AVISADO, f"Amazon avisada: Correios, {SERVICO}, {rastreio}.")
