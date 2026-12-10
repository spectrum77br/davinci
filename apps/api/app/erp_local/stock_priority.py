"""Automatic choice of the stock lot, following the rules DaVinci runs today.

Order of decision: a Flex order must leave from the Flex lot or stop for a person; an order with
several items stays in one lot when one lot covers everything; otherwise each item follows the
priority registered for its product. When nothing qualifies the order stays as it is. Commercial
item, price and quantity never change: only the physical lot of exit does.
"""

import json
import os
from collections import Counter, defaultdict
from decimal import Decimal

from app.erp_local import stock_allocation
from app.erp_local.core import ERPError, text
from app.erp_local.stock_families import SALE_LOTS, lot

SCHEMA = """
CREATE TABLE IF NOT EXISTS stock_priority_rules (
 base TEXT PRIMARY KEY, lot TEXT NOT NULL, updated_at TEXT NOT NULL);
"""
COMMANDS = {"stock.priority.rule", "order.stock_priority"}
FLEX_LOT = "sp"
REASON = "Prioridade de estoque: "


def flex_lot():
    """The lot every Flex order leaves from, or None: with DaVinci's lot per account in force, each
    order leaves from the lot recorded on it (M-373), which this copy does not have."""
    per_account = os.environ.get("FLEX_TAG_POR_CONTA", "").strip().lower() == "ativo"
    return None if per_account else FLEX_LOT


def lot_of(sku):
    """The single lot of a SKU, or None when absent or mixed (those are never moved)."""
    lots = {lot(part.strip().lower()) for part in sku.split("+") if part.strip()} - {None}
    return next(iter(lots)) if len(lots) == 1 else None


def base_of(sku):
    for part in sku.lower().split("+"):
        part = part.strip()
        found = lot(part)
        if found:
            return part[: -(len(found) + 1)]
    return None


def in_lot(sku, current, target):
    pieces = []
    for part in sku.split("+"):
        raw = part.strip()
        pieces.append(raw[: -len(current)] + target if lot(raw.lower()) == current else raw)
    return "+".join(pieces)


def _flex_demand(erp, db, excluding):
    """Units in the Flex lot already promised to Flex orders that have not moved there yet."""
    demand, leaves_from = defaultdict(Decimal), flex_lot()
    if not leaves_from:
        return demand  # Flex orders stay in the lot they already hold
    for row in db.execute("SELECT id,data FROM documents WHERE kind='order' AND status='reserved'"):
        if row["id"] == excluding:
            continue
        data = json.loads(row["data"])
        if data.get("fulfillment_mode") != "flex":
            continue
        for item in data.get("fulfillment_items", data["items"]):
            current = lot_of(item["sku"])
            if not current or current == leaves_from:
                continue
            target = in_lot(item["sku"], current, leaves_from)
            if not db.execute("SELECT 1 FROM r_products WHERE sku=?", (target,)).fetchone():
                continue
            parts = erp.requirements(db, [{"sku": target, "quantity": item["quantity"]}])
            for part, quantity in parts.items():
                demand[part] += Decimal(quantity)
    return demand


def _capacity(erp, db, sku, order, status, reserved_for_flex):
    """Units of this SKU this order could take, counting what it already holds."""
    held = order["requirements"] if status == "reserved" else {}
    needs = erp.requirements(db, [{"sku": sku, "quantity": "1"}])
    if not needs:
        return None
    values = []
    for part, quantity in needs.items():
        origin = erp.origin(db, part)
        if origin and (origin["stock_state"] != "known" or origin["catalog_state"] != "ready"):
            return None
        physical, reserved = erp.balance(db, part, order["depot"])
        free = physical - reserved + Decimal(held.get(part, "0")) - reserved_for_flex[part]
        values.append(free / Decimal(quantity))
    return min(values)


def _active_sku(erp, db, sku):
    from app.erp_local.product_details import details

    row = db.execute("SELECT 1 FROM r_products WHERE sku=?", (sku,)).fetchone()
    return bool(row) and details(db, sku)["status"] == "active"


