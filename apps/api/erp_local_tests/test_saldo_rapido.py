"""M-298 (02/12/2026): Estoque › every balance DaVinci's copy changes is in the ERP within seconds.

The balance round (bling_mirror.stock_round, on its own thread in service_loop) reads only the
products whose updated_at moved, copies them as the full round does and lets the transfers and the
entries and exits made by hand take their movements. The two rounds never write together (one
lock) and a balance read before never undoes a newer one. GET /api/erp-local/stock-changes gives
the screen only what changed after a mark.
"""

import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from test_movimentacao import manual
from test_stock_orders import just_now, link, linked, lots, opened, ship, transfer

from app.erp_local import access, bling_mirror, service_loop
from app.erp_local.api import create_app
from app.erp_local.core import ERPError

IDS = {"a001.cd": "201", "a001.sp": "202"}


class Davinci:
    """DaVinci's copy as the rounds read it: each change moves the product's updated_at (the
    database's own trigger: the moment its transaction BEGAN, `began`, which may be before the
    updated_at of a version committed earlier), and the database's clock goes on with it. Each
    read of the balances has its own moment (statement_timestamp()), later than any before it."""

    def __init__(self, transfers=(), manuals=(), shipped=()):
        self.clock = datetime.now(UTC) - timedelta(minutes=5)
        self.rows = {}
        self.transfers, self.manuals, self.shipped = list(transfers), list(manuals), list(shipped)
        self.reads, self.fail = [], None
        self.lock = threading.Lock()

    def tick(self, seconds=1):
        with self.lock:
            self.clock += timedelta(seconds=seconds)

    def set(self, sku, available, reserved=0, *, seconds=1, began=None):
        """A commit `seconds` after the last; `began` seconds before it the transaction began."""
        with self.lock:
            self.clock += timedelta(seconds=seconds)
            bid = IDS.get(sku, sku)
            self.rows[bid] = {
                "id": bid,
                "available": str(available),
                "reserved": str(reserved),
                "updated_at": (self.clock - timedelta(seconds=began or 0)).isoformat(sep=" "),
            }

    def _read(self):
        """A read's moment and the rows as they are then (one snapshot)."""
        with self.lock:
            self.clock += timedelta(microseconds=1)
            return self.clock, [dict(r) for r in self.rows.values()]

    def stock(self):
        """STOCK_SQL now (the full round reads all)."""
        moment, rows = self._read()
        return {"lido_em": moment.isoformat(), "linhas": rows}

    def __call__(self, sql):
        self.reads.append(sql)
        if self.fail:
            raise self.fail
        if sql.startswith(bling_mirror.CHANGED_MARK):
            found = re.search(r"updated_at >= '([^']+)'::timestamptz", sql)
            since = datetime.fromisoformat(found.group(1)) if found else None
            moment, rows = self._read()
            rows = [
                r for r in rows if since is None or datetime.fromisoformat(r["updated_at"]) >= since
            ]
            return {"agora": moment.isoformat(), "lido_em": moment.isoformat(), "linhas": rows}
        if sql == bling_mirror.STOCK_SQL:
            return self.stock()
        if sql == bling_mirror.TRANSFERS_SQL:
            return list(self.transfers)
        if sql == bling_mirror.MANUALS_SQL:
            return list(self.manuals)
        return list(self.shipped) if sql == bling_mirror.SHIPPED_SQL else []


def full(erp, read, source):
    """The full round with STOCK_SQL as it read it (`read`), the rest from `source` now."""

    def reader(sql):
        if sql == bling_mirror.STOCK_SQL:
            return {**read, "linhas": [dict(r) for r in read["linhas"]]}
        return source(sql)

    return bling_mirror.run(erp, reader)


def apply_read(erp, read):
    """apply_stock with a read the round made before (rows and its moment)."""
    return bling_mirror.apply_stock(erp, read["linhas"], read_at=read["lido_em"])


def balance(erp, sku):
    with erp.connection() as db:
        return erp.balance(db, sku, "geral")


def mirror_moves(erp, sku, after=0):
    with erp.connection() as db:
        return [
            (Decimal(r["physical_delta"]), Decimal(r["reserved_delta"]))
            for r in db.execute(
                "SELECT physical_delta,reserved_delta FROM movements WHERE sku=? AND reason=? "
                "AND id>? ORDER BY id",
                (sku, bling_mirror.REASON, after),
            )
        ]


def last_id(erp):
    with erp.connection() as db:
        return db.execute("SELECT coalesce(max(id),0) FROM movements").fetchone()[0]


def started(erp, cd=200, sp=209):
    """a001.cd and a001.sp copied by the first balance round (all of them), two hours back."""
    lots(erp)
    davinci = Davinci()
    davinci.set("a001.cd", cd)
    davinci.set("a001.sp", sp)
    state = {}
    bling_mirror.stock_round(erp, davinci, state)
    return davinci, state, opened(erp)


class Watch:
    """PRAGMA data_version of a connection of its own: it moves when another one commits."""

    def __init__(self, erp):
        self.db = sqlite3.connect(erp.database)

    def version(self):
        return self.db.execute("PRAGMA data_version").fetchone()[0]


# ------------------------------------------------------------------------------- the round


