"""Pedidos 2 › lista das contas (M-175): filtros, colunas novas e a mesma lista para o Excel.

Every sale the list shows (store_sales: read from the accounts, plus the copy's) gains what the
Pedidos 2 columns show: the marketplace, the account's status in Portuguese, the team, the CEP,
every item with its catalog name, quantity, category and tag (a kit with its parts), whether a
label is waiting or ready, and the tracking code. The filters run on the whole list BEFORE it is
sorted and cut, so `total` is what passes them; without any, the list is the one of always.

Only reads: no situation, stock or label changes here, nothing goes to a store or to DaVinci.

Speed (29/11/2026: 11.4 thousand sales of 30 days, the list was built again on every click): the
rows are built once and kept per base while nothing they come from changes (`_signature`). An
account whose readings did not change keeps its parsed sales, so a new reading of one account
rebuilds only that one. What stops each sale (`blocked`) is worked out only for the page shown.
"""

import itertools
import json
import logging
import re
import sqlite3
import threading
import unicodedata
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from app.erp_local import (
    bling_compat,
    bling_mirror,
    bling_old_orders,
    bling_presencial,
    ml_shipping,
    native_ingest,
    stock_check,
    stock_consult,
    stock_families,
    store_objects,
    store_sales,
    tags_envio,
)
from app.erp_local import numero as numero_do_codigo
from app.erp_local.core import ERPError
from app.erp_local.equipes import equipes_do_cadastro
from app.erp_local.plataformas import nome_da_plataforma, plataformas_do_cadastro

ZONE = ZoneInfo("America/Sao_Paulo")
LIMIT_MAX = 100
MAX_LIST = 20000  # numbers or SKUs in one filter (the Chamado filter sends every number)
# The orders shipped in a period (Data > "Dia do envio"): DaVinci sends at most 180 days of them
# (services/pedidos_consulta.ENVIO_JANELA_DIAS), far more numbers than any other filter.
MAX_ENVIADOS = 100000
OPEN, TYPING = 6, 21
# The label (M-175 item 3, the preview's rule, final on 29/11/2026):
# - nothing to print (None): Full (the marketplace ships it), every order of the sale cancelled,
#   the account says sent, delivered, cancelled, being cancelled, being returned or not paid,
#   Mercado Livre's shipment already left (ml_shipping.LEFT), an object already posted (the
#   account's tracking or the system's object), or a situation other than Em aberto, Em digitação
#   and none;
# - "disponivel": a tracking code, a label already downloaded, the system's object "Disponível
#   para envio", Shopee PROCESSED (shipment arranged, label and 3PL tracking number made),
#   TikTok AWAITING_COLLECTION (label made, waiting for the carrier) or Em digitação;
# - "aguardando": Em aberto without any of that, or no situation with an object (the sale in the
#   shipping phase at its account, a label, a tracking reading or the system's object);
# - else None. A cancelled object does not count.
LABEL_SITUATIONS = {OPEN, TYPING, None}
FULL = {"AMAZON", "SHOPEE", "TIKTOK"}  # fulfilled_by when the marketplace ships it
ML_FULL = "fulfillment"  # Mercado Livre's logistic type of Full (shipment `logistic.type`)
NO_LABEL = (
    store_objects.POSTED
    | store_objects.DELIVERED
    | native_ingest.CANCELLED
    | stock_check.UNPAID
    | {
        "IN_CANCEL",
        "PENDING_CANCEL",
        "TO_RETURN",
        "RETURNED",
        "REFUNDED",
        "PARTIALLY_SHIPPING",
        "PARTIALLY_SHIPPED",
        "CLOSED",
        "RECEIVED",
        "FINISHED",
        "INVOICE_UNCONFIRMED",
        "UNFULFILLABLE",
        "CONFIRMED",
        "PARTIALLY_PAID",
    }
)
READY_STATUS = {"shopee": {"PROCESSED"}, "tiktok": {"AWAITING_COLLECTION"}}
# The system's object situations (bling_objects.STATUS): posted or further on, and ready.
POSTED_OBJECTS = {0, 1, 2, 3, 4, 7}
READY_OBJECT = 13
LABELS = {"aguardando": "Aguardando", "disponivel": "Disponível"}
NONE_KEY = "sem"
# M-908 (15/12/2026, the Filtrar of Total and Previsão de entrega in Layout): what the body says of
# the Total, and the groups of the day the store promises, in the order of the menu: before today,
# today, tomorrow, from the day after tomorrow on, and none.
TOTAL_OPS = ("igual", "maior", "menor")
PREVISAO_GRUPOS = ("vencida", "hoje", "amanha", "depois", NONE_KEY)
# M-909 (the Filtrar of Reembolso, Vídeo envio, Vídeo devolução and Devolução): which orders have
# one lives in DaVinci, so the screen sends their numbers, and what it wants: the ones that have
# it, the ones that do not, none at all (both unticked) or only the count (null).
SIM_NAO = ("reembolso", "video_envio", "video_devolucao", "devolucao")
QUER = ("sim", "nao", "nenhum", None)
# The account's status in Portuguese (the hint of "Pedido marketplace"), per marketplace.
STATUS_PT = {
    "shopee": {
        "UNPAID": "Não pago",
        "READY_TO_SHIP": "Pronto para envio",
        "PROCESSED": "Processado",
        "RETRY_SHIP": "Reenvio",
        "SHIPPED": "Enviado",
        "TO_CONFIRM_RECEIVE": "Aguardando confirmação",
        "IN_CANCEL": "Cancelamento em andamento",
        "CANCELLED": "Cancelado",
        "TO_RETURN": "Devolução solicitada",
        "COMPLETED": "Concluído",
        "INVOICE_PENDING": "Nota pendente",
    },
    "tiktok": {
        "UNPAID": "Não pago",
        "ON_HOLD": "Em espera",
        "AWAITING_SHIPMENT": "Aguardando envio",
        "AWAITING_COLLECTION": "Aguardando coleta",
        "PARTIALLY_SHIPPING": "Envio parcial",
        "IN_TRANSIT": "Em trânsito",
        "DELIVERED": "Entregue",
        "COMPLETED": "Concluído",
        "CANCELLED": "Cancelado",
    },
    "ml": {
        "CONFIRMED": "Confirmado",
        "PAYMENT_REQUIRED": "Aguardando pagamento",
        "PAYMENT_IN_PROCESS": "Pagamento em processamento",
        "PARTIALLY_PAID": "Pago em parte",
        "PAID": "Pago",
        "PARTIALLY_REFUNDED": "Reembolsado em parte",
        "PENDING_CANCEL": "Cancelamento pendente",
        "CANCELLED": "Cancelado",
    },
    "amazon": {
        "PENDING": "Pendente",
        "PENDING_AVAILABILITY": "Aguardando disponibilidade",
        "UNSHIPPED": "Não enviado",
        "PARTIALLY_SHIPPED": "Enviado em parte",
        "SHIPPED": "Enviado",
        "CANCELLED": "Cancelado",
        "UNFULFILLABLE": "Não atendível",
        "INVOICE_UNCONFIRMED": "Nota não confirmada",
    },
    "magalu": {
        "NEW": "Novo",
        "APPROVED": "Aprovado",
        "INVOICED": "Faturado",
        "SHIPPED": "Enviado",
        "DELIVERED": "Entregue",
        "CANCELED": "Cancelado",
        "CANCELLED": "Cancelado",
        "FINISHED": "Concluído",
    },
    "carrefour": {
        "STAGING": "Em análise",
        "WAITING_ACCEPTANCE": "Aguardando aceite",
        "WAITING_DEBIT": "Aguardando pagamento",
        "WAITING_DEBIT_PAYMENT": "Aguardando pagamento",
        "SHIPPING": "Pronto para envio",
        "SHIPPED": "Enviado",
        "TO_COLLECT": "Aguardando retirada",
        "RECEIVED": "Recebido",
        "CLOSED": "Concluído",
        "REFUSED": "Recusado",
        "CANCELED": "Cancelado",
        "REFUNDED": "Reembolsado",
    },
}
# What the copies say instead of a status: not an account's status (and not a name to show).
COPY_STATUSES = {"BLING_COPY", "UPSELLER_COPY"}
# What the rows come from, cheap to ask on every request: counts, last row ids and sums that change
# whenever a reading is added or replaced (the readings are only added; tracking, labels, objects
# and buyers are replaced or rewritten), and the mirror itself (rewritten whole every round).
# An account's sales are parsed again only when its readings or the links to the catalog change
# (the links are rewritten together, each with the digest of the copy they came from).
CATALOG_SQL = (
    "SELECT count(*), max(rowid) FROM products",
    "SELECT count(*), max(rowid), total(active), max(source_digest) FROM stock_routes",
)
RECIPIENTS_SQL = (
    "SELECT count(*), max(rowid), total(length(data)), total(ready) FROM native_order_recipients",
    "SELECT count(*), total(purged_at IS NOT NULL) FROM pii_keys",
)
# What every row shows from the catalog: names, kits and categories.
CONTENT_SQL = (
    "SELECT sku,name,kind,components FROM r_products",
    "SELECT sku,category_id FROM r_own_product_categories",
    "SELECT id,name FROM own_categories",
    "SELECT nomes FROM envio_tags",
    # A Tag de envio do cadastro de cada produto (M-463), da leitura que o robô guarda.
    "SELECT json_extract(dados,'$.tags_produto') FROM anuncios_flex",
)
TAGS_PRODUTO_SQL = CONTENT_SQL[-1]
# 10/12/2026, Marco: o item chega sem o armazém no código (dg019+a001) e a reserva escolhe de qual
# armazém ele sai. O livro da reserva guarda o registro escolhido (`saida`): é ele que a coluna Tag
# de envio mostra e que a cerca por tag olha.
SAIDAS_SQL = "SELECT numero,itens FROM reserva_pedidos WHERE instr(itens,'\"saida\"')>0"
SIGNATURE_SQL = (
    SAIDAS_SQL,
    *CATALOG_SQL,
    *RECIPIENTS_SQL,
    "SELECT count(*), max(rowid) FROM native_order_observations",
    "SELECT count(*), max(rowid), total(length(data)) FROM store_tracking",
    "SELECT count(*), max(rowid) FROM store_labels",
    "SELECT count(*), max(updated_at), total(length(data)) FROM store_policies",
    *CONTENT_SQL,
    "SELECT data FROM reference_meta WHERE id=1",
    "SELECT count(*), max(rowid) FROM reference_rows",
    "SELECT count(*), max(rowid), total(status), total(length(tracking)) FROM bling_objects",
    "SELECT count(*), max(rowid) FROM bling_object_orders",
    "SELECT * FROM bling_mirror_orders",
    "SELECT * FROM bling_mirror_items",
    "SELECT * FROM bling_mirror_order_display",
    bling_old_orders.SIGNATURE_SQL,
    bling_presencial.SIGNATURE_SQL,
)

