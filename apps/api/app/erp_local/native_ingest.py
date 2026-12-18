"""Continuous order reception per account: cursor, retries and lookback, off until enabled.

Nothing reads a store here unless that account was enabled and a provider was handed in. Reads
stay observations. The cursor only moves after a whole window was read, and windows overlap
because stores report updates late. Page tokens never leave the server: paging narrows the time
window using the last update already seen.
"""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.erp_local import bling_copy_order_probe, native_orders, recipient_capture
from app.erp_local.core import ERPError, text

SCHEMA = """
CREATE TABLE IF NOT EXISTS ingest_accounts (
 channel TEXT NOT NULL, store TEXT NOT NULL, enabled INTEGER NOT NULL, authority TEXT NOT NULL,
 cursor TEXT, window_from TEXT, window_to TEXT, failures INTEGER NOT NULL,
 next_attempt_at TEXT, last_ok_at TEXT, last_state TEXT, lookback_at TEXT, lease_until TEXT,
 updated_at TEXT NOT NULL, PRIMARY KEY(channel,store));
CREATE TABLE IF NOT EXISTS ingest_runs (
 id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL, store TEXT NOT NULL,
 kind TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT, state TEXT,
 reads INTEGER NOT NULL, observed INTEGER NOT NULL, added INTEGER NOT NULL,
 date_from TEXT, date_to TEXT);
CREATE TABLE IF NOT EXISTS ingest_own_since (
 channel TEXT NOT NULL, store TEXT NOT NULL, since TEXT NOT NULL, set_at TEXT NOT NULL,
 PRIMARY KEY(channel,store));
CREATE INDEX IF NOT EXISTS documents_order_external_id
 ON documents(json_extract(data,'$.external_id')) WHERE kind='order';
"""
COMMANDS = {"ingest.account.set"}
OVERLAP = timedelta(minutes=15)
# A new order shows about a minute after the store has it (18/11/2026: was 2). Late reports are
# still caught: each window goes back OVERLAP, and the 7-day lookback runs daily.
SAFETY_LAG = timedelta(minutes=1)
# Amazon refuses a reading that ends less than two minutes before it is asked for. With the
# minute above (05bb0136, 18/11/2026) every first try failed and only its retry worked, a round
# later, and the 7-day re-read failed on its last day until 27/11. Three minutes, like the
# reader's own plan (amazon_order_probe.plan).
CHANNEL_LAG = {"amazon": timedelta(minutes=3)}
FIRST_WINDOW = timedelta(days=1)
MAX_WINDOW = timedelta(hours=24)
LOOKBACK_EVERY = timedelta(hours=24)
LOOKBACK_WINDOW = timedelta(days=7)
# The first re-read of an account covers a month, so sales read before the reading gained a
# field (Mercado Livre coupon, TikTok shipping) get it too.
FIRST_LOOKBACK_WINDOW = timedelta(days=30)
# Shopee, Amazon, Carrefour and Magalu gained the re-read on 11/11/2026. Their first one covers the
# days before the reception ran on the server (04 to 09/11): sales never read and situations that
# changed meanwhile. Ten one-day reads per account keep that first round short.
CATCH_UP_LOOKBACK_WINDOW = timedelta(days=10)
LEASE = timedelta(minutes=10)
MAX_READS = 20
BACKOFF_BASE = 60
BACKOFF_CAP = 3600
# When Bling brings a sale in, from each store's own configuration there.
OPEN_STATUS = {
    "shopee": {"READY_TO_SHIP", "PROCESSED", "INVOICE_PENDING", "RETRY_SHIP"},
    "ml": {"PAID"},
    "tiktok": {"AWAITING_SHIPMENT", "AWAITING_COLLECTION"},
    "amazon": {"UNSHIPPED", "PARTIALLYSHIPPED", "PARTIALLY_SHIPPED"},
    "magalu": {"APPROVED"},
    "carrefour": {"SHIPPING"},
}
CANCELLED = {"CANCELLED", "CANCELED"}
# Read from DaVinci's copy of Bling, not from the store (Temu, until each store has an app of our
# own): kept and compared like any store, never turned into an own order, since the copy ends with
# Bling. The accounts are bling_copy_order_probe.STORES, by Bling store code; ML Fioree's sales
# read that way until 17/12/2026 (ENCERRADAS) are still these sales.
copied = bling_copy_order_probe.copied
VERIFY_CANCELLATION = 83962
SWITCH_ENV = "ERP_ALLOW_AUTHORITY_SWITCH"
# How far back the switch may reach for sales (set_authority's `since`): the freeze of Bling's
# order entry comes a few hours before the switch, not days.
SINCE_LIMIT = timedelta(hours=24)
PROMOTION_REFUSALS = {
    "cancelled": "Pedido cancelado na conta.",
    "bling_copy": "Lido pela cópia do Bling: vira pedido próprio só com o app da conta autorizado.",
    "store_ships": "A plataforma envia esta venda do estoque dela (Full/FBA): não vira pedido "
    "próprio sozinha.",
    "not_open": "A conta ainda não liberou este pedido para envio.",
    "cart_waiting": "Carrinho ainda em leitura: aguarde a próxima rodada.",
    "no_items": "Pedido sem itens.",
    "item": "Item sem vínculo exato com o catálogo.",
    "quantity_unknown": "Quantidade não comprovada pela conta.",
    "price_unknown": "Preço não comprovado pela conta.",
}
NEEDS_PERSON = {
    "auth_denied",
    "credentials_missing",
    "configuration_missing",
    "credential_unreadable",
    "marketplace_mismatch",
}


