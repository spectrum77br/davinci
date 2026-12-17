"""Pedidos 2 › resumo do pedido (M-179): one sale with its buyer's address, its products with the
parts of each kit, and its totals.

It joins, in the ERP, the sale's detail (store_sales_docs.detail, the same the sale window reads;
that route does not change) and the composition of each kit in the Produtos 2 catalog. The
platform's freight lives in DaVinci's Conciliação: the screen asks DaVinci for it with the person's
login (GET /api/pedidos-venda/{número}/frete), so the ERP reads nothing of DaVinci here. No phone
and no CPF/CNPJ leave this route. Only reads.
"""

import json
from collections import defaultdict
from decimal import Decimal

from app.erp_local import (
    bling_mirror,
    bling_old_orders,
    bling_presencial,
    store_sales,
    store_sales_docs,
)
from app.erp_local.core import ERPError
from app.erp_local.plataformas import nome_da_plataforma, plataformas_do_cadastro
from app.erp_local.store_sales_filtros import _cep, _decimal, _qty, _reference

NOT_FOUND = ("store_sale_not_found", "Venda não encontrada.")


def _plataforma(db, channel):
    """M-773 (Prévia 144, 11/12/2026): o Nome do cadastro Plataforma (M-756, a cópia de leitura do
    ERP) pelo código do canal; fora do cadastro, o código (como antes)."""
    return nome_da_plataforma(channel, plataformas_do_cadastro(db))


def _money(value):
    return None if value is None else f"{value:.2f}"


def _parts(db, sku, quantity):
    """The parts of a kit in the catalog: quantity = kit × part, per kit = the part's."""
    row = db.execute("SELECT kind,components FROM r_products WHERE sku=?", (sku,)).fetchone()
    if not row or row["kind"] != "kit":
        return False, []
    parts = []
    for part in json.loads(row["components"] or "[]"):
        code = str(part.get("sku") or "")
        per_kit = _decimal(part.get("quantity"))
        named = db.execute("SELECT name FROM r_products WHERE sku=?", (code,)).fetchone()
        parts.append(
            {
                "sku": code,
                "nome": named["name"] if named else "",
                "quantidade": _qty(
                    None if quantity is None or per_kit is None else quantity * per_kit
                ),
                "por_kit": _qty(per_kit),
            }
        )
    return True, parts


def _product(db, sku, name, quantity, total):
    kit, parts = _parts(db, sku, quantity)
    if not name:
        named = db.execute("SELECT name FROM r_products WHERE sku=?", (sku,)).fetchone()
        name = named["name"] if named else ""
    return {
        "sku": sku,
        "nome": name or "",
        "quantidade": _qty(quantity),
        "valor_total": _money(total),
        "kit": kit,
        "componentes": parts,
    }


def _products(db, number, bling_number, original, historical):
    display = store_sales.display_items(
        bling_mirror.display_items(db, number), historical, bling_number
    )
    if display is None:
        return [_product(db, i["sku"], i["name"], i["quantity"], i["total"]) for i in original]

    # Reuse a sale price only when the SKU has a single known price and all its units match.
    # A substitution, extra or differently priced repeat has only its recorded line price.
    prices = defaultdict(set)
    original_qty, displayed_qty = defaultdict(Decimal), defaultdict(Decimal)
    for item in original:
        sku = item["sku"].casefold()
        prices[sku].add(item["unit_price"] if item["quantity"] is not None else None)
        original_qty[sku] += item["quantity"] or Decimal(0)
    for item in display:
        displayed_qty[item["sku"].casefold()] += _decimal(item["quantity"])
    products = []
    for item in display:
        sku = item["sku"].casefold()
        quantity = _decimal(item["quantity"])
        price = _decimal(item.get("price"))
        if (
            original_qty[sku] == displayed_qty[sku]
            and len(prices[sku]) == 1
            and None not in prices[sku]
        ):
            price = next(iter(prices[sku]))
        total = quantity * price if price is not None else None
        products.append(_product(db, item["sku"], item.get("name"), quantity, total))
    return products


def _client(buyer, recipient):
    street = ", ".join(p for p in [recipient.get("street"), recipient.get("number")] if p)
    return {
        "nome": str(buyer.get("name") or recipient.get("name") or ""),
        "endereco": " · ".join(
            p for p in [street, recipient.get("complement"), recipient.get("district")] if p
        ),
        "cep": _cep(recipient.get("postal_code") or recipient.get("zip")),
        "cidade": " / ".join(
            p for p in [recipient.get("city"), recipient.get("state") or recipient.get("uf")] if p
        ),
    }


