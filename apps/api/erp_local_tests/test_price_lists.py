import pytest
from test_core import run
from test_sales import body, doc

from app.erp_local import price_lists
from app.erp_local.core import ERPError


def create(erp, **changes):
    return run(
        erp,
        "price_list.save",
        {
            "data": {
                "name": "Lista local",
                "mode": "percent",
                "action": "discount",
                "value": "10",
                **changes,
            }
        },
    )["id"]


def context(**changes):
    return {
        "date": "2026-11-05",
        "contact_id": "",
        "payment_method_id": "",
        "state": "",
        "channel": "local",
        "store": "manual",
        **changes,
    }


def quote(erp, identifier, skus=None, **changes):
    with erp.connection() as db:
        return price_lists.quote(erp, db, identifier, skus or ["demo.aparelho"], context(**changes))


def stored(erp, sku, price, cost):
    """A price written before the M-490 cleanup (no command writes it any more) and a cost."""
    with erp.connection() as db:
        db.execute("INSERT OR REPLACE INTO product_pricing VALUES (?,?,?)", (sku, price, cost))


def test_prices_are_explicit_and_frozen_when_catalog_or_list_changes(erp):
    identifier = create(erp, mode="custom", prices={"demo.aparelho": "90.0045"})
    frozen = quote(erp, identifier)
    assert frozen["prices"] == {"demo.aparelho": "90.0045"} and "aviso" not in frozen
    saved = body(
        price_list_id=identifier,
        price_quote_token=frozen["token"],
        items=[{"sku": "demo.aparelho", "quantity": "2", "unit_price": "90.0045"}],
    )
    order = run(erp, "order.save", saved)["id"]
    assert doc(erp, order)["data"]["total"] == "182.01"
    run(erp, "product.update", {"sku": "demo.aparelho", "version": 0, "data": {"price": "200"}})
    run(
        erp,
        "price_list.save",
        {"id": identifier, "version": 1, "data": {"name": "Alterada", "status": "inactive"}},
    )
    run(erp, "order.save", {**saved, "id": order, "version": 1})
    assert doc(erp, order)["data"]["price_quote"] == frozen
    with pytest.raises(ERPError, match="inativa"):
        run(erp, "order.save", {**saved, "external_id": "NEW"})


def test_quote_change_or_manual_price_override_blocks_save_without_reserving_stock(erp):
    identifier = create(erp, mode="custom", prices={"demo.aparelho": "90"})
    frozen = quote(erp, identifier)
    saved = body(
        price_list_id=identifier,
        price_quote_token=frozen["token"],
        status="reserved",
        items=[{"sku": "demo.aparelho", "quantity": "1", "unit_price": "1"}],
    )
    before = erp.snapshot()
    with pytest.raises(ERPError, match="diferem"):
        run(erp, "order.save", saved)
    assert erp.snapshot() == before
    run(
        erp,
        "price_list.save",
        {
            "id": identifier,
            "version": 1,
            "data": {"name": "Lista local", "mode": "custom", "prices": {"demo.aparelho": "80"}},
        },
    )
    with pytest.raises(ERPError, match="novamente"):
        run(
            erp,
            "order.save",
            {**saved, "items": [{"sku": "demo.aparelho", "quantity": "1", "unit_price": "90"}]},
        )


def test_custom_list_requires_complete_prices_and_value_list_only_warns(erp):
    custom = create(erp, mode="custom", prices={"demo.aparelho": "0.3333"})
    assert quote(erp, custom)["prices"]["demo.aparelho"] == "0.3333"
    with pytest.raises(ERPError, match="sem preço"):
        quote(erp, custom, skus=["demo.fone"])
    # M-490 (05/12/2026): no own price, so a list in R$ gives no price: a warning, never an error
    # (it used to say "cadastro pendente", or "negativo" when the price was below the discount).
    value = create(erp, name="Desconto em reais", mode="value", value="20")
    for version in range(2):
        answer = quote(erp, value)
        assert answer["prices"] == {} and answer["base_prices"] == {"demo.aparelho": None}
        assert answer["aviso"] == (
            "Não há preço de cadastro: a lista em R$ não calcula o preço de demo.aparelho."
            " Informe o preço no item."
        )
        run(
            erp,
            "product.update",
            {"sku": "demo.aparelho", "version": version, "data": {"price": "10"}},
        )


def test_m490_percent_list_uses_neither_the_stored_price_nor_the_cost_and_the_sale_saves(erp):
    """M-490 (05/12/2026): a price written before the cleanup and the cost are both ignored; the
    list warns, and the sale saves with the price typed in the item."""
    stored(erp, "demo.aparelho", "100", "50")
    stored(erp, "demo.fone", "30", "12")
    identifier = create(erp)  # 10% off
    frozen = quote(erp, identifier, skus=["demo.fone", "demo.aparelho"])
    assert frozen["prices"] == {}
    assert frozen["base_prices"] == {"demo.aparelho": None, "demo.fone": None}
    assert frozen["aviso"] == (
        "Não há preço de cadastro: a lista em % não calcula o preço de demo.aparelho, demo.fone."
        " Informe o preço no item."
    )
    saved = body(
        price_list_id=identifier,
        price_quote_token=frozen["token"],
        items=[
            {"sku": "demo.aparelho", "quantity": "2", "unit_price": "77"},
            {"sku": "demo.fone", "quantity": "1", "unit_price": "5"},
        ],
    )
    order = run(erp, "order.save", saved)["id"]
    kept = doc(erp, order)["data"]
    assert kept["total"] == "161.00"  # 2 x 77 + 5 + 3 freight - 1 discount
    assert "aviso" not in kept["price_quote"] and kept["price_quote"]["prices"] == {}
    run(erp, "order.save", {**saved, "id": order, "version": 1})  # saving again: same quote
    assert doc(erp, order)["data"]["price_quote"] == kept["price_quote"]
    with erp.connection() as db:
        rows = db.execute("SELECT sku,price,cost_price FROM product_pricing ORDER BY sku")
        assert [tuple(r) for r in rows] == [
            ("demo.aparelho", "100", "50"),
            ("demo.fone", "30", "12"),
        ]


def test_scope_date_and_version_are_checked(erp):
    identifier = create(
        erp,
        mode="custom",
        prices={"demo.aparelho": "10"},
        scope="state",
        state="SP",
        valid_from="2026-11-01",
        valid_to="2026-11-30",
    )
    with pytest.raises(ERPError, match="não se aplica"):
        quote(erp, identifier, state="RJ")
    with pytest.raises(ERPError, match="vigência"):
        quote(erp, identifier, state="SP", date="2026-12-01")
    assert quote(erp, identifier, state="SP")["prices"]["demo.aparelho"] == "10.0000"
    with pytest.raises(ERPError, match="mudou"):
        run(erp, "price_list.save", {"id": identifier, "version": 0, "data": {"name": "X"}})


@pytest.mark.parametrize(
    "changes",
    [
        {"value": "101"},
        {"value": "-1"},
        {"mode": "custom", "prices": {}},
        {"scope": "store", "channel": "ml", "store": "nome-parecido"},
        {"scope": "contact", "contact_id": "unknown"},
        {"valid_from": "2026-12-01", "valid_to": "2026-11-01"},
    ],
)
def test_invalid_price_list_does_not_change_the_book(erp, changes):
    before = erp.snapshot()
    with pytest.raises(ERPError):
        create(erp, **changes)
    assert erp.snapshot() == before
