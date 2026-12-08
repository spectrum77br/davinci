"""Novos procedimentos 11, 12 e 2/6: Tabela de Preços no produto, custo, vínculos, situações."""

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.erp_local import bling_compat, price_table
from app.erp_local import reference as reference_module
from app.erp_local.api import create_app
from app.erp_local.reference import FIELDS

LINE = {
    "id": "l1",
    "sku": "dg052,dg053,dg054",
    "name": "uranyx A17 pro max 12.128",
    "department": "celular",
    "model": None,
    "ean": "dg052: 7908855913182, dg053: 7908855913175",
    "warranty_months": 12,
    "priority": "sp",
    "photos_url": "https://mega.nz/folder/abc",
    "packaging_url": "javascript:alert(1)",
    "certificate": "anatel",
    "certificate_number": "07197-26-18234",
    "certificate_model": "A17 Pro Max",
    "certificate_valid_until": "2028-07-30",
    "updated_at": "2026-11-16T10:00:00+00:00",
}


def reference(erp, **kinds):
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL,"
            " search TEXT NOT NULL, PRIMARY KEY(kind,id))"
        )
        for kind, rows in kinds.items():
            for row in rows:
                db.execute(
                    "INSERT OR REPLACE INTO reference_rows VALUES (?,?,?,'')",
                    (kind, str(row["id"]), json.dumps(row)),
                )


def update(erp, key, **fields):
    with erp.connection() as db:
        version = db.execute(
            "SELECT version FROM product_details WHERE sku='demo.aparelho'"
        ).fetchone()
    payload = {"sku": "demo.aparelho", "version": version[0] if version else 0, "data": fields}
    return erp.command(key, "product.update", payload, actor="ana")


def test_a_sku_finds_its_price_table_line_by_family(erp):
    reference(erp, pricing=[LINE])
    with erp.connection() as db:
        lines = price_table.index(db)
    info = price_table.for_sku(lines, "dg053.sp")
    assert info["department"] == "Celular" and info["ean"] == "7908855913175"
    assert info["certificate"] == "Anatel" and info["certificate_number"] == "07197-26-18234"
    assert info["model"] == "A17 Pro Max" and info["warranty_months"] == 12
    # M-293 (02/12/2026): the line's old column ("priority": "sp") no longer counts.
    assert info["priority"] == "" and info["photos_url"].startswith("https://")
    assert info["packaging_url"] == ""
    assert price_table.for_sku(lines, "dg054.pi+a001.pi")["ean"] == ""
    assert price_table.for_sku(lines, "b026.12") is None
    snapshot = {p["sku"]: p for p in erp.snapshot()["products"]}
    assert snapshot["demo.aparelho"]["price_table"] is None


def test_the_priority_is_the_products_own_never_the_lines_old_column(erp):
    """M-293 (02/12/2026): the tab shows the product's Prioridade, chosen in DaVinci's Estoque
    (`priorities`: one row per number without the lot), by DaVinci's rule (services/
    produto_prioridade): only a simple code in a sale lot, and "" when the product is already in
    that lot. The line's old column (LINE says "sp" for the whole A17) never counts."""
    rows = [
        {"id": "dg052", "sku": "dg052", "priority": "sp"},
        {"id": "dg053", "sku": "dg053", "priority": "ra"},
        {"id": "a017", "sku": "a017", "priority": "us"},  # never a priority (DaVinci refuses it)
    ]
    certificate_only = {
        "id": "dg115",
        "sku": "dg115",
        "certificate": "anatel",
        "certificate_number": "1",
        "certificate_model": "USM003",
    }
    reference(erp, pricing=[LINE], priorities=rows, certificate_skus=[certificate_only])
    rows.append({"id": "dg115", "sku": "dg115", "priority": "sp"})
    reference(erp, priorities=rows[-1:])
    with erp.connection() as db:
        lines = price_table.index(db)
    assert lines.priorities == {"dg052": "sp", "dg053": "ra", "dg115": "sp"}
    assert price_table.for_sku(lines, "dg052.ci")["priority"] == "sp"
    assert price_table.for_sku(lines, "DG052.PI")["priority"] == "sp"
    assert price_table.for_sku(lines, "dg053.sp")["priority"] == "ra"
    # Already in its priority lot, a kit, a used or CD code, no lot: "".
    assert price_table.for_sku(lines, "dg052.sp")["priority"] == ""
    assert price_table.for_sku(lines, "dg052.ci+a001.ci")["priority"] == ""
    assert price_table.for_sku(lines, "dg052.us")["priority"] == ""
    assert price_table.for_sku(lines, "dg052.cd")["priority"] == ""
    assert price_table.for_sku(lines, "dg052")["priority"] == ""
    # The line says "sp" for dg054, but the product has none.
    assert price_table.for_sku(lines, "dg054.ci")["priority"] == ""
    # A family with a certificate and no line still shows the product's priority.
    alone = price_table.for_sku(lines, "dg115.ci")
    assert alone["pricing_id"] == "" and alone["priority"] == "sp"
    # No `priorities` copy at all (a plain dict, or an ERP before the first sync): "".
    assert price_table.for_sku({"dg052": LINE}, "dg052.ci")["priority"] == ""


