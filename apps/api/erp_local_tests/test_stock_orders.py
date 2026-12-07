"""Each stock exit the ERP copies from Bling carries the order behind it (Bling's "V 310306")."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from app.erp_local import bling_mirror
from app.erp_local.api import create_app


def link(erp, sku, source):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
            (
                sku,
                json.dumps(
                    {"bling_product_id": source, "catalog_state": "ready", "sellable": True}
                ),
            ),
        )


def order(store_number, number, situation, sku="demo.aparelho", quantity="1"):
    return {
        "store_number": store_number,
        "number": number,
        "situation": situation,
        "items": [{"sku": sku, "quantity": quantity}],
    }


def round_(erp, available, reserved, orders, shipped=()):
    stock = [{"id": "100", "available": str(available), "reserved": str(reserved)}]
    stock[0]["updated_at"] = f"{available}-{reserved}-{len(orders)}-" + ",".join(
        o["situation"] for o in orders
    )

    def reader(sql):
        if sql == bling_mirror.STOCK_SQL:
            return stock
        return list(shipped) if sql == bling_mirror.SHIPPED_SQL else orders

    return bling_mirror.run(erp, reader)


def last_id(erp):
    with erp.connection() as db:
        return db.execute("SELECT coalesce(max(id),0) FROM movements").fetchone()[0]


def moves(erp, after=0, sku="demo.aparelho"):
    """(physical change, orders) of the mirror's movements after the opening round."""
    with erp.connection() as db:
        rows = db.execute(
            "SELECT id,physical_delta FROM movements WHERE sku=? AND reason=? AND id>? ORDER BY id",
            (sku, bling_mirror.REASON, after),
        ).fetchall()
        links = db.execute("SELECT movement_id,number,quantity FROM movement_orders").fetchall()
    out = []
    for row in rows:
        numbers = sorted(r["number"] for r in links if r["movement_id"] == row["id"])
        out.append((Decimal(row["physical_delta"]), numbers))
    return out


def exits(erp, after):
    return [(delta, numbers) for delta, numbers in moves(erp, after) if delta < 0]


def opened(erp):
    """The opening round's movements, two hours back: what the tests look at comes after them."""
    start = last_id(erp)
    with erp.connection() as db:
        for row in db.execute("SELECT id,created_at FROM movements WHERE id<=?", (start,)):
            back = datetime.fromisoformat(row["created_at"]) - timedelta(hours=2)
            db.execute(
                "UPDATE movements SET created_at=? WHERE id=?", (back.isoformat(), row["id"])
            )
        db.commit()
    return start


def exit_rows(erp, after):
    with erp.connection() as db:
        return [
            (r["id"], datetime.fromisoformat(r["created_at"]))
            for r in db.execute(
                "SELECT id,created_at FROM movements WHERE id>? AND reason=? AND "
                "CAST(physical_delta AS REAL)<0 ORDER BY id",
                (after, bling_mirror.REASON),
            )
        ]


def ship(number, moment, sku="demo.aparelho", quantity=1, situation="15"):
    """A sale as DaVinci has it: the moment it entered "em andamento" (bling_envio_evento), its
    situation now and its items."""
    return {
        "number": number,
        "shipped": moment.isoformat(),
        "situation": situation,
        "items": [{"sku": sku, "quantity": quantity}],
    }


def link_with(erp, shipped, now=None):
    return bling_mirror.attribute(erp, lambda _sql: shipped, now=now)


