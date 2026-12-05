import json

import pytest
from test_core import run
from test_sales import body, doc

from app.erp_local import product_tax, release
from app.erp_local.core import ERPError, dumps


def save(erp, data, version=0):
    return run(
        erp,
        "product.tax.save",
        {
            "sku": "demo.aparelho",
            "version": version,
            "data": data,
            "reason": "Cadastro fiscal de teste isolado",
        },
    )


# M-489 (05/12/2026): what a sheet stored before had in the 12 fields that left the product.
OLD_TAX = {
    "item_type": "00",
    "additional_info": "Informação fiscal",
    "cofins_fixed_value": "0.5000",
    "pis_fixed_value": "0.0000",
    "icms_st_retention_base": None,
    "icms_st_retention_value": "1.2000",
    "icms_substitute_value": None,
    "tipi_exception": "001",
    "service_code": "",
    "product_group": "Grupo",
    "cest": "2106400",
    "approximate_tax_percent": "12.5000",
}


def stored(erp, sku="demo.aparelho"):
    with erp.connection() as db:
        row = db.execute("SELECT version,data FROM product_tax WHERE sku=?", (sku,)).fetchone()
    return (row["version"], json.loads(row["data"])) if row else None


def test_unspecified_tax_registration_never_infers_national_origin_or_zero_taxes(erp):
    with erp.connection() as db:
        empty = product_tax.details(db, "demo.aparelho")
    assert empty == {"version": 0, "data": {"origin": None, "ncm": ""}}
    before = erp.snapshot()
    result = save(erp, {"ncm": "0000.00.00", "origin": "2"})
    assert result["classification_verified"] is False and result["external_writes"] is False
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    assert product["tax"]["data"] == {"ncm": "00000000", "origin": "2"}
    assert (
        erp.snapshot()["movements"] == before["movements"]
        and erp.snapshot()["accounts"] == before["accounts"]
    )


def test_m489_the_12_fields_are_the_ones_the_owner_removed():
    assert set(OLD_TAX) == product_tax.REMOVED_FIELDS and len(OLD_TAX) == 12
    assert product_tax.FIELDS == {"origin", "ncm"} == set(product_tax.empty())
    assert not product_tax.REMOVED_FIELDS & product_tax.FIELDS


@pytest.mark.parametrize(
    "data",
    [
        dict(OLD_TAX),
        {"cest": "12345678"},
        {"item_type": "11"},
        {"approximate_tax_percent": "100.0001"},
        {"icms_st_retention_value": "0.00001"},
        {"additional_info": "X" * 501},
        {"tipi_exception": 1},
        {"service_code": "abc"},
        {"product_group": ["lista"]},
    ],
)
def test_m489_a_removed_field_with_any_value_is_ignored_in_silence(erp, data):
    """(a) An old screen, Clonar or a robot: no "Campos do cadastro fiscal não reconhecidos", no
    validation of a field that no longer exists; origin and NCM go through, nothing else stored."""
    save(erp, {"ncm": "8517.13.00", "origin": "1", **data})
    assert stored(erp) == (1, {"ncm": "85171300", "origin": "1"})
    with erp.connection() as db:
        history = product_tax.history(db, "demo.aparelho")
    assert [r["data"] for r in history] == [{"ncm": "85171300", "origin": "1"}]
    assert release.inspect_database(erp.database)["ledger_ok"]


def test_m489_an_old_sheet_keeps_what_it_has_until_the_cleanup_and_never_shows_it(erp):
    """(a) A sheet stored before M-489 (with the 12 keys) saves its origin and NCM; the keys it
    has stay as they are (a new value is not taken) and are never returned; the history and the
    release check stay consistent."""
    old = {"origin": "2", "ncm": "42021210", **OLD_TAX}
    with erp.connection() as db:
        db.execute(
            "INSERT INTO product_tax VALUES ('demo.aparelho',3,?,'2026-11-05T00:00:00Z')",
            (dumps(old),),
        )
        db.execute(
            "INSERT INTO product_tax_history VALUES "
            "('demo.aparelho',3,?,'carga antiga',NULL,'2026-11-05T00:00:00Z')",
            (dumps(old),),
        )
        assert product_tax.details(db, "demo.aparelho") == {
            "version": 3,
            "data": {"origin": "2", "ncm": "42021210"},
        }
    save(erp, {"ncm": "85171300", "cest": "9999999", "item_type": "99"}, version=3)
    version, data = stored(erp)
    assert version == 4 and data == {**old, "ncm": "85171300"}
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    assert product["tax"] == {"version": 4, "data": {"origin": "2", "ncm": "85171300"}}
    with erp.connection() as db:
        history = product_tax.history(db, "demo.aparelho")
    assert [r["version"] for r in history] == [4, 3]
    assert all(set(r["data"]) == {"origin", "ncm"} for r in history)
    assert release.inspect_database(erp.database)["ledger_ok"]


@pytest.mark.parametrize(
    "data",
    [
        {"ncm": 12345678},
        {"ncm": "1234567"},
        {"origin": 0},
        {"origin": "9"},
        {"marca": "não é do cadastro fiscal"},
    ],
)
def test_invalid_tax_registration_is_rejected_without_partial_metadata_or_history(erp, data):
    before = erp.snapshot()
    with pytest.raises(ERPError):
        save(erp, data)
    assert erp.snapshot() == before


def test_tax_reference_is_frozen_on_order_and_later_catalogue_changes_do_not_rewrite_it(erp):
    save(erp, {"origin": "2", "ncm": "00000000", "additional_info": "Dado fiscal de demonstração"})
    identifier = run(
        erp,
        "order.save",
        body(items=[{"sku": "demo.aparelho", "quantity": "1", "unit_price": "10"}]),
    )["id"]
    save(erp, {"origin": "0", "ncm": "99999999"}, version=1)
    frozen = doc(erp, identifier)["data"]["product_snapshots"]["demo.aparelho"]["tax"]
    # M-489: the order copies only what the product keeps (origin and NCM).
    assert frozen == {"version": 1, "data": {"origin": "2", "ncm": "00000000"}}
    assert not erp.snapshot()["accounts"]


def test_stale_tax_version_rolls_back_product_name_and_supplier_changes_together(erp):
    save(erp, {"origin": "2"})
    before = erp.snapshot()
    with pytest.raises(ERPError, match="cadastro fiscal mudou"):
        run(
            erp,
            "product.update",
            {
                "sku": "demo.aparelho",
                "version": 0,
                "data": {"name": "Não deve persistir"},
                "suppliers": {"version": 0, "rows": [], "reason": "Alteração conjunta"},
                "tax": {"version": 0, "data": {"origin": "0"}, "reason": "Versão obsoleta"},
            },
        )
    assert erp.snapshot() == before


def test_tax_history_is_preserved_in_backup_and_detects_tampering(erp, tmp_path):
    save(erp, {"origin": "2", "ncm": "00000000"})
    save(erp, {"ncm": "99999999"}, version=1)
    backup = tmp_path / "tax-copy.sqlite3"
    release.backup(erp.database, backup)
    with release.connect(backup) as db:
        history = product_tax.history(db, "demo.aparelho")
        assert [r["version"] for r in history] == [2, 1]
    assert release.inspect_database(backup)["ledger_ok"]
    with erp.connection() as db:
        db.execute(
            "UPDATE product_tax SET data=? WHERE sku='demo.aparelho'",
            (json.dumps({"origin": "8"}),),
        )
    assert "product_tax_history_mismatch" in release.inspect_database(erp.database)["issues"]
