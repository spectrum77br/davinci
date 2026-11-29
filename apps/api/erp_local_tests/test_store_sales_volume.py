"""Pedidos 2 with the volume of 29/11/2026 (M-175): 11.4 thousand sales answer in under a second.

The base is synthetic (store_sales_volume): 50 accounts, about 29 thousand readings, a third of the
buyers sealed, tracking, labels, the mirror and the copy. The first build may take longer (it is
done once, at the server's start, by `warm`); every click after it must stay under one second,
also right after a new reading of one account.
"""

import base64
import json
import time

import pytest

from app.erp_local import pii, store_sales, store_sales_filtros

BODIES = [
    {"situacoes": [6]},
    {},
    {"q": "a001", "situacoes": [6, 21]},
    {"q": "cliente número 12"},
    {"equipes": ["2"], "plataformas": ["shopee"]},
    {"etiqueta": ["disponivel"], "situacoes": [6, 21, "sem"]},
    {"categorias": ["Mala Kit", "sem"], "rastreio": ["sem"]},
    {"data_de": "2026-11-20", "data_ate": "2026-11-25", "offset": 100, "limit": 100},
    {"listas_skus": {"centro_custo": [f"b{n:03d}.16.20.24" for n in range(1, 120)]}},
]


@pytest.fixture
def month(erp, monkeypatch):
    from store_sales_volume import build

    monkeypatch.setenv(pii.KEY_ENV, base64.urlsafe_b64encode(bytes(range(32))).decode())
    store_sales_filtros.forget()
    info = build(erp)
    yield info
    store_sales_filtros.forget()


def timed(erp, body):
    with erp.connection() as db:
        started = time.perf_counter()
        reply = store_sales_filtros.lista(db, body)
        return time.perf_counter() - started, reply


def test_every_click_answers_in_under_a_second(erp, month):
    first, reply = timed(erp, {"situacoes": [6]})
    assert reply["total"] == 197 and len(reply["items"]) == 50
    assert first < 3, f"primeira montagem: {first:.2f}s"
    spent = {}
    for body in BODIES:
        spent[json.dumps(body)[:60]], reply = timed(erp, body)
        assert reply["total"] >= 0
    assert max(spent.values()) < 1, spent
    # A new reading of one account: only that account is parsed again.
    with erp.connection() as db:
        row = db.execute("SELECT * FROM native_order_observations LIMIT 1").fetchone()
        db.execute(
            "INSERT INTO native_order_observations VALUES (?,?,?,?,?,?,?,?)",
            (
                "nova",
                None,
                row["channel"],
                row["store"],
                row["external_id"],
                "2026-11-29T23:59:00+00:00",
                "2026-11-29T23:59:00+00:00",
                row["data"],
            ),
        )
    again, reply = timed(erp, {"situacoes": [6]})
    assert again < 1, f"depois de uma leitura nova: {again:.2f}s"
    with erp.connection() as db:
        started = time.perf_counter()
        old = store_sales.listing(db, "", 0, 50, 6)
        assert time.perf_counter() - started < 1 and old["total"] == 197
    print(  # noqa: T201 - the numbers go to the report
        f"\n11.423 vendas: 1ª {first * 1000:.0f} ms; cliques "
        + ", ".join(f"{v * 1000:.0f}" for v in spent.values())
        + f" ms; após leitura nova {again * 1000:.0f} ms"
    )
