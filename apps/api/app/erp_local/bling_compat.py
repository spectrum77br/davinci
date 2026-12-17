"""Bling v3-shaped API over the own ERP, for DaVinci services that keep their Bling client.

The switch is the client's base URL. Ids already stored in DaVinci continue (catalogue rows keep
their origin id); new records get ids above Bling's range. Every write goes through the normal
ERP commands, so events, versions and stock rules stay the same. Situations that have no stock
meaning are labels here: moving an order to them never moves stock.
"""

import contextlib
import contextvars
import functools
import hashlib
import hmac
import json
import os
import re
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, Response

from app.erp_local import (
    categories,
    contacts,
    product_actions,
    product_details,
    product_structures,
    quem_fez,
)
from app.erp_local.core import ERPError, text
from app.erp_local.product_title import fiscal_name

SCHEMA = """
CREATE TABLE IF NOT EXISTS compat_ids (
 kind TEXT NOT NULL, local_id TEXT NOT NULL, numeric_id INTEGER NOT NULL,
 PRIMARY KEY(kind,local_id), UNIQUE(kind,numeric_id));
CREATE TABLE IF NOT EXISTS compat_outbox (
 id INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT NOT NULL, body TEXT NOT NULL,
 created_at TEXT NOT NULL, delivered_at TEXT, attempts INTEGER NOT NULL DEFAULT 0,
 next_attempt_at TEXT);
CREATE TABLE IF NOT EXISTS compat_order_situations (
 order_id TEXT PRIMARY KEY, situation_id INTEGER NOT NULL, operation_key TEXT NOT NULL,
 updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS order_occurrences (
 id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL, operation_key TEXT NOT NULL,
 occurred_at TEXT NOT NULL, text TEXT NOT NULL, situation_id INTEGER, actor TEXT NOT NULL,
 created_at TEXT NOT NULL, removed_at TEXT, removed_by TEXT);
"""
FIRST_OWN_ID = 900_000_000_000
# Own orders are numbered from 900.001: Bling keeps numbering the stores it still runs (308 mil
# in 11/2026, a few thousand a month), and DaVinci keys chamados, labels and notes by number.
OWN_NUMBER_START = 900_000
TOKEN_ENV = "ERP_COMPAT_TOKEN"  # noqa: S105 - environment variable name
MODULE_SALES = 98310
# Bling keeps an order's stock reserved while it is Em aberto (6) or Em digitação (21, label
# ready; 83965 Enviado Etiqueta is the old name of that step) and books the exit, using up the
# reservation, once it moves on: 15 Em andamento (DaVinci sets it when the store shows the order
# shipped) or any later situation. Measured on 23/11: Bling's reserved stock was exactly the units
# of the orders in 6 and 21 for 181 of 205 SKUs. Cancelled (12) releases instead; Aguardando
# cancelamento (83955) and Verificar cancelamento (83962) keep it here until someone decides.
# The way back (07/12/2026, Marco: "Sim, corrigir"): an order that left and returns to one of the
# reserving situations gets its exit undone and reserves again, as Bling's Estornar estoque on
# Atendido → Em aberto. DaVinci approves a margin through that step (routers/margens: Aguardando
# Cancelamento → Atendido → Em aberto, or Atendido → Em aberto for an order outside the hold); with
# the return as a mere label the stock stayed out, the order stayed "shipped" and a later
# cancellation was refused.
RESERVING_SITUATIONS = frozenset({6, 21, 83965})
NOT_SHIPPED_SITUATIONS = RESERVING_SITUATIONS | {12, 83955, 83962}
SITUATIONS = {
    6: "Em aberto",
    9: "Atendido",
    12: "Cancelado",
    15: "Em andamento",
    21: "Em digitação",
    83953: "Entregue",
    83955: "Aguardando Cancelamento",
    83956: "Perdimento",
    83957: "Aguardando Devolução",
    83958: "Enviado Fake",
    83959: "Enviado Geral PI",
    83960: "Problemas",
    83962: "Verificar Cancelamento",
    83963: "Devolvido Estoque",
    83965: "Enviado Etiqueta",
    83966: "Erro no Envio",
    84674: "Enviado Geral SP",
    84675: "Enviado Geral CI",
    84676: "Devolvido Estoque Usado",
    84677: "Manutenção",
    84678: "Enviado Geral SA",
    84680: "Verificar Margem",
    84686: "Golpe",
    545901: "Sucata",
    545902: "Resolvido",
}
DERIVED_SITUATION = {"draft": 6, "reserved": 6, "shipped": 9, "cancelled": 12, "returned": 83963}


_WRITE_FIRST = contextvars.ContextVar("compat_write_first", default=False)


def _begin_read(db):
    """A read of the compatible API runs without the writer lock, so the store reception never
    waits on DaVinci's queries. If it must give an object its first numeric id and another writer
    got there first, `_read_retry` runs the whole read again holding the lock."""
    db.execute("BEGIN IMMEDIATE" if _WRITE_FIRST.get() else "BEGIN")


def _read_retry(handler):
    @functools.wraps(handler)
    def run(*args, **kwargs):
        try:
            return handler(*args, **kwargs)
        except sqlite3.OperationalError as error:
            if "locked" not in str(error) and "busy" not in str(error):
                raise
            token = _WRITE_FIRST.set(True)
            try:
                return handler(*args, **kwargs)
            finally:
                _WRITE_FIRST.reset(token)

    return run


def _error(status, message, *, code=None, field_code=None):
    body = {"error": {"type": code or "VALIDATION_ERROR", "message": message}}
    if field_code is not None:
        body["error"]["fields"] = [{"code": field_code, "msg": message}]
    return JSONResponse(body, status_code=status)


def numeric_id(db, kind, local_id):
    if kind == "product":
        origin = db.execute("SELECT data FROM r_catalog_origin WHERE sku=?", (local_id,)).fetchone()
        if origin:
            source = json.loads(origin[0]).get("bling_product_id")
            if source:
                return int(source)
    row = db.execute(
        "SELECT numeric_id FROM compat_ids WHERE kind=? AND local_id=?", (kind, local_id)
    ).fetchone()
    if row:
        return row[0]
    top = db.execute("SELECT max(numeric_id) FROM compat_ids WHERE kind=?", (kind,)).fetchone()[0]
    value = max(top or 0, FIRST_OWN_ID) + 1
    db.execute("INSERT INTO compat_ids VALUES (?,?,?)", (kind, local_id, value))
    return value


def local_id(db, kind, value):
    if value is None:
        return None
    if kind == "product":
        for row in db.execute("SELECT sku,data FROM r_catalog_origin"):
            if str(json.loads(row["data"]).get("bling_product_id")) == str(value):
                return row["sku"]
    row = db.execute(
        "SELECT local_id FROM compat_ids WHERE kind=? AND numeric_id=?", (kind, int(value))
    ).fetchone()
    return row[0] if row else None


def _float(value):
    return float(value) if value not in (None, "") else 0.0


def _situation_letter(status):
    return {"active": "A", "inactive": "I", "deleted": "E"}.get(status, "A")


def _available(product):
    # Inactive or excluded: nothing for sale, so the listings fed from here get 0.
    # The physical balance stays in saldoFisico.
    if product["details"]["status"] != "active":
        return 0.0
    rows = [b for b in product["balances"] if b.get("in_total") is not False]
    if not rows or any(b["available"] is None for b in rows):
        return 0.0
    return float(sum(Decimal(str(b["available"])) for b in rows))


def _format_letter(product):
    return "E" if product["kind"] == "kit" or product["structure"]["components"] else "S"


def _product_base(db, product):
    d = product["details"]
    return {
        "id": numeric_id(db, "product", product["sku"]),
        "nome": product["name"],
        "codigo": product["sku"],
        # M-490 (05/12/2026): the own price left the product: what a product without one answered.
        "preco": 0.0,
        "precoCusto": _float(product["cost_price"]),
        "estoque": {"saldoVirtualTotal": _available(product)},
        "tipo": "S" if product["kind"] == "service" else "P",
        "situacao": _situation_letter(d["status"]),
        "formato": _format_letter(product),
        "descricaoCurta": d["short_description_html"],
        # M-491 (05/12/2026): the product has no images in the ERP (the photos that count are
        # DaVinci's): what a product without one answered. DaVinci keeps the photo it has
        # (sync_orchestrator only writes a photo that comes filled).
        "imagemURL": "",
    }


def _ncm(value):
    """Bling shows an NCM as 9503.00.80; the ERP keeps the digits."""
    digits = "".join(c for c in str(value or "") if c.isdigit())
    if len(digits) != 8:
        return str(value or "")
    return f"{digits[:4]}.{digits[4:6]}.{digits[6:]}"


