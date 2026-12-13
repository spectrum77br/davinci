"""Auto-link orchestrator (Fase 3 scope).

For each user's Bling integration, scan products imported from Bling and ensure
there is a `product_links` row with platform=bling pointing to the same Bling
product (self-link). The Bling integration links every product to its origin
channel inside Bling and keeps the `store_id` derivation (integration -> store)
consistent with how Fase 4 will materialize ML/Shopee/Amazon links.

Non-Bling integrations are recorded in `details` as `no_adapter_yet` so the
job log is honest about what was skipped. Fase 4 fills those adapters.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import and_, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    ProductLink,
)
from app.security.cipher import decrypt_json, encrypt_json
from app.services import vinculo_saude
from app.services.anuncios_inativos import chaves_excluidas
from app.services.anuncios_lixeira import lixeira_da_conta, sem_os_da_lixeira
from app.services.anuncios_variacoes import (
    ColetorVariacoes,
    coletor_de_leitura,
    leitura_inteira,
)
from app.services.job_details import append_job_detail
from app.services.marketplaces.amazon import AmazonClient
from app.services.marketplaces.magalu import MagaluClient
from app.services.marketplaces.ml import MercadoLivreClient
from app.services.marketplaces.shopee import ShopeeClient
from app.services.marketplaces.temu import TemuClient
from app.services.marketplaces.tiktok import TikTokClient, _tiktok_status_to_listing
from app.services.vinculo_manual import (
    chaves_desfeitas,
    codigos_fora_do_automatico,
    eh_manual,
    sem_os_excluidos,
)
from app.services.vinculo_sem_tag import anuncio_ativo, indice_sem_tag

logger = structlog.get_logger()

# Hard wall-clock cap on a single TikTok search page. The TikTokClient already
# carries an httpx connect+read timeout, but httpx's read timeout resets on each
# byte received, so a trickling/wedged response can outlive it. asyncio.wait_for
# is a true elapsed-time bound: if one page doesn't come back in time we log,
# stop this account, and let the other integrations keep linking (the old code
# only checked the 2-min TIMEOUT_SECONDS *between* pages, so a single hung
# search_products call blocked TikTok linking indefinitely). Module-level so
# tests can shrink it.
TIKTOK_PAGE_TIMEOUT_SECONDS = 45.0

# Fan-out das integrações: em vez de processar as ~17 contas em série (uma conta
# lenta segurava as outras 16), roda até AUTOLINK_CONCURRENCY em paralelo, cada
# uma na sua própria AsyncSession. Cabe folgado no pool de 30 do processo
# (1 sessão principal + AUTOLINK_CONCURRENCY sub-sessões).
AUTOLINK_CONCURRENCY = 4

# "Nunca abandona a conta": cada integração é retentada até AUTOLINK_MAX_TRIES
# vezes dentro do run, com backoff entre as tentativas. Esgotou e ainda falha →
# marcada PENDENTE (visível no summary/log do job), sem derrubar as outras.
AUTOLINK_MAX_TRIES = 3
# Espera (s) ANTES da 2ª e 3ª tentativas. Módulo-level p/ os testes zerarem.
AUTOLINK_BACKOFF_SECONDS = [2.0, 5.0]

# Plataformas com adapter direto de auto-link. As demais (ex.: Carrefour) caem
# no cron de listings e são contadas como `skipped`. Temu entra em 24/11/2026
# (loja local BR): lê os SKUs ao vivo e vincula por outSkuSn — o vínculo é
# (goodsId, skuId). Vincular NÃO envia estoque (isso tem trava própria).
_ADAPTED_PLATFORMS = {
    IntegrationPlatform.BLING,
    IntegrationPlatform.TIKTOK,
    IntegrationPlatform.ML,
    IntegrationPlatform.SHOPEE,
    IntegrationPlatform.AMAZON,
    IntegrationPlatform.MAGALU,
    IntegrationPlatform.TEMU,
}


# M-157 (29/11/2026): quem está lendo (para a `listing_leituras`): o Vincular,
# a varredura das 10h, o Atualizar ou o Atualizar por conta. Variável de
# contexto (e não parâmetro) para não mudar a assinatura do `_link_with_retry`
# / `_link_dispatch`; o `vincular_contas` põe antes do gather (cada tarefa
# herda a cópia).
ORIGEM_LEITURA: ContextVar[str] = ContextVar("origem_leitura", default="vincular")
# Chave interna dos stats com o resumo da leitura (`ColetorVariacoes.resumo`).
CHAVE_LEITURA = "_leitura"
# M-815 (13/12/2026), "Anúncios novos" do Atualizar: ler só o que foi criado ou mudou na loja
# desde esta hora (a última leitura da conta). Só a Shopee (update_time_from) e o TikTok
# (update_time_ge) deixam; nas outras lojas a leitura é a da conta inteira. A leitura parcial
# fecha SEMPRE como incompleta (não marca "sumiu da loja"). None = leitura de sempre.
LER_DESDE: ContextVar[datetime | None] = ContextVar("ler_desde", default=None)
# "Anúncios novos" em QUALQUER loja (mesmo quando lê a conta inteira: ML, Amazon, as outras e a
# conta sem marco): a leitura fecha sempre "incompleta" com o motivo da leitura parcial.
LEITURA_SO_NOVOS: ContextVar[bool] = ContextVar("leitura_so_novos", default=False)
PLATAFORMAS_LEITURA_PARCIAL = frozenset({IntegrationPlatform.SHOPEE, IntegrationPlatform.TIKTOK})


def _now() -> datetime:
    return datetime.now(UTC)


def _loop_now() -> float:
    return time.monotonic()


async def _heartbeat(session: AsyncSession, job_id: UUID) -> None:
    """Liveness only: bumps `last_heartbeat_at` via atomic SQL so
    background_jobs_gc não marca o job como órfão durante um scan longo. Não
    toca em `processed` (contabilizado por integração em `_bump_processed`),
    então é seguro chamar de sub-sessões concorrentes."""
    await session.execute(
        update(BackgroundJob)
        .where(BackgroundJob.id == job_id)
        .values(last_heartbeat_at=_now())
    )
    await session.commit()


async def _bump_processed(session: AsyncSession, job_id: UUID, n: int) -> None:
    """Incremento RELATIVO e atômico de `processed` (+ heartbeat). Relativo
    porque N integrações commitam em paralelo em sessões distintas — um
    `SET processed = :abs` perderia updates (padrão do SyncOrchestrator)."""
    if n <= 0:
        return
    await session.execute(
        update(BackgroundJob)
        .where(BackgroundJob.id == job_id)
        .values(
            processed=func.coalesce(BackgroundJob.processed, 0) + n,
            last_heartbeat_at=_now(),
        )
    )
    await session.commit()


async def _append_detail(
    session: AsyncSession, job_id: UUID, entry: dict[str, Any]
) -> None:
    # Off the hot job row: one INSERT into background_job_details instead of
    # rewriting the JSONB array. Called once per integration (low volume), so
    # the commit here is cheap and keeps the per-integration progress visible.
    await append_job_detail(session, job_id, entry)
    await session.commit()


def _norm_sku(raw: str | None) -> str:
    """Canonical SKU for matching: trim + lower + colapsa espaços internos.
    Usada nos DOIS lados do match (products.sku e seller_sku do marketplace);
    sufixos/acentos ficam intactos de propósito — remoção silenciosa criaria
    matches falsos."""
    return " ".join((raw or "").split()).lower()


def _magalu_sku_key(raw: str | None) -> str:
    """Codifica o SKU do catálogo como a Magalu: ponto e '+' viram hífen.

    A transformação inversa perde a diferença entre tamanho e componente de
    kit. O índice resolve pelo SKU codificado e rejeita qualquer colisão.
    """
    return _norm_sku(raw).replace(".", "-").replace("+", "-")


class _SkuIndex:
    """products.sku → Product, com colisão explícita em vez de sobrescrita.

    O dict[str, Product] antigo deixava o ÚLTIMO produto do loop vencer quando
    dois produtos compartilham SKU (cadastro duplicado no Bling) — o listing
    linkava num dos gêmeos ao acaso e o outro ficava 'sem anúncio' na tela.
    Aqui SKU ambíguo não linka: conta em `sku_ambiguo` e aparece no detail.
    """

    def __init__(
        self,
        products: list[Product],
        *,
        normalize: Callable[[str | None], str] = _norm_sku,
    ):
        self._normalize = normalize
        self._by_sku: dict[str, list[Product]] = {}
        for p in products:
            key = self._normalize(p.sku)
            if key:
                self._by_sku.setdefault(key, []).append(p)
        self.ambiguous_hits: dict[str, int] = {}

    def resolve(self, sku: str | None) -> tuple[Product | None, str]:
        """→ (product, motivo) com motivo ∈ {'match', 'not_found', 'ambiguo'}."""
        key = self._normalize(sku)
        candidates = self._by_sku.get(key)
        if not candidates:
            return None, "not_found"
        if len(candidates) > 1:
            self.ambiguous_hits[key] = self.ambiguous_hits.get(key, 0) + 1
            return None, "ambiguo"
        return candidates[0], "match"

    @property
    def ambiguous_count(self) -> int:
        return sum(self.ambiguous_hits.values())

    def ambiguous_sample(self, limit: int = 5) -> list[str]:
        return sorted(self.ambiguous_hits)[:limit]


# Amostras do resultado por conta (Vincular, 17/11/2026): o que foi movido ou
# criado e os SKUs de anúncio sem produto no DaVinci. Com teto, porque o
# detalhe de cada conta vai para background_job_details (que já é grande).
_MAX_MUDANCAS = 50
_MAX_SKUS_SEM_PRODUTO = 20


class _Amostras:
    """Até 50 vínculos movidos/criados e até 20 SKUs sem produto de UMA conta."""

    def __init__(self, conta: str | None):
        self.conta = conta
        self.mudancas: list[dict[str, Any]] = []
        self.skus_sem_produto: list[str] = []

    def mudanca(
        self,
        acao: str,
        *,
        anuncio: str | None,
        variacao: str | None,
        sku_anuncio: str | None,
        de: str | None,
        para: str | None,
        regra: str | None = None,
    ) -> None:
        if len(self.mudancas) < _MAX_MUDANCAS:
            item = {
                "acao": acao,
                "conta": self.conta,
                "anuncio": anuncio,
                "variacao": variacao,
                "sku_anuncio": sku_anuncio,
                "de": de,
                "para": para,
            }
            if regra:
                # M-814: o vínculo criado pela regra nova (código sem a tag).
                item["regra"] = regra
            self.mudancas.append(item)

    def sem_produto(self, sku: str | None) -> None:
        sku = (sku or "").strip()
        if (
            sku
            and sku not in self.skus_sem_produto
            and len(self.skus_sem_produto) < _MAX_SKUS_SEM_PRODUTO
        ):
            self.skus_sem_produto.append(sku)


def _morto_pelo_status(platform: IntegrationPlatform, status: str | None) -> bool:
    """O marketplace já dá o anúncio como morto (ML encerrado; TikTok excluído,
    congelado ou desativado)? Esse anúncio NÃO ganha vínculo novo: foi assim
    que 3.108 vínculos TikTok mortos foram recriados em 14/11/2026, depois de
    apagados. O vínculo que já existe continua sendo marcado morto."""
    return bool(_MORTO_POR_STATUS.get(platform, {}).get((status or "").strip()))


def _stats(
    *,
    created: int = 0,
    already: int = 0,
    not_found: int = 0,
    sku_vazio: int = 0,
    repointed: int = 0,
    sku_index: _SkuIndex | None = None,
    error: str | None = None,
    sku_atualizados: int = 0,
    mortos_nao_criados: int = 0,
    amostras: _Amostras | None = None,
    manual_mantido: int = 0,
    desfeito_a_mao: int = 0,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "created": created,
        "already_present": already,
        "not_found": not_found,
        "sku_vazio": sku_vazio,
        "sku_ambiguo": 0,
        "repointed": repointed,
        "error": error,
        # Vínculo que ficou no mesmo produto mas guardava o SKU velho do anúncio
        # (o movido conta em `repointed`, não aqui).
        "sku_atualizados": sku_atualizados,
        "mortos_nao_criados": mortos_nao_criados,
        # M-158: vínculo manual que o SKU da loja levaria a outro produto (fica onde
        # está) e chave desfeita à mão que o SKU religaria (não é recriada).
        "manual_mantido": manual_mantido,
        "desfeito_a_mao": desfeito_a_mao,
        "mudancas": list(amostras.mudancas) if amostras else [],
        "skus_sem_produto": list(amostras.skus_sem_produto) if amostras else [],
    }
    if sku_index is not None and sku_index.ambiguous_count:
        out["sku_ambiguo"] = sku_index.ambiguous_count
        out["sku_ambiguo_sample"] = sku_index.ambiguous_sample()
    return out


async def _link_bling_integration(
    session: AsyncSession,
    job_id: UUID,
    integ: Integration,
) -> dict[str, Any]:
    """Returns o dict de stats consumido por `_run_one`."""
    products = (
        await session.execute(
            select(Product).where(Product.bling_product_id.is_not(None))
        )
    ).scalars().all()

    existing_links = (
        await session.execute(
            select(ProductLink).where(
                and_(
                    ProductLink.integration_id == integ.id,
                    ProductLink.platform == IntegrationPlatform.BLING,
                )
            )
        )
    ).scalars().all()
    by_external = {
        (link.external_id, link.product_id): link for link in existing_links
    }

    created = 0
    already = 0
    for p in products:
        key = (str(p.bling_product_id), p.id)
        if key in by_external:
            already += 1
            continue
        link = ProductLink(
            user_id=integ.user_id,
            product_id=p.id,
            integration_id=integ.id,
            store_id=integ.store_id,
            platform=IntegrationPlatform.BLING,
            external_id=str(p.bling_product_id),
            external_sku=p.sku,
            listing_title=p.name,
            stock=p.stock,
            price=p.price,
            last_sync_status=LinkSyncStatus.OK,
            last_sync_at=_now(),
        )
        session.add(link)
        created += 1
        if created % 25 == 0:
            await _heartbeat(session, job_id)
    await session.commit()
    return _stats(created=created, already=already)


async def _link_tiktok_integration(
    session: AsyncSession,
    job_id: UUID,
    integ: Integration,
    *,
    coletor: ColetorVariacoes | None = None,
    desde: datetime | None = None,
) -> dict[str, Any]:
    """Returns o dict de stats consumido por `_run_one`.

    M-815: `desde` lê só os produtos criados ou alterados desde então (update_time_ge).

    Iterates `client.search_products` in pages of 100, matching each TikTok
    SKU's `seller_sku` against the user's `products.sku` (case-insensitive).
    For every match without an existing `product_links` row, creates one
    with `platform=tiktok` and the TikTok product/sku ids in
    `external_id` / `variation_id`.
    """
    products = (await session.execute(select(Product))).scalars().all()
    # M-616: o automático não liga anúncio a produto "deleted" no cadastro do ERP (os
    # vínculos que já existem ficam como estão: quem os desfaz é a exclusão).
    fora = await codigos_fora_do_automatico()
    ligaveis = sem_os_excluidos(products, fora)
    sku_index = _SkuIndex(ligaveis)
    # M-814: a regra nova (código sem a tag) — None com a chave desligada (nada muda).
    indice_novo = await indice_sem_tag(session, products, fora)
    criados_sem_tag = 0
    products_by_id = {product.id: product for product in products}
    amostras = _Amostras(integ.name)

    # Key on (external_id, variation_id) to match the DB unique index
    # (product_id is NOT part of it). Keying on product_id — as before — meant a
    # seller_sku edited to another product produced a *new* key, so auto-link
    # tried to INSERT a duplicate identity and the whole commit 23505'd; now it
    # re-points instead.
    existing_by_key: dict[tuple[str, str], ProductLink] = {}
    for link in (
        await session.execute(
            select(ProductLink).where(
                and_(
                    ProductLink.integration_id == integ.id,
                    ProductLink.platform == IntegrationPlatform.TIKTOK,
                )
            )
        )
    ).scalars().all():
        existing_by_key[(link.external_id or "", link.variation_id or "")] = link
    # M-158: chaves desfeitas à mão nesta conta (o automático não as refaz).
    desfeitos = await chaves_desfeitas(session, integ.id)
    excluidos = await chaves_excluidas(session, integ.id)
    # M-813: na lixeira do Estoque › Anúncios — só volta se alguém restaurar.
    lixeira = await lixeira_da_conta(session, integ.id)

    creds = decrypt_json(integ.credentials) if integ.credentials else {}

    async def _persist_refresh(new_creds: dict) -> None:
        integ.credentials = encrypt_json(new_creds)
        await session.commit()

    client = TikTokClient(creds, on_token_refresh=_persist_refresh)
    if coletor is not None:
        # M-157: o coletor das variações ouve a busca (o que ela devolve não muda).
        client = coletor.espelhar(client)

    # SSH parity: MAX_PAGES=20 (caps at 2000 products) and a 2-minute wall
    # timeout per account so a slow/wedged search can't block the auto-link
    # job indefinitely.
    # Antes 20 páginas (2.000 produtos) e 2 min: contas maiores ficavam pela
    # metade. 200 páginas = 20 mil produtos por conta.
    MAX_PAGES = 200
    TIMEOUT_SECONDS = 900.0
    started_at = _loop_now()

    created = 0
    already = 0
    not_found = 0
    sku_vazio = 0
    repointed = 0
    mortos = 0
    revividos = 0
    sku_atualizados = 0
    mortos_nao_criados = 0
    manual_mantido = 0
    desfeito_a_mao = 0
    error: str | None = None
    page_token: str | None = None
    page_idx = 0
    fim_natural = False  # M-157: a busca chegou ao fim (sem teto, prazo nem erro)
    while True:
        if page_idx >= MAX_PAGES:
            logger.warning(
                "auto_link_tiktok_max_pages",
                integration_id=str(integ.id),
                pages=page_idx,
            )
            break
        if _loop_now() - started_at > TIMEOUT_SECONDS:
            logger.warning(
                "auto_link_tiktok_timeout",
                integration_id=str(integ.id),
                elapsed=_loop_now() - started_at,
            )
            error = error or "timeout"
            break
        page_idx += 1
        try:
            busca: dict[str, Any] = {"page_size": 100, "page_token": page_token}
            if desde is not None:
                busca["update_time_ge"] = int(desde.timestamp())
            tk_products, page_token = await asyncio.wait_for(
                client.search_products(**busca),
                timeout=TIKTOK_PAGE_TIMEOUT_SECONDS,
            )
        except TimeoutError:  # asyncio.wait_for raises TimeoutError on timeout
            logger.warning(
                "auto_link_tiktok_page_timeout",
                integration_id=str(integ.id),
                page=page_idx,
                timeout=TIKTOK_PAGE_TIMEOUT_SECONDS,
            )
            error = f"search_timeout: page {page_idx} exceeded {TIKTOK_PAGE_TIMEOUT_SECONDS:.0f}s"
            break
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "auto_link_tiktok_search_failed",
                integration_id=str(integ.id),
                page=page_idx,
                err=str(e)[:200],
            )
            error = f"search_failed: {str(e)[:200]}"
            break
        if not tk_products:
            fim_natural = True
            break
        for tp in tk_products:
            product_id = (tp.get("product_id") or "").strip()
            title = tp.get("title")
            for sku in tp.get("skus") or []:
                seller_sku = (sku.get("seller_sku") or "").strip()
                sku_id = (sku.get("id") or "").strip()
                if not sku_id:
                    continue
                sku_mudou = False
                visto = existing_by_key.get((product_id, sku_id))
                if visto is not None:
                    if seller_sku:
                        if visto.external_sku != seller_sku:
                            sku_mudou = True
                            sku_atualizados += 1
                        visto.external_sku = seller_sku
                    efeito = _saude_pelo_status(visto, IntegrationPlatform.TIKTOK, tp.get("status"))
                    mortos += efeito == "morto"
                    revividos += efeito == "revivido"
                if not seller_sku:
                    sku_vazio += 1
                    continue
                local, motivo = sku_index.resolve(seller_sku)
                key = (product_id, sku_id)
                pelo_sem_tag = False
                if (
                    local is None
                    and motivo == "not_found"
                    and indice_novo is not None
                    and key not in existing_by_key
                    and anuncio_ativo(_tiktok_status_to_listing(tp.get("status")))
                ):
                    # M-814: sem vínculo, ativo e sem produto pelo código exato.
                    local, _motivo_novo = indice_novo.resolve(seller_sku)
                    pelo_sem_tag = local is not None
                if local is None:
                    if motivo == "not_found":
                        not_found += 1
                        amostras.sem_produto(seller_sku)
                    continue
                existing_link = existing_by_key.get(key)
                if existing_link is not None:
                    if existing_link.product_id == local.id:
                        already += 1
                        continue
                    if eh_manual(existing_link):
                        # M-158: escolhido à mão — o SKU da loja não o move.
                        manual_mantido += 1
                        continue
                    # seller_sku editado no anúncio TikTok → re-aponta o link
                    # pro produto que o SKU passou a resolver (o sku_id interno
                    # é estável na edição do seller_sku).
                    antes = products_by_id.get(existing_link.product_id)
                    _repoint_link(
                        existing_link,
                        product_id=local.id,
                        external_sku=seller_sku,
                        title=title,
                        stock=sku.get("stock"),
                    )
                    repointed += 1
                    # o movido conta como movido, não como SKU atualizado
                    sku_atualizados -= sku_mudou
                    amostras.mudanca(
                        "movido", anuncio=product_id, variacao=sku_id,
                        sku_anuncio=seller_sku, de=antes.sku if antes else None,
                        para=local.sku,
                    )
                    continue
                if key in desfeitos:
                    # M-158: desfeito à mão — só volta se alguém escolher o produto.
                    desfeito_a_mao += 1
                    continue
                # M-813: lida de novo (no máximo a cada 5 s) — quem excluiu no meio da leitura.
                await lixeira.recarregar(session)
                if lixeira.tem(IntegrationPlatform.TIKTOK, product_id, sku_id):
                    # M-813: na lixeira — conta com os não criados, como o apagado da M-465.
                    mortos_nao_criados += 1
                    continue
                if await excluidos.pular(product_id, _tiktok_status_to_listing(tp.get("status"))):
                    # M-465: inativo apagado da base — só volta vivo na loja.
                    mortos_nao_criados += 1
                    continue
                if _morto_pelo_status(IntegrationPlatform.TIKTOK, tp.get("status")):
                    mortos_nao_criados += 1
                    continue
                new_link = ProductLink(
                    user_id=integ.user_id,
                    product_id=local.id,
                    integration_id=integ.id,
                    store_id=integ.store_id,
                    platform=IntegrationPlatform.TIKTOK,
                    external_id=product_id,
                    variation_id=sku_id,
                    external_sku=seller_sku,
                    listing_title=title,
                    stock=sku.get("stock"),
                    last_sync_status=LinkSyncStatus.OK,
                    last_sync_at=_now(),
                )
                session.add(new_link)
                existing_by_key[key] = new_link
                created += 1
                criados_sem_tag += pelo_sem_tag
                amostras.mudanca(
                    "criado", anuncio=product_id, variacao=sku_id,
                    sku_anuncio=seller_sku, de=None, para=local.sku,
                    regra="sem_tag" if pelo_sem_tag else None,
                )
                if created % 25 == 0:
                    await _heartbeat(session, job_id)
        if not page_token:
            fim_natural = True
            break

    await session.commit()
    if coletor is not None:
        # M-157: só a busca que chegou ao fim marca "sumiu"; o prazo e o teto
        # de páginas deixam a leitura incompleta (não marcam nada).
        if error is None and fim_natural:
            coletor.terminar(completa=True)
        elif error == "timeout":
            coletor.terminar(
                completa=False,
                motivo=f"TikTok: cortada no limite de {TIMEOUT_SECONDS / 60:.0f} min",
            )
        elif error is None:
            coletor.terminar(
                completa=False,
                motivo=f"TikTok: teto de {MAX_PAGES} páginas ({MAX_PAGES * 100} produtos)",
            )
        else:
            coletor.terminar(completa=False, erro=error)
    return {
        **_stats(
            created=created, already=already, not_found=not_found,
            sku_vazio=sku_vazio, repointed=repointed, sku_index=sku_index, error=error,
            sku_atualizados=sku_atualizados, mortos_nao_criados=mortos_nao_criados,
            amostras=amostras, manual_mantido=manual_mantido, desfeito_a_mao=desfeito_a_mao,
        ),
        "mortos": mortos,
        "revividos": revividos,
        **({"criados_sem_tag": criados_sem_tag} if indice_novo is not None else {}),
    }


async def _safe_flush_batch(
    session: AsyncSession,
    pending: list[ProductLink],
) -> tuple[int, int]:
    """Flush `pending` rows inside a savepoint. On IntegrityError (FK race
    with a concurrent product delete, or a UniqueViolation we missed in our
    in-memory dedup), fall back to per-row savepoints so good rows still
    land. Returns (committed, skipped).
    """
    if not pending:
        return 0, 0
    # M-813: confere a lixeira do Estoque › Anúncios de novo na hora de gravar — quem excluiu no
    # meio desta leitura não vê o vínculo voltar (conta como recusado).
    pending, na_lixeira = await sem_os_da_lixeira(session, pending)
    if not pending:
        return 0, na_lixeira
    sp = await session.begin_nested()
    try:
        session.add_all(pending)
        await session.flush()
        await sp.commit()
        return len(pending), na_lixeira
    except IntegrityError:
        await sp.rollback()
    committed = 0
    skipped = na_lixeira
    for link in pending:
        sp2 = await session.begin_nested()
        try:
            session.add(link)
            await session.flush()
            await sp2.commit()
            committed += 1
        except IntegrityError as e:
            await sp2.rollback()
            skipped += 1
            logger.warning(
                "auto_link_row_skipped",
                err=str(e)[:200],
                product_id=str(link.product_id),
                external_id=link.external_id,
                variation_id=link.variation_id,
            )
    return committed, skipped


def _repoint_link(
    link: ProductLink,
    *,
    product_id: Any,
    external_sku: str,
    title: str | None,
    stock: int | None,
) -> None:
    """Move an existing link onto `product_id` because the marketplace's
    current SELLER_SKU now belongs to a different product. The identity tuple
    (user, platform, integration, external_id, variation_id) is unchanged, so
    the re-point never collides with the unique index. Callers set
    `listing_type` themselves when the platform carries one."""
    link.product_id = product_id
    link.external_sku = external_sku
    link.listing_title = title
    link.stock = stock
    link.last_sync_status = LinkSyncStatus.OK
    link.last_sync_at = _now()
    # morto/vivo fica por conta de _saude_pelo_status (status lido agora).


# Status (normalizado pelo list_listings / cru do TikTok) → morto ou vivo.
# Sumir da lista NÃO é morto (a lista do marketplace pode não trazer todo
# status); só o que o próprio marketplace diz. Parado (pausado, em revisão,
# inativo) não é nem um nem outro.
_MORTO_POR_STATUS = {
    IntegrationPlatform.ML: {"closed": "anúncio encerrado no Mercado Livre"},
    IntegrationPlatform.SHOPEE: {"closed": "anúncio excluído na Shopee"},
    IntegrationPlatform.TIKTOK: {
        "DELETED": "produto excluído no TikTok",
        "FREEZE": "produto congelado ou excluído no TikTok",
        "PLATFORM_DEACTIVATED": "produto desativado pelo TikTok",
    },
    # TemuClient.list_listings: skuStatus Deleted → "closed".
    IntegrationPlatform.TEMU: {"closed": "SKU excluído na Temu"},
}
_VIVO_POR_STATUS = {
    IntegrationPlatform.ML: {"active"},
    IntegrationPlatform.SHOPEE: {"active"},
    IntegrationPlatform.TIKTOK: {"ACTIVATE", "LIVE", "ACTIVE"},
    IntegrationPlatform.TEMU: {"active"},
}


def _saude_pelo_status(
    link: ProductLink, platform: IntegrationPlatform, status: str | None
) -> str | None:
    """Marca/desmarca o vínculo como morto pelo status que a varredura leu.
    Devolve 'morto', 'revivido' ou None."""
    if vinculo_saude.eh_duplicado(link.morto_motivo):
        # Duplicado fica morto até a limpeza apagar: o anúncio estar ativo não
        # quer dizer que ESTE vínculo deva voltar (o outro já cobre).
        return None
    st = (status or "").strip()
    motivo = _MORTO_POR_STATUS.get(platform, {}).get(st)
    if motivo:
        novo = link.morto_desde is None
        link.morto_motivo = motivo
        if novo:
            link.morto_desde = _now()
        return "morto" if novo else None
    if st in _VIVO_POR_STATUS.get(platform, set()) and link.morto_desde is not None:
        link.morto_desde = None
        link.morto_motivo = None
        return "revivido"
    return None


def _marca_catalogo_ml(link: ProductLink, listing: dict[str, Any]) -> None:
    """Grava no vínculo a marca de catálogo do ML lida AGORA (Catálogo ML,
    06/10/2026): o item cru (`raw`) que a varredura já baixou traz
    catalog_listing, catalog_product_id, item_relations e listing_type_id —
    nenhuma chamada nova ao ML. Sem a chave `catalog_listing` no item, a marca
    fica como estava (NULL = não sabido). O status lido vai junto: é ele que
    diz à Tabela de Preços que o anúncio de catálogo está pausado."""
    raw = listing.get("raw")
    raw = raw if isinstance(raw, dict) else {}
    if "catalog_listing" in raw:
        link.catalog_listing = raw.get("catalog_listing") is True
        link.catalog_product_id = (str(raw.get("catalog_product_id") or "").strip() or None)
        relacionados = [
            str(r.get("id")).strip()
            for r in raw.get("item_relations") or []
            if isinstance(r, dict) and r.get("id")
        ]
        link.catalogo_relacionado = ",".join(relacionados) or None
        link.catalogo_lido_em = _now()
    status = (listing.get("status") or "").strip() or None
    if status:
        link.anuncio_status = status
    listing_type = listing.get("listing_type")
    if listing_type:
        link.listing_type = listing_type


async def _link_via_listings(
    session: AsyncSession,
    job_id: UUID,
    integ: Integration,
    client,
    platform: IntegrationPlatform,
    *,
    repoint: bool = False,
    coletor: ColetorVariacoes | None = None,
    lista_kwargs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generic adapter: walk `client.list_listings()` (which already yields
    normalized {external_id, sku, title, listing_type, …} dicts for ML and
    Shopee) and create `product_links` for every listing whose SKU matches
    a row in `products`. Returns o dict de stats consumido por `_run_one`.

    `repoint=True` (ML only) re-points an existing link when the marketplace
    changed the listing's SELLER_SKU so it now resolves to a *different*
    DaVinci product. Without it the old behavior treated the row as
    "already_present" and skipped it — leaving the anúncio frozen on the
    product that USED to carry that SKU and its stock stranded (the z0215
    catalog-anúncio bug: 5 MLBs pinned to dg025.ra after the seller edited the
    SKU on ML). Left off for Shopee to keep that path's behavior unchanged.
    """
    if coletor is not None:
        # M-157: o coletor das variações ouve a lista (o que ela entrega não muda).
        client = coletor.espelhar(client)
    products = (await session.execute(select(Product))).scalars().all()
    # M-616: o automático não liga anúncio a produto "deleted" no cadastro do ERP (os
    # vínculos que já existem ficam como estão: quem os desfaz é a exclusão).
    fora = await codigos_fora_do_automatico()
    ligaveis = sem_os_excluidos(products, fora)
    sku_index = _SkuIndex(
        ligaveis,
        normalize=_magalu_sku_key if platform == IntegrationPlatform.MAGALU else _norm_sku,
    )
    # M-814: a regra nova (código sem a tag) — None com a chave desligada (nada muda). A Magalu
    # fica de fora: o código dela vem com "-" no lugar do "." e do "+" (não dá para tirar a tag).
    indice_novo = (
        None if platform == IntegrationPlatform.MAGALU
        else await indice_sem_tag(session, products, fora)
    )
    criados_sem_tag = 0
    products_by_id = {product.id: product for product in products}

    # Dedup key matches the DB unique constraint (uq_product_links_identity):
    # (user_id, platform, integration_id, external_id, COALESCE(variation_id, '')).
    # We already filter existing_keys by integration_id below, so we just key
    # the in-memory set on (external_id, variation_id). Including product_id
    # would allow two DaVinci products that share a SKU to both queue a link
    # for the same marketplace listing — and the DB then 23505s out.
    existing_keys: set[tuple[str, str]] = set()
    # Same key → the actual ProductLink row, so we can re-point it in place when
    # the marketplace SKU moved it to another product (repoint path).
    existing_by_key: dict[tuple[str, str], ProductLink] = {}
    for link in (
        await session.execute(
            select(ProductLink).where(
                and_(
                    ProductLink.integration_id == integ.id,
                    ProductLink.platform == platform,
                )
            )
        )
    ).scalars().all():
        ext = link.external_id or ""
        var = link.variation_id or ""
        existing_keys.add((ext, var))
        existing_by_key[(ext, var)] = link
        # Encoding legado da Shopee (promoção via listings): o model_id vinha
        # embutido no external_id ("item_model") com variation_id vazio. Sem
        # decompor aqui, o mesmo anúncio ganharia um segundo link no formato
        # canônico (item, model) — era a causa do estoque 2x na tela.
        if platform == IntegrationPlatform.SHOPEE and not var and "_" in ext:
            base, _, model = ext.partition("_")
            if base.isdigit() and model.isdigit():
                existing_keys.add((base, model))
    # M-158: chaves desfeitas à mão nesta conta (o automático não as refaz).
    desfeitos = await chaves_desfeitas(session, integ.id)
    excluidos = await chaves_excluidas(session, integ.id)
    # M-813: na lixeira do Estoque › Anúncios — só volta se alguém restaurar.
    lixeira = await lixeira_da_conta(session, integ.id)

    pending: list[ProductLink] = []
    created = 0
    skipped = 0
    already = 0
    not_found = 0
    sku_vazio = 0
    repointed = 0
    mortos = 0
    revividos = 0
    not_published = 0
    sku_atualizados = 0
    mortos_nao_criados = 0
    manual_mantido = 0
    desfeito_a_mao = 0
    amostras = _Amostras(integ.name)
    error: str | None = None

    async def _flush() -> None:
        nonlocal pending, created, skipped
        if not pending:
            return
        c, s = await _safe_flush_batch(session, pending)
        created += c
        skipped += s
        pending = []
        await _heartbeat(session, job_id)

    try:
        # M-815: `lista_kwargs` = {"update_time_from": …} no "Anúncios novos" da Shopee.
        async for listing in client.list_listings(**(lista_kwargs or {})):
            sku = (listing.get("sku") or "").strip()
            external_id = (listing.get("external_id") or "").strip()
            variation_id = (listing.get("variation_id") or "").strip() or None
            if not external_id:
                continue
            # Magalu usa o SKU cru como identidade. O campo `sku` do adapter
            # não consegue reconstruir os '+' dos kits a partir dos hífens.
            match_sku = external_id if platform == IntegrationPlatform.MAGALU else sku
            key = (external_id, variation_id or "")
            existing_link = existing_by_key.get(key)
            if platform == IntegrationPlatform.MAGALU:
                raw_status = str((listing.get("raw") or {}).get("status") or "").strip().upper()
                if existing_link is None and (
                    listing.get("status") != "active" or raw_status != "PUBLISHED"
                ):
                    # An unpublished predecessor must not be recreated after
                    # its link was explicitly moved to a replacement listing.
                    not_published += 1
                    continue
                linked_product = (
                    products_by_id.get(existing_link.product_id)
                    if existing_link is not None else None
                )
                if linked_product is not None and (
                    _magalu_sku_key(external_id) != _magalu_sku_key(linked_product.sku)
                ):
                    # Existing explicit mappings outrank an inferred SKU match.
                    # Do not infer aliases by stripping suffixes such as '-2'.
                    already += 1
                    continue
            sku_mudou = False
            if existing_link is not None:
                # O que o anúncio é HOJE: SKU e se morreu/voltou — mesmo quando
                # o SKU novo não tem produto (fica visível como divergente).
                if sku and platform != IntegrationPlatform.MAGALU:
                    if existing_link.external_sku != sku:
                        sku_mudou = True
                        sku_atualizados += 1
                    existing_link.external_sku = sku
                if platform == IntegrationPlatform.ML:
                    _marca_catalogo_ml(existing_link, listing)
                efeito = _saude_pelo_status(existing_link, platform, listing.get("status"))
                mortos += efeito == "morto"
                revividos += efeito == "revivido"
            if not match_sku:
                sku_vazio += 1
                continue
            local, motivo = sku_index.resolve(match_sku)
            pelo_sem_tag = False
            if (
                local is None
                and motivo == "not_found"
                and indice_novo is not None
                and existing_link is None
                and key not in existing_keys
                and anuncio_ativo(listing.get("status"))
            ):
                # M-814: sem vínculo, ativo e sem produto pelo código exato.
                local, _motivo_novo = indice_novo.resolve(match_sku)
                pelo_sem_tag = local is not None
            if local is None:
                if motivo == "not_found":
                    not_found += 1
                    amostras.sem_produto(match_sku)
                continue
            if platform == IntegrationPlatform.MAGALU:
                # Guarde o SKU real do produto, incluindo os '+' do kit.
                sku = local.sku
                if existing_link is not None and (
                    not eh_manual(existing_link) or existing_link.product_id == local.id
                ):
                    # (M-158: o manual em outro produto guarda o SKU do produto dele.)
                    if existing_link.external_sku != sku:
                        sku_mudou = True
                        sku_atualizados += 1
                    existing_link.external_sku = sku
            if existing_link is not None:
                if not repoint or existing_link.product_id == local.id:
                    already += 1
                    continue
                if eh_manual(existing_link):
                    # M-158: escolhido à mão — o SKU da loja não o move.
                    manual_mantido += 1
                    continue
                # Marketplace SKU changed → re-point the stored row to the
                # product it now belongs to (see docstring).
                antes = products_by_id.get(existing_link.product_id)
                _repoint_link(
                    existing_link,
                    product_id=local.id,
                    external_sku=sku,
                    title=listing.get("title"),
                    stock=listing.get("stock"),
                )
                existing_link.listing_type = listing.get("listing_type")
                repointed += 1
                # o movido conta como movido, não como SKU atualizado
                sku_atualizados -= sku_mudou
                amostras.mudanca(
                    "movido", anuncio=external_id, variacao=variation_id,
                    sku_anuncio=sku, de=antes.sku if antes else None, para=local.sku,
                )
                continue
            if key in existing_keys:
                already += 1
                continue
            if key in desfeitos:
                # M-158: desfeito à mão — só volta se alguém escolher o produto.
                desfeito_a_mao += 1
                continue
            if lixeira.tem(platform, external_id, variation_id):
                # M-813: na lixeira — conta com os não criados, como o apagado da M-465.
                mortos_nao_criados += 1
                continue
            if await excluidos.pular(external_id, listing.get("status")):
                # M-465: inativo apagado da base — só volta vivo na loja.
                mortos_nao_criados += 1
                continue
            if _morto_pelo_status(platform, listing.get("status")):
                # Anúncio já encerrado no marketplace: não vira vínculo novo.
                mortos_nao_criados += 1
                continue
            novo = ProductLink(
                user_id=integ.user_id,
                product_id=local.id,
                integration_id=integ.id,
                store_id=integ.store_id,
                platform=platform,
                external_id=external_id,
                variation_id=variation_id,
                external_sku=sku,
                listing_title=listing.get("title"),
                listing_type=listing.get("listing_type"),
                stock=listing.get("stock"),
                last_sync_status=LinkSyncStatus.OK,
                last_sync_at=_now(),
            )
            if platform == IntegrationPlatform.ML:
                _marca_catalogo_ml(novo, listing)
            pending.append(novo)
            existing_keys.add(key)
            criados_sem_tag += pelo_sem_tag
            amostras.mudanca(
                "criado", anuncio=external_id, variacao=variation_id,
                sku_anuncio=sku, de=None, para=local.sku,
                regra="sem_tag" if pelo_sem_tag else None,
            )
            if len(pending) >= 100:
                await _flush()
        await _flush()
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "auto_link_listings_failed",
            integration_id=str(integ.id),
            platform=platform.value,
            err=str(e)[:200],
        )
        error = f"listings_failed: {str(e)[:200]}"

    await session.commit()
    if coletor is not None:
        completa = leitura_inteira(client)
        if coletor.parcial and not completa:
            # M-815 "Anúncios novos": leu todas as páginas pedidas (só os mudados). O coletor
            # fecha como incompleta com o motivo da leitura parcial (nada vira "sumiu").
            completa = getattr(client, "paginas_ate_o_fim", False) is True
        coletor.terminar(completa=error is None and completa, erro=error)
    if skipped:
        logger.info(
            "auto_link_skipped_rows",
            integration_id=str(integ.id),
            platform=platform.value,
            skipped=skipped,
        )
    return {
        **_stats(
            created=created, already=already, not_found=not_found,
            sku_vazio=sku_vazio, repointed=repointed, sku_index=sku_index, error=error,
            sku_atualizados=sku_atualizados, mortos_nao_criados=mortos_nao_criados,
            amostras=amostras, manual_mantido=manual_mantido, desfeito_a_mao=desfeito_a_mao,
        ),
        "mortos": mortos,
        "revividos": revividos,
        "not_published": not_published,
        **({"criados_sem_tag": criados_sem_tag} if indice_novo is not None else {}),
    }