def _iso(value):
    return value.astimezone(UTC).isoformat()


def _when(value):
    return datetime.fromisoformat(value) if value else None


def _utc(value):
    """A moment (text or datetime) with its zone; one without a zone is taken as UTC."""
    moment = _when(value) if isinstance(value, str) else value
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def apply(erp, db, p):
    if not isinstance(p, dict) or set(p) != {"channel", "store", "enabled"}:
        raise ERPError("ingest_fields", "Informe canal, conta e situação da recepção.")
    channel, store = text(p["channel"], "canal"), text(p["store"], "conta")
    if type(p["enabled"]) is not bool:
        raise ERPError("ingest_fields", "Escolha ligar ou desligar a recepção.")
    if not db.execute(
        "SELECT 1 FROM store_policies WHERE channel=? AND store=?", (channel, store)
    ).fetchone():
        raise ERPError(
            "ingest_store", "A conta precisa constar no registro próprio de contas.", 409
        )
    db.execute(
        "INSERT INTO ingest_accounts(channel,store,enabled,authority,failures,updated_at) "
        "VALUES (?,?,?,'bling',0,?) ON CONFLICT(channel,store) DO UPDATE SET "
        "enabled=excluded.enabled,failures=0,next_attempt_at=NULL,updated_at=excluded.updated_at",
        (channel, store, int(p["enabled"]), erp.now()),
    )
    return {"channel": channel, "store": store, "enabled": p["enabled"], "external_writes": False}


def _account(db, channel, store):
    row = db.execute(
        "SELECT * FROM ingest_accounts WHERE channel=? AND store=?", (channel, store)
    ).fetchone()
    if not row:
        raise ERPError("ingest_store", "Conta sem recepção configurada.", 404)
    return row


def release_leases(erp):
    """At the worker's start: locks left by a process that was stopped mid-read (a deploy) would
    hold that store for up to LEASE. One worker reads the stores, so none of them is in use."""
    with erp.connection() as db:
        try:
            held = db.execute(
                "UPDATE ingest_accounts SET lease_until=NULL WHERE lease_until IS NOT NULL"
            ).rowcount
        except sqlite3.OperationalError:  # base without the reception yet
            return 0
        db.commit()
    return held


def _take_lease(erp, channel, store, now):
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = _account(db, channel, store)
        lease = _when(row["lease_until"])
        if lease and lease > now:
            db.rollback()
            return None
        db.execute(
            "UPDATE ingest_accounts SET lease_until=? WHERE channel=? AND store=?",
            (_iso(now + LEASE), channel, store),
        )
        db.commit()
        return dict(row)


def _save(erp, channel, store, **fields):
    names = ",".join(f"{k}=?" for k in fields)
    with erp.connection() as db:
        db.execute(
            f"UPDATE ingest_accounts SET {names},updated_at=? WHERE channel=? AND store=?",  # noqa: S608
            (*fields.values(), erp.now(), channel, store),
        )


def _record(erp, channel, store, kind, started, state, reads, observed, added, start, end):
    with erp.connection() as db:
        db.execute(
            "INSERT INTO ingest_runs(channel,store,kind,started_at,finished_at,state,reads,"
            "observed,added,date_from,date_to) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                channel,
                store,
                kind,
                _iso(started),
                erp.now(),
                state,
                reads,
                observed,
                added,
                _iso(start),
                _iso(end),
            ),
        )


def safety_lag(channel):
    return CHANNEL_LAG.get(channel, SAFETY_LAG)


def _backoff(failures, retry_after=None):
    wait = min(BACKOFF_BASE * 2 ** max(failures - 1, 0), BACKOFF_CAP)
    return timedelta(seconds=max(wait, retry_after or 0))


