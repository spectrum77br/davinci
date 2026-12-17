import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from arq import Retry, cron
from arq.connections import RedisSettings
from arq.worker import func
from sqlalchemy import and_, delete, or_, select, text, update
from sqlalchemy import func as sa_func  # `func` aqui já é o registrador de jobs do arq

from app.config import get_settings
from app.db import session_scope
from app.models import (
    Alert,
    AlertSeverity,
    AlertType,
    AuthCode,
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    FinanceiroConta,
    Integration,
    IntegrationPlatform,
    MarketingInsumo,
    MarketingTipo,
    Product,
    ProductLink,
    User,
    UserRole,
    UserSettings,
)
from app.models.alert import ESCOPO_ADM, ESCOPO_PESSOAL
from app.redis_client import redis
from app.security.cipher import decrypt_json, encrypt_json
from app.services import (
    chamados_atualizar,
    chamados_devolucao,
    chamados_devolucao_sync,
    chamados_pendencias,
    contas_acesso,
    devolucao_mensagem_comprador,
    estoque_familia,
    flex_config,
    flex_motor,
    flex_tag_conta,
    flex_venda,
    threema_envios,
    threema_registro,
)
from app.services.advisory_lock import release_stale_sync_locks, try_user_sync_lock
from app.services.alertas_cerca import (
    MENSAGEM_INSUMO,
    MENSAGEM_VENCIMENTO,
    PREFIXO_INSUMO,
    PREFIXO_VENCIMENTO,
    TITULO_VENCIMENTO,
    titulo_insumo,
)
from app.services.alerts import emit_alert
from app.services.audit.runner import run_audit
from app.services.auto_link import run_auto_link
from app.services.bling_kit_create import create_bling_kit_for_mark_job
from app.services.bling_notas_token_refresh import run_refresh_bling_notas_tokens
from app.services.bling_orders import run_ingest_bling_order
from app.services.bling_product_create import run_auto_create_product_from_bling
from app.services.bling_situacoes_sync import sync_situacoes_bling
from app.services.chamados import run_replica_automatica as run_chamados_replica_automatica
from app.services.comissao_pendencias import fotografar as fotografar_pendencias
from app.services.email import get_email_sender, render_otp_html
from app.services.import_lote_bling_stock import push_lote_stock_to_bling_job
from app.services.import_product_bling_create import sync_import_product_to_bling_job
from app.services.kit_components_sync import run_sync_kit_components
from app.services.listings_import import (
    _create_product_links_for_matched,
    _link_by_sku,
    run_auto_import_link,
    run_import_listings,
)
from app.services.logistica_ingest import (
    recarregar_ml,
    run_ingest_marketplaces_daily,
    run_ingest_ml_daily,
    sweeps_pos_venda,
)
from app.services.marketing import metricas as _metricas
from app.services.marketplace_financials import (
    run_due_marketplace_financial_retries,
    run_sync_marketplace_financials_for_bling_order,
)
from app.services.marketplace_shipment_check import run_check_marketplace_shipped_orders
from app.services.marketplaces.bling import BlingClient
from app.services.marketplaces.ml import MercadoLivreClient
from app.services.marketplaces.shopee import ShopeeClient
from app.services.ml_backfill import run_backfill_ml_stock
from app.services.nf_auto_enfileirar import run_auto_enfileirar_nf
from app.services.nf_recuperar import run_recuperar_nf
from app.services.notas_fiscais_export import run_export_notas
from app.services.ouvidoria import gc_ocorrencias as ouvidoria_gc_ocorrencias
from app.services.ouvidoria import gc_rodadas as ouvidoria_gc_rodadas
from app.services.ouvidoria import modo as ouvidoria_modo
from app.services.ouvidoria import modo_efetivo as ouvidoria_modo_efetivo
from app.services.ouvidoria import sincronizar_catalogo as ouvidoria_sincronizar_catalogo
from app.services.pos_vendas import sync_notas_emitidas as run_pos_vendas_sync
from app.services.pricing.batch import run_push_prices_batch
from app.services.pricing.conferencia import run_conferir_precos
from app.services.pricing.cost_sync import run_sync_bling_costs
from app.services.prioridade_estoque import prioridade_estoque_sweep
from app.services.prioridade_estoque_movimentos import manutencao_movimentos_sweep
from app.services.product_cost_sync import (
    run_restamp_order_costs,
    run_sync_product_bling_costs,
)
from app.services.refresh_bling_stock import run_refresh_bling_stock
from app.services.refunds_freight_sync import backfill_freight_refunds
from app.services.sync_orchestrator import SyncOrchestrator
from app.services.threema_catalogo import K
from app.services.valuation_estoque_snapshot import (
    repor_snapshot_se_faltar,
    run_valuation_estoque_snapshot,
)
from app.services.vigia_estoque_familia import vigia_estoque_familia_sweep
from app.services.vigia_importacao import vigia_importacao_sweep
from app.worker_pool import (
    ARQ_FINANCIALS_QUEUE,
    ARQ_MARKETPLACE_QUEUE,
    ARQ_SYNC_QUEUE,
    ARQ_UI_QUEUE,
    get_arq_pool,
    get_arq_sync_pool,
)

logger = structlog.get_logger()
_settings = get_settings()

# Brasília is UTC-3 (no DST since 2019). Cron schedules run in UTC: BRT = UTC-3.
SP_TZ = ZoneInfo("America/Sao_Paulo")

# Daily `sync_all_run` only processes products at risk of stockout. Items
# with `products.stock >= 10` are skipped — webhooks keep their stock fresh
# inline anyway, and high-stock items rarely cause real-world divergence.
# SKU excluído (situacao 'E') entra sempre: o anúncio dele tem de ir a zero.
# Hora em que a varredura diária roda para quem ligou e não escolheu hora.
DAILY_SYNC_HORA_PADRAO = time(3, 0)
SYNC_ALL_LOW_STOCK_THRESHOLD = 10


def _prefixos_familia() -> list[str] | None:
    """Linhas em que a soma por família está ligada.

    None = soma DESLIGADA (não isenta ninguém da varredura); lista vazia = soma
    ligada para TODAS as linhas (ESTOQUE_FAMILIA_PREFIXOS vazio). Antes os dois
    eram `[]` e a varredura tratava "todas" como "desligada" — com a soma para
    todos, sairiam dela os 52 produtos do A17 de estoque alto (auditoria 29/09).
    """
    s = get_settings()
    if not getattr(s, "estoque_familia_ativo", False):
        return None
    return [
        p.strip().lower()
        for p in (getattr(s, "estoque_familia_prefixos", "") or "").split(",")
        if p.strip()
    ]


async def _produtos_de_familia_com_irmao(session) -> list:
    """Ids dos produtos ativos cuja família (mesmo produto, outro lote de
    venda) tem 2 ou mais membros ativos — os únicos em que a soma muda o número
    publicado."""
    linhas = (
        await session.execute(
            select(Product.id, Product.sku).where(Product.situacao == "A", Product.sku.is_not(None))
        )
    ).all()
    por_familia: dict[str, list] = {}
    for pid, sku in linhas:
        chave = estoque_familia.chave_familia(sku)
        if chave is not None and estoque_familia.familia_ligada(sku):
            por_familia.setdefault(chave, []).append(pid)
    return [pid for ids in por_familia.values() if len(ids) >= 2 for pid in ids]


async def send_otp_email(
    ctx: dict, *, email: str, prefix: str, code: str, ttl_minutes: int
) -> None:
    sender = get_email_sender()
    html = render_otp_html(prefix=prefix, code=code, ttl_minutes=ttl_minutes)
    text_body = (
        f"DaVinci\n\n"
        f"Confirme o prefixo: {prefix}\n"
        f"Código: {code}\n"
        f"Expira em {ttl_minutes} minutos.\n"
    )
    await sender.send(
        to=email,
        subject=f"DaVinci — Código {prefix}",
        html=html,
        text=text_body,
    )


async def auth_codes_cleanup(ctx: dict) -> None:
    cutoff = datetime.now(UTC) - timedelta(days=7)
    async with session_scope() as s:
        result = await s.execute(delete(AuthCode).where(AuthCode.expires_at < cutoff))
        logger.info("auth_codes_cleanup_done", deleted=result.rowcount or 0)


async def auto_link_run(
    ctx: dict,
    job_id: str,
    integration_ids: list[str] | None,
) -> None:
    """Vincular Automático (massa). Adquire o mesmo advisory lock por usuário do
    `sync_all_run` pra que Sincronizar-Todos e Vincular sejam mutuamente
    exclusivos (exclusividade "só outro massa"). Não conseguiu o lock → marca o
    job FAILED com `sync_already_running`. O gate determinístico
    (`mass_sync_active`) no endpoint já recusa a maioria com 409; este lock é o
    backstop de runtime pra dois jobs que iniciem quase ao mesmo tempo.

    17/11/2026: sinal de vida a cada 60 s numa sessão própria (a trava global
    de massa solta o job calado há 15 min); lista vazia ([], diferente de
    None) é "nenhuma conta" e vira FAILED 'sem_contas' — nunca o "todas"; e
    o botão Vincular (trigger 'botao_vincular') espelha o resultado na aba
    Anúncios no fim."""
    from app.services.job_details import sinal_de_vida

    jid = UUID(job_id)
    async with sinal_de_vida(jid), session_scope() as s:
        job = await s.get(BackgroundJob, jid)
        if job is None:
            logger.error("auto_link_run_job_missing", job_id=job_id)
            return
        if integration_ids is not None and not integration_ids:
            job.status = BackgroundJobStatus.FAILED
            job.error = "sem_contas"
            job.finished_at = datetime.now(UTC)
            logger.warning("auto_link_run_sem_contas", job_id=job_id)
            return
        espelhar_lista = (job.payload or {}).get("trigger") == "botao_vincular"
        async with try_user_sync_lock(s, job.created_by) as acquired:
            if not acquired:
                job.status = BackgroundJobStatus.FAILED
                job.error = "sync_already_running"
                job.finished_at = datetime.now(UTC)
                logger.warning("auto_link_run_locked", job_id=job_id)
                return
            await run_auto_link(
                s,
                job_id=jid,
                integration_ids=[UUID(i) for i in (integration_ids or [])] or None,
                espelhar_lista=espelhar_lista,
            )


async def atualizar_run(ctx: dict, job_id: str, integration_ids: list[str]) -> None:
    """Botão Atualizar de Produtos (17/11/2026, services/produtos_botoes): lê os
    produtos novos do Bling e as listas de anúncios das contas montadas no
    servidor e roda o Vincular nelas (o do ML/Shopee antes da lista, com a trava do Flex). Só
    lê dos marketplaces e do Bling. Idempotente (rodada repetida pelo arq com o
    job terminado não faz nada). Lista vazia = nenhuma conta → FAILED."""
    from app.services.produtos_botoes import run_atualizar

    jid = UUID(job_id)
    if not integration_ids:
        async with session_scope() as s:
            job = await s.get(BackgroundJob, jid)
            if job is not None and job.finished_at is None:
                job.status = BackgroundJobStatus.FAILED
                job.error = "sem_contas"
                job.finished_at = datetime.now(UTC)
        logger.warning("atualizar_run_sem_contas", job_id=job_id)
        return
    await run_atualizar(jid, [UUID(i) for i in integration_ids])


async def atualizar_contas_run(ctx: dict, job_id: str, integration_ids: list[str]) -> None:
    """Atualizar por conta (M-160, services/atualizar_contas): UMA leitura por
    conta escolhida (o adaptador do Vincular; no Carrefour, a lista) e o
    vínculo pelo SKU só nelas. Só lê dos marketplaces; não lê o Bling, não
    envia estoque nem preço. Idempotente (rodada repetida pelo arq com o job
    terminado não faz nada). Lista vazia = nenhuma conta → FAILED."""
    from app.services.atualizar_contas import run_atualizar_contas

    jid = UUID(job_id)
    if not integration_ids:
        async with session_scope() as s:
            job = await s.get(BackgroundJob, jid)
            if job is not None and job.finished_at is None:
                job.status = BackgroundJobStatus.FAILED
                job.error = "sem_contas"
                job.finished_at = datetime.now(UTC)
        logger.warning("atualizar_contas_run_sem_contas", job_id=job_id)
        return
    await run_atualizar_contas(jid, [UUID(i) for i in integration_ids])


async def sync_all_run(
    ctx: dict,
    job_id: str,
    user_id: str,
    product_ids: list[str] | None,
    include_all_stock: bool = False,
    integration_ids: list[str] | None = None,
    force: bool = False,
) -> None:
    """Fase 4a: full sync run. Acquires per-user advisory lock; if busy, marks
    job as `failed` with `error='sync_already_running'`.

    `include_all_stock=True` bypasses the cron-driven low-stock filter — used
    when the UI explicitly clicks "sync all" and the user expects every
    product to be pushed to its marketplaces.

    `force=True` makes the push bypass the marketplace-side safety guards (ML's
    B1 zero-guard + the paused/closed short-circuit), like the individual sync.
    Used when the operator explicitly wants the mass sync to re-push stock and
    reactivate listings ML auto-paused on stockout.
    """
    uid = UUID(user_id)
    jid = UUID(job_id)

    async with session_scope() as s:
        async with try_user_sync_lock(s, uid) as acquired:
            if not acquired:
                job = await s.get(BackgroundJob, jid)
                if job is not None:
                    job.status = BackgroundJobStatus.FAILED
                    job.error = "sync_already_running"
                    job.finished_at = datetime.now(UTC)
                logger.warning("sync_all_run_locked", user_id=user_id, job_id=job_id)
                return

            job = await s.get(BackgroundJob, jid)
            if job is None:
                logger.warning("sync_all_run_job_missing", job_id=job_id)
                return

            where: list = []
            if product_ids:
                where.append(Product.id.in_([UUID(p) for p in product_ids]))
            elif not include_all_stock:
                # Low-stock-only mode: cron-driven sync_all sweeps only items
                # at risk of stockout. Hi-stock items rarely diverge between
                # Bling and marketplaces; skipping them keeps the per-day
                # call volume well under Bling's CF rate gate. Manual full
                # sync (UI button) sets include_all_stock=True to bypass.
                # Estoque alto costuma ser mantido fresco pelos webhooks, por
                # isso a varredura pula esses. Mas com a soma por família o
                # número publicado depende do IRMÃO, e o webhook do irmão não
                # avisa este produto — então quem está numa linha com a soma
                # ligada entra na varredura mesmo com estoque alto.
                # SKU excluído entra sempre, com qualquer estoque: o anúncio
                # tem de ir a zero, e o webhook do Bling não avisa de produto
                # apagado (09/11/2026: 1.353 anúncios de excluídos com 10+
                # ficavam fora da varredura com o número antigo).
                # Também quem tem anúncio zerado por exclusão: se o SKU voltou
                # a valer por fora (refresh, importador), o anúncio recebe o
                # estoque de volta em vez de ficar em 0.
                zerado_por_exclusao = (
                    select(ProductLink.id)
                    .where(
                        ProductLink.product_id == Product.id,
                        ProductLink.last_error.like("sku_excluido%"),
                    )
                    .exists()
                )
                baixo = or_(
                    Product.stock < SYNC_ALL_LOW_STOCK_THRESHOLD,
                    Product.situacao == "E",
                    zerado_por_exclusao,
                )
                prefixos_familia = _prefixos_familia()
                if prefixos_familia:
                    where.append(
                        or_(
                            baixo,
                            *[Product.sku.ilike(f"{p}%") for p in prefixos_familia],
                        )
                    )
                elif prefixos_familia is not None:
                    # Soma para TODAS as linhas: entra quem é de família com
                    # 2+ lotes ativos (o número dele depende do irmão). As
                    # famílias de um lote só (a maioria) publicam o próprio
                    # saldo e seguem a regra do estoque baixo.
                    ids_familia = await _produtos_de_familia_com_irmao(s)
                    where.append(or_(baixo, Product.id.in_(ids_familia)) if ids_familia else baixo)
                else:
                    where.append(baixo)
            stmt = select(Product)
            if where:
                stmt = stmt.where(and_(*where))
            products = (await s.execute(stmt)).scalars().all()
            pids = [p.id for p in products]
            # `integration_ids` scopes the push to the selected marketplace
            # accounts (mirrors the single-product sync's integration filter).
            # Narrow the product set to those that actually link to one of the
            # selected accounts, then include each such product's BLING link so
            # its stock refreshes BEFORE the marketplace push — otherwise a
            # scoped run would push whatever stale value sits in product.stock.
            only_link_ids: list[UUID] | None = None
            if integration_ids:
                iids = [UUID(i) for i in integration_ids]
                scoped_pids = (
                    (
                        await s.execute(
                            select(ProductLink.product_id)
                            .where(
                                and_(
                                    ProductLink.product_id.in_(pids),
                                    ProductLink.integration_id.in_(iids),
                                )
                            )
                            .distinct()
                        )
                    )
                    .scalars()
                    .all()
                    if pids
                    else []
                )
                pids = list(scoped_pids)
                link_rows = (
                    (
                        await s.execute(
                            select(ProductLink.id).where(
                                and_(
                                    ProductLink.product_id.in_(pids),
                                    or_(
                                        ProductLink.integration_id.in_(iids),
                                        ProductLink.platform == IntegrationPlatform.BLING,
                                    ),
                                )
                            )
                        )
                    )
                    .scalars()
                    .all()
                    if pids
                    else []
                )
                only_link_ids = list(link_rows)
            # Count links upfront so processed/total stays a real ratio
            # (the orchestrator bumps `processed` once per link). The
            # product count goes into payload so the UI can show both.
            if only_link_ids is not None:
                link_total = len(only_link_ids)
            elif pids:
                link_total = (
                    await s.execute(
                        text(
                            "SELECT COUNT(*) FROM davinci.product_links "
                            "WHERE product_id = ANY(:pids)"
                        ),
                        {"pids": [str(p) for p in pids]},
                    )
                ).scalar_one()
            else:
                link_total = 0
            job.total = int(link_total)
            job.payload = {**(job.payload or {}), "total_products": len(pids)}
            await s.commit()

            # `force_bling_refresh=True`: daily sync_all also bypasses the
            # cached-refresh shortcut so every product gets fresh Bling stock
            # before pushing to marketplaces. (TTL is now 0 anyway, but the
            # flag stays explicit so the intent is clear if the constant
            # changes later.)
            orch = SyncOrchestrator(s, user_id=uid, job=job, force=force, force_bling_refresh=True)
            # SSH delta #1 — run_with_retry wraps run_parallel with up to
            # MAX_RESYNC_ROUNDS-1 retry passes for products whose links
            # came back RETRYABLE. The verify-before-send shortcut (delta
            # #2) and skipped_verified accounting are inside _process_link.
            report = await orch.run_with_retry(pids, only_link_ids=only_link_ids)

            if (job.payload or {}).get("trigger") == "daily_sync":
                await _notify_daily_sync_completed(s, uid, job, report)


async def _notify_daily_sync_completed(s, user_id: UUID, job, report) -> None:
    """Emit `daily_sync_completed` alert (M-20, 23/11/2026: só no sino, sem Telegram)."""
    us = await s.get(UserSettings, user_id)
    if us is None or not us.notify_daily_sync:
        return
    severity = AlertSeverity.SUCCESS if report.fatal == 0 else AlertSeverity.WARNING
    title = "Sync diário concluído"
    msg = (
        f"Total {report.total_links} links — "
        f"{report.ok} ok, {report.skipped} skipped, "
        f"{report.retryable} retry, {report.fatal} fatal, "
        f"{report.requires_review} review."
    )
    await emit_alert(
        s,
        user_id=user_id,
        type=AlertType.DAILY_SYNC_COMPLETED,
        severity=severity,
        title=title,
        message=msg,
        payload={
            "job_id": str(job.id),
            "total_links": report.total_links,
            "ok": report.ok,
            "skipped": report.skipped,
            "retryable": report.retryable,
            "fatal": report.fatal,
            "requires_review": report.requires_review,
        },
        dedupe_key=f"daily_sync:{user_id}:{datetime.now(SP_TZ).date().isoformat()}",
        escopo=ESCOPO_ADM,  # M-19: sync diário é aviso de administrador
    )


async def sync_product_run(
    ctx: dict,
    job_id: str,
    user_id: str,
    product_id: str,
    link_ids: list[str] | None,
) -> None:
    """Fase 5: targeted sync triggered by Bling webhook. Per-product advisory
    lock keeps concurrent webhook deliveries serialized for the same product
    while still allowing parallelism across products."""
    uid = UUID(user_id)
    pid = UUID(product_id)
    jid = UUID(job_id)

    lock_key = f"sync_product:{pid}"
    async with session_scope() as s:
        await s.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock_key})
        job = await s.get(BackgroundJob, jid)
        product = await s.get(Product, pid)
        if job is None or product is None:
            logger.warning("sync_product_run_missing", job_id=job_id, product_id=product_id)
            return
        link_uuids = [UUID(i) for i in (link_ids or [])] or None
        # Webhook-triggered single-product sync: the payload carries the
        # current Bling stock (often 0 on sellout), so we trust it and
        # bypass both the ML B1 zero-guard and the 24h Bling refresh cache
        # — the webhook itself is the "fresh stock" signal.
        orch = SyncOrchestrator(s, user_id=uid, job=job, force=True, force_bling_refresh=True)
        await orch.run([product], only_link_ids=link_uuids)

        # A soma por família publica o TOTAL de todos os lotes. Se a venda mexeu
        # só neste lote, o anúncio do irmão continuaria mostrando o total velho:
        # o webhook do Bling só avisa do produto que mudou, e a varredura diária
        # pula quem tem estoque próprio alto. Sem isto, dg053.ci ficaria preso no
        # número antigo até ele mesmo vender alguma coisa.
        # M-705: com o Estoque de venda em Ligado o número não é a soma da família — quem
        # leva a mudança a todos os anúncios do número é a rodada do minuto (saldo_lojas_erp).
        from app.services import saldo_lojas_erp

        if estoque_familia.familia_ligada(product.sku) and not await saldo_lojas_erp.ligado():
            nomes = [
                n
                for n in estoque_familia.irmaos(product.sku or "")
                if n != (product.sku or "").strip().lower()
            ]
            irmaos_prod = (
                (
                    await s.execute(
                        select(Product).where(
                            sa_func.lower(Product.sku).in_(nomes),
                            Product.situacao == "A",
                        )
                    )
                )
                .scalars()
                .all()
                if nomes
                else []
            )
            if irmaos_prod:
                logger.info(
                    "sync_product_irmaos_da_familia",
                    product_id=product_id,
                    sku=product.sku,
                    irmaos=[p.sku for p in irmaos_prod],
                )
                await orch.run(irmaos_prod)


async def ml_backfill_run(
    ctx: dict,
    job_id: str,
    user_id: str,
) -> None:
    async with session_scope() as s:
        await run_backfill_ml_stock(
            s,
            job_id=UUID(job_id),
            user_id=UUID(user_id),
        )


async def refresh_bling_stock_run(
    ctx: dict,
    job_id: str,
) -> None:
    """Manual stock-only refresh: paginates Bling /produtos and writes stock
    to local product_links + products. No marketplace push."""
    async with session_scope() as s:
        await run_refresh_bling_stock(s, job_id=UUID(job_id))


async def export_notas_run(ctx: dict, job_id: str) -> None:
    """Export assíncrono de NF-e (xlsx/zip) pra lotes grandes — foge do
    timeout do proxy do export síncrono."""
    async with session_scope() as s:
        await run_export_notas(s, job_id=UUID(job_id))


async def auto_create_product_from_bling_run(
    ctx: dict,
    bling_product_id: int,
    user_id: str,
) -> None:
    """Lazily create a local Product from a Bling webhook for a product we
    never imported. Single-tenant attribution: the caller resolves the user
    by the Bling integration owner."""
    async with session_scope() as s:
        await run_auto_create_product_from_bling(
            s,
            bling_product_id=int(bling_product_id),
            user_id=UUID(user_id),
        )


# Deve casar com WorkerSettings.max_tries (fila default). Usado só para decidir
# quando marcar o BackgroundJob durável como FAILED (na última tentativa arq),
# sem depender de ctx["max_tries"] (não garantido em toda versão do arq).
INGEST_ORDER_MAX_TRIES = 3


async def _mark_ingest_job(job_id: UUID, **values: Any) -> None:
    """Grava status no BackgroundJob durável do ingest de pedido, em transação
    PRÓPRIA — sobrevive ao rollback da transação do ingest quando ele falha.
    Best-effort: nunca deixa a falha do UPDATE derrubar o job de ingest."""
    try:
        async with session_scope() as s:
            await s.execute(
                update(BackgroundJob).where(BackgroundJob.id == job_id).values(**values)
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("ingest_job_mark_failed", job_id=str(job_id), err=str(e)[:200])


async def ingest_bling_order_run(
    ctx: dict,
    bling_order_id: int,
    user_id: str,
    event: str | None = None,
    job_id: str | None = None,
) -> None:
    """Fase 5b: ingest a Bling pedido de venda triggered by webhook.

    Per-order advisory lock keeps concurrent webhook deliveries serialized
    for the same order while still allowing parallelism across orders.

    Quando `job_id` é passado (caminho do webhook e do sweep), atualiza o
    BackgroundJob durável: RUNNING no início, SUCCEEDED no fim, e FAILED só na
    ÚLTIMA tentativa do arq — as intermediárias re-levantam pro arq re-tentar
    com backoff sem marcar FAILED (evita alerta falso). Esgotadas as tentativas,
    o registro fica FAILED (visível ao failed_jobs_alert_scan) e o
    ingest_orders_retry_sweep re-dirige. Chamadas sem `job_id` (redes de
    recuperação) mantêm o comportamento antigo: 3 tentativas e o próprio cron
    re-enfileira no próximo tick.
    """
    uid = UUID(user_id)
    jid = UUID(job_id) if job_id else None
    job_try = int(ctx.get("job_try", 1) or 1)
    if jid is not None:
        now = datetime.now(UTC)
        await _mark_ingest_job(
            jid,
            status=BackgroundJobStatus.RUNNING,
            started_at=now,
            last_heartbeat_at=now,
        )
    lock_key = f"ingest_bling_order:{bling_order_id}"
    try:
        async with session_scope() as s:
            await s.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock_key})
            await run_ingest_bling_order(
                s,
                bling_order_id=int(bling_order_id),
                user_id=uid,
                event=event,
            )
    except Exception as e:  # noqa: BLE001
        terminal = job_try >= INGEST_ORDER_MAX_TRIES
        logger.error(
            "ingest_bling_order_failed",
            bling_order_id=bling_order_id,
            bling_event=event,
            attempt=job_try,
            terminal=terminal,
            err=f"{type(e).__name__}: {str(e)[:500]}",
        )
        if not terminal:
            raise  # deixa o arq re-tentar (Bling 5xx / contenção de lock)
        if jid is not None:
            await _mark_ingest_job(
                jid,
                status=BackgroundJobStatus.FAILED,
                finished_at=datetime.now(UTC),
                error=f"{type(e).__name__}: {str(e)[:1000]}",
            )
        # Registro durável (se houver) já gravou a falha; o sweep re-dirige.
        # Engole pra não empilhar log de falha permanente do arq pro mesmo job.
        return
    if jid is not None:
        done = datetime.now(UTC)
        await _mark_ingest_job(
            jid,
            status=BackgroundJobStatus.SUCCEEDED,
            processed=1,
            finished_at=done,
            last_heartbeat_at=done,
        )


async def sync_marketplace_financials_for_order_run(
    ctx: dict,
    bling_order_id: int,
    trigger: str = "manual",
) -> None:
    """Fetch marketplace financials for one Bling order after ingestion."""
    lock_key = f"marketplace_financials:{bling_order_id}"
    async with session_scope() as s:
        await s.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock_key})
        await run_sync_marketplace_financials_for_bling_order(
            s,
            bling_order_id=int(bling_order_id),
            trigger=trigger,
        )


# ---------------------------------------------------------------- cron jobs


async def marketing_agent_cycle(ctx: dict) -> None:
    """Every 15 min: run one decision cycle per enabled MarketingAccount.

    Gated by `settings.enable_marketing`. When the flag is off the cron is
    a no-op so prod (where the tables don't exist yet) doesn't churn errors
    every quarter-hour. Imports are local so the worker boots cleanly even
    if marketing models change shape.
    """
    if not _settings.enable_marketing:
        return
    # O "agente" é um robô de DEMONSTRAÇÃO (números aleatórios). Desligado de
    # fábrica desde 07/10/2026: era ele que gravava ~190 linhas falsas por dia
    # nas contas "Kfa" da Amazon. Só roda com MARKETING_AGENTE_SIMULADO=true.
    if not _settings.marketing_agente_simulado:
        return
    from app.models.marketing import MarketingAccount
    from app.services.marketing.agent import (
        agent_decision_cycle as _marketing_run_cycle,
    )

    async with session_scope() as s:
        rows = (
            (
                await s.execute(
                    select(MarketingAccount).where(
                        MarketingAccount.agent_enabled.is_(True),
                        MarketingAccount.arquivada_em.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        ids = [a.id for a in rows]
    for aid in ids:
        try:
            await _marketing_run_cycle(aid)
        except Exception as e:  # noqa: BLE001
            logger.error("marketing_agent_cycle_error", account_id=str(aid), err=str(e)[:200])


async def marketing_full_sync(ctx: dict) -> None:
    """Every 30 min: pull live ML + Amazon Ads numbers and persist them
    into the marketing_* tables.

    Shopee is intentionally NOT included here — its per-partner Ads
    throttle is so tight that batching 13 shops never succeeds. Shopee
    runs on its own 5-min round-robin cron (`marketing_shopee_tick`)
    that processes one shop per tick.

    Each platform runs in its own try/except so a slow Amazon report
    doesn't abort ML. Feature flag (`enable_marketing`) keeps prod
    inert when off.
    """
    if not _settings.enable_marketing:
        return
    from app.services.marketing.amazon_sync import sync_all_amazon_integrations
    from app.services.marketing.ml_sync import resumir_status, sync_all_ml_integrations

    async with session_scope() as s:
        results: dict[str, list[dict] | str] = {}
        for name, runner in (
            ("mercadolivre", sync_all_ml_integrations),
            ("amazon", sync_all_amazon_integrations),
        ):
            try:
                results[name] = await runner(s)
            except Exception as e:  # noqa: BLE001
                logger.error(
                    "marketing_full_sync_platform_failed",
                    platform=name,
                    err=str(e)[:300],
                )
                results[name] = f"error: {str(e)[:200]}"
    summary = {k: (len(v) if isinstance(v, list) else 0) for k, v in results.items()}
    # Por status, para o log mostrar falha em vez de só "mercadolivre=18"
    # (até 07/10/2026 o 404 do ML aparecia como sucesso aqui).
    ml = results.get("mercadolivre")
    if isinstance(ml, list):
        summary.update({f"ml_{k}": v for k, v in resumir_status(ml).items()})
    falhou = any(
        isinstance(v, str) or (isinstance(v, list) and any(r.get("status") == "erro" for r in v))
        for v in results.values()
    )
    (logger.warning if falhou else logger.info)("marketing_full_sync", **summary)


async def marketing_ads_ml_centros(ctx: dict) -> None:
    """Ads do Mercado Livre por centro de custo (M-426): divide os dias fechados que faltam, só nas
    contas de mais de um centro. Cron próprio, e não dentro do `marketing_full_sync`: a divisão pede
    os anúncios de cada dia e atrasaria a coleta de 30 em 30 min. Sem nada a dividir, só lê o
    banco."""
    if not _settings.enable_marketing:
        return
    from app.services.conferencia_shopee import ads_ml

    contas = await ads_ml.atualizar()
    logger.info("marketing_ads_ml_centros", contas=contas)


async def marketing_shopee_tick(ctx: dict) -> None:
    """Every 5 min: sync ONE Shopee shop (the one with the oldest
    `last_ads_sync_at`). Designed around Shopee's per-partner Ads
    throttle which fails any batch over a few calls. With 13 shops × 5min
    cron, each shop refreshes ~once per 65 minutes — well under the
    throttle ceiling.

    Double-gated by `enable_marketing` (turns off the whole module) and
    `enable_shopee_ads` (turns off ONLY Shopee while keeping ML/Amazon
    running — useful while a Shopee Open Platform quota ticket is open).
    """
    if not _settings.enable_marketing or not _settings.enable_shopee_ads:
        return
    from app.services.marketing.shopee_sync import sync_shopee_single_next

    async with session_scope() as s:
        try:
            r = await sync_shopee_single_next(s)
        except Exception as e:  # noqa: BLE001
            logger.error("marketing_shopee_tick_failed", err=str(e)[:300])
            return
    logger.info(
        "marketing_shopee_tick",
        status=r.get("status"),
        integration_id=r.get("integration_id"),
        name=r.get("name"),
    )


async def marketing_consume_commands(ctx: dict) -> None:
    """Agent node only (~every 20s): drain the marketing_commands outbox —
    pause/resume/budget actions, manual or schedule-driven — against the
    live Shopee/ML Ads APIs. Registered ONLY when
    `settings.marketing_agent_node` is set, so the central server never
    executes ad actions. Body re-checks the flag defensively."""
    if not _settings.marketing_agent_node:
        return
    from app.services.marketing.commands import consume_pending_commands

    async with session_scope() as s:
        try:
            await consume_pending_commands(s)
        except Exception as e:  # noqa: BLE001
            logger.error("marketing_consume_commands_failed", err=str(e)[:300])


async def marketing_reconcile_schedules(ctx: dict) -> None:
    """CENTRAL server (~every 60s): compare each schedule-enabled account's
    desired BRT state against its actual state and enqueue a correcting command
    on drift. Pure DB work — it only writes to the marketing_commands outbox,
    never calls a marketplace API — so unlike the consumer (pinned to the agent
    node for the partner throttle) it's safe to run on the always-on central
    node. The enqueued commands are executed elsewhere: Shopee ('browser') by
    the LOCAL marionete via /agent/lease, ML/Amazon ('api') by the agent-node
    consumer. Gated by `enable_marketing` (no-op in prod until the module is
    switched on); reconverges after any restart."""
    if not _settings.enable_marketing:
        return
    from app.services.marketing.reconcile import reconcile_schedules

    async with session_scope() as s:
        try:
            r = await reconcile_schedules(s)
        except Exception as e:  # noqa: BLE001
            logger.error("marketing_reconcile_failed", err=str(e)[:300])
            return
    if r.get("enqueued"):
        logger.info("marketing_reconcile_tick", **r)


async def marketing_flash_duplicate(ctx: dict) -> None:
    """CENTRAL server (01:00 BRT = 04:00 UTC): enqueue the daily Oferta Relâmpago
    (Shopee flash-sale) duplication for every `flash_duplicate_enabled` account.
    Pure DB work — writes one 'flash_duplicate' command (executor='browser',
    payload {commit:true}) to the outbox per account; the LOCAL marionete leases
    and duplicates the running offer into the next day with openings. The
    commit=true only creates for real when the executor has SELECTORS_CALIBRATED
    =true, so this stays a safe no-op end-to-end until the operator validates.
    Gated by `enable_marketing` (no-op in prod until the module is switched on)."""
    if not _settings.enable_marketing:
        return
    from app.services.marketing.flash import enqueue_flash_duplicates

    async with session_scope() as s:
        try:
            r = await enqueue_flash_duplicates(s)
        except Exception as e:  # noqa: BLE001
            logger.error("marketing_flash_duplicate_failed", err=str(e)[:300])
            return
    logger.info("marketing_flash_duplicate_tick", **r)


async def marketing_postagens_promover(ctx: dict) -> None:
    """Robô de postagem (Eduardo, 15/09/2026) — a cada minuto: a agenda vira fila.

    `agendado_para <= agora` → `pendente`, que é o que o publicador do próximo
    tick enxerga. Agendamento atrasado demais (`marketing_postagem_atraso_max_
    min`, 6h por default — worker parado, deploy longo, servidor de volta na
    segunda) NÃO sai sozinho: vira `revisar` e um humano decide, porque "o post
    das 19h de sexta" publicado no domingo de manhã é pior que post nenhum.
    Mesmo cuidado do `valuation_estoque_catchup` com catch-up antigo.

    Só escreve no banco — não fala com a Meta — então mora aqui no worker
    central, como o `marketing_reconcile_schedules`. Gated por
    `enable_marketing` (no-op em prod até ligar o módulo)."""
    if not _settings.enable_marketing:
        return
    from app.services.marketing.postagens import promover_agendadas

    async with session_scope() as s:
        try:
            r = await promover_agendadas(s) or {}
        except Exception as e:  # noqa: BLE001
            logger.error("marketing_postagens_promover_failed", err=str(e)[:300])
            return
    if any(bool(v) for v in r.values()):
        logger.info("marketing_postagens_promover_tick", **r)


async def dm_responder_pendentes(ctx: dict) -> None:
    """A cada minuto: manda as respostas de DM enfileiradas.

    Cliente com o celular na mão espera resposta em segundos — resposta em 40
    minutos é pior que nenhuma. Por isso tick de 1 minuto, e o lease usa SKIP
    LOCKED, então dois ticks se sobrepondo é inofensivo: cada um reserva
    linhas diferentes.

    As travas ficam TODAS dentro do serviço (`dm_resposta_commit`, a allowlist
    de IGSIDs e o `dm_auto` por conta) — aqui não se decide nada, só se chama.
    Com o commit desligado, este cron percorre o caminho inteiro e grava
    `seco`, que é como se roda uma semana em produção lendo o que o robô TERIA
    dito, sem escrever pra cliente nenhum.
    """
    from app.services import instagram_dm as _dm

    async with session_scope() as s:
        try:
            tratadas = await _dm.responder_pendentes(s, limit=10)
        except Exception as e:  # noqa: BLE001
            logger.error("dm_responder_failed", err=str(e)[:300])
            return
    if tratadas:
        logger.info("dm_responder_tick", tratadas=tratadas)


# Minutos ÍMPARES para a leitura do atendimento: os crons de token da
# Shopee (:00, de 4 em 4 h) e do ML (:00 e :30) renovam sem a trava de
# renovação do atendimento. No mesmo segundo, os dois usariam o mesmo
# refresh token de uso único — um falha, e no pior caso a loja fica
# desconectada. Fora do :00/:30 a colisão deixa de ser toda rodada.
_ATENDIMENTO_MINUTOS = set(range(1, 60, 2))


async def atendimento_sincronizar(ctx: dict) -> dict | None:
    """Minutos ímpares: lê as caixas de Shopee, ML, TikTok e Amazon (atendimento).

    Consulta periódica, não webhook: é a fonte confiável (webhook perdido num
    deploy é mensagem perdida; a consulta seguinte acha). Cada canal lê na
    própria sessão, sob trava Redis por canal, com concorrência limitada
    (`atendimento_sync_concorrencia`) — ver services/atendimento/sync.py.
    Também é o job que o botão "Sincronizar" da tela enfileira.

    Desligado por padrão (`atendimento_leitura_ativa`): deploy não liga nada.
    Nunca marca como lido — o Duoke continua ligado e depende do "não lido"
    (desde 14/10/2026 só a pessoa marca, ao abrir a conversa de uma loja em
    que o DaVinci responde: services/atendimento/lida.py).
    """
    if not _settings.atendimento_leitura_ativa:
        return None
    from app.services.atendimento import sync as _atendimento_sync

    try:
        resumo = await _atendimento_sync.sincronizar_tudo()
    except Exception as e:  # noqa: BLE001
        # Só o tipo: a mensagem de erro de cliente HTTP pode trazer URL assinada.
        logger.error("atendimento_sincronizar_falhou", err=type(e).__name__)
        return None
    logger.info("atendimento_sincronizar_tick", **resumo)
    return resumo


async def atendimento_rascunhos(ctx: dict) -> None:
    """A cada minuto: a IA escreve a sugestão das conversas que esperam resposta.

    Espera o cliente ficar 90 s em silêncio (junta as mensagens seguidas) e
    pega até 10 conversas por tick — as travas todas (IA pausada, conversa
    fechada, rascunho já pendente, UMA rodada por vez: o arq dispara um job
    novo por minuto mesmo com o anterior rodando) ficam no serviço
    (services/atendimento/ia.py). Desligado por padrão (`atendimento_ia_ativa`).
    """
    if not _settings.atendimento_ia_ativa:
        return
    from app.services.atendimento import ia as _atendimento_ia

    async with session_scope() as s:
        try:
            gerados = await _atendimento_ia.gerar_pendentes(s, limite=10)
        except Exception as e:  # noqa: BLE001
            logger.error("atendimento_rascunhos_falhou", err=type(e).__name__)
            return
    if gerados:
        logger.info("atendimento_rascunhos_tick", gerados=gerados)


async def atendimento_humano(ctx: dict) -> dict | None:
    """A cada minuto: a triagem da Caixa Humano (09/10/2026).

    Tria as conversas esperando resposta pela régua da IA — sem chamar o
    modelo — e grava só os códigos dos motivos em `dados.humano`
    (services/atendimento/humano.py). Uma rodada por vez (trava no Redis),
    até 200 conversas, as de mensagem nova primeiro. Só roda com
    `atendimento_humano_ativa` (nasce ligado: é só cache) E a leitura
    (`atendimento_leitura_ativa`).
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_humano_ativa):
        return None
    from app.services.atendimento import humano as _atendimento_humano

    try:
        return await _atendimento_humano.atendimento_humano(ctx)
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_humano_falhou", err=type(e).__name__)
        return None


async def atendimento_prazos(ctx: dict) -> None:
    """A cada 15 min: aviso no sino dos administradores das conversas com prazo
    vencendo ou vencido (alerta ADM; M-20, 23/11/2026 — antes ia ao Telegram).

    É o remédio dos 80 h da Amazon: a mensagem que cai num e-mail que ninguém
    olha. Um aviso agrupado por rodada; cada conversa entra uma vez por nível
    (dedupe Redis). Desligado por padrão (`atendimento_alerta_prazos`).
    """
    if not _settings.atendimento_alerta_prazos:
        return
    from app.services.atendimento import sync as _atendimento_sync

    async with session_scope() as s:
        try:
            avisadas = await _atendimento_sync.alertar_prazos(s)
        except Exception as e:  # noqa: BLE001
            logger.error("atendimento_prazos_falhou", err=type(e).__name__)
            return
    if avisadas:
        logger.info("atendimento_prazos_tick", avisadas=avisadas)


async def atendimento_tiktok_nao_pagos(ctx: dict) -> dict | None:
    """A cada 30 min: os pedidos não pagos do TikTok, para o brinde (05/11/2026).

    UMA busca por loja com a regra ligada, e um lote de status se algum saiu de não pago
    (services/atendimento/indexar.py). Desligado por padrão
    (`atendimento_tiktok_nao_pagos_ativa`). Só leitura no TikTok.
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_tiktok_nao_pagos_ativa):
        return None
    from app.services.atendimento import indexar as _atendimento_indexar

    try:
        resumo = await _atendimento_indexar.indexar_tiktok_nao_pagos()
    except Exception as e:  # noqa: BLE001
        logger.error("atendimento_tiktok_nao_pagos_falhou", err=type(e).__name__)
        return None
    logger.info("atendimento_tiktok_nao_pagos_tick", **resumo)
    return resumo


async def atendimento_indexar_pedidos(ctx: dict) -> dict | None:
    """De hora em hora (:22): pedidos e avaliações da Shopee por comprador.

    A Shopee não filtra pedido nem avaliação por comprador; o cartão "Cliente"
    da caixa lê o índice que este job monta — as últimas 2 h de pedidos
    (`get_order_list` + `get_order_detail` em lotes de 50, só id do
    comprador, status, total, data e itens) e as avaliações novas, com teto
    por rodada (services/atendimento/indexar.py). O :22 fica longe do
    :00/:30 dos crons de token. Desligado por padrão, junto com a leitura
    (`atendimento_leitura_ativa`).
    """
    if not _settings.atendimento_leitura_ativa:
        return None
    from app.services.atendimento import indexar as _atendimento_indexar

    try:
        resumo = await _atendimento_indexar.indexar_pedidos()
    except Exception as e:  # noqa: BLE001
        # Só o tipo: a mensagem de erro de cliente HTTP pode trazer URL assinada.
        logger.error("atendimento_indexar_pedidos_falhou", err=type(e).__name__)
        return None
    logger.info("atendimento_indexar_pedidos_tick", **resumo)
    return resumo


# O AGENTE de atendimento (Claude, 20/10/2026). Os pares pergunta × resposta
# da equipe de hora em hora no :34 — par, fora do :00/:30 dos crons de token,
# dos ímpares da leitura das caixas, das reclamações (:06…), das etiquetas
# (:08…), das avaliações (:12/:42), do carrinho (:14/:44), das redes
# (:09/:24/:39/:54), da troca de lote (:03…) e do :22 do índice de pedidos;
# e entre :21 e :54, longe das janelas das postagens automáticas (11:55–12:20
# e 18:55–19:20). Os sites da marca às 03:36 BRT (06:36 UTC): antes do
# histórico (03:40) e longe do :14/:44 do carrinho, que fala com a mesma
# hospedagem. O replay noturno às 02:00 BRT (05:00 UTC).
_ATENDIMENTO_PARES_MINUTOS = {34}
_ATENDIMENTO_SITES_MARCA_HORA_UTC, _ATENDIMENTO_SITES_MARCA_MINUTO = 6, 36
_ATENDIMENTO_REPLAY_HORA_UTC, _ATENDIMENTO_REPLAY_MINUTO = 5, 0


# O banco de respostas (13/11/2026) de hora em hora no :38 — par, livre dos outros crons
# do atendimento listados acima e entre :21 e :54, longe das janelas das postagens.
_ATENDIMENTO_BANCO_MINUTOS = {38}


async def atendimento_indexar_banco(ctx: dict) -> dict | None:
    """De hora em hora (:38): o banco de respostas — o que PESSOA respondeu, por tipo de pergunta.

    O Eduardo, 13/11/2026: "no banco entra só as q a pessoa respondeu ou ajustou"; o Postgres
    é o banco vivo e o Obsidian do Mac mini, a cópia (services/atendimento/banco_respostas.py).
    Só banco: lê as conversas desde o cursor e grava `atendimento_respostas` (mascarado). A
    primeira carga (o histórico inteiro) cabe numa rodada; o que passar do teto de conversas
    ou de tempo segue na próxima, do cursor. Não muda o agente.
    """
    if not _settings.atendimento_banco_respostas_ativo:
        return None
    from app.services.atendimento import banco_respostas as _banco

    async with session_scope() as s:
        try:
            resumo = await _banco.indexar(s)
        except Exception as e:  # noqa: BLE001
            logger.error("atendimento_indexar_banco_falhou", err=type(e).__name__)
            return None
    logger.info("atendimento_indexar_banco_tick", **resumo)
    return resumo


# O juiz da edição (13/11/2026): :28 e :58 — os minutos com menos crons (só o das
# etiquetas; os pares também têm o motor das automáticas e os ímpares, a leitura das caixas).
_ATENDIMENTO_JUIZ_MINUTOS = {28, 58}


async def atendimento_julgar_edicoes(ctx: dict) -> dict | None:
    """Duas vezes por hora (:28 e :58): julga as decisões da pessoa sobre o rascunho.

    A régua do envio sozinho por tipo de pergunta (80%, 90% nos sensíveis — o Eduardo,
    13/11/2026) conta como acerto o rascunho mandado igual ou mexido só na forma
    (services/atendimento/juiz_edicao.py). O código decide o que dá; o resto vai ao modelo do
    agente, com os textos mascarados e no teto do dia dele. Sem a chave, só o código.
    """
    if not _settings.atendimento_juiz_ativo:
        return None
    import anthropic

    from app.services.atendimento import agente_config, ia
    from app.services.atendimento import juiz_edicao as _juiz

    chave = agente_config.chave_do_agente(_settings)
    modelo = _settings.atendimento_agente_modelo if chave else None
    async with session_scope() as s:
        try:
            if chave:
                async with anthropic.AsyncAnthropic(
                    api_key=chave, base_url=ia.BASE_CLAUDE, max_retries=2
                ) as cliente:
                    resumo = await _juiz.rodada(s, cliente=cliente, modelo=modelo)
            else:
                resumo = await _juiz.rodada(s)
        except Exception as e:  # noqa: BLE001
            logger.error("atendimento_julgar_edicoes_falhou", err=type(e).__name__)
            return None
    logger.info("atendimento_julgar_edicoes_tick", **resumo)
    # A régua por tipo, com os julgamentos de agora: o retrato sempre; as listas dos canais
    # só com `atendimento_regua_ativa` (services/atendimento/regua.py).
    from app.services.atendimento import regua as _regua

    async with session_scope() as s:
        try:
            resumo["regua"] = await _regua.aplicar(
                s, gravar_listas=bool(_settings.atendimento_regua_ativa)
            )
        except Exception as e:  # noqa: BLE001
            logger.error("atendimento_regua_falhou", err=type(e).__name__)
    return resumo


# O aviso dos envios sozinhos de assunto sensível (13/11/2026): de 5 em 5 minutos.
_ATENDIMENTO_ALERTA_SENSIVEL_MINUTOS = set(range(2, 60, 5))


async def atendimento_alertas_sensiveis(ctx: dict) -> dict | None:
    """De 5 em 5 minutos: cada envio sozinho de assunto sensível (reembolso, cancelamento,
    troca, reclamação forte) vira um aviso no sino dos administradores (M-20, 23/11/2026;
    antes no Telegram), com o assunto, a loja e o link — o Eduardo, 13/11/2026
    (`services/atendimento/alertas_sensiveis.py`)."""
    from app.services.atendimento import alertas_sensiveis as _alertas

    async with session_scope() as s:
        try:
            n = await _alertas.avisar_envios_sensiveis(s)
        except Exception as e:  # noqa: BLE001
            logger.error("atendimento_alertas_sensiveis_falhou", err=type(e).__name__)
            return None
    if n:
        logger.info("atendimento_alertas_sensiveis_tick", avisos=n)
    return {"avisos": n}


# A análise do dia das métricas por equipe (13/11/2026): 07:40 de São Paulo (10:40 UTC).
_ATENDIMENTO_ANALISE_HORA = 10
_ATENDIMENTO_ANALISE_MINUTO = 40


async def atendimento_analise_diaria(ctx: dict) -> dict | None:
    """Uma vez por dia: o agente lê as métricas por equipe (ontem e 7 dias), os assuntos que
    mais erram e os motivos do juiz, e escreve a análise para o dono (aba Métricas,
    `services/atendimento/metricas_equipe.py`). Fica no Redis; sem a chave do agente, nada.
    """
    import anthropic

    from app.services.atendimento import agente_config, ia
    from app.services.atendimento import metricas_equipe as _metricas

    chave = agente_config.chave_do_agente(_settings)
    if not chave:
        return None
    async with session_scope() as s:
        try:
            async with anthropic.AsyncAnthropic(
                api_key=chave, base_url=ia.BASE_CLAUDE, max_retries=2
            ) as cliente:
                analise = await _metricas.gerar_analise(
                    s, cliente=cliente, modelo=_settings.atendimento_agente_modelo
                )
        except Exception as e:  # noqa: BLE001
            logger.error("atendimento_analise_diaria_falhou", err=type(e).__name__)
            return None
    logger.info("atendimento_analise_diaria_tick", gerada=analise is not None)
    return {"gerada": analise is not None}


async def atendimento_indexar_pares(ctx: dict) -> dict | None:
    """De hora em hora (:34): os pares pergunta × resposta da equipe (agente, 20/10/2026).

    Incremental (o último `respondido_em` menos 6 h), com o expurgo dos 180
    dias junto (services/atendimento/agente/pares.py, spec 5.4). Só banco:
    lê as conversas e grava `atendimento_pares` (generalizado, sem dado de
    comprador) — a busca `buscar_respostas_equipe` do agente. Só com o agente
    no servidor (ajuste r3: a chave Claude E o interruptor geral
    `atendimento_agente_ativo`) — sem a chave o sistema inteiro fica como em
    origin; o índice retoma de onde parou (`pares.indexar`) quando a chave
    chegar, e o backfill manual (`scripts.atendimento_indexar_pares`) vem
    DEPOIS da chave (§2.5 do estado do build).
    """
    from app.services.atendimento import agente_config

    if not _settings.atendimento_agente_ativo or agente_config.chave_do_agente(_settings) is None:
        return None
    from app.services.atendimento.agente import pares as _pares

    async with session_scope() as s:
        try:
            resumo = await _pares.indexar(s)
        except Exception as e:  # noqa: BLE001
            logger.error("atendimento_indexar_pares_falhou", err=type(e).__name__)
            return None
    logger.info("atendimento_indexar_pares_tick", **resumo)
    return resumo


async def atendimento_sites_marca(ctx: dict) -> dict | None:
    """Uma vez por dia (03:36 BRT): as páginas de produto dos sites da marca (20/10/2026).

    uranyx.com.br e charlots.com.br (fontes v1.3 §5): só GET, cerca de 1 por
    segundo, grava o instantâneo em `atendimento_site_produtos` quando a
    página muda (services/atendimento/sites_marca.py). É a 3ª fonte de
    especificação do agente (`ver_anuncio`). Sai na hora com
    `atendimento_sites_marca_ativo` desligado — e (ajuste r3) sem o agente no
    servidor (a chave Claude e `atendimento_agente_ativo`): sem ele ninguém lê.
    """
    from app.services.atendimento import agente_config

    if (
        not _settings.atendimento_sites_marca_ativo
        or not _settings.atendimento_agente_ativo
        or agente_config.chave_do_agente(_settings) is None
    ):
        return None
    from app.services.atendimento import sites_marca as _sites_marca

    async with session_scope() as s:
        try:
            resumo = await _sites_marca.atualizar_sites(s)
        except Exception as e:  # noqa: BLE001
            # Só o tipo: a mensagem de erro do cliente HTTP traz a URL.
            logger.error("atendimento_sites_marca_falhou", err=type(e).__name__)
            return None
    logger.info("atendimento_sites_marca_tick", marcas=sorted(resumo))
    return resumo


async def atendimento_replay_agente(ctx: dict) -> dict | None:
    """Às 02:00 BRT: o replay noturno do agente, em sombra (spec 9.2, 20/10/2026).

    Refaz com o agente os gatilhos de ONTEM com resposta da equipe, nas
    plataformas do replay (`atendimento_agente_replay_plataformas`), e grava
    SÓ em `atendimento_agente_replay` — nada vai para a caixa nem para a loja
    (services/atendimento/agente/replay.py, `replay_noturno`: concorrência 4,
    sem ida à loja, para no teto do dia e nas janelas das postagens). Só com
    `atendimento_agente_replay` ligado (nasce desligado) E a chave Claude.
    Sem o executor no deploy, o cron registra e não faz nada.
    """
    from app.services.atendimento import agente_config

    if not _settings.atendimento_agente_replay or agente_config.chave_do_agente(_settings) is None:
        return None
    try:
        from app.services.atendimento.agente import replay as _replay
    except ImportError as e:
        logger.warning("atendimento_replay_agente_sem_executor", err=type(e).__name__)
        return None
    try:
        resumo = await _replay.replay_noturno()
    except Exception as e:  # noqa: BLE001
        logger.error("atendimento_replay_agente_falhou", err=type(e).__name__)
        return None
    # O resumo é só contagem (o executor não devolve texto).
    logger.info("atendimento_replay_agente_tick", **(resumo or {}))
    return resumo


# Comunicador (01/10/2026): os dois crons ficam em minutos PARES, a cada
# 10 min — fora dos ímpares da leitura das caixas (que também lê o ML), do
# :00/:30 dos crons de token (o refresh token do ML é de uso único e o cron
# de token renova sem a trava do atendimento) e do {4,14,…} do preço da
# Amazon e do espelho de NF-e. As reclamações no :06…; a etiqueta 2 min
# depois, no :08…, já com o que a leitura das reclamações gravou.
_ATENDIMENTO_RECLAMACOES_MINUTOS = {6, 16, 26, 36, 46, 56}
_ATENDIMENTO_ETIQUETAS_MINUTOS = {8, 18, 28, 38, 48, 58}
# Avaliações (02/10/2026): a cada 30 min, no :12 e no :42 — par, fora do
# :00/:30 dos crons de token (a rodada também lê o ML), dos ímpares da
# leitura das caixas, do {4,14,…}, do :22 do índice de pedidos e das
# reclamações/etiquetas acima.
_ATENDIMENTO_AVALIACOES_MINUTOS = {12, 42}
# Carrinho dos sites e redes sociais (02/10/2026). O carrinho a cada 30 min,
# no :14/:44 (só chama os dois sites, na Hostinger); as redes a cada 15 min,
# no :09/:24/:39/:54 — fora do :00/:30, das reclamações (:06…), das
# etiquetas (:08…), das avaliações (:12/:42) e do carrinho, e longe do
# :05/:15… da reconciliação das postagens, do :02 da autopostagem e do :47
# das métricas, que também falam com a Graph API da Meta.
_ATENDIMENTO_CARRINHOS_MINUTOS = {14, 44}
_ATENDIMENTO_REDES_MINUTOS = {9, 24, 39, 54}


async def _carimbar_rodada_atendimento(
    rodada: str, resumo: dict | None, *, ligada: bool = True
) -> None:
    """Carimba no Redis a rodada de reclamações/avaliações — é daí que o
    /atendimento (a faixa "lojas sem ler" da Caixa,
    services/vigia_leitura_atendimento.py) sabe que ela parou: a rodada não tem
    caixa em `atendimento_canais` com `ultimo_ok_em`. Ligada: a primeira vez
    que rodou e o último sucesso. Desligada de propósito: apaga os dois — ao
    religar, a carência recomeça e o carimbo velho não acusa "parada há 3
    semanas". Nunca levanta: o carimbo é acessório."""
    try:
        from app.services.vigia_leitura_atendimento import carimbar_rodada, esquecer_rodada

        if ligada:
            await carimbar_rodada(rodada, resumo)
        else:
            await esquecer_rodada(rodada)
    except Exception as e:  # noqa: BLE001
        logger.warning("atendimento_carimbo_falhou", rodada=rodada, err=type(e).__name__)


async def atendimento_reclamacoes(ctx: dict) -> dict | None:
    """A cada 10 min (:06…): reclamações, mediações e devoluções da plataforma.

    Lê as reclamações de cada conta do ML (só GET: busca das abertas e das
    encerradas recentes; mensagens só da que mexeu, com teto por conta) e
    liga as devoluções/disputas de Shopee e TikTok que a Logística já leu
    (sem chamada nova). Grava em `atendimento_reclamacoes`, cria a conversa
    `reclamacao` do ML (bloqueada: só leitura) e recalcula a etiqueta — ver
    services/atendimento/reclamacoes.py. Nada sai para a plataforma; nada é
    marcado como lido. Uma rodada por vez (trava no Redis, 9 min).

    Interruptor próprio: só roda com `atendimento_reclamacoes_ativa` E
    `atendimento_leitura_ativa` (os dois nascem desligados). Com a leitura
    já ligada em produção, é o `ATENDIMENTO_RECLAMACOES_ATIVA=true` no .env
    que liga esta rodada — o deploy sozinho não.
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_reclamacoes_ativa):
        await _carimbar_rodada_atendimento("reclamacoes", None, ligada=False)
        return None
    from app.services.atendimento import reclamacoes as _atendimento_reclamacoes

    try:
        resumo = await _atendimento_reclamacoes.atendimento_reclamacoes(ctx)
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_reclamacoes_falhou", err=type(e).__name__)
        return None
    await _carimbar_rodada_atendimento("reclamacoes", resumo)
    return resumo


async def atendimento_etiquetas(ctx: dict) -> dict | None:
    """A cada 10 min (:08…): a etiqueta (status atual) do que mudou fora da leitura.

    O Bling (83955 Aguardando Cancelamento, 83957 Aguardando Devolução), a
    trilha do robô da Margem e as reclamações abrem e fecham etiqueta sem
    passar pelo sync. Só banco: escolhe as conversas que podem ter mudado
    (mensagem nos últimos 7 dias, etiqueta urgente ou trocada à mão, pedido
    em 83955/83957, reclamação aberta) e recalcula em lotes de 200 — ver
    services/atendimento/etiqueta_cron.py. Uma rodada por vez (trava no
    Redis). Interruptor próprio: só roda com `atendimento_etiquetas_ativa` E
    `atendimento_leitura_ativa` (os dois nascem desligados) — o deploy
    sozinho não liga.
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_etiquetas_ativa):
        return None
    from app.services.atendimento import etiqueta_cron as _atendimento_etiqueta_cron

    try:
        return await _atendimento_etiqueta_cron.atendimento_etiquetas(ctx)
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_etiquetas_falhou", err=type(e).__name__)
        return None


async def atendimento_avaliacoes(ctx: dict) -> dict | None:
    """A cada 30 min (:12/:42): as avaliações de venda da Shopee e do ML.

    Shopee em toda rodada (a primeira de cada loja importa 30 dias; depois a
    página do topo e a releitura, pelo id, das sem resposta que passaram da
    carência); ML a cada 4 h (a opinião do produto, que traz o pedido). A
    avaliação SEM resposta da loja vira pendência: a conversa `avaliacao` e
    a etiqueta AVALIAÇÃO no pedido, até ser respondida ou tratada — ver
    services/atendimento/avaliacoes.py. Só GET na plataforma; nada é
    respondido aqui. Uma rodada por vez (trava no Redis, 25 min).

    Interruptor próprio: só roda com `atendimento_avaliacoes_ativa` E
    `atendimento_leitura_ativa` (os dois nascem desligados). Com a leitura
    já ligada em produção, é o `ATENDIMENTO_AVALIACOES_ATIVA=true` no .env
    que liga esta rodada — o deploy sozinho não. Ligada, ela assume as
    avaliações da Shopee e o `atendimento_indexar_pedidos` fica só com os
    pedidos.
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_avaliacoes_ativa):
        await _carimbar_rodada_atendimento("avaliacoes", None, ligada=False)
        return None
    from app.services.atendimento import avaliacoes as _atendimento_avaliacoes

    try:
        resumo = await _atendimento_avaliacoes.atendimento_avaliacoes(ctx)
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_avaliacoes_falhou", err=type(e).__name__)
        return None
    await _carimbar_rodada_atendimento("avaliacoes", resumo)
    return resumo


async def atendimento_carrinhos(ctx: dict) -> dict | None:
    """A cada 30 min (:14/:44): o carrinho abandonado dos sites Charlots e Uranyx.

    Um GET por site na rota de leitura dele (`/api/davinci/carrinhos`, com o
    mesmo token do estoque): o carrinho de lojista parado há mais de
    `atendimento_carrinho_horas` vira a conversa `carrinho` com a etiqueta
    CARRINHO; a finalização pelo WhatsApp fecha como recuperado, 7 dias sem
    ela como não recuperado — ver services/atendimento/carrinhos.py. Nada é
    mandado ao lojista.

    Interruptor próprio: só roda com `atendimento_carrinhos_ativa` E
    `atendimento_leitura_ativa` (os dois nascem desligados) — o deploy
    sozinho não liga.
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_carrinhos_ativa):
        return None
    from app.services.atendimento import carrinhos as _atendimento_carrinhos

    try:
        return await _atendimento_carrinhos.atendimento_carrinhos(ctx)
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_carrinhos_falhou", err=type(e).__name__)
        return None


# Mensagens automáticas (05/10/2026): nos minutos PARES, logo depois da
# leitura das caixas (ímpares) — o menu sai de 1 a 4 min depois da mensagem.
_ATENDIMENTO_AUTOMACOES_MINUTOS = set(range(0, 60, 2))


async def atendimento_automacoes(ctx: dict) -> dict | None:
    """Minutos pares: o motor das mensagens automáticas (modo seco até a troca).

    Descobre os gatilhos (mensagem do comprador, pedido pago no Bling,
    entregue/concluído na Logística), decide as que venceram e compara com o
    que o Duoke mandou — ver services/atendimento/automacoes.py. Com a regra
    em `simular` (todas, na semente da 0366) NADA sai: só registra. Uma
    rodada por vez (trava no Redis, 110 s).

    Interruptor próprio: só roda com `atendimento_automacoes_ativa` E
    `atendimento_leitura_ativa` (os dois nascem desligados) — o deploy
    sozinho não liga. Enviar de verdade ainda exige
    `atendimento_automacoes_envio`, o envio geral e a regra em `enviar`.
    """
    from app.services.atendimento import automacoes as _atendimento_automacoes

    try:
        return await _atendimento_automacoes.atendimento_automacoes(ctx)
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_automacoes_falhou", err=type(e).__name__)
        return None


# Troca de lote automática (item 4, fase 4c — decisão (a) do Eduardo,
# 07/10/2026): a cada 10 min no :03… — ímpar como o robô de lote
# (`prioridade_estoque_tick`), fora do :00/:30 dos crons de token, do :15 do
# token do Bling e do :15/:45 do Robô da Margem, e logo antes de um minuto
# par do sweep de NF, que pega o pedido de volta em Em aberto.
_ATENDIMENTO_TROCA_LOTE_MINUTOS = {3, 13, 23, 33, 43, 53}


async def atendimento_troca_lote(ctx: dict) -> dict | None:
    """A cada 10 min (:03…): troca o LOTE do pedido em 83955 por falta de estoque.

    O mesmo produto em outro lote (nível 0: dg053.ci → dg053.sp), sem aceite
    do cliente, pelos passos do botão Trocar (`troca.executar` no modo
    automático: um PUT, 83955 → 9 → 6, a NF de volta à fila) — ver
    services/atendimento/troca_lote_auto.py. Até 10 pedidos por rodada, uma
    troca por pedido, uma rodada por vez (trava no Redis, 540 s).

    Só roda com `atendimento_troca_ativa` E `atendimento_troca_lote_auto` (as
    duas nascem desligadas) e respeita a lista piloto. Desligado não lê nem o
    banco — nenhum GET no Bling.
    """
    if not (_settings.atendimento_troca_ativa and _settings.atendimento_troca_lote_auto):
        return None
    from app.services.atendimento import troca_lote_auto as _troca_lote_auto

    try:
        return await _troca_lote_auto.atendimento_troca_lote(ctx)
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_troca_lote_falhou", err=type(e).__name__)
        return None


# O brinde automático (07/12/2026, o dono): a cada 2 min, no segundo 30 dos minutos PARES.
# O robô da prioridade de estoque (`prioridade_estoque_tick`) começa no segundo 0 dos
# ímpares e reescreve o pedido inteiro em Em aberto: a rodada daqui não começa pedido
# depois de 15 s (`brinde_auto.ORCAMENTO_S`) e ainda segura o lock da volta dele. O sweep
# da NF roda no segundo 0 dos pares e leva de 0 a 3 s.
_ATENDIMENTO_BRINDE_AUTO_MINUTOS = set(range(0, 60, 2))


async def atendimento_brinde_auto(ctx: dict) -> dict | None:
    """A cada 2 min: põe o brinde no pedido não pago que foi pago depois da oferta.

    Pelos passos e travas do botão do Comunicador (`brinde.adicionar` sem pessoa: um
    PUT, a linha a R$ 0,01, o total igual, a linha na tela Pedidos) — ver
    services/atendimento/brinde_auto.py. Até 5 pedidos por rodada, uma rodada por vez
    (trava no Redis, 300 s). Sai na hora com `atendimento_brinde_auto` desligada.
    """
    if not _settings.atendimento_brinde_auto:
        return None
    from app.services.atendimento import brinde_auto as _brinde_auto

    try:
        return await _brinde_auto.atendimento_brinde_auto(ctx)
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_brinde_auto_falhou", err=type(e).__name__)
        return None


async def atendimento_redes(ctx: dict) -> dict | None:
    """A cada 15 min (:09/:24/:39/:54): comentários e menções do Instagram e do Facebook.

    Só GET na Graph API, com o token do "DaVinci Publicador": as mídias dos
    últimos 30 dias da Charlots e da Uranyx, os comentários e as menções viram
    conversas `comentario` com a etiqueta MÍDIA — ver
    services/atendimento/redes.py. Sem o escopo de comentários no token, o
    canal fica `sem_escopo` na aba Lojas. Nada é respondido aqui.

    Interruptor próprio: só roda com `atendimento_redes_ativa` E
    `atendimento_leitura_ativa` (os dois nascem desligados).
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_redes_ativa):
        return None
    from app.services.atendimento import redes as _atendimento_redes

    try:
        return await _atendimento_redes.atendimento_redes(ctx)
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_redes_falhou", err=type(e).__name__)
        return None


# Zap (WhatsApp Cloud API, RF10 — docs/zap/desenho.md §5.2): o webhook só
# grava o evento cru (`atendimento_zap_eventos`); quem processa é o worker.
# O job vem do webhook (coalescido: um por rajada de 3 s) e o cron de 1 min
# é a rede. Os dois saem na hora com a leitura desligada
# (`atendimento_leitura_ativa` E `atendimento_zap_leitura_ativa`, as duas
# nascem desligadas): os eventos ficam pendentes até ligarem.


async def atendimento_zap_processar(ctx: dict) -> dict | None:  # noqa: ARG001
    """Enfileirado pelo webhook do Zap: processa a caixa de entrada do WhatsApp.

    Um evento por transação, com commit a cada um (o "Enviar" da tela nunca
    espera um lote) — ver services/atendimento/zap_entrada.py. Uma rodada por
    vez (trava no Redis, 120 s); apaga o pedido coalescido ao começar.
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_zap_leitura_ativa):
        return None
    from app.services.atendimento import zap_entrada as _zap_entrada

    try:
        return await _zap_entrada.rodada(origem="job")
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_zap_processar_falhou", err=type(e).__name__)
        return None


async def atendimento_zap_varrer(ctx: dict) -> dict | None:  # noqa: ARG001
    """A cada minuto (segundo 45): a rede do Zap — o que o job não pegou
    (enfileirar falhou, evento em backoff, status esperando a mensagem)."""
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_zap_leitura_ativa):
        return None
    from app.services.atendimento import zap_entrada as _zap_entrada

    try:
        return await _zap_entrada.rodada(origem="cron")
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_zap_varrer_falhou", err=type(e).__name__)
        return None


async def atendimento_zap_saude(ctx: dict) -> dict | None:  # noqa: ARG001
    """A cada 15 min (Onda 4, 27/10/2026 — docs/zap/desenho.md §12): a saúde do Zap.

    Renova da Meta o que só ela sabe (só GET: o token uma vez por dia, os apps
    inscritos na conta, a qualidade e o `webhook_configuration` de cada
    número), calcula os alarmes da lista do desenho e avisa os
    administradores (o Alerta do DaVinci; um por alarme por dia). Sai na hora
    com a leitura do Zap desligada. Nunca levanta.
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_zap_leitura_ativa):
        return None
    from app.services.atendimento import zap_saude as _zap_saude

    try:
        return await _zap_saude.rodada()
    except Exception as e:  # noqa: BLE001 — o serviço já não levanta; cinto
        logger.error("atendimento_zap_saude_falhou", err=type(e).__name__)
        return None


async def atendimento_zap_limpeza(ctx: dict) -> dict | None:  # noqa: ARG001
    """Uma vez por dia (Onda 4): a retenção do Zap (docs/zap/desenho.md §10.5).

    A mídia passada dos 180 dias perde o arquivo (o balão diz "mídia
    expirada"); os eventos PROCESSADOS com mais de 30 dias somem (o pendente
    fica — apagar perderia mensagem); as sobras de download de um worker que
    caiu. Sai na hora com a leitura do Zap desligada. Nunca levanta.
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_zap_leitura_ativa):
        return None
    from app.services.atendimento import zap_saude as _zap_saude

    try:
        return await _zap_saude.limpeza()
    except Exception as e:  # noqa: BLE001
        logger.error("atendimento_zap_limpeza_falhou", err=type(e).__name__)
        return None


async def atendimento_zap_baixar_midia(ctx: dict, midia_id: str) -> str | None:  # noqa: ARG001
    """Baixa UMA mídia recebida pelo Zap (Onda 3, 27/10/2026 — docs/zap/desenho.md §5.5).

    Enfileirado pela rodada do processador (logo depois do commit das
    mensagens) e pelo `varrer` (a rede: backoff vencido, worker que caiu no
    meio) — um job por TENTATIVA (`zap_midia.enfileirar_pendentes`). A URL da
    Meta vale ~5 min: baixa na hora, com o Bearer só para host da lista, e
    guarda a cópia por 180 dias. Sai na hora com a leitura desligada (baixar
    é ler). Nunca levanta: o erro vira `pendente` com backoff na própria
    mídia.
    """
    if not (_settings.atendimento_leitura_ativa and _settings.atendimento_zap_leitura_ativa):
        return None
    from app.services.atendimento import zap_midia as _zap_midia

    try:
        return await _zap_midia.baixar_job(midia_id)
    except Exception as e:  # noqa: BLE001 — a mídia fica `baixando` e o prazo a devolve à fila
        logger.error("atendimento_zap_baixar_midia_falhou", err=type(e).__name__)
        return None


# A ponte da Central de e-mail (08/10/2026): uma volta por minuto, com a
# trava no Redis (uma de cada vez — a reserva da meta é a segunda defesa).
_MAIL_PONTE_TRAVA = "davinci:mail:ponte:trava"
_MAIL_PONTE_TRAVA_TTL_S = 300


async def _sac_na_hora() -> None:
    """O formulário do SAC do site aparece na Garantia com o Confirmar logo
    depois que a ponte grava o e-mail (06/11/2026, Eduardo: "não temos como
    aumentar a velocidade?"): antes só a volta de 15 min da garantia ligava.
    Só as conversas de protocolo mexidas nos últimos 10 min; falha aqui não
    atrapalha a ponte (a volta de 15 min liga de novo)."""
    if not get_settings().garantia_automatica:
        return
    from app.services import garantia_sac

    try:
        async with session_scope() as s:
            r = await garantia_sac.sincronizar_sac(
                s, desde=datetime.now(UTC) - timedelta(minutes=10)
            )
            await s.commit()
        if r.get("casos_novos") or r.get("ligados") or r.get("desligados"):
            logger.info("sac_na_hora", **r)
    except Exception as e:  # noqa: BLE001 — a volta de 15 min tenta de novo
        logger.warning("sac_na_hora_falhou", err=type(e).__name__)


async def mail_ponte(ctx: dict) -> dict | None:  # noqa: ARG001
    """A cada minuto: os e-mails novos da Central → a conversa do /atendimento.

    SÓ nas caixas com a ponte LIGADA (`mail_mailbox_settings.ponte_ligada`,
    nasce desligada) e só o que chegou depois do corte: sem caixa ligada, não
    faz nada (nem decifra). Também passa o status das respostas pela fila da
    Central para a mensagem da conversa (enviada, falhou, revisar). Nada sai
    para fora daqui: quem envia é o Mac. Ver services/mail_atendimento/ponte.py.
    """
    from app.redis_client import redis as _redis
    from app.services.mail_atendimento import ponte as _mail_ponte
    from app.services.mail_atendimento import saude as _mail_saude

    try:
        pegou = await _redis.set(_MAIL_PONTE_TRAVA, "1", nx=True, ex=_MAIL_PONTE_TRAVA_TTL_S)
    except Exception as e:  # noqa: BLE001 — sem Redis, a reserva da meta segura
        logger.warning("mail_ponte_trava_indisponivel", err=type(e).__name__)
        pegou = True
    if not pegou:
        return {"pulado": True}
    try:
        async with session_scope() as s:
            resumo = await _mail_ponte.rodar(s)
        # A volta terminou: o carimbo que a faixa "sem ler" olha (a ponte parada
        # com e-mail esperando acende a faixa — saude.caixas_paradas).
        await _mail_saude.carimbar_ponte()
        await _sac_na_hora()
        return resumo
    except Exception as e:  # noqa: BLE001 — a próxima volta tenta de novo
        logger.error("mail_ponte_falhou", err=type(e).__name__)
        return None
    finally:
        try:
            await _redis.delete(_MAIL_PONTE_TRAVA)
        except Exception:  # noqa: BLE001, S110 — a trava vence sozinha (TTL)
            pass


# O índice leve da aba E-mail › Caixas (09/10/2026): uma volta por minuto,
# com a trava no Redis (a trava por caixa no Postgres é a segunda defesa —
# a rota também indexa quando falta pouco).
_MAIL_CAIXA_TRAVA = "davinci:mail:caixa_indice:trava"
_MAIL_CAIXA_TRAVA_TTL_S = 300


async def mail_caixa_indice(ctx: dict) -> dict | None:  # noqa: ARG001
    """A cada minuto (segundo 30): a pasta e a loja PROVÁVEL dos e-mails que faltam no índice.

    Um lote de cada caixa por vez, o mais novo primeiro (commit por lote), até
    o teto da volta (`indice.JOB_MAXIMO` e-mails ou `indice.JOB_SEGUNDOS`),
    descansando entre um e-mail e outro o tempo que gastou nele (no máximo
    metade do event loop deste worker, que também roda a ponte). Só lê a
    Central (decifra em memória) e escreve o índice: nunca grava meta, nunca
    cria conversa, nunca muda a ponte. Ver services/mail_atendimento/indice.py.
    """
    from app.redis_client import redis as _redis
    from app.services.mail_atendimento import indice as _mail_indice

    try:
        pegou = await _redis.set(_MAIL_CAIXA_TRAVA, "1", nx=True, ex=_MAIL_CAIXA_TRAVA_TTL_S)
    except Exception as e:  # noqa: BLE001 — sem Redis, a trava por caixa segura
        logger.warning("mail_caixa_indice_trava_indisponivel", err=type(e).__name__)
        pegou = True
    if not pegou:
        return {"pulado": True}
    try:
        async with session_scope() as s:
            return await _mail_indice.rodar(s)
    except Exception as e:  # noqa: BLE001 — a próxima volta continua de onde parou
        logger.error("mail_caixa_indice_falhou", err=type(e).__name__)
        return None
    finally:
        try:
            await _redis.delete(_MAIL_CAIXA_TRAVA)
        except Exception:  # noqa: BLE001, S110 — a trava vence sozinha (TTL)
            pass


async def atendimento_importar_historico(
    ctx: dict,
    dias: int = 90,
    loja: str | None = None,
    seco: bool = False,
    forcar: bool = False,
) -> dict | None:
    """Importação do histórico do atendimento — NÃO agendada; só roda chamada à mão.

    O mesmo que `uv run python -m scripts.atendimento_importar_historico`,
    para enfileirar no worker de produção (`enqueue_job(
    "atendimento_importar_historico", dias=90)`) em vez de segurar um
    terminal por horas. Sem IA, sem alerta, nunca marca lido, retomável
    (services/atendimento/importar.py). Recusa sem a leitura ligada, a não
    ser com `forcar=True`.
    """
    from app.services.atendimento import importar as _atendimento_importar

    try:
        return await _atendimento_importar.importar_historico(
            dias=dias, loja=loja, seco=seco, forcar=forcar
        )
    except _atendimento_importar.ImportacaoRecusada as e:
        logger.warning("atendimento_importar_recusada", code=e.code)
        return {"recusada": e.code}
    except Exception as e:  # noqa: BLE001
        logger.error("atendimento_importar_falhou", err=type(e).__name__)
        return None


async def marketing_postagens_publicar(ctx: dict) -> None:
    """A cada minuto: publica as postagens que já podem sair.

    `proximas_para_publicar` é quem decide QUEM sai (fila `pendente`, teto
    diário por conta, espaçamento de 90 min) e já deixa as linhas reservadas —
    aqui só se executa, na ordem que ela devolveu.

    A trava é `settings.marketing_postagem_commit` (False por default, mesmo
    espírito do SELECTORS_CALIBRATED do executor): sem ela o robô percorre
    TUDO — acha o arquivo no disco, resolve a conta, monta a legenda — e grava
    `DRY: publicaria em @conta` sem tocar na Meta. É assim que se testa local e
    em produção antes de soltar de verdade na conta da marca.

    Com commit ligado: decifra o token da conta (`cipher.decrypt_json`, que
    nunca é logado), chama o `meta_client` da plataforma e grava o resultado. O
    `container_id` é persistido pelo callback ANTES da chamada que publica —
    publicar não tem desfazer, então a reconciliação precisa ter por onde
    perguntar "será que saiu?" se este processo morrer no meio.

    Uma exceção inesperada NÃO derruba o tick: aquela linha fica reservada e o
    `marketing_postagens_reconciliar` a resolve (consultando, nunca
    republicando)."""
    if not _settings.enable_marketing:
        return
    from pathlib import Path

    from app.models.marketing import MarketingCreativeFile
    from app.models.marketing_postagem import (
        STATUS_FALHOU,
        STATUS_PUBLICADO,
        STATUS_REVISAR,
        MarketingPostagem,
        RedeSocialToken,
    )
    from app.services.marketing import link_criativo, meta_client, youtube_client
    from app.services.marketing import postagens as _postagens

    async with session_scope() as s:
        try:
            fila = await _postagens.proximas_para_publicar(s) or []
        except Exception as e:  # noqa: BLE001
            logger.error("marketing_postagens_publicar_failed", err=str(e)[:300])
            return
        # Cópia em valores simples ANTES do laço: se uma postagem estourar, o
        # `rollback` do except EXPIRA todas as linhas da sessão — ler
        # `postagem.id` da linha seguinte viraria lazy-load, proibido em sessão
        # async. Com o retrato em mãos, uma falha não contamina as outras.
        alvos = [
            {
                "id": p.id,
                "conta": p.conta or "conta sem @",
                "plataforma": p.plataforma,
                "file_id": p.file_id,
                "rede_social_id": p.rede_social_id,
                "legenda": p.legenda or "",
                "opcoes": p.opcoes or {},
            }
            for p in fila
        ]
        # Shopee Vídeo por ÚLTIMO (sort estável: IG/FB/YT mantêm a ordem do
        # lease). A máquina da Shopee é retomável e pode esperar a
        # transcodificação dela dentro do tique; na frente, essa espera
        # seguraria o Reel das outras contas da marca — que caem na mesma
        # grade das 12h/19h.
        alvos.sort(key=lambda a: a["plataforma"] == _postagens.PLATAFORMA_SHOPEE)
        publicadas = secas = falhas = adiadas = 0
        # Orçamento do tick: o job tem 1200s no cron, e um Reel sozinho pode
        # levar 600s de upload + 300s de poll. Passado o teto, o que ainda NÃO
        # foi tocado volta pra fila — melhor o próximo tick pegar do que o arq
        # matar o processo no meio de uma publicação.
        comeco = datetime.now(UTC)
        orcamento = timedelta(seconds=600)
        for indice, alvo in enumerate(alvos):
            conta = alvo["conta"]
            if datetime.now(UTC) - comeco > orcamento:
                restantes = alvos[indice:]
                await _postagens.devolver_para_fila(
                    s,
                    [a["id"] for a in restantes if a["plataforma"] != _postagens.PLATAFORMA_SHOPEE],
                    motivo="a fila do minuto encheu — volta no próximo ciclo",
                )
                # A linha da Shopee retomada tem `container_id` (o upload em
                # andamento), e o `devolver_para_fila` genérico não toca em
                # linha com container: ela ficaria `publicando` até o
                # reconciliador. Volta pela própria máquina, sem chamar a
                # Shopee e com o progresso intacto.
                from app.services.marketing import shopee_video_publicador

                for a in restantes:
                    if a["plataforma"] == _postagens.PLATAFORMA_SHOPEE:
                        await shopee_video_publicador.devolver(
                            s, a["id"], "a fila do minuto encheu — continua no próximo ciclo"
                        )
                break
            try:
                # AGENDAR NÃO É AUTORIZAR PRA SEMPRE. Entre o agendamento e
                # este instante o criativo pode ter sido reprovado, a conta
                # desativada, o `postagem_auto` desligado ou a conta pode ter
                # recebido outros posts. As guardas rodam de novo, agora.
                linha = await s.get(MarketingPostagem, alvo["id"])
                motivo = await _postagens.revalidar(s, linha) if linha else "postagem_sumiu"
                if motivo in _postagens.MOTIVOS_ADIAVEIS:
                    # Só ainda não é hora: volta pra fila sem gastar tentativa.
                    # É isto que segura a rajada de catch-up depois de o worker
                    # ficar parado — sem ele os posts atrasados sairiam todos
                    # colados na mesma conta.
                    await _postagens.adiar(s, linha, motivo=motivo)
                    adiadas += 1
                    continue
                if motivo:
                    if alvo["plataforma"] == _postagens.PLATAFORMA_SHOPEE:
                        # A da Shopee pode estar no meio do caminho (upload
                        # feito, rascunho pronto na loja): fecha pela máquina,
                        # que apaga o rascunho órfão e zera o container — sem
                        # isso o "tentar de novo" ficaria travado e o rascunho
                        # sobraria na Shopee.
                        from app.services.marketing import shopee_video_publicador

                        await shopee_video_publicador.recusar(
                            s, alvo["id"], f"não pôde publicar em {conta}: {motivo}"
                        )
                        falhas += 1
                        continue
                    await _postagens.registrar_resultado(
                        s,
                        alvo["id"],
                        status=STATUS_FALHOU,
                        result=f"não pôde publicar em {conta}: {motivo}",
                    )
                    falhas += 1
                    continue

                arquivo = await s.get(MarketingCreativeFile, alvo["file_id"])
                caminho = Path(_settings.uploads_dir) / arquivo.file_rel if arquivo else None
                # Conferir o arquivo ANTES do modo seco: um "DRY ok" com o
                # vídeo sumido do disco seria um teste que mente.
                if caminho is None or not caminho.is_file():
                    await _postagens.registrar_resultado(
                        s,
                        alvo["id"],
                        status=STATUS_FALHOU,
                        result="arquivo do criativo não está no disco do servidor",
                    )
                    falhas += 1
                    continue

                if not _settings.marketing_postagem_commit:
                    await _postagens.registrar_resultado(
                        s,
                        alvo["id"],
                        status=STATUS_PUBLICADO,
                        result=(
                            f"DRY: publicaria em {conta} ({alvo['plataforma']}) — "
                            f"{arquivo.file_name}"
                        ),
                    )
                    secas += 1
                    continue

                if alvo["plataforma"] == _postagens.PLATAFORMA_SHOPEE:
                    # Shopee Vídeo (08/10/2026): máquina de estados RETOMÁVEL
                    # — sobe, espera a Shopee processar, monta o rascunho e
                    # posta, gravando cada passo. Quando a Shopee ainda está
                    # processando, a linha volta pra `pendente` e o próximo
                    # tique continua de onde parou. Credencial própria (app
                    # de vídeo por conta, renovação com trava de linha) — não
                    # passa pelo token genérico abaixo.
                    from app.services.marketing import shopee_video_publicador

                    # O que sobra do orçamento do minuto, no máximo o teto da
                    # máquina: ela espera a Shopee só dentro disso e devolve a
                    # linha pra fila (o próximo tique continua).
                    sobra = (orcamento - (datetime.now(UTC) - comeco)).total_seconds()
                    acao = await shopee_video_publicador.publicar_postagem(
                        s,
                        alvo["id"],
                        caminho,
                        orcamento_s=max(0.0, min(shopee_video_publicador.ORCAMENTO_TICK_S, sobra)),
                    )
                    if acao == shopee_video_publicador.PUBLICADO:
                        publicadas += 1
                    elif acao == shopee_video_publicador.AGUARDANDO:
                        adiadas += 1
                    else:
                        falhas += 1
                    continue

                tok = (
                    (
                        await s.execute(
                            select(RedeSocialToken).where(
                                RedeSocialToken.rede_social_id == alvo["rede_social_id"]
                            )
                        )
                    )
                    .scalars()
                    .first()
                )
                if tok is None or not tok.token_enc or not tok.external_user_id:
                    await _postagens.registrar_resultado(
                        s,
                        alvo["id"],
                        status=STATUS_FALHOU,
                        result=f"{conta} não tem token conectado — reconecte a conta",
                    )
                    falhas += 1
                    continue
                try:
                    segredos = decrypt_json(tok.token_enc)
                    # O token da PÁGINA é o que a doc de Content Publishing
                    # pede ("A Page access token requested from your app user
                    # who can perform the CREATE_CONTENT task on the Page").
                    # Só existe na trilha do Facebook e é gravado no conectar;
                    # sem ele, cai no token colado — que costuma funcionar
                    # quando o usuário do sistema tem CREATE_CONTENT, e é o
                    # único que existe na trilha do Instagram.
                    access_token = (
                        segredos.get("page_access_token")
                        or segredos.get("access_token")
                        # YouTube guarda o REFRESH token (que não expira) e
                        # troca por um access de 1h na hora de publicar. Aqui
                        # a variável só precisa provar "existe credencial".
                        or segredos.get("refresh_token")
                        or ""
                    ).strip()
                except Exception:  # noqa: BLE001
                    # Nada do erro de cifra vai pro `result`: ele pode carregar
                    # pedaço do material cifrado.
                    access_token = ""
                if not access_token:
                    await _postagens.registrar_resultado(
                        s,
                        alvo["id"],
                        status=STATUS_FALHOU,
                        result=f"token de {conta} ilegível — reconecte a conta",
                    )
                    falhas += 1
                    continue

                async def _gravar_container(cid: str, _pid=alvo["id"], _s=s) -> None:
                    """Carimba o id externo assim que ele existe — antes de publicar.

                    UPDATE direto (e não a linha do ORM) porque este commit pode
                    acontecer depois de um rollback de outra postagem do mesmo
                    tick, com os objetos expirados."""
                    await _s.execute(
                        update(MarketingPostagem)
                        .where(MarketingPostagem.id == _pid)
                        .values(container_id=cid)
                    )
                    await _s.commit()

                if alvo["plataforma"] == meta_client.PLATAFORMA_FACEBOOK:
                    res = await meta_client.publicar_reel_facebook(
                        page_id=tok.external_user_id,
                        token=access_token,
                        video_path=caminho,
                        legenda=alvo["legenda"],
                        # A agenda é NOSSA: quando a linha chega aqui, a hora já
                        # passou. Usar o `SCHEDULED` nativo do Facebook faria a
                        # mesma postagem se comportar diferente do Instagram
                        # (que não tem agendamento na API) — e o operador
                        # perderia o botão de cancelar.
                        agendado_para=None,
                        ao_criar_container=_gravar_container,
                    )
                elif alvo["plataforma"] == meta_client.PLATAFORMA_INSTAGRAM:
                    # Sem Página do Facebook (caso das marcas hoje) a Meta
                    # BAIXA o vídeo: mandamos um link assinado que vale 15 min
                    # e é gerado agora, nunca guardado. Com Página, o setting
                    # vira "binario" e o arquivo sobe direto (nada exposto).
                    # A trilha Instagram Login (conta sem Página) NÃO tem
                    # upload binário: ali o link é obrigatório, independente do
                    # setting.
                    so_link = (
                        _settings.marketing_postagem_upload == "link"
                        or tok.provedor == meta_client.PROVEDOR_INSTAGRAM
                    )
                    link = link_criativo.url_video(alvo["file_id"]) if so_link else None
                    res = await meta_client.publicar_reel_instagram(
                        ig_user_id=tok.external_user_id,
                        token=access_token,
                        video_path=caminho,
                        legenda=alvo["legenda"],
                        share_to_feed=bool(alvo["opcoes"].get("share_to_feed", True)),
                        video_url=link,
                        # Quem escolhe o host da Graph é a ORIGEM DO TOKEN.
                        provedor=tok.provedor,
                        ao_criar_container=_gravar_container,
                    )
                elif alvo["plataforma"] == youtube_client.PLATAFORMA_YOUTUBE:
                    # Sem container: o upload resumável devolve o id do vídeo
                    # na mesma chamada que envia os bytes. O que a gente
                    # carimba é a SESSÃO de upload, antes de subir — se o
                    # processo morrer no meio, é o registro que impede alguém
                    # de republicar às cegas e duplicar vídeo no canal.
                    res = await youtube_client.publicar_video_youtube(
                        refresh_token=access_token,
                        video_path=caminho,
                        legenda=alvo["legenda"],
                        ao_abrir_sessao=_gravar_container,
                    )
                else:
                    await _postagens.registrar_resultado(
                        s,
                        alvo["id"],
                        status=STATUS_FALHOU,
                        result=f"plataforma ainda não suportada: {alvo['plataforma']}",
                    )
                    falhas += 1
                    continue

                # Saúde da credencial na própria linha do token — é o que a tela
                # de Redes Sociais mostra sem nunca decifrar nada.
                if res.ok:
                    tok.last_ok_at = datetime.now(UTC)
                else:
                    tok.last_error = (res.erro or "")[:500] or None
                if res.ok:
                    status_final, texto = STATUS_PUBLICADO, f"publicado em {conta}"
                elif res.ambiguo:
                    # A chamada que publica SAIU e a resposta se perdeu. Chamar
                    # isso de "falhou" libera o retry — e o retry publica o
                    # segundo Reel. Fica em `revisar`: o reconciliador pergunta
                    # à Meta pelo container antes de qualquer coisa.
                    status_final = STATUS_REVISAR
                    texto = (
                        f"a Meta não respondeu depois do passo que publica em {conta}: "
                        f"{res.erro or 'sem resposta'}. NÃO republique — confira a conta "
                        "(o reconciliador consulta sozinho no próximo ciclo)."
                    )
                else:
                    status_final, texto = STATUS_FALHOU, (res.erro or "falhou sem motivo")
                await _postagens.registrar_resultado(
                    s,
                    alvo["id"],
                    status=status_final,
                    result=texto[:2000],
                    post_external_id=res.post_external_id,
                    post_url=res.post_url,
                    container_id=res.container_id,
                )
                publicadas += 1 if res.ok else 0
                falhas += 0 if res.ok else 1
            except Exception as e:  # noqa: BLE001
                # A linha fica reservada de propósito: quem resolve é o
                # reconciliador, CONSULTANDO — retentar cego duplicaria o Reel.
                await s.rollback()
                logger.error(
                    "marketing_postagens_publicar_item_failed",
                    postagem=str(alvo["id"]),
                    err=str(e)[:300],
                )
    if publicadas or secas or falhas or adiadas:
        logger.info(
            "marketing_postagens_publicar_tick",
            publicadas=publicadas,
            secas=secas,
            falhas=falhas,
            adiadas=adiadas,
        )


async def marketing_autopostagem(ctx: dict) -> None:
    """O robô escolhe o vídeo e a hora sozinho (Eduardo, 24/09/2026).

    De hora em hora, no minuto 2 (longe do congestionamento do :00). Só toca
    em conta que tem o interruptor ligado E a hora de início preenchida — o
    interruptor sozinho significava outra coisa até hoje, e há conta ligada por
    esse motivo.

    Ele AGENDA; quem publica é o `marketing_postagens_publicar`, que já roda a
    cada minuto. Duas cópias da lógica de publicar foi o que quebrou o modal do
    TikTok em 23/09 — não repito o erro.

    De hora em hora e não a cada minuto porque a grade é horária: rodar mais
    vezes não adianta nada, e cada passada varre criativos de todas as marcas.
    """
    if not _settings.enable_marketing:
        return
    from app.services.marketing.autopostagem import rodada

    async with session_scope() as s:
        try:
            r = await rodada(s)
        except Exception as e:  # noqa: BLE001
            logger.error("marketing_autopostagem_failed", err=str(e)[:300])
            return
    if r.get("agendadas"):
        logger.info("marketing_autopostagem_tick", **r)


async def _rodar_metricas(modo: str) -> None:
    """Uma rodada da leitura dos vídeos publicados, com uma rodada por vez.

    A trava no Redis existe porque agora são três portas pra mesma leitura (a
    noite, o passe de hora em hora e o botão da tela) e duas rodadas juntas
    leriam o mesmo post do TikTok duas vezes do mesmo IP. Travado: o passe de
    hora em hora e o botão simplesmente não rodam (o próximo resolve); a da
    noite tenta de novo em 5 min, porque é ela que fecha o retrato do dia.

    Sem Redis, roda sem trava (falha aberta): leitura dobrada é menos ruim
    que noite sem leitura. No fim grava a `ultima_rodada`, que é como a tela
    sabe que o "Atualizar agora" terminou.
    """
    if not _settings.enable_marketing:
        return
    from app.services.marketing.metricas import coletar

    travou = False
    try:
        travou = bool(await redis.set(_metricas.CHAVE_RODANDO, modo, nx=True, ex=1800))
        if not travou:
            if modo == "completo":
                raise Retry(defer=300)
            logger.info("marketing_metricas_pulada", modo=modo, motivo="outra_rodada_em_andamento")
            return
    except Retry:
        raise
    except Exception as e:  # noqa: BLE001 — Redis fora: roda sem trava
        logger.warning("marketing_metricas_trava_indisponivel", modo=modo, err=str(e)[:200])

    inicio = datetime.now(UTC)
    r: dict[str, int] = {"total": 0, "ok": 0, "falhou": 0}
    # A da noite grava no dia DA NOITE mesmo se começou depois da meia-noite
    # (fila atrasada, ou o Retry de 5 min): é o retrato do fim daquele dia.
    dia = _metricas.dia_da_noite(inicio) if modo == "completo" else None
    try:
        async with session_scope() as s:
            try:
                r = await coletar(s, modo=modo, dia=dia)
            except Exception as e:  # noqa: BLE001
                logger.error("marketing_metricas_failed", modo=modo, err=str(e)[:300])
    finally:
        try:
            if travou:
                await redis.delete(_metricas.CHAVE_RODANDO)
            await redis.set(
                _metricas.CHAVE_ULTIMA_RODADA,
                json.dumps(
                    {
                        "modo": modo,
                        "inicio": inicio.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                        "fim": datetime.now(UTC)
                        .isoformat(timespec="milliseconds")
                        .replace("+00:00", "Z"),
                        **r,
                    }
                ),
                ex=8 * 86400,
            )
        except Exception as e:  # noqa: BLE001 — o TTL solta a trava sozinho
            logger.warning("marketing_metricas_fim_sem_redis", modo=modo, err=str(e)[:200])
    logger.info("marketing_metricas_tick", modo=modo, **r)


async def marketing_postagens_metricas(ctx: dict) -> None:
    """Quanto cada vídeo publicado rendeu (Eduardo, 23/09/2026) — a leitura da noite.

    Um RETRATO por dia por publicação. As três redes devolvem número acumulado
    ("este vídeo tem 400 views"), nunca o do dia; é a diferença entre dois
    retratos que responde "quanto rendeu esta semana".

    Às 23:47 BRT (02:47 UTC) desde 24/09/2026 — era 04:20. Às 23:47 o dia D
    quase fechou, então o retrato de D é o número do FIM de D, e "views
    ganhas por dia" cai no dia certo. O das 04:20 de D era, na prática, o fim
    de D-1: o ganho de cada dia aparecia no dia seguinte. E a comparação "na
    mesma idade" (D+1, D+3, D+7) precisa de uma leitura perto do fim de cada
    dia de vida do vídeo. Lê TUDO, o mais atrasado primeiro.
    """
    await _rodar_metricas("completo")


async def marketing_postagens_metricas_recentes(ctx: dict) -> None:
    """De hora em hora (menos na hora da noite): o vídeo novo e a falha recente.

    Eduardo, 24/09/2026: "esses vídeos ainda não aparecem… será que demora?".
    Demorava até 16 h — o vídeo só ganhava número na leitura da madrugada.
    Este passe lê o que NUNCA foi lido (com 20 min de publicado), e tenta de
    novo o que falhou nos últimos 14 dias. Não relê o resto: número acumulado
    lido de hora em hora não traz informação nova, só gasta cota e IP.
    """
    await _rodar_metricas("recentes")


async def chamados_atualizar_api(ctx: dict) -> dict[str, int]:
    """Botão Atualizar da aba Chamados (fila UI, 09/11/2026): a leitura pela API
    de todos os chamados abertos — a mesma passada do :25 (`sync_respostas`),
    na hora. A trava de 15 min do clique fica no router; esta é a de não ler
    junto com o cron. RETORNA o resumo, que o GET /atualizar/{job_id} entrega
    pra tela."""
    async with _trava_com_heartbeat(
        ctx.get("redis"), chamados_atualizar.TRAVA_SYNC, nome="chamados_atualizar"
    ) as livre:
        if not livre:
            logger.info("chamados_atualizar_pulado", reason="leitura_em_andamento")
            return {"pulado_ja_rodando": 1}
        async with session_scope() as s:
            resumo = await chamados_devolucao_sync.sync_respostas(s)
        resumo.update(await _chamados_melhor_envio_passada())
        logger.info("chamados_atualizar_done", **resumo)
        return {k: v for k, v in resumo.items() if isinstance(v, int)}


async def _chamados_melhor_envio_passada() -> dict:
    """13/11: atendimentos do Melhor Envio (Envios › Atendimentos) na aba Chamados —
    só leitura, pelo token da Conciliação. Roda dentro da trava da leitura (:25 e
    botão Atualizar). Falha aqui não derruba a leitura das plataformas."""
    from app.services import chamados_melhor_envio

    try:
        async with session_scope() as s:
            return await chamados_melhor_envio.sincronizar(s)
    except Exception as e:  # noqa: BLE001
        logger.warning("chamados_melhor_envio_falhou", err=str(e)[:300])
        return {"me_falhas": 1}


async def marketing_postagens_metricas_agora(ctx: dict) -> None:
    """O botão "Atualizar agora" da tela (fila UI, não cron).

    Lê o nunca lido e a última semana que não foi lida nos últimos 10 min. A
    trava de 10 min do botão fica no router; aqui é a mesma rodada de sempre.
    """
    await _rodar_metricas("agora")


async def marketing_postagens_reconciliar(ctx: dict) -> None:
    """A cada 10 min: postagem presa em `containering`/`publicando` há > 15 min.

    Publicar NÃO é idempotente: um timeout DEPOIS que a Meta aceitou é
    indistinguível de uma falha antes dela. Então aqui não existe retry — o
    robô PERGUNTA pelo `container_id`/`post_external_id` que ficou gravado:

      • saiu     → `publicado`, com o link (e ninguém republica);
      • não saiu → `revisar`, que é um humano decidindo se refaz.

    Em modo seco nem pergunta: sem commit nenhuma chamada à Meta aconteceu, uma
    linha presa só pode ser worker morto no meio — vai direto pra `revisar`."""
    if not _settings.enable_marketing:
        return
    from app.models.marketing_postagem import (
        STATUS_CONTAINERING,
        STATUS_PUBLICADO,
        STATUS_PUBLICANDO,
        STATUS_REVISAR,
        MarketingPostagem,
        RedeSocialToken,
    )
    from app.services.marketing import meta_client
    from app.services.marketing import postagens as _postagens

    limite = datetime.now(UTC) - timedelta(minutes=15)
    # Depois de 48h insistindo, a Meta não vai mudar de ideia: a linha fica em
    # `revisar` pro operador e o cron para de perguntar.
    idade_max = datetime.now(UTC) - timedelta(hours=48)
    async with session_scope() as s:
        presas = (
            (
                await s.execute(
                    select(MarketingPostagem)
                    .where(
                        or_(
                            and_(
                                MarketingPostagem.status.in_(
                                    (STATUS_CONTAINERING, STATUS_PUBLICANDO)
                                ),
                                # `claimed_at` é o carimbo de quando o publicador
                                # pegou a linha; sem ele (estado escrito por outro
                                # caminho) vale o `updated_at`.
                                or_(
                                    MarketingPostagem.claimed_at <= limite,
                                    and_(
                                        MarketingPostagem.claimed_at.is_(None),
                                        MarketingPostagem.updated_at <= limite,
                                    ),
                                ),
                            ),
                            # A DÚVIDA também volta aqui: o publicador manda pra
                            # `revisar` quando a chamada que publica não respondeu.
                            # Essa linha tem container e não tem link — é
                            # exatamente a pergunta que este cron sabe fazer, e
                            # deixá-la parada seria empurrar pro operador uma
                            # resposta que a Meta dá de graça.
                            and_(
                                MarketingPostagem.status == STATUS_REVISAR,
                                MarketingPostagem.container_id.isnot(None),
                                MarketingPostagem.post_url.is_(None),
                                MarketingPostagem.created_at >= idade_max,
                            ),
                        )
                    )
                    .order_by(MarketingPostagem.claimed_at.asc())
                    .limit(50)
                )
            )
            .scalars()
            .all()
        )
        if not presas:
            return
        # Mesmo retrato em valores simples do publicador: o rollback de uma
        # linha expira as outras da sessão.
        alvos = [
            {
                "id": p.id,
                "plataforma": p.plataforma,
                "container_id": p.container_id,
                "post_external_id": p.post_external_id,
                "post_url": p.post_url,
                "rede_social_id": p.rede_social_id,
            }
            for p in presas
        ]
        resolvidas = revisar = 0
        for alvo in alvos:
            ident = alvo["post_external_id"] or alvo["container_id"]
            if alvo["plataforma"] == "shopee" and _settings.marketing_postagem_commit:
                # Shopee Vídeo: pergunta pelo post_id/video_upload_id com a
                # credencial da própria conta; o upload que parou ANTES de
                # postar volta pra fila e continua (nada foi ao ar).
                from app.services.marketing import shopee_video_publicador

                try:
                    acao = await shopee_video_publicador.reconciliar(s, alvo["id"])
                    resolvidas += 1 if acao == shopee_video_publicador.PUBLICADO else 0
                    revisar += 1 if acao == shopee_video_publicador.REVISAR else 0
                except Exception as e:  # noqa: BLE001
                    await s.rollback()
                    logger.error(
                        "marketing_postagens_reconciliar_item_failed",
                        postagem=str(alvo["id"]),
                        err=str(e)[:300],
                    )
                continue
            try:
                token = ""
                provedor = meta_client.PROVEDOR_FACEBOOK
                if _settings.marketing_postagem_commit and ident:
                    tok = (
                        (
                            await s.execute(
                                select(RedeSocialToken).where(
                                    RedeSocialToken.rede_social_id == alvo["rede_social_id"]
                                )
                            )
                        )
                        .scalars()
                        .first()
                    )
                    if tok is not None and tok.token_enc:
                        provedor = tok.provedor
                        try:
                            token = (decrypt_json(tok.token_enc).get("access_token") or "").strip()
                        except Exception:  # noqa: BLE001
                            token = ""
                if not token:
                    await _postagens.registrar_resultado(
                        s,
                        alvo["id"],
                        status=STATUS_REVISAR,
                        result=(
                            "presa sem como consultar a Meta "
                            f"(modo seco ou conta sem token) — id externo: {ident or '—'}"
                        ),
                    )
                    revisar += 1
                    continue
                res = await meta_client.consultar_publicacao(
                    plataforma=alvo["plataforma"],
                    token=token,
                    container_id=alvo["container_id"],
                    post_external_id=alvo["post_external_id"],
                    provedor=provedor,
                )
                await _postagens.registrar_resultado(
                    s,
                    alvo["id"],
                    status=STATUS_PUBLICADO if res.ok else STATUS_REVISAR,
                    result=(res.erro or f"reconciliado: a Meta confirmou a publicação ({ident})")[
                        :2000
                    ],
                    post_external_id=res.post_external_id or alvo["post_external_id"],
                    post_url=res.post_url or alvo["post_url"],
                    container_id=res.container_id or alvo["container_id"],
                )
                resolvidas += 1 if res.ok else 0
                revisar += 0 if res.ok else 1
            except Exception as e:  # noqa: BLE001
                await s.rollback()
                logger.error(
                    "marketing_postagens_reconciliar_item_failed",
                    postagem=str(alvo["id"]),
                    err=str(e)[:300],
                )
    logger.info(
        "marketing_postagens_reconciliar_tick",
        presas=len(alvos),
        publicadas=resolvidas,
        revisar=revisar,
    )


# Até quanto tempo depois do horário a sincronização da noite ainda sai
# (17/11/2026): se no horário havia outra massa rodando (Atualizar, Vincular,
# Sincronizar), ela sai no primeiro tique livre — sem perder o dia e sem cair
# no meio da tarde.
_DAILY_SYNC_ATRASO_MAX = timedelta(hours=4)


async def daily_sync_scheduler(ctx: dict) -> None:
    """Every 5min: enqueue sync_all for users whose `daily_sync_time` falls
    inside the current 5-minute window in America/Sao_Paulo, only if no
    sync_all job has been created for that user since BRT midnight.

    17/11/2026: com massa em andamento (trava global), não cria o job e sai;
    a janela passou de 5 min para "do horário até 4 h depois" (o `ja_hoje`
    impede repetir), então a noturna sai no próximo tique livre."""
    from app.services.advisory_lock import massa_ocupada_para_robo

    now_sp = datetime.now(SP_TZ).replace(second=0, microsecond=0)
    sp_midnight = now_sp.replace(hour=0, minute=0)
    window_start = max(sp_midnight, now_sp - _DAILY_SYNC_ATRASO_MAX).time()
    window_end = now_sp.time()
    today_cutoff_utc = sp_midnight.astimezone(UTC)

    async with session_scope() as s:
        # Sem horário escolhido, vale o padrão. Antes a varredura exigia
        # `daily_sync_time` preenchido e ficava em silêncio: em 22/09/2026 os
        # dois usuários com a varredura LIGADA estavam sem horário e ela não
        # rodava para ninguém havia meses — o dono de 1.809 produtos nem sequer
        # tinha ligado. Ligar sem escolher hora agora faz o que a pessoa espera.
        hora = sa_func.coalesce(UserSettings.daily_sync_time, DAILY_SYNC_HORA_PADRAO)
        rows = await s.execute(
            select(UserSettings).where(
                UserSettings.daily_sync_enabled.is_(True),
                hora >= window_start,
                hora <= window_end,
            )
        )
        # UMA varredura por dia, não uma por pessoa que ligou: o sync_all_run
        # pega os produtos de TODOS os donos, então 3 pessoas com a chave
        # ligada = 3 varreduras iguais e simultâneas (28/09/2026: ~3.400
        # respostas 429 do Bling por noite, produtos inteiros sem envio e os
        # jobs cortados às 06:00 sem terminar).
        ja_hoje = (
            await s.execute(
                select(BackgroundJob.id).where(
                    BackgroundJob.type == BackgroundJobType.SYNC_ALL,
                    BackgroundJob.payload["trigger"].astext == "daily_sync",
                    BackgroundJob.created_at >= today_cutoff_utc,
                )
            )
        ).first()
        if ja_hoje is not None:
            return
        quem = list(rows.scalars())[:1]
        if not quem:
            return
        ocupado = await massa_ocupada_para_robo(s)
        if ocupado is not None:
            logger.info("daily_sync_adiado_massa", rodando=ocupado.get("rotulo"))
            return
        for us in quem:
            job = BackgroundJob(
                type=BackgroundJobType.SYNC_ALL,
                status=BackgroundJobStatus.PENDING,
                created_by=us.user_id,
                payload={"trigger": "daily_sync"},
            )
            s.add(job)
            await s.flush()
            pool = await get_arq_sync_pool()
            arq = await pool.enqueue_job("sync_all_run", str(job.id), str(us.user_id), None)
            if arq is not None:
                job.arq_job_id = arq.job_id
            logger.info("daily_sync_enqueued", user_id=str(us.user_id), job_id=str(job.id))


async def precos_tarefas_disparo(ctx: dict) -> None:
    """A cada 5 min: Tabela de Preços › Tarefas (M-220, 01/12/2026). Dispara as tarefas
    cujo horário chegou (no horário de Brasília, a partir das 09:00, divididos por igual nas
    24 h; sem fim de semana, nada no sábado e no domingo), cobra pelo Threema dividido por
    equipe e grava o Resumo (M-221). Regras em `services/precos_tarefas_disparo`."""
    from app.services import precos_tarefas_disparo as disparo

    try:
        resumo = await disparo.disparar()
    except Exception:  # noqa: BLE001 — o tique seguinte tenta de novo
        logger.exception("precos_tarefas_disparo_unhandled")
        return
    if resumo["disparadas"]:
        logger.info("precos_tarefas_disparo_done", **resumo)


async def precos_resumo_limpeza(ctx: dict) -> None:
    """1x por dia: o Resumo da Tabela de Preços guarda 180 dias (M-221); sai também o aviso
    "Escreva a melhoria" da mesma idade."""
    from app.services.precos_tarefas import apagar_resumo_antigo

    async with session_scope() as s:
        n = await apagar_resumo_antigo(s)
    logger.info("precos_resumo_limpeza_done", deleted=n)


async def produtos_novos_bling_tick(ctx: dict) -> None:
    """A cada 15 min: produto criado no Bling entra no DaVinci sem esperar
    movimento de estoque (a009.cd, 29/09/2026). Lê os "últimos incluídos".
    Com a trava 'pbln' (17/11/2026): se o completo ou o botão Atualizar estiver
    criando produtos, esta rodada sai (a próxima, em 15 min, pega o resto)."""
    from app.services.bling_produtos_novos import importar_produtos_novos_com_trava

    try:
        await importar_produtos_novos_com_trava(completo=False)
    except Exception:  # noqa: BLE001
        logger.exception("produtos_novos_bling_unhandled")


async def vendas_linhas_acerto(ctx: dict) -> dict:
    """M-526 item 7 (06/12/2026): a linha da tela Vendas se acerta sozinha pelo cadastro
    (services/pricing/linhas_do_cadastro_acerto). Cron a cada 5 min aqui (pega o que mudou no
    ERP, que não avisa o Postgres) e job na fila da tela logo depois de uma gravação no cadastro.
    Antes da carga da M-526 gravada (ou depois do --desfazer) não faz nada. Idempotente: com o
    cadastro igual às linhas, só lê."""
    from app.services.pricing import linhas_do_cadastro_acerto as acerto

    try:
        async with session_scope() as s:
            r = await acerto.acertar(s)
    except Exception:  # noqa: BLE001
        logger.exception("vendas_linhas_acerto_unhandled")
        return {"situacao": "erro"}
    await acerto.guardar_ultimo(r)
    if r.situacao == acerto.DESLIGADO:
        return r.como_dict()
    dados = {"situacao": r.situacao, **dict(r.feito), "pendencias": len(r.pendencias)}
    # Pendência que fica (linha protegida sem produto) volta a cada 5 min: só aviso quando a volta
    # não acertou nada por causa do ERP ou de uma parada.
    if r.situacao in (acerto.ERP_FORA, acerto.PARADO):
        logger.warning("vendas_linhas_acerto", **dados, lista=r.pendencias[:20])
    else:
        logger.info("vendas_linhas_acerto", **dados, lista=r.pendencias[:20])
    return r.como_dict()


async def produtos_excluidos_no_erp(ctx: dict, codigos: list[str]) -> dict:
    """Prévia 113 (M-616/M-617/M-618, 07/12/2026): logo depois que um produto é excluído no ERP
    (a lixeira do Estoque › Produtos ou a API), o vigia (`produtos_excluidos_vigia`) põe este job
    na fila da tela com os códigos (com a tag). Vendas, cópia products e vínculos dos anúncios
    (services/produtos_excluidos)."""
    from app.services import produtos_excluidos

    r = await produtos_excluidos.depois_da_exclusao(codigos)
    logger.info(
        "produtos_excluidos_no_erp",
        codigos=list(codigos or [])[:20],
        situacoes={k: (v or {}).get("situacao") for k, v in r.items()},
        vendas=r.get("vendas"),
    )
    return r


async def produtos_excluidos_vigia(ctx: dict) -> dict:
    """Prévia 113 (M-617, 07/12/2026): a cada minuto, os códigos que ficaram "deleted" no cadastro
    do ERP desde a última volta vão para o job `produtos_excluidos_no_erp` na fila da tela
    (services/produtos_excluidos.vigiar). Só registra quando acha algo (ou o ERP não responde)."""
    from app.services import produtos_excluidos

    try:
        r = await produtos_excluidos.vigiar()
    except Exception:  # noqa: BLE001
        logger.exception("produtos_excluidos_vigia_unhandled")
        return {"situacao": "erro"}
    if r.get("situacao") != "nada":
        logger.info("produtos_excluidos_vigia", **r)
    return r


async def vendas_queima_estoque(ctx: dict) -> dict:
    """M-549 (06/12/2026): a queima de estoque (services/vendas_queima). O número de categoria de
    venda que não obedece à margem mínima com o Disponível do ERP ≤ 0 tem o Vendas desligado pelo
    sistema; o que ela desligou volta quando chega peça. Chave VENDAS_QUEIMA_ESTOQUE (nasce
    ligada); ERP sem resposta: nada muda. Nunca levanta (o acerto das linhas roda depois)."""
    from app.services import vendas_queima as queima

    try:
        async with session_scope() as s:
            r = await queima.rodar(s)
    except Exception:  # noqa: BLE001 — a próxima rodada (5 min) tenta de novo
        logger.exception("vendas_queima_estoque_unhandled")
        return {"situacao": "erro"}
    out = r.como_dict()
    if r.situacao == queima.DESLIGADA:
        return out
    dados = {
        "situacao": r.situacao,
        "desligou": len(r.desligados),
        "religou": len(r.religados),
        "divergentes": len(r.plano.divergentes),
        "desconhecidos": len(r.plano.desconhecidos),
    }
    listas = {
        "lista_desligou": r.desligados[:50],
        "lista_religou": r.religados[:50],
        "lista_divergentes": r.plano.divergentes[:20],
        "lista_desconhecidos": r.plano.desconhecidos[:20],
    }
    if r.situacao == queima.ERP_FORA:
        logger.warning("vendas_queima_estoque", **dados, erro=r.erro)
    else:
        logger.info("vendas_queima_estoque", **dados, **listas)
    return out


async def vendas_linhas_ciclo(ctx: dict) -> dict:
    """O ciclo de 5 min da tela Vendas: a queima de estoque (M-549) logo ANTES do acerto das linhas
    (M-526), então o número que a queima desliga ou religa sai ou volta na linha no mesmo ciclo."""
    queima = await vendas_queima_estoque(ctx)
    excluir = await estoque_queima_excluir(queima)
    return {"queima": queima, "excluir": excluir, "acerto": await vendas_linhas_acerto(ctx)}


async def estoque_queima_excluir(queima: dict) -> dict:
    """M-636 (08/12/2026): depois da queima, o número sem margem mínima que zerou (Vendas = Não,
    Físico e Reservado 0) é excluído do Estoque › Produtos pelo comando da lixeira, e o excluído em
    que entrou peça volta (services/estoque_queima_excluir). Só com a queima rodada inteira nesta
    volta. Chave ESTOQUE_QUEIMA_EXCLUIR (nasce ligada). Nunca levanta (o acerto roda depois)."""
    from app.services import estoque_queima_excluir as excluir
    from app.services import vendas_queima

    if queima.get("situacao") not in (vendas_queima.EM_DIA, vendas_queima.GRAVOU):
        return {"situacao": excluir.QUEIMA_PARADA}
    try:
        async with session_scope() as s:
            r = await excluir.rodar(s, acabou_de_desligar=queima.get("desligou") or ())
    except Exception:  # noqa: BLE001 — a próxima rodada (5 min) tenta de novo
        logger.exception("estoque_queima_excluir_unhandled")
        return {"situacao": "erro"}
    out = r.como_dict()
    if r.situacao in (excluir.DESLIGADA, excluir.GUARDOU):
        return out
    dados = {
        "situacao": r.situacao,
        "produtos": r.produtos,
        "excluidos": len(r.excluidos),
        "restaurados": len(r.restaurados),
        "pulados": len(r.pulados),
        "recusados": len(r.recusados),
        "erro": r.erro,
    }
    if r.excluidos or r.restaurados or r.recusados or r.erro:
        logger.warning(
            "estoque_queima_excluir",
            **dados,
            lista_excluidos=r.excluidos,
            lista_restaurados=r.restaurados,
            lista_recusados=r.recusados[:30],
            lista_pulados=r.pulados[:30],
        )
    else:
        logger.info("estoque_queima_excluir", **dados, lista_pulados=r.pulados[:30])
    return out


async def nfse_nfeio_reconciliar(ctx: dict) -> None:
    """A cada 2 min: notas de serviço ainda em andamento na NFE.io (enviando,
    incerta, processando, cancelando — últimos 15 dias) → GET e traduz o
    estado. Nunca faz POST. Sem chave configurada ou sem nota pendente = só um
    SELECT. O webhook (quando cadastrado) adianta; esta rotina é a rede."""
    from app.services.nfse import emissao as nfse_emissao

    try:
        async with session_scope() as s:
            resumo = await nfse_emissao.conferir_pendentes(s)
        if resumo.get("conferidas"):
            logger.info("nfse_nfeio_reconciliar", **resumo)
    except Exception:  # noqa: BLE001
        logger.exception("nfse_nfeio_reconciliar_unhandled")


async def nfse_nfeio_sync_empresas(ctx: dict) -> None:
    """1x por dia (06:40): relê na NFE.io ambiente (Teste/Produção), situação
    fiscal e validade do certificado das empresas ligadas — alimenta as
    pendências da aba Emissão de Serviço. Só GET."""
    from app.services.nfse import empresas as nfse_empresas
    from app.services.nfse import nfeio

    if not nfeio.chave_configurada():
        return
    try:
        async with session_scope() as s, nfeio.ClienteNfeio() as cli:
            resumo = await nfse_empresas.atualizar_ligadas(s, cli)
        logger.info("nfse_nfeio_sync_empresas", **resumo)
    except Exception:  # noqa: BLE001
        logger.exception("nfse_nfeio_sync_empresas_unhandled")


# O completo diário espera a trava 'pbln' (o Atualizar de Produtos ou o tick de
# 15 min lendo o Bling) em vez de desistir. Módulo-level para os testes.
_BLING_COMPLETO_TENTATIVAS = 20
_BLING_COMPLETO_ESPERA_S = 60.0


async def produtos_novos_bling_completo(ctx: dict) -> None:
    """1x por dia: confere TODOS os produtos ativos do Bling (rede de segurança
    do tick de 15 min — produto que escapou da página dos mais novos). Com a
    trava 'pbln' compartilhada com o tick e o botão Atualizar (17/11/2026).

    Trava ocupada: tenta de novo a cada 1 min, até 20 min. Só ele reativa
    (I→A) e inativa quem saiu do Bling — o Atualizar não faz isso —, então
    desistir deixava o dia sem essa conferência."""
    from app.services.bling_produtos_novos import importar_produtos_novos_com_trava

    try:
        for tentativa in range(1, _BLING_COMPLETO_TENTATIVAS + 1):
            resumo = await importar_produtos_novos_com_trava(completo=True)
            if not resumo.get("pulado") or tentativa == _BLING_COMPLETO_TENTATIVAS:
                break
            logger.info("produtos_novos_bling_completo_esperando_trava", tentativa=tentativa)
            await asyncio.sleep(_BLING_COMPLETO_ESPERA_S)
        logger.info("produtos_novos_bling_completo", **resumo)
    except Exception:  # noqa: BLE001
        logger.exception("produtos_novos_bling_completo_unhandled")


async def product_bling_cost_sync(ctx: dict) -> None:
    """Diário: atualiza `products.bling_cost_price` de TODOS os produtos a
    partir da listagem `/produtos` do Bling (a lista traz precoCusto; o
    detalhe /produtos/{id} não). Os pedidos snapshotam esse custo ao entrar
    em situacao=6, então o refresh diário mantém o custo de cada pedido novo
    atualizado.

    11/12/2026: o custo da Compras (`import_products.custo_bling`) não é mais
    repassado daqui — ele segue o Custo do Estoque › Produtos
    (services/importacao_estoque, "CUSTO PELO ESTOQUE")."""
    async with session_scope() as s:
        summary = await run_sync_product_bling_costs(s)
    logger.info("product_bling_cost_sync_done", **summary)
    # Com o custo dos produtos já fresco, re-carimba pedidos recentes que
    # entraram com preco_custo NULL (SKU novo cujo custo só chegou agora).
    # Sessão nova: o sync de products já commitou.
    async with session_scope() as s:
        restamp_summary = await run_restamp_order_costs(s)
    logger.info("order_cost_restamp_done", **restamp_summary)


async def kit_components_sync(ctx: dict) -> None:
    """Semanal: regrava `bling_kit_components` lendo a estrutura de cada kit
    ativo (formato='E') no Bling. O order-lookup de devoluções usa esse cache
    pra explodir um SKU de kit nos componentes e devolver estoque ao produto
    certo. A estrutura muda raramente, por isso semanal."""
    async with session_scope() as s:
        summary = await run_sync_kit_components(s)
    logger.info("kit_components_sync_done", **summary)


async def valuation_estoque_snapshot(ctx: dict) -> None:
    """Diário (~08h BRT): crawl do Bling pra gravar o snapshot de estoque por
    local (PI/SA/SP/RA/CD/CI/US/Eletro/Mala/Outros) em
    `valuation_estoque_bling_diario`. Também atualiza `valuation.estoque`
    (total) — substitui a rotina externa estoque-bling-diario que mandava o
    breakdown no Threema. A aba "Estoque Bling" da página
    /financeiro/valuation lê esta tabela."""
    async with session_scope() as s:
        summary = await run_valuation_estoque_snapshot(s)
    logger.info("valuation_estoque_snapshot_done", **summary)


async def comissao_pendencias_diaria(ctx: dict) -> None:
    """M-955 (15/12/2026): diário, 23:40 de Brasília — guarda quantos cartões vermelhos as contas
    de cada equipe têm na tela Vendas (`comissao_pendencias`). A subaba Comissão do Faturamento
    mostra, no mês fechado, a última contagem do mês. Só lê o banco."""
    async with session_scope() as s:
        summary = await fotografar_pendencias(s)
    logger.info("comissao_pendencias_done", **summary)


async def simulador_cambio_diario(ctx: dict) -> None:
    """M-987 (16/12/2026): diário, 13:40 de Brasília (o PTAX sai ~13h) — busca o câmbio do dia
    (PTAX de venda do Banco Central) do Simulador de Compras. Falhou: fica o último guardado (a
    leitura da tela tenta de novo). Nunca mexe no câmbio de Compras (Taxa dos lotes)."""
    from app.services import compras_simulador

    async with session_scope() as s:
        mudou = await compras_simulador.atualizar_cambio(s, forcar=True)
    logger.info("simulador_cambio_diario_done", mudou=mudou)


async def valuation_estoque_catchup(ctx: dict) -> None:
    """Toda hora (:20) + no startup do worker: repõe o snapshot de estoque do
    dia se o cron das 08:00 BRT foi perdido (worker reiniciado por deploy na
    janela — 02/09, 11/09 e 14/09 ficaram sem linha). Quando a linha já
    existe, ou ainda não deu 08:00, é só um SELECT."""
    async with session_scope() as s:
        summary = await repor_snapshot_se_faltar(s)
    logger.info("valuation_estoque_catchup_done", **summary)


async def logistica_ml_ingest(ctx: dict) -> None:
    """De hora em hora (:00 — era 1x/dia; pedido do usuário 25/08): importa os
    novos pedidos Mercado Livre pra aba Logística, realinha o status Bling,
    limpa os finalizados (Cancelado/Resolvido/Perdimento e Entregue +90d) e
    enriquece o status do Meli. Assim a lista cresce e se limpa sozinha.
    Desde 19/11/2026 o pedido novo entra antes, pelo motor de 5 min
    (`logistica_recarregar`); este fica como rede dos 60 dias."""
    async with session_scope() as s:
        summary = await run_ingest_ml_daily(s)
    logger.info("logistica_ml_ingest_done", **summary)


async def logistica_marketplaces_ingest(ctx: dict) -> None:
    """De hora em hora (:05, junto do ML): importa os novos pedidos Shopee/
    TikTok/Amazon pra aba Logística (só ingestão — esses marketplaces ainda não
    têm enriquecimento de Status Plataforma)."""
    async with session_scope() as s:
        summary = await run_ingest_marketplaces_daily(s)
    logger.info("logistica_marketplaces_ingest_done", **summary)


async def devolucao_rastreio_sync(ctx: dict) -> None:
    """A cada 30 min: rastreio/status do pacote que VOLTA nos pedidos em
    Aguardando Devolução (returns API de TikTok/Shopee/ML → devolucao_rastreio
    + 17track). Eduardo 03/09: "precisa sempre estar atualizadinho"."""
    from app.services import devolucao_rastreio_sync as svc  # tardio: módulo pesado

    async with session_scope() as s:
        summary = await svc.run(s)
    logger.info("devolucao_rastreio_sync_job_done", **summary)


async def devolucao_resolver_sozinho(ctx: dict) -> None:
    """A cada 5 min: devolução com TODAS as peças de volta no estoque sai da
    lista sozinha ("Voltou pro estoque (resolvido sozinho)") — Vinicius,
    16/11/2026. Perdimento, Extraviado e afins ficam pro adm/Cairo em "A
    finalizar". Sem candidato = 1 SELECT."""
    from app.services import devolucao_resolver_sozinho as svc

    async with session_scope() as s:
        resumo = await svc.rodada(s)
    logger.info("devolucao_resolver_sozinho_tick", **resumo)


async def devolucao_fraude_auto(ctx: dict) -> None:
    """A cada 10 min: só reembolso da TikTok/Shopee no painel Fraude, esperando a
    nossa resposta — pede o vídeo da embalagem e, quando ele chega, lança "Não
    devolvido" e a resposta sai pela API (Vinicius, 16/11/2026). Sem candidato =
    1 SELECT."""
    from app.services import devolucao_chamado_instrucao as instrucao
    from app.services import devolucao_fraude_auto as svc

    try:
        async with session_scope() as s:
            resumo = await svc.rodada(s)
        logger.info("devolucao_fraude_auto_tick", **resumo)
    except Exception as e:  # noqa: BLE001 — a rodada da instrução roda mesmo assim
        logger.error("devolucao_fraude_auto_tick_falhou", err=str(e)[:200])
    # "Abrir chamado: Sim" + "Instrução IA" sem motivo que abra chamado: a IA lê e
    # abre (Vinicius, 16/11/2026). Mesma cadência; não derruba a Fraude.
    try:
        async with session_scope() as s:
            resumo_instr = await instrucao.rodada(s)
        logger.info("devolucao_chamado_instrucao_tick", **resumo_instr)
    except Exception as e:  # noqa: BLE001
        logger.error("devolucao_chamado_instrucao_tick_falhou", err=str(e)[:200])


async def logistica_track_sync(ctx: dict) -> None:
    """A cada 15 min: registra no 17track o rastreio Correios novo da Logística e
    puxa a localização física real. Eduardo 04/09: "rastreio e localização de
    correios não está atualizando... sempre que mudar, precisa atualizar em
    tempo real". O tempo real é o push do webhook; isto garante que o número
    esteja registrado (sem registro o 17track nunca empurra nada) e serve de
    rede de segurança se o push falhar."""
    from app.services import logistica_track_sync as svc  # tardio: httpx + models

    async with session_scope() as s:
        summary = await svc.run(s)
    logger.info("logistica_track_sync_job_done", **summary)


async def devolucao_estoque_conferir_tick(ctx: dict) -> None:
    """A cada 2 min: devoluções cuja entrada no Bling ficou em "conferindo" (o
    Bling respondeu erro DEPOIS de receber — 300334/298826, 15/10). Procura a
    entrada no espelho de movimentos e confirma, ou desiste em 10 min (a tela
    pede para conferir no extrato). Sem pendência = 1 SELECT, zero Bling.
    M-464: completa no ERP os códigos criados com ele fora do ar."""
    from app.services import devolucao_erp
    from app.services.devolution_stock_return import (
        conferir_entradas_pendentes,
        reaplicar_situacoes_pendentes,
        retentar_entradas_recusadas,
    )

    try:
        async with session_scope() as s:
            summary = await conferir_entradas_pendentes(s)
            # Entrada que o Bling recusou por excesso de chamadas: tenta de
            # novo sozinho (21/10, caso 297390).
            summary.update(await retentar_entradas_recusadas(s))
            summary["situacoes_reaplicadas"] = await reaplicar_situacoes_pendentes(s)
        summary["erp"] = await devolucao_erp.completar_pendentes()
        if any(
            summary.get(k) for k in ("conferidas", "tentadas", "situacoes_reaplicadas", "erp")
        ):
            logger.info("devolucao_estoque_conferir_done", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("devolucao_estoque_conferir_failed")


async def estoque_transferencia_tick(ctx: dict) -> None:
    """A cada 2 min: termina as transferências do Controle de Estoque que
    ficaram no meio (05/11/2026). Perna em "conferindo" (o Bling respondeu
    erro depois de receber) é procurada no extrato antes de qualquer coisa;
    entrada recusada com certeza (a saída já saiu) é lançada de novo. Sem
    pendência = 1 SELECT, zero Bling."""
    from sqlalchemy import or_, select

    from app.models import EstoqueTransferenciaLinha as L
    from app.services import estoque_transferencia as svc
    from app.services.devolution_stock_return import _get_bling_client

    try:
        async with session_scope() as s:
            tem = (
                await s.execute(
                    select(L.id).where(or_(
                        L.saida_status.in_((svc.ENVIANDO, svc.CONFERINDO)),
                        L.entrada_status.in_(
                            (svc.ENVIANDO, svc.CONFERINDO, svc.PENDENTE, svc.FALHOU)
                        ),
                    )).limit(1)
                )
            ).first()
            if tem is None:
                return
            # Cliente e sessão juntos: a renovação do token grava nesta sessão.
            client = await _get_bling_client(s)
            if client is None:
                return
            out = await svc.processar_pendentes(client)
        if any(out.values()):
            logger.info("estoque_transferencia_tick", **out)
    except Exception:  # noqa: BLE001
        logger.exception("estoque_transferencia_tick_failed")


async def estoque_entrada_tick(ctx: dict) -> None:
    """A cada 2 min: termina as entradas do "Incluir" do Produtos 2 (M-43,
    25/11/2026) que ficaram no meio. "conferindo" (o Bling respondeu erro
    depois de receber) é procurada no extrato antes de qualquer coisa;
    "pendente" esquecida (nada foi enviado) é lançada — ou encerrada, se já
    houver uma igual mais nova. Sem pendência = 1 SELECT, zero Bling.

    M-252 (02/12/2026): termina também as saídas manuais do painel de estoque
    ("pendente" há 1 min: trava, releitura do disponível e um envio; "enviando"
    parada vira sem_confirmacao; falha vai ao sino de quem lançou). Sem
    pendência = mais 1 SELECT. As saídas vêm DEPOIS das entradas, em sessão e
    try próprios: nada nelas (nem a tabela faltando, se a migration não rodou)
    para as entradas."""
    await _estoque_entradas_pendentes()
    await _estoque_saidas_pendentes()


async def _estoque_entradas_pendentes() -> None:
    """As entradas do estoque_entrada_tick, como eram antes da M-252."""
    from sqlalchemy import select

    from app.models import EstoqueEntrada as E
    from app.services import estoque_entrada as svc
    from app.services.devolution_stock_return import _get_bling_client

    try:
        async with session_scope() as s:
            tem = (
                await s.execute(
                    select(E.id)
                    .where(E.status.in_((svc.PENDENTE, svc.ENVIANDO, svc.CONFERINDO)))
                    .limit(1)
                )
            ).first()
            if tem is None:
                return
            # Cliente e sessão juntos: a renovação do token grava nesta sessão.
            client = await _get_bling_client(s)
            if client is None:
                return
            out = await svc.processar_pendentes(client)
        if any(out.values()):
            logger.info("estoque_entrada_tick", **out)
    except Exception:  # noqa: BLE001
        logger.exception("estoque_entrada_tick_failed")


async def _estoque_saidas_pendentes() -> None:
    """M-252: as saídas manuais paradas no meio, com o seu próprio cliente."""
    from sqlalchemy import select

    from app.models import EstoqueSaida as S
    from app.services import estoque_saida as svc_saida
    from app.services.devolution_stock_return import _get_bling_client

    try:
        async with session_scope() as s:
            tem = (
                await s.execute(
                    select(S.id)
                    .where(S.status.in_((svc_saida.PENDENTE, svc_saida.ENVIANDO)))
                    .limit(1)
                )
            ).first()
            if tem is None:
                return
            # Cliente e sessão juntos: a renovação do token grava nesta sessão.
            client = await _get_bling_client(s)
            if client is None:
                return
            out = await svc_saida.processar_pendentes(client)
        if any(out.values()):
            logger.info("estoque_saida_tick", **out)
    except Exception:  # noqa: BLE001
        logger.exception("estoque_saida_tick_failed")


async def produto_troca_tag_tick(ctx: dict) -> None:
    """A cada 2 min (junto com a entrada): reconfere no Bling as trocas de tag
    do Produtos 2 (M-46, revisão C4 de 25/11/2026) que ficaram
    "sem_confirmacao" nas últimas 24 h — o PATCH teve resposta duvidosa e o
    GET logo depois ainda mostrava o código antigo. Um GET por item, nunca
    outro PATCH: código novo no Bling → acompanha no DaVinci e marca ok;
    ainda o antigo 30 min depois → falhou, com aviso no sino. Sem item = 1
    SELECT, zero Bling."""
    from app.services import produto_troca_tag as svc
    from app.services.devolution_stock_return import _get_bling_client

    try:
        async with session_scope() as s:
            if not await svc.ha_para_reconferir(s):
                return
            # Cliente e sessão juntos: a renovação do token grava nesta sessão.
            client = await _get_bling_client(s)
            if client is None:
                return
            out = await svc.reconferir_sem_confirmacao(client)
        if any(out.values()):
            logger.info("produto_troca_tag_tick", **out)
    except Exception:  # noqa: BLE001
        logger.exception("produto_troca_tag_tick_failed")


async def produto_copia_tick(ctx: dict) -> None:
    """A cada 2 min (minutos pares): Produtos 2 › Copiar produto (M-244). A cópia que criou o
    código e parou antes de a linha antiga do excluído virar a dela termina essa gravação (uma
    vez só); o código mandado sem resposta há mais de 3 min é procurado no Bling (só GET): o
    número novo que surgiu é da cópia; não surgiu, os anúncios da linha voltam como estavam. Sem
    pendência = 1 SELECT, zero Bling."""
    from app.services import produto_copiar as svc

    try:
        async with session_scope() as s:
            if not await svc.ha_limpeza_pendente(s):
                return

            async def conexao():
                # A integração lida nesta sessão; o token renovado é gravado pelo próprio
                # cliente numa sessão dele e só espelhado aqui (obter_conexao).
                return await svc.obter_conexao(s)

            out = await svc.terminar_limpezas(conexao)
        if any(out.values()):
            logger.info("produto_copia_tick", **out)
    except Exception:  # noqa: BLE001
        logger.exception("produto_copia_tick_failed")


async def devolucao_prazo_sync(ctx: dict) -> None:
    """A cada 30 min: pergunta à Shopee/TikTok até quando dá pra contestar cada
    devolução recente e avisa no Threema quando o motivo ainda está vazio a
    menos de 24 h do prazo (Eduardo 09/09, caso 291835)."""
    from app.services import devolucao_prazo as svc  # tardio: httpx + models

    async with session_scope() as s:
        summary = await svc.run(s)
    logger.info("devolucao_prazo_sync_job_done", **summary)


async def logistica_track_forcar(ctx: dict) -> None:
    """07:00 e 16:30 (Brasília): força o 17track a reconsultar os Correios dos
    pacotes em trânsito. O 17track sozinho só consulta ~1x/dia; Eduardo (08/09,
    pedido 294036) viu os Correios com movimento das 06:54 e a Logística parada
    no evento de 4 dias antes. Grátis na 1ª vez por número (retomar), 1 crédito
    nas seguintes (apagar + registrar)."""
    from app.services import logistica_track_sync as svc  # tardio: httpx + models

    async with session_scope() as s:
        summary = await svc.forcar_reconsulta(s)
    logger.info("logistica_track_forcar_job_done", **summary)


async def logistica_amazon_avisos(ctx: dict) -> None:
    """08:06 e 16:06 (Brasília): avisos Threema do Envio próprio da Amazon —
    previsão dos Correios vencida, faltam 3 dias para a data máxima da Amazon,
    data máxima vencida (Vinicius 15/09: passado o prazo a Amazon reembolsa o
    cliente e não dá tempo de acionar os Correios). Um aviso por pedido e
    tipo; quem recebe é o envio "Prazos da Amazon" em Cadastros › Envios
    Threema."""
    from app.services import logistica_amazon_avisos as svc  # tardio: models

    async with session_scope() as s:
        summary = await svc.run(s)
    logger.info("logistica_amazon_avisos_done", **summary)


async def amazon_transportadora_correios(ctx: dict) -> None:
    """A cada 15 min (:11/:26/:41/:56): no envio próprio da Amazon, o pacote
    que a integração do Bling confirmou com a transportadora "MelhorEnvio"
    (que a Amazon não reconhece — entrega nunca registrada, risco de A a Z) é
    reconfirmado com "Correios", mesmo rastreio/serviço/data/itens. Só pacote
    despachado nas últimas 72 h, no máximo 2 vezes por pedido (Eduardo,
    16/11/2026). No-op fora do servidor e com
    `AMAZON_TRANSPORTADORA_CORREIOS=false` no .env — vale só com o worker
    RECRIADO (`up -d --no-deps --force-recreate worker`); `restart` não relê o
    .env (ver config.py)."""
    from app.services import amazon_transportadora as svc  # tardio: httpx + models

    try:
        async with session_scope() as s:
            resumo = await svc.rodada(s)
        logger.info("amazon_transportadora_correios_tick", **resumo)
    except Exception as e:  # noqa: BLE001 — a rodada seguinte tenta de novo
        logger.exception("amazon_transportadora_correios_tick_falhou", err=str(e)[:200])


async def logistica_cliente_mensagens(ctx: dict) -> None:
    """A cada 15 min (:08/:23/:38/:53): manda ao comprador da Amazon, por
    e-mail pro endereço de retransmissão, o que ainda não foi mandado —
    problema nos Correios, previsão vencida, entrega. No-op enquanto
    `amazon_mensagens_cliente` estiver desligado no .env."""
    from app.services import logistica_cliente_mensagens as svc  # tardio: models

    async with session_scope() as s:
        summary = await svc.run(s)
    logger.info("logistica_cliente_mensagens_done", **summary)


async def chamados_revisao_foto_dia(ctx: dict) -> None:
    """De hora em hora (:50): foto de como está a revisão de hoje (painel Dias da aba
    Chamados). A última do dia é a que fica, então uma passada perdida numa subida
    só deixa a foto uma hora mais velha."""
    # Import aqui: o status da aba é montado no router, que o worker não carrega.
    from app.routers.chamados import fotografar_revisao

    async with session_scope() as s:
        resumo = await fotografar_revisao(s)
    logger.info("chamados_revisao_foto_done", falta=resumo["falta"], prazos=resumo["prazos"])


async def chamados_fechar_encerrados(ctx: dict) -> None:
    """De hora em hora (:55), M-820 (12/12/2026): fecha de vez (resolvido, pelo
    sistema, com o valor sugerido) o chamado em Encerrado parado há 30 dias, até 200
    por rodada. Chave `chamados_fechar_encerrado_ativo` (nasce DESLIGADA): desligada
    só conta e escreve `chamados_fechar_encerrado_previa` no log, sem gravar nada.
    Cron próprio: não entra no `chamados_replica_automatica`."""
    # Import aqui: o status da aba é montado no router, que o worker não carrega.
    from app.routers.chamados import fechar_encerrados_parados

    try:
        async with session_scope() as s:
            await fechar_encerrados_parados(s)
    except Exception as e:  # noqa: BLE001 — cron não derruba o worker
        logger.warning("chamados_fechar_encerrado_rodada_falhou", err=f"{type(e).__name__}: {str(e)[:200]}")


async def chamados_replica_automatica(ctx: dict) -> None:
    """De hora em hora (:25): réplica automática dos Chamados (reenvia a
    mensagem cadastrada a cada N dias enquanto ligada) + monitoramento (fecha
    sozinho o chamado de API quando o ML encerra o claim) + retentativa das
    aberturas automáticas de devolução no ML que ficaram pendentes (ML ainda
    não liberou a revisão, foto anexada depois, sub-motivo escolhido depois)."""
    async with session_scope() as s:
        summary = await run_chamados_replica_automatica(s)
    logger.info("chamados_replica_automatica_done", **summary)
    async with session_scope() as s:
        pend = await chamados_devolucao.processar_pendentes(s)
    logger.info("chamados_devolucao_pendentes_done", **pend)
    # Mensagem ao comprador (senha do produto travado): o que não saiu na hora,
    # e a varredura dos lançamentos que nunca tiveram pedido de senha (os
    # anteriores a 22/09 e os que o gancho do save não pegou).
    async with session_scope() as s:
        msgs = await devolucao_mensagem_comprador.processar_pendentes(s)
    logger.info("devolucao_mensagem_comprador_pendentes_done", **msgs)
    async with session_scope() as s:
        varridas = await devolucao_mensagem_comprador.varrer_sem_mensagem(s)
    logger.info("devolucao_mensagem_comprador_varredura_done", **varridas)
    # Resposta da plataforma (TikTok/Shopee/ML) cai no histórico e fecha o chamado.
    # 09/11/2026: a mesma trava do botão Atualizar da aba — nunca duas leituras juntas.
    async with _trava_com_heartbeat(
        ctx.get("redis"), chamados_atualizar.TRAVA_SYNC, nome="chamados_sync"
    ) as livre:
        if livre:
            async with session_scope() as s:
                resp = await chamados_devolucao_sync.sync_respostas(s)
            logger.info("chamados_devolucao_sync_done", **resp)
            await _chamados_melhor_envio_passada()
        else:
            logger.info("chamados_devolucao_sync_pulado", reason="botao_atualizar_rodando")
    # 07/10 (296301): recurso mandado pela tela depois da decisão — sem novidade,
    # a IA de Chamado ganha uma instrução pra conferir na tela. 10/11: vale pra todo
    # caso esperando a plataforma, a cada 2 dias (`LEMBRETE_ESPERA`).
    async with session_scope() as s:
        lembretes = await chamados_devolucao_sync.lembrar_recursos(s)
    logger.info("chamados_recurso_lembrete_done", **lembretes)
    # 26/11/2026: chamado Temu (sem API de reclamação) — a IA de Chamado confere
    # na tela uma vez por dia (`lembrar_temu`).
    try:
        async with session_scope() as s:
            temu = await chamados_devolucao_sync.lembrar_temu(s)
        logger.info("chamados_temu_lembrete_done", **temu)
    except Exception as e:  # noqa: BLE001 — não pode parar a varredura das presas
        logger.warning("chamados_temu_lembrete_falhou", err=str(e)[:300])
    # 17/11/2026 (298756/304961): chamado de devolução da Amazon parado só com o
    # aviso "abrir SAFE-T na mão" — a IA de Chamado ganha a instrução de abrir.
    try:
        async with session_scope() as s:
            safet = await chamados_devolucao_sync.instruir_safet_amazon(s)
        logger.info("chamados_amazon_safet_done", **safet)
    except Exception as e:  # noqa: BLE001 — não pode parar a varredura das presas
        logger.warning("chamados_amazon_safet_falhou", err=str(e)[:300])
    # 26/11/2026: o mesmo pra Temu — a IA de Chamado abre o resgate na tela.
    try:
        async with session_scope() as s:
            resgate = await chamados_devolucao_sync.instruir_resgate_temu(s)
        logger.info("chamados_temu_resgate_done", **resgate)
    except Exception as e:  # noqa: BLE001 — não pode parar a varredura das presas
        logger.warning("chamados_temu_resgate_falhou", err=str(e)[:300])
    # 17/09: abertura que a API não consegue fazer (sem return, sem foto…) parava
    # aqui pra sempre. A varredura roteia pro robô ou pro humano e avisa no Threema.
    async with session_scope() as s:
        presas = await chamados_pendencias.varrer(s)
    logger.info(
        "chamados_pendencias_done",
        **{k: v for k, v in presas.items() if k != "avisos"},
    )


async def chamados_tiktok_reembolso_vigia(ctx: dict) -> None:
    """A cada 30 min (:10/:40): vigia do SÓ REEMBOLSO na TikTok — avisa no Threema
    faltando 12 h e 3 h sem resposta e registra o desfecho no chamado (Vinicius 18/09:
    o caso cai em Devoluções › Fraude e é o LANÇAMENTO que responde a TikTok; o vigia
    não abre chamado nem contesta sozinho). Origem: 294865 aprovado pela TikTok por
    falta de resposta, R$ 744 (Eduardo 16/09)."""
    from app.services import chamados_tiktok_reembolso

    try:
        async with session_scope() as s:
            summary = await chamados_tiktok_reembolso.run_vigia(s)
    except Exception as e:  # noqa: BLE001
        logger.warning("chamados_tiktok_reembolso_falhou", err=str(e)[:300])
        return
    logger.info("chamados_tiktok_reembolso_done", **summary)


async def bling_situacoes_sync(ctx: dict) -> None:
    """1x/dia (08:50 UTC = 05:50 BRT) e no startup do worker: catálogo
    `situacao_bling` igual ao módulo Vendas do Bling — situação nova entra,
    apagada vira inativa e some dos dropdowns dos Chamados/Logística (Eduardo
    15/09: "tem situação ali que nem existe mais, ex. Enviado Geral CI").
    Best-effort: sem integração Bling ou API fora, só loga."""
    try:
        async with session_scope() as s:
            summary = await sync_situacoes_bling(s)
    except Exception as e:  # noqa: BLE001
        logger.warning("bling_situacoes_sync_failed", err=str(e)[:300])
        return
    logger.info("bling_situacoes_sync_done", **summary)


async def chamado_devolucao_disparar(ctx: dict, chamado_id: str) -> None:
    """Abre no Mercado Livre o chamado automático de uma devolução (revisão da
    devolução com problema, com as fotos da linha). Enfileirado pelo router
    de devoluções ao marcar o motivo / anexar foto; o cron :25 retenta o que
    ficar pendente."""
    async with session_scope() as s:
        # 17/09: create + fotos agora podem gerar 2 jobs (o 2º adiado) — um de cada
        # vez; o 2º vê a abertura já `enviada` e não contesta de novo.
        await s.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": f"chamado_devolucao_disparar:{chamado_id}"},
        )
        msg = await chamados_devolucao.disparar_por_id(s, UUID(chamado_id))
        await s.commit()
    logger.info(
        "chamado_devolucao_disparar_done",
        chamado_id=chamado_id,
        status=(msg.status if msg is not None else None),
        erro=(msg.erro if msg is not None else None),
    )


async def devolucao_mensagem_comprador_enviar(ctx: dict, linha_id: str) -> None:
    """Manda ao comprador, no chat da Shopee, o pedido da senha do produto que
    voltou travado (motivo "Bloqueado"). Enfileirado pelo router de devoluções
    ao marcar o motivo / anexar foto; o cron :25 retenta o que ficar pendente."""
    async with session_scope() as s:
        # Mesmo motivo do disparo da contestação: create + upload de foto podem
        # gerar dois jobs do mesmo pedido — um de cada vez, e o segundo vê a
        # linha já `enviada` e não manda nada.
        await s.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": f"devolucao_mensagem_comprador:{linha_id}"},
        )
        linha = await devolucao_mensagem_comprador.enviar_por_id(s, linha_id)
        await s.commit()
    logger.info(
        "devolucao_mensagem_comprador_done",
        linha_id=linha_id,
        status=(linha.status if linha is not None else None),
        erro=(linha.erro if linha is not None else None),
    )


async def pos_vendas_notas_sync(ctx: dict) -> None:
    """A cada 10 min: espelha as NF-e das contas `bling_notas` em
    `bling_notas_emitidas` (lista da janela + valor via detalhe com teto por
    rodada + CNPJ/emitente da conta 1x). A página Pós Vendas casa pedido ↔
    notas só no banco — sem Bling ao vivo na listagem."""
    async with session_scope() as s:
        summary = await run_pos_vendas_sync(s)
    logger.info("pos_vendas_notas_sync_done", **summary)


# Trava da recarga da Logística (redis): impede duas recargas AO MESMO TEMPO
# (clique do botão + cron dos 5 min, ou dois cliques). Quem chega segundo pula
# e devolve `pulado_ja_rodando` no resumo — o front mostra um aviso amigável em
# vez de rodar de novo à toa. O TTL solta a trava sozinho se o worker morrer no
# meio (deploy/kill) sem executar o finally; a recarga normal leva ~1,5-2 min.
_LOGISTICA_RECARREGAR_LOCK_KEY = "davinci:lock:logistica_recarregar"
# TTL curto + RENOVAÇÃO enquanto o job vive (`_trava_com_heartbeat`): o worker
# é recriado ~25×/dia por deploy e antes a trava órfã (TTL 600s/3600s) barrava
# as rodadas seguintes por até 10 min — motor parado justamente depois de
# publicar. Agora um worker morto solta a trava em ≤3 min (Eduardo, 15/09:
# "precisamos que sempre rode isso automaticamente").
_LOCK_TTL_S = 180
_LOCK_HEARTBEAT_S = 60
# Carimbo do último sucesso de cada job da Logística (vigia lê daqui).
_LOGISTICA_OK_KEY = "davinci:logistica:ultimo_ok"
# Primeira vez que o vigia viu cada job (carência). Fica SEPARADO do carimbo
# de sucesso: gravar "agora" no carimbo de sucesso faria um job que NUNCA
# rodou parecer saudável — foi o que aconteceu às 14:13 de 15/09, quando as 4
# varreduras apareceram "com sucesso há 1 min" sem nenhuma ter terminado.
_LOGISTICA_VISTO_KEY = "davinci:logistica:primeira_observacao"


@asynccontextmanager
async def _trava_com_heartbeat(redis, key: str, *, nome: str):
    """Trava no redis que se renova sozinha enquanto o job roda.

    Cede `True` quando pegou a trava e `False` quando outro job já está com
    ela. Sem redis (testes), roda sem trava. A renovação evita os dois
    extremos: TTL longo deixa trava órfã depois de um kill; TTL curto deixaria
    duas rodadas em paralelo num job lento."""
    if redis is None:
        yield True
        return
    got = await redis.set(key, "1", nx=True, ex=_LOCK_TTL_S)
    if not got:
        yield False
        return

    async def _renovar() -> None:
        while True:
            await asyncio.sleep(_LOCK_HEARTBEAT_S)
            try:
                await redis.expire(key, _LOCK_TTL_S)
            except Exception:  # noqa: BLE001 — perder a renovação só encurta a trava
                logger.warning("logistica_lock_heartbeat_falhou", job=nome)
                return

    tarefa = asyncio.create_task(_renovar())
    try:
        yield True
    finally:
        tarefa.cancel()
        try:
            await redis.delete(key)
        except Exception:  # noqa: BLE001 — o TTL solta a trava sozinho
            logger.warning("logistica_lock_release_falhou", job=nome)


async def _marcar_ok(redis, job: str) -> None:
    """Carimba o último sucesso do job (o vigia avisa quando envelhece)."""
    if redis is None:
        return
    try:
        await redis.hset(_LOGISTICA_OK_KEY, job, str(int(datetime.now(UTC).timestamp())))
    except Exception:  # noqa: BLE001 — carimbo é acessório
        logger.warning("logistica_carimbo_ok_falhou", job=job)


async def logistica_recarregar(ctx: dict) -> dict[str, int]:
    """Motor da Logística: re-enriquece o Status Plataforma das linhas PENDENTES
    do painel (ML/Shopee/TikTok/Amazon) e aplica no Bling a mudança de situação
    das que casam uma regra da aba Status. Roda de DOIS jeitos — sob demanda
    (botão "recarregar" das abas de marketplace) e sozinho a cada 5 min (cron;
    pedido do usuário 26/08: a coluna Status Plataforma tem que refletir a
    mudança sem ninguém precisar clicar). A trava no redis garante uma recarga
    por vez; o aplicar em lote já é idempotente (só age quando a transição parte
    do estado atual), então mesmo um overlap raro não bagunça. RETORNA o resumo
    — o arq guarda o result e o GET /recarregar/{job_id} o entrega pro toast do
    front (sem o return o resumo chegava vazio)."""
    redis = ctx.get("redis")
    async with _trava_com_heartbeat(
        redis, _LOGISTICA_RECARREGAR_LOCK_KEY, nome="recarregar"
    ) as livre:
        if not livre:
            logger.info("logistica_recarregar_pulado", reason="ja_em_andamento")
            return {"pulado_ja_rodando": 1}
        async with session_scope() as s:
            summary = await recarregar_ml(s)
        await _marcar_ok(redis, "recarregar")
        logger.info("logistica_recarregar_done", **summary)
        return summary


_LOGISTICA_SWEEPS_LOCK_KEY = "davinci:lock:logistica_sweeps"


async def _sweep_de(ctx: dict, plataforma: str) -> dict[str, int]:
    """Varredura de pós-venda de UMA plataforma (janela de 45 dias): quem
    mudou de vida depois de escondido volta pro motor.

    Uma plataforma por vez, em horários diferentes: junto (as 4 numa rodada
    só) a passada levava minutos e morria em todo deploy — em 15/09 a rodada
    das :39 foi morta pela publicação das 13:41 sem terminar nenhuma. Separado,
    cada varredura termina rápido e a morte de uma não leva as outras."""
    redis = ctx.get("redis")
    async with _trava_com_heartbeat(
        redis, f"{_LOGISTICA_SWEEPS_LOCK_KEY}:{plataforma}", nome=f"sweep:{plataforma}"
    ) as livre:
        if not livre:
            logger.info("logistica_sweep_pulado", plataforma=plataforma)
            return {"pulado_ja_rodando": 1}
        async with session_scope() as s:
            summary = await sweeps_pos_venda(s, apenas=plataforma)
        await _marcar_ok(redis, f"sweep:{plataforma}")
        logger.info("logistica_sweep_done", plataforma=plataforma, **summary)
        return summary


async def logistica_sweep_shopee(ctx: dict) -> dict[str, int]:
    return await _sweep_de(ctx, "shopee")


async def logistica_sweep_tiktok(ctx: dict) -> dict[str, int]:
    return await _sweep_de(ctx, "tiktok")


async def logistica_sweep_ml(ctx: dict) -> dict[str, int]:
    return await _sweep_de(ctx, "ml")


async def logistica_sweep_amazon(ctx: dict) -> dict[str, int]:
    return await _sweep_de(ctx, "amazon")


# Idade máxima do último sucesso de cada varredura antes de o `em_dia` rodá-la
# de novo: ML/Shopee/TikTok rodam de 30 em 30 min, a Amazon 1×/h.
_SWEEP_EM_DIA_MIN = {"shopee": 40, "tiktok": 40, "ml": 40, "amazon": 70}


async def logistica_sweeps_em_dia(ctx: dict) -> dict[str, int]:
    """Repõe a varredura que o deploy matou (Vinicius, 07/10: "precisei apertar
    no recarregar, o status da plataforma e a localização estavam errados").

    Cada deploy recria o worker e mata a varredura que estiver rodando — em
    07/10 foram 7 publicações entre 09:32 e 11:09 e a da Shopee das 11:09 morreu
    ("max retries exceeded"): as linhas escondidas da Shopee ficaram 2 h sem
    releitura. Roda no startup do worker (e 1×/h de rede): toda varredura cujo
    último sucesso passou do limite roda agora, uma por vez."""
    redis = ctx.get("redis")
    agora = datetime.now(UTC)
    rodadas: dict[str, int] = {}
    for plataforma, limite_min in _SWEEP_EM_DIA_MIN.items():
        bruto = None
        if redis is not None:
            try:
                bruto = await redis.hget(_LOGISTICA_OK_KEY, f"sweep:{plataforma}")
            except Exception:  # noqa: BLE001 — sem carimbo = roda
                bruto = None
        if bruto is not None:
            idade_min = (agora - datetime.fromtimestamp(int(bruto), tz=UTC)).total_seconds() / 60
            if idade_min <= limite_min:
                continue
        try:
            await _sweep_de(ctx, plataforma)
            rodadas[plataforma] = 1
        except Exception as e:  # noqa: BLE001 — uma plataforma não derruba as outras
            logger.warning(
                "logistica_sweep_em_dia_falhou", plataforma=plataforma, erro=str(e)[:200]
            )
            rodadas[plataforma] = 0
    logger.info("logistica_sweeps_em_dia", **rodadas)
    return rodadas


# Quanto tempo sem sucesso antes de avisar, por job. Motor: 5 min de cron +
# folga pra uma rodada longa e um deploy no meio. Varreduras: ML/Shopee/TikTok
# de 30 em 30 min (07/10), Amazon 1×/h.
_LOGISTICA_VIGIA_LIMITES_MIN = {
    "recarregar": 20,
    "sweep:shopee": 90,
    "sweep:tiktok": 90,
    "sweep:ml": 90,
    "sweep:amazon": 150,
}


async def logistica_vigia(ctx: dict) -> dict[str, int]:
    """Vigia da automação da Logística (Eduardo, 15/09: "precisamos que sempre
    rode isso automaticamente"): compara o carimbo do último sucesso de cada
    job com o limite e avisa no Threema + sino quando passa. Sem isso, um
    motor parado só aparecia quando alguém estranhava a tela velha.

    Carimbo ausente (redis reiniciado, primeira subida) NÃO alerta: marca a
    hora atual e espera o próximo ciclo."""
    redis = ctx.get("redis")
    if redis is None:
        return {"sem_redis": 1}
    agora = datetime.now(UTC)
    atrasados: list[str] = []
    for job, limite_min in _LOGISTICA_VIGIA_LIMITES_MIN.items():
        try:
            bruto = await redis.hget(_LOGISTICA_OK_KEY, job)
        except Exception:  # noqa: BLE001
            logger.warning("logistica_vigia_redis_falhou", job=job)
            return {"erro_redis": 1}
        if bruto is None:
            # Nunca teve sucesso: conta o atraso desde a PRIMEIRA vez que o
            # vigia viu o job (carência), não desde agora.
            visto = await redis.hget(_LOGISTICA_VISTO_KEY, job)
            if visto is None:
                await redis.hset(_LOGISTICA_VISTO_KEY, job, str(int(agora.timestamp())))
                continue
            ts = datetime.fromtimestamp(int(visto), tz=UTC)
            atraso_min = int((agora - ts).total_seconds() // 60)
            if atraso_min > limite_min:
                atrasados.append(
                    f"{job}: NUNCA concluiu (visto há {atraso_min} min, limite {limite_min})"
                )
            continue
        ts = datetime.fromtimestamp(int(bruto), tz=UTC)
        atraso_min = int((agora - ts).total_seconds() // 60)
        if atraso_min > limite_min:
            atrasados.append(f"{job}: último sucesso há {atraso_min} min (limite {limite_min})")
    if not atrasados:
        return {"ok": len(_LOGISTICA_VIGIA_LIMITES_MIN)}
    texto = "Logística — automação parada:\n" + "\n".join(atrasados)
    logger.warning("logistica_vigia_atrasado", atrasados=atrasados)
    # Quem recebe vem de Cadastros › Envios Threema (tarefa 16, F1). Desligado
    # ou ninguém válido = não sai (o núcleo grava o registro e acende o sino);
    # o sino da automação parada, logo abaixo, sai de qualquer jeito.
    try:
        await threema_envios.enviar(K.LOGISTICA_VIGIA_AUTOMACAO, texto)
    except Exception as exc:  # noqa: BLE001 — aviso é best-effort
        logger.warning("logistica_vigia_threema_falhou", erro=str(exc)[:200])
    async with session_scope() as s:
        # Sino dos admins, com dedupe por HORA: um aviso por hora, não a cada
        # tick (o vigia roda 2×/hora). M-19 (23/11/2026): UM alerta ADM, que
        # todo administrador vê (antes, uma cópia por administrador).
        admin_ids = (
            (await s.execute(select(User.id).where(User.role == UserRole.ADMIN))).scalars().all()
        )
        await emit_alert(
            s,
            type=AlertType.SYNC_FAILURE,
            severity=AlertSeverity.WARNING,
            title="Logística: automação parada",
            message=texto,
            dedupe_key=f"logistica_vigia:{agora:%Y%m%d%H}",
            escopo=ESCOPO_ADM,
        )
    return {"atrasados": len(atrasados), "admins": len(admin_ids)}


# Plataformas cujo refresh token é de USO ÚNICO e que o atendimento também
# renova (atendimento/clientes.py): o cron passa pela mesma trava por
# integração, senão os dois gastariam o mesmo refresh token no mesmo segundo.
_REFRESH_COM_TRAVA = (
    IntegrationPlatform.SHOPEE,
    IntegrationPlatform.ML,
    IntegrationPlatform.TIKTOK,
)


@asynccontextmanager
async def _trava_de_token(integration_id: UUID):
    """`token_refresh_lock` que não impede a renovação se o Redis cair.

    Yields True = pode renovar; False = outro processo está renovando agora
    (o token dele vale; este ciclo pula a loja). Sem Redis, renova como
    sempre renovou — ficar sem renovar derrubaria a loja.
    """
    from app.services.token_refresh_lock import token_refresh_lock

    cm = token_refresh_lock(integration_id)
    try:
        pegou = await cm.__aenter__()
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "token_refresh_lock_indisponivel", integration_id=str(integration_id), err=str(e)
        )
        yield True
        return
    try:
        yield pegou
    finally:
        try:
            await cm.__aexit__(None, None, None)
        except Exception:  # noqa: BLE001, S110 — a trava expira sozinha (TTL)
            pass


async def _refresh_tokens_for(platform: IntegrationPlatform, *, expiring_within_s: int) -> None:
    cutoff = datetime.now(UTC) + timedelta(seconds=expiring_within_s)
    async with session_scope() as s:
        ints = (
            (
                await s.execute(
                    select(Integration).where(
                        Integration.platform == platform,
                        Integration.token_expires_at.is_not(None),
                        Integration.token_expires_at <= cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for it in ints:
            if platform in _REFRESH_COM_TRAVA:
                async with _trava_de_token(it.id) as pegou:
                    if not pegou:
                        # O atendimento (ou outro processo) está renovando
                        # esta loja agora: o token dele vale, e o próximo
                        # ciclo confere de novo.
                        logger.info(
                            "token_refresh_skipped_locked",
                            platform=platform.value,
                            integration_id=str(it.id),
                        )
                        continue
                    # As credenciais foram lidas no começo do ciclo; o
                    # atendimento pode ter renovado desde então (o refresh
                    # token de uso único que está em memória já morreu).
                    try:
                        await s.refresh(it)
                    except Exception as e:  # noqa: BLE001
                        logger.warning(
                            "token_refresh_failed",
                            platform=platform.value,
                            integration_id=str(it.id),
                            err=str(e),
                        )
                        continue
                    if it.token_expires_at is not None and it.token_expires_at > cutoff:
                        continue  # já renovado por outro processo
                    await _refresh_um(platform, it, s)
            else:
                await _refresh_um(platform, it, s)


async def _refresh_um(platform: IntegrationPlatform, it: Integration, s) -> None:
    """Renova o token de UMA integração. Nunca levanta (loga)."""
    try:
        creds = decrypt_json(it.credentials)

        async def _persist(new_creds: dict, _it=it, _s=s) -> None:
            _it.credentials = encrypt_json(new_creds)
            # TikTok stores `token_expires_at`; Shopee/ML use
            # `expires_at`. Read whichever is present so the column
            # mirrors the real expiry across platforms.
            exp = new_creds.get("token_expires_at") or new_creds.get("expires_at")
            if exp:
                _it.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
            await _s.commit()

        if platform == IntegrationPlatform.BLING:
            client = BlingClient(creds, integration_id=it.id)
        elif platform == IntegrationPlatform.SHOPEE:
            client = ShopeeClient(creds, on_token_refresh=_persist)
        elif platform == IntegrationPlatform.ML:
            client = MercadoLivreClient(creds, on_token_refresh=_persist)
        elif platform == IntegrationPlatform.TIKTOK:
            from app.services.marketplaces.tiktok import TikTokClient

            client = TikTokClient(creds, on_token_refresh=_persist)
        else:
            return
        await client.refresh()
        logger.info(
            "token_refresh_ok",
            platform=platform.value,
            integration_id=str(it.id),
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "token_refresh_failed",
            platform=platform.value,
            integration_id=str(it.id),
            err=str(e),
        )


async def bling_token_refresh(ctx: dict) -> None:
    """Refresh Bling tokens expiring within 30min. Bling AT lasts 6h, so a
    single refresh per cycle is enough; the hourly cron + 30min window means
    at most one /oauth/token call per access token lifetime."""
    await _refresh_tokens_for(IntegrationPlatform.BLING, expiring_within_s=1800)


async def bling_notas_token_refresh(ctx: dict) -> None:
    """Refresh dos tokens das contas `bling_notas` (apps OAuth de emissão
    de NF, separados da integração principal). AT do Bling dura 6h; o cron
    a cada 5h (00/05/10/15/20 UTC) mantém o token sempre válido com uma
    única chamada /oauth/token por conta por ciclo."""
    async with session_scope() as s:
        summary = await run_refresh_bling_notas_tokens(s)
    logger.info("bling_notas_token_refresh_done", **summary)


async def shopee_token_refresh(ctx: dict) -> None:
    """Refresh Shopee tokens expiring within 6h (Shopee tokens last 4h)."""
    await _refresh_tokens_for(IntegrationPlatform.SHOPEE, expiring_within_s=6 * 3600)


async def ml_token_refresh(ctx: dict) -> None:
    """Refresh Mercado Livre tokens expiring within 2h (ML access tokens last 6h)."""
    await _refresh_tokens_for(IntegrationPlatform.ML, expiring_within_s=2 * 3600)


async def tiktok_token_refresh(ctx: dict) -> None:
    """Refresh TikTok tokens expiring within 12h (TikTok AT lasts ~24h)."""
    await _refresh_tokens_for(IntegrationPlatform.TIKTOK, expiring_within_s=12 * 3600)


async def meta_token_refresh(ctx: dict) -> None:
    """Tokens das contas de rede social (robô de postagem) vencendo em 7 dias.

    Diferente dos irmãos acima, este NÃO renova — ainda: o token de Página da
    Meta é de longa duração (~60 dias) e a troca (`grant_type=fb_exchange_
    token`) exige app_id/app_secret do app da Meta, que não estão no settings.
    Quando entrarem, a renovação cabe exatamente aqui. Por ora ele faz o que dá
    pra fazer sem segredo nenhum: marca `expirado` o que já venceu e AVISA os
    admins com uma semana de antecedência — senão a primeira notícia de token
    vencido seria um post que não saiu.

    `redes_sociais_tokens.token_expires_at` está em claro justamente pra esta
    varredura não precisar decifrar nada (mesma escolha das integrações). O
    token em si não é lido aqui."""
    if not _settings.enable_marketing:
        return
    from app.models import RedeSocial, RedeSocialToken

    agora = datetime.now(UTC)
    limite = agora + timedelta(days=7)
    async with session_scope() as s:
        linhas = (
            await s.execute(
                select(RedeSocialToken, RedeSocial)
                .join(RedeSocial, RedeSocial.id == RedeSocialToken.rede_social_id)
                .where(
                    RedeSocialToken.token_expires_at.is_not(None),
                    RedeSocialToken.token_expires_at <= limite,
                    # Revogado já foi avisado e não volta sozinho.
                    RedeSocialToken.status != "revogado",
                )
                .order_by(RedeSocialToken.token_expires_at.asc())
            )
        ).all()
        if not linhas:
            return
        avisados = 0
        for tok, rede in linhas:
            vencido = tok.token_expires_at <= agora
            if vencido and tok.status != "expirado":
                tok.status = "expirado"
                tok.last_error = "token vencido — reconecte a conta"
            conta = rede.conta or rede.usuario or rede.plataforma
            dias = max(0, (tok.token_expires_at - agora).days)
            texto = (
                f"O token de {conta} ({rede.plataforma}) "
                + ("VENCEU" if vencido else f"vence em {dias} dia(s)")
                + ". Enquanto isso o robô não consegue publicar nessa conta: "
                "reconecte em Cadastros › Marketing › Marcas x redes sociais."
            )
            # Dedupe por DIA: um aviso por conta por dia até alguém
            # reconectar (o cron roda 1×/dia, mas um restart não duplica).
            # M-19 (23/11/2026): UM alerta ADM para todos os administradores.
            a = await emit_alert(
                s,
                type=AlertType.GENERIC,
                severity=AlertSeverity.ERROR if vencido else AlertSeverity.WARNING,
                title=f"Rede social: token {'vencido' if vencido else 'vencendo'} ({conta})",
                message=texto,
                payload={
                    "rede_social_id": str(rede.id),
                    "plataforma": rede.plataforma,
                    "expira_em": tok.token_expires_at.isoformat(),
                },
                dedupe_key=f"rede_social_token:{tok.id}:{agora:%Y%m%d}",
                escopo=ESCOPO_ADM,
            )
            if a is not None:
                avisados += 1
        await s.commit()
    logger.info("meta_token_refresh_done", contas=len(linhas), avisados=avisados)


async def shopee_video_token_refresh(ctx: dict) -> None:
    """Shopee Vídeo (08/10/2026): renova a cadeia de tokens das contas.

    O refresh token do app de vídeo vale 30 dias e é de USO ÚNICO. Com post
    todo dia ele renova sozinho no uso; este cron garante que uma conta parada
    (robô desligado, férias) não deixe a cadeia morrer — renova quando faltam
    menos de 20 dias. A renovação passa pela MESMA trava de linha que o
    publicador usa (`shopee_video_conta.credencial`), então os dois nunca
    gastam o mesmo refresh. Cadeia morta vira `expirado` e o
    `meta_token_refresh` avisa os admins.
    """
    if not _settings.enable_marketing:
        return
    from app.services.marketing import shopee_video_conta

    try:
        await shopee_video_conta.renovar_todas()
    except Exception as e:  # noqa: BLE001
        logger.error("shopee_video_token_refresh_failed", err=type(e).__name__)


async def refunds_freight_backfill(ctx: dict) -> None:
    """Sweep the full margens view and upsert Frete refunds.

    Catches reconciliations that close days after the order (ML freight
    diffs in particular). Per-order hook in marketplace_financials covers
    the realtime case; this is the safety net.
    """
    async with session_scope() as s:
        result = await backfill_freight_refunds(s)
    logger.info("refunds_freight_backfill_cron_done", **result)


async def marketplace_financials_retry(ctx: dict) -> None:
    """Retry marketplace financial lookups that were not available on webhook."""
    async with session_scope() as s:
        result = await run_due_marketplace_financial_retries(s, limit=100)
    logger.info("marketplace_financials_retry_done", **result)


async def denuncia_relatorio_fechar(ctx: dict) -> None:
    """Robô de Denúncia (05/10/2026): congela o relatório do dia que passou (0h–24h de Brasília)
    — ontem, mesmo sem notícia do mini, e qualquer dia anotado da última semana que ficou aberto.
    De hora em hora e a cada restart: um deploy na virada do dia não deixa o dia sem relatório."""
    from app.services.denuncia_relatorio import fechar_pendentes

    async with session_scope() as s:
        dias = await fechar_pendentes(s, datetime.now(UTC))
    if dias:
        logger.info("denuncia_relatorio_fechado", dias=[d.isoformat() for d in dias])
    # 12/11/2026: o Threema do relatório (06/10) saiu daqui e virou o robô "Relatório da
    # Denúncia" da Ouvidoria › Robôs (`denuncia_relatorio_threema_tick`, nasce desligado).


async def conferencia_shopee_agenda(ctx: dict) -> None:
    """Conferência Shopee (06/10/2026, docs/conferencia-shopee.md): segunda e quarta 13:30 BRT
    cria a rodada — as duas com a semana fechada (domingo–sábado) — com uma coleta por loja
    ativa (até 30/10/2026 era terça semanal e quinta parcial, semana segunda–domingo); o
    executor do Mac passa loja por loja. Só com `conferencia_shopee_cron` (e o Marketing ligado:
    sem o router, o executor não teria de quem puxar). Já tem uma coletando: pula."""
    if not (_settings.enable_marketing and _settings.conferencia_shopee_cron):
        return
    from app.services.conferencia_shopee import fila, periodos

    agora = datetime.now(UTC)
    tipo = periodos.tipo_da_agenda(periodos.no_fuso(agora).date())
    if tipo is None:
        logger.warning("conferencia_shopee_agenda_dia_errado", dia=agora.isoformat())
        return
    async with session_scope() as s:
        try:
            ex = await fila.criar_execucao(s, tipo, "agenda", None, agora)
        except fila.FilaError as e:
            logger.info("conferencia_shopee_agenda_pulou", motivo=e.code)
            return
    logger.info("conferencia_shopee_agenda", execucao=str(ex.id), tipo=ex.tipo)


async def conferencia_shopee_diaria(ctx: dict) -> None:
    """Conferência Shopee (M-434): 13:30 BRT dos dias sem rodada, abre a leitura do dia anterior,
    que só enche o histórico (por_dia.py). Só com `conferencia_shopee_diaria`. Já tem uma rodada
    coletando: pula, porque ela também traz o dia anterior."""
    if not (_settings.enable_marketing and _settings.conferencia_shopee_diaria):
        return
    from app.services.conferencia_shopee import fila, por_dia

    async with session_scope() as s:
        try:
            ex = await por_dia.abrir_diaria(s, datetime.now(UTC))
        except fila.FilaError as e:
            logger.info("conferencia_shopee_diaria_pulou", motivo=e.code)
            return
    logger.info("conferencia_shopee_diaria", execucao=str(ex.id))


async def conferencia_shopee_varrer(ctx: dict) -> None:
    """Conferência Shopee: de 10 em 10 min e a cada restart — rodada que passou do prazo (corte
    + 30 min) marca o que sobrou como `expirada` e fecha o relatório com o que chegou; rodada sem
    loja na fila que ficou aberta também fecha. Depois o aviso no Threema do que ainda não foi
    (o envio de cada plataforma em Cadastros › Envios Threema, tarefa 16 F2/C9e — `ativo` NULL
    segue a chave de hoje no .env: `conferencia_shopee_threema`, `conferencia_ml_threema`,
    `conferencia_amazon_threema`; carimbo na execução: manda uma vez)."""
    from app.services.conferencia_shopee import fila, servidor, threema_aviso

    async with session_scope() as s:
        fechadas = await fila.varrer(s, datetime.now(UTC))
    if fechadas:
        logger.info("conferencia_shopee_varrer", fechadas=[str(e.id) for e in fechadas])
    # ML/Amazon (07/10/2026): rodada com loja na fila e ninguém coletando (Redis fora na
    # criação, worker reiniciado no meio) volta para a fila do worker.
    paradas = await servidor.enfileirar_paradas(datetime.now(UTC))
    if paradas:
        logger.info("conferencia_servidor_reenfileiradas", execucoes=[str(i) for i in paradas])
    # Nenhum dos três envios ligado: não procura aviso pendente (era o `if not` das três
    # chaves do .env; o liga/desliga de cada um agora é o do Cadastro).
    for chave in threema_aviso.CHAVE_ENVIO.values():
        if await threema_envios.ativo(chave):
            break
    else:
        return
    async with session_scope() as s:
        enviados = await threema_aviso.enviar_pendentes(s, datetime.now(UTC))
    if any(r.get("enviado") for r in enviados):
        logger.info("conferencia_shopee_threema_enviado", envios=enviados)


async def _conferencia_servidor_agenda(plataforma: str, ligada: bool) -> None:
    if not (_settings.enable_marketing and ligada):
        return
    from app.services.conferencia_shopee import fila, periodos, servidor

    agora = datetime.now(UTC)
    tipo = periodos.tipo_da_agenda(periodos.no_fuso(agora).date())
    if tipo is None:
        logger.warning(
            "conferencia_agenda_dia_errado", plataforma=plataforma, dia=agora.isoformat()
        )
        return
    async with session_scope() as s:
        try:
            ex = await fila.criar_execucao(s, tipo, "agenda", None, agora, plataforma=plataforma)
        except fila.FilaError as e:
            logger.info("conferencia_agenda_pulou", plataforma=plataforma, motivo=e.code)
            return
    # Depois do commit: o job lê a rodada do banco.
    await servidor.enfileirar(ex.id, agora)
    logger.info("conferencia_agenda", plataforma=plataforma, execucao=str(ex.id), tipo=ex.tipo)


async def conferencia_ml_agenda(ctx: dict) -> None:
    """Conferência do Mercado Livre (07/10/2026, docs/conferencia-shopee.md): segunda e quarta
    13:30 BRT cria a rodada (mesmas semanas da Shopee) e enfileira a coleta do SERVIDOR
    (`conferencia_coletar_servidor`: pedidos do Bling + API de Anúncios do ML, sem AdsPower).
    Só com `conferencia_ml_cron` (e o Marketing ligado). Já tem uma do ML coletando: pula."""
    await _conferencia_servidor_agenda("ml", _settings.conferencia_ml_cron)


async def conferencia_amazon_agenda(ctx: dict) -> None:
    """Conferência da Amazon (07/10/2026): igual à do Mercado Livre, com a chave
    `conferencia_amazon_cron`. Vendas dos pedidos do Bling e Ads do histórico, que o robô do Mac
    enche (leituras.py)."""
    await _conferencia_servidor_agenda("amazon", _settings.conferencia_amazon_cron)


async def conferencia_coletar_servidor(ctx: dict, execucao_id: str) -> dict:
    """Conferência ML/Amazon/TikTok: coleta as lojas que sobraram na fila da rodada, uma a uma, e
    fecha o relatório (services/conferencia_shopee/servidor.py). Enfileirado pela criação (agenda ou
    "Gerar agora") e, se a rodada parou, pelo varredor. Rodar duas vezes não duplica nada."""
    from app.services.conferencia_shopee import servidor

    return await servidor.coletar_execucao(UUID(execucao_id))


async def conferencia_leituras_agenda(ctx: dict) -> None:
    """Conferência: de 10 em 10 min, abre as leituras do robô do Mac cuja hora chegou e, segunda e
    quarta, a rodada do TikTok (services/conferencia_shopee/leituras.py; chave
    CONFERENCIA_LEITURAS, vazia = nada)."""
    if not (_settings.enable_marketing and _settings.conferencia_leituras):
        return
    from app.services.conferencia_shopee import leituras

    async with session_scope() as s:
        await leituras.abrir_do_dia(s, datetime.now(UTC))


async def denuncia_robo_aviso_tick(ctx: dict) -> None:
    """Robô de Denúncia (05/10/2026, Cairo): Threema quando aparece captcha na tela, robô parado,
    Mac mini sem notícia ou SEI pedindo código — regras em services/denuncia_robo_aviso. A cada
    2 min: o robô espera 10 min com o captcha na tela, então o aviso chega com tempo de resolver."""
    from app.services.denuncia_robo_aviso import rodar

    async with session_scope() as s:
        r = await rodar(s)
    if r.get("avisadas") or r.get("erro"):
        logger.info("denuncia_robo_aviso_tick", **r)


async def tuta_devolucoes_tick(ctx: dict) -> None:
    """07:00 BRT — manda o robô do Mac ler a caixa do Tuta e avisa o thatcher
    no Threema com os códigos de devolução do dia.

    Passa pelo robô porque o Tuta não tem IMAP nem API pública e as regras de
    caixa dele não encaminham para fora — ver services/tuta_devolucoes.py."""
    from app.services import tuta_devolucoes

    async with session_scope() as s:
        cmd = await tuta_devolucoes.enfileirar(s)
    logger.info("tuta_devolucoes_tick_done", enfileirado=bool(cmd))


async def carrefour_offer_write_tick(ctx: dict) -> None:
    """A cada cinco minutos: envia lotes autorizados e confirma STO/PRI + OF22."""
    from app.services.carrefour_offer_write import run_carrefour_offer_writes

    result = await run_carrefour_offer_writes()
    if result["checked"] or result["errors"]:
        logger.info("carrefour_offer_write_tick_done", **result)


async def pricing_confirmacao_amazon_tick(ctx: dict) -> None:
    """A cada 10 min: lê na Amazon o preço VIVO dos anúncios enviados pela
    Tabela de Preços e avisa se a loja não aplicou o que o DaVinci mandou.
    Ver services/pricing_confirmacao_amazon.py."""
    from app.services.pricing_confirmacao_amazon import confirmar_pushes_recentes

    async with session_scope() as s:
        result = await confirmar_pushes_recentes(s)
    logger.info("pricing_confirmacao_amazon_tick_done", **result)


async def marketplace_financials_esteira_lenta(ctx: dict) -> None:
    """Fila dos pedidos cujo financeiro esbarrou na API (403/429/5xx/sem token)
    ou num repasse que a plataforma ainda não publicou.

    Separada da fila rápida de propósito: na queda de setembro/2026 ~3.900
    pedidos entraram nesse estado, e num único backoff esse backlog comeria as
    vagas do ciclo e os pedidos do DIA ficariam sem Frete/Taxa na Margem."""
    from app.services.marketplace_financials import run_esteira_lenta_financials

    async with session_scope() as s:
        result = await run_esteira_lenta_financials(s, limit=80)
    logger.info("marketplace_financials_esteira_lenta_done", **result)


async def marketplace_financials_ressuscitar(ctx: dict) -> None:
    """Reabre a fila dos pedidos que morreram por falha de API.

    `next_retry_at = NULL` num status retentável = linha fora da fila pra
    sempre. Depois de qualquer queda de token isso deixava a Margem em branco
    mesmo com a API de volta. Este tick devolve essas linhas à esteira lenta,
    escalonadas — o sistema se recupera sozinho, sem UPDATE manual no banco."""
    from app.services.marketplace_financials import run_ressuscitar_financials

    async with session_scope() as s:
        result = await run_ressuscitar_financials(s, limit=400)
    logger.info("marketplace_financials_ressuscitar_done", **result)


async def marketplace_financials_ml_cancelados(ctx: dict) -> None:
    """Relê no ML as vendas canceladas que a Margem ainda mostrava com o
    líquido cheio (28/09, pedido 296576). Ver run_ml_cancelados_resync."""
    from app.services.marketplace_financials import run_ml_cancelados_resync

    async with session_scope() as s:
        result = await run_ml_cancelados_resync(s, limit=150)
    logger.info("marketplace_financials_ml_cancelados_done", **result)


async def tiktok_unsettled_sweep(ctx: dict) -> None:
    """Estimativa oficial pré-liquidação do TikTok (a mesma da Central do
    Vendedor) para os financeiros ainda sem settlement real — 1-2 chamadas
    por loja preenchem o Saldo Plataforma da Margem no dia da venda em vez
    de dias depois. Ver run_tiktok_unsettled_sweep.

    Achou valor novo → rebuild do snapshot NA SEQUÊNCIA (Eduardo, 01/09:
    "precisamos pegar isso estantaneo" — caso 293707: o valor já estava no
    mof desde o tick :38 e a aba seguia em branco esperando o rebuild de
    :45/refresh da página). Sem update, sem rebuild: o tick de 10min não
    paga 20d de rebuild à toa."""
    from app.services.marketplace_financials import run_tiktok_unsettled_sweep
    from app.services.verificar_margem import rebuild_all

    async with session_scope() as s:
        try:
            result = await run_tiktok_unsettled_sweep(s)
        except Exception as e:  # noqa: BLE001
            logger.warning("tiktok_unsettled_sweep_failed", error=str(e)[:300])
            return
    logger.info("tiktok_unsettled_sweep_done", **result)

    if not result.get("updated"):
        return
    # Sessão própria: mesmo padrão do verificar_margem_snapshot (o rebuild
    # tem advisory lock e commit interno; não convive com a sessão do sweep).
    async with session_scope() as s:
        try:
            n = await rebuild_all(s)
            logger.info("tiktok_unsettled_sweep_snapshot", rebuilt=n)
        except Exception as e:  # noqa: BLE001
            logger.warning("tiktok_unsettled_sweep_snapshot_failed", error=str(e)[:200])


async def tiktok_unsettled_fast_lane(ctx: dict) -> None:
    """Via expressa MINUTO A MINUTO da estimativa TikTok (Eduardo, 01/09:
    "tem que ficar o mais rapido possivel... nao pode mais ficar 10 min" —
    a aprovação da Margem vai virar automática e cada minuto conta).

    Só age em pedidos criados nas últimas 3h que AINDA não têm estimativa:
    na maioria dos minutos é 1 SELECT e zero chamadas ao TikTok; quando há
    pedido novo aguardando, 1 página por loja afetada (o TikTok libera a
    estimativa ~30-60min após a venda — 293707 medido ao vivo — e o sort
    DESC a pega na primeira página assim que existir). Passou das 3h sem
    estimativa (caso raro, ex.: cancelado antes de pagar), sai daqui e fica
    com a varredura completa de 10min. Achou → snapshot na sequência: valor
    na aba no MESMO minuto."""
    from app.services.marketplace_financials import run_tiktok_unsettled_sweep
    from app.services.verificar_margem import rebuild_all

    async with session_scope() as s:
        try:
            result = await run_tiktok_unsettled_sweep(s, recent_hours=3, window_days=3, max_pages=1)
        except Exception as e:  # noqa: BLE001
            logger.warning("tiktok_unsettled_fast_lane_failed", error=str(e)[:300])
            return
    if not result.get("updated"):
        return
    logger.info("tiktok_unsettled_fast_lane_done", **result)
    async with session_scope() as s:
        try:
            n = await rebuild_all(s)
            logger.info("tiktok_unsettled_fast_lane_snapshot", rebuilt=n)
        except Exception as e:  # noqa: BLE001
            logger.warning("tiktok_unsettled_fast_lane_snapshot_failed", error=str(e)[:200])


async def shopee_discrepancy_check(ctx: dict) -> None:
    """Compare Shopee stock vs local DB and fix discrepancies.
    Runs every 4h to catch phantom stock issues."""
    from app.services.shopee_discrepancy_check import run_shopee_discrepancy_check

    try:
        result = await run_shopee_discrepancy_check()
        logger.info("shopee_discrepancy_check_done", **result)
    except Exception as e:  # noqa: BLE001
        logger.error("shopee_discrepancy_check_failed", error=str(e))


async def ml_discrepancy_check(ctx: dict) -> None:
    """Compare Mercado Livre stock vs local DB and fix discrepancies.
    Runs every 4h to catch phantom stock issues."""
    from app.services.ml_discrepancy_check import run_ml_discrepancy_check

    try:
        result = await run_ml_discrepancy_check()
        logger.info("ml_discrepancy_check_done", **result)
    except Exception as e:  # noqa: BLE001
        logger.error("ml_discrepancy_check_failed", error=str(e))


async def background_jobs_gc(ctx: dict) -> None:
    """Mark `running` jobs with no heartbeat in 5min as failed, e poda os
    registros duráveis de ingest de pedido já resolvidos.

    Retenção do type=ingest_bling_order (introduzido p/ não perder webhook):
    todo webhook de pedido grava uma linha, então sem poda a tabela cresceria
    como o sync_product já cresce (~400k+ linhas, sem retenção própria). Só
    este tipo é podado aqui — SUCCEEDED/CANCELLED após 3 dias (já cumpriram o
    papel) e FAILED após 7 dias (mantém visibilidade + além disso o backfill
    diário é a rede). PENDING/RUNNING (finished_at NULL) nunca são podados."""
    now = datetime.now(UTC)
    cutoff = now - timedelta(minutes=5)
    async with session_scope() as s:
        result = await s.execute(
            update(BackgroundJob)
            .where(
                BackgroundJob.status == BackgroundJobStatus.RUNNING,
                or_(
                    BackgroundJob.last_heartbeat_at.is_(None),
                    BackgroundJob.last_heartbeat_at < cutoff,
                ),
            )
            .values(
                status=BackgroundJobStatus.FAILED,
                error="orphan_no_heartbeat",
                finished_at=now,
            )
        )
        pruned = await s.execute(
            delete(BackgroundJob).where(
                BackgroundJob.type == BackgroundJobType.INGEST_BLING_ORDER,
                BackgroundJob.finished_at.is_not(None),
                or_(
                    and_(
                        BackgroundJob.status.in_(
                            [
                                BackgroundJobStatus.SUCCEEDED,
                                BackgroundJobStatus.CANCELLED,
                            ]
                        ),
                        BackgroundJob.finished_at < now - timedelta(days=3),
                    ),
                    and_(
                        BackgroundJob.status == BackgroundJobStatus.FAILED,
                        BackgroundJob.finished_at < now - timedelta(days=7),
                    ),
                ),
            )
        )
        logger.info(
            "background_jobs_gc_done",
            marked_failed=result.rowcount or 0,
            ingest_pruned=pruned.rowcount or 0,
        )


def _next_month_partition_bounds(now: datetime) -> tuple[str, str, str]:
    """Returns (partition_name, start_iso_date, end_iso_date) for month N+1
    relative to `now` (UTC)."""
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0, tzinfo=UTC)
    nxt = (first + timedelta(days=32)).replace(day=1)
    end = (nxt + timedelta(days=32)).replace(day=1)
    name = f"sync_logs_y{nxt.year:04d}m{nxt.month:02d}"
    return name, nxt.date().isoformat(), end.date().isoformat()


async def sync_logs_partition_gc(ctx: dict) -> None:
    """Idempotently ensure next month's `sync_logs` partition exists."""
    name, start, end = _next_month_partition_bounds(datetime.now(UTC))
    schema = _settings.database_schema
    async with session_scope() as s:
        await s.execute(
            text(
                f'CREATE TABLE IF NOT EXISTS "{schema}".{name} '
                f'PARTITION OF "{schema}".sync_logs '
                f"FOR VALUES FROM ('{start}') TO ('{end}')"
            )
        )
    logger.info("sync_logs_partition_ensured", name=name, start=start, end=end)


async def historico_manutencao(ctx: dict) -> None:
    """Sistema › Histórico: (1) põe o gatilho `historico_captura` em tabela
    que ainda não tem — criada depois da migration 0331 ou ocupada no deploy
    (roda também ao subir o worker, então tabela nova de um deploy já sai
    coberta); (2) apaga o que passou de 1 ano."""
    from app.db import engine
    from app.historico import banco as historico_banco
    from app.historico.instalar import instalar

    cobertas, _faltando = await instalar(engine, _settings.database_schema)
    async with session_scope() as s:
        eventos, alteracoes = await historico_banco.limpar_antigos(s)
    logger.info(
        "historico_manutencao",
        gatilhos_novos=cobertas,
        eventos_apagados=eventos,
        alteracoes_apagadas=alteracoes,
    )


async def garantias_recalcular_entrega(ctx: dict) -> None:
    """Painel de Garantia Uranyx (07/10/2026), ponto 5: relê a data de entrega
    de cada garantia na Logística. A que estava "Aguardando entrega" ganha os
    prazos; a que teve a entrega corrigida na origem é recalculada — as duas
    com linha no log da garantia (em nome do sistema). Só SELECT na Logística
    e UPDATE nas garantias: nenhuma chamada a marketplace."""
    from app.services import garantia as garantia_svc

    async with session_scope() as s:
        contagem = await garantia_svc.recalcular_todas(s)
    logger.info("garantias_recalcular_entrega", **contagem)


async def garantias_automaticas(ctx: dict) -> None:
    """Garantia automática (28/10/2026): cria a garantia do pedido Uranyx pela
    NF de produto, liga as conversas do pedido (ponteiro) e descarta a do robô
    cujo pedido foi cancelado. Só lê o espelho (Bling, NF, Logística,
    Atendimento) e grava nas tabelas da garantia: nenhuma chamada externa.
    Desligado por `GARANTIA_AUTOMATICA` (config)."""
    if not get_settings().garantia_automatica:
        return
    from app.services import garantia_auto

    async with session_scope() as s:
        r = await garantia_auto.rodar(s)
    logger.info("garantias_automaticas", **r.como_dict())


async def garantias_contato_bling(ctx: dict) -> None:
    """O contato do comprador na aba Dados da garantia (09/11/2026): lê no
    Bling o telefone e o e-mail do cadastro do contato do pedido, UMA vez por
    garantia, até 40 por volta (2 GETs cada, dentro do limite do Bling). Só
    as plataformas cujo contato o Bling tem (hoje, a Amazon)."""
    if not get_settings().garantia_automatica:
        return
    from app.services import garantia_contato

    async with session_scope() as s:
        r = await garantia_contato.preencher(s)
    logger.info("garantias_contato_bling", **r)


async def garantias_conversas_diario(ctx: dict) -> None:
    """Garantia automática: uma vez por dia, liga TODAS as conversas aos
    pedidos das garantias (a volta de 15 min só olha as conversas mexidas nas
    últimas horas). Ponteiro: nada é copiado."""
    if not get_settings().garantia_automatica:
        return
    from app.services import garantia_auto, garantia_pedido, garantia_prazo, garantia_sac

    async with session_scope() as s:
        novas = await garantia_auto.ligar_conversas(s)
        # O SAC do site (06/11/2026): o caso de todo formulário, inclusive o
        # que chegou antes de a garantia existir.
        sac = await garantia_sac.sincronizar_sac(s)
        # O pedido de garantia de todas (a volta de 15 min só olha as mexidas).
        pedidos = await garantia_pedido.marcar_pedidos(s)
        # O prazo do produto em todas e o caso do SAC que terminou sozinho.
        prazos = await garantia_prazo.aplicar_prazos(s)
        encerrados = await garantia_sac.encerrar_terminados(s)
    logger.info(
        "garantias_conversas_diario",
        conversas_ligadas=novas,
        sac_ligados=sac["ligados"],
        sac_novos=sac["casos_novos"],
        pedidos=pedidos,
        prazos=prazos,
        sac_encerrados=encerrados,
    )


async def alerts_cleanup(ctx: dict) -> None:
    """Delete alerts older than 60 days (B10). Carona diária da Ouvidoria:
    rodadas com mais de 30 dias (`ouvidoria_rodadas` cresce centenas de linhas
    por dia com os 7 robôs) e ocorrências FECHADAS há mais de 180 dias — menos
    as `ignorada`, que são a memória de "não cobre mais isto" e, apagadas,
    fariam o robô reabrir a linha. E o registro dos envios do Threema com mais
    de 180 dias (`threema_envio_registro`). O aviso "Escreva a melhoria" do
    Resumo da Tabela de Preços (M-221) fica: sai quando a melhoria é escrita ou
    com a linha, aos 180 dias (`precos_resumo_limpeza`)."""
    cutoff = datetime.now(UTC) - timedelta(days=60)
    async with session_scope() as s:
        result = await s.execute(
            delete(Alert).where(
                Alert.created_at < cutoff,
                Alert.type != AlertType.TABELA_PRECOS_MELHORIA,
            )
        )
        logger.info("alerts_cleanup_done", deleted=result.rowcount or 0)
    try:
        async with session_scope() as s:
            n = await ouvidoria_gc_rodadas(s, dias=30)
        logger.info("ouvidoria_gc_rodadas_done", deleted=n)
    except Exception:  # noqa: BLE001 — limpeza não pode derrubar o tick
        logger.exception("ouvidoria_gc_rodadas_unhandled")
    # Registro dos envios do Threema (tarefa 16): guarda 180 dias.
    try:
        async with session_scope() as s:
            n = await threema_registro.limpar(s)
        logger.info("threema_registro_gc_done", deleted=n)
    except Exception:  # noqa: BLE001 — limpeza não pode derrubar o tick
        logger.exception("threema_registro_gc_unhandled")
    try:
        async with session_scope() as s:
            n = await ouvidoria_gc_ocorrencias(s)
        logger.info("ouvidoria_gc_ocorrencias_done", deleted=n)
    except Exception:  # noqa: BLE001 — limpeza não pode derrubar o tick
        logger.exception("ouvidoria_gc_ocorrencias_unhandled")


async def mega_midias_recontar(ctx: dict) -> None:
    """Madrugada: reconta fotos, vídeos e embalagens de TODAS as pastas de
    produto no MEGA (29/09/2026).

    A contagem só mudava quando alguém subia pelo DaVinci ou apertava
    "Recontar"; quem arrastava arquivo direto no MEGA deixava o número velho
    na tela (e o portal das agências escondia produto que já tinha foto). É
    também aqui que a subpasta "Embalagens" criada à mão ganha link.
    Sem escopo de usuário (é o robô). Sidecar fora do ar: só loga — a tela
    continua com o último número e a data dele.
    """
    from app.services.mega_fotos import MegaError
    from app.services.mega_midias import recontar_todas

    try:
        async with session_scope() as s:
            resumo = await recontar_todas(s)
        logger.info("mega_midias_recontar", **resumo)
    except MegaError as exc:
        logger.warning("mega_midias_recontar_sidecar", erro=exc.message)
    except Exception:  # noqa: BLE001
        logger.exception("mega_midias_recontar_unhandled")


async def mega_previas_aquecer(ctx: dict) -> None:
    """Madrugada, depois da recontagem: deixa prontas as miniaturas e prévias
    de todas as pastas de produto no cache do sidecar (29/09/2026 — "para
    todos precisa ser rápido"). O que já está pronto custa um `mega-ls`; só
    o arquivo novo ou trocado é baixado do MEGA. Desde 29/09 também converte
    os vídeos para o visor do painel (um por vez; ~0,8 s de CPU por MB,
    medido em produção: 15-45 min na 1ª rodada dos 2,9 GB, conforme a carga
    do servidor — depois, só o vídeo novo)."""
    from app.services.mega_fotos import MegaError
    from app.services.mega_midias import aquecer_previas, pastas_de_produto

    try:
        # Sessão curta só para ler as pastas: o aquecimento leva até 2 h e não
        # pode segurar uma transação aberta esse tempo todo.
        async with session_scope() as s:
            pastas = await pastas_de_produto(s)
        resumo = await aquecer_previas(pastas=pastas)
        logger.info("mega_previas_aquecer", **resumo)
    except MegaError as exc:
        logger.warning("mega_previas_aquecer_sidecar", erro=exc.message)
    except Exception:  # noqa: BLE001
        logger.exception("mega_previas_aquecer_unhandled")


async def verificar_margem_snapshot(ctx: dict) -> None:
    """Rebuild COMPLETO do snapshot davinci.verificar_margem (janela 20d) +
    a rodada do Robô da Margem. Desde 25/09/2026 o cron das :15/:45 chama o
    `vigia_margem_tick` direto (é o tick do robô na Ouvidoria); este nome
    fica pro enfileiramento manual (/admin/run-job) e faz a mesma coisa."""
    await vigia_margem_tick(ctx)


async def _rebuild_snapshot_margem() -> None:
    """Rebuild COMPLETO do snapshot davinci.verificar_margem (janela 20d).

    Antes era INSERT incremental (ON CONFLICT DO NOTHING) e nem rodava como
    cron. Virou rebuild_all porque o refresh per-ingest agora PULA os re-syncs
    (order.updated/safety_net/period_sync — ver bling_orders.
    _DEFER_MARGEM_REFRESH_EVENTS): as mudanças de status deles passam a chegar
    ao snapshot só via rebuild_all. O load da página /margem já reconstrói
    (throttle 5min), e este cron cobre os períodos sem ninguém olhando.
    Serializado pelo advisory lock do rebuild_all (sem herd)."""
    from app.services.verificar_margem import rebuild_all

    async with session_scope() as s:
        try:
            n = await rebuild_all(s)
            logger.info("verificar_margem_snapshot_done", rebuilt=n)
        except Exception as e:  # noqa: BLE001
            logger.warning("verificar_margem_snapshot_failed", error=str(e)[:200])


async def margem_reavaliar_reprovados(ctx: dict) -> None:
    """Revisita, de hora em hora, os pedidos que o robô da Margem reprovou e
    que ainda estão em Aguardando Cancelamento (Vinicius, 16/09/2026 — caso
    297400: reprovado com repasse provisório da Shopee, margem final passava
    pela Condição Especial). Rebusca o financeiro do pedido, refresca o
    snapshot e, se a margem oficial agora atende, devolve o pedido ao fluxo
    como o Aprovar faria. Desde 02/12/2026 (o robô não reprova mais: segura e
    pergunta) revisita também os que ele SEGUROU por margem baixa (pino
    'Pendente', sem decisão de pessoa). Detalhes em services/margem_auto_hold."""
    from app.services.margem_auto_hold import reavaliar_reprovados

    async with session_scope() as s:
        try:
            res = await reavaliar_reprovados(s)
            logger.info("margem_reavaliar_reprovados_done", **res)
        except Exception as e:  # noqa: BLE001
            logger.warning("margem_reavaliar_reprovados_failed", error=str(e)[:200])


async def sync_lock_safety_release(ctx: dict) -> None:
    """SSH-parity: terminate backends idle >30min holding our SYNC_NAMESPACE
    advisory lock. Counterpart to SSH's in-memory 30-min safety timeout.

    Scenario this protects against: a sync_all/auto_link script is killed
    mid-flight (SIGKILL, OOM, a stopped TaskStop) — the asyncpg connection
    returns to the pool 'idle' but session-level advisory locks survive,
    blocking every future sync_all with sync_already_running until the
    connection is finally recycled (can be hours).
    """
    async with session_scope() as s:
        killed = await release_stale_sync_locks(s, idle_minutes=30)
        if killed:
            logger.warning("sync_lock_safety_release", killed=killed)
        else:
            logger.debug("sync_lock_safety_release_noop")


async def check_marketplace_shipped_orders(ctx: dict) -> None:
    """Sweeps bling_orders rows stuck in etiqueta-enviada (situacao 21 'Em
    digitação' — canonical; 83965 'Enviado Etiqueta' — legacy) against
    Shopee/ML/Amazon shipment status. When a marketplace reports
    SHIPPED/shipped/Shipped, we bump Bling to situacao=15 ('Em andamento')
    via PATCH, then stamp em_andamento_data locally so the order surfaces
    in /controle-estoque's Pedidos and Envios tabs.

    Bling itself never auto-promotes 21/83965 → 15; carrier scans only update
    state on the marketplace side. This cron closes that gap every 5 min.
    See app.services.marketplace_shipment_check for the full strategy.
    """
    try:
        summary = await run_check_marketplace_shipped_orders()
        if summary.get("shipped_found") or summary.get("errors"):
            logger.info("shipment_check_cron_done", **summary)
        else:
            logger.debug("shipment_check_cron_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("shipment_check_cron_unhandled")


async def ml_agenda_envio_leitura(ctx: dict) -> None:
    """Lê a agenda de envio de todas as contas ML ativas (dono, 30/11/2026):
    "vendido até" e "envie até" de cada dia, por tipo de agência. Mudou = aviso
    no sino. É a ÚNICA leitura no ML (revisão de 30/11): o robô de envio só lê
    a agenda guardada no banco — um ML lento não pesa na varredura de envio.
    Ver services/ml_agenda_envio."""
    from app.services import ml_agenda_envio

    try:
        await ml_agenda_envio.run_ler_agendas()
    except Exception:  # noqa: BLE001
        logger.exception("ml_agenda_envio_leitura_falhou")


async def temu_envio_sweep(ctx: dict) -> None:
    """Pedido Temu vermelho que a transportadora já coletou → 15 no Bling.

    A Temu não tem integração e marca "Enviado" na compra da etiqueta; quem
    prova a saída é o rastreio (Anjun/J&T) lido no 17track a partir do código
    impresso na etiqueta. Ver app.services.temu_rastreio."""
    from app.services import temu_rastreio  # tardio: PyMuPDF + httpx

    try:
        await temu_rastreio.rodada()
    except Exception:  # noqa: BLE001
        logger.exception("temu_envio_sweep_unhandled")


async def aliexpress_envio_sweep(ctx: dict) -> None:
    """Pedido AliExpress vermelho que os Correios já receberam → 15 no Bling.

    Igual à Temu: o AliExpress marca "Enviado" na etiqueta e o Bling vem sem
    rastreio; o código dos Correios (AD…BR) está na etiqueta e o 17track diz
    quando foi postado. Ver app.services.temu_rastreio (ALIEXPRESS)."""
    from app.services import temu_rastreio  # tardio: PyMuPDF + httpx

    try:
        await temu_rastreio.rodada(temu_rastreio.ALIEXPRESS)
    except Exception:  # noqa: BLE001
        logger.exception("aliexpress_envio_sweep_unhandled")


async def nf_auto_enfileirar_tick(ctx: dict) -> None:
    """Sweep do auto-enfileirador de NF (pedidos Shopee/TikTok "Em aberto").

    Confere o estoque antes de tudo (saldo negativo → Aguardando
    Cancelamento) e cria os NfCommand de import_avulsa — a mesma cadeia do
    botão "Enfileirar" do painel Faturamento, sem humano no gatilho.
    Gated pela flag nf_auto_enfileirar (default DESLIGADO); serializado por
    advisory xact lock dentro do service.
    """
    if not get_settings().nf_auto_enfileirar:
        logger.debug("nf_auto_enfileirar_disabled")
        return
    try:
        summary = await run_auto_enfileirar_nf()
        if summary.get("enfileirados") or summary.get("sem_estoque") or summary.get("pulados"):
            logger.info("nf_auto_enfileirar_done", **summary)
        else:
            logger.debug("nf_auto_enfileirar_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("nf_auto_enfileirar_unhandled")


async def prioridade_estoque_tick(ctx: dict) -> None:
    """Troca SKUs de pedidos "Em aberto" pra tag prioritária (desde a M-293,
    02/12/2026: a Prioridade do produto, escolhida no Estoque; antes era a
    coluna da Tabela de Preços → Produtos). Eduardo (2026-08-27): "a tag
    que eu colocar la, o sku com a tag, ja deve trocar". SEM flag: nenhuma
    prioridade = no-op barato (1 SELECT). Serializado por advisory xact lock
    dentro do service; guarda = só troca se o SKU alvo existe no Bling com
    saldo virtual suficiente.
    """
    try:
        summary = await prioridade_estoque_sweep()
        if summary.get("trocados") or summary.get("falhas"):
            logger.info("prioridade_estoque_done", **summary)
        else:
            logger.debug("prioridade_estoque_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("prioridade_estoque_unhandled")
    # Pedido Flex sem peça no local (07/12/2026): logo depois do robô gravar o
    # aviso, desliga o Flex do anúncio na hora e avisa no Threema — uma vez por
    # pedido (services/flex_venda). Sem pedido assim: 1 SELECT.
    try:
        await flex_venda.tratar()
    except Exception:  # noqa: BLE001
        logger.exception("flex_sem_peca_unhandled")


async def prioridade_estoque_estorno_tick(ctx: dict) -> None:
    """2×/hora: manutenção das compensações de estoque dos kits trocados
    pela prioridade — retenta lançamentos que o Bling recusou, estorna os de
    pedidos cancelados/excluídos que nunca saíram e avisa (Threema) os que
    ficaram incertos. No-op barato quando não há nada."""
    try:
        summary = await manutencao_movimentos_sweep()
        if any(summary.values()):
            logger.info("prioridade_estoque_manutencao_done", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("prioridade_estoque_manutencao_unhandled")


async def vigia_estoque_familia_tick(ctx: dict) -> None:
    """Confere se os anúncios estão mesmo publicando o total da família.

    Roda 2x por dia. Mede sempre; só manda mensagem quando existe anúncio
    parado no número antigo há mais de algumas horas E há destinatário
    configurado.
    """
    try:
        summary = await vigia_estoque_familia_sweep()
    except Exception:
        logger.exception("vigia_estoque_familia_unhandled")
        return
    if summary.get("atrasados"):
        logger.warning("vigia_estoque_familia_atrasados", **summary)
    else:
        logger.info("vigia_estoque_familia_ok", **summary)


# ── Flex por anúncio (projeto Flex, etapa 3 — services/flex_motor) ──────


def _minutos_flex() -> set[int]:
    """Minutos do cron do Flex: de `flex_intervalo_min` em `flex_intervalo_min`
    a partir de :12 (fora do bloco pesado de :00/:05/:10). Lido na SUBIDA do
    worker — mudar o intervalo no .env pede reiniciar o worker. Intervalo que
    não divide 60 só encurta a última volta da hora."""
    intervalo = max(1, min(60, int(_settings.flex_intervalo_min or 15)))
    return set(range(12 % intervalo, 60, intervalo))


async def flex_motor_tick(ctx: dict) -> None:
    """Varredura do Flex por anúncio. `flex_modo=desligado` (o padrão) sai na
    hora, sem tocar no banco além da leitura da configuração. Nos outros
    modos o motor decide, lê o estado real e — só em piloto/ativo — desliga
    sozinho e liga o que uma pessoa aprovou. Uma rodada de cada vez (trava
    no banco): se o botão "Sincronizar" estiver rodando, esta sai. O modo
    pode vir da tela (flex_ajuste, 11/11/2026): relê antes de decidir."""
    await flex_config.carregar(forcar=True)
    if flex_config.modo() == flex_config.MODO_DESLIGADO:
        logger.debug("flex_motor_desligado")
        return
    try:
        # Revisão de 07/12/2026: o passe rápido da Shopee (ou o gancho do
        # pedido) segurando a trava fazia a rodada inteira ser PULADA — 15 min
        # sem ligar, sem descoberta e sem conferir as contas. A rodada espera a
        # trava um pouco (o prazo dela conta essa espera).
        resumo = await flex_motor.rodar_motor(
            origem="cron", esperar_trava=flex_motor.ESPERA_TRAVA_RODADA_S
        )
    except Exception:  # noqa: BLE001
        logger.exception("flex_motor_unhandled")
        return
    if resumo.get("ocupado"):
        logger.info("flex_motor_ocupado")


def _minutos_flex_rapida() -> set[int]:
    """Minutos do passe rápido da Shopee (07/12/2026): 5 e 10 min depois de
    cada rodada (com 15 → :02/:07/:17/:22/:32/:37/:47/:52). Com a rodada ainda
    rodando, o passe sai sem fazer nada (trava ocupada). Com intervalo 1 ou 5
    a rodada já ocupa esses minutos e o conjunto sai VAZIO (ver
    `_crons_flex_rapida`)."""
    minutos = _minutos_flex()
    return {(m + d) % 60 for m in minutos for d in (5, 10)} - minutos


# Prazo do job do passe rápido (revisão de 07/12/2026): o passe segura a trava
# do motor; com 300 s, o de :07 que começasse atrasado ainda estaria nela às
# :12. As leituras param em 90 s e as escritas em 150 s (flex_motor).
_FLEX_RAPIDA_TIMEOUT_S = 200


def _crons_flex_rapida() -> list:
    """O cron do passe rápido, só quando sobra minuto para ele. Com
    `minute=set()` o arq procura o próximo horário num laço sem fim — na SUBIDA
    do worker, que travaria inteiro (NF, prioridade, logística, Flex) sem dar
    erro. Com intervalo 1 ou 5 a própria rodada já roda nesses minutos: sem
    passe rápido."""
    minutos = _minutos_flex_rapida()
    if not minutos:
        return []
    return [
        cron(
            flex_rapida_tick,
            minute=minutos,
            run_at_startup=False,
            timeout=_FLEX_RAPIDA_TIMEOUT_S,
        )
    ]


async def flex_rapida_tick(ctx: dict) -> None:
    """Passe rápido da Shopee entre as rodadas do Flex (07/12/2026): relê só os
    anúncios da Shopee que a regra não quer ligados (até 1.000, de 50 em 50) e
    desliga o que estiver ligado — a Entrega Direta ligada por fora (ou a que a
    Shopee demora para mostrar desligada) não espera a rodada seguinte. Só com
    modo e escrita da Shopee que escrevem; nunca liga."""
    await flex_config.carregar(forcar=True)
    if flex_config.modo() == flex_config.MODO_DESLIGADO:
        return
    try:
        resumo = await flex_motor.rodar_motor(origem="rapida", rapida=True)
    except Exception:  # noqa: BLE001
        logger.exception("flex_rapida_unhandled")
        return
    if resumo.get("ocupado"):
        logger.debug("flex_rapida_ocupado")


async def flex_tag_conta_tick(ctx: dict) -> None:
    """M-365: o que o robô do Flex faria em cada conta pela tag de envio dela (só registra, em
    tabelas próprias). `flex_tag_por_conta` desligada (o padrão): sai na hora, sem banco."""
    if flex_config.tag_por_conta() == flex_config.MODO_DESLIGADO:
        return
    try:
        await flex_tag_conta.observar()
    except Exception:  # noqa: BLE001
        logger.exception("flex_tag_conta_unhandled")


# Tentativas dos jobs do Flex que esperam a trava da rodada: devem casar com o
# registro (flex_reavaliar_run usa o max_tries=3 da fila default;
# flex_aprovado_run e flex_motor_run, max_tries=10). Na última, o job sai sem
# erro e deixa para a varredura — em vez do "max retries exceeded" do arq.
_FLEX_REAVALIAR_TENTATIVAS = 3
_FLEX_APROVADO_TENTATIVAS = 10
_FLEX_MOTOR_RUN_TENTATIVAS = 10


async def flex_motor_run(ctx: dict, por: str | None = None) -> dict:
    """Botão "Sincronizar" da tela Flex (POST /api/flex/sincronizar): a mesma
    rodada do cron, agora, com quem pediu na trilha.

    Rodada ocupada (o cron, ou o Atualizar de Produtos segurando a trava até o
    fim do Vincular do ML/Shopee — 17/11/2026): tenta de novo a cada 1 min,
    até 10 vezes, em vez de sair calado — a tela já disse 'enfileirado' e a
    releitura forçada das contas (assinatura/endereço) se perdia. Na última,
    sai sem erro e fica para a varredura."""
    try:
        quem = UUID(por) if por else None
    except ValueError:
        quem = None
    await flex_config.carregar(forcar=True)
    resumo = await flex_motor.rodar_motor(origem="manual", por=quem, reler_contas=True)
    if resumo.get("ocupado"):
        if _tentativa_arq(ctx) >= _FLEX_MOTOR_RUN_TENTATIVAS:
            logger.info("flex_motor_run_fica_para_a_varredura")
            return {**resumo, "fica_para_a_varredura": True}
        raise Retry(defer=60)
    return resumo


def _tentativa_arq(ctx: dict) -> int:
    return int(ctx.get("job_try") or 1) if isinstance(ctx, dict) else 1


async def flex_reavaliar_run(ctx: dict) -> dict:
    """Gancho do pedido Flex: o shipment check acabou de registrar pedido Flex
    novo (services/marketplace_shipment_check._registrar_flex) e o saldo da
    família caiu. Passe BARATO: só banco, sem ler a plataforma, e só DESLIGA
    (pelo último estado lido) o que o novo saldo pede — não espera os 15 min
    da varredura para fechar a torneira. Ligar continua com a varredura +
    aprovação. Se a rodada inteira estiver em andamento, tenta de novo em 1
    min (o saldo dela pode ser de antes do pedido).

    Na última tentativa ainda ocupada (a rodada longa, ou o Atualizar de
    Produtos, que segura a mesma trava no Vincular e na lista do ML/Shopee — 17/11/2026),
    sai sem erro: a rodada seguinte do cron faz o mesmo desligar, com o saldo
    relido."""
    await flex_config.carregar(forcar=True)
    resumo = await flex_motor.rodar_motor(ler=False, so_desligar=True, origem="evento")
    if resumo.get("ocupado"):
        if _tentativa_arq(ctx) >= _FLEX_REAVALIAR_TENTATIVAS:
            logger.info("flex_reavaliar_fica_para_a_varredura")
            return {**resumo, "fica_para_a_varredura": True}
        raise Retry(defer=60)
    return resumo


async def flex_aprovado_run(
    ctx: dict, integration_id: str, external_id: str, por: str | None = None
) -> dict:
    """Aprovação de LIGAR que chegou com a rodada do motor em andamento
    (POST /api/flex/anuncios/…/aprovar): roda o motor só para aquele anúncio
    assim que a rodada soltar a trava — antes ficava para "a próxima rodada",
    atrás da fila inteira de desligar. Ocupado de novo: tenta em 1 min (até
    `max_tries`; esgotado, a varredura liga — a aprovação continua valendo e
    os aprovados são lidos primeiro)."""
    try:
        iid = UUID(integration_id)
        quem = UUID(por) if por else None
    except ValueError:
        return {"motivo": "id inválido"}
    await flex_config.carregar(forcar=True)
    res = await flex_motor.aplicar_aprovado(iid, external_id, por=quem)
    if res.get("ocupado"):
        # Última tentativa: sai sem erro no arq (17/11/2026) — a aprovação
        # continua valendo e a varredura liga.
        if _tentativa_arq(ctx) >= _FLEX_APROVADO_TENTATIVAS:
            logger.info("flex_aprovado_fica_para_a_varredura", external_id=external_id)
            return {**res, "fica_para_a_varredura": True}
        raise Retry(defer=60)
    return res


async def flex_emergencia_run(ctx: dict, emergencia_id: int) -> dict:
    """Botão "Desligar tudo (emergência)": o job que desliga o Flex das
    contas (POST /api/flex/emergencia já tirou as aprovações e criou a
    linha). O andamento fica em `flex_emergencia.resumo` — a tela consulta."""
    await flex_config.carregar(forcar=True)
    return await flex_motor.executar_emergencia(int(emergencia_id))


async def vigia_importacao_tick(ctx: dict) -> None:
    """Vigia de importação (robô da Ouvidoria): pedido PAGO no ML / Shopee /
    TikTok / Amazon que não caiu no Bling → ocorrência + aviso Threema pra
    importar manualmente no canal multi loja (Eduardo, 2026-08-27 — a API
    pública do Bling não expõe essa tela). O modo vem da tela Ouvidoria ›
    Robôs: `desligado` sai sem rodar nem gravar rodada; `silencioso` roda e
    registra sem avisar (decidido dentro do sweep). O botão "Rodar agora"
    não passa por aqui, por isso o gate fica no tick e não no sweep.
    """
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_importacao")
        if modo == "desligado":
            logger.debug("vigia_importacao_desligado")
            return
        summary = await vigia_importacao_sweep()
        if (
            summary.get("novas")
            or summary.get("avisadas")
            or summary.get("contas_falha")
            or summary.get("sumiram")
        ):
            logger.info("vigia_importacao_done", **summary)
        else:
            logger.debug("vigia_importacao_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_importacao_unhandled")


# ─── Ouvidoria: os 6 robôs de 22/09/2026 ───────────────────────────────────
# Todos no molde do `vigia_importacao_tick` acima: gate pelo modo da tela
# (`desligado` sai sem rodar nem gravar rodada; `silencioso` roda e registra
# sem Threema, decidido dentro do sweep), serialização por advisory lock
# dentro do serviço, log em info só quando a rodada mexeu em algo.
#
# O `import` do serviço é TARDIO (dentro do tick) e tolera ausência: o worker
# tem que subir mesmo se um dos módulos não veio no deploy — sem isso um robô
# faltando derrubaria o import do worker e com ele TODOS os crons da casa.


async def vigia_credenciais_tick(ctx: dict) -> None:
    """Vigia de credenciais (robô da Ouvidoria): conta de marketplace/Bling
    que perdeu o acesso à API (token vencido, chave do app expirada, 403 de
    escopo) → ocorrência `conta:<id>`, e autorização perto de vencer →
    `vence:<id>`. Enquanto uma conta está sem acesso, NENHUM robô da casa
    enxerga aquela loja — por isso é o primeiro da hora.
    """
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_credenciais")
        if modo == "desligado":
            logger.debug("vigia_credenciais_desligado")
            return
        try:
            from app.services.vigia_credenciais import vigia_credenciais_sweep
        except ImportError:
            logger.warning("vigia_credenciais_sem_servico")
            return
        summary = await vigia_credenciais_sweep() or {}
        if any(summary.get(k) for k in ("novas", "sumiram", "sem_acesso", "vencendo", "avisadas")):
            logger.info("vigia_credenciais_done", **summary)
        else:
            logger.debug("vigia_credenciais_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_credenciais_unhandled")


async def vigia_ingest_bling_tick(ctx: dict) -> None:
    """Pedido do Bling que não entra (robô da Ouvidoria): webhook de pedido
    que falhou em TODAS as tentativas (3 do arq + as do sweep de 5 min) e cujo
    pedido continua fora de `bling_orders` — ninguém o vê na Margem, na NF nem
    na Logística. Fecha sozinho quando o pedido entra.
    """
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_ingest_bling")
        if modo == "desligado":
            logger.debug("vigia_ingest_bling_desligado")
            return
        try:
            from app.services.vigia_ingest_bling import vigia_ingest_bling_sweep
        except ImportError:
            logger.warning("vigia_ingest_bling_sem_servico")
            return
        summary = await vigia_ingest_bling_sweep() or {}
        if any(summary.get(k) for k in ("novas", "sumiram", "esgotados", "avisadas")):
            logger.info("vigia_ingest_bling_done", **summary)
        else:
            logger.debug("vigia_ingest_bling_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_ingest_bling_unhandled")


async def vigia_correios_tick(ctx: dict) -> None:
    """Ocorrência grave nos Correios (robô da Ouvidoria): apreensão fiscal,
    extravio, roubo, avaria ou devolução ao remetente que o rastreio da
    Logística já leu, 17track sem saldo e rastreio recusado. Só banco e Redis
    (o robô não fala com o 17track), 2 min depois do sync de rastreio.
    """
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_correios")
        if modo == "desligado":
            logger.debug("vigia_correios_desligado")
            return
        try:
            from app.services.vigia_correios import vigia_correios_sweep
        except ImportError:
            logger.warning("vigia_correios_sem_servico")
            return
        summary = await vigia_correios_sweep() or {}
        if any(summary.get(k) for k in ("novas", "sumiram", "sem_saldo", "quarentena", "avisadas")):
            logger.info("vigia_correios_done", **summary)
        else:
            logger.debug("vigia_correios_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_correios_unhandled")


async def vigia_marketing_comandos_tick(ctx: dict) -> None:
    """Comandos de Ads não aplicados (robô da Ouvidoria): pausar/retomar,
    orçamento ou Oferta Relâmpago que o executor do Mac não aplicou (falhou,
    ficou pendente ou travou em `claimed`) e executor sem sinal — enquanto
    isso a agenda da Shopee simplesmente não acontece.
    """
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_marketing_comandos")
        if modo == "desligado":
            logger.debug("vigia_marketing_comandos_desligado")
            return
        try:
            from app.services.vigia_marketing_comandos import (
                vigia_marketing_comandos_sweep,
            )
        except ImportError:
            logger.warning("vigia_marketing_comandos_sem_servico")
            return
        summary = await vigia_marketing_comandos_sweep() or {}
        if any(
            summary.get(k)
            for k in (
                "novas",
                "sumiram",
                "comandos_falhos",
                "agendas_falhas",
                "comandos_presos",
                "avisadas",
            )
        ):
            logger.info("vigia_marketing_comandos_done", **summary)
        else:
            logger.debug("vigia_marketing_comandos_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_marketing_comandos_unhandled")


async def vigia_robo_melhorenvio_tick(ctx: dict) -> None:
    """Vigia Robô Melhor Envio (robô da Ouvidoria): o executor do Mac Santiago
    que faz o "Suspender entrega" sem sinal, AdsPower fechado, suspensão parada
    na fila ou que falhou com o pacote ainda a caminho."""
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_robo_melhorenvio")
        if modo == "desligado":
            logger.debug("vigia_robo_melhorenvio_desligado")
            return
        try:
            from app.services.vigia_robo_melhorenvio import (
                vigia_robo_melhorenvio_sweep,
            )
        except ImportError:
            logger.warning("vigia_robo_melhorenvio_sem_servico")
            return
        summary = await vigia_robo_melhorenvio_sweep() or {}
        if any(
            summary.get(k)
            for k in (
                "novas",
                "sumiram",
                "suspensoes_pendentes",
                "suspensoes_presas",
                "suspensoes_falhas",
                "avisadas",
            )
        ):
            logger.info("vigia_robo_melhorenvio_done", **summary)
        else:
            logger.debug("vigia_robo_melhorenvio_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_robo_melhorenvio_unhandled")


async def vigia_robo_leitura_tick(ctx: dict) -> None:
    """Vigia Robô Leitura de Chamados (robô da Ouvidoria): o executor do Mac
    Santiago que lê o "Histórico da Solicitação" da Shopee sem sinal, ou
    devolução da fila dele que ficou sem leitura."""
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_robo_leitura")
        if modo == "desligado":
            logger.debug("vigia_robo_leitura_desligado")
            return
        from app.services.vigia_robo_leitura import vigia_robo_leitura_sweep

        summary = await vigia_robo_leitura_sweep() or {}
        if any(summary.get(k) for k in ("novas", "sumiram", "casos_sem_leitura", "avisadas")):
            logger.info("vigia_robo_leitura_done", **summary)
        else:
            logger.debug("vigia_robo_leitura_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_robo_leitura_unhandled")


async def vigia_etiquetas_tick(ctx: dict) -> None:
    """Vigia de Etiquetas (robô da Ouvidoria): pedido Em aberto sem etiqueta
    depois do Horário Etiqueta da loja + 1h30 (contínuo: 1h30 depois que
    caiu)."""
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_etiquetas")
        if modo == "desligado":
            logger.debug("vigia_etiquetas_desligado")
            return
        from app.services.vigia_etiquetas import vigia_etiquetas_sweep

        summary = await vigia_etiquetas_sweep() or {}
        if any(summary.get(k) for k in ("novas", "sumiram", "avisadas")):
            logger.info("vigia_etiquetas_done", **summary)
        else:
            logger.debug("vigia_etiquetas_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_etiquetas_unhandled")


# --- Conciliação (14/10/2026) ---------------------------------------------
# Uma rodada por dia, de madrugada, por loja ligada em `conciliacao_lojas`:
# extrato de ontem do Mercado Pago (pede 06:00, lê quando fica pronto, até
# 08:50) e cobranças novas da fatura do ML (06:12). Cada leitura recalcula os
# pedidos ao terminar. Trava por loja em `conciliacao_jobs.sincronizar_loja`.
async def _pool_conciliacao(ctx: dict):
    pool = ctx.get("redis") if isinstance(ctx, dict) else None
    if pool is None:
        from app.worker_pool import get_arq_pool

        pool = await get_arq_pool()
    return pool


async def conciliacao_fatura_tick(ctx: dict) -> None:
    """06:12 BRT: um job por loja do ML, em fila de 4 min (limite da fatura)."""
    try:
        from app.services.conciliacao_jobs import enfileirar_rodadas

        await enfileirar_rodadas(
            await _pool_conciliacao(ctx),
            fatura=True,
            extrato=False,
            recalculo=True,
            tag="fatura",
            intervalo_ml_min=4.0,
            so_plataformas=("ml",),
        )
    except Exception:
        logger.exception("conciliacao_fatura_tick_unhandled")


async def conciliacao_extrato_tick(ctx: dict) -> None:
    """06:00–08:50 BRT a cada 10 min: um job por loja. ML repete (o relatório do
    Mercado Pago pode ainda não estar pronto); as outras só uma vez por dia."""
    try:
        from app.services.conciliacao_jobs import enfileirar_rodadas

        await enfileirar_rodadas(
            await _pool_conciliacao(ctx),
            fatura=False,
            extrato=True,
            recalculo=True,
            tag="extrato",
            intervalo_ml_min=1.0,
            so_nao_lidas_hoje=True,
        )
    except Exception:
        logger.exception("conciliacao_extrato_tick_unhandled")


# Fatura pulada pela trava da loja: tenta de novo em 3 min, no máximo 3 tentativas no
# total (= `WorkerSettings.max_tries`; na 3ª, se ainda travada, desiste com aviso).
_CONCILIACAO_FATURA_TENTATIVAS = 3
_CONCILIACAO_FATURA_RETENTA_MIN = 3


async def conciliacao_sincronizar_loja(
    ctx: dict,
    integration_id: str,
    fatura: bool = True,
    extrato: bool = True,
    recalculo: bool = True,
) -> dict:
    """Uma rodada da loja (botão "sincronizar agora", ticks da madrugada e carga
    inicial): fatura e/ou extrato + recálculo, com trava por loja."""
    from uuid import UUID as _UUID

    from app.services.conciliacao_jobs import sincronizar_loja

    r = await sincronizar_loja(
        _UUID(integration_id), fatura=fatura, extrato=extrato, recalculo=recalculo
    )
    if fatura and r.get("skipped") == "rodada_em_andamento":
        # 16/10 (revisão): a fatura (1×/dia, 06:12) usa a mesma trava por loja do extrato
        # (06:00–08:50 a cada 10 min); quando as duas caíam no mesmo minuto (lojas ML de
        # índice 6 e 16) a fatura era pulada e só voltava no dia seguinte. Tenta de novo
        # em alguns minutos, até `_CONCILIACAO_FATURA_TENTATIVAS` vezes. Só extrato não
        # retenta: o tick repete sozinho a cada 10 min.
        tentativa = int(ctx.get("job_try") or 1) if isinstance(ctx, dict) else 1
        if tentativa < _CONCILIACAO_FATURA_TENTATIVAS:
            logger.info(
                "conciliacao_fatura_retenta",
                integration_id=integration_id,
                tentativa=tentativa,
                em_minutos=_CONCILIACAO_FATURA_RETENTA_MIN,
            )
            raise Retry(defer=timedelta(minutes=_CONCILIACAO_FATURA_RETENTA_MIN))
        logger.warning(
            "conciliacao_fatura_pulada",
            integration_id=integration_id,
            tentativas=tentativa,
            motivo="rodada_em_andamento",
        )
    logger.info("conciliacao_sincronizar_loja_done", loja=r.get("loja"), skipped=r.get("skipped"))
    return {k: v for k, v in r.items() if k != "fatura"}


async def conciliacao_amazon_csv_tick(ctx: dict) -> None:
    """06:00 BRT (16/10): uma tarefa `amazon_transacoes_csv` por loja Amazon por
    arquivo (KFA); o executor do Mac mini baixa o CSV pelo AdsPower e envia."""
    try:
        from app.services.conciliacao_amazon_csv import enfileirar_busca_csv_todas

        async with session_scope() as s:
            novas = await enfileirar_busca_csv_todas(s)
        logger.info("conciliacao_amazon_csv_tick_done", lojas=novas)
    except Exception as e:  # noqa: BLE001
        logger.warning("conciliacao_amazon_csv_tick_falhou", err=str(e)[:300])
    # Temu (17/11): mesma hora, mesma fila do mini — uma tarefa `temu_extrato` por loja
    # da Temu; o executor lê Finanças › Pagamentos na tela e envia a leitura.
    try:
        from app.services.conciliacao_temu import enfileirar_leitura_todas

        async with session_scope() as s:
            novas = await enfileirar_leitura_todas(s)
        logger.info("conciliacao_temu_tick_done", lojas=novas)
    except Exception as e:  # noqa: BLE001
        logger.warning("conciliacao_temu_tick_falhou", err=str(e)[:300])


async def denuncia_relatorio_threema_tick(ctx: dict) -> None:
    """Relatório da Denúncia (Ouvidoria › Robôs, 12/11/2026): de hora em hora em :10, manda
    no Threema o relatório de ontem a partir das 7h, uma vez por dia (carimbo no dia).
    Nasce desligado; desligado/silencioso não manda (o relatório continua sendo fechado
    pelo `denuncia_relatorio_fechar`)."""
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "denuncia_relatorio_threema")
        if modo == "desligado":
            logger.debug("denuncia_relatorio_threema_desligado")
            return
        from app.services.denuncia_relatorio_threema import denuncia_relatorio_threema_sweep

        r = await denuncia_relatorio_threema_sweep() or {}
        if r.get("enviado"):
            logger.info("denuncia_relatorio_threema_enviado", **r)
    except Exception:  # noqa: BLE001 — o tick nunca derruba o worker
        logger.exception("denuncia_relatorio_threema_tick_falhou")


async def robo_juridico_tick(ctx: dict) -> None:
    """Robô Jurídico (Ouvidoria, 12/11/2026): 07:30 BRT confere a atualização das 06:00 dos
    processos (pedido ao Mac mini, Diário, Jusbrasil) e avisa o que falhou.
    `desligado`: não roda."""
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "robo_juridico")
        if modo == "desligado":
            logger.debug("robo_juridico_desligado")
            return
        from app.services.robo_juridico import robo_juridico_sweep

        summary = await robo_juridico_sweep() or {}
        logger.info("robo_juridico_done", **summary)
    except Exception:  # noqa: BLE001 — o tick nunca derruba o worker
        logger.exception("robo_juridico_tick_falhou")


async def chamado_frete_ml_tick(ctx: dict) -> None:
    """Chamado de frete do ML (Ouvidoria, 17/11/2026): de hora em hora cria o chamado da
    diferença de frete do ML lançada no Reembolso (a IA de Chamado abre a consulta) e
    avisa a consulta que não abriu. `desligado`: não roda — nem cria chamado."""
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo_efetivo(s, "chamado_frete_ml")
        if modo == "desligado":
            logger.debug("chamado_frete_ml_desligado")
            return
        from app.services.chamado_frete_ml import chamado_frete_ml_sweep

        summary = await chamado_frete_ml_sweep() or {}
        if any(summary.get(k) for k in ("criados", "erros", "novas", "sumiram", "avisadas")):
            logger.info("chamado_frete_ml_done", **summary)
        else:
            logger.debug("chamado_frete_ml_noop", **summary)
    except Exception:  # noqa: BLE001 — o tick nunca derruba o worker
        logger.exception("chamado_frete_ml_tick_falhou")


async def vigia_conciliacao_tick(ctx: dict) -> None:
    """Vigia de Conciliação (Ouvidoria): 07:00 BRT, a lista "Onde agir hoje" do
    painel vira ocorrências + um Threema. `desligado` no painel: não roda."""
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_conciliacao")
        if modo == "desligado":
            logger.debug("vigia_conciliacao_desligado")
            return
        from app.services.vigia_conciliacao import vigia_conciliacao_sweep

        summary = await vigia_conciliacao_sweep() or {}
        logger.info("vigia_conciliacao_done", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_conciliacao_unhandled")


async def juridico_pedido_tick(ctx: dict) -> None:
    """Jurídico, 06:00 BRT (Vinicius 11/11: "chegar e ver tudo pronto"): pede ao Mac mini a
    leitura do dia — o Diário (CNJ) e o Jusbrasil pelo perfil 50 — dos processos com nº. Quem
    lê é o mini (o Diário dá 403 ao servidor, fora do Brasil); aqui só nasce o pedido."""
    try:
        from app.services.juridico_diario import pedir_leitura

        async with session_scope() as s:
            ped, motivo = await pedir_leitura(s, "cron")
            await s.commit()
        logger.info("juridico_pedido_tick", pedido=ped.id if ped else None, motivo=motivo)
    except Exception:  # noqa: BLE001
        logger.exception("juridico_pedido_tick_falhou")


async def vigia_nota_cheia_tick(ctx: dict) -> None:
    """Vigia de Nota Cheia (robô da Ouvidoria): pedido enviado sem a NF
    produto (nota cheia) no painel Notas fiscais — uma ocorrência por dia de
    envio, cobrada às 07:00 do dia seguinte."""
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_nota_cheia")
        if modo == "desligado":
            logger.debug("vigia_nota_cheia_desligado")
            return
        from app.services.vigia_nota_cheia import vigia_nota_cheia_sweep

        summary = await vigia_nota_cheia_sweep() or {}
        if any(summary.get(k) for k in ("novas", "sumiram", "avisadas")):
            logger.info("vigia_nota_cheia_done", **summary)
        else:
            logger.debug("vigia_nota_cheia_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_nota_cheia_unhandled")


async def vigia_flex_tick(ctx: dict) -> None:
    """Vigia do Flex (robô da Ouvidoria, 12/11/2026): anúncio com Flex/Entrega
    Direta ligado sem peça que o robô do Flex NÃO consegue desligar (promoção,
    GTIN, erro da plataforma) e lista de anúncios da Shopee parada — avisa o
    Cairo no Threema o que precisa de uma pessoa."""
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_flex")
        if modo == "desligado":
            logger.debug("vigia_flex_desligado")
            return
        from app.services.vigia_flex import vigia_flex_sweep

        summary = await vigia_flex_sweep() or {}
        if any(summary.get(k) for k in ("novas", "sumiram", "avisadas")):
            logger.info("vigia_flex_done", **summary)
        else:
            logger.debug("vigia_flex_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_flex_unhandled")


async def shopee_anuncios_import_tick(ctx: dict) -> None:
    """Lista de anúncios da Shopee (todas as lojas) a cada 1h30 — o robô do
    Flex só confere anúncio que o DaVinci conhece (Vinicius, 12/11/2026). Só a
    lista; vínculo continua com a varredura das 10h."""
    try:
        from app.services.listings_import import importar_anuncios_shopee_sweep

        summary = await importar_anuncios_shopee_sweep() or {}
        logger.info("shopee_anuncios_import_done", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("shopee_anuncios_import_unhandled")


async def vigia_margem_tick(ctx: dict) -> None:
    """Robô da Margem (Ouvidoria), :15/:45 — desde 25/09/2026 o robô que age
    e o fiscal são um só: `vigia_margem_sweep` reconstrói o snapshot, o robô
    segura/reprova (`margem_auto_hold.run`) e o fiscal confere e grava a
    rodada (o que o robô fez + o que ficou pendente).

    `desligado` no painel: o robô não age nem confere, mas o snapshot é o
    dado da aba Margem — as pessoas aprovam e reprovam por ele com o robô
    desligado —, então o rebuild roda igual, sem rodada na Ouvidoria."""
    try:
        async with session_scope() as s:
            modo = await ouvidoria_modo(s, "vigia_margem")
        if modo == "desligado":
            await _rebuild_snapshot_margem()
            logger.debug("vigia_margem_desligado")
            return
        try:
            from app.services.vigia_margem import vigia_margem_sweep
        except ImportError:
            logger.warning("vigia_margem_sem_servico")
            return
        summary = await vigia_margem_sweep() or {}
        if any(
            summary.get(k)
            for k in (
                "novas",
                "sumiram",
                "segurados_novos",
                "margem_alta_novas",
                "falhas_abertas",
                "avisadas",
                "reprovou",
                "segurou",
                "liberou",
                "robo_falhou",
            )
        ):
            logger.info("vigia_margem_done", **summary)
        else:
            logger.debug("vigia_margem_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("vigia_margem_unhandled")


async def nf_recuperar_tick(ctx: dict) -> None:
    """Recuperador de NF: retry de comando failed (teto 3), destrava de lease
    expirado e re-encadeamento de pedidos 'processando' órfãos (varredura
    anti-esquecimento). Mesma flag nf_auto_enfileirar (default DESLIGADO);
    serializado por advisory xact lock próprio dentro do service.
    """
    if not get_settings().nf_auto_enfileirar:
        logger.debug("nf_recuperar_disabled")
        return
    try:
        summary = await run_recuperar_nf()
        if any(
            summary.get(k)
            for k in (
                "retry",
                "esgotados",
                "destravados",
                "orfaos_faturamento",
                "orfaos_etiqueta",
            )
        ):
            logger.info("nf_recuperar_done", **summary)
        else:
            logger.debug("nf_recuperar_noop", **summary)
    except Exception:  # noqa: BLE001
        logger.exception("nf_recuperar_unhandled")


async def failed_jobs_alert_scan(ctx: dict) -> None:
    """Emit `sync_failure` alert per BackgroundJob that finished failed in
    the last 10 minutes. Dedupe key per job id keeps it idempotent across
    runs. M-20 (23/11/2026): só o alerta no sino (o Telegram saiu)."""
    cutoff = datetime.now(UTC) - timedelta(minutes=10)
    async with session_scope() as s:
        rows = (
            (
                await s.execute(
                    select(BackgroundJob).where(
                        BackgroundJob.status == BackgroundJobStatus.FAILED,
                        BackgroundJob.finished_at.is_not(None),
                        BackgroundJob.finished_at >= cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        emitted = 0
        for job in rows:
            dedupe = f"sync_failure:job:{job.id}"
            title = f"Sync falhou: {job.type.value}"
            err = job.error or "unknown"
            payload = job.payload or {}
            trigger = payload.get("trigger") or payload.get("event") or job.type.value
            msg = (
                f"Job {job.type.value} terminou em failed após retries. "
                f"Trigger: {trigger}. Erro: {err}."
            )
            # M-19 (23/11/2026): sync que falhou sem anúncio = aviso de ADM.
            a = await emit_alert(
                s,
                user_id=job.created_by,
                escopo=ESCOPO_ADM,
                type=AlertType.SYNC_FAILURE,
                severity=AlertSeverity.ERROR,
                title=title,
                message=msg,
                payload={
                    "job_id": str(job.id),
                    "job_type": job.type.value,
                    "error": err,
                    "trigger": trigger,
                    "delivery_id": payload.get("delivery_id"),
                    "product_id": payload.get("product_id"),
                },
                dedupe_key=dedupe,
            )
            if a is None:
                continue
            emitted += 1
        logger.info("failed_jobs_alert_scan_done", scanned=len(rows), emitted=emitted)


WEBHOOK_SIG_FAIL_ALERT_THRESHOLD = 10


async def webhook_signature_alert_scan(ctx: dict) -> None:
    """Falha de assinatura de webhook acumulando = um caminho de entrada
    quebrado em silêncio. Três origens, cada uma no seu contador do Redis:

      - Bling (`webhook:bling:*`): o estoque inline (o de sempre);
      - Instagram/Facebook (`webhook:meta:*`, 27/10/2026 — ninguém lia): o
        Direct e os comentários; aviso (o contador é envenenável por curl,
        então é "confira", não "quebrou");
      - Zap (`webhook:meta_wa:*`, Onda 4 — docs/zap/desenho.md §5.1): POR APP
        e por PROPORÇÃO (falhas E nenhum evento válido do app na hora), o
        mesmo alarme do cron `atendimento_zap_saude`, com a mesma chave de
        dedupe (nunca em dobro). Sem a chave da leitura de propósito: a
        assinatura errada importa ANTES de ligar a leitura (o ensaio da 4b).

    Uma origem que falha não derruba as outras.
    """
    for origem, varredura in (
        ("bling", _assinatura_bling),
        ("meta", _assinatura_instagram),
        ("meta_wa", _assinatura_zap),
    ):
        try:
            await varredura()
        except Exception as e:  # noqa: BLE001 — o alarme é acessório
            logger.warning("webhook_sig_alert_falhou", origem=origem, err=type(e).__name__)


async def _assinatura_instagram() -> None:
    """O contador do webhook do Instagram/Facebook (`routers/webhooks.py`)."""
    from app.routers.webhooks import META_SIG_FAIL_KEY

    count = int(await redis.get(META_SIG_FAIL_KEY) or 0)
    if count < WEBHOOK_SIG_FAIL_ALERT_THRESHOLD:
        return
    hour_bucket = datetime.now(UTC).strftime("%Y%m%d%H")
    async with session_scope() as s:
        # M-19 (23/11/2026): UM alerta ADM, que todo administrador vê (antes,
        # uma cópia por administrador ativo).
        await emit_alert(
            s,
            type=AlertType.GENERIC,
            severity=AlertSeverity.WARNING,
            title="Webhook do Instagram/Facebook: assinatura inválida",
            message=(
                f"{count} avisos do Instagram/Facebook recusados por assinatura na última "
                "hora. Se o Direct ou os comentários pararam de chegar, confira a chave "
                "secreta do app da Meta no servidor."
            ),
            payload={"sig_fail_count": count, "hour_bucket": hour_bucket},
            dedupe_key=f"webhook_meta_sig_fail:{hour_bucket}",
            escopo=ESCOPO_ADM,
        )


async def _assinatura_zap() -> None:
    """O Zap: por app e por proporção (`zap_saude.alarme_assinatura`)."""
    from app.services.atendimento import zap_saude as _zap_saude

    async with session_scope() as s:
        alertas = await _zap_saude.alarme_assinatura(s)
        if alertas:
            await _zap_saude.avisar(s, alertas)


async def _assinatura_bling() -> None:
    """If webhook signature failures pile up, the inline stock-update path is
    silently broken (wrong header alias, rotated secret, etc). Read the
    rolling 1h Redis counter populated by the webhook router; alert (no sino;
    M-20: sem Telegram) once per hour while the counter stays elevated."""
    import json as _json

    try:
        raw = await redis.get("webhook:bling:sig_fail_count")
        snap_raw = await redis.get("webhook:bling:sig_fail_last")
    except Exception as e:  # noqa: BLE001
        logger.warning("webhook_sig_alert_redis_failed", err=str(e))
        return
    count = int(raw) if raw else 0
    if count < WEBHOOK_SIG_FAIL_ALERT_THRESHOLD:
        return

    snap: dict = {}
    if snap_raw:
        try:
            snap = _json.loads(snap_raw) or {}
        except Exception:  # noqa: BLE001
            snap = {}

    async with session_scope() as s:
        from app.models import Integration as _Integ

        owner = (
            await s.execute(
                select(_Integ.user_id).where(_Integ.platform == IntegrationPlatform.BLING).limit(1)
            )
        ).scalar_one_or_none()
        if owner is None:
            return
        hour_bucket = datetime.now(UTC).strftime("%Y%m%d%H")
        msg = (
            f"{count} webhooks Bling rejeitados por assinatura na última hora. "
            f"Estoque pode estar desatualizado. Conferir BLING_WEBHOOK_SECRET e header alias."
        )
        diag_lines: list[str] = []
        if snap:
            diag_lines.append(f"reason: {snap.get('reason', '?')}")
            diag_lines.append(f"secret_len: {snap.get('secret_len', '?')}")
            diag_lines.append(f"body_len: {snap.get('body_len', '?')}")
            if snap.get("received_prefix") or snap.get("expected_prefix"):
                diag_lines.append(
                    f"hmac: recv={snap.get('received_prefix', '?')} "
                    f"vs exp={snap.get('expected_prefix', '?')}"
                )
            bh = snap.get("bling_headers") or {}
            if isinstance(bh, dict) and bh:
                diag_lines.append("headers: " + ", ".join(sorted(bh.keys())))
            else:
                diag_lines.append("headers: (none x-bling-*)")
        # M-19 (23/11/2026): aviso de ADM (todo administrador vê). M-20: o
        # diagnóstico da última falha vai na mensagem (antes só no Telegram).
        await emit_alert(
            s,
            user_id=owner,
            escopo=ESCOPO_ADM,
            type=AlertType.GENERIC,
            severity=AlertSeverity.ERROR,
            title="Webhook Bling: assinatura inválida",
            message=(
                f"{msg}\n\nDiagnóstico da última falha:\n" + "\n".join(diag_lines)
                if diag_lines
                else msg
            ),
            payload={"sig_fail_count": count, "hour_bucket": hour_bucket},
            dedupe_key=f"webhook_bling_sig_fail:{hour_bucket}",
        )


async def low_stock_polling(ctx: dict) -> None:
    """Emit one alert per product whose `stock < min_stock` (min_stock>0).
    Dedupe key collapses repeats inside the same UTC day."""
    today = datetime.now(UTC).date().isoformat()
    async with session_scope() as s:
        rows = (
            (
                await s.execute(
                    select(Product).where(
                        Product.min_stock > 0,
                        Product.stock < Product.min_stock,
                    )
                )
            )
            .scalars()
            .all()
        )
        emitted = 0
        for p in rows:
            # M-19 (23/11/2026): estoque baixo é aviso de ADM (o produto é de
            # todas as lojas). M-20: sem Telegram.
            a = await emit_alert(
                s,
                user_id=p.user_id,
                escopo=ESCOPO_ADM,
                type=AlertType.LOW_STOCK,
                severity=AlertSeverity.WARNING,
                title=f"Estoque baixo: {p.sku}",
                message=(f"{p.name} — estoque {p.stock} abaixo do mínimo {p.min_stock}."),
                payload={
                    "product_id": str(p.id),
                    "sku": p.sku,
                    "stock": p.stock,
                    "min_stock": p.min_stock,
                },
                dedupe_key=f"low_stock:{p.id}:{today}",
            )
            if a is not None:
                emitted += 1
        logger.info("low_stock_polling_done", scanned=len(rows), emitted=emitted)


async def faturas_vencimento_scan(ctx: dict) -> None:
    """Avisa 1 dia antes do vencimento de cada conta a PAGAR (Financeiro › Contas › Pagar; até a
    M-727, as faturas da Contas a pagar). Também pega o próprio dia do vencimento como rede de
    segurança, caso o aviso da véspera tenha sido perdido. Alerta só na tela.

    O dedupe_key inclui o vencimento (não a data de hoje): garante um único aviso por conta e
    vencimento; mudar a data gera o próximo aviso. As contas copiadas das faturas guardam o MESMO
    id (scripts/financeiro_carga.py), então quem já foi avisado não é avisado de novo. Um alerta
    ADM por conta, que todo administrador vê (M-19).

    M-788 (Prévia 145, 11/12/2026): também um alerta ADM por INSUMO (Cadastros › Marketing ›
    Insumos) que vence hoje ou amanhã, com a chave própria "insumo_venc:<id>:<vencimento>" (nunca
    a "fatura_venc:", que a lista troca pelo texto da Pagar), o título "Insumo vencendo: <Nome> ·
    <Tipo> · dd/mm/aaaa" e o Tipo "Insumo" no sino. Sem conta a pagar no período, os insumos
    continuam sendo avisados (e vice-versa). Os insumos vão numa transação própria, depois das
    contas: se a parte deles falhar, os avisos da Pagar já ficaram gravados. A conta que virou
    insumo (M-790, o mesmo id) e já foi avisada como conta para o mesmo vencimento não é avisada de
    novo como insumo.

    M-973 (Prévia 172, 16/12/2026): a Pagar foi liberada para os grupos; quem não é administrador e
    tem a caixinha Pagar `view` recebe também o aviso de cada conta, como alerta PESSOAL (o sino de
    quem não é administrador nunca mostra os ADM). Mesma chave do ADM, uma por pessoa (o índice
    único do pessoal é por pessoa e chave): a lista troca o texto pelo da Pagar do mesmo jeito, e
    cada um marca o seu lido. Quem ganha a caixinha depois recebe os avisos da próxima volta."""
    today = datetime.now(UTC).date()
    tomorrow = today + timedelta(days=1)
    emitted = 0
    async with session_scope() as s:
        quem_ve = list(
            (await s.execute(select(User.id).where(contas_acesso.pessoas_com_a_pagar())))
            .scalars()
            .all()
        )
        contas = (
            await s.execute(
                select(FinanceiroConta.id, FinanceiroConta.vencimento).where(
                    FinanceiroConta.tipo == "pagar",
                    FinanceiroConta.pago_em.is_(None),
                    FinanceiroConta.vencimento >= today,
                    FinanceiroConta.vencimento <= tomorrow,
                )
            )
        ).all()
        for conta_id, venc in contas:
            a = await emit_alert(
                s,
                type=AlertType.GENERIC,
                severity=AlertSeverity.WARNING,
                title=TITULO_VENCIMENTO,
                message=MENSAGEM_VENCIMENTO,
                payload={},
                dedupe_key=f"{PREFIXO_VENCIMENTO}{conta_id}:{venc.isoformat()}",
                escopo=ESCOPO_ADM,
            )
            if a is not None:
                emitted += 1
            for pessoa in quem_ve:
                a = await emit_alert(
                    s,
                    type=AlertType.GENERIC,
                    severity=AlertSeverity.WARNING,
                    title=TITULO_VENCIMENTO,
                    message=MENSAGEM_VENCIMENTO,
                    payload={},
                    dedupe_key=f"{PREFIXO_VENCIMENTO}{conta_id}:{venc.isoformat()}",
                    escopo=ESCOPO_PESSOAL,
                    user_id=pessoa,
                )
                if a is not None:
                    emitted += 1
    insumos: list = []
    emitidos_insumos = 0
    try:
        async with session_scope() as s:
            insumos = (
                await s.execute(
                    select(
                        MarketingInsumo.id,
                        MarketingInsumo.nome,
                        MarketingInsumo.vencimento,
                        MarketingTipo.nome,
                    )
                    .join(MarketingTipo, MarketingTipo.id == MarketingInsumo.tipo_id)
                    .where(
                        MarketingInsumo.vencimento >= today,
                        MarketingInsumo.vencimento <= tomorrow,
                    )
                )
            ).all()
            chave_conta = {i: f"{PREFIXO_VENCIMENTO}{i}:{v.isoformat()}" for i, _, v, _ in insumos}
            ja_avisados = (
                set(
                    (
                        await s.scalars(
                            select(Alert.dedupe_key).where(
                                Alert.dedupe_key.in_(list(chave_conta.values()))
                            )
                        )
                    ).all()
                )
                if insumos
                else set()
            )
            for insumo_id, nome, venc, tipo in insumos:
                if chave_conta[insumo_id] in ja_avisados:
                    continue
                a = await emit_alert(
                    s,
                    type=AlertType.GENERIC,
                    severity=AlertSeverity.WARNING,
                    title=titulo_insumo(nome, tipo, venc),
                    message=MENSAGEM_INSUMO,
                    payload={},
                    dedupe_key=f"{PREFIXO_INSUMO}{insumo_id}:{venc.isoformat()}",
                    escopo=ESCOPO_ADM,
                )
                if a is not None:
                    emitidos_insumos += 1
    except Exception:  # noqa: BLE001 — os avisos da Pagar já foram gravados acima
        logger.exception("faturas_vencimento_scan_insumos_falhou")
        emitidos_insumos = 0  # a transação dos insumos voltou atrás
        if not contas:
            return
    if not contas and not insumos:
        logger.debug("faturas_vencimento_scan_noop")
        return
    logger.info(
        "faturas_vencimento_scan_done",
        contas=len(contas),
        emitted=emitted,
        insumos=len(insumos),
        emitidos_insumos=emitidos_insumos,
    )


async def reserva_pedidos_alerta_tick(ctx: dict) -> None:
    """M-540 (06/12/2026): 08:15 BRT, o resumo do dia da reserva pelos pedidos (o Reservado do
    ERP calculado pelos pedidos) no sino dos administradores. O ERP monta o resumo às 07:50; aqui
    só se lê pela rede interna (services/reserva_pedidos_alerta). Com a chave desligada, nada."""
    from app.services import reserva_pedidos_alerta

    try:
        resultado = await reserva_pedidos_alerta.alerta_diario()
    except Exception:  # noqa: BLE001 — o aviso nunca derruba o worker
        logger.exception("reserva_pedidos_alerta_failed")
        return
    logger.info("reserva_pedidos_alerta_done", **resultado)


async def reserva_pedidos_chave_tick(ctx: dict) -> None:
    """M-540: a cada 10 min, guarda a chave da reserva pelos pedidos vista no ERP (a última vista
    é a que faz o aviso das 08:15 dizer "não saiu" se a imagem do ERP voltar para uma de antes da
    M-540; lida só às 08:15, a volta no dia do --gravar passava calada). Só um GET leve."""
    from app.services import reserva_pedidos_alerta

    try:
        await reserva_pedidos_alerta.lembrar_chave()
    except Exception:  # noqa: BLE001 — nunca derruba o worker
        logger.exception("reserva_pedidos_chave_failed")


async def pedido_armazem_tick(ctx: dict) -> None:
    """10/12/2026: todo minuto, copia do ERP o armazém que a reserva escolheu para cada item de
    pedido que chegou sem o armazém no código (services/pedido_armazem). Só um GET e, quando algo
    mudou, a gravação na tabela pedido_item_armazem; nada é escrito no ERP nem no Bling."""
    from app.services import pedido_armazem

    try:
        async with session_scope() as session:
            resultado = await pedido_armazem.sincronizar(session)
    except Exception:  # noqa: BLE001 — nunca derruba o worker
        logger.exception("pedido_armazem_failed")
        return
    if resultado.get("pedidos"):
        logger.info("pedido_armazem_done", **resultado)


async def saldo_lojas_erp_tick(ctx: dict) -> None:
    """Saldo das lojas pelo ERP (07/12/2026): a cada minuto lê a chave e o Disponível no ERP,
    guarda os números e manda às lojas o que mudou (services/saldo_lojas_erp). Chave desligada =
    1 GET leve e nada mais."""
    from app.services import saldo_lojas_erp

    try:
        async with session_scope() as s:
            resumo = await saldo_lojas_erp.rodada(s)
        if (
            resumo.get("mudaram")
            or resumo.get("so_reserva")
            or resumo.get("erp")
            or resumo.get("novos")
        ):
            logger.info("saldo_lojas_erp_done", **resumo)
    except Exception:  # noqa: BLE001 — nunca derruba o worker
        logger.exception("saldo_lojas_erp_failed")


async def produtos_excluidos_copia_rede(ctx: dict) -> dict:
    """07/12/2026 (M-618): a rede de segurança do "E" na cópia products (services/
    produto_excluido_copia.rede_de_seguranca). De hora em hora, SÓ com a chave
    `copia_marca_excluido_do_erp` ligada: o código "deleted" no cadastro do ERP que ainda não é
    "E" passa para "E" (o que a parte da M-617 não marcou). Chave desligada: nem lê o cadastro.
    Só registra quando marca ou o ERP não responde; nunca derruba o worker."""
    from app.services import produto_excluido_copia

    try:
        r = await produto_excluido_copia.rede_de_seguranca()
    except Exception:  # noqa: BLE001 — nunca derruba o worker; a próxima volta tenta de novo
        logger.exception("produtos_excluidos_copia_rede_failed")
        return {"situacao": "erro"}
    if r.get("situacao") not in ("desligada", "nada_a_fazer"):
        logger.info("produtos_excluidos_copia_rede", **r)
    return r


# A varredura das 10h espera a massa em andamento (ver varredura_vinculos).
# Módulo-level para os testes encurtarem; o cron tem 3 h de teto.
_VARREDURA_ESPERA_MAX_S = 3600.0
_VARREDURA_ESPERA_INTERVALO_S = 60.0


async def varredura_vinculos(ctx: dict) -> None:
    """Todo dia: lê as contas inteiras dos marketplaces (o mesmo motor do botão
    "Vincular Automático") e
    - MOVE o vínculo cujo anúncio trocou de SKU (dg053.ci → dg053.sp);
    - cria o vínculo que falta (anúncio vendendo sem vínculo);
    - marca como MORTO o anúncio encerrado/excluído e revive o que voltou;
    - apaga o vínculo morto há mais de 30 dias;
    - com ANUNCIOS_INATIVOS_APAGAR ligado, apaga os anúncios inativos (M-465).
    Eduardo, 28/09/2026: "estamos deixando links mortos" / "fica travado no
    link velho e não muda, fazendo ficar sem estoque".

    17/11/2026: com um Atualizar, Vincular ou Sincronizar rodando (a trava
    global de massa), espera — tentando a cada minuto, até 1 h — antes de
    criar o job; os dois juntos dobravam a leitura no ML (429) e moviam os
    mesmos vínculos ao mesmo tempo. Sem vaga em 1 h, o Vincular fica para
    amanhã (a limpeza dos mortos roda igual)."""
    from app.services import anuncios_inativos, vinculo_saude
    from app.services.advisory_lock import massa_ocupada_para_robo

    loop = asyncio.get_running_loop()
    inicio = loop.time()
    job_id: str | None = None
    while True:
        async with session_scope() as s:
            dono = (
                await s.execute(
                    select(Product.user_id)
                    .group_by(Product.user_id)
                    .order_by(sa_func.count().desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            ids = [
                str(i)
                for i in (
                    await s.execute(
                        select(Integration.id).where(
                            Integration.archived_at.is_(None),
                            # Só marketplaces: o vínculo do Bling é a origem do
                            # estoque e não é assunto desta varredura.
                            Integration.platform != IntegrationPlatform.BLING,
                        )
                    )
                ).scalars()
            ]
            if dono is None or not ids:
                return
            ocupado = await massa_ocupada_para_robo(s)
            if ocupado is None:
                job = BackgroundJob(
                    type=BackgroundJobType.AUTO_LINK,
                    status=BackgroundJobStatus.PENDING,
                    created_by=dono,
                    total=len(ids),
                    payload={"trigger": "varredura_diaria", "integration_ids": ids},
                )
                s.add(job)
                await s.flush()
                job_id = str(job.id)
                break
        esperou = loop.time() - inicio
        if esperou >= _VARREDURA_ESPERA_MAX_S:
            logger.warning(
                "varredura_vinculos_pulada_massa",
                esperou_s=int(esperou),
                rodando=(ocupado or {}).get("rotulo"),
            )
            break
        logger.info("varredura_vinculos_esperando_massa", rodando=(ocupado or {}).get("rotulo"))
        await asyncio.sleep(_VARREDURA_ESPERA_INTERVALO_S)
    if job_id is not None:
        await auto_link_run(ctx, job_id, ids)

    # M-616 item 7: a rede de segurança dos vínculos de produto excluído no cadastro do ERP (só
    # com a chave vinculos_rede_produto_excluido ligada; o que falhar fica para a de amanhã).
    try:
        from app.services import vinculo_manual

        rede = await vinculo_manual.rede_produto_excluido()
        logger.info(
            "vinculos_rede_produto_excluido",
            **{k: v for k, v in rede.items() if k not in ("anuncios", "codigos")},
        )
    except Exception:
        logger.exception("vinculos_rede_produto_excluido_failed")

    limite = datetime.now(UTC) - timedelta(days=vinculo_saude.DIAS_ATE_REMOVER)
    removidos = await vinculo_saude.apagar_mortos_em_lotes(antes_de=limite)
    logger.info("vinculos_mortos_removidos", quantidade=removidos)

    if _settings.anuncios_inativos_apagar:
        try:
            resumo = await anuncios_inativos.apagar()
        except Exception:  # noqa: BLE001 — não derruba a varredura; amanhã tenta de novo
            logger.exception("anuncios_inativos_falhou")
        else:
            logger.info("anuncios_inativos_apagados", **resumo)


# Conferência automática da Tabela de Preços (03/12/2026): de 2 em 2 h, das
# 07h às 21h (BRT), um departamento de cada vez — os três juntos levaram o
# TikTok a recusar a leitura das promoções (429) no teste de 03/12. Celular
# (~10 min) às :10, Mala (~10 min) às :25, Eletro (~3 min) às :40. A rodada
# das 11h já pega os vínculos do robô das 10h (10 a 20 min). Minuto 10 em
# diante: longe da troca de token da Shopee (minuto 0).
_CONFERENCIA_AUTOMATICA_HORAS_UTC = {10, 12, 14, 16, 18, 20, 22, 0}
_CONFERENCIA_AUTOMATICA_MINUTO = {"celular": 10, "mala": 25, "eletro": 40}


async def _conferencia_automatica(department: str) -> None:
    """Confere sozinho os preços dos anúncios do departamento, como o botão
    Atualizar › Conferir (ver `conferencia.enfileirar_automatica`).
    Eduardo, 03/12/2026: os cartões vermelhos ficavam em produto já certo —
    a leitura era de 01/12 — "preciso dessas informações sempre atualizadas".
    Com uma conferência rodando (o clique de alguém), fica para a próxima vez."""
    from app.services.pricing import conferencia as conf

    try:
        async with session_scope() as s:
            dono = (
                await s.execute(
                    select(Product.user_id)
                    .group_by(Product.user_id)
                    .order_by(sa_func.count().desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        if dono is None:
            return
        job_id = await conf.enfileirar_automatica(department, dono)
    except Exception:  # noqa: BLE001 — a próxima rodada tenta de novo
        logger.exception("conferencia_automatica_falhou", department=department)
        return
    logger.info(
        "conferencia_automatica",
        department=department,
        job_id=str(job_id) if job_id is not None else None,
    )


async def conferencia_automatica_celular(ctx: dict) -> None:
    await _conferencia_automatica("celular")


async def conferencia_automatica_mala(ctx: dict) -> None:
    await _conferencia_automatica("mala")


async def conferencia_automatica_eletro(ctx: dict) -> None:
    await _conferencia_automatica("eletro")


async def remover_vinculos_mortos_run(
    ctx: dict,
    integration_ids: list[str] | None = None,
    somente_visiveis: bool = False,
    departamento: str | None = None,
    pular_ocultos: bool = False,
) -> None:
    """Botão "Remover mortos" da tela Produtos: apaga já, em lotes, em
    segundo plano (o botão só conta e agenda). Com `departamento`, só os
    mortos dos produtos daquele departamento (o que a tela mostrava).
    `pular_ocultos` (17/11/2026, endpoint só de ADM): não apaga o que o
    Organizar escondeu."""
    from app.services import vinculo_saude

    ids = [UUID(i) for i in integration_ids] if integration_ids is not None else None
    removidos = await vinculo_saude.apagar_mortos_em_lotes(
        integration_ids=ids,
        somente_visiveis=somente_visiveis,
        departamento=departamento,
        pular_ocultos=pular_ocultos,
    )
    logger.info(
        "vinculos_mortos_removidos_botao", quantidade=removidos, departamento=departamento
    )


async def auto_import_link(ctx: dict) -> None:
    """Fase 8: scan listings whose product_id is null and a non-blank SKU
    matches a product; attach product_id and promote into product_links.

    Cron tick (untracked) + hook safety-net. Manual UI trigger uses the
    `auto_import_link_run` variant below, which writes a BackgroundJob row
    so the operator can see progress in /sincronizacoes."""
    async with session_scope() as s:
        report = await run_auto_import_link(s)
        logger.info("auto_import_link_done", **report)


async def auto_import_link_run(ctx: dict, job_id: str) -> None:
    """Job-tracked variant of `auto_import_link` for the UI trigger."""
    async with session_scope() as s:
        job = await s.get(BackgroundJob, UUID(job_id))
        if job is None:
            logger.error("auto_import_link_run_job_missing", job_id=job_id)
            return
        job.status = BackgroundJobStatus.RUNNING
        job.started_at = datetime.now(UTC)
        job.last_heartbeat_at = job.started_at
        await s.commit()
        try:
            report = await run_auto_import_link(s)
            job.status = BackgroundJobStatus.SUCCEEDED
            job.result = report
        except Exception as e:  # noqa: BLE001
            logger.exception("auto_import_link_run_failed", job_id=job_id)
            job.status = BackgroundJobStatus.FAILED
            job.error = f"{type(e).__name__}: {e}"[:1000]
        finally:
            job.finished_at = datetime.now(UTC)
            await s.commit()


async def user_relink_run(ctx: dict, user_id: str) -> None:
    """Global relink + product_link promotion. Single-tenant CRM —
    user_id is kept for compatibility but the pass is global.
    Idempotent — re-running is a no-op."""
    async with session_scope() as s:
        linked = await _link_by_sku(s)
        promoted = await _create_product_links_for_matched(s)
        await s.commit()
        logger.info(
            "user_relink_done",
            user_id=user_id,
            linked=linked,
            product_links=promoted,
        )


async def import_listings_run(
    ctx: dict,
    job_id: str,
    user_id: str,
    integration_id: str,
    max_pages: int | None = None,
) -> None:
    """Fase 8: pull listings from a marketplace integration into local cache."""
    async with session_scope() as s:
        await run_import_listings(
            s,
            job_id=UUID(job_id),
            user_id=UUID(user_id),
            integration_id=UUID(integration_id),
            max_pages=max_pages,
        )


async def push_prices_batch_run(
    ctx: dict,
    job_id: str,
    user_id: str,
    items: list[dict],
    idempotency_prefix: str | None = None,
    _notify_telegram_antigo: bool | None = None,
) -> None:
    """Fase 9c: bulk push de preços (sequencial, respeita rate-limit do client).

    M-20 (23/11/2026): o relatório vai ao sino dos administradores. O 5º
    argumento (`notify_telegram`) só existe para o job que entrou na fila antes
    da troca: é ignorado.
    """
    async with session_scope() as s:
        await run_push_prices_batch(
            s,
            job_id=UUID(job_id),
            user_id=UUID(user_id),
            items=items,
            idempotency_prefix=idempotency_prefix,
        )


async def conferir_precos_run(
    ctx: dict,
    job_id: str,
    department: str,
    user_id: str,
) -> None:
    """Conferência de preços da Tabela (02/11/2026): lê o preço vivo dos
    anúncios do departamento e grava em pricing_conferencia. Só administrador
    enfileira (routers/pricing_conferencia.py); fora da produção o job falha
    com "so_no_servidor" sem chamar marketplace nenhum. Abre as próprias
    sessões (uma por conta lida, nenhuma aberta durante a chamada à API)."""
    await run_conferir_precos(
        job_id=UUID(job_id), department=department, user_id=UUID(user_id)
    )


async def sync_bling_costs_run(
    ctx: dict,
    job_id: str,
    user_id: str,
) -> None:
    """Fase 9d: pulls precoCusto from Bling /produtos/{id} into pricing_products."""
    async with session_scope() as s:
        await run_sync_bling_costs(s, job_id=UUID(job_id), user_id=UUID(user_id))


async def audit_run(
    ctx: dict,
    job_id: str,
    run_id: str,
    user_id: str,
) -> None:
    """Fase 10: audit by spreadsheet — compares planilha vs expected price."""
    async with session_scope() as s:
        await run_audit(
            s,
            job_id=UUID(job_id),
            run_id=UUID(run_id),
            user_id=UUID(user_id),
        )


async def bling_orders_safety_net_tick(ctx: dict) -> None:
    """A cada 10 min: pega até 30 pedidos suspeitos de stale (situacao
    6/21/83965 sem em_andamento_data, criados ≤14d, sem update há >15min) e
    força refetch via ingest_bling_order_run. Captura webhooks do Bling
    perdidos. Complementa (não substitui) check_marketplace_shipped_orders.
    Desligável via ENABLE_BLING_ORDERS_SAFETY_NET=false."""
    if not get_settings().enable_bling_orders_safety_net:
        return

    from app.services.bling_orders_safety_net import find_stale_order_ids

    async with session_scope() as session:
        candidates = await find_stale_order_ids(session)

    if not candidates:
        logger.info("bling_orders_safety_net_no_candidates")
        return

    pool = await get_arq_pool()
    enqueued = 0
    for bling_id, user_id in candidates:
        try:
            await pool.enqueue_job(
                "ingest_bling_order_run",
                bling_id,
                str(user_id),
                "safety_net",
            )
            enqueued += 1
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "bling_safety_net_enqueue_failed",
                bling_id=bling_id,
                err=str(e)[:200],
            )

    logger.info(
        "bling_orders_safety_net_tick_done",
        candidates=len(candidates),
        enqueued=enqueued,
    )


async def bling_orders_period_sync_tick(ctx: dict) -> None:
    """De hora em hora: lista os pedidos do Bling alterados nas últimas 2h
    (pela dataAlteracao) e re-ingere cada um via ingest_bling_order_run.
    Situação-agnóstico → recupera QUALQUER webhook perdido, inclusive
    transições que a safety-net não cobre (ex.: 15 → devolução 83957).
    Desligável via ENABLE_BLING_ORDERS_PERIOD_SYNC=false."""
    if not get_settings().enable_bling_orders_period_sync:
        return

    from app.services.bling_orders_period_sync import (
        find_recently_changed_bling_ids,
    )

    async with session_scope() as session:
        bling_ids, user_id = await find_recently_changed_bling_ids(session)

    if not bling_ids or user_id is None:
        logger.info("bling_orders_period_sync_no_candidates")
        return

    pool = await get_arq_pool()
    enqueued = 0
    # Espalhados 2 s um do outro (21/10): os ~130 de uma vez no :20 eram a
    # rajada que estourava o limite do Bling (3/s por conta) e deixava quem
    # está usando a tela esperando atrás deles na fila do Bling.
    for i, bling_id in enumerate(bling_ids):
        try:
            await pool.enqueue_job(
                "ingest_bling_order_run",
                bling_id,
                str(user_id),
                "period_sync",
                _defer_by=i * 2,
            )
            enqueued += 1
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "bling_period_sync_enqueue_failed",
                bling_id=bling_id,
                err=str(e)[:200],
            )

    logger.info(
        "bling_orders_period_sync_tick_done",
        candidates=len(bling_ids),
        enqueued=enqueued,
    )


async def bling_orders_daily_backfill_tick(ctx: dict) -> None:
    """1×/dia: lista todos os pedidos do Bling por data de emissão (janela
    curta) e re-ingere via ingest_bling_order_run só os que estão AUSENTES
    do banco (insert) ou com situação divergente (update). Pula os já
    presentes e inalterados — nada de re-insert/re-stamp. É a única rede que
    recupera um pedido cujo ingest falhou e nunca entrou.
    Desligável via ENABLE_BLING_ORDERS_DAILY_BACKFILL=false."""
    if not get_settings().enable_bling_orders_daily_backfill:
        return

    from app.services.bling_orders_daily_backfill import (
        find_daily_backfill_candidates,
    )

    async with session_scope() as session:
        bling_ids, user_id = await find_daily_backfill_candidates(session)

    if not bling_ids or user_id is None:
        logger.info("bling_orders_daily_backfill_no_candidates")
        return

    pool = await get_arq_pool()
    enqueued = 0
    for bling_id in bling_ids:
        try:
            await pool.enqueue_job(
                "ingest_bling_order_run",
                bling_id,
                str(user_id),
                "daily_backfill",
            )
            enqueued += 1
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "bling_daily_backfill_enqueue_failed",
                bling_id=bling_id,
                err=str(e)[:200],
            )

    logger.info(
        "bling_orders_daily_backfill_tick_done",
        candidates=len(bling_ids),
        enqueued=enqueued,
    )


# Sweep de re-drive dos ingests de pedido que falharam em definitivo.
INGEST_SWEEP_MAX_ATTEMPTS = 8
# Espera curta pós-falha: dá tempo dos 3 retries do arq assentarem antes de o
# sweep entrar. Menor que isso re-enfileiraria por cima do próprio retry.
INGEST_SWEEP_MIN_AGE = timedelta(minutes=3)
# Não ressuscita registro antigo — passou disso, é caso pro backfill diário
# (que casa contra a listagem do Bling e não re-dirige pedido inexistente).
INGEST_SWEEP_MAX_AGE = timedelta(days=3)
INGEST_SWEEP_BATCH = 200


async def ingest_orders_retry_sweep(ctx: dict) -> None:
    """Re-dirige pedidos cujo ingest esgotou os retries do arq.

    Cada webhook de pedido grava um BackgroundJob(type=ingest_bling_order); ao
    falhar em definitivo ele fica FAILED (visível ao failed_jobs_alert_scan).
    Este cron (5 min) re-enfileira esses FAILED — já tem o `bling_id` no payload,
    então NÃO re-lista o Bling — com teto de tentativas (`sweep_attempts`) e uma
    idade mínima que evita competir com o retry do arq. Recuperação em minutos,
    não no backfill diário. Passado o teto, o registro fica FAILED e o backfill
    diário é a última rede. Desligável via ENABLE_INGEST_ORDERS_RETRY_SWEEP=false.
    """
    if not get_settings().enable_ingest_orders_retry_sweep:
        return

    now = datetime.now(UTC)
    ready_before = now - INGEST_SWEEP_MIN_AGE
    floor = now - INGEST_SWEEP_MAX_AGE
    re_enqueued = 0
    exhausted = 0
    async with session_scope() as s:
        rows = (
            (
                await s.execute(
                    select(BackgroundJob)
                    .where(
                        BackgroundJob.type == BackgroundJobType.INGEST_BLING_ORDER,
                        BackgroundJob.status == BackgroundJobStatus.FAILED,
                        BackgroundJob.finished_at.is_not(None),
                        BackgroundJob.finished_at < ready_before,
                        BackgroundJob.created_at >= floor,
                    )
                    .order_by(BackgroundJob.finished_at)
                    .limit(INGEST_SWEEP_BATCH)
                )
            )
            .scalars()
            .all()
        )

        pool = await get_arq_pool()
        for job in rows:
            payload = dict(job.payload or {})
            attempts = int(payload.get("sweep_attempts", 0) or 0)
            if attempts >= INGEST_SWEEP_MAX_ATTEMPTS:
                exhausted += 1
                continue
            bling_order_id = payload.get("bling_order_id")
            user_id = payload.get("user_id")
            if bling_order_id is None or user_id is None:
                continue
            event = payload.get("event")
            try:
                arq = await pool.enqueue_job(
                    "ingest_bling_order_run",
                    int(bling_order_id),
                    str(user_id),
                    event,
                    str(job.id),
                )
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "ingest_orders_retry_sweep_enqueue_failed",
                    job_id=str(job.id),
                    err=str(e)[:200],
                )
                continue
            # Só muta o job depois do enqueue OK — senão um PENDING órfão (sem
            # arq job) ficaria preso (o background_jobs_gc só recicla RUNNING).
            payload["sweep_attempts"] = attempts + 1
            job.payload = payload
            job.status = BackgroundJobStatus.PENDING
            job.error = None
            if arq is not None:
                job.arq_job_id = arq.job_id
            re_enqueued += 1
        # session_scope commita as mutações de payload/status.

    if exhausted:
        logger.warning(
            "ingest_orders_retry_sweep_exhausted",
            count=exhausted,
            cap=INGEST_SWEEP_MAX_ATTEMPTS,
        )
    logger.info(
        "ingest_orders_retry_sweep_done",
        candidates=len(rows),
        re_enqueued=re_enqueued,
        exhausted=exhausted,
    )


# ---------------------------------------------------------------- lifecycle


async def certificacoes_anatel_sync(ctx: dict) -> dict:
    """Consulta diária da Makisa, com recuperação após reinício e nova tentativa após erro."""
    from app.services.certificacoes_sync import sincronizar_certificacoes

    async with session_scope() as session:
        result = await sincronizar_certificacoes(session)
    logger.info("certificacoes_anatel_sync", **result)
    return result


async def certificacoes_inmetro_sync(ctx: dict) -> dict:
    """Consulta diária do ProdCert, independente da atualização da Anatel."""
    from app.services.certificacoes_inmetro_sync import sincronizar_certificacoes

    async with session_scope() as session:
        result = await sincronizar_certificacoes(session)
    logger.info("certificacoes_inmetro_sync", **result)
    return result


async def startup(ctx: dict) -> None:
    from app.services.sentry import init_sentry

    init_sentry(component="worker")
    # Catálogo da Ouvidoria (ouvidoria_robos): robô novo no código ganha a
    # linha antes do 1º tick — rodada e ocorrência têm FK pro robô. Dois
    # workers subindo juntos podem colidir no INSERT; é só log, o outro fez.
    try:
        async with session_scope() as s:
            await ouvidoria_sincronizar_catalogo(s)
    except Exception as e:  # noqa: BLE001 — sem catálogo o worker sobe do mesmo jeito
        logger.warning("ouvidoria_catalogo_startup_falhou", error=str(e)[:200])
    # Catálogo dos envios do Threema (Cadastros › Envios Threema, tarefa 16):
    # upsert das colunas do código em threema_envio. NUNCA semeia nem mexe em
    # quem recebe/ativo — sem semente todo envio segue a configuração de hoje.
    # Mesma regra da Ouvidoria: falhou (banco antes da 0506, corrida entre
    # workers) é só log, o worker sobe igual.
    try:
        from app.services import threema_envios

        async with session_scope() as s:
            await threema_envios.sincronizar(s)
    except Exception as e:  # noqa: BLE001
        logger.warning("threema_envios_catalogo_startup_falhou", error=str(e)[:200])
    # M-620: o valor da chave da M-584 que este processo leu (o acerto das linhas roda no worker do
    # ciclo de 5 min e no da fila da tela; os dois precisam do mesmo valor).
    logger.info(
        "worker_startup",
        vendas_linhas_sem_produto_modelo=get_settings().vendas_linhas_sem_produto_modelo,
        # 07/12/2026 (M-618): a chave do "E" na cópia (a parte da M-617 roda na fila da tela).
        copia_marca_excluido_do_erp=get_settings().copia_marca_excluido_do_erp,
        # 08/12/2026 (M-616): a rede de segurança dos vínculos de produto excluído.
        vinculos_rede_produto_excluido=get_settings().vinculos_rede_produto_excluido,
    )


async def shutdown(ctx: dict) -> None:
    logger.info("worker_shutdown")


_FIVE_MIN = {0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}
_TWO_MIN = set(range(0, 60, 2))
_TEN_MIN = {0, 10, 20, 30, 40, 50}


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(_settings.arq_redis_url)
    functions = [
        certificacoes_anatel_sync,
        certificacoes_inmetro_sync,
        send_otp_email,
        auth_codes_cleanup,
        auto_link_run,
        varredura_vinculos,
        remover_vinculos_mortos_run,
        chamado_devolucao_disparar,
        devolucao_mensagem_comprador_enviar,
        bling_situacoes_sync,
        # M-540: o aviso das 08:15 da reserva pelos pedidos (também à mão, pela fila).
        reserva_pedidos_alerta_tick,
        pedido_armazem_tick,
        # O "Sincronizar Todos" completo (include_all_stock, ~30k links) leva
        # ~25-30 min só de chamadas externas — o job_timeout global de 1800s
        # matava a barra a ~98% (TimeoutError em 2/jul, job 7c1b0d83). 3h de
        # teto: o advisory lock por usuário já impede rodar dois em paralelo.
        func(sync_all_run, timeout=10800),
        sync_product_run,
        ml_backfill_run,
        refresh_bling_stock_run,
        export_notas_run,
        ingest_bling_order_run,
        auto_create_product_from_bling_run,
        create_bling_kit_for_mark_job,
        sync_import_product_to_bling_job,
        push_lote_stock_to_bling_job,
        alerts_cleanup,
        historico_manutencao,
        garantias_recalcular_entrega,
        garantias_automaticas,
        garantias_contato_bling,
        garantias_conversas_diario,
        func(mega_midias_recontar, timeout=2400),
        # 2 h: a 1ª rodada com os vídeos converte o acervo inteiro (2,9 GB).
        func(mega_previas_aquecer, timeout=7200),
        margem_reavaliar_reprovados,
        low_stock_polling,
        import_listings_run,
        auto_import_link,
        auto_import_link_run,
        push_prices_batch_run,
        sync_bling_costs_run,
        audit_run,
        user_relink_run,
        sync_marketplace_financials_for_order_run,
        tiktok_unsettled_sweep,
        tiktok_unsettled_fast_lane,
        verificar_margem_snapshot,
        check_marketplace_shipped_orders,
        bling_orders_safety_net_tick,
        bling_orders_period_sync_tick,
        bling_orders_daily_backfill_tick,
        ingest_orders_retry_sweep,
        bling_notas_token_refresh,
        kit_components_sync,
        valuation_estoque_snapshot,
        valuation_estoque_catchup,
        comissao_pendencias_diaria,
        logistica_ml_ingest,
        logistica_marketplaces_ingest,
        # Escopo normal (pendentes do painel) termina em minutos, mas se a fila
        # de pendências crescer o 1800s global mataria o job de novo — foi
        # exatamente o que aconteceu em 12-13/ago com o escopo antigo.
        func(logistica_sweep_shopee, timeout=1800),
        func(logistica_sweep_tiktok, timeout=1800),
        func(logistica_sweep_ml, timeout=1800),
        func(logistica_sweep_amazon, timeout=1800),
        func(logistica_sweeps_em_dia, timeout=1800),
        logistica_vigia,
        nf_auto_enfileirar_tick,
        nf_recuperar_tick,
        prioridade_estoque_tick,
        prioridade_estoque_estorno_tick,
        func(estoque_transferencia_tick, timeout=600),
        func(estoque_entrada_tick, timeout=600),
        func(produto_troca_tag_tick, timeout=600),
        func(produto_copia_tick, timeout=600),
        # Flex por anúncio (etapa 3): varredura, botão "Sincronizar" e o
        # gancho do pedido Flex. 15 min de teto: até 400 leituras do ML + as
        # escritas da rodada, uma de cada vez.
        func(flex_motor_tick, timeout=900),
        # Passe rápido da Shopee entre as rodadas (07/12/2026): só desliga.
        func(flex_rapida_tick, timeout=_FLEX_RAPIDA_TIMEOUT_S),
        # Botão "Sincronizar" do Flex com a rodada ocupada: tenta a cada 1 min.
        func(flex_motor_run, timeout=900, max_tries=_FLEX_MOTOR_RUN_TENTATIVAS),
        func(flex_reavaliar_run, timeout=300),
        # Aprovação com a rodada ocupada: tenta de minuto em minuto (a rodada
        # segura a trava de 4 a 8 min) — 10 vezes cobre uma rodada longa.
        func(flex_aprovado_run, timeout=300, max_tries=_FLEX_APROVADO_TENTATIVAS),
        # Emergência: até 3.000 anúncios, 4 de cada vez (~12 min) — e a
        # descoberta das contas antes. Uma tentativa só: o job relido de novo
        # não sabe o que já fez pela metade (apertar o botão de novo continua).
        func(flex_emergencia_run, timeout=1800, max_tries=1),
        vigia_importacao_tick,
        vigia_estoque_familia_tick,
        # Os 6 robôs da Ouvidoria de 22/09 (cada um sai na hora se o modo da
        # tela estiver `desligado`).
        vigia_credenciais_tick,
        vigia_ingest_bling_tick,
        vigia_correios_tick,
        vigia_marketing_comandos_tick,
        vigia_margem_tick,
        vigia_robo_melhorenvio_tick,
        vigia_robo_leitura_tick,
        vigia_etiquetas_tick,
        vigia_nota_cheia_tick,
        vigia_flex_tick,
        shopee_anuncios_import_tick,
        vigia_conciliacao_tick,
        denuncia_relatorio_threema_tick,
        robo_juridico_tick,
        chamado_frete_ml_tick,
        juridico_pedido_tick,
        conciliacao_fatura_tick,
        conciliacao_extrato_tick,
        func(conciliacao_sincronizar_loja, timeout=3600),
        # Atendimento unificado (25/09/2026). Em `functions` também para o
        # botão "Sincronizar" da tela poder enfileirar a leitura.
        func(atendimento_sincronizar, timeout=300),
        atendimento_rascunhos,
        # A triagem da Caixa Humano (09/10/2026): aqui também para dar para
        # enfileirar uma rodada à mão.
        func(atendimento_humano, timeout=120),
        atendimento_prazos,
        func(atendimento_indexar_pedidos, timeout=1200),
        func(atendimento_tiktok_nao_pagos, timeout=300),
        # Comunicador (01/10/2026): reclamações da plataforma e etiqueta. Aqui
        # também para dar para enfileirar uma rodada à mão.
        func(atendimento_reclamacoes, timeout=540),
        func(atendimento_etiquetas, timeout=600),
        func(atendimento_avaliacoes, timeout=1500),
        # Carrinho dos sites e redes sociais (02/10/2026).
        func(atendimento_carrinhos, timeout=600),
        func(atendimento_redes, timeout=840),
        # Zap (19/10/2026): o processador da caixa de entrada do webhook. O
        # `timeout` = a trava da rodada no Redis (120 s); a rodada para sozinha
        # aos 90 s (`zap_entrada.ORCAMENTO_S`) e o resto fica para a próxima.
        func(atendimento_zap_processar, timeout=120),
        # Zap (27/10/2026, Onda 3): uma mídia por job. 300 s cobre o teto de
        # 32 MB; o prazo da `baixando` (10 min) devolve à fila a que o arq matou.
        func(atendimento_zap_baixar_midia, timeout=300),
        # Mensagens automáticas (05/10/2026): em `functions` para dar para
        # enfileirar uma rodada à mão.
        func(atendimento_automacoes, timeout=110),
        # Troca de lote automática (item 4, 08/10/2026): aqui também para dar
        # para enfileirar uma rodada à mão (a primeira é acompanhada pelo
        # dono). Uma tentativa só: quem escreve no Bling não repete sozinho.
        func(atendimento_troca_lote, timeout=540, max_tries=1),
        # O brinde automático (07/12/2026): aqui também para dar para enfileirar uma
        # rodada à mão. Uma tentativa só: quem escreve no Bling não repete sozinho.
        func(atendimento_brinde_auto, timeout=300, max_tries=1),
        # O agente (20/10/2026): aqui também para dar para enfileirar à mão.
        # O replay tenta uma vez só: cada tentativa chama o modelo (custo).
        func(atendimento_indexar_pares, timeout=600),
        func(atendimento_indexar_banco, timeout=600),
        func(atendimento_julgar_edicoes, timeout=900),
        func(atendimento_analise_diaria, timeout=300),
        func(atendimento_alertas_sensiveis, timeout=120),
        func(atendimento_sites_marca, timeout=300),
        func(atendimento_replay_agente, timeout=3600, max_tries=1),
        # Importação do histórico (28/09/2026): SÓ aqui, nunca em `cron_jobs` —
        # roda uma vez, à mão, depois da aprovação. Uma tentativa só: é
        # retomável, e quem decide rodar de novo é pessoa.
        func(atendimento_importar_historico, timeout=6 * 3600, max_tries=1),
        # Conferência ML/Amazon (07/10/2026): a coleta do servidor de uma rodada. Cada loja tem
        # limite próprio (servidor.LIMITE_POR_CONTA_S); o que passar da hora o varredor retoma.
        func(conferencia_coletar_servidor, timeout=3600),
    ]
    cron_jobs = [
        cron(carrefour_offer_write_tick, minute=_FIVE_MIN, run_at_startup=False, timeout=600),
        # A consulta bem-sucedida agenda a próxima em 24h; falhas tentam de novo em 1h.
        # Tick horário e startup recuperam consultas perdidas durante reinícios.
        cron(certificacoes_anatel_sync, minute=35, run_at_startup=True, timeout=240),
        cron(certificacoes_inmetro_sync, minute=45, run_at_startup=True, timeout=240),
        cron(auth_codes_cleanup, hour=6, minute=15, run_at_startup=False),
        # 06:00 UTC = 03:00 BRT — quiet window, also the daily-sync mass enqueue trigger.
        cron(daily_sync_scheduler, minute=_FIVE_MIN, run_at_startup=False),
        # Tabela de Preços › Tarefas (M-220): confere a cada 5 min, no horário de Brasília
        # (o horário vem da tarefa; o último disparo gravado impede repetir).
        cron(precos_tarefas_disparo, minute=_FIVE_MIN, run_at_startup=False, timeout=900),
        # 06:45 UTC = 03:45 BRT: o Resumo das Tarefas guarda 180 dias (M-221).
        cron(precos_resumo_limpeza, hour=6, minute=45, run_at_startup=False),
        # Daily refresh de products.bling_cost_price (todos os produtos) via
        # listagem /produtos. Roda a cada 6h (00/06/12/18:50 UTC) + no startup
        # do worker — antes era 1×/dia e run_at_startup=False, então um restart
        # perto das 06:50 fazia o custo ficar preso no valor velho o dia todo, e
        # pedidos novos nasciam com custo defasado. Pedidos snapshotam esse custo
        # (o ingest ainda re-busca on-demand SKUs com custo > 3h via _cost_price_by_sku).
        cron(
            product_bling_cost_sync,
            hour={0, 6, 12, 18},
            minute=50,
            run_at_startup=True,
        ),
        # Semanal: cache da composição dos kits (bling_kit_components). Domingo
        # 04:30 UTC = 01:30 BRT — janela tranquila. Estrutura muda raramente.
        cron(kit_components_sync, weekday="sun", hour=4, minute=30, run_at_startup=False),
        # Diário 11:00 UTC = 08:00 BRT (mesmo horário da rotina externa
        # estoque-bling-diario antes da migração): crawl Bling, grava
        # snapshot do estoque por local em valuation_estoque_bling_diario
        # e atualiza valuation.estoque (total). A aba "Estoque Bling" da
        # página /financeiro/valuation lê dessa tabela.
        cron(valuation_estoque_snapshot, hour=11, minute=0, run_at_startup=False),
        # M-987: o câmbio do dia (PTAX) do Simulador de Compras, 13:40 de Brasília.
        cron(simulador_cambio_diario, hour=16, minute=40, run_at_startup=False),
        # Rede de segurança do snapshot acima: toda hora (:20) e a cada
        # restart do worker, refaz o crawl SÓ se o dia (SP) ainda não tem
        # linha e já passou das 08:00 BRT. Sem isso, um deploy na janela das
        # 08:00 deixava o dia sem Estoque (02/09, 11/09, 14/09).
        cron(valuation_estoque_catchup, minute=20, run_at_startup=True),
        # M-955: diário 02:40 UTC = 23:40 BRT, para a última contagem do mês ser a do fim do último
        # dia. Um deploy nessa hora pula o dia; a Comissão usa a última que houver.
        cron(comissao_pendencias_diaria, hour=2, minute=40, run_at_startup=False),
        # Toda hora (:00) — era 1x/dia às 07:00 BRT; pedido do usuário 25/08.
        # Importa os novos pedidos ML pra Logística, realinha status, limpa os
        # finalizados e enriquece o status do Meli (só linhas ainda vazias).
        cron(logistica_ml_ingest, minute=0, run_at_startup=False),
        # Toda hora (:05), junto do ML: novos pedidos Shopee/TikTok/Amazon.
        cron(logistica_marketplaces_ingest, minute=5, run_at_startup=False),
        # Toda hora (:25): réplica automática + acompanhamento dos Chamados
        # (todo chamado de API do ML fecha sozinho quando o claim encerra).
        cron(chamados_replica_automatica, minute=25, run_at_startup=False),
        # Toda hora (:50): foto da revisão do dia (painel Dias dos Chamados).
        cron(chamados_revisao_foto_dia, minute=50, run_at_startup=False, timeout=120),
        # Toda hora (:55), M-820: fecha o Encerrado parado há 30 dias (chave
        # CHAMADOS_FECHAR_ENCERRADO_ATIVO, nasce desligada: só conta no log).
        cron(chamados_fechar_encerrados, minute=55, run_at_startup=False, timeout=300),
        # A cada 30 min (:10/:40): só reembolso da TikTok → chamado com prazo + Threema.
        cron(chamados_tiktok_reembolso_vigia, minute={10, 40}, run_at_startup=False, timeout=600),
        # 1x/dia (05:50 BRT) e no startup: catálogo de situações = Bling (2 GETs).
        cron(bling_situacoes_sync, hour=8, minute=50, run_at_startup=True, timeout=120),
        # Motor da Logística SOZINHO a cada 5 min (:02, :07... — deslocado dos
        # ingests de :00/:05 pra não estourar rate junto): re-enriquece o Status
        # Plataforma dos pendentes do painel, aplica no Bling as situações com
        # regra e limpa finalizados. É o MESMO job do botão "recarregar" — a
        # trava no redis (dentro do próprio job) impede dois ao mesmo tempo.
        # Varreduras de pós-venda (linhas escondidas da janela de 45 dias): UMA
        # PLATAFORMA POR VEZ, 1×/hora cada, em minutos diferentes — juntas
        # levavam minutos e morriam inteiras em qualquer deploy (15/09). O
        # motor rápido (pendentes do painel) vive no worker de marketplace.
        # 07/10: ML/Shopee/TikTok de 30 em 30 min (era 1×/h — com um deploy no
        # meio a linha escondida ficava 2 h sem releitura). A Amazon segue 1×/h
        # (limite da SP-API). O `em_dia` roda no startup e repõe a varredura
        # que o deploy matou.
        cron(logistica_sweep_shopee, minute={9, 39}, run_at_startup=False, timeout=1800),
        cron(logistica_sweep_tiktok, minute={14, 44}, run_at_startup=False, timeout=1800),
        cron(logistica_sweep_ml, minute={29, 59}, run_at_startup=False, timeout=1800),
        cron(logistica_sweep_amazon, minute={49}, run_at_startup=False, timeout=1800),
        cron(logistica_sweeps_em_dia, minute={33}, run_at_startup=True, timeout=1800),
        # Vigia da automação: avisa (Threema + sino) se algum desses jobs parar.
        cron(logistica_vigia, minute={13, 43}, run_at_startup=False, timeout=120),
        # Rastreio do pacote que VOLTA (Acompanhamento de Devoluções), a cada
        # 30 min (:10/:40 — fora dos slots dos ingests e do recarregar).
        cron(devolucao_rastreio_sync, minute={10, 40}, run_at_startup=False, timeout=1500),
        # Devolução com tudo de volta no estoque se resolve sozinha (16/11/2026),
        # a cada 5 min (:04/:09/…).
        cron(
            devolucao_resolver_sozinho,
            minute=set(range(4, 60, 5)),
            run_at_startup=False,
            timeout=600,
        ),
        # Fraude automática (16/11/2026), a cada 10 min (:07/:17/…): depois do
        # sync das devoluções (:10/:40), que grava o tipo, a ação e o prazo do caso.
        cron(
            devolucao_fraude_auto,
            minute=set(range(7, 60, 10)),
            run_at_startup=False,
            timeout=600,
        ),
        # Prazo de contestação das devoluções (Shopee/TikTok) + aviso Threema,
        # a cada 30 min (:20/:50 — fora dos slots do rastreio de devolução).
        cron(devolucao_prazo_sync, minute={20, 50}, run_at_startup=False, timeout=900),
        # Rastreio Correios do ENVIO (aba Logística), a cada 15 min (:05/:20/
        # :35/:50 — fora dos slots do recarregar e do sync de devolução).
        cron(
            logistica_track_sync,
            minute={5, 20, 35, 50},
            run_at_startup=False,
            timeout=900,
        ),
        # Reconsulta FORÇADA nos Correios via 17track. Começou em 08/09 com
        # 07:00 e 16:30 (escolha do Eduardo); em 10/09 virou DE 3 EM 3 HORAS,
        # depois do pedido 295070: os Correios publicaram "objeto apreendido
        # pela Secretaria da Fazenda" às 10h10, o 17track leu às 10h40 e trouxe
        # informação velha — só a releitura forçada trouxe o evento. Eduardo:
        # "pode ser mais nessas forçadas, precisa sempre estar atualizado".
        # Em 19/10/2026 os 5.200 créditos (recarga de 04/09) acabaram em 45
        # dias (~115/dia, quase todo dia no TETO_PAGOS_DIA) com 7 rodadas/dia;
        # pedido do dono: só 3 — 07:01, 11:01 e 15:01 BRT (10/14/18 UTC).
        # Quem o 17track já leu nas últimas FRESCO_HORAS=3 h continua pulado.
        cron(
            logistica_track_forcar,
            hour={10, 14, 18},
            minute=1,
            run_at_startup=False,
            timeout=900,
        ),
        # Amazon Envio próprio: avisos Threema de prazo (08:06 e 16:06 BRT).
        cron(logistica_amazon_avisos, hour={11, 19}, minute=6, run_at_startup=False, timeout=600),
        # Amazon envio próprio: "MelhorEnvio" → "Correios" a cada 15 min
        # (:11/:26/:41/:56 — fora da varredura Amazon de :49). Uma tentativa só
        # (padrão do cron): a rodada seguinte é a retentativa. Timeout < 15 min:
        # duas rodadas nunca se sobrepõem.
        cron(
            amazon_transportadora_correios,
            minute={11, 26, 41, 56},
            run_at_startup=False,
            timeout=600,
        ),
        # Mensagens ao comprador da Amazon a cada 15 min (:08/:23/:38/:53 —
        # depois do sync do 17track de :05/:20/:35/:50, que é quem carimba
        # entrega e ocorrência grave).
        cron(
            logistica_cliente_mensagens,
            minute={8, 23, 38, 53},
            run_at_startup=False,
            timeout=600,
        ),
        cron(bling_token_refresh, minute={15}, run_at_startup=False),
        # Contas de NF (bling_notas): AT dura 6h, refresh a cada 5h. Gaps
        # 5/5/5/5/4h — sempre abaixo da expiração. minute=45 evita colidir
        # com o refresh da integração principal (:15) no mesmo rate slot.
        cron(
            bling_notas_token_refresh,
            hour={0, 5, 10, 15, 20},
            minute=45,
            run_at_startup=False,
        ),
        cron(shopee_token_refresh, hour={0, 4, 8, 12, 16, 20}, minute=0, run_at_startup=False),
        cron(ml_token_refresh, minute={0, 30}, run_at_startup=False),
        cron(tiktok_token_refresh, hour={0, 6, 12, 18}, minute=45, run_at_startup=False),
        # Token das contas de rede social (robô de postagem): a janela de aviso
        # é de 7 dias, então 1×/dia basta. 12:35 UTC = 09:35 BRT — o alerta cai
        # no sino em horário de expediente, com tempo de reconectar a conta.
        cron(meta_token_refresh, hour=12, minute=35, run_at_startup=False),
        # Shopee Vídeo: 1×/dia, 09:50 BRT — longe das grades das 12h/19h.
        cron(shopee_video_token_refresh, hour=12, minute=50, run_at_startup=False),
        cron(marketplace_financials_retry, minute={10, 40}, run_at_startup=False),
        # Conferência do preço vivo na Amazon depois dos envios da Tabela.
        cron(
            pricing_confirmacao_amazon_tick,
            minute={4, 14, 24, 34, 44, 54},
            run_at_startup=True,
            timeout=600,
        ),
        # 10:00 UTC = 07:00 BRT — leitura diária da caixa do Tuta.
        cron(tuta_devolucoes_tick, hour=10, minute=0, run_at_startup=False),
        # Relatório do dia do robô de Denúncia: :07 de toda hora (o de ontem fecha 00:07 BRT).
        cron(denuncia_relatorio_fechar, minute=7, run_at_startup=True, timeout=300),
        # Conferência Shopee: segunda (0) e quarta (2) 16:30 UTC = 13:30 BRT (até 30/10/2026
        # era terça e quinta; a semana passou a ser domingo–sábado). Dias em número — o
        # arq 0.28 quebra com weekday={'mon', 'wed'} (nome só vale para um dia).
        cron(
            conferencia_shopee_agenda,
            weekday={0, 2},
            hour=16,
            minute=30,
            run_at_startup=False,
            timeout=120,
        ),
        # A leitura do dia anterior, nos dias sem rodada (M-434).
        cron(
            conferencia_shopee_diaria,
            weekday={1, 3, 4, 5, 6},
            hour=16,
            minute=30,
            run_at_startup=False,
            timeout=120,
        ),
        # Conferência ML e Amazon (07/10/2026): a mesma agenda, coleta no servidor; chaves
        # CONFERENCIA_ML_CRON / CONFERENCIA_AMAZON_CRON (desligadas de fábrica).
        cron(
            conferencia_ml_agenda,
            weekday={0, 2},
            hour=16,
            minute=30,
            run_at_startup=False,
            timeout=120,
        ),
        cron(
            conferencia_amazon_agenda,
            weekday={0, 2},
            hour=16,
            minute=30,
            run_at_startup=False,
            timeout=120,
        ),
        # Leituras do robô do Mac (M-435 a M-437): só banco; a hora de cada uma está na chave.
        cron(conferencia_leituras_agenda, minute=_TEN_MIN, run_at_startup=False, timeout=120),
        # Prazo das rodadas + fechamento de rodada esquecida + reenvio do Threema (só banco) +
        # re-enfileirar rodada do ML/Amazon parada.
        cron(
            conferencia_shopee_varrer,
            minute={2, 12, 22, 32, 42, 52},
            run_at_startup=True,
            timeout=300,
        ),
        # Aviso no Threema do robô de Denúncia (captcha, parado, mini sem notícia, SEI): 2 em 2 min.
        cron(
            denuncia_robo_aviso_tick, minute=set(range(0, 60, 2)), run_at_startup=False, timeout=120
        ),
        # Esteira lenta: backlog de falha de API. Fila e teto próprios pra não
        # competir com o retry dos pedidos do dia.
        cron(
            marketplace_financials_esteira_lenta,
            minute={5, 20, 35, 50},
            run_at_startup=False,
            timeout=900,
        ),
        # Reabre a fila do que morreu por queda de API (ver a função).
        cron(
            marketplace_financials_ressuscitar,
            minute={2},
            run_at_startup=True,
            timeout=300,
        ),
        # Vendas do ML canceladas com o líquido cheio gravado (ver a função).
        # De 3 em 3 h, no :27 — longe do retry (:10/:40), da esteira lenta
        # (:05/:20/:35/:50) e do snapshot (:15/:45). Roda também ao ligar o
        # worker (Vinicius, 28/09: "pode forçar e rodar agora") — depois do
        # backlog a rodada é curta: só quem ainda não foi relido.
        cron(
            marketplace_financials_ml_cancelados,
            hour={0, 3, 6, 9, 12, 15, 18, 21},
            minute=27,
            run_at_startup=True,
            timeout=900,
        ),
        # A cada 10min ("pegar isso estantaneo", 01/09): o TikTok libera a
        # estimativa ~30-60min após a venda (caso 293707, medido ao vivo) e o
        # tick de 30min somava até mais meia hora em cima. 10min × 8 lojas ×
        # ~2 páginas ≈ 16 chamadas/tick — longe do rate limit compartilhado
        # (36009002 foi com centenas de chamadas por-pedido). Minutos {3,13,…}
        # desalinhados do financials_retry (:10/:40) e do snapshot (:15/:45);
        # o job já reconstrói o snapshot sozinho quando acha valor novo.
        cron(tiktok_unsettled_sweep, minute={3, 13, 23, 33, 43, 53}, run_at_startup=False),
        # Todo minuto (campo minute omitido = wildcard): quase sempre é só um
        # SELECT local; API do TikTok apenas quando há pedido <3h sem
        # estimativa — ver a docstring do job.
        cron(tiktok_unsettled_fast_lane, run_at_startup=False),
        # Daily Frete refund sweep — 06:20 UTC = 03:20 BRT, in the quiet
        # window after the daily sync scheduler. Per-order hook in
        # marketplace_financials handles the realtime case; this cron
        # picks up ML freight diffs that settle days later.
        cron(refunds_freight_backfill, hour=6, minute=20, run_at_startup=False),
        cron(shopee_discrepancy_check, hour={1, 5, 9, 13, 17, 21}, minute=0, run_at_startup=False),
        cron(ml_discrepancy_check, hour={2, 6, 10, 14, 18, 22}, minute=30, run_at_startup=False),
        cron(background_jobs_gc, hour=6, minute=30, run_at_startup=False),  # 03:30 BRT
        cron(sync_logs_partition_gc, day=15, hour=3, minute=0, run_at_startup=False),
        # Stubs — registered so wiring later doesn't need a worker redeploy.
        cron(alerts_cleanup, hour=6, minute=0, run_at_startup=False),  # 03:00 BRT
        # Sistema › Histórico: gatilho em tabela nova + guarda 1 ano.
        cron(historico_manutencao, hour=6, minute=40, run_at_startup=True),  # 03:40 BRT
        # Garantias: a data de entrega que apareceu ou foi corrigida (ponto 5).
        # :57, depois das varreduras da Logística (:09/:14/:29/:39/:44/:49/:59
        # fecham a hora com a entrega mais nova). Só banco, segundos.
        cron(garantias_recalcular_entrega, minute=57, run_at_startup=False),
        cron(garantias_automaticas, minute={7, 22, 37, 52}, run_at_startup=False),
        cron(garantias_contato_bling, minute={4, 14, 24, 34, 44, 54}, run_at_startup=False),
        cron(garantias_conversas_diario, hour=7, minute=43, run_at_startup=False),
        # Recontagem das pastas do MEGA (fotos/vídeos/embalagens): 04:25 BRT,
        # hora sem outro cron diário. Um mega-find por pasta (~90 pastas);
        # 40 min de teto porque o /folders do sidecar tem 30.
        cron(mega_midias_recontar, hour=7, minute=25, run_at_startup=False, timeout=2400),
        # Prévias prontas para o painel de mídias: 04:50 BRT, depois da
        # recontagem. 1ª rodada baixa o acervo (~1,3 GB de fotos e 2,9 GB de
        # vídeo, que é convertido um por vez); depois, só o novo. 2 h de teto.
        cron(mega_previas_aquecer, hour=7, minute=50, run_at_startup=False, timeout=7200),
        cron(failed_jobs_alert_scan, minute=_TWO_MIN, run_at_startup=False),
        cron(webhook_signature_alert_scan, minute={5, 35}, run_at_startup=False),
        cron(low_stock_polling, minute=_TWO_MIN, run_at_startup=False),
        cron(faturas_vencimento_scan, hour=11, minute=5, run_at_startup=False),  # 08:05 BRT
        # M-540: o resumo do dia da reserva pelos pedidos (o ERP o monta às 07:50 BRT).
        cron(reserva_pedidos_alerta_tick, hour=11, minute=15, run_at_startup=False),  # 08:15 BRT
        # M-540: a última chave vista da reserva pelos pedidos (o "não saiu" das 08:15 usa ela).
        cron(reserva_pedidos_chave_tick, minute=_TEN_MIN, run_at_startup=False),
        # Saldo das lojas pelo ERP: todo minuto, no segundo 20 (fora dos crons do minuto cheio).
        # Chave desligada = 1 GET leve; ligada = 1 SELECT e o envio do que mudou.
        cron(saldo_lojas_erp_tick, second=20, run_at_startup=False, timeout=120),
        # O armazém do item que chegou sem ele no código: todo minuto, no segundo 40.
        cron(pedido_armazem_tick, second=40, run_at_startup=False, timeout=60),
        # SSH parity: 30-min safety timeout for stuck sync advisory locks.
        # Runs every 5 minutes so the worst-case stuck duration is 35min.
        cron(sync_lock_safety_release, minute=_FIVE_MIN, run_at_startup=False),
        # Safety-net only — hooks via app.services.relink_hook handle the
        # day-to-day work. Runs at 02:00 and 14:00 UTC.
        cron(auto_import_link, hour={2, 14}, minute=0, run_at_startup=False),
        # Varredura dos vínculos (SKU trocado, anúncio sem vínculo, morto): 10:00 BRT,
        # longe da varredura de estoque da madrugada.
        cron(varredura_vinculos, hour=13, minute=0, run_at_startup=False, timeout=3 * 3600),
        # 07/12/2026 (M-618): a rede de segurança do "E" na cópia products (produto excluído no
        # cadastro do ERP), de hora em hora no :47 e só com a chave copia_marca_excluido_do_erp
        # ligada (desligada, nem lê o ERP). O CSV leva até 15 s; a 1ª volta depois de ligar marca
        # todos os que faltam e calcula o número de cada anúncio deles.
        cron(produtos_excluidos_copia_rede, minute=47, run_at_startup=False, timeout=600),
        # Conferência de preços da Tabela sozinha, de 2 em 2 h, um departamento
        # de cada vez (03/12/2026). Só enfileira (o job roda no worker_sync).
        *(
            cron(
                funcao,
                hour=_CONFERENCIA_AUTOMATICA_HORAS_UTC,
                minute=_CONFERENCIA_AUTOMATICA_MINUTO[departamento],
                run_at_startup=False,
                timeout=300,
            )
            for departamento, funcao in (
                ("celular", conferencia_automatica_celular),
                ("mala", conferencia_automatica_mala),
                ("eletro", conferencia_automatica_eletro),
            )
        ),
        # Produto criado no Bling → DaVinci sem esperar venda (29/09/2026): a cada
        # 15 min os mais novos (fora dos :00/:10/:20 de pico do Bling) e 1x por
        # dia a lista inteira (15:35 UTC = 12:35 BRT).
        cron(produtos_novos_bling_tick, minute={7, 22, 37, 52}, run_at_startup=False),
        cron(produtos_novos_bling_completo, hour=15, minute=35, run_at_startup=False, timeout=3600),
        # M-526 item 7 (06/12/2026): a linha da tela Vendas se acerta sozinha pelo cadastro, a cada
        # 5 min (:01/:06/…), para pegar o que muda no ERP (que não avisa o Postgres). Quase sempre
        # só lê (~2.800 produtos); antes da carga da M-526 gravada, nem lê. Quem grava no cadastro
        # do DaVinci adianta pela fila da tela (WorkerSettingsUI). M-549: no mesmo ciclo, LOGO
        # ANTES, a queima de estoque (o Vendas que desliga com o Disponível ≤ 0 e religa quando
        # volta peça) — `vendas_linhas_ciclo` roda as duas, uma depois da outra.
        cron(vendas_linhas_ciclo, minute=set(range(1, 60, 5)), run_at_startup=False, timeout=300),
        # Prévia 113 (M-617, 07/12/2026): o produto excluído no ERP (que não avisa) sai das outras
        # tabelas — o vigia lê o CSV do ERP a cada minuto e põe os novos "deleted" na fila da tela.
        # O CSV pode levar até 120 s (TIMEOUT_ERP): o prazo cobre a leitura inteira.
        cron(produtos_excluidos_vigia, minute=set(range(60)), run_at_startup=False, timeout=150),
        # Vigia da soma por família: 9h20 e 16h20 BRT. Estava só na lista de
        # funções, sem cron — nunca tinha rodado (auditoria de 28/09/2026).
        cron(vigia_estoque_familia_tick, hour={12, 19}, minute=20, run_at_startup=False),
        # Marketing module (per-platform/department) — every quarter-hour
        # per enabled MarketingAccount.
        cron(marketing_agent_cycle, minute={0, 15, 30, 45}, run_at_startup=False),
        # Marketing: pull live ML + Amazon ad data every half-hour at :05
        # and :35 (Shopee is NOT included — see marketing_shopee_tick).
        cron(marketing_full_sync, minute={5, 35}, run_at_startup=False),
        # 10:47, 13:47 e 17:47 BRT: o ML fecha o dia às 10:00 e a coleta acima já passou duas
        # vezes. A primeira divide; as outras só o que falhou ou mudou.
        cron(
            marketing_ads_ml_centros,
            hour={13, 16, 20},
            minute=47,
            run_at_startup=False,
            timeout=1800,
        ),
        # Marketing: schedule reconciler (BRT windows → outbox) every minute.
        # Runs HERE on the always-on central server because it only WRITES to
        # the marketing_commands outbox — no marketplace API call — so it isn't
        # bound by the Shopee/ML partner throttle that pins the consumer to the
        # agent node. It enqueues 'browser' commands (Shopee → local marionete
        # via /agent/lease) and 'api' commands (ML/Amazon → agent-node consumer).
        cron(marketing_reconcile_schedules, run_at_startup=False),
        # Marketing: Oferta Relâmpago (Shopee flash-sale) — enfileira a
        # duplicação diária às 01:00 BRT = 04:00 UTC (o worker roda em UTC).
        # Igual ao reconciler, só ESCREVE no outbox (comandos 'browser' pra
        # marionete local via /agent/lease), então roda aqui no central.
        cron(marketing_flash_duplicate, hour=4, minute=0, run_at_startup=False),
        # Robô de postagem dos criativos (Marketing × Redes Sociais). Roda no
        # central: quem publica é o SERVIDOR, pela Graph API oficial — nada
        # disso passa pelo executor do Mac (que existe só porque a API de Ads
        # da Shopee é bloqueada). Mac desligado às 19h = post agendado perdido.
        # A agenda vira fila a cada minuto…
        cron(marketing_postagens_promover, run_at_startup=False),
        # …e o publicador também roda a cada minuto. `timeout=1200` com folga
        # sobre o teto do upload (600s) + o poll da transcodificação (300s):
        # o job precisa TERMINAR por conta própria, porque um kill do arq no
        # meio da chamada que publica deixa a postagem sem resposta. O próprio
        # laço para em `_ORCAMENTO_TICK` e devolve o que não deu tempo.
        # Dois ticks se sobreporem é inofensivo: cada um reserva linhas
        # diferentes (SKIP LOCKED no `proximas_para_publicar`).
        cron(marketing_postagens_publicar, run_at_startup=False, timeout=1200),
        # Resposta de DM: mesmo tick de 1 minuto, pelo mesmo motivo —
        # mensagem é reativa e o cliente está esperando agora.
        cron(dm_responder_pendentes, run_at_startup=False, timeout=300),
        # Atendimento unificado (25/09/2026): leitura das lojas nos minutos
        # ímpares (longe do :00/:30 dos crons de token; a trava por canal põe
        # uma rodada por vez em cada loja), a sugestão da IA a cada minuto
        # (mensagem é reativa; a trava da rodada no Redis põe uma de cada vez)
        # e o alerta de prazo a cada 15. Os três saem na hora com o seu
        # setting desligado.
        cron(
            atendimento_sincronizar,
            minute=_ATENDIMENTO_MINUTOS,
            run_at_startup=False,
            timeout=300,
        ),
        cron(atendimento_rascunhos, run_at_startup=False, timeout=300),
        # A Caixa Humano (09/10/2026): a triagem a cada minuto (só banco, sem
        # modelo). `timeout=120` < a trava da rodada (150 s); a rodada para
        # sozinha aos 90 s (`humano.ORCAMENTO_S`) e o resto fica para a próxima.
        cron(atendimento_humano, run_at_startup=False, timeout=120),
        cron(atendimento_prazos, minute={0, 15, 30, 45}, run_at_startup=False, timeout=120),
        # A ponte da Central de e-mail (08/10/2026): a cada minuto; sem caixa
        # com a ponte ligada, não faz nada.
        cron(mail_ponte, run_at_startup=False, timeout=240),
        # O índice da aba E-mail › Caixas (09/10/2026): a cada minuto, só o que
        # falta, em lotes. No SEGUNDO 30 (os outros crons deste worker, a ponte
        # entre eles, começam no segundo 0) e a volta para em ~25 s, antes do
        # minuto seguinte; o timeout é a folga.
        cron(mail_caixa_indice, second={30}, run_at_startup=False, timeout=120),
        # Índice de pedidos/avaliações da Shopee para o cartão "Cliente": de
        # hora em hora, janela de 2 h (uma rodada que falha não deixa buraco).
        cron(atendimento_indexar_pedidos, minute={22}, run_at_startup=False, timeout=1200),
        # Os não pagos do TikTok para o brinde (05/11/2026): o interruptor é próprio.
        cron(atendimento_tiktok_nao_pagos, minute={7, 37}, run_at_startup=False, timeout=300),
        # Comunicador (01/10/2026): reclamações/devoluções da plataforma no
        # :06… e a etiqueta no :08… (ver _ATENDIMENTO_RECLAMACOES_MINUTOS).
        # `timeout=540` = a trava da rodada das reclamações (9 min): o job
        # morto pelo arq não deixa a trava viva por cima da próxima rodada.
        cron(
            atendimento_reclamacoes,
            minute=_ATENDIMENTO_RECLAMACOES_MINUTOS,
            run_at_startup=False,
            timeout=540,
        ),
        cron(
            atendimento_etiquetas,
            minute=_ATENDIMENTO_ETIQUETAS_MINUTOS,
            run_at_startup=False,
            timeout=600,
        ),
        # Avaliações (02/10/2026) no :12/:42. `timeout=1500` = a trava da
        # rodada (25 min): o job morto pelo arq não deixa a trava viva por
        # cima da próxima rodada.
        cron(
            atendimento_avaliacoes,
            minute=_ATENDIMENTO_AVALIACOES_MINUTOS,
            run_at_startup=False,
            timeout=1500,
        ),
        # Carrinho dos sites (:14/:44) e redes sociais (:09/:24/:39/:54),
        # 02/10/2026. Os dois saem na hora com o seu interruptor desligado.
        # `timeout` = a trava da rodada no Redis (carrinho 9 min < 10; redes
        # 14 min < 15): o job morto pelo arq não deixa a trava viva por cima
        # da próxima rodada.
        cron(
            atendimento_carrinhos,
            minute=_ATENDIMENTO_CARRINHOS_MINUTOS,
            run_at_startup=False,
            timeout=600,
        ),
        cron(
            atendimento_redes,
            minute=_ATENDIMENTO_REDES_MINUTOS,
            run_at_startup=False,
            timeout=840,
        ),
        # Zap (19/10/2026): a rede de 1 min do processador (o job do webhook é o
        # caminho rápido). No SEGUNDO 45 — os outros crons deste worker começam
        # no 0 e o índice da Caixa no 30. `timeout=120` = a trava da rodada.
        # Sai na hora com a leitura do Zap desligada.
        cron(atendimento_zap_varrer, second={45}, run_at_startup=False, timeout=120),
        # Zap (27/10/2026, Onda 4): a saúde e os alarmes a cada 15 min (:02,
        # :17, :32, :47, no segundo 20 — fora do :00 dos outros e do :45 do
        # varrer) e a retenção uma vez por dia (04:50 UTC = 01:50 em SP, a
        # madrugada). `timeout` = a trava da rodada da saúde (14 min).
        cron(
            atendimento_zap_saude,
            minute={2, 17, 32, 47},
            second={20},
            run_at_startup=False,
            timeout=840,
        ),
        cron(atendimento_zap_limpeza, hour={4}, minute={50}, run_at_startup=False, timeout=1200),
        # Mensagens automáticas (05/10/2026) nos minutos pares. `timeout=110`
        # = a trava da rodada no Redis: o job morto pelo arq não deixa a
        # trava viva por cima da próxima. Sai na hora com o interruptor
        # (`ATENDIMENTO_AUTOMACOES_ATIVA`) desligado.
        cron(
            atendimento_automacoes,
            minute=_ATENDIMENTO_AUTOMACOES_MINUTOS,
            run_at_startup=False,
            timeout=110,
        ),
        # Troca de lote automática (item 4, 08/10/2026) no :03…. `timeout=540`
        # = a trava da rodada no Redis: o job morto pelo arq não deixa a trava
        # viva por cima da próxima rodada; e nenhuma troca começa depois de
        # 6 min (`troca_lote_auto.ORCAMENTO_S`), então o arq não mata o job
        # no meio de uma. Sai na hora com as chaves da troca desligadas.
        cron(
            atendimento_troca_lote,
            minute=_ATENDIMENTO_TROCA_LOTE_MINUTOS,
            run_at_startup=False,
            timeout=540,
        ),
        # O brinde automático (07/12/2026), no segundo 30 dos minutos pares.
        # `timeout=300` = a trava da rodada no Redis; nenhum pedido começa depois de
        # 15 s, então o arq não mata o job no meio de um PUT. Sai na hora com a chave
        # `atendimento_brinde_auto` desligada.
        cron(
            atendimento_brinde_auto,
            minute=_ATENDIMENTO_BRINDE_AUTO_MINUTOS,
            second=30,
            run_at_startup=False,
            timeout=300,
        ),
        # O agente (20/10/2026, ver _ATENDIMENTO_PARES_MINUTOS): os pares de
        # hora em hora (até 500 conversas por rodada; cerca de 42 por hora em
        # produção), os sites da marca de madrugada (cerca de 57 páginas a 1
        # por segundo) e o replay noturno — uma tentativa só (cada uma chama o
        # modelo). Os três saem na hora com o seu interruptor desligado.
        cron(
            atendimento_indexar_pares,
            minute=_ATENDIMENTO_PARES_MINUTOS,
            run_at_startup=False,
            timeout=600,
        ),
        # O banco de respostas (13/11/2026): de hora em hora; a carga do histórico cabe
        # numa rodada (teto de 40 mil conversas e 5 min; o que sobrar vai na próxima).
        cron(
            atendimento_indexar_banco,
            minute=_ATENDIMENTO_BANCO_MINUTOS,
            run_at_startup=False,
            timeout=600,
        ),
        # O juiz da edição (13/11/2026): até 80 decisões por rodada.
        cron(
            atendimento_julgar_edicoes,
            minute=_ATENDIMENTO_JUIZ_MINUTOS,
            run_at_startup=False,
            timeout=900,
        ),
        # O aviso dos envios sozinhos de assunto sensível (13/11/2026).
        cron(
            atendimento_alertas_sensiveis,
            minute=_ATENDIMENTO_ALERTA_SENSIVEL_MINUTOS,
            run_at_startup=False,
            timeout=120,
        ),
        # A análise do dia das métricas por equipe (13/11/2026).
        cron(
            atendimento_analise_diaria,
            hour=_ATENDIMENTO_ANALISE_HORA,
            minute=_ATENDIMENTO_ANALISE_MINUTO,
            run_at_startup=False,
            timeout=300,
        ),
        cron(
            atendimento_sites_marca,
            hour={_ATENDIMENTO_SITES_MARCA_HORA_UTC},
            minute={_ATENDIMENTO_SITES_MARCA_MINUTO},
            run_at_startup=False,
            timeout=300,
        ),
        cron(
            atendimento_replay_agente,
            hour={_ATENDIMENTO_REPLAY_HORA_UTC},
            minute={_ATENDIMENTO_REPLAY_MINUTO},
            run_at_startup=False,
            timeout=3600,
            max_tries=1,
        ),
        # Reconciliação a cada 10 min, no :05 (longe do congestionamento do
        # :00): postagem presa é CONSULTADA, nunca retentada.
        cron(
            marketing_postagens_reconciliar,
            minute={5, 15, 25, 35, 45, 55},
            run_at_startup=False,
            timeout=300,
        ),
        # Métricas dos vídeos publicados (24/09/2026). A da noite, às 23:47
        # BRT (02:47 UTC), lê tudo: o retrato do dia D fica sendo o número do
        # fim de D, e "views ganhas por dia" cai no dia certo. Nas outras 23
        # horas, no mesmo :47, o passe curto lê o vídeo que ainda não tem
        # número (vídeo novo ganha número em até 1 hora, não 16) e retenta a
        # falha recente — reler o resto de hora em hora não traz informação.
        # `timeout=1800` na da noite: uma pausa de 1 s entre páginas do TikTok
        # e até 600 posts. A trava no Redis põe uma rodada por vez.
        # `max_tries=7`: travada, a da noite levanta Retry(defer=300) — e o
        # `cron()` do arq tem max_tries=1 por padrão (o 3 do WorkerSettings
        # não vale pra cron), então o Retry morria sem rodar e o dia ficava
        # sem o retrato do fim. 6 retentativas de 5 min = 30 min, o TTL da
        # trava: nem trava órfã (worker morto no deploy) fica sem a noite.
        cron(
            marketing_postagens_metricas,
            hour={_metricas.HORA_NOTURNA_UTC},
            minute={_metricas.MINUTO_COLETA},
            run_at_startup=False,
            timeout=1800,
            max_tries=7,
        ),
        cron(
            marketing_postagens_metricas_recentes,
            hour=set(range(24)) - {_metricas.HORA_NOTURNA_UTC},
            minute={_metricas.MINUTO_COLETA},
            run_at_startup=False,
            timeout=600,
        ),
        # Publicação autônoma: de hora em hora, no minuto 2. A grade é horária
        # (18h, 19h…), então rodar mais vezes não adianta — e cada passada
        # varre os criativos de todas as marcas ligadas.
        cron(marketing_autopostagem, minute={2}, run_at_startup=False, timeout=300),
        # Marketing: Shopee round-robin MOVED to the agent-node block below —
        # only the dedicated machine (MARKETING_AGENT_NODE=1) talks to Shopee
        # Ads, so the central server never competes on the same partner-id
        # throttle (which would rate-limit both).
        # Snapshot de margem: backstop de rebuild_all a cada 30 min (:15/:45,
        # fora do pico de crons em :00). RE-ADICIONADO porque o refresh
        # per-ingest agora pula re-syncs (bling_orders._DEFER_MARGEM_REFRESH_
        # EVENTS) — sem este cron, a mudança de status de um pedido re-sincado
        # só chegaria ao snapshot quando alguém abrisse a página /margem
        # (que também reconstrói, throttle 5min). Este cron garante a
        # propagação em períodos ociosos. Serializado pelo advisory lock.
        # Desde 25/09 é a rodada do Robô da Margem (Ouvidoria): o tick
        # reconstrói e, fora do `desligado`, o robô segura/reprova e o fiscal
        # confere — ver vigia_margem_tick / vigia_margem_sweep.
        cron(vigia_margem_tick, minute={15, 45}, run_at_startup=False),
        # Reavaliação dos reprovados (e, desde 02/12/2026, dos segurados por
        # margem baixa) pelo robô: de hora em hora, em :35 — fora
        # do :15/:45 (snapshot + hold), do :10/:40 (retry do financeiro) e do
        # :20 (period sync). Rebusca financeiro + Bling por pedido; poucos
        # candidatos (≈10 reprovações automáticas/dia). Ver margem_auto_hold.
        # Obedece o modo do Robô da Margem (desligado = não revisa); o que ela
        # libera entra na contagem da rodada seguinte (pela auditoria).
        cron(margem_reavaliar_reprovados, minute=35, run_at_startup=False, timeout=600),
        # Cron `check_marketplace_shipped_orders` MOVIDO pra
        # WorkerSettingsMarketplace (fila `davinci_marketplace`). Função
        # continua em `functions` deste worker como fallback (enqueue
        # manual via /admin/run-job pega aqui também). Em pico, cron
        # disputava fila com webhooks de marketplace e atrasava 15-20
        # min mesmo configurado a cada 5.
        # Safety-net: re-sincroniza pedidos suspeitos de stale (webhooks
        # perdidos do Bling) a cada 10 min. Refetch via ingest_bling_order_run.
        cron(bling_orders_safety_net_tick, minute=_TEN_MIN, run_at_startup=False),
        # Varredura por período: de hora em hora (:20) lista pedidos
        # alterados nas últimas 2h (dataAlteracao) e re-ingere. Pega webhooks
        # perdidos de QUALQUER transição (situação-agnóstica), inclusive as
        # que a safety-net não cobre (ex.: 15 → devolução).
        cron(bling_orders_period_sync_tick, minute={20}, run_at_startup=False),
        # Varredura DIÁRIA por data de emissão (09:30 UTC = 06:30 BRT): lista
        # todos os pedidos do dia no Bling e ingere os AUSENTES do banco
        # (insert) ou com situação divergente (update). Pula presentes e
        # inalterados. Única rede que recupera pedido cujo ingest falhou e
        # nunca entrou (Bling 500 / transação envenenada).
        cron(bling_orders_daily_backfill_tick, hour=9, minute=30, run_at_startup=False),
        # Re-drive (5 min) dos ingests de pedido que esgotaram os retries do
        # arq: re-enfileira os BackgroundJob(ingest_bling_order) FAILED pelo
        # bling_id do payload (sem re-listar o Bling), com teto de tentativas.
        # Recuperação em minutos em vez de esperar o backfill diário.
        cron(ingest_orders_retry_sweep, minute=_FIVE_MIN, run_at_startup=False),
        # Auto-enfileirador de NF: varre Shopee/TikTok "Em aberto" a cada
        # 2 min, confere estoque e enfileira a importação avulsa sozinho
        # (fundindo o backlog pending num arquivo só por faturador).
        # Inerte enquanto NF_AUTO_ENFILEIRAR não estiver true no .env.
        cron(nf_auto_enfileirar_tick, minute=_TWO_MIN, run_at_startup=False),
        # Recuperador de NF: retry de failed (teto 3 tentativas), destrava de
        # lease preso (>45min) e re-encadeamento de 'processando' órfão. Mesma
        # flag NF_AUTO_ENFILEIRAR — inerte enquanto não estiver true no .env.
        cron(nf_recuperar_tick, minute=_FIVE_MIN, run_at_startup=False),
        # Prioridade de estoque (a do produto, no Estoque — M-293; antes a
        # coluna Prioridade da Tabela de Preços):
        # troca o SKU do pedido "Em aberto" pra tag prioritária logo que ele
        # cai — antes de margem/NF. Minutos ÍMPARES = a cada 2 min (Eduardo
        # 28/08: "nao da pra diminuir esse tempo de 10 min"; o espelho chega
        # via webhook em segundos, então o cron era o gargalo), fora de fase
        # dos crons pesados dos minutos pares. Tick sem candidato = 2 SELECTs
        # leves e ZERO chamadas ao Bling. SEM flag (coluna vazia = no-op); os
        # ganchos do enfileirar (auto e manual) cobrem a hora da NF de
        # qualquer jeito.
        cron(prioridade_estoque_tick, minute=set(range(1, 60, 2)), run_at_startup=False),
        # Conferência das entradas de devolução que o Bling respondeu com erro
        # depois de receber (0421): minutos pares, 1 SELECT quando não há nada.
        cron(
            devolucao_estoque_conferir_tick,
            minute=set(range(0, 60, 2)),
            run_at_startup=True,
            timeout=300,
        ),
        # Manutenção das compensações de kit (retry, estorno de cancelado,
        # aviso): 2×/hora em :16/:46, minutos livres. Sem pendência = SELECTs.
        cron(prioridade_estoque_estorno_tick, minute={16, 46}, run_at_startup=False),
        # Transferir estoque (Controle de Estoque, 05/11): termina as pernas
        # paradas (conferência no extrato, entrada recusada). Minutos ímpares,
        # fora da conferência das devoluções; 1 SELECT quando não há nada.
        cron(
            estoque_transferencia_tick,
            minute=set(range(1, 60, 2)),
            run_at_startup=True,
            timeout=600,
        ),
        # "Incluir" do Produtos 2 (M-43, 25/11): termina as entradas avulsas
        # paradas (pendente esquecida, conferência no extrato). Minutos ímpares
        # como a transferência; 1 SELECT quando não há nada. M-252: também as
        # saídas manuais do painel de estoque (mais 1 SELECT).
        cron(
            estoque_entrada_tick,
            minute=set(range(1, 60, 2)),
            run_at_startup=True,
            timeout=600,
        ),
        # "Trocar a tag" do Produtos 2 (M-46, revisão C4 de 25/11): reconfere
        # no Bling os itens "sem_confirmacao" das últimas 24 h (só GET). Nos
        # mesmos minutos da entrada; 1 SELECT quando não há nada.
        cron(
            produto_troca_tag_tick,
            minute=set(range(1, 60, 2)),
            run_at_startup=True,
            timeout=600,
        ),
        # "Copiar produto" do Produtos 2 (M-244, 02/12): termina a limpeza da linha antiga do
        # excluído que parou no meio (uma vez só). Minutos pares; 1 SELECT quando não há nada.
        cron(
            produto_copia_tick,
            minute=set(range(0, 60, 2)),
            run_at_startup=True,
            timeout=600,
        ),
        # Flex por anúncio (projeto Flex, etapa 3): de flex_intervalo_min em
        # flex_intervalo_min (padrão 15 → :12/:27/:42/:57). Com
        # flex_modo=desligado (o padrão) o tick sai na hora. O critério "o .sp
        # zerou → Flex desligado em até X min" é este intervalo; o gancho do
        # pedido Flex (flex_reavaliar_run) só acelera o desligar.
        cron(flex_motor_tick, minute=_minutos_flex(), run_at_startup=False, timeout=900),
        # Passe rápido da Shopee (07/12/2026): 5 e 10 min depois de cada rodada
        # (sem ele quando a rodada já ocupa esses minutos — `_crons_flex_rapida`).
        *_crons_flex_rapida(),
        # M-365: em :36, entre a rodada de :27 (4 a 8 min) e a de :42.
        cron(flex_tag_conta_tick, minute=36, run_at_startup=False, timeout=900),
        # Vigia de importação (robô da Ouvidoria: pedido pago no ML/Shopee/
        # TikTok/Amazon que não caiu no Bling → ocorrência + Threema). 1×/hora
        # em :09 (minuto livre) — Vinicius, 22/09: de 30 em 30 min era mais
        # do que a operação precisa; `cadencia_texto` do robô descreve isto.
        cron(vigia_importacao_tick, minute=9, run_at_startup=False),
        # Os outros 6 robôs da Ouvidoria (aprovados em 22/09). Minutos fora de
        # fase dos crons pesados e, quando o robô lê o que outro job acabou de
        # gravar, DEPOIS dele: credenciais 1×/h em :21 (uma chamada barata por
        # conta); pedido do Bling que não entra a cada 15 min; Correios 2 min
        # depois do logistica_track_sync (:05/:20/:35/:50); comandos de Ads a
        # cada 10 min em :06… (só banco, e fora dos minutos do espelho de NF-e
        # abaixo, que é :04…); Chamados em :27/:57, 2 min depois da réplica
        # automática (:25). O Robô da Margem roda em :15/:45 no bloco do
        # snapshot de margem (acima): a rodada dele É o rebuild → hold →
        # conferência. `cadencia_texto` de cada RoboDef descreve estes
        # minutos pra tela — mexer aqui é mexer lá.
        cron(vigia_credenciais_tick, minute=21, run_at_startup=False),
        cron(vigia_ingest_bling_tick, minute={3, 18, 33, 48}, run_at_startup=False),
        cron(vigia_correios_tick, minute={7, 22, 37, 52}, run_at_startup=False),
        cron(
            vigia_marketing_comandos_tick,
            minute={6, 16, 26, 36, 46, 56},
            run_at_startup=False,
        ),
        # Robô do Melhor Envio: a cada 10 min em :09… (só banco).
        cron(
            vigia_robo_melhorenvio_tick,
            minute={9, 19, 29, 39, 49, 59},
            run_at_startup=False,
        ),
        # Robô de leitura de chamados: a cada 10 min em :03… (só banco).
        cron(
            vigia_robo_leitura_tick,
            minute={3, 13, 23, 33, 43, 53},
            run_at_startup=False,
        ),
        # Vigia de Etiquetas: a cada 10 min em :01… (só banco).
        cron(
            vigia_etiquetas_tick,
            minute={1, 11, 21, 31, 41, 51},
            run_at_startup=False,
        ),
        # Vigia de Nota Cheia: 1×/h em :08, 4 min depois do espelho das NF-e
        # (pos_vendas_notas_sync em :04…) — a das 07:08 é a que cobra o dia.
        cron(vigia_nota_cheia_tick, minute=8, run_at_startup=False, timeout=600),
        # Vigia do Flex (Ouvidoria): :24/:54, uns 12 min depois das rodadas do
        # Flex de :12/:42 — o que segue ligado errado depois delas é o preso.
        cron(vigia_flex_tick, minute={24, 54}, run_at_startup=False, timeout=300),
        # Lista de anúncios da Shopee a cada 1h30 (Vinicius, 12/11/2026):
        # 00:46, 02:16, 03:46, 05:16… (UTC) — 11 min antes de uma rodada do
        # Flex (:57/:27), que já lê os anúncios novos.
        cron(
            shopee_anuncios_import_tick,
            hour={0, 3, 6, 9, 12, 15, 18, 21},
            minute=46,
            run_at_startup=False,
            timeout=1800,
            name="cron:shopee_anuncios_import_a",
        ),
        cron(
            shopee_anuncios_import_tick,
            hour={2, 5, 8, 11, 14, 17, 20, 23},
            minute=16,
            run_at_startup=False,
            timeout=1800,
            name="cron:shopee_anuncios_import_b",
        ),
        # Vigia de Conciliação: 07:00 BRT (10:00 UTC), depois da rodada de madrugada.
        cron(vigia_conciliacao_tick, hour=10, minute=0, run_at_startup=False, timeout=600),
        # Relatório da Denúncia (Ouvidoria): de hora em hora em :10 — manda o de ontem a
        # partir das 07:10 BRT, uma vez (o fechar de :07 congela o dia antes).
        cron(denuncia_relatorio_threema_tick, minute=10, run_at_startup=False, timeout=300),
        # Robô Jurídico (Ouvidoria): 07:30 BRT (10:30 UTC) — confere a atualização das 06:00.
        cron(robo_juridico_tick, hour=10, minute=30, run_at_startup=False, timeout=300),
        # Chamado de frete do ML (Ouvidoria, 17/11/2026): de hora em hora em :50 — a
        # rodada das 06:50 UTC (03:50 BRT) já pega o que o backfill das 03:20 lançou.
        cron(chamado_frete_ml_tick, minute=50, run_at_startup=False, timeout=600),
        # Jurídico: 06:00 BRT (09:00 UTC) — pedido de leitura ao Mac mini (Diário + Jusbrasil)
        cron(juridico_pedido_tick, hour=9, minute=0, run_at_startup=False, timeout=120),
        cron(conciliacao_amazon_csv_tick, hour=9, minute=0, run_at_startup=False, timeout=120),
        # Conciliação (14/10/2026, Vinicius: "é tudo do dia anterior; uma vez só de
        # madrugada"): UMA rodada por dia. 06:00 BRT pede o extrato de ontem ao
        # Mercado Pago e, a cada 10 min até 08:50, lê o arquivo quando fica pronto
        # (e recalcula); 06:12 lê as cobranças novas da fatura do ML (incremental,
        # 13 s entre chamadas) e recalcula. Depois disso nada muda até o dia seguinte,
        # a não ser pelo botão "sincronizar agora".
        cron(
            conciliacao_extrato_tick,
            hour={9, 10, 11},
            minute={0, 10, 20, 30, 40, 50},
            run_at_startup=False,
            timeout=900,
        ),
        cron(conciliacao_fatura_tick, hour=9, minute=12, run_at_startup=False, timeout=1500),
        # Espelho das NF-e das contas de emissão (página Pós Vendas). As
        # contas bling_notas são apps OAuth próprios — rate independente do
        # app principal; o custo por rodada é 1-2 páginas de lista por conta
        # + até 80 detalhes (teto no service).
        cron(pos_vendas_notas_sync, minute={4, 14, 24, 34, 44, 54}, run_at_startup=False),
        # NFS-e pela NFE.io (aba Emissão de Serviço, 29/09/2026): conferência
        # das notas em andamento (só GET; sem nota pendente = 1 SELECT) e a
        # releitura diária das empresas ligadas (ambiente, certificado).
        cron(nfse_nfeio_reconciliar, minute=_TWO_MIN, run_at_startup=False, timeout=600),
        # 09:40 UTC = 06:40 de SP (os crons do worker rodam em UTC).
        cron(nfse_nfeio_sync_empresas, hour=9, minute=40, run_at_startup=False, timeout=600),
    ]
    # Marketing agent-node crons (Shopee sync + command consumer + schedule
    # reconciler) are NOT registered here — they run ONLY on the dedicated
    # machine via `WorkerSettingsMarketingAgent` below, which the central
    # server never launches. That's what keeps a single machine on the
    # Shopee partner-id throttle. (marketing_full_sync = ML/Amazon stays here.)
    # Mantido em 10 (conservador). O gargalo real do ingest não é a
    # concorrência e sim o refresh do snapshot verificar_margem, agora
    # SERIALIZADO por advisory lock (verificar_margem._REFRESH_LOCK_KEY) — subir
    # max_jobs só empilharia conexões esperando o lock. O financeiro real saiu
    # pra fila/worker dedicados (WorkerSettingsFinancials), então estes 10 slots
    # ficam só com ingest + crons + sync_product_run.
    # 22/09: os 6 robôs da Ouvidoria entraram aqui. Cada sweep deles segura
    # DUAS conexões enquanto roda (uma sessão só pro advisory lock, porque a de
    # trabalho commita, + a de trabalho), e os minutos acima foram escolhidos
    # pra no máximo um deles cair em cada minuto. Se mais robôs entrarem, é
    # este par de conexões por sweep que tem que ser contado antes de mexer no
    # max_jobs.
    max_jobs = 10
    job_timeout = 1800
    keep_result = 3600
    max_tries = 3
    retry_jobs = True
    on_startup = startup
    on_shutdown = shutdown


class WorkerSettingsUI:
    """Worker dedicado pra jobs disparados pela UI — baixa latência,
    apenas 2 funções (criar kit no Bling + enviar produto pro Bling).
    Roda em paralelo ao WorkerSettings (fila default) — assim clicks
    do operador não esperam pelos 17+ min de backlog de webhooks.

    Sem cron_jobs (todos os crons rodam no worker default)."""

    redis_settings = RedisSettings.from_dsn(_settings.arq_redis_url)
    functions = [
        sync_import_product_to_bling_job,
        create_bling_kit_for_mark_job,
        # Lote de importação grande (40+ items) leva ~2-3 min com o rate
        # limit do Bling (~3 req/s) — o job_timeout global de 60s matou os
        # pushes dos lotes ML27/ML28 em 3/ago (TimeoutError aos 21 items).
        func(push_lote_stock_to_bling_job, timeout=1800),
        # "Atualizar agora" da tela Desempenho (24/09/2026). Aqui e não na
        # default porque a default pode estar horas atrás dos webhooks, e o
        # clique espera a resposta em minutos. `timeout=600` porque o 60s da
        # fila mataria a leitura: são até 120 posts, com 1 s entre páginas do
        # TikTok.
        func(marketing_postagens_metricas_agora, timeout=600),
        # Botão Atualizar da aba Chamados (09/11/2026): a leitura pela API de
        # todos os abertos passa fácil do 60 s da fila.
        func(chamados_atualizar_api, timeout=chamados_atualizar.TIMEOUT_JOB_S),
        # M-526 item 7 (06/12/2026): o acerto da linha da tela Vendas logo depois de uma gravação
        # no cadastro (PUT /api/produto-regras/{sku}); um job por rajada (o mesmo id), sem
        # resultado guardado (senão o id ficaria preso por 1 h) e sem repetir (o cron de 5 min do
        # worker default refaz).
        func(vendas_linhas_acerto, timeout=240, keep_result=0, max_tries=1),
        # Prévia 113 (M-617, 07/12/2026): depois de um produto excluído no ERP (o vigia de 1 min
        # do worker default enfileira, `produtos_excluidos_vigia`). Sem repetir: cada parte tenta
        # de novo por dentro e o que ficar a rede de segurança dela pega.
        func(produtos_excluidos_no_erp, timeout=600, max_tries=1),
    ]
    queue_name = ARQ_UI_QUEUE
    # Concorrência baixa — jobs UI são curtos (1-2 chamadas Bling) e
    # vêm em rajadas pequenas. 5 paralelos cobre pico sem encher rate
    # limit do Bling.
    max_jobs = 5
    # 60s é mais que suficiente — POST + PUT + supplier_link no Bling
    # leva ~5s no happy path. Erro/timeout no Bling vai pro retry.
    job_timeout = 60
    keep_result = 3600
    max_tries = 3
    retry_jobs = True
    on_startup = startup
    on_shutdown = shutdown


class WorkerSettingsZap:
    """SÓ NO LOCALHOST (27/10/2026, Onda 3 — docs/zap/desenho.md §11.1): o worker
    MÍNIMO do Zap, no molde do `WorkerSettingsUI`.

    No ambiente local do Atendimento (`docker-compose.atend-local.yml`, que
    não vai para o git) subir o `WorkerSettings` ligaria TODOS os crons contra
    o banco local; este só tem o processador da caixa de entrada, o baixador
    de mídia e o `varrer` do Zap. Escuta a fila DEFAULT (é nela que o webhook
    e o `varrer` enfileiram): no localhost não há outro worker nela, e um job
    de outra função que cair aqui é recusado pelo arq (função desconhecida).
    O volume de uploads TEM de ser o mesmo da api (`atend_uploads`): a mídia
    que ele baixa é a que a rota da api serve. Em produção quem roda tudo
    isso é o `WorkerSettings` (fila default); esta classe não é usada lá.
    """

    redis_settings = RedisSettings.from_dsn(_settings.arq_redis_url)
    functions = [
        func(atendimento_zap_processar, timeout=120),
        func(atendimento_zap_baixar_midia, timeout=300),
    ]
    cron_jobs = [
        cron(atendimento_zap_varrer, second={45}, run_at_startup=False, timeout=120),
    ]
    max_jobs = 4
    job_timeout = 300
    keep_result = 3600
    # Sem retentativa do arq: o backoff é o da própria mídia/evento.
    max_tries = 1
    on_startup = startup
    on_shutdown = shutdown


class WorkerSettingsMarketplace:
    """Worker dedicado pro cron `check_marketplace_shipped_orders`
    (sweeps de 21/83965 → 15 quando marketplace confirma envio). Antes
    rodava no default e disputava com 100+ webhooks/min em pico —
    tick atrasava 15-20 min mesmo configurado a cada 5.

    Sweeps `bling_orders` em etiqueta enviada (21; 83965 legado) contra
    o estado de envio do marketplace. Marketplace SHIPPED → Bling 15 +
    stamp em_andamento_data → pedido sai da fila do estoque.
    """

    redis_settings = RedisSettings.from_dsn(_settings.arq_redis_url)
    functions = [
        check_marketplace_shipped_orders,
        # Motor rápido da Logística (pendentes do painel + regras da aba
        # Status). Saiu do worker default em 15/09: lá ficava na fila atrás dos
        # syncs financeiros (10 slots) e morria em cada deploy — a tela só
        # atualizava quando alguém clicava. 15 min de timeout por função (o
        # global de 120s é curto pra 100 linhas × 4 marketplaces).
        func(logistica_recarregar, timeout=900),
    ]
    cron_jobs = [
        # `run_at_startup=True`: o worker é recriado a cada deploy (~25×/dia) e
        # sem isso a tela ficava até 5 min sem atualizar depois de publicar.
        # A trava no redis impede dois motores ao mesmo tempo.
        cron(
            logistica_recarregar,
            minute={2, 7, 12, 17, 22, 27, 32, 37, 42, 47, 52, 57},
            run_at_startup=True,
            timeout=900,
        ),
        # A CADA MINUTO (era a cada 5). O operador reclamava que o pedido
        # já aparecia enviado no marketplace e só entrava no Controle de
        # Estoque "muito tempo depois": os 5 min de cron eram o piso, e o
        # sweep leva ~15-25s pra 200 candidatos (Shopee/TikTok em lote de
        # 50, ML/Amazon com 6 consultas em paralelo). Overlap de ticks é
        # barrado pelo advisory lock em marketplace_shipment_check.
        # 300 s (21/10): com a fila do Bling a 2,5/s, uma rajada de PATCH de
        # enviados no pico passava dos 120 s padrão.
        cron(check_marketplace_shipped_orders, run_at_startup=False, timeout=300),
        # Temu (21/10): sem API da Temu — o rastreio vem do 17track pelo código
        # da etiqueta. A cada 15 min basta (a leitura é de graça; o registro
        # custa 1 crédito por pedido, só na 1ª vez). :04/:19/:34/:49 ficam
        # fora dos slots do recarregar da Logística acima.
        cron(temu_envio_sweep, minute={4, 19, 34, 49}, run_at_startup=False, timeout=600),
        # AliExpress (27/10): a mesma rodada, com os Correios da etiqueta.
        # :09/:24/:39/:54 também ficam fora dos slots da Logística e da Temu.
        cron(aliexpress_envio_sweep, minute={9, 24, 39, 54}, run_at_startup=False, timeout=600),
        # Agenda de envio das contas ML (30/11): a cada 15 min (:14/:29/:44/:59,
        # fora dos slots acima). O robô de envio usa a guardada no banco — nada
        # de leitura no ML dentro da varredura. Cada chamada tem 20 s de limite
        # (6 contas × 2 tipos cabem nos 300 s); a guardada sobrevive ao deploy.
        cron(
            ml_agenda_envio_leitura,
            minute={14, 29, 44, 59},
            run_at_startup=False,
            timeout=300,
        ),
    ]
    queue_name = ARQ_MARKETPLACE_QUEUE
    # Concorrência baixa — 1 tick por minuto, serializado pelo advisory
    # lock (`_SWEEP_LOCK_KEY`): quem chega e acha o lock tomado sai na
    # hora. 3 slots cobrem o overrun de um tick lento sem enfileirar.
    max_jobs = 3
    # 2 min cobre consulta a N marketplaces; mais que isso indica
    # marketplace fora do ar, melhor abortar e re-tentar no próximo tick.
    job_timeout = 120
    keep_result = 3600
    max_tries = 3
    retry_jobs = True
    on_startup = startup
    on_shutdown = shutdown


class WorkerSettingsFinancials:
    """Worker dedicado pro financeiro real por pedido
    (`sync_marketplace_financials_for_order_run`).

    Antes esse job morava na fila default junto com `ingest_bling_order_run`,
    no mesmo worker (max_jobs=10). Cada busca de financeiro bate em Shopee/ML
    (~25s, sujeita a 429) e é enfileirada 1× por pedido; em pico ela afogava o
    ingest e o backlog da default explodia — 29/06 a fila chegou a ~15k jobs /
    17h de atraso e pedidos novos sumiram da Margem. Fila própria
    (`davinci_financials`) isola os dois: o ingest (que a Margem precisa) drena
    livre na default; o financeiro real chega quando chegar (a taxa estimada
    do Bling é o fallback até lá).

    Sem cron_jobs (todos os crons rodam no worker default)."""

    redis_settings = RedisSettings.from_dsn(_settings.arq_redis_url)
    functions = [
        sync_marketplace_financials_for_order_run,
    ]
    queue_name = ARQ_FINANCIALS_QUEUE
    # 3 → 8: o refresh pesado saiu do caminho do bulk (marketplace_financials
    # pula o _verificar_margem_refresh_silent quando trigger != 'manual'), então
    # o lock não é mais o teto — a vazão passa a ser limitada pela latência da
    # API do marketplace. 8 paralelos drenam a fila ~3× mais rápido sem estourar
    # o rate limit (lookup por pedido, não Ads). Cabe folgado no pool de 30 e na
    # CPU (core liberado do build órfão do Nuxt).
    max_jobs = 8
    job_timeout = 1800
    keep_result = 3600
    max_tries = 3
    retry_jobs = True
    on_startup = startup
    on_shutdown = shutdown


class WorkerSettingsSync:
    """Worker dedicado pro SYNC EM MASSA — `sync_all_run` (Sincronizar Todos),
    `auto_link_run` (Vincular Automático), `sync_product_run` (webhook de
    produto) e `refresh_bling_stock_run`.

    Antes esses 4 jobs moravam na fila default junto do `ingest_bling_order_run`
    (webhook de pedido) e ~25 crons (`WorkerSettings`, max_jobs=10). Um
    Sincronizar Todos completo (~30 min) segurava um slot da default e competia
    com o ingest, e o auto_link processava as ~17 integrações em série — uma
    conta lenta travava a barra. Fila própria (`davinci_sync`) isola o massa: o
    ingest/crons drenam livres na default; o massa roda em paralelo aqui.

    Sem cron_jobs (o `daily_sync_scheduler` mora no default e enfileira o
    `sync_all_run` NESTA fila via get_arq_sync_pool)."""

    redis_settings = RedisSettings.from_dsn(_settings.arq_redis_url)
    functions = [
        # Mantém o teto de 3h do sync_all (Sincronizar Todos completo ~30 min;
        # ver nota em WorkerSettings). O advisory lock por usuário já impede
        # dois em paralelo.
        func(sync_all_run, timeout=10800),
        sync_product_run,
        # Botão Vincular: 34+ contas lidas ao vivo (4 por vez) passam dos 30
        # min do teto da classe nos dias de Amazon lenta.
        func(auto_link_run, timeout=3600),
        # Botão Atualizar: Bling + listas (4 contas por vez) + o Vincular das
        # contas lidas no fim (o mesmo motor do auto_link_run, que sozinho já
        # tem 1h) + até 10 min esperando a rodada do Flex — 1h30 de teto.
        func(atualizar_run, timeout=5400),
        # Atualizar por conta (M-160): teto da tarefa 80 min (a Shopee grande
        # tem 50 min por conta) + a espera do Flex; o arq corta em 1h30.
        func(atualizar_contas_run, timeout=5400),
        refresh_bling_stock_run,
        # Conferência de preços: até 3 contas lidas ao mesmo tempo, nenhuma
        # sessão aberta durante a leitura (cada conta grava numa sessão curta).
        # Uma tentativa só: quem quiser de novo clica de novo.
        func(conferir_precos_run, timeout=3600, max_tries=1),
    ]
    queue_name = ARQ_SYNC_QUEUE
    # Pool do processo = 30 (pool_size 10 + overflow 20). Pior caso realista:
    # 1 massa segurando um slot (sync_all = 1 + SYNC_ALL_CONCURRENCY(8) sub-
    # sessões = 9 conexões; auto_link = 1 + AUTOLINK_CONCURRENCY(4) = 5, e é
    # mutuamente exclusivo com o sync_all pelo lock) + 7 sync_product/refresh
    # (1 conexão cada) = ~16 < 30. max_jobs=8 cobre rajada de sync_product com
    # folga sem estourar o pool.
    max_jobs = 8
    # Teto por job da classe. O sync_all sobrescreve p/ 10800 via func(); os
    # demais (auto_link/sync_product/refresh) terminam bem abaixo de 1800.
    job_timeout = 1800
    keep_result = 3600
    max_tries = 3
    retry_jobs = True
    on_startup = startup
    on_shutdown = shutdown


class WorkerSettingsMarketingAgent:
    """Worker da MÁQUINA DEDICADA (MARKETING_AGENT_NODE=1) — a ÚNICA que fala
    com Shopee/ML Ads, contornando o rate-limit por partner-id.

    Roda os crons de marketing que EXIGEM a máquina dedicada (não os ~25 do
    WorkerSettings), pra NÃO duplicar refresh de token, daily_sync, safety-net
    etc. do servidor:
      - marketing_shopee_tick:        puxa dados de Ads da Shopee (round-robin)
      - marketing_consume_commands:   drena a fila (comandos executor='api')

    O `marketing_reconcile_schedules` NÃO roda aqui: ele só escreve na outbox
    (sem chamar API), então mora no WorkerSettings central (sempre ligado, é
    quem serve o /agent/lease pro marionete). Deixá-lo aqui também duplicaria o
    trabalho a cada minuto.

    Usa o `arq_redis_url` do ambiente — na máquina dedicada aponte-o pra um
    Redis LOCAL próprio (ex.: redis://localhost:6380/1) pra isolar totalmente
    a fila arq desta máquina da do servidor. O servidor NUNCA inicia esta
    classe (o compose dele roda só WorkerSettings/UI/Marketplace)."""

    redis_settings = RedisSettings.from_dsn(_settings.arq_redis_url)
    functions = [
        marketing_shopee_tick,
        marketing_consume_commands,
    ]
    cron_jobs = [
        cron(
            marketing_shopee_tick,
            minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55},
            run_at_startup=False,
        ),
        cron(marketing_consume_commands, second={0, 20, 40}, run_at_startup=False),
    ]
    queue_name = "davinci_marketing"
    # Baixa concorrência: o consumidor processa lotes pequenos e o sync Shopee
    # é serializado pelo throttle. 4 cobre folga.
    max_jobs = 4
    # Sync de uma loja Shopee pode levar minutos (delay de 30s entre chamadas
    # × várias chamadas). 600s cobre com folga.
    job_timeout = 600
    keep_result = 3600
    max_tries = 3
    retry_jobs = True
    on_startup = startup
    on_shutdown = shutdown


class WorkerSettingsMarketingApi:
    """Cloud-side executor for ML/Amazon ('api') ad commands.

    Runs ONLY `marketing_consume_commands`: drains the marketing_commands outbox
    for executor='api' rows and applies pause/resume/budget against the ML Ads
    API — reachable from the cloud, unlike Shopee whose Ads API is blocked (that
    path uses the external marionete via /agent/lease). Deliberately split from
    WorkerSettingsMarketingAgent so this cloud node does NOT also run
    `marketing_shopee_tick` (which pulls Shopee Ads data and only works from the
    dedicated machine).

    Runtime-gated by MARKETING_AGENT_NODE=1 (re-checked inside
    marketing_consume_commands); set that flag on THIS service only, so exactly
    one node consumes the 'api' outbox."""

    redis_settings = RedisSettings.from_dsn(_settings.arq_redis_url)
    functions = [marketing_consume_commands]
    cron_jobs = [
        cron(marketing_consume_commands, second={0, 20, 40}, run_at_startup=False),
    ]
    queue_name = "davinci_marketing_api"
    max_jobs = 4
    job_timeout = 120
    keep_result = 3600
    max_tries = 3
    retry_jobs = True
    on_startup = startup
    on_shutdown = shutdown


# Re-export for tests / introspection
__all__ = [
    "WorkerSettings",
    "conciliacao_extrato_tick",
    "conciliacao_fatura_tick",
    "conciliacao_sincronizar_loja",
    "WorkerSettingsMarketingAgent",
    "WorkerSettingsMarketingApi",
    "WorkerSettingsMarketplace",
    "WorkerSettingsSync",
    "WorkerSettingsUI",
    "WorkerSettingsZap",
    "atendimento_zap_baixar_midia",
    "atendimento_zap_limpeza",
    "atendimento_zap_saude",
    "audit_run",
    "auth_codes_cleanup",
    "auto_import_link",
    "atualizar_contas_run",
    "atualizar_run",
    "auto_link_run",
    "alerts_cleanup",
    "margem_reavaliar_reprovados",
    "background_jobs_gc",
    "bling_notas_token_refresh",
    "bling_orders_safety_net_tick",
    "bling_orders_period_sync_tick",
    "bling_token_refresh",
    "conferencia_amazon_agenda",
    "conferencia_coletar_servidor",
    "conferir_precos_run",
    "conferencia_leituras_agenda",
    "conferencia_ml_agenda",
    "conferencia_shopee_agenda",
    "conferencia_shopee_diaria",
    "conferencia_shopee_varrer",
    "daily_sync_scheduler",
    "failed_jobs_alert_scan",
    "import_listings_run",
    "ingest_bling_order_run",
    "ingest_orders_retry_sweep",
    "kit_components_sync",
    "low_stock_polling",
    "product_bling_cost_sync",
    "produtos_novos_bling_tick",
    "produtos_novos_bling_completo",
    "ml_backfill_run",
    "ml_token_refresh",
    "marketplace_financials_retry",
    "pricing_confirmacao_amazon_tick",
    "tuta_devolucoes_tick",
    "marketplace_financials_esteira_lenta",
    "marketplace_financials_ressuscitar",
    "marketplace_financials_ml_cancelados",
    "tiktok_unsettled_sweep",
    "tiktok_unsettled_fast_lane",
    "refunds_freight_backfill",
    "refresh_bling_stock_run",
    "push_prices_batch_run",
    "sync_bling_costs_run",
    "shopee_discrepancy_check",
    "shopee_token_refresh",
    "send_otp_email",
    "sync_all_run",
    "sync_marketplace_financials_for_order_run",
    "webhook_signature_alert_scan",
    "sync_logs_partition_gc",
    "sync_product_run",
    "user_relink_run",
    "verificar_margem_snapshot",
    "_next_month_partition_bounds",
]