def _ml_client_for(integ: Integration, session: AsyncSession) -> MercadoLivreClient:
    creds = decrypt_json(integ.credentials) if integ.credentials else {}

    async def _persist_refresh(new_creds: dict) -> None:
        integ.credentials = encrypt_json(new_creds)
        await session.commit()

    return MercadoLivreClient(creds, on_token_refresh=_persist_refresh)


def _shopee_client_for(integ: Integration, session: AsyncSession) -> ShopeeClient:
    creds = decrypt_json(integ.credentials) if integ.credentials else {}

    async def _persist_refresh(new_creds: dict) -> None:
        integ.credentials = encrypt_json(new_creds)
        await session.commit()

    return ShopeeClient(creds, on_token_refresh=_persist_refresh)


def _tiktok_client_for(integ: Integration, session: AsyncSession) -> TikTokClient:
    creds = decrypt_json(integ.credentials) if integ.credentials else {}

    async def _persist_refresh(new_creds: dict) -> None:
        integ.credentials = encrypt_json(new_creds)
        await session.commit()

    return TikTokClient(creds, on_token_refresh=_persist_refresh)


def _amazon_client_for(integ: Integration, session: AsyncSession) -> AmazonClient:
    creds = decrypt_json(integ.credentials) if integ.credentials else {}

    async def _persist_refresh(new_creds: dict) -> None:
        integ.credentials = encrypt_json(new_creds)
        await session.commit()

    return AmazonClient(creds, on_token_refresh=_persist_refresh)


