"""M-253 (02/12/2026): Estoque › Movimentação, the ERP's side.

Item 4: each entry or exit made by hand (Estoque › painel de estoque › Entrada/Saída, "E3"/"S7")
launched in the last 24 hours goes, once, to the mirror's movement it made, after the transfers
and before the sales, with who launched it. Item 5: /stock-movements shows them in `manuais`.
And the two read-only routes DaVinci's /api/estoque/movimentacao* ask (movement_report).
"""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from test_stock_orders import (
    just_now,
    last_id,
    link,
    linked,
    opened,
    opened_lots,
    ship,
    transfer,
)

from app.erp_local import bling_mirror, movement_report
from app.erp_local.api import create_app
from app.erp_local.core import ERPError


def manual(
    kind,
    number,
    quantity,
    launched,
    *,
    tried=None,
    sku=None,
    bling_id=None,
    note="",
    who="harry potter",
):
    """An entry ('entrada') or exit ('saida') made by hand, as MANUALS_SQL reads it."""
    sku = sku or ("a001.sp" if kind == "entrada" else "a001.cd")
    return {
        "tipo": kind,
        "numero": str(number),
        "sku": sku,
        "bling_id": bling_id or {"a001.cd": "201", "a001.sp": "202"}.get(sku, ""),
        "quantidade": str(quantity),
        "observacao": note,
        "quem": who,
        "tentativa_at": (tried or launched - timedelta(seconds=2)).isoformat(),
        "lancada_at": launched.isoformat(),
    }


def mirror(erp, cd, sp, *, manuals=(), transfers=(), shipped=(), cd_reserved=0, failing=False):
    """One mirror round with Bling's a001.cd and a001.sp balances and DaVinci's reads."""
    stock = [
        {"id": "201", "available": str(cd), "reserved": str(cd_reserved), "updated_at": f"{cd}"},
        {"id": "202", "available": str(sp), "reserved": "0", "updated_at": f"{sp}"},
    ]

    def reader(sql):
        if sql == bling_mirror.STOCK_SQL:
            return stock
        if sql == bling_mirror.TRANSFERS_SQL:
            return list(transfers)
        if sql == bling_mirror.MANUALS_SQL:
            if failing:
                raise ERPError("source_unavailable", "fora")
            return list(manuals)
        return list(shipped) if sql == bling_mirror.SHIPPED_SQL else []

    return bling_mirror.run(erp, reader)


def m_rows(erp, number):
    with erp.connection() as db:
        return [
            dict(r)
            for r in db.execute(
                "SELECT quantity,source,shipped_at,note,who FROM movement_orders WHERE number=?",
                (number,),
            )
        ]


def test_m253_plus_12_is_10_of_the_entry_and_2_stay_and_a_second_round_links_nothing(erp):
    start = opened_lots(erp)
    at = just_now()
    e3 = manual("entrada", 3, 10, at, note="compra")
    report = mirror(erp, 200, 221, manuals=[e3])
    assert report["manuais"] == {"links": 1}
    assert linked(erp, "a001.sp", start) == [(12, [("E3", 10, "entrada")])]
    assert m_rows(erp, "E3") == [
        {
            "quantity": "10",
            "source": "entrada",
            "shipped_at": at.isoformat(timespec="seconds"),
            "note": "compra",
            "who": "harry potter",
        }
    ]
    # Rodar 2x: the same entry read again never links twice, nor moves.
    assert mirror(erp, 200, 221, manuals=[e3])["manuais"] == {"links": 0}
    assert mirror(erp, 200, 231, manuals=[e3])["manuais"] == {"links": 0}
    assert linked(erp, "a001.sp", start) == [(12, [("E3", 10, "entrada")]), (10, [])]