def _copy(db, channel, store, number):
    for order, found, code, kind in store_sales._copied_orders(db):
        if (kind, code, found) != (channel, store, number):
            continue
        sale = store_sales._copy_row(order, found, code, kind, store_sales._bling_orders(db))
        original, totals = [], []
        for item in order.get("items") or []:
            sku = str(item.get("sku") or "")
            quantity, price = _decimal(item.get("quantity")), _decimal(item.get("unit_price"))
            total = None if quantity is None or price is None else quantity * price
            totals.append(total)
            original.append(
                {
                    "sku": sku,
                    "name": item.get("name"),
                    "quantity": quantity,
                    "unit_price": price,
                    "total": total,
                }
            )
        return {
            **_head(db, sale, channel),
            "source": "bling_copy",
            "cliente": {"nome": "", "endereco": "", "cep": "", "cidade": ""},
            "produtos": _products(
                db, number, sale["bling_number"], original, bling_old_orders.one(db, number)
            ),
            "totais": {
                "produtos": None
                if not totals or None in totals
                else _money(sum(totals, Decimal(0))),
                "desconto": None,
                "total": _money(_decimal(order.get("total"))),
            },
        }
    return _old(db, channel, store, number)


def _old(db, channel, store, number):
    """An order of the last 180 days the ERP did not read, as Bling has it (bling_old_orders)."""
    order = bling_old_orders.one(db, number)
    account = (
        bling_old_orders.accounts(db, store_sales._names(db), _reference(db, "stores")).get(
            order[3]
        )
        if order
        else None
    )
    if not account or account[:2] != (channel, store):
        raise ERPError(*NOT_FOUND, 404)
    live = store_sales._bling_orders(db).get(number) or {}
    original, totals = [], []
    for item in json.loads(order[5]):
        quantity, price = _decimal(item.get("quantity")), _decimal(item.get("price"))
        total = None if quantity is None or price is None else quantity * price
        totals.append(total)
        original.append(
            {
                "sku": item["sku"],
                "name": item.get("name"),
                "quantity": quantity,
                "unit_price": price,
                "total": total,
            }
        )
    bling_number = str(live.get("number") or order[0])
    return {
        "number": number,
        "channel": channel,
        "store_id": store,
        "store": account[2],
        "plataforma": _plataforma(db, channel),
        "bling_number": bling_number,
        "created_at": bling_old_orders.moment(order[2]),
        "source": "bling_copy",
        "cliente": {"nome": "", "endereco": "", "cep": "", "cidade": ""},
        "produtos": _products(db, number, bling_number, original, order),
        "totais": {
            "produtos": None if not totals or None in totals else _money(sum(totals, Decimal(0))),
            "desconto": None,
            "total": order[4] or None,
        },
    }


def _presencial(db, store, number):
    order = bling_presencial.one(db, number) if store == bling_presencial.STORE else None
    if order is None:
        raise ERPError(*NOT_FOUND, 404)
    products, totals = [], []
    for item in order["items"]:
        quantity, price = _decimal(item["quantity"]), _decimal(item["price"])
        total = price * quantity if price is not None else None
        products.append(_product(db, item["sku"], item["name"], quantity, total))
        totals.append(total)
    return {
        "number": "",
        "bling_number": number,
        "channel": bling_presencial.CHANNEL,
        "store_id": store,
        "store": order["name"] or bling_presencial.NAME,
        "plataforma": "Presencial",
        "created_at": bling_old_orders.moment(order["day"]),
        "source": "bling_copy",
        "cliente": {"nome": "", "endereco": "", "cep": "", "cidade": ""},
        "produtos": products,
        "totais": {
            "produtos": _money(sum(totals)) if None not in totals else None,
            "desconto": None,
            "total": _money(_decimal(order["total"])),
        },
    }


def _head(db, sale, channel):
    return {
        "number": sale["number"],
        "channel": channel,
        "store_id": sale["store_id"],
        "store": sale["store"],
        "plataforma": _plataforma(db, channel),
        "bling_number": sale["bling_number"],
        "created_at": sale["created_at"],
    }


def resumo(db, channel, store, number):
    channel, store, number = (str(v or "").strip() for v in (channel, store, number))
    if not channel or not store or not number:
        raise ERPError(*NOT_FOUND, 404)
    if channel == bling_presencial.CHANNEL:
        return _presencial(db, store, number)
    try:
        sale = store_sales_docs.detail(db, channel, store, number)
    except ERPError as error:
        if error.status != 404:
            raise
        return _copy(db, channel, store, number)
    # Older than the live mirror's 30 days: the number comes from the 180 days' reading.
    historical = bling_old_orders.one(db, number)
    bling = store_sales._bling_orders(db).get(number) or {}
    bling_number = str(bling.get("number") or (historical[0] if historical else ""))
    original = [{**i, "sku": i.get("sku") or i.get("seller_sku") or ""} for i in sale["items"]]
    discount = sale.get("discount")
    return {
        **_head(db, {**sale, "bling_number": bling_number}, channel),
        "source": None,
        "cliente": _client(sale.get("buyer") or {}, sale.get("recipient") or {}),
        "produtos": _products(db, number, bling_number, original, historical),
        "totais": {
            "produtos": _money(sale.get("items_total")),
            "desconto": _money(discount) if discount is not None and discount > 0 else None,
            "total": _money(sale.get("order_total")),
        },
    }
