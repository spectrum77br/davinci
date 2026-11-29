"""Synthetic base with the volume of 29/11/2026 for the Pedidos 2 list (M-175).

11.4 thousand sales of 30 days in 50 accounts (43 with a team), a catalog with kits, buyers kept
sealed for about a third, tracking, labels, the mirror of the system's numbers and situations,
postage objects and the copy of DaVinci (orders, teams, stores, situations). Only for measuring
and testing: nothing here reads a store, DaVinci or the network.

Run alone to measure: `uv run --offline python erp_local_tests/store_sales_volume.py`.
"""

import base64
import json
import os
import random
import time
import uuid
from datetime import UTC, datetime, timedelta

SALES = 11423
ACCOUNTS = {"shopee": 20, "ml": 10, "tiktok": 10, "amazon": 5, "magalu": 3, "carrefour": 2}
STATUSES = {
    "shopee": ["READY_TO_SHIP", "PROCESSED", "SHIPPED", "COMPLETED", "CANCELLED", "IN_CANCEL"],
    "ml": ["paid", "paid", "paid", "cancelled"],
    "tiktok": ["AWAITING_SHIPMENT", "AWAITING_COLLECTION", "IN_TRANSIT", "DELIVERED", "COMPLETED"],
    "amazon": ["UNSHIPPED", "SHIPPED", "CANCELLED"],
    "magalu": ["APPROVED", "SHIPPED", "DELIVERED"],
    "carrefour": ["SHIPPING", "SHIPPED", "CLOSED"],
}
CATEGORIES = ["Acessórios", "Celular", "Celular Kit", "Eletro", "Mala", "Mala Kit"]
LOTS = ["ci", "pi", "ra", "sa", "sp"]


def _catalog(rng):
    """About three thousand products: phones with their lot, suitcases and kits of both."""
    products = {}
    for n in range(1, 400):
        for lot in LOTS:
            products[f"dg{n:03d}.{lot}"] = (f"Celular Modelo {n} 128GB - {lot.upper()}", [])
    for n in range(1, 120):
        for size in ("12", "16", "18", "20", "24", "28"):
            products[f"b{n:03d}.{size}"] = (f"Mala Linha {n} tamanho {size} - Cor {n % 9}", [])
    for n in range(1, 80):
        for lot in LOTS:
            products[f"a{n:03d}.{lot}"] = (f"Acessório {n} - {lot.upper()}", [])
    simples = list(products)
    for n in range(1, 120):
        parts = [f"b{n:03d}.16", f"b{n:03d}.20", f"b{n:03d}.24"]
        products[f"b{n:03d}.16.20.24"] = (
            f"Kit Malas Linha {n} tamanho 16.20.24 Polegadas",
            [{"sku": p, "quantity": "1"} for p in parts],
        )
    for n in range(1, 300):
        lot = LOTS[n % 5]
        parts = [f"dg{n:03d}.{lot}", f"a{1 + n % 79:03d}.{lot}"]
        products["+".join(parts)] = (
            f"Kit Celular {n} com acessório - {lot.upper()}",
            [{"sku": p, "quantity": "1"} for p in parts],
        )
    rng.shuffle(simples)
    return products


def _category(sku, kit):
    if sku.startswith("dg"):
        return "Celular Kit" if kit else "Celular"
    if sku.startswith("b"):
        return "Mala Kit" if kit else "Mala"
    return "Acessórios"


