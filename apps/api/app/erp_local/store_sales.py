"""Sales read from the stores, for viewing. They are not own orders and reserve nothing.

While Bling owns a store, a sale only becomes an own order at the switch. Until then this list
shows each sale as the store sees it, whether its buyer is kept and what would stop it.
"""

import json

from app.erp_local import bling_copy_order_probe

REASONS = {
    "cancelled": "Cancelado na conta",
    "bling_copy": "Pela cópia do Bling: vira pedido próprio só com o app da conta",
    "store_ships": "Enviada pela plataforma, do estoque dela (Full/FBA)",
    "not_open": "Fora da fase de envio (não pago ou já enviado)",
    "cart_waiting": "Carrinho em leitura",
    "no_items": "Sem itens",
    "item_missing": "Item sem vínculo com o catálogo",
    "item_ambiguous": "Item com vínculo ambíguo",
    "item_catalog_review": "Produto em conferência",
    "quantity_unknown": "Quantidade não informada",
    "price_unknown": "Preço não informado",
    "recipient_missing": "Comprador não guardado",
    "total_unknown": "Frete ou cupom ainda não lidos",
}
SETTLED = {"cursor": "9999-12-31T00:00:00+00:00"}
# Stores the ERP does not read yet, shown from DaVinci's copy of Bling (hourly reference) while
# Bling owns them: the stores of bling_copy_order_probe.STORES (Temu) and any Temu number. At
# the switch each store's own app is authorized and its key stays on the ERP server (Bling's key
# belongs to Bling's app and leaves with it).
COPY_NOTE = "Pela cópia do Bling: o ERP ainda não lê esta conta direto"
STATUS_NAMES = {"BLING_COPY": "Cópia do Bling", "UPSELLER_COPY": "Cópia do UpSeller"}


def _copy_channel(store, number):
    channel, _ = bling_copy_order_probe.STORES.get(store, (None, None))
    if channel and number and bling_copy_order_probe.NUMBERS[channel].fullmatch(number):
        return channel
    return "temu" if number.startswith("PO-") else None


def _situation_id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def display_items(current, historical, bling_number):
    """Warehouse lines for this sale, independent of the channel's items and financials. None =
    none recorded (the sale's own items stand); [] = the mirror says the order has no item (the
    fake order DaVinci's bin emptied, 17/12/2026), the live one (30 days) or the hourly copy of
    180 days (bling_old_orders, which records [] only for that order)."""
    if current is not None:
        return current
    if historical and len(historical) > 6 and historical[0] == bling_number and historical[6]:
        return json.loads(historical[6])
    return None


def _names(db):
    return {
        (row["channel"], row["store"]): json.loads(row["data"]).get("name") or row["store"]
        for row in db.execute("SELECT channel,store,data FROM store_policies")
    }


def _bling_orders(db):
    """Bling's own number and situation for each store sale: the live mirror, else the reference."""
    import sqlite3

    from app.erp_local import bling_mirror

    live = bling_mirror.orders(db)
    if live:
        return live

    try:
        rows = db.execute("SELECT data FROM reference_rows WHERE kind='orders'").fetchall()
    except sqlite3.OperationalError:
        return {}
    seen = {}
    for row in rows:
        order = json.loads(row[0])
        if order.get("store_number"):
            seen[str(order["store_number"])] = order
    return seen


def _copied_orders(db):
    """The copy's orders of stores the ERP does not read yet: (order, number, store, channel)."""
    import sqlite3

    try:
        rows = db.execute("SELECT data FROM reference_rows WHERE kind='orders'").fetchall()
    except sqlite3.OperationalError:
        return []
    # Sales the reception already keeps (Temu from the copy of Bling, since 17/11) show once.
    read = {r[0] for r in db.execute("SELECT DISTINCT external_id FROM native_order_observations")}
    found = []
    for row in rows:
        order = json.loads(row[0])
        number = str(order.get("store_number") or "")
        store = str(order.get("store") or "")
        channel = _copy_channel(store, number)
        if not channel or number in read:
            continue
        found.append((order, number, store, channel))
    return found


def _copy_row(order, number, store, channel, bling):
    live = bling.get(number) or {}
    return {
        "number": number,
        "channel": channel,
        "store_id": store,
        "store": bling_copy_order_probe.STORES.get(store, (None, None))[1]
        or f"Temu · loja {store} no Bling",
        "created_at": str(order.get("date") or ""),
        "status": "Cópia do Bling",
        "total": f"{float(order.get('total') or 0):.2f}",
        "buyer": "",
        "skus": sorted({str(i.get("sku") or "") for i in order.get("items") or []} - {""}),
        "blocked": [COPY_NOTE],
        "bling_number": str(live.get("number") or order.get("number") or ""),
        "bling_situation": _situation_id(live.get("situation") or order.get("situation")),
        "source": "bling_copy",
    }


def _copied(db, bling):
    """Sales of stores the ERP does not read yet, as DaVinci's copy of Bling has them."""
    return [_copy_row(*found, bling) for found in _copied_orders(db)]


def _one_each(sales):
    """27/11/2026: ML Fioree was read straight since 25/11 and by the copy of Bling too (until
    17/12/2026); one sale. Same for any store kept by its Bling code (UpSeller's export) and later
    read straight."""

    def kept_copy(sale):
        return (
            bling_copy_order_probe.copied(sale["channel"], sale["store_id"])
            or str(sale["store_id"]).isdigit()
        )

    direct = {(s["channel"], s["number"]) for s in sales if not kept_copy(s)}
    return [s for s in sales if not kept_copy(s) or (s["channel"], s["number"]) not in direct]


def listing(db, query="", offset=0, limit=50, situation=None):
    """The list as it always was (search and one situation), from the same rows as the Pedidos 2
    list (store_sales_filtros): each sale only gains the new fields."""
    from app.erp_local import store_sales_filtros

    return store_sales_filtros.old_listing(db, query, offset, limit, situation)
