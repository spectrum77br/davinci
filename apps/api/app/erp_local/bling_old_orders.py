"""Bling's orders of the last 180 days, for the sales the ERP did not read itself (30/11/2026).

The ERP reads every account straight since 09/11/2026 (100% of Bling's orders week by week; 98%
from 02/11, half in mid October, almost nothing before September). A problem with an older order
(a return, a warranty, a complaint) still needs it in Pedidos 2, and the live mirror
(bling_mirror) only knows the number and the situation of the last 30 days. DaVinci keeps Bling's
orders since 10/03/2024 (davinci.bling_orders, kept current by Bling's own notices). Once an hour
the worker reads the last 180 days of them, read only, and keeps here the order's number at the
marketplace, Bling's number and situation, the day, Bling's store, the total and the items. With
it the Pedidos 2 list:

- gives Bling's number and situation to the sales the ERP read more than 30 days ago;
- shows, as a copy, every order of these 180 days the ERP did not read. From now on nothing
  changes: each new sale is read from its account.

180 days since 14/12/2026 (M-831, the owner on 13/12: "abra uma tarefa para o sistema aparecer os
pedidos dos últimos 180 dias"): returns are going to be done inside Pedidos, and an order older than
92 days left the list (a 90-day warranty, a long repair, a slow dispute). On 13/12 the 92 days were
17,361 orders in this copy and the 180 days 32,470 (6.6 MB -> 12 MB read, about 130 MB more in the
list's memory). Before that, 92 days (3 months) since 07/12/2026 (Marco: "hoje tem os pedidos dos
últimos 12 meses ou 6; deixe só dos últimos 3 meses, excluindo os antigos dos pedidos do DaVinci"):
on that day the 6 months were 33 thousand orders in this copy and 42 thousand sales in the list.
Only this copy changes: DaVinci's own davinci.bling_orders keeps everything since 10/03/2024
(warranty, notes and reports read it there), and changing it again is changing DAYS and the SQL
(and services/pedidos_consulta.ENVIO_JANELA_DIAS, the Dia do envio's period). Before that, 6
months by the owner's choice (30/11/2026): 12 months were 67 thousand orders, 58 thousand of them
copies, and about 290 MB more in the list's memory.

No buyer comes here (no name, no address, no document): an old order is found by its number.
Orders removed in Bling ("excluido") and orders of stores that are not a marketplace (the
"Devolução/Balanço" store) stay out. Nothing is written to Bling or to DaVinci.
"""

import hashlib
import json
import re
import sqlite3
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from app.erp_local import bling_mirror
from app.erp_local.core import ERPError

