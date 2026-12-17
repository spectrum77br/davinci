"""Server rounds with fake transports: nothing leaves this process."""

import json
import subprocess
import sys

import pytest

from app.erp_local import native_ingest, service_loop


class Done:
    def __init__(self, out=b"{}", code=0):
        self.stdout, self.returncode = out, code


def test_on_the_server_the_script_runs_here_without_ssh(monkeypatch):
    calls = []
    monkeypatch.setenv("ERP_READ_TRANSPORT", "local")
    monkeypatch.setattr(
        subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)) or Done(b'{"a":1}')
    )
    assert native_ingest.run_on_host(b"print(1)", {"x": 1}) == {"a": 1}
    assert calls[0][0][:2] == [sys.executable, "-"] and calls[0][1]["input"] == b"print(1)"


def test_elsewhere_it_goes_through_ssh_and_refuses_odd_aliases(monkeypatch):
    calls = []
    monkeypatch.delenv("ERP_READ_TRANSPORT", raising=False)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: calls.append(cmd) or Done())
    native_ingest.run_on_host(b"", {}, alias="davinci-prod")
    assert calls[0][0] == "/usr/bin/ssh" and "docker exec" in calls[0][-1]
    with pytest.raises(Exception, match="Alias"):
        native_ingest.run_on_host(b"", {}, alias="x;rm")


def test_failed_read_raises(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: Done(b"", 1))
    with pytest.raises(OSError):
        native_ingest.run_on_host(b"", {})


def test_one_round_serves_enabled_accounts_and_isolates_failures(erp, monkeypatch):
    from app.erp_local import native_orders

    monkeypatch.setattr(native_orders, "import_read", lambda _erp, read: {"observations_added": 0})
    with erp.connection() as db:
        for channel, store, enabled in [("ml", "ok", 1), ("shopee", "falha", 1), ("ml", "off", 0)]:
            db.execute(
                "INSERT INTO store_policies VALUES (?,?,'identity_review','{}',?)",
                (channel, store, erp.now()),
            )
            db.execute(
                "INSERT INTO ingest_accounts(channel,store,enabled,authority,failures,updated_at) "
                "VALUES (?,?,?,'bling',0,?)",
                (channel, store, enabled, erp.now()),
            )

    def provider_for(_platform):
        def read(*, channel, store, date_from, date_to):
            if store == "falha":
                raise OSError("fora do ar")
            account = {"integration_id": store, "state": "read_ok", "orders": [], "has_more": False}
            return {"accounts": [account]}

        return read

    report = service_loop.once(erp, provider_for=provider_for)
    assert set(report) == {"ml:ok", "shopee:falha"}
    assert report["ml:ok"]["reception"]["state"] == "complete"
    assert report["shopee:falha"]["reception"]["state"] != "complete"
    json.dumps(report)


def test_archived_stores_are_skipped_and_light_rounds_read_only_fast_channels(erp, monkeypatch):
    from app.erp_local import native_orders

    monkeypatch.setattr(native_orders, "import_read", lambda _erp, read: {"observations_added": 0})
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL,"
            " search TEXT NOT NULL, PRIMARY KEY(kind,id))"
        )
        for store, data in [
            ("banida", {"id": "banida", "status": "active", "archived_at": "2026-11-09T21:41:52"}),
            ("ativa", {"id": "ativa", "status": "active", "archived_at": None}),
        ]:
            db.execute(
                "INSERT INTO reference_rows VALUES ('integrations',?,?,'')",
                (store, json.dumps(data)),
            )
        for channel, store in [("ml", "banida"), ("ml", "ativa"), ("amazon", "lenta")]:
            db.execute(
                "INSERT INTO store_policies VALUES (?,?,'identity_review','{}',?)",
                (channel, store, erp.now()),
            )
            db.execute(
                "INSERT INTO ingest_accounts(channel,store,enabled,authority,failures,updated_at) "
                "VALUES (?,?,1,'bling',0,?)",
                (channel, store, erp.now()),
            )
    asked = []

    def provider_for(_platform):
        def read(*, channel, store, date_from, date_to):
            asked.append(store)
            account = {"integration_id": store, "state": "read_ok", "orders": [], "has_more": False}
            return {"accounts": [account]}

        return read

    light = service_loop.once(erp, provider_for=provider_for, channels=service_loop.FAST_CHANNELS)
    assert light["ml:banida"] == {"state": "archived"} and "amazon:lenta" not in light
    assert set(asked) == {"ativa"}
    full = service_loop.once(erp, provider_for=provider_for)
    assert full["amazon:lenta"]["reception"]["state"] == "complete"


