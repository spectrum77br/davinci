"""What DaVinci's Tabela de Preços says of each product, and the result of every cost change.

Novos procedimentos 11 (15/11/2026): the stock control holds, beside name, code, cost and
measures, the Tabela de Preços information: department, EAN, model and certificate (Anatel or
Inmetro), warranty, product and packaging photos and the stock priority. While DaVinci keeps that
table it is read from its copy (`reference_rows`, kind `pricing`, one row per product line such as
"dg052,dg053,dg054"); a SKU finds the most specific line that lists it: its whole code (a
kit line), its code before "+" (Mala's size "b005.20", Eletro's voltage "uaf001m1.110") or
else its family code (dg053.sp → dg053). M-71 (26/11/2026): before, only the family was
tried, so "b005.20" showed the EAN of the "b005" line and "uaf001m1.110" found no line.

M-69/M-71 (26/11/2026): the certificate is linked to products by the SKU column of DaVinci's
Importação › Certificações (`certificate_skus`, one row per family). A product shows the
certificate of its family there and, when the family is not listed, the one stored on its
Tabela de Preços line. It also shows the certificate's end date ("Validade", dd/mm/aaaa) and
the line id (`pricing_id`).

M-142 (28/11/2026): the product screen also chooses the certificate, writing the same SKU column;
unchecking it stores the family as "none" (a `certificate_skus` row with `certificate_id` null and
no certificate fields): that product shows no certificate even when its line has one stored. A
product WITHOUT a Tabela de Preços line now shows the certificate of its family too (only the
certificate fields; `pricing_id` stays "" and `line` None, so "has a line" = `pricing_id`). The
model comes from the certificate only when it has a number and a model; otherwise the line's model
(the model typed on the product screen lives in DaVinci, /api/produto-regras, not in this copy).
M-529 replaced the line's model by the Mala product's Produto modelo (below).

M-293 (02/12/2026): the stock priority is no longer the line's (the Tabela de Preços column stopped
counting in DaVinci). The tab shows the product's own Prioridade, chosen in DaVinci's Estoque and
copied as `priorities` (one row per number without the lot): `priority` = "sp" for a simple product
in a sale lot whose number has a priority other than its own lot; "" for a kit, a code without a
sale lot (.us, .cd, none) or the product already in that lot (DaVinci's rule, services/
produto_prioridade).

M-529 (06/12/2026), Mala: the line's Modelo (ABS, PP…) stopped being typed in DaVinci's Vendas and
is no longer a reserve here. Without the certificate's model, a Mala product shows its own Produto
modelo (DaVinci's product screen: produto_regras.produto_modelo_id → the name in Cadastros ›
Produtos, type "Modelo"), copied as `product_models` (one row per number without the shipping tag,
"b001.12" → "M2 Lisa"); the number is found with the shipping tags kept in the ERP
(tags_envio.lidas, numero.numero). Celular and Eletro keep only the certificate's model (their
lines never had a Modelo).

Every cost change of a simple product is kept with its result: (new cost − previous cost) × the
physical quantity in all depots at that moment (item 5: 10 units from 100 to 120 = +200,00).
"""

import json
import re
import sqlite3
from decimal import Decimal, InvalidOperation

from app.erp_local import quem_fez
from app.erp_local.stock_families import SALE_LOTS, lot

SCHEMA = """
CREATE TABLE IF NOT EXISTS cost_changes (
 id INTEGER PRIMARY KEY AUTOINCREMENT, operation_key TEXT NOT NULL, sku TEXT NOT NULL,
 cost_from TEXT NOT NULL, cost_to TEXT NOT NULL, quantity TEXT NOT NULL, result TEXT NOT NULL,
 actor TEXT NOT NULL, created_at TEXT NOT NULL);
"""
DEPARTMENTS = {"celular": "Celular", "mala": "Mala", "eletro": "Eletro"}


def family(sku):
    return str(sku or "").split("+")[0].split(".")[0].strip().lower()


def _codes(value):
    return [c.strip().lower() for c in str(value or "").split(",") if c.strip()]


def _ean_for(raw, code):
    """The line's EAN field holds one EAN or "dg052: 7908…, dg053: 7908…"."""
    text = str(raw or "").strip()
    if ":" not in text:
        return text
    for part in text.split(","):
        name, _, value = part.partition(":")
        if name.strip().lower() == code:
            return value.strip()
    return ""


