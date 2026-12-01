"""Reception rounds for every enabled account, on the server. Nothing is written at the stores.

Buyers are kept only where ERP_RECIPIENT_CAPTURE=1. One account failing never stops the others.
"""

import argparse
import json
import logging
import os
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.erp_local import channel_recipients, native_ingest, recipient_capture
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


# Channels whose DaVinci integrations the reception adopts. Temu and ML Fioree have no integration
# there and are read from the copy of Bling instead (adopt_bling_copy_stores).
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
    """Stores read from DaVinci's copy of Bling (Temu, ML Fioree): they have no integration in
    DaVinci, so they enter by their Bling store code. A policy the store register turned inactive
    comes back, since the register only knows DaVinci's integrations."""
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
    return report


def daily_check(erp, output):
    """Once a day, the sales read so far side by side with Bling, in counts only."""
    from app.erp_local import parallel_check

    try:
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
    except (ERPError, OSError, ValueError) as error:
        log.warning("conferência não concluída: %s", type(error).__name__)


def stock_daily(erp, output):
    """Once a day, Bling's available balance change against what the sales read explain."""
    from app.erp_local import stock_check

    try:
        with erp.connection() as db:
            result = stock_check.report(db, outside=stock_check.outside_reader())
        output.write_text(dumps(result) + "\n", "utf-8")
        log.info("conferência de estoque gravada em %s", output.name)
    except (ERPError, OSError, ValueError, StopIteration) as error:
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


def main():
    parser = argparse.ArgumentParser(description="Recepção contínua das lojas")
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--every", type=int, default=300, help="Rodada completa, em segundos")
    parser.add_argument(
        "--orders-every", type=int, default=60, help="Pedidos de ML, Shopee e TikTok, em segundos"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    erp = LocalERP(args.database)
    log.info("leituras destravadas na partida %s", native_ingest.release_leases(erp))
    rounds, checked_on, previewed_on, last_full = 0, None, None, None
    reread = {}
    while True:
        full = last_full is None or time.monotonic() - last_full >= max(60, args.every)
        if not full:
            if os.environ.get("ERP_READ_TRANSPORT") == "local":
                # Produtos 2 › Anúncios: the copy read again on request or after an Atualizar.
                reference_reread(erp, reread)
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
        if os.environ.get("ERP_READ_TRANSPORT") == "local" and rounds % REFRESH_EVERY == 0:
            # Stores, listings and links change in DaVinci; keep the copy here fresh.
            from app.erp_local.reference import LocalReference, ReferenceStore

            try:
                store = ReferenceStore(erp, LocalReference())
                store.refresh()
                from app.erp_local import stock_check

                stock_check.take(erp, store.all_rows("products"))
                from app.erp_local import stock_priority

                log.info(
                    "prioridades %s", stock_priority.sync_rules(erp, store.all_rows("priorities"))
                )
                from app.erp_local import catalog_follow

                log.info(
                    "códigos trocados no Bling %s",
                    catalog_follow.follow_renames(erp, store.all_rows("products")),
                )
                log.info(
                    "cadastro %s",
                    catalog_follow.follow(
                        erp, store.all_rows("products"), store.all_rows("components")
                    ),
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
            stock_daily(erp, args.database.parent / f"conferencia-estoque-{today}.json")
        adopted = adopt_new_stores(erp) + adopt_bling_copy_stores(erp)
        if adopted:
            log.info("lojas novas do DaVinci passam a ser lidas %s", adopted)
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
            from app.erp_local import bling_mirror

            log.info("espelho do Bling %s", bling_mirror.run(erp))
            # Bling's orders of the last 6 months (the sales the ERP did not read): once an hour.
            from app.erp_local import bling_old_orders

            old = bling_old_orders.run(erp)
            if old is not None:
                log.info("pedidos antigos do Bling %s", old)
            if today != previewed_on:
                previewed_on = today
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
