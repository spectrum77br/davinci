"""While Bling owns the stores, the ERP shows what Bling has now: stock and order situations.

Every round the worker reads DaVinci's copy of Bling (kept current by Bling's own notices) and
sets the ERP to it: the physical balance of each simple product in the source depot, Bling's
reservation beside it, and the number and situation Bling gives each store sale. Nothing is
written to Bling. As soon as any store is switched to the ERP, the stock mirror stops, so it
never overwrites stock the ERP owns.
"""

import json
import sqlite3
import time
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.erp_local.core import ERPError, number, text

SCHEMA = """
CREATE TABLE IF NOT EXISTS bling_mirror_stock (
 sku TEXT PRIMARY KEY, available TEXT NOT NULL, reserved TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bling_mirror_reads (sku TEXT PRIMARY KEY, read_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bling_mirror_orders (
 store_number TEXT PRIMARY KEY, number TEXT NOT NULL, situation TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bling_mirror_items (store_number TEXT PRIMARY KEY, items TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bling_mirror_order_display (
 store_number TEXT PRIMARY KEY, items TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS movement_orders (
 movement_id INTEGER NOT NULL, number TEXT NOT NULL, quantity TEXT NOT NULL, source TEXT NOT NULL,
 shipped_at TEXT, note TEXT, who TEXT, PRIMARY KEY (movement_id, number));
"""
# M-298: with the moment of the read (the database's own clock when the reading began), which
# orders the reads of both rounds (see _read_before).
STOCK_SQL = (
    "SELECT json_build_object('lido_em', statement_timestamp(), 'linhas',"
    " (SELECT coalesce(json_agg(t),'[]') FROM (SELECT bling_product_id::text AS id,"
    " stock::text AS available, reserved_stock::text AS reserved, updated_at::text AS updated_at"
    " FROM davinci.products WHERE bling_product_id IS NOT NULL) t))"
)
# The warehouse table records edits to the individual sale line. Keep its display copy apart
# from the raw lots above: reservations, movements and kit composition still use those lots.
DISPLAY_ITEMS_SQL = """(
    SELECT json_agg(json_build_object('sku', line.item_codigo, 'name', line.item_descricao,
        'quantity', coalesce(nullif(line.item_quantidade, 0), 1)::text,
        'price', line.itemvalor::text)
        ORDER BY line.item_index)
    FROM davinci.bling_orders line
    WHERE line.bling_id = (
        SELECT max(v.bling_id) FROM davinci.bling_orders v
        WHERE v.numeroloja = p.numeroloja AND v.numero = p.numero
        AND v.situacao IS DISTINCT FROM 'excluido'
    )
    AND line.situacao IS DISTINCT FROM 'excluido'
    AND line.item_index IS NOT NULL AND NULLIF(trim(line.item_codigo), '') IS NOT NULL
)"""
# 17/12/2026, the fake order: DaVinci's bin took the sale's only product out (a removal nobody
# receives the value of, in pedido_ajuste_local) and the order has no item left. The warehouse
# lines are then an empty list, not "none recorded": the list and the panel stop showing the
# store's items.
SEM_PRODUTO_SQL = """(CASE WHEN jsonb_typeof(p.itens) = 'array' AND jsonb_array_length(
        CASE WHEN jsonb_typeof(p.itens) = 'array' THEN p.itens ELSE '[0]'::jsonb END) = 0
    THEN EXISTS (SELECT 1 FROM davinci.pedido_ajuste_local a
        WHERE a.bling_id = p.bling_id AND a.tipo = 'tirar' AND a.desfeito_em IS NULL
        AND coalesce(a.codigo_recebe, '') = '')
    ELSE FALSE END)"""
ORDERS_SQL = (
    "SELECT coalesce(json_agg(t),'[]') FROM (SELECT DISTINCT ON (numeroloja)"  # noqa: S608 - static SQL
    " numeroloja::text AS store_number, numero::text AS number, situacao::text AS situation,"
    " (SELECT coalesce(json_agg(json_build_object('sku', i->>'codigo', 'quantity',"
    " i->>'quantidade')), '[]') FROM jsonb_array_elements(CASE WHEN jsonb_typeof(itens)='array'"
    " THEN itens ELSE '[]'::jsonb END) i) AS items"
    f", {DISPLAY_ITEMS_SQL} AS display_items"
    f", {SEM_PRODUTO_SQL} AS sem_produto"
    " FROM davinci.bling_orders p WHERE data >= current_date - 30 AND numeroloja IS NOT NULL"
    " ORDER BY numeroloja, numero DESC) t"
)
DEPOT = "geral"
REASON = "Espelho do Bling"


def read_local(sql):
    """Same read-only path as the reference, on the server, through DaVinci's settings."""
    import asyncio

    async def run():
        from app.db import SessionLocal, engine

        try:
            async with SessionLocal() as session:
                connection = await session.connection()
                await connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                await connection.exec_driver_sql("SET LOCAL statement_timeout = '25s'")
                value = (await connection.exec_driver_sql(sql)).scalar_one()
                await session.rollback()
                return value
        finally:
            await engine.dispose()

    try:
        value = asyncio.run(run())
    except Exception:
        raise ERPError(
            "source_unavailable", "Não foi possível ler o espelho do Bling.", 502
        ) from None
    return json.loads(value) if isinstance(value, str) else value