class Lines(dict):
    """code → Tabela de Preços line, plus `certificates`: family → the certificate of DaVinci's
    Certificações SKU column (M-69), `priorities` (M-293): number without the lot → the
    product's priority lot ("sp"), `models` (M-529): number without the shipping tag → the
    product's Produto modelo, and `tags`: the shipping tags that find that number. A plain dict
    still works with `for_sku` (no SKU column, no priority, no Produto modelo)."""

    def __init__(self, *args, certificates=None, priorities=None, models=None, tags=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.certificates = certificates or {}
        self.priorities = priorities or {}
        self.models = models or {}
        self.tags = tuple(tags or ())


def is_active(line):
    """M-526: the line is active. A copy taken before M-526 has no `is_active` (it brought only
    the lines as they were): active."""
    return line.get("is_active") is not False


def index(db, so_linhas=False):
    """code → line. M-526 (06/12/2026): the ACTIVE line that lists a code wins; an inactive line
    (it lost all its products and keeps its old codes) is used only for a code no active line lists
    — the product that left the sale keeps the EAN, warranty, photos and department of its last
    line (DaVinci's nf_emissao_gerar does the same: active before inactive). Among lines of the same
    kind, the last one in the copy (by id) wins, as before. DaVinci's server finds the same line
    (services/importacao_estoque.indice_de_linhas).

    16/12/2026: `so_linhas` = only the lines (the same code → line, the same winner), without the
    certificates, priorities and Produto modelo — enough for `pricing_id` (for_sku), ~0.1 s less
    on the production copy (stock_consult.regras_dos_pedidos)."""
    try:
        rows = db.execute(
            "SELECT kind,data FROM reference_rows WHERE kind='pricing'"
            if so_linhas
            else "SELECT kind,data FROM reference_rows "
            "WHERE kind IN ('pricing','certificate_skus','priorities','product_models')"
        ).fetchall()
    except sqlite3.OperationalError:
        return Lines()
    out = Lines()
    inactive = {}
    priorities = []
    for kind, data in rows:
        item = json.loads(data)
        if kind == "certificate_skus":
            code = family(item.get("sku"))
            if code:
                out.certificates[code] = item
            continue
        if kind == "priorities":
            priorities.append(item)
            continue
        if kind == "product_models":
            number = str(item.get("sku") or "").strip().lower()
            name = str(item.get("model") or "").strip()
            if number and name:
                out.models[number] = name
            continue
        target = out if is_active(item) else inactive
        for code in _codes(item.get("sku")):
            target[code] = item
    for code, item in inactive.items():
        out.setdefault(code, item)
    if priorities:
        # The robot's own reading (also a copy taken before M-293, one row per line).
        from app.erp_local.stock_priority import map_from_rows

        mapping = map_from_rows(priorities)
        out.priorities = {base: lot_ for base, lot_ in mapping.items() if lot_ in SALE_LOTS}
    if out.models:
        # M-529: the shipping tags that find the product's number (as DaVinci's sku_base).
        from app.erp_local import tags_envio

        out.tags = tags_envio.lidas(db)
    return out


def _product_model(lines, sku):
    """M-529: the product's Produto modelo, by its number without the shipping tag of each part
    ("b001.12.ci" → "b001.12"; a kit "b001.20.ci+a075.ci" → "b001.20+a075"); "" without one, with a
    copy taken before M-529 or with a plain dict."""
    models = getattr(lines, "models", None) or {}
    if not models:
        return ""
    from app.erp_local.numero import numero

    return models.get(numero(sku, getattr(lines, "tags", ()))) or ""


def _priority(lines, sku):
    """M-293: the product's priority lot ("sp"), by DaVinci's rule (services/produto_prioridade):
    only a simple code in a sale lot; "" for a kit, .us, .cd, no lot or the product already in that
    lot. Never the line's old column."""
    priorities = getattr(lines, "priorities", None) or {}
    code = str(sku or "").strip().lower()
    if not priorities or not code or "+" in code:
        return ""
    current = lot(code)
    if current not in SALE_LOTS:
        return ""
    target = priorities.get(code[: -(len(current) + 1)]) or ""
    return "" if target == current else target


# O nome do certificado como a tela mostra (o DaVinci grava em minúsculas).
# Anvisa entrou com a M-68 (26/11/2026), só manual.
CERTIFICATE_NAMES = {
    "anatel": "Anatel",
    "inmetro": "Inmetro",
    "anvisa": "Anvisa",
    "isento": "Isento",
}


def _br_date(value):
    """ "2028-02-20" (or a timestamp starting with it) → "20/02/2028"; anything else → ""."""
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(value or ""))
    return f"{match[3]}/{match[2]}/{match[1]}" if match else ""