def _read_window(erp, channel, store, start, end, provider, importer, *, partial_ok=False):
    """Read until the window is complete. Returns (state, cursor to resume from, totals).

    `partial_ok` is for re-reads only, which never move the cursor: what a partial reading
    brought is kept (observations are keyed by content), and the window counts as read.
    """
    reads = observed = added = 0
    while reads < MAX_READS:
        read = provider(channel=channel, store=store, date_from=start, date_to=end)
        reads += 1
        account = next(a for a in read["accounts"] if a["integration_id"] == store)
        if partial_ok and account["state"] == "partial_read" and account.get("orders"):
            result = importer(erp, read)
            observed += len(account["orders"])
            added += 0 if result.get("replayed") else result.get("observations_added", 0)
            return "partial_kept", end, (reads, observed, added), None
        if account["state"] != "read_ok":
            return account["state"], start, (reads, observed, added), account.get("retry_after")
        result = importer(erp, read)
        orders = account["orders"]
        observed += len(orders)
        # A replayed import reports what the first one added; it added nothing now.
        added += 0 if result.get("replayed") else result.get("observations_added", 0)
        if account["has_more"] is None:
            return "window_unproven", start, (reads, observed, added), None
        if not account["has_more"]:
            return "complete", end, (reads, observed, added), None
        latest = max((_when(o["updated_at"]) for o in orders), default=None)
        if not latest or latest <= start:
            return "stuck_page", start, (reads, observed, added), None
        start = latest
    return "partial", start, (reads, observed, added), None


def run_account(erp, channel, store, provider, *, now=None, importer=None):
    """One reception round. Any refusal leaves the cursor where it was."""
    now = now or datetime.now(UTC)
    importer = importer or native_orders.import_read
    with erp.connection() as db:
        row = _account(db, channel, store)
    if not row["enabled"]:
        return {"state": "disabled"}
    retry_at = _when(row["next_attempt_at"])
    if retry_at and retry_at > now:
        return {"state": "waiting", "next_attempt_at": row["next_attempt_at"]}
    row = _take_lease(erp, channel, store, now)
    if row is None:
        return {"state": "busy"}
    cursor = _when(row["cursor"])
    start = _when(row["window_from"]) or ((cursor - OVERLAP) if cursor else now - FIRST_WINDOW)
    end = _when(row["window_to"]) or min(now - safety_lag(channel), start + MAX_WINDOW)
    state, position, (reads, observed, added), retry_after = (
        "provider_unavailable",
        start,
        (
            0,
            0,
            0,
        ),
        None,
    )
    try:
        state, position, (reads, observed, added), retry_after = _read_window(
            erp, channel, store, start, end, provider, importer
        )
    except (ERPError, ValueError, KeyError, TypeError, StopIteration, OSError):
        state = "invalid_response"
    fields = {"last_state": state, "lease_until": None}
    if state == "complete":
        fields.update(
            cursor=_iso(end),
            window_from=None,
            window_to=None,
            failures=0,
            next_attempt_at=None,
            last_ok_at=_iso(now),
        )
    elif state == "partial":
        # Keep the fixed end of the window so the next round finishes the same one.
        fields.update(window_from=_iso(position), window_to=_iso(end))
    else:
        failures = row["failures"] + 1
        fields.update(
            failures=failures,
            window_from=_iso(position),
            window_to=_iso(end),
            next_attempt_at=_iso(now + _backoff(failures, retry_after)),
        )
        if state in NEEDS_PERSON:
            fields.update(enabled=0)
    _save(erp, channel, store, **fields)
    _record(erp, channel, store, "cursor", now, state, reads, observed, added, start, end)
    return {"state": state, "reads": reads, "observed": observed, "added": added}


def first_lookback(channel, store=None):
    long_first = channel in CHARGED or copied(channel, store)
    return FIRST_LOOKBACK_WINDOW if long_first else CATCH_UP_LOOKBACK_WINDOW


def run_lookback(erp, channel, store, provider, *, now=None, importer=None):
    """Periodic re-read of recent days. Finds late changes and never moves the cursor."""
    now = now or datetime.now(UTC)
    importer = importer or native_orders.import_read
    with erp.connection() as db:
        row = _account(db, channel, store)
    done = _when(row["lookback_at"])
    if not row["enabled"] or (done and now - done < LOOKBACK_EVERY):
        return {"state": "not_due"}
    with erp.connection() as db:
        first = not db.execute(
            "SELECT 1 FROM ingest_runs WHERE channel=? AND store=? AND kind='lookback' "
            "AND state IN ('complete','partial_kept') LIMIT 1",
            (channel, store),
        ).fetchone()
    back = first_lookback(channel, store) if first else LOOKBACK_WINDOW
    start, end = now - back, now - safety_lag(channel)
    # One day per read, like the reception: the store readers refuse longer windows.
    state, reads, observed, added, position, kept = "complete", 0, 0, 0, start, False
    while position < end:
        stop = min(position + MAX_WINDOW, end)
        try:
            state, _, (r, o, a), _ = _read_window(
                erp, channel, store, position, stop, provider, importer, partial_ok=True
            )
        except (ERPError, ValueError, KeyError, TypeError, StopIteration, OSError):
            state, r, o, a = "invalid_response", 0, 0, 0
        reads, observed, added = reads + r, observed + o, added + a
        kept = kept or state == "partial_kept"
        if state not in {"complete", "partial_kept"}:
            break
        position = stop
    if state in {"complete", "partial_kept"}:
        state = "partial_kept" if kept else "complete"
        _save(erp, channel, store, lookback_at=_iso(now))
    else:
        # A failed re-read waits an hour instead of starting over every round (27/11/2026: the
        # Amazon one, failing on its last day, asked the store 17,700 times in two days).
        _save(erp, channel, store, lookback_at=_iso(now - LOOKBACK_EVERY + timedelta(hours=1)))
    _record(erp, channel, store, "lookback", now, state, reads, observed, added, start, end)
    return {"state": state, "reads": reads, "observed": observed, "added": added}


