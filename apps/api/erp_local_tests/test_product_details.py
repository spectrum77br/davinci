import json

import pytest
from test_core import balance, order, run

from app.erp_local import inventory, product_details, rich_text
from app.erp_local.channels import preview_quantity
from app.erp_local.core import ERPError, dumps
from app.erp_local.procurement import average


def update(erp, sku="demo.aparelho", version=0, **fields):
    return run(erp, "product.update", {"sku": sku, "version": version, "data": fields})


def test_product_edit_is_versioned_and_does_not_reprice_old_sales_or_change_stock_cost(erp):
    before = balance(erp)
    update(
        erp, name="Produto V1", unit="un", gtin="4006381333931", price="20.1234", cost_price="9.99"
    )
    o = order(erp, sku="demo.aparelho")
    update(erp, version=1, name="Produto V2", unit="CX", price="30", cost_price="12")
    doc = erp.snapshot()["orders"][0]
    assert doc["data"]["product_snapshots"]["demo.aparelho"]["name"] == "Produto V1"
    assert doc["data"]["product_snapshots"]["demo.aparelho"]["unit"] == "UN"
    assert doc["data"]["items"][0]["unit_price"] == "10.0000"
    with erp.connection() as db:
        assert product_details.details(db, "demo.aparelho")["gtin"] == "4006381333931"
        assert average(erp, db, "demo.aparelho", "geral") is None
    run(erp, "order.cancel", {"id": o["id"]})
    assert balance(erp) == before
    with pytest.raises(ERPError, match="mudou"):
        update(erp, version=1, name="Edição obsoleta")


def test_gtin_scan_resolves_once_and_ambiguous_codes_are_never_guessed(erp):
    update(erp, gtin="4006381333931", gtin_tax="96385074")
    identifier = run(erp, "inventory.open", {"depot": "geral"})["id"]
    result = run(
        erp,
        "inventory.scan",
        {"id": identifier, "read_id": "GTIN1", "sku": "4006381333931", "quantity": "1"},
    )
    assert result["sku"] == "demo.aparelho"
    update(erp, sku="demo.fone", gtin="4006381333931")
    with pytest.raises(ERPError, match="mais de um"):
        run(
            erp,
            "inventory.scan",
            {"id": identifier, "read_id": "GTIN2", "sku": "4006381333931", "quantity": "1"},
        )
    run(
        erp,
        "inventory.scan",
        {
            "id": identifier,
            "read_id": "SKU1",
            "sku": "demo.aparelho",
            "identifier_type": "sku",
            "quantity": "1",
        },
    )
    with erp.connection() as db:
        assert inventory.snapshot(erp, db)["sessions"][0]["counted_total"] == "2.000"


def test_inactivation_blocks_new_sales_without_changing_existing_reservations(erp):
    o = order(erp, sku="demo.aparelho")
    before = balance(erp)
    update(erp, status="inactive")
    assert balance(erp) == before
    assert order(erp, sku="demo.aparelho")["duplicate"]
    with pytest.raises(ERPError, match="inativo"):
        order(erp, external="NEW", sku="demo.aparelho")
    with erp.connection() as db:
        assert preview_quantity(erp, db, "demo.aparelho", "geral") == ("0", "product_inactive")
    run(erp, "order.cancel", {"id": o["id"]})
    update(erp, version=1, status="active")
    assert order(erp, external="NEW", sku="demo.aparelho")["id"]


def test_create_product_can_include_unit_and_gtin(erp):
    run(erp, "product.create", {"sku": "new", "name": "Novo", "unit": "UN", "gtin": "SEM GTIN"})
    with erp.connection() as db:
        assert product_details.details(db, "new")["gtin"] == "SEM GTIN"


# M-488 (05/12/2026): what an older row or an old screen still carries of the 23 fields that left
# the product. One with every old field, as the screen sent them until M-488.
OLD_FIELDS = {
    "description": "Linha 1",
    "complementary_html": "<p>Complementar</p>",
    "brand": "Marca",
    "location": "A1",
    "notes": "Só uso interno",
    "free_shipping": False,
    "expiry_date": "2027-02-28",
    "department": "adultoU",
    "crossdocking": 3,
    "external_link": "https://exemplo.test/produto",
    "video_url": "https://exemplo.test/video",
    "dun": [{"code": "17891234567892", "quantity": "12"}],
    "tags": ["Azul", "Mala"],
    "weight_kg": "1.500",
    "voltage": "bivolt",
    "condition": "refurbished",
    "production": "third_party",
    "volumes": 2,
    "items_per_box": "12",
    "dimension_unit": "m",
    "net_weight_kg": "0.400",
    "stock_min": "2",
    "stock_max": "10",
}


def test_m488_the_23_fields_are_the_ones_the_owner_removed():
    assert set(OLD_FIELDS) == product_details.REMOVED_FIELDS and len(OLD_FIELDS) == 23
    assert not product_details.REMOVED_FIELDS & product_details.DETAIL_FIELDS
    assert product_details.DETAIL_FIELDS == {
        "unit",
        "gtin",
        "gtin_tax",
        "status",
        "height_cm",
        "width_cm",
        "length_cm",
        "gross_weight_kg",
        "short_description_html",
    }
    assert set(product_details.empty()) == product_details.DETAIL_FIELDS