def test_each_exit_gets_the_sales_that_entered_em_andamento_just_before_it(erp):
    link(erp, "demo.aparelho", "100")
    waiting = [
        order("A1", "310204", "21"),
        order("A2", "310306", "21"),
        order("A3", "310181", "21"),
    ]
    round_(erp, 7, 3, waiting)  # opening: 10 physical, 3 reserved
    start = opened(erp)
    shipped_all = [
        order("A1", "310204", "15"),
        order("A2", "310306", "15"),
        order("A3", "310181", "15"),
    ]
    round_(erp, 7, 2, [shipped_all[0], *waiting[1:]])  # one exit
    round_(erp, 7, 0, shipped_all)  # the next two, seen together a round later
    # A new sale only reserves: a movement with no physical change and no sale.
    round_(erp, 6, 1, [*shipped_all, order("A4", "310400", "6")])
    (_, first), _merged = exit_rows(erp, start)
    # 24/11/2026: the three entered 15 in the same minute, a little before the mirror saw them.
    shipped = [
        ship("310204", first - timedelta(seconds=50)),
        ship("310306", first - timedelta(seconds=20)),
        ship("310181", first - timedelta(seconds=5)),
    ]
    assert link_with(erp, shipped)["pairs"] == 3
    assert exits(erp, start) == [(-1, ["310204"]), (-2, ["310181", "310306"])]
    assert all(numbers == [] for delta, numbers in moves(erp, start) if delta >= 0)
    with erp.connection() as db:
        moment = db.execute(
            "SELECT shipped_at FROM movement_orders WHERE number='310204'"
        ).fetchone()[0]
    assert moment == (first - timedelta(seconds=50)).astimezone(UTC).isoformat(timespec="seconds")
    # Run again: nothing is linked twice.
    assert link_with(erp, shipped)["pairs"] == 0


def test_every_round_links_what_it_can_and_a_sale_recorded_after_its_exit_still_links(erp):
    link(erp, "demo.aparelho", "100")
    round_(erp, 4, 1, [order("B1", "320001", "21")])
    start = opened(erp)
    # Bling's balance reached the ERP before DaVinci wrote down the sale's moment.
    round_(erp, 4, 0, [order("B1", "320001", "15")])
    assert exits(erp, start) == [(-1, [])]
    ((_, seen),) = exit_rows(erp, start)
    report = round_(
        erp, 4, 0, [order("B1", "320001", "15")], [ship("320001", seen + timedelta(seconds=40))]
    )
    assert report["pedidos"]["pairs"] == 1
    assert exits(erp, start) == [(-1, ["320001"])]


def test_a_kit_sold_links_the_exit_of_each_part(erp):
    link(erp, "demo.aparelho", "100")
    with erp.connection() as db:
        kit = next(
            r["sku"]
            for r in db.execute("SELECT sku,components FROM products WHERE kind='kit'")
            if "demo.aparelho" in r["components"]
        )
        per_kit = next(
            p["quantity"]
            for p in json.loads(
                db.execute("SELECT components FROM products WHERE sku=?", (kit,)).fetchone()[0]
            )
            if p["sku"] == "demo.aparelho"
        )
    units = int(float(per_kit))
    round_(erp, 10, units, [order("C1", "330001", "21", sku=kit)])
    start = opened(erp)
    round_(erp, 10, 0, [order("C1", "330001", "15", sku=kit)])
    ((_, seen),) = exit_rows(erp, start)
    link_with(erp, [ship("330001", seen - timedelta(seconds=30), sku=kit)])
    assert exits(erp, start) == [(-units, ["330001"])]


def test_the_first_try_is_redone_and_a_sale_far_from_an_exit_never_links(erp):
    link(erp, "demo.aparelho", "100")
    sales = [order("D1", "309993", "83953"), order("D2", "310288", "15")]
    round_(erp, 9, 0, sales)
    start = opened(erp)
    round_(erp, 8, 0, sales)  # a hand-made adjustment, no sale behind it
    round_(erp, 7, 0, sales)  # 310288's exit
    (hand, _), (sale, seen) = exit_rows(erp, start)
    with erp.connection() as db:
        db.execute(
            "UPDATE movements SET created_at=? WHERE id=?",
            ((seen - timedelta(minutes=10)).isoformat(), hand),
        )
        # 25/11/2026's first try put 309993 (delivered that afternoon) on 310288's exit.
        db.execute(
            "INSERT INTO movement_orders(movement_id,number,quantity,source) "
            "VALUES (?,'309993','1','historico')",
            (sale,),
        )
        db.commit()
    shipped = [
        ship("310288", seen - timedelta(seconds=90)),
        ship("309993", seen - timedelta(days=1), situation="83953"),  # it shipped the day before
        # Left and was cancelled: its units came back, it explains no exit.
        ship("310290", seen - timedelta(seconds=60), situation="12"),
    ]
    assert link_with(erp, shipped)["pairs"] == 1
    assert exits(erp, start) == [(-1, []), (-1, ["310288"])]
    with erp.connection() as db:
        assert [r[0] for r in db.execute("SELECT DISTINCT source FROM movement_orders")] == [
            "envio"
        ]