def channel_copy(db):
    """Bling's sales channels as Bling lists them, kept by the shadow check while Bling exists."""
    try:
        rows = db.execute("SELECT data FROM bling_channel_copy ORDER BY id").fetchall()
    except sqlite3.OperationalError:  # no copy yet
        return []
    return [json.loads(r[0]) for r in rows]


def _product_detail(db, product):
    """M-488 (05/12/2026): each field that left the product answers what a product with it empty
    answered before (the same keys, never a 500); the net weight is the gross one (the "Peso (kg)
    Real") and the dimensions are always in cm."""
    d, tax = product["details"], product["tax"]["data"]
    base = _product_base(db, product)
    default_supplier = next(
        (r for r in product["suppliers"]["rows"] if r["is_default"]),
        None,
    )
    structure = product["structure"]
    return {
        **base,
        "unidade": d["unit"],
        "pesoLiquido": _float(d["gross_weight_kg"]),
        "pesoBruto": _float(d["gross_weight_kg"]),
        "volumes": 0,
        "itensPorCaixa": 0.0,
        "gtin": d["gtin"],
        "gtinEmbalagem": d["gtin_tax"],
        "tipoProducao": "P",  # Bling's own production, its answer for an empty one
        "condicao": 0,  # Bling's "não especificado"
        "freteGratis": False,
        "marca": "",
        "descricaoComplementar": "",
        "linkExterno": "",
        "observacoes": "",
        "dataValidade": "0000-00-00",
        "departamento": "",
        "categoria": {
            "id": numeric_id(db, "category", product["category"]["id"])
            if product["category"]["id"]
            else 0
        },
        "estoque": {
            **base["estoque"],
            "minimo": 0.0,
            "maximo": 0.0,
            "crossdocking": 0,
            "localizacao": "",
        },
        "fornecedor": {
            "id": numeric_id(
                db, "supplier_link", product["sku"] + ":" + default_supplier["contact_id"]
            ),
            "contato": {
                "id": numeric_id(db, "contact", default_supplier["contact_id"]),
                "nome": default_supplier["contact"]["name"],
            },
            "codigo": default_supplier["code"],
            "precoCusto": _float(default_supplier["cost_price"]),
            "precoCompra": _float(default_supplier["purchase_price"]),
        }
        if default_supplier
        else {
            "id": 0,
            "contato": {"id": 0, "nome": ""},
            "codigo": "",
            # Bling shows the product's cost here too; DaVinci writes it through the supplier link.
            "precoCusto": _float(product["cost_price"]),
            "precoCompra": 0.0,
        },
        "dimensoes": {
            "largura": _float(d["width_cm"]),
            "altura": _float(d["height_cm"]),
            "profundidade": _float(d["length_cm"]),
            "unidadeMedida": 1,  # Bling's cm
        },
        "tributacao": {
            "origem": int(tax["origin"]) if tax.get("origin") not in (None, "") else 0,
            "ncm": _ncm(tax.get("ncm", "")),
            # M-489 (05/12/2026): the fiscal fields that left the product answer what a product
            # with them empty answered before (the same keys, never read from the stored data).
            "cest": "",
            "codigoListaServicos": "",
            "spedTipoItem": "",
            "percentualTributos": 0.0,
            "valorBaseStRetencao": 0.0,
            "valorStRetencao": 0.0,
            "valorICMSSubstituto": 0.0,
            "codigoExcecaoTipi": "",
            "valorPisFixo": 0.0,
            "valorCofinsFixo": 0.0,
            "dadosAdicionais": "",
        },
        "midia": {
            "video": {"url": ""},
            # M-491: no images (what a product without one answered).
            "imagens": {"externas": [], "internas": []},
        },
        "estrutura": {
            "tipoEstoque": "V" if product["kind"] == "kit" else "F",
            "lancamentoEstoque": "P" if product["kind"] == "kit" else "M",
            "componentes": [
                {
                    "produto": {"id": numeric_id(db, "product", part["sku"])},
                    "quantidade": float(part["quantity"]),
                }
                for part in structure["components"]
            ],
        },
        "variacoes": [],
    }


def _current_situation(db, doc):
    row = db.execute(
        "SELECT situation_id FROM compat_order_situations WHERE order_id=?", (doc["id"],)
    ).fetchone()
    return row[0] if row else DERIVED_SITUATION.get(doc["status"], 6)


def store_code(db, channel, store):
    """Bling's code of a store here, or 0 when nobody knows it. DaVinci finds the store of an order
    by it (store_info.bling_store_id) and, with the store, the invoice issuer and the label rule.

    In order: the code the account's record took from DaVinci (source_profile); the key itself
    when the account, or the switch-day copy (channel "bling"), is kept under Bling's code, or when
    it is the numeric key of an account adopted from UpSeller (Shein KFA is kept under 204808793);
    DaVinci's own list of stores (the reference) for an account adopted from DaVinci, kept under
    its integration there. On 07/12/2026 10 of the 66 accounts had only the last two (ML atlas and
    ML fiore among them) and their orders would reach DaVinci with store 0: no issuer, no invoice.

    M-1005 (17/12/2026, Prévia 177): then the account of Cadastros › Contas (the copy
    "contas_cadastro"): the one linked to this integration and, ONLY when none is linked, the one
    of the same platform with the account's name (the policy's "name"), as Pedidos finds it
    (store_sales_filtros._na_conta: the linked one ends the search, even without a code; another
    account with the same name, often an archived one, never lends it its code). Of the account
    found: its store code (bling_store_id) and, only without it, the account's own number
    (codigo_vinculo, 800000000000001 on): the real code always wins over it. Two different values:
    0, as before (never guessed). Nothing here writes the number anywhere: copying it into
    bling_store_id is for the switch day.
    """
    store = str(store or "")
    row = db.execute(
        "SELECT data FROM store_policies WHERE channel=? AND store=?", (channel, store)
    ).fetchone()
    policy = json.loads(row[0]) if row else {}
    profile = policy.get("source_profile") or {}
    if profile.get("bling_store_id"):
        return int(profile["bling_store_id"])
    if store.isdigit() and (
        channel == "bling" or policy.get("copied_from_bling") or policy.get("adopted_from_upseller")
    ):
        return int(store)
    try:
        found = db.execute(
            "SELECT data FROM reference_rows WHERE kind='stores' "
            "AND json_extract(data,'$.integration_id')=?",
            (store,),
        ).fetchall()
        contas = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT data FROM reference_rows WHERE kind='contas_cadastro' ORDER BY id"
            ).fetchall()
        ]
    except sqlite3.OperationalError:  # DaVinci's reference was never read into this base
        return 0
    codes = {str(json.loads(r[0]).get("bling_store_id") or "") for r in found} - {""}
    if codes:
        code = next(iter(codes)) if len(codes) == 1 else ""
        return int(code) if code.isdigit() else 0
    ligadas = [c for c in contas if store and str(c.get("integration_id") or "").strip() == store]
    achadas = ligadas or _contas_pelo_nome(contas, channel, policy.get("name"))
    code = _valor_das_contas(achadas, "bling_store_id")
    if code is None:  # two Contas, two codes
        return 0
    if code:
        return int(code) if code.isdigit() else 0
    # A copy taken before M-1005 brings no codigo_vinculo (.get): 0, as before.
    own = _valor_das_contas(achadas, "codigo_vinculo")
    return int(own) if own and own.isdigit() else 0


def _contas_pelo_nome(contas, channel, name):
    """The Contas of the channel's platform with this account's name, by the keys Pedidos uses
    (store_sales_filtros._na_conta: the first key of the name that some Conta answers by)."""
    from app.erp_local.store_sales_filtros import _conta_names, _conta_platform

    platform = _conta_platform(channel)
    if not platform or not str(name or "").strip():
        return []
    for key in _conta_names(platform, name):
        achadas = [
            c
            for c in contas
            if _conta_platform(c.get("platform")) == platform
            and key in _conta_names(platform, c.get("name"))
        ]
        if achadas:
            return achadas
    return []


def _valor_das_contas(contas, campo):
    """The value of `campo` the Contas agree on: the active ones first, the archived ones only when
    no active one has it (as store_sales_filtros._contas_por). "" = none has it; None = two
    different values (not guessed)."""
    for archived in (False, True):
        values = {
            str(c.get(campo) or "").strip() for c in contas if bool(c.get("archived")) == archived
        } - {""}
        if len(values) > 1:
            return None
        if values:
            return values.pop()
    return ""


def _store_id(erp, db, data):
    return store_code(db, data.get("channel"), data.get("store"))


def _contact_view(db, data):
    contact = data.get("contact") or {}
    return {
        "id": numeric_id(db, "contact", contact["id"]) if contact.get("id") else 0,
        "nome": contact.get("name") or data.get("customer_name", ""),
        "tipoPessoa": "J" if len(re.sub(r"\D", "", str(contact.get("document", "")))) > 11 else "F",
        "numeroDocumento": contact.get("document", ""),
    }


