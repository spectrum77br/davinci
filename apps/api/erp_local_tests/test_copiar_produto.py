"""Produtos 2 › Incluir › Copiar produto (M-230 item 8): the products a copy created in DaVinci come
into the catalog on the quick round, with the Categoria of the product they copied. DaVinci's
copies are a double here: nothing leaves this process."""

import json

from test_core import run

from app.erp_local import categories, service_loop


def link(erp, sku, source):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
            (sku, json.dumps({"bling_product_id": source, "catalog_state": "ready"})),
        )


def row(source, sku, formato="S"):
    return {
        "id": "m" + source,
        "bling_product_id": source,
        "sku": sku,
        "name": "Produto " + sku,
        "formato": formato,
        "situacao": "A",
        "price": "99.90",
        "cost_price": None,
        "bling_cost_price": "20.0000",
        "updated_at": "2026-12-02T12:00:00+00:00",
    }


def step(tipo, codigo, origem, bling_id, criado=True):
    return {
        "tipo": tipo,
        "codigo": codigo,
        "origem": origem,
        "estado": "ok",
        "criado": criado,
        "bling_id": bling_id,
    }


# demo.fone (simple) copied to .us; demo.kit copied to .us: its part demo.aparelho.us was created,
# demo.fone.us already existed (created by the first copy).
COPIES = {
    "copies": [
        {
            "origem": "demo.fone",
            "codigo": "demo.fone.us",
            "codigos": [step("simples", "demo.fone.us", "demo.fone", 900)],
        },
        {
            "origem": "demo.kit",
            "codigo": "demo.aparelho.us+demo.fone.us",
            "codigos": [
                step("peca", "demo.aparelho.us", "demo.aparelho", 901),
                step("kit", "demo.aparelho.us+demo.fone.us", "demo.kit", 902),
            ],
        },
    ],
    "products": [
        row("900", "demo.fone.us"),
        row("901", "demo.aparelho.us"),
        row("902", "demo.aparelho.us+demo.fone.us", "E"),
    ],
    "components": [
        {"kit_bling_product_id": "902", "component_bling_product_id": "901", "quantity": "1"},
        {"kit_bling_product_id": "902", "component_bling_product_id": "900", "quantity": "1"},
    ],
}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Reader:
    def __init__(self, data=None, fail=None):
        self.data, self.fail, self.calls = data or COPIES, fail, 0

    def __call__(self):
        self.calls += 1
        if self.fail:
            raise self.fail
        return json.loads(json.dumps(self.data))


def category(erp, name):
    return run(erp, "category.save", {"data": {"name": name}})["id"]


def assign(erp, sku, category_id, version=0):
    run(
        erp,
        "category.assign",
        {"items": [{"sku": sku, "version": version, "category_id": category_id}]},
    )


def category_of(erp, sku):
    with erp.connection() as db:
        return categories.document_snapshot(db, sku)


def kind_and_parts(erp, sku):
    with erp.connection() as db:
        found = db.execute("SELECT kind,components FROM products WHERE sku=?", (sku,)).fetchone()
    if not found:
        return None
    return found["kind"], sorted(p["sku"] for p in json.loads(found["components"] or "[]"))


def origin_of(erp, sku):
    with erp.connection() as db:
        found = db.execute("SELECT data FROM catalog_origin WHERE sku=?", (sku,)).fetchone()
    return json.loads(found[0]) if found else None


def scene(erp):
    link(erp, "demo.aparelho", "100")
    link(erp, "demo.fone", "101")
    link(erp, "demo.kit", "500")
    ids = {name: category(erp, name) for name in ("Fones", "Aparelhos", "Kits")}
    assign(erp, "demo.fone", ids["Fones"])
    assign(erp, "demo.aparelho", ids["Aparelhos"])
    assign(erp, "demo.kit", ids["Kits"])
    return ids


