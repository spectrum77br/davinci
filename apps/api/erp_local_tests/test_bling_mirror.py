"""While Bling owns the stores, the ERP shows Bling's stock and situations as they are now."""

import json
from decimal import Decimal

from app.erp_local import bling_mirror


def link(erp, sku, source):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
            (
                sku,
                json.dumps(
                    {
                        "bling_product_id": source,
                        "catalog_state": "ready",
                        "sellable": True,
                        "stock_state": "pending",
                    }
                ),
            ),
        )


def physical(erp, sku):
    with erp.connection() as db:
        return erp.balance(db, sku, "geral")[0]


def reserved(erp, sku):
    with erp.connection() as db:
        return erp.balance(db, sku, "geral")[1]


def test_stock_follows_bling_and_keeps_its_reservation_beside(erp):
    link(erp, "demo.aparelho", "100")
    rows = [{"id": "100", "available": "7", "reserved": "2", "updated_at": "2026-11-10 10:00"}]
    assert bling_mirror.apply_stock(erp, rows)["changed"] == 1
    assert physical(erp, "demo.aparelho") == 9 and reserved(erp, "demo.aparelho") == 2
    assert bling_mirror.apply_stock(erp, rows)["same"] == 1
    with erp.connection() as db:
        assert bling_mirror.stock_of(db, "demo.aparelho")["reserved"] == "2"
    later = [{"id": "100", "available": "5", "reserved": "2", "updated_at": "2026-11-10 10:05"}]
    bling_mirror.apply_stock(erp, later)
    assert physical(erp, "demo.aparelho") == 7


def test_stock_mirror_stops_once_a_store_is_switched(erp):
    link(erp, "demo.aparelho", "100")
    before = physical(erp, "demo.aparelho")
    with erp.connection() as db:
        columns = [r[1] for r in db.execute("PRAGMA table_info(ingest_accounts)")]
        values = {"channel": "ml", "store": "c", "enabled": 1, "authority": "own", "failures": 0}
        db.execute(
            f"INSERT INTO ingest_accounts({','.join(columns)}) "  # noqa: S608
            f"VALUES ({','.join('?' * len(columns))})",
            [values.get(c, "2026-11-10") for c in columns],
        )
    rows = [{"id": "100", "available": "50", "reserved": "0", "updated_at": "x"}]
    assert bling_mirror.apply_stock(erp, rows)["state"] == "stopped"
    assert physical(erp, "demo.aparelho") == before


def test_situations_are_replaced_each_pass_and_one_failure_keeps_the_other(erp):
    from app.erp_local.core import ERPError

    bling_mirror.apply_orders(erp, [{"store_number": "A1", "number": "308001", "situation": "6"}])
    bling_mirror.apply_orders(erp, [{"store_number": "A2", "number": "308002", "situation": "15"}])
    with erp.connection() as db:
        assert bling_mirror.orders(db) == {"A2": {"number": "308002", "situation": "15"}}

    def reader(sql):
        if sql == bling_mirror.STOCK_SQL:
            raise ERPError("source_unavailable", "fora")
        return [{"store_number": "A3", "number": "1", "situation": "6"}]

    report = bling_mirror.run(erp, reader)
    assert report["estoque"] == {"state": "source_unavailable"}
    assert report["situacoes"] == {"orders": 1}


def test_m232_only_a_recent_transfer_with_its_two_tags_links_whatever_the_time_zone(erp):
    """M-232 (02/12/2026): a side links only for a transfer whose note starts with its tags
    ("cd --> sp"), launched in the last 24 hours; DaVinci may write the moment in Brasília time."""
    from datetime import timedelta, timezone

    from test_stock_orders import just_now, linked, mirror, opened_lots, transfer

    start = opened_lots(erp)
    at = just_now()
    hand = transfer(11, 10, exit_at=at, note="acerto do inventário")  # Controle de Estoque
    backwards = transfer(9, 10, exit_at=at, note="sp --> cd")
    naive = {**transfer(8, 10), "saida_lancada_at": at.replace(tzinfo=None).isoformat()}
    other = [{"store_number": "A3", "number": "1", "situation": "6"}, "x", None]
    report = mirror(erp, 190, 209, [hand, backwards, naive, *other])
    assert report["transferencias"] == {"links": 0}
    assert linked(erp, "a001.cd", start) == [(-10, [])]
    brasilia = at.astimezone(timezone(timedelta(hours=-3))).isoformat()
    t12 = {**transfer(12, 10), "saida_lancada_at": brasilia}
    # Read a day later, it is too old to look at.
    tomorrow = at + timedelta(hours=25)
    assert bling_mirror.transfers(erp, lambda _sql: [t12], now=tomorrow) == {"links": 0}
    assert bling_mirror.transfers(erp, lambda _sql: [t12]) == {"links": 1}
    assert linked(erp, "a001.cd", start) == [(-10, [("T12", 10, "transferencia")])]


