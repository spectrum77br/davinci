"""A store sale in detail and the papers from "Mais ações": they only read what was read."""

import json

import pytest
from test_store_sales import observe

from app.erp_local import store_sales_docs
from app.erp_local.core import ERPError

PICK = {"channel": "ml", "store": "conta", "number": "D1"}


def keep_recipient(erp, external):
    data = {
        "buyer": {"name": "Comprador Teste", "document": "12345678909"},
        "recipient": {
            "name": "Destinatário Teste",
            "street": "Rua Um",
            "number": "10",
            "complement": "",
            "district": "Centro",
            "city": "São Paulo",
            "state": "SP",
            "postal_code": "01001000",
            "phone": "",
        },
    }
    with erp.connection() as db:
        db.execute("SELECT 1 FROM native_order_recipients LIMIT 1")
        columns = [r[1] for r in db.execute("PRAGMA table_info(native_order_recipients)")]
        values = {
            "channel": "ml",
            "store": "conta",
            "external_id": external,
            "data": json.dumps(data),
            "ready": 1,
            "missing": "[]",
            "captured_at": "2026-11-09T10:05:00",
        }
        db.execute(
            f"INSERT INTO native_order_recipients({','.join(columns)}) "  # noqa: S608
            f"VALUES ({','.join('?' * len(columns))})",
            [values.get(c, "x") for c in columns],
        )


def ml_charges(erp, number, freight, coupon):
    with erp.connection() as db:
        row = db.execute(
            "SELECT id,data FROM native_order_observations WHERE external_id=?", (number,)
        ).fetchone()
        data = {**json.loads(row["data"]), "coupon": {"amount": coupon, "currency": "BRL"}}
        db.execute(
            "UPDATE native_order_observations SET data=? WHERE id=?", (json.dumps(data), row["id"])
        )
        db.execute(
            "INSERT OR REPLACE INTO store_tracking VALUES ('ml','conta',?,?,?)",
            (
                number,
                json.dumps({"status": "ready_to_ship", "cost": freight, "seller_coupon": coupon}),
                "2026-11-09",
            ),
        )


def test_detail_shows_items_totals_and_kept_buyer(erp):
    observe(erp, "D1", "paid")
    keep_recipient(erp, "D1")
    with erp.connection() as db:
        unread = store_sales_docs.detail(db, "ml", "conta", "D1")
    assert unread["order_total"] is None and unread["freight"] is None
    ml_charges(erp, "D1", "23.99", "3")
    with erp.connection() as db:
        sale = store_sales_docs.as_json(store_sales_docs.detail(db, "ml", "conta", "D1"))
    assert sale["store"] == "ML Teste" and sale["orders"] == ["D1"]
    assert sale["item_count"] == 1 and sale["quantity_sum"] == "1"
    assert sale["items_total"] == "10.00" and sale["order_total"] == "30.99"
    assert sale["freight"] == "23.99" and sale["discount"] == "3.00"
    assert sale["buyer"]["name"] == "Comprador Teste" and sale["recipient"]["city"] == "São Paulo"
    assert sale["missing"] == []


def test_detail_without_buyer_says_so(erp):
    observe(erp, "D1", "paid")
    with erp.connection() as db:
        sale = store_sales_docs.detail(db, "ml", "conta", "D1")
        with pytest.raises(ERPError):
            store_sales_docs.detail(db, "ml", "conta", "nao-existe")
    assert sale["buyer"] == {} and sale["missing"] == ["comprador não guardado"]


def test_sheet_and_addresses_are_semicolon_csv(erp):
    observe(erp, "D1", "paid")
    keep_recipient(erp, "D1")
    with erp.connection() as db:
        sheet = store_sales_docs.sheet_csv(db, [PICK])
        addresses = store_sales_docs.addresses_csv(db, [PICK])
    assert (
        sheet.startswith("﻿Número;Data;Conta;Situação na conta")
        and "D1;09/11/2026;ML Teste" in sheet
    )
    assert "10,00" in sheet
    assert "Destinatário Teste;12345678909;Rua Um;10;;Centro;São Paulo;SP;01001000" in addresses


