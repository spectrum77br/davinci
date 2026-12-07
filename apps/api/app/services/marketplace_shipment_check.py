"""Polls marketplace APIs (Shopee/ML/Amazon/TikTok/Magalu) for shipment changes
on Bling orders that haven't yet transitioned to situacao=15 ("Em
andamento") in Bling.

Why this exists:
  Bling does NOT auto-update situacao when a carrier scans a package on
  the marketplace side. The marketplace knows (status becomes SHIPPED /
  shipped / Shipped), but Bling stays on the "etiqueta enviada" state:
  native 21 ("Em digitação", canonical since 2026-09-03) or the legacy
  custom 83965 ("Enviado Etiqueta", historical orders). The
  /controle-estoque page filters by `em_andamento_data` so these
  shipped-but-not-bumped orders never appear.

Strategy:
  1. Find candidates: situacao IN (21, 83965-legacy, 6) within the
     window (see _load_candidates). DISTINCT by (bling_id, numeroloja,
     loja) — bling_orders has one row per item.
  2. Group by Bling store id (the `loja` column).
  3. Per store: resolve Store → Integration → marketplace client.
  4. Query the marketplace for each candidate's shipment status. Shopee
     supports up to 50 order_sns per call; ML/Amazon are one-at-a-time.
  5. For each shipped order: bump Bling situacao to 15 via PATCH, then
     stamp em_andamento_data on the local row(s).

Ordering of the two writes matters: Bling first, then local. If Bling
fails we don't touch the local DB — next 5-min tick will retry. If
local fails after Bling succeeds, the Bling webhook will eventually
re-fire `pedido.alteracao.situacao` and `upsert_order` will fill
em_andamento_data via the `_row_from_item` patch. Either way the row
ends up correct.
"""
from __future__ import annotations

import asyncio
import time
import zlib
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import and_, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import BlingOrder, Integration, IntegrationPlatform
from app.models.company import Store
from app.security.cipher import decrypt_json, encrypt_json
from app.services import cep_loja, flex_config, flex_envio, flex_local, ml_agenda_envio
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.amazon_shipment_status import (
    AMAZON_EASYSHIP_SAIU,
    AMAZON_SHIPPED,
    amazon_shipment_confirmed,
)
from app.services.amazon_shipment_sync import (
    AmazonShipmentConfirmation,
    apply_amazon_shipment,
    load_amazon_correios_confirmations,
)
from app.services.bling_situacoes import SITUACOES_ENVIADO_ETIQUETA_STR
from app.services.magalu_shipment_status import MagaluShipmentStatus, get_magalu_shipment_status
from app.services.magalu_shipment_sync import apply_magalu_shipment
from app.services.margem_audit import record_margem_audit
from app.services.marketplaces.amazon import AmazonClient
from app.services.marketplaces.bling import BlingClient
from app.services.marketplaces.magalu import MagaluClient
from app.services.marketplaces.ml import MercadoLivreClient
from app.services.marketplaces.shopee import ShopeeClient
from app.services.marketplaces.tiktok import TikTokClient
from app.services.pedido_situacao_historico import ROBO_ENVIO, quem_fez

logger = structlog.get_logger()

# Chave do advisory lock que serializa o sweep (namespace SYNC compartilhado).
_SWEEP_LOCK_KEY = 0x73686970  # ascii "ship"

# Pre-shipment states the sweep considers: 21 (Bling native "Em digitação"
# — the etiqueta-enviada state since 2026-09-03), 83965 (legacy custom
# "Enviado Etiqueta", historical orders still carry it) and 6 (Bling stock
# "Em aberto" — orders imported directly from Bling never touch the
# etiqueta state and were silently skipped before 6 joined this list).
# Other 8xxx custom statuses exist but don't represent a still-shippable
# state for this account. All three mean "not yet flagged shipped"; the
# marketplace verification logic downstream is what actually decides to
# bump to 15 (Em andamento) — it never marks an order shipped without
# the marketplace confirming.
_OPEN_SITUACOES: tuple[str, ...] = (*SITUACOES_ENVIADO_ETIQUETA_STR, "6")
_SHIPPED_SITUACAO = 15  # Bling system situacao "Em andamento".
# 30 dias (era 7). Pedido RETIDO no marketplace é postado depois do 7º dia
# e saía do radar exatamente antes de despachar — 3 casos reais presos em
# ago/2026 (290463 criado 14/08 e postado 24/08; 290728 criado 16/08 e
# postado 25/08). Custo medido em prod (25/08): 140 → 141 candidatos, pois
# pedido normal vira 15 em 1-2 dias e sai do pool sozinho — quem fica além
# de 7 dias são só os retidos. Lixo antigo (2025, mai/2026) continua fora.
_CANDIDATE_WINDOW = timedelta(days=30)

# Marketplace status strings that mean "package on the way". Compared
# case-insensitively (we upper() the response before lookup).
_SHOPEE_SHIPPED = {"SHIPPED", "TO_RETURN", "COMPLETED"}
_ML_SHIPPED = {"shipped", "delivered"}
# Constantes Amazon reexportadas para os consumidores existentes;
# confirmação física fica em amazon_shipment_status, inclusive no ingest.
_AMAZON_SHIPPED = AMAZON_SHIPPED
_AMAZON_EASYSHIP_SAIU = AMAZON_EASYSHIP_SAIU
# TikTok Shop (Order API 202309) — vocabulário próprio, mesmo mapa usado em
# logistica_rules.TIKTOK_STATUS_LABELS_PT. Só entram os estados em que o
# pacote JÁ saiu da mão do vendedor, mesmo critério do Shopee/Amazon:
# AWAITING_COLLECTION (etiqueta pronta, transportadora não coletou) fica de
# fora igual "PendingPickUp" da Amazon; PARTIALLY_SHIPPING é ambíguo (parte
# do pedido) e também fica fora.
_TIKTOK_SHIPPED = {"IN_TRANSIT", "DELIVERED", "COMPLETED"}

# ML shipment substatuses where the seller has NOT yet handed the package.
# Any OTHER substatus under status=ready_to_ship means the package already
# left the seller's hands (dropped_off, in_packing_list, in_hub, first_mile,
# …). On the ML seller UI those all show up as "A caminho", so we treat
# them as shipped on our side too.
# ML shipment substatuses that CONFIRM the package left the seller's
# hands. Inclusion list, not exclusion — any unknown/new substatus
# (e.g. `invoice_pending` which ML emits while the NF isn't generated
# yet) is treated as NOT shipped. Previous "exclusion" approach
# (everything outside {pending, printed, ready_to_print} = shipped)
# caused 335 false-positive bumps on 2026-05-26 because invoice_pending
# wasn't in the exclusion set.
_ML_CONFIRMED_SHIPPED_SUBSTATUS = {
    "dropped_off",       # delivered to agency / collection point
    "in_hub",            # at ML distribution center
    "first_mile",        # in first-mile transit (already picked up)
    "in_packing_list",   # on the carrier's pickup list (handed over)
    "picked_up",         # picked up by carrier
}

# Brasília is UTC-3 (no DST since 2019). em_andamento_data is the
# operator-facing ship-date column on the planilha; storing it in BRT
# avoids the "23h BRT order shows up as next day" off-by-one and lets
# late-detected orders (sweep skipped a weekend) carry the real ship
# date instead of the day the sweep finally noticed.
_BRT = ZoneInfo("America/Sao_Paulo")

# Quantas consultas por pedido rodam em paralelo dentro de UMA loja. ML e
# Amazon não têm endpoint em lote (Shopee/TikTok têm), então antes o sweep
# fazia N requests em fila indiana — com o cron a cada 1 min isso não cabe
# na janela. 6 é conservador pro rate limit dos dois (ML ~ centenas/min,
# Amazon getOrder 0,5 req/s sustentado com burst 30).
# ── Loja muda (Eduardo, 10/09/2026) ──────────────────────────────────────
# A Shopee Vortan ficou 14 h sem responder NADA (partner key vencida, 403 a
# cada minuto) e ninguém soube: o resumo do job seguia com errors=0 e a
# integração seguia "active", porque "não achei o pedido" e "a loja não me
# respondeu" chegavam aqui do mesmo jeito — 32 pedidos parados e o dono
# descobriu olhando a tela. Agora, loja que devolve ZERO pedido de um lote
# inteiro é considerada MUDA e, se ficar assim, avisa no Threema.
#
# Só vale pra Shopee e TikTok: as duas perguntam o lote inteiro numa
# chamada só e dizem quantos pedidos voltaram. No ML e na Amazon a consulta
# é pedido a pedido e "não voltou" se confunde com "não é meu" (que é normal
# e já tem backoff próprio), então lá o sinal seria falso.
_MUDA_TICKS_PRA_AVISAR = 30  # o job roda de minuto em minuto → ~30 min mudo
# integration_id → ticks seguidos sem resposta (some no restart do worker,
# e tudo bem: o pior caso é o aviso sair 30 min depois).
_lojas_mudas: dict[Any, int] = {}