def test_m298_a_change_is_in_the_erp_at_the_next_round_and_the_rest_is_not_touched(erp):
    davinci, state, start = started(erp)
    assert "updated_at >=" not in davinci.reads[0]  # at the start, all
    began = davinci.clock  # the database's time when the last round began
    davinci.set("a001.cd", 146)  # 54 out
    report = bling_mirror.stock_round(erp, davinci, state)
    # a001.sp, changed within the minute back, is read again and left as it is.
    assert report["lidos"] == 2 and report["estoque"]["changed"] == 1
    assert report["estoque"]["same"] == 1
    assert balance(erp, "a001.cd") == (146, 0) and balance(erp, "a001.sp") == (209, 0)
    assert mirror_moves(erp, "a001.cd", start) == [(-54, 0)]
    assert mirror_moves(erp, "a001.sp", start) == []
    # Read since the database's time when the last round began, a minute back; the next one
    # from this round's.
    found = re.search(r"updated_at >= '([^']+)'", davinci.reads[-3])
    assert datetime.fromisoformat(found.group(1)) == began - timedelta(seconds=60)
    assert state["since"] == davinci.clock - timedelta(seconds=60)
    with erp.connection() as db:
        assert bling_mirror.stock_of(db, "a001.cd")["available"] == "146"


def test_m298_without_news_a_round_writes_nothing(erp):
    davinci, state, _ = started(erp)
    watch = Watch(erp)
    before = watch.version()
    for _ in range(3):  # the same rows read again inside the minute back
        report = bling_mirror.stock_round(erp, davinci, state)
        assert report["estoque"] == {
            "changed": 0,
            "same": 2,
            "skipped": 0,
            "refused": 0,
            "older": 0,
        }
    davinci.tick(120)  # nothing changed in the last minute: from the next round, nothing read
    bling_mirror.stock_round(erp, davinci, state)
    assert bling_mirror.stock_round(erp, davinci, state)["lidos"] == 0
    assert watch.version() == before


def test_m298_54_0_54_0_in_15_seconds_are_three_movements(erp):
    davinci, state, start = started(erp, cd=54)
    for value in (0, 54, 0):
        davinci.set("a001.cd", value, seconds=4)
        bling_mirror.stock_round(erp, davinci, state)
    assert mirror_moves(erp, "a001.cd", start) == [(-54, 0), (54, 0), (-54, 0)]
    assert balance(erp, "a001.cd") == (0, 0)


def test_m298_the_reservation_alone_and_a_sale_reserving_then_leaving(erp):
    davinci, state, start = started(erp)
    davinci.set("a001.cd", 198, 2)  # a sale holds 2: the physical stays
    bling_mirror.stock_round(erp, davinci, state)
    davinci.set("a001.cd", 198, 0)  # it left
    bling_mirror.stock_round(erp, davinci, state)
    assert mirror_moves(erp, "a001.cd", start) == [(0, 2), (-2, -2)]
    assert balance(erp, "a001.cd") == (198, 0)


def test_m298_the_owner_changed_stops_the_round_before_reading(erp):
    davinci, state, _ = started(erp)
    with erp.connection() as db:
        db.execute(
            "INSERT INTO ingest_accounts(channel,store,enabled,authority,failures,updated_at) "
            "VALUES ('ml','x',1,'own',0,?)",
            (erp.now(),),
        )
    davinci.set("a001.cd", 1)
    reads = len(davinci.reads)
    assert bling_mirror.stock_round(erp, davinci, state) == {"state": "stopped"}
    assert len(davinci.reads) == reads and balance(erp, "a001.cd") == (200, 0)


def test_m298_a_restart_reads_all_again(erp):
    davinci, _state, start = started(erp)
    davinci.set("a001.sp", 210)
    davinci.tick(600)  # long before a minute back: only a new start reads it
    assert bling_mirror.stock_round(erp, davinci, {"since": davinci.clock})["lidos"] == 0
    assert bling_mirror.stock_round(erp, davinci, {})["lidos"] == 2
    assert mirror_moves(erp, "a001.sp", start) == [(1, 0)]


def test_m298_a_refused_product_stays_for_the_full_round_and_the_others_go(erp):
    davinci, state, start = started(erp)
    with erp.connection() as db:
        data = erp.origin(db, "a001.sp")
        db.execute(
            "UPDATE catalog_origin SET data=? WHERE sku='a001.sp'",
            (json.dumps({**data, "catalog_state": "review"}),),
        )
    davinci.set("a001.cd", 190)
    davinci.set("a001.sp", 219)
    report = bling_mirror.stock_round(erp, davinci, state)
    assert report["estoque"]["changed"] == 1 and report["estoque"]["refused"] == 1
    assert state["since"] == davinci.clock - timedelta(seconds=60)
    assert mirror_moves(erp, "a001.cd", start) == [(-10, 0)]
    assert mirror_moves(erp, "a001.sp", start) == []


def test_m298_a_round_that_fails_tries_the_same_window_again(erp):
    davinci, state, start = started(erp)
    since = state["since"]
    davinci.set("a001.cd", 190)
    davinci.fail = ERPError("source_unavailable", "fora")
    with pytest.raises(ERPError):
        bling_mirror.stock_round(erp, davinci, state)
    assert state["since"] == since
    davinci.fail = None
    assert bling_mirror.stock_round(erp, davinci, state)["estoque"]["changed"] == 1
    assert mirror_moves(erp, "a001.cd", start) == [(-10, 0)]