def test_m253_minus_3_is_2_of_the_exit_by_hand_and_1_sale(erp):
    """The exit by hand goes before the sales: the sale gets only its own unit."""
    start = opened_lots(erp)
    at = just_now()
    s7 = manual("saida", 7, 2, at, note="avaria")
    sale = ship("330500", at - timedelta(seconds=20), sku="a001.cd")
    report = mirror(erp, 197, 209, manuals=[s7], shipped=[sale])
    assert report["manuais"] == {"links": 1} and report["pedidos"]["pairs"] == 1
    assert linked(erp, "a001.cd", start) == [(-3, [("330500", 1, "envio"), ("S7", 2, "saida")])]


def test_m253_an_entry_never_takes_an_exit_and_the_window_is_its_try_to_30_after(erp):
    start = opened_lots(erp)
    at = just_now(60 * 40)
    # 10 out of a001.sp (not an entry) and, on a001.cd, 10 in (not an exit).
    mirror(erp, 210, 199)
    assert mirror(
        erp,
        210,
        199,
        manuals=[
            manual("entrada", 4, 10, just_now()),
            manual("saida", 8, 10, just_now(), sku="a001.cd"),
        ],
    )["manuais"] == {"links": 0}
    # The entry launched 40 minutes ago (tried 3 minutes before): a movement now is too late.
    # (A balance never seen before: the mirror's command for one already seen does nothing.)
    start = opened(erp)
    mirror(erp, 210, 219)
    late = manual("entrada", 5, 20, at, tried=at - timedelta(minutes=3))
    assert mirror(erp, 210, 219, manuals=[late])["manuais"] == {"links": 0}
    # Moved to 4 minutes before the launch (inside: the try was 3 minutes before, 2 more), it
    # links; at 6 minutes before (outside), it would not.
    with erp.connection() as db:
        db.execute(
            "UPDATE movements SET created_at=? WHERE id=?",
            ((at - timedelta(minutes=6)).isoformat(), last_id(erp)),
        )
        db.commit()
    assert mirror(erp, 210, 219, manuals=[late])["manuais"] == {"links": 0}
    with erp.connection() as db:
        db.execute(
            "UPDATE movements SET created_at=? WHERE id=?",
            ((at - timedelta(minutes=4)).isoformat(), last_id(erp)),
        )
        db.commit()
    assert mirror(erp, 210, 219, manuals=[late])["manuais"] == {"links": 1}
    assert linked(erp, "a001.sp", start) == [(20, [("E5", 20, "entrada")])]
    with erp.connection() as db:
        assert (
            db.execute(
                "SELECT count(*) FROM movement_orders WHERE number IN ('E4','S8')"
            ).fetchone()[0]
            == 0
        )


def test_m253_only_the_last_24_hours_and_a_read_without_its_launch_is_left_out(erp):
    start = opened_lots(erp)
    at = just_now()
    mirror(erp, 200, 219)
    old = manual("entrada", 6, 10, at)
    later = at + timedelta(hours=25)
    assert bling_mirror.manuals(erp, lambda _sql: [old], now=later) == {"links": 0}
    no_launch = {**manual("entrada", 9, 10, at), "lancada_at": None}
    junk = [{"store_number": "A3", "number": "1", "situation": "6"}, "x", None, no_launch]
    assert bling_mirror.manuals(erp, lambda _sql: junk) == {"links": 0}
    assert bling_mirror.manuals(erp, lambda _sql: [old]) == {"links": 1}
    assert linked(erp, "a001.sp", start) == [(10, [("E6", 10, "entrada")])]


def test_m253_the_product_is_the_one_of_its_bling_id_whatever_the_code(erp):
    """DaVinci may keep the code in other letters: the Bling id says which product moved."""
    start = opened_lots(erp)
    at = just_now()
    s9 = manual("saida", 9, 4, at, sku="A001.CD", bling_id="201")
    assert mirror(erp, 196, 209, manuals=[s9])["manuais"] == {"links": 1}
    assert linked(erp, "a001.cd", start) == [(-4, [("S9", 4, "saida")])]
    # Without a known Bling id, the code (any case) still finds the only product.
    s10 = manual("saida", 10, 1, just_now(), sku="A001.cd", bling_id="999")
    assert mirror(erp, 195, 209, manuals=[s10])["manuais"] == {"links": 1}