def plan(erp, db, identifier):
    """Decide without changing anything. Returns decision, reason and the lot per item."""
    document, order = erp.document(db, identifier, "order")
    stock_allocation.guard(db, document, order)
    flex = order.get("fulfillment_mode") == "flex"
    chosen = order.get("fulfillment_items", order["items"])
    rules = {r["base"]: r["lot"] for r in db.execute("SELECT * FROM stock_priority_rules")}
    reserved = defaultdict(Decimal) if flex else _flex_demand(erp, db, identifier)
    lines = []
    for index, item in enumerate(chosen):
        sku = item["sku"]
        lines.append(
            {
                "index": index,
                "sku": sku,
                "lot": lot_of(sku),
                "base": base_of(sku),
                "quantity": Decimal(item["quantity"]),
            }
        )

    def coverage(line, target_lot):
        if not line["lot"]:
            return None
        target = (
            line["sku"]
            if target_lot == line["lot"]
            else in_lot(line["sku"], line["lot"], target_lot)
        )
        if not _active_sku(erp, db, target):
            return None
        try:
            if not stock_allocation.compatible(erp, db, line["sku"], target):
                return None
            capacity = _capacity(erp, db, target, order, document["status"], reserved)
        except ERPError:
            return None
        if capacity is None or capacity < line["quantity"]:
            return None
        return target, capacity

    def result(decision, why, targets=None):
        moves = [
            {"index": line["index"], "from": line["sku"], "to": targets[line["index"]]}
            for line in lines
            if targets and targets[line["index"]] != line["sku"]
        ]
        return {
            "id": document["id"],
            "decision": "move"
            if decision == "move" and moves
            else decision
            if not moves
            else "move",
            "reason": why,
            "moves": moves,
            "items": [
                {"index": line["index"], "sku": (targets or {}).get(line["index"], line["sku"])}
                for line in lines
            ],
            "version": order.get("version", 0),
        }

    if flex:
        leaves_from = flex_lot()
        if not leaves_from:
            return result("keep", "flex_tag_da_conta")
        targets = {}
        for line in lines:
            found = coverage(line, leaves_from)
            if not found:
                return {**result("alert", "flex_sem_estoque"), "alert": True}
            targets[line["index"]] = found[0]
        return result("move", "flex", targets)

    sale_lines = [line for line in lines if line["lot"] in SALE_LOTS]
    if len(sale_lines) >= 2 and len(sale_lines) == len(lines):
        votes = Counter(rules[line["base"]] for line in lines if line["base"] in rules)
        present = {line["lot"] for line in lines}
        options = {}
        for candidate in sorted(present | set(votes)):
            found = [coverage(line, candidate) for line in lines]
            if all(found):
                options[candidate] = {
                    "targets": {line["index"]: f[0] for line, f in zip(lines, found, strict=True)},
                    "total": sum((f[1] for f in found), Decimal(0)),
                    "swaps": sum(
                        1 for line, f in zip(lines, found, strict=True) if f[0] != line["sku"]
                    ),
                }
        current = next(iter(present)) if len(present) == 1 else None

        def best(names):
            if current in names:
                return current
            return max(sorted(names), key=lambda n: (options[n]["total"], -options[n]["swaps"]))

        for count in sorted(set(votes.values()), reverse=True):
            names = [n for n, v in votes.items() if v == count and n in options]
            if names:
                pick = best(names)
                return _guarded(
                    db,
                    result("move", "estoque_unico_prioridade", options[pick]["targets"]),
                    lines,
                    coverage,
                )
        if current in options:
            return result("keep", "ja_no_lote_certo")
        if options:
            pick = best(list(options))
            return _guarded(
                db,
                result("move", "estoque_unico_mais_saldo", options[pick]["targets"]),
                lines,
                coverage,
            )

    targets = {}
    for line in lines:
        target_lot = rules.get(line["base"]) if line["base"] else None
        targets[line["index"]] = line["sku"]
        if target_lot and line["lot"] and target_lot != line["lot"]:
            found = coverage(line, target_lot)
            if found:
                targets[line["index"]] = found[0]
    return _guarded(db, result("move", "prioridade", targets), lines, coverage)