def _number(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def switched(db):
    return bool(
        db.execute("SELECT 1 FROM ingest_accounts WHERE authority='own' LIMIT 1").fetchone()
    )


def stock_stopped(db):
    """Whether Bling's balance and register are no longer copied here: a store is the ERP's, or
    the Estoque's bridge was cut (estoque_proprio, 03/12/2026: orders are still read)."""
    from app.erp_local import armazem, estoque_proprio

    # Com a base sem o armazém no código (armazem.py) o cadastro e o saldo já não vêm do Bling:
    # lá o produto continua um por armazém, e nada dele é copiado para cá.
    return estoque_proprio.cut() or switched(db) or armazem.nova(db)


# M-298 (02/12/2026): two rounds copy Bling's balance now, the full one (every 5 minutes, after
# reading the stores) and the balance round (every 2 seconds, only the products DaVinci changed).
# They never write a balance or a link at the same time: one lock, a file beside the ERP's base
# (flock: one holder at a time, threads or processes, and the system lets it go when the process
# dies). Each one keeps it at most LOCK_HOLD seconds at a time (the sales' links, one transaction,
# are never cut) and the other waits. Reading DaVinci or the stores is never done with it.
LOCK_HOLD = 3.0
LOCK_WAIT = 60.0
LOCK_GAP = 0.05


def _lock_path(erp):
    return Path(f"{erp.database}.saldo.lock")


@contextmanager
def stock_lock(erp, wait=LOCK_WAIT):
    """The one lock for writing a balance or a link (see LOCK_HOLD); ERPError after `wait`."""
    import fcntl

    handle = open(_lock_path(erp), "a+b")  # noqa: SIM115 - closed below, which lets the lock go
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise ERPError(
                        "stock_lock_busy", "O saldo está sendo gravado pela outra rodada.", 503
                    ) from None
                time.sleep(0.02)
        yield
    finally:
        handle.close()


# M-298: every change of a balance or a new link of a transfer ("T12") or of an entry or exit made
# by hand ("E3", "S7"), in the order the ERP wrote it, for GET /api/erp-local/stock-changes. Written
# by the database itself (triggers), in the same transaction as the movement or the link, whoever
# writes it; a movement that moves nothing and a link already there (written again) are not news.
# The counter starts at the moment the log was made (milliseconds), so a mark from another base
# or from before the log is older than its floor. Rows older than CHANGES_KEEP are dropped; the
# floor goes up with them.
CHANGES_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS stock_changes (seq INTEGER PRIMARY KEY AUTOINCREMENT,"
    " sku TEXT NOT NULL, kind TEXT NOT NULL, at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS stock_changes_floor (id INTEGER PRIMARY KEY CHECK(id=1),"
    " seq INTEGER NOT NULL)",
    "CREATE TRIGGER IF NOT EXISTS stock_changes_movement AFTER INSERT ON movements"
    " WHEN CAST(NEW.physical_delta AS REAL)<>0 OR CAST(NEW.reserved_delta AS REAL)<>0"
    " BEGIN INSERT INTO stock_changes(sku,kind,at) VALUES"
    " (NEW.sku,'saldo',strftime('%Y-%m-%dT%H:%M:%S+00:00','now')); END",
    "CREATE TRIGGER IF NOT EXISTS stock_changes_link AFTER INSERT ON movement_orders"
    " WHEN NEW.source IN ('transferencia','entrada','saida')"
    " BEGIN INSERT INTO stock_changes(sku,kind,at) SELECT sku,NEW.source,"
    "strftime('%Y-%m-%dT%H:%M:%S+00:00','now') FROM movements WHERE id=NEW.movement_id; END",
)
CHANGES_NAMES = ("stock_changes", "stock_changes_floor", "stock_changes_movement")
CHANGES_KEEP = timedelta(days=2)
# More SKUs than this since a mark: the screen reads the whole page again.
MAX_CHANGED = 500


def _changes_schema(db):
    """The log, its triggers and its floor, once; read only when they are already there. The
    links' trigger waits for the links table (the mirror's first round makes it)."""
    names = {
        r[0]
        for r in db.execute(
            "SELECT name FROM sqlite_master WHERE name IN (?,?,?,?,?)",
            (*CHANGES_NAMES, "stock_changes_link", "movement_orders"),
        )
    }
    links = "movement_orders" in names
    if len(names) == 5 and db.execute("SELECT 1 FROM stock_changes_floor").fetchone():
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        for statement in CHANGES_SCHEMA if links else CHANGES_SCHEMA[:-1]:
            db.execute(statement)
        if not db.execute("SELECT 1 FROM stock_changes_floor").fetchone():
            used = db.execute(
                "SELECT coalesce(max(seq),0) FROM sqlite_sequence WHERE name='stock_changes'"
            ).fetchone()[0]
            start = max(int(time.time() * 1000), int(used))
            db.execute("DELETE FROM sqlite_sequence WHERE name='stock_changes'")
            db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES ('stock_changes',?)", (start,))
            db.execute("INSERT INTO stock_changes_floor VALUES (1,?)", (start,))
        db.commit()
    except BaseException:
        db.rollback()
        raise


def ensure_changes(erp):
    with erp.connection() as db:
        _changes_schema(db)


def _changed(db, sku, kind):
    db.execute(
        "INSERT INTO stock_changes(sku,kind,at) VALUES (?,?,?)",
        (sku, kind, datetime.now(UTC).isoformat(timespec="seconds")),
    )


def prune_changes(erp, now=None, keep=CHANGES_KEEP):
    """Drops the log older than `keep`; a mark from before it asks for the whole page."""
    limit = ((now or datetime.now(UTC)) - keep).isoformat(timespec="seconds")
    with erp.connection() as db:
        top = db.execute("SELECT max(seq) FROM stock_changes WHERE at<?", (limit,)).fetchone()[0]
        if top is None:
            return 0
        db.execute("BEGIN IMMEDIATE")
        try:
            gone = db.execute("DELETE FROM stock_changes WHERE seq<=?", (top,)).rowcount
            db.execute("UPDATE stock_changes_floor SET seq=max(seq,?) WHERE id=1", (top,))
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return gone


# M-298: which of two reads of DaVinci's copy came first. Not the product's updated_at: DaVinci's
# trigger writes now(), the moment the writing transaction BEGAN, so a version committed later can
# carry an older updated_at (a transaction that began first and committed last); ordered by it, a
# read before undid a newer copy, and from then on both rounds skipped the current row as "older"
# until the product changed again. The moment of the READ (statement_timestamp(), the database's
# own clock, the same for both rounds) follows the order of the reads: a read that began after
# another one finished sees every commit that one saw. So a row is left alone only when its read
# began before the read the copy came from; the next read (2 seconds, or the full round) always
# wins, and the full round again always ends with the ERP as DaVinci is.
def _read_moment(value):
    """The moment of a read as the copy keeps it (UTC, microseconds), or None."""
    if isinstance(value, datetime):
        moment = value.astimezone(UTC) if value.tzinfo else None
    else:
        moment = _when(value)
    return moment.isoformat(timespec="microseconds") if moment else None


def _read_before(new, kept):
    """True only when both moments read and the read `new` began before the read `kept`. A read
    without its moment (as before M-298) is never "before": it copies, as it always did."""
    a, b = _when(new), _when(kept)
    return a is not None and b is not None and a < b


def _stock_read(found):
    """STOCK_SQL's answer as (rows, moment of the read). A bare list (as before M-298) has no
    moment; an answer without it, or without its rows, is a read that failed."""
    if not isinstance(found, dict):
        return found, None
    rows, moment = found.get("linhas"), _read_moment(found.get("lido_em"))
    if not isinstance(rows, list) or moment is None:
        raise ERPError("source_unavailable", "Leitura do saldo sem a hora da leitura.", 502)
    return rows, moment


def _origins(db):
    """Bling id → the ERP's simple product (catalog_origin), as the mirror moves it."""
    out = {}
    for row in db.execute(
        "SELECT o.sku,o.data FROM catalog_origin o JOIN products p ON p.sku=o.sku "
        "WHERE p.kind='simple'"
    ):
        data = json.loads(row["data"])
        if data.get("bling_product_id"):
            out[str(data["bling_product_id"])] = row["sku"]
    return out


def apply_stock(erp, rows, *, read_at=None, wait=LOCK_WAIT):
    """Physical = Bling's available + reserved; the reservation is kept beside it for the screen.

    M-298: with the lock, at most LOCK_HOLD seconds at a time. `read_at` is the moment the rows were
    read (_read_before): a row read before the read the copy already came from is left alone
    ("older"), it would undo a newer balance. Nothing is written for a row the copy already has as
    it is (the same version: then it was DaVinci's row all along between the two reads)."""
    report = {"changed": 0, "same": 0, "skipped": 0, "refused": 0, "older": 0}
    read_at = _read_moment(read_at) if read_at is not None else None
    with erp.connection() as db:
        db.executescript(SCHEMA)
        _changes_schema(db)
        if stock_stopped(db):
            return {"state": "stopped", "reason": "conta já trocada para o ERP"}
        origin = _origins(db)
    rows, at = list(rows or []), 0
    while at < len(rows):
        with stock_lock(erp, wait), erp.connection() as db:
            held = time.monotonic()
            while at < len(rows):
                _apply_row(erp, db, rows[at], origin, report, read_at)
                at += 1
                if time.monotonic() - held >= LOCK_HOLD:
                    break
        if at < len(rows):
            time.sleep(LOCK_GAP)  # the other round, if it waits, goes now
    return report


def _apply_row(erp, db, row, origin, report, read_at):
    sku = origin.get(str(row.get("id")))
    available, reserved = _number(row.get("available")), _number(row.get("reserved"))
    if not sku or available is None or reserved is None:
        report["skipped"] += 1
        return
    physical = available + reserved
    stamp = str(row.get("updated_at") or "")
    kept = db.execute(
        "SELECT available,reserved,updated_at FROM bling_mirror_stock WHERE sku=?", (sku,)
    ).fetchone()
    seen = db.execute("SELECT read_at FROM bling_mirror_reads WHERE sku=?", (sku,)).fetchone()
    if seen and _read_before(read_at, seen["read_at"]):
        report["older"] += 1
        return
    data = erp.origin(db, sku) or {}
    copy = (str(available), str(reserved), stamp)
    opening = data.get("stock_state") != "known"
    if opening or not kept or tuple(kept) != copy:
        db.execute("BEGIN IMMEDIATE")
        try:
            if opening:
                # Bling's balance is the opening this product was waiting for.
                data = {**data, "stock_state": "known", "stock_basis": "bling_mirror"}
                db.execute("UPDATE catalog_origin SET data=? WHERE sku=?", (json.dumps(data), sku))
            db.execute("INSERT OR REPLACE INTO bling_mirror_stock VALUES (?,?,?,?)", (sku, *copy))
            if read_at:
                db.execute("INSERT OR REPLACE INTO bling_mirror_reads VALUES (?,?)", (sku, read_at))
            else:  # copied from a read without its moment: nothing to order the next one by
                db.execute("DELETE FROM bling_mirror_reads WHERE sku=?", (sku,))
            if opening or not kept or tuple(kept)[:2] != copy[:2]:
                _changed(db, sku, "copia")
            db.commit()
        except BaseException:
            db.rollback()
            raise
    from app.erp_local import reserva_pedidos

    if reserva_pedidos.do_livro(db):
        # M-540: the reservation belongs to the orders' book; the mirror copies only the physical
        # (Bling's reservation stays in bling_mirror_stock, to compare).
        reserved = erp.balance(db, sku, DEPOT)[1]
    if erp.balance(db, sku, DEPOT) == (physical, reserved):
        report["same"] += 1
        return
    try:
        erp.command(
            f"mirror-v2:{sku[:60]}:{physical}:{reserved}:{stamp[:26]}",
            "stock.mirror",
            {"sku": sku, "physical": str(physical), "reserved": str(reserved)},
            actor="espelho do Bling",
        )
    except ERPError:
        report["refused"] += 1
        return
    report["changed"] += 1


def apply_command(erp, db, key, p):
    """Set physical and reserved to Bling's, as one recorded movement in the source depot.

    M-540 (06/12/2026): with the reservation by the orders on (or paused), the reserved of the
    payload is ignored (the ERP's, read again here, stays) and only the physical moves, never held
    back by the available: the orders may reserve more than Bling's physical."""
    from app.erp_local import reserva_pedidos

    if not isinstance(p, dict) or set(p) != {"sku", "physical", "reserved"}:
        raise ERPError("mirror_fields", "Informe produto, físico e reservado.")
    if stock_stopped(db):
        raise ERPError("mirror_stopped", "Há conta trocada para o ERP; o espelho parou.", 409)
    sku = text(p["sku"], "SKU")
    physical, reserved = number(p["physical"], zero=True), number(p["reserved"], zero=True)
    old_physical, old_reserved = erp.balance(db, sku, DEPOT)
    if reserva_pedidos.do_livro(db):
        erp.move(db, key, sku, DEPOT, physical - old_physical, 0, REASON, livre_negativo=True)
        return {"sku": sku, "physical": str(physical), "reserved": str(old_reserved)}
    erp.move(db, key, sku, DEPOT, physical - old_physical, reserved - old_reserved, REASON)
    return {"sku": sku, "physical": str(physical), "reserved": str(reserved)}


# Bling books a sale's exit when it leaves these situations for one past them (15 and on): the
# same rule as the compatible API (bling_compat). Cancelled and held ones are no exit.
RESERVING = {"6", "21", "83965"}
NOT_SHIPPED = RESERVING | {"12", "83955", "83962"}


def _parts(db, sku, quantity, depth=0):
    """A sold code as the physical products that leave: a kit as its parts, times the quantity."""
    row = db.execute("SELECT kind,components FROM products WHERE sku=?", (sku,)).fetchone()
    if row and row["kind"] == "kit" and depth < 4:
        out = {}
        for part in json.loads(row["components"] or "[]"):
            for code, amount in _parts(
                db, part["sku"], quantity * Decimal(str(part["quantity"])), depth + 1
            ).items():
                out[code] = out.get(code, Decimal(0)) + amount
        return out
    return {sku: quantity} if row and row["kind"] == "simple" else {}


def apply_orders(erp, rows):
    with erp.connection() as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM bling_mirror_orders")
        db.executemany(
            "INSERT OR REPLACE INTO bling_mirror_orders VALUES (?,?,?)",
            [
                (str(r["store_number"]), str(r["number"]), str(r["situation"]))
                for r in rows
                if r.get("store_number")
            ],
        )
        db.execute("DELETE FROM bling_mirror_items")
        db.executemany(
            "INSERT OR REPLACE INTO bling_mirror_items VALUES (?,?)",
            [
                (str(r["store_number"]), json.dumps(lines))
                for r in rows
                if r.get("store_number") and (lines := _lines(r.get("items")))
            ],
        )
        db.execute("DELETE FROM bling_mirror_order_display")
        db.executemany(
            "INSERT OR REPLACE INTO bling_mirror_order_display VALUES (?,?)",
            [
                (str(r["store_number"]), json.dumps(lines))
                for r in rows
                if r.get("store_number")
                and (
                    (lines := display_lines(r.get("display_items")))
                    or r.get("sem_produto") is True  # the fake order: no item, recorded as []
                )
            ],
        )
        db.commit()
    return {"orders": len(rows)}


def _lines(raw):
    """Bling's items of a sale (code with its lot, quantity), or [] when they do not read well."""
    if not isinstance(raw, list):
        return []
    lines = []
    for item in raw:
        if not isinstance(item, dict):
            return []
        sku, quantity = str(item.get("sku") or "").strip(), _number(item.get("quantity"))
        if not sku or len(sku) > 120 or quantity is None or quantity <= 0:
            return []
        lines.append({"sku": sku, "quantity": str(quantity)})
    return lines


def display_lines(raw):
    """Normalized lines from the warehouse, in sale order. An older mirror has none."""
    if not isinstance(raw, list):
        return []
    lines = []
    for item in raw:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("sku"), str)
            or not item["sku"].strip()
        ):
            return []
        quantity = _number(item.get("quantity"))
        if quantity is None:
            return []
        price = _number(item.get("price"))
        lines.append(
            {
                "sku": item["sku"],
                "name": str(item.get("name") or ""),
                "quantity": str(quantity),
                "price": str(price) if price is not None and price >= 0 else None,
            }
        )
    return lines