async def _registrar_resposta_da_loja(
    integration: Integration, *, pedidos: int, responderam: int
) -> None:
    """Conta lote vazio por loja e avisa uma vez quando ela emudece."""
    if pedidos <= 0:
        return
    if responderam > 0:
        if _lojas_mudas.pop(integration.id, 0) >= _MUDA_TICKS_PRA_AVISAR:
            await _avisar_threema(
                f"✅ {integration.name} ({integration.platform.value}) voltou a "
                f"responder a consulta de envio."
            )
        return
    ticks = _lojas_mudas.get(integration.id, 0) + 1
    _lojas_mudas[integration.id] = ticks
    logger.warning(
        "shipment_check_loja_muda",
        integracao=str(integration.id), loja=integration.name,
        plataforma=integration.platform.value, pedidos=pedidos, ticks=ticks,
    )
    if ticks == _MUDA_TICKS_PRA_AVISAR:
        await _avisar_threema(
            f"⚠️ {integration.name} ({integration.platform.value}) está há "
            f"{ticks} minutos sem responder nada sobre envio — {pedidos} "
            f"pedido(s) parados sem saber se saíram. Costuma ser credencial "
            f"vencida: confira a integração."
        )


async def _avisar_threema(texto: str) -> None:
    """Melhor esforço: aviso não pode derrubar a varredura.

    Quem recebe vem de Cadastros › Envios Threema (tarefa 16, F1). É aviso
    TÉCNICO de credencial (Eduardo 15/09: não vai pra lista geral da
    operação); a semente copiou a lista própria do .env, com a geral de
    reserva. Desligado ou ninguém válido = não sai — e não volta: o aviso
    só sai no 30º minuto mudo."""
    try:
        from app.services import threema_envios
        from app.services.threema_catalogo import K

        await threema_envios.enviar(K.LOGISTICA_LOJA_MUDA, texto)
    except Exception as e:  # noqa: BLE001
        logger.warning("shipment_check_aviso_falhou", err=str(e)[:200])


_PER_ORDER_CONCURRENCY = 6

# Pedidos que o marketplace responde 404 ("não é meu") ficam nos candidatos
# até saírem da janela de 7 dias e eram re-consultados a cada tick — 2.768
# chamadas ML inúteis em 12h para 21 pedidos. Guardamos o instante do último
# 404 em memória do worker e só re-tentamos depois de _NOT_FOUND_BACKOFF.
# Em memória de propósito: zera no deploy/restart (auto-cura se o 404 era
# transitório) e não precisa de coluna nova.
_NOT_FOUND_BACKOFF = timedelta(minutes=30)
_not_found_until: dict[str, float] = {}


def _skip_not_found(key: str) -> bool:
    """True se esse pedido levou 404 recentemente (ainda em backoff)."""
    until = _not_found_until.get(key)
    if until is None:
        return False
    if time.monotonic() >= until:
        del _not_found_until[key]
        return False
    return True


def _mark_not_found(key: str) -> None:
    _not_found_until[key] = time.monotonic() + _NOT_FOUND_BACKOFF.total_seconds()


# Compra de carrinho no ML: o Bling grava o PACK id em numeroloja e
# `/orders/{pack}` responde 404 — em 06/08 eram 12 dos 18 pedidos ML
# "não enviados" do dia, presos pra sempre. `/packs/{id}` devolve os
# pedidos reais (todos compartilham o MESMO envio, checar o primeiro
# basta). O mapa pack→pedido real é imutável, então fica em cache no
# processo — 1 resolução por pedido por vida do worker.
_ml_pack_real_order: dict[str, str] = {}

# ── Agenda de envio (dono, 30/11/2026) ──────────────────────────────────────
# Pedido ML de AGÊNCIA (xd_drop_off/drop_off) de conta com agenda conhecida tem
# o prazo RECALCULADO a cada passada enquanto não sai (services/ml_agenda_envio):
# vale sempre a agenda atual. A agenda vem do BANCO (o cron `run_ler_agendas`
# lê no ML a cada 15 min; nada de chamada da agenda aqui dentro). O `/sla` do ML
# é o piso do dia e, com a hora de verdade (envio liberado), o teto. Relido no
# máximo a cada ~30 min por envio (25–35 min, espalhado pelo shipment_id: um
# deploy não faz todos vencerem juntos) — ou antes, quando o estado do envio
# muda (buffered → pronto: o ML passa da data 23:59 para a hora de verdade).
# Falha = o último lido (memória; senão o `ml_prazo_agenda.prazo_sla` gravado)
# e não pergunta de novo por `_ML_SLA_FALHA_S`. Sem nenhum dos dois, o prazo
# gravado NÃO muda (sem o piso a agenda podia dar dias antes do ML).
_ML_SLA_TTL_S = 30 * 60
_ML_SLA_ESPALHA_S = 10 * 60
_ML_SLA_FALHA_S = 2 * 60
_ML_SLA_MAX = 5000
# shipment_id → (relógio monotônico até quando vale, "status/substatus", expected_date UTC | None)
_ml_sla_cache: dict[str, tuple[float, str, datetime | None]] = {}
# shipment_id → relógio monotônico até quando não perguntar de novo (o /sla falhou)
_ml_sla_falha: dict[str, float] = {}


def _ml_sla_ttl(shipment_id: str) -> float:
    """O TTL do `/sla` deste envio: 25–35 min, fixo por shipment_id."""
    espalha = zlib.crc32(shipment_id.encode()) % _ML_SLA_ESPALHA_S
    return _ML_SLA_TTL_S - _ML_SLA_ESPALHA_S / 2 + espalha


async def _ml_sla_do_envio(
    client: MercadoLivreClient, shipment_id: str, estado: str
) -> tuple[bool, datetime | None]:
    """`(conhecido, /shipments/{id}/sla expected_date UTC)` com cache curto. `conhecido` =
    False quando o /sla falhou e não há nada lido antes (quem chama usa o gravado no banco).
    Nunca levanta."""
    agora = time.monotonic()
    guardado = _ml_sla_cache.get(shipment_id)
    if guardado is not None and guardado[1] == estado and agora < guardado[0]:
        return True, guardado[2]
    if agora < _ml_sla_falha.get(shipment_id, 0.0):
        return (True, guardado[2]) if guardado is not None else (False, None)
    try:
        sla = await client.get_shipment_sla(shipment_id)
        dl = _iso_to_utc_dt(sla.get("expected_date"))
    except Exception as e:  # noqa: BLE001 — quem chama decide sem o SLA novo
        logger.info("shipment_check_ml_sla_failed", shipment_id=shipment_id, err=str(e)[:120])
        if len(_ml_sla_falha) >= _ML_SLA_MAX:
            _ml_sla_falha.clear()
        _ml_sla_falha[shipment_id] = agora + _ML_SLA_FALHA_S
        return (True, guardado[2]) if guardado is not None else (False, None)
    _ml_sla_falha.pop(shipment_id, None)
    if len(_ml_sla_cache) >= _ML_SLA_MAX:
        for chave, _v in sorted(_ml_sla_cache.items(), key=lambda kv: kv[1][0])[
            : _ML_SLA_MAX // 5
        ]:
            _ml_sla_cache.pop(chave, None)
    _ml_sla_cache[shipment_id] = (agora + _ml_sla_ttl(shipment_id), estado, dl)
    return True, dl


def _operational_ship_date(ship_dt: datetime) -> date:
    """Retorna a data BRT em que o evento aconteceu. Sem cutoff —
    operador quer ver o dia exato em que a etiqueta foi gerada,
    independente do horário.

    Cutoff anterior de 10h BRT (eventos antes caíam no dia anterior)
    foi removido em 2026-06-03 por decisão operacional: confundia
    operador ao mostrar pedidos carimbados no dia errado quando
    gerava etiqueta cedo (ex: 6h-9h BRT). Reprodução em 03/06: 91
    pedidos com etiqueta gerada entre 6h-9h BRT do dia 03 cairam
    em 02/06 e foram corrigidos manualmente.

    Domingo nunca é dia de expedição → a data operacional rola para a
    segunda-feira (ex.: etiqueta no domingo 21/06 aparece em 22/06).
    Sábado é caso-a-caso (feriado/plantão) e NÃO é rolado automaticamente
    — decisão do dono, tratado manualmente quando aparece.
    """
    d = ship_dt.astimezone(_BRT).date()
    if d.weekday() == 6:  # domingo
        d += timedelta(days=1)
    return d


def _epoch_to_brt_date(update_time: Any) -> date | None:
    """`update_time` em unix epoch UTC (Shopee e TikTok usam esse formato)
    → data operacional BRT."""
    if not update_time:
        return None
    try:
        dt = datetime.fromtimestamp(int(update_time), tz=UTC)
        return _operational_ship_date(dt)
    except (TypeError, ValueError):
        return None


