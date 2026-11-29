"""Produtos 2 › Anúncios › Atualizar (M-161 item 6): the screen asks, the worker reads DaVinci's
copy again on its quick round, and also right after an "Atualizar por conta". Doubles only."""

import pytest
from fastapi.testclient import TestClient
from test_anuncios import LOCAL, STAMP, _fake_davinci, capture, scenario

from app.erp_local import consulta, service_loop
from app.erp_local.api import create_app
from app.erp_local.core import ERPError
from app.erp_local.reference import ReferenceStore


@pytest.fixture
def tab(erp):
    ReferenceStore(erp).replace(capture(**scenario()))
    return erp


class Source:
    def __init__(self, erp, fail=None):
        self.calls, self.fail, self.stamp = 0, fail, "2026-11-29T12:00:00+00:00"

    def read(self):
        self.calls += 1
        if self.fail:
            raise self.fail
        return capture(captured_at=self.stamp, **scenario())


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_the_screen_asks_and_the_worker_reads_again_at_most_once_a_minute(tab):
    store = ReferenceStore(tab)
    first = store.request_refresh("ana")
    assert first["captured_at"] == STAMP and first["pedido_em"]
    assert store.request_refresh("bia")["pedido_id"] == first["pedido_id"]  # not queued twice
    source, clock, state = Source(tab), Clock(), {}
    signal_calls = []

    def signal():
        signal_calls.append(1)
        return None

    done = service_loop.reference_reread(tab, state, source=source, signal=signal, clock=clock)
    assert done == {"state": "read", "reason": "pedido", "result": "ok", "served": 1}
    assert source.calls == 1 and signal_calls == []
    info = store.info()
    assert info["snapshot"]["captured_at"] == source.stamp
    assert info["last_request"]["result"] == "ok" and info["last_request"]["done_at"]
    assert store.request_refresh()["pedido_id"] != first["pedido_id"]
    # Within 60 s nothing is read, even with a request waiting.
    clock.now += 59
    assert service_loop.reference_reread(tab, state, source=source, signal=signal, clock=clock) == {
        "state": "waiting"
    }
    assert source.calls == 1
    clock.now += 2
    assert (
        service_loop.reference_reread(tab, state, source=source, signal=signal, clock=clock)[
            "state"
        ]
        == "read"
    )
    assert source.calls == 2 and store.pending_requests() == []


def test_an_atualizar_por_conta_that_ended_after_the_copy_reads_it_again(tab):
    source, clock, state = Source(tab), Clock(), {}
    older = lambda: "2026-11-29T09:59:00+00:00"  # noqa: E731
    assert service_loop.reference_reread(tab, state, source=source, signal=older, clock=clock) == {
        "state": "fresh"
    }
    assert source.calls == 0
    from datetime import UTC, datetime

    newer = lambda: datetime(2026, 11, 29, 10, 30, tzinfo=UTC)  # noqa: E731
    done = service_loop.reference_reread(tab, state, source=source, signal=newer, clock=clock)
    assert done["reason"] == "atualizar_por_conta" and source.calls == 1
    clock.now += 61
    # The copy is now newer than the job: nothing more to read.
    assert (
        service_loop.reference_reread(tab, state, source=source, signal=newer, clock=clock)["state"]
        == "fresh"
    )


def test_errors_never_stop_the_quick_round(tab):
    store = ReferenceStore(tab)
    store.request_refresh()
    clock, state = Clock(), {}
    offline = Source(tab, fail=ERPError("source_unavailable", "fora", 502))
    done = service_loop.reference_reread(tab, state, source=offline, signal=None, clock=clock)
    assert done["result"] == "source_unavailable"
    assert store.info()["last_request"]["result"] == "source_unavailable"
    assert store.info()["snapshot"]["captured_at"] == STAMP  # the previous copy stays

    def broken():
        raise OSError("postgres")

    clock.now += 61
    assert service_loop.reference_reread(
        tab, state, source=offline, signal=broken, clock=clock
    ) == {"state": "signal_error"}
    clock.now += 61
    crash = Source(tab, fail=RuntimeError("bug"))
    store.request_refresh()
    assert service_loop.reference_reread(tab, state, source=crash, signal=None, clock=clock) == {
        "state": "error",
        "code": "RuntimeError",
    }


