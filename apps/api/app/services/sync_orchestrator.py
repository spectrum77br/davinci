"""SyncOrchestrator skeleton — Fase 4a.

Pipeline:
    1. Acquire `pg_advisory_lock` for `user_id` (409 if busy).
    2. Iterate target products.
    3. For each product: load active `product_links`, dispatch by platform.
       - Bling: refresh-only (pulls source-of-truth stock from Bling, writes
         `products.stock` + `product_links.stock` — no outbound push yet).
       - ML/Shopee/Amazon/TikTok/Temu/Aliexpress: not implemented in 4a.
         Mark as `skipped` with `error_code='platform_not_implemented'`.
    4. Persist a `SyncLog` row per link processed.
    5. Heartbeat into `background_jobs` every N links.

Sub-phases 4b.* implement the real `MarketplaceClient` for each platform
without altering this orchestrator. The dispatch table reads `client_for(...)`
from `services.marketplaces.factory`, which raises `HTTPException(501)` for
unimplemented platforms — orchestrator catches that and writes `skipped`.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable
from uuid import UUID

import structlog
from fastapi import HTTPException
from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope

from app.models import (
    AlertSeverity,
    AlertType,
    BackgroundJob,
    BackgroundJobStatus,
    ImportProduct,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    ProductLink,
    Store,
    SyncLog,
    SyncLogAction,
)
from app.models.alert import ESCOPO_EQUIPE
from app.security.cipher import decrypt_json, encrypt_json
from app.services import (
    estoque_familia,
    estoque_virtual,
    produto_excluido_copia,
    saldo_lojas_erp,
    vinculo_saude,
)
from app.services.alerts import emit_alert
from app.services.job_details import append_job_detail
from app.services.marketplaces.base import SyncResult, SyncStatus
from app.services.marketplaces.bling import BlingClient, bling_e_o_erp, parse_bling_product
from app.services.marketplaces.factory import client_for
from app.services.metrics import time_sync
from app.services.vinculo_manual import eh_manual

logger = structlog.get_logger()

HEARTBEAT_EVERY = 25
DETAILS_MAX = 500
SYNC_ALL_CONCURRENCY = 8
# Bling is the source of truth — always fetch fresh stock before pushing to
# marketplaces, regardless of how recently we synced. The previous 24h cache
# kept sync_all cheap but caused stale stock on the table; the cron now pays
# the Bling rate-limit cost (handled by Bling client retry/backoff).
BLING_REFRESH_TTL_SECONDS = 0
# SSH delta #1: after the initial pass, re-sync products whose links came back
# RETRYABLE so transient marketplace blips (timeouts, 5xx) get a second chance
# without waiting for the next daily run. 30s pause before the first retry, 15s
# before each subsequent one — gives token refreshers and rate limits time to
# settle without dragging sync_all out.
MAX_RESYNC_ROUNDS = 3
RESYNC_WAIT_FIRST_SECONDS = 30
RESYNC_WAIT_SUBSEQUENT_SECONDS = 15
# Avisos do Bling que dizem que o CADASTRO do produto mudou (situação, nome, código). Os de saldo
# são virtual_stock.* e stock.*. Só estes ainda fazem o envio consultar o Bling quando o saldo das
# lojas vem do ERP (ver `_ler_erp`).
_AVISOS_DE_CADASTRO = ("product.", "produto.")


@dataclass(slots=True)
class OrchestratorReport:
    total_links: int = 0
    ok: int = 0
    skipped: int = 0
    retryable: int = 0
    fatal: int = 0
    requires_review: int = 0


def _status_to_link_status(s: SyncStatus) -> LinkSyncStatus:
    return {
        SyncStatus.OK: LinkSyncStatus.OK,
        SyncStatus.SKIPPED: LinkSyncStatus.SKIPPED,
        SyncStatus.RETRYABLE: LinkSyncStatus.RETRYABLE,
        SyncStatus.FATAL: LinkSyncStatus.FATAL,
        SyncStatus.REQUIRES_REVIEW: LinkSyncStatus.REQUIRES_REVIEW,
    }[s]


def _confirmed_bling_stock(result: SyncResult) -> bool:
    """Only a successful source read in this pass can authorize a new zero.

    A cached/skipped read or a response without stock is not confirmation,
    even when the local product happens to have stock=0.
    """
    return (
        result.status == SyncStatus.OK
        and result.qty_after is not None
        and (result.payload or {}).get("source") == "bling_refresh"
    )


# SKUs dos produtos que deram exceção guardados no resultado (a tela lista).
_AMOSTRA_FALHAS = 20


class SyncOrchestrator:
    def __init__(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        job: BackgroundJob | None = None,
        force_bling_refresh: bool = False,
        force: bool = False,
        incluir_mortos: bool = False,
        zerar: bool = False,
    ):
        self.session = session
        self.user_id = user_id
        self.job = job
        self.force_bling_refresh = force_bling_refresh
        # `force=True` bypasses marketplace-side safety guards (notably ML's
        # B1 zero-block). Used by the manual sync endpoint where the user
        # explicitly wants the marketplace to mirror Bling, even when that
        # means writing 0 on a link that previously had positive stock.
        self.force = force
        # Vínculo morto só entra quando a PESSOA manda sincronizar (botões de
        # Sincronizar do produto/anúncio): se der certo, ele revive. Webhook do
        # Bling, pedido, irmãos da família e sync_all usam `force` para passar
        # da trava de zero do ML, mas NÃO devem gastar chamada com anúncio morto.
        self.incluir_mortos = incluir_mortos
        # M-616 (08/12/2026): o anúncio recebe 0 seja qual for o saldo do produto — o vínculo
        # vai ser desfeito logo depois, porque o produto foi excluído no cadastro do ERP
        # (vinculo_manual.desfazer_por_produtos). Sem reler o Bling e sem seguir o SKU trocado.
        self.zerar = zerar
        self.report = OrchestratorReport()
        self._client_cache: dict[UUID, object] = {}
        # Total da familia por chave, so DENTRO de uma passada: evita repetir a
        # consulta para os 5 lotes do mesmo produto. Zerado no inicio de cada
        # `run` para nao carregar saldo velho de uma passada anterior.
        self._familia_cache: dict[str, int] = {}
        self._integration_cache: dict[UUID, Integration] = {}
        self._store_cache: dict[UUID, Store] = {}
        # A conta do Bling para reconferir 'E' sem vínculo (lida uma vez).
        self._integ_bling: list[Integration] | None = None
        # SSH delta #1 — populated by run_parallel after each pass so
        # run_with_retry knows which products to re-sync.
        self._last_round_retryable_ids: list[UUID] = []
        # SKU → produto (TODOS os produtos, de qualquer dono), montado só se um
        # anúncio aparecer com o SKU trocado (vinculo_saude / ml.update_stock).
        self._sku_index = None
        # Produtos que deram exceção no run_parallel (somados entre as rodadas
        # do run_with_retry). Antes sumiam calados e o job saía 'succeeded'.
        self.falhas_produto = 0
        # Quais (os primeiros SKUs): a tela mostra no resumo do Sincronizar.
        self.falhas_amostra: list[str] = []

    async def _produto_do_sku(self, sku: str) -> Product | None:
        """O único produto com este SKU (mesma regra do Vincular Automático:
        SKU em 2+ produtos é ambíguo e não move nada)."""
        if self._sku_index is None:
            from app.services.auto_link import _SkuIndex

            todos = (await self.session.execute(select(Product))).scalars().all()
            self._sku_index = _SkuIndex(list(todos))
        alvo, _motivo = self._sku_index.resolve(sku)
        return alvo

    async def _get_integration(self, integration_id: UUID) -> Integration:
        if integration_id in self._integration_cache:
            return self._integration_cache[integration_id]
        i = await self.session.get(Integration, integration_id)
        if i is None:
            raise LookupError(f"integration_not_found: {integration_id}")
        self._integration_cache[integration_id] = i
        return i

    async def _get_store(self, store_id: UUID | None) -> Store | None:
        if store_id is None:
            return None
        if store_id in self._store_cache:
            return self._store_cache[store_id]
        s = await self.session.get(Store, store_id)
        if s is not None:
            self._store_cache[store_id] = s
        return s

    async def _client(self, integration: Integration):
        if integration.id in self._client_cache:
            return self._client_cache[integration.id]
        creds = decrypt_json(integration.credentials)

        async def _persist_refresh(new_creds: dict) -> None:
            integration.credentials = encrypt_json(new_creds)
            exp = new_creds.get("expires_at")
            if exp:
                integration.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
            await self.session.commit()

        c = client_for(integration.platform, creds, on_token_refresh=_persist_refresh, integration_id=integration.id)
        self._client_cache[integration.id] = c
        return c

    async def _refresh_bling(self, product: Product, link: ProductLink) -> SyncResult:
        """Bling refresh-only path. Pull stock from Bling, write back to local
        product + link. No outbound stock push in 4a."""
        if not self.force_bling_refresh and link.last_sync_at is not None:
            age = (datetime.now(UTC) - link.last_sync_at).total_seconds()
            if age < BLING_REFRESH_TTL_SECONDS:
                return SyncResult(
                    status=SyncStatus.SKIPPED,
                    qty_before=link.stock,
                    qty_after=link.stock,
                    error_code="bling_refresh_cached",
                    error_detail=f"age={int(age)}s ttl={BLING_REFRESH_TTL_SECONDS}s",
                    payload={"source": "bling_refresh_cached"},
                )
        # Saldo das lojas pelo ERP: com a chave valendo o envio não consulta o Bling.
        pelo_erp = await self._ler_erp(product, link)
        if pelo_erp is not None:
            return pelo_erp
        integration = await self._get_integration(link.integration_id)
        client = await self._client(integration)
        if not isinstance(client, BlingClient):
            return SyncResult(
                status=SyncStatus.SKIPPED,
                error_code="not_bling_client",
            )
        try:
            bling_product_id = int(link.external_id)
        except (TypeError, ValueError):
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="invalid_external_id",
                error_detail=f"external_id={link.external_id!r}",
            )
        lido = await self._ler_bling(client, product, link, bling_product_id)
        if lido.error_code == "bling_get_product_failed":
            # O Bling avisou que o cadastro mudou e não respondeu à consulta: com a chave
            # valendo o envio não para por causa dele.
            pelo_erp = await self._ler_erp(product, link, bling_calado=True)
            if pelo_erp is not None:
                return pelo_erp
        return lido

    def _aviso_de_cadastro(self) -> bool:
        """Este envio nasceu de um aviso do Bling de que o CADASTRO do produto mudou (product.*),
        e não o saldo (virtual_stock.*, stock.*)."""
        dados = (self.job.payload or {}) if self.job is not None else {}
        evento = str(dados.get("event") or "")
        return dados.get("trigger") == "webhook_bling" and evento.startswith(_AVISOS_DE_CADASTRO)

    async def _ler_erp(
        self, product: Product, link: ProductLink | None, *, bling_calado: bool = False
    ) -> SyncResult | None:
        """Sem o Bling no envio (07/12/2026, Marco: "o Bling não pode fazer mais nada pós troca").

        Com a chave do saldo das lojas valendo e o ERP sabendo o código, o número e o que o envio
        precisa do cadastro (ativo ou não: inativo no ERP é 0) vêm do ERP, e o produto NÃO é
        consultado no Bling: Bling fora do ar ou no limite de chamadas não segura mais o envio.
        Vale como leitura confirmada da origem (`_confirmed_bling_stock`): o número foi lido do
        ERP há no máximo o prazo de `saldo_lojas_erp.VALIDADE_S` (o worker regrava a cada minuto).

        None = segue a consulta ao Bling de sempre:
          * a chave não vale ou o ERP não sabe o saldo do código;
          * produto excluído aqui ('E'): a reconferência no Bling é a de sempre (o ERP não
            revive produto do DaVinci enquanto os dois cadastros convivem; 07/12/2026, M-618:
            o "deleted" do cadastro do ERP segura o 'E' em `_reviver_se_voltou`, e quem põe o
            'E' é services/produto_excluido_copia);
          * o próprio Bling avisou que o cadastro do produto mudou (`_aviso_de_cadastro`): aí o
            Bling é lido, e só se ele não responder (`bling_calado`) o envio segue por aqui;
          * `BLING_API_BASE` aponta para o ERP (dia da troca): a "consulta ao Bling" já é ao
            ERP, pela API compatível, com nome, custo e situação de lá.
        Nome, preço, custo e categoria do espelho não são mexidos aqui."""
        if product.situacao == "E" or bling_e_o_erp():
            return None
        if not bling_calado and self._aviso_de_cadastro():
            return None
        do_erp = await saldo_lojas_erp.numero(
            product.sku,
            product.bling_product_id or (link.external_id if link is not None else None),
        )
        if do_erp is None:
            return None
        qty_before = link.stock if link is not None else product.stock
        saldo = do_erp.publicar
        if link is not None:
            link.stock = saldo
        if saldo != (product.stock or 0):
            self._esquecer_familia(product)
        product.stock = saldo
        return SyncResult(
            status=SyncStatus.OK,
            qty_before=qty_before,
            qty_after=saldo,
            payload={
                "source": "bling_refresh",
                "saldo": "erp",
                "lido": "erp",
                **({} if do_erp.ativo else {"inativo_no_erp": True}),
                **({"bling_calado": True} if bling_calado else {}),
            },
        )

    async def _ler_bling(
        self,
        client: BlingClient,
        product: Product,
        link: ProductLink | None,
        bling_product_id: int,
    ) -> SyncResult:
        """Lê o saldo no Bling e espelha no produto (e no vínculo Bling, se
        houver — sem vínculo é a reconferência de um 'E', ver
        `_excluido_sem_vinculo`)."""
        try:
            smart = await client.get_product_stock_smart(
                bling_product_id, sku=product.sku
            )
        except Exception as e:  # noqa: BLE001
            return SyncResult(
                status=SyncStatus.RETRYABLE,
                error_code="bling_get_product_failed",
                error_detail=str(e)[:500],
            )
        raw = smart.get("raw") or {}
        # If product was found via SKU search (deleted/inactive in Bling),
        # update the link's external_id to point to the active product.
        if smart.get("found_via") in ("sku_search", "sku_search_inactive"):
            if await self._sku_em_outro_ativo(product):
                # O SKU vivo já é de OUTRO produto do DaVinci: apontar este para
                # o mesmo id do Bling criaria dois produtos com um id só. Este
                # é a cópia velha — segue excluído, e o anúncio pede troca de
                # vínculo (revisão de 09/11/2026).
                smart = {"stock": 0, "raw": {}, "excluido": True, "duplicado": True}
            else:
                new_bling_id = smart.get("bling_product_id")
                if new_bling_id:
                    if link is not None:
                        link.external_id = str(new_bling_id)
                    product.bling_product_id = int(new_bling_id)
        if smart.get("excluido"):
            return self._marcar_excluido(product, link, smart)
        await self._reviver_se_voltou(product, smart)
        parsed = parse_bling_product(raw) if raw else {}
        new_stock = smart.get("stock") if smart.get("stock") is not None else parsed.get("stock")
        qty_before = link.stock if link is not None else product.stock
        if new_stock is None:
            return SyncResult(
                status=SyncStatus.SKIPPED,
                qty_before=qty_before,
                error_code="bling_stock_missing",
            )
        # SSH parity: clamp Bling stock to >= 0. Bling occasionally reports
        # negative balances (oversells, manual adjustments) but marketplaces
        # reject negative quantities, so a negative bling stock counts as 0
        # for both the local cache and the outbound push.
        clamped = max(0, int(new_stock))
        # Saldo das lojas pelo ERP (07/12/2026): com a chave valendo, o número que vai ao espelho
        # e às lojas é o Disponível do ERP. Só se chega aqui com a chave valendo quando o Bling
        # avisou mudança de cadastro, o produto é 'E' ou o Bling já é o ERP (ver `_ler_erp`).
        # None = a chave não vale ou o ERP não sabe o saldo deste código: segue o Bling.
        do_erp = await saldo_lojas_erp.numero(
            product.sku, product.bling_product_id or bling_product_id
        )
        if do_erp is not None:
            clamped = do_erp.publicar
        if link is not None:
            link.stock = clamped
        if clamped != (product.stock or 0):
            # O total da família guardado nesta passada ficou velho: o irmão
            # seguinte recalcula (pesa em família de 4 lotes, como a003).
            chave = estoque_familia.chave_familia(product.sku)
            if chave is not None:
                self._familia_cache.pop(chave, None)
        product.stock = clamped
        if parsed.get("min_stock") is not None:
            product.min_stock = int(parsed["min_stock"])
        if parsed.get("category"):
            product.category = parsed["category"]
        if parsed.get("observation"):
            product.observation = parsed["observation"]
        if parsed.get("bling_cost_price") is not None:
            product.bling_cost_price = parsed["bling_cost_price"]
            # Real-time: o MESMO custo fresco do Bling propaga agora pra
            # import_products.custo_bling (casado por SKU), na mesma
            # transação que atualiza products.bling_cost_price. Esse refresh
            # roda toda vez que o produto sincroniza (webhook de estoque,
            # sync manual), então a aba Importação acompanha o custo do
            # Bling na hora — o cron diário (run_sync_import_bling_costs)
            # fica só de safety-net. quantize HALF_UP p/ bater com o
            # func.round(.,2) do cron (custo_bling é Numeric(10,2)) e não
            # ficar pingando 1 centavo. IS DISTINCT FROM: só grava se mudou.
            new_custo = Decimal(str(parsed["bling_cost_price"])).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            await self.session.execute(
                update(ImportProduct)
                .where(
                    ImportProduct.sku == product.sku,
                    ImportProduct.custo_bling.is_distinct_from(new_custo),
                )
                .values(custo_bling=new_custo, updated_at=func.now())
                .execution_options(synchronize_session=False)
            )
        if parsed.get("price") is not None and not bling_e_o_erp():
            # No dia da troca quem responde é o ERP, que não tem preço no produto (0.0): o
            # espelho guarda o último preço em vez de zerar a cada envio.
            product.price = parsed["price"]
        if parsed.get("name"):
            product.name = parsed["name"]
        if parsed.get("image_url"):
            product.image_url = parsed["image_url"]
        return SyncResult(
            status=SyncStatus.OK,
            qty_before=qty_before,
            qty_after=clamped if do_erp is not None else int(new_stock),
            payload={"source": "bling_refresh", **({"saldo": "erp"} if do_erp is not None else {})},
        )

    def _esquecer_familia(self, product: Product) -> None:
        chave = estoque_familia.chave_familia(product.sku)
        if chave is not None:
            self._familia_cache.pop(chave, None)

    def _marcar_excluido(
        self, product: Product, link: ProductLink | None, smart: dict
    ) -> SyncResult:
        """O SKU saiu do Bling — apagado (404) ou na lixeira — e não há produto
        ativo com o mesmo código: o produto vira 'E' e os anúncios publicam 0
        (`saldo_publicavel`), em vez de ficarem para sempre com o número antigo
        (09/11/2026: 180 SKUs apagados com 274 anúncios parados desde maio).
        O espelho guarda o saldo que o Bling ainda informa (0 se apagado)."""
        qty_before = link.stock if link is not None else product.stock
        saldo = max(0, int(smart.get("stock") or 0))
        if product.situacao != "E":
            logger.info(
                "sku_excluido_no_bling",
                product_id=str(product.id),
                sku=product.sku,
                situacao_antes=product.situacao,
                apagado=not smart.get("raw"),
            )
            product.situacao = "E"
            self._esquecer_familia(product)
        product.stock = saldo
        if link is not None:
            link.stock = saldo
        if smart.get("duplicado"):
            motivo = "o SKU está em outro produto ativo do DaVinci, troque o vínculo"
        elif smart.get("raw"):
            motivo = "na lixeira do Bling"
        else:
            motivo = "apagado no Bling"
        return SyncResult(
            status=SyncStatus.OK,
            qty_before=qty_before,
            qty_after=saldo,
            error_code="sku_excluido",
            error_detail=f"{motivo}: os anúncios publicam 0",
            payload={"source": "bling_refresh", "excluido_no_bling": True},
        )

    async def _sku_em_outro_ativo(self, product: Product) -> bool:
        outro = (
            await self.session.execute(
                select(Product.id)
                .where(
                    func.lower(Product.sku) == (product.sku or "").strip().lower(),
                    Product.situacao == "A",
                    Product.id != product.id,
                )
                .limit(1)
            )
        ).scalars().all()
        return bool(outro)

    async def _reviver_se_voltou(self, product: Product, smart: dict) -> None:
        """Produto 'E' aqui que o Bling diz estar vivo de novo: volta a publicar
        estoque. Achado por SKU num produto ativo → 'A' (o caso do SKU em outro
        produto ativo do DaVinci já virou excluído em `_ler_bling`). Lido
        direto como ativo/inativo → espelha.

        07/12/2026 (M-618): o código excluído no cadastro do ERP ("deleted") fica 'E' mesmo
        com o Bling dizendo que está vivo — a trava única
        (`produto_excluido_copia.pode_voltar`); o anúncio continua com 0."""
        if product.situacao != "E":
            return
        if smart.get("found_via") in ("sku_search", "sku_search_inactive"):
            nova = "A"
        else:
            nova = ((smart.get("raw") or {}).get("situacao") or "").upper()[:1]
            if nova not in ("A", "I"):
                return
        if not await produto_excluido_copia.pode_voltar(product.sku):
            logger.info(
                "sku_voltou_no_bling_excluido_no_erp",
                product_id=str(product.id),
                sku=product.sku,
                situacao=nova,
            )
            return
        logger.info(
            "sku_voltou_no_bling", product_id=str(product.id), sku=product.sku, situacao=nova
        )
        product.situacao = nova
        self._esquecer_familia(product)

    async def _integracao_bling(self) -> Integration | None:
        if self._integ_bling is None:
            self._integ_bling = (
                await self.session.execute(
                    select(Integration)
                    .where(
                        Integration.platform == IntegrationPlatform.BLING,
                        Integration.archived_at.is_(None),
                    )
                    .order_by(Integration.created_at)
                    .limit(1)
                )
            ).scalars().all()
        return self._integ_bling[0] if self._integ_bling else None

    async def _excluido_sem_vinculo(self, product: Product) -> tuple[bool, bool]:
        """(falhou, zero_confirmado) de um produto SEM vínculo Bling nesta
        passada. Só o 'E' muda algo: antes de zerar, confere no Bling pelo id
        do produto (SKU recriado no Bling com id novo volta a vender — revisão
        de 09/11/2026). Sem id ou sem conta do Bling, vale o 'E' do DaVinci;
        Bling fora do ar não zera nem publica."""
        if product.situacao != "E":
            return False, False
        integ = await self._integracao_bling() if product.bling_product_id else None
        client = await self._client(integ) if integ is not None else None
        if not isinstance(client, BlingClient):
            return False, True
        r = await self._ler_bling(client, product, None, int(product.bling_product_id))
        logger.info(
            "sku_excluido_reconferido",
            product_id=str(product.id),
            sku=product.sku,
            status=r.status.value,
            situacao=product.situacao,
        )
        return r.status in (SyncStatus.FATAL, SyncStatus.RETRYABLE), _confirmed_bling_stock(r)

    async def _tratar_sku_trocado(
        self,
        client,
        product: Product,
        link: ProductLink,
        qty: int,
        result: SyncResult,
        bling_store_id,
        *,
        sem_virtual: int | None = None,
    ) -> SyncResult:
        """O anúncio agora tem outro SKU (trocado dentro do marketplace).
        Se esse SKU é de exatamente um produto, o vínculo MUDA para ele e o
        anúncio recebe o estoque dele. Se não (SKU sem produto ou em 2+
        produtos), fica onde está e recebe o estoque de antes — exatamente o
        comportamento antigo — com o aviso `sku_divergente` na tela."""
        sku_atual = (result.payload or {}).get("sku_atual") or ""
        link.external_sku = sku_atual or link.external_sku
        # M-158: vínculo escolhido à mão não muda de produto pelo SKU da loja
        # (o envio normal já não pede a conferência para ele; isto é a segunda
        # trava) — recebe o estoque do produto dele, como o "sem destino".
        alvo = (
            await self._produto_do_sku(sku_atual) if sku_atual and not eh_manual(link) else None
        )
        if alvo is not None and alvo.id != product.id:
            de = product.sku
            # M-159: o virtual é da LINHA do vínculo — vale também para o produto novo. M-705: o
            # produto novo sem registro no Estoque (Ligado) sobe ao _process_link (não envia).
            qty_novo, sem_virtual_novo = await estoque_virtual.numero_para_o_anuncio(
                self.session, alvo, link, cache=self._familia_cache
            )
            link.product_id = alvo.id
            novo = await client.update_stock(
                link, qty_novo, bling_store_id=bling_store_id,
                force=self.force or (qty_novo == 0 and alvo.situacao == "E"),
                sku_esperado=alvo.sku,
            )
            logger.info(
                "vinculo_movido_por_sku", link_id=str(link.id), de=de, para=alvo.sku,
                status=novo.status.value,
            )
            if novo.status == SyncStatus.OK:
                novo.error_code = "sku_movido"
                novo.error_detail = f"anúncio trocou de SKU: {de} → {alvo.sku}"
            novo.payload = {
                **(novo.payload or {}), "sku_novo": alvo.sku, "sku_antigo": de,
                "requested_stock": qty_novo,
                **estoque_virtual.marca_no_payload(link, sem_virtual_novo),
            }
            return novo
        # Sem para onde mover: comportamento antigo (estoque do produto do
        # vínculo), com aviso.
        antigo = await client.update_stock(
            link, qty, bling_store_id=bling_store_id, force=self.force, sku_esperado=None
        )
        if antigo.status == SyncStatus.OK and eh_manual(link):
            antigo.error_code = "sku_divergente"
            antigo.error_detail = (
                f"anúncio com SKU {sku_atual}: vínculo manual, fica no produto escolhido"
            )
        elif antigo.status == SyncStatus.OK:
            antigo.error_code = "sku_divergente"
            antigo.error_detail = (
                f"anúncio com SKU {sku_atual}, que "
                + ("está em mais de um produto" if self._sku_index and
                   self._sku_index.resolve(sku_atual)[1] == "ambiguo" else "não existe no DaVinci")
            )
        antigo.payload = {
            **(antigo.payload or {}), "requested_stock": qty,
            **estoque_virtual.marca_no_payload(link, sem_virtual),
        }
        return antigo

    async def _atualizar_saude(self, link: ProductLink, result: SyncResult) -> None:
        """Morto quando o marketplace diz que o anúncio acabou; vivo de novo
        quando um envio dá certo. Também guarda o SKU atual lido do anúncio."""
        if link.platform == IntegrationPlatform.BLING:
            return
        sku_atual = (result.payload or {}).get("sku_atual")
        if sku_atual:
            link.external_sku = sku_atual
        if vinculo_saude.eh_duplicado(link.morto_motivo):
            return
        if result.status == SyncStatus.OK:
            link.morto_desde = None
            link.morto_motivo = None
            return
        if result.error_code == "vinculo_morto":
            return
        motivo = vinculo_saude.motivo_morto(
            link.platform.value, result.error_code, result.error_detail
        )
        if not motivo:
            return
        if (
            link.morto_desde is None
            and vinculo_saude.precisa_carencia(motivo)
            and await self._teve_envio_certo_recente(link.id)
        ):
            return
        link.morto_motivo = motivo
        if link.morto_desde is None:
            link.morto_desde = datetime.now(UTC)

    async def _teve_envio_certo_recente(self, link_id: UUID) -> bool:
        desde = datetime.now(UTC) - timedelta(hours=vinculo_saude.CARENCIA_HORAS)
        achou = await self.session.execute(
            select(SyncLog.id)
            .where(
                SyncLog.product_link_id == link_id,
                SyncLog.status == LinkSyncStatus.OK,
                SyncLog.created_at >= desde,
            )
            .limit(1)
        )
        return achou.first() is not None

    async def _process_link(
        self,
        product: Product,
        link: ProductLink,
        *,
        skip_non_bling: bool = False,
        bling_stock_confirmed: bool = False,
    ) -> SyncResult:
        store = await self._get_store(link.store_id)
        bling_store_id = store.bling_store_id if store is not None else None  # type: ignore[attr-defined]
        requested_stock: int | None = None
        marca_virtual: dict[str, int] = {}

        async with time_sync(link.platform.value) as bucket:
            if link.platform == IntegrationPlatform.BLING:
                action = SyncLogAction.REFRESH_BLING
                result = await self._refresh_bling(product, link)
            elif skip_non_bling:
                action = SyncLogAction.UPDATE_STOCK
                result = SyncResult(
                    status=SyncStatus.SKIPPED,
                    error_code="bling_refresh_failed_no_push",
                    error_detail="local stock stale; refusing to push to marketplace",
                )
            elif link.morto_desde is not None and not self.incluir_mortos:
                # Anúncio que o marketplace já disse que morreu: não gasta
                # chamada (eram ~35 mil por dia). O botão de sincronizar do
                # produto ainda tenta — se der certo, revive.
                action = SyncLogAction.UPDATE_STOCK
                result = SyncResult(
                    status=SyncStatus.SKIPPED,
                    qty_before=link.stock,
                    error_code="vinculo_morto",
                    error_detail=link.morto_motivo,
                )
            else:
                action = SyncLogAction.UPDATE_STOCK
                try:
                    integration = await self._get_integration(link.integration_id)
                    if integration.archived_at is not None:
                        # Conta arquivada (loja suspensa tirada de circulação em
                        # Lojas): o sync para de mirá-la. SKIPPED — não é falha,
                        # não dispara alerta nem conta como erro no job.
                        result = SyncResult(
                            status=SyncStatus.SKIPPED,
                            qty_before=product.stock,
                            qty_after=product.stock,
                            error_code="archived",
                            error_detail="conta arquivada — sync pausado",
                        )
                    elif integration.vacation_mode:
                        # "Modo férias" ligado: não empurra estoque pra esta
                        # conta. Freeze — o marketplace mantém o último estoque
                        # enviado. SKIPPED (não é falha) pra não disparar alerta
                        # nem contar como erro no relatório do job.
                        result = SyncResult(
                            status=SyncStatus.SKIPPED,
                            qty_before=product.stock,
                            qty_after=product.stock,
                            error_code="vacation_mode",
                            error_detail="modo férias ativo — push de estoque pausado",
                        )
                    else:
                        client = await self._client(integration)
                        # Negative product.stock can leak in from direct DB writes
                        # or older imports — guard at the push site too so the
                        # clamp is enforced even if `_refresh_bling` didn't run
                        # this pass (e.g. webhook-fed stock).
                        # O numero PUBLICADO pode ser o total da familia (mesmo
                        # produto nos outros lotes de venda) quando a soma esta
                        # ligada; desligada, e o saldo do proprio produto, igual
                        # a sempre. De onde a peca sai na venda nao muda aqui.
                        # M-159: com o estoque virtual do vínculo ligado, o
                        # anúncio recebe o menor entre isso e o número escolhido
                        # (ponto único: services/estoque_virtual.py); desligado,
                        # `qty` é exatamente o de sempre.
                        try:
                            qty, sem_virtual = await estoque_virtual.numero_para_o_anuncio(
                                self.session, product, link, cache=self._familia_cache
                            )
                        except saldo_lojas_erp.SemRegistroNoEstoqueError:
                            # M-705, Ligado: código sem registro no Estoque — não envia, o
                            # anúncio fica com o último número ("zerar" manda 0 como sempre).
                            if not self.zerar:
                                raise
                            qty, sem_virtual = 0, 0
                        if self.zerar:
                            qty = 0
                        requested_stock = qty
                        marca_virtual = estoque_virtual.marca_no_payload(link, sem_virtual)
                        # Always push to the marketplace — SSH parity. The earlier
                        # "verify-before-send" optimization (skip when link.stock
                        # equals qty + last_sync_status=OK) was removed because
                        # external edits to the marketplace can drift link.stock
                        # without us noticing, and operators expect "sincronizar"
                        # to actually call the API every time.
                        # M-158: o vínculo manual tem SKU diferente de propósito
                        # — sem a conferência, o ML não devolve `sku_trocado`.
                        extra = (
                            {"sku_esperado": product.sku}
                            if link.platform == IntegrationPlatform.ML
                            and not eh_manual(link)
                            and not self.zerar
                            else {}
                        )
                        result = await client.update_stock(  # type: ignore[union-attr]
                            link, qty, bling_store_id=bling_store_id,
                            # A confirmed Bling sellout must reach Magalu/ML
                            # even when the cached link still has stock. Other platforms
                            # and manual/webhook force retain their behavior.
                            force=self.force or (
                                link.platform in {
                                    IntegrationPlatform.MAGALU, IntegrationPlatform.ML
                                }
                                and qty == 0
                                and bling_stock_confirmed
                            ),
                            **extra,
                        )
                        if (
                            product.situacao == "E"
                            and qty == 0
                            and result.status == SyncStatus.OK
                            and not result.error_code
                        ):
                            # Marca do zero por exclusão: se o SKU voltar a
                            # valer por fora (refresh, importador), a varredura
                            # das 03:00 volta neste anúncio e republica.
                            result.error_code = "sku_excluido"
                            result.error_detail = "SKU excluído: anúncio com 0"
                        if result.error_code == "sku_trocado":
                            # The replacement SKU can have a different quantity.
                            # Its result records the quantity actually requested.
                            requested_stock = None
                            marca_virtual = {}
                            result = await self._tratar_sku_trocado(
                                client, product, link, qty, result, bling_store_id,
                                sem_virtual=sem_virtual,
                            )
                except saldo_lojas_erp.SemRegistroNoEstoqueError:
                    result = SyncResult(
                        status=SyncStatus.SKIPPED,
                        qty_before=link.stock,
                        qty_after=link.stock,
                        error_code="sem_registro_estoque",
                        error_detail="código sem registro no Estoque: fica o último número",
                    )
                except HTTPException as e:
                    code = "platform_not_implemented" if e.status_code == 501 else "http_error"
                    result = SyncResult(
                        status=SyncStatus.SKIPPED,
                        error_code=code,
                        error_detail=str(e.detail)[:500],
                    )
                except Exception as e:  # noqa: BLE001
                    result = SyncResult(
                        status=SyncStatus.FATAL,
                        error_code="orchestrator_exception",
                        error_detail=str(e)[:500],
                    )

            bucket.set(result.status.value)
            if result.error_code:
                bucket.error(result.error_code)

        if requested_stock is not None:
            result.payload = {**(result.payload or {}), "requested_stock": requested_stock}
        if marca_virtual:
            # Só com o virtual ligado (desligado o payload fica igual ao de hoje).
            result.payload = {**(result.payload or {}), **marca_virtual}

        self._tally(result.status)
        await self._atualizar_saude(link, result)
        link.last_sync_status = _status_to_link_status(result.status)
        link.last_sync_at = datetime.now(UTC)
        link.last_error = (
            f"{result.error_code}: {result.error_detail}"
            if result.error_code or result.error_detail
            else None
        )
        # Mirror the marketplace-side value into our cached `link.stock` so
        # subsequent UI reads (which page through /api/products) reflect the
        # just-pushed quantity instead of the stale pre-sync value. For
        # bling refresh this is already set inside `_refresh_bling`.
        if (
            result.status == SyncStatus.OK
            and result.qty_after is not None
            and link.platform != IntegrationPlatform.BLING
        ):
            link.stock = int(result.qty_after)

        await self._emit_link_alerts(product, link, result)

        await self._append_detail(
            {
                "product_id": str(link.product_id or product.id),
                "sku": (result.payload or {}).get("sku_novo") or product.sku,
                "platform": link.platform.value,
                "integration_id": str(link.integration_id),
                "external_id": link.external_id,
                "action": action.value,
                "status": result.status.value,
                "qty_before": result.qty_before,
                "qty_after": result.qty_after,
                "error_code": result.error_code,
                "error_detail": (result.error_detail or "")[:200] or None,
            }
        )

        self.session.add(
            SyncLog(
                user_id=self.user_id,
                job_id=self.job.id if self.job else None,
                product_id=link.product_id or product.id,
                product_link_id=link.id,
                integration_id=link.integration_id,
                store_id=link.store_id,
                platform=link.platform,
                action=action,
                status=link.last_sync_status,
                qty_before=result.qty_before,
                qty_after=result.qty_after,
                error_code=result.error_code,
                error_detail=result.error_detail,
                payload=result.payload,
            )
        )
        return result

    async def _emit_link_alerts(
        self, product: Product, link: ProductLink, result: SyncResult
    ) -> None:
        """B5/B3: surface banned (REQUIRES_REVIEW) and FATAL outcomes as alerts.
        Dedupe per (product, link) so re-runs collapse.

        M-19 (23/11/2026): alerta de anúncio é da EQUIPE da loja do vínculo
        (integração → loja), não de quem rodou o sync: vê a equipe e o
        administrador, um alerta por vínculo. O `user_id` não muda quem vê
        (M-20: o Telegram de quem rodou saiu)."""
        loja = {
            "escopo": ESCOPO_EQUIPE,
            "integration_id": link.integration_id,
            "plataforma": link.platform.value,
        }
        if result.status == SyncStatus.REQUIRES_REVIEW:
            classification = (result.payload or {}).get("shopee_classification")
            if classification == "banned" or link.platform == IntegrationPlatform.SHOPEE:
                await emit_alert(
                    self.session,
                    user_id=self.user_id,
                    type=AlertType.LISTING_BANNED,
                    severity=AlertSeverity.ERROR,
                    title=f"Anúncio banido — {link.platform.value}: {product.sku}",
                    message=(result.error_detail or result.error_code or "")[:500] or None,
                    payload={
                        "product_id": str(product.id),
                        "link_id": str(link.id),
                        "platform": link.platform.value,
                        "error_code": result.error_code,
                    },
                    dedupe_key=f"listing_banned:{link.id}",
                    **loja,
                )
            else:
                await emit_alert(
                    self.session,
                    user_id=self.user_id,
                    type=AlertType.REQUIRES_REVIEW,
                    severity=AlertSeverity.WARNING,
                    title=f"Revisão necessária — {link.platform.value}: {product.sku}",
                    message=(result.error_detail or result.error_code or "")[:500] or None,
                    payload={
                        "product_id": str(product.id),
                        "link_id": str(link.id),
                        "platform": link.platform.value,
                        "error_code": result.error_code,
                    },
                    dedupe_key=f"requires_review:{link.id}",
                    **loja,
                )
        elif (
            result.status == SyncStatus.SKIPPED
            and (result.payload or {}).get("erro_de_conta") is True
        ):
            # Erro da CONTA (token vencido, permissão, IP fora da lista — hoje
            # só a Temu marca): o vínculo não vira FATAL (sairia do webhook) e
            # o aviso é UM por conta e por dia, não um por anúncio.
            await emit_alert(
                self.session,
                user_id=self.user_id,
                type=AlertType.SYNC_FAILURE,
                severity=AlertSeverity.ERROR,
                title=f"Conta {link.platform.value} sem acesso — envio de estoque parado",
                message=(result.error_detail or result.error_code or "")[:500] or None,
                payload={
                    "integration_id": str(link.integration_id),
                    "platform": link.platform.value,
                    "error_code": result.error_code,
                },
                dedupe_key=(
                    f"erro_conta:{link.integration_id}:{result.error_code}:"
                    f"{datetime.now(UTC).date().isoformat()}"
                ),
                **loja,
            )
        elif result.status == SyncStatus.FATAL:
            await emit_alert(
                self.session,
                user_id=self.user_id,
                type=AlertType.SYNC_FAILURE,
                severity=AlertSeverity.ERROR,
                title=f"Falha sync — {link.platform.value}: {product.sku}",
                message=(result.error_detail or result.error_code or "")[:500] or None,
                payload={
                    "product_id": str(product.id),
                    "link_id": str(link.id),
                    "platform": link.platform.value,
                    "error_code": result.error_code,
                },
                dedupe_key=f"sync_failure:{link.id}",
                **loja,
            )

    def _tally(self, s: SyncStatus) -> None:
        self.report.total_links += 1
        if s == SyncStatus.OK:
            self.report.ok += 1
        elif s == SyncStatus.SKIPPED:
            self.report.skipped += 1
        elif s == SyncStatus.RETRYABLE:
            self.report.retryable += 1
        elif s == SyncStatus.FATAL:
            self.report.fatal += 1
        elif s == SyncStatus.REQUIRES_REVIEW:
            self.report.requires_review += 1

    async def _append_detail(self, entry: dict) -> None:
        if self.job is None:
            return
        # One cheap INSERT into background_job_details instead of rewriting the
        # job row's JSONB array. No row-lock on the hot job row → the 8 parallel
        # sub-orchestrators (run_parallel) no longer serialize. No commit here:
        # the caller batches the commit with its progress flush (per product in
        # run_parallel, per heartbeat in run) so we never pay a round-trip per
        # link. The `processed` counter is bumped separately (_bump_processed /
        # _heartbeat), not inline with each detail.
        await append_job_detail(self.session, self.job.id, entry)

    async def _bump_processed(self, n: int) -> None:
        """Advance the job's `processed` counter by `n` with a *relative*
        UPDATE so the parallel sub-orchestrators (each in its own session)
        accumulate without clobbering each other. A cheap integer bump — no
        JSONB, the row lock is held for microseconds — replacing the per-link
        JSONB rewrite that used to serialize the fan-out. Does not commit; the
        caller's commit flushes it along with the batched detail rows."""
        if self.job is None or n <= 0:
            return
        await self.session.execute(
            update(BackgroundJob)
            .where(BackgroundJob.id == self.job.id)
            .values(
                processed=BackgroundJob.processed + n,
                last_heartbeat_at=func.now(),
            )
        )

    async def _heartbeat(self, processed: int) -> None:
        if self.job is None:
            return
        await self.session.execute(
            update(BackgroundJob)
            .where(BackgroundJob.id == self.job.id)
            .values(processed=processed, last_heartbeat_at=datetime.now(UTC))
        )
        await self.session.commit()

    async def run(
        self,
        products: Iterable[Product],
        *,
        only_link_ids: list[UUID] | None = None,
    ) -> OrchestratorReport:
        if self.job is not None:
            self.job.status = BackgroundJobStatus.RUNNING
            self.job.started_at = datetime.now(UTC)
            await self.session.commit()

        self._familia_cache.clear()
        link_filter = set(only_link_ids) if only_link_ids else None

        processed = 0
        for product in products:
            stmt = select(ProductLink).where(ProductLink.product_id == product.id)
            if not self.incluir_mortos:
                # Vínculo morto nem entra na passada (sem chamada, sem SyncLog).
                stmt = stmt.where(ProductLink.morto_desde.is_(None))
            links = (await self.session.execute(stmt)).scalars().all()
            if link_filter is not None:
                # Filtro em Python, não `IN (...)`: ver run_parallel.
                links = [vinc for vinc in links if vinc.id in link_filter]
            bling_links = [l for l in links if l.platform == IntegrationPlatform.BLING]
            other_links = [l for l in links if l.platform != IntegrationPlatform.BLING]
            bling_failed = False
            bling_stock_confirmed = bool(bling_links)
            for link in bling_links:
                r = await self._process_link(product, link)
                bling_stock_confirmed = bling_stock_confirmed and _confirmed_bling_stock(r)
                if r.status in (SyncStatus.FATAL, SyncStatus.RETRYABLE):
                    bling_failed = True
                processed += 1
                if processed % HEARTBEAT_EVERY == 0:
                    await self._heartbeat(processed)
            if not bling_links and other_links and not self.zerar:
                bling_failed, bling_stock_confirmed = await self._excluido_sem_vinculo(product)
            for link in other_links:
                await self._process_link(
                    product, link,
                    skip_non_bling=bling_failed or (
                        link.platform in {IntegrationPlatform.MAGALU, IntegrationPlatform.ML}
                        and bool(bling_links)
                        and not bling_stock_confirmed
                    ),
                    bling_stock_confirmed=bling_stock_confirmed,
                )
                processed += 1
                if processed % HEARTBEAT_EVERY == 0:
                    await self._heartbeat(processed)

        await self.session.commit()

        if self.job is not None:
            self.job.status = BackgroundJobStatus.SUCCEEDED
            self.job.processed = processed
            self.job.finished_at = datetime.now(UTC)
            self.job.result = {
                "total_links": self.report.total_links,
                "ok": self.report.ok,
                "skipped": self.report.skipped,
                "retryable": self.report.retryable,
                "fatal": self.report.fatal,
                "requires_review": self.report.requires_review,
            }
            await self.session.commit()
        logger.info(
            "sync_orchestrator_done",
            **(self.job.result if self.job else asdict(self.report)),
        )
        return self.report

    async def run_parallel(
        self,
        product_ids: list[UUID],
        *,
        only_link_ids: list[UUID] | None = None,
        concurrency: int = SYNC_ALL_CONCURRENCY,
        finalizar: bool = True,
    ) -> OrchestratorReport:
        """Parallel variant of `run()` for sync_all-style runs.

        Each product is processed inside its own AsyncSession (SQLAlchemy
        sessions are not safe to share across tasks) and the per-link
        bookkeeping (`details`, `processed`, `last_heartbeat_at`) writes to
        the job row via atomic JSONB SQL — so a semaphore-capped fan-out
        is safe.

        The job ORM object on this orchestrator is updated only for
        start/finish bookkeeping. Per-link mutations happen in the sub-
        sessions and are immediately visible to other tasks via the DB.

        `finalizar=False` (rodadas do run_with_retry): grava só o `result` da
        rodada, sem SUCCEEDED nem finished_at, e não sobrescreve o started_at
        da primeira rodada. Antes o job aparecia 'concluído' entre as rodadas
        de nova tentativa, e isso abria a trava de massa durante a espera.
        """
        if self.job is not None:
            self.job.status = BackgroundJobStatus.RUNNING
            if finalizar or self.job.started_at is None:
                self.job.started_at = datetime.now(UTC)
            # Note: do not overwrite job.total here. The caller (e.g.
            # sync_all_run worker) pre-counts links so processed/total
            # stays a real ratio. If unset, leave it as-is.
            await self.session.commit()
        # Detach the job from the parent session so sub-sessions don't
        # contend on the same row in cached ORM state. Sub-orchestrators
        # rely on atomic SQL for job writes.
        job_id = self.job.id if self.job is not None else None
        user_id = self.user_id
        sem = asyncio.Semaphore(concurrency)
        link_filter = set(only_link_ids) if only_link_ids else None
        falhas_rodada = 0
        falhas_ids: list[UUID] = []

        async def process_one(pid: UUID) -> OrchestratorReport | None:
            nonlocal falhas_rodada
            async with sem:
                try:
                    async with session_scope() as sub_s:
                        p = await sub_s.get(Product, pid)
                        if p is None:
                            return None
                        stmt = select(ProductLink).where(
                            ProductLink.product_id == p.id
                        )
                        if not self.incluir_mortos:
                            stmt = stmt.where(ProductLink.morto_desde.is_(None))
                        links = (await sub_s.execute(stmt)).scalars().all()
                        if link_filter is not None:
                            # Filtro em Python, não `IN (...)`: com todas as
                            # contas a lista passa de 32.767 ids, o limite de
                            # parâmetros do asyncpg, e TODO produto dava erro
                            # (05/11/2026, job c89ad1cc: 33.731 vínculos, 0
                            # enviados e 'succeeded'). A consulta por produto
                            # já é pequena.
                            links = [vinc for vinc in links if vinc.id in link_filter]

                        sub_job = (
                            await sub_s.get(BackgroundJob, job_id)
                            if job_id is not None
                            else None
                        )
                        sub_orch = SyncOrchestrator(
                            sub_s,
                            user_id=user_id,
                            job=sub_job,
                            force_bling_refresh=self.force_bling_refresh,
                            force=self.force,
                            incluir_mortos=self.incluir_mortos,
                        )

                        bling_links = [
                            l for l in links
                            if l.platform == IntegrationPlatform.BLING
                        ]
                        other_links = [
                            l for l in links
                            if l.platform != IntegrationPlatform.BLING
                        ]
                        bling_failed = False
                        bling_stock_confirmed = bool(bling_links)
                        for link in bling_links:
                            r = await sub_orch._process_link(p, link)
                            bling_stock_confirmed = (
                                bling_stock_confirmed and _confirmed_bling_stock(r)
                            )
                            if r.status in (
                                SyncStatus.FATAL,
                                SyncStatus.RETRYABLE,
                            ):
                                bling_failed = True
                        if not bling_links and other_links:
                            (
                                bling_failed,
                                bling_stock_confirmed,
                            ) = await sub_orch._excluido_sem_vinculo(p)
                        for link in other_links:
                            await sub_orch._process_link(
                                p, link,
                                skip_non_bling=bling_failed or (
                                    link.platform in {
                                        IntegrationPlatform.MAGALU, IntegrationPlatform.ML
                                    }
                                    and bool(bling_links)
                                    and not bling_stock_confirmed
                                ),
                                bling_stock_confirmed=bling_stock_confirmed,
                            )
                        # Advance the shared job's processed counter once per
                        # product (relative bump, atomic across tasks) and let
                        # this commit flush it together with the product's
                        # batched detail rows + link/SyncLog writes.
                        await sub_orch._bump_processed(
                            len(bling_links) + len(other_links)
                        )
                        await sub_s.commit()
                        return sub_orch.report
                except Exception as e:  # noqa: BLE001
                    falhas_rodada += 1
                    falhas_ids.append(pid)
                    logger.exception(
                        "sync_parallel_product_failed",
                        product_id=str(pid),
                        err=str(e),
                    )
                    return None

        tasks = [process_one(pid) for pid in product_ids]
        round_start = datetime.now(UTC)
        results = await asyncio.gather(*tasks, return_exceptions=False)
        self.falhas_produto += falhas_rodada
        falta = _AMOSTRA_FALHAS - len(self.falhas_amostra)
        if falhas_ids and falta > 0:
            try:
                skus = (
                    await self.session.execute(
                        select(Product.sku).where(Product.id.in_(falhas_ids[:falta]))
                    )
                ).scalars().all()
                self.falhas_amostra += [x for x in skus if x not in self.falhas_amostra]
            except Exception:  # noqa: BLE001 — a amostra é só para a tela
                logger.warning("sync_falhas_amostra_falhou", n=len(falhas_ids))

        for r in results:
            if r is None:
                continue
            self.report.total_links += r.total_links
            self.report.ok += r.ok
            self.report.skipped += r.skipped
            self.report.retryable += r.retryable
            self.report.fatal += r.fatal
            self.report.requires_review += r.requires_review

        # SSH delta #1 — collect products whose links came back RETRYABLE in
        # this pass so run_with_retry can re-sync just those. Filter by
        # round_start so a prior round's noise doesn't carry over.
        retryable_rows = (
            await self.session.execute(
                select(ProductLink.product_id)
                .where(
                    and_(
                        ProductLink.product_id.in_([pid for pid in product_ids]),
                        ProductLink.last_sync_status == LinkSyncStatus.RETRYABLE,
                        ProductLink.last_sync_at >= round_start,
                    )
                )
                .distinct()
            )
        ).all()
        self._last_round_retryable_ids = [row[0] for row in retryable_rows]

        if self.job is not None:
            if finalizar:
                self.job.status = BackgroundJobStatus.SUCCEEDED
                self.job.finished_at = datetime.now(UTC)
            self.job.result = self._resultado()
            await self.session.commit()

        return self.report

    async def _falhar_job(self, job_id: UUID | None, e: BaseException) -> None:
        """Marca o job FAILED numa sessão limpa (a do orquestrador pode estar
        com a transação abortada). Só mexe em job ainda não terminado."""
        if job_id is None:
            return
        erro = (
            "interrompido (timeout/reinício)"
            if isinstance(e, asyncio.CancelledError)
            else f"{type(e).__name__}: {e}"[:1000]
        )
        try:
            async with session_scope() as s:
                await s.execute(
                    update(BackgroundJob)
                    .where(
                        BackgroundJob.id == job_id,
                        BackgroundJob.finished_at.is_(None),
                    )
                    .values(
                        status=BackgroundJobStatus.FAILED,
                        error=erro,
                        finished_at=func.now(),
                        result=self._resultado(),
                    )
                )
        except Exception:  # noqa: BLE001
            logger.exception("sync_falhar_job_falhou", job_id=str(job_id))

    def _resultado(self) -> dict:
        """O `job.result` do sync em massa (contadores do relatório)."""
        return {
            "total_links": self.report.total_links,
            "ok": self.report.ok,
            "skipped": self.report.skipped,
            "retryable": self.report.retryable,
            "fatal": self.report.fatal,
            "requires_review": self.report.requires_review,
            "falhas_produto": self.falhas_produto,
            "falhas_amostra": list(self.falhas_amostra),
        }

    async def run_with_retry(
        self,
        product_ids: list[UUID],
        *,
        only_link_ids: list[UUID] | None = None,
        concurrency: int = SYNC_ALL_CONCURRENCY,
        max_rounds: int = MAX_RESYNC_ROUNDS,
    ) -> OrchestratorReport:
        """SSH delta #1 — run the initial sync_parallel pass, then re-sync
        products whose links came back RETRYABLE up to `max_rounds` times
        with progressive waits (30s for the first retry, 15s after that).

        Each round inherits the parent SyncOrchestrator's report and job
        state. As rodadas rodam com `finalizar=False` (o job continua RUNNING
        durante a espera de 30 s) e o SUCCEEDED/finished_at é gravado UMA vez,
        no fim da última rodada.
        """
        # Copiado antes: depois de um erro a sessão pode não deixar ler o job.
        job_id = self.job.id if self.job is not None else None
        if self.job is not None and self.job.finished_at is not None:
            # Rodada repetida pelo arq depois de uma interrompida (publicação /
            # reinício: o _falhar_job gravou FAILED + finished_at + erro e o
            # arq roda o job de novo). Recomeça do zero, como o run_auto_link:
            # sem isto o job voltava a RUNNING com finished_at preenchido — a
            # trava global de massa não o via (os botões ficavam livres com o
            # envio rodando) — e terminava SUCCEEDED com o erro 'interrompido'.
            self.job.finished_at = None
            self.job.error = None
            self.job.processed = 0
            self.job.last_heartbeat_at = datetime.now(UTC)
        rounds_run = 0
        try:
            await self.run_parallel(
                product_ids,
                only_link_ids=only_link_ids,
                concurrency=concurrency,
                finalizar=False,
            )
            for round_idx in range(1, max_rounds):
                retry_ids = list(self._last_round_retryable_ids)
                if not retry_ids:
                    break
                wait_s = (
                    RESYNC_WAIT_FIRST_SECONDS
                    if round_idx == 1
                    else RESYNC_WAIT_SUBSEQUENT_SECONDS
                )
                logger.info(
                    "sync_retry_round_waiting",
                    round=round_idx,
                    wait_seconds=wait_s,
                    product_count=len(retry_ids),
                )
                await asyncio.sleep(wait_s)
                # run_parallel will reset _last_round_retryable_ids based on the
                # outcome of this round's products.
                await self.run_parallel(
                    retry_ids,
                    only_link_ids=only_link_ids,
                    concurrency=concurrency,
                    finalizar=False,
                )
                rounds_run = round_idx
            if self.job is not None:
                self.job.status = BackgroundJobStatus.SUCCEEDED
                self.job.finished_at = datetime.now(UTC)
                self.job.result = self._resultado()
                await self.session.commit()
        except (Exception, asyncio.CancelledError) as e:
            # O job só vira terminal aqui no fim; se a rodada quebrar (ou o
            # arq cortar no timeout), grava FAILED para não deixar RUNNING
            # prendendo a trava global de massa até o sinal de vida vencer.
            await self._falhar_job(job_id, e)
            raise
        logger.info(
            "sync_orchestrator_with_retry_done",
            retry_rounds=rounds_run,
            **(self.job.result if self.job else asdict(self.report)),
        )
        return self.report