def _iso_to_brt_date(iso_str: Any) -> date | None:
    """ISO-8601 (ML last_updated, Amazon LastUpdateDate, …) → data BRT
    via _operational_ship_date (sem cutoff)."""
    if not iso_str:
        return None
    try:
        s = str(iso_str)
        # Python's fromisoformat accepts "Z" since 3.11 but normalising
        # to "+00:00" keeps us defensive against older runtimes.
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return _operational_ship_date(dt)
    except (TypeError, ValueError):
        return None


def _ml_corte_agencia(dl: datetime) -> datetime:
    """Corte EFETIVO de pedido ML postado em agência (Itu/Sumaré).

    Agência é reconhecida pela hora: o SLA do ML vem 23:59 BRT ("conta o
    dia"), enquanto coleta/cross-docking traz hora real (confirmado no
    banco em 17/08: 181×23:59:59 vs 12:00/13:00/16:15). A operação leva
    os pacotes às agências na MANHÃ SEGUINTE ao dia em que o pedido cai
    — postar no outro dia não é atraso. Logo, SLA 23:59 de hoje (ou
    passado) ganha +1 dia; data futura fica como veio (o ML já embutiu
    a folga do próprio corte da agência).

    Desde 30/11/2026 (dono) só vale para conta SEM agenda de envio conhecida:
    com agenda, o prazo do pedido de agência é o "envie até" do dia em que ele
    sai (services/ml_agenda_envio) e a folga da manhã seguinte acabou."""
    dl_brt = dl.astimezone(_BRT)
    if (dl_brt.hour, dl_brt.minute) != (23, 59):
        return dl  # coleta/cross-docking: hora real de coleta vale como veio
    if dl_brt.date() > datetime.now(tz=_BRT).date():
        return dl
    return dl + timedelta(days=1)


def _epoch_to_utc_dt(v: Any) -> datetime | None:
    """Epoch (segundos, UTC) → datetime tz-aware. Usado pros prazos de
    despacho (Shopee `ship_by_date`, TikTok `rts_sla_time`)."""
    if not v:
        return None
    try:
        return datetime.fromtimestamp(int(v), tz=UTC)
    except (TypeError, ValueError, OSError):
        return None


def _iso_to_utc_dt(v: Any) -> datetime | None:
    """ISO-8601 (Amazon `LatestShipDate`, ML `sla.expected_date`) →
    datetime tz-aware normalizado pra UTC."""
    if not v:
        return None
    try:
        s = str(v)
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except (TypeError, ValueError):
        return None