def _guarded(db, decision, lines, coverage):
    """A swap already made by this robot is not undone unless the current lot stopped covering."""
    if not decision["moves"]:
        return {**decision, "decision": "keep"}
    swapped_before = db.execute(
        "SELECT data FROM stock_allocation_history WHERE order_id=?", (decision["id"],)
    ).fetchall()
    if not any(json.loads(r[0]).get("reason", "").startswith(REASON) for r in swapped_before):
        return decision
    by_index = {line["index"]: line for line in lines}
    needed = any(
        not coverage(by_index[move["index"]], by_index[move["index"]]["lot"])
        for move in decision["moves"]
    )
    if needed:
        return decision
    return {**decision, "decision": "keep", "reason": "trava_troca_repetida", "moves": []}


def _save_rule(erp, db, p):
    if not isinstance(p, dict) or set(p) != {"base", "lot"}:
        raise ERPError("priority_fields", "Informe produto base e estoque prioritário.")
    base = text(p["base"], "produto base").lower()
    if p["lot"] in (None, ""):
        db.execute("DELETE FROM stock_priority_rules WHERE base=?", (base,))
        return {"base": base, "lot": None, "external_writes": False}
    if p["lot"] not in SALE_LOTS:
        raise ERPError("priority_lot", "Escolha um estoque de venda.")
    db.execute(
        "INSERT INTO stock_priority_rules VALUES (?,?,?) ON CONFLICT(base) DO UPDATE SET "
        "lot=excluded.lot,updated_at=excluded.updated_at",
        (base, p["lot"], erp.now()),
    )
    return {"base": base, "lot": p["lot"], "external_writes": False}


def apply(erp, db, key, kind, p):
    if kind == "stock.priority.rule":
        return _save_rule(erp, db, p)
    if not isinstance(p, dict) or set(p) != {"id"}:
        raise ERPError("priority_fields", "Informe o pedido.")
    decision = plan(erp, db, p["id"])
    if decision["decision"] == "move":
        stock_allocation.apply(
            erp,
            db,
            key,
            {
                "id": decision["id"],
                "version": decision["version"],
                "items": decision["items"],
                "reason": REASON + decision["reason"],
            },
        )
    return {
        "id": decision["id"],
        "decision": decision["decision"],
        "reason": decision["reason"],
        "moves": decision["moves"],
        "alert": bool(decision.get("alert")),
        "external_writes": False,
    }


def sweep(erp, *, new_key):
    """One round, Flex first, so a normal order never takes the last unit a Flex one needs."""
    with erp.connection() as db:
        rows = db.execute(
            "SELECT id,data FROM documents WHERE kind='order' AND status='reserved'"
        ).fetchall()
    ordered = sorted(
        rows,
        key=lambda r: (
            json.loads(r["data"]).get("fulfillment_mode") != "flex",
            json.loads(r["data"]).get("created_at", ""),
        ),
    )
    report = {"seen": len(ordered), "moved": 0, "alerts": [], "skipped": 0}
    for row in ordered:
        try:
            result = erp.command(new_key(), "order.stock_priority", {"id": row["id"]})
        except ERPError:
            report["skipped"] += 1
            continue
        report["moved"] += result["decision"] == "move"
        if result["alert"]:
            report["alerts"].append(row["id"])
    return report


def snapshot(db):
    return [dict(r) for r in db.execute("SELECT * FROM stock_priority_rules ORDER BY base")]


def map_from_rows(rows):
    """The robot's map, base → lot, from DaVinci's `priorities` copy.

    M-293 (02/12/2026): the rows are the product's own Prioridade, chosen in DaVinci's Estoque
    (produto_regras: one row per number without the lot, sku = "dg053"), as DaVinci's
    `_mapa_prioridades` reads them now. The reading is the one of the old Tabela de Preços rows
    and still accepts them (a copy taken before): a cell may list several SKUs separated by
    commas, with or without lot; bases whose rows disagree are dropped, since moving to the
    wrong lot is worse than not moving. Same keys either way, so `sync_rules` finds no change.
    """
    mapping, conflict = {}, set()
    for row in rows:
        target = str(row.get("priority") or "").strip().lower()
        if not target:
            continue
        for entry in str(row.get("sku") or "").split(","):
            head = entry.strip().lower().split("+")[0].strip()
            found = lot(head)
            base = head[: -(len(found) + 1)] if found else head
            if not base:
                continue
            if base in mapping and mapping[base] != target:
                conflict.add(base)
                continue
            mapping[base] = target
    for base in conflict:
        mapping.pop(base, None)
    return mapping