def run_due(erp, providers, *, now=None):
    """One pass over enabled accounts. One account failing never stops the others."""
    now = now or datetime.now(UTC)
    with erp.connection() as db:
        rows = db.execute(
            "SELECT channel,store FROM ingest_accounts WHERE enabled=1 ORDER BY channel,store"
        ).fetchall()
    results = {}
    for row in rows:
        provider = providers.get(row["channel"])
        if provider:
            results[(row["channel"], row["store"])] = run_account(
                erp, row["channel"], row["store"], provider, now=now
            )
    return results


def sale_number(external, order):
    """The number the store sells under: a Mercado Livre cart (pack_id), a cart_id, else the order's
    own. It is the number Bling keeps as numeroloja."""
    return str(order.get("pack_id") or order.get("cart_id") or external)


def _units(db, channel, store):
    """Orders as the store sells them: a Mercado Livre cart is one sale, under its own number."""
    latest = {}
    for row in db.execute(
        "SELECT external_id,updated_at,data FROM native_order_observations "
        "WHERE channel=? AND store=? ORDER BY updated_at",
        (channel, store),
    ):
        latest[row["external_id"]] = json.loads(row["data"])
    units = {}
    for external, order in latest.items():
        units.setdefault(sale_number(external, order), {})[external] = order
    return units


def _is_cancelled(order):
    return str(order.get("status") or "").upper() in CANCELLED


# Who ships (07/12/2026, Marco: "venda Full/FBA não foi examinada, veja isso"). A sale the
# marketplace ships from the stock it keeps (Mercado Livre Full, Amazon FBA, Shopee and TikTok
# fulfilment) never leaves our deposit, so it never becomes an own order by itself: created like
# the others it would reserve and take out pieces we still have. That day no active account sold
# this way (0 of 895 Amazon, 11.548 Shopee, 4.074 TikTok and 2.859 Mercado Livre sales read); a
# person decides how such a sale is kept when the first one comes.
SELLER_SHIPS = {None, "MERCHANT"}
ML_STORE_SHIPS = {"fulfillment"}


def store_ships(db, channel, store, key, orders):
    """True when the marketplace itself ships this sale. Mercado Livre says it in the shipment
    (its logistic type, kept as `carrier` by the shipment reading); the others in the order."""
    if any(o.get("fulfilled_by") not in SELLER_SHIPS for o in orders):
        return True
    if channel != "ml":
        return False
    row = db.execute(
        "SELECT data FROM store_tracking WHERE channel='ml' AND store=? AND number=?",
        (store, key),
    ).fetchone()
    return bool(row) and str(json.loads(row["data"]).get("carrier") or "").lower() in ML_STORE_SHIPS


def _settled(account, orders):
    """A cart is complete once the reading has moved past its newest order."""
    cursor = _when(account["cursor"])
    newest = max((_when(o.get("created_at")) for o in orders if o.get("created_at")), default=None)
    return bool(cursor and newest and cursor > newest)


def _resolve(db, store, item, channel):
    """The seller's own code when it is exactly a product, as Bling does; else the listing link.

    On 09/11/2026 the code the store sends matched Bling's item family in 607 of 674 Shopee sales
    against 562 through DaVinci's listing links (links go stale when a variation's code changes,
    e.g. a phone sold "AVULSO" still linked to its kit with earphones), and made none worse.
    """
    resolved = native_orders.resolve_item(db, store, item, channel=channel)
    if not item.get("seller_sku"):
        return resolved
    from app.erp_local import armazem

    # r_products: o código da loja com o armazém (dg019.sp) é o registro daquele armazém, nas duas
    # formas da base. Com a base sem o armazém no código, o código sem armazém que não tem vínculo
    # é o próprio produto: o armazém é escolhido na reserva.
    code, origem_de = item["seller_sku"], "r_catalog_origin"
    row = db.execute("SELECT sku,kind FROM r_products WHERE sku=?", (code,)).fetchone()
    if not row and not resolved.get("sku") and armazem.nova(db):
        row = db.execute("SELECT sku,kind FROM products WHERE sku=?", (code,)).fetchone()
        origem_de = "catalog_origin"
    if not row or (resolved["state"] == "matched" and resolved.get("sku") == row["sku"]):
        return resolved
    origin = db.execute(
        f"SELECT data FROM {origem_de} WHERE sku=?",  # noqa: S608 - one of two fixed names
        (row["sku"],),
    ).fetchone()
    ready = not origin or json.loads(origin[0])["catalog_state"] == "ready"
    return {
        **resolved,
        "sku": row["sku"],
        "kind": row["kind"],
        "state": "matched" if ready else "catalog_review",
    }