def display_items(db, store_number):
    """The warehouse lines the mirror recorded for the sale; None = none recorded ([] = the order
    has no item: the fake order DaVinci's bin emptied)."""
    try:
        row = db.execute(
            "SELECT items FROM bling_mirror_order_display WHERE store_number=?", (store_number,)
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    return json.loads(row[0]) if row else None


def family(sku):
    """The product without its lot: dg078.pi+a001.pi and dg078.sp+a001.sp are one family."""
    from app.erp_local import stock_families

    parts = [p.strip() for p in (sku or "").lower().split("+") if p.strip()]
    return "+".join(
        p[: -(len(stock_families.lot(p)) + 1)] if stock_families.lot(p) else p for p in parts
    )


def items(db, store_number):
    try:
        row = db.execute(
            "SELECT items FROM bling_mirror_items WHERE store_number=?", (str(store_number),)
        ).fetchone()
    except Exception:  # noqa: BLE001 - table appears with the first mirror pass
        return []
    return json.loads(row[0]) if row else []


def with_bling_lots(db, store_number, lines):
    """While Bling has the sale, its items show the lot Bling has (the one DaVinci's robot chose),
    not the lot the listing points to. Paired by product and quantity: a line Bling split in two
    lots shows both. Only what is shown changes; the store's values stay as read."""
    left = [{"sku": b["sku"], "quantity": Decimal(b["quantity"])} for b in items(db, store_number)]
    if not left:
        return lines
    shown = []
    for line in lines:
        mine = family(line.get("sku") or line.get("seller_sku"))
        need = line.get("quantity")
        taken = []
        for b in left:
            if not mine or family(b["sku"]) != mine or b["quantity"] <= 0:
                continue
            if need is not None and need <= 0:
                break
            use = b["quantity"] if need is None else min(b["quantity"], need)
            taken.append((b["sku"], use))
            b["quantity"] -= use
            if need is not None:
                need -= use
        if not taken or (len(taken) == 1 and taken[0][0] == line.get("sku")):
            shown.append(line)
            continue
        if need:  # Bling has fewer of this product: the rest stays as the store has it
            taken.append((line.get("sku") or "", need))
        price = line.get("unit_price")
        for sku, quantity in taken:
            row = db.execute("SELECT name FROM products WHERE sku=?", (sku,)).fetchone()
            shown.append(
                {
                    **line,
                    "sku": sku,
                    "name": row["name"] if row else line.get("name", ""),
                    "quantity": quantity,
                    "total": quantity * price if price is not None else None,
                    "erp_sku": line.get("sku") or "",
                    "lot_from_bling": sku != (line.get("sku") or ""),
                }
            )
    return shown


def stock_of(db, sku):
    try:
        row = db.execute(
            "SELECT available,reserved,updated_at FROM bling_mirror_stock WHERE sku=?", (sku,)
        ).fetchone()
    except Exception:  # noqa: BLE001 - table appears with the first mirror pass
        return None
    return dict(row) if row else None


def orders(db):
    try:
        return {
            r["store_number"]: {"number": r["number"], "situation": r["situation"]}
            for r in db.execute("SELECT * FROM bling_mirror_orders")
        }
    except Exception:  # noqa: BLE001
        return {}


# Bling books a sale's exit the moment the sale enters "em andamento" (15), and DaVinci writes that
# moment down for every sale (bling_envio_evento, a database trigger: 310288 at 15:32 on 24/11/2026,
# the same minute Bling shows), with its items. The mirror sees the balance at its next round, so
# each sale goes to the first exit of its product seen from a little before that moment to half an
# hour after, in the order they shipped, as many units as it has. An exit no sale explains (a
# hand-made adjustment, a stock count) stays without one.
SHIPPED_SQL = (
    "SELECT coalesce(json_agg(t),'[]') FROM (SELECT e.numero AS number,"
    " min(e.occurred_at) AS shipped, max(o.situacao) AS situation,"
    " json_agg(json_build_object('sku', o.item_codigo, 'quantity', o.item_quantidade)) AS items"
    " FROM davinci.bling_envio_evento e JOIN davinci.bling_orders o"
    " ON o.bling_id = e.bling_id AND o.item_index = e.item_index"
    " WHERE e.occurred_at >= now() - interval '31 days' AND e.numero IS NOT NULL"
    " GROUP BY e.numero) t"
)
EARLY, LATE = timedelta(minutes=2), timedelta(minutes=30)
LINK_DAYS = 30


def _when(value):
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment.astimezone(UTC) if moment.tzinfo else None


def _columns(db):
    """The links table's columns as they are now: shipped_at (25/11/2026) is the moment the sale
    left, or the moment a transfer's side was launched; note is the transfer's note (M-232); who
    (M-253, 02/12/2026) is who launched a hand-made entry or exit ("harry potter")."""
    have = {r[1] for r in db.execute("PRAGMA table_info(movement_orders)")}
    for column in ("shipped_at", "note", "who"):
        if column not in have:
            db.execute(f"ALTER TABLE movement_orders ADD COLUMN {column} TEXT")


def _links(db):
    """The links table as it is now. The first try (25/11/2026) took the store's last logistics
    time, often the delivery, and put some sales on the wrong exit: those links are made again."""
    _columns(db)
    db.execute("DELETE FROM movement_orders WHERE source IN ('historico','espelho')")
    db.execute("DROP TABLE IF EXISTS bling_mirror_ships")


# M-232 (02/12/2026): Produtos 2 › Transferir moves units between two lots of one product
# (a001.cd → a001.sp) as two postings, the exit in the origin and then the entry in the
# destination, each launched at its own moment (saida_lancada_at, entrada_lancada_at). The mirror
# sees each one only as a change of balance ("Ajuste automático"). Before the sales take their
# units (attribute), each side launched in the last 24 hours of a one-line transfer whose note
# starts with its two tags ("cd --> sp") goes to one movement of its product in the sales' window
# (2 minutes before to 30 after): one with exactly the transferred units still free; without it,
# the first with more, taking only the transferred units (the rest stays as before, for a sale or
# "Ajuste automático"). Smaller ones are skipped; with none, nothing is linked. It is written as
# "T<number>" (never a sale's number) with the note and the side's moment; each side once.
TRANSFERS_SQL = (
    "SELECT coalesce(json_agg(t),'[]') FROM (SELECT tr.numero::text AS numero,"
    " tr.observacao AS observacao, l.origem_sku AS origem_sku, l.destino_sku AS destino_sku,"
    " l.quantidade::text AS quantidade, l.saida_lancada_at AS saida_lancada_at,"
    " l.entrada_lancada_at AS entrada_lancada_at"
    " FROM davinci.estoque_transferencias tr JOIN davinci.estoque_transferencia_linhas l"
    " ON l.transferencia_id = tr.id"
    " WHERE (l.saida_lancada_at >= now() - interval '24 hours'"
    " OR l.entrada_lancada_at >= now() - interval '24 hours')"
    " AND NOT EXISTS (SELECT 1 FROM davinci.estoque_transferencia_linhas x"
    " WHERE x.transferencia_id = tr.id AND x.id <> l.id)) t"
)
TRANSFER = "transferencia"
TRANSFER_HOURS = timedelta(hours=24)


def _tag(sku):
    """The shipping tag at the end of a code, without the dot: a001.cd → cd."""
    head, dot, tag = sku.lower().rpartition(".")
    return tag if dot and head and tag and "+" not in sku else ""


def _sides(rows, now):
    """Each launched side still to look at: (number, sku, sign, units, note, moment). A transfer
    read with more than one line never links (M-245), here as in TRANSFERS_SQL."""
    rows = [row for row in rows or [] if isinstance(row, dict)]
    lines = Counter(str(row.get("numero") or "").strip() for row in rows)
    out = []
    for row in rows:
        number = str(row.get("numero") or "").strip()
        if lines[number] != 1:
            continue
        origin = str(row.get("origem_sku") or "").strip()
        destination = str(row.get("destino_sku") or "").strip()
        units, note = _number(row.get("quantidade")), str(row.get("observacao") or "").strip()
        pair = f"{_tag(origin)} --> {_tag(destination)}"
        if not number.isdigit() or units is None or units <= 0:
            continue
        if not _tag(origin) or not _tag(destination) or not note.lower().startswith(pair):
            continue
        for sku, sign, raw in (
            (origin, -1, row.get("saida_lancada_at")),
            (destination, 1, row.get("entrada_lancada_at")),
        ):
            moment = _when(raw) if raw else None
            if moment and moment >= now - TRANSFER_HOURS:
                out.append(("T" + number, sku, sign, units, note[:500], moment))
    return out


def _erp_skus(db, codes):
    """Each code as the ERP has it: DaVinci keeps a transfer's codes in lower case (zabs-07.cd),
    the ERP keeps the catalog's (zABS-07.cd). Two that differ only in case: none. One read."""
    wanted, same = {code.lower() for code in codes}, {}
    for row in db.execute("SELECT sku FROM products"):
        if row["sku"].lower() in wanted:
            same.setdefault(row["sku"].lower(), []).append(row["sku"])
    out = {}
    for code in codes:
        found = same.get(code.lower(), [])
        out[code] = code if code in found else found[0] if len(found) == 1 else None
    return out


def _link_sides(db, sides, sources):
    """Each side goes to the mirror's movement it made, the M-232/M-245 matching, shared by the
    transfers and (M-253) the entries and exits made by hand. `sides`: (number, ERP code, sign,
    units, note, first moment, last moment, moment, who, source). A side already linked (in a
    links row of one of `sources`) is never looked at again, nor moved. One read of the links and
    one of the movements, whatever the number of products. Returns how many were linked."""
    marks = ",".join("?" * len(sources))  # only placeholders: the sources go as parameters
    done = {
        (r["number"], r["sku"])
        for r in db.execute(
            "SELECT o.number,m.sku FROM movement_orders o JOIN movements m "  # noqa: S608
            f"ON m.id=o.movement_id WHERE o.source IN ({marks})",
            tuple(sources),
        )
    }
    sides = [s for s in sides if (s[0], s[1]) not in done]
    if not sides:
        return 0
    skus = {side[1] for side in sides}
    # Each mirror movement of those products with units still free (a link of a sale or of
    # another side, from this round or an earlier one, already took the rest):
    # [id, moment, sign, free]. created_at is UTC text: a minute more on the bound keeps the
    # text order safe, the exact window is checked on the moments themselves.
    since = min(side[5] for side in sides) - timedelta(minutes=1)
    movements = {}
    for row in db.execute(
        "SELECT m.id,m.sku,m.created_at,m.physical_delta,(SELECT coalesce(sum(CAST(o.quantity"
        " AS REAL)),0) FROM movement_orders o WHERE o.movement_id=m.id) AS done FROM "
        "movements m WHERE m.reason=? AND m.created_at>=?",
        (REASON, since.isoformat()),
    ):
        seen, delta = _when(row["created_at"]), _number(row["physical_delta"])
        if row["sku"] not in skus or not seen or not delta:
            continue
        left = abs(delta) - Decimal(str(row["done"]))
        if left > 0:
            movements.setdefault(row["sku"], []).append(
                [row["id"], seen, 1 if delta > 0 else -1, left]
            )
    for sku in movements:
        movements[sku].sort(key=lambda m: (m[1], m[0]))
    linked = 0
    for label, sku, sign, units, note, first, last, moment, who, source in sorted(
        sides, key=lambda s: (s[7], s[0])
    ):
        if (label, sku) in done:
            continue
        free = [
            m for m in movements.get(sku, []) if m[2] == sign and m[3] > 0 and first <= m[1] <= last
        ]
        # The same size first; without it the first larger, taking only the side's units.
        chosen = next((m for m in free if m[3] == units), None)
        if chosen is None:
            chosen = next((m for m in free if m[3] > units), None)
        if chosen is None:
            continue
        at = moment.isoformat(timespec="seconds")
        db.execute(
            "INSERT INTO movement_orders(movement_id,number,quantity,source,shipped_at,note,who) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(movement_id,number) DO NOTHING",
            (chosen[0], label, str(units), source, at, note, who),
        )
        chosen[3] -= units
        done.add((label, sku))
        linked += 1
    return linked


def _busy(error):
    name = getattr(error, "sqlite_errorname", "") or ""
    return name.startswith("SQLITE_BUSY") or "locked" in str(error)


def _link(erp, sides, ready, sources, wait):
    """M-298: with the lock. Both rounds call this every time, most with nothing new: the matching
    is read first in a reading transaction and only a link to make turns it into a writing one
    (nothing written otherwise). Should another writer have written in between, the matching is
    done once more in a writing transaction. `ready(db)` turns the sides read into _link_sides'
    ones."""
    with erp.connection() as db:
        db.executescript(SCHEMA)
        _changes_schema(db)
        _columns(db)  # writes only a column the table still lacks
    if not sides:
        return {"links": 0}
    with stock_lock(erp, wait), erp.connection() as db:
        for begin in ("BEGIN", "BEGIN IMMEDIATE"):
            db.execute(begin)
            try:
                linked = _link_sides(db, ready(db), sources)
                db.commit()
            except sqlite3.OperationalError as error:
                db.rollback()
                if begin != "BEGIN" or not _busy(error):
                    raise
                continue
            except BaseException:
                db.rollback()
                raise
            return {"links": linked}
    return {"links": 0}  # not reached: the second try returns or raises


def _open(last, now):
    """M-298: a side whose window closed more than a minute ago can no longer get a movement (new
    movements are written now); the balance round leaves it to the full round."""
    return last >= now - timedelta(minutes=1)


def transfers(erp, reader=read_local, now=None, *, wait=LOCK_WAIT, open_only=False):
    """Each side of a recent transfer gets the mirror's movement it made (see TRANSFERS_SQL).
    M-245: no read per product; the transfers, the products and the movements are read once.
    M-298: `open_only` for the balance round (see _open)."""
    now = now or datetime.fromisoformat(erp.now())
    sides = _sides(reader(TRANSFERS_SQL), now)
    if open_only:
        sides = [side for side in sides if _open(side[5] + LATE, now)]

    def ready(db):
        codes = _erp_skus(db, {side[1] for side in sides})
        return [
            (
                number,
                codes[code],
                sign,
                units,
                note,
                moment - EARLY,
                moment + LATE,
                moment,
                None,
                TRANSFER,
            )
            for number, code, sign, units, note, moment in sides
            if codes[code]
        ]

    return _link(erp, sides, ready, (TRANSFER,), wait)


# M-253 (02/12/2026): Estoque › painel de estoque › Entrada (estoque_entradas, "Entrada DaVinci
# #3") and Saída (estoque_saidas, M-252, "Saída DaVinci #7") are one posting each, made by a
# person. The mirror sees each only as a change of balance ("Ajuste automático"). After the
# transfers (the same matching, M-245) and before the sales take their units (attribute), each one
# launched ("ok") in the last 24 hours goes, once, to one free movement of its product the same
# way (an entry to an entry, an exit to an exit), seen from 2 minutes before its try to 30 after it
# was launched: one with exactly its units; without it, the first with more, taking only its
# units. It is written as "E3" or "S7" (never a sale's number), source 'entrada' or 'saida', with
# who launched it, the note and the moment it was launched. The product is the one the mirror
# moves for its Bling id (apply_stock); a code alone only when that id is not in the catalog.
_ENTRIES_PART = (
    "SELECT 'entrada' AS tipo, e.numero::text AS numero,"
    " e.sku AS sku, e.bling_product_id::text AS bling_id, e.quantidade::text AS quantidade,"
    " e.observacao AS observacao, e.criado_por_nome AS quem, e.tentativa_at AS tentativa_at,"
    " e.lancada_at AS lancada_at FROM davinci.estoque_entradas e"
    " WHERE e.status = 'ok' AND e.lancada_at >= now() - interval '24 hours'"
)
_EXITS_PART = (
    "SELECT 'saida', s.numero::text, s.sku, s.bling_product_id::text,"
    " s.quantidade::text, s.observacao, s.criado_por_nome, s.tentativa_at, s.lancada_at"
    " FROM davinci.estoque_saidas s"
    " WHERE s.status = 'ok' AND s.lancada_at >= now() - interval '24 hours'"
)
# MANUALS_SQL and ENTRIES_SQL are built only from the fixed parts above (no value from outside).
MANUALS_SQL = f"SELECT coalesce(json_agg(t),'[]') FROM ({_ENTRIES_PART} UNION ALL {_EXITS_PART}) t"  # noqa: S608
# The exits' table (M-252) comes with its own migration. If that migration did not run with the
# deploy, MANUALS_SQL fails on the missing table: then the entries alone are read and the sales
# are not held (there is no exit made by hand to keep from them). Any other failure of the read
# still holds the sales for the round.
ENTRIES_SQL = f"SELECT coalesce(json_agg(t),'[]') FROM ({_ENTRIES_PART}) t"  # noqa: S608
EXITS_MISSING_SQL = "SELECT to_regclass('davinci.estoque_saidas') IS NULL"
ENTRY, EXIT = "entrada", "saida"
MANUAL = (ENTRY, EXIT)
MANUAL_HOURS = timedelta(hours=24)


def _manual_sides(rows, now, *, after_try=False):
    """Each entry or exit made by hand still to look at, as read: dicts with the number ("E3",
    "S7"), the code and the Bling id, the sign, the units, the note, who, the window and the
    moment it was launched. Anything else in the read is left out. M-298: `after_try` (the
    balance round) opens the window at the try itself: a movement before it may be a sale."""
    out, early = [], timedelta(0) if after_try else EARLY
    for row in rows or []:
        if not isinstance(row, dict) or row.get("tipo") not in MANUAL:
            continue
        number = str(row.get("numero") or "").strip()
        units = _number(row.get("quantidade"))
        launched = _when(row["lancada_at"]) if row.get("lancada_at") else None
        tried = _when(row["tentativa_at"]) if row.get("tentativa_at") else None
        if not number.isdigit() or units is None or units <= 0 or not launched:
            continue
        if launched < now - MANUAL_HOURS:
            continue
        entry = row["tipo"] == ENTRY
        out.append(
            {
                "number": ("E" if entry else "S") + number,
                "sku": str(row.get("sku") or "").strip(),
                "bling_id": str(row.get("bling_id") or "").strip(),
                "sign": 1 if entry else -1,
                "units": units,
                "note": str(row.get("observacao") or "").strip()[:500],
                "who": str(row.get("quem") or "").strip()[:200] or None,
                "first": min(tried or launched, launched) - early,
                "last": launched + LATE,
                "moment": launched,
                "source": row["tipo"],
            }
        )
    return out


def _simple_by_bling_id(db):
    """Bling id → the ERP's simple product, as the stock mirror moves it (apply_stock)."""
    out = {}
    for row in db.execute(
        "SELECT o.sku,o.data FROM catalog_origin o JOIN products p ON p.sku=o.sku "
        "WHERE p.kind='simple'"
    ):
        try:
            data = json.loads(row["data"])
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict) and data.get("bling_product_id"):
            out[str(data["bling_product_id"])] = row["sku"]
    return out


