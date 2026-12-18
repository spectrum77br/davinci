"""Pedidos 2 › lista das contas (M-175): filters before the cut and the new columns.

Everything here only reads: no situation, stock or label changes, nothing goes to a store.
"""

import json
from datetime import datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.erp_local import (
    bling_copy_order_probe,
    bling_mirror,
    bling_objects,
    consulta,
    native_ingest,
    recipient_capture,
    store_sales,
    store_sales_filtros,
    store_sales_resumo,
)
from app.erp_local.api import create_app
from app.erp_local.core import ERPError

VORTAN = "1f5e1292-d9d3-4085-8397-4e3c4bb29e1a"
MARQUEZINI = "95500628-0b3b-4d6d-ae7a-3353a47f1d0e"
LOCAL = {"X-ERP-Local": "1"}
SEM_EQUIPE = "0b18f356-234c-42f2-8641-ffe254a6b69c"
CATALOG = {
    "dg090.pi": ("Celular Doogee 90 128GB", [], "Celular"),
    "a001.pi": ("Fone Bluetooth A001", [], "Acessórios"),
    "dg090.pi+a001.pi": (
        "Kit Celular Doogee 90 com fone",
        [{"sku": "dg090.pi", "quantity": "1"}, {"sku": "a001.pi", "quantity": "1"}],
        "Celular Kit",
    ),
    "b112.16": ("Mala Onda P7 tamanho 16 - Rosa", [], "Mala"),
    "b112.20": ("Mala Onda P7 tamanho 20 - Rosa", [], "Mala"),
    "b112.24": ("Mala Onda P7 tamanho 24 - Rosa", [], "Mala"),
    "b112.16.20.24": (
        "Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa",
        [{"sku": p, "quantity": "1"} for p in ("b112.16", "b112.20", "b112.24")],
        "Mala Kit",
    ),
    "b007.20": ("Mala Escudo tamanho 20 - Preta", [], None),
}


@pytest.fixture
def volume(erp, monkeypatch):
    """The synthetic base of store_sales_volume, buyers sealed under a test key."""
    import base64

    from store_sales_volume import build

    from app.erp_local import pii

    monkeypatch.setenv(pii.KEY_ENV, base64.urlsafe_b64encode(bytes(range(32))).decode())

    def make(**kwargs):
        return build(erp, **kwargs)

    return make


@pytest.fixture(autouse=True)
def cold():
    store_sales_filtros.forget()
    yield
    store_sales_filtros.forget()


def catalog(erp):
    with erp.connection() as db:
        db.execute("PRAGMA foreign_keys=OFF")
        names = sorted({c for *_, c in CATALOG.values() if c})
        for i, name in enumerate(names):
            db.execute(
                "INSERT OR REPLACE INTO own_categories VALUES (?,?,?,?,?,?,?)",
                (f"c{i}", None, name, "active", 1, "{}", "2026-11-29"),
            )
        for sku, (name, parts, category) in CATALOG.items():
            db.execute(
                "INSERT OR REPLACE INTO products VALUES (?,?,?,?)",
                (sku, name, "kit" if parts else "simple", json.dumps(parts)),
            )
            if category:
                db.execute(
                    "INSERT OR REPLACE INTO own_product_categories VALUES (?,?,?,?)",
                    (sku, f"c{names.index(category)}", 1, "2026-11-29"),
                )


def account(erp, channel, store, name):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO store_policies VALUES (?,?,?,?,?)",
            (channel, store, "identity_review", json.dumps({"name": name}), "2026-11-29"),
        )


def sale(
    erp,
    channel,
    store,
    external,
    status,
    items,
    *,
    created="2026-11-29T19:00:00+00:00",
    pack=None,
    fulfilled_by=None,
    version=0,
    total="3095.00",
    deliver_by=None,
):
    order = {
        "id": external,
        "status": status,
        "pack_id": pack,
        "created_at": created,
        "fulfilled_by": fulfilled_by,
        "shipping_id": f"S{external}" if channel == "ml" else None,
        "total": {"amount": total, "currency": "BRL"},
        "items": [
            {
                "line_id": str(n),
                "listing_id": f"L{n}",
                "variation_id": "0",
                "seller_sku": sku,
                "quantity": quantity,
                "unit_price": {"amount": "100.00", "currency": "BRL"},
            }
            for n, (sku, quantity) in enumerate(items)
        ],
    }
    if deliver_by:
        order["deliver_by"] = deliver_by
    with erp.connection() as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute(
            "INSERT INTO native_order_observations VALUES (?,?,?,?,?,?,?,?)",
            (
                f"{external}-{version}",
                None,
                channel,
                store,
                external,
                f"{created}-{version}",
                created,
                json.dumps(order),
            ),
        )


def mirror(erp, store_number, number, situation, items=()):
    with erp.connection() as db:
        db.executescript(bling_mirror.SCHEMA)
        db.execute(
            "INSERT OR REPLACE INTO bling_mirror_orders VALUES (?,?,?)",
            (store_number, number, situation),
        )
        if items:
            db.execute(
                "INSERT OR REPLACE INTO bling_mirror_items VALUES (?,?)",
                (store_number, json.dumps([{"sku": s, "quantity": q} for s, q in items])),
            )


def reference(erp, kind, rows):
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL,"
            " search TEXT NOT NULL, PRIMARY KEY(kind,id))"
        )
        for row in rows:
            db.execute(
                "INSERT OR REPLACE INTO reference_rows VALUES (?,?,?,?)",
                (kind, str(row["id"]), json.dumps(row), ""),
            )


def tracking(erp, channel, store, number, **data):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO store_tracking VALUES (?,?,?,?,?)",
            (channel, store, number, json.dumps(data), "2026-11-29"),
        )


def label(erp, channel, store, number):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO store_labels VALUES (?,?,?,?,?,?,?)",
            (channel, store, number, "pdf", b"%PDF", "x", "2026-11-29"),
        )


def bling_object(erp, store_number, status, tracking_code="", description=""):
    with erp.connection() as db:
        db.executescript(bling_objects.SCHEMA)
        order_id = f"o{store_number}{status}{description}"
        db.execute(
            "INSERT OR REPLACE INTO bling_object_orders VALUES (?,?,?,?,?,?,?,?,?)",
            (order_id, "1", "1", store_number, "shopee", "2026-11-29", "[]", None, "x"),
        )
        db.execute(
            "INSERT OR REPLACE INTO bling_objects VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                f"ob{order_id}",
                order_id,
                "1",
                "Correios",
                tracking_code,
                status,
                description,
                "",
                "",
                "x",
            ),
        )


def buyer(erp, channel, store, external, name, postal_code, ready=1, buyer_name=None):
    data = {
        "buyer": {"name": name if buyer_name is None else buyer_name, "document": "12345678909"},
        "recipient": {
            "name": name,
            "street": "Rua Augusta",
            "number": "100",
            "complement": "apto 4",
            "district": "Consolação",
            "city": "São Paulo",
            "state": "SP",
            "postal_code": postal_code,
            "phone": "11999990000",
        },
    }
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO native_order_recipients VALUES (?,?,?,?,?,?,?,?)",
            (channel, store, external, ready, "[]", json.dumps(data), "ok", "2026-11-29"),
        )


@pytest.fixture
def base(erp):
    """The examples of 29/11/2026: 311299 (vortan, Shopee, kit dg090.pi+a001.pi, Em aberto) and
    310854 (marquezini, Mercado Livre, two suitcase kits), plus a few around them."""
    catalog(erp)
    account(erp, "shopee", VORTAN, "vortan")
    account(erp, "ml", MARQUEZINI, "marquezini")
    account(erp, "shopee", SEM_EQUIPE, "kfa")
    reference(erp, "teams", [{"id": VORTAN, "team": "2"}, {"id": MARQUEZINI, "team": "1"}])
    reference(erp, "situations", [{"id": "6", "name": "Em aberto", "active": True}])
    sale(erp, "shopee", VORTAN, "261130KQCTTCRB", "READY_TO_SHIP", [("dg090.pi+a001.pi", 1)])
    mirror(erp, "261130KQCTTCRB", "311299", "6", [("dg090.pi+a001.pi", "1")])
    buyer(erp, "shopee", VORTAN, "261130KQCTTCRB", "Alex Douglas Oliveira Pinto", "01310100")
    sale(
        erp,
        "ml",
        MARQUEZINI,
        "2000016301250687",
        "paid",
        [("b115.16.20.24", 1), ("b112.16.20.24", 1)],
        created="2026-11-27T13:00:00+00:00",
    )
    mirror(erp, "2000016301250687", "310854", "9")
    tracking(
        erp,
        "ml",
        MARQUEZINI,
        "2000016301250687",
        status="shipped",
        tracking_number="MEL123BR",
        carrier="xd_drop_off",
    )
    # 01:30 UTC of the 30th is still the 29th in Brasília.
    sale(
        erp,
        "shopee",
        SEM_EQUIPE,
        "V2",
        "PROCESSED",
        [("b007.20", 2)],
        created="2026-11-30T01:30:00+00:00",
    )
    sale(
        erp,
        "shopee",
        SEM_EQUIPE,
        "V3",
        "CANCELLED",
        [("café-especial", 1)],
        created="2026-11-20T10:00:00+00:00",
    )
    return erp


def lista(erp, body=None):
    with erp.connection() as db:
        return store_sales_filtros.lista(db, body or {})


def numbers(reply):
    return [s["number"] for s in reply["items"]]


# ---------------------------------------------------------------- the list of always


LEGACY_KEYS = (
    "number channel store_id store created_at status total buyer skus bling_skus blocked "
    "bling_number bling_situation"
).split()


def name_of_always(db, channel, store, unit):
    """The name a complete reading brings, as always; since 08/12/2026 a reading with something
    missing names the buyer too, as the sale's panel does."""
    captured = native_ingest._unit_recipient(db, channel, store, unit)
    readings = (
        [captured]
        if captured
        else [recipient_capture.for_order(db, channel, store, external) for external in unit]
    )
    for reading in readings:
        if reading:
            name = reading.get("buyer", {}).get("name") or reading.get("recipient", {}).get("name")
            if name:
                return name
    return ""


def listing_of_always(db, query="", offset=0, limit=50, situation=None):
    """store_sales.listing as it was before M-175 (e15739ea), to compare with."""
    names, sales, bling = store_sales._names(db), [], store_sales._bling_orders(db)
    accounts = db.execute("SELECT DISTINCT channel,store FROM native_order_observations").fetchall()
    for channel, store in accounts:
        try:
            account_row = dict(native_ingest._account(db, channel, store))
        except Exception:  # noqa: BLE001
            account_row = store_sales.SETTLED
        for key, unit in native_ingest._units(db, channel, store).items():
            orders = list(unit.values())
            reasons = native_ingest._unit_reasons(db, channel, store, account_row, key, unit)
            total = sum(float((o.get("total") or {}).get("amount") or 0) for o in orders)
            skus = sorted(
                {i.get("seller_sku") or "" for o in orders for i in o.get("items") or []} - {""}
            )
            sales.append(
                {
                    "number": key,
                    "channel": channel,
                    "store_id": store,
                    "store": names.get((channel, store), store),
                    "created_at": min((o.get("created_at") or "") for o in orders),
                    "status": ", ".join(
                        sorted(
                            {
                                store_sales.STATUS_NAMES.get(
                                    o.get("status"), str(o.get("status") or "")
                                )
                                for o in orders
                            }
                        )
                    ),
                    "total": f"{total:.2f}",
                    "buyer": name_of_always(db, channel, store, unit),
                    "skus": skus,
                    "bling_skus": sorted({b["sku"] for b in bling_mirror.items(db, key)}),
                    "blocked": [store_sales.REASONS.get(r, r) for r in sorted(reasons)],
                    "bling_number": str((bling.get(key) or {}).get("number") or ""),
                    "bling_situation": store_sales._situation_id(
                        (bling.get(key) or {}).get("situation")
                    ),
                }
            )

    def kept_copy(s):
        return (
            bling_copy_order_probe.copied(s["channel"], s["store_id"])
            or str(s["store_id"]).isdigit()
        )

    direct = {(s["channel"], s["number"]) for s in sales if not kept_copy(s)}
    sales = [s for s in sales if not kept_copy(s) or (s["channel"], s["number"]) not in direct]
    sales.extend(store_sales._copied(db, bling))
    text = (query or "").strip().casefold()
    if text:
        sales = [
            s
            for s in sales
            if text
            in " ".join(
                [
                    s["number"],
                    s.get("bling_number") or "",
                    s["store"],
                    s["status"],
                    s["buyer"],
                    *s["skus"],
                    *s.get("bling_skus", []),
                ]
            ).casefold()
        ]
    if situation is not None:
        sales = [s for s in sales if s["bling_situation"] == situation]
    sales.sort(key=lambda s: s["created_at"], reverse=True)
    return {"items": sales[offset : offset + limit], "total": len(sales), "offset": offset}


def test_get_list_keeps_every_field_of_always_on_a_synthetic_month(erp, volume):
    """1.500 sales of the synthetic base: same sales, same order, same fields as before."""
    volume(sales=1500, seed=7)
    with erp.connection() as db:
        for query, situation, offset in [
            ("", None, 0),
            ("", None, 1450),
            ("", 6, 0),
            ("", 21, 0),
            ("ml", None, 0),
            ("dg01", None, 0),
            ("cliente número 1", None, 0),
            ("po-029", None, 0),
        ]:
            old = listing_of_always(db, query, offset, 100, situation)
            new = store_sales.listing(db, query, offset, 100, situation)
            assert new["total"] == old["total"] and new["offset"] == old["offset"]
            assert [{k: s.get(k) for k in LEGACY_KEYS} for s in new["items"]] == [
                {k: s.get(k) for k in LEGACY_KEYS} for s in old["items"]
            ], (query, situation, offset)
            assert [s.get("source") for s in new["items"]] == [
                s.get("source") for s in old["items"]
            ]