def test_an_old_priorities_copy_one_row_per_line_reads_the_same(erp):
    """A copy taken before M-293 (one row per Tabela de Preços line, sku = the SKU column) reads
    through the robot's own map_from_rows: same numbers, conflicts dropped."""
    old = [
        {"id": "l1", "sku": "dg052,dg053.ci,dg054", "priority": "sp"},
        {"id": "l2", "sku": "dg053", "priority": "ci"},  # dg053 in two lines, two lots: dropped
    ]
    reference(erp, priorities=old)
    with erp.connection() as db:
        lines = price_table.index(db)
    assert lines.priorities == {"dg052": "sp", "dg054": "sp"}
    assert price_table.for_sku(lines, "dg053.pi") is None  # no line, no certificate
    reference(erp, pricing=[LINE])
    with erp.connection() as db:
        lines = price_table.index(db)
    assert price_table.for_sku(lines, "dg054.ci")["priority"] == "sp"
    assert price_table.for_sku(lines, "dg053.pi")["priority"] == ""


def test_the_certificacoes_sku_column_comes_first_then_the_line(erp):
    """M-69/M-71 (26/11/2026): DaVinci links the certificate to the product by the SKU column of
    Importação › Certificações (the family, without the tag). The product shows that certificate,
    its number, model and end date ("Validade", dd/mm/aaaa); a family not in the column keeps the
    certificate stored on its line. pricing_id is the line's id."""
    usm001 = {
        "id": "dg053",
        "sku": "dg053",
        "certificate": "anatel",
        "certificate_number": "08215-25-18234",
        "certificate_model": "USM001",
        "certificate_valid_until": "2028-02-20",
    }
    reference(erp, pricing=[LINE], certificate_skus=[usm001])
    with erp.connection() as db:
        lines = price_table.index(db)
    assert set(lines.certificates) == {"dg053"}
    info = price_table.for_sku(lines, "dg053.sp")
    assert (info["certificate"], info["certificate_number"], info["model"]) == (
        "Anatel",
        "08215-25-18234",
        "USM001",
    )
    assert info["certificate_valid_until"] == "20/02/2028"
    assert info["pricing_id"] == "l1"
    # Same line, other family (not in the column): the line's own certificate.
    other = price_table.for_sku(lines, "dg052.ra")
    assert (other["certificate_number"], other["model"]) == ("07197-26-18234", "A17 Pro Max")
    assert other["certificate_valid_until"] == "30/07/2028"
    assert other["pricing_id"] == "l1" and other["ean"] == "7908855913182"
    # No certificate anywhere: empty, never "SEM GTIN" or None.
    bare = {
        "dg053": {
            **LINE,
            "certificate": None,
            "certificate_number": None,
            "certificate_model": None,
            "certificate_valid_until": None,
        }
    }
    info = price_table.for_sku(bare, "dg053.sp")
    assert (info["certificate"], info["certificate_number"], info["certificate_valid_until"]) == (
        "",
        "",
        "",
    )


def test_an_old_copy_without_the_new_fields_still_works(erp):
    """The ERP may still hold a copy taken before M-71: no certificate_skus, no end date."""
    old = {k: v for k, v in LINE.items() if k != "certificate_valid_until"}
    reference(erp, pricing=[old])
    with erp.connection() as db:
        lines = price_table.index(db)
    info = price_table.for_sku(lines, "dg053.sp")
    assert info["certificate"] == "Anatel" and info["certificate_valid_until"] == ""
    assert lines.certificates == {}
    # A plain dict (no SKU column at all) is still accepted.
    assert price_table.for_sku({"dg053": old}, "dg053.sp")["certificate_valid_until"] == ""