def _temu_client_for(integ: Integration) -> TemuClient:
    # A Temu não renova token (autoriza de novo no Seller Center).
    creds = decrypt_json(integ.credentials) if integ.credentials else {}
    return TemuClient(creds)


def _magalu_client_for(integ: Integration, session: AsyncSession) -> MagaluClient:
    creds = decrypt_json(integ.credentials) if integ.credentials else {}

    async def _persist_refresh(new_creds: dict) -> None:
        integ.credentials = encrypt_json(new_creds)
        exp = new_creds.get("expires_at")
        if exp:
            integ.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
        await session.commit()

    return MagaluClient(creds, on_token_refresh=_persist_refresh, integration_id=integ.id)


async def _link_amazon_integration(
    session: AsyncSession,
    job_id: UUID,
    integ: Integration,
    *,
    coletor: ColetorVariacoes | None = None,
) -> dict[str, Any]:
    """Amazon-specific adapter: pulls the GET_MERCHANT_LISTINGS_ALL_DATA
    report (TSV via Reports API), matches by seller-SKU, and bulk-inserts
    product_links in chunks of 100 (mirroring SSH's createProductLinksBulk).

    Dedup key INCLUDES `integration_id` because the same SKU can exist in
    multiple Amazon seller accounts (e.g., MFN + FBA, or two regions).

    Returns o dict de stats consumido por `_run_one`.
    """
    client = _amazon_client_for(integ, session)
    if coletor is not None:
        # M-157: o coletor das variações ouve o relatório (ASIN, seller-SKU).
        client = coletor.espelhar(client)

    products = (await session.execute(select(Product))).scalars().all()
    # M-616: o automático não liga anúncio a produto "deleted" no cadastro do ERP (os
    # vínculos que já existem ficam como estão: quem os desfaz é a exclusão).
    fora = await codigos_fora_do_automatico()
    ligaveis = sem_os_excluidos(products, fora)
    sku_index = _SkuIndex(ligaveis)
    # M-814: a regra nova (código sem a tag) — None com a chave desligada (nada muda).
    indice_novo = await indice_sem_tag(session, products, fora)
    criados_sem_tag = 0
    products_by_id = {product.id: product for product in products}
    amostras = _Amostras(integ.name)

    # Same rule as _link_via_listings: dedup on (external_id, variation_id)
    # since the DB unique constraint excludes product_id. existing_by_key is
    # already scoped to this integration via the WHERE clause below.
    existing_by_key: dict[tuple[str, str], ProductLink] = {}
    for link in (
        await session.execute(
            select(ProductLink).where(
                and_(
                    ProductLink.integration_id == integ.id,
                    ProductLink.platform == IntegrationPlatform.AMAZON,
                )
            )
        )
    ).scalars().all():
        existing_by_key[(link.external_id or "", link.variation_id or "")] = link
    # M-158: chaves desfeitas à mão nesta conta (o automático não as refaz).
    desfeitos = await chaves_desfeitas(session, integ.id)
    excluidos = await chaves_excluidas(session, integ.id)
    # M-813: na lixeira do Estoque › Anúncios — só volta se alguém restaurar.
    lixeira = await lixeira_da_conta(session, integ.id)

    pending: list[ProductLink] = []
    created = 0
    skipped = 0
    already = 0
    not_found = 0
    sku_vazio = 0
    repointed = 0
    mortos_nao_criados = 0
    manual_mantido = 0
    desfeito_a_mao = 0
    error: str | None = None

    async def _flush() -> None:
        nonlocal pending, created, skipped
        if not pending:
            return
        c, s = await _safe_flush_batch(session, pending)
        created += c
        skipped += s
        pending = []
        await _heartbeat(session, job_id)

    try:
        async for listing in client.list_listings():
            sku = (listing.get("sku") or "").strip()
            external_id = (listing.get("external_id") or "").strip()
            variation_id = (listing.get("variation_id") or "").strip() or None
            if not external_id:
                continue
            if not sku:
                sku_vazio += 1
                continue
            local, motivo = sku_index.resolve(sku)
            key = (external_id, variation_id or "")
            pelo_sem_tag = False
            if (
                local is None
                and motivo == "not_found"
                and indice_novo is not None
                and key not in existing_by_key
                and anuncio_ativo(listing.get("status"))
            ):
                # M-814: sem vínculo, ativo e sem produto pelo código exato. Amazon "Inactive"
                # fica de fora (pergunta ao Eduardo: muitas vezes é só falta de estoque).
                local, _motivo_novo = indice_novo.resolve(sku)
                pelo_sem_tag = local is not None
            if local is None:
                if motivo == "not_found":
                    not_found += 1
                    amostras.sem_produto(sku)
                continue
            existing_link = existing_by_key.get(key)
            if existing_link is not None:
                if existing_link.product_id == local.id:
                    already += 1
                    continue
                if eh_manual(existing_link):
                    # M-158: escolhido à mão — o SKU da loja não o move.
                    manual_mantido += 1
                    continue
                # Raramente dispara na Amazon: o external_id É o seller-sku
                # (chave imutável do anúncio), então editar o SKU cria um
                # anúncio novo em vez de re-mapear este. Mantido por
                # uniformidade com ML/Shopee/TikTok.
                antes = products_by_id.get(existing_link.product_id)
                _repoint_link(
                    existing_link,
                    product_id=local.id,
                    external_sku=listing.get("external_sku") or sku,
                    title=listing.get("title"),
                    stock=listing.get("stock"),
                )
                existing_link.listing_type = listing.get("listing_type")
                repointed += 1
                amostras.mudanca(
                    "movido", anuncio=external_id, variacao=variation_id,
                    sku_anuncio=sku, de=antes.sku if antes else None, para=local.sku,
                )
                continue
            if key in desfeitos:
                # M-158: desfeito à mão — só volta se alguém escolher o produto.
                desfeito_a_mao += 1
                continue
            if lixeira.tem(IntegrationPlatform.AMAZON, external_id, variation_id):
                # M-813: na lixeira — conta com os não criados, como o apagado da M-465.
                mortos_nao_criados += 1
                continue
            if await excluidos.pular(external_id, listing.get("status")):
                # M-465: inativo apagado da base — só volta vivo na loja.
                mortos_nao_criados += 1
                continue
            # A Amazon não tem status de morto na tabela (inativo é sem
            # estoque); fica a mesma regra das outras para quando tiver.
            if _morto_pelo_status(IntegrationPlatform.AMAZON, listing.get("status")):
                mortos_nao_criados += 1
                continue
            new_link = ProductLink(
                user_id=integ.user_id,
                product_id=local.id,
                integration_id=integ.id,
                store_id=integ.store_id,
                platform=IntegrationPlatform.AMAZON,
                external_id=external_id,
                variation_id=variation_id,
                external_sku=listing.get("external_sku") or sku,
                listing_title=listing.get("title"),
                listing_type=listing.get("listing_type"),
                stock=listing.get("stock"),
                last_sync_status=LinkSyncStatus.OK,
                last_sync_at=_now(),
            )
            pending.append(new_link)
            existing_by_key[key] = new_link
            criados_sem_tag += pelo_sem_tag
            amostras.mudanca(
                "criado", anuncio=external_id, variacao=variation_id,
                sku_anuncio=sku, de=None, para=local.sku,
                regra="sem_tag" if pelo_sem_tag else None,
            )
            if len(pending) >= 100:
                await _flush()
        await _flush()
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "auto_link_amazon_failed",
            integration_id=str(integ.id),
            err=str(e)[:300],
        )
        error = f"amazon_failed: {str(e)[:300]}"

    await session.commit()
    if coletor is not None:
        coletor.terminar(completa=error is None and leitura_inteira(client), erro=error)
    if skipped:
        logger.info(
            "auto_link_skipped_rows",
            integration_id=str(integ.id),
            platform="amazon",
            skipped=skipped,
        )
    stats = _stats(
        created=created, already=already, not_found=not_found,
        sku_vazio=sku_vazio, repointed=repointed, sku_index=sku_index, error=error,
        mortos_nao_criados=mortos_nao_criados, amostras=amostras,
        manual_mantido=manual_mantido, desfeito_a_mao=desfeito_a_mao,
    )
    if indice_novo is not None:
        stats["criados_sem_tag"] = criados_sem_tag
    return stats