def test_local_reads_run_at_lower_priority(monkeypatch):
    calls = []
    monkeypatch.setenv("ERP_READ_TRANSPORT", "local")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: calls.append(kw) or Done(b"{}"))
    native_ingest.run_on_host(b"", {})
    assert callable(calls[0]["preexec_fn"])


def test_daily_check_writes_counts_and_never_raises(erp, tmp_path, monkeypatch):
    from app.erp_local import parallel_check

    monkeypatch.setattr(
        parallel_check,
        "local_sales",
        lambda _db, *_robot, **_at: {
            "A": {
                "channel": "ml",
                "items": {},
                "total": "1",
                "document": "",
                "name": "",
                "postal_code": "",
            }
        },
    )
    monkeypatch.setattr(native_ingest, "run_on_host", lambda *a, **k: {})
    out = tmp_path / "conferencia.json"
    service_loop.daily_check(erp, out)
    assert json.loads(out.read_text())["ml"]["fora_do_bling"] == 1

    def broken(*a, **k):
        raise OSError("fora do ar")

    monkeypatch.setattr(native_ingest, "run_on_host", broken)
    service_loop.daily_check(erp, tmp_path / "outra.json")
    assert not (tmp_path / "outra.json").exists()


def own_account(erp):
    with erp.connection() as db:
        columns = [r[1] for r in db.execute("PRAGMA table_info(ingest_accounts)")]
        values = {"channel": "ml", "store": "c", "enabled": 1, "authority": "own", "failures": 0}
        db.execute(
            f"INSERT INTO ingest_accounts({','.join(columns)}) "  # noqa: S608
            f"VALUES ({','.join('?' * len(columns))})",
            [values.get(c, "2026-12-17") for c in columns],
        )


def test_m1007_with_a_store_owned_by_the_erp_the_daily_checks_stop_on_their_own(
    erp, tmp_path, monkeypatch
):
    from app.erp_local import parallel_check, stock_check

    asked = []
    monkeypatch.setattr(
        parallel_check, "local_sales", lambda *a, **k: asked.append("vendas") or {}
    )
    monkeypatch.setattr(native_ingest, "run_on_host", lambda *a, **k: asked.append("bling") or {})
    monkeypatch.setattr(stock_check, "outside_reader", lambda: None)
    monkeypatch.setattr(stock_check, "report", lambda *a, **k: asked.append("estoque") or {})
    # Before the switch both run as always.
    service_loop.daily_check(erp, tmp_path / "antes.json")
    service_loop.stock_daily(erp, tmp_path / "antes-estoque.json")
    assert (tmp_path / "antes.json").exists() and (tmp_path / "antes-estoque.json").exists()
    assert asked == ["vendas", "estoque"]
    own_account(erp)
    asked.clear()
    service_loop.daily_check(erp, tmp_path / "conferencia.json")
    service_loop.stock_daily(erp, tmp_path / "conferencia-estoque.json")
    assert asked == []
    assert not (tmp_path / "conferencia.json").exists()
    assert not (tmp_path / "conferencia-estoque.json").exists()


def test_m1007_a_broken_base_never_stops_the_loop(erp, tmp_path, monkeypatch):
    import sqlite3

    from app.erp_local import bling_mirror

    def broken(_db):
        raise sqlite3.OperationalError("no such table")

    monkeypatch.setattr(bling_mirror, "switched", broken)
    monkeypatch.setattr(bling_mirror, "stock_stopped", broken)
    service_loop.daily_check(erp, tmp_path / "x.json")
    service_loop.stock_daily(erp, tmp_path / "y.json")
    assert not (tmp_path / "x.json").exists() and not (tmp_path / "y.json").exists()