def test_the_active_line_wins_and_an_inactive_one_is_only_the_fallback(erp):
    """M-526 (06/12/2026): the copy brings every line with `is_active`. A line that lost all its
    products is deactivated and keeps its old codes: the ACTIVE line that lists a code wins, even
    when the inactive one comes later in the copy; a code no active line lists (a product that
    left the sale) still finds the inactive line — its EAN, warranty, photos and department
    ("is a phone": the sale order still asks for the IMEI), as DaVinci's server does."""
    old = {
        **LINE,
        "id": "l9",
        "sku": "dg054,dg900",
        "name": "A17 avulso",
        "ean": "dg054: 7908000000054, dg900: 7908000000900",
        "warranty_months": 6,
        "photos_url": "https://mega.nz/folder/velha",
        "is_active": False,
    }
    reference(erp, pricing=[{**LINE, "is_active": True}, old])
    with erp.connection() as db:
        lines = price_table.index(db)
    dg054 = price_table.for_sku(lines, "dg054.ci")
    assert (dg054["pricing_id"], dg054["ean"], dg054["warranty_months"]) == ("l1", "", 12)
    dg900 = price_table.for_sku(lines, "dg900.sp")
    assert (dg900["pricing_id"], dg900["ean"], dg900["warranty_months"]) == (
        "l9",
        "7908000000900",
        6,
    )
    assert (dg900["department"], dg900["photos_url"]) == ("Celular", "https://mega.nz/folder/velha")
    # Two inactive lines with the same code: the last one, as among active lines.
    newer = {**old, "id": "lz", "sku": "dg900", "warranty_months": 3}
    reference(erp, pricing=[newer])
    with erp.connection() as db:
        lines = price_table.index(db)
    assert price_table.for_sku(lines, "dg900.ci")["pricing_id"] == "lz"
    assert price_table.for_sku(lines, "dg054.ci")["pricing_id"] == "l1"


def test_a_copy_without_is_active_counts_every_line_as_active(erp):
    """While the ERP is being published, it may read the copy taken before M-526 (no `is_active`,
    and before it only active lines came): every line counts as active and the last one per code
    wins, as before."""
    old = {**LINE, "id": "l9", "sku": "dg054,dg900", "warranty_months": 6}
    reference(erp, pricing=[LINE, old])
    with erp.connection() as db:
        lines = price_table.index(db)
    assert price_table.for_sku(lines, "dg054.ci")["pricing_id"] == "l9"
    assert price_table.for_sku(lines, "dg053.ci")["pricing_id"] == "l1"
    assert price_table.is_active({}) and price_table.is_active({"is_active": None})
    assert not price_table.is_active({"is_active": False})


def _pricing_select_list():
    """The aliases the copy's query (reference.sql) gives the `pricing` list, split at the
    top-level commas of its SELECT."""
    sql = (Path(reference_module.__file__).with_name("reference.sql")).read_text()
    head = re.escape("'pricing',(SELECT coalesce(json_agg(t),'[]') FROM (")
    match = re.search(head + r"\s*SELECT (.*?)\n\s*FROM ", sql, re.S)
    assert match, "the pricing list left reference.sql"
    items, depth, current = [], 0, ""
    for char in match.group(1):
        depth += char == "("
        depth -= char == ")"
        if char == "," and depth == 0:
            items.append(current.strip())
            current = ""
        else:
            current += char
    items.append(current.strip())
    names = set()
    for item in items:
        alias = re.search(r"\bAS\s+(\w+)\s*$", item, re.I)
        names.add(alias.group(1) if alias else item.split(".")[-1].split("::")[0])
    return names, sql


def test_the_copy_query_brings_is_active_and_the_department_of_the_sale_category():
    """M-526: reference.sql brings every line (no WHERE on is_active) with `is_active`, exactly
    the curated fields; `department` = the line's old column or, empty (38 of 94 lines on
    06/12/2026 and every new line), the root of its Categoria de venda — celular, mala or eletro,
    the same values the old column holds. Without it the product went to "Cadastro a completar",
    the sale order asked an IMEI for a suitcase and Mala lost its model fallback."""
    names, sql = _pricing_select_list()
    assert names == FIELDS["pricing"]
    pricing = sql[sql.index("'pricing',") : sql.index("'certificate_skus',")]
    assert "is_active" in names and "WHERE p.is_active" not in pricing
    assert re.search(
        r"coalesce\(p\.department::text,\s*CASE WHEN r\.slug IN \('celular','mala','eletro'\) "
        r"THEN r\.slug END\) AS department",
        pricing,
    )
    assert "LEFT JOIN davinci.segments r ON r.id=coalesce(f.parent_id,f.id)" in pricing
    # The department the copy sends is one the ERP shows.
    assert set(price_table.DEPARTMENTS) == {"celular", "mala", "eletro"}