SCHEMA = """
CREATE TABLE IF NOT EXISTS bling_old_orders (
 store_number TEXT PRIMARY KEY, number TEXT NOT NULL, situation TEXT NOT NULL, day TEXT NOT NULL,
 store TEXT NOT NULL, total TEXT NOT NULL, items TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bling_old_order_display (
 store_number TEXT PRIMARY KEY, items TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bling_old_orders_meta (
 id INTEGER PRIMARY KEY CHECK (id = 1), read_at TEXT NOT NULL, digest TEXT NOT NULL,
 orders INTEGER NOT NULL);
"""
DAYS = 180  # the same 180 of SQL (a constant text: nothing is ever put into it)
EVERY = timedelta(minutes=60)
SQL = (
    "SELECT coalesce(json_agg(t),'[]') FROM (SELECT DISTINCT ON (numeroloja)"  # noqa: S608 - static SQL
    " numeroloja::text AS store_number, numero::text AS number, situacao::text AS situation,"
    " data::date::text AS day, loja::text AS store, total::text AS total,"
    " (SELECT coalesce(json_agg(json_build_object('sku', i->>'codigo', 'quantity',"
    " i->>'quantidade', 'price', i->>'valor')), '[]') FROM jsonb_array_elements(CASE WHEN"
    " jsonb_typeof(itens)='array' THEN itens ELSE '[]'::jsonb END) i) AS items"
    f", {bling_mirror.DISPLAY_ITEMS_SQL} AS display_items"
    f", {bling_mirror.SEM_PRODUTO_SQL} AS sem_produto"
    " FROM davinci.bling_orders p WHERE data >= current_date - 180 AND numeroloja IS NOT NULL"
    " AND numeroloja <> '' AND numero IS NOT NULL AND situacao ~ '^[0-9]+$'"
    " ORDER BY numeroloja, numero DESC) t"
)
# What the list reads to know the table changed (the hourly reading rewrites it only then).
SIGNATURE_SQL = "SELECT digest FROM bling_old_orders_meta"
NOTE = "Pedido antigo, pela cópia do Bling: o ERP não leu esta venda na conta"
# Bling's kind of store -> the ERP's channel. The others (LojaFisica, Api, Olist) sell nowhere.
KINDS = {
    "MercadoLivre": "ml",
    "Shopee": "shopee",
    "Amazon": "amazon",
    "TikTok": "tiktok",
    "AliExpress": "aliexpress",
    "Shein": "shein",
    "IntegraCommerce": "magalu",
    "Temu": "temu",
    "Carrefour": "carrefour",
}
DIGITS = re.compile(r"\d{1,20}")
MAX_ITEMS = 200


