"""Read-only transition reference. It never overwrites the ERP's working balances."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
import threading
from datetime import UTC, datetime
from pathlib import Path

from app.erp_local.core import ERPError, LocalERP, dumps

log = logging.getLogger("erp.reference")

FIELDS = {
    "products": {
        "id",
        "bling_product_id",
        "sku",
        "name",
        "formato",
        "situacao",
        "stock",
        "reserved_stock",
        "saldo_fisico",
        "saldo_virtual_total",
        "price",
        "cost_price",
        "bling_cost_price",
        "updated_at",
    },
    "components": {
        "id",
        "kit_bling_product_id",
        "component_bling_product_id",
        "quantity",
        "synced_at",
    },
    "orders": {
        "id",
        "number",
        "store_number",
        "date",
        "store",
        "situation",
        "total",
        "updated_at",
        "conflicting_situations",
        "items",
    },
    "links": {
        "id",
        "product_id",
        "integration_id",
        "platform",
        "external_id",
        "variation_id",
        "external_sku",
        "listing_title",
        "stock",
        "price",
        "last_sync_status",
        "last_sync_at",
        "updated_at",
        # M-161 (29/11/2026): who chose the link (M-158), the stock cap (M-159), dead links and
        # the ML listing type. Every row still comes, dead and archived ones too: whoever read
        # `links` before reads it the same; the tabs cut (listings.py).
        "origem",
        "origem_em",
        "auto_anterior_product_id",
        "estoque_virtual_ligado",
        "estoque_virtual",
        "morto_desde",
        "listing_type",
    },
    # M-161: every variation DaVinci read at the stores (listing_variations, M-157), linked or not.
    "variacoes": {
        "id",
        "integration_id",
        "platform",
        "external_id",
        "variation_id",
        "sku_loja",
        "titulo",
        "variacao_nome",
        "estoque_loja",
        "status",
        "status_loja",
        "sumiu_em",
        "variacoes_nao_lidas",
        "asin",
        "visto_em",
    },
    # M-161: keys whose link a person undid (vinculo_desfeito, M-158).
    "desfeitos": {
        "id",
        "integration_id",
        "platform",
        "external_id",
        "variation_id",
        "auto_anterior_product_id",
    },
    # M-161 stage (a): listings read in the last 30 days of accounts with no variation kept yet
    # and no live link on the listing.
    "sem_vinculo_lista": {
        "id",
        "integration_id",
        "platform",
        "external_id",
        "sku",
        "title",
        "stock",
        "status",
        "listing_type",
        "imported_at",
    },
    # M-161: the sales team of each account (store_info.sales_team 101/102/103 → "1"/"2"/"3"), by
    # DaVinci's own rule (alertas_cerca.equipes_das_integracoes). The SQL sends []; LocalReference
    # fills it in the same read-only session; SSHReference leaves it empty.
    "teams": {"id", "team"},
    "integrations": {
        "id",
        "platform",
        "name",
        "status",
        "token_expires_at",
        "last_test_at",
        "last_test_ok",
        "archived_at",
        "vacation_mode",
        "bling_loja_id",
        "credentials_present",
        "updated_at",
    },
    "stores": {
        "id",
        "marketplace",
        "status",
        "integration_id",
        "bling_store_id",
        "name",
        "updated_at",
    },
    # M-759 (11/12/2026): the accounts of Cadastros › Contas (store_info) that have a team there
    # (commercial_team 1/2/3 → "1"/"2"/"3"), the active AND the archived ones. Pedidos takes the
    # team of an order from here when its account's integration gives none (an account with no
    # integration in DaVinci): by the store code (bling_store_id) or, without it, by platform +
    # account name (store_sales_filtros._equipe).
    "contas_equipe": {"id", "platform", "name", "bling_store_id", "team", "archived"},
    # M-809 (13/12/2026): EVERY account of Cadastros › Contas (store_info), active and archived,
    # with its Integração column (integration_id, null when not linked). Estoque › Produto x Anúncio
    # shows the account's name from here (listings._nomes_do_cadastro), not the integration's.
    # M-970 (16/12/2026): with its store code (bling_store_id), and Pedidos shows the name from here
    # too (store_sales_filtros._conta). A copy taken before brings no code: read it with .get.
    # M-1005 (17/12/2026): with the account's own number (codigo_vinculo, a sequence of DaVinci's,
    # never shown nor typed): the order the ERP itself creates finds its account by it when the
    # account has no store code (bling_compat.store_code, read with .get: an older copy lacks it).
    "contas_cadastro": {
        "id",
        "platform",
        "name",
        "integration_id",
        "bling_store_id",
        "codigo_vinculo",
        "archived",
    },
    # The stock lot DaVinci's robot moves each product to. M-293 (02/12/2026): the product's own
    # Prioridade, chosen in DaVinci's Estoque (produto_regras.prioridade_estoque), one row per
    # number without the lot: id = sku = sku_base ("dg053"), priority = "sp"; only the filled ones,
    # never a kit ("+"). Before, one row per Tabela de Preços line ("dg052,dg053"); the keys and
    # stock_priority.map_from_rows stay the same, so sync_rules finds no change.
    "priorities": {"id", "sku", "priority"},
    # Tabela de Preços, per product line: department, certificate, warranty, EAN, photos.
    # certificate_valid_until (M-71, 26/11/2026): the certificate's end date (ISO), of the
    # certificate stored on the line. M-293: `priority` stays in the projection but always comes
    # null (the line's old column no longer counts); the product screen reads `priorities`.
    # M-526 (06/12/2026): every line, with `is_active`. A line that lost all its products is
    # deactivated, never deleted, and keeps its old codes: price_table.index prefers the ACTIVE line
    # that lists a code and uses an inactive one only for a code no active line lists (EAN,
    # warranty, photos and "is a phone" of a product that left the sale). A copy without the key
    # (taken before M-526, still in reference_rows while the ERP is being published) counts as
    # active. `department`: the line's old column or, empty, the root of its Categoria de venda
    # (celular/mala/eletro) — the old column is empty in many lines and in every new one.
    # M-529 (06/12/2026): once DaVinci's EAN load is recorded (`ean_m529` in produto_regras_cargas,
    # scripts/produto_ean_carga_m529.py), `ean` comes null: the product's EAN lives in DaVinci
    # (produto_regras.ean, the product screen reads it live) and the line's no longer counts, not
    # even as the fallback the screen shows while DaVinci has not answered.
    "pricing": {
        "id",
        "sku",
        "name",
        "department",
        "model",
        "ean",
        "warranty_months",
        "priority",
        "photos_url",
        "packaging_url",
        "certificate",
        "certificate_number",
        "certificate_model",
        "certificate_valid_until",
        "is_active",
        "updated_at",
    },
    # Importação › Certificações, column SKU (M-69/M-71, 26/11/2026): one row per SKU without
    # the tag ("dg019"), with its certificate. It is how DaVinci links a certificate to a
    # product; price_table.for_sku looks here first. id = the SKU itself (unique).
    # M-142 (28/11/2026): `certificate_id` (the certification's id) and, for a family unchecked
    # on the product screen (produto_sem_certificado), a row with certificate_id and every
    # certificate field null ("none": no certificate, not even the line's). reference.sql sends
    # both in the same list; a family is never in the two.
    "certificate_skus": {
        "id",
        "sku",
        "certificate_id",
        "certificate",
        "certificate_number",
        "certificate_model",
        "certificate_valid_until",
    },
    # M-529 (06/12/2026): the product's Produto modelo (DaVinci's product screen,
    # produto_regras.produto_modelo_id → its name in Cadastros › Produtos, type "Modelo"), one row
    # per number without the shipping tag: id = sku = sku_base ("b001.12"), model = "M2 Lisa"; only
    # the filled ones. A Mala product shows it when its certificate has no model, in place of the
    # line's Modelo (price_table.for_sku).
    "product_models": {"id", "sku", "model"},
    # Bling's order situations as DaVinci keeps them, with which ones are active.
    "situations": {"id", "name", "active"},
    # M-756 (11/12/2026): Cadastros › Contas › Plataforma, the single list of platforms (code, name,
    # order; `simbolo` = the address of the uploaded image or "", M-783). id = codigo. Read through
    # erp_local/plataformas.py (with the 11 of before as the fallback).
    "plataformas": {"id", "codigo", "nome", "ordem", "simbolo"},
    # M-939 (15/12/2026): Cadastros › Venda › Equipe, the sales teams. id = the team's number as
    # text ("1"), the key of everything in the ERP; `nome` is only shown. Read through
    # erp_local/equipes.py (with the 3 of before as the fallback).
    "equipes": {"id", "nome"},
    # M-957 (15/12/2026): the DaVinci users, to show the NAME of who did it where the ERP keeps the
    # key (the e-mail, or the open_id). Read only through erp_local/quem_fez.py.
    "usuarios": {"id", "open_id", "email", "nome", "ativo"},
}
# Kinds that the reading by area (/api/erp-local/reference/{kind}) does not deliver: e-mails.
SO_DE_DENTRO = {"usuarios"}
ITEM_FIELDS = {"sku", "product_id", "name", "quantity", "unit_price"}
ROOT_FIELDS = {"version", "source", "read_only", "captured_at", "coverage", *FIELDS}
COVERAGE_FIELDS = {
    "products_total",
    "orders_total",
    "orders_eligible",
    "orders_window_days",
    "orders_limit",
    "links_total",
    "links_limit",
    "variacoes_total",
    "variacoes_limit",
}
# Rows per kind a copy may bring (links_limit and variacoes_limit in reference.sql follow it).
KIND_LIMIT = 400000


def validate_reference(data):
    if not isinstance(data, dict) or set(data) != ROOT_FIELDS:
        raise ERPError("invalid_reference", "Formato da referência não reconhecido.")
    if data["version"] != 1 or data["source"] != "davinci_mirror" or data["read_only"] != "on":
        raise ERPError("invalid_reference", "A origem precisa confirmar leitura sem gravação.")
    try:
        stamp = datetime.fromisoformat(data["captured_at"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise ERPError("invalid_reference", "Data de captura inválida.") from None
    coverage = data["coverage"]
    if not isinstance(coverage, dict) or set(coverage) != COVERAGE_FIELDS:
        raise ERPError("invalid_reference", "Abrangência da captura inválida.")
    if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in coverage.values()):
        raise ERPError("invalid_reference", "Contagem da captura inválida.")
    for kind, fields in FIELDS.items():
        rows = data[kind]
        if not isinstance(rows, list) or len(rows) > KIND_LIMIT:
            raise ERPError("invalid_reference", "Volume de referência não suportado.")
        ids = set()
        for row in rows:
            if (
                not isinstance(row, dict)
                or set(row) != fields
                or not isinstance(row.get("id"), str)
            ):
                raise ERPError(
                    "invalid_reference", "A captura contém campos fora da projeção permitida."
                )
            if row["id"] in ids:
                raise ERPError("invalid_reference", "Identidade duplicada na captura.")
            ids.add(row["id"])
            if kind == "orders":
                if not isinstance(row["items"], list) or any(
                    not isinstance(i, dict) or set(i) != ITEM_FIELDS for i in row["items"]
                ):
                    raise ERPError("invalid_reference", "Itens fora da projeção permitida.")
    if len(data["products"]) != coverage["products_total"]:
        raise ERPError("invalid_reference", "A cópia do catálogo está incompleta.")
    if len(data["orders"]) != min(coverage["orders_eligible"], coverage["orders_limit"]):
        raise ERPError("invalid_reference", "A cópia dos pedidos está incompleta.")
    if len(data["links"]) != min(coverage["links_total"], coverage["links_limit"]):
        raise ERPError("invalid_reference", "A cópia dos vínculos está incompleta.")
    if len(data["variacoes"]) != min(coverage["variacoes_total"], coverage["variacoes_limit"]):
        raise ERPError("invalid_reference", "A cópia das variações está incompleta.")
    return data


class SSHReference:
    def __init__(self, host: str):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", host):
            raise ERPError("invalid_source", "Use um alias SSH configurado.")
        self.host = host

    def read(self):
        # Fixed command and curated SQL; neither HTTP callers nor row values become code.
        remote = (
            "docker exec -i -e PGOPTIONS='-c default_transaction_read_only=on "
            "-c statement_timeout=30000 -c lock_timeout=2000' pg18 "
            "psql -X -qAt -U pguser -d davinci -v ON_ERROR_STOP=1"
        )
        try:
            result = subprocess.run(  # noqa: S603 - fixed command and validated SSH alias; no shell.
                [
                    "/usr/bin/ssh",
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "ConnectTimeout=10",
                    self.host,
                    remote,
                ],
                input=Path(__file__).with_name("reference.sql").read_text(),
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError):
            raise ERPError(
                "source_unavailable", "A origem não respondeu; a última cópia foi preservada.", 502
            ) from None
        # 36 MB on 29/11/2026 with no variation yet; each one adds ~0,4 kB (up to 400.000).
        if result.returncode or len(result.stdout) > 256 * 1024 * 1024:
            raise ERPError(
                "source_unavailable",
                "Não foi possível ler a origem; a última cópia foi preservada.",
                502,
            )
        try:
            return validate_reference(json.loads(result.stdout))
        except (json.JSONDecodeError, TypeError):
            raise ERPError(
                "invalid_reference", "A origem retornou uma captura inválida.", 502
            ) from None


def reference_query():
    """The curated SELECT alone, without psql's transaction lines."""
    lines = Path(__file__).with_name("reference.sql").read_text().splitlines()
    keep = [
        line
        for line in lines
        if not line.strip().upper().startswith(("BEGIN", "COMMIT", "ROLLBACK", "SET LOCAL"))
    ]
    return "\n".join(keep).strip().rstrip(";")