async def run_check_marketplace_shipped_orders() -> dict[str, int]:
    """One sweep. Returns counters for logging/observability."""
    summary = {
        "candidates": 0, "stores_checked": 0, "shipped_found": 0,
        "bling_updated": 0, "local_updated": 0, "deadlines_updated": 0,
        "errors": 0,
    }
    # Tipo de envio (Flex) lido de carona nas consultas abaixo. O pedido Flex
    # (`flex_pedido`) é gravado junto com o prazo, na transação da varredura;
    # a Logística, no fim, numa transação própria (ver _registrar_flex).
    envios_lidos: list[flex_envio.EnvioLido] = []
    flex_mudaram = 0
    async with session_scope() as session:
        # Lock transacional: com o cron a cada 1 min (era 5) um tick lento
        # ainda pode estar rodando quando o próximo dispara. Sem o lock os
        # dois consultariam os mesmos candidatos e fariam PATCH duplicado no
        # Bling. Quem não pega o lock sai na hora — o tick seguinte cobre.
        got_lock = bool(
            (
                await session.execute(
                    text("SELECT pg_try_advisory_xact_lock(:ns, :k)"),
                    {"ns": SYNC_NAMESPACE, "k": _SWEEP_LOCK_KEY},
                )
            ).scalar()
        )
        if not got_lock:
            logger.info("shipment_check_already_running")
            summary["skipped_locked"] = 1
            return summary

        # One sweep = one DB transaction. The Bling PATCH calls happen
        # inside the transaction; failures roll back the local write,
        # keeping local and Bling in sync (worst case: Bling stamped,
        # local not — webhook will reconcile).
        candidates = await _load_candidates(session)
        summary["candidates"] = len(candidates)
        if not candidates:
            return summary

        # Group by `loja` (Bling store id) so we can resolve one
        # integration + open one client per group.
        by_loja: dict[str, list[BlingOrder]] = defaultdict(list)
        for o in candidates:
            if o.loja:
                by_loja[str(o.loja)].append(o)
        # bling_id (int) → pedido canônico, p/ a trilha de auditoria de situação.
        cand_by_id: dict[int, BlingOrder] = {
            int(o.bling_id): o for o in candidates if o.bling_id is not None
        }

        bling_integration = await _get_bling_integration(session)
        if bling_integration is None:
            logger.warning("shipment_check_no_bling_integration")
            return summary

        # One client for the entire sweep keeps rotated tokens coherent across
        # stores. The client durably persists them in its own short transaction.
        bling_client: BlingClient | None = None
        for loja, orders in by_loja.items():
            try:
                store, integration = await _resolve_store_and_integration(session, loja)
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "shipment_check_resolve_failed",
                    loja=loja, err=str(e)[:200],
                )
                summary["errors"] += 1
                continue
            if integration is None or store is None:
                logger.info(
                    "shipment_check_no_integration",
                    loja=loja, candidates=len(orders),
                )
                continue
            summary["stores_checked"] += 1

            deadlines: dict[int, datetime] = {}
            magalu_confirmations: dict[int, MagaluShipmentStatus] = {}
            amazon_confirmations: dict[int, AmazonShipmentConfirmation] = {}
            query_errors: list[str] = []
            envios: dict[int, dict[str, Any]] = {}
            ceps: dict[int, str] = {}
            prazos_agenda: dict[int, ml_agenda_envio.PrazoAgenda] = {}
            try:
                shipped_bling_ids = await _check_marketplace_shipped(
                    session, integration, orders, deadlines,
                    magalu_confirmations=magalu_confirmations,
                    amazon_confirmations=amazon_confirmations,
                    query_errors=query_errors,
                    envios=envios,
                    ceps=ceps,
                    prazos_agenda=prazos_agenda,
                )
            except Exception as e:  # noqa: BLE001
                logger.exception(
                    "shipment_check_marketplace_query_failed",
                    loja=loja, platform=integration.platform.value, err=str(e)[:200],
                )
                summary["errors"] += 1
                continue
            summary["shipped_found"] += len(shipped_bling_ids)
            summary["errors"] += len(query_errors)
            lidos_loja = _envios_lidos(integration, envios, cand_by_id, deadlines)
            # Pedido Flex na MESMA transação do prazo logo abaixo: o robô de
            # prioridade e a NF automática esperam o pedido ML/Shopee novo até
            # ele ter prazo ou tipo de envio (prioridade_estoque.
            # _esperando_tipo_envio) — com os dois juntos, "tem prazo e não
            # está em flex_pedido" é "não é Flex", nunca "ainda não gravou".
            # Num SAVEPOINT: falha aqui não derruba a varredura de envio.
            if lidos_loja:
                try:
                    async with session.begin_nested():
                        flex_mudaram += await flex_envio.registrar_pedidos_flex(
                            session, lidos_loja
                        )
                except Exception as e:  # noqa: BLE001
                    logger.warning(
                        "shipment_check_flex_pedido_falhou", loja=loja, err=str(e)[:200]
                    )
                    if flex_local.pedido_por_conta():
                        # M-373: com o prazo ou o tipo de envio, e sem `flex_pedido`, o pedido
                        # iria para outra tag como um normal. Os dois ficam para o minuto seguinte.
                        for lido in lidos_loja:
                            if lido.envio_flex:
                                deadlines.pop(lido.bling_id, None)
                        lidos_loja = [x for x in lidos_loja if not x.envio_flex]
            envios_lidos.extend(lidos_loja)
            # CEP da entrega que a loja diz (ML/Shopee, da MESMA leitura) na
            # MESMA transação do prazo logo abaixo: a NF automática segura o
            # pedido cujo CEP da loja difere do Bling e espera o recém-chegado
            # até ele ter prazo ou CEP (cep_loja.conferir_nf) — com os dois
            # juntos, "tem prazo e não tem CEP" é "a loja não deu o CEP",
            # nunca "ainda não gravou". SAVEPOINT: falha aqui não derruba nada
            # do que a varredura já faz (Flex, prazo, envio). Só o tipo do erro
            # vai ao log (nunca o CEP).
            if ceps:
                try:
                    async with session.begin_nested():
                        n_ceps = await cep_loja.registrar(
                            session, _ceps_lidos(ceps, cand_by_id)
                        )
                    if n_ceps:
                        summary["cep_loja"] = summary.get("cep_loja", 0) + n_ceps
                except Exception as e:  # noqa: BLE001
                    logger.warning(
                        "shipment_check_cep_loja_falhou", loja=loja, err=type(e).__name__
                    )

            # Prazo de despacho ("despachar até") capturado nas MESMAS
            # consultas acima — carimba mesmo quando nada foi enviado (é
            # justamente o pedido parado que precisa do corte na tela).
            # Cobre todas as linhas do bling_id (pedido multi-item);
            # IS DISTINCT FROM evita reescrever valor idêntico a cada tick.
            for _bid, _dl in deadlines.items():
                res = await session.execute(
                    update(BlingOrder)
                    .where(BlingOrder.bling_id == _bid)
                    .where(
                        BlingOrder.marketplace_ship_deadline.is_distinct_from(_dl)
                    )
                    .values(marketplace_ship_deadline=_dl)
                )
                if res.rowcount:
                    summary["deadlines_updated"] += 1
            # De onde saiu o prazo do ML de agência (a agenda: o dia, o "vendido
            # até / envie até", o SLA cru) — a dica da tela. SAVEPOINT: falha
            # aqui não derruba o prazo já gravado nem o resto da varredura.
            if prazos_agenda:
                try:
                    async with session.begin_nested():
                        n_agenda = await ml_agenda_envio.gravar_prazos(
                            session, integration.id, prazos_agenda
                        )
                    if n_agenda:
                        summary["prazos_agenda"] = summary.get("prazos_agenda", 0) + n_agenda
                except Exception as e:  # noqa: BLE001
                    logger.warning(
                        "shipment_check_prazo_agenda_falhou", loja=loja, err=type(e).__name__
                    )

            if not shipped_bling_ids:
                continue

            if bling_client is None:
                bling_client = await _build_bling_client(
                    session, bling_integration, persist_in_session=False,
                )
            for bling_id, real_ship_date in shipped_bling_ids.items():
                if integration.platform == IntegrationPlatform.AMAZON:
                    confirmation = amazon_confirmations.get(bling_id)
                    candidate = cand_by_id.get(bling_id)
                    if confirmation is None or candidate is None:
                        continue
                    try:
                        async with session.begin_nested():
                            applied = await apply_amazon_shipment(
                                session, bling_client, candidate, confirmation,
                            )
                        summary["bling_updated"] += int(applied.bling_updated)
                        summary["local_updated"] += applied.local_updated
                        summary["errors"] += int(applied.error)
                        logger.info(
                            "shipment_check_amazon_apply", bling_id=bling_id,
                            result=applied.reason, local_updated=applied.local_updated,
                        )
                        if applied.local_updated:
                            await _enfileirar_financeiro_amazon(int(bling_id))
                    except Exception as exc:
                        summary["errors"] += 1
                        logger.warning(
                            "shipment_check_amazon_apply_failed", bling_id=bling_id,
                            error_type=type(exc).__name__,
                        )
                    continue
                if integration.platform == IntegrationPlatform.MAGALU:
                    confirmation = magalu_confirmations.get(bling_id)
                    candidate = cand_by_id.get(bling_id)
                    if confirmation is None or candidate is None:
                        continue
                    try:
                        async with session.begin_nested():
                            applied = await apply_magalu_shipment(
                                session, bling_client, candidate, confirmation,
                            )
                        summary["bling_updated"] += int(applied.bling_updated)
                        summary["local_updated"] += applied.local_updated
                        summary["errors"] += int(applied.error)
                        logger.info(
                            "shipment_check_magalu_apply", bling_id=bling_id,
                            result=applied.reason, local_updated=applied.local_updated,
                        )
                    except Exception as exc:  # one failure must not roll back other orders
                        summary["errors"] += 1
                        logger.warning(
                            "shipment_check_magalu_apply_failed", bling_id=bling_id,
                            error_type=type(exc).__name__,
                        )
                    continue
                try:
                    with quem_fez(ROBO_ENVIO):  # M-173: quem fez
                        await bling_client.update_order_situacao(
                            int(bling_id), _SHIPPED_SITUACAO,
                        )
                    summary["bling_updated"] += 1
                    _cand = cand_by_id.get(int(bling_id))
                    if _cand is not None:
                        await record_margem_audit(
                            session,
                            acao="situacao",
                            pedido_bling=str(_cand.numero),
                            bling_id=bling_id,
                            sku=_cand.item_codigo,
                            valor_antigo=_cand.situacao,
                            valor_novo=_SHIPPED_SITUACAO,
                            origem="job_envio",
                            mudado_por=None,
                        )
                except httpx.HTTPStatusError as e:
                    # Bling returns 4xx if the order is already in the
                    # target situacao — treat as success and still stamp
                    # local. Other 4xx/5xx are real errors.
                    if e.response.status_code in (409, 422, 400):
                        logger.info(
                            "shipment_check_bling_already_state",
                            bling_id=bling_id, status=e.response.status_code,
                        )
                        # Alguém (integração nativa do Bling / painel) já pôs
                        # o pedido em 15 no Bling ANTES do nosso PATCH. Sem
                        # este registro a trilha fica cega: em 17/08 foram 78
                        # carimbos locais "fantasmas" num dia (corridas
                        # perdidas pro push do canal contra nosso poll de
                        # 1 min) e a auditoria não explicava quem/quando.
                        # Origem própria pra distinguir do flip que foi nosso.
                        _cand = cand_by_id.get(int(bling_id))
                        if _cand is not None:
                            await record_margem_audit(
                                session,
                                acao="situacao",
                                pedido_bling=str(_cand.numero),
                                bling_id=bling_id,
                                sku=_cand.item_codigo,
                                valor_antigo=_cand.situacao,
                                valor_novo=_SHIPPED_SITUACAO,
                                origem="job_envio_espelho",
                                mudado_por=None,
                            )
                    else:
                        logger.warning(
                            "shipment_check_bling_update_failed",
                            bling_id=bling_id, status=e.response.status_code,
                            body=e.response.text[:200],
                        )
                        summary["errors"] += 1
                        continue
                except Exception as e:  # noqa: BLE001
                    logger.warning(
                        "shipment_check_bling_update_error",
                        bling_id=bling_id, err=str(e)[:200],
                    )
                    summary["errors"] += 1
                    continue

                # Local stamp — covers every row of this order (multi-item).
                # Use the marketplace's reported ship-date when present;
                # fall back to operational-today (BRT, com cutoff
                # de _operational_ship_date) quando o marketplace não
                # devolveu timestamp. Antes de 10h BRT a fallback vai
                # pra ontem — quase certo que é despacho da véspera
                # detectado na madrugada/cedo da manhã.
                ship_date = real_ship_date or _operational_ship_date(datetime.now(UTC))
                # Só carimba em_andamento_data quando ainda está NULL — nunca
                # sobrescreve data correta de pedido já marcado como enviado
                # (ex.: marketplace reporta D+1/D+2 por delay de processamento
                # e re-carimbava dia errado). Situação sempre atualiza — esse
                # serviço existe justamente pra promover pedidos a situacao=15.
                result = await session.execute(
                    update(BlingOrder)
                    .where(BlingOrder.bling_id == int(bling_id))
                    .values(
                        em_andamento_data=func.coalesce(
                            BlingOrder.em_andamento_data, ship_date,
                        ),
                        situacao=str(_SHIPPED_SITUACAO),
                    )
                )
                summary["local_updated"] += result.rowcount or 0
                if integration.platform == IntegrationPlatform.AMAZON:
                    await _enfileirar_financeiro_amazon(int(bling_id))

    if envios_lidos:
        summary["flex_pedidos"] = flex_mudaram
        await _registrar_flex(envios_lidos, summary)

    # `situacoes` no log denuncia worker com imagem velha. Em 04/09 o
    # container do cron rodou 20h com o código anterior ao 912a6a6, cujo
    # _OPEN_SITUACOES era ("83965", "6") — sem o 21, que virou a situação de
    # etiqueta enviada em 03/09. Nenhum pedido novo entrava na varredura e o
    # sintoma era só `bling_updated=0`, indistinguível de "nada a enviar".
    # Com esta linha, um worker defasado aparece como situacoes=83965,6.
    logger.info("shipment_check_done", situacoes=",".join(_OPEN_SITUACOES), **summary)
    return summary


# ─── Flex: tipo de envio lido de carona ────────────────────────────


def _envios_lidos(
    integration: Integration,
    envios: dict[int, dict[str, Any]],
    cand_by_id: dict[int, BlingOrder],
    deadlines: dict[int, datetime],
) -> list[flex_envio.EnvioLido]:
    """Monta o registro de cada envio lido nesta loja (ML: o `/shipments` do
    passe 2; Shopee: o pedido do lote). O prazo é o "despachar até" que o
    próprio sweep já capturou (ou o que já estava no banco)."""
    plataforma = flex_envio.plataforma_flex(integration.platform)
    if plataforma is None:
        return []
    out: list[flex_envio.EnvioLido] = []
    for bid, campos in envios.items():
        o = cand_by_id.get(int(bid))
        if o is None or campos.get("envio_flex") is None:
            continue
        out.append(
            flex_envio.EnvioLido(
                bling_id=int(bid),
                plataforma=plataforma,
                integration_id=integration.id,
                numero=str(o.numero) if o.numero else None,
                numeroloja=str(o.numeroloja) if o.numeroloja else None,
                envio_tipo=campos.get("envio_tipo"),
                envio_flex=bool(campos["envio_flex"]),
                prazo=deadlines.get(int(bid)) or getattr(o, "marketplace_ship_deadline", None),
                anuncios=tuple(campos.get("anuncios") or ()),
            )
        )
    return out