def test_m488_old_fields_are_accepted_never_stored_and_never_returned(erp):
    with erp.connection() as db:
        db.execute(
            "INSERT INTO product_details VALUES (?,?,?,?)",
            (
                "demo.aparelho",
                3,
                dumps(
                    {
                        **OLD_FIELDS,
                        "unit": "UN",
                        "gtin": "",
                        "gtin_tax": "",
                        "status": "active",
                        "height_cm": "10.000",
                        "width_cm": None,
                        "length_cm": None,
                    }
                ),
                "2026-11-05T00:00:00Z",
            ),
        )
        old = product_details.details(db, "demo.aparelho")
    # An older row: the fields it has stay, the removed ones are not returned.
    assert old["version"] == 3 and old["height_cm"] == "10.000" and old["unit"] == "UN"
    assert set(old) == {"version", *product_details.DETAIL_FIELDS}
    # New values for the removed fields are not taken; the row keeps the ones it has (M-488: only
    # limpar_campos_m488 takes them, with its copy).
    update(
        erp,
        version=3,
        **{**OLD_FIELDS, "brand": "Outra", "dimension_unit": "cm", "net_weight_kg": "9"},
        gross_weight_kg="2.500",
        width_cm="30",
        short_description_html='<p style="text-align: center; color: red" onclick="x()">Oi</p>',
    )
    with erp.connection() as db:
        new = product_details.details(db, "demo.aparelho")
        stored = json.loads(
            db.execute("SELECT data FROM product_details WHERE sku='demo.aparelho'").fetchone()[0]
        )
        rows = product_details.history(db, "demo.aparelho")
    assert set(stored) == product_details.DETAIL_FIELDS | product_details.REMOVED_FIELDS
    assert {k: stored[k] for k in OLD_FIELDS} == OLD_FIELDS
    assert new["gross_weight_kg"] == "2.500" and new["width_cm"] == "30.000"
    assert new["height_cm"] == "10.000" and new["unit"] == "UN"
    assert new["short_description_html"] == '<p style="text-align: center">Oi</p>'
    assert [r["version"] for r in rows] == [4, 3]
    # The history keeps the stored versions as they were, without showing the removed fields.
    assert all(not set(r["data"]) & product_details.REMOVED_FIELDS for r in rows)
    assert rows[0]["changed"] == ["gross_weight_kg", "short_description_html", "width_cm"]


@pytest.mark.parametrize(
    "fields",
    [
        {"condition": "seminovo"},
        {"production": "fabrica"},
        {"dimension_unit": "polegadas"},
        {"department": "pets"},
        {"free_shipping": "sim"},
        {"expiry_date": "31/12/2027"},
        {"expiry_date": "2027-02-30"},
        {"volumes": 1.5},
        {"volumes": True},
        {"items_per_box": "-1"},
        {"net_weight_kg": "abc"},
        {"dun": [{"code": "17891234567892"}]},
        {"dun": [{"code": "17891234567891", "quantity": "1"}]},
        {"tags": "Azul"},
        {"tags": [" "]},
        {"external_link": "javascript:alert(1)"},
        {"video_url": "www.exemplo.test/sem-protocolo"},
        {"weight_kg": "-1"},
        {"stock_min": "11", "stock_max": "2"},
        {"crossdocking": "2.5"},
        {"voltage": "380V"},
    ],
)
def test_m488_an_old_field_with_any_value_is_ignored_in_silence(erp, fields):
    """Old screen, Clonar, translator or load: no "Campos do produto não reconhecidos", no
    validation of a field that no longer exists; the rest of the save goes through."""
    update(erp, name="Nome novo", gross_weight_kg="1.2", **fields)
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    assert product["name"] == "Nome novo" and product["details"]["gross_weight_kg"] == "1.200"
    assert not set(product["details"]) & product_details.REMOVED_FIELDS
    with erp.connection() as db:
        stored = db.execute("SELECT data FROM product_details WHERE sku='demo.aparelho'")
        assert set(json.loads(stored.fetchone()[0])) == product_details.DETAIL_FIELDS


def test_m488_new_product_with_old_fields_is_created_without_them(erp):
    run(
        erp,
        "product.create",
        {"sku": "novo", "name": "Novo", "unit": "UN", "gross_weight_kg": "0.5", **OLD_FIELDS},
    )
    with erp.connection() as db:
        data = product_details.details(db, "novo")
    assert data["unit"] == "UN" and data["gross_weight_kg"] == "0.500"
    assert not set(data) & product_details.REMOVED_FIELDS
    run(erp, "product.create", {"sku": "so.antigos", "name": "Só antigos", "brand": "Marca"})
    with erp.connection() as db:
        assert product_details.details(db, "so.antigos")["version"] == 0


def test_m488_a_box_code_no_longer_finds_a_product_but_the_gtin_does(erp):
    """(e) The inventory still finds the product by its GTIN; the DUN left the product, also from
    an older row not cleaned yet."""
    with erp.connection() as db:
        db.execute(
            "INSERT INTO product_details VALUES (?,?,?,?)",
            (
                "demo.aparelho",
                1,
                dumps(
                    {
                        **product_details.empty(),
                        "gtin": "4006381333931",
                        "dun": [{"code": "17891234567892", "quantity": "12"}],
                    }
                ),
                "2026-11-05T00:00:00Z",
            ),
        )
    session = run(erp, "inventory.open", {"depot": "geral"})["id"]
    unit = run(
        erp,
        "inventory.scan",
        {"id": session, "read_id": "UN1", "sku": "4006381333931", "quantity": "1"},
    )
    assert unit["sku"] == "demo.aparelho" and unit["counted"] == "1.000"
    with pytest.raises(ERPError, match="não encontrado"):
        run(
            erp,
            "inventory.scan",
            {"id": session, "read_id": "CX1", "sku": "17891234567892", "quantity": "2"},
        )


def test_later_document_keeps_characteristics_frozen(erp):
    update(erp, gross_weight_kg="1.2", condition="new")
    order(erp, sku="demo.aparelho")
    update(erp, version=1, gross_weight_kg="9", condition="used")
    frozen = erp.snapshot()["orders"][0]["data"]["product_snapshots"]["demo.aparelho"]
    assert frozen["gross_weight_kg"] == "1.200"
    # M-488: a new order no longer copies the removed fields.
    assert not set(frozen) & product_details.REMOVED_FIELDS