def test_a_ready_copy_comes_in_on_the_quick_round_with_the_origin_category(erp):
    ids = scene(erp)
    reader, clock, state = Reader(), Clock(), {}
    report = service_loop.copy_follow(erp, state, reader=reader, clock=clock)
    assert report["state"] == "read" and report["refused"] == {}
    assert report["catalog"]["created"] == 3 and report["categories"] == 3
    assert kind_and_parts(erp, "demo.fone.us") == ("simple", [])
    assert kind_and_parts(erp, "demo.aparelho.us") == ("simple", [])
    assert kind_and_parts(erp, "demo.aparelho.us+demo.fone.us") == (
        "kit",
        ["demo.aparelho.us", "demo.fone.us"],
    )
    assert origin_of(erp, "demo.fone.us")["bling_product_id"] == "900"
    assert category_of(erp, "demo.fone.us")["id"] == ids["Fones"]
    assert category_of(erp, "demo.aparelho.us")["id"] == ids["Aparelhos"]
    assert category_of(erp, "demo.aparelho.us+demo.fone.us")["id"] == ids["Kits"]
    with erp.connection() as db:
        history = db.execute(
            "SELECT operation_key,actor FROM own_product_category_history WHERE sku=?",
            ("demo.fone.us",),
        ).fetchall()
    assert [tuple(h) for h in history] == [
        ("copy-follow-v1:category:demo.fone.us", "Copiar produto")
    ]
    # Within a minute nothing is read; after it, nothing new comes in twice.
    clock.now += 59
    assert service_loop.copy_follow(erp, state, reader=reader, clock=clock) == {"state": "waiting"}
    assert reader.calls == 1
    clock.now += 2
    again = service_loop.copy_follow(erp, state, reader=reader, clock=clock)
    assert again == {"state": "read", "categories": 0, "refused": {}}
    assert reader.calls == 2


def test_a_category_a_person_chose_or_an_origin_without_one_is_left_alone(erp):
    ids = scene(erp)
    # demo.aparelho has no category any more; demo.fone.us is already here with a person's choice.
    with erp.connection() as db:
        db.execute("DELETE FROM own_product_categories WHERE sku='demo.aparelho'")
    with erp.connection() as db:
        db.execute("INSERT INTO products VALUES ('demo.fone.us','Fone US','simple','[]')")
    link(erp, "demo.fone.us", "900")
    other = category(erp, "Outra")
    assign(erp, "demo.fone.us", other)
    report = service_loop.copy_follow(erp, {}, reader=Reader(), clock=Clock())
    assert report["catalog"]["created"] == 2 and report["categories"] == 1
    assert category_of(erp, "demo.fone.us")["id"] == other
    assert category_of(erp, "demo.aparelho.us")["id"] is None
    assert category_of(erp, "demo.aparelho.us+demo.fone.us")["id"] == ids["Kits"]


def test_only_what_the_copy_created_and_nothing_without_copies(erp):
    scene(erp)
    # The kit's part already existed (not created by the copy): it is not the copy's to bring.
    data = json.loads(json.dumps(COPIES))
    data["copies"] = [data["copies"][0]]
    data["copies"][0]["codigos"][0]["criado"] = False
    assert service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock()) == {
        "state": "none"
    }
    assert kind_and_parts(erp, "demo.fone.us") is None
    empty = {"copies": [], "products": [], "components": []}
    assert service_loop.copy_follow(erp, {}, reader=Reader(empty), clock=Clock()) == {
        "state": "none"
    }


def test_a_failed_read_never_stops_the_loop_and_waits_five_minutes(erp):
    reader, clock, state = Reader(fail=OSError("DaVinci fora")), Clock(), {}
    report = service_loop.copy_follow(erp, state, reader=reader, clock=clock)
    assert report == {"state": "read_error", "code": "OSError"}
    clock.now += 61
    assert service_loop.copy_follow(erp, state, reader=reader, clock=clock) == {"state": "waiting"}
    clock.now += 240
    assert service_loop.copy_follow(erp, state, reader=reader, clock=clock)["state"] == "read_error"
    assert reader.calls == 2


def test_the_query_reads_only_ready_copies_and_their_rows():
    sql = service_loop.COPIES_SQL
    assert "estado='pronta'" in sql and "davinci.produto_copias" in sql
    assert "davinci.bling_kit_components" in sql and "interval '24 hours'" in sql
    # M-244: and copies whose old excluded row DaVinci already turned into the copy's.
    assert """codigos @> '[{"limpeza": "feita"}]'::jsonb""" in sql


# ── M-244: the old excluded row becomes the copy's ────────────────────────