def test_items_take_the_lot_the_system_has_like_the_sale_window(erp):
    catalog(erp)
    with erp.connection() as db:
        db.execute("INSERT OR REPLACE INTO products VALUES ('dg090.sp','Celular SP','simple','[]')")
    mirror(erp, "N1", "1", "6", [("dg090.sp", "1"), ("dg090.pi", "2"), ("b112.16.20.24", "1")])
    lines = [
        {"sku": "dg090.pi", "seller_sku": "dg090", "name": "x", "quantity": Decimal(3)},
        {"sku": "b112.16.20.24", "seller_sku": "", "name": "kit", "quantity": Decimal(1)},
        {"sku": "", "seller_sku": "fora", "name": "", "quantity": None},
    ]
    with erp.connection() as db:
        src = store_sales_filtros._sources(db)
        mine = store_sales_filtros._with_lots(src, src["mirror"]["N1"], [dict(x) for x in lines])
        theirs = bling_mirror.with_bling_lots(db, "N1", [dict(x) for x in lines])
    assert [(x["sku"], x["name"], x["quantity"]) for x in mine] == [
        (x["sku"], x["name"], x["quantity"]) for x in theirs
    ]
    assert [x["sku"] for x in mine] == ["dg090.sp", "dg090.pi", "b112.16.20.24", ""]


@pytest.mark.parametrize(
    ("channel_sku", "units", "warehouse"),
    [
        ("dg090.pi", 1, [("dg090.pi", 1), ("a075", 1)]),
        ("dg1049.pi", 1, [("dg1037.pi+a001.pi", 1)]),
        ("dg102.ra+a003.ra", 1, [("dg102.ra", 1), ("a003.ci", 1)]),
        ("b112.20", 10, [("fake.fake", 1)]),
        ("dg090.pi", 4, [("dg090.pi", 1), ("dg090.pi", 3)]),
    ],
)
def test_recorded_order_items_are_projected_without_changing_sale(
    erp, channel_sku, units, warehouse
):
    account(erp, "shopee", VORTAN, "vortan")
    sale(erp, "shopee", VORTAN, "V1", "READY_TO_SHIP", [(channel_sku, units)])
    mirror(erp, "V1", "310000", "6", [(channel_sku, str(units))])
    first = lista(erp)["items"][0]
    display = [
        {"sku": sku, "name": f"Descrição {n}", "quantity": str(qty)}
        for n, (sku, qty) in enumerate(warehouse)
    ]
    with erp.connection() as db:
        db.execute(
            "INSERT INTO bling_mirror_order_display VALUES (?,?)", ("V1", json.dumps(display))
        )
    updated = lista(erp)["items"][0]
    assert [(i["sku"], i["nome"], i["quantidade"]) for i in updated["itens"]] == [
        (i["sku"], i["name"], i["quantity"]) for i in display
    ]
    for key in ("total", "status", "skus", "bling_skus", "bling_number", "blocked"):
        assert updated[key] == first[key]
    with erp.connection() as db:
        assert bling_mirror.items(db, "V1") == [{"sku": channel_sku, "quantity": str(units)}]


def test_display_changes_respect_group_scope_before_search_filters_and_excel(erp):
    from test_store_sales_excel import sheet_of

    from app.erp_local import store_sales_excel

    account(erp, "shopee", VORTAN, "vortan")
    sale(erp, "shopee", VORTAN, "V1", "READY_TO_SHIP", [("dg090.pi", 1)])
    mirror(erp, "V1", "310000", "6", [("dg090.pi", "1")])
    added = [
        {"sku": "dg090.pi", "name": "Operacional", "quantity": "1"},
        {"sku": "a003.ci", "name": "Etiqueta adicional", "quantity": "1"},
    ]
    with erp.connection() as db:
        db.execute("INSERT INTO bling_mirror_order_display VALUES (?,?)", ("V1", json.dumps(added)))
    pi = {"cerca": {"tags": ["pi"]}}
    both = {"cerca": {"tags": ["pi", "ci"]}}
    assert [i["sku"] for i in lista(erp, pi)["items"][0]["itens"]] == ["dg090.pi"]
    assert [i["sku"] for i in lista(erp, both)["items"][0]["itens"]] == ["dg090.pi", "a003.ci"]
    assert lista(erp, {**pi, "q": "Etiqueta adicional"})["total"] == 0
    assert lista(erp, {**pi, "tags": [".ci"]})["total"] == 0
    assert ".ci" not in lista(erp, pi)["opcoes"]["tags"]
    assert lista(erp, {**both, "q": "Etiqueta adicional"})["total"] == 1
    assert lista(erp, {"cerca": {"tags": ["ci"]}, "q": "310000"})["total"] == 0
    marked = [{"channel": "shopee", "store_id": VORTAN, "number": "V1"}]
    with erp.connection() as db:
        for body in ({"marcados": marked}, {"q": "V1"}):
            content, count = store_sales_excel.workbook(db, {**pi, **body, "colunas": ["sku"]})
            assert count == 1 and sheet_of(content)[1] == ["V1", "dg090.pi"]
        content, count = store_sales_excel.workbook(db, {**both, "colunas": ["sku"]})
        assert count == 1 and sheet_of(content)[1] == ["V1", "dg090.pi\na003.ci"]

    kit = [{"sku": "dg090.pi+a003.ci", "name": "Kit misto", "quantity": "1"}]
    with erp.connection() as db:
        db.execute("UPDATE bling_mirror_order_display SET items=? WHERE store_number='V1'",
                   (json.dumps(kit),))
    assert lista(erp, {**pi, "q": "Kit misto"})["total"] == 0
    assert lista(erp, {**both, "q": "Kit misto"})["total"] == 1


def test_the_fake_order_emptied_by_davinci_shows_no_item(erp):
    """17/12/2026, the fake order: DaVinci's bin took the sale's only product out. The mirror
    records an empty list (`sem_produto`): the list and the resumo stop showing the store's item
    and the SKU filter no longer finds the order. Without the mark (an older mirror, or an order
    without items for another reason) the store's items stand as always."""
    account(erp, "shopee", VORTAN, "vortan")
    sale(erp, "shopee", VORTAN, "V1", "READY_TO_SHIP", [("dg090.pi", 1)])
    row = {"store_number": "V1", "number": "310000", "situation": "83953", "items": []}
    por_sku = {"listas_skus": {"produtos": ["dg090.pi"]}}
    bling_mirror.apply_orders(erp, [{**row, "display_items": None, "sem_produto": False}])
    with erp.connection() as db:
        assert bling_mirror.display_items(db, "V1") is None
        resumo = store_sales_resumo.resumo(db, "shopee", VORTAN, "V1")
        assert [p["sku"] for p in resumo["produtos"]] == ["dg090.pi"]
    assert [i["sku"] for i in lista(erp)["items"][0]["itens"]] == ["dg090.pi"]
    assert lista(erp, por_sku)["total"] == 1

    bling_mirror.apply_orders(erp, [{**row, "display_items": None, "sem_produto": True}])
    with erp.connection() as db:
        assert bling_mirror.display_items(db, "V1") == []
        assert store_sales_resumo.resumo(db, "shopee", VORTAN, "V1")["produtos"] == []
    (venda,) = lista(erp)["items"]
    assert venda["itens"] == [] and venda["bling_number"] == "310000"
    assert lista(erp, por_sku)["total"] == 0


def test_archived_lines_belong_to_the_same_marketplace_and_bling_order(erp):
    from datetime import timedelta

    from test_bling_old_orders import NOW, raw, read

    sale(erp, "shopee", VORTAN, "V1", "READY_TO_SHIP", [("dg090.pi", 10)])
    mirror(erp, "V1", "310000", "6", [("dg090.pi", "10")])
    historical = raw("V1", "319999", display_items=[
        {"sku": "fake.fake", "name": "Substituição", "quantity": "1"}
    ])
    for hours, number in enumerate(("319999", "310000", "319999")):
        read(erp, [{**historical, "number": number}], NOW + timedelta(hours=hours))
        items = lista(erp)["items"][0]["itens"]
        expected = ("fake.fake", "1") if number == "310000" else ("dg090.pi", "10")
        assert [(i["sku"], i["quantidade"]) for i in items] == [expected]


# ---------------------------------------------------------------- new columns


def test_each_sale_brings_cep_items_kit_parts_tag_label_and_tracking(base):
    reply = lista(base)
    assert reply["total"] == 4
    assert numbers(reply) == ["V2", "261130KQCTTCRB", "2000016301250687", "V3"]
    example = reply["items"][1]
    assert example["bling_number"] == "311299" and example["bling_situation"] == 6
    assert example["plataforma"] == "Shopee" and example["store"] == "vortan"
    assert example["status_nome"] == "Pronto para envio" and example["equipe"] == "2"
    assert example["cep"] == "01310-100" and example["buyer"] == "Alex Douglas Oliveira Pinto"
    assert example["etiqueta"] == "aguardando" and example["rastreio"] is None
    (kit,) = example["itens"]
    assert kit == {
        "estoque": "0",
        "descricao": "Kit Celular Doogee 90 com fone",  # M-743: a Descrição do cadastro
        "sku": "dg090.pi+a001.pi",
        "nome": "Kit Celular Doogee 90 com fone",
        "quantidade": "1",
        "categoria": "Celular Kit",
        "tag": ".pi",
        "kit": True,
        "componentes": [
            {
                "sku": "dg090.pi",
                "nome": "Celular Doogee 90 128GB",
                "quantidade": "1",
                "por_kit": "1",
                "categoria": "Celular",
                "tag": ".pi",
            },
            {
                "sku": "a001.pi",
                "nome": "Fone Bluetooth A001",
                "quantidade": "1",
                "por_kit": "1",
                "categoria": "Acessórios",
                "tag": ".pi",
            },
        ],
    }
    # The fields of always are still there.
    assert set(LEGACY_KEYS) <= set(example)
    assert example["blocked"] == []
    shipped = reply["items"][2]
    assert shipped["rastreio"] == "MEL123BR" and shipped["etiqueta"] is None
    assert shipped["status_nome"] == "Pago" and shipped["equipe"] == "1" and shipped["cep"] == ""
    suitcases = shipped["itens"]
    assert [i["sku"] for i in suitcases] == ["b115.16.20.24", "b112.16.20.24"]
    assert suitcases[0] == {
        "estoque": None,
        "descricao": "",  # M-743: sem cadastro (b115.16.20.24 fora do registro deste exemplo)
        "sku": "b115.16.20.24",
        "nome": "",
        "quantidade": "1",
        "categoria": "",
        "tag": "",
        "kit": False,
        "componentes": [],
    }
    assert [c["sku"] for c in suitcases[1]["componentes"]] == ["b112.16", "b112.20", "b112.24"]
    two = reply["items"][0]
    assert two["itens"][0]["quantidade"] == "2" and two["itens"][0]["categoria"] == ""
    assert two["equipe"] is None and two["bling_situation"] is None
    # No situation, Shopee PROCESSED: the label is ready at the account.
    assert two["etiqueta"] == "disponivel"


@pytest.mark.parametrize(
    "buyer_name,ready",
    [(None, 0), ("", 0), ("", 1)],
    ids=["incomplete", "incomplete, named only at the delivery", "named only at the delivery"],
)
def test_the_list_names_the_buyer_the_panel_names(base, buyer_name, ready):
    """08/12/2026, sale 312343 (marquezini): the city came without its official code, the reading
    was kept with that missing and the list showed no name while the sale's panel showed it."""
    sale_key = ("ml", MARQUEZINI, "2000016301250687")
    before = {s["number"]: s["buyer"] for s in lista(base)["items"]}
    assert before["2000016301250687"] == ""
    buyer(base, *sale_key, "Cliente Da Leitura", "13010000", ready=ready, buyer_name=buyer_name)
    reply = lista(base)
    row = next(s for s in reply["items"] if s["number"] == sale_key[2])
    with base.connection() as db:
        panel = store_sales_resumo.resumo(db, *sale_key)["cliente"]["nome"]
    assert row["buyer"] == panel == "Cliente Da Leitura" and row["cep"] == "13010-000"
    assert numbers(lista(base, {"q": "cliente da leitura"})) == [sale_key[2]]
    # Nothing else moves: the other rows keep their names.
    after = {s["number"]: s["buyer"] for s in reply["items"]}
    assert {**before, sale_key[2]: "Cliente Da Leitura"} == after


def test_a_complete_reading_names_the_sale_before_an_incomplete_one():
    """A cart of two orders: the complete reading names the row, whichever comes first."""
    complete = (True, "Nome Completo", "01310-100")
    missing = (False, "Nome Incompleto", "20000-000")
    for readings, name, cep in [
        ((missing, complete), "Nome Completo", "01310-100"),
        ((complete, missing), "Nome Completo", "01310-100"),
        ((None, missing), "Nome Incompleto", "20000-000"),
        ((None, None), "", ""),
    ]:
        assert store_sales_filtros._named(readings) == (name, cep), readings


def test_each_sale_brings_its_day_in_brasilia_like_the_filter_and_the_excel(base):
    """The stores send the moment in UTC: the day the screen shows is the day of Brasília, the same
    the Data filter and the Excel use (`data`, dd/mm/aaaa) — 01:30 UTC of the 30th is the 29th."""
    reply = lista(base)
    assert [(s["number"], s["created_at"], s["data"]) for s in reply["items"]] == [
        ("V2", "2026-11-30T01:30:00+00:00", "29/11/2026"),
        ("261130KQCTTCRB", "2026-11-29T19:00:00+00:00", "29/11/2026"),
        ("2000016301250687", "2026-11-27T13:00:00+00:00", "27/11/2026"),
        ("V3", "2026-11-20T10:00:00+00:00", "20/11/2026"),
    ]
    assert numbers(lista(base, {"data_de": "2026-11-29", "data_ate": "2026-11-29"})) == [
        "V2",
        "261130KQCTTCRB",
    ]
    assert numbers(lista(base, {"data_de": "2026-11-30"})) == []