def _delivery(data):
    """The label shows who receives; it may differ from the buyer on the invoice."""
    source = data.get("recipient") or {}
    contact = data.get("contact") or {}
    pick = lambda key, other: source.get(key) or contact.get(other) or ""  # noqa: E731
    return {
        "nome": pick("name", "name"),
        "endereco": pick("street", "street"),
        "numero": pick("number", "number"),
        "complemento": pick("complement", "complement"),
        "municipio": pick("city", "city"),
        "uf": pick("state", "state"),
        "cep": pick("postal_code", "postal_code"),
        "bairro": pick("district", "district"),
    }


def _order_base(erp, db, doc):
    data = doc["data"]
    number_id = numeric_id(db, "order", doc["id"])
    return {
        "id": number_id,
        "numero": own_number(number_id),
        "numeroLoja": data.get("external_id", ""),
        "data": data.get("date") or str(data.get("created_at", ""))[:10] or "0000-00-00",
        "dataSaida": data.get("shipped_on", "0000-00-00"),
        "dataPrevista": data.get("expected_date", "0000-00-00"),
        "totalProdutos": _float(data.get("subtotal")),
        "total": _float(data.get("total")),
        "contato": _contact_view(db, data),
        "situacao": {"id": _current_situation(db, doc), "valor": 1},
        "loja": {"id": _store_id(erp, db, data)},
    }


def _invoice_of(db, order_id):
    row = db.execute(
        "SELECT id,access_key,status FROM fiscal_invoices WHERE order_id=? "
        "AND status='authorized' ORDER BY rowid DESC",
        (order_id,),
    ).fetchone()
    return row


def _order_detail(erp, db, doc):
    data = doc["data"]
    snapshots = data.get("product_snapshots", {})
    fees = data.get("channel_fees") or {}
    invoice = _invoice_of(db, doc["id"])
    shipment = db.execute("SELECT id FROM logistics_shipments WHERE id=?", (doc["id"],)).fetchone()
    items = []
    for index, item in enumerate(data.get("items", [])):
        snapshot = snapshots.get(item["sku"], {})
        category = (snapshot.get("category") or {}).get("path") or []
        items.append(
            {
                "id": numeric_id(db, "order_item", doc["id"] + ":" + str(index)),
                "codigo": item["sku"],
                "unidade": snapshot.get("unit", ""),
                "quantidade": float(item["quantity"]),
                "desconto": 0.0,
                "valor": float(item["unit_price"]),
                "descricao": fiscal_name(snapshot) or item["sku"],
                "produto": {
                    "id": numeric_id(db, "product", item["sku"]),
                    "categoria": {
                        "id": numeric_id(db, "category", category[-1]["id"]),
                        "descricao": category[-1]["name"],
                    }
                    if category
                    else {},
                },
                "comissao": {"base": 0.0, "aliquota": 0.0, "valor": 0.0},
            }
        )
    return {
        **_order_base(erp, db, doc),
        "numeroPedidoCompra": data.get("purchase_order", ""),
        "desconto": {"valor": _float(data.get("discount")), "unidade": "REAL"},
        "observacoes": data.get("notes", ""),
        "observacoesInternas": data.get("internal_notes", ""),
        "outrasDespesas": _float(data.get("charges")),
        "itens": items,
        # A store sale is paid at once: one installment with the order total, as Bling keeps it.
        "parcelas": [
            {
                "id": numeric_id(db, "installment", doc["id"] + ":0"),
                "dataVencimento": data.get("date", ""),
                "valor": _float(data.get("total")),
                "observacoes": "",
                "formaPagamento": {
                    "id": numeric_id(db, "payment_method", data["payment_method_id"])
                    if data.get("payment_method_id")
                    else 0
                },
            }
        ]
        if data.get("total") is not None
        else [],
        "taxas": {
            "valorBase": _float(fees.get("base")),
            "custoFrete": _float(fees.get("shipping_cost")),
            "taxaComissao": _float(fees.get("commission")),
        },
        "transporte": {
            "frete": _float(data.get("freight")),
            "etiqueta": _delivery(data),
            "volumes": [{"id": numeric_id(db, "logistics_object", doc["id"])}] if shipment else [],
        },
        "notaFiscal": {"id": numeric_id(db, "invoice", invoice["id"]) if invoice else 0},
    }


BLING_ZONE = ZoneInfo("America/Sao_Paulo")


def _bling_moment(value, *, end):
    """Bling's `dataAlteracao*` filters: "AAAA-MM-DD HH:MM:SS" (or only the day), São Paulo time."""
    if not value:
        return None
    text_value = str(value).strip()
    try:
        if len(text_value) == 10:
            day = datetime.fromisoformat(text_value)
            moment = day + (timedelta(days=1) - timedelta(microseconds=1) if end else timedelta())
        else:
            moment = datetime.fromisoformat(text_value.replace(" ", "T"))
    except ValueError:
        raise ValueError("dataAlteracao") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=BLING_ZONE)
    return moment.astimezone(UTC)


def _changed_at(db):
    """When each order last changed: its commands, its situation and its occurrences."""
    latest = {}

    def keep(identifier, value):
        if not identifier or not value:
            return
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        if identifier not in latest or moment > latest[identifier]:
            latest[identifier] = moment

    for identifier, value in db.execute(
        "SELECT coalesce(json_extract(result,'$.id'),json_extract(payload,'$.id')),"
        "max(created_at) FROM events WHERE kind LIKE 'order.%' GROUP BY 1"
    ):
        keep(identifier, value)
    for identifier, value in db.execute(
        "SELECT order_id,max(updated_at) FROM compat_order_situations GROUP BY 1"
    ):
        keep(identifier, value)
    for identifier, value in db.execute(
        "SELECT order_id,max(max(created_at),coalesce(removed_at,'')) FROM order_occurrences "
        "GROUP BY 1"
    ):
        keep(identifier, value)
    return latest


def _orders(erp):
    return [o for o in erp.snapshot()["orders"] if not o["data"].get("discarded")]


def discard(erp, db, key, p):
    """Bling's trash can on an order: only a cancelled one with no account, note or shipment.
    It leaves the lists; the document and its history stay for the audit."""
    if not isinstance(p, dict) or set(p) != {"id", "reason"}:
        raise ERPError("order_discard", "Informe o pedido e o motivo.")
    doc, data = erp.document(db, p["id"], "order")
    if doc["status"] != "cancelled":
        raise ERPError("order_discard", "Só pedido cancelado pode ir para a lixeira.", 409)
    blockers = (
        ("SELECT 1 FROM accounts WHERE document_id=? AND status!='cancelled'", "conta"),
        ("SELECT 1 FROM logistics_shipments WHERE id=?", "envio"),
        ("SELECT 1 FROM fiscal_invoices WHERE order_id=?", "nota fiscal"),
    )
    for sql, label in blockers:
        try:
            found = db.execute(sql, (doc["id"],)).fetchone()
        except Exception:  # noqa: BLE001 - a module never used here has no table yet
            found = None
        if found:
            raise ERPError("order_discard", f"O pedido tem {label}; não vai para a lixeira.", 409)
    data["discarded"] = {"at": erp.now(), "reason": text(p["reason"], "motivo", 200)}
    erp.update_document(db, doc["id"], doc["status"], data)
    return {"id": doc["id"], "discarded": True, "external_writes": False}


def _stock_categories():
    """Bling's payable categories that mean a stock lot. DaVinci's Importação files each DI
    instalment under "importado" with the lot as document number ("mala04" or "mala04/2")."""
    raw = os.environ.get("ERP_COMPAT_STOCK_CATEGORIES", "14693438796")
    return {part.strip() for part in raw.split(",") if part.strip()}


def _stock_lot(body):
    """Novos procedimentos 13, item 6: a stock payment keeps its category and lot."""
    category = str((body.get("categoria") or {}).get("id") or "")
    if not category or category not in _stock_categories():
        return {}
    from app.erp_local import finance

    lot = re.sub(r"/\d+$", "", str(body.get("numeroDocumento") or "")).strip()
    return {"category": finance.STOCK_CATEGORY, **({"lot_number": lot} if lot else {})}


def _command(erp, kind, payload):
    return erp.command(str(uuid4()), kind, payload, actor="integração davinci")


def _actor(db, key):
    row = (
        db.execute("SELECT actor FROM events WHERE operation_key=?", (key,)).fetchone()
        if key
        else None
    )
    return row["actor"] if row else "integração davinci"


def _occurrence(erp, db, doc_id, *, key, text, situation, occurred_at=None, actor=None):
    db.execute(
        "INSERT INTO order_occurrences(order_id,operation_key,occurred_at,text,situation_id,"
        "actor,created_at) VALUES (?,?,?,?,?,?,?)",
        (
            doc_id,
            key or str(uuid4()),
            occurred_at or erp.now(),
            text,
            situation,
            actor or _actor(db, key),
            erp.now(),
        ),
    )