def test_the_stock_route_lists_each_exit_sales_and_those_holding_the_reservation(tmp_path):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    link(erp, "demo.aparelho", "100")
    round_(erp, 7, 2, [order("A1", "310204", "21"), order("A2", "310306", "21")])
    start = opened(erp)
    holding = [
        order("A1", "310204", "15"),
        order("A2", "310306", "21"),
        order("A5", "310420", "6", quantity="2"),
    ]
    round_(erp, 5, 3, holding)  # 310204 left: 9 physical to 8
    ((_, seen),) = exit_rows(erp, start)
    link_with(erp, [ship("310204", seen - timedelta(seconds=30))])
    client = TestClient(app, base_url="http://localhost")
    data = client.get("/api/erp-local/stock-movements?sku=demo.aparelho").json()
    exit_item = next(i for i in data["items"] if i["orders"])
    assert Decimal(exit_item["physical_delta"]) == -1
    assert exit_item["orders"] == [
        {
            "number": "310204",
            "quantity": "1",
            "shipped_at": (seen - timedelta(seconds=30))
            .astimezone(UTC)
            .isoformat(timespec="seconds"),
        }
    ]
    assert data["reserving"] == [
        {"number": "310420", "quantity": "2"},
        {"number": "310306", "quantity": "1"},
    ]


# M-232 (02/12/2026): Produtos 2 › Transferir (a001.cd → a001.sp) is an exit in one lot and an
# entry in the other. Each side goes to the mirror's movement it made, as "T<número>" with the note.
LOTS = {"a001.cd": "201", "a001.sp": "202"}


def lots(erp):
    for sku, source in LOTS.items():
        erp.command("criar-" + sku, "product.create", {"sku": sku, "name": "Fone " + sku})
        link(erp, sku, source)


def mirror(erp, cd, sp, transfers=(), shipped=(), cd_reserved=0):
    """One mirror round with Bling's a001.cd and a001.sp balances and DaVinci's transfers."""
    stock = [
        {"id": "201", "available": str(cd), "reserved": str(cd_reserved), "updated_at": f"{cd}"},
        {"id": "202", "available": str(sp), "reserved": "0", "updated_at": f"{sp}"},
    ]

    def reader(sql):
        if sql == bling_mirror.STOCK_SQL:
            return stock
        if sql == bling_mirror.TRANSFERS_SQL:
            return list(transfers)
        return list(shipped) if sql == bling_mirror.SHIPPED_SQL else []

    return bling_mirror.run(erp, reader)


def transfer(number, quantity, exit_at=None, entry_at=None, note="cd --> sp"):
    """A one-line transfer as DaVinci has it, with the moment each side was launched."""
    return {
        "numero": str(number),
        "observacao": note,
        "origem_sku": "a001.cd",
        "destino_sku": "a001.sp",
        "quantidade": str(quantity),
        "saida_lancada_at": exit_at.isoformat() if exit_at else None,
        "entrada_lancada_at": entry_at.isoformat() if entry_at else None,
    }


def linked(erp, sku, after):
    """(physical change, [(number, units, source)]) of each mirror movement of sku after start."""
    with erp.connection() as db:
        rows = db.execute(
            "SELECT id,physical_delta FROM movements WHERE sku=? AND reason=? AND id>? ORDER BY id",
            (sku, bling_mirror.REASON, after),
        ).fetchall()
        links = db.execute(
            "SELECT movement_id,number,quantity,source FROM movement_orders ORDER BY number"
        ).fetchall()
    return [
        (
            Decimal(row["physical_delta"]),
            [
                (r["number"], Decimal(r["quantity"]), r["source"])
                for r in links
                if r["movement_id"] == row["id"]
            ],
        )
        for row in rows
    ]


def opened_lots(erp):
    """a001.cd with 200 and a001.sp with 209, the opening two hours back."""
    lots(erp)
    mirror(erp, 200, 209)
    return opened(erp)


def just_now(seconds=30):
    return datetime.now(UTC) - timedelta(seconds=seconds)