def build(erp, *, sales=SALES, seed=29, now=None):
    """Fill the ERP base; returns what the measurement needs to know (accounts, a sale)."""
    from app.erp_local import bling_objects, pii

    rng = random.Random(seed)  # noqa: S311 - synthetic data, not a secret
    now = now or datetime(2026, 11, 29, 19, 8, tzinfo=UTC)
    os.environ.setdefault(pii.KEY_ENV, base64.urlsafe_b64encode(bytes(range(32))).decode())
    products = _catalog(rng)
    skus = list(products)
    accounts = []
    for channel, count in ACCOUNTS.items():
        for n in range(count):
            accounts.append((channel, str(uuid.UUID(int=rng.getrandbits(128))), f"{channel}{n}"))
    teams = [{"id": store, "team": str(1 + i % 3)} for i, (_, store, _) in enumerate(accounts[:43])]
    with erp.connection() as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("BEGIN")
        db.executemany(
            "INSERT OR REPLACE INTO products VALUES (?,?,?,?)",
            [
                (sku, name, "kit" if parts else "simple", json.dumps(parts))
                for sku, (name, parts) in products.items()
            ],
        )
        for i, name in enumerate(CATEGORIES):
            db.execute(
                "INSERT INTO own_categories VALUES (?,?,?,?,?,?,?)",
                (f"cat{i}", None, name, "active", 1, "{}", now.isoformat()),
            )
        db.executemany(
            "INSERT INTO own_product_categories VALUES (?,?,?,?)",
            [
                (sku, f"cat{CATEGORIES.index(_category(sku, bool(parts)))}", 1, now.isoformat())
                for sku, (_, parts) in products.items()
                if rng.random() < 0.97
            ],
        )
        db.executemany(
            "INSERT INTO store_policies VALUES (?,?,?,?,?)",
            [
                (channel, store, "identity_review", json.dumps({"name": name}), now.isoformat())
                for channel, store, name in accounts
            ],
        )
        routes, listing_of = [], {}
        for channel, store, _ in accounts:
            for n in range(300):
                sku = rng.choice(skus)
                listing, variation = f"L{store[:6]}{n}", str(n % 7)
                listing_of.setdefault((channel, store), []).append((listing, variation, sku))
                routes.append(
                    (
                        f"r-{store}-{n}",
                        sku,
                        channel,
                        store,
                        "x",
                        listing,
                        variation,
                        "geral",
                        1,
                        "d",
                    )
                )
        db.executemany("INSERT INTO stock_routes VALUES (?,?,?,?,?,?,?,?,?,?)", routes)
        observations, recipients, tracking, labels = [], [], [], []
        mirror_orders, mirror_items, objects, object_orders = [], [], [], []
        numero, chosen = 300000, None
        open_left, typing_left = 197, 213
        for index in range(sales):
            channel, store, _ = accounts[index % len(accounts)]
            created = now - timedelta(minutes=rng.randrange(30 * 24 * 60))
            pack = channel == "ml" and rng.random() < 0.15
            key = f"{2000000000000000 + index}" if channel == "ml" else f"V{index:07d}X"
            orders = [f"{key}A", f"{key}B"] if pack else [key]
            final = rng.choice(STATUSES[channel])
            sold = []
            for external in orders:
                listing, variation, sku = rng.choice(listing_of[(channel, store)])
                lines = [(listing, variation, sku, rng.choice([1, 1, 1, 2]))]
                if rng.random() < 0.1:
                    other = rng.choice(listing_of[(channel, store)])
                    lines.append((other[0], other[1], other[2], 1))
                sold.extend(lines)
                versions = STATUSES[channel][: rng.randrange(1, 3)] + [final]
                for v, status in enumerate(versions):
                    stamp = (created + timedelta(hours=v)).isoformat()
                    order = {
                        "id": external,
                        "status": status,
                        "pack_id": key if pack else None,
                        "created_at": created.isoformat(),
                        "updated_at": stamp,
                        "fulfilled_by": "AMAZON"
                        if channel == "amazon" and index % 17 == 0
                        else None,
                        "shipping_id": f"S{external}" if channel == "ml" else None,
                        "total": {"amount": "199.90", "currency": "BRL"},
                        "items": [
                            {
                                "line_id": str(n),
                                "listing_id": listing,
                                "variation_id": variation,
                                "seller_sku": sku if rng.random() < 0.7 else "codigo-da-loja",
                                "quantity": qty,
                                "unit_price": {"amount": "99.95", "currency": "BRL"},
                            }
                            for n, (listing, variation, sku, qty) in enumerate(lines)
                        ],
                    }
                    if channel == "tiktok":
                        order["shipping_fee"] = {"amount": "10.00", "currency": "BRL"}
                    observations.append(
                        (
                            f"o-{external}-{v}",
                            None,
                            channel,
                            store,
                            external,
                            stamp,
                            stamp,
                            json.dumps(order),
                        )
                    )
                if rng.random() < 0.31:
                    data = {
                        "buyer": {"name": f"Cliente Número {index}", "document": "12345678909"},
                        "recipient": {
                            "name": f"Cliente Número {index}",
                            "street": "Rua Augusta",
                            "number": str(index),
                            "complement": "",
                            "district": "Consolação",
                            "city": "São Paulo",
                            "state": "SP",
                            "postal_code": f"{1000000 + index:08d}",
                            "phone": "",
                        },
                    }
                    recipients.append((channel, store, external, data))
            if channel in {"ml", "shopee", "tiktok"} and rng.random() < 0.3:
                status = rng.choice(["shipped", "delivered", "ready_to_ship"])
                tracking.append(
                    (
                        channel,
                        store,
                        key,
                        json.dumps(
                            {
                                "tracking_number": f"BR{index:09d}" if rng.random() < 0.6 else "",
                                "carrier": "fulfillment" if index % 23 == 0 else "xd_drop_off",
                                "status": status if channel == "ml" else "",
                                "cost": "23.99",
                                "seller_coupon": "0",
                            }
                        ),
                        now.isoformat(),
                    )
                )
            if channel in {"ml", "shopee", "tiktok"} and rng.random() < 0.015:
                labels.append((channel, store, key, "pdf", b"%PDF-1.4", "x", now.isoformat()))
            if rng.random() < 0.4:
                numero += 1
                if open_left:
                    situation, open_left = "6", open_left - 1
                elif typing_left:
                    situation, typing_left = "21", typing_left - 1
                else:
                    situation = rng.choice(["9", "15", "83953", "12"])
                mirror_orders.append((key, str(numero), situation))
                mirror_items.append(
                    (key, json.dumps([{"sku": s, "quantity": str(q)} for _, _, s, q in sold]))
                )
                if rng.random() < 0.5:
                    order_id = f"bo{numero}"
                    object_orders.append(
                        (
                            order_id,
                            str(numero),
                            "1",
                            key,
                            channel,
                            created.date().isoformat(),
                            "[]",
                            None,
                            now.isoformat(),
                        )
                    )
                    objects.append(
                        (
                            f"obj{numero}",
                            order_id,
                            "1",
                            "Correios",
                            f"QQ{numero}BR" if rng.random() < 0.5 else "",
                            rng.choice([0, 1, 3, 8, 13]),
                            "",
                            now.isoformat(),
                            "",
                            now.isoformat(),
                        )
                    )
                if chosen is None and situation == "6" and channel == "shopee":
                    chosen = {"channel": channel, "store": store, "number": key}
        # Mercado Livre Fioree: kept by its code in the system (the copy) and, for some sales, also
        # read straight from the account since 25/11: those show once.
        fioree = "206368117"
        direct = next(store for channel, store, _ in accounts if channel == "ml")
        for n in range(40):
            for store in (fioree, direct) if n % 2 else (fioree,):
                order = {
                    "id": f"{2100000000000000 + n}",
                    "status": "paid",
                    "created_at": (now - timedelta(hours=n)).isoformat(),
                    "total": {"amount": "50.00", "currency": "BRL"},
                    "items": [{"line_id": "1", "seller_sku": "a001.pi", "quantity": 1}],
                }
                observations.append(
                    (
                        f"f-{store}-{n}",
                        None,
                        "ml",
                        store,
                        order["id"],
                        order["created_at"],
                        order["created_at"],
                        json.dumps(order),
                    )
                )
        db.executemany(
            "INSERT INTO native_order_observations VALUES (?,?,?,?,?,?,?,?)", observations
        )
        db.executemany("INSERT OR REPLACE INTO store_tracking VALUES (?,?,?,?,?)", tracking)
        db.executemany("INSERT OR REPLACE INTO store_labels VALUES (?,?,?,?,?,?,?)", labels)
        from app.erp_local import bling_mirror

        db.executescript(bling_mirror.SCHEMA.replace("CREATE TABLE", "CREATE TABLE"))
        db.executemany("INSERT OR REPLACE INTO bling_mirror_orders VALUES (?,?,?)", mirror_orders)
        db.executemany("INSERT OR REPLACE INTO bling_mirror_items VALUES (?,?)", mirror_items)
        db.executescript(bling_objects.SCHEMA)
        db.executemany("INSERT INTO bling_object_orders VALUES (?,?,?,?,?,?,?,?,?)", object_orders)
        db.executemany("INSERT INTO bling_objects VALUES (?,?,?,?,?,?,?,?,?,?)", objects)
        db.executescript(
            "CREATE TABLE IF NOT EXISTS reference_meta (id INTEGER PRIMARY KEY CHECK(id=1),"
            " data TEXT); CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT,"
            " data TEXT NOT NULL, search TEXT NOT NULL, PRIMARY KEY(kind,id));"
        )
        copies = [
            {
                "id": f"t{n}",
                "number": str(290000 + n),
                "store_number": f"PO-029-{88887000000000 + n}",
                "date": (now - timedelta(days=n % 30)).isoformat(),
                "store": "205925390",
                "situation": "15",
                "total": "47.93",
                "items": [{"sku": "a001.pi", "quantity": 1, "unit_price": "37.93"}],
            }
            for n in range(300)
        ]
        situations = [
            {"id": "6", "name": "Em aberto", "active": True},
            {"id": "9", "name": "Atendido", "active": True},
            {"id": "12", "name": "Cancelado", "active": True},
            {"id": "15", "name": "Em andamento", "active": True},
            {"id": "21", "name": "Em digitação", "active": True},
            {"id": "83953", "name": "Entregue", "active": True},
        ]
        rows = (
            [("orders", o["id"], o) for o in copies]
            + [("teams", t["id"], t) for t in teams]
            + [("situations", s["id"], s) for s in situations]
        )
        db.executemany(
            "INSERT INTO reference_rows VALUES (?,?,?,?)",
            [(k, i, json.dumps(r), json.dumps(r).lower()) for k, i, r in rows],
        )
        db.execute(
            "INSERT OR REPLACE INTO reference_meta VALUES (1,?)",
            (json.dumps({"digest": f"volume-{seed}", "captured_at": now.isoformat()}),),
        )
        db.commit()
    with erp.connection() as db:
        db.execute("BEGIN")
        for n, (channel, store, external, data) in enumerate(recipients):
            sealed = pii.seal(db, f"{channel}:{store}:{external}", channel, data)
            # One in ten readings is incomplete (the store masked part of it): not the buyer.
            ready = 0 if n % 10 == 9 else 1
            db.execute(
                "INSERT OR REPLACE INTO native_order_recipients VALUES (?,?,?,?,?,?,?,?)",
                (channel, store, external, ready, "[]", json.dumps(sealed), "ok", now.isoformat()),
            )
        db.commit()
    return {"accounts": accounts, "sale": chosen, "observations": len(observations)}


