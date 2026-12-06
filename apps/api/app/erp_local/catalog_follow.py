"""The catalog kept as Bling has it while Bling still owns the stores.

Every reference refresh, an active product created in Bling comes in with its Bling id, so stock
and sales line up. Combos stay as they are here (kits that take their parts): Bling lists 204 of
them as simple products, but on 10/11/2026 the balance of 172 of the 191 with stock was exactly
their smallest part's, and the other 19 were 1 or 2 units off, so their stock is the parts', not
their own. A new combo with no parts in Bling is reported for a person instead of guessed.
Situation follows Bling too: a product inactivated or excluded there turns inactive here (and
active again if Bling reactivates it), so its listings get 0 instead of a stock nobody sells.
So do the name and the cost: a product renamed in Bling (WP60 → WP60 5G, 11/2026) is renamed
here, and a cost changed there (147 products were behind on 17/11) is the cost here. A cost that
follows Bling is not an ERP cost change: it does not enter the cost-change result.
While Bling owns the catalog its situation wins; once a store is switched this stops.
Nothing is written to Bling.

M-130 (28/11/2026): a new Bling code that is not here as typed but only differs from one here by
upper/lower case or spaces at the ends ("DG115.CI" with "dg115.ci" here) does not come in as a
second product, and the product here takes nothing from it (it never gets that Bling id, so the
name, cost, situation and kit steps never touch it). It is refused in the report ("SKU já
cadastrado: dg115.ci.") and warned in the service log with both codes; the pass goes on. The same
holds for a code changed in Bling onto such a code. An identical code is handled as before.

M-244 (02/12/2026): Produtos 2 › Copiar produto may create, in Bling, a product with the code of
one excluded there (a new Bling id). DaVinci keeps one row per code and turns the old row into the
copy's; here the old product (same code, the excluded one's Bling id) turns into the copy's once
(`catalog.follow.reuse`, run by service_loop.copy_follow): catalog_origin with the new id (_add
and _rename never swap it), active, the copy's name, cost and composition, without the old
EAN, measures, images, suppliers, tax sheet and prices (its prices in the own price lists too);
balances' history, movements, reservations and orders stay (the mirror sets the stock to the new
product's on its next round).
"""

import json
import logging
import sqlite3
from decimal import Decimal, InvalidOperation

from app.erp_local.core import ERPError, dumps, sku_key, sku_taken, text

# The import's own log (service_loop logs each step's report on it).
log = logging.getLogger("erp.service")

COMMANDS = {
    "catalog.follow.add",
    "catalog.follow.status",
    "catalog.follow.name",
    "catalog.follow.cost",
    "catalog.follow.rename",
    "catalog.follow.reuse",
}
# 02/12/2026: the product register was released for change while Bling is still read (consulta.
# PRODUCT_COMMANDS). A field a person changed here stops following Bling for that product, or the
# next read would undo the change: name, cost, status (situation) and structure (kit parts).
# Everything else is followed as before. The table has a `sku` column, so a code change carries
# its rows along (move_code).
OWN_FIELDS = (
    "CREATE TABLE IF NOT EXISTS catalog_own_fields (sku TEXT NOT NULL, field TEXT NOT NULL, "
    "at TEXT NOT NULL, PRIMARY KEY(sku,field))"
)


def keep(erp, db, sku, *fields):
    """A person changed these fields of this product here: Bling no longer rewrites them."""
    db.execute(OWN_FIELDS)
    for field in fields:
        db.execute(
            "INSERT OR IGNORE INTO catalog_own_fields VALUES (?,?,?)", (sku, field, erp.now())
        )


def kept(db, sku=None, field=None):
    """Whether this field of this product is kept as changed here; with no product, every
    (sku, field) kept."""
    try:
        if sku is None:
            return {(r[0], r[1]) for r in db.execute("SELECT sku,field FROM catalog_own_fields")}
        return bool(
            db.execute(
                "SELECT 1 FROM catalog_own_fields WHERE sku=? AND field=?", (sku, field)
            ).fetchone()
        )
    except sqlite3.OperationalError:  # nothing changed here yet
        return set() if sku is None else False