async def _link_dispatch(
    session: AsyncSession, job_id: UUID, integ: Integration
) -> dict[str, Any]:
    """Roteia p/ o adapter da plataforma. Só é chamado p/ plataformas em
    `_ADAPTED_PLATFORMS`. Retorna o dict de stats (com `error` setado em falha
    tratada); pode levantar em falha não-tratada — o `_link_with_retry` captura.

    M-157 (29/11/2026): cada TENTATIVA é uma leitura da conta — o coletor das
    variações abre aqui e ouve o adaptador (sessão própria; vínculo, stats e
    commits do adaptador não mudam). O Bling não tem anúncio: fica fora."""
    platform = integ.platform
    if platform == IntegrationPlatform.BLING:
        return await _link_bling_integration(session, job_id, integ)
    desde = LER_DESDE.get() if platform in PLATAFORMAS_LEITURA_PARCIAL else None
    async with coletor_de_leitura(
        integ.id, platform, origem=ORIGEM_LEITURA.get(), job_id=job_id
    ) as coletor:
        # M-815: a leitura do "Anúncios novos" fecha sempre como incompleta.
        coletor.parcial = desde is not None or LEITURA_SO_NOVOS.get()
        stats = await _link_dispatch_marketplace(session, job_id, integ, coletor, desde=desde)
    if isinstance(stats, dict):
        # Como a leitura terminou (lida inteira, incompleta, erro; lidas,
        # sumiram…): só o `por_conta` do `vincular_contas` e o Atualizar por
        # conta (M-160) recebem — o `_run_one` tira a chave antes dos
        # detalhes e do resumo do job. Plataforma que ainda não guarda as
        # variações também vem (com `leitura_id` None e o resultado decidido
        # em memória).
        stats = {**stats, CHAVE_LEITURA: coletor.resumo()}
    return stats


