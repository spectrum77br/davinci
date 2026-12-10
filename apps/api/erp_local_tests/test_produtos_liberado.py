"""Produtos released for change while Bling is still read (02/12/2026, asked by the owner): the
product register's commands pass in consulta, everything else is still refused, and what a person
changes here is not undone by the next read of Bling."""

import json
from uuid import uuid4

from test_consulta import LOCAL, app_client, change, mirrored, seed

from app.erp_local import catalog_follow, consulta, estoque_proprio, product_details


def version_of(erp, sku):
    with erp.connection() as db:
        return product_details.details(db, sku)["version"]


def test_in_consulta_the_product_register_changes_here_and_the_rest_is_still_refused(
    tmp_path, monkeypatch
):
    monkeypatch.delenv(consulta.ENV, raising=False)
    with app_client(tmp_path) as c:
        erp = c.app.state.erp
        assert seed(c).status_code == 200
        mirrored(erp)
        state = c.get("/api/erp-local/state").json()["consulta"]
        anunciados = [k for k in consulta.PRODUCT_COMMANDS if k not in estoque_proprio.COMMANDS_OFF]
        assert state["active"] is True and state["commands"] == anunciados
        assert "cadastro" not in state["message"]
        # The register: a category, a product edited (name, cost, situation) and a new product.
        assert change(c).status_code == 200  # category.save
        edited = change(
            c,
            "product.update",
            {
                "sku": "demo.fone",
                "version": version_of(erp, "demo.fone"),
                "data": {"name": "Fone daqui", "cost_price": "12.50", "status": "inactive"},
            },
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["external_writes"] is False
        created = change(c, "product.create", {"sku": "novo.aqui", "name": "Novo aqui"})
        assert created.status_code == 200, created.text
        with erp.connection() as db:
            assert db.execute("SELECT name FROM products WHERE sku='demo.fone'").fetchone()[0] == (
                "Fone daqui"
            )
            assert product_details.details(db, "demo.fone")["status"] == "inactive"
            assert db.execute("SELECT 1 FROM products WHERE sku='novo.aqui'").fetchone()
        # Still refused: the code change, stock, depots, anything else, and Bling's compatible API.
        for kind, payload in (
            ("product.rename", {"from": "demo.fone", "to": "fone.novo"}),
            ("depot.create", {"id": "outro", "name": "Outro"}),
            ("stock.post", {"sku": "demo.fone", "depot": "geral", "quantity": "1"}),
            ("contact.save", {"data": {"name": "Alguém"}}),
        ):
            refused = change(c, kind, payload)
            assert refused.status_code == 409 and refused.json()["code"] == "consulta", kind
            assert refused.json()["message"].startswith("Modo consulta: o Bling manda")
        compat = c.post("/api/erp-local/bling/v3/produtos", json={}, headers=LOCAL)
        assert compat.status_code == 409 and compat.json()["error"]["type"] == "CONSULTA"
        labels = c.post("/api/erp-local/store-sales/labels", json={"items": []}, headers=LOCAL)
        assert labels.json()["code"] == "consulta"


def test_what_a_person_changes_here_is_not_undone_by_the_next_read_of_bling(erp):
    with erp.connection() as db:
        for sku, source in (("demo.fone", "77"), ("demo.aparelho", "78")):
            db.execute(
                "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
                (sku, json.dumps({"bling_product_id": source, "stock_state": "known"})),
            )
        assert catalog_follow.kept(db) == set()
    erp.command(
        str(uuid4()),
        "product.update",
        {
            "sku": "demo.fone",
            "version": version_of(erp, "demo.fone"),
            "data": {"name": "Fone daqui", "cost_price": "33", "status": "inactive"},
        },
        actor="pessoa@x.com",
    )
    rows = [
        {
            "bling_product_id": "77",
            "name": "Fone do Bling",
            "situacao": "A",
            "bling_cost_price": 2000,
            "updated_at": "2026-12-02",
        },
        {
            "bling_product_id": "78",
            "name": "Aparelho do Bling",
            "situacao": "I",
            "bling_cost_price": 900,
            "updated_at": "2026-12-02",
        },
    ]
    # Bling is still read: the product nobody touched here follows it; the one changed here stays.
    assert catalog_follow.follow_names(erp, rows) == {"changed": 1, "costs": 1, "refused": {}}
    assert catalog_follow.follow_status(erp, rows) == {"changed": 1, "refused": {}}
    assert catalog_follow.follow_names(erp, rows) == {"changed": 0, "costs": 0, "refused": {}}
    assert catalog_follow.follow_status(erp, rows) == {"changed": 0, "refused": {}}
    with erp.connection() as db:
        name = {r["sku"]: r["name"] for r in db.execute("SELECT sku,name FROM products")}
        cost = {
            r["sku"]: r["cost_price"]
            for r in db.execute("SELECT sku,cost_price FROM product_pricing")
        }
        assert name["demo.fone"] == "Fone daqui" and name["demo.aparelho"] == "Aparelho do Bling"
        assert catalog_follow._decimal(cost["demo.fone"]) == 33 and cost["demo.aparelho"] == (
            "900.0000"
        )
        assert product_details.details(db, "demo.fone")["status"] == "inactive"
        assert product_details.details(db, "demo.aparelho")["status"] == "inactive"
        assert catalog_follow.kept(db) == {
            ("demo.fone", "name"),
            ("demo.fone", "cost"),
            ("demo.fone", "status"),
        }
    # The command itself also keeps it, whoever sends it.
    for kind, payload in (
        ("catalog.follow.name", {"sku": "demo.fone", "name": "Fone do Bling"}),
        ("catalog.follow.cost", {"sku": "demo.fone", "cost_price": "2000"}),
        ("catalog.follow.status", {"sku": "demo.fone", "status": "active", "source_status": "A"}),
    ):
        result = erp.command(str(uuid4()), kind, payload, actor="cadastro do Bling")
        assert result["changed"] is False, kind
    # A save that changes none of these leaves the product following Bling.
    erp.command(
        str(uuid4()),
        "product.update",
        {
            "sku": "demo.aparelho",
            "version": version_of(erp, "demo.aparelho"),
            "data": {"name": "Aparelho do Bling"},
        },
        actor="pessoa@x.com",
    )
    rows[1]["name"] = "Aparelho renomeado no Bling"
    assert catalog_follow.follow_names(erp, rows)["changed"] == 1
    # The situation set here for several products at once (product.batch) is decided here too.
    erp.command(
        str(uuid4()),
        "product.batch",
        {
            "items": [{"sku": "demo.aparelho", "version": version_of(erp, "demo.aparelho")}],
            "status": "active",
        },
        actor="pessoa@x.com",
    )
    assert catalog_follow.follow_status(erp, rows) == {"changed": 0, "refused": {}}
    with erp.connection() as db:
        assert product_details.details(db, "demo.aparelho")["status"] == "active"
        assert ("demo.aparelho", "status") in catalog_follow.kept(db)
