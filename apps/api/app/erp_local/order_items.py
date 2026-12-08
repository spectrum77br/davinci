"""Changing what an own order sells: a product swapped, added or taken out (30/11/2026).

While Bling runs the stores, DaVinci changes an order's items in Bling: the swap and the gift of
Atendimento, and Alterar, Incluir and the trash of Pedidos 2. On the day the stores move to the ERP
the same request arrives here (bling_compat, PUT /pedidos/vendas/{id}). Until now it was refused,
so those functions would stop that day. This is the ERP's own side of it:

- the order keeps its identity, its number, its buyer and everything else; only the items, the
  order's discount and what follows from them (subtotal, total, what it holds in stock) change;
- the stock held for the order follows the items in the same step: what left is released first,
  what entered is held after, and the whole change is refused when the free balance does not cover
  it (nothing is half done: the caller's transaction is rolled back);
- a line that stays as it was is not judged again (its product may be inactive today); a new or
  changed line must be sellable now, like in a new sale;
- an order may be left with no product at all (the fake order, 07/12/2026: "no Bling tem que
  incluir para aceitar o fake; como aqui é o nosso, vamos poder retirar o produto"): it holds
  nothing in stock, nothing leaves at its exit, and its discount goes to zero with the products
  unless another is given. The total is never below zero;
- a lot chosen for the order (stock_allocation) is dropped: the items are another order now, and
  the priority sweep chooses again;
- only before the stock leaves: not after the exit, the label, the accounts or the invoice.

Every change is kept in order_items_history (before, after, why, when) and the order's version
goes up, as the lot choice does. Nothing is written to a store or to Bling.
"""

import json
from collections import Counter
from decimal import Decimal

from app.erp_local import pedido_estoque
from app.erp_local.core import ERPError, dumps, number, text, total

SCHEMA = """
CREATE TABLE IF NOT EXISTS order_items_history (
 order_id TEXT REFERENCES documents(id), version INTEGER NOT NULL,
 operation_key TEXT REFERENCES events(operation_key), data TEXT NOT NULL,
 PRIMARY KEY(order_id,version));
"""
COMMANDS = {"order.items"}
FIELDS = {"id", "version", "items", "discount", "reason"}
ALLOCATION = (
    "fulfillment_items",
    "fulfillment_product_snapshots",
    "fiscal_allocation_review",
    "stock_allocation",
)


def guard(db, document, order):
    """Only an order still holding its stock: nothing left, no label, no account, no invoice."""
    if document["status"] != "reserved" or order.get("stock_posted") or order.get("pos"):
        raise ERPError(
            "order_items_stage", "Só dá para alterar os itens antes da saída do estoque.", 409
        )
    if db.execute("SELECT 1 FROM logistics_shipments WHERE id=?", (document["id"],)).fetchone():
        raise ERPError(
            "order_items_shipping",
            "O pedido já entrou na logística. Concilie a separação antes de alterar os itens.",
            409,
        )
    if db.execute(
        "SELECT 1 FROM accounts WHERE document_id=? AND kind='receivable' AND status!='cancelled'",
        (document["id"],),
    ).fetchone():
        raise ERPError("order_items_accounts", "Estorne as contas antes de alterar os itens.", 409)
    if db.execute(
        "SELECT 1 FROM fiscal_invoices WHERE order_id=? AND status='authorized'", (document["id"],)
    ).fetchone():
        raise ERPError(
            "order_items_invoice", "O pedido já tem nota: os itens não podem mais mudar.", 409
        )


def _lines(erp, db, raw, old):
    """The new lines. One that is the same as before (product, quantity and price) passes as it
    is; any other is checked as in a new sale. No line at all is the order left without product."""
    if not isinstance(raw, list) or len(raw) > 200:
        raise ERPError("invalid_items", "Informe até 200 itens.")
    kept = Counter((i["sku"], i["quantity"], i["unit_price"]) for i in old)
    lines = []
    for item in raw:
        line = erp.items(db, [item], historical=True)[0]
        same = (line["sku"], line["quantity"], line["unit_price"])
        if kept[same] > 0:
            kept[same] -= 1
        else:
            erp.items(db, [item])
        lines.append(line)
    return lines