async def _link_dispatch_marketplace(
    session: AsyncSession,
    job_id: UUID,
    integ: Integration,
    coletor: ColetorVariacoes,
    *,
    desde: datetime | None = None,
) -> dict[str, Any]:
    platform = integ.platform
    if platform == IntegrationPlatform.TIKTOK:
        return await _link_tiktok_integration(
            session, job_id, integ, coletor=coletor, desde=desde
        )
    if platform == IntegrationPlatform.ML:
        return await _link_via_listings(
            session, job_id, integ, _ml_client_for(integ, session),
            IntegrationPlatform.ML, repoint=True, coletor=coletor,
        )
    if platform == IntegrationPlatform.SHOPEE:
        return await _link_via_listings(
            session, job_id, integ, _shopee_client_for(integ, session),
            IntegrationPlatform.SHOPEE, repoint=True, coletor=coletor,
            lista_kwargs=(
                {"update_time_from": int(desde.timestamp())} if desde is not None else None
            ),
        )
    if platform == IntegrationPlatform.MAGALU:
        # Compare o external_id cru ao catálogo codificado para Magalu; o
        # SKU canônico de um kit contém '+' que não podem ser adivinhados
        # pela conversão inversa dos hífens. O PATCH preserva o external_id.
        return await _link_via_listings(
            session, job_id, integ, _magalu_client_for(integ, session),
            IntegrationPlatform.MAGALU, repoint=True, coletor=coletor,
        )
    if platform == IntegrationPlatform.AMAZON:
        return await _link_amazon_integration(session, job_id, integ, coletor=coletor)
    if platform == IntegrationPlatform.TEMU:
        # Um registro por SKU: external_id = goodsId, variation_id = skuId,
        # sku = outSkuSn (o SKU do vendedor). repoint como ML/Shopee/Magalu.
        return await _link_via_listings(
            session, job_id, integ, _temu_client_for(integ),
            IntegrationPlatform.TEMU, repoint=True, coletor=coletor,
        )
    return _stats(error=f"no_adapter:{platform.value}")