# Bling's situation letter → the ERP's product status. Excluded is inactive here: reversible,
# and the history and balances stay.
FOLLOWED = {"A": "active", "I": "inactive", "E": "inactive"}


def _decimal(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _add(erp, db, p):
    wanted = {"sku", "name", "kit", "components", "price", "cost_price", "origin"}
    if set(p) != wanted:
        raise ERPError("catalog_follow", "Produto do Bling incompleto.")
    sku = text(p["sku"], "SKU")
    if db.execute("SELECT 1 FROM products WHERE sku=?", (sku,)).fetchone():
        return {"sku": sku, "changed": False, "external_writes": False}
    # M-130: only case or spaces at the ends apart from one here: not a second product.
    taken = sku_taken(db, sku)
    if taken is not None:
        raise ERPError("duplicate_sku", f"SKU já cadastrado: {taken}.", 409)
    parts = p["components"] if p["kit"] else []
    for part in parts:
        erp.product(db, part["sku"])
    db.execute(
        "INSERT INTO products VALUES (?,?,?,?)",
        (sku, text(p["name"], "nome", 300), "kit" if p["kit"] else "simple", dumps(parts)),
    )
    db.execute("INSERT INTO catalog_origin VALUES (?,?)", (sku, dumps(p["origin"])))
    # M-490 (05/12/2026): Bling's price does not come in (the own price left the product); the
    # "price" key still arrives from the robot and is ignored. The cost comes as before.
    db.execute("INSERT INTO product_pricing VALUES (?,NULL,?)", (sku, p["cost_price"]))
    return {"sku": sku, "changed": True, "external_writes": False}


def _status(erp, db, key, p):
    from app.erp_local import bling_mirror, product_details
    from app.erp_local.channels import capture_stock_changes

    if set(p) != {"sku", "status", "source_status"} or p["status"] not in {"active", "inactive"}:
        raise ERPError("catalog_follow", "Situação do Bling não reconhecida.")
    if bling_mirror.stock_stopped(db):
        raise ERPError(
            "catalog_follow_stopped", "Há conta trocada para o ERP; o cadastro é do ERP.", 409
        )
    sku = erp.product(db, p["sku"])["sku"]
    row = db.execute("SELECT data FROM catalog_origin WHERE sku=?", (sku,)).fetchone()
    if row:
        origin = {
            **json.loads(row["data"]),
            "source_status": text(p["source_status"], "situação", 2),
            "sellable": p["status"] == "active",
        }
        db.execute("UPDATE catalog_origin SET data=? WHERE sku=?", (dumps(origin), sku))
    current = product_details.details(db, sku)
    if current["status"] in {"deleted", p["status"]} or kept(db, sku, "status"):
        return {"sku": sku, "changed": False, "external_writes": False}
    data = {k: v for k, v in current.items() if k != "version"}
    product_details.store(erp, db, key, sku, current, {**data, "status": p["status"]})
    capture_stock_changes(erp, db, key, changed_skus={sku})
    return {"sku": sku, "status": p["status"], "changed": True, "external_writes": False}


def _name(erp, db, p):
    from app.erp_local import bling_mirror

    if set(p) != {"sku", "name"}:
        raise ERPError("catalog_follow", "Nome do Bling não reconhecido.")
    if bling_mirror.stock_stopped(db):
        raise ERPError(
            "catalog_follow_stopped", "Há conta trocada para o ERP; o cadastro é do ERP.", 409
        )
    sku = erp.product(db, p["sku"])["sku"]
    name = text(p["name"], "nome", 300)
    previous = db.execute("SELECT name FROM products WHERE sku=?", (sku,)).fetchone()[0]
    if previous == name or kept(db, sku, "name"):
        return {"sku": sku, "changed": False, "external_writes": False}
    db.execute("UPDATE products SET name=? WHERE sku=?", (name, sku))
    return {
        "sku": sku,
        "name": name,
        "previous": previous,
        "changed": True,
        "external_writes": False,
    }


def _cost(erp, db, p):
    from app.erp_local import bling_mirror

    if set(p) != {"sku", "cost_price"}:
        raise ERPError("catalog_follow", "Custo do Bling não reconhecido.")
    if bling_mirror.stock_stopped(db):
        raise ERPError(
            "catalog_follow_stopped", "Há conta trocada para o ERP; o cadastro é do ERP.", 409
        )
    sku = erp.product(db, p["sku"])["sku"]
    cost = _decimal(p["cost_price"])
    if cost is None or cost < 0:
        raise ERPError("catalog_follow", "Custo do Bling inválido.")
    value = str(cost.quantize(Decimal("0.0001")))
    row = db.execute("SELECT cost_price FROM product_pricing WHERE sku=?", (sku,)).fetchone()
    if (row and _decimal(row[0]) == cost) or kept(db, sku, "cost"):
        return {"sku": sku, "changed": False, "external_writes": False}
    if row:
        db.execute("UPDATE product_pricing SET cost_price=? WHERE sku=?", (value, sku))
    else:
        db.execute("INSERT INTO product_pricing VALUES (?,?,?)", (sku, None, value))
    previous = row[0] if row else None
    return {
        "sku": sku,
        "cost_price": value,
        "previous": previous,
        "changed": True,
        "external_writes": False,
    }


def apply(erp, db, key, kind, p):
    if not isinstance(p, dict):
        raise ERPError("catalog_follow", "Dados não reconhecidos.")
    if kind == "catalog.follow.status":
        return _status(erp, db, key, p)
    if kind == "catalog.follow.name":
        return _name(erp, db, p)
    if kind == "catalog.follow.cost":
        return _cost(erp, db, p)
    if kind == "catalog.follow.rename":
        return _rename(db, p)
    if kind == "catalog.follow.reuse":
        return _reuse(erp, db, key, p)
    return _add(erp, db, p)


# The reason and author the images' and composition's history show (the copy's own label).
REUSE_REASON = "Copiar produto"


def _reuse(erp, db, key, p):
    """M-244: the product here with the copy's code is the excluded one's (same code, the old Bling
    id); it becomes the copy's — the new Bling id, active, the copy's name, cost and composition,
    no old EAN, measures, images, suppliers, tax sheet or prices (as a new copy comes in; M-490: no
    own price either, the "price" that comes is ignored). Movements, balances' history,
    reservations and orders stay. Run once per copy (the caller's operation key)."""
    from app.erp_local import bling_mirror, product_details, product_tax

    wanted = {"sku", "name", "kit", "components", "price", "cost_price", "origin"}
    if not isinstance(p, dict) or set(p) != wanted or not isinstance(p.get("origin"), dict):
        raise ERPError("catalog_follow", "Produto do Bling incompleto.")
    if bling_mirror.stock_stopped(db):
        raise ERPError(
            "catalog_follow_stopped", "Há conta trocada para o ERP; o cadastro é do ERP.", 409
        )
    sku = erp.product(db, p["sku"])["sku"]
    if sku != p["sku"]:
        raise ERPError("catalog_follow", "Produto do Bling incompleto.")
    previous = erp.origin(db, sku) or {}
    parts = []
    for part in p["components"] if p["kit"] else []:
        found = erp.product(db, part["sku"])["sku"]
        parts.append({"sku": found, "quantity": str(_decimal(part["quantity"]))})
    if p["kit"] and not parts:
        raise ERPError("catalog_follow", "kit sem peças no espelho")
    db.execute(
        "UPDATE products SET name=?,kind=?,components=? WHERE sku=?",
        (text(p["name"], "nome", 300), "kit" if p["kit"] else "simple", dumps(parts), sku),
    )
    db.execute("INSERT OR REPLACE INTO catalog_origin VALUES (?,?)", (sku, dumps(p["origin"])))
    # M-490: the copy's cost, no own price (the old product's goes, as the rest of its sheet).
    db.execute("INSERT OR REPLACE INTO product_pricing VALUES (?,NULL,?)", (sku, p["cost_price"]))
    now = erp.now()
    cleared = []
    # Details (EAN, measures, the rest of the old product's sheet): empty and active, history kept.
    # M-488: also without the removed fields the old sheet still had (they stay in the history).
    current = product_details.details(db, sku)
    if current["version"]:
        product_details.store(
            erp, db, key, sku, current, product_details.empty("active"), keep_removed=False
        )
        cleared.append("details")
    # Images: none (the files stay in the library and in the history).
    images = db.execute("SELECT version,data FROM product_images WHERE sku=?", (sku,)).fetchone()
    if images and json.loads(images["data"] or "[]"):
        db.execute(
            "UPDATE product_images SET version=?,data=?,updated_at=? WHERE sku=?",
            (images["version"] + 1, "[]", now, sku),
        )
        db.execute(
            "INSERT INTO product_image_history VALUES (?,?,?,?,?,?)",
            (sku, images["version"] + 1, "[]", REUSE_REASON, key, now),
        )
        cleared.append("images")
    # Composition: the copy's (a recipe kept here from the old product goes).
    structure = db.execute("SELECT version FROM product_structures WHERE sku=?", (sku,)).fetchone()
    if structure:
        value = {
            "mode": "virtual" if p["kit"] else "physical",
            "components": parts,
            "expanded": parts,
            "reason": REUSE_REASON,
            "actor": REUSE_REASON,
            "updated_at": now,
            "cause_sku": sku,
        }
        version = structure["version"] + 1
        db.execute(
            "UPDATE product_structures SET version=?,data=? WHERE sku=?",
            (version, dumps(value), sku),
        )
        db.execute(
            "INSERT INTO product_structure_history VALUES (?,?,?,?,?)",
            (sku, version, dumps({"version": version, **value}), key, now),
        )
        cleared.append("structure")
    # Suppliers (with their purchase and landed prices) and the tax sheet: none, as a new copy
    # comes in (history kept).
    suppliers = db.execute(
        "SELECT version,data FROM product_suppliers WHERE sku=?", (sku,)
    ).fetchone()
    if suppliers and json.loads(suppliers["data"] or "[]"):
        version = suppliers["version"] + 1
        db.execute(
            "UPDATE product_suppliers SET version=?,data=?,updated_at=? WHERE sku=?",
            (version, "[]", now, sku),
        )
        db.execute(
            "INSERT INTO product_supplier_history VALUES (?,?,?,?,?,?)",
            (sku, version, "[]", REUSE_REASON, key, now),
        )
        cleared.append("suppliers")
    tax = db.execute("SELECT version,data FROM product_tax WHERE sku=?", (sku,)).fetchone()
    # M-489: a sheet with anything filled in is emptied, as before (also the 12 fields that left
    # the product, kept in the history); one with all empty stays, with or without their keys.
    if tax and any(v not in (None, "") for v in json.loads(tax["data"] or "{}").values()):
        version = tax["version"] + 1
        db.execute(
            "UPDATE product_tax SET version=?,data=?,updated_at=? WHERE sku=?",
            (version, dumps(product_tax.empty()), now, sku),
        )
        db.execute(
            "INSERT INTO product_tax_history VALUES (?,?,?,?,?,?)",
            (sku, version, dumps(product_tax.empty()), REUSE_REASON, key, now),
        )
        cleared.append("tax")
    # The old product's prices in the own price lists go (the lists stay; what each list had for
    # it is kept in this command's result).
    removed = []
    for row in db.execute("SELECT id,version,data FROM own_price_lists ORDER BY id").fetchall():
        data = json.loads(row["data"])
        prices = data.get("prices") or {}
        if sku not in prices:
            continue
        removed.append({"id": row["id"], "price": prices.pop(sku)})
        db.execute(
            "UPDATE own_price_lists SET version=?,data=?,updated_at=? WHERE id=?",
            (row["version"] + 1, dumps({**data, "prices": prices}), now, row["id"]),
        )
    if removed:
        cleared.append("price_lists")
    return {
        "sku": sku,
        "from": previous.get("bling_product_id"),
        "to": p["origin"].get("bling_product_id"),
        "cleared": cleared,
        "price_lists": removed,
        "changed": True,
        "external_writes": False,
    }


# Tables where a row is a copy of Bling or of a store read, keyed by the code: a row already there
# under the new code wins and the old one goes (the next mirror round fills it anyway).
COPIED_BY_CODE = {"bling_mirror_stock"}


def _swap_code(value, old, new):
    """The same JSON with every product code `old` (as "sku" or "cause_sku") turned into `new`."""
    if isinstance(value, list):
        return [_swap_code(v, old, new) for v in value]
    if isinstance(value, dict):
        return {
            k: (new if k in {"sku", "cause_sku"} and v == old else _swap_code(v, old, new))
            for k, v in value.items()
        }
    return value


def _rename(db, p):
    """Bling changed a product's code (same product, same id): the ERP follows, as Bling does,
    with its balances, history, kits that use it, details and links under the new code. Orders
    keep the code they were sold with. Until now this was only reported (b028.24 → z002800.mala,
    12/11/2026)."""
    from app.erp_local import bling_mirror

    if set(p) != {"from", "to", "bling_product_id"}:
        raise ERPError("catalog_follow", "Troca de código não reconhecida.")
    if bling_mirror.stock_stopped(db):
        raise ERPError(
            "catalog_follow_stopped", "Há conta trocada para o ERP; o cadastro é do ERP.", 409
        )
    old, new = text(p["from"], "código antigo"), text(p["to"], "código novo")
    origin = db.execute("SELECT data FROM catalog_origin WHERE sku=?", (old,)).fetchone()
    if not origin or str(json.loads(origin[0]).get("bling_product_id")) != str(
        p["bling_product_id"]
    ):
        raise ERPError(
            "catalog_follow_rename", "O código antigo não é deste produto do Bling.", 409
        )
    if db.execute("SELECT 1 FROM products WHERE sku=?", (new,)).fetchone():
        raise ERPError("catalog_follow_rename", "O código novo já existe no ERP.", 409)
    # M-130: a new code that only differs from ANOTHER product here by case or spaces at the ends.
    taken = sku_taken(db, new, exclude=old)
    if taken is not None:
        raise ERPError("catalog_follow_rename", f"SKU já cadastrado: {taken}.", 409)
    return move_code(db, old, new)


def move_code(db, old, new):
    """Every row of product `old` under `new`: balances, history, kits that use it, details, links
    and the number DaVinci knows it by. Orders keep the code they were sold with. Used when the ERP
    follows Bling and for the ERP's own change once the catalog is its own (product.rename)."""
    db.execute("PRAGMA defer_foreign_keys=ON")
    tables = [
        name
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if any(c[1] == "sku" for c in db.execute(f"PRAGMA table_info({name})"))  # noqa: S608
    ]
    moved = {}
    for table in sorted(tables, key=lambda t: t != "products"):
        if table in COPIED_BY_CODE:
            db.execute(f"DELETE FROM {table} WHERE sku=?", (old,))  # noqa: S608
            continue
        # Table names come from sqlite_master, never from input.
        update = f"UPDATE OR IGNORE {table} SET sku=? WHERE sku=?"  # noqa: S608
        changed = db.execute(update, (new, old)).rowcount
        left = db.execute(f"DELETE FROM {table} WHERE sku=?", (old,)).rowcount  # noqa: S608
        if changed or left:
            moved[table] = changed
    # Kits that use it, now and in their structure.
    kits = 0
    for sku, components in db.execute(
        "SELECT sku,components FROM products WHERE kind='kit'"
    ).fetchall():
        parts = json.loads(components or "[]")
        if any(part.get("sku") == old for part in parts):
            db.execute(
                "UPDATE products SET components=? WHERE sku=?",
                (dumps(_swap_code(parts, old, new)), sku),
            )
            kits += 1
    for sku, data in db.execute("SELECT sku,data FROM product_structures").fetchall():
        loaded = json.loads(data)
        swapped = _swap_code(loaded, old, new)
        if swapped != loaded:
            db.execute("UPDATE product_structures SET data=? WHERE sku=?", (dumps(swapped), sku))
    # M-540 (06/12/2026): the pieces each order reserved also live in the book's JSON
    # (reserva_pedidos.itens); they go along like reserva_pedidos_pecas did above.
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='reserva_pedidos'").fetchone():
        from app.erp_local import reserva_pedidos

        reserva_pedidos.trocar_codigo(db, old, new)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='compat_ids'").fetchone():
        # Supplier links are numbered by "code:contact"; the product's own number is Bling's id.
        db.execute(
            "UPDATE compat_ids SET local_id=?||substr(local_id,?) "
            "WHERE kind='supplier_link' AND local_id LIKE ?",
            (new, len(old) + 1, old + ":%"),
        )
        # A product the ERP numbered itself keeps its number under the new code.
        db.execute(
            "UPDATE OR IGNORE compat_ids SET local_id=? WHERE kind='product' AND local_id=?",
            (new, old),
        )
    return {"from": old, "to": new, "tables": moved, "kits": kits, "external_writes": False}


def follow_renames(erp, products):
    """A code changed in Bling for a product already here is followed, as long as the new code is
    not taken here. One that cannot be followed stays reported (`renamed` in `follow`)."""
    from app.erp_local import bling_mirror

    report = {"renamed": {}, "refused": {}}
    with erp.connection() as db:
        if bling_mirror.stock_stopped(db):
            return {"state": "stopped"}
        origin = {}
        for row in db.execute("SELECT sku,data FROM catalog_origin"):
            source = json.loads(row["data"]).get("bling_product_id")
            if source:
                origin[str(source)] = row["sku"]
    by_id = {}
    for p in products:
        bid = str(p.get("bling_product_id") or "")
        if not bid or bid not in origin or not str(p.get("sku") or "").strip():
            continue
        rank = (str(p.get("situacao") or "").upper() == "A", str(p.get("updated_at") or ""))
        if bid not in by_id or rank > by_id[bid][0]:
            by_id[bid] = (rank, p)
    for bid, (_, p) in sorted(by_id.items()):
        here, there = origin[bid], p["sku"].strip()
        if here.lower() == there.lower():
            continue
        try:
            erp.command(
                f"catalog-follow-v1:rename:{bid}:{there}",
                "catalog.follow.rename",
                {"from": here, "to": there, "bling_product_id": bid},
                actor="cadastro do Bling",
            )
            report["renamed"][here] = there
        except ERPError as error:
            report["refused"][here] = error.message[:80]
            if error.message.startswith("SKU já cadastrado:"):
                log.warning(
                    "cadastro do Bling: troca de código %s → %s não seguida: %s "
                    "(só muda maiúscula/minúscula ou espaço nas pontas)",
                    here,
                    there,
                    error.message,
                )
    return report


def follow_status(erp, products):
    """Bling's situation onto the products already here; any row active keeps it active."""
    from app.erp_local import bling_mirror, product_details

    report = {"changed": 0, "refused": {}}
    with erp.connection() as db:
        if bling_mirror.stock_stopped(db):
            return {"state": "stopped"}
        origin = {}
        for row in db.execute("SELECT sku,data FROM catalog_origin"):
            source = json.loads(row["data"]).get("bling_product_id")
            if source:
                origin[str(source)] = row["sku"]
        status = {sku: product_details.details(db, sku)["status"] for sku in origin.values()}
        own = kept(db)
    letters, stamps = {}, {}
    for p in products:
        bid = str(p.get("bling_product_id") or "")
        letter = str(p.get("situacao") or "").upper()
        if bid in origin and letter in FOLLOWED:
            letters.setdefault(bid, set()).add(letter)
            stamps[bid] = max(stamps.get(bid, ""), str(p.get("updated_at") or ""))
    for bid, found in sorted(letters.items()):
        letter = "A" if "A" in found else sorted(found)[0]
        sku, wanted = origin[bid], FOLLOWED[letter]
        if status.get(sku) in {wanted, "deleted"} or (sku, "status") in own:
            continue
        try:
            erp.command(
                f"catalog-follow-v1:status:{bid}:{wanted}:{stamps[bid][:26]}",
                "catalog.follow.status",
                {"sku": sku, "status": wanted, "source_status": letter},
                actor="cadastro do Bling",
            )
            report["changed"] += 1
        except ERPError as error:
            report["refused"][sku] = error.message[:80]
    return report


def follow_names(erp, products):
    """Bling's name and cost onto the products already here. When DaVinci's copy has the same
    Bling product twice, the active row changed last wins."""
    import hashlib

    from app.erp_local import bling_mirror

    report = {"changed": 0, "costs": 0, "refused": {}}
    with erp.connection() as db:
        if bling_mirror.stock_stopped(db):
            return {"state": "stopped"}
        origin = {}
        for row in db.execute("SELECT sku,data FROM catalog_origin"):
            source = json.loads(row["data"]).get("bling_product_id")
            if source:
                origin[str(source)] = row["sku"]
        names = {r["sku"]: r["name"] for r in db.execute("SELECT sku,name FROM products")}
        costs = {
            r["sku"]: _decimal(r["cost_price"])
            for r in db.execute("SELECT sku,cost_price FROM product_pricing")
        }
        own = kept(db)
    wanted = {}
    for p in products:
        bid = str(p.get("bling_product_id") or "")
        if bid not in origin:
            continue
        rank = (str(p.get("situacao") or "").upper() == "A", str(p.get("updated_at") or ""))
        if bid not in wanted or rank > wanted[bid][0]:
            wanted[bid] = (rank, p)
    for bid, (_, p) in sorted(wanted.items()):
        sku = origin[bid]
        name = (p.get("name") or "").strip()
        cost = _decimal(p.get("bling_cost_price"))
        changes = []
        if name and len(name) <= 300 and names.get(sku) != name and (sku, "name") not in own:
            changes.append(("name", "catalog.follow.name", {"sku": sku, "name": name}, name))
        if cost is not None and cost >= 0 and costs.get(sku) != cost and (sku, "cost") not in own:
            payload = {"sku": sku, "cost_price": str(cost)}
            changes.append(("cost", "catalog.follow.cost", payload, str(cost)))
        for what, kind, payload, value in changes:
            digest = hashlib.sha256(value.encode()).hexdigest()[:16]
            try:
                erp.command(
                    f"catalog-follow-v1:{what}:{bid}:{digest}",
                    kind,
                    payload,
                    actor="cadastro do Bling",
                )
                report["changed" if what == "name" else "costs"] += 1
            except ERPError as error:
                report["refused"][sku] = error.message[:80]
    return report


def follow_structures(erp, products, components):
    """Bling's kit compositions onto the kits already here, while Bling owns the catalog
    (Novos procedimentos 11, item 1: simple and composite as in Bling). Until now only a new kit
    came in; a part changed later in Bling stayed old here (dg048.ra kit with .pi parts, 23/11).
    A kit with a part not here yet waits for the next round."""
    import hashlib

    from app.erp_local import bling_mirror, product_structures

    report = {"changed": 0, "waiting": {}, "refused": {}}
    with erp.connection() as db:
        if bling_mirror.stock_stopped(db):
            return {"state": "stopped"}
        origin = {}
        for row in db.execute("SELECT sku,data FROM catalog_origin"):
            source = json.loads(row["data"]).get("bling_product_id")
            if source:
                origin[str(source)] = row["sku"]
        kits = {r["sku"]: dict(r) for r in db.execute("SELECT * FROM products WHERE kind='kit'")}
        own = kept(db)
    kits_in_bling = {
        str(p["bling_product_id"])
        for p in products
        if p.get("bling_product_id") and p.get("situacao") == "A" and p.get("formato") == "E"
    }
    parts_of = {}
    for c in components:
        parts_of.setdefault(str(c["kit_bling_product_id"]), []).append(c)
    for bid in sorted(kits_in_bling & set(parts_of)):
        sku = origin.get(bid)
        if not sku or sku not in kits or (sku, "structure") in own:
            continue
        wanted, unknown = {}, False
        for c in parts_of[bid]:
            part = origin.get(str(c["component_bling_product_id"]))
            quantity = _decimal(c.get("quantity"))
            if not part or quantity is None or quantity <= 0:
                unknown = True
                break
            wanted[part] = wanted.get(part, Decimal(0)) + quantity
        if unknown:
            report["waiting"][sku] = "peça fora do catálogo"
            continue
        with erp.connection() as db:
            current = product_structures.details(db, kits[sku])
        have = {c["sku"]: _decimal(c["quantity"]) for c in current["components"]}
        if have == wanted:
            continue
        parts = [{"sku": k, "quantity": str(v)} for k, v in sorted(wanted.items())]
        digest = hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]
        try:
            erp.command(
                f"catalog-follow-v1:structure:{bid}:{digest}",
                "product.structure.save",
                {
                    "sku": sku,
                    "version": current["version"],
                    "components": parts,
                    "reason": "Composição igual à do Bling",
                },
                actor="cadastro do Bling",
            )
            report["changed"] += 1
        except ERPError as error:
            report["refused"][sku] = error.message[:80]
    return report