def _quantity(channel, item):
    """TikTok sends one line per unit: 91 of 91 lines matched Bling's quantity on 06/11/2026."""
    quantity = item.get("quantity")
    return 1 if quantity is None and channel == "tiktok" else quantity


def _price(item):
    return item.get("unit_price") or item.get("sale_price")


def ml_charges(db, store, key, orders):
    """Mercado Livre: Bling's total is the products, plus the freight the buyer paid, minus the
    seller's share of the coupons (37 of 37 sales checked on 09/11/2026). Both are read apart
    from the order: freight from the shipment, coupons from /orders/{id}/discounts; None while
    either is unread."""
    row = db.execute(
        "SELECT data FROM store_tracking WHERE channel='ml' AND store=? AND number=?",
        (store, key),
    ).fetchone()
    data = json.loads(row["data"]) if row else {}
    if data.get("cost") in (None, "") or data.get("seller_coupon") in (None, ""):
        return None
    return {"freight": Decimal(str(data["cost"])), "coupon": Decimal(str(data["seller_coupon"]))}


def store_charges(db, channel, store, key, orders):
    """Freight and seller coupon that Bling adds to the products, per store, or None if unread.

    Mercado Livre: freight from the shipment, coupon from the order. TikTok: the buyer's
    shipping, without the handling fee TikTok puts in its own total. A sale read from the copy of
    Bling carries Bling's own total, freight and coupon included.
    """
    if copied(channel, store):
        return None
    if channel == "ml":
        return ml_charges(db, store, key, orders)
    if channel == "tiktok":
        if any("shipping_fee" not in order for order in orders):
            return None
        freight = sum(
            (Decimal(str((o["shipping_fee"] or {}).get("amount") or 0)) for o in orders),
            Decimal(0),
        )
        return {"freight": freight, "coupon": Decimal(0)}
    return None


CHARGED = {"ml", "tiktok"}


def charged(channel, store):
    """Whether the sale's total is products + freight - coupon read apart from the store."""
    return channel in CHARGED and not copied(channel, store)


def _value_adjustment(orders, items, charges=None):
    """Discount or freight that takes the items to the total the store reports for the order.

    That header total equals Bling's on 94% to 100% of Shopee, TikTok, Amazon and Magalu sales.
    Mercado Livre passes its freight and coupon instead (see `ml_charges`).
    """
    if charges is not None:
        result = {}
        if charges["freight"] > 0:
            result["freight"] = str(charges["freight"].quantize(Decimal("0.01")))
        if charges["coupon"] > 0:
            result["discount"] = str(charges["coupon"].quantize(Decimal("0.01")))
        return result
    headers = [(order.get("paid") or order.get("total") or {}).get("amount") for order in orders]
    if not headers or any(amount is None for amount in headers):
        return {}
    gap = sum((Decimal(str(amount)) for amount in headers), Decimal(0)) - sum(
        (Decimal(i["quantity"]) * Decimal(i["unit_price"]) for i in items), Decimal(0)
    )
    gap = gap.quantize(Decimal("0.01"))
    if gap < 0:
        return {"discount": str(-gap)}
    return {"freight": str(gap)} if gap > 0 else {}


def _unit_reasons(db, channel, store, account, key, unit):
    orders = list(unit.values())
    live = [o for o in orders if not _is_cancelled(o)]
    if not live:
        return {"cancelled"}
    reasons = set()
    allowed = OPEN_STATUS.get(channel)
    if copied(channel, store):
        reasons.add("bling_copy")
    elif allowed is None or any(str(o.get("status") or "").upper() not in allowed for o in live):
        reasons.add("not_open")
    elif channel == "ml":
        from app.erp_local import ml_shipping

        if ml_shipping.left(db, store, key):
            reasons.add("not_open")
    if store_ships(db, channel, store, key, live):
        reasons.add("store_ships")
    if charged(channel, store) and store_charges(db, channel, store, key, live) is None:
        reasons.add("total_unknown")
    if (live[0].get("pack_id") or live[0].get("cart_id")) and not _settled(account, orders):
        reasons.add("cart_waiting")
    items = [item for order in live for item in order.get("items") or []]
    if not items:
        reasons.add("no_items")
    for item in items:
        resolved = _resolve(db, store, item, channel)
        if resolved["state"] != "matched":
            reasons.add("item_" + resolved["state"])
        if _quantity(channel, item) in (None, 0):
            reasons.add("quantity_unknown")
        if _price(item) is None:
            reasons.add("price_unknown")
    if not _unit_recipient(db, channel, store, unit):
        reasons.add("recipient_missing")
    return reasons