def test_m232_the_exit_and_the_entry_of_a_transfer_get_its_number_once(erp):
    start = opened_lots(erp)
    at = just_now()
    t12 = transfer(12, 10, exit_at=at, entry_at=at + timedelta(seconds=4))
    report = mirror(erp, 190, 219, [t12])
    assert report["transferencias"] == {"links": 2}
    assert linked(erp, "a001.cd", start) == [(-10, [("T12", 10, "transferencia")])]
    assert linked(erp, "a001.sp", start) == [(10, [("T12", 10, "transferencia")])]
    with erp.connection() as db:
        rows = db.execute(
            "SELECT note,shipped_at FROM movement_orders WHERE number='T12' ORDER BY rowid"
        ).fetchall()
    assert [tuple(r) for r in rows] == [
        ("cd --> sp", at.isoformat(timespec="seconds")),
        ("cd --> sp", (at + timedelta(seconds=4)).isoformat(timespec="seconds")),
    ]
    # The next rounds read the same transfer: nothing is linked twice, not even to another 10 out
    # a minute later (a hand-made adjustment), and the balances stay.
    assert mirror(erp, 190, 219, [t12])["transferencias"] == {"links": 0}
    assert mirror(erp, 180, 219, [t12])["transferencias"] == {"links": 0}
    assert linked(erp, "a001.cd", start) == [(-10, [("T12", 10, "transferencia")]), (-10, [])]
    with erp.connection() as db:
        assert db.execute("SELECT count(*) FROM movement_orders").fetchone()[0] == 2
        assert erp.balance(db, "a001.cd", "geral")[0] == 180
        assert erp.balance(db, "a001.sp", "geral")[0] == 219


def test_m232_an_exit_of_12_is_10_of_the_transfer_and_2_of_the_sale(erp):
    start = opened_lots(erp)
    at = just_now()
    sale = ship("330100", at + timedelta(seconds=10), sku="a001.cd", quantity=2)
    report = mirror(erp, 188, 219, [transfer(12, 10, exit_at=at, entry_at=at)], [sale])
    assert report["transferencias"] == {"links": 2} and report["pedidos"]["pairs"] == 1
    assert linked(erp, "a001.cd", start) == [
        (-12, [("330100", 2, "envio"), ("T12", 10, "transferencia")])
    ]


def test_m232_the_transfer_takes_its_exit_before_the_sales_do(erp):
    """A sale that entered "em andamento" just before the transfer would take the transfer's exit
    (the first one after it): the transfer goes first, the sale gets the exit that is its own."""
    start = opened_lots(erp)
    at = just_now(60)
    mirror(erp, 190, 209)  # the transfer's 10
    mirror(erp, 189, 209)  # the sale's 1
    sale = ship("330200", at - timedelta(seconds=10), sku="a001.cd")
    report = mirror(erp, 189, 209, [transfer(12, 10, exit_at=at)], [sale])
    assert report["transferencias"] == {"links": 1} and report["pedidos"]["pairs"] == 1
    assert linked(erp, "a001.cd", start) == [
        (-10, [("T12", 10, "transferencia")]),
        (-1, [("330200", 1, "envio")]),
    ]


def test_m245_a_round_without_the_transfers_leaves_the_sales_for_the_next_one(erp):
    """M-245 item 2: when only the transfers' read fails, the sales wait a round; otherwise the
    sale would take the transfer's exit for good (the transfer then never links: 9 left, not 10)."""
    from app.erp_local.core import ERPError

    start = opened_lots(erp)
    at = just_now(60)
    t12 = transfer(12, 10, exit_at=at)
    sale = ship("330200", at - timedelta(seconds=10), sku="a001.cd")

    def round_with(cd, failing):
        stock = [
            {"id": "201", "available": str(cd), "reserved": "0", "updated_at": f"{cd}"},
            {"id": "202", "available": "209", "reserved": "0", "updated_at": "209"},
        ]

        def reader(sql):
            if sql == bling_mirror.STOCK_SQL:
                return stock
            if sql == bling_mirror.TRANSFERS_SQL:
                if failing:
                    raise ERPError("source_unavailable", "fora")
                return [t12]
            return [sale] if sql == bling_mirror.SHIPPED_SQL else []

        return bling_mirror.run(erp, reader)

    report = round_with(190, failing=True)  # the transfer's 10 out; its read fails this round
    assert report["transferencias"] == {"state": "source_unavailable"}
    assert report["pedidos"] == {"state": "transferencias"}
    assert report["estoque"]["changed"] == 1
    assert linked(erp, "a001.cd", start) == [(-10, [])]
    report = round_with(189, failing=False)  # the sale's own 1 out
    assert report["transferencias"] == {"links": 1} and report["pedidos"]["pairs"] == 1
    round_with(189, failing=False)
    assert linked(erp, "a001.cd", start) == [
        (-10, [("T12", 10, "transferencia")]),
        (-1, [("330200", 1, "envio")]),
    ]


