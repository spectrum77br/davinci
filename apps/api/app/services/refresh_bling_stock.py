"""Refresh-stock-only job — manual quick path.

Iterates every Bling integration the user owns, paginates `/produtos`
100-at-a-time, and writes `stock` (and `min_stock` when present) to
local `products` + `product_links`. Também refresca `name` quando o
produto foi renomeado no Bling — antes só o sync completo fazia isso e
renomeações ficavam defasadas por dias no Controle de Estoque (caso
z0239 Fossibot→Doogee, 2026-08). No marketplace push, no full
orchestrator pipeline.

Use case: user wants fresh Bling stock without paying the full sync_all
cost (which also touches every marketplace link per product).

Reconciliação de excluídos: como o `/produtos` NÃO devolve produtos
apagados no Bling, o sweep nunca mais os revisita e o `products.situacao`
fica congelado em 'A' (eles seguem aparecendo no Controle de Estoque). No
fim do sweep marcamos `situacao='E'` nos produtos locais 'A'/NULL cujo
bling_product_id sumiu — confirmando 1 a 1 por id (404 = apagado) antes de
rebaixar. Produto só inativo responde 200 e NÃO é mexido; erro transitório
também não rebaixa. Ver `_reconcile_excluidos`.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    ProductLink,
)
from app.security.cipher import decrypt_json, encrypt_json
from app.services import produto_excluido_copia, saldo_lojas_erp
from app.services.job_details import append_job_detail
from app.services.marketplaces.bling import (
    BLING_PRODUCTS_PAGE_SIZE,
    BlingClient,
    parse_bling_product,
)

logger = structlog.get_logger()

# Máximo de produtos verificados 1-a-1 por execução na reconciliação de
# excluídos. Como os rebaixados saem do conjunto de candidatos, em poucas
# execuções o backlog zera. Throttle pra respeitar o teto de ~3 req/s do
# Bling (o /produtos não dá pra bater em lote por id, só 1 por chamada).
RECONCILE_MAX = 1000
_RECONCILE_SLEEP = 0.34


def _now() -> datetime:
    return datetime.now(UTC)


async def _append_detail(session: AsyncSession, job: BackgroundJob, entry: dict[str, Any]) -> None:
    # Off the hot job row: append one row to background_job_details (per Bling
    # page, low volume) rather than rewriting the JSONB array. Bump the
    # heartbeat so the orphan GC doesn't reap a long paginated sweep.
    await append_job_detail(session, job.id, entry)
    job.last_heartbeat_at = _now()
    await session.commit()


async def _build_client(session: AsyncSession, integ: Integration) -> BlingClient:
    creds = decrypt_json(integ.credentials)

    async def _persist(new_creds: dict, _it=integ, _s=session) -> None:
        _it.credentials = encrypt_json(new_creds)
        exp = new_creds.get("expires_at")
        if exp:
            _it.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
        await _s.commit()

    return BlingClient(creds, on_token_refresh=_persist, integration_id=integ.id)


async def _reconcile_excluidos(
    session: AsyncSession,
    clients: list[BlingClient],
    product_by_bpid: dict[int, Product],
    seen_bpids: set[int],
    job: BackgroundJob,
    summary: dict[str, Any],
) -> None:
    """Marca situacao='E' nos produtos locais que foram APAGADOS no Bling.

    Candidato = produto local 'A' (ou NULL) cujo bling_product_id NÃO voltou
    no sweep do /produtos (Bling não lista apagados). Cada candidato é
    confirmado 1 a 1 antes de qualquer escrita:

      * get_product(id) → 404 e nenhum produto ATIVO com o mesmo SKU
            → apagado de fato → situacao='E'.
      * get_product(id) → 404 mas existe ativo com o mesmo SKU
            → foi recriado sob id novo → atualiza bling_product_id, mantém 'A'.
      * get_product(id) → 200 com situacao 'E' (excluído mas ainda buscável)
            → situacao='E'.
      * get_product(id) → 200 ativo/inativo, OU erro transitório (timeout,
        429, 5xx) → NÃO mexe. Produto só inativo responde 200, então nunca
        é rebaixado por engano; e falha de rede nunca vira exclusão.

    Trava de segurança: se o sweep não devolveu NENHUM id (Bling fora/erro de
    token), aborta sem tocar em nada — senão TODO produto local viraria
    candidato. Cap de RECONCILE_MAX por execução; como os rebaixados saem do
    conjunto, o backlog converge em poucas rodadas.
    """
    if not clients or not seen_bpids:
        summary["reconcile_skipped"] = "no_sweep_data"
        logger.warning("reconcile_excluidos_skipped", reason="no_sweep_data")
        return

    # Ressuscita 'E' stale: produto local marcado 'E' cujo bling_product_id
    # VOLTOU a aparecer no sweep do /produtos. Como o /produtos não lista
    # apagados/excluídos, reaparecer = vivo de novo no catálogo Bling → o 'E'
    # local está congelado (a reconciliação de exclusão é mão única e nunca
    # volta 'E'→'A', e o backfill de situacao só toca NULL). Sem isso, um
    # produto reativado no Bling some pra sempre do Controle de Estoque e da
    # busca de Correção de Estoque (devoluções). Restaura pra 'A'.
    resurrected = [
        p
        for bpid, p in product_by_bpid.items()
        if p.situacao == "E" and bpid in seen_bpids
    ]
    if resurrected:
        # 07/12/2026 (M-618): o código excluído no cadastro do ERP ("deleted") fica 'E' mesmo
        # de volta na lista do Bling — a trava única (produto_excluido_copia.segurados).
        segurados = await produto_excluido_copia.segurados(p.sku for p in resurrected)
        if segurados:
            summary["resurrect_segurados_erp"] = sorted(segurados)[:200]
            resurrected = [
                p for p in resurrected if produto_excluido_copia.chave(p.sku) not in segurados
            ]
    for p in resurrected:
        p.situacao = "A"
    summary["reconciled_resurrected"] = len(resurrected)
    if resurrected:
        summary["resurrected_skus"] = [p.sku for p in resurrected[:200]]
        await session.commit()

    candidates = [
        p
        for bpid, p in product_by_bpid.items()
        if bpid not in seen_bpids and (p.situacao in ("A", None))
    ]
    summary["reconcile_candidates"] = len(candidates)
    if not candidates and not resurrected:
        return

    demoted_skus: list[str] = []
    demoted: list[Product] = []
    checked = 0
    for p in candidates:
        if checked >= RECONCILE_MAX:
            summary["reconcile_truncated"] = True
            break
        if p.bling_product_id is None:
            continue
        bpid = int(p.bling_product_id)
        checked += 1

        resolved = False  # achou por id em alguma integração → não apagado
        bling_excluido = False
        deleted_404 = False
        for client in clients:
            try:
                raw = await client.get_product(bpid)
                if (raw.get("situacao") or "").upper() in ("E", "EXCLUIDO"):
                    bling_excluido = True
                resolved = True
                break
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code if exc.response is not None else None
                if code == 404:
                    deleted_404 = True
                    continue  # tenta a próxima integração
                resolved = True  # transitório/outro → não rebaixa
                break
            except Exception:  # noqa: BLE001
                resolved = True  # rede/etc → não rebaixa
                break

        if bling_excluido or (deleted_404 and not resolved):
            # Apagado (404 em todas as integrações) ou na lixeira. Pode ter
            # sido recriado sob id novo com o mesmo SKU — nesse caso é cura,
            # não exclusão. Busca estrita e pelo código exato: um 429 na busca
            # virava "não existe" e rebaixava produto vivo — e 'E' agora zera
            # o anúncio (revisão de 09/11/2026).
            active = None
            incerto = False
            for client in clients:
                try:
                    active = await client.find_active_product_by_sku(
                        p.sku, estrito=True, exato=True
                    )
                except Exception:  # noqa: BLE001
                    incerto = True
                    break
                if active:
                    break
            if incerto:
                pass  # não sei → não mexe; a próxima execução confere de novo
            elif (
                active
                and active.get("id")
                and product_by_bpid.get(int(active["id"]), p) is p
            ):
                p.bling_product_id = int(active["id"])
                # Outro candidato do mesmo SKU nesta rodada não cura para o
                # mesmo id (seriam dois produtos com um id só).
                product_by_bpid[int(active["id"])] = p
                summary["reconciled_healed"] += 1
            else:
                # Sem ativo — ou o ativo já é OUTRO produto do DaVinci (cópia
                # velha do mesmo SKU: apontar para o mesmo id criaria dois).
                p.situacao = "E"
                summary["reconciled_excluido"] += 1
                demoted.append(p)
                if len(demoted_skus) < 200:
                    demoted_skus.append(p.sku)

        if checked % 50 == 0:
            job.last_heartbeat_at = _now()
            await session.commit()
        await asyncio.sleep(_RECONCILE_SLEEP)

    summary["excluido_skus"] = demoted_skus
    await session.commit()
    # Os dois lados mexem no anúncio: quem virou 'E' vai a zero, quem voltou de
    # 'E' recebe o estoque de volta (senão ficava em 0 até alguém vender).
    quem = job.created_by
    zerar = [(p.id, p.user_id, p.sku) for p in demoted]
    voltar = [(p.id, p.user_id, p.sku) for p in resurrected]
    summary["zeragem_enfileirada"] = await _enfileirar_envio(session, zerar, quem, "sku_excluido")
    summary["volta_enfileirada"] = await _enfileirar_envio(session, voltar, quem, "sku_voltou")
    logger.info(
        "reconcile_excluidos_done",
        candidates=len(candidates),
        checked=checked,
        excluido=summary.get("reconciled_excluido", 0),
        healed=summary.get("reconciled_healed", 0),
        truncated=summary.get("reconcile_truncated", False),
    )


async def _enfileirar_envio(
    session: AsyncSession,
    produtos: list[tuple[UUID, UUID, str]],
    user_id: UUID,
    trigger: str,
) -> int:
    """Envia agora o estoque de quem mudou de situação — virou 'E' (zera) ou
    voltou de 'E' (republica) —, sem esperar a varredura da madrugada
    (09/11/2026, "se tá excluído, zera o estoque"). Mesmo caminho do webhook:
    o envio relê o Bling antes. `produtos` = (id, dono, sku) em valores
    simples: depois de um rollback aqui os objetos do ORM expiram. Falha ao
    enfileirar não derruba o refresh — a varredura pega depois."""
    from app.worker_pool import get_arq_sync_pool  # tardio: só quando há o que enviar

    enfileirados = 0
    for pid, dono, sku in produtos:
        try:
            link_ids = [
                str(i)
                for i in (
                    await session.execute(
                        select(ProductLink.id).where(
                            ProductLink.product_id == pid,
                            ProductLink.last_sync_status != LinkSyncStatus.FATAL,
                            ProductLink.morto_desde.is_(None),
                        )
                    )
                ).scalars()
            ]
            if not link_ids:
                continue
            job = BackgroundJob(
                type=BackgroundJobType.SYNC_PRODUCT,
                status=BackgroundJobStatus.PENDING,
                created_by=user_id,
                total=len(link_ids),
                payload={
                    "trigger": trigger,
                    "product_id": str(pid),
                    "link_ids": link_ids,
                    "sku": sku,
                },
            )
            session.add(job)
            await session.flush()
            pool = await get_arq_sync_pool()
            arq = await pool.enqueue_job(
                "sync_product_run", str(job.id), str(dono), str(pid), link_ids
            )
            if arq is not None:
                job.arq_job_id = arq.job_id
            await session.commit()
            enfileirados += 1
        except Exception as e:  # noqa: BLE001
            await session.rollback()
            logger.warning("envio_nao_enfileirado", trigger=trigger, sku=sku, err=str(e)[:200])
    return enfileirados


async def run_refresh_bling_stock(
    session: AsyncSession,
    *,
    job_id: UUID,
) -> None:
    job = await session.get(BackgroundJob, job_id)
    if job is None:
        logger.error("refresh_bling_stock_job_missing", job_id=str(job_id))
        return

    job.status = BackgroundJobStatus.RUNNING
    job.started_at = _now()
    job.last_heartbeat_at = _now()
    await session.commit()

    integrations = (
        await session.execute(
            select(Integration).where(Integration.platform == IntegrationPlatform.BLING)
        )
    ).scalars().all()

    if not integrations:
        job.status = BackgroundJobStatus.SUCCEEDED
        job.result = {"updated": 0, "missing_local": 0, "pages": 0, "integrations": 0}
        job.finished_at = _now()
        await session.commit()
        return

    summary = {
        "updated": 0,
        "renamed": 0,
        "missing_local": 0,
        "pages": 0,
        "integrations": len(integrations),
        "reconcile_candidates": 0,
        "reconciled_excluido": 0,
        "reconciled_healed": 0,
        "reconciled_resurrected": 0,
    }

    # Match Bling products to local products by Product.bling_product_id
    # (canonical), not by ProductLink — many tenants don't maintain a Bling
    # self-link and rely on the column instead.
    products = (
        await session.execute(
            select(Product).where(Product.bling_product_id.is_not(None))
        )
    ).scalars().all()
    product_by_bpid = {
        int(p.bling_product_id): p
        for p in products
        if p.bling_product_id is not None
    }

    # bling_product_ids que o sweep do /produtos devolveu (todas integrações).
    # Produto local com bpid que NÃO aparece aqui é candidato a "excluído no
    # Bling" — confirmado depois em _reconcile_excluidos. `clients` é reusado
    # lá pra a verificação 1-a-1 (evita reconstruir credenciais/refresh).
    seen_bpids: set[int] = set()
    clients: list[BlingClient] = []

    try:
        for integ in integrations:
            await _append_detail(
                session,
                job,
                {
                    "integration_id": str(integ.id),
                    "phase": "start",
                    "platform": "bling",
                },
            )
            client = await _build_client(session, integ)
            clients.append(client)

            bling_links = (
                await session.execute(
                    select(ProductLink).where(
                        ProductLink.integration_id == integ.id,
                        ProductLink.platform == IntegrationPlatform.BLING,
                    )
                )
            ).scalars().all()
            bling_link_by_external = {
                str(link.external_id): link for link in bling_links
            }

            # Saldo das lojas pelo ERP (07/12/2026): com a chave valendo, o espelho recebe o
            # Disponível do ERP; vazio = segue o número do Bling, como sempre.
            do_erp = await saldo_lojas_erp.todos()

            page = 1
            while True:
                items = await client.list_products_page(
                    pagina=page, limite=BLING_PRODUCTS_PAGE_SIZE
                )
                if not items:
                    break

                page_updated = 0
                page_missing = 0
                for raw in items:
                    parsed = parse_bling_product(raw)
                    bpid = parsed.get("bling_product_id")
                    new_stock = parsed.get("stock")
                    # Registra o id como "existe no Bling" antes de qualquer
                    # filtro — mesmo sem stock, o produto está vivo no catálogo
                    # e não pode ser candidato a excluído.
                    if bpid is not None:
                        seen_bpids.add(int(bpid))
                    if bpid is None or new_stock is None:
                        continue
                    product = product_by_bpid.get(int(bpid))
                    if product is None:
                        page_missing += 1
                        continue
                    n_erp = do_erp.de(product.sku, bpid)
                    saldo = n_erp.publicar if n_erp is not None else int(new_stock)
                    product.stock = saldo
                    if parsed.get("min_stock") is not None:
                        product.min_stock = int(parsed["min_stock"])
                    # Nome acompanha o Bling: renomeou lá → reflete aqui no
                    # próximo refresh. Sem isso, só o sync completo atualizava
                    # nome e o Controle de Estoque exibia nome velho por dias
                    # (caso z0239 Fossibot→Doogee, 2026-08).
                    new_name = (parsed.get("name") or "").strip()
                    if new_name and (product.name or "").strip() != new_name:
                        product.name = new_name
                        summary["renamed"] += 1
                    # Backfill situacao/formato em produtos pré-existentes
                    # que ainda têm NULL (criados antes do fix do parse).
                    # Não sobrescrevemos valor já populado pra preservar
                    # qualquer correção manual feita no DB.
                    if product.situacao is None and parsed.get("situacao"):
                        product.situacao = parsed["situacao"]
                    if product.formato is None and parsed.get("formato"):
                        product.formato = parsed["formato"]
                    bling_link = bling_link_by_external.get(str(bpid))
                    if bling_link is not None:
                        bling_link.stock = saldo
                        bling_link.last_sync_status = LinkSyncStatus.OK
                        bling_link.last_sync_at = _now()
                        bling_link.last_error = None
                    page_updated += 1

                summary["updated"] += page_updated
                summary["missing_local"] += page_missing
                summary["pages"] += 1
                job.processed = (job.processed or 0) + len(items)
                if job.total < job.processed:
                    job.total = job.processed
                await _append_detail(
                    session,
                    job,
                    {
                        "integration_id": str(integ.id),
                        "page": page,
                        "fetched": len(items),
                        "updated": page_updated,
                        "missing_local": page_missing,
                    },
                )

                if len(items) < BLING_PRODUCTS_PAGE_SIZE:
                    break
                page += 1

        # Sweep ok → reconcilia os produtos locais que sumiram do Bling.
        # Roda só aqui dentro do try (se o sweep falhou, vai pro except e
        # NÃO rebaixa nada — partial sweep nunca dispara exclusão em massa).
        await _reconcile_excluidos(
            session, clients, product_by_bpid, seen_bpids, job, summary,
        )

        job.status = BackgroundJobStatus.SUCCEEDED
        job.result = summary
    except Exception as e:  # noqa: BLE001
        logger.exception("refresh_bling_stock_failed", job_id=str(job_id))
        job.status = BackgroundJobStatus.FAILED
        job.error = f"{type(e).__name__}: {e}"[:1000]
        job.result = summary
    finally:
        job.finished_at = _now()
        await session.commit()