def test_category_saves_atomically_with_product_and_conflict_rolls_back(erp):
    created = run(erp, "category.save", {"data": {"name": "Malas"}})
    category = created["id"]
    run(
        erp,
        "product.update",
        {
            "sku": "demo.aparelho",
            "version": 0,
            "data": {"unit": "CX"},
            "category": {"version": 0, "category_id": category},
        },
    )
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    assert product["category"]["id"] == category and product["details"]["unit"] == "CX"
    before = erp.snapshot()
    with pytest.raises(ERPError, match="vínculo mudou"):
        run(
            erp,
            "product.update",
            {
                "sku": "demo.aparelho",
                "version": 1,
                "data": {"unit": "PC"},
                "category": {"version": 0, "category_id": None},
            },
        )
    assert erp.snapshot() == before


@pytest.mark.parametrize(
    "fields",
    [
        {"short_description_html": 7},
        {"gtin": "4006381333932"},
        {"gtin": "123"},
        {"gtin": "Ａ1234567"},
        {"unit": "UNIDADE-LONGA"},
        {"status": "deleted"},
        {"gross_weight_kg": "-1"},
        {"width_cm": "abc"},
        {"cost_price": "NaN"},
        {"unexpected": "value"},
    ],
)
def test_invalid_edit_rolls_back_every_field_and_event(erp, fields):
    before = erp.snapshot()
    with pytest.raises(ERPError):
        update(erp, name="Não deve persistir", **fields)
    assert erp.snapshot() == before


def test_own_activation_is_independent_of_historical_source_status(erp):
    with erp.connection() as db:
        db.execute(
            "INSERT INTO catalog_origin VALUES (?,?)",
            (
                "demo.aparelho",
                dumps(
                    {
                        "sellable": False,
                        "source_status": "I",
                        "catalog_state": "ready",
                        "stock_state": "known",
                    }
                ),
            ),
        )
    with pytest.raises(ERPError):
        order(erp, sku="demo.aparelho")
    update(erp, unit="UN")
    with erp.connection() as db:
        assert product_details.details(db, "demo.aparelho")["status"] == "inactive"
    update(erp, version=1, status="active")
    assert order(erp, sku="demo.aparelho")["id"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("<p>a</p><script>alert(1)</script>", "<p>a</p>"),
        ("<img src=x onerror=alert(1)>texto", "texto"),
        ("<svg><script>x</script><text>y</text></svg>z", "z"),
        ('<a href="javascript:alert(1)">l</a>', "l"),
        ('<a href=" JaVa\tScript:alert(1)">l</a>', "l"),
        ('<a href="data:text/html,x">l</a>', "l"),
        (
            '<a href="https://exemplo.test" onclick="x" target="_blank">l</a>',
            '<a href="https://exemplo.test" rel="noopener noreferrer nofollow">l</a>',
        ),
        (
            '<p style="background:url(x);text-align:RIGHT;padding-left:40px">a</p>',
            '<p style="text-align: right; padding-left: 40px">a</p>',
        ),
        ('<p align="center">a</p>', '<p style="text-align: center">a</p>'),
        ('<p style="padding-left:expression(alert(1))">a</p>', "<p>a</p>"),
        ("<b><i>a</b>", "<b><i>a</i></b>"),
        ("</p>a", "a"),
        ("&lt;script&gt;alert(1)&lt;/script&gt;", "&lt;script&gt;alert(1)&lt;/script&gt;"),
        ('<td colspan="2" rowspan="x">a</td>', '<td colspan="2">a</td>'),
        ("<p><br></p>", ""),
        ("<!-- x --><p>a</p>", "<p>a</p>"),
        ("<table><tr><td></td></tr></table>", "<table><tr><td></td></tr></table>"),
    ],
)
def test_rich_text_allowlist(raw, expected):
    assert rich_text.clean(raw) == expected
    assert rich_text.clean(expected) == expected


def test_rich_text_limit_and_plain_text():
    with pytest.raises(ERPError, match="ultrapassa"):
        rich_text.clean("a" * (rich_text.LIMIT + 1))
    assert rich_text.plain_text("<p>a<br>b</p><p>c</p>") == "a\nb\nc"
    assert rich_text.from_plain("a < b\n\nc\nd") == "<p>a &lt; b</p><p>c<br>d</p>"


def batch_items(erp, *skus):
    products = {p["sku"]: p for p in erp.snapshot()["products"]}
    return [{"sku": s, "version": products[s]["details"]["version"]} for s in skus]


def stored_price(erp, sku):
    """M-490: the own price as stored (the product no longer shows it)."""
    with erp.connection() as db:
        row = db.execute("SELECT price FROM product_pricing WHERE sku=?", (sku,)).fetchone()
    return row[0] if row else None


def test_service_has_no_stock_but_sells_alongside_physical_items(erp):
    run(
        erp, "product.create", {"sku": "serv", "name": "Conserto", "kind": "service", "price": "50"}
    )
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "serv")
    assert product["kind"] == "service" and product["balances"] == []
    with pytest.raises(ERPError, match="Serviço"):
        run(
            erp,
            "stock.post",
            {"sku": "serv", "depot": "geral", "type": "E", "quantity": "1", "reason": "teste"},
        )
    with pytest.raises(ERPError, match="Serviço"):
        run(
            erp,
            "product.create",
            {
                "sku": "kit.serv",
                "name": "Kit",
                "kind": "kit",
                "components": [{"sku": "serv", "quantity": "1"}],
            },
        )
    before = balance(erp)
    created = run(
        erp,
        "order.import",
        {
            "channel": "Teste local",
            "store": "A",
            "external_id": "SERV1",
            "depot": "geral",
            "items": [{"sku": "serv", "quantity": "1", "unit_price": "50"}],
        },
    )
    assert balance(erp) == before
    run(erp, "order.cancel", {"id": created["id"]})
    assert balance(erp) == before
    with erp.connection() as db:
        assert preview_quantity(erp, db, "serv", "geral") == (None, "product_service")


