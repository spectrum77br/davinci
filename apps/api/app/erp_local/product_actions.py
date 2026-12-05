"""Actions on selected products. A batch commits whole or not at all and erases no history.

Removal is reversible: documents, movements and images keep every reference. A product only
becomes a service when no stock or composition depends on it.
"""

from decimal import Decimal

from app.erp_local import product_details, product_structures
from app.erp_local.core import ERPError, duplicate_sku, sku_taken, text

SCHEMA = """
CREATE TABLE IF NOT EXISTS product_price_history (
 id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL REFERENCES products(sku),
 price_from TEXT, price_to TEXT NOT NULL, operation_key TEXT NOT NULL, actor TEXT NOT NULL,
 created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS product_price_history_sku ON product_price_history(sku,id);
"""
COMMANDS = {
    "product.batch",
    "product.clone",
    "product.delete",
    "product.restore",
    "product.price_adjust",
    "product.structure.replace",
    "product.rename",
}
BATCH_LIMIT = 1000


def _selected(erp, db, raw, limit=BATCH_LIMIT):
    if not isinstance(raw, list) or not 1 <= len(raw) <= limit:
        raise ERPError("product_batch", f"Selecione de 1 a {limit} produtos.")
    rows, seen = [], set()
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"sku", "version"}:
            raise ERPError("product_batch", "Informe produto e versão de cada item.")
        sku = erp.product(db, item["sku"])["sku"]
        if sku in seen:
            raise ERPError("product_batch", "Há produtos repetidos na seleção.")
        seen.add(sku)
        rows.append((sku, item["version"]))
    return rows


def _check_version(current, version):
    if isinstance(version, bool) or version != current["version"]:
        raise ERPError("product_conflict", "O produto mudou. Atualize antes de salvar.", 409)


def _require_no_stock(db, sku, message):
    for row in db.execute("SELECT physical,reserved FROM balances WHERE sku=?", (sku,)):
        if Decimal(row["physical"]) or Decimal(row["reserved"]):
            raise ERPError("product_has_stock", f"{message} {sku} ainda tem estoque.", 409)


def _deleted(db, sku):
    return product_details.details(db, sku)["status"] == "deleted"


def _require_unused(db, sku, message, *, skip_deleted=False):
    _, recipes = product_structures.graph(db)
    parents = [parent for parent, parts in recipes.items() if any(p["sku"] == sku for p in parts)]
    if skip_deleted:
        parents = [parent for parent in parents if not _deleted(db, parent)]
    if parents:
        raise ERPError("product_in_structure", f"{message} {sku} compõe {sorted(parents)[0]}.", 409)


def _require_parts(erp, db, sku):
    parts = product_structures.details(db, erp.product(db, sku))["components"]
    missing = sorted(part["sku"] for part in parts if _deleted(db, part["sku"]))
    if missing:
        raise ERPError(
            "product_part_deleted",
            f"Para restaurar, {sku} usa peça excluída: {', '.join(missing)}.",
            409,
        )


def set_type(erp, db, product, raw):
    if raw not in {"product", "service"}:
        raise ERPError("product_type", "Escolha produto ou serviço.")
    target = "service" if raw == "service" else "simple"
    if product["kind"] == target:
        return
    sku = product["sku"]
    _, recipes = product_structures.graph(db)
    if product["kind"] == "kit" or recipes.get(sku):
        raise ERPError("product_type", "Produto com composição não pode virar serviço.", 409)
    if target == "service":
        _require_no_stock(db, sku, "Para virar serviço,")
        _require_unused(db, sku, "Para virar serviço,")
    db.execute("UPDATE products SET kind=? WHERE sku=?", (target, sku))


def _structure_replace(erp, db, key, p):
    """Bling creates a composed product first and sets its structure in a second call."""
    if set(p) != {"sku", "version", "components", "virtual", "reason"}:
        raise ERPError("structure_fields", "Informe produto, versão, componentes e motivo.")
    product = erp.product(db, p["sku"])
    sku = product["sku"]
    if p["virtual"] and product["kind"] == "simple":
        _require_no_stock(db, sku, "Para virar kit,")
        _require_unused(db, sku, "Para virar kit,")
        db.execute("UPDATE products SET kind='kit' WHERE sku=?", (sku,))
    elif not p["virtual"] and product["kind"] == "kit":
        raise ERPError("structure_kind", "Kit virtual não vira estoque físico por estrutura.", 409)
    product_structures.apply(
        erp,
        db,
        key,
        {
            "sku": sku,
            "version": p["version"],
            "components": p["components"],
            "reason": p["reason"],
        },
    )
    return {"sku": sku, "external_writes": False}