def test_voltage_and_size_codes_find_their_own_line_and_the_family_certificate(erp):
    """Eletro lines list the full code ("uaf001m1.110, uaf001m1.220"; the pot "uaf001m1.2l"):
    the product finds the line that lists its own code; the certificate of the SKU column goes by
    the family (uaf001m1), so 110 and 220 share it."""
    airfryer = {
        **LINE,
        "id": "l7",
        "sku": "uaf001m1.110, uaf001m1.220",
        "name": "airfryer vidro",
        "department": "eletro",
        "ean": "uaf001m1.110: 7908000000110, uaf001m1.220: 79080",
        "certificate": "inmetro",
        "certificate_number": "MODERNA-0069/25",
        "certificate_model": "UAF001",
        "certificate_valid_until": "2032-04-30",
    }
    pote = {
        **LINE,
        "id": "l8",
        "sku": "uaf001m1.2l",
        "name": "airfryer pote vidro 2,5L",
        "department": "eletro",
        "ean": "",
        "certificate": None,
        "certificate_number": None,
        "certificate_model": None,
        "certificate_valid_until": None,
    }
    reference(erp, pricing=[airfryer, pote])
    with erp.connection() as db:
        lines = price_table.index(db)
    a110 = price_table.for_sku(lines, "uaf001m1.110")
    assert (a110["line"], a110["pricing_id"], a110["ean"]) == (
        airfryer["sku"],
        "l7",
        "7908000000110",
    )
    assert (a110["certificate"], a110["model"], a110["certificate_valid_until"]) == (
        "Inmetro",
        "UAF001",
        "30/04/2032",
    )
    assert price_table.for_sku(lines, "UAF001M1.220")["pricing_id"] == "l7"
    assert price_table.for_sku(lines, "uaf001m1.2l")["pricing_id"] == "l8"
    assert price_table.for_sku(lines, "uaf001m1.2l")["certificate"] == ""
    # With uaf001m1 in the SKU column, both voltages (and the pot, same family) show it.
    uaf = {
        "id": "uaf001m1",
        "sku": "uaf001m1",
        "certificate": "inmetro",
        "certificate_number": "MODERNA-0069/25",
        "certificate_model": "UAF001-M1",
        "certificate_valid_until": "2032-04-30",
    }
    reference(erp, certificate_skus=[uaf])
    with erp.connection() as db:
        lines = price_table.index(db)
    for sku in ("uaf001m1.110", "uaf001m1.220", "uaf001m1.2l"):
        assert price_table.for_sku(lines, sku)["model"] == "UAF001-M1", sku


def test_the_most_specific_line_wins_for_mala_sizes_and_kits(erp):
    """Mala lines list the size ("b005.20") and the kit with accessories; each has its own EAN.
    The product finds its own line (before M-71 it fell back to the "b005" set line and showed
    that EAN)."""
    base = {
        **LINE,
        "department": "mala",
        "certificate": None,
        "certificate_number": None,
        "certificate_model": None,
        "certificate_valid_until": None,
    }
    conjunto = {**base, "id": "m1", "sku": "b005,b006", "ean": "b005: 7908855912949, b006: 1"}
    tam20 = {**base, "id": "m2", "sku": "b005.20,b006.20", "ean": "b005.20: 7908855904050"}
    kit = {
        **base,
        "id": "m3",
        "sku": "b005.20+a075+bp003+a076,b006.20+a075+bp003+a076",
        "ean": "b005.20+a075+bp003+a076: 7908855907730",
    }
    reference(erp, pricing=[conjunto, tam20, kit])
    with erp.connection() as db:
        lines = price_table.index(db)
    assert price_table.for_sku(lines, "b005")["ean"] == "7908855912949"
    assert price_table.for_sku(lines, "B005.20")["ean"] == "7908855904050"
    assert price_table.for_sku(lines, "b005.20+a075+bp003+a076")["ean"] == "7908855907730"
    assert price_table.for_sku(lines, "b005.20+a075+bp003+a076")["pricing_id"] == "m3"
    # A size without its own line falls back to the family, as before.
    assert price_table.for_sku(lines, "b005.24")["pricing_id"] == "m1"
    assert price_table.for_sku(lines, "b005.24")["ean"] == "7908855912949"


def test_certificate_name_shows_anvisa_and_isento_like_the_certificacoes_screen():
    # M-68: Anvisa (só manual) e Isento aparecem com inicial maiúscula, como Anatel e Inmetro.
    for stored, shown in (
        ("anatel", "Anatel"),
        ("inmetro", "Inmetro"),
        ("anvisa", "Anvisa"),
        ("isento", "Isento"),
        (" ANVISA ", "Anvisa"),
        ("", ""),
        (None, ""),
    ):
        lines = {"dg053": {**LINE, "certificate": stored}}
        assert price_table.for_sku(lines, "dg053.sp")["certificate"] == shown, stored