async def _link_with_retry(
    session: AsyncSession, job_id: UUID, integ: Integration
) -> tuple[dict[str, Any], bool]:
    """Roda o adapter da plataforma, retentando até `AUTOLINK_MAX_TRIES` vezes
    em caso de falha (exceção OU `stats['error']`), com backoff entre as
    tentativas. Os adapters são idempotentes (already_present/repoint), então
    re-rodar é seguro. Retorna `(stats, pending)` — `pending=True` quando esgotou
    as tentativas e a conta ainda falha: ela é marcada PENDENTE em vez de sumir.
    """
    stats: dict[str, Any] = {}
    for attempt in range(1, AUTOLINK_MAX_TRIES + 1):
        try:
            stats = await _link_dispatch(session, job_id, integ)
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "auto_link_integration_attempt_failed",
                integration_id=str(integ.id),
                platform=integ.platform.value,
                attempt=attempt,
                err=str(e)[:300],
            )
            stats = _stats(error=f"{type(e).__name__}: {str(e)[:300]}")
            # A exceção pode ter abortado a transação — limpa antes de seguir,
            # senão o _bump_processed/_append_detail seguintes falhariam.
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001
                logger.debug(
                    "auto_link_retry_rollback_failed", integration_id=str(integ.id)
                )
        if not stats.get("error"):
            return stats, False
        if attempt < AUTOLINK_MAX_TRIES:
            idx = attempt - 1
            delay = (
                AUTOLINK_BACKOFF_SECONDS[idx]
                if idx < len(AUTOLINK_BACKOFF_SECONDS)
                else AUTOLINK_BACKOFF_SECONDS[-1]
            )
            if delay > 0:
                await asyncio.sleep(delay)
    return stats, True