# ------------------------------------------------- the two rounds: one lock, never an old balance


def test_m298_rounds_in_every_order_one_movement_and_never_an_old_balance(erp):
    davinci, state, start = started(erp, cd=54)
    # 1. The full round read before (54 → 0 read by it), the balance round copies 0 first.
    davinci.set("a001.cd", 0)
    read_before = davinci.stock()
    bling_mirror.stock_round(erp, davinci, state)
    full(erp, read_before, davinci)
    assert mirror_moves(erp, "a001.cd", start) == [(-54, 0)]
    # 2. The full round read 54 (back), then it went to 0 again: the balance round copies 0
    # first, the full round's 54 is older and never undoes it.
    davinci.set("a001.cd", 54)
    read_before = davinci.stock()
    davinci.set("a001.cd", 0)
    bling_mirror.stock_round(erp, davinci, state)
    report = full(erp, read_before, davinci)
    assert report["estoque"]["older"] == 1
    assert balance(erp, "a001.cd") == (0, 0)
    # 3. The balance round read 7 and waited; the full round read 9, newer, and copied it first.
    davinci.set("a001.cd", 7)
    waited = davinci(bling_mirror.changed_sql(state["since"]))
    davinci.set("a001.cd", 9)
    full(erp, davinci.stock(), davinci)
    assert apply_read(erp, waited)["older"] == 1
    assert balance(erp, "a001.cd") == (9, 0)
    # 4. Both read the same: one movement.
    davinci.set("a001.cd", 4)
    same = davinci.stock()
    bling_mirror.stock_round(erp, davinci, state)
    full(erp, same, davinci)
    # 5. The full round read the same balance with a newer moment (another field changed): it
    # moves nothing, and an older read after it is still older.
    davinci.set("a001.cd", 5)
    old = davinci.stock()
    davinci.set("a001.cd", 4)  # back to 4, newer
    full(erp, davinci.stock(), davinci)
    assert apply_read(erp, old)["older"] == 1
    assert mirror_moves(erp, "a001.cd", start) == [(-54, 0), (9, 0), (-5, 0)]
    assert balance(erp, "a001.cd") == (4, 0)


def test_m298_an_updated_at_that_goes_back_is_copied_by_both_rounds(erp):
    """DaVinci's updated_at is when the writing transaction BEGAN: B began later and committed
    first (150), A began before and committed after (100, an older updated_at). A is the balance
    now: the balance round copies it and the full round agrees (before, both skipped it as
    "older" and the ERP stayed at 150 until the product changed again)."""
    davinci, state, start = started(erp)
    davinci.set("a001.cd", 150)  # B
    bling_mirror.stock_round(erp, davinci, state)
    davinci.set("a001.cd", 100, began=5)  # A: began 5 s back, before B
    report = bling_mirror.stock_round(erp, davinci, state)
    assert report["estoque"]["changed"] == 1 and report["estoque"]["older"] == 0
    assert balance(erp, "a001.cd") == (100, 0)
    assert full(erp, davinci.stock(), davinci)["estoque"]["older"] == 0
    assert balance(erp, "a001.cd") == (100, 0)
    assert mirror_moves(erp, "a001.cd", start) == [(-50, 0), (-50, 0)]


def test_m298_the_full_round_is_the_guarantee_again_with_an_updated_at_that_goes_back(erp):
    """Without the balance round (off, or it missed the row), the full round always ends with the
    ERP as DaVinci is now, whatever the updated_at says."""
    davinci, state, start = started(erp)
    davinci.set("a001.cd", 150)
    bling_mirror.stock_round(erp, davinci, state)
    davinci.set("a001.cd", 120, began=30)
    report = full(erp, davinci.stock(), davinci)
    assert report["estoque"]["changed"] == 1 and report["estoque"]["older"] == 0
    assert balance(erp, "a001.cd") == (120, 0)
    for _ in range(2):  # and it stays: nothing goes back and forth
        bling_mirror.stock_round(erp, davinci, state)
        full(erp, davinci.stock(), davinci)
    assert mirror_moves(erp, "a001.cd", start) == [(-50, 0), (-30, 0)]


def test_m298_a_read_before_never_undoes_a_newer_copy_with_an_updated_at_that_goes_back(erp):
    """The order is the reads' own (the moment each began), in both orders of arrival."""
    davinci, state, start = started(erp)
    # 1. The full round read 150; then 120 was committed with an older updated_at and the balance
    # round copied it. The full round's 150 arrives after: it was read before, left alone.
    davinci.set("a001.cd", 150)
    read_before = davinci.stock()
    davinci.set("a001.cd", 120, began=10)
    bling_mirror.stock_round(erp, davinci, state)
    report = full(erp, read_before, davinci)
    assert report["estoque"]["older"] == 1 and balance(erp, "a001.cd") == (120, 0)
    # And from then on, 120 (the row now) is never "older": every round agrees.
    for _ in range(2):
        assert bling_mirror.stock_round(erp, davinci, state)["estoque"]["older"] == 0
        assert full(erp, davinci.stock(), davinci)["estoque"]["older"] == 0
    assert balance(erp, "a001.cd") == (120, 0)
    # 2. The other way: the balance round read 90 and waited; 80 (older updated_at) came and the
    # full round, reading after, copied it first. The balance round's 90 is older.
    davinci.set("a001.cd", 90)
    waited = davinci(bling_mirror.changed_sql(state["since"]))
    davinci.set("a001.cd", 80, began=20)
    full(erp, davinci.stock(), davinci)
    assert apply_read(erp, waited)["older"] == 1
    assert balance(erp, "a001.cd") == (80, 0)
    assert bling_mirror.stock_round(erp, davinci, state)["estoque"]["older"] == 0
    assert mirror_moves(erp, "a001.cd", start) == [(-80, 0), (-40, 0)]
    assert balance(erp, "a001.cd") == (80, 0)