def test_kit_parts_multiply_the_quantity(erp):
    catalog(erp)
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO products VALUES (?,?,?,?)",
            (
                "b013.12.18",
                "Kit 2 malas",
                "kit",
                json.dumps(
                    [{"sku": "b112.16", "quantity": "1"}, {"sku": "b112.20", "quantity": "0.5"}]
                ),
            ),
        )
    account(erp, "ml", MARQUEZINI, "marquezini")
    sale(erp, "ml", MARQUEZINI, "2000000000310526", "paid", [("b013.12.18", 3)])
    (item,) = lista(erp)["items"][0]["itens"]
    assert item["quantidade"] == "3" and item["kit"] is True
    assert [(c["quantidade"], c["por_kit"]) for c in item["componentes"]] == [
        ("3", "1"),
        ("1,5", "0,5"),
    ]


def test_options_come_from_the_whole_list_a_to_z(base):
    reply = lista(base, {"situacoes": [6]})
    assert reply["total"] == 1
    options = reply["opcoes"]
    # M-758: as plataformas do cadastro Plataforma (M-756; sem cópia lida, as 11 de reserva), A–Z
    # pelo Nome, também as que nenhum pedido tem; o valor é o código.
    assert options["plataformas"] == [
        {"id": c, "nome": n}
        for c, n in [
            ("aliexpress", "AliExpress"),
            ("amazon", "Amazon"),
            ("carrefour", "Carrefour"),
            ("magalu", "Magalu"),
            ("ml", "ML"),
            ("netshoes", "Netshoes"),
            ("shein", "Shein"),
            ("shopee", "Shopee"),
            ("site", "Site"),
            ("temu", "Temu"),
            ("tiktok", "TikTok"),
        ]
    ]
    assert [(c["plataforma"], c["nome"], c["equipe"]) for c in options["contas"]] == [
        ("ML", "marquezini", "1"),
        ("Shopee", "kfa", None),
        ("Shopee", "vortan", "2"),
    ]
    assert options["equipes"] == ["1", "2"]
    assert options["situacoes"] == [{"id": 9, "nome": "Atendido"}, {"id": 6, "nome": "Em aberto"}]
    assert options["categorias"] == ["Acessórios", "Celular", "Celular Kit", "Mala", "Mala Kit"]
    assert options["tags"] == [".pi"]
    assert reply["situations"]["6"] == "Em aberto"


# ---------------------------------------------------------------- filters


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({}, ["V2", "261130KQCTTCRB", "2000016301250687", "V3"]),
        ({"plataformas": ["ml"]}, ["2000016301250687"]),
        ({"plataformas": []}, []),
        ({"contas": [{"channel": "shopee", "store_id": VORTAN}]}, ["261130KQCTTCRB"]),
        ({"contas": [{"channel": "ml", "store_id": VORTAN}]}, []),
        ({"equipes": ["2"]}, ["261130KQCTTCRB"]),
        ({"equipes": ["sem"]}, ["V2", "V3"]),
        ({"equipes": ["1", "sem"]}, ["V2", "2000016301250687", "V3"]),
        ({"situacoes": [6]}, ["261130KQCTTCRB"]),
        ({"situacoes": ["6", 9]}, ["261130KQCTTCRB", "2000016301250687"]),
        ({"situacoes": ["sem"]}, ["V2", "V3"]),
        ({"situacoes": []}, []),
        ({"data_de": "2026-11-29", "data_ate": "2026-11-29"}, ["V2", "261130KQCTTCRB"]),
        ({"data_ate": "2026-11-27"}, ["2000016301250687", "V3"]),
        ({"data_de": "2026-11-30"}, []),
        ({"q": "a001"}, ["261130KQCTTCRB"]),
        ({"q": "FONE bluetooth"}, ["261130KQCTTCRB"]),
        ({"q": "311299"}, ["261130KQCTTCRB"]),
        ({"q": "261130kqct"}, ["261130KQCTTCRB"]),
        ({"q": "alex douglas"}, ["261130KQCTTCRB"]),
        ({"q": "MARQUEZINI"}, ["2000016301250687"]),
        ({"q": "consolacao"}, []),
        ({"q": "cafe-especial"}, ["V3"]),
        ({"q": "b112.20"}, ["2000016301250687"]),
        ({"categorias": ["Mala"]}, ["2000016301250687"]),
        ({"categorias": ["sem"]}, ["V2", "2000016301250687", "V3"]),
        ({"categorias": ["Acessórios", "Mala Kit"]}, ["261130KQCTTCRB", "2000016301250687"]),
        ({"tags": [".pi"]}, ["261130KQCTTCRB"]),
        ({"tags": ["sem"]}, ["V2", "2000016301250687", "V3"]),
        ({"etiqueta": ["aguardando"]}, ["261130KQCTTCRB"]),
        ({"etiqueta": ["disponivel"]}, ["V2"]),
        ({"etiqueta": ["aguardando", "disponivel"]}, ["V2", "261130KQCTTCRB"]),
        ({"rastreio": ["com"]}, ["2000016301250687"]),
        ({"rastreio": ["sem"]}, ["V2", "261130KQCTTCRB", "V3"]),
        ({"listas_skus": {"produtos": ["DG090.pi"], "sku": None}}, ["261130KQCTTCRB"]),
        ({"listas_skus": {"centro_custo": ["b112.24", "b007.20"]}}, ["V2", "2000016301250687"]),
        (
            {"listas_skus": {"centro_custo": ["b112.24", "b007.20"], "condicoes": ["b007.20"]}},
            ["V2"],
        ),
        ({"listas_skus": {"condicoes": []}}, []),
        ({"listas_skus": {"categoria_venda": ["b007.20"]}}, ["V2"]),
        (
            {"chamado": {"incluir": ["311299", "2000016301250687"]}},
            ["261130KQCTTCRB", "2000016301250687"],
        ),
        (
            {"chamado": {"excluir": ["261130KQCTTCRB"], "incluir": None}},
            ["V2", "2000016301250687", "V3"],
        ),
        ({"chamado": {"incluir": []}}, []),
        # 01/12/2026, o filtro "Logística" da barra: só estes pedidos (número do sistema ou da
        # conta), junto com os outros filtros, o do Chamado inclusive; lista vazia = nenhum.
        (
            {"numeros": ["311299", "2000016301250687", "999"]},
            ["261130KQCTTCRB", "2000016301250687"],
        ),
        ({"numeros": ["311299", "V2"], "plataformas": ["shopee"]}, ["V2", "261130KQCTTCRB"]),
        (
            {"numeros": ["311299", "2000016301250687"], "chamado": {"excluir": ["311299"]}},
            ["2000016301250687"],
        ),
        ({"numeros": []}, []),
        # 02/12/2026, o filtro "Envio" com "Agência" marcada: todos MENOS estes (número do sistema
        # ou da conta), junto com os outros; com `numeros`, valem os dois; lista vazia = sem efeito.
        ({"numeros_fora": ["311299", "2000016301250687", "999"]}, ["V2", "V3"]),
        ({"numeros_fora": ["V2"], "plataformas": ["shopee"]}, ["261130KQCTTCRB", "V3"]),
        (
            {"numeros": ["311299", "2000016301250687"], "numeros_fora": ["311299"]},
            ["2000016301250687"],
        ),
        ({"numeros_fora": []}, ["V2", "261130KQCTTCRB", "2000016301250687", "V3"]),
        ({"plataformas": ["shopee"], "situacoes": ["sem"], "q": "b007"}, ["V2"]),
        # 11/12/2026, a Data pelo "Dia do envio": só os pedidos enviados no período (o DaVinci manda
        # os números do SISTEMA), junto com os outros filtros; lista vazia = nenhum; o número da
        # conta não conta e a venda ainda sem pedido no sistema nunca passa.
        ({"enviados": ["311299", "310854", "999"]}, ["261130KQCTTCRB", "2000016301250687"]),
        ({"enviados": [311299]}, ["261130KQCTTCRB"]),
        ({"enviados": []}, []),
        ({"enviados": [""]}, []),
        ({"enviados": ["261130KQCTTCRB", "2000016301250687", "V2"]}, []),
        ({"enviados": ["311299", "310854"], "situacoes": [9]}, ["2000016301250687"]),
        ({"enviados": ["311299", "310854"], "situacoes": ["sem"]}, []),
        ({"enviados": ["311299", "310854"], "numeros": ["311299"]}, ["261130KQCTTCRB"]),
        ({"enviados": ["311299", "310854"], "numeros_fora": ["311299"]}, ["2000016301250687"]),
        # Junto com o dia da COMPRA (o ERP aceita os dois; a tela manda um ou o outro).
        ({"enviados": ["311299", "310854"], "data_de": "2026-11-30"}, []),
        ({"enviados": ["311299", "310854"], "data_ate": "2026-11-27"}, ["2000016301250687"]),
        ({"enviados": None}, ["V2", "261130KQCTTCRB", "2000016301250687", "V3"]),
    ],
)
def test_filters_hold_together_before_the_cut(base, body, expected):
    reply = lista(base, body)
    assert numbers(reply) == expected
    assert reply["total"] == len(expected)
    with base.connection() as db:
        assert [r["number"] for r in store_sales_filtros.filtered(db, body)] == expected


def test_total_is_what_passes_and_the_page_is_cut_after(base):
    reply = lista(base, {"situacoes": [6, 9, "sem"], "offset": 1, "limit": 2})
    assert reply["total"] == 4 and reply["offset"] == 1 and reply["limit"] == 2
    assert numbers(reply) == ["261130KQCTTCRB", "2000016301250687"]


# Qtd: the units of the sale (V2 has 2 of one item, 310854 two items of 1; the others, 1). The
# same quantity stays newest first, in both directions.
QTD_DESC = ["V2", "2000016301250687", "261130KQCTTCRB", "V3"]
QTD_ASC = ["261130KQCTTCRB", "V3", "V2", "2000016301250687"]


# 08/12/2026 (Marco, beside the Controle de Estoque list): the order asked by clicking the header.
@pytest.mark.parametrize(
    ("ordem", "expected"),
    [
        (None, ["V2", "261130KQCTTCRB", "2000016301250687", "V3"]),
        ("data_desc", ["V2", "261130KQCTTCRB", "2000016301250687", "V3"]),
        ("data_asc", ["V3", "2000016301250687", "261130KQCTTCRB", "V2"]),
        # 310854 and 311299; the two without the system's number go last, newest first.
        ("numero_asc", ["2000016301250687", "261130KQCTTCRB", "V2", "V3"]),
        ("numero_desc", ["261130KQCTTCRB", "2000016301250687", "V2", "V3"]),
        ("qtd_desc", QTD_DESC),
        ("qtd_asc", QTD_ASC),
    ],
)
def test_the_list_comes_in_the_order_asked(base, ordem, expected):
    reply = lista(base, {"situacoes": [6, 9, "sem"], "ordem": ordem})
    assert numbers(reply) == expected and reply["total"] == 4


def test_the_page_is_cut_after_the_order_and_the_search_by_number_follows_it(base):
    body = {"situacoes": [6, 9, "sem"], "ordem": "data_asc", "offset": 1, "limit": 2}
    assert numbers(lista(base, body)) == ["2000016301250687", "261130KQCTTCRB"]
    # A sale found only by its whole number (outside the filters) comes alone, as always.
    reply = lista(base, {"situacoes": [6], "q": "310854", "ordem": "data_asc"})
    assert numbers(reply) == ["2000016301250687"] and reply["fora_do_filtro"] == 1


# 09/12/2026 (Marco: Pedidos for the groups): the fence DaVinci asks for someone who is not an
# administrator. 311299 is of the .pi (team 2), 310854 and V2 are suitcases (310854 of team 1, V2
# of an account without a team) and V3 has a code of no tag.
@pytest.mark.parametrize(
    ("cerca", "expected"),
    [
        ({}, ["V2", "261130KQCTTCRB", "2000016301250687", "V3"]),
        ({"tags": ["pi"]}, ["261130KQCTTCRB"]),
        ({"tags": ["PI", "ra"]}, ["261130KQCTTCRB"]),
        ({"tags": ["mala"]}, ["V2", "2000016301250687"]),
        ({"tags": ["mala", "pi"]}, ["V2", "261130KQCTTCRB", "2000016301250687"]),
        ({"tags": ["mala"], "equipes": ["1"]}, ["2000016301250687"]),
        ({"equipes": ["2"]}, ["261130KQCTTCRB"]),
        ({"equipes": ["1", "2"]}, ["261130KQCTTCRB", "2000016301250687"]),
        ({"tags": ["sp"]}, []),
        ({"tags": []}, []),
        ({"equipes": []}, []),
    ],
)
def test_the_fence_holds_for_everything(base, cerca, expected):
    reply = lista(base, {"cerca": cerca})
    assert numbers(reply) == expected and reply["total"] == len(expected)
    with base.connection() as db:
        inside = store_sales_filtros.filtered(db, {"cerca": cerca})
    assert [r["number"] for r in inside] == expected