def test_production_sums_by_code_and_declaration_has_both_sides(erp):
    observe(erp, "D1", "paid")
    observe(erp, "D2", "paid")
    keep_recipient(erp, "D1")
    picks = [PICK, {**PICK, "number": "D2"}]
    with erp.connection() as db:
        report = store_sales_docs.production_html(db, picks)
        papers = store_sales_docs.declaration_html(db, picks)
    assert "2 vendas selecionadas" in report and "<td>2</td><td>2</td>" in report
    assert papers.count('class="declaration"') == 2
    assert "Destinatário Teste" in papers and "Remetente" in papers
    assert "contribuinte" not in papers


def test_papers_refuse_bad_selection_and_change_nothing(erp):
    observe(erp, "D1", "paid")
    with erp.connection() as db:
        before = db.execute("SELECT count(*) FROM documents").fetchone()[0]
        for bad in [[], "x", [{"channel": "ml"}], [PICK] * 201]:
            with pytest.raises(ERPError):
                store_sales_docs.sheet_csv(db, bad)
        store_sales_docs.declaration_html(db, [PICK])
        assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == before


def test_while_bling_has_the_sale_its_items_show_the_lot_bling_has(erp):
    from decimal import Decimal

    from app.erp_local import bling_mirror, store_sales

    assert bling_mirror.family("dg078.pi+a001.pi") == bling_mirror.family("DG078.sp+a001.sp")
    assert bling_mirror.family("dg078") == "dg078"
    observe(erp, "D1", "paid", sku="dg078.sp")
    observe(erp, "D2", "paid", sku="dg078.sp")
    bling_mirror.apply_orders(
        erp,
        [
            {
                "store_number": "D1",
                "number": "9001",
                "situation": "6",
                "items": [{"sku": "dg078.pi", "quantity": "1"}],
            },
            {"store_number": "D2", "number": "9002", "situation": "6", "items": "não é lista"},
        ],
    )
    with erp.connection() as db:
        sale = store_sales_docs.as_json(store_sales_docs.detail(db, "ml", "conta", "D1"))
        (line,) = sale["items"]
        assert line["sku"] == "dg078.pi" and line["lot_from_bling"] is True
        assert line["seller_sku"] == "dg078.sp" and sale["items_total"] == "10.00"
        (kept,) = store_sales_docs.detail(db, "ml", "conta", "D2")["items"]
        assert "lot_from_bling" not in kept
        found = store_sales.listing(db, "dg078.pi")
        assert [s["number"] for s in found["items"]] == ["D1"]
        # Bling split two units in two lots: both show, each with its quantity and price.
        lines = [
            {
                "sku": "dg078.sp",
                "seller_sku": "x",
                "name": "",
                "quantity": Decimal(2),
                "unit_price": Decimal(10),
                "total": Decimal(20),
                "linked": True,
            }
        ]
    bling_mirror.apply_orders(
        erp,
        [
            {
                "store_number": "D3",
                "number": "9003",
                "situation": "6",
                "items": [
                    {"sku": "dg078.sp", "quantity": "1"},
                    {"sku": "dg078.ra", "quantity": "1"},
                ],
            }
        ],
    )
    with erp.connection() as db:
        shown = bling_mirror.with_bling_lots(db, "D3", lines)
        assert [(s["sku"], s["quantity"], s["total"]) for s in shown] == [
            ("dg078.sp", Decimal(1), Decimal(10)),
            ("dg078.ra", Decimal(1), Decimal(10)),
        ]
        assert bling_mirror.with_bling_lots(db, "sem-bling", lines) == lines
        same = bling_mirror.with_bling_lots(db, "D3", [{**lines[0], "quantity": Decimal(1)}])
        assert same[0]["sku"] == "dg078.sp" and "lot_from_bling" not in same[0]


# ------------------------------------ the sale's window › Alterar (08/12/2026): buyer by hand

MG_DISTRICT = {
    "buyer": {"name": "Comprador Teste", "document": "52998224725"},
    "recipient": {
        "name": "Destinatário Teste",
        "street": "Rua Um",
        "number": "10",
        "complement": "",
        "district": "Monte Verde",
        "city": "Monte Verde",
        "state": "MG",
        "postal_code": "37653000",
        "phone": "",
    },
}