def _line_code(lines, sku):
    """The most specific code a line lists: the whole SKU (a kit line lists
    "b005.20+a075+bp003+a076"), then the SKU before "+" ("b005.20", Mala's size line;
    "uaf001m1.110", Eletro's voltage), then the family ("dg053.sp" → dg053, as before)."""
    whole = str(sku or "").strip().lower()
    for code in (whole, whole.split("+")[0].strip()):
        if code in lines:
            return code
    return family(sku)


def _is_none(row):
    """M-142: a family unchecked on the product screen (no certificate, not even the line's). An old
    copy (before M-142) has no `certificate_id` key: its rows are real links."""
    return "certificate_id" in row and not row.get("certificate_id")


def _certificate_fields(source):
    certificate = str(source.get("certificate") or "").strip().lower()
    number = source.get("certificate_number") or ""
    model = str(source.get("certificate_model") or "").strip()
    return {
        "certificate": CERTIFICATE_NAMES.get(certificate, certificate),
        "certificate_number": number,
        "certificate_valid_until": _br_date(source.get("certificate_valid_until")),
        # M-142: the certificate's model only with a number (then the product screen locks it).
        "certificate_model": model if str(number).strip() and model else "",
    }


def for_sku(lines, sku):
    code = _line_code(lines, sku)
    line = lines.get(code)
    # M-69: the Certificações SKU column first (by family: the certificate covers every tag and
    # voltage); a family unchecked on the product screen (M-142) has none; else the certificate
    # stored on the line.
    linked = getattr(lines, "certificates", {}).get(family(sku))
    if not line:
        # M-142: no line, but the family has a certificate → the certificate fields only.
        if not linked or _is_none(linked):
            return None
        cert = _certificate_fields(linked)
        return {
            "line": None,
            "line_name": None,
            "pricing_id": "",
            "department": "",
            "ean": "",
            "certificate": cert["certificate"],
            "certificate_number": cert["certificate_number"],
            "certificate_valid_until": cert["certificate_valid_until"],
            "model": cert["certificate_model"],
            "warranty_months": None,
            "priority": _priority(lines, sku),
            "photos_url": "",
            "packaging_url": "",
        }
    cert = _certificate_fields(linked or line)
    return {
        "line": line.get("sku"),
        "line_name": line.get("name"),
        "pricing_id": line.get("id") or "",
        "department": DEPARTMENTS.get(str(line.get("department") or ""), ""),
        "ean": _ean_for(line.get("ean"), code),
        "certificate": cert["certificate"],
        "certificate_number": cert["certificate_number"],
        "certificate_valid_until": cert["certificate_valid_until"],
        # M-529 (06/12/2026): the line's Modelo is no longer a reserve. Without the certificate's
        # model, a Mala product shows its Produto modelo; Celular and Eletro, nothing.
        "model": cert["certificate_model"]
        or (_product_model(lines, sku) if line.get("department") == "mala" else ""),
        "warranty_months": line.get("warranty_months"),
        # M-293: the product's priority (DaVinci's Estoque), not the line's old column.
        "priority": _priority(lines, sku),
        "photos_url": _safe_url(line.get("photos_url")),
        "packaging_url": _safe_url(line.get("packaging_url")),
    }


def _safe_url(value):
    text = str(value or "").strip()
    return text if re.match(r"^https://", text) else ""