def _ceps_lidos(
    ceps: dict[int, str], cand_by_id: dict[int, BlingOrder]
) -> list[cep_loja.CepLido]:
    """O CEP da entrega de cada pedido lido nesta loja (só o CEP e o número)."""
    out: list[cep_loja.CepLido] = []
    for bid, cep in ceps.items():
        o = cand_by_id.get(int(bid))
        if o is None or not cep:
            continue
        out.append(
            cep_loja.CepLido(
                bling_id=int(bid), numero=str(o.numero) if o.numero else None, cep=cep
            )
        )
    return out


async def _registrar_flex(lidos: list[flex_envio.EnvioLido], summary: dict[str, int]) -> None:
    """Grava o tipo de envio nas linhas da Logística, numa transação PRÓPRIA
    e curta: a do sweep segura o lock e as chamadas ao Bling por segundos —
    escrever na `logistica` dentro dela prenderia a linha que o motor de 5 em
    5 min quer atualizar. Falha aqui não derruba a varredura de envio (o
    minuto seguinte lê de novo). Os pedidos Flex (`flex_pedido`) já foram
    gravados na transação da varredura, junto com o prazo; mudou algum, o
    motor do Flex é avisado."""
    summary["flex_lidos"] = len(lidos)
    try:
        async with session_scope() as session:
            summary["flex_logistica"] = await flex_envio.registrar_logistica(session, lidos)
    except Exception as e:  # noqa: BLE001
        logger.warning("shipment_check_flex_falhou", lidos=len(lidos), err=str(e)[:200])
    if summary.get("flex_pedidos"):
        await _reavaliar_flex()


async def _reavaliar_flex() -> None:
    """Pedido Flex novo (ou que mudou) = saldo Flex da família menor: pede ao
    worker default o passe barato do motor (`flex_reavaliar_run` — só banco,
    só DESLIGA). Um por minuto no máximo (id do job pelo minuto). Com
    `flex_modo=desligado` nem enfileira. Falha aqui não atrapalha nada: a
    varredura de 15 em 15 min cobre."""
    await flex_config.carregar()  # o modo pode vir da tela (flex_ajuste)
    if flex_config.modo() == flex_config.MODO_DESLIGADO:
        return
    try:
        from app.worker_pool import get_arq_pool

        pool = await get_arq_pool()
        minuto = datetime.now(UTC).strftime("%Y%m%d%H%M")
        await pool.enqueue_job("flex_reavaliar_run", _job_id=f"flex_reavaliar:{minuto}")
    except Exception as e:  # noqa: BLE001
        logger.warning("shipment_check_flex_reavaliar_falhou", err=str(e)[:200])


# ─── candidate loading ─────────────────────────────────────────────


async def _enfileirar_financeiro_amazon(bling_id: int) -> None:
    """A Amazon só publica as taxas do pedido (Finances API) DEPOIS que ele
    sai; antes disso o financeiro fica "not posted yet". A esteira de retry
    espaça as tentativas (30min, 6h, 1d, 1d, 3d...) e desiste na 8ª, então a
    Margem da kia ficava dias sem valor — ou pra sempre, quando o pedido
    demorava a sair (Eduardo, 08/09: 294149 e 294343 presos com 21 e 10
    tentativas enquanto a Amazon já tinha as taxas). Como este job é quem
    descobre que o pedido saiu, ele mesmo pede o financeiro na hora. Falha
    aqui não pode derrubar a varredura de envio."""
    try:
        from app.worker_pool import get_arq_financials_pool  # tardio: evita ciclo

        pool = await get_arq_financials_pool()
        await pool.enqueue_job(
            "sync_marketplace_financials_for_order_run", int(bling_id), "shipped"
        )
        logger.info("shipment_check_financeiro_enfileirado", bling_id=bling_id)
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "shipment_check_financeiro_enfileirar_falhou", bling_id=bling_id, err=str(e)[:200]
        )


async def _load_candidates(session: AsyncSession) -> list[BlingOrder]:
    """One row per (bling_id, numeroloja, loja) — we use item_index=0
    as the canonical row to avoid hitting the marketplace N times for
    one multi-item order.

    Critério: situação em _OPEN_SITUACOES (`21` etiqueta enviada — Em
    digitação; `83965` legado; `6` em aberto) + dentro da janela temporal.
    Antes filtrava `em_andamento_data IS NULL` também, mas o fix e081e0d
    carimba data já na etiqueta (21/83965, provisório = dia da etiqueta),
    então 100% dos pedidos novos com etiqueta têm data — o IS NULL zerava
    os candidatos.
    O COALESCE no UPDATE (commit 4d3e088) garante que a data atual
    não é sobrescrita quando o marketplace responde divergente.
    """
    cutoff = datetime.now(UTC) - _CANDIDATE_WINDOW
    rows = (
        await session.execute(
            select(BlingOrder)
            .where(
                and_(
                    BlingOrder.situacao.in_(_OPEN_SITUACOES),
                    BlingOrder.created_at >= cutoff,
                    BlingOrder.item_index == 0,  # one row per order
                    BlingOrder.numeroloja.isnot(None),
                    BlingOrder.loja.isnot(None),
                )
            )
            .limit(2000)  # safety: prevent runaway if backlog ever explodes
        )
    ).scalars().all()
    return list(rows)


# ─── store/integration resolution ──────────────────────────────────


async def _resolve_store_and_integration(
    session: AsyncSession, bling_loja_id: str,
) -> tuple[Store | None, Integration | None]:
    """Resolves a Bling store id (`bling_orders.loja`, stored as text)
    to a Store row and its marketplace Integration. Mirrors the
    pattern in marketplace_financials._resolve_store_and_integration."""
    try:
        loja_int = int(bling_loja_id)
    except (TypeError, ValueError):
        return None, None
    store = (
        await session.execute(
            select(Store).where(Store.bling_store_id == loja_int).limit(1)
        )
    ).scalar_one_or_none()
    if store is None:
        return None, None
    integration: Integration | None = None
    if store.integration_id is not None:
        integration = await session.get(Integration, store.integration_id)
    if integration is None:
        # Fallback: find by store + platform. The marketplace_financials
        # helper does the same. Use the store's marketplace enum directly.
        platform = _platform_for_marketplace(store.marketplace.value)
        if platform is not None:
            integration = (
                await session.execute(
                    select(Integration)
                    .where(Integration.store_id == store.id)
                    .where(Integration.platform == platform)
                    .limit(1)
                )
            ).scalar_one_or_none()
    return store, integration


def _platform_for_marketplace(marketplace_value: str) -> IntegrationPlatform | None:
    try:
        return IntegrationPlatform(marketplace_value)
    except ValueError:
        return None


async def _get_bling_integration(session: AsyncSession) -> Integration | None:
    return (
        await session.execute(
            select(Integration)
            .where(Integration.platform == IntegrationPlatform.BLING)
            .limit(1)
        )
    ).scalar_one_or_none()


async def _build_bling_client(
    session: AsyncSession, integration: Integration,
    *, persist_in_session: bool = True,
) -> BlingClient:
    creds = decrypt_json(integration.credentials)

    async def _persist(new_creds: dict) -> None:
        integration.credentials = encrypt_json(new_creds)
        exp = new_creds.get("expires_at")
        if exp:
            integration.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
        await session.flush()

    # Bling already persists each token rotation durably using integration_id.
    # Magalu's per-order savepoints must not lock this row in the sweep's
    # outer transaction, which can deadlock a subsequent token rotation.
    return BlingClient(
        creds, on_token_refresh=_persist if persist_in_session else None,
        integration_id=integration.id,
    )


# ─── per-marketplace shipment checks ───────────────────────────────