def _set_situation(erp, db, doc, situation, *, key=None, note=None):
    """Bling keeps every situation change as an occurrence: who, when and to what."""
    if _current_situation(db, doc) != situation:
        text = (
            note
            if note is not None
            else ("Situação alterada" if key else "Situação alterada via API v3")
        )
        _occurrence(erp, db, doc["id"], key=key, text=text, situation=situation)
    db.execute(
        "INSERT INTO compat_order_situations VALUES (?,?,?,?) ON CONFLICT(order_id) DO UPDATE SET "
        "situation_id=excluded.situation_id,operation_key=excluded.operation_key,"
        "updated_at=excluded.updated_at",
        (doc["id"], situation, str(uuid4()), erp.now()),
    )


def apply_situation(erp, db, key, p):
    """The clock beside the status, as in Bling. Cancelling releases stock; the rest is a label."""
    if not isinstance(p, dict) or set(p) != {"id", "situation_id"}:
        raise ERPError("order_situation", "Informe o pedido e a situação.")
    situation = p["situation_id"]
    if type(situation) is not int or str(situation) not in situation_names(db)[0]:
        raise ERPError("order_situation", "A situação informada não existe.")
    doc, _ = erp.document(db, p["id"], "order")
    if situation == 12 and doc["status"] != "cancelled":
        if doc["status"] not in {"draft", "reserved"}:
            raise ERPError(
                "order_shipped", "Pedido já despachado: registre a devolução para desfazer.", 409
            )
        erp.apply(db, key, "order.cancel", {"id": doc["id"]})
    _set_situation(erp, db, doc, situation, key=key)
    return {"id": doc["id"], "situation_id": situation, "external_writes": False}


def apply_occurrence(erp, db, key, p):
    """Ocorrências, as in Bling: a dated note by a person, which may also change the situation."""
    import re

    if not isinstance(p, dict) or set(p) != {"id", "date", "time", "text", "situation_id"}:
        raise ERPError("order_occurrence", "Informe pedido, data, hora, ocorrência e situação.")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(p["date"])) or not re.fullmatch(
        r"\d{2}:\d{2}", str(p["time"])
    ):
        raise ERPError("order_occurrence", "Data ou hora inválida.")
    note = p["text"]
    if not isinstance(note, str) or len(note) > 500:
        raise ERPError("order_occurrence", "A ocorrência precisa ser texto de até 500 caracteres.")
    situation = p["situation_id"]
    if type(situation) is not int or str(situation) not in situation_names(db)[0]:
        raise ERPError("order_situation", "A situação informada não existe.")
    doc, _ = erp.document(db, p["id"], "order")
    from datetime import UTC, datetime

    try:
        moment = datetime.fromisoformat(f"{p['date']}T{p['time']}:00-03:00")
    except ValueError:
        raise ERPError("order_occurrence", "Data ou hora inválida.") from None
    when = moment.astimezone(UTC).isoformat()
    if _current_situation(db, doc) != situation:
        apply_situation(erp, db, key, {"id": doc["id"], "situation_id": situation})
        last = db.execute(
            "SELECT id FROM order_occurrences WHERE operation_key=? ORDER BY id DESC LIMIT 1",
            (key,),
        ).fetchone()
        db.execute(
            "UPDATE order_occurrences SET text=?,occurred_at=? WHERE id=?",
            (note.strip() or "Situação alterada", when, last["id"]),
        )
    else:
        if not note.strip():
            raise ERPError("order_occurrence", "Escreva a ocorrência ou escolha outra situação.")
        _occurrence(
            erp, db, doc["id"], key=key, text=note.strip(), situation=situation, occurred_at=when
        )
    return {"id": doc["id"], "situation_id": situation, "external_writes": False}


def remove_occurrence(erp, db, key, p):
    """The trash can in Ocorrências: hidden from the list, kept for the audit."""
    if not isinstance(p, dict) or set(p) != {"id", "occurrence_id"}:
        raise ERPError("order_occurrence", "Informe o pedido e a ocorrência.")
    row = db.execute(
        "SELECT id FROM order_occurrences WHERE id=? AND order_id=? AND removed_at IS NULL",
        (p["occurrence_id"], p["id"]),
    ).fetchone()
    if not row:
        raise ERPError("order_occurrence", "Ocorrência não encontrada.", 404)
    db.execute(
        "UPDATE order_occurrences SET removed_at=?,removed_by=? WHERE id=?",
        (erp.now(), _actor(db, key), row["id"]),
    )
    return {"id": p["id"], "occurrence_id": row["id"], "external_writes": False}


def occurrences(db, order_id):
    quem = quem_fez.tradutor(db)  # M-957: who, by name (the table keeps the key)
    return [
        {
            "id": r["id"],
            "occurred_at": r["occurred_at"],
            "text": r["text"],
            "actor": quem(r["actor"]),
            "situation_id": r["situation_id"],
            "situation": SITUATIONS.get(r["situation_id"], ""),
        }
        for r in db.execute(
            "SELECT * FROM order_occurrences WHERE order_id=? AND removed_at IS NULL "
            "ORDER BY occurred_at DESC,id DESC",
            (order_id,),
        )
    ]


def own_number(number_id):
    return OWN_NUMBER_START + number_id - FIRST_OWN_ID if number_id > FIRST_OWN_ID else number_id


def situation_names(db):
    """Bling's list as DaVinci keeps it (custom ones included) over the fixed one, and which are
    turned off there: an inactive situation stays readable on old orders but is not offered."""
    names, inactive = {str(k): v for k, v in SITUATIONS.items()}, set()
    try:
        rows = db.execute("SELECT data FROM reference_rows WHERE kind='situations'").fetchall()
    except sqlite3.OperationalError:
        rows = []
    for row in rows:
        item = json.loads(row[0])
        identifier = str(item.get("id") or "").strip()
        if not identifier.isdigit():
            continue
        names[identifier] = str(item.get("name") or names.get(identifier) or identifier)
        if item.get("active") is False:
            inactive.add(identifier)
    return names, inactive


def situations_snapshot(db):
    names, inactive = situation_names(db)
    return {
        "names": names,
        "inactive": sorted(inactive, key=int),
        "orders": dict(db.execute("SELECT order_id,situation_id FROM compat_order_situations")),
        "numbers": {
            r[0]: own_number(r[1])
            for r in db.execute("SELECT local_id,numeric_id FROM compat_ids WHERE kind='order'")
        },
    }


