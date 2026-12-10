"""Estoque › Movimentação (M-253, 02/12/2026): what DaVinci's /api/estoque/movimentacao* read from
the ERP, read only. DaVinci's server asks the ERP service over the internal network (it never opens
this base); the person's screen never calls these routes.

Each product's entries and exits are the ERP's physical postings (physical_delta above or below
zero, without the sign), on Brasília's days of their created_at. Left out: the reservation-only
ones (physical 0) and the opening ("saldo e reserva de abertura", 05/11/2026). The list and the
detail read the same postings, so a product's detail always adds up to its line in the list.
"""

import json
import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from app.erp_local.core import ERPError

BRASILIA = ZoneInfo("America/Sao_Paulo")
OPENING = "saldo e reserva de abertura"
SALE = "envio"  # a sale's link to the exit it made (bling_mirror.attribute)
# 07/12/2026: an order whose stock was returned (baixa_pedidos, "Estornar estoque"). DaVinci's
# detail explains only the sources it knows, so the entry goes out as one made by hand, with the
# order in the note; the link itself keeps "estorno". The same for the entry an exchange order makes
# (an item with a negative quantity): it is the order's "envio" link on a posting that goes up.
RETURN = "estorno"
PERIOD = ("periodo", "Período inválido.", 422)
# created_at is UTC text (erp.now()): a day more on each bound keeps the text order safe, the
# exact window is checked on the moments themselves.
MARGIN = timedelta(days=1)


def _day(value):
    value = str(value or "").strip()
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def window(de, ate):
    """From 00:00 of `de` to 24:00 of `ate`, in Brasília, as UTC moments [start, end)."""
    first, last = _day(de), _day(ate)
    if first is None or last is None or first > last:
        raise ERPError(*PERIOD)
    start = datetime.combine(first, time.min, BRASILIA).astimezone(UTC)
    end = datetime.combine(last + timedelta(days=1), time.min, BRASILIA).astimezone(UTC)
    return start, end


def _when(value):
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment.astimezone(UTC) if moment.tzinfo else None