def test_m232_the_transfers_failing_keeps_the_stock_and_the_sales_wait_a_round(erp):
    """The stock and the situations go on; the sales wait for the next round (M-245 item 2: a
    sale never takes a transfer's units, and without the transfers they are not known)."""
    from app.erp_local.core import ERPError

    link(erp, "demo.aparelho", "100")
    read = []

    def reader(sql):
        read.append(sql)
        if sql == bling_mirror.TRANSFERS_SQL:
            raise ERPError("source_unavailable", "fora")
        if sql == bling_mirror.STOCK_SQL:
            return [{"id": "100", "available": "7", "reserved": "0", "updated_at": "x"}]
        return []

    report = bling_mirror.run(erp, reader)
    assert report["transferencias"] == {"state": "source_unavailable"}
    assert report["estoque"]["changed"] == 1 and report["situacoes"] == {"orders": 0}
    assert report["pedidos"] == {"state": "transferencias"}
    assert bling_mirror.SHIPPED_SQL not in read
    assert physical(erp, "demo.aparelho") == 7


def test_m245_a_transfer_of_more_than_one_line_never_links_and_each_side_has_its_24_hours(erp):
    from datetime import timedelta

    from test_stock_orders import just_now, linked, mirror, opened, opened_lots, transfer

    start = opened_lots(erp)
    at = just_now()
    # Two lines of transfer 15 (TRANSFERS_SQL leaves them out; read anyway, they never link).
    first = transfer(15, 10, exit_at=at, entry_at=at)
    other = {**first, "quantidade": "5"}
    assert mirror(erp, 190, 219, [first, other])["transferencias"] == {"links": 0}
    assert linked(erp, "a001.cd", start) == [(-10, [])]
    assert linked(erp, "a001.sp", start) == [(10, [])]
    # Transfer 16: the exit went out at `at`, the entry two hours later (its movement then).
    start = opened(erp)
    mirror(erp, 180, 229)
    entry_at = at + timedelta(hours=2)
    with erp.connection() as db:
        db.execute(
            "UPDATE movements SET created_at=? WHERE sku='a001.sp' AND id>?",
            ((entry_at + timedelta(minutes=1)).isoformat(), start),
        )
        db.execute(
            "UPDATE movements SET created_at=? WHERE sku='a001.cd' AND id>?",
            ((at + timedelta(minutes=1)).isoformat(), start),
        )
        db.commit()
    t16 = transfer(16, 10, exit_at=at, entry_at=entry_at)
    # Read 25 hours after the exit: the exit is too old to look at, the entry (23 hours) links.
    later = at + timedelta(hours=25)
    assert bling_mirror.transfers(erp, lambda _sql: [t16], now=later) == {"links": 1}
    assert linked(erp, "a001.cd", start) == [(-10, [])]
    assert linked(erp, "a001.sp", start) == [(10, [("T16", 10, "transferencia")])]


def test_m245_the_step_reads_transfers_products_and_movements_once_not_per_product(
    erp, monkeypatch
):
    """No read per product: three transfers of two products, one read of DaVinci's transfers and
    one of the ERP's products and of its movements."""
    from contextlib import contextmanager

    from test_stock_orders import just_now, linked, lots, opened, transfer

    lots(erp)
    for sku, source in (("b002.cd", "203"), ("b002.sp", "204")):
        erp.command("criar-" + sku, "product.create", {"sku": sku, "name": "Mala " + sku})
        link(erp, sku, source)

    def balances(*values):
        return [
            {"id": source, "available": str(value), "reserved": "0", "updated_at": str(value)}
            for source, value in zip(("201", "202", "203", "204"), values, strict=True)
        ]

    bling_mirror.apply_stock(erp, balances(200, 209, 10, 1))
    start = opened(erp)
    bling_mirror.apply_stock(erp, balances(185, 224, 7, 4))
    at = just_now()
    b002 = {"origem_sku": "b002.cd", "destino_sku": "b002.sp"}
    rows = [
        transfer(12, 10, exit_at=at, entry_at=at),
        transfer(13, 5, exit_at=at, entry_at=at),
        {**transfer(14, 3, exit_at=at, entry_at=at), **b002},
    ]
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

    assert bling_mirror.transfers(erp, reader) == {"links": 6}
    assert reads == [bling_mirror.TRANSFERS_SQL]
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert sum("FROM movements m WHERE" in s for s in selects) == 1
    assert sum("FROM products" in s for s in selects) == 1
    monkeypatch.undo()
    both = [("T12", 10, "transferencia"), ("T13", 5, "transferencia")]
    assert linked(erp, "a001.cd", start) == [(-15, both)]
    assert linked(erp, "a001.sp", start) == [(15, both)]
    assert linked(erp, "b002.cd", start) == [(-3, [("T14", 3, "transferencia")])]
    assert linked(erp, "b002.sp", start) == [(3, [("T14", 3, "transferencia")])]