# 11/12/2026 (Eduardo: "travar nas 3"): the fence also carries the situations of the order the
# person reads (the warehouse staff: Em aberto 6, Em digitação 21, Em andamento 15). 311299 is
# Em aberto, 310854 is Atendido (9) and V2/V3 have no order in the system yet.
@pytest.mark.parametrize(
    ("cerca", "expected"),
    [
        ({"situacoes": ["6", "21", "15"]}, ["261130KQCTTCRB"]),
        ({"situacoes": [6, 21, 15]}, ["261130KQCTTCRB"]),
        ({"situacoes": ["9"]}, ["2000016301250687"]),
        ({"situacoes": ["6", "9"]}, ["261130KQCTTCRB", "2000016301250687"]),
        ({"situacoes": ["6", "21", "15"], "tags": ["pi"]}, ["261130KQCTTCRB"]),
        ({"situacoes": ["6", "21", "15"], "tags": ["mala"]}, []),
        ({"situacoes": ["9"], "tags": ["mala"], "equipes": ["1"]}, ["2000016301250687"]),
        ({"situacoes": ["21", "15"]}, []),
        ({"situacoes": []}, []),
        # None = every situation, also the sale without an order in the system (as before).
        ({"situacoes": None, "tags": ["mala"]}, ["V2", "2000016301250687"]),
    ],
)
def test_the_fence_of_situations_holds_for_everything(base, cerca, expected):
    reply = lista(base, {"cerca": cerca})
    assert numbers(reply) == expected and reply["total"] == len(expected)
    with base.connection() as db:
        inside = store_sales_filtros.filtered(db, {"cerca": cerca})
    assert [r["number"] for r in inside] == expected
    # The menu of situations only offers what the person reads.
    read = cerca["situacoes"]
    offered = {s["id"] for s in reply["opcoes"]["situacoes"]}
    assert read is None or offered <= {int(x) for x in read}


def test_o_menu_situacao_de_quem_tem_cerca_traz_as_situacoes_da_lista_inteira(base):
    """18/12/2026 (a thatcher, cerca de tag, abria a Pedidos sem "Em aberto" nem "Em digitação" no
    menu Situação: nenhum pedido das tags dela estava nelas; Eduardo, 17/12: "se marcar que é para
    ver é para ver"). Com cerca, o menu Situação traz as situações da lista inteira, as mesmas do
    administrador; o armazém (`cerca.situacoes`) só as dele, dessas. As outras opções (Contas,
    Equipes, Tags) seguem só o que a pessoa vê."""
    # Um pedido da .pi em Em digitação (21): fora da cerca da mala, como os 84 de outras tags no ar.
    sale(
        base,
        "shopee",
        VORTAN,
        "V4",
        "READY_TO_SHIP",
        [("dg090.pi", 1)],
        created="2026-11-28T10:00:00+00:00",
    )
    mirror(base, "V4", "311300", "21", [("dg090.pi", "1")])
    store_sales_filtros.forget()
    admin = lista(base, {})["opcoes"]
    assert admin["situacoes"] == [
        {"id": 9, "nome": "Atendido"},
        {"id": 6, "nome": "Em aberto"},
        {"id": 21, "nome": "Em digitação"},
    ]
    # Como a thatcher: a tag corta em Em aberto e Em digitação; nas outras ela vê todos.
    thatcher = {"cerca": {"tags": ["mala"], "sem_tag_nas_situacoes": ["9"]}}
    reply = lista(base, thatcher)
    assert numbers(reply) == ["V2", "2000016301250687"], "nenhum pedido dela em 6 nem em 21"
    assert reply["opcoes"]["situacoes"] == admin["situacoes"]
    # Marcar Em digitação não abre pedido de fora: a lista fica vazia, nunca com os dos outros.
    for situacao in (6, 21):
        marcada = lista(base, {**thatcher, "situacoes": [situacao]})
        assert marcada["items"] == [] and marcada["total"] == 0
    # As outras opções continuam só as do que ela vê (a vortan, da .pi, não aparece).
    assert [(c["plataforma"], c["nome"]) for c in reply["opcoes"]["contas"]] == [
        ("ML", "marquezini"),
        ("Shopee", "kfa"),
    ]
    assert reply["opcoes"]["equipes"] == ["1"]
    assert ".pi" not in reply["opcoes"]["tags"]
    assert "Celular" not in reply["opcoes"]["categorias"]
    # O armazém: das da lista inteira, só as dele — também sem pedido dele nelas (Em andamento,
    # que nenhum pedido tem agora, não aparece nem para o administrador).
    armazem = {"cerca": {"situacoes": ["6", "21", "15"], "tags": ["mala"]}}
    reply = lista(base, armazem)
    assert numbers(reply) == []
    assert reply["opcoes"]["situacoes"] == [
        {"id": 6, "nome": "Em aberto"},
        {"id": 21, "nome": "Em digitação"},
    ]
    assert reply["opcoes"]["contas"] == [] and reply["opcoes"]["equipes"] == []
    reply = lista(base, {"cerca": {"situacoes": ["9"], "tags": ["mala"]}})
    assert reply["opcoes"]["situacoes"] == [{"id": 9, "nome": "Atendido"}]
    # Sem cerca, como sempre.
    assert lista(base, {})["opcoes"] == admin


def test_numeros_da_cerca_are_the_numbers_the_list_of_the_person_shows(base):
    """17/12/2026 (revisão do Filtrar de quem só consulta): `numeros_da_cerca` (only DaVinci sends
    it: services/pedidos_consulta.numeros_da_lista_do_erp) answers, of the numbers asked (the
    system's or the marketplace's), those of a sale the fence leaves in the list, with the
    situation of THIS mirror (the warehouse's Monitorar and Envio follow the list, not DaVinci's
    copy). Nothing else: no filter of the screen, no page."""
    armazem = {"situacoes": ["6", "21", "15"], "tags": ["mala", "pi"]}
    asked = ["311299", "310854", "261130KQCTTCRB", "2000016301250687", "V2", "999999", ""]
    reply = lista(base, {"cerca": armazem, "numeros_da_cerca": asked, "situacoes": [9]})
    assert reply == {"numeros_da_cerca": ["261130KQCTTCRB", "311299"]}
    # Without the situations, the suitcase order (Atendido) and V2 (no order yet) come in.
    reply = lista(base, {"cerca": {"tags": ["mala", "pi"]}, "numeros_da_cerca": asked})
    assert reply["numeros_da_cerca"] == [
        "2000016301250687",
        "261130KQCTTCRB",
        "310854",
        "311299",
        "V2",
    ]
    # The situation is the one of this mirror: the order that changes comes in (and goes out).
    mirror(base, "2000016301250687", "310854", "15")
    store_sales_filtros.forget()
    reply = lista(base, {"cerca": armazem, "numeros_da_cerca": asked})
    assert reply["numeros_da_cerca"] == ["2000016301250687", "261130KQCTTCRB", "310854", "311299"]
    mirror(base, "261130KQCTTCRB", "311299", "9")
    store_sales_filtros.forget()
    reply = lista(base, {"cerca": armazem, "numeros_da_cerca": asked})
    assert reply["numeros_da_cerca"] == ["2000016301250687", "310854"]
    # No fence: every number a sale has; a malformed list is refused like the other filters.
    assert lista(base, {"numeros_da_cerca": ["V3", "nada"]})["numeros_da_cerca"] == ["V3"]
    with pytest.raises(ERPError):
        lista(base, {"numeros_da_cerca": "311299"})


def test_the_search_by_the_whole_number_does_not_go_around_the_situations_of_the_fence(base):
    armazem = {"situacoes": ["6", "21", "15"], "tags": ["mala", "pi"]}
    # 310854 is Atendido: outside the fence, by its number in the system or in the store.
    for q in ("310854", "2000016301250687", "V2"):
        reply = lista(base, {"q": q, "cerca": armazem})
        assert reply["items"] == [] and reply["total"] == 0 and reply["fora_do_filtro"] == 0
    # A filter of the screen never widens it.
    assert numbers(lista(base, {"situacoes": [9, "sem"], "cerca": armazem})) == []
    assert numbers(lista(base, {"situacoes": [6], "cerca": armazem})) == ["261130KQCTTCRB"]
    # The order that changes situation comes in (and goes out) on the next reading.
    mirror(base, "2000016301250687", "310854", "15")
    store_sales_filtros.forget()
    assert numbers(lista(base, {"cerca": armazem})) == ["261130KQCTTCRB", "2000016301250687"]
    mirror(base, "2000016301250687", "310854", "12")
    store_sales_filtros.forget()
    assert numbers(lista(base, {"cerca": armazem})) == ["261130KQCTTCRB"]


def test_the_search_by_the_whole_number_does_not_go_around_the_fence(base):
    # Without a fence, a sale of another situation is found by its whole number (30/11/2026).
    reply = lista(base, {"situacoes": [6], "q": "310854"})
    assert numbers(reply) == ["2000016301250687"] and reply["fora_do_filtro"] == 1
    # Inside the person's fence it still is; outside it, never.
    reply = lista(base, {"situacoes": [6], "q": "310854", "cerca": {"tags": ["mala"]}})
    assert numbers(reply) == ["2000016301250687"] and reply["fora_do_filtro"] == 1
    for cerca in ({"tags": ["pi"]}, {"equipes": ["2"]}, {"tags": ["mala"], "equipes": ["2"]}):
        reply = lista(base, {"situacoes": [6], "q": "310854", "cerca": cerca})
        assert reply["items"] == [] and reply["total"] == 0 and reply["fora_do_filtro"] == 0
        reply = lista(base, {"q": "2000016301250687", "cerca": cerca})
        assert reply["items"] == [] and reply["total"] == 0
    # The filters go on working inside the fence.
    reply = lista(base, {"situacoes": [6], "cerca": {"tags": ["mala", "pi"]}})
    assert numbers(reply) == ["261130KQCTTCRB"]


def test_os_enviados_so_estreitam_dentro_da_cerca(base):
    """11/12/2026, Data > "Dia do envio": os números dos enviados no período são um filtro como os
    outros. Rodam DEPOIS da cerca: nenhuma lista de números faz a pessoa ver pedido de fora."""
    todos = ["311299", "310854"]
    armazem = {"situacoes": ["6", "21", "15"], "tags": ["mala", "pi"]}
    # 310854 está em Atendido (9): fora da cerca do armazém, mesmo "enviado" no período.
    reply = lista(base, {"enviados": todos, "cerca": armazem})
    assert numbers(reply) == ["261130KQCTTCRB"] and reply["total"] == 1
    # Enviado no dia, mas de outra tag ou de outra equipe: não aparece.
    for cerca in ({"tags": ["pi"]}, {"equipes": ["2"]}, {"tags": ["mala"], "equipes": ["2"]}):
        reply = lista(base, {"enviados": ["310854"], "cerca": cerca})
        assert reply["items"] == [] and reply["total"] == 0 and reply["fora_do_filtro"] == 0
        with base.connection() as db:
            assert store_sales_filtros.filtered(db, {"enviados": ["310854"], "cerca": cerca}) == []
    # A cerca sozinha deixa mais do que a cerca com os enviados: o filtro só tira.
    so_a_cerca = numbers(lista(base, {"cerca": {"tags": ["mala", "pi"]}}))
    com_enviados = numbers(lista(base, {"enviados": todos, "cerca": {"tags": ["mala", "pi"]}}))
    assert so_a_cerca == ["V2", "261130KQCTTCRB", "2000016301250687"]
    assert com_enviados == ["261130KQCTTCRB", "2000016301250687"]
    # A busca pelo número inteiro acha o pedido fora dos enviados e avisa, como com os outros
    # filtros; fora da cerca, nunca.
    reply = lista(base, {"enviados": ["310854"], "q": "311299"})
    assert numbers(reply) == ["261130KQCTTCRB"] and reply["fora_do_filtro"] == 1
    reply = lista(base, {"enviados": ["310854"], "q": "311299", "cerca": {"tags": ["mala"]}})
    assert reply["items"] == [] and reply["total"] == 0 and reply["fora_do_filtro"] == 0
    # As opções dos menus não dependem do filtro (com e sem a cerca).
    assert lista(base, {"enviados": []})["opcoes"] == lista(base, {})["opcoes"]
    com, sem = {"enviados": [], "cerca": armazem}, {"cerca": armazem}
    assert lista(base, com)["opcoes"] == lista(base, sem)["opcoes"]
    # A página é cortada depois do filtro: o total é o que passa.
    reply = lista(base, {"enviados": todos, "offset": 1, "limit": 1})
    assert numbers(reply) == ["2000016301250687"] and reply["total"] == 2 and reply["offset"] == 1
    reply = lista(base, {"enviados": todos, "ordem": "numero_asc", "limit": 1})
    assert numbers(reply) == ["2000016301250687"] and reply["total"] == 2


def test_o_teto_dos_enviados_e_maior_que_o_dos_outros_filtros(base):
    """Um período do envio traz muito mais números do que qualquer outro filtro manda."""
    assert store_sales_filtros.MAX_ENVIADOS > store_sales_filtros.MAX_LIST
    muitos = [str(n) for n in range(400000, 400000 + store_sales_filtros.MAX_LIST + 1)]
    reply = lista(base, {"enviados": muitos + ["311299"]})
    assert numbers(reply) == ["261130KQCTTCRB"] and reply["total"] == 1
    with pytest.raises(ERPError) as refused:
        lista(base, {"numeros": muitos})  # os outros continuam no teto de sempre
    assert refused.value.code == "filtro_invalido"
    demais = ["1"] * (store_sales_filtros.MAX_ENVIADOS + 1)
    with pytest.raises(ERPError) as refused:
        lista(base, {"enviados": demais})
    assert refused.value.status == 422 and refused.value.code == "filtro_invalido"
    assert refused.value.message == "Filtro inválido: enviados."