def old_row(erp, sku, source, *, kind="simple", parts=None, gtin="7908000000001"):
    """The excluded product here (same code, the excluded one's Bling id) with what it carried:
    stock, details with EAN and measures, images, prices, a recipe and a category."""
    from app.erp_local import product_details

    with erp.connection() as db:
        db.execute(
            "INSERT INTO products VALUES (?,?,?,?)",
            (sku, "Velho " + sku, kind, json.dumps(parts or [])),
        )
        db.execute(
            "INSERT INTO catalog_origin VALUES (?,?)",
            (
                sku,
                json.dumps(
                    {
                        "bling_product_id": source,
                        "catalog_state": "ready",
                        "stock_state": "known",
                        "sellable": False,
                        "source_status": "E",
                    }
                ),
            ),
        )
        db.execute("INSERT INTO product_pricing VALUES (?,?,?)", (sku, "5.00", "3.0000"))
        current = product_details.details(db, sku)
        data = {k: v for k, v in current.items() if k != "version"}
        old = {
            **data,
            "status": "inactive",
            "gtin": gtin,
            "gross_weight_kg": "0.5",
            "short_description_html": "<p>Velha</p>",
            # M-488: a row stored before the 23 fields left the product, not cleaned yet.
            "brand": "Velha",
            "dimension_unit": "m",
            "net_weight_kg": "0.4",
        }
        product_details.store(erp, db, "old-details", sku, current, old)
        db.execute(
            "INSERT INTO product_images VALUES (?,?,?,?)",
            (sku, 1, json.dumps([{"id": "11111111-1111-1111-1111-111111111111", "alt": ""}]), "x"),
        )
        if kind == "kit":
            db.execute(
                "INSERT INTO product_structures VALUES (?,?,?)",
                (sku, 1, json.dumps({"mode": "virtual", "components": parts, "expanded": parts})),
            )
    if kind == "simple":
        run(
            erp,
            "stock.post",
            {"sku": sku, "depot": "geral", "type": "E", "quantity": "5", "reason": "teste"},
        )


def reused(tipo, codigo, origem, bling_id, old):
    return {
        **step(tipo, codigo, origem, bling_id),
        "linha": {"id": "linha-" + codigo, "sku": codigo, "bling_product_id": old},
        "limpeza": "feita",
    }


def movements(erp, sku):
    with erp.connection() as db:
        return [
            tuple(r)
            for r in db.execute(
                "SELECT physical_delta,reason FROM movements WHERE sku=? ORDER BY id", (sku,)
            )
        ]