async def teams_of(session):
    """The team of each account by DaVinci's own rule, read in the caller's session (the copy's
    read-only transaction): [{id: integration_id, team: "1"|"2"|…}], the number by the register
    (M-939); a code outside it (201, 10001) stays out."""
    from app.services.alertas_cerca import equipes_das_integracoes
    from app.services.equipes import equipes_do_cadastro

    numeros = {e["id"]: e["numero"] for e in await equipes_do_cadastro(session)}
    found = await equipes_das_integracoes(session)
    return sorted(
        (
            {"id": str(iid), "team": str(numeros[code])}
            for iid, code in found.items()
            if code in numeros
        ),
        key=lambda r: r["id"],
    )


async def excluidos_of(session):
    """M-976 (revisão da junção, 16/12/2026): who was DELETED from DaVinci's users, as rows of the
    `usuarios` kind (ativo false), so that erp_local/quem_fez keeps showing the NAME of who did it.
    Read in the caller's session (the copy's read-only transaction), outside reference.sql: with no
    table yet (migration 0678 not run) the copy goes on without them. A row whose id, e-mail or
    open_id is a current user's stays out (the current user wins); the latest deletion comes
    last."""
    from sqlalchemy import exists, func, or_, select, text

    from app.models import User
    from app.models.user import UsuarioExcluido as X

    t = X.__table__
    nome = f'"{t.schema}"."{t.name}"' if t.schema else f'"{t.name}"'
    if await session.scalar(text("SELECT to_regclass(:t)"), {"t": nome}) is None:
        return []
    mesma_pessoa = or_(
        User.id == X.id,
        func.lower(func.btrim(User.email)) == func.lower(func.btrim(X.email)),
        func.lower(User.open_id) == func.lower(X.open_id),
    )
    linhas = await session.execute(
        select(X.id, X.open_id, X.email, X.nome)
        .where(~exists().where(mesma_pessoa))
        .order_by(X.excluido_em, X.id)
    )
    return [
        {
            "id": str(uid),
            "open_id": open_id,
            "email": email or "",
            "nome": (nome or "").strip(),
            "ativo": False,
        }
        for uid, open_id, email, nome in linhas
    ]