def _delta(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() and number else None


def _postings(db, start, end, sku=None):
    """(id, sku, physical change, moment) of each physical posting in [start, end)."""
    sql = (
        "SELECT id,sku,physical_delta,created_at FROM r_movements WHERE reason<>? "
        "AND created_at>=? AND created_at<?"
    )
    args = [OPENING, (start - MARGIN).isoformat(), (end + MARGIN).isoformat()]
    if sku is not None:
        sql += " AND sku=?"
        args.append(sku)
    for row in db.execute(sql + " ORDER BY id", args):
        moment, delta = _when(row["created_at"]), _delta(row["physical_delta"])
        if moment is not None and delta is not None and start <= moment < end:
            yield row["id"], row["sku"], delta, moment


def summary(db, de, ate):
    """Every product without "+" with what the Produtos list shows of it (name, kind, category,
    situation) and its entries and exits in the period. One read of the products and one of the
    postings, whatever the number of products."""
    start, end = window(de, ate)
    products = {}
    for row in db.execute(
        "SELECT p.sku, p.name, p.kind, d.data AS details, c.name AS category FROM r_products p "
        "LEFT JOIN r_product_details d ON d.sku=p.sku "
        "LEFT JOIN r_own_product_categories pc ON pc.sku=p.sku "
        "LEFT JOIN own_categories c ON c.id=pc.category_id WHERE instr(p.sku,'+')=0"
    ):
        try:
            details = json.loads(row["details"]) if row["details"] else {}
        except ValueError:
            details = {}
        status = details.get("status") if isinstance(details, dict) else None
        products[row["sku"]] = {
            "sku": row["sku"],
            "nome": row["name"],
            "tipo": row["kind"],
            "categoria": row["category"] or None,
            # As the Produtos list and its Excel write it.
            "situacao": "Inativo" if status == "inactive" else "Ativo",
            "entrada": Decimal(0),
            "saida": Decimal(0),
        }
    for _id, sku, delta, _moment in _postings(db, start, end):
        product = products.get(sku)
        if product is not None:
            product["entrada" if delta > 0 else "saida"] += abs(delta)
    for product in products.values():
        product["entrada"], product["saida"] = str(product["entrada"]), str(product["saida"])
    return {"de": de, "ate": ate, "produtos": list(products.values())}


def shipped_orders(db, de, ate):
    """M-380 (03/12/2026): every product's orders among its exits in the period, the same ones
    the detail shows as "pedido" (links of source 'envio' with a number; a kit's order on each of
    its parts, as the mirror links them), each once, oldest posting first. Each order comes with
    the Brasília day(s) of its exit postings' created_at (what puts the units in that day's
    exits), never the order's shipped_at. Exits by hand, transfers and the rest are left out. One
    read of the postings and one of the links, whatever the number of products."""
    start, end = window(de, ate)
    exits = {
        movement_id: (sku, moment.astimezone(BRASILIA).date().isoformat())
        for movement_id, sku, delta, moment in _postings(db, start, end)
        if delta < 0
    }
    orders = {}
    if exits:
        try:
            links = db.execute(
                "SELECT o.movement_id,o.number FROM movement_orders o JOIN r_movements m "
                "ON m.id=o.movement_id WHERE o.source=? AND m.created_at>=? AND m.created_at<? "
                "ORDER BY m.id,o.rowid",
                (SALE, (start - MARGIN).isoformat(), (end + MARGIN).isoformat()),
            ).fetchall()
        except sqlite3.OperationalError:  # the links table appears with the mirror's first round
            links = []
        for link in links:
            found = exits.get(link["movement_id"])
            number = str(link["number"] or "")
            if found is None or not number:
                continue
            sku, day = found
            days = orders.setdefault(sku, {}).setdefault(number, [])
            if day not in days:
                days.append(day)
    return {
        "de": de,
        "ate": ate,
        "produtos": [
            {
                "sku": sku,
                "pedidos": [{"numero": n, "dias": sorted(days)} for n, days in numbers.items()],
            }
            for sku, numbers in orders.items()
        ],
    }


def code(db, sku):
    """The product as the ERP keeps it: the same code, or the only one that differs just in case
    (DaVinci may write zabs-07.cd for the catalog's zABS-07.cd). (code, kind) or None."""
    sku = str(sku or "").strip()
    if not sku:
        return None
    row = db.execute("SELECT sku,kind FROM r_products WHERE sku=?", (sku,)).fetchone()
    if row:
        return row["sku"], row["kind"]
    rows = db.execute(
        "SELECT sku,kind FROM r_products WHERE lower(sku)=lower(?)", (sku,)
    ).fetchall()
    return (rows[0]["sku"], rows[0]["kind"]) if len(rows) == 1 else None


def postings(db, sku, de, ate):
    """One product's physical postings in the period, oldest first, each with what explains it:
    the sales (source 'envio'), a transfer's side ('transferencia', "T12") and an entry or exit
    made by hand ('entrada'/'saida', "E3"/"S7", with who launched it)."""
    start, end = window(de, ate)
    found = code(db, sku)
    if found is None:
        return {"sku": None, "tipo": None, "lancamentos": []}
    erp_sku, kind = found
    rows = list(_postings(db, start, end, erp_sku))
    signs = {movement_id: delta for movement_id, _sku, delta, _moment in rows}
    links = {}
    if rows:
        try:
            for link in db.execute(
                "SELECT o.* FROM movement_orders o JOIN r_movements m ON m.id=o.movement_id "
                "WHERE m.sku=? AND m.created_at>=? AND m.created_at<? ORDER BY o.rowid",
                (erp_sku, (start - MARGIN).isoformat(), (end + MARGIN).isoformat()),
            ):
                link = dict(link)
                source, note = link["source"], link.get("note")
                up = signs.get(link["movement_id"], 0) > 0
                if source == RETURN or (source == SALE and up):
                    what = "Estorno do" if source == RETURN else "Entrada pelo"
                    source = "entrada" if up else "saida"
                    note = f"{what} pedido {link['number']}" + (f" ({note})" if note else "")
                links.setdefault(link["movement_id"], []).append(
                    {
                        "numero": link["number"],
                        "quantidade": link["quantity"],
                        "origem": source,
                        "hora": link.get("shipped_at"),
                        "observacao": note,
                        "quem": link.get("who"),
                    }
                )
        except sqlite3.OperationalError:  # the links table appears with the mirror's first round
            links = {}
    return {
        "sku": erp_sku,
        "tipo": kind,
        "lancamentos": [
            {
                "id": movement_id,
                "criado_em": moment.isoformat(),
                "fisico": str(delta),
                "vinculos": links.get(movement_id, []),
            }
            for movement_id, _sku, delta, moment in rows
        ],
    }