def test_the_fence_reads_the_codes_the_order_has_in_the_system_and_the_center_of_a_z(erp):
    catalog(erp)
    account(erp, "shopee", VORTAN, "vortan")
    # The system's order has the .ra code; the store's sale still says the .pi one.
    sale(erp, "shopee", VORTAN, "TROCA", "READY_TO_SHIP", [("dg090.pi", 1)])
    mirror(erp, "TROCA", "311500", "6", [("dg090.ra", "1")])
    # A z without a tag is of the used ones, unless its Centro de custo says Mala.
    sale(erp, "shopee", VORTAN, "SALVADO", "READY_TO_SHIP", [("z2837", 1)])
    assert numbers(lista(erp, {"cerca": {"tags": ["ra"]}})) == ["TROCA"]
    assert numbers(lista(erp, {"cerca": {"tags": ["pi"]}})) == []
    assert numbers(lista(erp, {"cerca": {"tags": ["us"]}})) == ["SALVADO"]
    centro = {"tags": ["mala"], "z_centro": {"z2837": "mala"}}
    assert numbers(lista(erp, {"cerca": centro})) == ["SALVADO"]
    assert numbers(lista(erp, {"cerca": {"tags": ["us"], "z_centro": {"z2837": "mala"}}})) == []


@pytest.mark.parametrize(
    "body",
    [
        {"cerca": "pi"},
        {"cerca": ["pi"]},
        {"cerca": {"tags": "pi"}},
        {"cerca": {"equipes": "1"}},
        {"cerca": {"tags": [True]}},
        {"cerca": {"z_centro": "mala"}},
        {"cerca": {"situacoes": "6"}},
        {"cerca": {"situacoes": ["sem"]}},
        {"cerca": {"situacoes": ["6", "em aberto"]}},
        {"cerca": {"situacoes": [True]}},
        {"ordem": "cliente_asc"},
        {"ordem": "DATA_ASC"},
        {"ordem": 1},
        {"ordem": ["data_asc"]},
        {"limit": 101},
        {"limit": 0},
        {"offset": -1},
        {"situacoes": ["aberto"]},
        {"data_de": "29/11/2026"},
        {"plataformas": "ml"},
        {"contas": ["shopee"]},
        {"q": "x" * 301},
        {"listas_skus": ["a"]},
        {"chamado": ["1"]},
        {"enviados": "311299"},
        {"enviados": [True]},
        {"enviados": [{"numero": "311299"}]},
        {"enviados": {"311299": True}},
        # O dia que a Data filtra nunca chega ao ERP: um período do envio lido como o da compra
        # mostraria o dia errado sem avisar.
        {"data_por": "envio"},
        {"data_por": "compra"},
        {"data_por": "envio", "enviados": ["311299"]},
        {"data_por": "envio", "data_de": "2026-11-29"},
    ],
)
def test_bad_filters_are_refused(base, body):
    with pytest.raises(ERPError) as refused:
        lista(base, body)
    assert refused.value.status == 422 and refused.value.code == "filtro_invalido"


def test_copies_have_team_by_the_account_linked_to_the_store_code(erp):
    reference(
        erp,
        "orders",
        [
            {
                "id": "t1",
                "number": "303455",
                "store_number": "PO-029-08888714599033690",
                "situation": "6",
                "store": "205925390",
                "date": "2026-11-09T03:00:00+00:00",
                "total": "47.93",
                "items": [{"sku": "a001.pi", "quantity": 2, "unit_price": "20"}],
            }
        ],
    )
    reference(
        erp,
        "stores",
        [
            {
                "id": "s1",
                "bling_store_id": "205925390",
                "integration_id": VORTAN,
                "name": "Temu Barbosa",
            }
        ],
    )
    reference(erp, "teams", [{"id": VORTAN, "team": "3"}])
    catalog(erp)
    (copy,) = lista(erp, {"equipes": ["3"]})["items"]
    assert copy["source"] == "bling_copy" and copy["equipe"] == "3"
    assert copy["data"] == "09/11/2026"
    assert copy["plataforma"] == "Temu" and copy["status_nome"] == ""
    assert copy["itens"][0]["nome"] == "Fone Bluetooth A001" and copy["itens"][0]["tag"] == ".pi"
    assert copy["etiqueta"] == "aguardando"
    assert lista(erp, {"q": "fone"})["total"] == 1


def test_sales_kept_from_a_copy_are_copies_too(erp):
    """A sale the ERP keeps as read from a copy (Bling's — BLING_COPY — or UpSeller's export —
    UPSELLER_COPY) comes without `source`, as always, but it is a copy: `copia` says so (no label,
    tracking or change from the ERP: it does not read that account). Bling's hourly copy too."""
    catalog(erp)
    account(erp, "shopee", VORTAN, "vortan")
    sale(erp, "temu", "205925390", "PO-211-123", "BLING_COPY", [("dg090.pi", 1)])
    mirror(erp, "PO-211-123", "311500", "6")
    sale(erp, "shein", "998877", "GSH0001", "UPSELLER_COPY", [("a001.pi", 1)])
    sale(erp, "shopee", VORTAN, "261130KQCTTCRB", "READY_TO_SHIP", [("dg090.pi", 1)])
    reference(
        erp,
        "orders",
        [
            {
                "id": "t1",
                "number": "303455",
                "store_number": "PO-029-08888714599033690",
                "situation": "15",
                "store": "205925390",
                "date": "2026-11-09T03:00:00+00:00",
                "total": "47.93",
                "items": [{"sku": "a001.pi", "quantity": 1}],
            }
        ],
    )
    rows = {s["number"]: s for s in lista(erp)["items"]}
    assert {n: (s.get("source"), s["copia"]) for n, s in rows.items()} == {
        "PO-211-123": (None, True),
        "GSH0001": (None, True),
        "261130KQCTTCRB": (None, False),
        "PO-029-08888714599033690": ("bling_copy", True),
    }
    assert rows["PO-211-123"]["status"] == "Cópia do Bling"
    assert rows["GSH0001"]["status"] == "Cópia do UpSeller"


# ---------------------------------------------------------------- the label rule


def one_sale(erp, channel, status, *, situation="6", fulfilled_by=None, store=VORTAN):
    catalog(erp)
    account(erp, channel, store, "conta")
    sale(erp, channel, store, "P1", status, [("dg090.pi", 1)], fulfilled_by=fulfilled_by)
    if situation is not None:
        mirror(erp, "P1", "400001", situation)


@pytest.mark.parametrize(
    ("channel", "status", "situation", "extra", "expected"),
    [
        ("shopee", "READY_TO_SHIP", "6", None, "aguardando"),
        ("shopee", "READY_TO_SHIP", "21", None, "disponivel"),
        ("shopee", "PROCESSED", "6", None, "disponivel"),
        ("tiktok", "AWAITING_COLLECTION", "6", None, "disponivel"),
        ("tiktok", "AWAITING_SHIPMENT", "6", None, "aguardando"),
        ("shopee", "READY_TO_SHIP", "9", None, None),
        ("shopee", "READY_TO_SHIP", "15", None, None),
        ("shopee", "SHIPPED", "6", None, None),
        ("shopee", "COMPLETED", "6", None, None),
        ("shopee", "CANCELLED", "6", None, None),
        ("shopee", "IN_CANCEL", "6", None, None),
        ("shopee", "TO_RETURN", "6", None, None),
        ("shopee", "UNPAID", "6", None, None),
        ("tiktok", "IN_TRANSIT", "6", None, None),
        ("amazon", "UNSHIPPED", "6", "full", None),
        ("amazon", "UNSHIPPED", "6", None, "aguardando"),
        ("shopee", "READY_TO_SHIP", "6", "tracking", "disponivel"),
        ("shopee", "READY_TO_SHIP", "6", "label", "disponivel"),
        ("shopee", "READY_TO_SHIP", "6", "object13", "disponivel"),
        ("shopee", "READY_TO_SHIP", "6", "object_posted", None),
        ("shopee", "READY_TO_SHIP", "6", "object_cancelled", "aguardando"),
        ("ml", "paid", "6", "ml_shipped", None),
        ("ml", "paid", "6", "ml_full", None),
        ("ml", "paid", "6", "ml_ready", "disponivel"),
        ("shopee", "READY_TO_SHIP", None, None, "aguardando"),
        ("shopee", "SHIPPED", None, None, None),
        ("magalu", "SHIPPED", None, None, None),
        ("magalu", "APPROVED", None, None, "aguardando"),
    ],
)
def test_label_rule_of_the_preview(erp, channel, status, situation, extra, expected):
    one_sale(
        erp,
        channel,
        status,
        situation=situation,
        fulfilled_by="AMAZON" if extra == "full" else None,
    )
    if extra == "tracking":
        tracking(erp, channel, VORTAN, "P1", tracking_number="BR1")
    elif extra == "label":
        label(erp, channel, VORTAN, "P1")
    elif extra == "object13":
        bling_object(erp, "P1", 13)
    elif extra == "object_posted":
        bling_object(erp, "P1", 0, "QQ1BR")
    elif extra == "object_cancelled":
        bling_object(erp, "P1", 0, "QQ2BR", "Objeto cancelado")
    elif extra == "ml_shipped":
        tracking(erp, "ml", VORTAN, "P1", status="shipped", tracking_number="")
    elif extra == "ml_full":
        tracking(erp, "ml", VORTAN, "P1", status="ready_to_ship", carrier="fulfillment")
    elif extra == "ml_ready":
        tracking(erp, "ml", VORTAN, "P1", status="ready_to_ship", tracking_number="MEL9")
    (row,) = lista(erp)["items"]
    assert row["etiqueta"] == expected
    if extra == "object_cancelled":
        assert row["rastreio"] is None  # a cancelled object does not count


# ---------------------------------------------------------------- kept rows and only reading


def test_rows_follow_every_new_reading(base):
    assert lista(base, {"situacoes": [6]})["total"] == 1
    mirror(base, "V2", "311300", "6")
    assert numbers(lista(base, {"situacoes": [6]})) == ["V2", "261130KQCTTCRB"]
    label(base, "shopee", VORTAN, "261130KQCTTCRB")
    assert lista(base, {"etiqueta": ["aguardando"]})["total"] == 0
    tracking(base, "shopee", SEM_EQUIPE, "V2", tracking_number="BR77")
    assert numbers(lista(base, {"rastreio": ["com"]})) == ["V2", "2000016301250687"]
    sale(base, "shopee", VORTAN, "261130KQCTTCRB", "SHIPPED", [("dg090.pi+a001.pi", 1)], version=1)
    assert lista(base, {"q": "311299"})["items"][0]["status_nome"] == "Enviado"
    buyer(base, "shopee", SEM_EQUIPE, "V2", "José Ninguém", "20000000")
    assert numbers(lista(base, {"q": "jose ninguem"})) == ["V2"]
    with base.connection() as db:
        db.execute("UPDATE products SET name='Kit Doogee renomeado' WHERE sku='dg090.pi+a001.pi'")
    assert lista(base, {"q": "renomeado"})["total"] == 1
    reference(base, "teams", [{"id": SEM_EQUIPE, "team": "3"}])
    assert numbers(lista(base, {"equipes": ["3"]})) == ["V2", "V3"]


def test_listing_writes_nothing(base):
    with base.connection() as db:
        before = db.total_changes
        lista_reply = store_sales_filtros.lista(db, {"situacoes": [6, "sem"]})
        store_sales.listing(db, "", 0, 50, 6)
        assert db.total_changes == before
        assert lista_reply["total"] == 3


def app_with_one_sale(tmp_path, monkeypatch):
    """The ERP app in consulta (the real base while the system owns it), with the 311299 sale."""
    monkeypatch.setenv(consulta.ENV, "1")
    c = TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765")
    return c


def one_sale_in(c):
    erp = c.app.state.erp
    erp.command("seed", "demo.seed", {})
    catalog(erp)
    account(erp, "shopee", VORTAN, "vortan")
    sale(erp, "shopee", VORTAN, "261130KQCTTCRB", "READY_TO_SHIP", [("dg090.pi+a001.pi", 1)])


def test_route_of_the_list_answers_while_in_consulta(tmp_path, monkeypatch):
    with app_with_one_sale(tmp_path, monkeypatch) as c:
        one_sale_in(c)
        reply = c.post("/api/erp-local/store-sales/lista", json={"q": "a001"}, headers=LOCAL)
        assert reply.status_code == 200, reply.text
        assert reply.json()["total"] == 1 and reply.json()["opcoes"]["tags"] == [".pi"]
        assert c.post("/api/erp-local/store-sales/lista", headers=LOCAL).status_code == 200
        refused = c.post("/api/erp-local/store-sales/lista", json={"limit": 500}, headers=LOCAL)
        assert refused.status_code == 422 and refused.json()["code"] == "filtro_invalido"
        old = c.get("/api/erp-local/store-sales", params={"q": "261130"}).json()
        assert old["total"] == 1 and old["items"][0]["itens"][0]["tag"] == ".pi"
    assert "/api/erp-local/store-sales/lista" in consulta.READ_POSTS


def test_a_rota_da_lista_aceita_o_corpo_com_os_enviados_de_um_periodo_longo(tmp_path, monkeypatch):
    """11/12/2026: os enviados de 92 dias passam dos 256 KB do limite geral dos POSTs do ERP (cada
    número são uns 9 bytes). A lista e o Excel, que só leem, aceitam até 2 MB; o resto, não."""
    with app_with_one_sale(tmp_path, monkeypatch) as c:
        one_sale_in(c)
        mirror(c.app.state.erp, "261130KQCTTCRB", "311299", "6", [("dg090.pi+a001.pi", "1")])
        store_sales_filtros.forget()
        muitos = [str(n) for n in range(400000, 400000 + store_sales_filtros.MAX_ENVIADOS - 1)]
        corpo = {"enviados": [*muitos, "311299"]}
        assert len(json.dumps(corpo, separators=(",", ":"))) > 256_000
        reply = c.post("/api/erp-local/store-sales/lista", json=corpo, headers=LOCAL)
        assert reply.status_code == 200, reply.text[:200]
        assert [s["bling_number"] for s in reply.json()["items"]] == ["311299"]
        fora = c.post("/api/erp-local/store-sales/lista", json={"enviados": muitos}, headers=LOCAL)
        assert fora.status_code == 200 and fora.json()["total"] == 0
        planilha = c.post(
            "/api/erp-local/store-sales/excel",
            json={"colunas": ["data"], **corpo},
            headers=LOCAL,
        )
        assert planilha.status_code == 200, planilha.text[:200]
        # Acima do teto dos enviados: recusa com o nome do filtro, não com "acima do limite".
        demais = c.post(
            "/api/erp-local/store-sales/lista",
            json={"enviados": [*muitos, "311299", "1"]},
            headers=LOCAL,
        )
        assert demais.status_code == 422 and demais.json()["code"] == "filtro_invalido"
        # O limite geral continua valendo para as outras rotas.
        outra = c.post("/api/erp-local/store-sales/tracking", json=corpo, headers=LOCAL)
        assert outra.status_code == 413 and outra.json()["code"] == "payload_too_large"