def test_product_type_change_refuses_stock_and_structure_dependencies(erp):
    update_type = {"sku": "demo.aparelho", "version": 0, "data": {}, "type": "service"}
    with pytest.raises(ERPError, match="estoque"):
        run(erp, "product.update", update_type)
    run(erp, "product.create", {"sku": "novo", "name": "Novo"})
    run(erp, "product.update", {"sku": "novo", "version": 0, "data": {}, "type": "service"})
    assert next(p for p in erp.snapshot()["products"] if p["sku"] == "novo")["kind"] == "service"
    run(erp, "product.update", {"sku": "novo", "version": 1, "data": {}, "type": "product"})
    assert next(p for p in erp.snapshot()["products"] if p["sku"] == "novo")["kind"] == "simple"
    run(
        erp,
        "product.create",
        {
            "sku": "kit.novo",
            "name": "K",
            "kind": "kit",
            "components": [{"sku": "novo", "quantity": "2"}],
        },
    )
    with pytest.raises(ERPError, match="compõe"):
        run(erp, "product.update", {"sku": "novo", "version": 2, "data": {}, "type": "service"})
    with pytest.raises(ERPError, match="composição"):
        run(erp, "product.update", {"sku": "kit.novo", "version": 0, "data": {}, "type": "service"})


def test_batch_status_is_atomic_across_selection(erp):
    # M-488: "incluir tags" left with details.tags; an old call is accepted and changes nothing.
    items = batch_items(erp, "demo.aparelho", "demo.fone")
    before = erp.snapshot()
    result = run(erp, "product.batch", {"items": items, "add_tags": ["azul", "Mala"]})
    assert result["updated"] == 0
    assert erp.snapshot()["products"] == before["products"]
    update(erp, unit="UN")
    update(erp, sku="demo.fone", unit="UN")
    before = erp.snapshot()
    stale = batch_items(erp, "demo.aparelho", "demo.fone")
    stale[1]["version"] = 0
    with pytest.raises(ERPError, match="mudou"):
        run(erp, "product.batch", {"items": stale, "status": "inactive"})
    assert erp.snapshot() == before
    run(erp, "product.batch", {"items": batch_items(erp, "demo.fone"), "status": "inactive"})
    with pytest.raises(ERPError):
        run(erp, "product.batch", {"items": batch_items(erp, "demo.fone"), "status": "deleted"})


def test_m490_price_adjust_is_accepted_and_changes_nothing(erp):
    """M-490 (05/12/2026): Novo preço / Acrescer / Descontar no longer change the product (it has
    no own price): accepted, never refused (not even what was refused before), nothing written."""
    with erp.connection() as db:
        db.execute("INSERT INTO product_pricing VALUES ('demo.aparelho','100.0000',NULL)")
    items = batch_items(erp, "demo.aparelho", "demo.fone")
    before = erp.snapshot()
    for body in (
        {"items": items, "action": "increase", "mode": "percent", "amount": "12.5"},
        {"items": items, "action": "decrease", "mode": "value", "amount": "500"},
        {"items": [{"sku": "nao.existe", "version": 9}], "action": "set", "amount": "x"},
    ):
        result = run(erp, "product.price_adjust", body)
        assert result["changes"] == [] and result["published"] is False
        assert result["external_writes"] is False
    assert erp.snapshot()["products"] == before["products"]
    assert stored_price(erp, "demo.aparelho") == "100.0000"
    assert stored_price(erp, "demo.fone") is None


def test_m490_save_new_and_clone_ignore_the_price_and_keep_the_cost(erp):
    """Salvar, Novo e Clonar gravam sem erro com o preço no corpo (até inválido); o preço não é
    gravado nem mostrado; o custo que vem junto é gravado; o preço gravado antes fica como está
    até a limpeza (nenhum salvar o tira)."""
    with erp.connection() as db:
        db.execute("INSERT INTO product_pricing VALUES ('demo.aparelho','1.00',NULL)")
    update(erp, name="Com preço junto", price="NaN", cost_price="630")
    update(erp, version=1, price="20", unit="UN")
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    assert "price" not in product and product["cost_price"] == "630.0000"
    assert product["name"] == "Com preço junto" and product["details"]["unit"] == "UN"
    assert stored_price(erp, "demo.aparelho") == "1.00"
    with erp.connection() as db:
        kept = db.execute("SELECT count(*) FROM product_price_history").fetchone()[0]
        assert kept == 0
    run(
        erp,
        "product.create",
        {"sku": "novo.m490", "name": "Novo", "price": "abc", "cost_price": "12.5"},
    )
    run(erp, "product.clone", {"sku": "demo.aparelho", "new_sku": "clone.m490", "name": "Clone"})
    products = {p["sku"]: p for p in erp.snapshot()["products"]}
    assert products["novo.m490"]["cost_price"] == "12.5000"
    assert products["clone.m490"]["cost_price"] == "630.0000"
    assert "price" not in products["novo.m490"] and "price" not in products["clone.m490"]
    assert stored_price(erp, "novo.m490") is None and stored_price(erp, "clone.m490") is None


def test_removal_keeps_history_blocks_sales_and_refuses_stock_or_structure(erp):
    with pytest.raises(ERPError, match="estoque"):
        run(erp, "product.delete", {"items": batch_items(erp, "demo.aparelho")})
    run(erp, "product.create", {"sku": "novo", "name": "Novo"})
    run(erp, "product.delete", {"items": batch_items(erp, "novo")})
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "novo")
    assert product["details"]["status"] == "deleted"
    with pytest.raises(ERPError, match="inativo"):
        order(erp, external="DEL", sku="novo")
    with pytest.raises(ERPError, match="Restaure"):
        update(erp, sku="novo", version=1, brand="X")
    run(erp, "product.restore", {"items": batch_items(erp, "novo")})
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "novo")
    assert product["details"]["status"] == "inactive"
    with erp.connection() as db:
        assert [r["version"] for r in product_details.history(db, "novo")] == [2, 1]