def _decimal(value):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def gaps(db):
    """Active simple products the Tabela de Preços does not cover yet (Novos procedimentos 11,
    item 2) or that have no department (13, item 3: every product has a revenue category). M-617
    item 6 (07/12/2026): a product deleted in the register (the Estoque › Produtos bin or the API,
    product_details status "deleted") is not listed, nor counted."""
    try:
        rows = db.execute(
            "SELECT p.sku,p.name FROM r_products p JOIN r_catalog_origin c ON c.sku=p.sku "
            "LEFT JOIN r_product_details d ON d.sku=p.sku "
            "WHERE p.kind='simple' AND json_extract(c.data,'$.sellable')=1 "
            "AND COALESCE(json_extract(d.data,'$.status'),'active')<>'deleted' ORDER BY p.sku"
        ).fetchall()
    except sqlite3.OperationalError:
        return {"active": 0, "no_line": [], "no_department": []}
    lines = index(db)
    no_line, no_department = [], []
    for sku, name in rows:
        found = for_sku(lines, sku)
        # M-142: a product without a line may still carry its certificate (pricing_id "").
        if not found or not found["pricing_id"]:
            no_line.append({"sku": sku, "name": name, "family": family(sku)})
        elif not found["department"]:
            no_department.append({"sku": sku, "name": name, "line": found["line"]})
    return {"active": len(rows), "no_line": no_line, "no_department": no_department}


def record_cost_change(erp, db, key, sku, before, after, actor):
    """Kept only for a simple product whose cost really changed and had a cost before."""
    old, new = _decimal(before), _decimal(after)
    if old is None or new is None or old == new:
        return None
    kind = db.execute("SELECT kind FROM products WHERE sku=?", (sku,)).fetchone()
    if not kind or kind[0] != "simple":
        return None
    db.execute(SCHEMA)  # not executescript: it commits the save halfway (M-355: all or nothing)
    quantity = sum(
        (Decimal(r[0]) for r in db.execute("SELECT physical FROM balances WHERE sku=?", (sku,))),
        Decimal(0),
    )
    result = ((new - old) * quantity).quantize(Decimal("0.01"))
    db.execute(
        "INSERT INTO cost_changes(operation_key,sku,cost_from,cost_to,quantity,result,actor,"
        "created_at) VALUES (?,?,?,?,?,?,?,?)",
        (key, sku, str(old), str(new), str(quantity), str(result), actor, erp.now()),
    )
    return {
        "sku": sku,
        "from": str(old),
        "to": str(new),
        "quantity": str(quantity),
        "result": str(result),
    }


def cost_changes(db, limit=500):
    try:
        rows = db.execute(
            "SELECT * FROM cost_changes ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    quem = quem_fez.tradutor(db)  # M-957: who, by name (the table keeps the key)
    return [{**dict(r), "actor": quem(r["actor"])} for r in rows]


def cost_changes_csv(db):
    """The summary DaVinci's Importação will read: one line per change, result in reais."""
    lines = ["data;sku;custo_anterior;custo_novo;quantidade;resultado;quem"]
    for r in reversed(cost_changes(db, limit=100000)):
        cells = [
            r["created_at"],
            r["sku"],
            r["cost_from"],
            r["cost_to"],
            r["quantity"],
            r["result"],
            r["actor"],
        ]
        lines.append(";".join(_cell(c) for c in cells))
    return "\n".join(lines) + "\n"


def _cell(value):
    text = str(value).replace(";", ",").replace("\n", " ")
    return "'" + text if text[:1] in "=+-@" and not re.match(r"^-?\d", text) else text


def listings(db, sku):
    """Novos procedimentos 11, item 4: the listings linked to this product in each store, as
    DaVinci keeps them (Bling's "Vínculos com lojas")."""
    try:
        rows = {
            kind: [
                json.loads(r[0])
                for r in db.execute("SELECT data FROM reference_rows WHERE kind=?", (kind,))
            ]
            for kind in ("products", "links", "integrations")
        }
    except sqlite3.OperationalError:
        return []
    wanted = str(sku).strip().lower()
    ids = {p["id"] for p in rows["products"] if str(p.get("sku") or "").strip().lower() == wanted}
    stores = {i["id"]: i for i in rows["integrations"]}
    out = []
    for link in rows["links"]:
        if link.get("product_id") not in ids or link.get("platform") == "bling":
            continue
        store = stores.get(link.get("integration_id")) or {}
        out.append(
            {
                "channel": link.get("platform"),
                "store": store.get("name") or "",
                "archived": bool(store.get("archived_at")),
                "listing": link.get("external_id"),
                "variation": link.get("variation_id") or "",
                "listing_sku": link.get("external_sku") or "",
                "title": link.get("listing_title") or "",
                "stock": link.get("stock"),
                "price": link.get("price"),
                "sync": link.get("last_sync_status") or "",
                "synced_at": link.get("last_sync_at"),
            }
        )
    return sorted(out, key=lambda r: (r["channel"] or "", r["store"], str(r["listing"])))