def test_m253_a_transfer_and_an_entry_by_hand_in_one_movement(erp):
    start = opened_lots(erp)
    at = just_now()
    t12 = transfer(12, 10, exit_at=at, entry_at=at)
    e3 = manual("entrada", 3, 5, at)
    report = mirror(erp, 190, 224, manuals=[e3], transfers=[t12])
    assert report["transferencias"] == {"links": 2} and report["manuais"] == {"links": 1}
    assert linked(erp, "a001.sp", start) == [
        (15, [("E3", 5, "entrada"), ("T12", 10, "transferencia")])
    ]


def test_m253_the_read_by_hand_failing_leaves_the_sales_for_the_next_round(erp):
    start = opened_lots(erp)
    at = just_now()
    s7 = manual("saida", 7, 2, at)
    sale = ship("330600", at - timedelta(seconds=20), sku="a001.cd")
    report = mirror(erp, 198, 209, manuals=[s7], shipped=[sale], failing=True)
    assert report["manuais"] == {"state": "source_unavailable"}
    assert report["pedidos"] == {"state": "manuais"}
    assert report["transferencias"] == {"links": 0} and report["estoque"]["changed"] == 1
    assert linked(erp, "a001.cd", start) == [(-2, [])]
    report = mirror(erp, 197, 209, manuals=[s7], shipped=[sale])
    assert report["manuais"] == {"links": 1} and report["pedidos"]["pairs"] == 1
    assert linked(erp, "a001.cd", start) == [
        (-2, [("S7", 2, "saida")]),
        (-1, [("330600", 1, "envio")]),
    ]


def test_m253_without_the_exits_table_the_entries_link_and_the_sales_are_not_held(erp):
    """The exits' migration (M-252) did not run: MANUALS_SQL fails on the missing table. Then the
    entries alone are read and the sales get theirs in the same round. When the table is there
    (or the check cannot say), the failure holds the sales as before."""
    start = opened_lots(erp)
    at = just_now()
    e3 = manual("entrada", 3, 10, at, note="compra")
    sale = ship("330700", at - timedelta(seconds=20), sku="a001.cd")
    reads = []

    def reader(missing):
        def read(sql):
            reads.append(sql)
            if sql == bling_mirror.STOCK_SQL:
                return [
                    {"id": "201", "available": "199", "reserved": "0", "updated_at": "199"},
                    {"id": "202", "available": "219", "reserved": "0", "updated_at": "219"},
                ]
            if sql == bling_mirror.MANUALS_SQL:
                raise ERPError("source_unavailable", "fora")
            if sql == bling_mirror.EXITS_MISSING_SQL:
                return missing
            if sql == bling_mirror.ENTRIES_SQL:
                return [e3]
            return [sale] if sql == bling_mirror.SHIPPED_SQL else []

        return read

    report = bling_mirror.run(erp, reader(False))
    assert report["manuais"] == {"state": "source_unavailable"}
    assert report["pedidos"] == {"state": "manuais"}
    assert bling_mirror.ENTRIES_SQL not in reads
    report = bling_mirror.run(erp, reader(True))
    assert report["manuais"] == {"links": 1} and report["pedidos"]["pairs"] == 1
    assert reads.count(bling_mirror.ENTRIES_SQL) == 1
    assert linked(erp, "a001.sp", start) == [(10, [("E3", 10, "entrada")])]
    assert linked(erp, "a001.cd", start) == [(-1, [("330700", 1, "envio")])]
    assert "estoque_saidas" not in bling_mirror.ENTRIES_SQL
    assert "estoque_saidas" in bling_mirror.MANUALS_SQL


