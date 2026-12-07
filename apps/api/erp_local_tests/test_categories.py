import pytest
from test_core import order, run

from app.erp_local import categories
from app.erp_local.core import ERPError


def save(erp, name, **fields):
    return run(erp, "category.save", {"data": {"name": name, **fields}})["id"]


def kit(erp, sku):
    """M-508: o código com "+" é Composto, com as peças do código (Qtde 1), já cadastradas."""
    parts = [{"sku": piece, "quantity": "1"} for piece in sku.split("+")]
    run(erp, "product.create", {"sku": sku, "name": sku, "kind": "kit", "components": parts})


def test_hierarchy_and_assignment_do_not_move_stock_and_orders_freeze_path(erp):
    parent = save(erp, "Eletrônicos")
    child = save(erp, "Aparelhos", parent_id=parent)
    before = erp.snapshot()["movements"]
    run(
        erp,
        "category.assign",
        {"items": [{"sku": "demo.aparelho", "category_id": child, "version": 0}]},
    )
    created = order(erp, sku="demo.aparelho")["id"]
    frozen = next(o for o in erp.snapshot()["orders"] if o["id"] == created)["data"][
        "product_snapshots"
    ]["demo.aparelho"]["category"]
    assert [p["name"] for p in frozen["path"]] == ["Eletrônicos", "Aparelhos"]
    run(erp, "category.save", {"id": parent, "version": 1, "data": {"name": "Linha atualizada"}})
    with erp.connection() as db:
        assert (
            categories.document_snapshot(db, "demo.aparelho")["path"][0]["name"]
            == "Linha atualizada"
        )
    existing = next(o for o in erp.snapshot()["orders"] if o["id"] == created)
    assert existing["data"]["product_snapshots"]["demo.aparelho"]["category"] == frozen
    assert (
        len(erp.snapshot()["movements"]) == len(before) + 1
    )  # Only the explicit sales reservation.


def test_cycle_duplicate_and_stale_edits_are_rejected(erp):
    parent = save(erp, "Áudio")
    child = save(erp, "Fones", parent_id=parent)
    with pytest.raises(ERPError, match="descendente"):
        run(
            erp,
            "category.save",
            {"id": parent, "version": 1, "data": {"name": "Áudio", "parent_id": child}},
        )
    with pytest.raises(ERPError, match="este nome"):
        save(erp, "ÁUDIO")
    with pytest.raises(ERPError, match="mudou"):
        run(erp, "category.save", {"id": parent, "version": 0, "data": {"name": "X"}})


def test_batch_conflict_rolls_back_every_assignment(erp):
    category = save(erp, "Local")
    before = erp.snapshot()
    with pytest.raises(ERPError, match="mudou"):
        run(
            erp,
            "category.assign",
            {
                "items": [
                    {"sku": "demo.aparelho", "category_id": category, "version": 0},
                    {"sku": "demo.fone", "category_id": category, "version": 1},
                ]
            },
        )
    assert erp.snapshot() == before


def test_inactive_ancestor_blocks_new_links_but_preserves_current_category(erp):
    parent = save(erp, "Raiz")
    child = save(erp, "Filha", parent_id=parent)
    run(
        erp,
        "category.assign",
        {"items": [{"sku": "demo.aparelho", "category_id": child, "version": 0}]},
    )
    run(
        erp,
        "category.save",
        {"id": parent, "version": 1, "data": {"name": "Raiz", "status": "inactive"}},
    )
    with pytest.raises(ERPError, match="inativa"):
        run(
            erp,
            "category.assign",
            {"items": [{"sku": "demo.fone", "category_id": child, "version": 0}]},
        )
    with erp.connection() as db:
        assert categories.document_snapshot(db, "demo.aparelho")["id"] == child
        assert not next(c for c in categories.snapshot(db) if c["id"] == child)["effective_active"]
    run(
        erp,
        "category.assign",
        {"items": [{"sku": "demo.aparelho", "category_id": None, "version": 1}]},
    )


def test_store_mapping_requires_exact_identified_account_and_never_publishes(erp):
    with pytest.raises(ERPError, match="conta identificada"):
        save(
            erp, "Local", links=[{"channel": "ml", "store": "similar-name", "external_id": "MLB1"}]
        )