def _batch(erp, db, key, p):
    # M-488: "incluir tags" (details.tags) left with the field; an old call's add_tags is ignored.
    if set(p) - {"items", "status", "add_tags"} or not {"status", "add_tags"} & set(p):
        raise ERPError("product_batch", "Escolha a alteração dos produtos selecionados.")
    results = []
    for sku, version in _selected(erp, db, p.get("items")):
        if "status" in p:
            data = {"status": p["status"]}
            results.append(
                product_details.apply(erp, db, key, {"sku": sku, "version": version, "data": data})
            )
    return {"updated": len(results), "external_writes": False}


def price_history(db, sku):
    """Who changed the ERP's own sale price, when, and from what to what (M-47), up to M-490: the
    record stays as it was; nothing writes here any more (the own price left the product)."""
    return [
        dict(r)
        for r in db.execute(
            "SELECT price_from,price_to,actor,operation_key,created_at "
            "FROM product_price_history WHERE sku=? ORDER BY id DESC",
            (sku,),
        )
    ]


def _price_adjust(erp, db, key, p):
    """M-490 (05/12/2026): the product has no own price any more. Novo preço, Acrescer and
    Descontar are accepted and ignored in silence (never refused, nothing written): no change."""
    return {"changes": [], "published": False, "external_writes": False}


def bulk_price(erp, body, actor=None):
    """Produtos 2 › Configuração (M-47), the Preço line. M-490 (05/12/2026): the product has no
    own price any more, so the price that comes is ignored in silence: nothing is written, never
    refused because of it, and the answer says that no product changed. The line stays on the
    screen (product-list.js); Categoria and Tag go by their own routes, as before."""
    if not isinstance(body, dict):
        raise ERPError("bulk_price_fields", "Informe os produtos, a ação e o valor.")
    return {
        "changed": 0,
        "changes": [],
        "message": "Nada foi alterado: o produto não tem mais preço próprio.",
        "replayed": False,
    }


def _remove(erp, db, key, p, *, restore):
    if set(p) != {"items"}:
        raise ERPError("product_batch", "Selecione os produtos.")
    selected = _selected(erp, db, p["items"])
    for sku, version in selected:
        current = product_details.details(db, sku)
        _check_version(current, version)
        if restore:
            if current["status"] != "deleted":
                raise ERPError("product_not_deleted", "O produto não está excluído: " + sku, 409)
        else:
            if current["status"] == "deleted":
                raise ERPError("product_deleted", "O produto já está excluído: " + sku, 409)
            _require_no_stock(db, sku, "Para excluir,")
        data = {k: v for k, v in current.items() if k != "version"}
        # A restored product stays out of new sales until someone activates it again.
        data["status"] = "inactive" if restore else "deleted"
        product_details.store(erp, db, key, sku, current, data)
        # Decided here by a person: Bling's situation no longer rewrites it (catalog_follow.keep).
        from app.erp_local import catalog_follow

        catalog_follow.keep(erp, db, sku, "status")
    # M-461: only after the whole selection, so a kit and its parts go (or come back) together in
    # any order. A deleted kit holds no part; it comes back only with every part here.
    for sku, _ in selected:
        if restore:
            _require_parts(erp, db, sku)
        else:
            _require_unused(db, sku, "Para excluir,", skip_deleted=True)
    return {"count": len(p["items"]), "external_writes": False}