def router(erp):
    api = APIRouter(prefix="/api/erp-local/bling/v3")

    def authorized(authorization):
        token = os.environ.get(TOKEN_ENV, "")
        supplied = (authorization or "").removeprefix("Bearer ").strip()
        return bool(token) and hmac.compare_digest(token.encode(), supplied.encode())

    async def gate(authorization: str | None = Header(default=None)):
        if not authorized(authorization):
            raise ERPError("compat_unauthorized", "Credencial da integração inválida.", 401)

    guard = [Depends(gate)]

    @api.get("/canais-venda", dependencies=guard)
    @_read_retry
    def channels(pagina: int = 1, limite: int = 100):
        with erp.connection() as db:
            rows = db.execute("SELECT channel,store,status,data FROM store_policies").fetchall()
            result = channel_copy(db)
        copied = {r["id"] for r in result}
        for row in rows:
            data = json.loads(row["data"])
            profile = data.get("source_profile") or {}
            if profile.get("bling_store_id") and int(profile["bling_store_id"]) not in copied:
                result.append(
                    {
                        "id": int(profile["bling_store_id"]),
                        "descricao": data.get("name") or profile.get("name") or row["store"],
                        "tipo": row["channel"],
                        "situacao": 1,
                    }
                )
        start = (pagina - 1) * limite
        return {"data": result[start : start + limite]}

    @api.get("/produtos", dependencies=guard)
    @_read_retry
    def products(request: Request, pagina: int = 1, limite: int = 100):
        limite = max(1, min(limite, 100))
        query = request.query_params
        code, search = (
            query.get("codigo"),
            (query.get("criterio") or query.get("nome") or "").lower(),
        )
        ids = {str(i) for i in query.getlist("idsProdutos[]")}
        codes = set(query.getlist("codigos[]"))
        rows = []
        with erp.connection() as db:
            _begin_read(db)
            for product in erp.snapshot()["products"]:
                if product["details"]["status"] == "deleted":
                    continue
                if code and product["sku"] != code:
                    continue
                if codes and product["sku"] not in codes:
                    continue
                if search and search not in product["name"].lower():
                    continue
                if ids and str(numeric_id(db, "product", product["sku"])) not in ids:
                    continue
                rows.append(product)
            start = (pagina - 1) * limite
            page = [_product_base(db, p) for p in rows[start : start + limite]]
            db.commit()
        return {"data": page}

    @api.get("/produtos/fornecedores", dependencies=guard)
    @_read_retry
    def product_suppliers_list(
        product_filter: int | None = Query(None, alias="idProduto"),
        supplier_filter: int | None = Query(None, alias="idFornecedor"),
    ):
        with erp.connection() as db:
            _begin_read(db)
            result = []
            for product in erp.snapshot()["products"]:
                pid = numeric_id(db, "product", product["sku"])
                if product_filter is not None and pid != product_filter:
                    continue
                for row in product["suppliers"]["rows"]:
                    contact = numeric_id(db, "contact", row["contact_id"])
                    if supplier_filter is not None and contact != supplier_filter:
                        continue
                    result.append(
                        {
                            "id": numeric_id(
                                db, "supplier_link", product["sku"] + ":" + row["contact_id"]
                            ),
                            "descricao": row["description"],
                            "codigo": row["code"],
                            "precoCusto": _float(row["cost_price"]),
                            "precoCompra": _float(row["purchase_price"]),
                            "padrao": row["is_default"],
                            "garantia": row["warranty_months"],
                            "produto": {"id": pid},
                            "fornecedor": {"id": contact},
                        }
                    )
            db.commit()
        return {"data": result}

    def _save_supplier(payload, *, link_id=None):
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            product_ref = payload.get("idProduto") or (payload.get("produto") or {}).get("id")
            supplier_ref = payload.get("idContato") or (payload.get("fornecedor") or {}).get("id")
            sku = local_id(db, "product", product_ref)
            contact = local_id(db, "contact", supplier_ref)
            db.commit()
        if not sku or not contact:
            raise ERPError("compat_unknown", "Produto ou fornecedor não encontrado.", 404)
        product = next(p for p in erp.snapshot()["products"] if p["sku"] == sku)
        current = product["suppliers"]
        rows = [
            {
                k: r[k]
                for k in [
                    "contact_id",
                    "description",
                    "code",
                    "purchase_price",
                    "cost_price",
                    "warranty_months",
                    "is_default",
                ]
            }
            for r in current["rows"]
        ]
        existing = next((r for r in rows if r["contact_id"] == contact), None)
        if link_id is None and existing:
            return _error(400, "Registro duplicado.", field_code=279)
        row = existing or {
            "contact_id": contact,
            "description": "",
            "code": "",
            "purchase_price": None,
            "cost_price": None,
            "warranty_months": 0,
            "is_default": not rows,
        }
        row["cost_price"] = str(payload.get("precoCusto", row["cost_price"] or 0))
        if payload.get("precoCompra") is not None:
            row["purchase_price"] = str(payload["precoCompra"])
        if payload.get("codigo") is not None:
            row["code"] = payload["codigo"]
        if not existing:
            rows.append(row)
        _command(
            erp,
            "product.suppliers.save",
            {
                "sku": sku,
                "version": current["version"],
                "rows": rows,
                "reason": "Integração DaVinci",
            },
        )
        if row["is_default"] and payload.get("precoCusto") is not None:
            # In Bling the default supplier's cost is the product's cost, and DaVinci's Importação
            # sets costs only this way (Novos procedimentos 11, items 3 and 5).
            with erp.connection() as db:
                details = product_details.details(db, sku)
            _command(
                erp,
                "product.update",
                {
                    "sku": sku,
                    "version": details["version"],
                    "data": {"cost_price": str(payload["precoCusto"])},
                },
            )
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            identifier = numeric_id(db, "supplier_link", sku + ":" + contact)
            db.commit()
        return {"data": {"id": identifier}}

    @api.post("/produtos/fornecedores", dependencies=guard, status_code=201)
    async def product_supplier_create(request: Request):
        return _save_supplier(await request.json())

    @api.put("/produtos/fornecedores/{link_id}", dependencies=guard)
    async def product_supplier_update(link_id: int, request: Request):
        return _save_supplier(await request.json(), link_id=link_id)

    @api.get("/produtos/{product_id}", dependencies=guard)
    @_read_retry
    def product_detail(product_id: int):
        with erp.connection() as db:
            _begin_read(db)
            sku = local_id(db, "product", product_id)
            db.commit()
            if not sku:
                return _error(404, "O produto não foi encontrado.", code="RESOURCE_NOT_FOUND")
            _begin_read(db)
            product = next(p for p in erp.snapshot()["products"] if p["sku"] == sku)
            body = _product_detail(db, product)
            db.commit()
        return {"data": body}

    def _component_rows(db, structure):
        rows = []
        for part in structure.get("componentes", []):
            sku = local_id(db, "product", part["produto"]["id"])
            if not sku:
                raise ERPError("compat_unknown", "Componente não encontrado.", 404)
            rows.append({"sku": sku, "quantity": str(part["quantidade"])})
        return rows

    @api.post("/produtos", dependencies=guard, status_code=201)
    async def product_create(request: Request):
        body = await request.json()
        payload = {
            "sku": body.get("codigo"),
            "name": body.get("nome"),
            "kind": "service" if body.get("tipo") == "S" else "simple",
        }
        # M-490: "preco" (Importação, kit, Copiar) is ignored: the product has no own price.
        if body.get("formato") == "E":
            with erp.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                payload["components"] = _component_rows(db, body.get("estrutura") or {})
                db.commit()
            # Without parts it starts simple; the structure call completes the kit, as in Bling.
            if payload["components"] and body["estrutura"].get("tipoEstoque", "V") == "V":
                payload["kind"] = "kit"
            elif not payload["components"]:
                del payload["components"]
        # M-508 (05/12/2026): o Simples com "+" no código é recusado (core.product.create), menos no
        # formato E: o robô de kits cria o Composto e grava as peças na chamada seguinte (PUT
        # /produtos/estruturas). O aviso vai por fora do payload (product_actions.parts_pending).
        pending = (
            product_actions.parts_pending()
            if body.get("formato") == "E"
            else contextlib.nullcontext()
        )
        with pending:
            result = _command(erp, "product.create", payload)
        category = (body.get("categoria") or {}).get("id")
        if category:
            with erp.connection() as db:
                category_id = local_id(db, "category", category)
            if category_id:
                _command(
                    erp,
                    "category.assign",
                    {"items": [{"sku": result["sku"], "version": 0, "category_id": category_id}]},
                )
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            identifier = numeric_id(db, "product", result["sku"])
            db.commit()
        return {"data": {"id": identifier}}

    @api.patch("/produtos/{product_id}/precos", dependencies=guard)
    async def product_price(product_id: int):
        # M-490 (05/12/2026): the product has no own price any more. The body (its "preco", also
        # with a store's idLoja) is accepted and ignored in silence, never refused: nothing is
        # written (no new version either). This route only ever changed the price, so it has
        # nothing left to do; it stays, answering as before.
        with erp.connection() as db:
            sku = local_id(db, "product", product_id)
        if not sku:
            return _error(404, "O produto não foi encontrado.", code="RESOURCE_NOT_FOUND")
        return {"data": {"id": product_id}}

    @api.put("/produtos/estruturas/{product_id}", dependencies=guard)
    async def product_structure(product_id: int, request: Request):
        body = await request.json()
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            sku = local_id(db, "product", product_id)
            if not sku:
                db.rollback()
                return _error(404, "O produto não foi encontrado.", code="RESOURCE_NOT_FOUND")
            components = _component_rows(db, body)
            version = product_structures.details(db, erp.product(db, sku))["version"]
            db.commit()
        _command(
            erp,
            "product.structure.replace",
            {
                "sku": sku,
                "version": version,
                "components": components,
                "virtual": body.get("tipoEstoque", "V") == "V",
                "reason": "Integração DaVinci",
            },
        )
        return {"data": {"id": product_id}}

    @api.get("/categorias/produtos", dependencies=guard)
    @_read_retry
    def category_list(pagina: int = 1, limite: int = 100):
        with erp.connection() as db:
            _begin_read(db)
            rows = categories.snapshot(db)
            start = (pagina - 1) * limite
            page = [
                {
                    "id": numeric_id(db, "category", c["id"]),
                    "descricao": c["name"],
                    "categoriaPai": {
                        "id": numeric_id(db, "category", c["parent_id"]) if c["parent_id"] else 0
                    },
                }
                for c in rows[start : start + limite]
            ]
            db.commit()
        return {"data": page}

    @api.post("/categorias/produtos", dependencies=guard, status_code=201)
    async def category_create(request: Request):
        body = await request.json()
        result = _command(erp, "category.save", {"data": {"name": body.get("descricao")}})
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            identifier = numeric_id(db, "category", result["id"])
            db.commit()
        return {"data": {"id": identifier}}

    @api.get("/depositos", dependencies=guard)
    @_read_retry
    def depots(pagina: int = 1, limite: int = 100):
        with erp.connection() as db:
            _begin_read(db)
            rows = erp.snapshot()["deposits"]
            start = (pagina - 1) * limite
            page = [
                {
                    "id": numeric_id(db, "depot", d["id"]),
                    "descricao": d["name"],
                    "situacao": 1 if d["status"] == "active" else 0,
                    "padrao": bool(d["is_default"]),
                    "desconsiderarSaldo": bool(d["exclude_from_total"]),
                }
                for d in rows[start : start + limite]
            ]
            db.commit()
        return {"data": page}

    @api.post("/estoques", dependencies=guard, status_code=201)
    async def stock_post(request: Request):
        body = await request.json()
        with erp.connection() as db:
            sku = local_id(db, "product", body["produto"]["id"])
            depot = local_id(db, "depot", (body.get("deposito") or {}).get("id", -1))
        if not sku or not depot:
            return _error(404, "Produto ou depósito não encontrado.", code="RESOURCE_NOT_FOUND")
        operation = body.get("operacao")
        if operation not in {"B", "E", "S"}:
            return _error(400, "Operação de estoque inválida.", field_code="stock_operation")
        payload = {
            "sku": sku,
            "depot": depot,
            "type": operation,
            "quantity": str(body["quantidade"]),
            "reason": body.get("observacoes") or "Integração DaVinci",
        }
        if body.get("custo"):
            payload["unit_cost"] = str(body["custo"])
        _command(erp, "stock.post", payload)
        return {"data": {"id": int(uuid4().int >> 80)}}

    @api.get("/contatos", dependencies=guard)
    @_read_retry
    def contacts_list(pesquisa: str = "", pagina: int = 1, limite: int = 100):
        with erp.connection() as db:
            _begin_read(db)
            term = pesquisa.lower()
            rows = [c for c in contacts.snapshot(db) if term in c["data"]["name"].lower()]
            start = (pagina - 1) * limite
            page = [
                {
                    "id": numeric_id(db, "contact", c["id"]),
                    "nome": c["data"]["name"],
                    "codigo": str(c["code"]),
                    "situacao": "A" if c["data"].get("status", "active") == "active" else "I",
                    "numeroDocumento": c["data"].get("document", ""),
                    "telefone": c["data"].get("phone", ""),
                    "celular": c["data"].get("mobile", ""),
                }
                for c in rows[start : start + limite]
            ]
            db.commit()
        return {"data": page}

    @api.get("/contatos/{contact_id}", dependencies=guard)
    @_read_retry
    def contact_detail(contact_id: int):
        with erp.connection() as db:
            identifier = local_id(db, "contact", contact_id)
            contact = next((c for c in contacts.snapshot(db) if c["id"] == identifier), None)
        if not contact:
            return _error(404, "O contato não foi encontrado.", code="RESOURCE_NOT_FOUND")
        d = contact["data"]
        return {
            "data": {
                "id": contact_id,
                "nome": d["name"],
                "codigo": str(contact["code"]),
                "situacao": "A" if d.get("status", "active") == "active" else "I",
                "numeroDocumento": d.get("document", ""),
                "telefone": d.get("phone", ""),
                "celular": d.get("mobile", ""),
                "email": d.get("email", ""),
                "endereco": {
                    "geral": {
                        "endereco": d.get("address", ""),
                        "cep": d.get("zip", ""),
                        "bairro": d.get("district", ""),
                        "municipio": d.get("city", ""),
                        "uf": d.get("state", ""),
                        "numero": d.get("number", ""),
                        "complemento": d.get("complement", ""),
                    }
                },
            }
        }

    @api.get("/situacoes/modulos", dependencies=guard)
    @_read_retry
    def situation_modules():
        return {"data": [{"id": MODULE_SALES, "nome": "Vendas", "criarSituacoes": False}]}

    @api.get("/situacoes/modulos/{module_id}", dependencies=guard)
    @_read_retry
    def situation_list(module_id: int):
        if module_id != MODULE_SALES:
            return {"data": []}
        with erp.connection() as db:
            names, _ = situation_names(db)
        return {
            "data": [
                {"id": int(identifier), "nome": name, "idHerdado": 0, "cor": ""}
                for identifier, name in sorted(names.items(), key=lambda item: int(item[0]))
            ]
        }

    @api.get("/pedidos/vendas", dependencies=guard)
    @_read_retry
    def order_list(request: Request, pagina: int = 1, limite: int = 100):
        query = request.query_params
        limite = max(1, min(limite, 100))
        numbers = set(query.getlist("numerosLojas[]"))
        situation = query.get("idSituacao")
        store = query.get("idLoja")
        start_day, end_day = query.get("dataInicial"), query.get("dataFinal")
        try:
            changed_from = _bling_moment(query.get("dataAlteracaoInicial"), end=False)
            changed_to = _bling_moment(query.get("dataAlteracaoFinal"), end=True)
        except ValueError:
            return _error(400, "Data de alteração inválida.", field_code="dataAlteracao")
        with erp.connection() as db:
            _begin_read(db)
            changed = _changed_at(db) if changed_from or changed_to else {}
            rows = []
            for doc in _orders(erp):
                if changed_from or changed_to:
                    moment = changed.get(doc["id"])
                    if moment is None or (
                        changed_from and moment < changed_from or changed_to and moment > changed_to
                    ):
                        continue
                data = doc["data"]
                day = data.get("date") or str(data.get("created_at", ""))[:10]
                if numbers and str(data.get("external_id")) not in numbers:
                    continue
                if start_day and day < start_day or end_day and day > end_day:
                    continue
                if situation and _current_situation(db, doc) != int(situation):
                    continue
                if store and _store_id(erp, db, data) != int(store):
                    continue
                rows.append(doc)
            start = (pagina - 1) * limite
            page = [_order_base(erp, db, d) for d in rows[start : start + limite]]
            db.commit()
        return {"data": page}

    def _find_order(db, order_id):
        identifier = local_id(db, "order", order_id)
        return next((d for d in _orders(erp) if d["id"] == identifier), None)

    @api.get("/pedidos/vendas/{order_id}", dependencies=guard)
    @_read_retry
    def order_detail(order_id: int):
        with erp.connection() as db:
            _begin_read(db)
            doc = _find_order(db, order_id)
            if not doc:
                db.rollback()
                return _error(404, "O pedido não foi encontrado.", code="RESOURCE_NOT_FOUND")
            body = _order_detail(erp, db, doc)
            db.commit()
        return {"data": body}

    @api.patch("/pedidos/vendas/{order_id}/situacoes/{situation_id}", dependencies=guard)
    def order_situation(order_id: int, situation_id: int):
        with erp.connection() as db:
            if str(situation_id) not in situation_names(db)[0]:
                return _error(
                    400, "A situação informada não existe.", field_code="situation_unknown"
                )
            doc = _find_order(db, order_id)
            if not doc:
                return _error(404, "O pedido não foi encontrado.", code="RESOURCE_NOT_FOUND")
            current = _current_situation(db, doc)
        if current == situation_id:
            return _error(400, "A venda possui a mesma situação.", field_code=50)
        if situation_id == 12:
            if doc["status"] not in {"draft", "reserved"}:
                return _error(
                    409,
                    "Pedido já despachado: registre a devolução para desfazer o estoque.",
                    field_code="order_shipped",
                )
            _command(erp, "order.cancel", {"id": doc["id"]})
        elif situation_id not in NOT_SHIPPED_SITUATIONS and doc["status"] == "reserved":
            # The order left: the stock goes out as in Bling, taking the reservation with it.
            _command(erp, "order.stock", {"id": doc["id"]})
        elif situation_id in RESERVING_SITUATIONS and doc["status"] == "shipped":
            # The order came back (Atendido → Em aberto, the second step of approving a margin):
            # the exit is undone and the order reserves again. Refused whole, with the situation
            # as it was, when the ERP cannot undo it (a return or a shipment already registered).
            try:
                _command(erp, "order.reverse_stock", {"id": doc["id"]})
            except ERPError as error:
                return _error(409, error.message, field_code=error.code)
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            _set_situation(erp, db, doc, situation_id)
            db.commit()
        return Response(status_code=204)

    @api.put("/pedidos/vendas/{order_id}", dependencies=guard)
    async def order_update(order_id: int, request: Request):
        body = await request.json()
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            doc = _find_order(db, order_id)
            if not doc:
                db.rollback()
                return _error(404, "O pedido não foi encontrado.", code="RESOURCE_NOT_FOUND")
            current = _order_detail(erp, db, doc)
            db.commit()
        # 30/11/2026: DaVinci changes an order's items by this PUT (the swap and the gift of
        # Atendimento; Alterar, Incluir and the trash of Pedidos 2). The ERP changes its own
        # order (order_items): the stock it holds follows, or the change is refused whole.
        changed = _items_change(body, current)
        if isinstance(changed, JSONResponse):
            return changed
        if changed:
            try:
                _command(erp, "order.items", {"id": doc["id"], **changed})
            except ERPError as error:
                return _error(
                    error.status if error.status in (404, 409) else 422,
                    error.message,
                    field_code=error.code,
                )
        _command(
            erp,
            "order.notes",
            {
                "id": doc["id"],
                "notes": body.get("observacoes", current["observacoes"]),
                "internal_notes": body.get("observacoesInternas", current["observacoesInternas"]),
            },
        )
        return {"data": {"id": order_id}}

    @api.post("/contas/pagar", dependencies=guard, status_code=201)
    async def payable_create(request: Request):
        body = await request.json()
        with erp.connection() as db:
            contact = local_id(db, "contact", (body.get("contato") or {}).get("id", -1))
            party = next(
                (c["data"]["name"] for c in contacts.snapshot(db) if c["id"] == contact), None
            )
        if not party:
            return _error(404, "O contato não foi encontrado.", code="RESOURCE_NOT_FOUND")
        result = _command(
            erp,
            "finance.entry.create",
            {
                **_stock_lot(body),
                "kind": "payable",
                "reference": body.get("numeroDocumento") or "davinci-" + str(uuid4()),
                "party": party,
                "amount": str(body["valor"]),
                "due_date": body["vencimento"],
                "issued_on": body.get("dataEmissao") or body["vencimento"],
                "competence_on": body.get("competencia") or body["vencimento"],
                "history": body.get("historico") or "",
                "document_number": body.get("numeroDocumento") or "",
            },
        )
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            identifier = numeric_id(db, "payable", str(result.get("id") or result))
            db.commit()
        return {"data": {"id": identifier}}

    @api.get("/logisticas/objetos/{object_id}", dependencies=guard)
    @_read_retry
    def logistics_object(object_id: int):
        with erp.connection() as db:
            identifier = local_id(db, "logistics_object", object_id)
            row = db.execute(
                "SELECT * FROM logistics_shipments WHERE id=?", (identifier,)
            ).fetchone()
            if not row:
                return _error(404, "O objeto não foi encontrado.", code="RESOURCE_NOT_FOUND")
            data = json.loads(row["data"])
            track = db.execute(
                "SELECT * FROM logistics_tracking WHERE shipment_id=? ORDER BY seq DESC",
                (identifier,),
            ).fetchone()
        return {
            "data": {
                "id": object_id,
                "servico": {"nome": data.get("service", "")},
                "dataSaida": data.get("dispatched_at", "0000-00-00")[:10],
                "prazoEntregaPrevisto": data.get("delivery_days", 0),
                "rastreamento": {
                    "codigo": data.get("tracking_code", ""),
                    "descricao": track["status"] if track else "",
                    "ultimaAlteracao": track["occurred_at"] if track else "",
                },
            }
        }

    @api.get("/estoques/saldos", dependencies=guard)
    @_read_retry
    def stock_balances(request: Request):
        wanted = {str(i) for i in request.query_params.getlist("idsProdutos[]")}
        depot_filter = request.query_params.get("idDeposito")
        result = []
        with erp.connection() as db:
            _begin_read(db)
            for product in erp.snapshot()["products"]:
                identifier = numeric_id(db, "product", product["sku"])
                if wanted and str(identifier) not in wanted:
                    continue
                active = product["details"]["status"] == "active"
                depots = [
                    {
                        "id": numeric_id(db, "depot", b["depot"]),
                        "saldoFisico": _float(b["physical"]),
                        "saldoVirtual": _float(b["available"]) if active else 0.0,
                    }
                    for b in product["balances"]
                ]
                if depot_filter:
                    depots = [d for d in depots if str(d["id"]) == depot_filter]
                counted = [b for b in product["balances"] if b.get("in_total") is not False]
                result.append(
                    {
                        "produto": {"id": identifier, "codigo": product["sku"]},
                        "saldoFisicoTotal": sum(_float(b["physical"]) for b in counted),
                        "saldoVirtualTotal": _available(product),
                        "depositos": depots,
                    }
                )
            db.commit()
        return {"data": result}

    def _invoice_view(db, row):
        data = json.loads(row["data"])
        order = db.execute("SELECT data FROM documents WHERE id=?", (row["order_id"],)).fetchone()
        contact = json.loads(order[0]).get("contact") or {} if order else {}
        situation = {"draft": 1, "sending": 2, "rejected": 4, "authorized": 5, "denied": 3}
        return {
            "id": numeric_id(db, "invoice", row["id"]),
            "tipo": 1,
            "situacao": situation.get(row["status"], 1),
            "numero": str(row["number"]),
            "serie": row["series"],
            "dataEmissao": data.get("issued_at", row["updated_at"][:19].replace("T", " ")),
            "dataOperacao": data.get("issued_at", row["updated_at"][:19].replace("T", " ")),
            "chaveAcesso": row["access_key"],
            "valorNota": _float(data.get("total")),
            "contato": {
                "nome": data.get("recipient") or contact.get("name", ""),
                "numeroDocumento": contact.get("document", ""),
            },
        }

    @api.get("/nfe", dependencies=guard)
    @_read_retry
    def invoice_list(request: Request, pagina: int = 1, limite: int = 100):
        query = request.query_params
        start_day = (query.get("dataEmissaoInicial") or "")[:10]
        end_day = (query.get("dataEmissaoFinal") or "")[:10]
        limite = max(1, min(limite, 100))
        with erp.connection() as db:
            _begin_read(db)
            rows = [
                row
                for row in db.execute("SELECT * FROM fiscal_invoices ORDER BY rowid DESC")
                if (not start_day or row["updated_at"][:10] >= start_day)
                and (not end_day or row["updated_at"][:10] <= end_day)
            ]
            start = (pagina - 1) * limite
            page = [_invoice_view(db, r) for r in rows[start : start + limite]]
            db.commit()
        return {"data": page}

    @api.get("/nfe/{invoice_id}", dependencies=guard)
    @_read_retry
    def invoice_detail(invoice_id: int):
        with erp.connection() as db:
            _begin_read(db)
            identifier = local_id(db, "invoice", invoice_id)
            row = db.execute("SELECT * FROM fiscal_invoices WHERE id=?", (identifier,)).fetchone()
            if not row:
                db.rollback()
                return _error(404, "A nota não foi encontrada.", code="RESOURCE_NOT_FOUND")
            body = _invoice_view(db, row)
            db.commit()
        return {"data": {**body, "xml": row["authorized_xml"] or "", "linkPDF": ""}}

    return api


