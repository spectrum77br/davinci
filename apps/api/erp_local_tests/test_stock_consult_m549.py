"""M-549 (06/12/2026): GET /api/erp-local/estoque-consulta?situacao=todas, the bulk read of
DaVinci's stock clearance rule. The inactive products come too (with their situacao), never the
deleted nor the services; the available is the one of the Produtos list (unknown = null, no
balance row = 0, a reservation above the physical goes below zero). Without the parameter, the
answer is the one of before (the actives, no situacao): the Consulta tab does not change."""

import json

from fastapi.testclient import TestClient
from test_core import run

from app.erp_local import stock_consult
from app.erp_local.api import create_app


def _product(erp, sku, kind="simple", components=None):
    payload = {"sku": sku, "name": f"Produto {sku}", "kind": kind}
    if components is not None:
        payload["components"] = components
    run(erp, "product.create", payload)


def _status(erp, sku, status):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO product_details VALUES (?,1,?,'x')",
            (sku, json.dumps({"status": status})),
        )
        db.commit()


def _balance(erp, sku, physical, reserved=0):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO balances(sku,depot,physical,reserved) VALUES (?,?,?,?)",
            (sku, "geral", str(physical), str(reserved)),
        )
        db.commit()


def _read(erp, todas):
    with erp.connection() as db:
        db.execute("BEGIN")
        return stock_consult.products(erp, db, todas=todas)


def test_todas_brings_the_inactive_with_the_situacao_and_never_the_deleted(erp):
    for sku in ("z9001", "z9002", "z9003", "z9004", "z9005.mala"):
        _product(erp, sku)
    run(erp, "product.create", {"sku": "frete.ci", "name": "Frete", "kind": "service"})
    _balance(erp, "z9001", 2)
    _balance(erp, "z9002", 1)
    _status(erp, "z9002", "inactive")
    _balance(erp, "z9003", 5)
    _status(erp, "z9003", "deleted")
    # M-540: the reservation above the physical goes below zero, as it is.
    _balance(erp, "z9004", 1, 2)
    # z9005.mala: no balance row at all = 0 (known), as the panel shows.
    todas = {p["sku"]: p for p in _read(erp, True)["produtos"]}
    assert {s: (p["situacao"], p["disponivel"]) for s, p in todas.items() if "z9" in s} == {
        "z9001": ("active", "2"),
        "z9002": ("inactive", "1"),
        "z9004": ("active", "-1"),
        "z9005.mala": ("active", "0"),
    }
    assert "frete.ci" not in todas
    assert _read(erp, True)["situacoes"] == stock_consult.TODAS
    # The seeded kit: the available of the kit (the part with the least), no situacao of its own.
    assert todas["demo.kit"]["kit"] is True and todas["demo.kit"]["situacao"] == "active"


def test_without_the_parameter_the_answer_is_the_one_of_before(erp):
    _product(erp, "z9002")
    _status(erp, "z9002", "inactive")
    out = _read(erp, False)
    assert set(out) == {"produtos"}
    assert "z9002" not in {p["sku"] for p in out["produtos"]}
    assert all(set(p) == {"sku", "nome", "kit", "categoria", "disponivel"} for p in out["produtos"])


def test_an_unknown_stock_is_null(erp):
    _product(erp, "z9006")
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
            ("z9006", json.dumps({"stock_state": "unknown", "sellable": True})),
        )
        db.commit()
    [p] = [p for p in _read(erp, True)["produtos"] if p["sku"] == "z9006"]
    assert p["disponivel"] is None


def test_the_route_takes_situacao_todas(tmp_path):
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        reply = c.post(
            "/api/erp-local/commands",
            json={"operation_key": "s1", "kind": "demo.seed", "payload": {}},
            headers={"X-ERP-Local": "1"},
        )
        assert reply.status_code == 200
        todas = c.get("/api/erp-local/estoque-consulta", params={"situacao": "todas"}).json()
        ativos = c.get("/api/erp-local/estoque-consulta").json()
    assert todas["situacoes"] == "todas" and "situacoes" not in ativos
    assert [p["sku"] for p in todas["produtos"]] == [p["sku"] for p in ativos["produtos"]]
    assert all(p["situacao"] == "active" for p in todas["produtos"])