def _unit_recipient(db, channel, store, unit):
    for external in unit:
        captured = recipient_capture.for_order(db, channel, store, external)
        if captured and captured["ready"]:
            return captured
    return None


def promotion_plan(db, channel, store):
    """What would become an own order. Only reports: Bling stays responsible until a switch."""
    account = _account(db, channel, store)
    units = _units(db, channel, store)
    report = {"ready": [], "blocked": {}, "observed": sum(len(u) for u in units.values())}
    report["sales"] = len(units)
    for key, unit in sorted(units.items()):
        reasons = _unit_reasons(db, channel, store, account, key, unit)
        if reasons:
            for reason in reasons:
                report["blocked"][reason] = report["blocked"].get(reason, 0) + 1
        else:
            report["ready"].append(key)
    return report


def sync_promoted(erp, channel, store):
    """Cancelled at the store: Bling flags it (Verificar Cancelamento) and stock stays until someone
    decides. With Bling that someone is DaVinci's Robô da Logística (aba Status: Verificar
    Cancelamento → Cancelado, 44 orders in the 30 days up to 07/12/2026), which reads the situation
    live; DaVinci's mirror learns of the flag by the notice, so the flag queues one, as every other
    situation change does (07/12/2026: it queued none)."""
    from app.erp_local.bling_compat import _current_situation, _set_situation, capture_events

    with erp.connection() as db:
        units = _units(db, channel, store)
        rows = db.execute(
            "SELECT * FROM documents WHERE kind='order' AND status IN ('draft','reserved') "
            "AND json_extract(data,'$.channel')=? AND json_extract(data,'$.store')=?",
            (channel, store),
        ).fetchall()
    flagged = []
    for row in rows:
        unit = units.get(str(json.loads(row["data"]).get("external_id")))
        if not unit or not any(_is_cancelled(order) for order in unit.values()):
            continue
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            # Read again inside the write: DaVinci may have cancelled it since the list above.
            now = db.execute("SELECT status FROM documents WHERE id=?", (row["id"],)).fetchone()
            if (
                now is None
                or now["status"] not in ("draft", "reserved")
                or _current_situation(db, row) == VERIFY_CANCELLATION
            ):
                db.rollback()
                continue
            _set_situation(erp, db, row, VERIFY_CANCELLATION, note="Cancelado na loja")
            capture_events(erp, db, "order.compat_situation", {"id": row["id"]}, None)
            db.commit()
        flagged.append(row["id"])
    return {"flagged": flagged}


def service_round(erp, channel, store, provider, *, reader=None, now=None):
    """Read the store, keep the buyers it still shows and flag what was cancelled."""
    report = {"reception": run_account(erp, channel, store, provider, now=now)}
    # Daily re-read of recent days, every store: a sale the reception missed (the server was off,
    # a store refused a read) comes back, and so do situations and, on Mercado Livre and TikTok,
    # freight and coupons that change after the sale is placed.
    report["lookback"] = run_lookback(erp, channel, store, provider, now=now)
    if reader is not None:
        report["recipients"] = recipient_capture.read_due(erp, channel, store, reader, now=now)
    try:
        orders = promote_due(erp, channel, store)
    except (ERPError, ValueError, KeyError, TypeError) as error:
        # Creating orders never stops the reading or the cancellation check of the account.
        code = getattr(error, "code", type(error).__name__)
        orders = {"created": [], "waiting": {}, "error": code}
    if orders is not None:
        report["orders"] = orders
    report["status"] = sync_promoted(erp, channel, store)
    return report


def snapshot(db):
    return {
        "accounts": [
            dict(r)
            for r in db.execute(
                "SELECT channel,store,enabled,authority,cursor,failures,next_attempt_at,"
                "last_ok_at,last_state,lookback_at FROM ingest_accounts ORDER BY channel,store"
            )
        ],
        "runs": [
            dict(r) for r in db.execute("SELECT * FROM ingest_runs ORDER BY id DESC LIMIT 100")
        ],
    }