def test_m232_a_smaller_exit_before_does_not_get_in_the_way_and_9_in_never_links(erp):
    start = opened_lots(erp)
    at = just_now(60)
    mirror(erp, 199, 209)  # a hand-made adjustment of 1, no transfer behind it
    mirror(erp, 189, 218)  # the transfer's 10 out; only 9 came in
    report = mirror(erp, 189, 218, [transfer(12, 10, exit_at=at, entry_at=at)])
    assert report["transferencias"] == {"links": 1}
    assert linked(erp, "a001.cd", start) == [(-1, []), (-10, [("T12", 10, "transferencia")])]
    assert linked(erp, "a001.sp", start) == [(9, [])]


def test_m232_one_of_the_same_size_wins_over_a_larger_one_before_it(erp):
    start = opened_lots(erp)
    at = just_now(60)
    mirror(erp, 187, 209)  # 13 out: a sale of 13 nobody has written down yet
    mirror(erp, 177, 209)  # the transfer's 10
    assert mirror(erp, 177, 209, [transfer(12, 10, exit_at=at)])["transferencias"] == {"links": 1}
    assert linked(erp, "a001.cd", start) == [(-13, []), (-10, [("T12", 10, "transferencia")])]


def test_m232_without_one_of_the_same_size_the_first_larger_takes_only_the_transfer(erp):
    start = opened_lots(erp)
    at = just_now(60)
    mirror(erp, 199, 209)  # 1 out
    mirror(erp, 186, 209)  # 13 out at once: the transfer's 10 and 3 nobody explains
    mirror(erp, 176, 209)  # 10 more, half an hour later than the transfer
    with erp.connection() as db:
        late = (at + timedelta(minutes=31)).isoformat()
        db.execute("UPDATE movements SET created_at=? WHERE id=?", (late, last_id(erp)))
        db.commit()
    assert mirror(erp, 176, 209, [transfer(12, 10, exit_at=at)])["transferencias"] == {"links": 1}
    assert linked(erp, "a001.cd", start) == [
        (-1, []),
        (-13, [("T12", 10, "transferencia")]),
        (-10, []),
    ]


def test_m232_two_transfers_in_one_read_and_an_entry_launched_later(erp):
    start = opened_lots(erp)
    at = just_now(90)
    t12 = transfer(12, 10, exit_at=at)
    t13 = transfer(13, 5, exit_at=at + timedelta(seconds=20), note="cd --> sp · urgente")
    # Both exits seen at once (15 out); the entries are not launched yet.
    assert mirror(erp, 185, 209, [t12, t13])["transferencias"] == {"links": 2}
    assert linked(erp, "a001.cd", start) == [
        (-15, [("T12", 10, "transferencia"), ("T13", 5, "transferencia")])
    ]
    # Later the entries go in, each on its own round.
    later = just_now(5)
    t12["entrada_lancada_at"] = later.isoformat()
    t13["entrada_lancada_at"] = later.isoformat()
    mirror(erp, 185, 219)
    mirror(erp, 185, 224)
    assert mirror(erp, 185, 224, [t12, t13])["transferencias"] == {"links": 2}
    assert linked(erp, "a001.sp", start) == [
        (10, [("T12", 10, "transferencia")]),
        (5, [("T13", 5, "transferencia")]),
    ]
    with erp.connection() as db:
        note = db.execute("SELECT DISTINCT note FROM movement_orders WHERE number='T13'").fetchall()
    assert [r[0] for r in note] == ["cd --> sp · urgente"]
    assert mirror(erp, 185, 224, [t12, t13])["transferencias"] == {"links": 0}