def com_excluidos(data, excluidos):
    """The copy with the deleted users at the end of `usuarios` (see `excluidos_of`)."""
    if excluidos and isinstance(data, dict) and isinstance(data.get("usuarios"), list):
        data["usuarios"] = [*data["usuarios"], *excluidos]
    return data


class LocalReference:
    """On the server: the same curated query through DaVinci's database settings, read-only."""

    def read(self):
        import asyncio

        async def run():
            from app.db import SessionLocal, engine

            try:
                async with SessionLocal() as session:
                    connection = await session.connection()
                    await connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                    await connection.exec_driver_sql("SET LOCAL statement_timeout = '25s'")
                    value = (await connection.exec_driver_sql(reference_query())).scalar_one()
                    try:
                        teams = await teams_of(session)
                    except Exception as error:  # noqa: BLE001 - the copy goes on without teams
                        log.warning("equipes das contas não lidas: %s", type(error).__name__)
                        teams = []
                    try:
                        excluidos = await excluidos_of(session)
                    except Exception as error:  # noqa: BLE001 - the copy goes on without them
                        log.warning("usuários excluídos não lidos: %s", type(error).__name__)
                        excluidos = []
                    await session.rollback()
                    return value, teams, excluidos
            finally:
                await engine.dispose()

        try:
            value, teams, excluidos = asyncio.run(run())
        except Exception:
            raise ERPError(
                "source_unavailable",
                "Não foi possível ler a origem; a última cópia foi preservada.",
                502,
            ) from None
        try:
            data = json.loads(value) if isinstance(value, str) else value
            if isinstance(data, dict) and data.get("teams") == []:
                data["teams"] = teams
            return validate_reference(com_excluidos(data, excluidos))
        except (json.JSONDecodeError, TypeError):
            raise ERPError(
                "invalid_reference", "A origem retornou uma captura inválida.", 502
            ) from None