def _manual_rows(reader):
    """MANUALS_SQL, one read. Only when it fails and the exits' table is not there (its migration
    did not run), the entries alone (ENTRIES_SQL); otherwise the failure goes up as it came."""
    try:
        return reader(MANUALS_SQL)
    except ERPError as error:
        try:
            missing = reader(EXITS_MISSING_SQL) is True
        except ERPError:
            missing = False
        if not missing:
            raise error from None
        return reader(ENTRIES_SQL)


def manuals(erp, reader=read_local, now=None, *, after_try=False, wait=LOCK_WAIT, open_only=False):
    """Each entry or exit made by hand gets the mirror's movement it made (see MANUALS_SQL).
    M-298: `after_try` and `open_only` for the balance round (see _manual_sides and _open)."""
    now = now or datetime.fromisoformat(erp.now())
    sides = _manual_sides(_manual_rows(reader), now, after_try=after_try)
    if open_only:
        sides = [side for side in sides if _open(side["last"], now)]

    def ready(db):
        by_id = _simple_by_bling_id(db)
        loose = {s["sku"] for s in sides if s["bling_id"] not in by_id and s["sku"]}
        codes = _erp_skus(db, loose) if loose else {}
        out = []
        for s in sides:
            sku = by_id.get(s["bling_id"]) or codes.get(s["sku"])
            if sku:
                out.append(
                    (
                        s["number"],
                        sku,
                        s["sign"],
                        s["units"],
                        s["note"],
                        s["first"],
                        s["last"],
                        s["moment"],
                        s["who"],
                        s["source"],
                    )
                )
        return out

    return _link(erp, sides, ready, MANUAL, wait)