def test_m232_a_code_with_capitals_in_the_erp_links_from_davinci_s_lower_case(erp):
    """DaVinci keeps a transfer's codes in lower case; the ERP keeps the catalog's (zABS-07.cd)."""
    for sku, source in (("zABS-07.cd", "301"), ("zABS-07.sp", "302")):
        erp.command("criar-" + sku, "product.create", {"sku": sku, "name": "Mala " + sku})
        link(erp, sku, source)

    def reader(cd, sp, rows=()):
        stock = [
            {"id": "301", "available": str(cd), "reserved": "0", "updated_at": f"{cd}"},
            {"id": "302", "available": str(sp), "reserved": "0", "updated_at": f"{sp}"},
        ]
        return lambda sql: (
            stock
            if sql == bling_mirror.STOCK_SQL
            else list(rows)
            if sql == bling_mirror.TRANSFERS_SQL
            else []
        )

    bling_mirror.run(erp, reader(50, 5))
    start = opened(erp)
    at = just_now()
    t14 = transfer(14, 10, exit_at=at, entry_at=at)
    t14.update(origem_sku="zabs-07.cd", destino_sku="zabs-07.sp")
    assert bling_mirror.run(erp, reader(40, 15, [t14]))["transferencias"] == {"links": 2}
    assert linked(erp, "zABS-07.cd", start) == [(-10, [("T14", 10, "transferencia")])]
    assert linked(erp, "zABS-07.sp", start) == [(10, [("T14", 10, "transferencia")])]
    assert bling_mirror.run(erp, reader(40, 15, [t14]))["transferencias"] == {"links": 0}


def test_m232_the_stock_route_shows_the_transfer_apart_from_the_sales(tmp_path):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    start = opened_lots(erp)
    at = just_now()
    sale = ship("330100", at + timedelta(seconds=10), sku="a001.cd", quantity=2)
    mirror(erp, 188, 218, [transfer(12, 10, exit_at=at, entry_at=at)], [sale])
    client = TestClient(app, base_url="http://localhost")
    data = client.get("/api/erp-local/stock-movements?sku=a001.cd").json()
    exit_item = next(i for i in data["items"] if i["id"] > start)
    assert Decimal(exit_item["physical_delta"]) == -12
    assert [o["number"] for o in exit_item["orders"]] == ["330100"]
    assert exit_item["transferencias"] == [
        {
            "numero": "T12",
            "quantidade": "10",
            "observacao": "cd --> sp",
            "lancada_em": at.isoformat(timespec="seconds"),
        }
    ]
    assert all(i["transferencias"] == [] for i in data["items"] if i["id"] <= start)
    # 9 came in for a transfer of 10: no link, the panel keeps "Ajuste automático".
    entry = client.get("/api/erp-local/stock-movements?sku=a001.sp").json()["items"][0]
    assert Decimal(entry["physical_delta"]) == 9
    assert entry["orders"] == [] and entry["transferencias"] == []


# M-245 (02/12/2026): the same link, asked again in detail.
def t_rows(erp, number):
    """Each link of a transfer as it was written: (movement, units, moment, note)."""
    with erp.connection() as db:
        return [
            tuple(r)
            for r in db.execute(
                "SELECT movement_id,quantity,shipped_at,note FROM movement_orders "
                "WHERE number=? ORDER BY movement_id",
                (number,),
            )
        ]


def test_m245_10_in_and_1_sold_in_the_same_read_is_9_and_does_not_link(erp):
    start = opened_lots(erp)
    at = just_now()
    t12 = transfer(12, 10, exit_at=at, entry_at=at + timedelta(seconds=4))
    # a001.sp: the transfer's 10 in and a sale of 1 out, seen in one read (+9). a001.cd: the 10
    # out and 1 back, seen in one read (-9).
    sale = ship("330300", at + timedelta(seconds=10), sku="a001.sp")
    report = mirror(erp, 191, 218, [t12], [sale])
    assert report["transferencias"] == {"links": 0} and report["pedidos"] == {"pairs": 0}
    assert linked(erp, "a001.cd", start) == [(-9, [])]
    assert linked(erp, "a001.sp", start) == [(9, [])]
    assert mirror(erp, 191, 218, [t12], [sale])["transferencias"] == {"links": 0}
    with erp.connection() as db:
        assert db.execute("SELECT count(*) FROM movement_orders").fetchone()[0] == 0