# ---------------------------------------------------------------- M-758 / M-773 (Prévia 144)


def plataformas(erp, rows):
    """O cadastro Plataforma (M-756) na cópia de leitura do ERP: reference_rows kind='plataformas'.
    Como a cópia de verdade (ReferenceStore.replace): substitui a anterior inteira e grava a marca
    nova em reference_meta."""
    reference(erp, "plataformas", [])
    with erp.connection() as db:
        db.execute("DELETE FROM reference_rows WHERE kind='plataformas'")
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_meta"
            " (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT)"
        )
        db.execute(
            "INSERT OR REPLACE INTO reference_meta VALUES (1, ?)",
            (json.dumps({"digest": json.dumps(rows)}),),
        )
    reference(
        erp,
        "plataformas",
        [
            {"id": c, "codigo": c, "nome": n, "ordem": i + 1, "simbolo": ""}
            for i, (c, n) in enumerate(rows)
        ],
    )


def test_m758_o_nome_e_o_filtro_vem_do_cadastro_e_o_valor_continua_o_codigo(base):
    plataformas(base, [("ml", "Mercado Livre Oficial"), ("shopee", "Shopee"), ("teste", "Zeta")])
    reply = lista(base, {})
    assert {(r["channel"], r["plataforma"]) for r in reply["items"]} == {
        ("ml", "Mercado Livre Oficial"),
        ("shopee", "Shopee"),
    }
    # As do cadastro (também a de teste, sem pedido), A–Z pelo Nome; o valor é o código.
    assert reply["opcoes"]["plataformas"] == [
        {"id": "ml", "nome": "Mercado Livre Oficial"},
        {"id": "shopee", "nome": "Shopee"},
        {"id": "teste", "nome": "Zeta"},
    ]
    assert [c["plataforma"] for c in reply["opcoes"]["contas"]] == [
        "Mercado Livre Oficial",
        "Shopee",
        "Shopee",
    ]
    # O cadastro inteiro vai junto (a tela dá o Nome por ele, também no modo consulta).
    assert [(p["codigo"], p["nome"]) for p in reply["plataformas_cadastro"]] == [
        ("ml", "Mercado Livre Oficial"),
        ("shopee", "Shopee"),
        ("teste", "Zeta"),
    ]
    # O filtro continua pelo código: os mesmos pedidos de antes.
    assert numbers(lista(base, {"plataformas": ["ml"]})) == ["2000016301250687"]
    assert numbers(lista(base, {"plataformas": ["teste"]})) == []


def test_m758_canal_fora_do_cadastro_continua_no_filtro_com_o_nome_de_hoje(base):
    # O cadastro sem a Shopee: os pedidos dela aparecem com o código e ela fica no filtro (nada
    # some).
    plataformas(base, [("ml", "ML")])
    reply = lista(base, {})
    assert reply["opcoes"]["plataformas"] == [
        {"id": "ml", "nome": "ML"},
        {"id": "shopee", "nome": "shopee"},
    ]
    assert {r["plataforma"] for r in reply["items"] if r["channel"] == "shopee"} == {"shopee"}
    assert len(numbers(lista(base, {"plataformas": ["shopee"]}))) == 3


def test_m758_renomear_no_cadastro_muda_o_nome_sem_publicar(base):
    plataformas(base, [("ml", "ML"), ("shopee", "Shopee")])
    antes = lista(base, {})
    assert {r["plataforma"] for r in antes["items"] if r["channel"] == "ml"} == {"ML"}
    plataformas(base, [("ml", "Mercado Livre"), ("shopee", "Shopee")])
    depois = lista(base, {})
    # A linha guardada do build anterior é refeita: o nome é parte do que ela mostra.
    assert {r["plataforma"] for r in depois["items"] if r["channel"] == "ml"} == {"Mercado Livre"}
    assert {"id": "ml", "nome": "Mercado Livre"} in depois["opcoes"]["plataformas"]
    assert numbers(depois) == numbers(antes) and depois["total"] == antes["total"]


def test_m758_com_cerca_o_filtro_tambem_e_o_do_cadastro(base):
    plataformas(base, [("ml", "ML"), ("shopee", "Shopee")])
    reply = lista(base, {"cerca": {"equipes": ["2"]}})
    assert numbers(reply) == ["261130KQCTTCRB"]
    assert reply["opcoes"]["plataformas"] == [
        {"id": "ml", "nome": "ML"},
        {"id": "shopee", "nome": "Shopee"},
    ]
    # As contas continuam só as que a pessoa vê.
    assert [c["nome"] for c in reply["opcoes"]["contas"]] == ["vortan"]


def test_m773_o_painel_do_pedido_mostra_o_nome_do_cadastro(base):
    from app.erp_local import store_sales_resumo

    plataformas(base, [("ml", "Mercado Livre Oficial"), ("shopee", "Shopee")])
    with base.connection() as db:
        aberto = store_sales_resumo.resumo(db, "ml", MARQUEZINI, "2000016301250687")
    assert (aberto["channel"], aberto["plataforma"]) == ("ml", "Mercado Livre Oficial")
    plataformas(base, [("ml", "ML")])
    with base.connection() as db:
        fora = store_sales_resumo.resumo(db, "shopee", VORTAN, "261130KQCTTCRB")
    # Fora do cadastro: o código, como antes.
    assert (fora["channel"], fora["plataforma"]) == ("shopee", "shopee")


# ---------------------------------------------------------------- M-908 (Prévia 163, A de 6)


SEM_PREVISAO = {"vencida": 0, "hoje": 0, "amanha": 0, "depois": 0, "sem": 0}


def relogio(monkeypatch, momento):
    """O relógio do servidor parado em `momento` (ISO com fuso)."""
    parado = datetime.fromisoformat(momento)

    class Parado(datetime):
        @classmethod
        def now(cls, tz=None):
            return parado.astimezone(tz)

    monkeypatch.setattr(store_sales_filtros, "datetime", Parado)


@pytest.fixture
def prazos(erp, monkeypatch):
    """Seis vendas inventadas, vistas em 15/12/2026: uma para cada grupo da Previsão de entrega
    (a HOJE vence às 23:59 de Brasília, já dia 16 no horário da loja), e mais uma Atendida."""
    relogio(monkeypatch, "2026-12-15T10:00:00-03:00")
    catalog(erp)
    account(erp, "shopee", VORTAN, "vortan")
    for i, (number, total, promised, situation) in enumerate(
        [
            ("ONTEM", "500.00", "2026-12-15T02:59:59+00:00", "6"),
            ("HOJE", "1000.00", "2026-12-16T02:59:59+00:00", "6"),
            ("AMANHA", "1000.01", "2026-12-16T18:00:00+00:00", "6"),
            ("DEPOIS", "999.99", "2026-12-17T18:00:00+00:00", "6"),
            ("SEM", "2500.00", None, "6"),
            ("ATENDIDA", "80.00", "2026-12-30T18:00:00+00:00", "9"),
        ]
    ):
        sale(
            erp,
            "shopee",
            VORTAN,
            number,
            "READY_TO_SHIP",
            [("dg090.pi", 1)],
            created=f"2026-12-1{4 - i // 2}T1{5 - i}:00:00+00:00",
            total=total,
            deliver_by=promised,
        )
        mirror(erp, number, str(400001 + i), situation)
    return erp


TODAS = ["ONTEM", "HOJE", "AMANHA", "DEPOIS", "SEM", "ATENDIDA"]


def maior(valor):
    return {"total": {"op": "maior", "valor": valor}}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({}, TODAS),
        ({"total": None, "previsao": None}, TODAS),
        ({"total": {"op": "igual", "valor": "1000.00"}}, ["HOJE"]),
        ({"total": {"op": "igual", "valor": 1000}}, ["HOJE"]),
        (maior("1000.00"), ["AMANHA", "SEM"]),
        ({"total": {"op": "menor", "valor": "1000.00"}}, ["ONTEM", "DEPOIS", "ATENDIDA"]),
        (maior("0"), TODAS),
        ({"total": {"op": "menor", "valor": "0"}}, []),
        # Junto com os outros filtros.
        ({**maior("90"), "situacoes": [9]}, []),
        ({"total": {"op": "menor", "valor": "1000.00"}, "situacoes": [9]}, ["ATENDIDA"]),
        ({"previsao": {"grupos": ["vencida"]}}, ["ONTEM"]),
        ({"previsao": {"grupos": ["hoje"], "de": None, "ate": None}}, ["HOJE"]),
        ({"previsao": {"grupos": ["amanha"]}}, ["AMANHA"]),
        ({"previsao": {"grupos": ["depois"]}}, ["DEPOIS", "ATENDIDA"]),
        ({"previsao": {"grupos": ["sem"]}}, ["SEM"]),
        ({"previsao": {"grupos": ["hoje", "amanha"]}}, ["HOJE", "AMANHA"]),
        ({"previsao": {"grupos": ["vencida", "hoje", "amanha", "depois", "sem"]}}, TODAS),
        ({"previsao": {"grupos": []}}, []),
        ({"previsao": {"grupos": None, "de": "", "ate": ""}}, TODAS),
        ({"previsao": {}}, TODAS),
        # De/Até: o dia em Brasília, as duas pontas dentro; sem previsão não passa.
        ({"previsao": {"de": "2026-12-15", "ate": "2026-12-16"}}, ["HOJE", "AMANHA"]),
        ({"previsao": {"de": "2026-12-17"}}, ["DEPOIS", "ATENDIDA"]),
        ({"previsao": {"ate": "2026-12-14"}}, ["ONTEM"]),
        ({"previsao": {"de": "2026-12-16", "ate": "2026-12-15"}}, []),
        # Os grupos e as datas valem juntos.
        ({"previsao": {"grupos": ["hoje", "depois"], "ate": "2026-12-20"}}, ["HOJE", "DEPOIS"]),
        ({"previsao": {"grupos": ["sem"], "de": "2026-12-01"}}, []),
        ({**maior("999.99"), "previsao": {"grupos": ["hoje", "depois"]}}, ["HOJE"]),
    ],
)
def test_m908_total_e_previsao_filtram_a_lista_inteira(prazos, body, expected):
    reply = lista(prazos, body)
    assert numbers(reply) == expected and reply["total"] == len(expected)
    with prazos.connection() as db:
        assert [r["number"] for r in store_sales_filtros.filtered(db, body)] == expected
    # O total é contado antes do corte da página.
    assert lista(prazos, {**body, "limit": 1})["total"] == len(expected)


@pytest.mark.parametrize(
    ("nome", "valor"),
    [
        ("total", "1000"),
        ("total", ["maior", "1000"]),
        ("total", {}),
        ("total", {"op": "maior"}),
        ("total", {"valor": "1000.00"}),
        ("total", {"op": "maior que", "valor": "1000.00"}),
        ("total", {"op": ["maior"], "valor": "1000.00"}),
        ("total", {"op": "maior", "valor": "1.000,00"}),
        ("total", {"op": "maior", "valor": "1000,00"}),
        ("total", {"op": "maior", "valor": "-1"}),
        ("total", {"op": "maior", "valor": -1}),
        ("total", {"op": "maior", "valor": ""}),
        ("total", {"op": "maior", "valor": None}),
        ("total", {"op": "maior", "valor": True}),
        ("total", {"op": "maior", "valor": "NaN"}),
        ("total", {"op": "maior", "valor": "Infinity"}),
        ("previsao", "hoje"),
        ("previsao", ["hoje"]),
        ("previsao", {"grupos": "hoje"}),
        ("previsao", {"grupos": ["ontem"]}),
        ("previsao", {"grupos": [True]}),
        ("previsao", {"grupos": ["hoje", {"a": 1}]}),
        ("previsao", {"de": "15/12/2026"}),
        ("previsao", {"ate": "2026-02-30"}),
        ("previsao", {"grupos": ["hoje"], "ate": 5}),
    ],
)
def test_m908_filtro_torto_e_recusado_com_o_nome_dele(prazos, nome, valor):
    """Nunca com o nome de outro filtro ("de", "grupos"), nem ignorado em silêncio."""
    with pytest.raises(ERPError) as refused:
        lista(prazos, {nome: valor})
    assert refused.value.status == 422 and refused.value.code == "filtro_invalido"
    assert refused.value.message == f"Filtro inválido: {nome}."


def test_m908_venda_sem_total_nao_passa_em_nenhum_dos_tres(prazos):
    with prazos.connection() as db:
        linhas = {r["number"]: r for r in store_sales_filtros.rows(db)["rows"]}
    linhas["HOJE"]["total"], linhas["SEM"]["total"] = None, ""
    for op in ("igual", "maior", "menor"):
        achados = numbers(lista(prazos, {"total": {"op": op, "valor": "1000.00"}}))
        assert not {"HOJE", "SEM"} & set(achados)
    assert numbers(lista(prazos)) == TODAS