class ReferenceStore:
    def __init__(self, erp: LocalERP, source=None):
        self.erp, self.source = erp, source
        self.lock = threading.Lock()
        with erp.connection() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS reference_meta (
              id INTEGER PRIMARY KEY CHECK(id=1), data TEXT);
            CREATE TABLE IF NOT EXISTS reference_rows (
              kind TEXT, id TEXT, data TEXT NOT NULL, search TEXT NOT NULL, PRIMARY KEY(kind,id));
            CREATE TABLE IF NOT EXISTS reference_attempts (
              id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, ok INTEGER, code TEXT);
            CREATE TABLE IF NOT EXISTS reference_refresh_requests (
              id INTEGER PRIMARY KEY AUTOINCREMENT, requested_at TEXT NOT NULL, actor TEXT,
              done_at TEXT, result TEXT);
            """)

    def replace(self, data):
        data = validate_reference(data)
        digest = hashlib.sha256(dumps(data).encode()).hexdigest()
        metadata = {k: data[k] for k in ["version", "source", "captured_at", "coverage"]}
        metadata.update(
            {
                "digest": digest,
                "counts": {k: len(data[k]) for k in FIELDS},
                "loaded_at": datetime.now(UTC).isoformat(),
                "active_products": sum(p["situacao"] == "A" for p in data["products"]),
                "active_kits": sum(
                    p["situacao"] == "A" and p["formato"] == "E" for p in data["products"]
                ),
            }
        )
        with self.erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM reference_rows")
                for kind in FIELDS:
                    db.executemany(
                        "INSERT INTO reference_rows VALUES (?,?,?,?)",
                        [(kind, r["id"], dumps(r), dumps(r).lower()) for r in data[kind]],
                    )
                db.execute(
                    "INSERT INTO reference_meta VALUES (1,?) "
                    "ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                    (dumps(metadata),),
                )
                db.commit()
            except Exception:
                db.rollback()
                raise
        return metadata

    def request_refresh(self, actor=None):
        """Produtos 2 › Anúncios › Atualizar (M-161 item 6): a request the worker serves on its
        next quick round (service_loop.reference_reread). The screen never reads DaVinci itself.
        While one is pending, asking again returns it instead of queueing another."""
        with self.erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT id,requested_at FROM reference_refresh_requests WHERE done_at IS NULL "
                "ORDER BY id LIMIT 1"
            ).fetchone()
            if row is None:
                at = datetime.now(UTC).isoformat()
                cursor = db.execute(
                    "INSERT INTO reference_refresh_requests(requested_at,actor) VALUES (?,?)",
                    (at, str(actor)[:120] if actor else None),
                )
                row = {"id": cursor.lastrowid, "requested_at": at}
            meta = db.execute("SELECT data FROM reference_meta WHERE id=1").fetchone()
            db.commit()
        return {
            "pedido_id": row["id"],
            "pedido_em": row["requested_at"],
            "captured_at": json.loads(meta[0]).get("captured_at") if meta else None,
        }

    def pending_requests(self):
        with self.erp.connection() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT id,requested_at,actor FROM reference_refresh_requests "
                    "WHERE done_at IS NULL ORDER BY id"
                )
            ]

    def serve_requests(self, upto_id, result):
        """Marks the requests made up to `upto_id` as answered by one read ("ok" or the error)."""
        with self.erp.connection() as db:
            return db.execute(
                "UPDATE reference_refresh_requests SET done_at=?,result=? "
                "WHERE done_at IS NULL AND id<=?",
                (datetime.now(UTC).isoformat(), str(result)[:60], upto_id),
            ).rowcount

    def info(self):
        with self.erp.connection() as db:
            row = db.execute("SELECT data FROM reference_meta WHERE id=1").fetchone()
            last = db.execute(
                "SELECT at,ok,code FROM reference_attempts ORDER BY id DESC LIMIT 1"
            ).fetchone()
            asked = db.execute(
                "SELECT id,requested_at,done_at,result FROM reference_refresh_requests "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return {
            "configured": self.source is not None,
            "external_writes": False,
            "snapshot": json.loads(row[0]) if row else None,
            "last_attempt": dict(last) if last else None,
            "refreshing": self.lock.locked(),
            # The last reading asked from Produtos 2 › Anúncios (M-161), served by the worker.
            "last_request": dict(asked) if asked else None,
        }

    def refresh(self):
        if self.source is None:
            raise ERPError(
                "source_not_configured", "A referência de leitura não foi configurada.", 409
            )
        if not self.lock.acquire(blocking=False):
            raise ERPError("refresh_running", "Já existe uma atualização em andamento.", 409)
        code, ok = None, False
        try:
            result = self.replace(self.source.read())
            ok = True
            return result
        except ERPError as e:
            code = e.code
            raise
        finally:
            try:
                with self.erp.connection() as db:
                    db.execute(
                        "INSERT INTO reference_attempts(at,ok,code) VALUES (?,?,?)",
                        (datetime.now(UTC).isoformat(), int(ok), code),
                    )
            finally:
                self.lock.release()

    def rows(self, kind, query="", offset=0, limit=50):
        if kind not in FIELDS or kind in SO_DE_DENTRO:
            raise ERPError("unknown_reference", "Área de referência desconhecida.", 404)
        query = query[:120].lower().replace("^", "^^").replace("%", "^%").replace("_", "^_")
        with self.erp.connection() as db:
            args = (kind, "%" + query + "%")
            count = db.execute(
                "SELECT count(*) FROM reference_rows WHERE kind=? AND search LIKE ? ESCAPE '^'",
                args,
            ).fetchone()[0]
            rows = db.execute(
                "SELECT data FROM reference_rows WHERE kind=? AND search LIKE ? ESCAPE '^' "
                "ORDER BY id LIMIT ? OFFSET ?",
                (*args, limit, offset),
            )
            return {
                "items": [json.loads(r[0]) for r in rows],
                "total": count,
                "offset": offset,
                "limit": limit,
            }

    def all_rows(self, kind):
        if kind not in FIELDS:
            raise ERPError("unknown_reference", "Área de referência desconhecida.", 404)
        with self.erp.connection() as db:
            return [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT data FROM reference_rows WHERE kind=? ORDER BY id", (kind,)
                )
            ]
