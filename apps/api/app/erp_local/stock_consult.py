"""Estoque › Produtos for who only consults (05/12/2026): what DaVinci's /api/estoque/consulta
reads from the ERP, read only, over the internal network (the person's screen never calls this
route). Only what that tab shows: no cost, no price, no supplier.

M-549 (06/12/2026): with `todas` (GET ...?situacao=todas) the inactive products come too, each
with its "situacao" and the answer with "situacoes": "todas" (DaVinci tells this ERP from one of
before by it). It is the bulk read of DaVinci's rule that turns Vendas off for the stock clearance
(services/disponivel_erp): the available of a number adds up its codes, active or not. Deleted
products never come (the number panel, product-number.js numeroAgrupar, leaves them out too).
"""

import json

from app.erp_local import product_details
from app.erp_local.core import available_total
from app.erp_local.deposits import snapshot as deposits_snapshot

TODAS = "todas"


def products(erp, db, todas=False):
    """Every active product and kit (services have no stock), with the Estoque column of the
    Produtos list: the available of the deposits that count in the total, None when unknown.
    `todas`: the inactive ones too (never the deleted), each with its situacao."""
    deposits = [d for d in deposits_snapshot(db) if not d["exclude_from_total"]]
    wanted = ("active", "inactive") if todas else ("active",)
    out = []
    for row in db.execute(
        "SELECT p.sku, p.name, p.kind, p.components, c.name AS category "
        "FROM products p LEFT JOIN own_product_categories pc ON pc.sku=p.sku "
        "LEFT JOIN own_categories c ON c.id=pc.category_id "
        "WHERE p.kind<>'service' ORDER BY p.sku"
    ).fetchall():
        status = product_details.details(db, row["sku"])["status"]
        if status not in wanted:
            continue
        product = {
            "sku": row["sku"],
            "kind": row["kind"],
            "components": json.loads(row["components"] or "[]"),
        }
        available = available_total(erp.balances(db, product, deposits))
        item = {
            "sku": row["sku"],
            "nome": row["name"],
            "kit": row["kind"] == "kit",
            "categoria": row["category"] or None,
            "disponivel": str(available) if available is not None else None,
        }
        if todas:
            item["situacao"] = status
        out.append(item)
    return {"produtos": out, "situacoes": TODAS} if todas else {"produtos": out}
