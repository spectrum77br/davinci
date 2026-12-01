"""The day each store promises the buyer, in Pedidos 2 › Previsão de entrega (01/12/2026).

Shopee and Amazon say it in the order (the readers keep one more field, `deliver_by`), Mercado
Livre in the shipment the ERP already reads. TikTok says none. Nothing here reads a store."""

# ruff: noqa: F811 - the fixtures come from test_store_sales_lista

import asyncio
import copy
import json
from datetime import UTC, datetime

import pytest
import test_native_orders as amazon_case
import test_shopee_orders as shopee_case
from test_store_sales_lista import (  # noqa: F401 - fixtures
    MARQUEZINI,
    VORTAN,
    base,
    cold,
    lista,
    sale,
    tracking,
)

from app.erp_local import (
    amazon_order_probe,
    label_reader,
    ml_shipping,
    native_orders,
    shopee_order_probe,
    store_sales_excel,
    store_sales_filtros,
)
from app.erp_local.core import ERPError


def epoch(text):
    return int(datetime.fromisoformat(text).timestamp())


# ---------------------------------------------------------------- the readers


def test_shopee_asks_for_the_window_and_keeps_its_end():
    assert shopee_order_probe.OPTIONAL.split(",")[-1] == "edt"
    now = int(datetime.now(UTC).timestamp())

    def promised(**fields):
        raw = {**shopee_case.raw_order(), **fields}
        return shopee_order_probe.project(raw, "123", now - 86400, now - 3)["deliver_by"]

    until, since = epoch("2026-12-05T02:59:59+00:00"), epoch("2026-12-03T03:00:00+00:00")
    assert promised(edt_from=since, edt_to=until) == "2026-12-05T02:59:59+00:00"
    assert promised(edt_from=since) == "2026-12-03T03:00:00+00:00", "only the start: the start"
    # Without it, or with anything else in its place, the order has no promise and is still read.
    for odd in ({}, {"edt_to": 0}, {"edt_to": "amanhã"}, {"edt_to": True}, {"edt_to": 5e12}):
        assert promised(**odd) is None


def test_amazon_keeps_the_end_of_its_deliver_by_window():
    plan = amazon_case.read_plan()

    def promised(window):
        body = amazon_case.body()
        if window is not None:
            body["orders"][0]["fulfillment"]["deliverByWindow"] = window
        return amazon_order_probe.project(body, plan)["orders"][0]["deliver_by"]

    late, early = "2026-12-09T02:59:59Z", "2026-12-04T03:00:00Z"
    both = {"earliestDateTime": early, "latestDateTime": late}
    assert promised(both) == "2026-12-09T02:59:59+00:00"
    assert promised({"earliestDateTime": early}) == "2026-12-04T03:00:00+00:00"
    for odd in (None, {}, "amanhã", {"latestDateTime": "09/12/2026"}, {"latestDateTime": 5}):
        assert promised(odd) is None


@pytest.mark.parametrize("case", [shopee_case, amazon_case])
def test_reads_with_and_without_the_promised_day_are_kept(erp, case):
    """An order may have no promise, and every read kept before 01/12/2026 has no such field."""
    (case.known if case is shopee_case else case.known_account)(erp)
    read = case.report()
    order = read["accounts"][0]["orders"][0]
    assert "deliver_by" in order
    old = copy.deepcopy(read)
    del old["accounts"][0]["orders"][0]["deliver_by"]
    native_orders.validate(old)
    order["deliver_by"] = "2026-12-05T02:59:59+00:00"
    native_orders.validate(read)
    assert isinstance(native_orders.import_read(erp, read), dict), "kept, not refused"
    # Anything that is not a moment is refused whole, as any other field out of the projection.
    for wrong in ("05/12/2026", "2026-12-05", 1764903599, {"to": "x"}):
        bad = copy.deepcopy(read)
        bad["accounts"][0]["orders"][0]["deliver_by"] = wrong
        with pytest.raises(ERPError):
            native_orders.import_read(erp, bad)


def test_mercado_livre_shipment_brings_the_promised_day():
    answers = []

    class Reply:
        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            return None

        def json(self):
            return self.body

    class Client:
        async def request(self, method, url, headers=None, params=None):
            answers.append((method, url.rsplit("/", 2)[-2:], headers.get("x-format-new")))
            return Reply(shipment)

    shipment = {
        "status": "ready_to_ship",
        "substatus": "printed",
        "tracking_number": "MEL1",
        "logistic": {"type": "xd_drop_off"},
        "lead_time": {
            "cost": 0,
            "list_cost": 21.9,
            "estimated_delivery_time": {"date": "2026-12-04T00:00:00.000-03:00", "shipping": 48},
        },
    }

    def read():
        credentials = {"access_token": "x"}
        return asyncio.run(label_reader.one(Client(), "ml", credentials, None, "S1", "tracking"))

    got = read()
    assert answers == [("GET", ["shipments", "S1"], "true")], "the same single GET of always"
    assert got["estimated_delivery"] == "2026-12-04T00:00:00.000-03:00"
    assert (got["status"], got["tracking_number"], got["cost"]) == ("ready_to_ship", "MEL1", "0")
    shipment["lead_time"]["estimated_delivery_time"] = None
    assert read()["estimated_delivery"] == ""
    shipment.pop("lead_time")
    assert read()["estimated_delivery"] == ""