def test_every_cost_change_keeps_its_result_on_the_stock_at_that_moment(erp):
    update(erp, "c1", cost_price="100")
    update(erp, "c2", cost_price="120")
    update(erp, "c3", cost_price="70")
    with erp.connection() as db:
        rows = list(reversed(price_table.cost_changes(db)))
        quantity = sum(
            float(r[0])
            for r in db.execute("SELECT physical FROM balances WHERE sku='demo.aparelho'")
        )
        csv_text = price_table.cost_changes_csv(db)
    last_two = rows[-2:]
    assert [(float(r["cost_from"]), float(r["cost_to"])) for r in last_two] == [
        (100, 120),
        (120, 70),
    ]
    assert float(last_two[0]["result"]) == 20 * quantity
    assert float(last_two[1]["result"]) == -50 * quantity and last_two[1]["actor"] == "ana"
    assert (
        csv_text.splitlines()[0] == "data;sku;custo_anterior;custo_novo;quantidade;resultado;quem"
    )
    assert any(";-" in line for line in csv_text.splitlines()[1:])


def test_voltage_left_the_product_and_any_value_is_ignored(erp):
    # M-488 (05/12/2026): the voltage is one of the 23 fields that left the product.
    update(erp, "v1", voltage="220V")
    update(erp, "v2", voltage="380V")
    with erp.connection() as db:
        data = json.loads(
            db.execute("SELECT data FROM product_details WHERE sku='demo.aparelho'").fetchone()[0]
        )
    assert "voltage" not in data


def test_listings_and_bling_situations_come_from_davinci(tmp_path):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    reference(
        erp,
        products=[{"id": "p1", "sku": "demo.aparelho"}, {"id": "p2", "sku": "outro"}],
        integrations=[{"id": "i1", "name": "Shopee Mega", "archived_at": None}],
        links=[
            {
                "id": "k1",
                "product_id": "p1",
                "integration_id": "i1",
                "platform": "shopee",
                "external_id": "A1",
                "variation_id": "V1",
                "external_sku": "demo.aparelho",
                "listing_title": "Aparelho",
                "stock": 7,
                "price": "99.90",
                "last_sync_status": "ok",
                "last_sync_at": None,
            },
            {
                "id": "k2",
                "product_id": "p2",
                "integration_id": "i1",
                "platform": "shopee",
                "external_id": "B1",
                "variation_id": "",
                "external_sku": "outro",
                "listing_title": "Outro",
                "stock": 1,
                "price": "1",
                "last_sync_status": "ok",
                "last_sync_at": None,
            },
        ],
        situations=[
            {"id": "83958", "name": "Enviado Fake", "active": False},
            {"id": "999001", "name": "Nova do Bling", "active": True},
        ],
    )
    client = TestClient(app, base_url="http://localhost")
    rows = client.get("/api/erp-local/products/demo.aparelho/links").json()["rows"]
    assert [(r["store"], r["listing"], r["variation"]) for r in rows] == [
        ("Shopee Mega", "A1", "V1")
    ]
    situations = client.get("/api/erp-local/state").json()["situations"]
    assert situations["names"]["999001"] == "Nova do Bling"
    assert "83958" in situations["inactive"] and "6" not in situations["inactive"]
    with erp.connection() as db:
        names, inactive = bling_compat.situation_names(db)
    assert "999001" in names and inactive == {"83958"}
    csv_reply = client.get("/api/erp-local/cost-changes.csv")
    assert csv_reply.status_code == 200 and csv_reply.text.startswith("data;sku;")


def test_gaps_list_active_simple_products_the_price_table_does_not_cover(erp):
    with erp.connection() as db:
        simple = [r[0] for r in db.execute("SELECT sku FROM products WHERE kind='simple'")][:2]
        for sku in simple:
            db.execute(
                "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
                (sku, json.dumps({"sellable": True})),
            )
    reference(erp, pricing=[{**LINE, "id": "l9", "sku": "outra"}])
    with erp.connection() as db:
        gaps = price_table.gaps(db)
    assert gaps["active"] == 2 and not gaps["no_department"]
    assert sorted(r["sku"] for r in gaps["no_line"]) == sorted(simple)
    families = ",".join(sorted({price_table.family(sku) for sku in simple}))
    reference(erp, pricing=[{**LINE, "id": "l9", "sku": families, "department": ""}])
    with erp.connection() as db:
        gaps = price_table.gaps(db)
    assert not gaps["no_line"]
    assert sorted(r["sku"] for r in gaps["no_department"]) == sorted(simple)