def test_the_old_excluded_row_becomes_the_copy_once(erp):
    from app.erp_local import bling_mirror, product_details

    ids = scene(erp)
    old_row(erp, "demo.fone.us", "800")
    assign(erp, "demo.fone.us", category(erp, "Velha"))
    before = movements(erp, "demo.fone.us")
    assert before == [("5.000", "teste")]
    data = {
        "copies": [
            {
                "origem": "demo.fone",
                "codigo": "demo.fone.us",
                "estado": "pronta",
                "codigos": [reused("simples", "demo.fone.us", "demo.fone", 900, 800)],
            }
        ],
        "products": [row("900", "demo.fone.us")],
        "components": [],
    }
    report = service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())
    assert report == {"state": "read", "categories": 1, "refused": {}, "reused": 1}
    origin = origin_of(erp, "demo.fone.us")
    assert (origin["bling_product_id"], origin["sellable"], origin["stock_state"]) == (
        "900",
        True,
        "unknown",
    )
    assert kind_and_parts(erp, "demo.fone.us") == ("simple", [])
    with erp.connection() as db:
        name = db.execute("SELECT name FROM products WHERE sku='demo.fone.us'").fetchone()[0]
        pricing = tuple(
            db.execute(
                "SELECT price,cost_price FROM product_pricing WHERE sku='demo.fone.us'"
            ).fetchone()
        )
        details = product_details.details(db, "demo.fone.us")
        history = db.execute(
            "SELECT count(*) FROM product_details_history WHERE sku='demo.fone.us'"
        ).fetchone()[0]
        images = tuple(
            db.execute(
                "SELECT version,data FROM product_images WHERE sku='demo.fone.us'"
            ).fetchone()
        )
    # M-490 (05/12/2026): the robot still sends the price; it is ignored (no own price), the cost
    # is kept.
    assert name == "Produto demo.fone.us" and pricing == (None, "20.0000")
    # No old EAN, measures or sheet; active; the old versions stay in the history.
    assert (
        details["status"],
        details["gtin"],
        details["gross_weight_kg"],
        details["short_description_html"],
    ) == ("active", "", None, "")
    # M-488: nor the removed fields the old sheet still had (they stay only in the history).
    with erp.connection() as db:
        stored = db.execute("SELECT data FROM product_details WHERE sku='demo.fone.us'").fetchone()
    assert not set(json.loads(stored[0])) & product_details.REMOVED_FIELDS
    assert history >= 2 and images == (2, "[]")
    assert category_of(erp, "demo.fone.us")["id"] == ids["Fones"]
    # The movements stay; the mirror sets the stock to the new product's (0) as a movement.
    assert movements(erp, "demo.fone.us") == before
    mirror = bling_mirror.apply_stock(
        erp,
        [
            {"id": "800", "available": "9", "reserved": "0", "updated_at": "2026-12-02"},
            {"id": "900", "available": "0", "reserved": "0", "updated_at": "2026-12-02"},
        ],
    )
    assert mirror["changed"] == 1 and mirror["skipped"] == 1
    assert [(str(float(d)), r) for d, r in movements(erp, "demo.fone.us")][1:] == [
        ("-5.0", "Espelho do Bling")
    ]
    # Once: the next rounds change nothing (a person's later category stays).
    other = category(erp, "Outra")
    assign(erp, "demo.fone.us", other, version=category_of(erp, "demo.fone.us")["version"])
    again = service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())
    assert again == {"state": "read", "categories": 0, "refused": {}, "reused": 0}
    assert category_of(erp, "demo.fone.us")["id"] == other


def test_a_reused_kit_takes_the_copy_composition_after_its_new_parts(erp):
    scene(erp)
    with erp.connection() as db:
        db.execute("INSERT INTO products VALUES ('demo.fone.us','Fone US','simple','[]')")
    link(erp, "demo.fone.us", "900")
    kit = "demo.aparelho.us+demo.fone.us"
    old_parts = [{"sku": "demo.aparelho", "quantity": "2"}]
    old_row(erp, kit, "802", kind="kit", parts=old_parts)
    data = {
        "copies": [
            {
                "origem": "demo.kit",
                "codigo": kit,
                "estado": "pronta",
                "codigos": [
                    step("peca", "demo.aparelho.us", "demo.aparelho", 901),
                    reused("kit", kit, "demo.kit", 902, 802),
                ],
            }
        ],
        "products": [row("901", "demo.aparelho.us"), row("902", kit, "E")],
        "components": [
            {"kit_bling_product_id": "902", "component_bling_product_id": "901", "quantity": "1"},
            {"kit_bling_product_id": "902", "component_bling_product_id": "900", "quantity": "1"},
        ],
    }
    report = service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())
    assert report["reused"] == 1 and report["refused"] == {}
    assert report["catalog"]["created"] == 1  # the new part, never the old kit row
    assert kind_and_parts(erp, kit) == ("kit", ["demo.aparelho.us", "demo.fone.us"])
    assert origin_of(erp, kit)["bling_product_id"] == "902"
    from app.erp_local import product_structures

    with erp.connection() as db:
        product = dict(db.execute("SELECT * FROM products WHERE sku=?", (kit,)).fetchone())
        structure = product_structures.details(db, product)
    assert structure["version"] == 2
    assert sorted(p["sku"] for p in structure["components"]) == [
        "demo.aparelho.us",
        "demo.fone.us",
    ]


def test_a_stopped_copy_brings_only_its_reused_rows(erp):
    scene(erp)
    old_row(erp, "demo.fone.us", "800")
    data = {
        "copies": [
            {
                "origem": "demo.kit",
                "codigo": "demo.aparelho.us+demo.fone.us",
                "estado": "parada",
                "codigos": [
                    step("peca", "demo.aparelho.us", "demo.aparelho", 901),
                    reused("peca", "demo.fone.us", "demo.fone", 900, 800),
                ],
            }
        ],
        "products": [row("900", "demo.fone.us"), row("901", "demo.aparelho.us")],
        "components": [],
    }
    report = service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())
    assert report["reused"] == 1 and "catalog" not in report
    assert origin_of(erp, "demo.fone.us")["bling_product_id"] == "900"
    assert kind_and_parts(erp, "demo.aparelho.us") is None  # comes when the copy is ready