def test_a_shipment_that_left_is_read_once_more_for_the_promised_day(base):
    """What was read before 01/12/2026 has no promised day: one more reading, and only one."""
    number = "2000016301250687"
    tracking(base, "ml", MARQUEZINI, number, status="shipped", tracking_number="MEL1", cost="0")
    with base.connection() as db:
        assert ml_shipping.due(db) == {MARQUEZINI: {f"S{number}": number}}
    asked = []

    def reader(**request):
        asked.append(request["refs"])
        # A reader that says nothing about the day (an older one): blank, never asked again.
        return {f"S{number}": {"status": "shipped", "tracking_number": "MEL1", "cost": "0"}}

    assert ml_shipping.sync(base, reader)["read"] == 1
    with base.connection() as db:
        assert ml_shipping.due(db) == {}
        kept = json.loads(db.execute("SELECT data FROM store_tracking").fetchone()[0])
    assert kept["estimated_delivery"] == "" and asked == [[f"S{number}"]]


def test_sales_on_their_way_are_read_before_the_ones_that_left(base, monkeypatch):
    """One store has more shipments to read than fit in a round: today's open sales go first,
    the newest ahead; the ones that already left (read again only for the promised day) after."""
    monkeypatch.setattr(ml_shipping, "PER_STORE", 3)
    for n, created in enumerate(("2026-11-20", "2026-11-24", "2026-11-28", "2026-11-29")):
        number = f"VELHO{n}"
        sale(
            base,
            "ml",
            MARQUEZINI,
            number,
            "paid",
            [("b007.20", 1)],
            created=f"{created}T10:00:00+00:00",
        )
        tracking(base, "ml", MARQUEZINI, number, status="shipped", tracking_number="X", cost="0")
    for n, created in enumerate(("2026-11-30", "2026-12-01")):
        sale(
            base,
            "ml",
            MARQUEZINI,
            f"NOVO{n}",
            "paid",
            [("b007.20", 1)],
            created=f"{created}T10:00:00+00:00",
        )
    with base.connection() as db:
        plan = ml_shipping.due(db)[MARQUEZINI]
    assert list(plan.values())[:2] == ["NOVO1", "NOVO0"], "on their way, the newest first"
    assert len(plan) == 3 and list(plan.values())[2] not in {"NOVO0", "NOVO1"}


# ---------------------------------------------------------------- the list and the Excel


def promise(erp, number, moment):
    """The reader's field on a sale already kept (the helper of the list tests has no such one)."""
    with erp.connection() as db:
        row = db.execute(
            "SELECT rowid, * FROM native_order_observations WHERE external_id=?", (number,)
        ).fetchone()
        column = next(k for k in row.keys() if str(row[k]).startswith("{"))  # noqa: SIM118
        order = {**json.loads(row[column]), "deliver_by": moment}
        db.execute(
            f"UPDATE native_order_observations SET {column}=? WHERE rowid=?",  # noqa: S608
            (json.dumps(order), row["rowid"]),
        )
    store_sales_filtros.forget()


def test_each_sale_shows_the_day_its_store_promises(base):
    rows = {s["number"]: s for s in lista(base, {"limit": 50})["items"]}
    assert {s["previsao_entrega"] for s in rows.values()} == {""}, "no store said one yet"
    # Shopee: 02:59 UTC of the 5th is still the 4th in Brasília, the day the buyer sees.
    promise(base, "261130KQCTTCRB", "2026-12-05T02:59:59+00:00")
    # Mercado Livre: in the shipment, beside the tracking the list already shows.
    tracking(
        base,
        "ml",
        MARQUEZINI,
        "2000016301250687",
        status="shipped",
        tracking_number="MEL123BR",
        estimated_delivery="2026-12-03T00:00:00.000-03:00",
    )
    rows = {s["number"]: s for s in lista(base, {"limit": 50})["items"]}
    assert rows["261130KQCTTCRB"]["previsao_entrega"] == "04/12/2026"
    assert rows["2000016301250687"]["previsao_entrega"] == "03/12/2026"
    assert rows["2000016301250687"]["rastreio"] == "MEL123BR", "the tracking stays as it was"
    assert rows["V2"]["previsao_entrega"] == "", "a store that says none"
    # Something that is not a date never breaks the list.
    tracking(base, "ml", MARQUEZINI, "2000016301250687", status="shipped", estimated_delivery="já")
    rows = {s["number"]: s for s in lista(base, {"limit": 50})["items"]}
    assert rows["2000016301250687"]["previsao_entrega"] == ""


def test_excel_has_the_column_after_situacao(base):
    promise(base, "261130KQCTTCRB", "2026-12-05T02:59:59+00:00")
    assert store_sales_excel.COLUMNS["previsao_entrega"][0] == "Previsão de entrega"
    keys = list(store_sales_excel.COLUMNS)
    assert keys.index("previsao_entrega") == keys.index("situacao") + 1
    with base.connection() as db:
        row = next(
            r for r in store_sales_filtros.rows(db)["rows"] if r["number"] == "261130KQCTTCRB"
        )
        other = next(r for r in store_sales_filtros.rows(db)["rows"] if r["number"] == "V2")
    assert row["previsao_entrega"] == "04/12/2026" and other["previsao_entrega"] == ""