def status(erp, sku):
    with erp.connection() as db:
        return product_details.details(db, sku)["status"]


def kit_with_part(erp, kit="b1.12.20", part="b1.20"):
    run(erp, "product.create", {"sku": part, "name": "Peça"})
    components = [{"sku": part, "quantity": "1"}]
    run(
        erp,
        "product.create",
        {"sku": kit, "name": "Kit", "kind": "kit", "components": components},
    )
    return kit, part


def test_m461_only_a_deleted_kit_lets_its_part_be_deleted(erp):
    kit, part = kit_with_part(erp)
    refusal = "Para excluir, b1.20 compõe b1.12.20"
    with pytest.raises(ERPError, match=refusal):
        run(erp, "product.delete", {"items": batch_items(erp, part)})
    update(erp, sku=kit, status="inactive")
    with pytest.raises(ERPError, match=refusal):
        run(erp, "product.delete", {"items": batch_items(erp, part)})
    assert status(erp, part) == "active"
    run(erp, "product.delete", {"items": batch_items(erp, kit)})
    # Only deleting looks past the deleted kit: turning its part into a service is still refused.
    with pytest.raises(ERPError, match="Para virar serviço, b1.20 compõe"):
        run(erp, "product.update", {"sku": part, "version": 0, "data": {}, "type": "service"})
    run(erp, "product.delete", {"items": batch_items(erp, part)})
    assert status(erp, part) == "deleted"


def test_m461_a_kit_comes_back_only_with_its_parts(erp):
    kit, part = kit_with_part(erp)
    run(erp, "product.create", {"sku": "solto", "name": "Solto"})
    # Kit and part in the same selection, in any order.
    run(erp, "product.delete", {"items": batch_items(erp, part, kit, "solto")})
    with pytest.raises(ERPError, match="b1.12.20 usa peça excluída: b1.20") as refused:
        run(erp, "product.restore", {"items": batch_items(erp, "solto", kit)})
    assert refused.value.status == 409
    assert status(erp, "solto") == status(erp, kit) == "deleted"
    with pytest.raises(ERPError, match="b1.20"):
        run(erp, "product.clone", {"sku": kit, "new_sku": "b1.copia", "name": "Cópia"})
    run(erp, "product.restore", {"items": batch_items(erp, kit, part)})
    assert status(erp, kit) == status(erp, part) == "inactive"
    run(erp, "product.delete", {"items": batch_items(erp, kit, part)})
    run(erp, "product.restore", {"items": batch_items(erp, part)})
    run(erp, "product.restore", {"items": batch_items(erp, kit)})
    assert status(erp, kit) == "inactive"


def test_clone_copies_register_without_codes_or_stock(erp):
    update(
        erp,
        brand="Marca",
        gtin="4006381333931",
        dun=[{"code": "17891234567892", "quantity": "6"}],
        tags=["Azul"],
        price="20",
        cost_price="15",
        unit="UN",
        gross_weight_kg="0.8",
        length_cm="20",
        short_description_html="<p>Curta</p>",
    )
    run(
        erp,
        "product.update",
        {
            "sku": "demo.aparelho",
            "version": 1,
            "data": {},
            "tax": {"version": 0, "data": {"ncm": "85171300"}, "reason": "teste"},
        },
    )
    run(
        erp,
        "product.clone",
        {"sku": "demo.aparelho", "new_sku": "demo.copia", "name": "Cópia"},
    )
    products = {p["sku"]: p for p in erp.snapshot()["products"]}
    clone = products["demo.copia"]
    # M-488: the rest of the register goes; the removed fields do not exist to go.
    assert clone["details"]["unit"] == "UN" and clone["details"]["gross_weight_kg"] == "0.800"
    assert clone["details"]["length_cm"] == "20.000"
    assert clone["details"]["short_description_html"] == "<p>Curta</p>"
    assert clone["details"]["gtin"] == "" and clone["details"]["status"] == "active"
    assert not set(clone["details"]) & product_details.REMOVED_FIELDS
    # M-490: no own price (the "price" of the save was ignored); the cost goes to the clone.
    assert clone["tax"]["data"]["ncm"] == "85171300" and "price" not in clone
    assert clone["cost_price"] == "15.0000"
    assert all(b["physical"] == "0" or float(b["physical"]) == 0 for b in clone["balances"])
    with pytest.raises(ERPError, match="já cadastrado"):
        run(erp, "product.clone", {"sku": "demo.aparelho", "new_sku": "demo.copia", "name": "X"})
    run(
        erp,
        "product.create",
        {
            "sku": "kit.base",
            "name": "K",
            "kind": "kit",
            "components": [{"sku": "demo.aparelho", "quantity": "2"}],
        },
    )
    run(erp, "product.clone", {"sku": "kit.base", "new_sku": "kit.copia", "name": "K2"})
    products = {p["sku"]: p for p in erp.snapshot()["products"]}
    assert products["kit.copia"]["components"] == products["kit.base"]["components"]


