"""Reception rounds for every enabled account, on the server. Nothing is written at the stores.

Buyers are kept only where ERP_RECIPIENT_CAPTURE=1. One account failing never stops the others.
"""

import argparse
import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.erp_local import (
    anuncios_flex,
    channel_recipients,
    lotes_abertos,
    native_ingest,
    product_title_metadata,
    recipient_capture,
    tags_envio,
)
from app.erp_local.core import ERPError, LocalERP, dumps

log = logging.getLogger("erp.service")
REFRESH_EVERY = 12


# Stores read every minute, like Bling takes their orders; the others keep the slower pace their
# platforms allow (Amazon's order quota is shared with DaVinci; Magalu goes through the owner's
# Mac).
FAST_CHANNELS = frozenset({"ml", "shopee", "tiktok"})


def archived_stores(db):
    """Stores DaVinci archived or turned off (a banned or closed account): there is nothing to read
    and their tokens no longer work, so they are skipped instead of failing every round."""
    try:
        rows = db.execute("SELECT data FROM reference_rows WHERE kind='integrations'").fetchall()
    except sqlite3.Error:
        return set()
    out = set()
    for row in rows:
        data = json.loads(row[0])
        if data.get("archived_at") or data.get("status") not in (None, "active"):
            out.add(str(data.get("id")))
    return out


# Channels whose DaVinci integrations the reception adopts. Temu has no integration there and is
# read from the copy of Bling instead (adopt_bling_copy_stores). ML Fioree was too, until it was
# read straight from Mercado Livre (retire_bling_copy_stores, 17/12/2026).
READABLE = {"ml", "shopee", "tiktok", "amazon", "magalu", "carrefour"}


def adopt_new_stores(erp):
    """A store DaVinci connects after the reception began is read too (ML Atlas, created 12/11/2026,
    sold 28 times in a week before anyone noticed). Same authority as the others: Bling still owns
    it and the ERP only reads; its identity waits for a person in the store register."""
    with erp.connection() as db:
        try:
            rows = [
                json.loads(r[0])
                for r in db.execute("SELECT data FROM reference_rows WHERE kind='integrations'")
            ]
        except sqlite3.Error:
            return []
        known = {(r[0], r[1]) for r in db.execute("SELECT channel,store FROM ingest_accounts")}
    adopted = []
    for found in rows:
        channel, store = found.get("platform"), str(found.get("id") or "")
        if (
            channel not in READABLE
            or not store
            or (channel, store) in known
            or found.get("status") != "active"
            or found.get("archived_at")
            or not found.get("credentials_present")
        ):
            continue
        with erp.connection() as db:
            db.execute(
                "INSERT OR IGNORE INTO store_policies VALUES (?,?,?,?,?)",
                (
                    channel,
                    store,
                    "identity_review",
                    dumps({"adopted_from_davinci": True, "name": found.get("name") or ""}),
                    erp.now(),
                ),
            )
        erp.command(
            f"adopt-store-v1:{channel}:{store}",
            "ingest.account.set",
            {"channel": channel, "store": store, "enabled": True},
            actor="lojas do DaVinci",
        )
        adopted.append(f"{channel}:{found.get('name') or store}")
    return adopted


def link_reviewed_stores(erp):
    """Stores waiting for their identity get linked to their Bling store once DaVinci's store
    register names it (integration_registry.promote)."""
    from app.erp_local.integration_registry import promote
    from app.erp_local.reference import ReferenceStore

    try:
        return promote(erp, ReferenceStore(erp))
    except (ERPError, sqlite3.Error, KeyError, TypeError, ValueError) as error:
        log.warning("lojas a ligar não conferidas: %s", type(error).__name__)
        return []


COPY_LABELS = {"temu": "Temu", "ml": "ML"}


def adopt_bling_copy_stores(erp):
    """Stores read from DaVinci's copy of Bling (Temu): they have no integration in DaVinci, so
    they enter by their Bling store code. A policy the store register turned inactive comes back,
    since the register only knows DaVinci's integrations. Only bling_copy_order_probe.STORES: a
    store whose reading ended (ENCERRADAS) is never adopted again."""
    from app.erp_local import bling_copy_order_probe

    stores = bling_copy_order_probe.STORES
    with erp.connection() as db:
        known = {(r[0], r[1]) for r in db.execute("SELECT channel,store FROM ingest_accounts")}
        for store, (channel, name) in stores.items():
            db.execute(
                "INSERT INTO store_policies VALUES (?,?,'identity_review',?,?) "
                "ON CONFLICT(channel,store) DO UPDATE SET status='identity_review' "
                "WHERE store_policies.status='inactive'",
                (
                    channel,
                    store,
                    dumps({"name": f"{COPY_LABELS[channel]} {name}", "copied_from_bling": True}),
                    erp.now(),
                ),
            )
    adopted = []
    for store, (channel, name) in stores.items():
        if (channel, store) in known:
            continue
        erp.command(
            f"adopt-bling-copy-v1:{channel}:{store}",
            "ingest.account.set",
            {"channel": channel, "store": store, "enabled": True},
            actor="cópia do Bling",
        )
        adopted.append(f"{channel}:{name}")
    return adopted


def retire_bling_copy_stores(erp):
    """M-1014 (17/12/2026): a store no longer read from the copy of Bling (ML Fioree, read straight
    from Mercado Livre since 25/11) has its old reading turned off, once. Its policy stays (the
    sales it kept are shown as they were); nothing is created for a store without an account. A
    failure is logged and the round goes on."""
    from app.erp_local import bling_copy_order_probe

    retired = []
    for store, (channel, name) in bling_copy_order_probe.ENCERRADAS.items():
        try:
            with erp.connection() as db:
                account = db.execute(
                    "SELECT enabled FROM ingest_accounts WHERE channel=? AND store=?",
                    (channel, store),
                ).fetchone()
            if not account or not account["enabled"]:
                continue
            result = erp.command(
                f"retire-bling-copy-v1:{channel}:{store}",
                "ingest.account.set",
                {"channel": channel, "store": store, "enabled": False},
                actor="cópia do Bling",
            )
        except (ERPError, sqlite3.Error) as error:
            log.warning(
                "leitura antiga de %s:%s não desligada: %s", channel, store, type(error).__name__
            )
            continue
        if not result.get("replayed"):
            retired.append(f"{channel}:{name}")
    return retired


# Reading stopped for these by the store's answer, not by a person: new credentials can fix them.
RENEWABLE = {"auth_denied", "credentials_missing", "credential_unreadable"}
# A renewal just BEFORE the refusal explains it too: the round takes each account's token at its
# start and reads the accounts one after the other, so a token DaVinci renewed in between is
# refused seconds later (Shopee Mega, 01/12/2026: renewed 09:00:19, refused 09:00:58). Without
# this the account only read again at the next renewal, about four hours later.
RENEWAL_RACE = timedelta(minutes=10)