async def _check_marketplace_shipped(
    session: AsyncSession,
    integration: Integration,
    orders: list[BlingOrder],
    deadlines: dict[int, datetime] | None = None,
    *,
    magalu_confirmations: dict[int, MagaluShipmentStatus] | None = None,
    amazon_confirmations: dict[int, AmazonShipmentConfirmation] | None = None,
    query_errors: list[str] | None = None,
    envios: dict[int, dict[str, Any]] | None = None,
    ceps: dict[int, str] | None = None,
    prazos_agenda: dict[int, ml_agenda_envio.PrazoAgenda] | None = None,
) -> dict[int, date | None]:
    """Returns `{bling_id: real_ship_date_BRT}` for orders the marketplace
    reports as shipped. Value is None when the marketplace surfaced the
    shipped state without a usable timestamp — callers fall back to
    today-in-BRT in that case. Soft-fails per order — one bad fetch
    doesn't drop the rest.

    `deadlines` (opcional, mutado in-place): recebe `{bling_id: "despachar
    até" (UTC)}` capturado de carona nas mesmas respostas — Shopee
    `ship_by_date`, TikTok `rts_sla_time`, Amazon `LatestShipDate` (DBA: fim
    da janela da etiqueta / 14:00, ver `_prazo_amazon`), ML
    `/shipments/{id}/sla` (este só quando ainda NULL no banco: custa 1
    request extra por pedido). ML de AGÊNCIA com agenda da conta: o prazo
    sai da agenda a cada passada (`prazos_agenda` recebe o cálculo, ver
    services/ml_agenda_envio).

    `envios` (opcional, mutado in-place): `{bling_id: {"envio_tipo",
    "envio_flex"}}` do pedido cujo envio foi lido aqui — Shopee pelo canal do
    lote, ML pelo `/shipments` do passe 2 (pedido que o ML já dá como enviado
    no próprio `/orders` não tem o envio lido, e não precisa: já saiu).

    `ceps` (opcional, mutado in-place): `{bling_id: CEP da entrega}` (8
    dígitos) que a loja informou, das MESMAS respostas — Shopee
    `recipient_address.zipcode` do lote (pedido com `com_cep`), ML
    `receiver_address.zip_code` do `/shipments` do passe 2. Só o CEP; ler o
    CEP nunca muda nada do resto (ver services/cep_loja)."""
    if deadlines is None:
        deadlines = {}
    creds = decrypt_json(integration.credentials)
    # ML/Amazon consultam vários pedidos em paralelo (_PER_ORDER_CONCURRENCY)
    # e qualquer uma dessas tasks pode disparar um refresh de token, que grava
    # na MESMA AsyncSession. AsyncSession/asyncpg não aceitam duas operações
    # simultâneas na mesma conexão ("another operation is in progress"), então
    # o flush do refresh fica serializado por este lock.
    persist_lock = asyncio.Lock()

    async def _persist(new_creds: dict) -> None:
        async with persist_lock:
            integration.credentials = encrypt_json(new_creds)
            exp = new_creds.get("expires_at")
            if exp:
                integration.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
            await session.flush()

    platform = integration.platform
    shipped: dict[int, date | None] = {}

    if platform == IntegrationPlatform.MAGALU:
        if integration.archived_at is not None or integration.status != "active":
            return shipped
        # Magalu's own client persists token rotations with a separate locked
        # session; do not attach the sweep's long-lived credential callback.
        client = MagaluClient(creds, integration_id=integration.id)
        sem = asyncio.Semaphore(2)

        async def one_magalu(order: BlingOrder):
            async with sem:
                return order, await get_magalu_shipment_status(client, order.numeroloja)

        targets = [order for order in orders if order.numeroloja and order.bling_id]
        results = await asyncio.gather(
            *(one_magalu(order) for order in targets), return_exceptions=True,
        )
        failures = 0
        for result in results:
            if isinstance(result, BaseException):
                failures += 1
                if query_errors is not None:
                    query_errors.append("request_failed")
                continue
            order, confirmation = result
            bid = int(order.bling_id)
            if not confirmation.confirmed:
                if confirmation.reason not in ("not_shipped", "order_not_shipped"):
                    failures += 1
                    if query_errors is not None:
                        query_errors.append(confirmation.reason or "invalid_response")
                logger.info(
                    "shipment_check_magalu_pending", bling_id=bid, reason=confirmation.reason,
                )
                continue
            shipped[bid] = (
                confirmation.shipped_at.astimezone(_BRT).date()
                if confirmation.shipped_at else None
            )
            if magalu_confirmations is not None:
                magalu_confirmations[bid] = confirmation
        logger.info(
            "shipment_check_magalu", orders=len(targets), shipped=len(shipped), errors=failures,
        )

    elif platform == IntegrationPlatform.SHOPEE:
        client = ShopeeClient(creds, on_token_refresh=_persist)
        order_sns = [str(o.numeroloja) for o in orders if o.numeroloja]
        # Com os anúncios do pedido quando o envio é lido (o Flex, revisão de
        # 07/12/2026).
        extra: dict[str, bool] = {"com_itens": True} if envios is not None else {}
        if ceps is not None:
            status_map = await client.get_order_status_map(order_sns, com_cep=True, **extra)
        else:
            status_map = await client.get_order_status_map(order_sns, **extra)
        for o in orders:
            if not o.numeroloja or not o.bling_id:
                continue
            info = status_map.get(str(o.numeroloja))
            if not info:
                continue
            dl = _epoch_to_utc_dt(info.get("ship_by_date"))
            if dl is not None:
                deadlines[int(o.bling_id)] = dl
            if envios is not None:
                campos = flex_envio.campos_envio(flex_envio.PLATAFORMA_SHOPEE, info)
                if campos:
                    # Os anúncios do pedido (revisão de 07/12/2026): o pedido
                    # Flex sem peça no local desliga o Flex deles.
                    anuncios = flex_envio.anuncios_do_pedido(flex_envio.PLATAFORMA_SHOPEE, info)
                    envios[int(o.bling_id)] = (
                        {**campos, "anuncios": anuncios} if anuncios else campos
                    )
            if ceps is not None:
                cep = cep_loja.normalizar(info.get("cep"))
                if cep:
                    ceps[int(o.bling_id)] = cep
            if info.get("status") in _SHOPEE_SHIPPED:
                shipped[int(o.bling_id)] = _epoch_to_brt_date(info.get("update_time"))
        logger.info(
            "shipment_check_shopee",
            orders=len(orders), found_in_response=len(status_map),
            shipped=len(shipped),
        )
        await _registrar_resposta_da_loja(
            integration, pedidos=len(order_sns), responderam=len(status_map)
        )

    elif platform == IntegrationPlatform.TIKTOK:
        client = TikTokClient(creds, on_token_refresh=_persist)
        order_ids = [str(o.numeroloja) for o in orders if o.numeroloja]
        status_map = await client.get_order_status_map(order_ids)
        for o in orders:
            if not o.numeroloja or not o.bling_id:
                continue
            info = status_map.get(str(o.numeroloja))
            if not info:
                continue
            dl = _epoch_to_utc_dt(info.get("rts_sla_time"))
            if dl is not None:
                deadlines[int(o.bling_id)] = dl
            if info.get("status") in _TIKTOK_SHIPPED:
                shipped[int(o.bling_id)] = _epoch_to_brt_date(info.get("update_time"))
        logger.info(
            "shipment_check_tiktok",
            orders=len(orders), found_in_response=len(status_map),
            shipped=len(shipped),
        )
        await _registrar_resposta_da_loja(
            integration, pedidos=len(order_ids), responderam=len(status_map)
        )

    elif platform == IntegrationPlatform.ML:
        client = MercadoLivreClient(creds, on_token_refresh=_persist)
        sem = asyncio.Semaphore(_PER_ORDER_CONCURRENCY)
        targets = [
            o for o in orders
            if o.numeroloja and o.bling_id and not _skip_not_found(f"ml:{o.numeroloja}")
        ]
        # A agenda de envio da conta e o último SLA de cada pedido: só o BANCO
        # (sessão própria, nunca levanta). A leitura da agenda no ML é o cron
        # `ml_agenda_envio_leitura` — nenhuma chamada a mais aqui dentro.
        agendas = await ml_agenda_envio.agendas_para_o_robo(getattr(integration, "id", None))
        slas_gravados = (
            await ml_agenda_envio.slas_gravados(int(o.bling_id) for o in targets)
            if agendas
            else {}
        )

        async def _one_ml(o: BlingOrder) -> tuple[int, date | None] | None:
            """Estado de envio de UM pedido ML. None = não enviado/erro."""
            async with sem:
                return await _ml_shipped_for(
                    client, o, deadlines, envios=envios, ceps=ceps,
                    agendas=agendas, prazos_agenda=prazos_agenda,
                    slas_gravados=slas_gravados,
                )

        results = await asyncio.gather(
            *(_one_ml(o) for o in targets), return_exceptions=True,
        )
        for res in results:
            if isinstance(res, BaseException) or res is None:
                continue
            shipped[res[0]] = res[1]
        logger.info(
            "shipment_check_ml",
            orders=len(orders), queried=len(targets), shipped=len(shipped),
        )

    elif platform == IntegrationPlatform.AMAZON:
        client = AmazonClient(creds, on_token_refresh=_persist)
        sem = asyncio.Semaphore(_PER_ORDER_CONCURRENCY)

        own_shipping_orders: dict[int, BlingOrder] = {}

        async def _one_amazon(o: BlingOrder) -> tuple[int, date | None] | None:
            async with sem:
                return await _amazon_shipped_for(
                    client, o, deadlines, own_shipping_orders=own_shipping_orders,
                    amazon_confirmations=amazon_confirmations,
                )

        targets = [o for o in orders if o.numeroloja and o.bling_id]
        results = await asyncio.gather(
            *(_one_amazon(o) for o in targets), return_exceptions=True,
        )
        for res in results:
            if isinstance(res, BaseException) or res is None:
                continue
            shipped[res[0]] = res[1]
        # All SP-API tasks have finished before reusing the session. Only
        # explicit seller-fulfilled Shipped orders with no EasyShip enter the
        # physical Correios fallback; native Amazon confirmations are unchanged.
        correios = await load_amazon_correios_confirmations(
            session, list(own_shipping_orders.values()),
        )
        for bid, confirmation in correios.items():
            shipped[bid] = confirmation.shipped_at.astimezone(_BRT).date()
            if amazon_confirmations is not None:
                amazon_confirmations[bid] = confirmation
        logger.info(
            "shipment_check_amazon", orders=len(orders), shipped=len(shipped),
            correios=len(correios),
        )

    else:
        logger.info(
            "shipment_check_platform_unsupported",
            platform=platform.value, orders=len(orders),
        )

    return shipped


