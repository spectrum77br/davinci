"""Estoque › Produtos for who only consults (05/12/2026): what DaVinci's /api/estoque/consulta
reads from the ERP, read only, over the internal network (the person's screen never calls this
route). Only what that tab shows: no cost, no price, no supplier.
"""

import json

from app.erp_local import product_details
from app.erp_local.core import available_total
from app.erp_local.deposits import snapshot as deposits_snapshot


def products(erp, db):
    """Every active product and kit (services have no stock), with the Estoque column of the
    Produtos list: the available of the deposits that count in the total, None when unknown."""
    deposits = [d for d in deposits_snapshot(db) if not d["exclude_from_total"]]
    out = []
    for row in db.execute(
        "SELECT p.sku, p.name, p.kind, p.components, c.name AS category "
        "FROM products p LEFT JOIN own_product_categories pc ON pc.sku=p.sku "
        "LEFT JOIN own_categories c ON c.id=pc.category_id "
        "WHERE p.kind<>'service' ORDER BY p.sku"
    ).fetchall():
        if product_details.details(db, row["sku"])["status"] != "active":
            continue
        product = {
            "sku": row["sku"],
            "kind": row["kind"],
            "components": json.loads(row["components"] or "[]"),
        }
        available = available_total(erp.balances(db, product, deposits))
        out.append(
            {
                "sku": row["sku"],
                "nome": row["name"],
                "kit": row["kind"] == "kit",
                "categoria": row["category"] or None,
                "disponivel": str(available) if available is not None else None,
            }
        )
    return {"produtos": out}