def history(db, identifier):
    return [
        json.loads(r[0])
        for r in db.execute(
            "SELECT data FROM order_items_history WHERE order_id=? ORDER BY version DESC",
            (identifier,),
        )
    ]


def apply(erp, db, operation_key, payload):
    from app.erp_local.product_details import document_snapshot

    if (
        not isinstance(payload, dict)
        or set(payload) - FIELDS
        or not {"id", "items", "reason"} <= set(payload)
    ):
        raise ERPError("order_items_fields", "Informe o pedido, os itens e o motivo.")
    document, order = erp.document(db, payload["id"], "order")
    guard(db, document, order)
    version = order.get("version", 0)
    if "version" in payload and (
        type(payload["version"]) is not int or payload["version"] != version
    ):
        raise ERPError("order_items_version", "O pedido mudou. Abra de novo antes de alterar.", 409)
    reason = text(payload["reason"], "motivo da alteração", 300)
    old = order["items"]
    items = _lines(erp, db, payload["items"], old)
    discount_before = str(number(order.get("discount") or "0", money=True, zero=True))
    if payload.get("discount") not in (None, ""):
        discount = str(number(payload["discount"], money=True, zero=True))
    else:
        # With no product left there is nothing to take the discount from.
        discount = discount_before if items else str(number("0", money=True, zero=True))
    subtotal = total(items)
    order_total = Decimal(subtotal) - Decimal(discount) + Decimal(order.get("freight") or "0")
    if order_total < 0:
        raise ERPError("order_discount", "Desconto maior que o valor do pedido.")
    if items == old and discount == discount_before:
        return {
            "id": document["id"],
            "version": version,
            "unchanged": True,
            "external_writes": False,
        }
    requirements = erp.requirements(db, items)
    held = order["requirements"]
    deltas = {
        sku: Decimal(requirements.get(sku, "0")) - Decimal(held.get(sku, "0"))
        for sku in set(held) | set(requirements)
    }
    # What leaves is released first: a swap inside the same parts needs no free balance.
    for sku in sorted(deltas, key=lambda s: (deltas[s] > 0, s)):
        if deltas[sku]:
            pedido_estoque.mover(
                erp,
                db,
                order,
                operation_key,
                sku,
                order["depot"],
                Decimal(0),
                deltas[sku],
                "alteração dos itens " + order["external_id"],
            )
    dropped = bool(order.get("stock_allocation") or order.get("fulfillment_items"))
    snapshots = dict(order.get("product_snapshots") or {})
    for item in items:
        if item["sku"] not in snapshots:
            snapshots[item["sku"]] = document_snapshot(
                erp,
                db,
                item["sku"],
                compose_title=any(s.get("document_title") for s in snapshots.values()),
            )
    record = {
        "version": version + 1,
        "reason": reason,
        "at": erp.now(),
        "items_before": old,
        "items": items,
        "discount_before": discount_before,
        "discount": discount,
        "total_before": str(order.get("total")),
        "total": str(order_total),
        "requirements_before": held,
        "requirements": requirements,
        "allocation_dropped": dropped,
    }
    db.execute(
        "INSERT INTO order_items_history VALUES (?,?,?,?)",
        (document["id"], version + 1, operation_key, dumps(record)),
    )
    for field in ALLOCATION:
        order.pop(field, None)
    order.update(
        version=version + 1,
        items=items,
        requirements=requirements,
        subtotal=subtotal,
        total=str(order_total),
        product_snapshots=snapshots,
    )
    if discount != discount_before or "discount" in order:
        order["discount"] = discount
    erp.update_document(db, document["id"], document["status"], order)
    return {
        "id": document["id"],
        "version": version + 1,
        "items": items,
        "total": str(order_total),
        "requirements": requirements,
        "allocation_dropped": dropped,
        "external_writes": False,
    }