async def _ml_shipped_for(
    client: MercadoLivreClient,
    o: BlingOrder,
    deadlines: dict[int, datetime] | None = None,
    *,
    envios: dict[int, dict[str, Any]] | None = None,
    ceps: dict[int, str] | None = None,
    agendas: dict[str, ml_agenda_envio.Agenda] | None = None,
    prazos_agenda: dict[int, ml_agenda_envio.PrazoAgenda] | None = None,
    slas_gravados: dict[int, datetime] | None = None,
) -> tuple[int, date | None] | None:
    """`(bling_id, data_envio)` se o ML confirma que o pacote saiu; None se
    não saiu (ou se a consulta falhou). Extraído do laço pra rodar N pedidos
    em paralelo — a lógica de decisão é idêntica à de antes.

    `envios` recebe o tipo de envio (Flex) e `ceps` o CEP da entrega
    (`receiver_address.zip_code`) do `/shipments` que o passe 2 já busca —
    nenhuma chamada a mais.

    `agendas` = a agenda de envio da conta por tipo de logística (ver
    services/ml_agenda_envio). Pedido de agência NÃO enviado com agenda: o
    prazo sai dela a cada passada (`prazos_agenda` recebe o cálculo).
    `slas_gravados` = o último SLA guardado por pedido (o piso/teto quando o
    `/sla` falha e a memória está vazia)."""
    numeroloja = str(o.numeroloja)
    order_id = _ml_pack_real_order.get(numeroloja, numeroloja)
    via_pack = order_id != numeroloja
    try:
        data = await client.get_order(order_id)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404 and not via_pack:
            # Pode ser um PACK id (compra de carrinho) — resolve e re-tenta
            # com o pedido real. Só se nem o pack existir é que o pedido de
            # fato não pertence a essa conta (aí entra em backoff).
            real_id = await _ml_resolve_pack(client, numeroloja)
            if real_id is None:
                return None
            try:
                data = await client.get_order(real_id)
            except Exception as e2:  # noqa: BLE001
                logger.warning(
                    "shipment_check_ml_order_failed",
                    numeroloja=numeroloja, order_id=real_id, err=str(e2)[:200],
                )
                return None
        elif e.response.status_code == 404:
            # Pedido real (cacheado do pack) sumiu — não deveria acontecer;
            # trata como "não é meu" e entra em backoff.
            _mark_not_found(f"ml:{numeroloja}")
            logger.info("shipment_check_ml_order_404", numeroloja=numeroloja)
            return None
        else:
            logger.warning(
                "shipment_check_ml_order_failed",
                numeroloja=numeroloja, status=e.response.status_code,
            )
            return None
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "shipment_check_ml_order_failed",
            numeroloja=numeroloja, err=str(e)[:200],
        )
        return None

    # Skip cancelled orders outright — top-level status=cancelled means the
    # buyer/seller dropped the order; no shipment is ever going to happen,
    # no need to ask ML for a shipment row.
    top_status = data.get("status")
    if top_status == "cancelled":
        return None

    # Pass 1 — order/shipping level says shipped/delivered outright.
    ship_status = ((data.get("shipping") or {}) or {}).get("status")
    if (ship_status and str(ship_status).lower() in _ML_SHIPPED) or (
        top_status and str(top_status).lower() in _ML_SHIPPED
    ):
        return int(o.bling_id), _iso_to_brt_date(
            data.get("last_updated") or data.get("date_closed")
        )

    # Pass 2 — order.status still "paid" but the shipment may already be
    # moving. ML's order endpoint lags the shipment state: once the seller
    # hands the package off and it gets scanned anywhere downstream
    # (drop-off, hub, packing list, first mile), `/shipments/{id}` flips to
    # status=ready_to_ship with a substatus that means "no longer with the
    # seller", while the order resource still says status=paid.
    #
    # INCLUSION list — only confirmed-handoff substatuses count. The previous
    # "exclusion" version (everything outside {pending, printed,
    # ready_to_print} = shipped) falsely flipped 335 orders on 2026-05-26
    # because `invoice_pending` (NF not yet emitted) wasn't in the exclusion
    # set. Inclusion is safer: any new substatus ML emits goes to NOT shipped
    # until we explicitly whitelist it.
    shipment_id = (data.get("shipping") or {}).get("id")
    if not shipment_id:
        return None
    try:
        ship_data = await client.get_shipment(str(shipment_id))
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "shipment_check_ml_shipment_failed",
            numeroloja=o.numeroloja, shipment_id=shipment_id, err=str(e)[:200],
        )
        return None
    campos = flex_envio.campos_envio(flex_envio.PLATAFORMA_ML, ship_data)
    if envios is not None and o.bling_id and campos:
        # Os anúncios vêm do PEDIDO já lido (revisão de 07/12/2026).
        anuncios = flex_envio.anuncios_do_pedido(flex_envio.PLATAFORMA_ML, data)
        envios[int(o.bling_id)] = {**campos, "anuncios": anuncios} if anuncios else campos
    if ceps is not None and o.bling_id:
        # Só o CEP sai do envio; nunca atrapalha a decisão de envio abaixo.
        try:
            cep = cep_loja.do_envio_ml(ship_data)
        except Exception:  # noqa: BLE001
            cep = None
        if cep:
            ceps[int(o.bling_id)] = cep
    # Flex não passa por agência: sai de São Bernardo no dia (ou no seguinte,
    # pelo corte que o próprio ML dá). O "+1 dia" de _ml_corte_agencia é só
    # para o pedido que a operação leva à agência na manhã seguinte.
    eh_flex = campos.get("envio_flex") is True
    substatus = str(ship_data.get("substatus") or "").lower()
    ship_status2 = str(ship_data.get("status") or "").lower()
    if ship_status2 in _ML_SHIPPED or (
        ship_status2 == "ready_to_ship"
        and substatus in _ML_CONFIRMED_SHIPPED_SUBSTATUS
    ):
        return int(o.bling_id), _iso_to_brt_date(
            ship_data.get("last_updated") or ship_data.get("date_created")
        )

    # NÃO enviado, pedido de AGÊNCIA de conta com agenda (dono, 30/11/2026):
    # o prazo é o "envie até" do dia em que o pedido sai pela agenda da conta,
    # RECALCULADO a cada passada (vale sempre a agenda atual). O `/sla` é o
    # piso do dia e, com hora (envio liberado), o teto (cache curto). Sem o SLA
    # (nem lido agora, nem guardado), o prazo gravado fica como está. Sem
    # agenda, segue abaixo.
    tipo = flex_envio.tipo_envio_ml(ship_data)
    agenda = (
        (agendas or {}).get(tipo)
        if tipo in ml_agenda_envio.TIPOS_AGENCIA and not eh_flex
        else None
    )
    if deadlines is not None and agenda is not None and o.bling_id:
        conhecido, prazo_sla = await _ml_sla_do_envio(
            client, str(shipment_id), f"{ship_status2}/{substatus}"
        )
        if not conhecido:
            prazo_sla = (slas_gravados or {}).get(int(o.bling_id))
            if prazo_sla is None:
                return None
        calc = ml_agenda_envio.prazo_do_pedido(
            agenda, str(tipo), pedido=data, envio=ship_data, prazo_sla=prazo_sla
        )
        if calc is not None:
            deadlines[int(o.bling_id)] = calc.prazo
            if prazos_agenda is not None:
                prazos_agenda[int(o.bling_id)] = calc
            return None

    # Sem agenda (coleta, Flex, conta sem agenda): aproveita que já temos o
    # shipment em mãos pra capturar o "despachar até" (/sla.expected_date =
    # horário de corte: 13:00 em coleta, 23:59 em agência — este ganha +1 dia
    # quando cai no próprio dia, ver _ml_corte_agencia; o Flex nunca). Só
    # quando ainda NULL no banco: custa 1 request extra por pedido.
    if deadlines is not None and o.marketplace_ship_deadline is None:
        try:
            sla = await client.get_shipment_sla(str(shipment_id))
            dl = _iso_to_utc_dt(sla.get("expected_date"))
            if dl is not None:
                deadlines[int(o.bling_id)] = dl if eh_flex else _ml_corte_agencia(dl)
        except Exception as e:  # noqa: BLE001
            logger.info(
                "shipment_check_ml_sla_failed",
                numeroloja=numeroloja, err=str(e)[:120],
            )
    return None