def novo_resumo_vincular() -> dict[str, Any]:
    """O resumo do Vincular (o job dele e o bloco `vincular` do Atualizar)."""
    return {
        "created": 0,
        "already_present": 0,
        "skipped": 0,
        "not_found": 0,
        "sku_vazio": 0,
        "sku_ambiguo": 0,
        "repointed": 0,
        "mortos": 0,
        "revividos": 0,
        "sku_atualizados": 0,
        "mortos_nao_criados": 0,
        "manual_mantido": 0,
        "desfeito_a_mao": 0,
        # Até 50 por conta e até 20 por conta (17/11/2026).
        "mudancas": [],
        "skus_sem_produto": [],
        # `failed_integrations` mantido (o front lê essa chave) e agora é
        # sinônimo de `pending_integrations`: contas que esgotaram os retries.
        "failed_integrations": 0,
        "pending_integrations": 0,
        "ok_integrations": 0,
    }


def somar_no_resumo(summary: dict[str, Any], stats: dict[str, Any]) -> None:
    """Soma os stats de UMA conta no resumo do Vincular (`novo_resumo_vincular`).
    Bloco 100% síncrono (sem await): seguro entre tasks cooperativas do
    asyncio — nenhuma outra corrotina roda no meio de um += sem await."""
    summary["created"] += stats.get("created", 0)
    summary["already_present"] += stats.get("already_present", 0)
    summary["not_found"] += stats.get("not_found", 0)
    summary["sku_vazio"] += stats.get("sku_vazio", 0)
    summary["sku_ambiguo"] += stats.get("sku_ambiguo", 0)
    summary["repointed"] += stats.get("repointed", 0)
    summary["mortos"] += stats.get("mortos", 0)
    summary["revividos"] += stats.get("revividos", 0)
    summary["sku_atualizados"] += stats.get("sku_atualizados", 0)
    summary["mortos_nao_criados"] += stats.get("mortos_nao_criados", 0)
    summary["manual_mantido"] = summary.get("manual_mantido", 0) + stats.get(
        "manual_mantido", 0
    )
    summary["desfeito_a_mao"] = summary.get("desfeito_a_mao", 0) + stats.get(
        "desfeito_a_mao", 0
    )
    summary["mudancas"].extend(stats.get("mudancas") or [])
    summary["skus_sem_produto"].extend(stats.get("skus_sem_produto") or [])
    if "criados_sem_tag" in stats:
        # M-814 (só com a chave ligada): quantos dos criados vieram da regra sem a tag.
        summary["criados_sem_tag"] = summary.get("criados_sem_tag", 0) + int(
            stats.get("criados_sem_tag") or 0
        )


async def ler_e_vincular_conta(
    session: AsyncSession,
    job_id: UUID,
    integ: Integration,
    *,
    origem_leitura: str,
    desde: datetime | None = None,
    so_novos: bool = False,
) -> tuple[dict[str, Any], bool, dict[str, Any] | None]:
    """Atualizar por conta (M-160): o Vincular de UMA conta — a mesma leitura
    ao vivo, as mesmas tentativas do `_link_with_retry` e o coletor das
    variações —, sem detalhe nem `processed` no job (quem chama anota).
    Devolve (stats, pendente, leitura): `leitura` é o `ColetorVariacoes.resumo()`
    da última tentativa. Só plataformas com leitor de vínculo (sem o Bling)."""
    if integ.platform not in _ADAPTED_PLATFORMS or integ.platform == IntegrationPlatform.BLING:
        raise ValueError(f"sem leitor de vínculo: {integ.platform.value}")
    marca = ORIGEM_LEITURA.set(origem_leitura)
    # M-815: "Anúncios novos" (só Shopee e TikTok leem em parte; as outras, a conta inteira).
    marca_desde = LER_DESDE.set(desde)
    marca_novos = LEITURA_SO_NOVOS.set(so_novos)
    try:
        stats, pending = await _link_with_retry(session, job_id, integ)
    finally:
        LEITURA_SO_NOVOS.reset(marca_novos)
        LER_DESDE.reset(marca_desde)
        ORIGEM_LEITURA.reset(marca)
    leitura = stats.pop(CHAVE_LEITURA, None)
    return stats, pending, leitura