def test_mirror_fill_only_touches_unedited_rows_and_replays_safely(erp):
    from app.erp_local.catalog_metadata import apply_mirror

    run(erp, "product.create", {"sku": "s001", "name": "Conserto"})
    update(erp, sku="demo.fone", unit="CX")
    before = balance(erp)
    rows = [
        {"sku": "s001", "tipo": "S", "min_stock": 0, "categoria_nome": None},
        {"sku": "demo.aparelho", "tipo": "S", "min_stock": 3, "categoria_nome": "Celular"},
        {"sku": "demo.fone", "tipo": "P", "min_stock": 9, "categoria_nome": "Celular"},
        {"sku": "nao.existe", "tipo": "P", "min_stock": 1, "categoria_nome": None},
    ]
    report = apply_mirror(erp, rows)
    assert report["unknown_sku"] == 1 and report["already_edited"] == 1
    assert report["services"] == 1
    assert [r["sku"] for r in report["refused"]] == ["demo.aparelho"]
    products = {p["sku"]: p for p in erp.snapshot()["products"]}
    assert products["s001"]["kind"] == "service"
    assert products["demo.aparelho"]["kind"] == "simple"
    assert products["demo.fone"]["details"]["unit"] == "CX"
    assert balance(erp) == before
    apply_mirror(
        erp, [{"sku": "demo.aparelho", "tipo": "P", "min_stock": 3, "categoria_nome": "Celular"}]
    )
    products = {p["sku"]: p for p in erp.snapshot()["products"]}
    # M-488: the mirror's minimum stock is no longer stored; the category still loads.
    assert "stock_min" not in products["demo.aparelho"]["details"]
    assert products["demo.aparelho"]["category"]["path"][0]["name"] == "Celular"


def bling_row(identifier, **extra):
    return {
        "kind": "product",
        "data": {
            "id": identifier,
            "tipo": "P",
            "unidade": "un",
            "marca": "Marca Real",
            "gtin": "4006381333931",
            "gtinEmbalagem": "",
            "pesoLiquido": 0.5,
            "pesoBruto": 0,
            "volumes": 1,
            "itensPorCaixa": 0,
            "tipoProducao": "T",
            "condicao": 1,
            "freteGratis": False,
            "dataValidade": "0000-00-00",
            "descricaoCurta": "<p onclick='x()'>Oi</p>",
            "descricaoComplementar": "",
            "linkExterno": "www.sem-protocolo.test",
            "observacoes": "",
            "estoque": {"minimo": 3, "maximo": 0, "crossdocking": 0, "localizacao": "A1"},
            "dimensoes": {"largura": 0.15, "altura": 8, "profundidade": 0, "unidadeMedida": 0},
            "categoria": {"id": 77},
            "tributacao": {
                "origem": 0,
                "ncm": "42021210",
                "cest": "",
                "codigoExcecaoTipi": "0",
                "percentualTributos": 0,
                "spedTipoItem": "00",
            },
            "fornecedor": {
                "id": 9,
                "contato": {"id": 555, "nome": "Fornecedor Real"},
                "codigo": "F-1",
                "precoCusto": 12.5,
                "precoCompra": 0,
            },
            "estrutura": {"componentes": []},
            "image_paths": ["/foto.png"],
            **extra,
        },
    }


def with_origin(erp, sku, source_id):
    with erp.connection() as db:
        db.execute(
            "INSERT INTO catalog_origin VALUES (?,?)",
            (
                sku,
                dumps(
                    {
                        "bling_product_id": str(source_id),
                        "catalog_state": "ready",
                        "sellable": True,
                        "stock_state": "known",
                        "source_status": "A",
                    }
                ),
            ),
        )


def test_bling_read_fills_register_keeps_unknowns_and_never_touches_stock(erp):
    from app.erp_local.bling_compat import local_id
    from app.erp_local.catalog_metadata import apply_bling_read

    with_origin(erp, "demo.aparelho", 1001)
    update(erp, price="99")  # M-490: ignored; the price below is one stored before M-490
    with erp.connection() as db:
        db.execute("UPDATE product_pricing SET price='99.0000' WHERE sku='demo.aparelho'")
        db.execute("DELETE FROM product_details_history WHERE sku='demo.aparelho'")
    before = balance(erp)
    rows = [
        {"kind": "category", "data": {"id": "77", "name": "Malas", "parent_id": None}},
        bling_row(1001),
        bling_row(9999),
    ]
    report = apply_bling_read(erp, rows)
    assert report["updated"] == 1 and report["unknown_sku"] == 1
    assert report["categories"] == 1 and report["with_images_at_origin"] == 1
    # M-488: the 23 removed fields are not read (not even the bad link is tried).
    assert report["skipped_fields"] == {}
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    d = product["details"]
    assert d["unit"] == "UN" and d["gtin"] == "4006381333931" and d["gross_weight_kg"] is None
    # Bling's measures in m become cm, as before; the unit itself is not stored.
    assert d["width_cm"] == "15.000" and d["height_cm"] == "800.000" and d["length_cm"] is None
    assert d["short_description_html"] == "<p>Oi</p>"
    with erp.connection() as db:
        stored = db.execute("SELECT data FROM product_details WHERE sku='demo.aparelho'")
        assert not set(json.loads(stored.fetchone()[0])) & product_details.REMOVED_FIELDS
    # M-489: CEST, TIPI, item type and the other fiscal fields that left are not stored.
    assert product["tax"]["data"] == {"ncm": "42021210", "origin": "0"}
    with erp.connection() as db:
        stored = db.execute("SELECT data FROM product_tax WHERE sku='demo.aparelho'")
        assert json.loads(stored.fetchone()[0]) == {"ncm": "42021210", "origin": "0"}
    assert product["category"]["path"][0]["name"] == "Malas"
    supplier = product["suppliers"]["rows"][0]
    assert supplier["contact"]["name"] == "Fornecedor Real" and supplier["code"] == "F-1"
    assert supplier["cost_price"] == "12.5000" and supplier["is_default"] is True
    # M-490: the read never touches the price stored before (only limpar_preco_m490 does).
    assert stored_price(erp, "demo.aparelho") == "99.0000" and balance(erp) == before
    with erp.connection() as db:
        assert local_id(db, "contact", 555) == supplier["contact_id"]
        assert local_id(db, "category", 77) == product["category"]["id"]
    again = apply_bling_read(erp, rows)
    assert again["updated"] == 0 and again["refused"] == [] and again["already_imported"] == 1