def _items_change(body, current):
    """What a PUT asks to change in the order's items and discount, as the order.items command
    takes it; None when it asks nothing; an error answer when it cannot be read."""
    if not isinstance(body, dict):
        return _error(422, "Corpo do pedido não reconhecido.", field_code="order_items")
    # "itens": [] is the order left without product (the fake order): it has to be sent, an
    # absent "itens" changes nothing.
    raw = body.get("itens", current["itens"])
    if not isinstance(raw, list):
        return _error(422, "Itens do pedido não reconhecidos.", field_code="order_items")
    items = []
    for item in raw:
        if not isinstance(item, dict) or not str(item.get("codigo") or "").strip():
            return _error(422, "Item sem código.", field_code="order_items")
        try:
            quantity, price = Decimal(str(item.get("quantidade"))), Decimal(str(item.get("valor")))
        except (InvalidOperation, ValueError):
            return _error(422, "Item sem quantidade ou valor.", field_code="order_items")
        items.append((str(item["codigo"]).strip(), quantity, price))
    held = [
        (i["codigo"], Decimal(str(i["quantidade"])), Decimal(str(i["valor"])))
        for i in current["itens"]
    ]
    change = {}
    discount = body.get("desconto")
    if isinstance(discount, dict) and discount.get("valor") is not None:
        try:
            value = Decimal(str(discount["valor"]))
        except (InvalidOperation, ValueError):
            return _error(422, "Desconto não reconhecido.", field_code="order_discount")
        if str(discount.get("unidade") or "REAL").upper() != "REAL" and value != 0:
            return _error(
                422, "Desconto em percentual não é aceito no pedido.", field_code="order_discount"
            )
        if value != Decimal(str(current["desconto"]["valor"])):
            change["discount"] = str(value)
    if sorted(items) == sorted(held) and not change:
        return None
    return {
        **change,
        "items": [{"sku": s, "quantity": str(q), "unit_price": str(p)} for s, q, p in items],
        "reason": "Itens alterados pelo DaVinci",
    }