def test_the_list_state_carries_the_line_id_model_and_number(erp):
    """M-115 (27/11/2026): the list's Modelo and Número columns show what the product screen
    shows, and the list asks DaVinci for all products at once with each line id (pricing_id).
    The light product keeps those three beside the department, and nothing empty."""
    from app.erp_local.api import light_product

    reference(erp, pricing=[{**LINE, "id": "l5", "sku": "demo"}])
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    assert light_product(product)["price_table"] == {
        "department": "Celular",
        "pricing_id": "l5",
        "model": "A17 Pro Max",
        "certificate": "Anatel",
        "certificate_number": "07197-26-18234",
    }
    assert "price_table" not in light_product({**product, "price_table": None})
    partial = {"department": "", "pricing_id": "l6", "model": "", "certificate_number": None}
    assert light_product({**product, "price_table": partial})["price_table"] == {"pricing_id": "l6"}
    # M-212 (01/12/2026): a certificate without a number still goes (by its name): the list's
    # "Modelo do certificado" falls back to the copy for a product WITH a certificate, as the editor
    # (which reads the whole product) does — the line's model, like DaVinci without the number.
    no_number = {**product["price_table"], "certificate_number": ""}
    assert light_product({**product, "price_table": no_number})["price_table"] == {
        "department": "Celular",
        "pricing_id": "l5",
        "model": "A17 Pro Max",
        "certificate": "Anatel",
    }
    # M-228 (02/12/2026): beside them, the Real dimensions as /full has them (text: "20.000" =
    # 20 cm), for the list's Dimensões; an empty one stays out, as everything else.
    measures = {"length_cm": "20.000", "width_cm": "15.000", "gross_weight_kg": "0.500"}
    details = {**product["details"], **measures, "height_cm": None}
    light = light_product({**product, "details": details})["details"]
    assert {k: light[k] for k in measures} == measures and "height_cm" not in light


def test_m142_unchecked_family_has_no_certificate_and_a_product_without_line_shows_its_own(erp):
    """M-142 (28/11/2026): the product screen chooses the certificate (the same SKU column) and
    unchecking stores the family as "none" (certificate_id null): no certificate, not even the
    line's. A product without a Tabela de Preços line shows its family's certificate (only the
    certificate fields; pricing_id "" and line None). The model comes from the certificate only
    when it has a number and a model; otherwise the line's model."""
    usm003 = {
        "id": "z2813",
        "sku": "z2813",
        "certificate_id": "c-usm003",
        "certificate": "anatel",
        "certificate_number": "07197-26-18234",
        "certificate_model": "USM003",
        "certificate_valid_until": "2028-07-30",
    }
    none = {
        "id": "dg053",
        "sku": "dg053",
        **dict.fromkeys(
            (
                "certificate_id",
                "certificate",
                "certificate_number",
                "certificate_model",
                "certificate_valid_until",
            )
        ),
    }
    sem_numero = {
        "id": "dg052",
        "sku": "dg052",
        "certificate_id": "c-a17",
        "certificate": "anatel",
        "certificate_number": None,
        "certificate_model": "A17",
        "certificate_valid_until": None,
    }
    reference(
        erp,
        pricing=[{**LINE, "model": "modelo da linha"}],
        certificate_skus=[usm003, none, sem_numero],
    )
    with erp.connection() as db:
        lines = price_table.index(db)
    # "none" beats the certificate stored on the line. M-529: the line's model is no longer a
    # reserve (before: "modelo da linha"); a Celular line shows no model without the certificate's.
    info = price_table.for_sku(lines, "dg053.sp")
    assert (info["certificate"], info["certificate_number"], info["certificate_valid_until"]) == (
        "",
        "",
        "",
    )
    assert info["model"] == "" and info["pricing_id"] == "l1"
    # Certificate without a number: shown, but not its model (nor the line's, M-529).
    info = price_table.for_sku(lines, "dg052.ra")
    assert (info["certificate"], info["certificate_number"], info["model"]) == (
        "Anatel",
        "",
        "",
    )
    # Same line, a family without choice: the line's certificate, as before.
    assert price_table.for_sku(lines, "dg054.pi")["certificate_number"] == "07197-26-18234"
    # No line: the family's certificate fields only ("has a line" = pricing_id).
    assert price_table.for_sku(lines, "z2813.mala") == {
        "line": None,
        "line_name": None,
        "pricing_id": "",
        "department": "",
        "ean": "",
        "certificate": "Anatel",
        "certificate_number": "07197-26-18234",
        "certificate_valid_until": "30/07/2028",
        "model": "USM003",
        "warranty_months": None,
        "priority": "",
        "photos_url": "",
        "packaging_url": "",
    }
    # No line and "none", or no line and no certificate: nothing, as before.
    reference(erp, certificate_skus=[{**none, "id": "z2900", "sku": "z2900"}])
    with erp.connection() as db:
        lines = price_table.index(db)
    assert price_table.for_sku(lines, "z2900.ra") is None
    assert price_table.for_sku(lines, "z9999") is None
    # A copy taken before M-142 (rows without certificate_id) still links.
    old = {k: v for k, v in usm003.items() if k != "certificate_id"}
    assert (
        price_table.for_sku(price_table.Lines(certificates={"z2813": old}), "z2813")[
            "certificate_number"
        ]
        == "07197-26-18234"
    )