def test_m489_bling_read_stores_origin_and_ncm_only_and_loads_the_same_sheets(erp):
    """4. Carga do Bling: none of the 12 fiscal fields is stored, whatever Bling has in them; the
    origin and NCM load does not change (a sheet with only a CEST at the origin still brings the
    origin, as before; one with nothing brings no sheet)."""
    from app.erp_local.catalog_metadata import apply_bling_read

    cheio = {
        "origem": 1,
        "ncm": "8517.13.00",
        "cest": "21.064.00",
        "spedTipoItem": "00",
        "codigoListaServicos": "",
        "codigoExcecaoTipi": "001",
        "dadosAdicionais": "Informação",
        "percentualTributos": 12.5,
        "valorBaseStRetencao": 1,
        "valorStRetencao": 2,
        "valorICMSSubstituto": 3,
        "valorPisFixo": 0.5,
        "valorCofinsFixo": 0.7,
    }
    with_origin(erp, "demo.aparelho", 1001)
    with_origin(erp, "demo.fone", 1002)
    with_origin(erp, "demo.kit", 1003)
    report = apply_bling_read(
        erp,
        [
            bling_row(1001, tributacao=cheio),
            bling_row(1002, tributacao={"origem": 2, "ncm": "", "cest": "2106400"}),
            bling_row(1003, tributacao={"origem": 0, "ncm": "", "cest": ""}),
        ],
    )
    assert report["refused"] == [] and report["skipped_fields"] == {}
    with erp.connection() as db:
        stored = {
            r["sku"]: json.loads(r["data"]) for r in db.execute("SELECT sku,data FROM product_tax")
        }
    assert stored == {
        "demo.aparelho": {"origin": "1", "ncm": "85171300"},
        "demo.fone": {"origin": "2", "ncm": ""},
    }


def test_bling_read_preserves_own_edits_and_flags_structure_differences(erp):
    from app.erp_local.catalog_metadata import apply_bling_read

    with_origin(erp, "demo.fone", 1002)
    update(erp, sku="demo.fone", unit="CX")
    with_origin(erp, "demo.aparelho", 1001)
    report = apply_bling_read(
        erp,
        [
            bling_row(1002),
            bling_row(
                1001, estrutura={"componentes": [{"produto": {"id": 1002}, "quantidade": 1}]}
            ),
        ],
    )
    products = {p["sku"]: p for p in erp.snapshot()["products"]}
    assert report["edited_here"] == 1
    assert products["demo.fone"]["details"]["unit"] == "CX"
    assert report["structure_differences"] == ["demo.aparelho"]
    assert products["demo.aparelho"]["structure"]["components"] == []


def test_bling_read_refuses_bad_service_conversion_without_stopping_others(erp):
    from app.erp_local.catalog_metadata import apply_bling_read

    with_origin(erp, "demo.aparelho", 1001)
    run(erp, "product.create", {"sku": "novo.serv", "name": "Conserto"})
    with_origin(erp, "novo.serv", 1003)
    report = apply_bling_read(erp, [bling_row(1001, tipo="S"), bling_row(1003, tipo="S", gtin="")])
    assert [r["code"] for r in report["refused"]] == ["product_has_stock"]
    assert report["services"] == 1
    products = {p["sku"]: p for p in erp.snapshot()["products"]}
    assert products["novo.serv"]["kind"] == "service"
    assert products["demo.aparelho"]["kind"] == "simple"


def test_virtual_kit_from_bling_gets_parts_and_loses_only_its_own_balance(erp):
    from app.erp_local import product_structures
    from app.erp_local.catalog_metadata import convert_virtual_kits

    erp.command("vk1", "product.create", {"sku": "demo.vk", "name": "Kit novo"})
    erp.command(
        "vk2",
        "stock.post",
        {"sku": "demo.vk", "depot": "geral", "type": "E", "quantity": "3", "reason": "abertura"},
    )
    with_origin(erp, "demo.vk", 2001)
    with_origin(erp, "demo.aparelho", 1001)
    before = balance(erp)
    rows = [
        {
            "kind": "product",
            "data": {
                "id": 2001,
                "estrutura": {
                    "tipoEstoque": "V",
                    "componentes": [{"produto": {"id": 1001}, "quantidade": 2}],
                },
            },
        }
    ]
    report = convert_virtual_kits(erp, rows)
    assert report["converted"] == 1 and report["balances_cleared"] == 1 and not report["refused"]
    with erp.connection() as db:
        _, recipes = product_structures.graph(db)
        assert erp.balance(db, "demo.vk", "geral")[0] == 0
        assert erp.product(db, "demo.vk")["kind"] == "kit"
    assert recipes["demo.vk"][0]["sku"] == "demo.aparelho"
    assert balance(erp) == before
    assert convert_virtual_kits(erp, rows)["converted"] == 0


def test_kit_with_local_parts_is_reported_and_never_overwritten(erp):
    from app.erp_local import product_structures
    from app.erp_local.catalog_metadata import convert_virtual_kits

    with erp.connection() as db:
        _, recipes = product_structures.graph(db)
    sku, mine = next((s, r) for s, r in recipes.items() if r)
    with_origin(erp, sku, 3001)
    with_origin(erp, mine[0]["sku"], 3002)
    rows = [
        {
            "kind": "product",
            "data": {
                "id": 3001,
                "estrutura": {
                    "tipoEstoque": "V",
                    "componentes": [{"produto": {"id": 3002}, "quantidade": 99}],
                },
            },
        }
    ]
    assert convert_virtual_kits(erp, rows)["conflicts"] == [sku]
    with erp.connection() as db:
        assert product_structures.graph(db)[1][sku] == mine