def test_m245_a_side_never_links_to_a_movement_the_other_way(erp):
    """The exit goes to an exit of the origin, the entry to an entry of the destination: 10 that
    came into a001.cd in the window (a return) are not the transfer's exit."""
    start = opened_lots(erp)
    at = just_now()
    t12 = transfer(12, 10, exit_at=at, entry_at=at)
    assert mirror(erp, 210, 219, [t12])["transferencias"] == {"links": 1}
    assert linked(erp, "a001.cd", start) == [(10, [])]
    assert linked(erp, "a001.sp", start) == [(10, [("T12", 10, "transferencia")])]


def test_m245_exit_and_entry_read_in_different_rounds_and_a_link_never_moves(erp):
    start = opened_lots(erp)
    at = just_now(120)
    t12 = transfer(12, 10, exit_at=at)  # the entry is not launched yet
    assert mirror(erp, 190, 209, [t12])["transferencias"] == {"links": 1}
    exit_link = t_rows(erp, "T12")
    # The entry goes in a minute later and is read on the next round. A sale of a001.cd written
    # down just before the transfer would fit the same exit: the transfer's units stay its own.
    t12["entrada_lancada_at"] = (at + timedelta(minutes=1)).isoformat()
    sale = ship("330400", at - timedelta(seconds=30), sku="a001.cd")
    report = mirror(erp, 190, 219, [t12], [sale])
    assert report["transferencias"] == {"links": 1} and report["pedidos"] == {"pairs": 0}
    both = t_rows(erp, "T12")
    assert both[0] == exit_link[0] and len(both) == 2
    # Later: the exit gets a new moment (confirmed by hand) and 10 more go out by hand in its
    # window. The links stay where they are; the sale gets the new exit, not the transfer's.
    t12["saida_lancada_at"] = just_now(5).isoformat()
    report = mirror(erp, 180, 219, [t12], [sale])
    assert report["transferencias"] == {"links": 0} and report["pedidos"] == {"pairs": 1}
    assert t_rows(erp, "T12") == both
    assert linked(erp, "a001.cd", start) == [
        (-10, [("T12", 10, "transferencia")]),
        (-10, [("330400", 1, "envio")]),
    ]
    assert linked(erp, "a001.sp", start) == [(10, [("T12", 10, "transferencia")])]


def test_m245_two_equal_transfers_read_together_each_link_their_own_movement(erp):
    start = opened_lots(erp)
    at = just_now(90)
    mirror(erp, 190, 209)  # T12's 10 out
    mirror(erp, 180, 209)  # T13's 10 out, on the next round
    mirror(erp, 180, 229)  # both entries seen in one read: 20 in
    entry_at = at + timedelta(seconds=50)
    t12 = transfer(12, 10, exit_at=at, entry_at=entry_at)
    t13 = transfer(13, 10, exit_at=at + timedelta(seconds=40), entry_at=entry_at)
    # Read together (in any order), each exit goes to a movement of its own.
    assert mirror(erp, 180, 229, [t13, t12])["transferencias"] == {"links": 4}
    assert linked(erp, "a001.cd", start) == [
        (-10, [("T12", 10, "transferencia")]),
        (-10, [("T13", 10, "transferencia")]),
    ]
    assert linked(erp, "a001.sp", start) == [
        (20, [("T12", 10, "transferencia"), ("T13", 10, "transferencia")])
    ]
    assert mirror(erp, 180, 229, [t12, t13])["transferencias"] == {"links": 0}