async def _ml_resolve_pack(
    client: MercadoLivreClient, numeroloja: str,
) -> str | None:
    """Resolve um numeroloja que deu 404 em `/orders` como PACK id.

    Devolve o id do primeiro pedido real do pacote (todos compartilham o
    mesmo envio) e guarda no cache do processo. None = também não é pack →
    o pedido realmente não pertence a essa conta; marca backoff."""
    try:
        pack = await client.get_pack(numeroloja)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            _mark_not_found(f"ml:{numeroloja}")
            logger.info("shipment_check_ml_order_404", numeroloja=numeroloja)
        else:
            logger.warning(
                "shipment_check_ml_pack_failed",
                numeroloja=numeroloja, status=e.response.status_code,
            )
        return None
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "shipment_check_ml_pack_failed",
            numeroloja=numeroloja, err=str(e)[:200],
        )
        return None
    ids = [str((po or {}).get("id") or "").strip() for po in pack.get("orders") or []]
    ids = [i for i in ids if i]
    if not ids:
        _mark_not_found(f"ml:{numeroloja}")
        logger.info("shipment_check_ml_pack_empty", numeroloja=numeroloja)
        return None
    _ml_pack_real_order[numeroloja] = ids[0]
    logger.info(
        "shipment_check_ml_pack_resolved",
        numeroloja=numeroloja, order_id=ids[0], orders_in_pack=len(ids),
    )
    return ids[0]


# ── Prazo do DBA (Vinicius, 27/10/2026) ─────────────────────────────────────
# A Amazon passou a exigir que o pacote DBA (etiqueta da Amazon, coleta ou
# ponto) seja entregue até 14:00: "tudo que eu vender até 11 horas eu preciso
# postar até 14:00". O `LatestShipDate` do pedido continua vindo 23:59, então
# a tela mostrava "envio 27/10 23:59" (pedido 306103) e só ficava vermelha
# 10 h depois do horário real. O horário certo é o fim da janela da etiqueta
# (`packageTimeSlot.endTime` da Easy Ship). Enquanto o app não tem o papel da
# Easy Ship (403 em todas as lojas em 27/10), vale 14:00 do DIA do
# LatestShipDate (ver `_corte_dba`). Envio próprio (MFN sem EasyShip) e pacote
# que já saiu seguem com o LatestShipDate.
#
# 02/12/2026 (o dono, pedido 702-1486176-0865033): até aqui o dia saía da hora
# da venda (até 11:00 → hoje; depois → amanhã) e a venda das 11:04 ficou
# "amanhã 14:00" com a Amazon pedindo "envie hoje". Lido na SP-API (45 dias,
# vendas DBA em dia útil): o corte da Amazon é MEIO-DIA — kfa ainda "mesmo
# dia" às 12:01, kia às 11:33 e "dia seguinte" às 12:08, poofy 11:55 e 12:08.
# O LatestShipDate já traz esse corte, os fins de semana, os feriados e o
# manuseio maior de cada produto; o DaVinci só troca a hora: 14:00 desse dia,
# nunca depois do LatestShipDate. A janela da etiqueta (Easy Ship), quando dá
# para ler, continua valendo como vem.
_AMAZON_DBA_CORTE_HORA = 14
# Pacote agendado (etiqueta comprada) — só aí existe janela na Easy Ship.
_EASYSHIP_AGENDADO = frozenset({"PendingPickUp", "PendingDropOff"})
# A varredura roda a cada minuto e a janela quase nunca muda: lida no máximo a
# cada 15 min por pedido. Loja que deu 403 só é perguntada de novo após 1 h.
_EASYSHIP_JANELA_TTL_S = 15 * 60
_EASYSHIP_NEGADO_TTL_S = 60 * 60
_easyship_janela: dict[str, tuple[float, datetime | None]] = {}
_easyship_negado_ate: dict[str, float] = {}


def _corte_14h(dia: date) -> datetime:
    """14:00 BRT do `dia` (domingo vira segunda), em UTC."""
    if dia.weekday() == 6:  # domingo
        dia += timedelta(days=1)
    corte = datetime(dia.year, dia.month, dia.day, _AMAZON_DBA_CORTE_HORA, tzinfo=_BRT)
    return corte.astimezone(UTC)


def _corte_dba(latest_ship: datetime) -> datetime:
    """Corte do DBA sem a janela da Easy Ship: 14:00 BRT do dia do
    LatestShipDate — o dia é o da Amazon (corte do meio-dia, fim de semana,
    feriado e manuseio já vêm nele) — e NUNCA depois do LatestShipDate
    (o dono, 02/12/2026: "isso não pode acontecer")."""
    return min(_corte_14h(latest_ship.astimezone(_BRT).date()), latest_ship)


async def _fim_janela_easyship(client: AmazonClient, order_id: str) -> datetime | None:
    """Fim da janela da etiqueta DBA (UTC), com o cache acima. None quando a
    loja não deixa ler a Easy Ship (403) ou o pacote não tem janela."""
    agora = time.monotonic()
    loja = client.seller_id or client.marketplace_id
    if _easyship_negado_ate.get(loja, 0.0) > agora:
        return None
    guardado = _easyship_janela.get(order_id)
    if guardado is not None and guardado[0] > agora:
        return guardado[1]
    fim = _iso_to_utc_dt(await client.get_easyship_janela_fim(order_id))
    if client.easyship_negado:
        _easyship_negado_ate[loja] = agora + _EASYSHIP_NEGADO_TTL_S
        return None
    if len(_easyship_janela) > 2000:
        for k in [k for k, (ate, _) in _easyship_janela.items() if ate <= agora]:
            del _easyship_janela[k]
    _easyship_janela[order_id] = (agora + _EASYSHIP_JANELA_TTL_S, fim)
    return fim


async def _prazo_amazon(
    client: AmazonClient, result: dict[str, Any], order_id: str, latest_ship: datetime,
) -> datetime:
    """O "despachar até" do pedido Amazon (ver "Prazo do DBA" acima)."""
    easy = str(result.get("easyship_status") or "").strip()
    if not easy or easy in AMAZON_EASYSHIP_SAIU:
        return latest_ship
    if easy in _EASYSHIP_AGENDADO:
        fim = await _fim_janela_easyship(client, order_id)
        if fim is not None:
            return fim
    return _corte_dba(latest_ship)


async def _amazon_shipped_for(
    client: AmazonClient,
    o: BlingOrder,
    deadlines: dict[int, datetime] | None = None,
    *,
    own_shipping_orders: dict[int, BlingOrder] | None = None,
    amazon_confirmations: dict[int, AmazonShipmentConfirmation] | None = None,
) -> tuple[int, date | None] | None:
    """`(bling_id, data_envio)` quando a Amazon confirma que o pacote saiu.

    Amazon vira OrderStatus pra "Shipped" no momento em que a NF é emitida,
    ANTES de o pacote sair. Quem sabe a verdade é o EasyShipShipmentStatus:
    só os estados de `_AMAZON_EASYSHIP_SAIU` confirmam que o pacote deixou o
    galpão. "PendingPickUp" (esperando a transportadora buscar) e
    "PendingDropOff" (esperando NÓS levarmos ao ponto) contam como não
    enviado, e estado desconhecido também. Sem EasyShip, só AFN explícito
    (expedição pela Amazon/FBA) permite confirmar pelo `order_status`.
    MFN + Shipped sem EasyShip apenas entra na fila de verificação física
    dos Correios; esse método nunca confirma esse caso sozinho.
    """
    try:
        result = await client.get_order_status(str(o.numeroloja))
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "shipment_check_amazon_order_failed",
            numeroloja=o.numeroloja, err=str(e)[:200],
        )
        return None
    if not result:
        return None
    # "Despachar até" vem no mesmo payload — captura antes dos filtros de
    # status (o prazo interessa justamente enquanto NÃO está enviado).
    if deadlines is not None and o.bling_id:
        dl = _iso_to_utc_dt(result.get("latest_ship_date"))
        if dl is not None:
            deadlines[int(o.bling_id)] = await _prazo_amazon(
                client, result, str(o.numeroloja), dl,
            )
    if not amazon_shipment_confirmed(result):
        if (
            own_shipping_orders is not None
            and str(result.get("order_status") or "").strip() == "Shipped"
            and str(result.get("fulfillment_channel") or "").strip() == "MFN"
            and not str(result.get("easyship_status") or "").strip()
        ):
            own_shipping_orders[int(o.bling_id)] = o
        return None
    shipped_at = _iso_to_utc_dt(result.get("last_update_date"))
    if shipped_at is not None and shipped_at > datetime.now(UTC):
        return None
    if amazon_confirmations is not None:
        amazon_confirmations[int(o.bling_id)] = AmazonShipmentConfirmation(shipped_at=shipped_at)
    return int(o.bling_id), _iso_to_brt_date(result.get("last_update_date"))