def revive_renewed(erp):
    """An account the reading stopped for its credentials reads again once DaVinci saved new ones.

    DaVinci renews the store tokens itself; a token refused while it was being renewed (Shopee
    Vita, 09/11/2026) stopped that store for good although DaVinci had a valid one hours later."""
    with erp.connection() as db:
        stopped = db.execute(
            "SELECT channel,store,updated_at,last_state,failures FROM ingest_accounts "
            "WHERE enabled=0"
        ).fetchall()
        try:
            rows = db.execute(
                "SELECT data FROM reference_rows WHERE kind='integrations'"
            ).fetchall()
        except sqlite3.Error:
            return []
    davinci = {str(d.get("id")): d for d in (json.loads(r[0]) for r in rows)}
    revived = []
    for account in stopped:
        found = davinci.get(account["store"])
        if (
            account["last_state"] not in RENEWABLE
            or not account["failures"]
            or not found
            or found.get("archived_at")
            or found.get("status") != "active"
            or not found.get("updated_at")
            or not account["updated_at"]
        ):
            continue
        renewed = datetime.fromisoformat(str(found["updated_at"]).replace("Z", "+00:00"))
        # After being turned on again the account is touched now: the same renewal, by then
        # older than the race, does not turn it on a second time.
        if renewed <= datetime.fromisoformat(account["updated_at"]) - RENEWAL_RACE:
            continue
        native_ingest._save(
            erp, account["channel"], account["store"], enabled=1, failures=0, next_attempt_at=None
        )
        revived.append(f"{account['channel']}:{account['store']}")
    return revived


def deliver_notices(erp):
    """Send DaVinci the notices Bling would (order and stock changes), once the switch turns it on.

    Off until `ERP_COMPAT_WEBHOOK_URL` and the secret DaVinci checks (`ERP_COMPAT_WEBHOOK_SECRET` or
    `_SECRET_FILE`, the same value as DaVinci's BLING_WEBHOOK_SECRET) exist on the server. Without
    them only the stale notices are dropped."""
    from app.erp_local import bling_compat

    url = os.environ.get("ERP_COMPAT_WEBHOOK_URL", "").strip()
    secret = os.environ.get("ERP_COMPAT_WEBHOOK_SECRET", "").strip()
    secret_file = os.environ.get("ERP_COMPAT_WEBHOOK_SECRET_FILE", "").strip()
    if not secret and secret_file:
        try:
            secret = Path(secret_file).read_text("utf-8").strip()
        except OSError:
            secret = ""
    if not url or not secret:
        return {"off": True, **bling_compat.prune_outbox(erp)}
    import httpx

    def send(raw, headers):
        try:
            reply = httpx.post(url, content=raw, headers=headers, timeout=10)
        except httpx.HTTPError:
            return False
        return 200 <= reply.status_code < 300

    return bling_compat.deliver_outbox(erp, send, secret)


def once(erp, *, provider_for=native_ingest.ssh_provider, reader=None, channels=None):
    with erp.connection() as db:
        accounts = db.execute(
            "SELECT channel,store FROM ingest_accounts WHERE enabled=1 ORDER BY channel,store"
        ).fetchall()
        archived = archived_stores(db)
    if channels is not None:
        accounts = [a for a in accounts if a["channel"] in channels]
    copy_reader = None
    if reader is None and os.environ.get(recipient_capture.CAPTURE_ENV) == "1":
        reader = recipient_capture.ssh_reader()
        copy_reader = recipient_capture.bling_copy_reader()
    report = {}
    for row in accounts:
        channel, store = row["channel"], row["store"]
        if store in archived:
            report[f"{channel}:{store}"] = {"state": "archived"}
            continue
        copied = native_ingest.copied(channel, store)
        try:
            report[f"{channel}:{store}"] = native_ingest.service_round(
                erp,
                channel,
                store,
                provider_for("bling_copy" if copied else channel),
                reader=(copy_reader or reader)
                if recipient_capture.from_bling(channel, store)
                else reader
                if channel in channel_recipients.READERS
                else None,
            )
        except (ERPError, OSError, ValueError) as error:
            report[f"{channel}:{store}"] = {"state": "error", "code": type(error).__name__}
        # A switched account (native_ingest.promote_due): the sales that became own orders.
        orders = report[f"{channel}:{store}"].get("orders")
        if orders and (orders.get("created") or orders.get("waiting") or orders.get("error")):
            log.info("pedidos próprios de %s:%s %s", channel, store, orders)
    return report


def daily_check(erp, output):
    """Once a day, the sales read so far side by side with Bling, in counts only."""
    from app.erp_local import bling_mirror, parallel_check

    try:
        with erp.connection() as db:
            # M-1007 (Prévia 177): with a store owned by the ERP there is no Bling to compare to.
            if bling_mirror.switched(db):
                log.info("conferência diária pulada: DaVinci é o dono")
                return
        with erp.connection() as db:
            local = parallel_check.local_sales(
                db, *parallel_check.robot_view(db), at=parallel_check.balance_at(db)
            )
        script = (Path(parallel_check.__file__).parent / "parallel_check_read.py").read_bytes()
        keys, bling = sorted(local), {}
        for start in range(0, len(keys), 500):
            bling.update(native_ingest.run_on_host(script, {"keys": keys[start : start + 500]}))
        output.write_text(dumps(parallel_check.compare(local, bling)) + "\n", "utf-8")
        log.info("conferência gravada em %s", output.name)
    except (ERPError, OSError, ValueError, sqlite3.Error) as error:
        log.warning("conferência não concluída: %s", type(error).__name__)


def stock_daily(erp, output):
    """Once a day, Bling's available balance change against what the sales read explain."""
    from app.erp_local import bling_mirror, stock_check

    try:
        with erp.connection() as db:
            # M-1007 (Prévia 177): Bling's balance no longer followed (a store is the ERP's, or
            # the Estoque's bridge was cut): nothing to compare.
            if bling_mirror.stock_stopped(db):
                log.info("conferência de estoque diária pulada: o saldo já não segue o Bling")
                return
        with erp.connection() as db:
            result = stock_check.report(db, outside=stock_check.outside_reader())
        output.write_text(dumps(result) + "\n", "utf-8")
        log.info("conferência de estoque gravada em %s", output.name)
    except (ERPError, OSError, ValueError, StopIteration, sqlite3.Error) as error:
        log.warning("conferência de estoque não concluída: %s", type(error).__name__)


def listing_preview(erp, output, reader=None):
    """Once a day, right after the Bling mirror: the stock each listing would get from the ERP."""
    from app.erp_local import stock_publish_preview

    try:
        result = stock_publish_preview.run(erp, reader)
        output.write_text(dumps(result) + "\n", "utf-8")
        log.info(
            "prévia dos anúncios %s",
            {k: result[k] for k in ("anuncios", "iguais", "diferentes", "motivos")},
        )
    except (ERPError, OSError, ValueError) as error:
        log.warning("prévia dos anúncios não concluída: %s", type(error).__name__)