def test_usage_counts_category_names_and_sku_endings_without_deleted_products(erp):
    """M-29: DaVinci's Cadastros › Produtos asks this before a category or a shipping tag leaves
    its official list. Deleted products are not counted (the list does not show them)."""
    from test_product_details import batch_items

    celular, mala = save(erp, "Celular"), save(erp, "Mala")
    for sku in ("dg105.sp", "a001.sp", "dg106.PI", "a001.pi", "velho.sp"):
        run(erp, "product.create", {"sku": sku, "name": sku})
    # M-508 (05/12/2026): código com "+" só pode ser Composto — o kit, com as peças do código
    # (a001.sp entra na conta: um produto a mais, sem categoria, com a tag .sp).
    kit(erp, "dg105.sp+a001.sp")
    run(
        erp,
        "category.assign",
        {
            "items": [
                {"sku": "dg105.sp", "category_id": celular, "version": 0},
                {"sku": "dg105.sp+a001.sp", "category_id": celular, "version": 0},
                {"sku": "a001.pi", "category_id": mala, "version": 0},
                {"sku": "velho.sp", "category_id": mala, "version": 0},
            ]
        },
    )
    run(erp, "product.delete", {"items": batch_items(erp, "velho.sp")})
    with erp.connection() as db:
        seen = categories.usage(db, [".sp", ".pi", ".ra", ".sp"])
    # 3 demo products + 5 new ones still listed (velho.sp is deleted).
    assert seen["products"] == 8
    assert seen["categories"] == {"Celular": 2, "Mala": 1}
    assert seen["without_category"] == 5
    assert seen["tags"] == {".sp": 3, ".pi": 2, ".ra": 0}
    assert "kits" not in seen, "only when asked"


def test_usage_lists_the_kits_with_line_and_category_for_the_recognized_composicao(erp):
    """M-208/M-210 (01/12/2026): DaVinci's Cadastros asks for the kits before a Composição leaves
    (a kit shows the Composição its code matches, in the centro of its line or category): each kit
    not deleted, with the line id the list sends (pricing_id; None without a line) and the
    category name (None without one). Simple products are not listed."""
    from test_price_table import reference
    from test_product_details import batch_items

    celular = save(erp, "Celular Kit")
    # M-508 (05/12/2026): código com "+" só pode ser Composto — os kits, com as peças do código
    # (as peças são Simples: não entram na lista).
    for sku in ("dg002.pi", "a001.pi", "dg003.cp", "a001.cp", "velho.sp", "a001.sp"):
        run(erp, "product.create", {"sku": sku, "name": sku})
    for sku in ("dg002.pi+a001.pi", "dg003.cp+a001.cp", "velho.sp+a001.sp"):
        kit(erp, sku)
    run(
        erp,
        "category.assign",
        {"items": [{"sku": "dg002.pi+a001.pi", "category_id": celular, "version": 0}]},
    )
    run(erp, "product.delete", {"items": batch_items(erp, "velho.sp+a001.sp")})
    reference(erp, pricing=[{"id": "L2", "sku": "dg002.pi+a001.pi", "department": "celular"}])
    with erp.connection() as db:
        seen = categories.usage(db, kits=True)
    assert sorted(seen["kits"], key=lambda k: k["sku"]) == [
        {"sku": "dg002.pi+a001.pi", "pricing_id": "L2", "category": "Celular Kit"},
        {"sku": "dg003.cp+a001.cp", "pricing_id": None, "category": None},
    ]