def test_an_account_stopped_for_its_token_reads_again_once_davinci_renews_it(erp):
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL,"
            " search TEXT NOT NULL, PRIMARY KEY(kind,id))"
        )
        integrations = {
            "vita": {"status": "active", "updated_at": "2026-11-11T12:00:27+00:00"},
            "velha": {"status": "active", "updated_at": "2026-11-08T12:00:00+00:00"},
            "banida": {
                "status": "active",
                "archived_at": "2026-11-09T21:41:52",
                "updated_at": "2026-11-11T12:00:00+00:00",
            },
            "pessoa": {"status": "active", "updated_at": "2026-11-11T12:00:00+00:00"},
        }
        for store, data in integrations.items():
            db.execute(
                "INSERT INTO reference_rows VALUES ('integrations',?,?,'')",
                (store, json.dumps({"id": store, **data})),
            )
        for store, state, failures in [
            ("vita", "auth_denied", 1),
            ("velha", "auth_denied", 1),
            ("banida", "auth_denied", 1),
            ("pessoa", None, 0),
        ]:
            db.execute(
                "INSERT INTO ingest_accounts(channel,store,enabled,authority,failures,last_state,"
                "updated_at) VALUES ('shopee',?,0,'bling',?,?,'2026-11-09T19:52:14+00:00')",
                (store, failures, state),
            )
    assert service_loop.revive_renewed(erp) == ["shopee:vita"]
    with erp.connection() as db:
        row = db.execute(
            "SELECT enabled,failures,next_attempt_at FROM ingest_accounts WHERE store='vita'"
        ).fetchone()
    assert tuple(row) == (1, 0, None)
    # Already revived: the same DaVinci credentials do not turn it on twice.
    assert service_loop.revive_renewed(erp) == []


def test_a_token_renewed_seconds_before_the_refusal_turns_the_account_on_again(erp):
    """Shopee Mega, 01/12/2026: DaVinci renewed the token at 09:00:19 and the round, which had
    taken the old one at its start, was refused at 09:00:58. The account stayed off until the
    next renewal, four hours later."""
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL,"
            " search TEXT NOT NULL, PRIMARY KEY(kind,id))"
        )
        for store, renewed in (("mega", "12:00:19"), ("antiga", "11:40:00")):
            data = {"id": store, "status": "active", "updated_at": f"2026-12-01T{renewed}+00:00"}
            db.execute(
                "INSERT INTO reference_rows VALUES ('integrations',?,?,'')",
                (store, json.dumps(data)),
            )
            db.execute(
                "INSERT INTO ingest_accounts(channel,store,enabled,authority,failures,last_state,"
                "updated_at) VALUES ('shopee',?,0,'bling',1,'auth_denied',"
                "'2026-12-01T12:00:58+00:00')",
                (store,),
            )
    # Renewed 39 s before the refusal: on again. Renewed 21 min before: that token was already
    # the new one when it was refused, so the renewal explains nothing.
    assert service_loop.revive_renewed(erp) == ["shopee:mega"]
    # Refused again with the same token (it really has no access): it stays off, no loop.
    with erp.connection() as db:
        db.execute(
            "UPDATE ingest_accounts SET enabled=0,failures=1,last_state='auth_denied',"
            "updated_at='2026-12-01T12:11:00+00:00' WHERE store='mega'"
        )
    assert service_loop.revive_renewed(erp) == []