def attribute(erp, reader=read_local, now=None, *, wait=LOCK_WAIT):
    """Each exit the mirror recorded gets the sales behind it, as Bling shows "V <número>".
    M-298: with the lock, in one go (never cut), after reading DaVinci."""
    shipped = []
    for row in reader(SHIPPED_SQL) or []:
        moment, lines = _when(row.get("shipped")), _lines(row.get("items"))
        # One cancelled after leaving got its units back: Bling shows no sale on that exit.
        if moment and row.get("number") and lines:
            if str(row.get("situation") or "") not in NOT_SHIPPED:
                shipped.append((str(row["number"]), moment, lines))
    since = ((now or datetime.fromisoformat(erp.now())) - timedelta(days=LINK_DAYS)).isoformat()
    paired = 0
    with stock_lock(erp, wait), erp.connection() as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        _links(db)
        done = {
            (r["number"], r["sku"]): Decimal(str(r["quantity"]))
            for r in db.execute(
                "SELECT o.number,m.sku,sum(CAST(o.quantity AS REAL)) AS quantity FROM "
                "movement_orders o JOIN movements m ON m.id=o.movement_id GROUP BY o.number,m.sku"
            )
        }
        units = {}
        for number, moment, lines in shipped:
            parts = {}
            for line in lines:
                for code, amount in _parts(db, line["sku"], Decimal(line["quantity"])).items():
                    parts[code] = parts.get(code, Decimal(0)) + amount
            for code, amount in parts.items():
                left = amount - done.get((number, code), Decimal(0))
                if left > 0:
                    units.setdefault(code, []).append([moment, number, left])
        exits = {}
        for row in db.execute(
            "SELECT m.id,m.sku,m.created_at,m.physical_delta,(SELECT coalesce(sum(CAST(o.quantity"
            " AS REAL)),0) FROM movement_orders o WHERE o.movement_id=m.id) AS done FROM movements"
            " m WHERE m.reason=? AND CAST(m.physical_delta AS REAL)<0 AND m.created_at>=? "
            "ORDER BY m.created_at,m.id",
            (REASON, since),
        ):
            seen = _when(row["created_at"])
            left = -Decimal(row["physical_delta"]) - Decimal(str(row["done"]))
            if seen and left > 0 and row["sku"] in units:
                exits.setdefault(row["sku"], []).append([row["id"], seen, left])
        for sku, pending in units.items():
            for moment, number, left in sorted(pending, key=lambda u: (u[0], u[1])):
                for exit_ in exits.get(sku, []):
                    if left <= 0 or exit_[1] > moment + LATE:
                        break
                    if exit_[2] <= 0 or exit_[1] < moment - EARLY:
                        continue
                    take = min(left, exit_[2])
                    db.execute(
                        "INSERT INTO movement_orders(movement_id,number,quantity,source,"
                        "shipped_at) VALUES (?,?,?,'envio',?) ON CONFLICT(movement_id,number) DO "
                        "UPDATE SET quantity=CAST(CAST(quantity AS REAL)+CAST(excluded.quantity AS"
                        " REAL) AS TEXT)",
                        (exit_[0], number, str(take), moment.isoformat(timespec="seconds")),
                    )
                    exit_[2] -= take
                    left -= take
                    paired += 1
        db.commit()
    return {"pairs": paired}