def notes_command(erp, db, p):
    if not isinstance(p, dict) or set(p) != {"id", "notes", "internal_notes"}:
        raise ERPError("order_fields", "Informe pedido e observações.")
    doc, data = erp.document(db, p["id"], "order")
    for key in ["notes", "internal_notes"]:
        if not isinstance(p[key], str) or len(p[key]) > 5000:
            raise ERPError("order_notes", "Observações precisam ser texto de até 5000 caracteres.")
        data[key] = p[key]
    erp.update_document(db, doc["id"], doc["status"], data)
    return {"id": doc["id"], "external_writes": False}


ORDER_EVENTS = {
    "order.import",
    "order.save",
    "order.confirm",
    "order.situation",
    "order.compat_situation",
    "order.occurrence",
    "order.cancel",
    "order.ship",
    "order.return",
    "order.notes",
    "order.items",
    "order.stock",
    "order.reverse_stock",
    "logistics.dispatch",
}


# A product code changed in the ERP: DaVinci finds the product by the number it knows and takes the
# new code, as when Bling renames one (webhooks.py, a017.pi → a017.cd).
PRODUCT_RENAMES = {"product.rename", "catalog.follow.rename"}


def capture_events(erp, db, kind, payload, result):
    """Queue the same notification Bling would send. Delivery is a separate, opt-in step."""
    if kind in PRODUCT_RENAMES and (result or {}).get("to"):
        code = result["to"]
        body = {
            "event": "produto.alteracao",
            "dados": {"id": numeric_id(db, "product", code), "codigo": code},
        }
        db.execute(
            "INSERT INTO compat_outbox(event,body,created_at) VALUES (?,?,?)",
            ("produto.alteracao", json.dumps(body, sort_keys=True), erp.now()),
        )
        return
    identifier = (result or {}).get("id") or (payload or {}).get("id")
    if kind not in ORDER_EVENTS or not identifier:
        return
    if not db.execute(
        "SELECT 1 FROM documents WHERE id=? AND kind='order'", (identifier,)
    ).fetchone():
        return
    body = {"event": "pedido.alteracao", "dados": {"id": numeric_id(db, "order", identifier)}}
    db.execute(
        "INSERT INTO compat_outbox(event,body,created_at) VALUES (?,?,?)",
        ("pedido.alteracao", json.dumps(body, sort_keys=True), erp.now()),
    )