def test_m253_the_stock_route_shows_the_entries_and_exits_by_hand_apart(tmp_path):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    start = opened_lots(erp)
    at = just_now()
    sale = ship("330100", at + timedelta(seconds=10), sku="a001.cd", quantity=1)
    s7 = manual("saida", 7, 2, at, note="avaria")
    e3 = manual("entrada", 3, 10, at, note="", who="")
    t12 = transfer(12, 10, exit_at=at, entry_at=at)
    mirror(erp, 187, 229, manuals=[s7, e3], transfers=[t12], shipped=[sale])
    client = TestClient(app, base_url="http://localhost")
    data = client.get("/api/erp-local/stock-movements?sku=a001.cd").json()
    exit_item = next(i for i in data["items"] if i["id"] > start)
    assert Decimal(exit_item["physical_delta"]) == -13
    assert [o["number"] for o in exit_item["orders"]] == ["330100"]
    assert [t["numero"] for t in exit_item["transferencias"]] == ["T12"]
    stamp = at.isoformat(timespec="seconds")
    assert exit_item["manuais"] == [
        {
            "tipo": "saida",
            "numero": "S7",
            "quantidade": "2",
            "observacao": "avaria",
            "quem": "harry potter",
            "lancada_em": stamp,
        }
    ]
    entry = client.get("/api/erp-local/stock-movements?sku=a001.sp").json()["items"][0]
    assert Decimal(entry["physical_delta"]) == 20
    assert entry["orders"] == [] and [t["numero"] for t in entry["transferencias"]] == ["T12"]
    assert entry["manuais"] == [
        {
            "tipo": "entrada",
            "numero": "E3",
            "quantidade": "10",
            "observacao": "",
            "quem": "",
            "lancada_em": stamp,
        }
    ]
    assert all(i["manuais"] == [] for i in data["items"] if i["id"] <= start)


def test_m253_manuais_is_empty_before_the_first_round_and_on_a_links_table_without_who(tmp_path):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    client = TestClient(app, base_url="http://localhost")
    items = client.get("/api/erp-local/stock-movements?sku=demo.aparelho").json()["items"]
    assert items and all(i["manuais"] == [] for i in items)
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE movement_orders (movement_id INTEGER NOT NULL, number TEXT NOT NULL, "
            "quantity TEXT NOT NULL, source TEXT NOT NULL, shipped_at TEXT, note TEXT, "
            "PRIMARY KEY (movement_id, number))"
        )
        last = db.execute("SELECT max(id) FROM movements WHERE sku='demo.aparelho'").fetchone()[0]
        db.execute(
            "INSERT INTO movement_orders VALUES (?,'310204','1','envio',?,NULL)",
            (last, "2026-12-02T10:00:00+00:00"),
        )
        db.commit()
    for _ in range(2):  # as it was, then after a round of the step adds the column
        items = client.get("/api/erp-local/stock-movements?sku=demo.aparelho").json()["items"]
        assert [i["orders"] for i in items if i["orders"]] == [
            [{"number": "310204", "quantity": "1", "shipped_at": "2026-12-02T10:00:00+00:00"}]
        ]
        assert all(i["manuais"] == [] for i in items)
        assert bling_mirror.manuals(erp, lambda _sql: []) == {"links": 0}
    with erp.connection() as db:
        columns = {r[1] for r in db.execute("PRAGMA table_info(movement_orders)")}
    assert "who" in columns


def test_m253_the_step_reads_davinci_once_and_the_movements_once(erp, monkeypatch):
    from contextlib import contextmanager

    opened_lots(erp)
    mirror(erp, 196, 219)
    at = just_now()
    rows = [manual("entrada", 3, 10, at), manual("saida", 7, 4, at)]
    reads, statements = [], []
    original = erp.connection

    @contextmanager
    def traced():
        with original() as db:
            db.set_trace_callback(statements.append)
            yield db

    monkeypatch.setattr(erp, "connection", traced)

    def reader(sql):
        reads.append(sql)
        return rows

    assert bling_mirror.manuals(erp, reader) == {"links": 2}
    assert reads == [bling_mirror.MANUALS_SQL]
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert sum("FROM movements m WHERE" in s for s in selects) == 1


# --------------------------------------------------------------- the reads of the Movimentação