def follow(erp, products, components):
    """One pass over DaVinci's mirror of Bling: what came in, and what a person must look at.
    Once a store is switched the catalog is the ERP's: nothing more comes from Bling."""
    from app.erp_local import bling_mirror

    report = {"created": 0, "refused": {}, "renamed": {}}
    with erp.connection() as db:
        if bling_mirror.stock_stopped(db):
            return {"state": "stopped"}
        origin = {}
        for row in db.execute("SELECT sku,data FROM catalog_origin"):
            source = json.loads(row["data"]).get("bling_product_id")
            if source:
                origin[str(source)] = row["sku"]
        # M-130: the codes here, as stored and as the duplicate check compares them.
        codes = sorted(r[0] for r in db.execute("SELECT sku FROM products"))
    exact = set(codes)
    by_key = {}
    for code in codes:
        by_key.setdefault(sku_key(code), code)
    by_id = {str(p.get("bling_product_id")): p for p in products if p.get("bling_product_id")}
    # A code changed in Bling for a product already here (b028.24 → z002800.mala, 12/11/2026) is
    # reported, not applied: the code is the key of balances, movements, kits and fiscal data, so
    # a person decides before anything is renamed.
    for bid, here in origin.items():
        there = str((by_id.get(bid) or {}).get("sku") or "").strip()
        if there and there.lower() != here.lower():
            report["renamed"][here] = there
    parts_of = {}
    for c in components:
        parts_of.setdefault(str(c["kit_bling_product_id"]), []).append(c)
    active = [p for p in by_id.values() if p.get("situacao") == "A" and p.get("sku")]
    # Simple products first, so a new kit finds its parts already here.
    for p in sorted(active, key=lambda p: p.get("formato") == "E"):
        bid, sku = str(p["bling_product_id"]), origin.get(str(p["bling_product_id"]))
        try:
            if sku is None:
                wanted = p["sku"].strip()
                twin = by_key.get(sku_key(wanted))
                if wanted not in exact and twin is not None:
                    # M-130: no second product, nothing taken into the one here; the pass goes on.
                    log.warning(
                        "cadastro do Bling: código %s (produto %s do Bling) não entra: já existe "
                        "%s (só muda maiúscula/minúscula ou espaço nas pontas)",
                        p["sku"],
                        bid,
                        twin,
                    )
                    report["refused"][p["sku"]] = f"SKU já cadastrado: {twin}."[:80]
                    continue
                kit = p.get("formato") == "E"
                if not kit and "+" in p["sku"]:
                    raise ERPError("catalog_follow", "combo sem peças no Bling")
                parts = []
                for c in parts_of.get(bid, []) if kit else []:
                    part = origin.get(str(c["component_bling_product_id"]))
                    if not part:
                        raise ERPError("catalog_follow", "peça fora do catálogo")
                    parts.append({"sku": part, "quantity": str(_decimal(c["quantity"]))})
                if kit and not parts:
                    raise ERPError("catalog_follow", "kit sem peças no espelho")
                erp.command(
                    f"catalog-follow-v1:add:{bid}",
                    "catalog.follow.add",
                    {
                        "sku": p["sku"].strip(),
                        "name": p.get("name") or p["sku"],
                        "kit": kit,
                        "components": parts,
                        # M-490: still sent (same payload, same key) and ignored by _add.
                        "price": p.get("price"),
                        "cost_price": p.get("bling_cost_price") or p.get("cost_price"),
                        "origin": {
                            "source_id": p.get("id"),
                            "bling_product_id": p["bling_product_id"],
                            "sellable": True,
                            "catalog_state": "ready",
                            "stock_state": "unknown",
                            "stock_basis": "catalog_follow",
                            "source_status": p.get("situacao"),
                            "source_updated_at": p.get("updated_at"),
                        },
                    },
                    actor="cadastro do Bling",
                )
                origin[bid] = wanted
                exact.add(wanted)
                by_key.setdefault(sku_key(wanted), wanted)
                report["created"] += 1
        except ERPError as error:
            report["refused"][p["sku"]] = error.message[:80]
    return report