def reserving(db, sku):
    """The sales holding this product now (Bling's Reservado), newest first, with their units."""
    try:
        rows = db.execute(
            "SELECT o.number,i.items FROM bling_mirror_orders o JOIN bling_mirror_items i "
            "ON i.store_number=o.store_number WHERE o.situation IN ('6','21','83965')"
        ).fetchall()
    except sqlite3.OperationalError:  # the tables appear with the first mirror pass
        return []
    held = {}
    for row in rows:
        for line in json.loads(row["items"]):
            amount = _parts(db, line["sku"], Decimal(line["quantity"])).get(sku)
            if amount:
                held[row["number"]] = held.get(row["number"], Decimal(0)) + amount
    newest = sorted(held.items(), key=lambda kv: (len(kv[0]), kv[0]), reverse=True)
    return [{"number": n, "quantity": str(q)} for n, q in newest]


def _apply_stock_read(erp, found):
    rows, read_at = _stock_read(found)
    return apply_stock(erp, rows, read_at=read_at)


def run(erp, reader=read_local):
    """One pass: stock and situations, each on its own so one failing keeps the other; then the
    transfers take their movements (M-232), then the entries and exits made by hand (M-253), and
    each exit still without its sales gets them (not in a round whose transfers' or hand-made
    read failed: those sales wait for the next round)."""
    from app.erp_local import estoque_proprio, reserva_pedidos

    report = {}
    with erp.connection() as db:
        if reserva_pedidos.do_livro(db):
            # M-540: the reserved is the orders' book's; Bling's physical is still copied.
            report["reserva"] = reserva_pedidos.ESPELHO_SO_ESTOQUE
    # 03/12/2026: with the Estoque's bridge cut nothing about balances is read (not even to be
    # refused): only the orders' situations are copied, and the round ends there.
    cut = estoque_proprio.cut()
    for name, sql, apply in (
        ("estoque", STOCK_SQL, _apply_stock_read),
        ("situacoes", ORDERS_SQL, apply_orders),
    ):
        if cut and name == "estoque":
            report[name] = {"state": "cut"}
            continue
        try:
            report[name] = apply(erp, reader(sql))
        except ERPError as error:
            report[name] = {"state": error.code}
    if cut:
        return report
    try:
        report["transferencias"] = transfers(erp, reader)
    except ERPError as error:
        # M-245 item 2: the sales never take a transfer's units. Without the transfers this
        # round the sales wait for the next one (they are looked at again for 30 days); a sale
        # linked now would keep the transfer's exit for good.
        report["transferencias"] = {"state": error.code}
        report["pedidos"] = {"state": "transferencias"}
        return report
    try:
        report["manuais"] = manuals(erp, reader)
    except ERPError as error:
        # M-253, as M-245 item 2: the sales never take the units of an entry or exit made by
        # hand. Without them this round, the sales wait for the next one.
        report["manuais"] = {"state": error.code}
        report["pedidos"] = {"state": "manuais"}
        return report
    try:
        report["pedidos"] = attribute(erp, reader)
    except ERPError as error:
        report["pedidos"] = {"state": error.code}
    return report