def run_on_host(script, request, *, alias="davinci-prod", timeout=300):
    """Runs a read script where the credentials are. On the server itself (ERP_READ_TRANSPORT=local)
    it runs in this container; elsewhere it goes through SSH into the API container."""
    import base64
    import os
    import re
    import subprocess
    import sys

    encoded = base64.b64encode(json.dumps(request).encode()).decode()
    if os.environ.get("ERP_READ_TRANSPORT") == "local":
        command = [sys.executable, "-", encoded]
    else:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", alias):
            raise ERPError("ingest_source", "Alias SSH inválido.")
        # Fixed command and validated alias; no credentials cross this boundary.
        command = [
            "/usr/bin/ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=15",
            alias,
            "docker exec -i davinci-api-1 uv run python - " + encoded,
        ]
    # Locally the read runs beside DaVinci: lower priority, so DaVinci always gets the CPU first.
    nicer = (lambda: os.nice(10)) if os.environ.get("ERP_READ_TRANSPORT") == "local" else None
    done = subprocess.run(  # noqa: S603
        command, input=script, capture_output=True, timeout=timeout, preexec_fn=nicer
    )
    if done.returncode:
        raise OSError("leitura indisponível")
    return json.loads(done.stdout)


def ssh_provider(platform, alias="davinci-prod"):
    """Reads through the existing channel probe; tokens never leave the host that holds them."""
    from pathlib import Path

    script = (Path(__file__).parent / f"{platform}_order_probe.py").read_bytes()

    def read(*, channel, store, date_from, date_to):
        request = {
            "integration_ids": [store],
            "window": {"from": int(date_from.timestamp()), "to": int(date_to.timestamp())},
        }
        return run_on_host(script, request, alias=alias)

    return read


def set_authority(erp, channel, store, authority, *, since=None, now=None):
    """The store's orders become ours only on purpose: this also needs the server's switch.

    `since` (a moment, default now) is from when the account's sales are born here (promote_due).
    On the switch day pass the moment Bling's order entry was frozen: a sale made between the
    freeze and this call is in neither Bling nor the copy of the open orders. Going back to
    `bling` forgets the moment."""
    import os

    if os.environ.get(SWITCH_ENV) != "1":
        raise ERPError(
            "ingest_authority_closed", "A troca de autoridade segue fechada neste ambiente.", 409
        )
    if authority not in {"bling", "own"}:
        raise ERPError("ingest_authority", "Escolha Bling ou ERP próprio.")
    now = _utc(now) or datetime.now(UTC)
    moment = _utc(since) or now
    if authority == "own" and not now - SINCE_LIMIT <= moment <= now:
        raise ERPError(
            "ingest_since",
            "O início das vendas da conta tem de estar nas últimas 24 horas e não no futuro.",
        )
    with erp.connection() as db:
        _account(db, channel, store)
    _save(erp, channel, store, authority=authority)
    with erp.connection() as db:
        if authority == "own":
            db.execute(
                "INSERT INTO ingest_own_since VALUES (?,?,?,?) ON CONFLICT(channel,store) "
                "DO UPDATE SET since=excluded.since,set_at=excluded.set_at",
                (channel, store, moment.isoformat(), erp.now()),
            )
        else:
            db.execute("DELETE FROM ingest_own_since WHERE channel=? AND store=?", (channel, store))


def own_since(db, channel, store):
    """The moment from which the account's sales are born here, or None (never switched by
    set_authority: nothing is created by itself)."""
    row = db.execute(
        "SELECT since FROM ingest_own_since WHERE channel=? AND store=?", (channel, store)
    ).fetchone()
    return _utc(row[0]) if row else None


def sale_depot(db, channel, store):
    """The depot the account's listings sell from (the most used in its links), else geral."""
    row = db.execute(
        "SELECT depot,count(*) n FROM stock_routes WHERE channel=? AND store=? "
        "AND depot IS NOT NULL GROUP BY depot ORDER BY n DESC LIMIT 1",
        (channel, store),
    ).fetchone()
    return row[0] if row else "geral"


def _has_order(db, channel, store, key, unit):
    """This sale is already an order here: under this account, or under any other name (the
    copy of the open orders made on the switch day keeps Bling's store when it does not know the
    account), by the sale's number or the number of any order of its cart."""
    from app.erp_local.core import dumps

    if db.execute(
        "SELECT 1 FROM documents WHERE external_key=?", (dumps([channel, store, str(key)]),)
    ).fetchone():
        return True
    numbers = sorted({str(key), *(str(e) for e in unit)})
    marks = ",".join("?" * len(numbers))
    return bool(
        db.execute(
            "SELECT 1 FROM documents WHERE kind='order' "  # noqa: S608
            f"AND json_extract(data,'$.external_id') IN ({marks}) LIMIT 1",
            numbers,
        ).fetchone()
    )