def test_usage_with_excluidos_also_counts_inactive_and_deleted_products(erp):
    """M-551 (06/12/2026): DaVinci's delete (one or many) of a category, a tag or a Composição also
    counts the products in Excluídos ("com_excluidos"); inactive products were always counted. The
    keys of before stay the same (without the deleted ones)."""
    from test_product_details import batch_items

    celular = save(erp, "Celular Teste M551")
    for sku in ("t551a.sp", "t551b.sp", "t551c.pi", "a551.sp", "a551.pi"):
        run(erp, "product.create", {"sku": sku, "name": sku})
    kit(erp, "t551c.pi+a551.pi")
    run(
        erp,
        "category.assign",
        {
            "items": [
                {"sku": "t551a.sp", "category_id": celular, "version": 0},
                {"sku": "t551b.sp", "category_id": celular, "version": 0},
                {"sku": "t551c.pi+a551.pi", "category_id": celular, "version": 0},
            ]
        },
    )
    run(erp, "product.batch", {"items": batch_items(erp, "t551a.sp"), "status": "inactive"})
    run(erp, "product.delete", {"items": batch_items(erp, "t551b.sp")})
    run(erp, "product.delete", {"items": batch_items(erp, "t551c.pi+a551.pi")})
    with erp.connection() as db:
        hoje = categories.usage(db, [".sp", ".pi"], kits=True)
        tudo = categories.usage(db, [".sp", ".pi"], kits=True, excluidos=True)
    # Without `excluidos`: as before (the inactive one counts, the deleted ones do not).
    assert "com_excluidos" not in hoje
    assert hoje["categories"].get("Celular Teste M551") == 1
    assert not any(k["sku"] == "t551c.pi+a551.pi" for k in hoje["kits"])
    # The same keys come back unchanged next to "com_excluidos".
    assert {k: v for k, v in tudo.items() if k != "com_excluidos"} == hoje
    todos = tudo["com_excluidos"]
    assert todos["products"] == hoje["products"] + 2
    assert todos["categories"]["Celular Teste M551"] == 3
    assert todos["tags"][".sp"] == hoje["tags"][".sp"] + 1
    assert todos["tags"][".pi"] == hoje["tags"][".pi"] + 1
    kit_excluido = {"sku": "t551c.pi+a551.pi", "pricing_id": None, "category": "Celular Teste M551"}
    assert kit_excluido in todos["kits"]


def test_usage_route_answers_davinci_behind_the_gate_read_only(tmp_path, monkeypatch):
    """DaVinci's API calls http://erp:8765 inside davinci_net as a plain user: a read is allowed,
    the same headers never post."""
    from fastapi.testclient import TestClient

    from app.erp_local.api import create_app

    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", "erp")
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://erp:8765") as c:
        run(c.app.state.erp, "demo.seed", {})
        who = {"x-erp-actor": "davinci-api/cadastro-produtos", "x-erp-role": "user"}
        assert c.get("/api/erp-local/catalog/usage").status_code == 403
        reply = c.get("/api/erp-local/catalog/usage", params={"tag": ".sp"}, headers=who)
        assert reply.status_code == 200, reply.text
        assert reply.json() == {
            "products": 3,
            "categories": {},
            "without_category": 3,
            "tags": {".sp": 0},
        }
        # M-551: `excluidos=1` brings the same counts over every product, Excluídos too.
        reply = c.get(
            "/api/erp-local/catalog/usage", params={"tag": ".sp", "excluidos": "true"}, headers=who
        )
        assert reply.status_code == 200, reply.text
        assert reply.json()["com_excluidos"] == {
            "products": 3,
            "categories": {},
            "without_category": 3,
            "tags": {".sp": 0},
        }
        posted = c.post(
            "/api/erp-local/commands",
            headers={**who, "x-erp-local": "1"},
            json={"operation_key": "k", "kind": "category.save", "payload": {}},
        )
        assert posted.status_code == 403


def test_categories_route_lists_id_name_and_active_for_davinci(tmp_path, monkeypatch):
    """07/12/2026 (M-596): Devolução › Criar novo only creates the z with a Categoria the ERP has
    and takes. The list says, for each one, whether it and every category above it are active
    (category.assign refuses the inactive one). Read only, behind the gate."""
    from fastapi.testclient import TestClient

    from app.erp_local.api import create_app

    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", "erp")
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://erp:8765") as c:
        base = c.app.state.erp
        mala = save(base, "Mala")
        velha = save(base, "Velha", status="inactive")
        filha = save(base, "Bordo", parent_id=velha)
        who = {"x-erp-actor": "devolucoes", "x-erp-role": "admin"}
        assert c.get("/api/erp-local/catalog/categories").status_code == 403
        reply = c.get("/api/erp-local/catalog/categories", headers=who)
        assert reply.status_code == 200, reply.text
        assert reply.json() == {
            "categories": [
                {
                    "id": filha,
                    "name": "Bordo",
                    "parent_id": velha,
                    "status": "active",
                    "effective_active": False,
                },
                {
                    "id": mala,
                    "name": "Mala",
                    "parent_id": None,
                    "status": "active",
                    "effective_active": True,
                },
                {
                    "id": velha,
                    "name": "Velha",
                    "parent_id": None,
                    "status": "inactive",
                    "effective_active": False,
                },
            ]
        }