# M-298 (02/12/2026): the balance round. Every 2 seconds (service_loop.stock_loop, its own loop
# and its own connection to DaVinci) the products whose updated_at moved since the last round that
# finished (the database's own time when it began, a minute back: a change written in a slower
# transaction still comes; at the start, all) are read as STOCK_SQL reads them and copied by
# apply_stock, then the transfers and the entries and exits made by hand take their movements
# (these two every round, even with no balance new: the "ok" may come after the balance). The
# sales stay with the full round. It only copies: nothing is sent to Bling or to DaVinci.
SINCE_MARGIN = timedelta(seconds=60)
ROUND_WAIT = 10.0
CHANGED_MARK = "/* rodada de saldo */"


def changed_sql(since=None):
    """STOCK_SQL's rows changed since `since` (an aware datetime of the database; None: all), with
    the database's time. Only that datetime, written by us, goes into the text."""
    where = ""
    if since is not None:
        if not isinstance(since, datetime) or since.tzinfo is None:
            raise ERPError("stock_round_since", "Hora da rodada de saldo inválida.")
        where = f" AND updated_at >= '{since.isoformat()}'::timestamptz"
    # Only the constant above and our own datetime go into the text. "lido_em" orders this read
    # with the full round's (_read_before), "agora" is where the next one starts from.
    return (
        f"{CHANGED_MARK} SELECT json_build_object('agora', now(),"  # noqa: S608
        " 'lido_em', statement_timestamp(), 'linhas',"
        " (SELECT coalesce(json_agg(t),'[]') FROM (SELECT bling_product_id::text AS id,"
        " stock::text AS available, reserved_stock::text AS reserved,"
        " updated_at::text AS updated_at FROM davinci.products"
        f" WHERE bling_product_id IS NOT NULL{where}) t))"
    )


def stock_round(erp, reader, state, *, wait=ROUND_WAIT):
    """One balance round (see SINCE_MARGIN). `state` keeps "since" between rounds; it moves only
    when the balances read were all looked at. A failure goes up (the loop notes it and tries
    again); a product refused stays for the full round."""
    with erp.connection() as db:
        if stock_stopped(db):
            return {"state": "stopped"}
    found = reader(changed_sql(state.get("since")))
    moment = _when(found.get("agora")) if isinstance(found, dict) else None
    rows = found.get("linhas") if isinstance(found, dict) else None
    read_at = _read_moment(found.get("lido_em")) if isinstance(found, dict) else None
    if moment is None or read_at is None or not isinstance(rows, list):
        raise ERPError("source_unavailable", "Leitura do saldo sem a hora do banco.", 502)
    report = {"lidos": len(rows)}
    if rows:
        report["estoque"] = apply_stock(erp, rows, read_at=read_at, wait=wait)
        if report["estoque"].get("state") == "stopped":
            return report
    state["since"] = moment - SINCE_MARGIN
    for name, step in (
        ("transferencias", lambda: transfers(erp, reader, wait=wait, open_only=True)),
        ("manuais", lambda: manuals(erp, reader, after_try=True, wait=wait, open_only=True)),
    ):
        try:
            report[name] = step()
        except ERPError as error:
            report[name] = {"state": error.code}
    return report