def _free_stock(db, skus):
    from app.erp_local.deposits import snapshot as depot_snapshot

    counted = {d["id"] for d in depot_snapshot(db) if not d["exclude_from_total"]}
    free = defaultdict(Decimal)
    marks = ",".join("?" * len(skus))
    for row in db.execute(
        f"SELECT sku,depot,physical,reserved FROM r_balances WHERE sku IN ({marks})",  # noqa: S608
        tuple(skus),
    ):
        if row["depot"] in counted:
            free[row["sku"]] += Decimal(row["physical"]) - Decimal(row["reserved"])
    return free


def _physical_stock(db, skus):
    from app.erp_local.deposits import snapshot as depot_snapshot

    counted = {d["id"] for d in depot_snapshot(db) if not d["exclude_from_total"]}
    physical = defaultdict(Decimal)
    marks = ",".join("?" * len(skus))
    for row in db.execute(
        f"SELECT sku,depot,physical FROM r_balances WHERE sku IN ({marks})",  # noqa: S608
        tuple(skus),
    ):
        if row["depot"] in counted:
            physical[row["sku"]] += Decimal(row["physical"])
    return physical


def capture_stock_events(erp, db, operation_key):
    """Tell DaVinci the same stock news Bling would, including every kit using a moved part.

    A product that really moved goes with Bling's movement fields (operacao E or S, quantidade,
    saldoFisicoTotal, observacao): DaVinci's Controle de Estoque writes its day's entries and
    exits from them, so after the switch the sheet the team follows keeps filling the same way.

    A balance only copied from Bling (`mirror-…`, while Bling owns the stores) is news DaVinci
    already got from Bling itself: it is not queued (48.994 such notices had piled up by 12/11)."""
    if operation_key.startswith("mirror-"):
        return
    moved = {
        r[0]
        for r in db.execute(
            "SELECT DISTINCT sku FROM movements WHERE operation_key=?", (operation_key,)
        )
    }
    if not moved:
        return
    affected = set(moved)
    for row in db.execute("SELECT sku,components FROM r_products WHERE kind='kit'"):
        if any(p["sku"] in moved for p in json.loads(row["components"])):
            affected.add(row["sku"])
    products = {
        row["sku"]: row
        for row in db.execute("SELECT sku,kind,components FROM r_products")
        if row["sku"] in affected
    }
    parts_of = {
        sku: json.loads(row["components"]) for sku, row in products.items() if row["kind"] == "kit"
    }
    needed = (affected | {p["sku"] for parts in parts_of.values() for p in parts}) - {""}
    free = _free_stock(db, sorted(needed))
    physical = _physical_stock(db, sorted(moved))
    deltas, notes = defaultdict(Decimal), {}
    for row in db.execute(
        "SELECT sku,physical_delta,reason FROM movements WHERE operation_key=? ORDER BY id",
        (operation_key,),
    ):
        deltas[row["sku"]] += Decimal(row["physical_delta"])
        notes.setdefault(row["sku"], str(row["reason"] or "").strip())
    for sku in sorted(affected):
        product = products.get(sku)
        if not product or product["kind"] == "service":
            continue
        value = (
            min(
                (free[p["sku"]] // Decimal(p["quantity"]) for p in parts_of[sku]),
                default=Decimal(0),
            )
            if sku in parts_of
            else free[sku]
        )
        identifier = numeric_id(db, "product", sku)
        dados = {
            "id": identifier,
            "codigo": sku,
            "estoque": {"saldoVirtualTotal": float(value)},
        }
        if sku not in parts_of and deltas.get(sku):
            dados.update(
                {
                    "produto": {"id": identifier, "codigo": sku},
                    "operacao": "E" if deltas[sku] > 0 else "S",
                    "quantidade": float(abs(deltas[sku])),
                    "saldoFisicoTotal": float(physical[sku]),
                    "saldoVirtualTotal": float(value),
                    "observacao": notes.get(sku, "")[:255],
                }
            )
        body = {"event": "estoque.alteracao", "dados": dados}
        db.execute(
            "INSERT INTO compat_outbox(event,body,created_at) VALUES (?,?,?)",
            ("estoque.alteracao", json.dumps(body, sort_keys=True), erp.now()),
        )


# A notice not delivered within the hour is dropped instead of sent late: DaVinci re-reads orders
# changed in the last hours and the balances on its own schedule, so it would only repeat old news.
STALE_NOTICE = timedelta(hours=1)
KEEP_DELIVERED = timedelta(days=7)


def prune_outbox(erp, *, now=None):
    moment = datetime.fromisoformat(now or erp.now())
    with erp.connection() as db:
        db.executescript(SCHEMA)
        stale = db.execute(
            "DELETE FROM compat_outbox WHERE delivered_at IS NULL AND created_at<?",
            ((moment - STALE_NOTICE).isoformat(),),
        ).rowcount
        old = db.execute(
            "DELETE FROM compat_outbox WHERE delivered_at IS NOT NULL AND delivered_at<?",
            ((moment - KEEP_DELIVERED).isoformat(),),
        ).rowcount
    return {"stale": stale, "old": old}


def deliver_outbox(erp, send, secret, *, limit=100, now=None):
    """`send(body, headers)` returns True when the receiver accepted the event."""
    moment = now or erp.now()
    prune_outbox(erp, now=moment)
    with erp.connection() as db:
        rows = db.execute(
            "SELECT * FROM compat_outbox WHERE delivered_at IS NULL "
            "AND (next_attempt_at IS NULL OR next_attempt_at<=?) ORDER BY id LIMIT ?",
            (moment, limit),
        ).fetchall()
    delivered = 0
    for row in rows:
        raw = row["body"].encode()
        signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "X-Bling-Signature": "sha256=" + signature,
            "X-Bling-Event": row["event"],
            "X-Bling-Delivery": "erp-" + str(row["id"]),
        }
        try:
            accepted = send(raw, headers)
        except OSError:
            accepted = False
        with erp.connection() as db:
            if accepted:
                db.execute(
                    "UPDATE compat_outbox SET delivered_at=?,attempts=attempts+1 WHERE id=?",
                    (moment, row["id"]),
                )
                delivered += 1
            else:
                wait = min(60 * 2 ** row["attempts"], 3600)
                retry = datetime.fromisoformat(moment) + timedelta(seconds=wait)
                db.execute(
                    "UPDATE compat_outbox SET attempts=attempts+1,next_attempt_at=? WHERE id=?",
                    (retry.isoformat(), row["id"]),
                )
    return {"delivered": delivered, "pending": len(rows) - delivered}
