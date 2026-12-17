"""Transactional local ERP, with no settings, credentials or network imports.

SQLite is a development adapter. The production Bling mirror is never the
target of these commands. Quantities and money are stored as decimal strings.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4


class ERPError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def number(value, *, money=False, zero=False, unit=False) -> Decimal:
    try:
        n = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ERPError("invalid_number", "Informe um número válido.") from None
    precision = Decimal("0.0001" if unit else "0.01" if money else "0.001")
    if not n.is_finite() or abs(n) > Decimal("9999999"):
        raise ERPError("invalid_number", "Número fora do limite local.")
    if n < 0 or (not zero and n == 0):
        raise ERPError("invalid_number", "O valor deve ser positivo.")
    if n != n.quantize(precision):
        raise ERPError("invalid_precision", "Use até 4 casas em preço unitário e 3 em quantidade.")
    return n.quantize(precision)


def text(value, name: str, limit=120) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ERPError("invalid_field", f"Preencha {name} (até {limit} caracteres).")
    return value.strip()


def dumps(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sku_key(value) -> str:
    """M-130 (28/11/2026): o SKU como as travas de repetido o comparam — sem os espaços do começo e
    do fim e sem diferenciar maiúsculas de minúsculas ("DG115.CI" e " dg115.ci " = "dg115.ci").
    Só para comparar: o código gravado continua como foi digitado."""
    return str(value or "").strip().lower()


def sku_taken(db, sku, *, exclude=None) -> str | None:
    """O código, como está gravado, de um produto que já tem este SKU na comparação de `sku_key`
    (o idêntico primeiro; entre parecidos, o menor). `exclude` = o próprio produto (troca de
    código: trocar só as maiúsculas do próprio código não é repetido). None = livre.

    Lê a coluna inteira (sem índice novo nem mudança na chave da tabela): ~2.800 códigos, um
    milissegundo."""
    key = sku_key(sku)
    found = sorted(
        stored
        for (stored,) in db.execute("SELECT sku FROM products")
        if stored != exclude and sku_key(stored) == key
    )
    if not found:
        return None
    return sku if sku in found else found[0]


def duplicate_sku(typed, taken: str) -> ERPError:
    """A recusa das travas de SKU repetido. Idêntico ao digitado: a mensagem de sempre; só muda
    maiúscula/minúscula ou espaço nas pontas: diz qual código já existe, como está gravado."""
    if typed == taken:
        return ERPError("duplicate_sku", "SKU já cadastrado.", 409)
    return ERPError("duplicate_sku", f"SKU já cadastrado: {taken}.", 409)


def total(items) -> str:
    amount = sum((Decimal(i["quantity"]) * Decimal(i["unit_price"]) for i in items), Decimal(0))
    return str(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _floor(amount: Decimal, per_kit: Decimal) -> Decimal:
    """How many whole kits `amount` of a part makes, rounded down (toward minus infinity), never
    "-0"."""
    whole = (amount / per_kit).quantize(Decimal(1), rounding=ROUND_FLOOR)
    return whole if whole != 0 else Decimal(0)


def available_total(balances) -> Decimal | None:
    """The Estoque column of the Produtos list (product-list.js productAvailable): the available
    of the deposits that count in the total; unknown (None) when there is none or one of them is
    unknown. A service has no balances, so None."""
    return balance_total(balances, "available")


def balance_total(balances, field) -> Decimal | None:
    """A soma dos depósitos que compõem o total. Valores desconhecidos permanecem desconhecidos."""
    rows = [b for b in balances if b.get("in_total") is not False]
    if not rows or any(b.get(field) is None for b in rows):
        return None
    return sum((Decimal(b[field]) for b in rows), Decimal(0))


SCHEMA = """
CREATE TABLE IF NOT EXISTS erp_local_meta (version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS products (
 sku TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, components TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deposits (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS balances (
 sku TEXT REFERENCES products(sku), depot TEXT REFERENCES deposits(id),
 physical TEXT NOT NULL, reserved TEXT NOT NULL, PRIMARY KEY(sku,depot));
CREATE TABLE IF NOT EXISTS events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, operation_key TEXT UNIQUE NOT NULL,
 fingerprint TEXT NOT NULL, kind TEXT NOT NULL, actor TEXT NOT NULL,
 payload TEXT NOT NULL, result TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS movements (
 id INTEGER PRIMARY KEY AUTOINCREMENT, operation_key TEXT REFERENCES events(operation_key),
 sku TEXT REFERENCES products(sku), depot TEXT REFERENCES deposits(id),
 physical_delta TEXT NOT NULL, reserved_delta TEXT NOT NULL, reason TEXT NOT NULL,
 unit_cost TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, external_key TEXT UNIQUE,
 status TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS accounts (
 id TEXT PRIMARY KEY, document_id TEXT REFERENCES documents(id),
 kind TEXT NOT NULL, amount TEXT NOT NULL, status TEXT NOT NULL,
 UNIQUE(document_id,kind));
CREATE TABLE IF NOT EXISTS catalog_origin (
 sku TEXT PRIMARY KEY REFERENCES products(sku), data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS catalog_import (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS product_pricing (
 sku TEXT PRIMARY KEY REFERENCES products(sku), price TEXT, cost_price TEXT);
CREATE TABLE IF NOT EXISTS channel_inbox (
 id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL, store TEXT NOT NULL,
 event_id TEXT NOT NULL, external_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
 payload TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, outcome TEXT, received_at TEXT NOT NULL,
 UNIQUE(channel,store,event_id));
CREATE TABLE IF NOT EXISTS channel_watermarks (
 channel TEXT, store TEXT, external_id TEXT, occurred_at TEXT NOT NULL,
 state TEXT NOT NULL, PRIMARY KEY(channel,store,external_id));
CREATE TABLE IF NOT EXISTS stock_routes (
 id TEXT PRIMARY KEY, sku TEXT REFERENCES products(sku), channel TEXT NOT NULL,
 store TEXT NOT NULL, store_name TEXT NOT NULL, external_id TEXT NOT NULL,
 variation_id TEXT, depot TEXT REFERENCES deposits(id), active INTEGER NOT NULL,
 source_digest TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS stock_routes_sku ON stock_routes(sku,active);
CREATE TABLE IF NOT EXISTS stock_intents (
 id INTEGER PRIMARY KEY AUTOINCREMENT, route_id TEXT REFERENCES stock_routes(id),
 operation_key TEXT REFERENCES events(operation_key), quantity TEXT,
 status TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS stock_intents_route ON stock_intents(route_id,status);
"""


class LocalERP:
    def __init__(self, database: str | Path):
        from app.erp_local import (
            access,
            baixa_pedidos,
            bank_statements,
            bling_compat,
            cash_refunds,
            cash_register,
            categories,
            contacts,
            deposits,
            finance,
            finance_categories,
            fiscal,
            fiscal_invoices,
            inbound_invoices,
            inbound_sync,
            integration_registry,
            inventory,
            logistics,
            multi_company,
            native_ingest,
            native_orders,
            order_items,
            payment_methods,
            pos,
            price_lists,
            procurement,
            product_actions,
            product_details,
            product_images,
            product_structures,
            product_suppliers,
            product_tax,
            production,
            proposals,
            recipient_capture,
            reserva_pedidos,
            returns,
            saldo_lojas,
            sellers,
            stock_allocation,
            stock_priority,
            store_labels,
        )

        self.database = Path(database).resolve()
        if self.database.suffix != ".sqlite3":
            raise ERPError("local_database_required", "Use um arquivo local .sqlite3.")
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables and "erp_local_meta" not in tables:
                raise ERPError("foreign_database", "Este arquivo não é um banco do ERP local.")
            db.executescript(
                SCHEMA
                + cash_register.SCHEMA
                + payment_methods.SCHEMA
                + deposits.SCHEMA
                + categories.SCHEMA
                + contacts.SCHEMA
                + finance_categories.SCHEMA
                + sellers.SCHEMA
                + product_details.SCHEMA
                + product_actions.SCHEMA
                + bling_compat.SCHEMA
                + product_images.SCHEMA
                + product_structures.SCHEMA
                + product_suppliers.SCHEMA
                + product_tax.SCHEMA
                + inventory.SCHEMA
                + finance.SCHEMA
                + cash_refunds.SCHEMA
                + pos.SCHEMA
                + returns.SCHEMA
                + production.SCHEMA
                + proposals.SCHEMA
                + price_lists.SCHEMA
                + procurement.SCHEMA
                + fiscal.SCHEMA
                + fiscal_invoices.SCHEMA
                + multi_company.SCHEMA
                + native_ingest.SCHEMA
                + recipient_capture.SCHEMA
                + access.SCHEMA
                + inbound_invoices.SCHEMA
                + inbound_sync.SCHEMA
                + store_labels.SCHEMA
                + bank_statements.SCHEMA
                + stock_priority.SCHEMA
                + logistics.SCHEMA
                + integration_registry.SCHEMA
                + native_orders.SCHEMA
                + stock_allocation.SCHEMA
                + order_items.SCHEMA
                + reserva_pedidos.SCHEMA
                + baixa_pedidos.SCHEMA
                + saldo_lojas.SCHEMA
            )
            version = db.execute("SELECT version FROM erp_local_meta").fetchone()
            if version and version[0] != 1:
                raise ERPError("schema_version", "Versão de banco local incompatível.")
            if not version:
                db.execute("INSERT INTO erp_local_meta VALUES (1)")
            from app.erp_local import armazem

            db.execute("BEGIN IMMEDIATE")
            # Dentro da transação: a api e o robô sobem juntos e só um cria as vistas.
            armazem.preparar(db)
            finance.ensure_schedules(db)
            db.commit()

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.database, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        try:
            yield db
        finally:
            db.close()

    def command(self, operation_key: str, kind: str, payload: dict, actor="operador local") -> dict:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                result = self.execute_in(db, operation_key, kind, payload, actor)
                db.commit()
                return result
            except Exception:
                db.rollback()
                raise

    def execute_in(self, db, operation_key, kind, payload, actor="operador local"):
        """Run inside the caller's transaction: event, movements and intents are atomic."""
        from app.erp_local.channels import capture_stock_changes

        operation_key = text(operation_key, "identificador da operação")
        actor = text(actor, "operador")
        fingerprint = hashlib.sha256(dumps([kind, payload, actor]).encode()).hexdigest()
        previous = db.execute(
            "SELECT fingerprint,result FROM events WHERE operation_key=?", (operation_key,)
        ).fetchone()
        if previous:
            if previous["fingerprint"] != fingerprint:
                raise ERPError(
                    "idempotency_conflict", "Essa operação já foi usada com outros dados.", 409
                )
            return {**json.loads(previous["result"]), "replayed": True}
        db.execute(
            "INSERT INTO events(operation_key,fingerprint,kind,actor,payload,created_at) "
            "VALUES (?,?,?,?,?,?)",
            (operation_key, fingerprint, kind, actor, dumps(payload), self.now()),
        )
        if kind.startswith(("product.", "category.")):
            from app.erp_local import armazem

            with armazem.comando():
                result = self.apply(db, operation_key, kind, payload)
            # A tela mandou o código com a tag e o recebe de volta assim.
            mandado = payload.get("sku") if isinstance(payload, dict) else None
            if isinstance(mandado, str) and isinstance(result, dict) and "sku" in result:
                if result["sku"] != mandado and armazem.numero(db, mandado)[0] == result["sku"]:
                    result = {**result, "sku": mandado}
        else:
            result = self.apply(db, operation_key, kind, payload)
        from app.erp_local.finance import ensure_schedules
        from app.erp_local.sellers import ensure_accounts

        ensure_accounts(self, db)
        ensure_schedules(db)
        from app.erp_local import baixa_pedidos, reserva_pedidos

        # M-540 (06/12/2026): the reservation by the orders writes no listing preview
        # (stock_intents): ~900 thousand rows a day while the channels are in shadow mode. The day
        # they leave it, the preview has to be computed again or this exception taken out.
        # 07/12/2026: neither does the physical exit by the orders (baixa_pedidos), for the same
        # reason.
        if kind not in reserva_pedidos.SEM_PREVIA and kind not in baixa_pedidos.SEM_PREVIA:
            capture_stock_changes(self, db, operation_key)
        from app.erp_local.bling_compat import capture_events, capture_stock_events

        capture_events(self, db, kind, payload, result)
        capture_stock_events(self, db, operation_key)
        db.execute(
            "UPDATE events SET result=? WHERE operation_key=?", (dumps(result), operation_key)
        )
        return {**result, "replayed": False}

    @staticmethod
    def now():
        return datetime.now(UTC).isoformat()

    @staticmethod
    def product(db, sku):
        sku = text(sku, "SKU")
        row = db.execute("SELECT * FROM products WHERE sku=?", (sku,)).fetchone()
        if not row:
            # Base sem o armazém no código: dg019.sp é o produto dg019, e o comando em curso
            # passa a olhar a Situação, o saldo e a origem do armazém .sp (armazem.FOCO).
            from app.erp_local import armazem

            numero, depot = armazem.numero(db, sku)
            if depot:
                armazem.focar(numero, depot)
                row = db.execute("SELECT * FROM products WHERE sku=?", (numero,)).fetchone()
        if not row:
            raise ERPError("product_not_found", "Produto não encontrado.", 404)
        return dict(row)

    @staticmethod
    def origin(db, sku):
        from app.erp_local import armazem

        em_foco = armazem.foco(sku)
        if em_foco:
            return armazem.origem(db, sku, em_foco[0])
        row = db.execute("SELECT data FROM catalog_origin WHERE sku=?", (sku,)).fetchone()
        if not row:
            # O código com a tag que veio de fora (base sem o armazém no código): a do armazém.
            numero, depot = armazem.numero(db, sku)
            return armazem.origem(db, numero, depot) if depot else None
        return json.loads(row[0])

    @staticmethod
    def depot(db, depot):
        depot = text(depot, "depósito")
        if not db.execute("SELECT 1 FROM deposits WHERE id=?", (depot,)).fetchone():
            raise ERPError("depot_not_found", "Depósito não encontrado.", 404)
        return depot

    @staticmethod
    def balance(db, sku, depot):
        row = db.execute(
            "SELECT physical,reserved FROM balances WHERE sku=? AND depot=?", (sku, depot)
        ).fetchone()
        if not row and depot == "geral":
            # O código com a tag que veio de fora (base sem o armazém no código): o do armazém.
            from app.erp_local import armazem

            em_foco = armazem.foco(sku)
            if em_foco:  # o produto do comando em curso: o saldo dos armazéns que ele endereçou
                saldos = [LocalERP.balance(db, sku, d) for d in em_foco]
                return sum(s[0] for s in saldos), sum(s[1] for s in saldos)
            numero, tag = armazem.numero(db, sku)
            if tag:
                return LocalERP.balance(db, numero, tag)
        return (Decimal(row[0]), Decimal(row[1])) if row else (Decimal(0), Decimal(0))

    def move(
        self,
        db,
        key,
        sku,
        depot,
        physical,
        reserved,
        reason,
        unit_cost=None,
        *,
        livre_negativo=False,
    ):
        """M-540 (06/12/2026): `livre_negativo` lets the available (physical − reserved) go below
        zero: the reservation by the orders is never refused by the balance (the product goes to
        the list instead), and the mirror's physical is not held back by it. Taking a reservation
        out with it (physical 0, reserved < 0) is never stopped by the product's review either: a
        part that went into review after the order reserved it would hold the reservation for good.
        Kits, services and a reserved below zero are refused as always."""
        unit_cost = str(unit_cost) if unit_cost is not None else None
        self.depot(db, depot)
        kind = self.product(db, sku)["kind"]
        if kind == "service":
            raise ERPError("service_stock", "Serviço não movimenta estoque: " + sku)
        if kind != "simple":
            raise ERPError("virtual_kit", "Movimente os componentes físicos do kit.")
        releases = livre_negativo and physical == 0 and reserved < 0
        # Num armazém, a origem é a daquele armazém (armazem.py); fora, a do produto, como sempre.
        from app.erp_local import armazem

        origin = armazem.origem(db, sku, depot)
        if not releases and origin and origin["catalog_state"] != "ready":
            raise ERPError(
                "catalog_review", "Confira a identidade do produto antes de movimentar " + sku, 409
            )
        if not releases and origin and origin["stock_state"] != "known":
            raise ERPError(
                "stock_review", "Saldo de abertura pendente de conferência para " + sku, 409
            )
        old_physical, old_reserved = self.balance(db, sku, depot)
        new_physical, new_reserved = old_physical + physical, old_reserved + reserved
        if (
            new_physical < min(Decimal(0), old_physical)
            or new_reserved < 0
            or (
                not livre_negativo
                and new_physical - new_reserved < min(Decimal(0), old_physical - old_reserved)
            )
        ):
            raise ERPError("insufficient_stock", f"Saldo livre insuficiente para {sku}.", 409)
        db.execute(
            "INSERT INTO balances VALUES (?,?,?,?) ON CONFLICT(sku,depot) DO UPDATE "
            "SET physical=excluded.physical,reserved=excluded.reserved",
            (sku, depot, str(new_physical), str(new_reserved)),
        )
        db.execute(
            "INSERT INTO movements(operation_key,sku,depot,physical_delta,reserved_delta,"
            "reason,unit_cost,created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (key, sku, depot, str(physical), str(reserved), reason, unit_cost, self.now()),
        )
        from app.erp_local.procurement import track_cost

        track_cost(self, db, key, sku, depot, old_physical, physical, unit_cost)

    def items(self, db, raw, *, simple_only=False, for_components=False, historical=False):
        if not isinstance(raw, list) or not raw or len(raw) > 200:
            raise ERPError("invalid_items", "Informe de 1 a 200 itens.")
        result = []
        for item in raw:
            if not isinstance(item, dict):
                raise ERPError("invalid_items", "Item inválido.")
            sku = text(item.get("sku"), "SKU")
            product = self.product(db, sku)
            origin = self.origin(db, sku)
            from app.erp_local.product_details import details

            own_details = details(db, sku)
            if (
                not historical
                and not simple_only
                and not for_components
                and own_details["status"] != "active"
            ):
                raise ERPError("product_inactive", "Produto inativo para novas vendas: " + sku, 409)
            if (
                not historical
                and origin
                and (
                    origin["catalog_state"] != "ready"
                    or not origin["sellable"]
                    and own_details["version"] == 0
                    and not (simple_only or for_components)
                )
            ):
                raise ERPError("catalog_review", "Produto pendente de conferência: " + sku, 409)
            if simple_only and product["kind"] != "simple":
                raise ERPError(
                    "physical_items_only", "Compra recebe produtos físicos, não kits virtuais."
                )
            result.append(
                {
                    "sku": sku,
                    "quantity": str(number(item.get("quantity"))),
                    "unit_price": str(
                        number(item.get("unit_price", "0"), money=True, unit=True, zero=True)
                    ),
                }
            )
        return result

    def requirements(self, db, items):
        result = {}
        for item in items:
            p = self.product(db, item["sku"])
            if p["kind"] == "service":
                continue
            parts = (
                json.loads(p["components"])
                if p["kind"] == "kit"
                else [{"sku": p["sku"], "quantity": "1"}]
            )
            for part in parts:
                sku = part["sku"]
                result[sku] = result.get(sku, Decimal(0)) + Decimal(part["quantity"]) * Decimal(
                    item["quantity"]
                )
        return {k: str(v) for k, v in sorted(result.items())}

    @staticmethod
    def document(db, document_id, kind):
        document_id = text(document_id, "documento")
        row = db.execute(
            "SELECT * FROM documents WHERE id=? AND kind=?", (document_id, kind)
        ).fetchone()
        if not row:
            raise ERPError("document_not_found", "Documento não encontrado.", 404)
        return dict(row), json.loads(row["data"])

    @staticmethod
    def update_document(db, document_id, status, data):
        db.execute(
            "UPDATE documents SET status=?,data=? WHERE id=?", (status, dumps(data), document_id)
        )

    @staticmethod
    def account(db, document_id, kind, amount):
        previous = db.execute(
            "SELECT * FROM accounts WHERE document_id=? AND kind=?", (document_id, kind)
        ).fetchone()
        if previous:
            if Decimal(previous["amount"]) != Decimal(amount):
                raise ERPError(
                    "account_conflict",
                    "A conta existente possui outro valor; concilie antes de relançar.",
                    409,
                )
            return previous["id"]
        identifier = str(uuid4())
        db.execute(
            "INSERT INTO accounts VALUES (?,?,?,?,?)",
            (identifier, document_id, kind, amount, "open"),
        )
        return identifier

    def apply(self, db, key, kind, p, *, _logistics=False, _pos=False):
        from app.erp_local import (
            cash_register,
            categories,
            contacts,
            deposits,
            finance,
            finance_categories,
            fiscal,
            fiscal_invoices,
            integration_registry,
            inventory,
            logistics,
            native_orders,
            payment_methods,
            pedido_estoque,
            pos,
            price_lists,
            procurement,
            product_actions,
            product_details,
            product_structures,
            production,
            proposals,
            returns,
            sales,
            sellers,
            stock_allocation,
        )

        if kind in payment_methods.COMMANDS:
            return payment_methods.apply(self, db, p)

        if kind in {"product.listings.organize", "product.listings.show"}:
            from app.erp_local import listings

            return listings.apply(self, db, key, kind, p)

        if kind == "order.imei.save":
            from app.erp_local import order_imeis

            return order_imeis.apply(self, db, key, p)

        if kind == "order.compat_situation":
            from app.erp_local.bling_compat import apply_situation

            return apply_situation(self, db, key, p)

        if kind == "order.discard":
            from app.erp_local.bling_compat import discard

            return discard(self, db, key, p)

        if kind == "stock.mirror":
            from app.erp_local import bling_mirror

            return bling_mirror.apply_command(self, db, key, p)

        from app.erp_local import reserva_pedidos

        if kind in reserva_pedidos.COMMANDS:
            return reserva_pedidos.apply(self, db, key, kind, p)

        from app.erp_local import baixa_pedidos

        if kind in baixa_pedidos.COMMANDS:
            return baixa_pedidos.apply(self, db, key, kind, p)

        if kind in {
            "catalog.follow.add",
            "catalog.follow.status",
            "catalog.follow.name",
            "catalog.follow.cost",
            "catalog.follow.rename",
            "catalog.follow.reuse",
        }:
            from app.erp_local import catalog_follow

            return catalog_follow.apply(self, db, key, kind, p)

        if kind in {"order.occurrence", "order.occurrence.remove"}:
            from app.erp_local.bling_compat import apply_occurrence, remove_occurrence

            run = apply_occurrence if kind == "order.occurrence" else remove_occurrence
            return run(self, db, key, p)

        if kind == "ingest.account.set":
            from app.erp_local import native_ingest

            return native_ingest.apply(self, db, p)

        if kind in {"access.user.save", "access.profile.save"}:
            from app.erp_local import access

            return access.apply(self, db, kind, p)

        if kind in {"inbound.import", "inbound.link", "inbound.book", "inbound.reject"}:
            from app.erp_local import inbound_invoices

            return inbound_invoices.apply(self, db, key, kind, p)

        if kind in {
            "fiscal.candidates.load",
            "fiscal.technical.save",
            "fiscal.company.adopt",
            "fiscal.route.save",
        }:
            from app.erp_local import multi_company

            return multi_company.apply(self, db, kind, p)

        if kind in {"inbound.dfe.record", "inbound.manifest.record"}:
            from app.erp_local import inbound_sync

            return inbound_sync.apply(self, db, kind, p)

        if kind == "bank.statement.import":
            from app.erp_local import bank_statements

            return bank_statements.apply(self, db, p)

        if kind == "recipient.capture":
            from app.erp_local import recipient_capture

            return recipient_capture.apply(self, db, p)

        if kind == "recipient.correct":
            from app.erp_local import recipient_capture

            return recipient_capture.apply_correction(self, db, key, p)

        if kind in native_orders.COMMANDS:
            return native_orders.apply(self, db, p)

        if kind in cash_register.COMMANDS:
            actor = db.execute("SELECT actor FROM events WHERE operation_key=?", (key,)).fetchone()[
                0
            ]
            return cash_register.apply(self, db, kind, p, actor)

        if kind in pos.COMMANDS:
            actor = db.execute("SELECT actor FROM events WHERE operation_key=?", (key,)).fetchone()[
                0
            ]
            return pos.apply(self, db, key, kind, p, actor)

        if kind in production.COMMANDS:
            return production.apply(self, db, key, kind, p)

        if kind in proposals.COMMANDS:
            return proposals.apply(self, db, kind, p)

        if kind in categories.COMMANDS:
            return categories.apply(self, db, kind, p, key)

        if kind in price_lists.COMMANDS:
            return price_lists.apply(self, db, p)

        if kind in sellers.COMMANDS:
            return sellers.apply(self, db, p)

        if kind in deposits.COMMANDS:
            return deposits.apply(self, db, key, p)

        if kind in returns.COMMANDS:
            return returns.apply(self, db, key, kind, p)

        if kind in sales.COMMANDS:
            return sales.apply(self, db, key, kind, p)

        if kind in stock_allocation.COMMANDS:
            return stock_allocation.apply(self, db, key, p)

        if kind == "order.items":
            from app.erp_local import order_items

            return order_items.apply(self, db, key, p)

        if kind in product_details.COMMANDS:
            return product_details.apply(self, db, key, p)

        if kind in {"stock.priority.rule", "order.stock_priority"}:
            from app.erp_local import stock_priority

            return stock_priority.apply(self, db, key, kind, p)

        if kind == "order.notes":
            from app.erp_local.bling_compat import notes_command

            return notes_command(self, db, p)

        from app.erp_local import estoque_proprio

        if kind in estoque_proprio.COMMANDS:
            return estoque_proprio.apply(self, db, key, kind, p)

        if kind.startswith("product."):
            from app.erp_local import product_actions

            if kind in product_actions.COMMANDS:
                return product_actions.apply(self, db, key, kind, p)

        if kind == "product.suppliers.save":
            from app.erp_local import product_suppliers

            return product_suppliers.apply(self, db, key, p)

        if kind == "product.tax.save":
            from app.erp_local import product_tax

            return product_tax.apply(self, db, key, p)

        # M-491 (05/12/2026): product.images.save left with the product's images (the photos that
        # count are DaVinci's); only the library's upload stays. The old command is now unknown.
        if kind == "catalog.image.upload":
            from app.erp_local import product_images

            return product_images.apply(self, db, key, kind, p)

        if kind in product_structures.COMMANDS:
            return product_structures.apply(self, db, key, p)

        if kind in contacts.COMMANDS:
            return contacts.apply(self, db, p, kind)

        if kind in finance_categories.COMMANDS:
            return finance_categories.apply(self, db, kind, p)

        if kind in inventory.COMMANDS:
            return inventory.apply(self, db, key, kind, p)

        if kind in integration_registry.COMMANDS:
            return integration_registry.apply(self, db, p)

        if kind in logistics.COMMANDS:
            return logistics.apply(self, db, key, kind, p)

        if kind == "fiscal.xml.import":
            return fiscal.apply(self, db, p)
        if kind in fiscal_invoices.COMMANDS:
            return fiscal_invoices.apply(self, db, key, kind, p)

        if kind in finance.COMMANDS:
            return finance.apply(self, db, key, kind, p)
        if kind in procurement.COMMANDS:
            return procurement.apply(self, db, key, kind, p)
        allowed = {
            "demo.seed": set(),
            "depot.create": {"id", "name"},
            "product.create": {
                "sku",
                "name",
                "kind",
                "components",
                # M-490: the own price left the product; accepted and ignored (never stored).
                "price",
                "cost_price",
                *product_details.DETAIL_FIELDS,
                # M-488: accepted and ignored (never stored), as in product.update.
                *product_details.REMOVED_FIELDS,
                # M-491: the product has no images; accepted and ignored (never stored).
                "images",
            },
            "stock.post": {
                "sku",
                "depot",
                "type",
                "quantity",
                "reason",
                "destination",
                "unit_cost",
                "purchase_price",
            },
            "stock.transfer": {"sku", "depot", "type", "quantity", "reason", "destination"},
            "order.import": {
                "channel",
                "store",
                "external_id",
                "depot",
                "items",
                "customer_name",
                "contact_id",
                "date",
                "expected_date",
                "recipient",
                "channel_fees",
                "purchase_order",
                "fulfillment_mode",
                "discount",
                "freight",
            },
            "order.cancel": {"id"},
            "order.ship": {"id"},
            "order.return": {"id", "destination", "condition"},
            "purchase.create": {"supplier", "depot", "items"},
            "purchase.stock": {"id"},
            "purchase.accounts": {"id"},
            "purchase.reverse_stock": {"id"},
            "purchase.reverse_accounts": {"id"},
            "account.settle": {"id"},
        }
        if kind not in allowed:
            raise ERPError("unsupported_command", "Essa operação não está disponível no ERP local.")
        if set(p) - allowed[kind]:
            raise ERPError(
                "unsupported_fields", "A operação contém campos não suportados nesta etapa."
            )
        if kind == "demo.seed":
            if db.execute("SELECT 1 FROM products LIMIT 1").fetchone():
                raise ERPError(
                    "demo_requires_empty", "O cenário inicial exige um banco vazio.", 409
                )
            for identifier, name in [("geral", "Geral"), ("retornos", "Retornos")]:
                db.execute("INSERT INTO deposits VALUES (?,?)", (identifier, name))
            for sku, name in [
                ("demo.aparelho", "Aparelho de demonstração"),
                ("demo.fone", "Fone de demonstração"),
            ]:
                db.execute("INSERT INTO products VALUES (?,?,?,?)", (sku, name, "simple", "[]"))
            components = [
                {"sku": "demo.aparelho", "quantity": "1"},
                {"sku": "demo.fone", "quantity": "1"},
            ]
            db.execute(
                "INSERT INTO products VALUES (?,?,?,?)",
                ("demo.kit", "Kit aparelho + fone", "kit", dumps(components)),
            )
            self.move(db, key, "demo.aparelho", "geral", Decimal(8), Decimal(0), "cenário fictício")
            self.move(db, key, "demo.fone", "geral", Decimal(5), Decimal(0), "cenário fictício")
            return {"seeded": True}
        if kind == "depot.create":
            identifier, name = text(p.get("id"), "código do depósito"), text(p.get("name"), "nome")
            if db.execute("SELECT 1 FROM deposits WHERE id=?", (identifier,)).fetchone():
                raise ERPError("duplicate_depot", "Depósito já cadastrado.", 409)
            db.execute("INSERT INTO deposits VALUES (?,?)", (identifier, name))
            return {"id": identifier}
        if kind == "product.create":
            sku, name = text(p.get("sku"), "SKU"), text(p.get("name"), "nome")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,99}", sku):
                raise ERPError("invalid_sku", "SKU contém caracteres não permitidos.")
            # Base sem o armazém no código (armazem.py): dg020.sp cria o produto dg020 e o abre
            # no armazém .sp; se dg020 já existe, só o abre no armazém.
            from app.erp_local import armazem

            novo_armazem = None
            if armazem.nova(db):
                tags = armazem.armazens(db)
                numero, tag = armazem.ler(sku, tags)
                if not tag and any(armazem.ler(parte, tags)[1] for parte in sku.split("+")):
                    raise ERPError("invalid_sku", "As peças do código são de armazéns diferentes.")
                if tag:
                    existente = sku_taken(db, numero)
                    if existente is not None:
                        return armazem.abrir_em(db, existente, tag, p)
                    sku, novo_armazem = numero, tag
            # M-130: repetido também sem olhar maiúsculas nem espaços nas pontas (o clonar passa
            # por aqui). Grava como sempre: o código digitado, sem os espaços das pontas.
            taken = sku_taken(db, sku)
            if taken is not None:
                raise duplicate_sku(p.get("sku"), taken)
            product_kind = p.get("kind", "simple")
            if product_kind not in {"simple", "kit", "service"}:
                raise ERPError("invalid_kind", "Escolha produto simples, kit ou serviço.")
            # M-508 (05/12/2026): Simples com "+" no código não (o Copiar produto passa por aqui).
            # Menos o Composto da API do Bling (POST /produtos formato E), que chega sem as peças
            # e as recebe na chamada seguinte (PUT /produtos/estruturas): bling_compat o cria
            # dentro de product_actions.parts_pending(), fora do payload (nenhum comando mandado
            # de fora pula a trava).
            if not product_actions.PARTS_PENDING.get():
                product_actions.require_not_plus_simple(sku, product_kind)
            components = (
                self.items(db, p.get("components"), for_components=True)
                if product_kind == "kit"
                else []
            )
            if product_kind != "kit" and p.get("components"):
                raise ERPError("invalid_components", "Produto simples não possui composição.")
            if len({i["sku"] for i in components}) != len(components):
                raise ERPError("duplicate_component", "Agrupe a quantidade de cada componente.")
            components = [
                {"sku": s, "quantity": str(number(q))}
                for s, q in self.requirements(db, components).items()
            ]
            db.execute(
                "INSERT INTO products VALUES (?,?,?,?)",
                (sku, name, product_kind, dumps(components)),
            )
            if novo_armazem:
                armazem.abrir(db, sku, novo_armazem)
                armazem.focar(sku, novo_armazem)
            # M-660: com ficha (os campos dela, ou o Copiar produto), o kit novo sai calculado nessa
            # gravação (uma versão só, sem "O produto mudou"); sem ficha, pela própria estrutura.
            with_details = any(field in p for field in product_details.DETAIL_FIELDS)
            if product_kind == "kit":
                product_structures.apply(
                    self,
                    db,
                    key,
                    {
                        "sku": sku,
                        "version": 0,
                        "components": [
                            {
                                "sku": armazem.codigo_de(i["sku"], i.get("depot")),
                                "quantity": i["quantity"],
                            }
                            for i in p["components"]
                        ],
                        "reason": "Composição inicial do cadastro próprio",
                    },
                    recalcular_proprio=not with_details,
                )
            db.execute(
                "INSERT INTO product_pricing VALUES (?,NULL,?)",
                (sku, str(number(p.get("cost_price", "0"), money=True, unit=True, zero=True))),
            )
            if with_details:
                product_details.apply(
                    self,
                    db,
                    key,
                    {
                        "sku": sku,
                        "version": 0,
                        "data": {
                            field: p[field] for field in product_details.DETAIL_FIELDS if field in p
                        },
                    },
                )
            return {"sku": sku}
        if kind in {"stock.post", "stock.transfer"}:
            sku, depot = text(p.get("sku"), "SKU"), self.depot(db, p.get("depot"))
            deposits.require_active(db, depot)
            operation = p.get("type")
            quantity = number(p.get("quantity"), zero=operation == "B" and kind == "stock.post")
            reason = text(p.get("reason"), "motivo", 300)
            if kind == "stock.transfer":
                destination = self.depot(db, p.get("destination"))
                deposits.require_active(db, destination)
                if destination == depot:
                    raise ERPError("same_depot", "Origem e destino devem ser diferentes.")
                cost = procurement.average(self, db, sku, depot)
                self.move(db, key, sku, depot, -quantity, Decimal(0), reason)
                self.move(
                    db,
                    key,
                    sku,
                    destination,
                    quantity,
                    Decimal(0),
                    reason,
                    cost if cost is not None else "unknown",
                )
            else:
                if operation not in {"E", "S", "B"}:
                    raise ERPError("invalid_operation", "Escolha entrada, saída ou balanço.")
                physical, _ = self.balance(db, sku, depot)
                delta = (
                    quantity
                    if operation == "E"
                    else -quantity
                    if operation == "S"
                    else quantity - physical
                )
                cost = (
                    str(number(p["unit_cost"], unit=True, zero=True))
                    if p.get("unit_cost") not in (None, "")
                    else None
                )
                # Bling's "Preço de compra" of the entry: kept with the operation, shown in history.
                if p.get("purchase_price") not in (None, ""):
                    number(p["purchase_price"], unit=True, zero=True)
                self.move(db, key, sku, depot, delta, Decimal(0), reason, cost)
            return {"sku": sku, "depot": depot}
        if kind == "order.import":
            channel, store, external = (
                text(p.get(n), n) for n in ("channel", "store", "external_id")
            )
            external_key = dumps([channel, store, external])
            previous = db.execute(
                "SELECT id,data,status FROM documents WHERE external_key=?", (external_key,)
            ).fetchone()
            if previous and previous["status"] == "draft":
                raise ERPError(
                    "order_draft_review",
                    "Confirme o pedido em digitação antes de processar o evento do canal.",
                    409,
                )
            items = self.items(db, p.get("items"), historical=bool(previous))
            depot = self.depot(db, p.get("depot"))
            if not previous:
                deposits.require_active(db, depot, sale=True)
            metadata = {}
            if p.get("customer_name"):
                metadata["customer_name"] = text(p["customer_name"], "cliente")
            if p.get("contact_id"):
                old_contact = json.loads(previous["data"]).get("contact") if previous else None
                frozen = (
                    old_contact
                    if old_contact and old_contact["id"] == p["contact_id"]
                    else contacts.document_snapshot(db, p["contact_id"])
                )
                if metadata.get("customer_name") and metadata["customer_name"] != frozen["name"]:
                    raise ERPError(
                        "contact_name_conflict",
                        "O cliente informado difere do cadastro selecionado.",
                        409,
                    )
                metadata.update(contact=frozen, customer_name=frozen["name"])
            # Stores discount at the order level: what the buyer paid is the order's value.
            for field in ("discount", "freight"):
                if p.get(field) not in (None, ""):
                    metadata[field] = str(number(p[field], money=True, zero=True))
            order_total = (
                Decimal(total(items))
                - Decimal(metadata.get("discount", "0"))
                + Decimal(metadata.get("freight", "0"))
            )
            if order_total < 0:
                raise ERPError("order_discount", "Desconto maior que o valor do pedido.")
            for field, shape in [
                ("recipient", dict),
                ("channel_fees", dict),
                ("purchase_order", str),
                ("fulfillment_mode", str),
            ]:
                if p.get(field):
                    if not isinstance(p[field], shape):
                        raise ERPError("order_fields", "Dados do canal não reconhecidos.")
                    metadata[field] = p[field]
            for field in ["date", "expected_date"]:
                if p.get(field):
                    try:
                        metadata[field] = date.fromisoformat(p[field]).isoformat()
                    except (ValueError, TypeError):
                        raise ERPError(
                            "order_date", "Informe uma data válida para o pedido."
                        ) from None
            if previous:
                old = json.loads(previous["data"])
                if (
                    old["items"] != items
                    or old["depot"] != depot
                    or any(old.get(k) != v for k, v in metadata.items())
                ):
                    raise ERPError(
                        "order_conflict", "O pedido já existe com outros itens ou depósito.", 409
                    )
                return {"id": previous["id"], "duplicate": True}
            data = {
                **metadata,
                "channel": channel,
                "created_at": self.now(),
                "store": store,
                "external_id": external,
                "depot": depot,
                "items": items,
                "requirements": self.requirements(db, items),
                "subtotal": total(items),
                "total": str(order_total),
                "product_snapshots": {
                    # M-645 só muda os pedidos criados aqui, nunca os importados.
                    i["sku"]: product_details.document_snapshot(
                        self, db, i["sku"], compose_title=False
                    )
                    for i in items
                },
            }
            identifier = str(uuid4())
            for sku, quantity in data["requirements"].items():
                pedido_estoque.mover(
                    self,
                    db,
                    data,
                    key,
                    sku,
                    depot,
                    Decimal(0),
                    Decimal(quantity),
                    "reserva " + external,
                )
            db.execute(
                "INSERT INTO documents VALUES (?,?,?,?,?)",
                (identifier, "order", external_key, "reserved", dumps(data)),
            )
            return {"id": identifier, "duplicate": False}
        if kind in {"order.cancel", "order.ship", "order.return"}:
            _, source_order = self.document(db, p.get("id"), "order")
            if source_order.get("pos") and not _pos:
                raise ERPError(
                    "pos_flow", "Use a frente de caixa ou a devolução própria desta venda.", 409
                )
            if (
                kind == "order.return"
                and db.execute(
                    "SELECT 1 FROM return_cases WHERE order_id=? AND status!='cancelled'",
                    (p.get("id"),),
                ).fetchone()
            ):
                raise ERPError(
                    "own_return_case",
                    "Conclua o recebimento pela devolução própria registrada.",
                    409,
                )
            if kind == "order.return" and p.get("condition", "new") != "new":
                raise ERPError(
                    "return_condition", "Nesta etapa, só há devolução integral de produto novo."
                )
            doc, data = self.document(db, p.get("id"), "order")
            if kind == "order.cancel" and doc["status"] == "draft":
                if "situation" in data:
                    data["situation"] = "cancelled"
                data["version"] = data.get("version", 0) + 1
                self.update_document(db, doc["id"], "cancelled", data)
                return {"id": doc["id"], "status": "cancelled"}
            if (
                not _logistics
                and kind != "order.cancel"
                and db.execute(
                    "SELECT 1 FROM logistics_shipments WHERE id=?", (doc["id"],)
                ).fetchone()
            ):
                raise ERPError("logistics_required", "Use o fluxo de logística deste pedido.", 409)
            target = {
                "order.cancel": "cancelled",
                "order.ship": "shipped",
                "order.return": "returned",
            }[kind]
            if doc["status"] == target:
                return {"id": doc["id"], "unchanged": True}
            required = "shipped" if kind == "order.return" else "reserved"
            if doc["status"] != required:
                raise ERPError(
                    "invalid_transition", "Essa ação não é permitida na situação atual.", 409
                )
            depot = (
                self.depot(db, p.get("destination")) if kind == "order.return" else data["depot"]
            )
            for sku, q in data["requirements"].items():
                quantity = Decimal(q)
                physical = (
                    quantity
                    if kind == "order.return"
                    else -quantity
                    if kind == "order.ship"
                    else Decimal(0)
                )
                reserved = Decimal(0) if kind == "order.return" else -quantity
                if kind == "order.ship":
                    cost = procurement.average(self, db, sku, depot)
                    data.setdefault("shipped_costs", {})[sku] = (
                        str(cost) if cost is not None else None
                    )
                cost = (
                    data.get("shipped_costs", {}).get(sku) or "unknown"
                    if kind == "order.return"
                    else None
                )
                reason = kind + " " + data["external_id"]
                if kind == "order.return":
                    # The returned piece coming in is never the engines' (pedido_estoque).
                    self.move(db, key, sku, depot, physical, reserved, reason, cost)
                else:
                    pedido_estoque.mover(
                        self, db, data, key, sku, depot, physical, reserved, reason, cost
                    )
            if kind == "order.ship":
                data["stock_posted"] = True
                if data.get("accounts_policy", "on_dispatch") == "on_dispatch":
                    self.account(db, doc["id"], "receivable", data["total"])
            if kind == "order.return":
                data["stock_posted"] = False
                sales.cancel_receivable(self, db, doc["id"])
                data["return_depot"] = depot
            if kind == "order.cancel":
                sales.cancel_receivable(self, db, doc["id"])
            if kind in {"order.cancel", "order.return"} and "situation" in data:
                data["situation"] = target
            data["version"] = data.get("version", 0) + 1
            self.update_document(db, doc["id"], target, data)
            if kind == "order.cancel":
                logistics.cancel_for_order(db, doc["id"])
            return {"id": doc["id"], "status": target}
        raise ERPError("unsupported_command", "Essa operação não está disponível no ERP local.")

    @classmethod
    def balances(cls, db, product, deposits, origin=None):
        """The product's balance in each deposit, as the page gets it (snapshot). The Estoque
        column of the Produtos list adds these up (available_total); Produtos 2 › Anúncios and
        Produto x Anúncio show that same number. `product` needs sku, kind and the components
        already read."""
        if origin is None:
            origin = cls.origin(db, product["sku"])
        out = []
        from app.erp_local import armazem

        for depot in deposits if product["kind"] != "service" else []:
            if product["kind"] == "kit":
                # A peça presa a um armazém ("depot", armazem.py) conta o saldo dele; as outras, o
                # do depósito que se está somando.
                onde = [(p, p.get("depot") or depot["id"]) for p in product["components"]]
                values = [(cls.balance(db, p["sku"], em), Decimal(p["quantity"])) for p, em in onde]
                unknown = not values or any(
                    (armazem.origem(db, p["sku"], em) or {}).get("stock_state", "known") != "known"
                    for p, em in onde
                )
                # M-540: the floor, not Decimal's // (it truncates toward zero: -1 // 2 was "-0"
                # and -3 // 2 was -1); the available of a part can be below zero now.
                physical = min(_floor(v[0][0], v[1]) for v in values) if not unknown else None
                available = (
                    min(_floor(v[0][0] - v[0][1], v[1]) for v in values) if not unknown else None
                )
                # This is derived capacity, not an independently reserved stock.
                reserved = None
            else:
                physical, reserved = cls.balance(db, product["sku"], depot["id"])
                available = physical - reserved
                if origin and origin["stock_state"] != "known":
                    physical = reserved = available = None
            out.append(
                {
                    "depot": depot["id"],
                    "in_total": not depot["exclude_from_total"],
                    "sellable": depot["status"] == "active" and depot["purpose"] != "quarantine",
                    "physical": str(physical) if physical is not None else None,
                    "reserved": str(reserved) if reserved is not None else None,
                    "available": str(available) if available is not None else None,
                }
            )
        return out

    def snapshot(self, skus=None):
        """Everything the screen and the compatible API read. `skus` limits the products to these
        (the screen's full product, opened one at a time)."""
        with self.connection() as db:
            db.execute("BEGIN")
            from app.erp_local import (
                categories,
                custo_kit,
                product_details,
                product_structures,
                quem_fez,
            )

            # M-957: who did it, by name; one reading of the names for the whole snapshot.
            quem = quem_fez.tradutor(db)
            products = []
            pricing = {
                r["sku"]: dict(r) for r in db.execute("SELECT sku,cost_price FROM product_pricing")
            }
            custos = {sku: linha["cost_price"] for sku, linha in pricing.items()}
            from app.erp_local import product_suppliers, product_tax

            suppliers = product_suppliers.snapshot(db)
            tax = product_tax.snapshot(db)
            from app.erp_local.deposits import snapshot as depot_snapshot

            deposits = depot_snapshot(db)
            from app.erp_local import armazem, price_table

            lines = price_table.index(db)
            wanted = list(skus) if skus is not None else None
            # Com a base sem o armazém no código, quem lê (as telas, a API compatível) continua
            # recebendo um produto por armazém, com a tag no código, como antes: armazem.face. Os
            # depósitos dos armazéns não entram na lista de depósitos (para fora, são as tags).
            nova, pedidos, dos_armazens = armazem.nova(db), None, {}
            if nova:
                dos_armazens = {d["id"]: d for d in deposits if armazem.e_armazem(d["id"])}
                deposits = [d for d in deposits if d["id"] not in dos_armazens]
                if wanted is not None:
                    pedidos = set(wanted)
                    wanted = sorted({(armazem.local(db, s) or (s,))[0] for s in wanted})
            marks = ",".join("?" * len(wanted)) if wanted else ""
            product_rows = (
                db.execute("SELECT rowid AS position,* FROM products ORDER BY sku")
                if wanted is None
                else db.execute(
                    f"SELECT rowid AS position,* FROM products WHERE sku IN ({marks}) "  # noqa: S608
                    "ORDER BY sku",
                    tuple(wanted),
                )
                if wanted
                else []
            )
            for row in product_rows:
                product = dict(row)
                product["components"] = json.loads(product["components"])
                # M-490: no "price": the product has no own price (only the cost).
                product["cost_price"] = pricing.get(product["sku"], {}).get("cost_price")
                # 11/12/2026 (custo_kit): no kit, a soma das peças; sem ela, o guardado no kit.
                soma = (
                    custo_kit.pela_soma(product["components"], custos)
                    if product["kind"] == "kit"
                    else None
                )
                product["cost_from_parts"] = soma is not None
                if soma is not None:
                    product["cost_price"] = soma
                product["origin"] = self.origin(db, product["sku"])
                product["details"] = product_details.details(db, product["sku"])
                product["price_table"] = price_table.for_sku(lines, product["sku"])
                product["suppliers"] = suppliers.get(product["sku"], {"version": 0, "rows": []})
                product["tax"] = tax.get(
                    product["sku"], {"version": 0, "data": product_tax.empty()}
                )
                # M-491 (05/12/2026): no "images": the product has no images in the ERP (the
                # photos that count are DaVinci's).
                product["structure"] = product_structures.details(db, row)
                if product["structure"]["version"]:
                    product["structure"]["history"] = product_structures.history(
                        db, product["sku"], quem
                    )
                product["category"] = categories.document_snapshot(db, product["sku"])
                product["balances"] = self.balances(db, product, deposits, product["origin"])
                do = armazem.do_produto(db, product["sku"]) if nova else {}
                if not do:
                    products.append(armazem.sem_face(product) if nova else product)
                    continue
                # M-1023 (17/12/2026): a mala, o eletro e o z com armazéns continuam com o geral (o
                # código sem tag, z2845) antes dos armazéns (z2845.sp).
                if armazem.fica_no_geral(db, product["sku"]) and (
                    pedidos is None or product["sku"] in pedidos
                ):
                    products.append(armazem.sem_face(product))
                for depot, info in do.items():
                    codigo = armazem.codigo_de(product["sku"], depot)
                    if pedidos is not None and codigo not in pedidos:
                        continue
                    saldo = self.balances(db, product, [dos_armazens[depot]], info["origem"] or {})
                    products.append(
                        armazem.face(
                            product, depot, info, saldo[0], price_table.for_sku(lines, codigo)
                        )
                    )
            if nova:
                products.sort(key=lambda p: p["sku"])
            documents = [
                {**dict(r), "data": json.loads(r["data"])}
                for r in db.execute("SELECT * FROM documents ORDER BY rowid DESC")
            ]
            movements = [
                dict(r) for r in db.execute("SELECT * FROM r_movements ORDER BY id DESC LIMIT 500")
            ]
            events = [
                {**dict(r), "actor": quem(r["actor"])}
                for r in db.execute(
                    "SELECT seq,operation_key,kind,actor,created_at FROM events "
                    "ORDER BY seq DESC LIMIT 100"
                )
            ]
            accounts = [dict(r) for r in db.execute("SELECT * FROM accounts ORDER BY rowid DESC")]
            imported = db.execute("SELECT data FROM catalog_import WHERE id=1").fetchone()
            return {
                "mode": "local",
                "external_connections": False,
                "products": products,
                "deposits": deposits,
                "orders": [d for d in documents if d["kind"] == "order"],
                "purchases": [d for d in documents if d["kind"] == "purchase"],
                "movements": movements,
                "events": events,
                "accounts": accounts,
                "catalog_import": json.loads(imported[0]) if imported else None,
            }