def test_m142_a_product_without_line_but_with_certificate_is_still_a_gap_and_light(erp):
    """The state carries the certificate of a product without a line (pricing_id ""), the light
    product keeps only what is not empty, and the "no line" report still lists it."""
    from app.erp_local.api import light_product

    def cert(fam):
        return {
            "id": fam,
            "sku": fam,
            "certificate_id": "c1",
            "certificate": "anatel",
            "certificate_number": "1",
            "certificate_model": "M1",
            "certificate_valid_until": None,
        }

    reference(erp, pricing=[{**LINE, "id": "l9", "sku": "outra"}], certificate_skus=[cert("demo")])
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    assert product["price_table"]["pricing_id"] == "" and product["price_table"]["line"] is None
    assert light_product(product)["price_table"] == {
        "model": "M1",
        "certificate": "Anatel",
        "certificate_number": "1",
    }
    # M-228 (02/12/2026): without a line, the Real dimensions still go (they are the product's).
    measures = {"length_cm": "20.000", "width_cm": "15.000", "height_cm": "8.000"}
    measures["gross_weight_kg"] = "0.500"
    assert light_product({**product, "details": measures})["details"] == measures
    with erp.connection() as db:
        simple = [r[0] for r in db.execute("SELECT sku FROM products WHERE kind='simple'")][:1]
        for sku in simple:
            db.execute(
                "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
                (sku, json.dumps({"sellable": True})),
            )
    reference(erp, certificate_skus=[cert(price_table.family(simple[0]))])
    with erp.connection() as db:
        gaps = price_table.gaps(db)
    assert [r["sku"] for r in gaps["no_line"]] == simple


# ---------------------------------------------------------------- M-529 (06/12/2026), item 8

MALA = {
    **LINE,
    "id": "l20",
    "sku": "b001.12,b002.12,b030,b001.20+a075+bp003+a076",
    "name": "mala m2 lisa 12",
    "department": "mala",
    "model": "ABS",
    "ean": "",
    **dict.fromkeys(
        ("certificate", "certificate_number", "certificate_model", "certificate_valid_until")
    ),
}


def _model(number, name):
    return {"id": number, "sku": number, "model": name}


def _tags(erp, names):
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS envio_tags (id INTEGER PRIMARY KEY CHECK(id=1),"
            " nomes TEXT NOT NULL, lida_em TEXT NOT NULL)"
        )
        db.execute("INSERT OR REPLACE INTO envio_tags VALUES (1,?,'agora')", (json.dumps(names),))


def test_m529_mala_shows_its_produto_modelo_never_the_line_model(erp):
    """Item 8: the line's Modelo (ABS, PP…) stopped being typed in Vendas; where it was the
    reserve, a Mala product shows its own Produto modelo (the copy's `product_models`, by the
    number without the shipping tag). Without one, nothing (not "ABS")."""
    _tags(erp, [".ci", ".sp"])
    reference(
        erp,
        pricing=[MALA],
        product_models=[
            _model("b001.12", "M2 Lisa"),
            _model("b001.20+a075+bp003+a076", "M2 Lisa Kit"),
            _model("b030", "P7 Onda"),
        ],
    )
    with erp.connection() as db:
        lines = price_table.index(db)
    assert lines.models["b001.12"] == "M2 Lisa" and ".sp" in lines.tags
    assert price_table.for_sku(lines, "b001.12")["model"] == "M2 Lisa"
    assert price_table.for_sku(lines, "B001.12")["model"] == "M2 Lisa"
    assert price_table.for_sku(lines, "b001.20+a075+bp003+a076")["model"] == "M2 Lisa Kit"
    # The number without the shipping tag, as DaVinci's sku_base ("b030.sp" → "b030").
    assert price_table.for_sku(lines, "b030.sp")["model"] == "P7 Onda"
    # No Produto modelo: nothing — the line's "ABS" is no longer a reserve.
    info = price_table.for_sku(lines, "b002.12")
    assert info["pricing_id"] == "l20" and info["department"] == "Mala"
    assert info["model"] == ""