def test_a_copy_that_keeps_failing_after_an_atualizar_waits_5_15_60_minutes_then_stops(tab):
    """DaVinci slow or down after an Atualizar por conta: the heavy read is tried again after 5,
    15 and 60 minutes, not every minute; then the hourly round takes over. The screen is still
    served."""
    store = ReferenceStore(tab)
    source = Source(tab, fail=ERPError("source_unavailable", "fora", 502))
    clock, state = Clock(), {}
    after = lambda: "2026-11-29T10:30:00+00:00"  # noqa: E731 - after the copy of 10:00
    start, tried_at = clock.now, []
    for _ in range(120):  # two hours of quick rounds
        calls = source.calls
        service_loop.reference_reread(tab, state, source=source, signal=after, clock=clock)
        if source.calls > calls:
            tried_at.append(clock.now - start)
        clock.now += 61
    assert len(tried_at) == 4
    gaps = [b - a for a, b in zip(tried_at, tried_at[1:], strict=False)]
    waits = zip(gaps, service_loop.REREAD_RETRY_AFTER, strict=True)
    assert all(w <= g < w + 61 for g, w in waits)
    with tab.connection() as db:
        assert db.execute("SELECT count(*) FROM reference_attempts").fetchone()[0] == 4
    assert service_loop.reference_reread(tab, state, source=source, signal=after, clock=clock) == {
        "state": "given_up",
        "tries": 4,
    }
    # A request from the screen is still served (with the error), even while the Atualizar waits.
    store.request_refresh("ana")
    done = service_loop.reference_reread(tab, state, source=source, signal=after, clock=clock)
    assert done["reason"] == "pedido" and done["result"] == "source_unavailable"
    assert store.info()["last_request"]["result"] == "source_unavailable"
    # Another Atualizar por conta ends: that one is read on the next round.
    clock.now += 61
    later = lambda: "2026-11-29T11:45:00+00:00"  # noqa: E731
    calls = source.calls
    done = service_loop.reference_reread(tab, state, source=source, signal=later, clock=clock)
    assert done["reason"] == "atualizar_por_conta" and source.calls == calls + 1
    clock.now += 61
    assert service_loop.reference_reread(tab, state, source=source, signal=later, clock=clock) == {
        "state": "retry_later",
        "tries": 1,
    }
    # DaVinci is back: the next try reads, and the newer copy ends the retries.
    source.fail = None
    clock.now += service_loop.REREAD_RETRY_AFTER[0]
    done = service_loop.reference_reread(tab, state, source=source, signal=later, clock=clock)
    assert done["result"] == "ok"
    clock.now += 61
    assert service_loop.reference_reread(tab, state, source=source, signal=later, clock=clock) == {
        "state": "fresh"
    }


def test_the_signal_is_one_read_only_query_on_background_jobs(monkeypatch):
    seen = _fake_davinci(monkeypatch, "2026-11-29T10:30:00+00:00")
    assert service_loop.last_update_by_account() == "2026-11-29T10:30:00+00:00"
    assert seen["sql"][0] == "SET TRANSACTION READ ONLY"
    assert seen["sql"][2] == service_loop.LAST_UPDATE_SQL
    assert "background_jobs" in seen["sql"][2] and "atualizar_por_conta" in seen["sql"][2]
    assert seen["rolled_back"] and seen["disposed"]


def test_releitura_route_records_a_request_and_passes_consulta(tmp_path, monkeypatch):
    from test_consulta import mirrored

    monkeypatch.delenv(consulta.ENV, raising=False)
    assert not consulta.refuses("POST", "/api/erp-local/anuncios/releitura")
    assert "/api/erp-local/anuncios/releitura" in consulta.READ_POSTS
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        mirrored(erp)
        assert c.get("/api/erp-local/state").json()["consulta"]["active"] is True
        reply = c.post("/api/erp-local/anuncios/releitura", json={}, headers=LOCAL)
        assert reply.status_code == 202 and set(reply.json()) == {
            "pedido_id",
            "pedido_em",
            "captured_at",
        }
        again = c.post("/api/erp-local/anuncios/releitura", json={}, headers=LOCAL)
        assert again.json()["pedido_id"] == reply.json()["pedido_id"]
        assert c.get("/api/erp-local/reference").json()["last_request"]["done_at"] is None


def test_a_follower_may_ask_for_the_read_again(tmp_path, monkeypatch):
    from app.erp_local import access

    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        erp = c.app.state.erp
        with erp.connection() as db:
            db.executescript(access.SCHEMA)
            db.execute("INSERT INTO access_users VALUES ('ana',?,1,'2026-11-29')", (access.FOLLOW,))
        headers = {**LOCAL, "X-ERP-Actor": "ana"}
        assert c.post("/api/erp-local/anuncios/releitura", headers=headers).status_code == 202
        assert c.get("/api/erp-local/anuncios", headers=headers).status_code == 200
        refused = c.post("/api/erp-local/catalog/bulk-price", json={}, headers=headers)
        assert refused.status_code == 403