def test_a_store_in_review_is_linked_once_davinci_names_its_bling_store(erp):
    base = {
        "status": "active",
        "archived_at": None,
        "bling_loja_id": None,
        "credentials_present": True,
        "token_expires_at": None,
        "last_test_at": None,
        "last_test_ok": None,
    }
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL,"
            " search TEXT NOT NULL, PRIMARY KEY(kind,id))"
        )
        # 26/11/2026: Shopee Lucas MEI (Bling's settings for 206064401 are on file) and Atlas ML
        # (its Bling store 206365164 came after the settings were read).
        for store, platform, name in (("lucas", "shopee", "Lucas MEI"), ("atlas", "ml", "atlas")):
            db.execute(
                "INSERT INTO reference_rows VALUES ('integrations',?,?,'')",
                (store, json.dumps({"id": store, "platform": platform, "name": name, **base})),
            )
    assert sorted(service_loop.adopt_new_stores(erp)) == ["ml:atlas", "shopee:Lucas MEI"]
    assert service_loop.link_reviewed_stores(erp) == []  # DaVinci names no Bling store yet
    with erp.connection() as db:
        for store, bling in (("lucas", "206064401"), ("atlas", "206365164")):
            row = {"id": "s-" + store, "integration_id": store, "bling_store_id": bling}
            db.execute(
                "INSERT INTO reference_rows VALUES ('stores',?,?,'')", (row["id"], json.dumps(row))
            )
    assert service_loop.link_reviewed_stores(erp) == ["shopee:Lucas MEI"]
    with erp.connection() as db:
        status = dict(
            db.execute(
                "SELECT store,status FROM store_policies WHERE store IN ('lucas','atlas')"
            ).fetchall()
        )
        data = json.loads(
            db.execute("SELECT data FROM store_policies WHERE store='lucas'").fetchone()[0]
        )
    assert status == {"lucas": "shadow", "atlas": "identity_review"}
    assert data["candidate_bling_ids"] == ["206064401"] and data["name"] == "Lucas MEI"
    assert service_loop.link_reviewed_stores(erp) == []


def test_a_store_davinci_connects_later_starts_being_read(erp):
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL,"
            " search TEXT NOT NULL, PRIMARY KEY(kind,id))"
        )
        stores = {
            "atlas": {"platform": "ml", "status": "active", "credentials_present": True},
            "banida": {
                "platform": "ml",
                "status": "active",
                "archived_at": "2026-11-09",
                "credentials_present": True,
            },
            "sem-chave": {"platform": "shopee", "status": "active", "credentials_present": False},
            "temu": {"platform": "temu", "status": "active", "credentials_present": True},
            "geral": {"platform": "bling", "status": "active", "credentials_present": True},
        }
        for store, data in stores.items():
            db.execute(
                "INSERT INTO reference_rows VALUES ('integrations',?,?,'')",
                (store, json.dumps({"id": store, "name": store.title(), **data})),
            )
    assert service_loop.adopt_new_stores(erp) == ["ml:Atlas"]
    with erp.connection() as db:
        row = db.execute(
            "SELECT enabled,authority FROM ingest_accounts WHERE channel='ml' AND store='atlas'"
        ).fetchone()
        policy = db.execute(
            "SELECT status FROM store_policies WHERE channel='ml' AND store='atlas'"
        ).fetchone()
    assert tuple(row) == (1, "bling") and policy[0] == "identity_review"
    assert service_loop.adopt_new_stores(erp) == []


# ------------------------------------------------------------------- M-540: the reservation round


class _Waits:
    """The loop's stop: never set, it only notes how long each pause asked for."""

    def __init__(self):
        self.asked = []

    def is_set(self):
        return False

    def wait(self, seconds):
        self.asked.append(seconds)


def test_m540_the_reservation_thread_starts_only_where_davinci_is_read_and_above_zero(monkeypatch):
    started_with = []
    monkeypatch.setattr(service_loop, "reserva_loop", lambda *a, **k: started_with.append(a))
    assert service_loop.arguments(["--database", "x.sqlite3"]).reserva_every == 60
    monkeypatch.delenv("ERP_READ_TRANSPORT", raising=False)
    assert service_loop.start_reserva_loop("x.sqlite3", 60) is None
    monkeypatch.setenv("ERP_READ_TRANSPORT", "local")
    assert service_loop.start_reserva_loop("x.sqlite3", 0) is None
    thread = service_loop.start_reserva_loop("x.sqlite3", 60)
    thread.join(5)
    assert started_with == [("x.sqlite3", 60)] and thread.daemon
    assert thread.name == "rodada-de-reserva"


def test_m540_with_the_key_off_the_loop_never_reads_davinci_nor_prunes(erp, monkeypatch):
    from app.erp_local import bling_mirror

    pruned, asked = [], []
    monkeypatch.setattr(bling_mirror, "prune_changes", lambda erp: pruned.append(1))
    waits = _Waits()
    service_loop.reserva_loop(None, 60, reader=asked.append, erp=erp, stop=waits, rounds=3)
    assert asked == [] and pruned == []
    assert len(waits.asked) == 3 and all(0 < w <= 60 for w in waits.asked)
    assert service_loop.reserva_boot_line(erp) == (
        "rodada de reserva: desligada, gravação -, cursor 0, maior id -"
    )