def test_m245_the_sales_and_the_panel_are_as_before_without_a_transfer_in_the_period(tmp_path):
    """Same rounds three times: no transfer, one older than 24 hours, and T12. The sales' orders
    are the same in the three; transferencias is empty in every movement it does not explain."""
    at = just_now()
    sale = ship("330100", at + timedelta(seconds=10), sku="a001.cd", quantity=2)
    old = transfer(11, 10, exit_at=at - timedelta(hours=25), entry_at=at - timedelta(hours=25))
    seen = {}
    for case, rows in (("sem", []), ("velha", [old]), ("com", [transfer(12, 10, at, at)])):
        app = create_app(tmp_path / f"{case}.sqlite3")
        erp = app.state.erp
        erp.command("seed", "demo.seed", {})
        opened_lots(erp)
        report = mirror(erp, 188, 219, rows, [sale])
        assert report["pedidos"] == {"pairs": 1}
        assert report["transferencias"] == {"links": 2 if case == "com" else 0}
        client = TestClient(app, base_url="http://localhost")
        seen[case] = {
            sku: [
                (Decimal(i["physical_delta"]), i["orders"], i["transferencias"])
                for i in client.get(f"/api/erp-local/stock-movements?sku={sku}").json()["items"]
            ]
            for sku in ("a001.cd", "a001.sp")
        }
    orders = {case: {s: [r[:2] for r in v] for s, v in data.items()} for case, data in seen.items()}
    assert orders["sem"] == orders["velha"] == orders["com"]
    assert [o for _, o in orders["com"]["a001.cd"] if o] == [
        [{"number": "330100", "quantity": "2", "shipped_at": sale["shipped"][:19] + "+00:00"}]
    ]
    for case in ("sem", "velha"):
        assert all(r[2] == [] for rows in seen[case].values() for r in rows)
    note = {"observacao": "cd --> sp", "lancada_em": at.isoformat(timespec="seconds")}
    assert [(d, t) for d, _, t in seen["com"]["a001.cd"] if t] == [
        (-12, [{"numero": "T12", "quantidade": "10", **note}])
    ]
    assert [(d, t) for d, _, t in seen["com"]["a001.sp"] if t] == [
        (10, [{"numero": "T12", "quantidade": "10", **note}])
    ]
    assert (
        sum(1 for rows in seen["com"].values() for r in rows if r[2] == [])
        == sum(len(rows) for rows in seen["com"].values()) - 2
    )


def test_m245_transferencias_is_empty_before_the_first_round_and_on_an_old_links_table(tmp_path):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    client = TestClient(app, base_url="http://localhost")
    # Before the mirror's first round the links table does not exist yet.
    items = client.get("/api/erp-local/stock-movements?sku=demo.aparelho").json()["items"]
    assert items and all(i["orders"] == [] and i["transferencias"] == [] for i in items)
    # The table as it was before 02/12/2026 (no note), with a sale on the last movement.
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE movement_orders (movement_id INTEGER NOT NULL, number TEXT NOT NULL, "
            "quantity TEXT NOT NULL, source TEXT NOT NULL, shipped_at TEXT, "
            "PRIMARY KEY (movement_id, number))"
        )
        last = db.execute("SELECT max(id) FROM movements WHERE sku='demo.aparelho'").fetchone()[0]
        db.execute(
            "INSERT INTO movement_orders VALUES (?,'310204','1','envio',?)",
            (last, "2026-12-02T10:00:00+00:00"),
        )
        db.commit()
    for _ in range(2):  # as it was, then after a round of the transfers' step adds the note
        items = client.get("/api/erp-local/stock-movements?sku=demo.aparelho").json()["items"]
        assert [i["orders"] for i in items if i["orders"]] == [
            [{"number": "310204", "quantity": "1", "shipped_at": "2026-12-02T10:00:00+00:00"}]
        ]
        assert all(i["transferencias"] == [] for i in items)
        assert bling_mirror.transfers(erp, lambda _sql: []) == {"links": 0}


def test_m245_only_the_mirror_and_the_stock_route_read_the_links():
    """Who reads movement_orders must not take "T12" for a sale: today only the mirror (its
    sales count a transfer's units as taken), /stock-movements (transferencias apart) and, since
    M-253, the Movimentação's read (movement_report: each link by its source, "E3"/"S7"/"T12"
    never as a sale) and, since 03/12/2026, estoque_proprio (the launches made here with the
    Estoque's bridge cut: it writes each link with its own source and reads only the numbers of
    the same sources, to give the next one) and, since 07/12/2026, baixa_pedidos (the physical exit
    by the orders: it only writes, an order's exit as the mirror's "envio" and its return as
    "estorno", and deletes its own in the undo). A new reader has to be looked at, and added
    here."""
    from pathlib import Path

    root = Path(bling_mirror.__file__).resolve().parents[1]
    readers = sorted(
        str(path.relative_to(root))
        for path in root.rglob("*")
        if path.suffix in {".py", ".js", ".sql", ".html"}
        and "movement_orders" in path.read_text(encoding="utf-8", errors="ignore")
    )
    assert readers == [
        "erp_local/api.py",
        "erp_local/baixa_pedidos.py",
        "erp_local/bling_mirror.py",
        "erp_local/estoque_proprio.py",
        "erp_local/movement_report.py",
    ]