def test_m298_a_full_read_without_its_moment_copies_nothing(erp):
    davinci, _state, start = started(erp)
    davinci.set("a001.cd", 1)
    read = davinci.stock()
    del read["lido_em"]
    assert full(erp, read, davinci)["estoque"] == {"state": "source_unavailable"}
    assert balance(erp, "a001.cd") == (200, 0) and mirror_moves(erp, "a001.cd", start) == []
    # A bare list (as before M-298) still copies, as it always did.
    assert bling_mirror.apply_stock(erp, read["linhas"])["changed"] == 1
    assert balance(erp, "a001.cd") == (1, 0)


def test_m298_both_reads_carry_the_database_s_moment_of_the_read():
    assert "statement_timestamp()" in bling_mirror.STOCK_SQL
    assert "'lido_em', statement_timestamp()" in bling_mirror.changed_sql()
    assert "'lido_em', statement_timestamp()" in bling_mirror.changed_sql(datetime.now(UTC))


def test_m298_the_two_rounds_on_threads_end_at_the_newest_balance(erp, monkeypatch):
    monkeypatch.setattr(bling_mirror, "LOCK_HOLD", 0.0)  # a lock per product: they interleave
    davinci, state, start = started(erp)
    errors = []

    def balance_round():
        try:
            for value in range(150, 190):
                davinci.set("a001.cd", value)
                davinci.set("a001.sp", 400 - value)
                bling_mirror.stock_round(erp, davinci, state)
        except Exception as error:  # noqa: BLE001 - shown below
            errors.append(error)

    def full_round():
        try:
            for _ in range(15):
                full(erp, davinci.stock(), davinci)
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=balance_round), threading.Thread(target=full_round)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not errors
    bling_mirror.stock_round(erp, davinci, state)
    assert balance(erp, "a001.cd") == (189, 0) and balance(erp, "a001.sp") == (211, 0)
    # Each change at most once and never back to an older balance: after the first copy, a001.cd
    # only goes up and a001.sp only down, as in DaVinci.
    cd, sp = mirror_moves(erp, "a001.cd", start), mirror_moves(erp, "a001.sp", start)
    assert sum(p for p, _ in cd) == -11 and len(cd) <= 40
    assert all(p > 0 for p, _ in cd[1:]) and all(p < 0 for p, _ in sp[1:])


def test_m298_a_long_copy_lets_the_other_round_in_and_holds_at_most_lock_hold(erp, monkeypatch):
    lots(erp)
    holds = []
    original = bling_mirror.stock_lock

    def counted(the_erp, wait=bling_mirror.LOCK_WAIT):
        holds.append(time.monotonic())
        return original(the_erp, wait)

    monkeypatch.setattr(bling_mirror, "stock_lock", counted)
    monkeypatch.setattr(bling_mirror, "LOCK_HOLD", 0.0)
    rows = [
        {"id": "201", "available": "10", "reserved": "0", "updated_at": "2026-12-02 10:00:00+00"},
        {"id": "202", "available": "20", "reserved": "0", "updated_at": "2026-12-02 10:00:00+00"},
    ]
    assert bling_mirror.apply_stock(erp, rows)["changed"] == 2
    assert len(holds) == 2  # one product per hold, the gap between them for the other round


def test_m298_the_lock_is_one_at_a_time_and_goes_when_its_process_dies(erp, tmp_path):
    ready = tmp_path / "pronto"
    holder = subprocess.Popen(  # noqa: S603 - this interpreter, a fixed script
        [
            sys.executable,
            "-c",
            "import fcntl,sys,time,pathlib\n"
            "h=open(sys.argv[1],'a+b'); fcntl.flock(h, fcntl.LOCK_EX)\n"
            "pathlib.Path(sys.argv[2]).write_text('1'); time.sleep(60)",
            str(bling_mirror._lock_path(erp)),
            str(ready),
        ]
    )
    try:
        for _ in range(200):
            if ready.exists():
                break
            time.sleep(0.02)
        with pytest.raises(ERPError) as busy, bling_mirror.stock_lock(erp, wait=0.2):
            pass
        assert busy.value.code == "stock_lock_busy"
    finally:
        holder.kill()
        holder.wait(10)
    with bling_mirror.stock_lock(erp, wait=2):
        pass


# --------------------------------------------------- the links: S, E and T within the round