def sync_rules(erp, rows):
    """Keep the ERP's rules equal to DaVinci's product priorities (M-293: chosen in DaVinci's
    Estoque; before, the Tabela de Preços column), through the ordinary rule command. Only sale
    lots: .us and .cd are never a priority."""
    wanted = {b: t for b, t in map_from_rows(rows).items() if t in SALE_LOTS}
    with erp.connection() as db:
        current = dict(db.execute("SELECT base,lot FROM stock_priority_rules").fetchall())
    changes = {b: t for b, t in wanted.items() if current.get(b) != t}
    changes.update({b: "" for b in current if b not in wanted})
    for base, target in sorted(changes.items()):
        key = "priority-sync-v1:" + base[:60] + ":" + (target or "none") + ":" + erp.now()[:13]
        erp.command(key, "stock.priority.rule", {"base": base, "lot": target or None})
    return {"rules": len(wanted), "changed": len(changes)}


def preferred(sku, mapping, available=None, quantity=1):
    """The SKU the robot would move this item to, or the same SKU when nothing moves.

    `available` (sku → Bling's virtual balance) is the robot's guard: the target lot must cover
    the quantity, otherwise the item stays where it is. M-293 (02/12/2026): an item or kit in .us
    (used) or .cd is never moved by the priority, as in DaVinci (a used a017.us is not the new
    a017.sp).
    """
    current = lot_of(sku)
    base = base_of(sku)
    target = mapping.get(base or "")
    if (
        not current
        or current not in SALE_LOTS
        or not target
        or target == current
        or target not in SALE_LOTS
    ):
        return sku
    moved = in_lot(sku, current, target)
    if available is not None:
        balance = available.get(moved.lower())
        if balance is None or Decimal(str(balance)) < Decimal(str(quantity)):
            return sku
    return moved


def preferred_order(lines, mapping, available=None, flex=False):
    """The robot's choice for a whole read sale, in the same order as `plan`.

    `lines` are (sku, quantity). A Flex sale leaves from the Flex lot, or stays as it is when that
    lot does not cover it (the robot stops for a person). A sale of several items in sale lots stays
    in one lot that covers them all: the priority most items vote for, then the lot with more
    balance. Otherwise each item follows its own priority. `available` is Bling's virtual balance.
    """
    kept = [sku for sku, _ in lines]

    def covers(sku, quantity):
        if available is None:
            return True
        balance = available.get(sku.lower())
        return balance is not None and Decimal(str(balance)) >= Decimal(str(quantity))

    def toward(sku, target):
        current = lot_of(sku)
        return sku if current == target else in_lot(sku, current, target)

    if flex:
        leaves_from = flex_lot()
        if not leaves_from or any(not lot_of(sku) for sku in kept):
            return kept
        moved = [toward(sku, leaves_from) for sku in kept]
        if all(covers(t, q) for t, (_, q) in zip(moved, lines, strict=True)):
            return moved
        return kept
    if len(lines) >= 2 and all(lot_of(sku) in SALE_LOTS for sku in kept):
        votes = Counter(mapping[base_of(s)] for s in kept if base_of(s) in (mapping or {}))
        present = {lot_of(sku) for sku in kept}
        options = {}
        for candidate in sorted((present | set(votes)) & SALE_LOTS):
            moved = [toward(sku, candidate) for sku in kept]
            if all(covers(t, q) for t, (_, q) in zip(moved, lines, strict=True)):
                total = sum(
                    (Decimal(str((available or {}).get(t.lower()) or 0)) for t in moved),
                    Decimal(0),
                )
                swaps = sum(1 for t, s in zip(moved, kept, strict=True) if t != s)
                options[candidate] = (moved, total, swaps)
        current = next(iter(present)) if len(present) == 1 else None

        def best(names):
            if current in names:
                return current
            return max(sorted(names), key=lambda n: (options[n][1], -options[n][2]))

        for count in sorted(set(votes.values()), reverse=True):
            names = [n for n, v in votes.items() if v == count and n in options]
            if names:
                return options[best(names)][0]
        if current in options:
            return kept
        if options:
            return options[best(list(options))][0]
    return [preferred(sku, mapping or {}, available, q) for sku, q in lines]