def test_a_reused_row_not_here_comes_in_fresh(erp):
    scene(erp)
    data = {
        "copies": [
            {
                "origem": "demo.fone",
                "codigo": "demo.fone.us",
                "estado": "pronta",
                "codigos": [reused("simples", "demo.fone.us", "demo.fone", 900, 800)],
            }
        ],
        "products": [row("900", "demo.fone.us")],
        "components": [],
    }
    report = service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())
    assert report["reused"] == 0 and report["catalog"]["created"] == 1
    assert origin_of(erp, "demo.fone.us")["bling_product_id"] == "900"


def test_the_reused_row_drops_the_old_suppliers_tax_and_list_prices(erp):
    """As a new copy comes in: no supplier (with its purchase and landed prices), no tax sheet and
    no price of the old product in the own price lists; each with its history, the lists stay."""
    from app.erp_local import product_suppliers, product_tax

    scene(erp)
    old_row(erp, "demo.fone.us", "800")
    supplier = [{"contact_id": "c1", "purchase_price": "4.00", "cost_price": "4.50"}]
    # M-489: an old sheet, with CEST and the item type that left the product: emptied as before.
    tax = {
        **product_tax.empty(),
        "ncm": "85183000",
        "origin": "1",
        "cest": "2106400",
        "item_type": "",
    }
    with erp.connection() as db:
        db.execute(
            "INSERT INTO product_suppliers VALUES ('demo.fone.us',1,?,'x')", (json.dumps(supplier),)
        )
        db.execute(
            "INSERT INTO product_supplier_history VALUES ('demo.fone.us',1,?,'antes',NULL,'x')",
            (json.dumps(supplier),),
        )
        db.execute("INSERT INTO product_tax VALUES ('demo.fone.us',3,?,'x')", (json.dumps(tax),))
        lists = {
            "l1": {"mode": "custom", "prices": {"demo.fone.us": "7.00", "demo.fone": "8.00"}},
            "l2": {"mode": "percent", "prices": {}},
        }
        for identifier, data in lists.items():
            db.execute(
                "INSERT INTO own_price_lists VALUES (?,4,?,'active',?,'x')",
                (identifier, identifier, json.dumps(data)),
            )
    data = {
        "copies": [
            {
                "origem": "demo.fone",
                "codigo": "demo.fone.us",
                "estado": "pronta",
                "codigos": [reused("simples", "demo.fone.us", "demo.fone", 900, 800)],
            }
        ],
        "products": [row("900", "demo.fone.us")],
        "components": [],
    }
    assert service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())["reused"] == 1
    with erp.connection() as db:
        suppliers = product_suppliers.details(db, "demo.fone.us")
        taxes = product_tax.details(db, "demo.fone.us")
        supplier_history = [
            (r["version"], r["reason"]) for r in product_suppliers.history(db, "demo.fone.us")
        ]
        tax_history = [(r["version"], r["reason"]) for r in product_tax.history(db, "demo.fone.us")]
        prices = {
            r["id"]: (r["version"], json.loads(r["data"])["prices"])
            for r in db.execute("SELECT id,version,data FROM own_price_lists")
        }
        result = json.loads(
            db.execute(
                "SELECT result FROM events WHERE operation_key='copy-follow-v1:reuse:900'"
            ).fetchone()[0]
        )
    assert suppliers == {"version": 2, "rows": []}
    assert supplier_history == [(2, "Copiar produto"), (1, "antes")]
    assert taxes == {"version": 4, "data": product_tax.empty()}
    with erp.connection() as db:
        stored = db.execute("SELECT data FROM product_tax WHERE sku='demo.fone.us'").fetchone()[0]
    assert json.loads(stored) == {"origin": None, "ncm": ""}
    assert tax_history == [(4, "Copiar produto")]
    # Only the old product's price goes; the other list is untouched.
    assert prices == {"l1": (5, {"demo.fone": "8.00"}), "l2": (4, {})}
    assert result["price_lists"] == [{"id": "l1", "price": "7.00"}]
    assert {"suppliers", "tax", "price_lists"} <= set(result["cleared"])


