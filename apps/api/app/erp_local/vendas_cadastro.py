"""Tela Vendas (DaVinci, M-528, 06/12/2026): the Real dimensions and the category of every
product, read only, asked by DaVinci's server (GET /api/pricing/grid) over the internal network,
as the Movimentação and the Estoque consult do. Only what those columns of the grid show: no cost,
no price, no stock, no supplier.

The dimensions are the ones of the product's sheet (Produtos 2 › DIMENSÕES, "Real": length_cm,
width_cm, height_cm, gross_weight_kg), never the listing ones (those live in DaVinci). The category
is the product's own category name, the same the Produtos 2 list shows (Celular, Mala, Mala Kit…).
"""

import json

DIMENSIONS = ("length_cm", "width_cm", "height_cm", "gross_weight_kg")


def _filled(value):
    """The stored value, or None when empty (a dimension is stored as text: "20.000")."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return value


def products(db):
    """{"produtos": [{"sku", "length_cm", "width_cm", "height_cm", "gross_weight_kg",
    "categoria"}]}: every product that is not a service nor deleted and has at least one of them
    (missing key or null = none). One read, ordered by code."""
    out = []
    for row in db.execute(
        "SELECT p.sku, d.data AS details, c.name AS category FROM r_products p "
        "LEFT JOIN r_product_details d ON d.sku=p.sku "
        "LEFT JOIN r_own_product_categories pc ON pc.sku=p.sku "
        "LEFT JOIN own_categories c ON c.id=pc.category_id "
        "WHERE p.kind<>'service' ORDER BY p.sku"
    ):
        details = json.loads(row["details"]) if row["details"] else {}
        if details.get("status") == "deleted":
            continue
        item = {key: _filled(details.get(key)) for key in DIMENSIONS}
        item["categoria"] = _filled(row["category"])
        if any(v is not None for v in item.values()):
            out.append({"sku": row["sku"], **item})
    return {"produtos": out}