def _clone(erp, db, key, p, components=None):
    """`components` (estoque_proprio, a kit copied under another tag): the new kit's parts, in
    place of the source's."""
    from app.erp_local import categories, product_images, product_suppliers, product_tax

    if set(p) != {"sku", "new_sku", "name"}:
        raise ERPError("product_clone", "Informe produto de origem, novo SKU e nome.")
    source = erp.product(db, p["sku"])
    sku = source["sku"]
    # M-490: only the cost goes to the clone (the own price left the product).
    pricing = db.execute("SELECT cost_price FROM product_pricing WHERE sku=?", (sku,)).fetchone()
    structure = product_structures.details(db, source)
    new_sku = text(p["new_sku"], "novo SKU")
    created = {
        # M-130: o código como veio, para a trava do product.create dizer "SKU já cadastrado: X."
        # também quando só muda o espaço nas pontas; ele grava sem os espaços, como sempre.
        "sku": p["new_sku"],
        "name": text(p["name"], "nome"),
        "kind": source["kind"],
        "cost_price": (pricing["cost_price"] if pricing else None) or "0",
    }
    if source["kind"] == "kit":
        created["components"] = components or structure["components"]
    erp.apply(db, key, "product.create", created)
    if source["kind"] != "kit" and structure["components"]:
        product_structures.apply(
            erp,
            db,
            key,
            {
                "sku": new_sku,
                "version": 0,
                "components": structure["components"],
                "reason": "Clonado de " + sku,
            },
        )
    original = product_details.details(db, sku)
    # Codes identify one item; a clone must not make the barcode reader ambiguous.
    data = {k: v for k, v in original.items() if k not in {"version", "status", "gtin", "gtin_tax"}}
    product_details.apply(
        erp, db, key, {"sku": new_sku, "version": 0, "data": {**data, "status": "active"}}
    )
    tax = product_tax.details(db, sku)
    if tax["version"]:
        product_tax.apply(
            erp,
            db,
            key,
            {"sku": new_sku, "version": 0, "data": tax["data"], "reason": "Clonado de " + sku},
        )
    suppliers = product_suppliers.details(db, sku)
    if suppliers["rows"]:
        rows = [
            {
                field: row[field]
                for field in [
                    "contact_id",
                    "description",
                    "code",
                    "purchase_price",
                    "cost_price",
                    "warranty_months",
                    "is_default",
                ]
            }
            for row in suppliers["rows"]
        ]
        product_suppliers.apply(
            erp,
            db,
            key,
            {"sku": new_sku, "version": 0, "rows": rows, "reason": "Clonado de " + sku},
        )
    images = product_images.details(db, sku)
    if images["rows"]:
        product_images.apply(
            erp,
            db,
            key,
            "product.images.save",
            {
                "sku": new_sku,
                "version": 0,
                "rows": [{"id": row["id"], "alt": row.get("alt", "")} for row in images["rows"]],
                "reason": "Clonado de " + sku,
            },
        )
    category = categories.document_snapshot(db, sku)
    if category["id"]:
        categories.apply(
            erp,
            db,
            "category.assign",
            {"items": [{"sku": new_sku, "version": 0, "category_id": category["id"]}]},
            key,
        )
    return {"sku": new_sku, "source": sku, "external_writes": False}


clone = _clone


def _rename(erp, db, p):
    """The ERP's own code change, as Bling allows: same product, same number for DaVinci, which
    hears it as Bling's produto.alteracao (bling_compat.capture_events). While Bling still owns
    the catalog the change is made there and the ERP follows it (catalog_follow), so here it waits
    for the first store switched to the ERP."""
    import re

    from app.erp_local import bling_mirror, catalog_follow

    if set(p) != {"from", "to"}:
        raise ERPError("product_rename", "Informe o código atual e o novo.")
    if not bling_mirror.stock_stopped(db):
        raise ERPError(
            "product_rename_bling",
            "O cadastro ainda segue o Bling: troque o código no Bling e o ERP acompanha.",
            409,
        )
    old = erp.product(db, text(p["from"], "código atual"))["sku"]
    new = text(p["to"], "código novo")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,99}", new):
        raise ERPError("invalid_sku", "SKU contém caracteres não permitidos.")
    if new == old:
        raise ERPError("product_rename", "O código novo é igual ao atual.")
    # M-130: repetido também sem olhar maiúsculas nem espaços nas pontas; o próprio produto não
    # conta (trocar só as maiúsculas do próprio código pode).
    taken = sku_taken(db, new, exclude=old)
    if taken is not None:
        raise duplicate_sku(p["to"], taken)
    return catalog_follow.move_code(db, old, new)


def apply(erp, db, key, kind, p):
    if not isinstance(p, dict):
        raise ERPError("product_batch", "Dados da operação não reconhecidos.")
    if kind == "product.rename":
        return _rename(erp, db, p)
    if kind == "product.batch":
        return _batch(erp, db, key, p)
    if kind == "product.price_adjust":
        return _price_adjust(erp, db, key, p)
    if kind == "product.clone":
        return _clone(erp, db, key, p)
    if kind == "product.structure.replace":
        return _structure_replace(erp, db, key, p)
    return _remove(erp, db, key, p, restore=kind == "product.restore")