def at_brasilia(day, hour, minute=0):
    from zoneinfo import ZoneInfo

    return datetime.fromisoformat(f"{day}T{hour:02d}:{minute:02d}:00").replace(
        tzinfo=ZoneInfo("America/Sao_Paulo")
    )


def move(erp, sku, physical, reserved=0, when=None, reason=bling_mirror.REASON):
    """One posting written as the ERP writes them (UTC text), at `when`."""
    with erp.connection() as db:
        db.execute(
            "INSERT INTO movements(operation_key,sku,depot,physical_delta,reserved_delta,reason,"
            "created_at) VALUES (NULL,?,?,?,?,?,?)",
            (sku, "geral", str(physical), str(reserved), reason, when.astimezone(UTC).isoformat()),
        )
        db.commit()
        return db.execute("SELECT max(id) FROM movements").fetchone()[0]


def summary(erp, de, ate):
    with erp.connection() as db:
        return movement_report.summary(db, de, ate)


def test_m253_the_list_counts_brasilia_days_without_the_opening_nor_the_reservation(erp):
    erp.command("criar-a001.cd", "product.create", {"sku": "a001.cd", "name": "Fone a001.cd"})
    erp.command(
        "criar-srv", "product.create", {"sku": "frete.cd", "name": "Frete", "kind": "service"}
    )
    with erp.connection() as db:
        db.execute("INSERT INTO own_categories VALUES ('c1',NULL,'Fones','active',1,'{}','x')")
        db.execute("INSERT INTO own_product_categories VALUES ('a001.cd','c1',1,'x')")
        db.execute(
            "INSERT INTO product_details VALUES ('demo.fone',1,?,'x')",
            (json.dumps({"status": "inactive"}),),
        )
        db.commit()
    day = "2026-12-01"
    move(erp, "a001.cd", 500, 0, at_brasilia(day, 8), reason=movement_report.OPENING)
    move(erp, "a001.cd", 0, 2, at_brasilia(day, 9))  # reservation only
    move(erp, "a001.cd", -3, 0, at_brasilia(day, 10))
    move(erp, "a001.cd", 12, 0, at_brasilia(day, 23, 30))  # 02:30 UTC of the next day
    move(erp, "a001.cd", -1, 0, at_brasilia("2026-12-02", 0, 10))
    move(erp, "a001.cd", -7, 0, at_brasilia("2026-11-30", 23, 59))
    one = {p["sku"]: p for p in summary(erp, day, day)["produtos"]}
    assert one["a001.cd"] == {
        "sku": "a001.cd",
        "nome": "Fone a001.cd",
        "tipo": "simple",
        "categoria": "Fones",
        "situacao": "Ativo",
        "entrada": "12",
        "saida": "3",
    }
    assert one["frete.cd"]["tipo"] == "service"
    assert one["demo.fone"]["situacao"] == "Inativo" and one["demo.fone"]["categoria"] is None
    assert "demo.kit" in one and not any("+" in sku for sku in one)
    several = {p["sku"]: p for p in summary(erp, "2026-11-30", "2026-12-02")["produtos"]}
    assert (several["a001.cd"]["entrada"], several["a001.cd"]["saida"]) == ("12", "11")


