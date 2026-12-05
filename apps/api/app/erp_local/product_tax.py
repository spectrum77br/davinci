"""Versioned product tax registration, not a tax calculation or NF-e issuer.

Mirrors the product fields observed in the Bling form that are still used: origin and NCM
(M-489). Syntactic validation does not verify current NCM tables, regime, rates, tax treatment or
reform rules. Unspecified values stay unknown and are never defaulted to national/0.
"""

import json
import re

from app.erp_local.core import ERPError, dumps, text

SCHEMA = """
CREATE TABLE IF NOT EXISTS product_tax (
 sku TEXT PRIMARY KEY REFERENCES products(sku), version INTEGER NOT NULL,
 data TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS product_tax_history (
 sku TEXT REFERENCES products(sku), version INTEGER NOT NULL, data TEXT NOT NULL,
 reason TEXT NOT NULL, operation_key TEXT REFERENCES events(operation_key), created_at TEXT,
 PRIMARY KEY(sku,version));
"""
COMMANDS = {"product.tax.save"}
FIELDS = {"origin", "ncm"}
# M-489 (05/12/2026, the owner: CEST and the approximate tax "Não estamos utilizando essas
# informações para faturamento. Pode fluir."; the other ten: "pode apagar"): the 12 tax fields with
# no use left the product. Arriving in a save (an old product, Clonar, a screen or a robot) they are
# ignored in silence: nothing is stored and nothing is refused. Never returned by `details`,
# `snapshot` or `history`; what a row not cleaned yet has stored stays as it is (`apply`) until
# limpar_campos_m489 takes it. Only origin and NCM stay.
REMOVED_FIELDS = frozenset(
    {
        "item_type",
        "additional_info",
        "cofins_fixed_value",
        "pis_fixed_value",
        "icms_st_retention_base",
        "icms_st_retention_value",
        "icms_substitute_value",
        "tipi_exception",
        "service_code",
        "product_group",
        "cest",
        "approximate_tax_percent",
    }
)


def empty():
    return {"origin": None, "ncm": ""}


def without_removed(data):
    """The tax data as the ERP reads it now: without the 12 fields that left (M-489)."""
    return {k: v for k, v in data.items() if k not in REMOVED_FIELDS}


def normalize(raw):
    if not isinstance(raw, dict) or set(raw) - FIELDS - REMOVED_FIELDS:
        raise ERPError("product_tax_fields", "Campos do cadastro fiscal não reconhecidos.")
    data = {**empty(), **without_removed(raw)}
    origin = data["origin"]
    if origin not in (None, "") and (type(origin) is not str or origin not in set("012345678")):
        raise ERPError("product_tax_origin", "Escolha a origem informada para o produto.")
    data["origin"] = origin if origin != "" else None
    value = data["ncm"]
    if not isinstance(value, str) or len(value) > 16:
        raise ERPError("product_tax_code", "Código fiscal precisa ser texto.")
    value = re.sub(r"[.\s]", "", value)
    if value and (not re.fullmatch(r"[0-9]+", value) or len(value) not in {2, 8}):
        raise ERPError("product_tax_code", "Confira o formato do NCM.")
    data["ncm"] = value
    return data


def details(db, sku):
    row = db.execute("SELECT version,data FROM product_tax WHERE sku=?", (sku,)).fetchone()
    return (
        {"version": row["version"], "data": without_removed(json.loads(row["data"]))}
        if row
        else {"version": 0, "data": empty()}
    )


def snapshot(db):
    return {
        r["sku"]: {"version": r["version"], "data": without_removed(json.loads(r["data"]))}
        for r in db.execute("SELECT * FROM product_tax")
    }


def history(db, sku):
    # M-489: the removed fields stay in the stored versions (the record), but are not shown.
    return [
        {**dict(r), "data": without_removed(json.loads(r["data"]))}
        for r in db.execute(
            "SELECT version,data,reason,created_at FROM product_tax_history "
            "WHERE sku=? ORDER BY version DESC LIMIT 20",
            (sku,),
        )
    ]


def apply(erp, db, key, payload):
    if not isinstance(payload, dict) or set(payload) != {"sku", "version", "data", "reason"}:
        raise ERPError("product_tax_fields", "Informe produto, versão, dados fiscais e motivo.")
    sku = erp.product(db, payload["sku"])["sku"]
    current = details(db, sku)
    if type(payload["version"]) is not int or payload["version"] != current["version"]:
        raise ERPError("product_tax_version", "O cadastro fiscal mudou. Atualize a tela.", 409)
    if not isinstance(payload["data"], dict):
        raise ERPError("product_tax_fields", "Dados fiscais não reconhecidos.")
    data = normalize({**current["data"], **payload["data"]})
    # M-489: a row not cleaned yet keeps the removed fields it has, as they are (never shown, never
    # changed by a save): only limpar_campos_m489 takes them, with its copy. The history gets the
    # same data, as always (release checks the last version against the row).
    row = db.execute("SELECT data FROM product_tax WHERE sku=?", (sku,)).fetchone()
    if row:
        data = {**data, **{k: v for k, v in json.loads(row[0]).items() if k in REMOVED_FIELDS}}
    reason = text(payload["reason"], "motivo do cadastro fiscal", 500)
    version = current["version"] + 1
    db.execute(
        "INSERT INTO product_tax VALUES (?,?,?,?) ON CONFLICT(sku) DO UPDATE SET "
        "version=excluded.version,data=excluded.data,updated_at=excluded.updated_at",
        (sku, version, dumps(data), erp.now()),
    )
    db.execute(
        "INSERT INTO product_tax_history VALUES (?,?,?,?,?,?)",
        (sku, version, dumps(data), reason, key, erp.now()),
    )
    return {
        "sku": sku,
        "tax_version": version,
        "classification_verified": False,
        "external_writes": False,
    }