def test_m298_s_e_and_t_link_in_the_round_and_an_ok_after_the_balance_links_next(erp):
    davinci, state, start = started(erp)
    at = just_now(5)
    # The exit S7 (2) was posted; DaVinci marks it "ok" only after the balance came.
    davinci.set("a001.cd", 198)
    report = bling_mirror.stock_round(erp, davinci, state)
    assert report["manuais"] == {"links": 0}
    davinci.manuals = [manual("saida", 7, 2, at, note="avaria")]
    assert bling_mirror.stock_round(erp, davinci, state)["manuais"] == {"links": 1}
    # An entry E3 (10) and a transfer T12 (5, cd --> sp), each in its own round.
    davinci.manuals.append(manual("entrada", 3, 10, just_now(2)))
    davinci.set("a001.sp", 219)
    assert bling_mirror.stock_round(erp, davinci, state)["manuais"] == {"links": 1}
    davinci.transfers = [transfer(12, 5, exit_at=just_now(1), entry_at=just_now(1))]
    davinci.set("a001.cd", 193)
    davinci.set("a001.sp", 224)
    assert bling_mirror.stock_round(erp, davinci, state)["transferencias"] == {"links": 2}
    assert linked(erp, "a001.cd", start) == [
        (-2, [("S7", 2, "saida")]),
        (-5, [("T12", 5, "transferencia")]),
    ]
    assert linked(erp, "a001.sp", start) == [
        (10, [("E3", 10, "entrada")]),
        (5, [("T12", 5, "transferencia")]),
    ]
    # Read again, nothing links twice and nothing is written.
    watch = Watch(erp)
    before = watch.version()
    report = bling_mirror.stock_round(erp, davinci, state)
    assert report["manuais"] == {"links": 0} and report["transferencias"] == {"links": 0}
    assert watch.version() == before


def test_m298_a_sale_before_the_try_is_never_the_exit_by_hand_and_the_sales_stay_full(erp):
    """The balance round opens the window at the try: a sale of the same size just before it
    is not the exit by hand (the full round's 2 minutes before would take it)."""
    davinci, state, start = started(erp)
    davinci.set("a001.cd", 199)  # a sale of 1 leaves
    bling_mirror.stock_round(erp, davinci, state)
    sale_left = datetime.now(UTC)
    time.sleep(0.01)
    tried = datetime.now(UTC)
    time.sleep(0.01)
    davinci.set("a001.cd", 198)  # the exit by hand, 1
    s8 = manual("saida", 8, 1, datetime.now(UTC) + timedelta(seconds=1), tried=tried)
    davinci.manuals = [s8]
    assert bling_mirror.stock_round(erp, davinci, state)["manuais"] == {"links": 1}
    assert linked(erp, "a001.cd", start) == [(-1, []), (-1, [("S8", 1, "saida")])]
    # The sale's link stays with the full round (as before) and takes the first exit.
    davinci.shipped = [ship("330900", sale_left - timedelta(seconds=1), sku="a001.cd")]
    report = full(erp, davinci.stock(), davinci)
    assert report["pedidos"]["pairs"] == 1 and report["estoque"]["changed"] == 0
    assert linked(erp, "a001.cd", start) == [
        (-1, [("330900", 1, "envio")]),
        (-1, [("S8", 1, "saida")]),
    ]
    # A sale after it: the exit by hand keeps its own movement, the sale gets the next one.
    later = datetime.now(UTC)
    davinci.set("a001.cd", 197)
    bling_mirror.stock_round(erp, davinci, state)
    davinci.shipped.append(ship("331000", later, sku="a001.cd"))
    assert full(erp, davinci.stock(), davinci)["pedidos"]["pairs"] == 1
    assert linked(erp, "a001.cd", start)[1:] == [
        (-1, [("S8", 1, "saida")]),
        (-1, [("331000", 1, "envio")]),
    ]


def test_m298_the_balance_round_leaves_a_closed_window_to_the_full_round(erp, monkeypatch):
    """A side whose window closed can get no movement any more (new ones are written now): the
    balance round does not read the movements for it every two seconds; the full round does as
    before."""
    from contextlib import contextmanager

    davinci, state, _ = started(erp)
    old = just_now(60 * 40)
    davinci.manuals = [manual("saida", 9, 3, old, tried=old - timedelta(seconds=2))]
    davinci.transfers = [transfer(20, 4, exit_at=old, entry_at=old)]
    statements = []
    original = erp.connection

    @contextmanager
    def traced():
        with original() as db:
            db.set_trace_callback(statements.append)
            yield db

    monkeypatch.setattr(erp, "connection", traced)
    report = bling_mirror.stock_round(erp, davinci, state)
    assert report["manuais"] == {"links": 0} and report["transferencias"] == {"links": 0}
    assert not any("FROM movements m WHERE" in s for s in statements)
    full(erp, davinci.stock(), davinci)
    assert sum("FROM movements m WHERE" in s for s in statements) >= 2


def test_m298_after_try_is_only_the_balance_round(erp):
    at = just_now()
    row = manual("saida", 7, 2, at, tried=at - timedelta(seconds=30))
    (strict,) = bling_mirror._manual_sides([row], datetime.now(UTC), after_try=True)
    (wide,) = bling_mirror._manual_sides([row], datetime.now(UTC))
    assert strict["first"] == at - timedelta(seconds=30)
    assert wide["first"] == at - timedelta(seconds=30) - bling_mirror.EARLY


