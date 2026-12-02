"""While Bling owns the stores, the ERP shows what Bling has now: stock and order situations.

Every round the worker reads DaVinci's copy of Bling (kept current by Bling's own notices) and
sets the ERP to it: the physical balance of each simple product in the source depot, Bling's
reservation beside it, and the number and situation Bling gives each store sale. Nothing is
written to Bling. As soon as any store is switched to the ERP, the stock mirror stops, so it
never overwrites stock the ERP owns.
"""

import json
import sqlite3
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from app.erp_local.core import ERPError, number, text

SCHEMA = """
CREATE TABLE IF NOT EXISTS bling_mirror_stock (
 sku TEXT PRIMARY KEY, available TEXT NOT NULL, reserved TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bling_mirror_orders (
 store_number TEXT PRIMARY KEY, number TEXT NOT NULL, situation TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bling_mirror_items (store_number TEXT PRIMARY KEY, items TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS movement_orders (
 movement_id INTEGER NOT NULL, number TEXT NOT NULL, quantity TEXT NOT NULL, source TEXT NOT NULL,
 shipped_at TEXT, note TEXT, who TEXT, PRIMARY KEY (movement_id, number));
"""
STOCK_SQL = (
    "SELECT coalesce(json_agg(t),'[]') FROM (SELECT bling_product_id::text AS id,"
    " stock::text AS available, reserved_stock::text AS reserved, updated_at::text AS updated_at"
    " FROM davinci.products WHERE bling_product_id IS NOT NULL) t"
)
ORDERS_SQL = (
    "SELECT coalesce(json_agg(t),'[]') FROM (SELECT DISTINCT ON (numeroloja)"
    " numeroloja::text AS store_number, numero::text AS number, situacao::text AS situation,"
    " (SELECT coalesce(json_agg(json_build_object('sku', i->>'codigo', 'quantity',"
    " i->>'quantidade')), '[]') FROM jsonb_array_elements(CASE WHEN jsonb_typeof(itens)='array'"
    " THEN itens ELSE '[]'::jsonb END) i) AS items"
    " FROM davinci.bling_orders WHERE data >= current_date - 30 AND numeroloja IS NOT NULL"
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


def apply_stock(erp, rows):
    """Physical = Bling's available + reserved; the reservation is kept beside it for the screen."""
    report = {"changed": 0, "same": 0, "skipped": 0, "refused": 0}
    with erp.connection() as db:
        db.executescript(SCHEMA)
        if switched(db):
            return {"state": "stopped", "reason": "conta já trocada para o ERP"}
        origin = {}
        for row in db.execute(
            "SELECT o.sku,o.data FROM catalog_origin o JOIN products p ON p.sku=o.sku "
            "WHERE p.kind='simple'"
        ):
            data = json.loads(row["data"])
            if data.get("bling_product_id"):
                origin[str(data["bling_product_id"])] = (row["sku"], data)
    for row in rows:
        sku, data = origin.get(str(row.get("id")), (None, None))
        available, reserved = _number(row.get("available")), _number(row.get("reserved"))
        if not sku or available is None or reserved is None:
            report["skipped"] += 1
            continue
        physical = available + reserved
        with erp.connection() as db:
            if data.get("stock_state") != "known":
                # Bling's balance is the opening this product was waiting for.
                data = {**data, "stock_state": "known", "stock_basis": "bling_mirror"}
                db.execute("UPDATE catalog_origin SET data=? WHERE sku=?", (json.dumps(data), sku))
            current = erp.balance(db, sku, DEPOT)
            db.execute(
                "INSERT OR REPLACE INTO bling_mirror_stock VALUES (?,?,?,?)",
                (sku, str(available), str(reserved), str(row.get("updated_at") or "")),
            )
        if current == (physical, reserved):
            report["same"] += 1
            continue
        stamp = str(row.get("updated_at") or "")[:26]
        try:
            erp.command(
                f"mirror-v2:{sku[:60]}:{physical}:{reserved}:{stamp}",
                "stock.mirror",
                {"sku": sku, "physical": str(physical), "reserved": str(reserved)},
                actor="espelho do Bling",
            )
        except ERPError:
            report["refused"] += 1
            continue
        report["changed"] += 1
    return report


def apply_command(erp, db, key, p):
    """Set physical and reserved to Bling's, as one recorded movement in the source depot."""
    if not isinstance(p, dict) or set(p) != {"sku", "physical", "reserved"}:
        raise ERPError("mirror_fields", "Informe produto, físico e reservado.")
    if switched(db):
        raise ERPError("mirror_stopped", "Há conta trocada para o ERP; o espelho parou.", 409)
    sku = text(p["sku"], "SKU")
    physical, reserved = number(p["physical"], zero=True), number(p["reserved"], zero=True)
    old_physical, old_reserved = erp.balance(db, sku, DEPOT)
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


def transfers(erp, reader=read_local, now=None):
    """Each side of a recent transfer gets the mirror's movement it made (see TRANSFERS_SQL).
    M-245: no read per product; the transfers, the products and the movements are read once."""
    now = now or datetime.fromisoformat(erp.now())
    sides = _sides(reader(TRANSFERS_SQL), now)
    with erp.connection() as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        _columns(db)
        if not sides:
            db.commit()
            return {"links": 0}
        codes = _erp_skus(db, {side[1] for side in sides})
        ready = [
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
        linked = _link_sides(db, ready, (TRANSFER,)) if ready else 0
        db.commit()
    return {"links": linked}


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


def _manual_sides(rows, now):
    """Each entry or exit made by hand still to look at, as read: dicts with the number ("E3",
    "S7"), the code and the Bling id, the sign, the units, the note, who, the window and the
    moment it was launched. Anything else in the read is left out."""
    out = []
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
                "first": min(tried or launched, launched) - EARLY,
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


def manuals(erp, reader=read_local, now=None):
    """Each entry or exit made by hand gets the mirror's movement it made (see MANUALS_SQL)."""
    now = now or datetime.fromisoformat(erp.now())
    sides = _manual_sides(_manual_rows(reader), now)
    with erp.connection() as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        _columns(db)
        if not sides:
            db.commit()
            return {"links": 0}
        by_id = _simple_by_bling_id(db)
        loose = {s["sku"] for s in sides if s["bling_id"] not in by_id and s["sku"]}
        codes = _erp_skus(db, loose) if loose else {}
        ready = []
        for s in sides:
            sku = by_id.get(s["bling_id"]) or codes.get(s["sku"])
            if sku:
                ready.append(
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
        linked = _link_sides(db, ready, MANUAL) if ready else 0
        db.commit()
    return {"links": linked}


def attribute(erp, reader=read_local, now=None):
    """Each exit the mirror recorded gets the sales behind it, as Bling shows "V <número>"."""
    shipped = []
    for row in reader(SHIPPED_SQL) or []:
        moment, lines = _when(row.get("shipped")), _lines(row.get("items"))
        # One cancelled after leaving got its units back: Bling shows no sale on that exit.
        if moment and row.get("number") and lines:
            if str(row.get("situation") or "") not in NOT_SHIPPED:
                shipped.append((str(row["number"]), moment, lines))
    since = ((now or datetime.fromisoformat(erp.now())) - timedelta(days=LINK_DAYS)).isoformat()
    paired = 0
    with erp.connection() as db:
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


def run(erp, reader=read_local):
    """One pass: stock and situations, each on its own so one failing keeps the other; then the
    transfers take their movements (M-232), then the entries and exits made by hand (M-253), and
    each exit still without its sales gets them (not in a round whose transfers' or hand-made
    read failed: those sales wait for the next round)."""
    report = {}
    for name, sql, apply in (
        ("estoque", STOCK_SQL, apply_stock),
        ("situacoes", ORDERS_SQL, apply_orders),
    ):
        try:
            report[name] = apply(erp, reader(sql))
        except ERPError as error:
            report[name] = {"state": error.code}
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
