"""11/12/2026: GET /api/erp-local/estoque-consulta/produto?sku=, the internal read of ONE product
for the product page of the Produtos tab of who only consults (DaVinci's GET and PUT
/api/estoque/consulta/produto, which fence the person by tag before asking). A closed list of keys:
the code, the name, kit, category, the available, the version of the register (the one
product.update asks for), the four Real measures and the cost (read only, as the owner allowed);
plus the codes of the same number. Never price, supplier, tax or history. Only an active product:
inactive, deleted, service and unknown answer {"produto": None}."""

import json

from fastapi.testclient import TestClient
from test_core import run

from app.erp_local import stock_consult, tags_envio
from app.erp_local.api import create_app

PRODUTO = {
    "sku", "nome", "kit", "categoria", "disponivel", "versao", "custo", "comprimento", "largura",
    "altura", "peso",
}  # fmt: skip
CODIGO = {"sku", "nome", "kit", "categoria", "disponivel"}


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


def _sql(erp, sql, *params):
    with erp.connection() as db:
        db.execute(sql, params)
        db.commit()


def _read(erp, sku):
    with erp.connection() as db:
        db.execute("BEGIN")
        return stock_consult.produto(erp, db, sku)


def _chaves(v):
    if isinstance(v, dict):
        for k, x in v.items():
            yield k
            yield from _chaves(x)
    elif isinstance(v, list):
        for x in v:
            yield from _chaves(x)


def test_the_product_comes_by_a_closed_list_with_the_cost_and_the_codes_of_its_number(erp):
    tags_envio.atualizar(erp, reader=lambda _sql: [".ci", ".pi", ".sp"])
    for sku in ("dg900.ci", "dg900.pi", "dg900.sp", "dg901.pi"):
        _product(erp, sku)
    _status(erp, "dg900.sp", "inactive")
    _sql(erp, "INSERT INTO balances VALUES ('dg900.pi','geral','7','2')")
    _sql(erp, "INSERT INTO balances VALUES ('dg900.ci','geral','40','0')")
    _sql(erp, "INSERT OR REPLACE INTO product_pricing VALUES ('dg900.pi','999.90','630.5')")
    versao = run(
        erp,
        "product.update",
        {"sku": "dg900.pi", "version": 0, "data": {"length_cm": "16.5", "gross_weight_kg": "0.25"}},
    )["version"]
    out = _read(erp, "dg900.pi")
    assert set(out) == {"produto", "codigos"}
    assert out["produto"] == {
        "sku": "dg900.pi",
        "nome": "Produto dg900.pi",
        "kit": False,
        "categoria": None,
        "disponivel": "5",
        "versao": versao,
        "custo": "630.5",
        "comprimento": "16.500",
        "largura": None,
        "altura": None,
        "peso": "0.250",
    }
    assert set(out["produto"]) == PRODUTO
    # The open code first, then the other ACTIVE codes of the number (the inactive .sp is out).
    assert [(c["sku"], c["disponivel"]) for c in out["codigos"]] == [
        ("dg900.pi", "5"),
        ("dg900.ci", "40"),
    ]
    assert all(set(c) == CODIGO for c in out["codigos"])
    # The price stored in product_pricing never leaves; nor supplier, tax or history.
    texto = json.dumps(out)
    assert "999.90" not in texto
    proibidas = ("price", "preco", "supplier", "fornecedor", "tax", "ncm", "history", "status")
    assert not [k for k in _chaves(out) if any(p in k.lower() for p in proibidas)]


def test_only_an_active_product_and_the_code_as_written(erp):
    for sku in ("dg910.pi", "dg911.pi", "dg912.pi"):
        _product(erp, sku)
    run(erp, "product.create", {"sku": "frete.pi", "name": "Frete", "kind": "service"})
    _status(erp, "dg911.pi", "inactive")
    _status(erp, "dg912.pi", "deleted")
    vazio = {"produto": None, "codigos": []}
    for sku in ("dg911.pi", "dg912.pi", "frete.pi", "naoexiste.pi", "dg91", "%"):
        assert _read(erp, sku) == vazio, sku
    # Without the tag list read, only the code itself (never a guess of the number).
    out = _read(erp, "dg910.pi")
    assert out["produto"]["sku"] == "dg910.pi" and [c["sku"] for c in out["codigos"]] == [
        "dg910.pi"
    ]
    # The cost is the one the administrator's page shows (the register's; a new product has zero).
    snapshot = next(p for p in erp.snapshot()["products"] if p["sku"] == "dg910.pi")
    assert out["produto"]["custo"] == snapshot["cost_price"] and out["produto"]["versao"] == 0
    # An old spelling that differs only by the case finds the one product.
    assert _read(erp, "DG910.PI")["produto"]["sku"] == "dg910.pi"


def test_the_cost_of_a_kit_is_the_sum_of_its_parts_as_the_admin_page_shows(erp):
    for sku in ("dg920.pi", "dg921.pi"):
        _product(erp, sku)
    _product(
        erp,
        "dg920.pi+dg921.pi",
        "kit",
        [{"sku": "dg920.pi", "quantity": "2"}, {"sku": "dg921.pi", "quantity": "1"}],
    )
    _sql(erp, "INSERT OR REPLACE INTO product_pricing VALUES ('dg920.pi',NULL,'10')")
    _sql(erp, "INSERT OR REPLACE INTO product_pricing VALUES ('dg921.pi',NULL,'5.5')")
    out = _read(erp, "dg920.pi+dg921.pi")["produto"]
    snapshot = next(p for p in erp.snapshot()["products"] if p["sku"] == "dg920.pi+dg921.pi")
    assert out["kit"] is True
    assert str(out["custo"]) == str(snapshot["cost_price"]) and float(out["custo"]) == 25.5


def test_the_route_reads_one_product_and_writes_nothing(tmp_path):
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        reply = c.post(
            "/api/erp-local/commands",
            json={"operation_key": "s1", "kind": "demo.seed", "payload": {}},
            headers={"X-ERP-Local": "1"},
        )
        assert reply.status_code == 200
        antes = c.get("/api/erp-local/state").json()["events"]
        um = c.get("/api/erp-local/estoque-consulta/produto", params={"sku": "demo.aparelho"})
        assert um.status_code == 200
        assert (
            set(um.json()["produto"]) == PRODUTO and um.json()["produto"]["sku"] == "demo.aparelho"
        )
        nenhum = c.get("/api/erp-local/estoque-consulta/produto", params={"sku": "naoexiste"})
        assert nenhum.json() == {"produto": None, "codigos": []}
        assert c.get("/api/erp-local/estoque-consulta/produto").status_code == 422
        # Only GET: the page of who consults never writes through this door.
        for metodo in (c.post, c.put, c.delete):
            assert metodo("/api/erp-local/estoque-consulta/produto").status_code in (403, 405)
        assert c.get("/api/erp-local/state").json()["events"] == antes