# ------------------------------------------------------------ errors never stop the robot


def test_m298_the_loop_goes_on_with_davinci_out_and_notes_one_line_a_minute(
    erp, caplog, monkeypatch
):
    monkeypatch.setattr(service_loop, "STOCK_FAIL_WAIT", 0.0)
    davinci, _state, _ = started(erp)
    davinci.fail = ERPError("source_unavailable", "fora")
    caplog.set_level("WARNING", logger="erp.service")
    service_loop.stock_loop(None, 0, reader=davinci, erp=erp, rounds=4)
    notes = [r for r in caplog.records if "rodada de saldo" in r.getMessage()]
    assert len(notes) == 1 and "ERPError" in notes[0].getMessage()
    with bling_mirror.stock_lock(erp, wait=0):  # nobody kept the lock
        pass
    davinci.fail = None
    davinci.set("a001.cd", 150)
    state = service_loop.stock_loop(None, 0, reader=davinci, erp=erp, rounds=1)
    assert state["since"] and balance(erp, "a001.cd") == (150, 0)


class Waits:
    """The loop's stop: never set, it only notes how long each pause asked for."""

    def __init__(self):
        self.asked = []

    def is_set(self):
        return False

    def wait(self, seconds):
        self.asked.append(seconds)


def test_m298_after_a_failure_the_loop_waits_longer_each_time_and_back_to_2s_once_it_reads(erp):
    """A slow or absent DaVinci is not asked again at once: 5, 10, 20, then 30 s at most; the
    first round that reads goes back to every 2 s. A product refused is no failure."""
    davinci, _state, _ = started(erp)
    calls = []

    def reader(sql):
        calls.append(sql)
        if sql.startswith(bling_mirror.CHANGED_MARK) and len(calls) <= 5:
            raise ERPError("source_unavailable", "lento")
        return davinci(sql)

    waits = Waits()
    service_loop.stock_loop(None, 2, reader=reader, erp=erp, stop=waits, rounds=7)
    assert waits.asked[:5] == [5.0, 10.0, 20.0, 30.0, 30.0]
    assert all(0 < w <= 2 for w in waits.asked[5:])
    # A step that failed (the hand-made ones not read) counts; a product refused does not.
    assert service_loop._failures({"manuais": {"state": "source_unavailable"}})
    with erp.connection() as db:
        data = erp.origin(db, "a001.sp")
        db.execute(
            "UPDATE catalog_origin SET data=? WHERE sku='a001.sp'",
            (json.dumps({**data, "catalog_state": "review"}),),
        )
    davinci.set("a001.sp", 1)
    waits = Waits()
    service_loop.stock_loop(None, 2, reader=davinci, erp=erp, stop=waits, rounds=2)
    assert all(0 < w <= 2 for w in waits.asked)


def test_m298_the_balance_round_is_born_off_until_the_owner_turns_it_on(monkeypatch):
    """Two of the checks of "Antes de ligar" did not pass: the worker starts without it unless
    --stock-every says otherwise (the pace asked for is 2 s)."""
    monkeypatch.setenv("ERP_READ_TRANSPORT", "local")
    monkeypatch.setattr(service_loop, "stock_loop", lambda *a, **k: None)
    off = service_loop.arguments(["--database", "x.sqlite3"])
    assert (
        off.stock_every == 0 and service_loop.start_stock_loop("x.sqlite3", off.stock_every) is None
    )
    on = service_loop.arguments(["--database", "x.sqlite3", "--stock-every", "2"])
    assert on.stock_every == service_loop.STOCK_EVERY == 2
    thread = service_loop.start_stock_loop("x.sqlite3", on.stock_every)
    thread.join(5)
    assert thread is not None and on.every == 300