def test_m253_the_detail_has_every_posting_with_its_links_and_adds_up_to_the_list(tmp_path):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    erp.command("criar-zABS-07.cd", "product.create", {"sku": "zABS-07.cd", "name": "Mala"})
    day = "2026-12-01"
    ids = [move(erp, "zABS-07.cd", -1, 0, at_brasilia(day, 9, m % 60)) for m in range(101)]
    move(erp, "zABS-07.cd", 40, 0, at_brasilia(day, 7), reason=movement_report.OPENING)
    entry = move(erp, "zABS-07.cd", 12, 0, at_brasilia(day, 11))
    bling_mirror.transfers(erp, lambda _sql: [])  # creates the links table
    with erp.connection() as db:
        db.execute(
            "INSERT INTO movement_orders VALUES (?,'E3','10','entrada',?,'compra','harry potter')",
            (entry, "2026-12-01T14:00:00+00:00"),
        )
        db.execute(
            "INSERT INTO movement_orders VALUES (?,'330100','1','envio',?,NULL,NULL)",
            (ids[0], "2026-12-01T11:58:00+00:00"),
        )
        db.commit()
    client = TestClient(app, base_url="http://localhost")
    data = client.get(
        "/api/erp-local/movimentacao/lancamentos",
        params={"sku": "zabs-07.cd", "de": day, "ate": day},
    ).json()
    assert data["sku"] == "zABS-07.cd" and data["tipo"] == "simple"
    assert len(data["lancamentos"]) == 102  # more than 100, without the opening
    first = data["lancamentos"][0]
    assert first["fisico"] == "-1" and first["vinculos"] == [
        {
            "numero": "330100",
            "quantidade": "1",
            "origem": "envio",
            "hora": "2026-12-01T11:58:00+00:00",
            "observacao": None,
            "quem": None,
        }
    ]
    plus = next(x for x in data["lancamentos"] if x["id"] == entry)
    assert plus["vinculos"][0]["quem"] == "harry potter"
    listed = client.get("/api/erp-local/movimentacao", params={"de": day, "ate": day}).json()
    row = next(p for p in listed["produtos"] if p["sku"] == "zABS-07.cd")
    assert (row["entrada"], row["saida"]) == ("12", "101")
    assert sum(Decimal(x["fisico"]) for x in data["lancamentos"] if x["fisico"][0] != "-") == 12
    # Unknown code: nothing, never an error; a wrong period: 422.
    none = client.get(
        "/api/erp-local/movimentacao/lancamentos", params={"sku": "x9", "de": day, "ate": day}
    ).json()
    assert none == {"sku": None, "tipo": None, "lancamentos": []}
    for de, ate in (("", day), ("2026-02-30", day), ("2026-12-02", day), ("01/12/2026", day)):
        r = client.get("/api/erp-local/movimentacao", params={"de": de, "ate": ate})
        assert r.status_code == 422
        assert r.json() == {"code": "periodo", "message": "Período inválido."}


def test_m253_the_detail_before_the_first_round_has_no_links(tmp_path):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    move(erp, "demo.fone", -2, 0, at_brasilia("2026-12-01", 9))
    client = TestClient(app, base_url="http://localhost")
    data = client.get(
        "/api/erp-local/movimentacao/lancamentos",
        params={"sku": "demo.fone", "de": "2026-12-01", "ate": "2026-12-01"},
    ).json()
    assert [(x["fisico"], x["vinculos"]) for x in data["lancamentos"]] == [("-2", [])]


def test_m253_link_helper_reused_by_the_transfers_keeps_them_as_before(erp):
    """The transfers go through the same step as before (M-245): who stays empty for them."""
    start = opened_lots(erp)
    at = just_now()
    mirror(erp, 190, 219, transfers=[transfer(12, 10, exit_at=at, entry_at=at)])
    assert linked(erp, "a001.cd", start) == [(-10, [("T12", 10, "transferencia")])]
    with erp.connection() as db:
        assert {r[0] for r in db.execute("SELECT who FROM movement_orders")} == {None}
    assert link  # helpers imported from the M-232/M-245 tests