# ------------------------------------------------------------------- M-540: reservation by orders


def _reserva_ligada(erp):
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado='ligada',gravacao='g' WHERE id=1")


def _last_move(erp, sku):
    with erp.connection() as db:
        row = db.execute(
            "SELECT physical_delta,reserved_delta,reason FROM movements WHERE sku=? "
            "ORDER BY id DESC LIMIT 1",
            (sku,),
        ).fetchone()
    return Decimal(row[0]), Decimal(row[1]), row[2]


def test_m540_with_the_orders_reserving_the_mirror_copies_only_the_physical(erp, monkeypatch):
    monkeypatch.delenv("ERP_ESTOQUE_PONTE", raising=False)
    link(erp, "demo.aparelho", "100")
    first = [{"id": "100", "available": "6", "reserved": "4", "updated_at": "2026-12-07 10:00"}]
    bling_mirror.apply_stock(erp, first)
    assert (physical(erp, "demo.aparelho"), reserved(erp, "demo.aparelho")) == (10, 4)
    _reserva_ligada(erp)  # the 4 now are the orders' book's
    rows = [{"id": "100", "available": "3", "reserved": "2", "updated_at": "2026-12-07 10:05"}]
    assert bling_mirror.apply_stock(erp, rows)["changed"] == 1
    assert (physical(erp, "demo.aparelho"), reserved(erp, "demo.aparelho")) == (5, 4)
    assert _last_move(erp, "demo.aparelho") == (-5, 0, "Espelho do Bling")
    with erp.connection() as db:  # Bling's reservation is still kept beside, to compare
        assert bling_mirror.stock_of(db, "demo.aparelho")["reserved"] == "2"
    assert bling_mirror.apply_stock(erp, rows)["same"] == 1
    # Bling's physical below the book's reservation: the mirror is not held back.
    below = [{"id": "100", "available": "0", "reserved": "1", "updated_at": "2026-12-07 10:10"}]
    assert bling_mirror.apply_stock(erp, below)["changed"] == 1
    assert (physical(erp, "demo.aparelho"), reserved(erp, "demo.aparelho")) == (1, 4)
    # stock.mirror straight with another reserved: the reserved does not change.
    erp.command(
        "m540-mirror", "stock.mirror", {"sku": "demo.aparelho", "physical": "2", "reserved": "9"}
    )
    assert (physical(erp, "demo.aparelho"), reserved(erp, "demo.aparelho")) == (2, 4)


def test_m540_with_the_key_off_the_mirror_copies_the_reservation_as_always(erp, monkeypatch):
    monkeypatch.delenv("ERP_ESTOQUE_PONTE", raising=False)
    link(erp, "demo.aparelho", "100")
    rows = [{"id": "100", "available": "6", "reserved": "4", "updated_at": "2026-12-07 10:00"}]
    bling_mirror.apply_stock(erp, rows)
    erp.command(
        "m540-off", "stock.mirror", {"sku": "demo.aparelho", "physical": "10", "reserved": "1"}
    )
    assert (physical(erp, "demo.aparelho"), reserved(erp, "demo.aparelho")) == (10, 1)


def test_m540_the_full_round_notes_that_the_mirror_copies_only_the_physical(erp, monkeypatch):
    from app.erp_local import reserva_pedidos
    from app.erp_local.core import ERPError

    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")

    def reader(sql):
        raise ERPError("source_unavailable", "fora")

    assert "reserva" not in bling_mirror.run(erp, reader)
    _reserva_ligada(erp)
    report = bling_mirror.run(erp, reader)
    assert report["reserva"] == reserva_pedidos.ESPELHO_SO_ESTOQUE
    assert report["estoque"] == {"state": "cut"}