def test_m298_a_slow_erp_base_lets_the_lock_go_and_the_next_round_copies(tmp_path, monkeypatch):
    monkeypatch.setattr(service_loop, "STOCK_TIMEOUT", 0.2)
    erp = service_loop.QuickERP(tmp_path / "erp.sqlite3")
    erp.command("seed", "demo.seed", {})
    davinci, state, start = started(erp)
    davinci.set("a001.cd", 150)
    blocker = sqlite3.connect(erp.database, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")  # another writer holds the base
    began = time.monotonic()
    with pytest.raises(sqlite3.OperationalError):
        bling_mirror.stock_round(erp, davinci, state)
    assert time.monotonic() - began < 2
    with bling_mirror.stock_lock(erp, wait=0):
        pass
    blocker.rollback()
    bling_mirror.stock_round(erp, davinci, state)
    assert mirror_moves(erp, "a001.cd", start) == [(-50, 0)]


def test_m298_a_slow_davinci_answers_in_three_seconds_and_reconnects(monkeypatch):
    import asyncio

    reader = bling_mirror.OwnReader(timeout=0.1)
    resets = []

    async def slow(_sql):
        await asyncio.sleep(5)

    monkeypatch.setattr(reader, "_read", slow)
    monkeypatch.setattr(reader, "reset", lambda: resets.append(1))
    began = time.monotonic()
    with pytest.raises(ERPError) as failed:
        reader("SELECT 1")
    assert failed.value.code == "source_unavailable"
    assert time.monotonic() - began < 1 and resets == [1]


def test_m298_a_slow_store_does_not_hold_the_balance(erp, monkeypatch):
    """The full round reads a store for a long time with neither the lock nor a write open: the
    balance round copies meanwhile."""
    from app.erp_local import native_orders

    monkeypatch.setattr(native_orders, "import_read", lambda _erp, read: {"observations_added": 0})
    davinci, state, _ = started(erp)
    with erp.connection() as db:
        db.execute(
            "INSERT INTO store_policies VALUES ('ml','lenta','identity_review','{}',?)",
            (erp.now(),),
        )
        db.execute(
            "INSERT INTO ingest_accounts(channel,store,enabled,authority,failures,updated_at) "
            "VALUES ('ml','lenta',1,'bling',0,?)",
            (erp.now(),),
        )
    stop, seen = threading.Event(), []
    thread = threading.Thread(
        target=service_loop.stock_loop,
        args=(None, 0.05),
        kwargs={"reader": davinci, "erp": erp, "stop": stop},
    )

    def provider_for(_platform):
        def read(*, channel, store, date_from, date_to):
            davinci.set("a001.cd", 146)
            began = time.monotonic()
            while time.monotonic() - began < 10 and balance(erp, "a001.cd")[0] != 146:
                time.sleep(0.02)
            seen.append(time.monotonic() - began)
            return {
                "accounts": [
                    {"integration_id": store, "state": "read_ok", "orders": [], "has_more": False}
                ]
            }

        return read

    thread.start()
    try:
        service_loop.once(erp, provider_for=provider_for)
    finally:
        stop.set()
        thread.join(10)
    assert seen and seen[0] < 2 and balance(erp, "a001.cd") == (146, 0)


def test_m298_the_thread_starts_only_where_the_full_round_copies_and_above_zero(monkeypatch):
    started_with = []
    monkeypatch.setattr(service_loop, "stock_loop", lambda *a, **k: started_with.append(a))
    monkeypatch.delenv("ERP_READ_TRANSPORT", raising=False)
    assert service_loop.start_stock_loop("x.sqlite3", 2) is None
    monkeypatch.setenv("ERP_READ_TRANSPORT", "local")
    assert service_loop.start_stock_loop("x.sqlite3", 0) is None
    thread = service_loop.start_stock_loop("x.sqlite3", 2)
    thread.join(5)
    assert started_with == [("x.sqlite3", 2)] and thread.daemon
    assert service_loop.STOCK_EVERY == 2


# ------------------------------------------------------------------- GET /stock-changes


@pytest.fixture
def app_erp(tmp_path):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    return TestClient(app, base_url="http://localhost"), erp


def changes(client, desde=None):
    url = "/api/erp-local/stock-changes" + ("" if desde is None else f"?desde={desde}")
    reply = client.get(url)
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_m298_route_the_mark_then_only_what_changed_after_it(app_erp):
    client, erp = app_erp
    davinci, state, _ = started(erp)
    first = changes(client)
    assert set(first) == {"marca", "itens"} and first["itens"] == []
    # A full round with nothing new: nothing.
    full(erp, davinci.stock(), davinci)
    assert changes(client, first["marca"]) == {"marca": first["marca"], "itens": []}
    davinci.set("a001.cd", 146)
    bling_mirror.stock_round(erp, davinci, state)
    second = changes(client, first["marca"])
    assert second["marca"] > first["marca"]
    assert [i["sku"] for i in second["itens"]] == ["a001.cd"]
    item = second["itens"][0]
    assert item["bling"]["available"] == "146" and item["bling"]["reserved"] == "0"
    geral = next(b for b in item["balances"] if b["depot"] == "geral")
    assert Decimal(geral["physical"]) == Decimal(geral["available"]) == 146
    assert changes(client, second["marca"])["itens"] == []
    # The same balance copied again (another full round) is not news.
    full(erp, davinci.stock(), davinci)
    assert changes(client, second["marca"])["itens"] == []


def test_m298_route_items_are_the_state_s_balances_and_the_stock_route_s_copy(app_erp):
    client, erp = app_erp
    link(erp, "demo.aparelho", "100")
    davinci = Davinci()
    davinci.set("100", 7, 2)
    mark = changes(client)["marca"]
    bling_mirror.stock_round(erp, davinci, {})
    got = {i["sku"]: i for i in changes(client, mark)["itens"]}
    assert set(got) == {"demo.aparelho", "demo.kit"}  # the kit with the part that moved
    state = {p["sku"]: p for p in client.get("/api/erp-local/state").json()["products"]}
    movements = client.get("/api/erp-local/stock-movements?sku=demo.aparelho").json()
    for sku in got:
        assert got[sku]["balances"] == state[sku]["balances"]
    assert got["demo.aparelho"]["bling"] == movements["bling"]
    assert got["demo.kit"]["bling"] is None


def test_m298_route_links_s_e_t_are_news_and_written_again_are_not(app_erp):
    client, erp = app_erp
    davinci, state, _ = started(erp)
    davinci.set("a001.cd", 198)
    bling_mirror.stock_round(erp, davinci, state)
    mark = changes(client)["marca"]
    davinci.manuals = [manual("saida", 7, 2, just_now(5))]
    bling_mirror.stock_round(erp, davinci, state)  # only the link, no balance
    after = changes(client, mark)
    assert [i["sku"] for i in after["itens"]] == ["a001.cd"]
    with erp.connection() as db:
        movement, number = db.execute(
            "SELECT movement_id,number FROM movement_orders WHERE number='S7'"
        ).fetchone()
        db.execute(
            "INSERT INTO movement_orders(movement_id,number,quantity,source) VALUES "
            "(?,?,'2','saida') ON CONFLICT(movement_id,number) DO NOTHING",
            (movement, number),
        )
        db.execute(
            "INSERT INTO movement_orders(movement_id,number,quantity,source) VALUES "
            "(?,'330100','1','envio')",
            (movement,),
        )
    assert changes(client, after["marca"]) == {"marca": after["marca"], "itens": []}


def test_m298_route_a_mark_ahead_unknown_or_old_asks_for_the_whole_page(app_erp):
    client, erp = app_erp
    davinci, state, _ = started(erp)
    mark = changes(client)["marca"]
    for wrong in (mark + 1, "abc", "-3", "1.5", "１２"):
        assert changes(client, wrong) == {"recarregar": True}
    davinci.set("a001.cd", 150)
    bling_mirror.stock_round(erp, davinci, state)
    # The log older than two days goes, and the marks from before it with it.
    assert bling_mirror.prune_changes(erp, now=datetime.now(UTC) + timedelta(days=3)) > 0
    assert changes(client, mark) == {"recarregar": True}
    assert changes(client, changes(client)["marca"])["itens"] == []


def test_m298_route_more_than_500_products_since_the_mark_asks_for_the_whole_page(app_erp):
    client, erp = app_erp
    mark = changes(client)["marca"]
    with erp.connection() as db:
        db.execute("BEGIN")
        for n in range(501):
            sku = f"p{n:03}.cd"
            db.execute("INSERT INTO products VALUES (?,?,'simple','[]')", (sku, sku))
            db.execute(
                "INSERT INTO movements(operation_key,sku,depot,physical_delta,reserved_delta,"
                "reason,created_at) VALUES (NULL,?,'geral','1','0',?,?)",
                (sku, bling_mirror.REASON, erp.now()),
            )
        db.commit()
    assert changes(client, mark) == {"recarregar": True}
    with erp.connection() as db:
        db.execute("DELETE FROM stock_changes WHERE sku='p500.cd'")
    began = time.monotonic()
    got = changes(client, mark)
    assert time.monotonic() - began < 0.2
    assert len(got["itens"]) == 500


def test_m298_route_answers_within_200_ms_with_kits(app_erp):
    client, erp = app_erp
    with erp.connection() as db:
        db.execute("BEGIN")
        for n in range(300):
            parts = [{"sku": "demo.aparelho", "quantity": "1"}, {"sku": f"f{n}", "quantity": "2"}]
            db.execute("INSERT INTO products VALUES (?,?,'simple','[]')", (f"f{n}", f"f{n}"))
            db.execute(
                "INSERT INTO products VALUES (?,?,'kit',?)", (f"k{n}", f"k{n}", json.dumps(parts))
            )
        db.commit()
    mark = changes(client)["marca"]
    erp.command(
        "mexe",
        "stock.post",
        {"sku": "demo.aparelho", "depot": "geral", "type": "E", "quantity": "1", "reason": "t"},
    )
    began = time.monotonic()
    got = changes(client, mark)
    assert time.monotonic() - began < 0.2
    assert len(got["itens"]) == 302  # the part, demo.kit and the 300 kits


def test_m298_route_has_the_stock_route_s_access_and_fails_with_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv(access.ADMINS_ENV, "dono@x.com")
    app = create_app(tmp_path / "erp.sqlite3")
    client = TestClient(app, base_url="http://localhost")
    for path in ("/api/erp-local/stock-changes", "/api/erp-local/stock-movements?sku=x"):
        assert client.get(path, headers={"x-erp-actor": "fora@x.com"}).status_code == 403
    me = {"x-erp-actor": "dono@x.com"}
    mark = client.get("/api/erp-local/stock-changes", headers=me).json()["marca"]
    with app.state.erp.connection() as db:
        db.execute("DROP TABLE stock_changes_floor")
    reply = client.get(f"/api/erp-local/stock-changes?desde={mark}", headers=me)
    assert reply.status_code == 503 and "itens" not in reply.json()
    assert reply.json()["code"] == "stock_changes_unavailable"


def test_m298_the_mark_follows_the_erp_s_writing_order_not_updated_at(app_erp):
    client, erp = app_erp
    davinci, _state, _ = started(erp)
    mark = changes(client)["marca"]
    davinci.tick(60)
    davinci.set("a001.sp", 300)  # the newer moment ...
    newer = davinci.stock()["linhas"]
    davinci.set("a001.cd", 100, began=30)  # ... the older one
    bling_mirror.apply_stock(erp, [r for r in newer if r["id"] == "202"])
    middle = changes(client, mark)
    bling_mirror.apply_stock(erp, [davinci.rows["201"]])
    assert [i["sku"] for i in middle["itens"]] == ["a001.sp"]
    assert [i["sku"] for i in changes(client, middle["marca"])["itens"]] == ["a001.cd"]