# M-380 (03/12/2026): the orders of every product's exits in the period, in one read.
def test_m380_the_orders_shipped_by_product_once_each_with_the_day_of_the_posting(tmp_path):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    for sku in ("a001.cd", "a001.sp"):
        erp.command(f"criar-{sku}", "product.create", {"sku": sku, "name": f"Fone {sku}"})
    client = TestClient(app, base_url="http://localhost")
    day, after = "2026-12-01", "2026-12-02"

    def orders(de=day, ate=day):
        data = client.get("/api/erp-local/movimentacao/pedidos", params={"de": de, "ate": ate})
        assert data.status_code == 200
        assert (data.json()["de"], data.json()["ate"]) == (de, ate)
        return {
            p["sku"]: [(o["numero"], o["dias"]) for o in p["pedidos"]]
            for p in data.json()["produtos"]
        }

    first = move(erp, "a001.cd", -2, 0, at_brasilia(day, 9))
    assert orders() == {}  # before the links table
    bling_mirror.transfers(erp, lambda _sql: [])  # creates the links table
    again = move(erp, "a001.cd", -1, 0, at_brasilia(day, 11))
    late = move(erp, "a001.cd", -1, 0, at_brasilia(day, 23, 30))  # 02:30 UTC of the next day
    next_day = move(erp, "a001.cd", -1, 0, at_brasilia(after, 0, 5))
    other = move(erp, "a001.sp", -1, 0, at_brasilia(day, 10))
    entry = move(erp, "a001.sp", 5, 0, at_brasilia(day, 12))
    reservation = move(erp, "a001.sp", 0, 1, at_brasilia(day, 12))
    move(erp, "a001.sp", -3, 0, at_brasilia(day, 13))  # "Ajuste automático": no order
    with erp.connection() as db:
        for movement, number, source in (
            (first, "330100", "envio"),
            (first, "S7", "saida"),  # by hand and transfers are left out
            (first, "T12", "transferencia"),
            (again, "330100", "envio"),  # the same order in two postings: once
            (late, "330200", "envio"),
            (next_day, "330200", "envio"),  # one order, two days
            (next_day, "330300", "envio"),
            (other, "330100", "envio"),  # an order with two products is in both
            (entry, "330400", "envio"),
            (reservation, "330500", "envio"),
            (other, "", "envio"),
        ):
            # shipped_at (23:58 of the day) never counts: the day is the posting's.
            db.execute(
                "INSERT INTO movement_orders VALUES (?,?,'1',?,?,NULL,NULL)",
                (movement, number, source, "2026-12-02T02:58:00+00:00"),
            )
        db.commit()
    assert orders() == {
        "a001.cd": [("330100", [day]), ("330200", [day])],
        "a001.sp": [("330100", [day])],
    }
    assert orders(after, after) == {"a001.cd": [("330200", [after]), ("330300", [after])]}
    assert orders(day, after)["a001.cd"] == [
        ("330100", [day]),
        ("330200", [day, after]),
        ("330300", [after]),
    ]
    # The same orders the detail of the product shows as sales.
    detail = client.get(
        "/api/erp-local/movimentacao/lancamentos", params={"sku": "a001.cd", "de": day, "ate": day}
    ).json()
    assert "330100" in json.dumps(detail)
    for de, ate in (("", ""), (after, day), ("2026-13-01", day)):
        bad = client.get("/api/erp-local/movimentacao/pedidos", params={"de": de, "ate": ate})
        assert bad.status_code == 422


def test_m380_a_kit_sold_is_in_each_of_its_parts_and_the_links_are_read_once(erp, monkeypatch):
    from contextlib import contextmanager

    for sku in ("a001.cd", "a001.sp"):
        erp.command(f"criar-{sku}", "product.create", {"sku": sku, "name": f"Fone {sku}"})
    bling_mirror.transfers(erp, lambda _sql: [])
    day = "2026-12-01"
    parts = [move(erp, sku, -1, 0, at_brasilia(day, 9)) for sku in ("a001.cd", "a001.sp")]
    with erp.connection() as db:
        for movement in parts:
            db.execute(
                "INSERT INTO movement_orders VALUES (?,'330900','1','envio',NULL,NULL,NULL)",
                (movement,),
            )
        db.commit()
    statements = []
    original = erp.connection

    @contextmanager
    def traced():
        with original() as db:
            db.set_trace_callback(statements.append)
            yield db

    monkeypatch.setattr(erp, "connection", traced)
    with erp.connection() as db:
        report = movement_report.shipped_orders(db, day, day)
    assert report["produtos"] == [
        {"sku": sku, "pedidos": [{"numero": "330900", "dias": [day]}]}
        for sku in ("a001.cd", "a001.sp")
    ]
    reads = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert sum("FROM movement_orders" in s for s in reads) == 1 and len(reads) == 2