REREAD_EVERY = 60
# The same "Atualizar por conta" that the copy could not follow (DaVinci slow, the read refused):
# the next tries wait 5, 15 and 60 minutes, then the hourly round takes over. Never the heaviest
# read of the ERP every minute against a database that is already in trouble.
REREAD_RETRY_AFTER = (300, 900, 3600)
# Produtos 2 › Anúncios › Atualizar por conta (M-160) ends here: a job DaVinci finished.
LAST_UPDATE_SQL = (
    "SELECT max(finished_at) FROM davinci.background_jobs WHERE type='import_listings' "
    "AND payload->>'trigger'='atualizar_por_conta' AND finished_at IS NOT NULL"
)


def last_update_by_account():
    """When DaVinci last finished an "Atualizar por conta" (None: never), read only."""
    import asyncio

    async def run():
        from app.db import SessionLocal, engine

        try:
            async with SessionLocal() as session:
                connection = await session.connection()
                await connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                await connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
                value = (await connection.exec_driver_sql(LAST_UPDATE_SQL)).scalar_one()
                await session.rollback()
                return value
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _moment(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def reference_reread(erp, state, *, source=None, signal=last_update_by_account, clock=None):
    """M-161 item 6, on the quick round: read DaVinci's copy again when the screen asked for it
    (reference_refresh_requests) or when an "Atualizar por conta" finished after the copy was
    taken. Only the copy; the hourly round still does the rest. At most one read every
    REREAD_EVERY seconds, and nothing here ever stops the loop. The same Atualizar is tried again
    only after REREAD_RETRY_AFTER (then never: the hourly round); a request from the screen is
    always served, with the error when the read fails."""
    from app.erp_local.reference import LocalReference, ReferenceStore

    clock = clock or time.monotonic
    last = state.get("last")
    if last is not None and clock() - last < REREAD_EVERY:
        return {"state": "waiting"}
    try:
        store = ReferenceStore(erp, source or LocalReference())
        pending = store.pending_requests()
        snapshot = store.info()["snapshot"] or {}
        captured = _moment(snapshot.get("captured_at"))
        reason = "pedido" if pending else None
        finished, tries = None, 0
        if reason is None:
            try:
                finished = _moment(signal())
            except Exception as error:  # noqa: BLE001 - a failed check waits for the next round
                log.warning("fim do Atualizar por conta não lido: %s", type(error).__name__)
                state["last"] = clock()
                return {"state": "signal_error"}
            if finished is not None and (captured is None or finished > captured):
                tried = state.get("tried") or {}
                tries = tried.get("tries", 0) if tried.get("finished") == finished else 0
                if tries > len(REREAD_RETRY_AFTER):
                    return {"state": "given_up", "tries": tries}
                if tries and clock() - tried["at"] < REREAD_RETRY_AFTER[tries - 1]:
                    return {"state": "retry_later", "tries": tries}
                reason = "atualizar_por_conta"
        if reason is None:
            return {"state": "fresh"}
        state["last"] = clock()
        if reason == "atualizar_por_conta":
            state["tried"] = {"finished": finished, "tries": tries + 1, "at": state["last"]}
        upto = max((p["id"] for p in pending), default=0)
        try:
            store.refresh()
            result = "ok"
        except ERPError as error:
            result = error.code
        if upto:
            store.serve_requests(upto, result)
        log.info("cópia do DaVinci relida (%s, tentativa %s): %s", reason, tries + 1, result)
        return {"state": "read", "reason": reason, "result": result, "served": len(pending)}
    except Exception as error:  # noqa: BLE001 - the quick round goes on
        state["last"] = clock()
        log.warning("releitura da cópia não feita: %s", type(error).__name__)
        return {"state": "error", "code": type(error).__name__}


# M-230 item 8 (02/12/2026): a copy made in Produtos 2 › Incluir › Copiar produto comes into the
# catalog on the quick round, not at the hourly read, with the Categoria of the product it copied
# (DaVinci answers "aparece em até 15 minutos": services/produto_copiar.PRAZO_MIN). At most one
# read every COPY_FOLLOW_EVERY seconds; a failed read waits COPY_FOLLOW_RETRY. Copies finished in
# the last COPY_FOLLOW_HOURS are looked at; anything older came in with the hourly round.
COPY_FOLLOW_EVERY = 60
COPY_FOLLOW_RETRY = 300
COPY_FOLLOW_HOURS = 24
COPY_FOLLOW_ACTOR = "Copiar produto"
# The ready copies with the rows the catalog read needs, in the shape of the copy
# (reference.sql): the products each copy created and the parts of a new kit. Read only.
# M-244: also any copy of the same hours (ready or not) with a code whose old excluded row DaVinci
# already turned into the copy's ("limpeza": "feita"): that row turns into the copy's here too.
COPIES_SQL = f"""
WITH copias AS (
 SELECT origem_sku, codigo, codigos, estado, coalesce(concluido_em, updated_at) AS quando
 FROM davinci.produto_copias
 WHERE (estado='pronta'
        AND concluido_em >= current_timestamp - interval '{COPY_FOLLOW_HOURS} hours')
    OR (updated_at >= current_timestamp - interval '{COPY_FOLLOW_HOURS} hours'
        AND codigos @> '[{{"limpeza": "feita"}}]'::jsonb)
), ids AS (
 SELECT DISTINCT (p->>'bling_id')::bigint AS bid
 FROM copias, jsonb_array_elements(codigos) p
 WHERE coalesce(p->>'bling_id','') ~ '^[0-9]+$'
)
SELECT json_build_object(
 'copies',(SELECT coalesce(json_agg(json_build_object(
   'origem',origem_sku,'codigo',codigo,'codigos',codigos,'estado',estado) ORDER BY quando),'[]')
   FROM copias),
 'products',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT id::text,bling_product_id::text,sku,name,formato,situacao,
   price::text,cost_price::text,bling_cost_price::text,updated_at
   FROM davinci.products WHERE bling_product_id IN (SELECT bid FROM ids) ORDER BY sku,id) t),
 'components',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT id::text,kit_bling_product_id::text,component_bling_product_id::text,
   quantidade::text AS quantity,synced_at FROM davinci.bling_kit_components
   WHERE kit_bling_product_id IN (SELECT bid FROM ids)
   ORDER BY kit_bling_product_id,component_bling_product_id) t))
"""  # noqa: S608 - only the constant above, never input


def ready_copies():
    """The copies DaVinci finished lately (COPIES_SQL), read only."""
    import asyncio

    async def run():
        from app.db import SessionLocal, engine

        try:
            async with SessionLocal() as session:
                connection = await session.connection()
                await connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                await connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
                value = (await connection.exec_driver_sql(COPIES_SQL)).scalar_one()
                await session.rollback()
                return value
        finally:
            await engine.dispose()

    value = asyncio.run(run())
    return json.loads(value) if isinstance(value, str) else value


def _copied_codes(copies):
    """(new code, the code it was copied from) of every product a ready copy created: the missing
    parts first, then the kit or the simple product."""
    out = []
    for copy in copies:
        if copy.get("estado", "pronta") != "pronta":
            continue
        for step in copy.get("codigos") or []:
            code = str(step.get("codigo") or "").strip()
            if code and step.get("criado") and step.get("bling_id"):
                out.append((code, str(step.get("origem") or "").strip()))
    return out


def _reused_steps(copies):
    """M-244: the codes whose old excluded row DaVinci already turned into the copy's, with the
    new Bling id and the code they were copied from (parts first, then the kit)."""
    out = []
    for copy in copies:
        for step in copy.get("codigos") or []:
            code = str(step.get("codigo") or "").strip()
            bid = str(step.get("bling_id") or "")
            if code and bid.isdigit() and step.get("linha") and step.get("limpeza") == "feita":
                out.append(
                    {"code": code, "bid": bid, "source": str(step.get("origem") or "").strip()}
                )
    return out


def _reused_code(step, by_id):
    """The code as DaVinci's row has it (the copy's code is that row's, as typed)."""
    return str((by_id.get(step["bid"]) or {}).get("sku") or step["code"]).strip()


def _reuse_rows(erp, steps, by_id, components, report, *, kits):
    """M-244: each old excluded row here with the copy's code turns into the copy's, once
    (catalog_follow `catalog.follow.reuse`). A row that is not here comes in by the catalog read;
    one already on the new Bling id is the copy's already. A kit waits for parts not here yet."""
    done = 0
    for step in steps:
        row = by_id.get(step["bid"])
        if not row or (row.get("formato") == "E") != kits:
            continue
        code = _reused_code(step, by_id)
        key = f"copy-follow-v1:reuse:{step['bid']}"
        with erp.connection() as db:
            if not db.execute("SELECT 1 FROM products WHERE sku=?", (code,)).fetchone():
                continue
            if db.execute("SELECT 1 FROM events WHERE operation_key=?", (key,)).fetchone():
                continue
            origin = erp.origin(db, code) or {}
            if str(origin.get("bling_product_id") or "") == step["bid"]:
                continue
            here = {}
            for found in db.execute("SELECT sku,data FROM catalog_origin"):
                source = json.loads(found["data"]).get("bling_product_id")
                if source:
                    here[str(source)] = found["sku"]
        parts, missing = [], False
        for c in components if kits else []:
            if str(c.get("kit_bling_product_id")) != step["bid"]:
                continue
            part = here.get(str(c.get("component_bling_product_id")))
            if not part:
                missing = True
                break
            parts.append({"sku": part, "quantity": str(c.get("quantity") or "1")})
        if missing or (kits and not parts):
            report["refused"][code] = "peça fora do catálogo"
            continue
        try:
            erp.command(
                key,
                "catalog.follow.reuse",
                {
                    "sku": code,
                    "name": row.get("name") or code,
                    "kit": kits,
                    "components": parts,
                    # M-490: still sent (same payload, same key) and ignored by _reuse.
                    "price": row.get("price"),
                    "cost_price": row.get("bling_cost_price") or row.get("cost_price"),
                    "origin": {
                        "source_id": row.get("id"),
                        "bling_product_id": row["bling_product_id"],
                        "sellable": True,
                        "catalog_state": "ready",
                        "stock_state": "unknown",
                        "stock_basis": "catalog_follow",
                        "source_status": row.get("situacao"),
                        "source_updated_at": row.get("updated_at"),
                    },
                },
                actor=COPY_FOLLOW_ACTOR,
            )
            done += 1
        except ERPError as error:
            report["refused"][code] = error.message[:80]
    return done


def _reuse_categories(erp, steps, by_id, report):
    """M-244: the reused row takes the Categoria of the product it was copied from, once (the old
    product's goes; with none there, none here, as a new copy); a later choice of a person is
    never touched: the step runs once even when nothing changes, so a later round never redoes
    it."""
    for step in steps:
        code = _reused_code(step, by_id)
        key = f"copy-follow-v1:reuse-category:{step['bid']}"
        with erp.connection() as db:
            if db.execute("SELECT 1 FROM events WHERE operation_key=?", (key,)).fetchone():
                continue
            if not db.execute("SELECT 1 FROM products WHERE sku=?", (code,)).fetchone():
                continue
            origin = erp.origin(db, code) or {}
            if str(origin.get("bling_product_id") or "") != step["bid"]:
                continue  # not turned into the copy's here yet
            source = db.execute(
                "SELECT category_id FROM own_product_categories WHERE sku=?", (step["source"],)
            ).fetchone()
            current = db.execute(
                "SELECT category_id,version FROM own_product_categories WHERE sku=?", (code,)
            ).fetchone()
        wanted = source[0] if source and source[0] else None
        try:
            erp.command(
                key,
                "category.assign",
                {
                    "items": [
                        {
                            "sku": code,
                            "version": current[1] if current else 0,
                            "category_id": wanted,
                        }
                    ]
                },
                actor=COPY_FOLLOW_ACTOR,
            )
            report["categories"] += int(wanted != (current[0] if current else None))
        except ERPError as error:
            report["refused"][code] = error.message[:80]


def copy_follow(erp, state, *, reader=ready_copies, clock=None):
    """M-230 item 8, on the quick round: the products a copy created (DaVinci's produto_copias,
    ready) come into the catalog now, by the same catalog_follow.follow the hourly round runs, with
    only those rows; then each one with no category yet takes its origin's (once, by
    category.assign, as Produtos 2 › Configuração does). A category a person chose (or cleared) is
    never touched. Nothing here ever stops the loop."""
    from app.erp_local import bling_mirror, catalog_follow

    clock = clock or time.monotonic
    last = state.get("last")
    if last is not None and clock() - last < state.get("wait", COPY_FOLLOW_EVERY):
        return {"state": "waiting"}
    state["last"], state["wait"] = clock(), COPY_FOLLOW_EVERY
    try:
        with erp.connection() as db:
            if bling_mirror.stock_stopped(db):
                return {"state": "stopped"}
        found = reader() or {}
    except Exception as error:  # noqa: BLE001 - the quick round goes on
        state["wait"] = COPY_FOLLOW_RETRY
        log.warning("cópias do Produtos 2 não lidas: %s", type(error).__name__)
        return {"state": "read_error", "code": type(error).__name__}
    pairs = _copied_codes(found.get("copies") or [])
    reused = _reused_steps(found.get("copies") or [])
    if not pairs and not reused:
        return {"state": "none"}
    report = {"state": "read", "categories": 0, "refused": {}}
    products, components = found.get("products") or [], found.get("components") or []
    by_id = {str(p.get("bling_product_id")): p for p in products if p.get("bling_product_id")}
    try:
        # M-244: old rows turned into the copy's — simple ones (parts) before the catalog read, so
        # a new kit finds them; kits after it, so their new parts are here.
        if reused:
            report["reused"] = _reuse_rows(erp, reused, by_id, components, report, kits=False)
        with erp.connection() as db:
            here = {r[0] for r in db.execute("SELECT sku FROM products")}
        # An old row here is the reuse's, never a product to add; one not here comes in fresh.
        waiting = {s["bid"] for s in reused if _reused_code(s, by_id) in here}
        if any(code not in here for code, _ in pairs) or len(waiting) < len(reused):
            report["catalog"] = catalog_follow.follow(
                erp,
                [p for p in products if str(p.get("bling_product_id")) not in waiting],
                components,
            )
        if reused:
            report["reused"] += _reuse_rows(erp, reused, by_id, components, report, kits=True)
            _reuse_categories(erp, reused, by_id, report)
        for code, source in pairs:
            with erp.connection() as db:
                if not db.execute("SELECT 1 FROM products WHERE sku=?", (code,)).fetchone():
                    continue
                if db.execute(
                    "SELECT 1 FROM own_product_categories WHERE sku=?", (code,)
                ).fetchone():
                    continue
                origin = db.execute(
                    "SELECT category_id FROM own_product_categories WHERE sku=?", (source,)
                ).fetchone()
            if not origin or not origin[0]:
                continue
            try:
                erp.command(
                    f"copy-follow-v1:category:{code}",
                    "category.assign",
                    {"items": [{"sku": code, "version": 0, "category_id": origin[0]}]},
                    actor=COPY_FOLLOW_ACTOR,
                )
                report["categories"] += 1
            except ERPError as error:
                report["refused"][code] = error.message[:80]
    except Exception as error:  # noqa: BLE001 - the quick round goes on
        log.warning("cópias do Produtos 2 não trazidas: %s", type(error).__name__)
        return {"state": "error", "code": type(error).__name__}
    return report


# M-298 (02/12/2026): the balance round (bling_mirror.stock_round) on its own thread, beside the
# full round: every STOCK_EVERY seconds once it is on, with its own connections (the ERP's base
# waits STOCK_TIMEOUT at most, DaVinci answers in STOCK_TIMEOUT or the read fails). A failure lets
# the lock go, is noted (one line a minute at most) and a later round tries again, after
# STOCK_FAIL_WAIT seconds, twice as long each failure in a row up to STOCK_FAIL_WAIT_MAX (a slow
# DaVinci is not asked again at once); nothing here stops the robot. The log of changes is pruned
# once an hour.
# It is born OFF (--stock-every 0): "Antes de ligar, conferir (se não, avisar)" — two of the checks
# did not pass (DaVinci writes the stock without the reservation in a product notice and in its
# own refresh, so a physical in passing is copied; a notice out of order is not guarded). The owner
# turns it on with --stock-every 2 in the worker's command once he has decided.
STOCK_EVERY = 2.0
STOCK_EVERY_DEFAULT = 0.0
STOCK_TIMEOUT = 3.0
STOCK_FAIL_WAIT = 5.0
STOCK_FAIL_WAIT_MAX = 30.0
STOCK_WARN_EVERY = 60
STOCK_PRUNE_EVERY = 3600


class QuickERP(LocalERP):
    """The ERP for the balance round: the same base, a shorter wait for it (STOCK_TIMEOUT)."""

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.database, timeout=STOCK_TIMEOUT, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        try:
            yield db
        finally:
            db.close()


def _news(report):
    """What a balance round did worth a line: balances changed, links made."""
    stock = report.get("estoque") or {}
    links = {k: (report.get(k) or {}).get("links") for k in ("transferencias", "manuais")}
    return bool(stock.get("changed") or any(links.values()))


def _failures(report):
    """What went wrong in a balance round (a step that failed, products refused), for the note."""
    out = {
        k: v["state"]
        for k, v in report.items()
        if isinstance(v, dict) and v.get("state") and v["state"] != "stopped"
    }
    refused = (report.get("estoque") or {}).get("refused")
    if refused:
        out["recusados"] = refused  # they stay for the full round
    return out


def _fail_wait(failures):
    """Seconds to wait after `failures` rounds in a row that failed (see STOCK_FAIL_WAIT)."""
    return min(STOCK_FAIL_WAIT_MAX, STOCK_FAIL_WAIT * 2 ** (failures - 1))


def stock_loop(database, every=STOCK_EVERY, *, reader=None, stop=None, erp=None, rounds=None):
    """The balance round's own loop (see STOCK_EVERY). `rounds` and `stop` are for the tests."""
    from app.erp_local import bling_mirror

    stop = stop or threading.Event()
    state, last_warn, last_prune, done, failures = {}, None, None, 0, 0

    def warn(message, *args):
        nonlocal last_warn
        if last_warn is None or time.monotonic() - last_warn >= STOCK_WARN_EVERY:
            last_warn = time.monotonic()
            log.warning(message, *args)

    while not stop.is_set() and (rounds is None or done < rounds):
        started = time.monotonic()
        done += 1
        try:
            if erp is None:
                erp = QuickERP(database)
            if reader is None:
                reader = bling_mirror.OwnReader(STOCK_TIMEOUT)
            report = bling_mirror.stock_round(erp, reader, state)
            failed = _failures(report)
            if failed:
                warn("rodada de saldo com falha %s", failed)
            if _news(report):
                log.info("rodada de saldo %s", report)
            if last_prune is None or started - last_prune >= STOCK_PRUNE_EVERY:
                last_prune = started
                bling_mirror.prune_changes(erp)
            # A product refused stays for the full round: it is not a failure of the round.
            failures = failures + 1 if set(failed) - {"recusados"} else 0
        except Exception as error:  # noqa: BLE001 - the robot goes on; the next round tries again
            warn("rodada de saldo não feita: %s", type(error).__name__)
            failures += 1
        if failures:
            stop.wait(_fail_wait(failures))
        else:
            stop.wait(max(0.0, every - (time.monotonic() - started)))
    return state


def start_stock_loop(database, every):
    """The balance round's thread, only where the full round copies Bling (ERP_READ_TRANSPORT
    local) and with --stock-every above 0. Returns the thread, or None when off."""
    if every <= 0 or os.environ.get("ERP_READ_TRANSPORT") != "local":
        return None
    thread = threading.Thread(
        target=stock_loop, args=(database, every), name="rodada-de-saldo", daemon=True
    )
    thread.start()
    return thread


# M-540 (06/12/2026): the reservation round (reserva_pedidos.rodada). Every minute, its own thread
# and its own read-only connection to DaVinci: with the key on, the ERP's Reservado follows the
# orders (history M-173, new orders, items changed). With the key off (as it is born) it only reads
# reserva_pedidos_meta and sleeps; nothing else changes. One line at the start says where it stands
# (state, recording, cursor), for an image rollback. A failed round waits longer each time (5 s,
# doubling up to 60 s); one note a minute at most. Once an hour, with the key on, the balance log
# (stock_changes) is pruned: the reservation's movements write to it and the balance round that used
# to prune it is off.
RESERVA_EVERY = 60.0
RESERVA_TIMEOUT = 10.0
RESERVA_FAIL_WAIT = 5.0
RESERVA_FAIL_WAIT_MAX = 60.0
RESERVA_WARN_EVERY = 60
RESERVA_PRUNE_EVERY = 3600


def _reserva_news(report):
    return bool(
        report.get("comandos")
        or report.get("segurados")
        or report.get("pausada")
        or report.get("relatorio")
    )


def reserva_boot_line(erp):
    """The start line: 'rodada de reserva: <estado>, gravação G, cursor X, maior id Y'."""
    from app.erp_local import reserva_pedidos

    with erp.connection() as db:
        meta = reserva_pedidos.meta(db)
    last = meta.get("ultima_rodada") or {}
    return (
        f"rodada de reserva: {meta['estado']}, gravação {meta.get('gravacao') or '-'}, "
        f"cursor {meta.get('cursor') or 0}, maior id {last.get('maior_id', '-')}"
    )


def reserva_loop(
    database, every=RESERVA_EVERY, *, reader=None, stop=None, erp=None, rounds=None, clock=None
):
    """The reservation round's own loop (see RESERVA_EVERY). `rounds`, `stop` and `clock` are for
    the tests. 07/12/2026 (M-592, revisão 3): este fio nunca chama o Bling; os pedidos a confirmar
    lá são lidos no fio próprio da leitura do Bling (reserva_bling_loop)."""
    from app.erp_local import bling_mirror, reserva_pedidos

    stop = stop or threading.Event()
    last_warn, last_prune, done, failures = None, None, 0, 0

    def warn(message, *args):
        nonlocal last_warn
        if last_warn is None or time.monotonic() - last_warn >= RESERVA_WARN_EVERY:
            last_warn = time.monotonic()
            log.warning(message, *args)

    try:
        if erp is None:
            erp = LocalERP(database)
        log.info("%s", reserva_boot_line(erp))
    except Exception as error:  # noqa: BLE001 - the loop tries again below
        warn("rodada de reserva sem a linha de partida: %s", type(error).__name__)
    while not stop.is_set() and (rounds is None or done < rounds):
        started = time.monotonic()
        done += 1
        try:
            if erp is None:
                erp = LocalERP(database)
            if reader is None:
                reader = bling_mirror.OwnReader(RESERVA_TIMEOUT, nome="erp-reserva-pedidos")
            report = reserva_pedidos.rodada(erp, reader, agora=clock() if clock else None)
            if report.get("estado") == "ocupada":
                warn("rodada de reserva: outra rodada em curso")
            elif _reserva_news(report):
                log.info("rodada de reserva %s", dumps(report)[:2000])
            on = report.get("estado") in ("ligada", "pausada")
            if on and (last_prune is None or started - last_prune >= RESERVA_PRUNE_EVERY):
                last_prune = started
                bling_mirror.prune_changes(erp)
            failures = 0
        except Exception as error:  # noqa: BLE001 - the robot goes on; the next round tries again
            failures += 1
            warn("rodada de reserva não feita: %s", type(error).__name__)
        if failures:
            stop.wait(min(RESERVA_FAIL_WAIT_MAX, RESERVA_FAIL_WAIT * 2 ** (failures - 1)))
        else:
            stop.wait(max(0.0, every - (time.monotonic() - started)))


def start_reserva_loop(database, every):
    """The reservation round's thread, only where DaVinci is read on the server
    (ERP_READ_TRANSPORT local) and with --reserva-every above 0. Returns the thread, or None."""
    if every <= 0 or os.environ.get("ERP_READ_TRANSPORT") != "local":
        return None
    thread = threading.Thread(
        target=reserva_loop, args=(database, every), name="rodada-de-reserva", daemon=True
    )
    thread.start()
    return thread


# 07/12/2026 (M-592, revisão 3): a leitura do Bling da reserva, num fio próprio. A rodada deixa em
# reserva_pedidos_bling_fila os pedidos que talvez não existam mais; a cada minuto este fio os lê
# no Bling (reserva_pedidos.ler_fila_no_bling: só GET, com a contraprova, uma leitura por vez pela
# trava_do_bling) e guarda as respostas para a rodada seguinte. O Bling lento ou em 429 (até 4
# chamadas de BLING_ESPERA mais as esperas de 3 + 8 + 20 s, uns 6,5 min) segura só este fio: o fio
# da rodada nunca chama o Bling, e o pedido novo ganha a reserva no tempo de sempre. Com a chave
# desligada só lê reserva_pedidos_meta. A leitura que falha espera mais a cada vez, como a rodada.
RESERVA_BLING_EVERY = 60.0


def reserva_bling_loop(
    database,
    every=RESERVA_BLING_EVERY,
    *,
    bling=None,
    stop=None,
    erp=None,
    rounds=None,
    clock=None,
):
    """O laço da leitura do Bling da reserva (veja RESERVA_BLING_EVERY). `bling` é o leitor
    (padrão reserva_pedidos.leitor_bling); `rounds`, `stop` e `clock` são para os testes."""
    from app.erp_local import reserva_pedidos

    stop = stop or threading.Event()
    last_warn, done, failures = None, 0, 0
    while not stop.is_set() and (rounds is None or done < rounds):
        started = time.monotonic()
        done += 1
        try:
            if erp is None:
                erp = LocalERP(database)
            report = reserva_pedidos.ler_fila_no_bling(
                erp, bling or reserva_pedidos.leitor_bling, clock() if clock else None
            )
            if report:
                log.info("leitura do Bling da reserva %s", dumps(report)[:2000])
            failures = 0
        except Exception as error:  # noqa: BLE001 - o robô segue; o minuto seguinte tenta de novo
            failures += 1
            if last_warn is None or time.monotonic() - last_warn >= RESERVA_WARN_EVERY:
                last_warn = time.monotonic()
                log.warning("leitura do Bling da reserva não feita: %s", type(error).__name__)
        if failures:
            stop.wait(min(RESERVA_FAIL_WAIT_MAX, RESERVA_FAIL_WAIT * 2 ** (failures - 1)))
        else:
            stop.wait(max(0.0, every - (time.monotonic() - started)))


def start_reserva_bling_loop(database, every):
    """O fio da leitura do Bling da reserva, só onde o DaVinci é lido no servidor
    (ERP_READ_TRANSPORT local, onde a rodada roda) e com --reserva-bling-every acima de 0.
    Devolve o fio, ou None."""
    if every <= 0 or os.environ.get("ERP_READ_TRANSPORT") != "local":
        return None
    thread = threading.Thread(
        target=reserva_bling_loop,
        args=(database, every),
        name="leitura-do-bling-da-reserva",
        daemon=True,
    )
    thread.start()
    return thread


# 07/12/2026: the physical exit by the orders (baixa_pedidos.rodada). Every minute, its own thread
# and its own read-only connection to DaVinci: with the key on (and the Estoque's bridge cut), an
# order that leaves ("Lançar estoque") takes its parts out of the Físico and one whose stock is
# returned ("Estornar estoque") puts them back. With the key off (as it is born) it only reads
# baixa_pedidos_meta and sleeps. A failed round waits longer each time, as the reservation's.
BAIXA_EVERY = 60.0
BAIXA_TIMEOUT = 20.0


def _baixa_news(report, last):
    """A round worth a line: something launched, or the held orders changed."""
    if report.get("baixas") or report.get("voltas") or report.get("parada"):
        return True
    # 11/12/2026: also the fix of an order changed after its exit (done, held or not read).
    return bool(report.get("acertos")) or any(
        report.get(key) != (last or {}).get(key)
        for key in ("segurados", "acertos_segurados", "acertos_erro")
    )


def baixa_loop(database, every=BAIXA_EVERY, *, reader=None, stop=None, erp=None, rounds=None):
    """The loop of the physical exit by the orders (see BAIXA_EVERY). `rounds` and `stop` are for
    the tests."""
    from app.erp_local import baixa_pedidos, bling_mirror

    stop = stop or threading.Event()
    last_warn, last, done, failures = None, None, 0, 0
    while not stop.is_set() and (rounds is None or done < rounds):
        started = time.monotonic()
        done += 1
        try:
            if erp is None:
                erp = LocalERP(database)
            if reader is None:
                reader = bling_mirror.OwnReader(BAIXA_TIMEOUT, nome="erp-baixa-pedidos")
            report = baixa_pedidos.rodada(erp, reader)
            if done == 1 or _baixa_news(report, last):
                log.info("rodada do físico pelos pedidos %s", dumps(report)[:2000])
            last, failures = report, 0
        except Exception as error:  # noqa: BLE001 - the robot goes on; the next round tries again
            failures += 1
            if last_warn is None or time.monotonic() - last_warn >= RESERVA_WARN_EVERY:
                last_warn = time.monotonic()
                log.warning("rodada do físico pelos pedidos não feita: %s", type(error).__name__)
        if failures:
            stop.wait(min(RESERVA_FAIL_WAIT_MAX, RESERVA_FAIL_WAIT * 2 ** (failures - 1)))
        else:
            stop.wait(max(0.0, every - (time.monotonic() - started)))


def start_baixa_loop(database, every):
    """The thread of the physical exit by the orders, only where DaVinci is read on the server
    (ERP_READ_TRANSPORT local) and with --baixa-every above 0. Returns the thread, or None."""
    if every <= 0 or os.environ.get("ERP_READ_TRANSPORT") != "local":
        return None
    thread = threading.Thread(
        target=baixa_loop, args=(database, every), name="rodada-do-fisico", daemon=True
    )
    thread.start()
    return thread


def arguments(argv=None):
    parser = argparse.ArgumentParser(description="Recepção contínua das lojas")
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--every", type=int, default=300, help="Rodada completa, em segundos")
    parser.add_argument(
        "--orders-every", type=int, default=60, help="Pedidos de ML, Shopee e TikTok, em segundos"
    )
    parser.add_argument(
        "--stock-every",
        type=float,
        default=STOCK_EVERY_DEFAULT,
        help=f"Rodada só de saldo, em segundos (0 desliga, o padrão; a pedida é {STOCK_EVERY:g})",
    )
    parser.add_argument(
        "--reserva-every",
        type=float,
        default=RESERVA_EVERY,
        help="Rodada da reserva pelos pedidos (M-540), em segundos (0 desliga a thread)",
    )
    parser.add_argument(
        "--reserva-bling-every",
        type=float,
        default=RESERVA_BLING_EVERY,
        help="Leitura no Bling dos pedidos que a reserva quer confirmar (M-592), em segundos "
        "(0 desliga a thread)",
    )
    parser.add_argument(
        "--baixa-every",
        type=float,
        default=BAIXA_EVERY,
        help="Rodada do físico pelos pedidos, em segundos (0 desliga a thread)",
    )
    return parser.parse_args(argv)


def estoque_bridge():
    """Whether the Estoque still follows Bling (estoque_proprio: cut in production, 03/12/2026)."""
    from app.erp_local import estoque_proprio

    return not estoque_proprio.cut()


def follow_catalog(erp, store):
    """Bling's register followed here, from DaVinci's copy: codes, new products, situation, names
    and costs, kits' parts. Not called with the Estoque's bridge cut."""
    from app.erp_local import catalog_follow

    log.info(
        "códigos trocados no Bling %s",
        catalog_follow.follow_renames(erp, store.all_rows("products")),
    )
    log.info(
        "cadastro %s",
        catalog_follow.follow(erp, store.all_rows("products"), store.all_rows("components")),
    )
    log.info(
        "situação do cadastro %s",
        catalog_follow.follow_status(erp, store.all_rows("products")),
    )
    log.info(
        "nomes e custos do cadastro %s",
        catalog_follow.follow_names(erp, store.all_rows("products")),
    )
    log.info(
        "composição dos kits %s",
        catalog_follow.follow_structures(
            erp, store.all_rows("products"), store.all_rows("components")
        ),
    )


def main():
    args = arguments()
    logging.basicConfig(level=logging.INFO)
    erp = LocalERP(args.database)
    log.info("leituras destravadas na partida %s", native_ingest.release_leases(erp))
    if start_stock_loop(args.database, args.stock_every):
        log.info("rodada de saldo a cada %s s", args.stock_every)
    else:
        log.info("rodada de saldo desligada (--stock-every %s)", args.stock_every)
    if start_reserva_loop(args.database, args.reserva_every):
        log.info("rodada de reserva a cada %s s", args.reserva_every)
        # 07/12/2026 (M-592, revisão 3): a leitura do Bling num fio próprio, só junto da rodada.
        if start_reserva_bling_loop(args.database, args.reserva_bling_every):
            log.info("leitura do Bling da reserva a cada %s s", args.reserva_bling_every)
        else:
            log.info(
                "leitura do Bling da reserva sem thread (--reserva-bling-every %s)",
                args.reserva_bling_every,
            )
    else:
        log.info("rodada de reserva sem thread (--reserva-every %s)", args.reserva_every)
    if start_baixa_loop(args.database, args.baixa_every):
        log.info("rodada do físico pelos pedidos a cada %s s", args.baixa_every)
    else:
        log.info("rodada do físico pelos pedidos sem thread (--baixa-every %s)", args.baixa_every)
    rounds, checked_on, previewed_on, last_full = 0, None, None, None
    reread, copies = {}, {}
    while True:
        full = last_full is None or time.monotonic() - last_full >= max(60, args.every)
        if os.environ.get("ERP_READ_TRANSPORT") == "local":
            # M-355: Cadastros › Tag de envio, for a save that goes to every tag of the product.
            tags_envio.atualizar(erp)
            # M-645: a venda usa a Descrição + Cor da última leitura local, nunca rede.
            product_title_metadata.atualizar(erp)
            # 07/12/2026 (M-624): os lotes abertos da Compras, que o product.delete confere; a cada
            # volta, rápida ou completa (a cópia vale lotes_abertos.VALIDADE). Na completa, de novo
            # depois da leitura das lojas, lá embaixo.
            lotes_abertos.atualizar(erp)
        if not full:
            if os.environ.get("ERP_READ_TRANSPORT") == "local":
                # Produtos 2 › Anúncios: the copy read again on request or after an Atualizar.
                reference_reread(erp, reread)
                # Produtos 2 › Incluir › Copiar produto (M-230): the copy here within minutes.
                copied = copy_follow(erp, copies)
                if (copied.get("catalog") or {}).get("created") or copied.get("categories"):
                    log.info("cópias do Produtos 2 %s", copied)
            # Between full rounds only the stores whose orders must arrive within minutes.
            for account, result in once(erp, channels=FAST_CHANNELS).items():
                state = result.get("reception", result).get("state")
                if state not in {"complete", "waiting", "archived"}:
                    log.info("%s %s", account, state)
            notices = deliver_notices(erp)
            if notices.get("delivered") or notices.get("pending"):
                log.info("avisos ao DaVinci %s", notices)
            time.sleep(max(30, args.orders_every))
            continue
        last_full = time.monotonic()
        if os.environ.get("ERP_READ_TRANSPORT") == "local":
            # M-709: Estoque › Anúncios — o armazém da coluna Flex de Cadastros › Contas de cada
            # conta e o Flex que o robô do Flex leu de cada anúncio, a cada volta completa (só lê
            # o DaVinci; falha = fica a última leitura).
            anuncios_flex.atualizar(erp)
        if os.environ.get("ERP_READ_TRANSPORT") == "local" and rounds % REFRESH_EVERY == 0:
            # Stores, listings and links change in DaVinci; keep the copy here fresh.
            from app.erp_local.reference import LocalReference, ReferenceStore

            try:
                store = ReferenceStore(erp, LocalReference())
                store.refresh()
                from app.erp_local import stock_check

                # The hourly picture of the balance DaVinci shows: the orders' daily check reads
                # it (parallel_check.balance_at, the lot the robot saw). It writes no product and
                # no balance of the ERP, so it stays with the Estoque's bridge cut.
                stock_check.take(erp, store.all_rows("products"))
                from app.erp_local import stock_priority

                log.info(
                    "prioridades %s", stock_priority.sync_rules(erp, store.all_rows("priorities"))
                )
                # 03/12/2026: with the Estoque's bridge cut (estoque_proprio) Bling's register is
                # not followed.
                if estoque_bridge():
                    follow_catalog(erp, store)
                from app.erp_local import multi_company

                try:
                    log.info("empresas emissoras %s", multi_company.refresh(erp))
                except ERPError as error:
                    log.warning("empresas emissoras não lidas: %s", error.code)
                from app.erp_local import bling_coverage

                try:
                    log.info("conferência com o Bling %s", bling_coverage.run(erp))
                except (ERPError, OSError, ValueError) as error:
                    log.warning("conferência com o Bling não feita: %s", type(error).__name__)
                if os.environ.get("ERP_COMPAT_SHADOW", "1") != "0":
                    from app.erp_local import compat_shadow

                    try:
                        log.info("sombra da API compatível %s", compat_shadow.run(erp))
                    except (ERPError, OSError, ValueError, sqlite3.Error) as error:
                        log.warning("sombra da API compatível não feita: %s", type(error).__name__)
            except ERPError as error:
                log.warning("referência não atualizada: %s", error.code)
        if os.environ.get("ERP_READ_TRANSPORT") == "local":
            # Every full round (5 min) while the copy fills; complete, it rests half an hour.
            from app.erp_local import bling_payables

            try:
                report = bling_payables.run(erp)
                if report.get("state") != "recent":
                    log.info("contas a pagar do Bling %s", report)
            except (ERPError, OSError, ValueError, sqlite3.Error) as error:
                log.warning("contas a pagar do Bling não lidas: %s", type(error).__name__)
            # Bling's postage objects, while Bling still ships (Objetos de postagem in consulta).
            from app.erp_local import bling_objects

            try:
                report = bling_objects.run(erp)
                if report.get("orders") or report.get("objects") or report["state"] != "read_ok":
                    log.info("objetos de postagem do Bling %s", report)
            except (ERPError, OSError, ValueError, sqlite3.Error) as error:
                log.warning("objetos de postagem do Bling não lidos: %s", type(error).__name__)
        rounds += 1
        today = time.strftime("%Y-%m-%d")
        if os.environ.get("ERP_READ_TRANSPORT") == "local" and today != checked_on:
            checked_on = today
            from app.erp_local import pii

            try:
                log.info("proteção de dados %s", pii.purge(erp))
            except (ERPError, OSError, ValueError) as error:
                log.warning("proteção de dados não concluída: %s", type(error).__name__)
            daily_check(erp, args.database.parent / f"conferencia-{today}.json")
            if estoque_bridge():
                stock_daily(erp, args.database.parent / f"conferencia-estoque-{today}.json")
        adopted = adopt_new_stores(erp) + adopt_bling_copy_stores(erp)
        if adopted:
            log.info("lojas novas do DaVinci passam a ser lidas %s", adopted)
        retired = retire_bling_copy_stores(erp)
        if retired:
            log.info("leitura pela cópia do Bling desligada %s", retired)
        linked = link_reviewed_stores(erp)
        if linked:
            log.info("lojas ligadas à loja do Bling %s", linked)
        log.info("avisos ao DaVinci %s", deliver_notices(erp))
        revived = revive_renewed(erp)
        if revived:
            log.info("contas religadas após credencial nova no DaVinci %s", revived)
        for account, result in once(erp).items():
            log.info("%s %s", account, result.get("reception", result).get("state"))
        if os.environ.get("ERP_READ_TRANSPORT") == "local":
            # 07/12/2026 (M-624): os lotes da Compras de novo, antes do espelho. Perto do meio-dia
            # a leitura das lojas da volta completa chega a ~17 min (a Shopee; 11/11/2026), e a
            # leitura do começo da volta envelhecia esse tempo todo (lotes_abertos.VALIDADE).
            lotes_abertos.atualizar(erp)
            product_title_metadata.atualizar(erp)
            from app.erp_local import bling_mirror

            log.info("espelho do Bling %s", bling_mirror.run(erp))
            # Bling's orders of the last 180 days (the sales the ERP did not read): once an hour.
            from app.erp_local import bling_old_orders, bling_presencial

            try:
                log.info("vendas presenciais do Bling %s", bling_presencial.run(erp))
            except (ERPError, OSError, ValueError, sqlite3.Error) as error:
                log.warning("vendas presenciais não lidas: %s", type(error).__name__)
            old = bling_old_orders.run(erp)
            if old is not None:
                log.info("pedidos antigos do Bling %s", old)
            if today != previewed_on:
                previewed_on = today
                if estoque_bridge():
                    listing_preview(erp, args.database.parent / f"previa-anuncios-{today}.json")
        if os.environ.get(recipient_capture.CAPTURE_ENV) == "1":
            from app.erp_local import ml_shipping, store_labels

            try:
                log.info("envios ML %s", ml_shipping.sync(erp, store_labels.host_reader()))
                log.info(
                    "cupons ML %s", ml_shipping.sync_discounts(erp, store_labels.host_reader())
                )
            except (ERPError, OSError, ValueError) as error:
                log.warning("envios ML não lidos: %s", type(error).__name__)
        time.sleep(max(30, args.orders_every))


if __name__ == "__main__":
    main()