_cache, _lock = {}, threading.Lock()
_parsings = itertools.count()  # which parsing of an account a sale came from


def forget():
    """Start cold (tests and the measurement)."""
    with _lock:
        _cache.clear()


def fold(value):
    """Search key: accents and case do not count."""
    text = str(value or "")
    if text.isascii():
        return text.casefold()
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def _fail(name):
    return ERPError("filtro_invalido", f"Filtro inválido: {name}.", 422)


def _qty(value):
    return "" if value is None else f"{value.normalize():f}".replace(".", ",")


def _decimal(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _day(moment):
    """The sale's day in Brasília (a moment without zone is UTC, as the stores send it)."""
    try:
        parsed = datetime.fromisoformat(str(moment).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(ZONE).date().isoformat()


def _hora(moment):
    """The sale's hour (0-23) in Brasília, by the same reading as `_day` (a moment without zone is
    UTC). None when it has no time of day (a bare date or nothing). M-1063, 17/12/2026."""
    texto = str(moment or "")
    if len(texto) <= 10:
        return None
    try:
        parsed = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(ZONE).hour


def _cep(value):
    digits = re.sub(r"\D", "", str(value or ""))
    return f"{digits[:5]}-{digits[5:]}" if len(digits) == 8 else digits


def _tag(sku, tags=()):
    """As tags que as peças do código trazem no fim (.ci; kit de dois armazéns: ".ci .sp").

    11/12/2026, Marco ("as tags não são essas, tem .us, os .dv não tão"): valem as tags de
    Cadastros › Tag de envio (`tags`: .cd .ci .dv .pi .ra .sp), não a lista fixa de lotes de
    antes (stock_families.KNOWN_LOTS: tinha .sa e .us, que não são tag, e não tinha .dv). O código
    com fim fora do cadastro (dg054.us) fica sem tag. Sem a lista lida, os lotes de sempre."""
    pecas = [p.strip().lower() for p in str(sku or "").split("+") if p.strip()]
    lista = sorted((t for t in tags if t.startswith(".") and "+" not in t), key=len, reverse=True)
    if not lista:
        lots = sorted({stock_families.lot(p) for p in pecas} - {None})
        return " ".join("." + lot for lot in lots)
    achadas = {
        next((t for t in lista if len(peca) > len(t) and peca.endswith(t)), "") for peca in pecas
    }
    return " ".join(sorted(achadas - {""}))


# 10/12/2026, Marco ("mas tá .cd esse"): o item sem armazém no código que a reserva não pôs num
# armazém segue a regra da aba Produtos (product-number.js numeroLer; no DaVinci, services/
# estoque_movimentacao.tag_do_codigo): a tag de Cadastros que TODAS as peças trazem; sem tag
# nenhuma e sem fim fora do cadastro (.us), mala e eletro ficam no ".cd". Os mesmos casos de
# erp_local_tests/tag_envio_casos.json. A Tag de envio gravada no cadastro do produto (M-463) mora
# no DaVinci: entra pela leitura que o robô guarda (`tag_do_codigo`, 11/12/2026).
TAG_PADRAO = ".cd"
_FIM_FORA = re.compile(r".(\.[a-z]{2})\Z")
_CATEGORIA_PADRAO = re.compile(r"(?:mala|eletro)", re.IGNORECASE | re.ASCII)


def tag_do_cadastro(sku, categoria, tags):
    lista = sorted((t for t in tags if t and "+" not in t), key=len, reverse=True)
    pecas = []
    for parte in str(sku or "").lower().split("+"):
        peca = parte.strip()
        tag = next((t for t in lista if len(peca) > len(t) and peca.endswith(t)), "")
        pecas.append((tag, bool(not tag and _FIM_FORA.search(peca))))
    if not pecas or any(t for t, _ in pecas):
        return pecas[0][0] if pecas and all(t == pecas[0][0] for t, _ in pecas) else ""
    padrao = (
        not any(fim for _, fim in pecas)
        and _CATEGORIA_PADRAO.match(str(categoria or "").strip()) is not None
        and TAG_PADRAO in lista
    )
    return TAG_PADRAO if padrao else ""


def _tags_produto(db):
    """{código: a Tag de envio do campo do cadastro dele} (M-463: z0218 → .dv), da última leitura
    que o robô guardou do DaVinci (anuncios_flex). Sem leitura, nenhuma."""
    lidas = _safe(db, TAGS_PRODUTO_SQL)
    try:
        dados = json.loads(lidas[0][0]) if lidas and lidas[0][0] else {}
    except (TypeError, ValueError):
        return {}
    if not isinstance(dados, dict):
        return {}
    return {
        str(sku).strip().lower(): tag.strip().lower()
        for sku, tag in dados.items()
        if isinstance(tag, str) and tag.strip()
    }


def tag_do_codigo(src, sku, categoria):
    """A Tag de envio de um código que a reserva não pôs num armazém, pela regra da aba Produtos
    (product-number.js numeroLer): a do fim do código; sem ela, a do campo Tag de envio do
    cadastro do produto (M-463: z0218 → .dv; nunca no kit com "+"), se estiver em Cadastros › Tag
    de envio; sem ela, a padrão da mala e do eletro (`tag_do_cadastro`).

    11/12/2026, Marco ("tem vários pedidos sem tag… eles têm tag calculada sim"): o campo do
    cadastro não entrava aqui, e o celular z (z2831, .dv no cadastro) aparecia sem tag."""
    tags = src.get("tags_envio", ())
    escrita = _tag(sku, tags)
    if escrita:
        return escrita
    codigo = str(sku or "").strip().lower()
    campo = "" if "+" in codigo else src.get("tags_produto", {}).get(codigo, "")
    if campo and campo in tags:
        return campo
    return tag_do_cadastro(sku, categoria, tags)


def _saidas(db):
    """{número do pedido no Bling: ((código do item, registro escolhido, armazém), …)} dos itens
    que chegaram sem o armazém no código e que a reserva pôs num armazém."""
    out = {}
    for numero, itens in _safe(db, SAIDAS_SQL):
        chosen = {}
        for item in json.loads(itens) or []:
            saida = item.get("saida") if isinstance(item, dict) else None
            if isinstance(saida, dict) and saida.get("codigo") and saida.get("armazem"):
                code = str(item.get("codigo") or "").strip().lower()
                chosen.setdefault(code, (str(saida["codigo"]), str(saida["armazem"])))
        if chosen:
            out[str(numero)] = tuple(sorted((c, *v) for c, v in chosen.items()))
    return out


def _status_name(channel, raw):
    upper = str(raw or "").upper()
    if upper in COPY_STATUSES:
        return ""
    return STATUS_PT.get(channel, {}).get(upper) or str(raw or "")


# ---------------------------------------------------------------- what the rows come from


def _safe(db, sql, args=()):
    try:
        return db.execute(sql, args).fetchall()
    except sqlite3.OperationalError:  # a table that appears with its first reading
        return []


def _signature(db, queries=SIGNATURE_SQL):
    return tuple(hash(tuple(tuple(r) for r in _safe(db, sql))) for sql in queries)


def _path(db):
    for row in db.execute("PRAGMA database_list"):
        if row[1] == "main":
            return row[2] or ":memory:"
    return ":memory:"


def _catalog(db):
    products = {
        r["sku"]: (r["name"], r["kind"], json.loads(r["components"] or "[]"))
        for r in db.execute("SELECT sku,name,kind,components FROM r_products")
    }
    categories = {
        r[0]: r[1]
        for r in _safe(
            db,
            "SELECT pc.sku,c.name FROM r_own_product_categories pc "
            "JOIN own_categories c ON c.id=pc.category_id",
        )
    }
    from app.erp_local import armazem

    if armazem.nova(db):
        # O item que chega sem o armazém é o próprio produto (o número): nome, kit e categoria dele.
        for r in db.execute("SELECT sku,name,kind,components FROM products"):
            products.setdefault(
                r["sku"], (r["name"], r["kind"], json.loads(r["components"] or "[]"))
            )
        for r in _safe(
            db,
            "SELECT pc.sku,c.name FROM own_product_categories pc "
            "JOIN own_categories c ON c.id=pc.category_id",
        ):
            categories.setdefault(r[0], r[1])
    return products, categories


def _account_sales(db, channel, store):
    """The sales of one account as read: the parts that do not change until it is read again."""
    memo, sales, parsed = {}, [], next(_parsings)
    for key, unit in native_ingest._units(db, channel, store).items():
        orders = list(unit.values())
        lines = []
        for order in orders:
            for raw in order.get("items") or []:
                memo_key = (
                    raw.get("listing_id"),
                    raw.get("variation_id"),
                    raw.get("seller_sku"),
                    raw.get("asin"),
                )
                if memo_key not in memo:
                    memo[memo_key] = native_ingest._resolve(db, store, raw, channel).get("sku")
                sku = memo[memo_key] or ""
                lines.append(
                    {
                        "sku": sku,
                        "seller_sku": raw.get("seller_sku") or "",
                        "quantity": _decimal(native_ingest._quantity(channel, raw)),
                    }
                )
        live = [o for o in orders if not native_ingest._is_cancelled(o)]
        total = sum(float((o.get("total") or {}).get("amount") or 0) for o in orders)
        sales.append(
            {
                "key": key,
                "parsed": parsed,
                "unit": unit,
                "created_at": min((o.get("created_at") or "") for o in orders),
                "raw_statuses": sorted({str(o.get("status") or "") for o in orders}),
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
                "live": sorted({str(o.get("status") or "").upper() for o in live}),
                # The day the store promises the buyer, where the reader brings it (Shopee, Amazon).
                "deliver_by": max(
                    (str(o.get("deliver_by") or "") for o in live or orders), default=""
                ),
                "fulfilled": {str(o.get("fulfilled_by") or "").upper() for o in orders} - {""},
                "total": f"{total:.2f}",
                "skus": sorted(
                    {i.get("seller_sku") or "" for o in orders for i in o.get("items") or []} - {""}
                ),
                "lines": lines,
            }
        )
    return sales


def _recipients(db):
    """Every buyer kept: (channel, store, order) → (ready, name, CEP). The name is the one the
    sale's panel shows (store_sales_resumo._client): the buyer's, else the one who receives."""
    from app.erp_local import pii

    out = {}
    for row in _safe(
        db, "SELECT channel,store,external_id,ready,data FROM native_order_recipients"
    ):
        try:
            data = pii.open_value(db, json.loads(row["data"]))
        except (ERPError, ValueError, TypeError):
            data = None
        if not isinstance(data, dict):
            continue
        recipient = data.get("recipient") or {}
        out[(row["channel"], row["store"], row["external_id"])] = (
            bool(row["ready"]),
            str((data.get("buyer") or {}).get("name") or recipient.get("name") or ""),
            _cep(recipient.get("postal_code")),
        )
    return out


def _reference(db, kind):
    return [
        json.loads(r[0]) for r in _safe(db, "SELECT data FROM reference_rows WHERE kind=?", (kind,))
    ]


def _objects(db):
    """The system's postage objects of each sale (by the marketplace's number), not cancelled."""
    out = {}
    for row in _safe(
        db,
        "SELECT r.store_number,o.tracking,o.status,o.description FROM bling_objects o "
        "JOIN bling_object_orders r ON r.order_id=o.order_id ORDER BY o.rowid",
    ):
        if "cancel" in fold(row["description"]):
            continue
        out.setdefault(str(row["store_number"] or ""), []).append(
            (str(row["tracking"] or "").strip(), row["status"])
        )
    return out


# M-759 (11/12/2026): the team of an order whose account has no integration in DaVinci comes from
# Cadastros › Contas (the reference's `contas_equipe`: store_info with a team, active and archived).
# The owner's rule: "o certo é mostrar pela cadastro → conta"; an account that arrived and is no
# longer in DaVinci is archived there, and its data stays. Nothing is made up: an account that
# matches no Conta stays without a team.
CONTA_PLATFORMS = {"mercadolivre": "ml", "tiktokshop": "tiktok"}


def _conta_key(value):
    return "".join(c for c in str(value or "").casefold() if c.isalnum())


def _conta_platform(value):
    """The platform of a Conta or the channel of an order, as one key ("Mercado Livre" = ml)."""
    key = _conta_key(value)
    return CONTA_PLATFORMS.get(key, key)


# The names written in front of an account's name that the team lookup recognises. Fixed on
# purpose (the rule from before the Plataforma register, M-756): the team, and with it the fence
# of who sees the order, does not change when someone renames a platform in the register. The
# code stays the key; only what is SHOWN follows the register.
CONTA_ROTULOS = {
    "aliexpress": "AliExpress",
    "amazon": "Amazon",
    "carrefour": "Carrefour",
    "magalu": "Magalu",
    "ml": "Mercado Livre",
    "netshoes": "Netshoes",
    "shein": "Shein",
    "shopee": "Shopee",
    "temu": "Temu",
    "tiktok": "TikTok",
}


def _conta_names(platform, name):
    """The keys a name answers by: no case, no space; and without the platform written in front
    ("ML Eron 2" = the Conta "eron2" of ml). The names in front are the fixed ones above."""
    whole = "".join(str(name or "").casefold().split())
    keys = [whole] if whole else []
    labels = {platform, _conta_key(CONTA_ROTULOS.get(platform, ""))} - {""}
    labels.update(written for written, key in CONTA_PLATFORMS.items() if key == platform)
    for label in sorted(labels, key=len, reverse=True):
        if whole.startswith(label):
            rest = whole[len(label) :].lstrip("-·|:_/")
            if rest and rest not in keys:
                keys.append(rest)
    return keys


def _contas_por(contas, campo):
    """What the Contas say of `campo` ("team", "name"), by store code, by integration and by
    (platform, name). An active Conta comes before an archived one; two Contas of the same kind
    with the same key and different values give none (None: it is not guessed)."""
    by_code, by_integration, by_name = {}, {}, {}
    for archived in (False, True):
        codes, integrations, names = {}, {}, {}
        for conta in contas:
            value = str(conta.get(campo) or "").strip()
            if not value or bool(conta.get("archived")) != archived:
                continue
            code = str(conta.get("bling_store_id") or "").strip()
            if code:
                codes.setdefault(code, set()).add(value)
            integration = str(conta.get("integration_id") or "").strip()
            if integration:
                integrations.setdefault(integration, set()).add(value)
            platform = _conta_platform(conta.get("platform"))
            for key in _conta_names(platform, conta.get("name")):
                names.setdefault((platform, key), set()).add(value)
        for found, seen in (
            (by_code, codes),
            (by_integration, integrations),
            (by_name, names),
        ):
            for key, values in seen.items():
                found.setdefault(key, next(iter(values)) if len(values) == 1 else None)
    return {"codigo": by_code, "integracao": by_integration, "nome": by_name}


def _contas_equipe(contas):
    """The team of each Conta (M-759)."""
    return _contas_por(contas, "team")


def _na_conta(contas, channel, name, *, code="", integration=""):
    """What the Conta of an account says (`contas` = _contas_por), or None: the Conta with this
    store code; else the one linked to this integration; else platform + account name."""
    found = contas["codigo"].get(code) or contas["integracao"].get(integration)
    if found:
        return found
    platform = _conta_platform(channel)
    for key in _conta_names(platform, name):
        found = contas["nome"].get((platform, key))
        if found:
            return found
    return None


def _equipe(src, channel, store, name):
    """The team of an account's orders: the integration's (as always) or, without it, the one of
    Cadastros › Contas — a) the Conta with this store code; b) platform + account name."""
    team = src["teams"].get(store) or src["teams"].get(src["by_code"].get(store, ""))
    if team:
        return team
    return _na_conta(
        src.get("contas") or _contas_por((), "team"), channel, name, code=str(store or "")
    )


# M-970 (16/12/2026): the name of the account is the one of Cadastros › Contas (account_name), no
# longer the integration's or the store's ("Temu Eron" = the Conta "eron"). Found as the team is
# (M-759), active and archived Contas, with one step more: the Integração column of the Conta. An
# account the ERP reads is known by its integration, so its store code comes from DaVinci's stores
# (`code_of`): it is how the Shopee "Atlas" (code 205468332) is the Conta "jlas". Only shown: the
# `store` of the sale stays what it was.
def _conta(src, channel, store, name):
    """(the name shown, the key of the Conta). Without a Conta the name stays the one of before
    and the key is the store's own: it never joins another store in the Contas menu."""
    memo = src.setdefault("conta_memo", {})
    key = (channel, store, name)
    if key not in memo:
        store = str(store or "")
        found = _na_conta(
            src.get("contas_nome") or _contas_por((), "name"),
            channel,
            name,
            code=(src.get("code_of") or {}).get(store, store),
            integration=src["by_code"].get(store, store),
        )
        memo[key] = (found, ("conta", found)) if found else (name, ("loja", store))
    return memo[key]


def _parsed(raw, before_raw, before):
    """JSON texts parsed, reusing the previous build's for the texts that did not change."""
    return {
        k: before[k] if before_raw.get(k) == v and k in before else json.loads(v)
        for k, v in raw.items()
    }


def _sources(db, before=None):
    """Everything a row shows besides its account's readings. The catalog (and the items made
    from it) and the unchanged texts come from the previous build."""
    before = before or {}
    catalog = _signature(db, CONTENT_SQL)
    if before.get("catalog") == catalog:
        products, categories, items = before["products"], before["categories"], before["items"]
    else:
        (products, categories), items = _catalog(db), {}
    teams = {str(t.get("id")): str(t.get("team")) for t in _reference(db, "teams") if t.get("team")}
    by_code = {
        str(s.get("bling_store_id")): str(s.get("integration_id"))
        for s in _reference(db, "stores")
        if s.get("bling_store_id") and s.get("integration_id")
    }
    mirror_raw = dict(_safe(db, "SELECT store_number,items FROM bling_mirror_items"))
    display_raw = dict(_safe(db, "SELECT store_number,items FROM bling_mirror_order_display"))
    # Bling's orders of the last 180 days (read once an hour): reread only when they changed.
    old_sig = _signature(db, (bling_old_orders.SIGNATURE_SQL,))
    old = before["old"] if before.get("old_sig") == old_sig else bling_old_orders.all_orders(db)
    tracking_raw = {
        (r["channel"], r["store"], r["number"]): r["data"]
        for r in _safe(db, "SELECT channel,store,number,data FROM store_tracking")
    }
    # M-758 (Prévia 144, 11/12/2026): the Plataforma register (Cadastros › Contas › Plataforma,
    # M-756) as the ERP's copy has it: the name each order shows and the Plataforma menu. The
    # channel code stays the key of everything; a channel outside the register keeps its code.
    plataformas = plataformas_do_cadastro(db)
    return {
        "products": products,
        "categories": categories,
        "names": store_sales._names(db),
        "bling": store_sales._bling_orders(db),
        "old": old,
        "old_sig": old_sig,
        "mirror_raw": mirror_raw,
        "mirror": _parsed(mirror_raw, before.get("mirror_raw", {}), before.get("mirror", {})),
        "display_raw": display_raw,
        "display": _parsed(display_raw, before.get("display_raw", {}), before.get("display", {})),
        "teams": teams,
        "by_code": by_code,
        "code_of": {integration: code for code, integration in by_code.items()},
        "contas": _contas_equipe(_reference(db, "contas_equipe")),
        # M-970: the name of every Conta, also of the ones without a team.
        "contas_nome": _contas_por(_reference(db, "contas_cadastro"), "name"),
        "plataformas": plataformas,
        # M-939: Cadastros › Venda › Equipe (the names; every order keeps the team's number).
        "equipes_cadastro": equipes_do_cadastro(db),
        "tracking_raw": tracking_raw,
        "tracking": _parsed(
            tracking_raw, before.get("tracking_raw", {}), before.get("tracking", {})
        ),
        "labels": {
            (r[0], r[1], r[2]) for r in _safe(db, "SELECT channel,store,number FROM store_labels")
        },
        "objects": _objects(db),
        "situations": bling_compat.situation_names(db)[0],
        "saidas": _saidas(db),
        "tags_envio": tags_envio.lidas(db),
        "tags_produto": _tags_produto(db),
        "items": items,
        "catalog": catalog,
    }


# ---------------------------------------------------------------- one row


def _descricao(src, record, sku, product):
    """M-743: a Descrição do produto no cadastro para a coluna Descrição de Pedidos (tela, Excel e
    busca). O registro do item (o código, ou o da reserva); sem ele, pelo número: o código sem o
    armazém do fim, só as tags de Cadastros › Tag de envio (dg010 acha dg010.ci; .us e outros fins
    fora da lista ficam inteiros), o kit pelo kit. Sem nada, "" (a tela mostra o título do anúncio)."""
    if product and product[0]:
        return product[0]
    tags = src.get("tags_envio") or ()
    if not tags:
        return ""
    por_numero = src.get("descricao_por_numero")
    if por_numero is None:
        por_numero = {}
        for code, (nome, kind, _) in src["products"].items():
            if nome:
                por_numero.setdefault((kind == "kit", numero_do_codigo.numero(code, tags)), nome)
        src["descricao_por_numero"] = por_numero
    n = numero_do_codigo.numero(sku, tags)
    kit = "+" in str(sku)
    return por_numero.get((kit, n)) or por_numero.get((not kit, n)) or ""


def _item(src, sku, name, quantity, saida=None):
    """One item as the columns show it; a kit with its parts (quantity = kit × part). With what
    the filters and the search look at. Kept per build: many sales sell the same thing.

    `saida` = (registro, armazém) of an item that came without the armazém in its code: the code
    shown is the item's own, and the name, the category, the parts and the tag are the chosen
    record's."""
    memo_key = (sku, name, quantity, saida)
    found = src["items"].get(memo_key)
    if found:
        return found
    record = saida[0] if saida else sku
    product = src["products"].get(record)
    kit = bool(product and product[1] == "kit")
    tag = saida[1] if saida else tag_do_codigo(src, sku, src["categories"].get(record, ""))
    parts = []
    if kit:
        for part in product[2]:
            code = str(part.get("sku") or "")
            per_kit = _decimal(part.get("quantity"))
            info = src["products"].get(code)
            parts.append(
                {
                    "sku": code,
                    "nome": info[0] if info else "",
                    "quantidade": _qty(
                        None if quantity is None or per_kit is None else quantity * per_kit
                    ),
                    "por_kit": _qty(per_kit),
                    "categoria": src["categories"].get(code, ""),
                    # 11/12/2026, Marco: a peça segue a mesma regra do item (a mala b007.12 do kit
                    # b007.8.12 é .cd, não "sem tag") e, sem tag própria, sai do armazém do kit.
                    "tag": tag_do_codigo(src, code, src["categories"].get(code, "")) or tag,
                }
            )
    item = {
        "sku": sku,
        "nome": name or (product[0] if product else "") or "",
        "quantidade": _qty(quantity),
        "categoria": src["categories"].get(record, ""),
        "tag": tag,
        "kit": kit,
        "componentes": parts,
        "descricao": _descricao(src, record, sku, product),
    }
    if saida:
        item["registro"] = record
    pieces = [item, *parts]
    facets = (
        frozenset(fold(p["sku"]) for p in pieces) - {""} | ({fold(record)} if saida else set()),
        frozenset(p["categoria"] for p in pieces),
        frozenset(t for p in pieces for t in (p["tag"].split() or [""])),
        [fold(w) for p in pieces for w in (p["sku"], p["nome"])]
        + ([fold(record)] if saida else [])
        # M-743: a busca acha também pela Descrição do cadastro (a coluna Descrição da tela).
        + ([fold(item["descricao"])] if item["descricao"] else []),
    )
    src["items"][memo_key] = found = (item, facets)
    return found


def _label(row, sale, src, has_object):
    situation = row["bling_situation"]
    if situation not in LABEL_SITUATIONS:
        return None
    channel, key = row["channel"], (row["channel"], row["store_id"], row["number"])
    track = src["tracking"].get(key) or {}
    objects = src["objects"].get(row["number"], [])
    if sale is not None:
        if sale["fulfilled"] & FULL or str(track.get("carrier") or "").lower() == ML_FULL:
            return None
        if not sale["live"] or set(sale["live"]) & NO_LABEL:
            return None
    if channel == "ml" and str(track.get("status") or "").lower() in ml_shipping.LEFT:
        return None
    if str(track.get("status") or "").upper() in store_objects.POSTED | store_objects.DELIVERED:
        return None
    if any(status in POSTED_OBJECTS for _, status in objects):
        return None
    ready = sale is not None and set(sale["live"]) & READY_STATUS.get(channel, set())
    if (
        row["rastreio"]
        or key in src["labels"]
        or any(status == READY_OBJECT for _, status in objects)
        or ready
        or situation == TYPING
    ):
        return "disponivel"
    if situation == OPEN or (situation is None and has_object):
        return "aguardando"
    return None


def _finish(row, src, lines, sale=None):
    """The new columns of one sale and what the filters look at (keys starting with `_`)."""
    channel, store = row["channel"], row["store_id"]
    key = (channel, store, row["number"])
    chosen = {c: (r, a) for c, r, a in src["saidas"].get(row.get("bling_number") or "", ())}
    made = []
    for ln in lines:
        code = ln["sku"] or ln.get("seller_sku") or ""
        saida = chosen.get(str(code).strip().lower())
        made.append(_item(src, code, ln.get("name"), ln["quantity"], saida))
    items = [m[0] for m in made]
    # The records the reserve chose for the items without the armazém: what the fence looks at.
    row["registros"] = sorted({r for r, _ in chosen.values()})
    track = src["tracking"].get(key) or {}
    objects = src["objects"].get(row["number"], [])
    code = str(track.get("tracking_number") or "").strip() or next((t for t, _ in objects if t), "")
    row["plataforma"] = nome_da_plataforma(channel, src["plataformas"])
    if sale is None:
        row["status_nome"] = ""
    else:
        row["status_nome"] = ", ".join(
            sorted({_status_name(channel, s) for s in sale["raw_statuses"]} - {""})
        )
    row["equipe"] = _equipe(src, channel, store, row.get("store"))
    # M-970: the name of Cadastros › Contas, for the column, the menu and the Excel. `store` (the
    # name of before) stays for who already reads it.
    row["conta"], row["_conta"] = _conta(src, channel, store, row.get("store"))
    # A copy: Bling's hourly copy (`source`) or a sale the ERP keeps as read from a copy (Bling's
    # or UpSeller's export, without `source` as always). The ERP does not read that account: the
    # screen offers no label, no tracking read and no change on it.
    row["copia"] = bool(row.get("source")) or (
        sale is not None and any(str(s).upper() in COPY_STATUSES for s in sale["raw_statuses"])
    )
    row["itens"] = items
    row["rastreio"] = code or None
    # 01/12/2026, the owner: "o previsto de entrega das lojas… de cada pedido". The day each store
    # promises the buyer, as the store has it: Shopee and Amazon in the order, Mercado Livre in
    # the shipment. TikTok does not say one (only its deadlines to post and collect); the copies
    # and the stores read by a sheet have none.
    promised = (sale or {}).get("deliver_by") or str(track.get("estimated_delivery") or "")
    promised = _day(promised) if promised else ""
    row["previsao_entrega"] = "/".join(reversed(promised.split("-"))) if promised else ""
    # The same day to filter by (AAAA-MM-DD). Never its group ("hoje"): the rows outlive the day.
    row["_previsao"] = promised
    in_phase = False
    if sale is not None:
        allowed = native_ingest.OPEN_STATUS.get(channel, set())
        in_phase = bool(set(sale["live"]) & allowed)
        if (
            in_phase
            and channel == "ml"
            and (str(track.get("status") or "").lower() in ml_shipping.LEFT)
        ):
            in_phase = False
    has_object = bool(in_phase or key in src["labels"] or track or objects)
    row["etiqueta"] = _label(row, sale, src, has_object)
    skus, cats, tags, words = set(), set(), set(), []
    for _, (f_skus, f_cats, f_tags, f_words) in made:
        skus |= f_skus
        cats |= f_cats
        tags |= f_tags
        words += f_words
    row["_skus"], row["_cats"], row["_tags"] = skus, cats, tags
    row["_day"] = _day(row["created_at"])
    # The day the screen shows (dd/mm/aaaa): Brasília's, the one the Data filter and the Excel use
    # (the stores send the moment in UTC: a sale at 22:30 here is the next day there).
    row["data"] = "/".join(reversed(row["_day"].split("-"))) if row["_day"] else ""
    row["_text"] = "\x00".join(
        [
            *(
                fold(w)
                for w in [
                    row["number"],
                    row["bling_number"],
                    row["buyer"],
                    row["store"],
                    *row["skus"],
                    *row.get("bling_skus", []),
                ]
            ),
            *words,
        ]
    )
    # The search of always (GET /store-sales): the same text it looked in.
    row["_old_text"] = " ".join(
        [
            row["number"],
            row.get("bling_number") or "",
            row["store"],
            row["status"],
            row["buyer"],
            *row["skus"],
            *row.get("bling_skus", []),
        ]
    ).casefold()
    return row


def _old_link(src, number):
    """Bling's number and situation of a sale older than the live mirror's 30 days."""
    order = src["old"].get(number)
    return {"number": order[0], "situation": order[1]} if order else {}


def _named(readings):
    """The name and the CEP a sale shows, from its orders' readings (_recipients). A complete
    reading comes first; one with something missing (a city without its official code, say) still
    names the buyer, as the sale's panel does."""
    buyer, kept_name, cep = None, "", ""
    for reading in readings:
        if not reading:
            continue
        if reading[0] and buyer is None:
            buyer, cep = reading[1], reading[2]
        kept_name = kept_name or reading[1]
        if not cep:
            cep = reading[2]
    return buyer or kept_name, cep


def _direct_row(src, recipients, channel, store, sale, before):
    """One sale read from its account. The row of the previous build is kept when nothing it
    shows changed (a new reading elsewhere rebuilds only what it touches)."""
    key = sale["key"]
    bling = src["bling"].get(key) or _old_link(src, key)
    historical = src["old"].get(key)
    readings = tuple(recipients.get((channel, store, e)) for e in sale["unit"])
    memo = (
        sale["parsed"],
        bling.get("number"),
        bling.get("situation"),
        src["mirror_raw"].get(key),
        src["display_raw"].get(key),
        historical if key not in src["display"] else None,
        readings,
        src["tracking_raw"].get((channel, store, key)),
        (channel, store, key) in src["labels"],
        tuple(src["objects"].get(key, ())),
        _equipe(src, channel, store, src["names"].get((channel, store), store)),
        _conta(src, channel, store, src["names"].get((channel, store), store)),
        src["names"].get((channel, store), store),
        nome_da_plataforma(channel, src["plataformas"]),
        src["catalog"],
        src["saidas"].get(str(bling.get("number") or "")),
    )
    kept = before.get((channel, store, key))
    if kept is not None and kept["_memo"] == memo:
        return kept
    buyer, cep = _named(readings)
    mirror = src["mirror"].get(key) or []
    row = {
        "number": key,
        "channel": channel,
        "store_id": store,
        "store": src["names"].get((channel, store), store),
        "created_at": sale["created_at"],
        "status": sale["status"],
        "total": sale["total"],
        "buyer": buyer,
        "skus": sale["skus"],
        "bling_skus": sorted({b["sku"] for b in mirror}),
        "blocked": None,
        "bling_number": str(bling.get("number") or ""),
        "bling_situation": store_sales._situation_id(bling.get("situation")),
        "cep": cep,
        "_ref": ("unit", channel, store, key),
        "_unit": sale["unit"],
        "_memo": memo,
    }
    products = src["products"]
    lines = [
        {**ln, "name": (products.get(ln["sku"]) or ("",))[0] if ln["sku"] else ""}
        for ln in sale["lines"]
    ]
    if mirror:
        lines = _with_lots(src, mirror, lines)
    display = store_sales.display_items(src["display"].get(key), historical, row["bling_number"])
    return _finish_display(row, src, lines, display, sale)


def _finish_display(row, src, lines, display, sale=None):
    """Keep the commercial representation for groups outside the corrected items' stock tags."""
    original = _finish(row, src, lines, sale)
    if display is None:
        return original
    recorded = [{**item, "quantity": _decimal(item["quantity"])} for item in display]
    shown = _finish(dict(original), src, recorded, sale)
    if shown["itens"] != original["itens"]:
        shown["_original_items"] = {
            key: original[key] for key in ("itens", "_skus", "_tags", "_cats", "_text")
        }
    return shown


def _with_lots(src, mirror, lines):
    """bling_mirror.with_bling_lots with the mirror already read: while the system has the sale,
    its items show the lot it has, paired by product and quantity (a line split in two lots shows
    both). Same rule, same result (test_store_sales_lista)."""
    left = [{"sku": b["sku"], "quantity": Decimal(b["quantity"])} for b in mirror]
    shown = []
    for line in lines:
        mine = bling_mirror.family(line.get("sku") or line.get("seller_sku"))
        need = line.get("quantity")
        taken = []
        for b in left:
            if not mine or bling_mirror.family(b["sku"]) != mine or b["quantity"] <= 0:
                continue
            if need is not None and need <= 0:
                break
            use = b["quantity"] if need is None else min(b["quantity"], need)
            taken.append((b["sku"], use))
            b["quantity"] -= use
            if need is not None:
                need -= use
        if not taken or (len(taken) == 1 and taken[0][0] == line.get("sku")):
            shown.append(line)
            continue
        if need:
            taken.append((line.get("sku") or "", need))
        for sku, quantity in taken:
            product = src["products"].get(sku)
            shown.append(
                {
                    **line,
                    "sku": sku,
                    "name": product[0] if product else line.get("name", ""),
                    "quantity": quantity,
                }
            )
    return shown


def _copy_rows(db, src, recipients):
    rows = []
    for order, number, store, channel in store_sales._copied_orders(db):
        row = store_sales._copy_row(order, number, store, channel, src["bling"])
        reading = recipients.get((channel, store, number))
        row["cep"] = reading[2] if reading else ""
        row["_ref"] = ("copy",)
        lines = []
        for item in order.get("items") or []:
            sku = str(item.get("sku") or "")
            lines.append(
                {
                    "sku": sku,
                    "seller_sku": sku,
                    "name": str(item.get("name") or ""),
                    "quantity": _decimal(item.get("quantity")),
                }
            )
        display = store_sales.display_items(
            src["display"].get(number), src["old"].get(number), row["bling_number"]
        )
        rows.append(_finish_display(row, src, lines, display))
    return rows


def _presenciais(db, src):
    rows = []
    for number, data in _safe(db, bling_presencial.SIGNATURE_SQL):
        order = json.loads(data)
        lines = [{**item, "quantity": _decimal(item["quantity"])} for item in order["items"]]
        row = {
            "number": "",
            "bling_number": number,
            "channel": bling_presencial.CHANNEL,
            "store_id": bling_presencial.STORE,
            "store": order["name"] or bling_presencial.NAME,
            "created_at": bling_old_orders.moment(order["day"]),
            "status": "Cópia do Bling",
            "source": "bling_copy",
            "total": order["total"],
            "skus": sorted({i["sku"] for i in lines}),
            "bling_situation": store_sales._situation_id(order["situation"]),
            "buyer": "",
            "cep": "",
            "blocked": ["Venda presencial consultada pelo Bling"],
            "_ref": ("copy",),
        }
        _finish(row, src, lines)
        row["equipe"] = order["equipe"]
        row["plataforma"] = "Presencial"
        rows.append(row)
    return rows


def _old_rows(db, src, have, before):
    """The orders of the last 180 days the ERP did not read (`have`: the numbers it has), as
    Bling has them: a copy, in the account the store code belongs to. A row of the previous build
    is kept while nothing it shows changed (the hourly reading changes a few)."""
    before = before or {}
    accounts = bling_old_orders.accounts(db, src["names"], _reference(db, "stores"))
    kept, rows = {}, []
    for number, order in src["old"].items():
        account = accounts.get(order[3])
        if account is None or number in have:
            continue
        channel, store, name = account
        live = src["bling"].get(number) or {}
        memo = (
            order,
            account,
            live.get("number"),
            live.get("situation"),
            src["display_raw"].get(number),
            src["tracking_raw"].get((channel, store, number)),
            (channel, store, number) in src["labels"],
            tuple(src["objects"].get(number, ())),
            _equipe(src, channel, store, name),
            _conta(src, channel, store, name),
            nome_da_plataforma(channel, src["plataformas"]),
            src["catalog"],
            src["saidas"].get(str(live.get("number") or order[0])),
        )
        row = before.get(number)
        if row is None or row["_memo"] != memo:
            items = json.loads(order[5])
            row = {
                "number": number,
                "channel": channel,
                "store_id": store,
                "store": name,
                "created_at": bling_old_orders.moment(order[2]),
                "status": "Cópia do Bling",
                "total": order[4] or "0.00",
                "buyer": "",
                "skus": sorted({i["sku"] for i in items}),
                "blocked": [bling_old_orders.NOTE],
                "bling_number": str(live.get("number") or order[0]),
                "bling_situation": store_sales._situation_id(live.get("situation") or order[1]),
                "source": "bling_copy",
                "cep": "",
                "_ref": ("copy",),
                "_memo": memo,
            }
            lines = [
                {
                    "sku": i["sku"],
                    "seller_sku": i["sku"],
                    "name": i.get("name", ""),
                    "quantity": _decimal(i["quantity"]),
                }
                for i in items
            ]
            display = store_sales.display_items(
                src["display"].get(number), order, row["bling_number"]
            )
            row = _finish_display(row, src, lines, display)
        kept[number] = row
        rows.append(row)
    return rows, kept


def _options(rows, situations, tags_envio=(), plataformas=()):
    """As opções dos menus. As da Tag de envio são as de Cadastros › Tag de envio (`tags_envio`),
    todas, também a que nenhum pedido tem agora (11/12/2026, Marco: faltava a .dv e sobravam .sa e
    .us); sem a lista (não lida ainda, ou a pessoa tem cerca), as que os pedidos trazem — que já
    são só as do cadastro (`_tag`).
    M-758 (11/12/2026): as da Plataforma são as do cadastro Plataforma (`plataformas`, M-756), com o
    Nome do cadastro, também a que nenhum pedido tem; e a que aparece nos pedidos sem estar no
    cadastro (a Presencial, um canal novo), com o nome de hoje — nada some. A–Z; o valor é o
    código.
    M-970 (16/12/2026): as Contas têm o nome do Cadastros › Contas, e as lojas que dão a mesma conta
    (a "fiore" e a "ML Fioree") são UMA opção, que filtra todas: `lojas` diz quais e `store_id` é a
    primeira delas, sempre a mesma enquanto as lojas forem as mesmas (`contas_inteiras`)."""
    accounts, platforms, teams, found, cats, tags = {}, {}, set(), set(), set(), set()
    for row in rows:
        platforms[row["channel"]] = row["plataforma"]
        accounts.setdefault(
            (row["channel"], row["_conta"]),
            {
                "channel": row["channel"],
                "lojas": set(),
                "nome": row["conta"],
                "plataforma": row["plataforma"],
                "equipe": row["equipe"],
            },
        )["lojas"].add(row["store_id"])
        if row["equipe"]:
            teams.add(row["equipe"])
        if row["bling_situation"] is not None:
            found.add(row["bling_situation"])
        cats.update(row["_cats"])
        tags.update(row["_tags"])
    for p in plataformas:
        platforms[p["codigo"]] = p["nome"]
    for account in accounts.values():
        account["lojas"] = sorted(account["lojas"])
        account["store_id"] = account["lojas"][0]
    return {
        "plataformas": sorted(
            ({"id": k, "nome": v} for k, v in platforms.items()),
            key=lambda p: (fold(p["nome"]), p["id"]),
        ),
        "contas": sorted(
            accounts.values(), key=lambda a: (fold(a["plataforma"]), fold(a["nome"]), a["store_id"])
        ),
        "equipes": sorted(teams),
        "situacoes": sorted(
            ({"id": s, "nome": situations.get(str(s)) or f"Situação {s}"} for s in found),
            key=lambda s: (fold(s["nome"]), s["id"]),
        ),
        "categorias": sorted(cats - {""}, key=fold),
        "tags": sorted(
            {t for t in tags_envio if t.startswith(".") and "+" not in t} or tags - {""}, key=fold
        ),
    }


def _build(db, previous):
    """All the rows, newest first, and the options of the menus."""
    catalog_sig = _signature(db, CATALOG_SQL)
    old_accounts = (previous or {}).get("accounts", {})
    accounts = {}
    src = _sources(db, (previous or {}).get("src"))
    for row in db.execute(
        "SELECT channel,store,count(*),max(rowid) FROM native_order_observations "
        "GROUP BY channel,store"
    ):
        channel, store = row[0], row[1]
        sig = (row[2], row[3], catalog_sig)
        kept = old_accounts.get((channel, store))
        accounts[(channel, store)] = (
            kept if kept and kept[0] == sig else (sig, _account_sales(db, channel, store))
        )
    recipients_sig = _signature(db, RECIPIENTS_SQL)
    if previous and previous.get("recipients_sig") == recipients_sig:
        recipients = previous["recipients"]
    else:
        recipients = _recipients(db)
    before = {r["_ref"][1:]: r for r in (previous or {}).get("rows", []) if r["_ref"][0] == "unit"}
    rows = []
    for (channel, store), (_, sales) in accounts.items():
        for sale in sales:
            rows.append(_direct_row(src, recipients, channel, store, sale, before))
    rows = store_sales._one_each(rows)
    rows.extend(_copy_rows(db, src, recipients))
    old_rows, old_kept = _old_rows(
        db, src, {r["number"] for r in rows}, (previous or {}).get("old_rows")
    )
    rows.extend(old_rows)
    # The channel and physical copies can be from different readings during a correction.
    physical = _presenciais(db, src)
    if physical:
        system_numbers = {r["bling_number"] for r in rows}
        rows.extend(r for r in physical if r["bling_number"] not in system_numbers)
    rows.sort(key=lambda s: s["created_at"], reverse=True)
    return {
        "src": src,
        "old_rows": old_kept,
        "accounts": accounts,
        "recipients": recipients,
        "recipients_sig": recipients_sig,
        "rows": rows,
        "options": _options(rows, src["situations"], src.get("tags_envio", ()), src["plataformas"]),
        "situations": src["situations"],
        "plataformas": src["plataformas"],
        "equipes_cadastro": src["equipes_cadastro"],
    }


def rows(db):
    """The whole list (kept while nothing it comes from changes)."""
    signature, path = _signature(db), _path(db)
    with _lock:
        cached = _cache.get(path)
        if cached and cached.get("signature") == signature:
            return cached
        built = _build(db, cached)
        built["signature"] = signature
        _cache[path] = built
        return built


# ---------------------------------------------------------------- filters


def _list(body, name, *, items=MAX_LIST, dentro_de=None):
    """`dentro_de`: the filter this list is a part of, the one a refusal names (its own name would
    be the one of another filter: "numeros", "de")."""
    value = body.get(name)
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > items:
        raise _fail(dentro_de or name)
    out = []
    for v in value:
        if isinstance(v, bool) or not isinstance(v, str | int) or len(str(v)) > 200:
            raise _fail(dentro_de or name)
        out.append(str(v).strip())
    return out


def _date(body, name, *, dentro_de=None):
    value = body.get(name)
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise _fail(dentro_de or name) from None


def _today():
    return datetime.now(ZONE).date()


def _total(body):
    """M-908: {"op": "igual"|"maior"|"menor", "valor": "1000.00"} (a dot, no thousands) → (op,
    Decimal). "1.000,00" is refused, never read as another number."""
    value = body.get("total")
    if value is None:
        return None
    if not isinstance(value, dict) or value.get("op") not in TOTAL_OPS:
        raise _fail("total")
    amount = _decimal(value.get("valor"))
    if amount is None or amount < 0:
        raise _fail("total")
    return value["op"], amount


def _previsao(body):
    """M-908: {"grupos": [PREVISAO_GRUPOS] | None, "de", "ate": AAAA-MM-DD | None}, the groups and
    the dates together; no group at all = nothing passes."""
    value = body.get("previsao")
    if value is None:
        return None
    if not isinstance(value, dict):
        raise _fail("previsao")
    groups = _list(value, "grupos", dentro_de="previsao")
    if groups is not None and not set(groups) <= set(PREVISAO_GRUPOS):
        raise _fail("previsao")
    return {
        "grupos": None if groups is None else set(groups),
        "de": _date(value, "de", dentro_de="previsao"),
        "ate": _date(value, "ate", dentro_de="previsao"),
    }


def _sim_nao(body):
    """M-909: {SIM_NAO: {"numeros": [the system's or the marketplace's], "quer": QUER}} →
    {name: (numbers, quer)}. A list that did not come is refused: read as empty, every order would
    be a "não"."""
    value = body.get("sim_nao")
    if value is None:
        return None
    if not isinstance(value, dict) or not set(value) <= set(SIM_NAO):
        raise _fail("sim_nao")
    out = {}
    for name, ask in value.items():
        if ask is None:
            continue
        if not isinstance(ask, dict) or ask.get("quer") not in QUER:
            raise _fail("sim_nao")
        numbers = _list(ask, "numeros", items=MAX_ENVIADOS, dentro_de="sim_nao")
        if numbers is None:
            raise _fail("sim_nao")
        out[name] = (set(numbers) - {""}, ask.get("quer"))
    return out


def _status_plataforma(body):
    """M-909: {"casos": {text: [the system's numbers]}, "fora": [texts]} → ({number: text}, texts).
    The cases are DaVinci's (Logística); `fora` are the texts the person unticked: one nobody
    knew yet goes on showing. No `fora` = only the count."""
    value = body.get("status_plataforma")
    if value is None:
        return None
    if not isinstance(value, dict) or not isinstance(value.get("casos"), dict):
        raise _fail("status_plataforma")
    cases, total = {}, 0
    for text in value["casos"]:
        numbers = _list(value["casos"], text, items=MAX_ENVIADOS, dentro_de="status_plataforma")
        total += len(numbers or ())
        if numbers is None or len(text) > 200 or total > MAX_ENVIADOS:
            raise _fail("status_plataforma")
        cases.update(dict.fromkeys(numbers, text.strip()))
    cases.pop("", None)
    return cases, set(_list(value, "fora", dentro_de="status_plataforma") or ())


# 08/12/2026 (Marco, beside the Controle de Estoque list, which starts at the oldest order: "qual a
# ordem utilizada, como podemos chegar num comum"): the order the screen asks for by clicking the
# header of Data (the purchase) or of Número (the system's number). Absent = newest purchase first,
# as always. The page is cut after the order, and the Excel follows it.
DEFAULT_ORDER = "data_desc"
# Qtd (same day, beside the QTD of Controle de Estoque): the units of the sale, its items summed.
ORDERS = (DEFAULT_ORDER, "data_asc", "numero_asc", "numero_desc", "qtd_desc", "qtd_asc")


def _order(body):
    value = body.get("ordem")
    if value is None:
        return DEFAULT_ORDER
    if not isinstance(value, str) or value not in ORDERS:
        raise _fail("ordem")
    return value


def _system_number(row):
    number = str(row["bling_number"] or "")
    return int(number) if number.isdigit() else None


def _units_sold(row):
    units = [_decimal(str(i.get("quantidade") or "").replace(",", ".")) for i in row["itens"]]
    units = [u for u in units if u is not None]
    return sum(units) if units else None


def ordered(chosen, order):
    """`chosen` (newest first, as the list is kept) in the order asked.

    A sale without the value goes last in both directions, like an empty cell in a spreadsheet;
    sales with the same value stay newest first."""
    if order == "data_asc":
        return sorted(chosen, key=lambda s: (not s["created_at"], s["created_at"]))
    if order in ("numero_asc", "numero_desc"):
        sign = 1 if order == "numero_asc" else -1
        return sorted(
            chosen,
            key=lambda s: (
                (number := _system_number(s)) is None,
                sign * (number or 0),
            ),
        )
    if order in ("qtd_asc", "qtd_desc"):
        sign = 1 if order == "qtd_asc" else -1
        return sorted(
            chosen,
            key=lambda s: ((units := _units_sold(s)) is None, sign * (units or 0)),
        )
    return chosen


def filters(body):
    """The body of POST /store-sales/lista (and of the Excel) as the filters to run.

    Absent or null = no filter; an empty list = nothing passes; filters hold together."""
    if body is None:
        body = {}
    if not isinstance(body, dict):
        raise _fail("corpo")
    q = body.get("q")
    if q is not None and (not isinstance(q, str) or len(q) > 300):
        raise _fail("busca")
    f = {"q": fold((q or "").strip())}
    f["plataformas"] = None if (v := _list(body, "plataformas")) is None else set(v)
    contas = body.get("contas")
    if contas is None:
        f["contas"] = None
    elif not isinstance(contas, list) or len(contas) > MAX_LIST:
        raise _fail("contas")
    else:
        pairs = set()
        for c in contas:
            if not isinstance(c, dict):
                raise _fail("contas")
            pairs.add((str(c.get("channel") or ""), str(c.get("store_id") or "")))
        f["contas"] = pairs
    f["equipes"] = None if (v := _list(body, "equipes")) is None else set(v)
    situations = _list(body, "situacoes")
    if situations is None:
        f["situacoes"] = None
    else:
        chosen = set()
        for s in situations:
            if s == NONE_KEY:
                chosen.add(None)
            elif s.isdigit():
                chosen.add(int(s))
            else:
                raise _fail("situacoes")
        f["situacoes"] = chosen
    f["data_de"], f["data_ate"] = _date(body, "data_de"), _date(body, "data_ate")
    for name in ("categorias", "tags"):
        v = _list(body, name)
        f[name] = None if v is None else {"" if x == NONE_KEY else x for x in v}
    f["etiqueta"] = None if (v := _list(body, "etiqueta")) is None else set(v)
    f["rastreio"] = None if (v := _list(body, "rastreio")) is None else set(v)
    lists = body.get("listas_skus")
    if lists is not None and not isinstance(lists, dict):
        raise _fail("listas_skus")
    f["listas"] = []
    for name, value in (lists or {}).items():
        if value is None:
            continue
        v = _list(lists, name)
        f["listas"].append({fold(x) for x in v} - {""} if v else set())
    chamado = body.get("chamado")
    if chamado is not None and not isinstance(chamado, dict):
        raise _fail("chamado")
    for side in ("incluir", "excluir"):
        v = _list(chamado or {}, side)
        f[side] = None if v is None else set(v) - {""}
    # 01/12/2026: only these orders (the bar's "Logística" filter: the screen reads from DaVinci the
    # orders of the group and sends their numbers, the system's or the marketplace's). It holds
    # together with the Chamado filter, which keeps its own lists.
    v = _list(body, "numeros")
    f["numeros"] = None if v is None else set(v) - {""}
    # 02/12/2026: every order BUT these (the bar's "Envio" filter with "Agência" marked: the
    # screen sends the numbers of the modes left unmarked, Flex, Correios, envio próprio).
    v = _list(body, "numeros_fora")
    f["numeros_fora"] = None if v is None else set(v) - {""}
    # 11/12/2026 (the warehouse staff came from Controle de Estoque › Pedidos, which filters by the
    # day the order left): only the orders shipped in a period (Data > "Dia do envio"). That day
    # lives in DaVinci (bling_orders.em_andamento_data), not in this base, so DaVinci sends the
    # system's numbers of the orders shipped in the period. It holds together with the other
    # filters and only narrows what the fence lets through; an empty list = no order.
    v = _list(body, "enviados", items=MAX_ENVIADOS)
    f["enviados"] = None if v is None else set(v) - {""}
    # `data_por` never arrives here (who asks for the day of the shipment sends `enviados` in the
    # place of the dates): refused, so a period of the shipment is never read as the purchase's.
    if body.get("data_por") is not None:
        raise _fail("data_por")
    f["total"] = _total(body)
    f["previsao"] = _previsao(body)
    f["sim_nao"] = _sim_nao(body)
    f["status_plataforma"] = _status_plataforma(body)
    # Worked out on every request, also without the filter: the count of each group goes always.
    today = _today()
    f["hoje"], f["amanha"] = today.isoformat(), (today + timedelta(days=1)).isoformat()
    f["ordem"] = _order(body)
    f["cerca"] = _fence(body.get("cerca"))
    return f


def contas_inteiras(f, built):
    """M-970: in the Contas filter, one store of a Conta stands for all of them. The menu sends one
    (`store_id`), and a tab opened before the change, or a filter already ticked, sends the one it
    had: each brings the whole Conta, as the menu shows it."""
    if not f["contas"]:
        return f
    whole = set(f["contas"])
    for conta in built["options"]["contas"]:
        stores = {(conta["channel"], store) for store in conta["lojas"]}
        if stores & f["contas"]:
            whole |= stores
    return {**f, "contas": whole}


def _fence(cerca):
    """09/12/2026 (Marco: Pedidos for the groups, Cadastros › Usuários grupos): the fence DaVinci
    puts around the list for someone who is not an administrator (services/pedidos_consulta): the
    person's stock tags and the teams whose stores they see, the same two of Controle de Estoque ›
    Pedidos. Unlike the filters it holds for everything: the search by the whole number does not
    go around it and the Excel follows it. The browser never reaches this route for them (the
    proxy only lets administrators in); DaVinci's API asks on the inner network.

    {"tags": ["pi", …] | None, "equipes": ["1", …] | None, "z_centro": {sku: "mala"|"eletro"}}:
    None = no fence on that side; an empty list = nothing passes.

    11/12/2026 (Eduardo: "travar nas 3"): "situacoes": ["6", "21", "15"] | None, the situations of
    the order the person reads (the warehouse staff: Em aberto, Em digitação, Em andamento). A sale
    in any other situation, or still without an order in the system, stays outside the fence.

    17/12/2026 (Eduardo: "a thatcher precisa ver o botão iniciar, ela que vai fazer a devolução"):
    "sem_tag_nas_situacoes": ["83957"] | absent, the situations where the stock tag does not cut
    (Aguardando Devolução, for whoever does the return). The team and "situacoes" still cut."""
    if cerca is None:
        return None
    if not isinstance(cerca, dict):
        raise _fail("cerca")
    tags, teams = _list(cerca, "tags"), _list(cerca, "equipes")
    situations = _list(cerca, "situacoes")
    if situations is not None and not all(s.isdigit() for s in situations):
        raise _fail("cerca")
    untagged = _list(cerca, "sem_tag_nas_situacoes") or []
    if not all(s.isdigit() for s in untagged):
        raise _fail("cerca")
    centros = cerca.get("z_centro") or {}
    if not isinstance(centros, dict) or len(centros) > MAX_LIST:
        raise _fail("cerca")
    return {
        "tags": None if tags is None else {t.lower() for t in tags},
        "equipes": None if teams is None else set(teams),
        "situacoes": None if situations is None else {int(s) for s in situations},
        "sem_tag": {int(s) for s in untagged},
        "centros": {str(k): str(v) for k, v in centros.items()},
        "memo": {},
    }


def within(row, cerca):
    """Whether the sale is inside the person's fence. The tag is DaVinci's own (services/sku_tags,
    the one of Controle de Estoque), looked at in the codes the order has in the system (the
    copy's) and, without them, in the sale's: one code of the person's tags is enough."""
    if cerca is None:
        return True
    if cerca["equipes"] is not None and (row["equipe"] or "") not in cerca["equipes"]:
        return False
    situations = cerca.get("situacoes")
    if situations is not None and row["bling_situation"] not in situations:
        return False
    if cerca["tags"] is None or row["bling_situation"] in cerca.get("sem_tag", ()):
        return True
    if row["channel"] == bling_presencial.CHANNEL:
        return _display_within(row["itens"], cerca)
    codes = (*(row.get("bling_skus") or row["skus"]), *(row.get("registros") or ()))
    return any(_sku_within(sku, cerca) for sku in codes)


def _sku_within(sku, cerca):
    from app.services.sku_tags import na_cerca

    memo = cerca["memo"]
    if sku not in memo:
        memo[sku] = na_cerca(sku, cerca["tags"], cerca["centros"])
    return memo[sku]


def _display_within(items, cerca):
    for item in items:
        for part in (item, *item["componentes"]):
            sku = part.get("registro") or part["sku"]
            if not _sku_within(sku, cerca):
                return False
            if "+" in sku and not all(_sku_within(code, cerca) for code in sku.split("+")):
                return False
    return True


def scoped_rows(rows, cerca):
    """A new item or lot must not broaden a group's visibility, including search and Excel."""
    if cerca is None:
        return rows
    visible = []
    for row in rows:
        if not within(row, cerca):
            continue
        if (
            cerca["tags"] is not None
            and row["bling_situation"] not in cerca.get("sem_tag", ())
            and row.get("_original_items")
            and not _display_within(row["itens"], cerca)
        ):
            row = {**row, **row["_original_items"]}
        visible.append(row)
    return visible


def _total_passes(row, total):
    op, amount = total
    value = _decimal(row["total"])
    if value is None:
        return False
    if op == "igual":
        return value == amount
    return value > amount if op == "maior" else value < amount


def _previsao_grupo(row, f):
    day = row.get("_previsao") or ""
    if not day:
        return NONE_KEY
    if day < f["hoje"]:
        return "vencida"
    if day == f["hoje"]:
        return "hoje"
    return "amanha" if day == f["amanha"] else "depois"


def _previsao_passes(row, f):
    wanted = f["previsao"]
    if wanted is None:
        return True
    if wanted["grupos"] is not None and _previsao_grupo(row, f) not in wanted["grupos"]:
        return False
    if not (wanted["de"] or wanted["ate"]):
        return True
    day = row.get("_previsao") or ""
    return bool(day) and (wanted["de"] or day) <= day <= (wanted["ate"] or day)


def _status_texto(row, cases):
    """What the Status na plataforma cell shows (pedidos2.js, pvStatusTexto): the order's case in
    Logística; without one, the status the ERP read from the account; NONE_KEY when empty."""
    return cases.get(row["bling_number"]) or (row.get("status_nome") or "").strip() or NONE_KEY


def _menus(row, f):
    """The filters whose menu shows how many orders each option has: (its name, the option this
    sale is in, whether the sale passes it)."""
    out = [("previsao", _previsao_grupo(row, f), _previsao_passes(row, f))]
    if f["sim_nao"]:
        numbers = {row["number"], row["bling_number"]} - {""}
        for name, (having, wanted) in f["sim_nao"].items():
            option = "sim" if numbers & having else "nao"
            out.append((name, option, wanted is None or wanted == option))
    if f["status_plataforma"] is not None:
        cases, without = f["status_plataforma"]
        text = _status_texto(row, cases)
        out.append(("status", text, text not in without))
    return out


def passes(row, f):
    return _others_pass(row, f) and all(ok for _, _, ok in _menus(row, f))


def _others_pass(row, f):
    """Every filter but the ones of `_menus`."""
    if f["plataformas"] is not None and row["channel"] not in f["plataformas"]:
        return False
    if f["contas"] is not None and (row["channel"], row["store_id"]) not in f["contas"]:
        return False
    if f["equipes"] is not None and (row["equipe"] or NONE_KEY) not in f["equipes"]:
        return False
    if f["situacoes"] is not None and row["bling_situation"] not in f["situacoes"]:
        return False
    if f["data_de"] and not (row["_day"] and row["_day"] >= f["data_de"]):
        return False
    if f["data_ate"] and not (row["_day"] and row["_day"] <= f["data_ate"]):
        return False
    if f["q"] and f["q"] not in row["_text"]:
        return False
    if f["categorias"] is not None and not row["_cats"] & f["categorias"]:
        return False
    if f["tags"] is not None and not row["_tags"] & f["tags"]:
        return False
    if f["etiqueta"] is not None and row["etiqueta"] not in f["etiqueta"]:
        return False
    if f["rastreio"] is not None and ("com" if row["rastreio"] else NONE_KEY) not in f["rastreio"]:
        return False
    for chosen in f["listas"]:
        if not row["_skus"] & chosen:
            return False
    if f["total"] is not None and not _total_passes(row, f["total"]):
        return False
    numbers = {row["number"], row["bling_number"]} - {""}
    if f["numeros"] is not None and not numbers & f["numeros"]:
        return False
    if f["numeros_fora"] is not None and numbers & f["numeros_fora"]:
        return False
    # Only the system's number counts (never the marketplace's): a sale still without an order in
    # the system has no day of shipment.
    if f["enviados"] is not None and row["bling_number"] not in f["enviados"]:
        return False
    if f["incluir"] is not None and not numbers & f["incluir"]:
        return False
    return not (f["excluir"] is not None and numbers & f["excluir"])


def _is_number(row, q):
    """True when the text searched is the sale's whole number, at the marketplace or in the system
    (the first two texts of `_text`, folded like the search)."""
    text = row["_text"]
    end = text.find("\x00")
    return text[:end] == q or text.startswith(q + "\x00", end + 1)


def _counts(f):
    """M-908 and M-909: how many orders each option of the menus has, {"previsao": {grupo: n}} and,
    only for what came in the body, "sim_nao": {name: {"sim": n, "nao": n}} and "status": {text: n}.
    Filled while the list is chosen (`_chosen`), over what passes every OTHER filter (the menu shows
    its own options whatever is ticked in it) and without the sales found only by their number."""
    counts = {"previsao": dict.fromkeys(PREVISAO_GRUPOS, 0)}
    if f["sim_nao"] is not None:
        counts["sim_nao"] = {name: {"sim": 0, "nao": 0} for name in f["sim_nao"]}
    if f["status_plataforma"] is not None:
        counts["status"] = {}
    return counts


def _count(counts, menus, against):
    """One more sale in the menus it counts for: all of them when it passes; only its own when that
    is the one filter it does not pass (`against`); none when there are two or more."""
    if len(against) > 1:
        return
    for name, option, _ in menus:
        if not against or name in against:
            menu = counts["sim_nao"][name] if name in SIM_NAO else counts[name]
            menu[option] = menu.get(option, 0) + 1


def _chosen(rows, f, counts=None):
    """What passes the filters, in the order asked (newest first when none is), and the sales found
    only by their number. `counts` (_counts) is filled on the way: one pass over the list does both.

    30/11/2026: a sale searched by its whole number shows whatever the other filters say. The list
    opens on "Em aberto" and, with months of older orders in it, an order searched by its
    number was not found when it was in another situation. Only the whole number counts (the
    marketplace's or the system's): no two sales share one (40,449 of 40,449 on 30/11/2026) and
    none is another's (the system's has 6 digits, the shortest marketplace's has 14)."""
    chosen = []
    for r in rows:
        if not _others_pass(r, f):
            continue
        menus = _menus(r, f)
        against = [name for name, _, ok in menus if not ok]
        if counts is not None:
            _count(counts, menus, against)
        if not against:
            chosen.append(r)
    if not f["q"]:
        return ordered(chosen, f["ordem"]), frozenset()
    inside = {id(r) for r in chosen}
    outside = [r for r in rows if id(r) not in inside and _is_number(r, f["q"])]
    if not outside:
        return ordered(chosen, f["ordem"]), frozenset()
    chosen = sorted(chosen + outside, key=lambda s: s["created_at"], reverse=True)
    return ordered(chosen, f["ordem"]), frozenset(id(r) for r in outside)


def public(row):
    return {k: v for k, v in row.items() if not k.startswith("_")}


def _page(db, chosen, offset, limit, outside=frozenset()):
    """The page with what stops each sale, worked out only for it (as always)."""
    out, accounts = [], {}
    for row in chosen[offset : offset + limit]:
        sale = public(row)
        if id(row) in outside:
            sale["fora_do_filtro"] = True
        if row["_ref"][0] == "unit":
            _, channel, store, key = row["_ref"]
            if (channel, store) not in accounts:
                try:
                    accounts[(channel, store)] = dict(native_ingest._account(db, channel, store))
                except Exception:  # noqa: BLE001 - as the list always did
                    accounts[(channel, store)] = store_sales.SETTLED
            reasons = native_ingest._unit_reasons(
                db, channel, store, accounts[(channel, store)], key, row["_unit"]
            )
            sale["blocked"] = [store_sales.REASONS.get(r, r) for r in sorted(reasons)]
        out.append(sale)
    return out


def com_estoque(item, catalogo):
    """Projeta em uma cópia do item: a linha compartilhada com os filtros continua imutável."""
    p = catalogo.get(stock_consult.registro_do_item(item))
    return {
        **item,
        "nome": item["nome"] or (p["nome"] if p else ""),
        "estoque": p["disponivel"] if p else None,
        # M-743: a Descrição do cadastro (do registro do item) para a coluna Descrição, também de
        # quem só consulta (a tela dele não lê o cadastro do ERP); sem cadastro, "".
        "descricao": item.get("descricao") or (p["nome"] if p else ""),
    }


def produtos_da_cerca(db, visible):
    """17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei
    todos e mesmo assim nao apareceu", "se marcar que e para ver e para ver", "não pode ter uma
    trava"): o catálogo do Filtrar da Descrição, do Código, da Categoria de venda, das Produtos
    condições e do Centro de custo de quem só consulta. A tela inteira busca e conta sobre o
    cadastro inteiro (pvCatalog: os produtos do state sem o excluído); aqui, só os produtos do
    cadastro cujo código (sem acento e sem maiúscula, como o filtro casa: `fold`) aparece nos
    pedidos que a pessoa vê (`visible`, já cercados: o item, as peças do kit e o registro; nunca os
    filtros). Um código de fora daria zero pedidos dentro da cerca: o resultado é o mesmo da tela
    inteira. Cada um com o mesmo par linha/categoria que p2RulesItems manda (`regra`; None para o
    código longo, como lá). [{sku, nome, regra}] por código; None = a leitura falhou (o DaVinci
    responde "fora do ar", nunca um catálogo vazio no lugar)."""
    try:
        dentro = set().union(*(row["_skus"] for row in visible))
        vivos = [
            (sku, name or "")
            for sku, name in db.execute("SELECT sku, name FROM r_products ORDER BY sku")
            if sku
            and fold(sku) in dentro
            and stock_consult.product_details.details(db, sku)["status"] != "deleted"
        ]
        regras = stock_consult.regras_dos_codigos(
            db, [sku for sku, _ in vivos if len(sku) <= stock_consult.REGRA_SKU_MAX]
        )
    except Exception:  # noqa: BLE001 — a lista sai assim mesmo; o catálogo, não
        logging.getLogger(__name__).exception("store_sales_lista.produtos_da_cerca_falhou")
        return None
    return [{"sku": sku, "nome": nome, "regra": regras.get(sku)} for sku, nome in vivos]


def numeros_da_cerca(visible, pedidos):
    """17/12/2026 (revisão do Filtrar de quem só consulta): dentre `pedidos` (números do sistema ou
    da plataforma), os de alguma venda de `visible` (as linhas que a cerca da pessoa deixa na
    lista: scoped_rows). A situação do armazém vale por ESTE espelho, o mesmo da lista, e não pelo
    do DaVinci (bling_orders), que pode estar atrás ou à frente: o Monitorar e o Envio do armazém
    (services/pedidos_consulta.numeros_da_lista_do_erp) só levam o pedido que a lista dele mostra,
    e a linha que a lista mostra não perde o Monitorar."""
    pedidos = set(pedidos) - {""}
    achados = set()
    for row in visible:
        for numero in (row.get("number"), row.get("bling_number")):
            if numero and str(numero) in pedidos:
                achados.add(str(numero))
    return sorted(achados)


def _situacoes_do_menu(built, cerca):
    """O menu Situação de quem tem cerca. 18/12/2026 (a thatcher, cerca de tag, abria a Pedidos sem
    "Em aberto" nem "Em digitação" no menu: nenhum pedido das tags dela estava nelas, e a caixinha
    de fábrica em Em aberto ficava marcada sem aparecer para desmarcar; Eduardo, 17/12: "se marcar
    que é para ver é para ver"): o menu traz as situações da lista inteira, as mesmas do
    administrador (só nomes, sem contagem); nunca só as dos pedidos que ela vê agora. O armazém
    (`cerca.situacoes`) tem só as dele, dessas (a tela dele já mostra as três fixas). As outras
    opções seguem o que a pessoa vê."""
    todas = built["options"]["situacoes"]
    so_estas = cerca.get("situacoes")
    return todas if so_estas is None else [s for s in todas if s["id"] in so_estas]


def lista(db, body=None):
    """POST /api/erp-local/store-sales/lista: the page, the total and the options of the menus.

    17/12/2026: com `numeros_da_cerca` (só o DaVinci manda: services/pedidos_consulta), só isso:
    os números pedidos que a cerca do corpo deixa na lista (`numeros_da_cerca`), sem filtro nem
    página."""
    f = filters(body)
    page = body or {}
    pedidos = _list(page, "numeros_da_cerca", items=MAX_ENVIADOS)
    if pedidos is not None:
        visible = scoped_rows(rows(db)["rows"], f["cerca"])
        return {"numeros_da_cerca": numeros_da_cerca(visible, pedidos)}
    try:
        offset = int(0 if page.get("offset") is None else page["offset"])
        limit = int(50 if page.get("limit") is None else page["limit"])
    except (TypeError, ValueError):
        raise _fail("página") from None
    if offset < 0 or not 1 <= limit <= LIMIT_MAX:
        raise _fail("página")
    built = rows(db)
    f = contas_inteiras(f, built)
    visible = scoped_rows(built["rows"], f["cerca"])
    counts = _counts(f)
    chosen, outside = _chosen(visible, f, counts)
    # Com cerca, as opções são as do que a pessoa vê (as tags dos pedidos dela); a Plataforma
    # mostra também as do cadastro (M-758: só nomes, que já vão a todos no state). A Situação
    # não (18/12/2026, a thatcher sem Em digitação no menu): `_situacoes_do_menu`.
    options = (
        built["options"]
        if f["cerca"] is None
        else {
            **_options(visible, built["situations"], plataformas=built["plataformas"]),
            "situacoes": _situacoes_do_menu(built, f["cerca"]),
        }
    )
    items = _page(db, chosen, offset, limit, outside)
    catalogo = stock_consult.dos_pedidos(db, items)
    for row in items:
        row["itens"] = [com_estoque(i, catalogo) for i in row["itens"]]
    # 16/12/2026: com `regras_do_cadastro` (só o DaVinci manda, para quem só consulta: services/
    # pedidos_consulta), o par linha/categoria que a tela inteira manda ao DaVinci para o produto de
    # cada item. Uma falha aqui não derruba a lista: as células ficam "—", como na tela inteira sem
    # as regras.
    if page.get("regras_do_cadastro") is True:
        try:
            stock_consult.regras_dos_pedidos(db, items)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("store_sales_lista.regras_falhou")
            for row in items:
                for i in row["itens"]:
                    i.pop("regra", None)
    extra = {}
    # 17/12/2026: com `produtos_da_cerca` (só o DaVinci manda: services/pedidos_consulta
    # .produtos_dos_filtros), o catálogo dos filtros de quem só consulta.
    if page.get("produtos_da_cerca") is True:
        extra["produtos_da_cerca"] = produtos_da_cerca(db, visible)
    return {
        **extra,
        "items": items,
        "total": len(chosen),
        # Sales shown only because their whole number was searched (the screen says so).
        "fora_do_filtro": len(outside),
        "offset": offset,
        "limit": limit,
        "situations": built["situations"],
        "opcoes": options,
        # M-908: sempre, também sem o filtro no corpo (abrir o Filtrar não relê a lista).
        "contagens": counts,
        # M-773 (11/12/2026): o cadastro Plataforma inteiro ({codigo, nome, ordem}), para a tela dar
        # o Nome do cadastro também a quem abre só a Pedidos pela API do DaVinci (sem o state do
        # ERP).
        "plataformas_cadastro": built["plataformas"],
        # M-939 (15/12/2026): o cadastro Equipe ([{id, nome}], o id é o número), para a tela mostrar
        # o Nome. Vai sem corte também a quem tem cerca (só nomes); `opcoes.equipes` segue o que ela
        # vê.
        "equipes_cadastro": built["equipes_cadastro"],
    }


def filtered(db, body=None):
    """Every row that passes the filters, in the order asked, without the page cut."""
    f = filters(body)
    built = rows(db)
    f = contas_inteiras(f, built)
    return _chosen(scoped_rows(built["rows"], f["cerca"]), f)[0]


# M-1063 (Prévia 156, 17/12/2026): a soma das vendas por hora do dia, para a Valuation do DaVinci
# (aba Dashboard, "Vendas por horário": o dono escolhe o horário dos Ads). Só as vendas lidas direto
# das contas têm a hora da compra (desde 09/11/2026); as cópias (do Bling ou do UpSeller, Temu),
# as presenciais e os pedidos antigos só têm o dia e ficam de fora.
NOT_VALID_FOR_HOUR = native_ingest.CANCELLED | stock_check.UNPAID


def por_hora(db, body=None):
    """POST /api/erp-local/store-sales/por-hora: as vendas do período (`data_de`/`data_ate`, o dia
    da compra em Brasília, como a lista), sem página. Por venda lida direto da conta: a hora (0-23,
    Brasília), a plataforma (`channel`), o valor e os itens (sku, descricao, categoria). Na venda
    contam só os pedidos fora de cancelado e de não pago (native_ingest.CANCELLED,
    stock_check.UNPAID); sem nenhum, a venda sai. O valor soma o total só desses (o "total" da
    linha soma os cancelados). Só lê."""
    if body is not None and not isinstance(body, dict):
        raise _fail("corpo")
    body = body or {}
    chosen = filtered(db, {"data_de": body.get("data_de"), "data_ate": body.get("data_ate")})
    vendas = []
    for row in chosen:
        unit = row.get("_unit")
        if row.get("copia") or not unit:
            continue
        hora = _hora(row.get("created_at"))
        if hora is None:
            continue
        validos = [
            o
            for o in unit.values()
            if str(o.get("status") or "").upper() not in NOT_VALID_FOR_HOUR
        ]
        if not validos:
            continue
        valor = sum(
            (_decimal((o.get("total") or {}).get("amount") or 0) or Decimal(0) for o in validos),
            Decimal(0),
        )
        vendas.append(
            {
                "hora": hora,
                "channel": row["channel"],
                "valor": f"{valor:.2f}",
                "itens": [
                    {
                        "sku": item.get("sku") or "",
                        "descricao": item.get("descricao") or item.get("nome") or "",
                        "categoria": item.get("categoria") or "",
                    }
                    for item in row.get("itens") or []
                ],
            }
        )
    return {"vendas": vendas}


def old_listing(db, query="", offset=0, limit=50, situation=None):
    """GET /api/erp-local/store-sales: the search and the one situation of always."""
    text = (query or "").strip().casefold()
    chosen = [
        r
        for r in rows(db)["rows"]
        if (not text or text in r["_old_text"])
        and (situation is None or r["bling_situation"] == situation)
    ]
    return {"items": _page(db, chosen, offset, limit), "total": len(chosen), "offset": offset}