def test_m488_a_save_from_the_screen_keeps_the_rest_and_the_removed_fields_as_stored(erp):
    """A save of a product not cleaned yet (the stored row still has the removed fields) keeps
    every remaining field and the catalogue cost as they were, and the 23 as stored (not shown)."""
    update(
        erp,
        cost_price="630.1234",
        unit="UN",
        gtin="4006381333931",
        width_cm="9",
        short_description_html="<p>Curta</p>",
    )
    with erp.connection() as db:
        stored = json.loads(
            db.execute("SELECT data FROM product_details WHERE sku='demo.aparelho'").fetchone()[0]
        )
        db.execute(
            "UPDATE product_details SET data=? WHERE sku='demo.aparelho'",
            (dumps({**stored, **OLD_FIELDS}),),
        )
        before = product_details.details(db, "demo.aparelho")
    # What the screen still has: name, measures, short description.
    update(
        erp,
        version=1,
        name="Produto da tela",
        gross_weight_kg="1.2",
        short_description_html="<p>Curta nova</p>",
    )
    with erp.connection() as db:
        after = product_details.details(db, "demo.aparelho")
        row = db.execute("SELECT data FROM product_details WHERE sku='demo.aparelho'").fetchone()
        cost = db.execute(
            "SELECT cost_price FROM product_pricing WHERE sku='demo.aparelho'"
        ).fetchone()[0]
    for field in ["unit", "gtin", "gtin_tax", "status", "width_cm", "height_cm", "length_cm"]:
        assert after[field] == before[field], field
    assert after["short_description_html"] == "<p>Curta nova</p>"
    assert after["gross_weight_kg"] == "1.200" and cost == "630.1234"
    assert not set(after) & product_details.REMOVED_FIELDS
    stored = json.loads(row[0])
    assert {k: stored[k] for k in OLD_FIELDS} == OLD_FIELDS


def _m488_old_row(erp, sku, version=1, *, history=True):
    """A row as stored before M-488, still to be cleaned: exceptions (i) and (ii) of the cleanup
    (unit of the measures in m; no gross weight, with a net weight)."""
    data = {
        **product_details.empty(),
        "unit": "UN",
        "height_cm": "5.000",
        "width_cm": "9.500",
        "length_cm": "17.000",
        **OLD_FIELDS,
        "dimension_unit": "m",
        "net_weight_kg": "0.500",
    }
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO product_details VALUES (?,?,?,?)",
            (sku, version, dumps(data), "2026-11-05T00:00:00Z"),
        )
        if history:
            db.execute(
                "INSERT INTO product_details_history VALUES (?,?,?,?,?)",
                (sku, version, dumps(data), "carga antiga", "2026-11-05T00:00:00Z"),
            )
    return data


def _m488_stored(erp, sku):
    with erp.connection() as db:
        row = db.execute("SELECT version,data FROM product_details WHERE sku=?", (sku,)).fetchone()
    return row[0], json.loads(row[1])


def test_m488_no_save_takes_the_removed_fields_before_the_cleanup(erp):
    """Review of M-488: between publishing and limpar_campos_m488 (and for its exceptions (i) and
    (ii) after it), the save, the batch situation, Excluir/Restaurar and the Bling situation robot
    write a new version without touching the 23 stored keys; the cleanup still sees them, copies
    them and lists the exceptions."""
    from app.erp_local import limpar_campos_m488 as limpeza

    run(erp, "product.create", {"sku": "x.metro", "name": "X"})
    old = _m488_old_row(erp, "x.metro")
    removed = {k: old[k] for k in OLD_FIELDS}
    steps = [
        ("product.update", {"sku": "x.metro", "version": 1, "data": {"name": "Novo nome"}}),
        ("catalog.follow.status", {"sku": "x.metro", "status": "inactive", "source_status": "I"}),
        ("product.batch", {"items": [{"sku": "x.metro", "version": 3}], "status": "active"}),
        ("product.delete", {"items": [{"sku": "x.metro", "version": 4}]}),
        ("product.restore", {"items": [{"sku": "x.metro", "version": 5}]}),
    ]
    for version, (kind, payload) in enumerate(steps, start=2):
        run(erp, kind, payload)
        now, stored = _m488_stored(erp, "x.metro")
        assert now == version, kind
        assert {k: stored[k] for k in OLD_FIELDS} == removed, kind
    assert stored["status"] == "inactive" and stored["length_cm"] == "17.000"
    with erp.connection() as db:
        assert not set(product_details.details(db, "x.metro")) & product_details.REMOVED_FIELDS
        plano = limpeza.plano(db)
    assert [r["sku"] for r in plano["excecao_i"]] == ["x.metro"]
    assert [r["sku"] for r in plano["excecao_ii"]] == ["x.metro"]


def test_m488_a_row_without_history_keeps_the_removed_fields_in_the_previous_version(erp):
    run(erp, "product.create", {"sku": "x.velho", "name": "X"})
    old = _m488_old_row(erp, "x.velho", 2, history=False)
    run(erp, "product.update", {"sku": "x.velho", "version": 2, "data": {"status": "inactive"}})
    with erp.connection() as db:
        previous = db.execute(
            "SELECT data FROM product_details_history WHERE sku='x.velho' AND version=2"
        ).fetchone()[0]
    assert json.loads(previous) == old


def test_m488_help_and_parity_texts_no_longer_list_the_removed_fields():
    """Review of M-488: the "Comece aqui" help no longer promises the Voltagem in the product, and
    the "Equivalência REA" page no longer lists the removed fields as tested in the register."""
    from pathlib import Path

    from app.erp_local.parity import parity_status

    app_js = (Path(product_details.__file__).parent / "static" / "app.js").read_text()
    guide = next(line for line in app_js.splitlines() if "['Produtos e anúncios" in line)
    assert "Voltagem" not in guide and "as medidas da embalagem e os Vínculos" in guide
    rows = {r["id"]: r for r in parity_status()["contracts"]}
    tested = rows["product_details"]["remaining"].split("M-488")[0]
    for gone in ["condição", "peso líquido", "DUN", "tags", "mínimo", "volumes", "link"]:
        assert gone not in tested, gone
    assert "saíram do cadastro" in rows["product_details"]["remaining"]
    actions = rows["product_actions"]["remaining"]
    for gone in ["tags", "marca", "DUN"]:
        assert gone not in actions, gone