def main():
    import tempfile
    from pathlib import Path

    from app.erp_local import store_sales, store_sales_filtros
    from app.erp_local.core import LocalERP

    folder = Path(tempfile.mkdtemp(prefix="p2-volume-"))
    erp = LocalERP(folder / "volume.sqlite3")
    erp.command("seed", "demo.seed", {})
    started = time.perf_counter()
    info = build(erp)
    print(f"base: {info['observations']} leituras em {time.perf_counter() - started:.1f}s")
    bodies = [
        ("sem filtro", {}),
        ("Em aberto", {"situacoes": [6]}),
        ("busca a001", {"q": "a001", "situacoes": [6, 21]}),
        ("equipe 2 + Shopee", {"equipes": ["2"], "plataformas": ["shopee"]}),
        ("etiqueta disponível", {"etiqueta": ["disponivel"], "situacoes": [6, 21, "sem"]}),
        ("categoria Mala Kit", {"categorias": ["Mala Kit"], "rastreio": ["sem"]}),
        ("data", {"data_de": "2026-11-20", "data_ate": "2026-11-25"}),
    ]
    for label, body in bodies:
        for attempt in ("1ª", "2ª"):
            if attempt == "1ª":
                store_sales_filtros.forget()
            with erp.connection() as db:
                started = time.perf_counter()
                reply = store_sales_filtros.lista(db, body)
                spent = time.perf_counter() - started
            print(f"{label:24} {attempt}: {spent * 1000:7.0f} ms · {reply['total']} vendas")
    with erp.connection() as db:
        started = time.perf_counter()
        store_sales.listing(db, "", 0, 50, 6)
        print(f"GET de sempre (Em aberto): {(time.perf_counter() - started) * 1000:.0f} ms")


if __name__ == "__main__":
    main()