def test_m908_as_contagens_vem_sempre_e_ignoram_a_propria_previsao(prazos):
    tudo = {"vencida": 1, "hoje": 1, "amanha": 1, "depois": 2, "sem": 1}
    assert lista(prazos)["contagens"] == {"previsao": tudo}
    # O menu mostra todos os grupos, com qualquer marcação e qualquer De/Até, e não a página.
    for previsao in (
        {"grupos": ["hoje"]},
        {"grupos": []},
        {"de": "2026-12-16"},
        {"grupos": ["sem"], "ate": "2026-12-01"},
    ):
        assert lista(prazos, {"previsao": previsao, "limit": 1})["contagens"]["previsao"] == tudo
    # Os OUTROS filtros contam: a situação, o Total e a cerca da pessoa.
    aberto = lista(prazos, {"situacoes": [6], "previsao": {"grupos": ["hoje"]}})
    assert aberto["total"] == 1 and aberto["contagens"]["previsao"] == {**tudo, "depois": 1}
    caro = lista(prazos, {**maior("1000.00"), "previsao": {"grupos": ["hoje"]}})
    assert caro["total"] == 0
    assert caro["contagens"]["previsao"] == {**SEM_PREVISAO, "amanha": 1, "sem": 1}
    for cerca, esperado in (
        ({"situacoes": ["9"]}, {**SEM_PREVISAO, "depois": 1}),
        ({"tags": ["mala"]}, SEM_PREVISAO),
    ):
        assert lista(prazos, {"cerca": cerca})["contagens"]["previsao"] == esperado
    # A soma dos grupos é o total da lista sem o filtro da Previsão.
    assert sum(tudo.values()) == lista(prazos)["total"]


def test_m908_o_achado_so_pelo_numero_nao_entra_na_contagem(prazos):
    reply = lista(prazos, {"situacoes": [6], "q": "400006"})
    assert numbers(reply) == ["ATENDIDA"] and reply["fora_do_filtro"] == 1
    assert reply["contagens"]["previsao"] == SEM_PREVISAO
    # Fora só da Previsão: aparece avisado, e o menu conta o grupo dele.
    reply = lista(prazos, {"q": "400006", "previsao": {"grupos": ["hoje"]}})
    assert numbers(reply) == ["ATENDIDA"] and reply["fora_do_filtro"] == 1
    assert reply["contagens"]["previsao"] == {**SEM_PREVISAO, "depois": 1}


def test_m908_a_contagem_muda_quando_o_dia_vira(prazos, monkeypatch):
    with prazos.connection() as db:
        antes = store_sales_filtros.rows(db)
    amanha = {"previsao": {"grupos": ["amanha"]}}
    assert numbers(lista(prazos, amanha)) == ["AMANHA"]
    # 23:30 em Brasília já é dia 16 em UTC: aqui ainda é dia 15.
    relogio(monkeypatch, "2026-12-16T02:30:00+00:00")
    assert numbers(lista(prazos, amanha)) == ["AMANHA"]
    relogio(monkeypatch, "2026-12-16T03:00:00+00:00")
    reply = lista(prazos, amanha)
    assert numbers(reply) == ["DEPOIS"]
    assert reply["contagens"]["previsao"] == {
        "vencida": 2,
        "hoje": 1,
        "amanha": 1,
        "depois": 1,
        "sem": 1,
    }
    with prazos.connection() as db:
        assert store_sales_filtros.rows(db) is antes, "as linhas guardadas são as mesmas"


def test_m908_sem_filtro_novo_a_lista_sai_igual_e_o_dia_nao_sai_na_linha(prazos):
    for body in ({}, {"situacoes": [6], "ordem": "numero_desc"}, {"q": "400002"}, {"limit": 2}):
        sem, nulos = lista(prazos, body), lista(prazos, {**body, "total": None, "previsao": None})
        assert sem == nulos
        assert set(sem) == {
            "items",
            "total",
            "fora_do_filtro",
            "offset",
            "limit",
            "situations",
            "opcoes",
            "contagens",
            "plataformas_cadastro",
            "equipes_cadastro",
        }
    (item,) = lista(prazos, {"q": "400002"})["items"]
    assert item["previsao_entrega"] == "15/12/2026"
    assert not [k for k in item if k.startswith("_")]


# ---------------------------------------------------------------- M-909 (Prévia 163, B de 6)

PI_, MALAS_ = "261130KQCTTCRB", "2000016301250687"  # 311299 e 310854 no sistema


def sim_nao(quer, *numeros, chave="reembolso"):
    return {"sim_nao": {chave: {"numeros": list(numeros), "quer": quer}}}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"sim_nao": None, "status_plataforma": None}, ["V2", PI_, MALAS_, "V3"]),
        ({"sim_nao": {}}, ["V2", PI_, MALAS_, "V3"]),
        ({"sim_nao": {"reembolso": None}}, ["V2", PI_, MALAS_, "V3"]),
        # O número do sistema ou o da plataforma, tanto faz.
        (sim_nao("sim", "311299", MALAS_, "999"), [PI_, MALAS_]),
        (sim_nao("sim", 311299), [PI_]),
        (sim_nao("nao", "311299", MALAS_, "999"), ["V2", "V3"]),
        (sim_nao(None, "311299"), ["V2", PI_, MALAS_, "V3"]),
        (sim_nao("nenhum", "311299"), []),
        (sim_nao("sim"), []),
        (sim_nao("nao"), ["V2", PI_, MALAS_, "V3"]),
        # Um número vazio não é de ninguém (V2 e V3 não têm número no sistema).
        (sim_nao("sim", "", " "), []),
        # Só o número da plataforma no reembolso e só o do sistema no vídeo: é o mesmo pedido.
        (
            {
                "sim_nao": {
                    "reembolso": {"numeros": [PI_, "V2"], "quer": "sim"},
                    "video_envio": {"numeros": ["311299", "310854"], "quer": "sim"},
                }
            },
            [PI_],
        ),
        (
            {
                "sim_nao": {
                    "video_devolucao": {"numeros": ["311299"], "quer": "nao"},
                    "devolucao": {"numeros": ["V2", "310854"], "quer": "sim"},
                }
            },
            ["V2", MALAS_],
        ),
        # Junto com os filtros de sempre.
        ({**sim_nao("sim", "311299", "310854"), "situacoes": [9]}, [MALAS_]),
        (
            {**sim_nao("sim", "311299", "310854"), "chamado": {"excluir": ["310854"]}},
            [PI_],
        ),
        ({**sim_nao("nao", "311299"), "numeros": ["311299", "V2"]}, ["V2"]),
    ],
)
def test_m909_sim_e_nao_valem_na_lista_inteira(base, body, expected):
    reply = lista(base, body)
    assert numbers(reply) == expected and reply["total"] == len(expected)
    with base.connection() as db:
        assert [r["number"] for r in store_sales_filtros.filtered(db, body)] == expected


CASOS = {
    "Pago | Pendente | Programado": ["311299", "777777"],
    "Pago | Enviado": ["310854"],
}


def status(*fora, casos=CASOS):
    return {"status_plataforma": {"casos": casos, "fora": list(fora)}}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (status(), ["V2", PI_, MALAS_, "V3"]),
        ({"status_plataforma": {"casos": CASOS}}, ["V2", PI_, MALAS_, "V3"]),
        ({"status_plataforma": {"casos": CASOS, "fora": None}}, ["V2", PI_, MALAS_, "V3"]),
        # O caso vence o status da conta ("Pronto para envio"): é o texto da célula.
        (status("Pago | Pendente | Programado"), ["V2", MALAS_, "V3"]),
        (status("Pronto para envio"), ["V2", PI_, MALAS_, "V3"]),
        # Sem caso, o status que o ERP leu na conta.
        (status("Processado"), [PI_, MALAS_, "V3"]),
        (status("Pronto para envio", casos={}), ["V2", MALAS_, "V3"]),
        (status("Processado", "Cancelado", "Pago | Enviado"), [PI_]),
        # Um texto que ninguém conhecia continua aparecendo: guarda-se o desmarcado.
        (status("Outro texto"), ["V2", PI_, MALAS_, "V3"]),
        # O caso é achado só pelo número do sistema; o vazio não é de ninguém.
        (status("Do caso", casos={"Do caso": [PI_, "V2", ""]}), ["V2", PI_, MALAS_, "V3"]),
        # Caso sem texto: como a célula, o da conta.
        (status("Pronto para envio", casos={"": ["311299"]}), ["V2", MALAS_, "V3"]),
        ({**status("Processado"), "plataformas": ["shopee"]}, [PI_, "V3"]),
    ],
)
def test_m909_o_status_e_o_texto_da_celula(base, body, expected):
    reply = lista(base, body)
    assert numbers(reply) == expected and reply["total"] == len(expected)
    with base.connection() as db:
        assert [r["number"] for r in store_sales_filtros.filtered(db, body)] == expected


def test_m909_pedido_sem_status_nenhum_e_o_sem(base):
    with base.connection() as db:
        (v3,) = [r for r in store_sales_filtros.rows(db)["rows"] if r["number"] == "V3"]
    for vazio in ("", None):
        v3["status_nome"] = vazio
        reply = lista(base, status("sem"))
        assert numbers(reply) == ["V2", PI_, MALAS_]
        assert reply["contagens"]["status"]["sem"] == 1


def test_m909_as_contagens_so_do_que_veio_e_cada_uma_ignora_o_proprio_filtro(base):
    assert set(lista(base)["contagens"]) == {"previsao"}
    assert lista(base, {"sim_nao": {}})["contagens"]["sim_nao"] == {}
    # Só contar (a caixa aberta e nada desmarcado).
    reply = lista(base, {**sim_nao(None, "311299"), **status()})
    assert set(reply["contagens"]) == {"previsao", "sim_nao", "status"}
    assert reply["contagens"]["sim_nao"] == {"reembolso": {"sim": 1, "nao": 3}}
    textos = {
        "Processado": 1,
        "Pago | Pendente | Programado": 1,
        "Pago | Enviado": 1,
        "Cancelado": 1,
    }
    assert reply["contagens"]["status"] == textos
    assert sum(textos.values()) == reply["total"] == 4
    # Ligado, o menu mostra as mesmas opções com os mesmos números.
    for quer in ("sim", "nao", "nenhum"):
        contagens = lista(base, sim_nao(quer, "311299"))["contagens"]
        assert contagens["sim_nao"] == {"reembolso": {"sim": 1, "nao": 3}}
        assert "status" not in contagens
    todos = lista(base, status(*textos))
    assert todos["total"] == 0 and todos["contagens"]["status"] == textos


def test_m909_cada_contagem_segue_os_outros_filtros_ligados(prazos):
    """Cada menu conta sobre o que passa em todos os OUTROS, os contados também."""
    corpo = {
        "previsao": {"grupos": ["hoje", "amanha"]},
        "sim_nao": {
            "reembolso": {"numeros": ["400002", "400004"], "quer": "sim"},
            "video_envio": {"numeros": ["400003"], "quer": None},
        },
        **status("B", casos={"A": ["400001", "400002"], "B": ["400003", "400004"]}),
    }
    reply = lista(prazos, corpo)
    assert numbers(reply) == ["HOJE"]
    assert reply["contagens"] == {
        # Reembolso sim e status A: só a HOJE (a ONTEM é A, mas sem reembolso).
        "previsao": {**SEM_PREVISAO, "hoje": 1},
        "sim_nao": {
            # Hoje ou amanhã e fora do status B: só a HOJE.
            "reembolso": {"sim": 1, "nao": 0},
            "video_envio": {"sim": 0, "nao": 1},
        },
        # Hoje ou amanhã, com reembolso.
        "status": {"A": 1},
    }
    # A mesma conta, refeita por fora: cada menu com o corpo SEM o filtro dele.
    for chave in ("previsao", "status_plataforma"):
        sem = {k: v for k, v in corpo.items() if k != chave}
        menu = "previsao" if chave == "previsao" else "status"
        assert lista(prazos, sem)["total"] == sum(reply["contagens"][menu].values())
    sem = {**corpo, "sim_nao": {"video_envio": corpo["sim_nao"]["video_envio"]}}
    contado = reply["contagens"]["sim_nao"]["reembolso"]
    assert lista(prazos, sem)["total"] == sum(contado.values())


def test_m909_nem_a_cerca_nem_a_busca_pelo_numero_mudam(base):
    """A lista de números nunca faz ver pedido de fora da cerca, nem na contagem; o achado só pelo
    número aparece avisado e não entra na contagem."""
    todos = ["311299", "310854", "V2", "V3"]
    reply = lista(base, {**sim_nao("sim", *todos), **status(), "cerca": {"tags": ["pi"]}})
    assert numbers(reply) == [PI_]
    assert reply["contagens"]["sim_nao"]["reembolso"] == {"sim": 1, "nao": 0}
    assert reply["contagens"]["status"] == {"Pago | Pendente | Programado": 1}
    reply = lista(base, {**sim_nao("sim", "311299"), **status(), "situacoes": [6], "q": "310854"})
    assert numbers(reply) == [MALAS_] and reply["fora_do_filtro"] == 1
    assert reply["contagens"]["sim_nao"]["reembolso"] == {"sim": 0, "nao": 0}
    assert reply["contagens"]["status"] == {}


MUITOS = [str(n) for n in range(400000, 400000 + store_sales_filtros.MAX_ENVIADOS)]


