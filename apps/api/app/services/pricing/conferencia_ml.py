"""Leitor do preço VIVO no Mercado Livre, para a Conferência de preços.

O envio da Tabela (`MercadoLivreClient.update_price`) grava o preço em reais
inteiros no anúncio sem variação, ou o MESMO preço em TODAS as variações do
anúncio que tem variação. Então o preço comparável é o da variação do vínculo
(`link.variation_id`) — ou o do anúncio, quando o vínculo não tem variação ou
a variação não existe mais (o envio grava em todas as que existem).

Promoção: com `original_price` acima de `price`, o ML está mostrando o preço
promocional; o preço que o envio gravou é o original. Aí `preco` é o
`original_price` e `preco_promocional` é o que o comprador paga.

Anúncio em que o envio NÃO grava (pula sem PUT) não confere: o preço dele
fica congelado e o (!) nunca sumiria. São os mesmos casos do `update_price`:
encerrado (`closed`), removido por moderação (`under_review` com `forbidden`
no `sub_status`) e de outro tipo que o da coluna (`_conferir_tipo_ml`: o
anúncio virou premium e o vínculo/a coluna é clássico, ou o contrário).

Leitura em lote, de 20 em 20 anúncios (`GET /items?ids=...`, pelo
`MercadoLivreClient.ler_lote_de_itens`, como o `itens`). 401/403 no lote = a
conta inteira sem acesso (levanta); qualquer outra falha do lote vira "erro ao
ler" só nos anúncios daquele lote.

11/12/2026: o ML está desativando a leitura em bloco para o app — responde, de
forma intermitente, 403 "ResourceDeprecated" ("Resource deprecated - client no
longer allowed to consume this resource"). Não é a conta sem acesso (eram 786
células com "o Mercado Livre recusou o acesso da conta (403)", com as contas
liberadas): o cliente lê os anúncios daquele lote UM A UM (`GET /items/{id}`)
e devolve no mesmo formato. No um a um, 404 = "anúncio não encontrado"; o
anúncio que o ML não respondeu (recusa só nele, 429/5xx, rede) = "erro ao ler"
só nele; TODOS os do lote recusados (401/403) = a conta sem acesso (levanta) —
a não ser que a conta já tenha respondido num lote anterior desta mesma
leitura: aí a recusa é só daqueles anúncios ("erro ao ler"). O último lote
pode ter 1 anúncio só, e a recusa dele derrubava a conta inteira, com os
anúncios já lidos (o lote de 20 recusado inteiro no começo continua sendo a
conta).

M-324 (03/12/2026): anúncio fora de `active` ganha `sem_estoque` — True só
pausado (`paused`) com o `sub_status` exatamente ["out_of_stock"] (o pausado
por falta de estoque, o mesmo molde do envio de estoque em
`marketplaces/ml.py`); qualquer outro caso, False. Ativo ou sem status: sem a
chave.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from typing import Any
from uuid import UUID

import httpx
import structlog

from app.models import ProductLink
from app.services.marketplaces.ml import _conferir_tipo_ml
from app.services.pricing.conferencia_leitores import LeituraAnuncio, dinheiro, registrar

logger = structlog.get_logger()

# O multiget do ML aceita no máximo 20 ids por chamada.
LOTE = 20
# Só o que a conferência usa (o anúncio inteiro é bem maior).
CAMPOS = "id,price,original_price,status,sub_status,listing_type_id,variations"
STATUS_ATIVO = "active"
# Estados em que o envio (`MercadoLivreClient.update_price`) pula sem gravar.
STATUS_ENCERRADO = "closed"
STATUS_EM_REVISAO = "under_review"
SUB_STATUS_MODERADO = "forbidden"
# M-324: pausado pelo ML por falta de estoque.
STATUS_PAUSADO = "paused"
SUB_STATUS_SEM_ESTOQUE = "out_of_stock"
HTTP_OK = 200
# Recusa de acesso da conta inteira (o 401 já passou pela renovação do token).
HTTP_ACESSO_RECUSADO = (401, 403)
HTTP_PROIBIDO = 403

MOTIVO_NAO_ENCONTRADO = "anúncio não encontrado"
MOTIVO_ERRO_AO_LER = "erro ao ler"
MOTIVO_SEM_PRECO = "anúncio sem preço"
MOTIVO_PROMOCAO = "em promoção"
MOTIVO_VARIACAO_SUMIU = "variação não encontrada; lido o preço do anúncio"
MOTIVO_ENCERRADO = "anúncio encerrado — o envio pula"
MOTIVO_MODERADO = "removido por moderação — o envio pula"


class AcessoRecusadoError(RuntimeError):
    """O ML recusou o acesso da conta inteira (token/permissão)."""


def _sub_status(item: dict[str, Any]) -> set[str]:
    """O `sub_status` do anúncio (uma lista no ML; texto solto também serve)."""
    bruto = item.get("sub_status") or []
    if isinstance(bruto, str):
        bruto = [bruto]
    if not isinstance(bruto, list):
        return set()
    return {str(s).strip().lower() for s in bruto if s}


def _sem_estoque(item: dict[str, Any]) -> tuple[bool | None, str | None]:
    """M-324: (sem_estoque, o que barrou). None = ativo ou sem status."""
    status = str(item.get("status") or "").strip().lower()
    if not status or status == STATUS_ATIVO:
        return None, None
    sub = _sub_status(item)
    if status == STATUS_PAUSADO and sub == {SUB_STATUS_SEM_ESTOQUE}:
        return True, None
    return False, f"status {status}, sub_status {', '.join(sorted(sub)) or 'vazio'}"


def leitura_do_item(
    item: dict[str, Any], variation_id: str | None, *, tipo_do_vinculo: str | None = None
) -> LeituraAnuncio:
    """Preço comparável com a Tabela de UM vínculo, a partir do anúncio lido
    (com o `sem_estoque` do M-324 quando o anúncio não está `active`).

    `tipo_do_vinculo` é o `listing_type` gravado no vínculo: o resolvedor do
    envio só põe na célula o vínculo do tipo da conta, então é o tipo que o
    envio confere no anúncio vivo (`tipo_esperado` do `update_price`)."""
    leitura = _leitura_do_preco(item, variation_id, tipo_do_vinculo=tipo_do_vinculo)
    sem_estoque, porque = _sem_estoque(item)
    if sem_estoque is None:
        return leitura
    return replace(leitura, sem_estoque=sem_estoque, sem_estoque_porque=porque)


def _leitura_do_preco(
    item: dict[str, Any], variation_id: str | None, *, tipo_do_vinculo: str | None
) -> LeituraAnuncio:
    status = str(item.get("status") or "").strip().lower()
    ativo = (status == STATUS_ATIVO) if status else None
    # O envio pula sem gravar: o preço daqui ficou congelado.
    if status == STATUS_ENCERRADO:
        return LeituraAnuncio(preco=None, ativo=False, motivo=MOTIVO_ENCERRADO)
    if status == STATUS_EM_REVISAO and SUB_STATUS_MODERADO in _sub_status(item):
        return LeituraAnuncio(preco=None, ativo=ativo, motivo=MOTIVO_MODERADO)
    outro_tipo = _conferir_tipo_ml(str(item.get("id") or ""), item, tipo_do_vinculo)
    if outro_tipo is not None:
        return LeituraAnuncio(preco=None, ativo=ativo, motivo=outro_tipo.error_detail)
    motivos: list[str] = []
    preco_vivo = dinheiro(item.get("price"))
    if variation_id:
        variacao = next(
            (
                v
                for v in item.get("variations") or []
                if isinstance(v, dict) and str(v.get("id")) == str(variation_id)
            ),
            None,
        )
        if variacao is None:
            motivos.append(MOTIVO_VARIACAO_SUMIU)
        elif dinheiro(variacao.get("price")) is not None:
            preco_vivo = dinheiro(variacao.get("price"))
    if preco_vivo is None:
        return LeituraAnuncio(preco=None, ativo=ativo, motivo=MOTIVO_SEM_PRECO)
    original = dinheiro(item.get("original_price"))
    if original is not None and original > preco_vivo:
        return LeituraAnuncio(
            preco=original,
            preco_promocional=preco_vivo,
            ativo=ativo,
            motivo="; ".join([MOTIVO_PROMOCAO, *motivos]),
        )
    return LeituraAnuncio(preco=preco_vivo, ativo=ativo, motivo="; ".join(motivos) or None)


async def _ler_lote(
    cliente: Any, ids: list[str], *, conta_respondeu: bool = False
) -> tuple[dict[str, dict], frozenset[str]] | None:
    """({id: anúncio} dos que o ML devolveu com 200 no lote, ids que a leitura
    um a um não conseguiu ler); None = o lote inteiro falhou (rede, 429/5xx
    depois das tentativas do cliente, corpo inválido). Levanta
    `AcessoRecusadoError` em 401/403 — o do bloco que NÃO é "ResourceDeprecated"
    ou o de todos os anúncios do lote no um a um. Este último, com a conta
    que já respondeu nesta leitura (`conta_respondeu`), é só daqueles
    anúncios: todos voltam em "sem ler"."""
    try:
        # O mesmo caminho do `MercadoLivreClient.itens` (renova o token no 401,
        # insiste no 429/5xx e, com o bloco desativado, lê um a um).
        lote = await cliente.ler_lote_de_itens(ids, {"attributes": CAMPOS})
    except httpx.TransportError as e:
        logger.warning("conferencia_ml_lote_falhou", erro=type(e).__name__, ids=len(ids))
        return None
    r = lote.resposta
    # Só o 403: o 401 que voltou depois da renovação do token é a conta (12/12/2026).
    if r.status_code == HTTP_PROIBIDO and lote.um_a_um and conta_respondeu:
        logger.warning("conferencia_ml_lote_recusado_um_a_um", status=r.status_code, ids=len(ids))
        return {}, frozenset(ids)
    if r.status_code in HTTP_ACESSO_RECUSADO:
        raise AcessoRecusadoError(f"o Mercado Livre recusou o acesso da conta ({r.status_code})")
    if r.status_code != HTTP_OK:
        logger.warning("conferencia_ml_lote_falhou", status=r.status_code, ids=len(ids))
        return None
    try:
        corpo = r.json()
    except ValueError:
        logger.warning("conferencia_ml_lote_falhou", erro="json", ids=len(ids))
        return None
    achados: dict[str, dict] = {}
    for entrada in corpo if isinstance(corpo, list) else []:
        if not isinstance(entrada, dict) or entrada.get("code") != HTTP_OK:
            continue
        body = entrada.get("body")
        if isinstance(body, dict) and body.get("id"):
            achados[str(body["id"]).strip()] = body
    return achados, lote.sem_ler


@registrar("ml")
async def ler_precos_ml(cliente: Any, vinculos: list[ProductLink]) -> dict[UUID, LeituraAnuncio]:
    """Uma `LeituraAnuncio` por vínculo (chave = `ProductLink.id`)."""
    por_anuncio: dict[str, list[ProductLink]] = defaultdict(list)
    for lk in vinculos:
        por_anuncio[str(lk.external_id or "").strip()].append(lk)
    sem_id = por_anuncio.pop("", [])
    saida: dict[UUID, LeituraAnuncio] = {
        lk.id: LeituraAnuncio(preco=None, motivo=MOTIVO_NAO_ENCONTRADO) for lk in sem_id
    }
    ids = list(por_anuncio)
    # Algum anúncio desta conta já voltou 200 ou 404 nesta leitura: a conta tem acesso.
    conta_respondeu = False
    # O lote anterior voltou inteiro sem ler (recusado no um a um). Dois seguidos
    # recusados inteiros = a conta perdeu o acesso no meio da leitura (12/12/2026):
    # levanta, em vez de seguir chamando o resto anúncio por anúncio.
    perdido_antes = False
    for inicio in range(0, len(ids), LOTE):
        lote = ids[inicio : inicio + LOTE]
        lido = await _ler_lote(cliente, lote, conta_respondeu=conta_respondeu and not perdido_antes)
        achados, sem_ler = lido if lido is not None else ({}, frozenset())
        if lido is not None and any(i not in sem_ler for i in lote):
            conta_respondeu = True
        perdido_antes = lido is not None and not achados and set(lote) <= sem_ler
        for item_id in lote:
            for lk in por_anuncio[item_id]:
                if lido is None or item_id in sem_ler:
                    saida[lk.id] = LeituraAnuncio(preco=None, motivo=MOTIVO_ERRO_AO_LER)
                elif item_id not in achados:
                    saida[lk.id] = LeituraAnuncio(preco=None, motivo=MOTIVO_NAO_ENCONTRADO)
                else:
                    saida[lk.id] = leitura_do_item(
                        achados[item_id], lk.variation_id, tipo_do_vinculo=lk.listing_type
                    )
    return saida