def promote_due(erp, channel, store):
    """The production step of the switch: each sale of a switched account becomes an own order
    by itself, as Bling imports them today (until 07/12/2026 only the homologation did it, on a
    copy: homolog.auto_import).

    It does nothing, and answers None, unless the three locks are open: the server's switch
    (ERP_ALLOW_AUTHORITY_SWITCH=1), the account in authority `own` with the reception on, and the
    moment set_authority recorded for it. A sale becomes an order when the store shows it open for
    shipping (OPEN_STATUS), it was made at or after that moment and it is not an order here yet.
    The rest is `promote`'s own review (items linked exactly, buyer kept, freight and coupon read):
    what it refuses waits for the next round, counted by reason. Sales made before the moment are
    the ones the switch-day copy brings from Bling (cutover.import_open_orders).

    The order is born Em aberto and DaVinci learns of it by the notice order.import queues. With
    the engines "pelos pedidos" on, it does not touch the stock (pedido_estoque): the engine
    reserves once DaVinci has it in the mirror."""
    import os
    from collections import Counter

    if os.environ.get(SWITCH_ENV) != "1":
        return None
    with erp.connection() as db:
        account = _account(db, channel, store)
        if account["authority"] != "own" or not account["enabled"]:
            return None
        since = own_since(db, channel, store)
        if since is None:
            return {"created": [], "waiting": {"sem_inicio": 1}}
        allowed = OPEN_STATUS.get(channel) or set()
        depot = sale_depot(db, channel, store)
        due, waiting = [], Counter()
        for key, unit in _units(db, channel, store).items():
            orders = list(unit.values())
            try:
                made = min(_utc(o.get("created_at")) for o in orders)
            except (TypeError, ValueError):  # a sale without its date: never guessed
                waiting["leitura_estranha"] += 1
                continue
            live = [o for o in orders if not _is_cancelled(o)]
            if made < since or not live:
                continue
            if any(str(o.get("status") or "").upper() not in allowed for o in live):
                continue  # not paid yet, or already shipped: nothing to create now
            if not _has_order(db, channel, store, key, unit):
                due.append(key)
    created = []
    for key in due:
        try:
            created.append(promote(erp, channel, store, key, depot=depot)["id"])
        except ERPError as error:
            waiting[error.code] += 1
        except (ValueError, KeyError, TypeError):
            waiting["leitura_estranha"] += 1
    return {"created": created, "waiting": dict(waiting)}


def promote(erp, channel, store, external, *, depot):
    """Turn one reviewed sale into an own order. Refuses while Bling still owns the store."""
    with erp.connection() as db:
        account = _account(db, channel, store)
        if account["authority"] != "own":
            raise ERPError(
                "ingest_authority_closed", "O Bling segue responsável por esta conta.", 409
            )
        units = _units(db, channel, store)
        key = next((k for k, unit in units.items() if external == k or external in unit), None)
        if key is None:
            raise ERPError("ingest_order", "Pedido não observado nesta conta.", 404)
        unit = units[key]
        reasons = _unit_reasons(db, channel, store, account, key, unit)
        for reason, message in PROMOTION_REFUSALS.items():
            if any(r.startswith(reason) for r in reasons):
                raise ERPError("ingest_" + reason, message, 409)
        items = []
        for order in unit.values():
            if _is_cancelled(order):
                continue
            for item in order.get("items") or []:
                resolved = _resolve(db, store, item, channel)
                items.append(
                    {
                        "sku": resolved["sku"],
                        "quantity": str(_quantity(channel, item)),
                        "unit_price": str(_price(item)["amount"]),
                    }
                )
        captured = _unit_recipient(db, channel, store, unit)
    if not captured:
        with erp.connection() as db:
            partial = next(
                (
                    recipient_capture.for_order(db, channel, store, e)
                    for e in unit
                    if recipient_capture.for_order(db, channel, store, e)
                ),
                None,
            )
        missing = ", ".join((partial or {}).get("missing") or ["sem leitura da conta"])
        raise ERPError("ingest_recipient", f"Comprador incompleto: {missing}.", 409)
    payload = {
        "channel": channel,
        "store": store,
        "external_id": key,
        "depot": depot,
        "items": items,
        "contact_id": recipient_capture.contact_for(erp, captured),
        "recipient": recipient_capture.order_recipient(captured),
    }
    orders = list(unit.values())
    live = [o for o in orders if not _is_cancelled(o)]
    charges = None
    if charged(channel, store):
        with erp.connection() as db:
            charges = store_charges(db, channel, store, key, live)
        if charges is None:
            raise ERPError("ingest_total", "Frete ou cupom da conta ainda não lidos.", 409)
    payload.update(_value_adjustment(live, items, charges))
    if any(
        o.get("logistic_type") in {"self_service", "flex"} or o.get("fulfillment") == "flex"
        for o in orders
    ):
        payload["fulfillment_mode"] = "flex"
    return erp.command(f"promote-v1:{channel}:{store}:{key}", "order.import", payload)