def test_m489_an_empty_old_tax_sheet_is_left_as_it_was_when_the_row_is_reused(erp):
    """M-489: a sheet with nothing filled in (only the old empty keys of the 12 fields that left)
    stays as it was, as before: no new version only because the keys are there."""
    from app.erp_local import product_tax

    scene(erp)
    old_row(erp, "demo.fone.us", "800")
    vazio = {"origin": None, "ncm": "", **dict.fromkeys(product_tax.REMOVED_FIELDS, "")}
    with erp.connection() as db:
        db.execute("INSERT INTO product_tax VALUES ('demo.fone.us',3,?,'x')", (json.dumps(vazio),))
    data = {
        "copies": [
            {
                "origem": "demo.fone",
                "codigo": "demo.fone.us",
                "estado": "pronta",
                "codigos": [reused("simples", "demo.fone.us", "demo.fone", 900, 800)],
            }
        ],
        "products": [row("900", "demo.fone.us")],
        "components": [],
    }
    assert service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())["reused"] == 1
    with erp.connection() as db:
        version = db.execute("SELECT version FROM product_tax WHERE sku='demo.fone.us'")
        assert version.fetchone()[0] == 3
        result = json.loads(
            db.execute(
                "SELECT result FROM events WHERE operation_key='copy-follow-v1:reuse:900'"
            ).fetchone()[0]
        )
    assert "tax" not in result["cleared"]


def test_without_a_category_on_the_origin_the_reused_row_drops_the_old_one_once(erp):
    """A new copy of a product without Categoria comes in without one; so does the reused row (the
    old product's goes), once: a person's later choice stays."""
    scene(erp)
    with erp.connection() as db:
        db.execute("DELETE FROM own_product_categories WHERE sku='demo.fone'")
    old_row(erp, "demo.fone.us", "800")
    old = category(erp, "Velha")
    assign(erp, "demo.fone.us", old)
    data = {
        "copies": [
            {
                "origem": "demo.fone",
                "codigo": "demo.fone.us",
                "estado": "pronta",
                "codigos": [reused("simples", "demo.fone.us", "demo.fone", 900, 800)],
            }
        ],
        "products": [row("900", "demo.fone.us")],
        "components": [],
    }
    report = service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())
    assert report == {"state": "read", "categories": 1, "refused": {}, "reused": 1}
    assert category_of(erp, "demo.fone.us")["id"] is None
    with erp.connection() as db:
        moved = db.execute(
            "SELECT category_from,category_to,actor FROM own_product_category_history "
            "WHERE sku='demo.fone.us' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert tuple(moved) == (old, None, "Copiar produto")
    # A person chooses one later: the next rounds keep it.
    other = category(erp, "Outra")
    assign(erp, "demo.fone.us", other, version=category_of(erp, "demo.fone.us")["version"])
    again = service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())
    assert again == {"state": "read", "categories": 0, "refused": {}, "reused": 0}
    assert category_of(erp, "demo.fone.us")["id"] == other


def test_a_reused_row_already_in_the_origin_category_is_marked_once(erp):
    """Same Categoria as the origin: nothing changes, but the step is done — a person's later
    choice is never put back to the origin's."""
    ids = scene(erp)
    old_row(erp, "demo.fone.us", "800")
    assign(erp, "demo.fone.us", ids["Fones"])
    data = {
        "copies": [
            {
                "origem": "demo.fone",
                "codigo": "demo.fone.us",
                "estado": "pronta",
                "codigos": [reused("simples", "demo.fone.us", "demo.fone", 900, 800)],
            }
        ],
        "products": [row("900", "demo.fone.us")],
        "components": [],
    }
    report = service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())
    assert report["categories"] == 0 and category_of(erp, "demo.fone.us")["id"] == ids["Fones"]
    other = category(erp, "Outra")
    assign(erp, "demo.fone.us", other, version=category_of(erp, "demo.fone.us")["version"])
    service_loop.copy_follow(erp, {}, reader=Reader(data), clock=Clock())
    assert category_of(erp, "demo.fone.us")["id"] == other