def test_m529_the_certificate_model_still_wins_and_celular_never_takes_the_produto_modelo(erp):
    """The certificate's model (with a number) comes first, as before, also in a Mala. A Celular or
    Eletro line never shows the Produto modelo there: the field is the certificate's model."""
    mala_cert = {
        **MALA,
        "certificate": "inmetro",
        "certificate_number": "123",
        "certificate_model": "Mala ABS 20",
    }
    reference(
        erp,
        pricing=[mala_cert, {**LINE, "model": "modelo da linha", "certificate_model": None}],
        product_models=[_model("b001.12", "M2 Lisa"), _model("dg053", "A17 Pro Max")],
    )
    with erp.connection() as db:
        lines = price_table.index(db)
    assert price_table.for_sku(lines, "b001.12")["model"] == "Mala ABS 20"
    celular = price_table.for_sku(lines, "dg053")
    assert celular["department"] == "Celular" and celular["model"] == ""


def test_m529_an_old_copy_or_no_tags_list_show_no_model_and_nothing_breaks(erp):
    """A copy taken before M-529 (no `product_models`) shows nothing in place of the line's model;
    without the shipping tags list (the robot never read it) the whole code is the number, as in
    numero.numero."""
    reference(erp, pricing=[MALA])
    with erp.connection() as db:
        lines = price_table.index(db)
    assert lines.models == {} and price_table.for_sku(lines, "b001.12")["model"] == ""
    reference(erp, product_models=[_model("b030", "P7 Onda"), _model("b001.12", "M2 Lisa")])
    with erp.connection() as db:
        lines = price_table.index(db)
    assert lines.tags == ()
    assert price_table.for_sku(lines, "b030.sp")["model"] == ""
    assert price_table.for_sku(lines, "b001.12")["model"] == "M2 Lisa"
    # A plain dict (no copy) still works.
    assert price_table.for_sku({"b001.12": MALA}, "b001.12")["model"] == ""


def test_m529_the_product_in_the_state_carries_the_mala_produto_modelo(erp):
    """The product screen's reserve (product["price_table"].model, light_product) gets it."""
    from app.erp_local.api import light_product

    reference(
        erp,
        pricing=[{**MALA, "sku": "demo.aparelho"}],
        product_models=[_model("demo.aparelho", "M2 Lisa")],
    )
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    assert product["price_table"]["model"] == "M2 Lisa"
    assert product["price_table"]["department"] == "Mala"
    assert light_product(product)["price_table"]["model"] == "M2 Lisa"


def test_m529_the_copy_query_brings_the_produto_modelo_by_number():
    """reference.sql: one row per produto_regras.sku_base with the NAME of its Produto modelo (type
    "Modelo" of Cadastros › Produtos), exactly the curated fields; only the filled ones."""
    sql = (Path(reference_module.__file__).with_name("reference.sql")).read_text()
    part = sql[sql.index("'product_models',") : sql.index("'situations',")]
    assert "r.sku_base AS id,r.sku_base AS sku,c.nome AS model" in part
    assert "JOIN davinci.produto_cadastros c ON c.id=r.produto_modelo_id" in part
    assert "k.chave='modelo'" in part and "btrim(coalesce(c.nome,''))<>''" in part
    assert FIELDS["product_models"] == {"id", "sku", "model"}


def test_m617_gaps_skip_products_deleted_in_the_register(erp):
    """M-617 item 6: the "Cadastro a completar na tela Vendas" panel does not list (nor count) a
    product deleted in the register (the Estoque › Produtos bin)."""
    from test_core import run
    from test_product_details import batch_items

    with erp.connection() as db:
        simple = [r[0] for r in db.execute("SELECT sku FROM products WHERE kind='simple'")]
    run(erp, "product.create", {"sku": "fake.fake", "name": "Fake"})
    with erp.connection() as db:
        for sku in (*simple[:1], "fake.fake"):
            db.execute(
                "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
                (sku, json.dumps({"sellable": True, "stock_state": "known"})),
            )
    reference(erp, pricing=[{**LINE, "id": "l9", "sku": "outra"}])
    with erp.connection() as db:
        gaps = price_table.gaps(db)
    assert sorted(r["sku"] for r in gaps["no_line"]) == sorted([simple[0], "fake.fake"])
    run(erp, "product.delete", {"items": batch_items(erp, "fake.fake")})
    with erp.connection() as db:
        gaps = price_table.gaps(db)
    assert gaps["active"] == 1 and [r["sku"] for r in gaps["no_line"]] == [simple[0]]
