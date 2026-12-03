"""Leitor do preço VIVO na Amazon, para a Conferência de preços.

O envio da Tabela (`AmazonClient.update_price`) endereça o anúncio pelo SKU do
PRODUTO vinculado (products.sku — `push._dispatch_price_update_link`; sem ele,
o SKU do anúncio) e grava o `our_price` da oferta B2C (`purchasable_offer`, em
reais inteiros). A Amazon pode guardar esse atributo e NÃO aplicar (16/09/2026,
`services/pricing_confirmacao_amazon.py`: enviou 445, a loja seguiu a 599) — por
isso o preço que vale é o da OFERTA viva (`offers[]`, a B2C). Sem oferta
(anúncio inativo, sem estoque…), vale o `our_price` gravado, com o motivo
"sem oferta ativa".

Promoção: `discounted_price` com a agenda valendo agora → `preco_promocional`
e o motivo "em promoção"; `preco` continua sendo o preço normal (o que o envio
grava). Se a oferta viva já mostra o preço da promoção, o normal é o
`our_price` gravado.

Um anúncio por chamada (`GET /listings/2021-08-01/items/{seller}/{sku}`), em
série e com folga entre as chamadas (o teto do getListingsItem é de poucas por
segundo). 401/403 = a conta inteira sem acesso (levanta); o resto vira motivo
no anúncio.

M-324 (03/12/2026, pedido do dono): "não devemos considerar essa pendência se
o anúncio estiver ativo, porém sem estoque". Na mesma chamada vêm também o
`fulfillmentAvailability` e as `issues`. Anúncio sem BUYABLE ganha
`sem_estoque`: True só se está DISCOVERABLE, com a oferta viva (preço lido e
sem motivo), os canais de envio da RESPOSTA (não o atributo gravado) com
quantidade e somando 0, e as issues lidas, só WARNING/INFO, sem
QUALIFICATION_REQUIRED e sem nenhuma ação em `enforcements.actions`. Faltou
algum dado: False, com o que barrou em `sem_estoque_porque`.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx
import structlog

from app.models import ProductLink
from app.services.pricing.conferencia_leitores import LeituraAnuncio, dinheiro, registrar

logger = structlog.get_logger()

# O núcleo (`conferencia.py`) põe em cada vínculo o SKU do produto vinculado
# (products.sku), o mesmo que o envio usa para achar o anúncio.
ATRIBUTO_SKU_DO_PRODUTO = "sku_do_produto"

INCLUIR = "summaries,attributes,offers,fulfillmentAvailability,issues"
OFERTA_B2C = "B2C"
# `audience` da oferta B2C ("Sell on Amazon"); a B2B é a Amazon Business.
PUBLICO_B2C = "ALL"
STATUS_COMPRAVEL = "BUYABLE"
STATUS_VISIVEL = "DISCOVERABLE"
# M-324: issues que não tiram o anúncio do ar por si (a ERROR pode tirar).
SEVERIDADES_LEVES = frozenset({"WARNING", "INFO"})
CATEGORIA_QUALIFICACAO = "QUALIFICATION_REQUIRED"

HTTP_OK = 200
HTTP_NAO_ENCONTRADO = 404
HTTP_LIMITE = 429
HTTP_ERRO_SERVIDOR = 500
HTTP_ACESSO_RECUSADO = (401, 403)

# Limite de taxa (429) ou erro do servidor: espera e tenta de novo.
ESPERAS_S = (1.0, 2.0, 4.0)
# Folga entre um anúncio e outro.
INTERVALO_S = 0.2
# Anúncios seguidos sem resposta da Amazon: para de insistir na conta e marca
# o resto como "erro ao ler" (senão uma API fora do ar come o tempo do job).
FALHAS_SEGUIDAS_MAX = 5

MOTIVO_NAO_ENCONTRADO = "anúncio não encontrado"
MOTIVO_ERRO_AO_LER = "erro ao ler"
MOTIVO_LIMITE = "limite de leituras da Amazon"
MOTIVO_SEM_SKU = "vínculo sem SKU"
MOTIVO_SEM_PRECO = "anúncio sem preço"
MOTIVO_SEM_OFERTA = "sem oferta ativa"
MOTIVO_PROMOCAO = "em promoção"
MOTIVO_DESISTIU = "erro ao ler (a Amazon parou de responder)"


class AcessoRecusadoError(RuntimeError):
    """A Amazon recusou o acesso da conta inteira (token/permissão)."""


async def _esperar(segundos: float) -> None:
    await asyncio.sleep(segundos)


def sku_do_envio(link: ProductLink) -> str:
    """O SKU que o envio usa para este vínculo: o do produto, senão o do anúncio."""
    return str(
        getattr(link, ATRIBUTO_SKU_DO_PRODUTO, None) or link.external_sku or link.external_id or ""
    ).strip()


def _instante(valor: Any) -> datetime | None:
    """Data da agenda da Amazon (ISO, às vezes em {"value": ...}). Levanta
    ValueError se não der para ler."""
    if isinstance(valor, dict):
        valor = valor.get("value")
    if valor in (None, ""):
        return None
    quando = datetime.fromisoformat(str(valor).strip().replace("Z", "+00:00"))
    return quando if quando.tzinfo else quando.replace(tzinfo=UTC)


def _em_vigor(agenda: dict, agora: datetime) -> bool:
    try:
        inicio = _instante(agenda.get("start_at"))
        fim = _instante(agenda.get("end_at"))
    except (TypeError, ValueError):
        return False  # agenda ilegível: não conta como promoção
    return (inicio is None or inicio <= agora) and (fim is None or agora <= fim)


def _valor(blocos: Any, agora: datetime | None = None) -> Decimal | None:
    """O primeiro `value_with_tax` de uma lista de {"schedule": [...]}; com
    `agora`, só de agenda valendo nesse instante."""
    for bloco in blocos if isinstance(blocos, list) else []:
        agendas = bloco.get("schedule") if isinstance(bloco, dict) else None
        for agenda in agendas if isinstance(agendas, list) else []:
            if not isinstance(agenda, dict) or dinheiro(agenda.get("value_with_tax")) is None:
                continue
            if agora is None or _em_vigor(agenda, agora):
                return dinheiro(agenda.get("value_with_tax"))
    return None


def _do_marketplace(entrada: dict, chave: str, marketplace_id: str) -> bool:
    valor = entrada.get(chave)
    return not valor or not marketplace_id or valor == marketplace_id


def _oferta_b2c(oferta: dict) -> bool:
    tipo = str(oferta.get("offerType") or "").upper()
    if tipo:
        return tipo == OFERTA_B2C
    publico = oferta.get("audience")
    publico = publico.get("value") if isinstance(publico, dict) else publico
    return str(publico or PUBLICO_B2C).upper() == PUBLICO_B2C


def _preco_da_oferta(corpo: dict, marketplace_id: str) -> Decimal | None:
    """Preço da oferta B2C viva no marketplace, ou None."""
    ofertas = corpo.get("offers")
    for oferta in ofertas if isinstance(ofertas, list) else []:
        if not isinstance(oferta, dict) or not _oferta_b2c(oferta):
            continue
        if not _do_marketplace(oferta, "marketplaceId", marketplace_id):
            continue
        preco = oferta.get("price")
        valor = dinheiro(preco.get("amount")) if isinstance(preco, dict) else None
        if valor is not None:
            return valor
    return None


def _precos_do_atributo(
    corpo: dict, marketplace_id: str, agora: datetime
) -> tuple[Decimal | None, Decimal | None]:
    """(our_price gravado, promoção valendo agora) da oferta B2C no atributo
    `purchasable_offer` — o que o envio grava."""
    atributos = corpo.get("attributes")
    entradas = atributos.get("purchasable_offer") if isinstance(atributos, dict) else None
    for entrada in entradas if isinstance(entradas, list) else []:
        if not isinstance(entrada, dict) or not _do_marketplace(
            entrada, "marketplace_id", marketplace_id
        ):
            continue
        if str(entrada.get("audience") or PUBLICO_B2C).upper() != PUBLICO_B2C:
            continue
        return _valor(entrada.get("our_price")), _valor(entrada.get("discounted_price"), agora)
    return None, None


def _status(corpo: dict, marketplace_id: str) -> set[str] | None:
    """O `status` do resumo do marketplace (BUYABLE, DISCOVERABLE...), ou None."""
    resumos = corpo.get("summaries")
    for resumo in resumos if isinstance(resumos, list) else []:
        if not isinstance(resumo, dict) or not _do_marketplace(
            resumo, "marketplaceId", marketplace_id
        ):
            continue
        status = resumo.get("status")
        if isinstance(status, list):
            return {str(s).upper() for s in status}
    return None


def _ativo(corpo: dict, marketplace_id: str) -> bool | None:
    status = _status(corpo, marketplace_id)
    return None if status is None else STATUS_COMPRAVEL in status


def _estoque_nos_canais(corpo: dict) -> str | None:
    """M-324: None = os canais da resposta (`fulfillmentAvailability`, não o
    atributo gravado) têm quantidade e somam 0; senão, o que barrou."""
    canais = corpo.get("fulfillmentAvailability")
    if not isinstance(canais, list) or not canais:
        return "sem fulfillmentAvailability na resposta"
    total = 0
    for canal in canais:
        qtd = canal.get("quantity") if isinstance(canal, dict) else None
        if isinstance(qtd, bool) or not isinstance(qtd, int) or qtd < 0:
            return "canal sem quantity"
        total += qtd
    if total != 0:
        return f"quantidade {total} na Amazon"
    return None


def _problema_nas_issues(corpo: dict) -> str | None:
    """M-324: None = as issues vieram ([] = sem problema) e nenhuma pode
    tirar o anúncio do ar; senão, a que barrou."""
    issues = corpo.get("issues")
    if not isinstance(issues, list):
        return "sem issues na resposta"
    for issue in issues:
        if not isinstance(issue, dict):
            return "issue ilegível"
        codigo = str(issue.get("code") or "?")
        severidade = str(issue.get("severity") or "").upper()
        if severidade not in SEVERIDADES_LEVES:
            return f"issue {severidade or 'sem severity'} ({codigo})"
        categorias = issue.get("categories") or []
        if not isinstance(categorias, list):
            return f"issue com categories ilegível ({codigo})"
        if CATEGORIA_QUALIFICACAO in {str(c).upper() for c in categorias}:
            return f"issue {CATEGORIA_QUALIFICACAO} ({codigo})"
        aplicacao = issue.get("enforcements")
        if aplicacao is None:
            continue
        if not isinstance(aplicacao, dict):
            return f"issue com enforcements ilegível ({codigo})"
        acoes = aplicacao.get("actions")
        if acoes:
            nomes = [
                str(a.get("action") or "?") if isinstance(a, dict) else str(a)
                for a in (acoes if isinstance(acoes, list) else [acoes])
            ]
            return f"issue com ação {', '.join(nomes)} ({codigo})"
    return None


def _sem_estoque(
    corpo: dict,
    status: set[str] | None,
    oferta: Decimal | None,
    leitura: LeituraAnuncio,
) -> tuple[bool | None, str | None]:
    """M-324: (sem_estoque, o que barrou). None quando o anúncio está ativo
    (BUYABLE) ou o status não veio — aí a chave nem é gravada."""
    if status is None or leitura.ativo is not False:
        return None, None
    if STATUS_VISIVEL not in status:
        return False, f"status sem {STATUS_VISIVEL}"
    if oferta is None or leitura.preco is None or leitura.motivo:
        return False, leitura.motivo or MOTIVO_SEM_OFERTA
    barrou = _estoque_nos_canais(corpo) or _problema_nas_issues(corpo)
    if barrou is not None:
        return False, barrou
    return True, None


def leitura_do_anuncio(corpo: dict, marketplace_id: str, *, agora: datetime) -> LeituraAnuncio:
    """Preço comparável com a Tabela, a partir do anúncio lido (com o
    `sem_estoque` do M-324 quando o anúncio não está BUYABLE)."""
    oferta = _preco_da_oferta(corpo, marketplace_id)
    status = _status(corpo, marketplace_id)
    leitura = _leitura_do_preco(corpo, marketplace_id, oferta, agora=agora)
    sem_estoque, porque = _sem_estoque(corpo, status, oferta, leitura)
    if sem_estoque is None:
        return leitura
    return replace(leitura, sem_estoque=sem_estoque, sem_estoque_porque=porque)


def _leitura_do_preco(
    corpo: dict, marketplace_id: str, oferta: Decimal | None, *, agora: datetime
) -> LeituraAnuncio:
    normal, promocional = _precos_do_atributo(corpo, marketplace_id, agora)
    ativo = _ativo(corpo, marketplace_id)
    motivos: list[str] = []
    if oferta is not None:
        preco = oferta
        if promocional is not None and oferta == promocional and (normal or 0) > promocional:
            # A oferta viva já mostra a promoção: o preço normal é o gravado.
            preco = normal
    else:
        preco = normal
        motivos.append(MOTIVO_SEM_OFERTA)
    if preco is None:
        return LeituraAnuncio(preco=None, ativo=ativo, motivo=MOTIVO_SEM_PRECO)
    em_promocao = promocional is not None and promocional < preco
    if em_promocao:
        motivos.insert(0, MOTIVO_PROMOCAO)
    return LeituraAnuncio(
        preco=preco,
        preco_promocional=promocional if em_promocao else None,
        ativo=ativo,
        motivo="; ".join(motivos) or None,
    )


async def _ler_sku(cliente: Any, sku: str) -> tuple[LeituraAnuncio, bool]:
    """(leitura, a Amazon respondeu?). Levanta `AcessoRecusadoError` em 401/403."""
    caminho = f"/listings/2021-08-01/items/{cliente.seller_id}/{quote(sku, safe='')}"
    params = {"marketplaceIds": cliente.marketplace_id, "includedData": INCLUIR}
    motivo = MOTIVO_ERRO_AO_LER
    for espera in (0.0, *ESPERAS_S):
        if espera:
            await _esperar(espera)
        try:
            r = await cliente._request("GET", caminho, params=params)
        except httpx.TransportError as e:
            logger.warning("conferencia_amazon_leitura_falhou", erro=type(e).__name__)
            motivo = MOTIVO_ERRO_AO_LER
            continue
        if r.status_code in HTTP_ACESSO_RECUSADO:
            raise AcessoRecusadoError(f"a Amazon recusou o acesso da conta ({r.status_code})")
        if r.status_code == HTTP_NAO_ENCONTRADO:
            return LeituraAnuncio(preco=None, motivo=MOTIVO_NAO_ENCONTRADO), True
        if r.status_code == HTTP_LIMITE or r.status_code >= HTTP_ERRO_SERVIDOR:
            motivo = MOTIVO_LIMITE if r.status_code == HTTP_LIMITE else MOTIVO_ERRO_AO_LER
            continue
        if r.status_code != HTTP_OK:
            erro = f"{MOTIVO_ERRO_AO_LER} ({r.status_code})"
            return LeituraAnuncio(preco=None, motivo=erro), True
        try:
            corpo = r.json()
        except ValueError:
            corpo = None
        if not isinstance(corpo, dict):
            return LeituraAnuncio(preco=None, motivo=MOTIVO_ERRO_AO_LER), True
        agora = datetime.now(UTC)
        return leitura_do_anuncio(corpo, cliente.marketplace_id, agora=agora), True
    return LeituraAnuncio(preco=None, motivo=motivo), False


@registrar("amazon")
async def ler_precos_amazon(
    cliente: Any, vinculos: list[ProductLink]
) -> dict[UUID, LeituraAnuncio]:
    """Uma `LeituraAnuncio` por vínculo (chave = `ProductLink.id`)."""
    if not cliente.seller_id or not cliente.marketplace_id:
        raise AcessoRecusadoError("credencial da Amazon sem seller_id/marketplace_id")
    por_sku: dict[str, LeituraAnuncio] = {}
    saida: dict[UUID, LeituraAnuncio] = {}
    falhas_seguidas = 0
    for lk in vinculos:
        sku = sku_do_envio(lk)
        if not sku:
            saida[lk.id] = LeituraAnuncio(preco=None, motivo=MOTIVO_SEM_SKU)
            continue
        if sku not in por_sku:
            if falhas_seguidas >= FALHAS_SEGUIDAS_MAX:
                por_sku[sku] = LeituraAnuncio(preco=None, motivo=MOTIVO_DESISTIU)
            else:
                if por_sku:
                    await _esperar(INTERVALO_S)
                por_sku[sku], respondeu = await _ler_sku(cliente, sku)
                falhas_seguidas = 0 if respondeu else falhas_seguidas + 1
        saida[lk.id] = por_sku[sku]
    return saida