def _error_types(error, limit=3):
    """M-540 (06/12/2026): the failed read's error types, outermost first, without repeats
    ("OperationalError/QueryCanceledError": SQLAlchemy keeps the driver's in `orig`, asyncpg's
    own goes in __cause__), so network, permission and time can be told apart; the CancelledError
    under a time-out is left out. Only the types, never the text: it may carry data or a
    password."""
    import asyncio

    names, seen = [], set()
    while isinstance(error, BaseException) and id(error) not in seen and len(names) < limit:
        seen.add(id(error))
        name = type(error).__name__
        if not isinstance(error, asyncio.CancelledError) and name not in names:
            names.append(name)
        orig = getattr(error, "orig", None)
        error = orig if isinstance(orig, BaseException) else error.__cause__
    return "/".join(names)


class OwnReader:
    """The balance round's own connection to DaVinci's copy, read only: one engine kept between
    rounds on its own event loop, never the one the full round uses. A read that does not answer
    in `timeout` seconds (or fails) is an ERPError and the connection is made again."""

    def __init__(self, timeout=3.0, nome="erp-rodada-de-saldo"):
        self.timeout = timeout
        # M-540: the name DaVinci's Postgres shows for the connection (pg_stat_activity): the
        # reservation round has its own ("erp-reserva-pedidos").
        self.nome = nome
        self.loop = None
        self.engine = None

    def __call__(self, sql):
        import asyncio

        if self.loop is None:
            self.loop = asyncio.new_event_loop()
        try:
            value = self.loop.run_until_complete(asyncio.wait_for(self._read(sql), self.timeout))
        except Exception as error:  # noqa: BLE001 - any failure is the same "try again"
            self.reset()
            raise ERPError(
                "source_unavailable",
                f"Não foi possível ler o espelho do Bling ({_error_types(error)}).",
                502,
            ) from None
        return json.loads(value) if isinstance(value, str) else value

    async def _read(self, sql):
        if self.engine is None:
            from sqlalchemy.ext.asyncio import create_async_engine

            from app.config import get_settings

            self.engine = create_async_engine(
                get_settings().database_url,
                pool_size=1,
                max_overflow=0,
                pool_pre_ping=True,
                connect_args={
                    "timeout": self.timeout,
                    "command_timeout": self.timeout,
                    "server_settings": {"application_name": self.nome},
                },
            )
        async with self.engine.connect() as connection:
            await connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            await connection.exec_driver_sql(
                f"SET LOCAL statement_timeout = '{int(self.timeout * 1000)}ms'"
            )
            value = (await connection.exec_driver_sql(sql)).scalar_one()
            await connection.rollback()
            return value

    def reset(self):
        import asyncio

        engine, self.engine = self.engine, None
        if engine is not None and self.loop is not None:
            try:
                self.loop.run_until_complete(asyncio.wait_for(engine.dispose(), 1))
            except Exception:  # noqa: BLE001, S110 - a dead connection is only dropped
                pass


# M-298 item 4: GET /api/erp-local/stock-changes (api.py). Read only, from the ERP's own base.
def _mark(text_value):
    value = str(text_value or "").strip()
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 18 else None


def changes(erp, db, desde=""):
    """{marca, itens:[{sku, balances, bling}]} of what changed after `desde`, in one read (the
    caller's transaction): balances as the page's state counts them (core.balances), bling as
    /stock-movements shows it. Each kit with a part among them comes too. Without `desde`, only the
    mark. A mark that is not one, ahead of the log or older than it (or more than MAX_CHANGED
    products since): {recarregar: true}."""
    from app.erp_local.deposits import snapshot as depot_snapshot

    top = db.execute("SELECT seq FROM sqlite_sequence WHERE name='stock_changes'").fetchone()
    floor = db.execute("SELECT seq FROM stock_changes_floor WHERE id=1").fetchone()
    if not top or not floor:
        raise ERPError("stock_changes_unavailable", "Mudanças de saldo indisponíveis.", 503)
    marca = int(top[0])
    if not str(desde or "").strip():
        return {"marca": marca, "itens": []}
    since = _mark(desde)
    if since is None or since > marca or since < int(floor[0]):
        return {"recarregar": True}
    changed = [
        r[0]
        for r in db.execute(
            "SELECT DISTINCT sku FROM stock_changes WHERE seq>? AND seq<=? LIMIT ?",
            (since, marca, MAX_CHANGED + 1),
        )
    ]
    if len(changed) > MAX_CHANGED:
        return {"recarregar": True}
    direct = set(changed)
    wanted = set(direct)
    if direct:
        for row in db.execute("SELECT sku,components FROM products WHERE kind='kit'"):
            try:
                parts = json.loads(row["components"] or "[]")
            except (TypeError, ValueError):
                continue
            if any(isinstance(p, dict) and p.get("sku") in direct for p in parts):
                wanted.add(row["sku"])
    from app.erp_local import estoque_proprio

    items = []
    # With the Estoque's bridge cut the copied balance is not the product's any more (api.py,
    # /stock-movements): none is sent, the screen keeps the ERP's.
    copied = (lambda _sku: None) if estoque_proprio.cut() else (lambda sku: stock_of(db, sku))
    if wanted:
        from app.erp_local import armazem

        # Com a base sem o armazém no código, a tela conhece um produto por armazém (dg019.sp): a
        # mudança do produto vai para cada armazém dele, com o saldo daquele armazém (como o
        # retrato da tela, core.snapshot).
        deposits, dos_armazens = depot_snapshot(db), {}
        if armazem.nova(db):
            dos_armazens = {d["id"]: d for d in deposits if armazem.e_armazem(d["id"])}
            deposits = [d for d in deposits if d["id"] not in dos_armazens]
        codes = sorted(wanted)
        for start in range(0, len(codes), 400):
            chunk = codes[start : start + 400]
            marks = ",".join("?" * len(chunk))
            for row in db.execute(
                f"SELECT * FROM products WHERE sku IN ({marks}) ORDER BY sku",  # noqa: S608
                tuple(chunk),
            ):
                product = dict(row)
                product["components"] = json.loads(product["components"] or "[]")
                origin = erp.origin(db, product["sku"])
                saldos = erp.balances(db, product, deposits, origin)
                do = armazem.do_produto(db, product["sku"]) if dos_armazens else {}
                # M-1023: a mala, o eletro e o z com armazéns continuam com o geral (o z2845).
                if not do or armazem.fica_no_geral(db, product["sku"]):
                    items.append(
                        {"sku": product["sku"], "balances": saldos, "bling": copied(product["sku"])}
                    )
                if not do:
                    continue
                for depot, info in do.items():
                    codigo = armazem.codigo_de(product["sku"], depot)
                    saldo = erp.balances(db, product, [dos_armazens[depot]], info["origem"] or {})
                    items.append(
                        {
                            "sku": codigo,
                            "balances": armazem.saldos_na_face(saldos, saldo[0]),
                            "bling": copied(codigo),
                        }
                    )
        items.sort(key=lambda item: item["sku"])
    return {"marca": marca, "itens": items}