def keep_incomplete(erp, external, data=MG_DISTRICT):
    """A reading the store left with something missing, as sale 312343 of 08/12/2026."""
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO native_order_recipients VALUES ('ml','conta',?,0,?,?,?,?)",
            (
                external,
                '["município sem código oficial"]',
                json.dumps(data),
                "paid",
                "2026-11-09T10:05:00",
            ),
        )


def store_reply(city="Belo Horizonte"):
    """What Mercado Livre would show for the sale later (channel_recipients.from_ml)."""
    return {
        "billing": {
            "billing_info": {
                "doc_number": "52998224725",
                "additional_info": [{"type": "FIRST_NAME", "value": "Da Loja"}],
            }
        },
        "shipment": {
            "destination": {
                "receiver_name": "Da Loja",
                "shipping_address": {
                    "street_name": "Rua Da Loja",
                    "street_number": "1",
                    "neighborhood": {"name": "Centro"},
                    "city": {"name": city},
                    "state": {"id": "BR-MG"},
                    "zip_code": "30110-000",
                },
            }
        },
    }


def shown(erp, number="D1"):
    with erp.connection() as db:
        return store_sales_docs.as_json(store_sales_docs.detail(db, "ml", "conta", number))


def test_the_buyer_and_the_address_are_corrected_by_hand_and_stay(erp):
    from app.erp_local import recipient_capture

    observe(erp, "D1", "paid")
    keep_incomplete(erp, "D1")
    before = shown(erp)
    assert before["missing"] == ["município sem código oficial"]
    assert before["manual"] is False and before["edits"] == []
    with erp.connection() as db:
        assert recipient_capture.due(db, "ml", "conta") == {"D1": "paid"}

    done = recipient_capture.correct(
        erp,
        "ml",
        "conta",
        "D1",
        {"buyer": {"name": " Comprador Certo "}, "recipient": {"city": "camanducaia"}},
        "Marco",
    )
    assert done == {"changed": ["Cliente", "Cidade"], "ready": True, "missing": []}
    sale = shown(erp)
    assert sale["buyer"] == {"name": "Comprador Certo", "document": "52998224725"}
    # The city as the person typed it, with its official code; the rest as it was.
    assert sale["recipient"]["city"] == "camanducaia"
    assert sale["recipient"]["ibge_code"] == "3110509"
    assert sale["recipient"]["district"] == "Monte Verde" and sale["recipient"]["number"] == "10"
    assert sale["missing"] == [] and sale["manual"] is True
    (edit,) = sale["edits"]
    assert edit["actor"] == "Marco" and edit["fields"] == ["Cliente", "Cidade"] and edit["at"]
    # The history says who and which fields, never what was typed.
    with erp.connection() as db:
        history = db.execute("SELECT * FROM native_order_recipient_edits").fetchall()
        assert "Comprador Certo" not in json.dumps([tuple(r) for r in history])
        # The store is not asked again for a buyer a person corrected…
        assert recipient_capture.due(db, "ml", "conta") == {}
    # …and what it shows later does not undo the correction.
    later = recipient_capture.capture(erp, "ml", "conta", "D1", store_reply(), status="paid")
    assert later == {"kept": True, "ready": True}
    assert shown(erp)["buyer"]["name"] == "Comprador Certo"