def _decimal(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _items(raw):
    """Bling's items (code, quantity, unit price) as texts, or None when they do not read well."""
    if not isinstance(raw, list) or len(raw) > MAX_ITEMS:
        return None
    lines = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        sku = str(item.get("sku") or "").strip()
        quantity, price = _decimal(item.get("quantity")), _decimal(item.get("price"))
        if not sku or len(sku) > 120 or quantity is None or quantity <= 0:
            return None
        lines.append(
            {
                "sku": sku,
                "quantity": str(quantity),
                "price": None if price is None or price < 0 else str(price),
            }
        )
    return lines


def _order(raw):
    """One order as the table keeps it, or None when Bling's copy does not read well."""
    if not isinstance(raw, dict):
        return None
    store_number = str(raw.get("store_number") or "").strip()
    number, situation = str(raw.get("number") or ""), str(raw.get("situation") or "")
    day, store = str(raw.get("day") or ""), str(raw.get("store") or "")
    total, items = _decimal(raw.get("total")), _items(raw.get("items"))
    if not store_number or len(store_number) > 80 or items is None:
        return None
    if (
        not DIGITS.fullmatch(number)
        or not DIGITS.fullmatch(situation)
        or not DIGITS.fullmatch(store)
    ):
        return None
    try:
        date.fromisoformat(day)
    except ValueError:
        return None
    return (
        store_number,
        number,
        situation,
        day,
        store,
        "" if total is None else f"{total:.2f}",
        json.dumps(items, separators=(",", ":")),
    )


def _meta(db):
    try:
        return db.execute("SELECT read_at,digest,orders FROM bling_old_orders_meta").fetchone()
    except sqlite3.OperationalError:  # the tables appear with the first reading
        return None


def run(erp, reader=None, now=None):
    """One reading, at most once an hour: None while the last one is recent. The table is only
    rewritten when something changed (the list keeps what it built)."""
    now = now or datetime.now(UTC)
    with erp.connection() as db:
        meta = _meta(db)
    if meta and now - datetime.fromisoformat(meta[0]) < EVERY:
        return None
    if reader is None:
        from app.erp_local.bling_mirror import read_local as reader
    try:
        raw = reader(SQL)
    except ERPError as error:
        return {"state": error.code}
    if not isinstance(raw, list):
        return {"state": "source_unavailable"}
    orders, display = [], []
    for record in raw:
        order = _order(record)
        if order is None:
            continue
        orders.append(order)
        lines = record.get("display_items")
        if isinstance(lines, list) and len(lines) <= MAX_ITEMS:
            lines = bling_mirror.display_lines(lines)
            if lines:
                display.append((order[0], json.dumps(lines, separators=(",", ":"))))
                continue
        # 17/12/2026, the fake order DaVinci's bin emptied: recorded as [] (no item), as the live
        # mirror does (bling_mirror.apply_orders). Past its 30 days the sale lives here, and
        # without the empty list the list and the resumo would show the store's items again.
        if record.get("sem_produto") is True:
            display.append((order[0], "[]"))
    digest = hashlib.sha256(
        json.dumps([sorted(orders), sorted(display)], separators=(",", ":")).encode()
    ).hexdigest()
    changed = not meta or meta[1] != digest
    with erp.connection() as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        if changed:
            db.execute("DELETE FROM bling_old_orders")
            db.executemany("INSERT INTO bling_old_orders VALUES (?,?,?,?,?,?,?)", orders)
            db.execute("DELETE FROM bling_old_order_display")
            db.executemany("INSERT INTO bling_old_order_display VALUES (?,?)", display)
        db.execute(
            "INSERT INTO bling_old_orders_meta VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "read_at=excluded.read_at,digest=excluded.digest,orders=excluded.orders",
            (now.replace(microsecond=0).isoformat(), digest, len(orders)),
        )
        db.commit()
    return {"orders": len(orders), "unreadable": len(raw) - len(orders), "changed": changed}


def all_orders(db):
    """Order headers and raw lines, with warehouse display lines appended when available."""
    try:
        orders = {
            r[0]: (r[1], r[2], r[3], r[4], r[5], r[6])
            for r in db.execute(
                "SELECT store_number,number,situation,day,store,total,items FROM bling_old_orders"
            )
        }
    except sqlite3.OperationalError:  # the tables appear with the first reading
        return {}
    try:
        for number, lines in db.execute("SELECT store_number,items FROM bling_old_order_display"):
            if number in orders:
                orders[number] += (lines,)
    except sqlite3.OperationalError:  # an existing database before its first new hourly reading
        pass
    return orders


def one(db, store_number):
    try:
        row = db.execute(
            "SELECT number,situation,day,store,total,items FROM bling_old_orders "
            "WHERE store_number=?",
            (str(store_number),),
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    if row is None:
        return None
    try:
        display = db.execute(
            "SELECT items FROM bling_old_order_display WHERE store_number=?", (str(store_number),)
        ).fetchone()
    except sqlite3.OperationalError:
        display = None
    return tuple(row) + ((display[0],) if display else ())


def link(db, store_number):
    """Bling's number and situation of an older sale, as bling_mirror.orders gives the newer."""
    order = one(db, store_number)
    return {"number": order[0], "situation": order[1]} if order else {}


def accounts(db, names, stores):
    """Bling's store code -> (channel, the account's key, its name). The account the ERP reads
    (the store linked to that code in DaVinci) when there is one: the old order stays with the
    account's sales, team and filter. Otherwise the code itself, with Bling's name and kind of
    store; a store that is not a marketplace is left out."""
    by_account = {}
    for channel, store in names:
        by_account.setdefault(store, channel)
    found = {}
    for store in stores:
        code, key = str(store.get("bling_store_id") or ""), str(store.get("integration_id") or "")
        if code and key in by_account:
            found[code] = (by_account[key], key, names[(by_account[key], key)])
    try:
        kinds = [json.loads(r[0]) for r in db.execute("SELECT data FROM bling_channel_copy")]
    except sqlite3.OperationalError:
        kinds = []
    for kind in kinds:
        code, channel = str(kind.get("id") or ""), KINDS.get(str(kind.get("tipo") or ""))
        if code and channel and code not in found:
            found[code] = (channel, code, str(kind.get("descricao") or "").strip() or code)
    return found


def moment(day):
    """Bling's day is Brasília's: noon there keeps it the same day wherever it is shown."""
    return f"{day}T12:00:00-03:00"