@pytest.mark.parametrize(
    ("nome", "valor"),
    [
        ("sim_nao", ["311299"]),
        ("sim_nao", {"chamado": {"numeros": [], "quer": "sim"}}),
        ("sim_nao", {"reembolso": ["311299"]}),
        ("sim_nao", {"reembolso": {"numeros": ["311299"], "quer": "talvez"}}),
        ("sim_nao", {"reembolso": {"numeros": ["311299"], "quer": True}}),
        ("sim_nao", {"reembolso": {"numeros": ["311299"], "quer": ["sim"]}}),
        ("sim_nao", {"reembolso": {"numeros": "311299", "quer": "sim"}}),
        ("sim_nao", {"reembolso": {"numeros": [True], "quer": "sim"}}),
        # A lista que não veio não é uma lista vazia.
        ("sim_nao", {"reembolso": {"quer": "nao"}}),
        ("sim_nao", {"reembolso": {"numeros": None, "quer": None}}),
        ("sim_nao", {"video_envio": {"numeros": [*MUITOS, "1"], "quer": "sim"}}),
        ("status_plataforma", ["Pago"]),
        ("status_plataforma", {}),
        ("status_plataforma", {"fora": ["Pago"]}),
        ("status_plataforma", {"casos": ["311299"]}),
        ("status_plataforma", {"casos": {"Pago": "311299"}}),
        ("status_plataforma", {"casos": {"Pago": None}}),
        ("status_plataforma", {"casos": {"Pago": [{"n": 1}]}}),
        ("status_plataforma", {"casos": {"x" * 201: ["311299"]}}),
        ("status_plataforma", {"casos": {}, "fora": "Pago"}),
        ("status_plataforma", {"casos": {}, "fora": ["x" * 201]}),
        ("status_plataforma", {"casos": {}, "fora": [True]}),
        # O teto é o da soma dos casos, não o de cada texto.
        ("status_plataforma", {"casos": {"A": MUITOS, "B": ["1"]}}),
    ],
    ids=lambda v: str(v)[:60],
)
def test_m909_filtro_torto_e_recusado_com_o_nome_dele(base, nome, valor):
    with pytest.raises(ERPError) as refused:
        lista(base, {nome: valor})
    assert refused.value.status == 422 and refused.value.code == "filtro_invalido"
    assert refused.value.message == f"Filtro inválido: {nome}."


def test_m909_cem_mil_numeros_cabem_no_filtro(base):
    muitos = [*MUITOS[1:], "311299"]
    assert numbers(lista(base, sim_nao("sim", *muitos, chave="video_envio"))) == [PI_]
    reply = lista(base, status(casos={"Do caso": muitos}))
    assert reply["contagens"]["status"]["Do caso"] == 1


def test_m909_o_corpo_com_os_dois_filtros_cabe_no_limite_das_duas_rotas(tmp_path, monkeypatch):
    """Conferido em produção em 15/12/2026 (só contagens): 14.638 casos na Logística, uns 30 mil
    enviados em 180 dias, 362 vídeos de envio, 481 de devolução, 1.225 pedidos com reembolso e
    2,8 mil produtos. Aqui, o DOBRO de tudo, com o teto do filtro da Logística e as três colunas
    por código do Excel: cabe nos 2 MB da lista e do Excel, que ficam como estavam."""

    def numeros(quantos):
        return [str(n) for n in range(400000, 400000 + quantos)]

    corpo = {
        "situacoes": [6],
        "total": {"op": "maior", "valor": "1000.00"},
        "previsao": {"grupos": ["sem"], "de": None, "ate": None},
        "numeros": [*numeros(store_sales_filtros.MAX_LIST - 1), "311299"],
        "enviados": [*numeros(60000), "311299"],
        "sim_nao": {
            "reembolso": {"numeros": ["311299", *numeros(2450)], "quer": "sim"},
            "video_envio": {"numeros": numeros(724), "quer": "nao"},
            "video_devolucao": {"numeros": numeros(962), "quer": "nao"},
            "devolucao": {"numeros": numeros(2000), "quer": None},
        },
        "status_plataforma": {
            "casos": {f"Pago | Pendente | Texto {i}": numeros(29276)[i::70] for i in range(70)},
            "fora": ["Pago | Pendente | Texto 1"],
        },
    }
    por_sku = {f"dg{n:04d}.pi+a{n:04d}.pi": "Nome da categoria" for n in range(5600)}
    planilha = {
        **corpo,
        "colunas": ["data", "reembolso"],
        "por_sku": dict.fromkeys(("centro_custo", "condicoes", "categoria_venda"), por_sku),
        "chamados": dict.fromkeys(numeros(1160), "Encerrado"),
        "reembolsos": dict.fromkeys(numeros(2450), 50.5),
    }
    with app_with_one_sale(tmp_path, monkeypatch) as c:
        one_sale_in(c)
        mirror(c.app.state.erp, PI_, "311299", "6", [("dg090.pi+a001.pi", "1")])
        store_sales_filtros.forget()
        reply = c.post("/api/erp-local/store-sales/lista", json=corpo, headers=LOCAL)
        assert reply.status_code == 200, reply.text[:200]
        assert [s["bling_number"] for s in reply.json()["items"]] == ["311299"]
        assert reply.json()["contagens"]["status"] == {"Pronto para envio": 1}
        assert reply.json()["contagens"]["sim_nao"]["video_envio"] == {"sim": 0, "nao": 1}
        reply = c.post("/api/erp-local/store-sales/excel", json=planilha, headers=LOCAL)
        assert reply.status_code == 200, reply.text[:200]
        recusado = c.post(
            "/api/erp-local/store-sales/lista",
            json=sim_nao("sim", *MUITOS, "1"),
            headers=LOCAL,
        )
        assert recusado.status_code == 422
        assert recusado.json()["message"] == "Filtro inválido: sim_nao."


def test_m909_sem_filtro_novo_a_lista_sai_igual(base):
    for body in ({}, {"situacoes": [6, 9], "ordem": "qtd_desc"}, {"q": "310854"}):
        nulos = {**body, "sim_nao": None, "status_plataforma": None}
        assert lista(base, body) == lista(base, nulos)
        # A caixa aberta só para contar também não muda a lista.
        contar = lista(base, {**body, **sim_nao(None, "311299"), **status()})
        assert {k: v for k, v in contar.items() if k != "contagens"} == {
            k: v for k, v in lista(base, body).items() if k != "contagens"
        }


def test_regras_do_cadastro_so_com_a_marca_e_so_para_o_produto_do_cadastro(base, monkeypatch):
    """16/12/2026: o par linha/categoria que a tela inteira manda ao DaVinci (product-list.js
    p2RulesItems) para o produto de cada item, com o código do cadastro, só com
    `regras_do_cadastro` (o DaVinci, para quem só consulta). A `regras` do navegador não vale."""
    linha = "0b3f2c1e-0000-4000-8000-000000000112"
    reference(base, "pricing", [{"id": linha, "sku": "b112", "is_active": True}])
    store_sales_filtros.forget()

    def itens(body=None):
        return {i["sku"]: i for s in lista(base, body)["items"] for i in s["itens"]}

    assert all("regra" not in i for i in itens().values())
    assert all("regra" not in i for i in itens({"regras": True}).values())
    por_sku = {k: i["regra"] for k, i in itens({"regras_do_cadastro": True}).items()}
    assert por_sku == {
        "dg090.pi+a001.pi": {
            "codigo": "dg090.pi+a001.pi",
            "linha": None,
            "categoria": "Celular Kit",
        },
        "b115.16.20.24": None,  # fora do cadastro: "—" na tela inteira
        "b112.16.20.24": {"codigo": "b112.16.20.24", "linha": linha, "categoria": "Mala Kit"},
        "b007.20": {"codigo": "b007.20", "linha": None, "categoria": None},
        "café-especial": None,
    }
    # Só as linhas: o mesmo pricing_id do índice inteiro (o que o state usa), para todo o catálogo.
    from app.erp_local import price_table

    with base.connection() as db:
        inteiro, leve = price_table.index(db), price_table.index(db, so_linhas=True)
        for sku in [*CATALOG, "b112.16", "b112", "café-especial"]:
            a, b = price_table.for_sku(inteiro, sku), price_table.for_sku(leve, sku)
            assert ((a or {}).get("pricing_id") or "") == ((b or {}).get("pricing_id") or ""), sku
    # Excluído no ERP: a tela inteira não o manda (productStatusOf), aqui também não.
    monkeypatch.setattr(
        store_sales_filtros.stock_consult.product_details,
        "details",
        lambda db, sku: {"status": "deleted" if sku == "b007.20" else "active"},
    )
    assert itens({"regras_do_cadastro": True})["b007.20"]["regra"] is None
    # Uma falha na conta não derruba a lista: sai sem `regra` (as células "—").
    def quebra(db, pedidos):
        raise RuntimeError("quebrou")

    monkeypatch.setattr(store_sales_filtros.stock_consult, "regras_dos_pedidos", quebra)
    sem = itens({"regras_do_cadastro": True})
    assert sem and all("regra" not in i for i in sem.values())


def test_regras_entre_grafias_antigas_vence_a_da_tela_inteira(base):
    """Duas grafias de antes da M-130 ("DG115.CI" e "dg115.ci") com categorias diferentes: o item
    "Dg115.ci" leva a mesma da tela inteira (o Map de pvRuleOf na ordem do state: a última vence);
    o código exato continua com a sua."""
    with base.connection() as db:
        db.execute("PRAGMA foreign_keys=OFF")
        for sku, cat in (("DG115.CI", "c0"), ("dg115.ci", "c1")):
            db.execute(
                "INSERT OR REPLACE INTO products VALUES (?,?,?,?)", (sku, sku, "simple", "[]")
            )
            db.execute(
                "INSERT OR REPLACE INTO own_product_categories VALUES (?,?,?,?)",
                (sku, cat, 1, "2026-12-16"),
            )
        nomes = dict(db.execute("SELECT id, name FROM own_categories WHERE id IN ('c0','c1')"))
        pedidos = [{"itens": [{"sku": "Dg115.ci"}, {"sku": "DG115.CI"}, {"sku": "dg115.ci"}]}]
        store_sales_filtros.stock_consult.regras_dos_pedidos(db, pedidos)
    regras = [i["regra"] for i in pedidos[0]["itens"]]
    assert [r["codigo"] for r in regras] == ["dg115.ci", "DG115.CI", "dg115.ci"]
    assert [r["categoria"] for r in regras] == [nomes["c1"], nomes["c0"], nomes["c1"]]


def test_produtos_da_cerca_so_com_a_marca_e_so_dos_pedidos_da_cerca(base, monkeypatch):
    """17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): o
    catálogo do Filtrar de quem só consulta (services/pedidos_consulta.produtos_dos_filtros). Só com
    a marca; só os produtos do cadastro cujo código aparece (item, peças do kit) nos pedidos da
    cerca, nunca pelos filtros; sem o excluído; com o mesmo par linha/categoria da tela inteira."""
    linha = "0b3f2c1e-0000-4000-8000-000000000112"
    reference(base, "pricing", [{"id": linha, "sku": "b112", "is_active": True}])
    store_sales_filtros.forget()
    for body in ({}, {"produtos_da_cerca": "sim"}, {"produtos_da_cerca": 1}):
        assert "produtos_da_cerca" not in lista(base, body)

    def catalogo(**body):
        reply = lista(base, {"produtos_da_cerca": True, "limit": 1, **body})
        assert reply["total"] >= len(reply["items"])  # a lista sai como sempre
        return {p["sku"]: p for p in reply["produtos_da_cerca"]}

    pi = catalogo(cerca={"tags": ["pi"]})
    assert set(pi) == {"dg090.pi+a001.pi", "dg090.pi", "a001.pi"}  # as peças do kit entram
    assert pi["a001.pi"]["nome"] == "Fone Bluetooth A001"
    mala = catalogo(cerca={"tags": ["mala"]})
    assert set(mala) == {"b112.16.20.24", "b112.16", "b112.20", "b112.24", "b007.20"}
    # Sem cerca: todos os do cadastro que aparecem em algum pedido; b115.16.20.24 e café-especial
    # não estão no cadastro. Os filtros da tela não mudam o catálogo (só a cerca).
    inteiro = catalogo()
    assert set(inteiro) == set(pi) | set(mala)
    assert catalogo(situacoes=[9], q="310854") == inteiro
    # A regra é a mesma que a página manda com `regras_do_cadastro` (p2RulesItems).
    with base.connection() as db:
        pedidos = [{"itens": [{"sku": sku} for sku in inteiro]}]
        store_sales_filtros.stock_consult.regras_dos_pedidos(db, pedidos)
    assert {i["sku"]: i["regra"] for i in pedidos[0]["itens"]} == {
        sku: p["regra"] for sku, p in inteiro.items()
    }
    assert inteiro["b112.16.20.24"]["regra"] == {
        "codigo": "b112.16.20.24",
        "linha": linha,
        "categoria": "Mala Kit",
    }
    # Excluído no ERP: a tela inteira não o tem no catálogo (pvCatalog), aqui também não.
    real = store_sales_filtros.stock_consult.product_details.details
    monkeypatch.setattr(
        store_sales_filtros.stock_consult.product_details,
        "details",
        lambda db, sku: {"status": "deleted"} if sku == "b007.20" else real(db, sku),
    )
    assert "b007.20" not in catalogo()

    # Uma falha não derruba a lista: o catálogo sai None (o DaVinci responde "fora do ar").
    def quebra(db, vivos):
        raise RuntimeError("quebrou")

    monkeypatch.setattr(store_sales_filtros.stock_consult, "regras_dos_codigos", quebra)
    reply = lista(base, {"produtos_da_cerca": True})
    assert reply["produtos_da_cerca"] is None and reply["items"]


def test_produtos_da_cerca_casa_o_codigo_como_o_filtro_sem_acento_nem_maiuscula(base):
    """O filtro casa os códigos sem acento e sem maiúscula (`fold`): o produto "Café-Especial" do
    cadastro é o do item "café-especial" da venda V3; a lista com ele acha o pedido."""
    with base.connection() as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute(
            "INSERT OR REPLACE INTO products VALUES (?,?,?,?)",
            ("Café-Especial", "Café especial 250 g", "simple", "[]"),
        )
    store_sales_filtros.forget()
    reply = lista(base, {"produtos_da_cerca": True})
    achados = {p["sku"]: p["nome"] for p in reply["produtos_da_cerca"]}
    assert achados["Café-Especial"] == "Café especial 250 g"
    assert numbers(lista(base, {"listas_skus": {"produtos": ["Café-Especial"]}})) == ["V3"]