def test_a_correction_may_leave_something_missing_and_the_window_says_what(erp):
    from app.erp_local import recipient_capture

    observe(erp, "D1", "paid")
    keep_recipient(erp, "D1")
    done = recipient_capture.correct(
        erp, "ml", "conta", "D1", {"recipient": {"postal_code": "", "street": "Rua Dois"}}
    )
    assert done["changed"] == ["CEP", "Endereço"] and done["ready"] is False
    assert done["missing"] == ["CEP"]
    sale = shown(erp)
    assert sale["missing"] == ["CEP"] and sale["recipient"]["street"] == "Rua Dois"
    assert sale["manual"] is True and sale["edits"][0]["actor"] == "operador local"
    # Still by hand: the store's complete reading does not take its place.
    later = recipient_capture.capture(erp, "ml", "conta", "D1", store_reply(), status="paid")
    assert later == {"kept": True, "ready": False}
    # A second correction completes it; both stay in the history, newest first.
    again = recipient_capture.correct(
        erp, "ml", "conta", "D1", {"recipient": {"postal_code": "01001-000"}}, "Ana"
    )
    assert again == {"changed": ["CEP"], "ready": True, "missing": []}
    assert [e["actor"] for e in shown(erp)["edits"]] == ["Ana", "operador local"]


def test_a_sale_without_any_reading_gets_the_buyer_typed_by_hand(erp):
    from app.erp_local import recipient_capture

    observe(erp, "D1", "paid")
    assert shown(erp)["missing"] == ["comprador não guardado"]
    done = recipient_capture.correct(erp, "ml", "conta", "D1", MG_DISTRICT, "Marco")
    # Typed with the district as the city: the CEP register may place it or not, as a store's
    # reading (test_channel_recipients); here nothing else is missing.
    assert set(done["missing"]) <= {"município sem código oficial"}
    assert "Cliente" in done["changed"] and "CPF/CNPJ" in done["changed"]
    sale = shown(erp)
    assert sale["buyer"] == MG_DISTRICT["buyer"] and sale["manual"] is True
    assert sale["recipient"]["street"] == "Rua Um" and sale["captured_at"]


def test_a_cart_takes_the_correction_in_every_order(erp):
    from app.erp_local import recipient_capture

    observe(erp, "P1", "paid", pack="CARRINHO")
    observe(erp, "P2", "paid", pack="CARRINHO")
    keep_incomplete(erp, "P1")
    recipient_capture.correct(
        erp, "ml", "conta", "CARRINHO", {"recipient": {"city": "Camanducaia"}}, "Marco"
    )
    with erp.connection() as db:
        for external in ("P1", "P2"):
            reading = recipient_capture.for_order(db, "ml", "conta", external)
            assert reading["manual"] and reading["ready"], external
            assert reading["recipient"]["city"] == "Camanducaia"
    assert len(shown(erp, "CARRINHO")["edits"]) == 1


def test_a_correction_that_changes_nothing_writes_nothing(erp):
    from app.erp_local import recipient_capture

    observe(erp, "D1", "paid")
    keep_recipient(erp, "D1")
    same = shown(erp)
    done = recipient_capture.correct(
        erp,
        "ml",
        "conta",
        "D1",
        {"buyer": same["buyer"], "recipient": {"city": "São Paulo", "number": "10"}},
    )
    assert done == {"changed": [], "ready": True, "missing": []}
    after = shown(erp)
    assert after["manual"] is False and after["edits"] == [] and after == same


@pytest.mark.parametrize(
    "body,code",
    [
        ({"buyer": {"name": "Jo** Si***"}}, "recipient_masked"),
        ({"recipient": {"city": "x" * 121}}, "recipient_field"),
        ({"recipient": {"city": 7}}, "recipient_field"),
        ({"recipient": {"ibge_code": "3110509"}}, "recipient_fields"),
        ({"buyer": {"email": "a@b"}}, "recipient_fields"),
        ({"buyer": "Comprador"}, "recipient_fields"),
        ("Comprador", "recipient_fields"),
    ],
)
def test_a_correction_refuses_what_is_not_a_buyer_and_changes_nothing(erp, body, code):
    from app.erp_local import recipient_capture

    observe(erp, "D1", "paid")
    keep_recipient(erp, "D1")
    before = shown(erp)
    with pytest.raises(ERPError) as refused:
        recipient_capture.correct(erp, "ml", "conta", "D1", body)
    assert refused.value.code == code and refused.value.status == 422
    with pytest.raises(ERPError) as missing:
        recipient_capture.correct(erp, "ml", "conta", "nao-existe", {"buyer": {"name": "A"}})
    assert missing.value.code == "store_sale_not_found" and missing.value.status == 404
    assert shown(erp) == before