async def vincular_contas(
    job_id: UUID,
    integ_ids: list[UUID],
    summary: dict[str, Any],
    *,
    etapa: str | None = None,
    contar_processed: bool = True,
    por_conta: dict[UUID, dict[str, Any]] | None = None,
    origem_leitura: str = "vincular",
) -> None:
    """O motor do Vincular: lê as contas ao vivo, até AUTOLINK_CONCURRENCY ao
    mesmo tempo, cada uma na sua sessão, e soma em `summary` (de
    `novo_resumo_vincular`). Grava um detalhe por conta no job. Com
    `por_conta`, anota o resultado de cada conta ({'result': 'ok' | 'pending' |
    'deferred_to_listings_cron', 'error'}) — o Atualizar só grava a lista do
    ML/Shopee da conta cujo Vincular terminou 'ok'.

    Usado pelo botão Vincular / varredura das 10h (`run_auto_link`) e, desde
    17/11/2026, pelo botão Atualizar no fim da leitura das listas: ali os
    detalhes levam `etapa` e o `processed` (que lá conta contas lidas) não é
    mexido (`contar_processed=False`).

    `origem_leitura` (M-157) vai para a `listing_leituras` de cada conta lida:
    'vincular', 'varredura_10h', 'atualizar' ou 'atualizar_por_conta'."""
    sem = asyncio.Semaphore(AUTOLINK_CONCURRENCY)
    marca = {"etapa": etapa} if etapa else {}

    def _accumulate(stats: dict[str, Any]) -> None:
        somar_no_resumo(summary, stats)

    async def _run_one(integ_id: UUID) -> None:
        async with sem:
            async with session_scope() as sub_s:
                integ = await sub_s.get(Integration, integ_id)
                if integ is None:
                    return
                if integ.platform not in _ADAPTED_PLATFORMS:
                    # Carrefour etc: sem adapter direto → cai no cron de listings.
                    summary["skipped"] += 1
                    if por_conta is not None:
                        por_conta[integ_id] = {"result": "deferred_to_listings_cron"}
                    await _append_detail(
                        sub_s,
                        job_id,
                        {
                            **marca,
                            "integration_id": str(integ.id),
                            "integration_name": integ.name,
                            "platform": integ.platform.value,
                            "result": "deferred_to_listings_cron",
                            "note": "auto-link uses listings_import cron",
                        },
                    )
                    return
                stats, pending = await _link_with_retry(sub_s, job_id, integ)
                # M-157: o resumo da leitura das variações não entra nos
                # detalhes nem no resumo do job (ficam como eram).
                leitura = stats.pop(CHAVE_LEITURA, None)
                if contar_processed:
                    await _bump_processed(
                        sub_s,
                        job_id,
                        stats.get("created", 0) + stats.get("repointed", 0),
                    )
                if pending:
                    summary["pending_integrations"] += 1
                    summary["failed_integrations"] += 1
                    result = "pending"
                else:
                    summary["ok_integrations"] += 1
                    result = "ok"
                _accumulate(stats)
                if por_conta is not None:
                    por_conta[integ_id] = {"result": result, "error": stats.get("error")}
                    if leitura is not None:
                        por_conta[integ_id]["leitura"] = leitura
                await _append_detail(
                    sub_s,
                    job_id,
                    {
                        **marca,
                        "integration_id": str(integ.id),
                        "integration_name": integ.name,
                        "platform": integ.platform.value,
                        "result": result,
                        "pending": pending,
                        **stats,
                    },
                )

    # Fan-out: uma conta lenta/instável não segura as outras. Cada task tem
    # seu retry+backoff; uma que estoure de vez fica PENDENTE, nunca some.
    # return_exceptions: um erro inesperado numa conta (banco fora) só sobe
    # depois que TODAS terminaram — o Atualizar solta a trava do Flex logo
    # depois, e nenhuma conta pode estar gravando vínculo ainda.
    marca_origem = ORIGEM_LEITURA.set(origem_leitura)
    try:
        resultados = await asyncio.gather(
            *[_run_one(i) for i in integ_ids], return_exceptions=True
        )
    finally:
        ORIGEM_LEITURA.reset(marca_origem)
    for r in resultados:
        if isinstance(r, BaseException):
            raise r


async def run_auto_link(
    session: AsyncSession,
    *,
    job_id: UUID,
    integration_ids: list[UUID] | None,
    espelhar_lista: bool = False,
) -> None:
    job = (
        await session.execute(select(BackgroundJob).where(BackgroundJob.id == job_id))
    ).scalar_one_or_none()
    if job is None:
        logger.error("auto_link_job_missing", job_id=str(job_id))
        return

    job.status = BackgroundJobStatus.RUNNING
    job.started_at = _now()
    job.last_heartbeat_at = _now()
    # Rodada repetida pelo arq (reinício/publicação no meio): recomeça do zero.
    # Sem isto o `processed` relativo passava de 100% e o job ficava com o
    # finished_at/erro da rodada interrompida.
    job.processed = 0
    job.finished_at = None
    job.error = None

    stmt = select(Integration)
    if integration_ids:
        stmt = stmt.where(Integration.id.in_(integration_ids))
    integrations = (await session.execute(stmt)).scalars().all()

    job.total = len(integrations) or 1
    await session.commit()

    # Snapshot só os ids — cada task re-busca sua Integration na SUA sessão
    # (sessions SQLAlchemy não são compartilháveis entre tasks concorrentes).
    integ_ids = [i.id for i in integrations]

    summary = novo_resumo_vincular()
    # M-157: a varredura das 10h (worker) grava a leitura com o nome dela.
    gatilho = (job.payload or {}).get("trigger")
    origem = "varredura_10h" if gatilho == "varredura_diaria" else "vincular"

    try:
        await vincular_contas(job_id, integ_ids, summary, origem_leitura=origem)
        if espelhar_lista:
            await _espelhar_na_lista(job_id, integ_ids, summary)
        job.result = summary
        # FAILED só quando NENHUMA integração concluiu (nem ok, nem skipped) e há
        # pendentes. Senão SUCCEEDED — o parcial fica visível em
        # result.pending_integrations + nos detalhes por integração.
        if (
            summary["pending_integrations"] > 0
            and summary["ok_integrations"] == 0
            and summary["skipped"] == 0
        ):
            job.status = BackgroundJobStatus.FAILED
            job.error = (
                f"all {summary['pending_integrations']} integration(s) pending"
            )
        else:
            job.status = BackgroundJobStatus.SUCCEEDED
            if summary["pending_integrations"] > 0:
                total_adapted = (
                    summary["pending_integrations"] + summary["ok_integrations"]
                )
                job.error = (
                    f"{summary['pending_integrations']}/{total_adapted}"
                    " integration(s) pending"
                )
    except Exception as e:  # noqa: BLE001
        logger.exception("auto_link_failed", job_id=str(job_id))
        job.status = BackgroundJobStatus.FAILED
        job.error = f"{type(e).__name__}: {e}"[:1000]
    finally:
        # Timeout do arq e reinício do worker chegam como CancelledError, que
        # não é Exception: sem isto o job ficava 'running' para sempre na tela
        # (com finished_at preenchido) e o polling nunca terminava.
        if job.status in (BackgroundJobStatus.RUNNING, BackgroundJobStatus.PENDING):
            job.status = BackgroundJobStatus.FAILED
            job.error = "interrompido (timeout/reinício)"
        job.finished_at = _now()
        await _gravar_fim(session, job)


async def _espelhar_na_lista(
    job_id: UUID, integ_ids: list[UUID], summary: dict[str, Any]
) -> None:
    """Botão Vincular: espelha na aba Anúncios (listings.product_id) o produto
    dos vínculos vivos. Numa sessão PRÓPRIA e curta, com lock_timeout: um erro
    aqui (deadlock com a rodada da Shopee, que grava listings de 25 em 25)
    abortava a transação da sessão principal, o status final se perdia e o
    job ficava RUNNING prendendo a trava global. Falha vira
    `lista_anuncios_erro` e não derruba o job."""
    try:
        from app.services.produtos_botoes import espelhar_vinculos_na_lista

        async with session_scope() as s:
            await s.execute(text("SET LOCAL lock_timeout = '5s'"))
            resultado = await espelhar_vinculos_na_lista(s, integ_ids)
        # Só depois do commit: se o commit falhar, fica só o erro.
        summary["lista_anuncios"] = resultado
    except Exception as e:  # noqa: BLE001 — o espelho é extra; o vínculo já foi feito
        logger.exception("auto_link_espelho_falhou", job_id=str(job_id))
        summary["lista_anuncios_erro"] = f"{type(e).__name__}: {e}"[:300]


async def _gravar_fim(session: AsyncSession, job: BackgroundJob) -> None:
    """Grava o estado final do job. Se a sessão principal não consegue mais
    (transação abortada), grava por UPDATE numa sessão limpa — o job nunca
    pode ficar RUNNING sem dono, porque a trava de massa é global."""
    # Copia antes do commit: depois de um rollback o objeto expira e não dá
    # para lê-lo de novo sem ir ao banco.
    jid = job.id
    fim = {
        "status": job.status,
        "error": job.error,
        "result": job.result,
        "finished_at": job.finished_at,
    }
    try:
        await session.commit()
        return
    except Exception:  # noqa: BLE001
        logger.exception("auto_link_fim_commit_falhou", job_id=str(jid))
        await session.rollback()
    async with session_scope() as s:
        await s.execute(
            update(BackgroundJob).where(BackgroundJob.id == jid).values(**fim)
        )