def test_m540_a_failed_round_waits_longer_each_time_and_prunes_only_with_the_key_on(
    erp, monkeypatch
):
    from app.erp_local import bling_mirror, reserva_pedidos

    pruned, calls = [], []
    monkeypatch.setattr(bling_mirror, "prune_changes", lambda erp: pruned.append(1))

    def rodada(erp, reader, agora=None):
        calls.append(agora)
        if len(calls) <= 6:
            raise RuntimeError("DaVinci fora")
        return {"estado": "ligada", "comandos": 0}

    monkeypatch.setattr(reserva_pedidos, "rodada", rodada)
    waits = _Waits()
    service_loop.reserva_loop(None, 60, reader=object(), erp=erp, stop=waits, rounds=8)
    assert waits.asked[:6] == [5.0, 10.0, 20.0, 40.0, 60.0, 60.0]
    assert all(0 < w <= 60 for w in waits.asked[6:])
    assert pruned == [1]  # once an hour at most, and only with the key on or paused


def test_m592_the_bling_reading_thread_starts_only_where_davinci_is_read_and_above_zero(
    monkeypatch,
):
    """07/12/2026 (M-592, revisão 3): a leitura do Bling da reserva num fio próprio, fora do fio
    da rodada."""
    started_with = []
    monkeypatch.setattr(service_loop, "reserva_bling_loop", lambda *a, **k: started_with.append(a))
    assert service_loop.arguments(["--database", "x.sqlite3"]).reserva_bling_every == 60
    monkeypatch.delenv("ERP_READ_TRANSPORT", raising=False)
    assert service_loop.start_reserva_bling_loop("x.sqlite3", 60) is None
    monkeypatch.setenv("ERP_READ_TRANSPORT", "local")
    assert service_loop.start_reserva_bling_loop("x.sqlite3", 0) is None
    thread = service_loop.start_reserva_bling_loop("x.sqlite3", 60)
    thread.join(5)
    assert started_with == [("x.sqlite3", 60)] and thread.daemon
    assert thread.name == "leitura-do-bling-da-reserva"


def test_m592_the_bling_reading_loop_uses_the_read_only_reader_and_waits_longer_on_failure(
    erp, monkeypatch
):
    """07/12/2026 (M-592, revisão 3): o fio da leitura do Bling usa o leitor só GET
    (reserva_pedidos.leitor_bling); a leitura que falha espera mais a cada vez e o fio segue."""
    from app.erp_local import reserva_pedidos

    calls = []

    def ler(erp_, bling, agora):
        calls.append((erp_, bling, agora))
        if len(calls) <= 3:
            raise RuntimeError("banco ocupado")
        return None

    monkeypatch.setattr(reserva_pedidos, "ler_fila_no_bling", ler)
    waits = _Waits()
    service_loop.reserva_bling_loop(None, 60, erp=erp, stop=waits, rounds=5)
    assert waits.asked[:3] == [5.0, 10.0, 20.0]
    assert all(0 < w <= 60 for w in waits.asked[3:]) and len(waits.asked) == 5
    assert {c[1] for c in calls} == {reserva_pedidos.leitor_bling}
    assert {c[0] for c in calls} == {erp} and {c[2] for c in calls} == {None}


def test_m592_with_the_key_off_the_bling_reading_never_calls_bling(erp):
    asked = []
    waits = _Waits()
    service_loop.reserva_bling_loop(None, 60, bling=asked.append, erp=erp, stop=waits, rounds=3)
    assert asked == [] and len(waits.asked) == 3


def test_m540_the_boot_line_says_state_recording_and_cursor(erp):
    with erp.connection() as db:
        db.execute(
            "UPDATE reserva_pedidos_meta SET estado='ligada',gravacao='g1',cursor=41,"
            "ultima_rodada=? WHERE id=1",
            (json.dumps({"maior_id": 57}),),
        )
    assert service_loop.reserva_boot_line(erp) == (
        "rodada de reserva: ligada, gravação g1, cursor 41, maior id 57"
    )
