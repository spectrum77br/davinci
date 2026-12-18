"""Separate local entry point; never mounted by app.main."""

import asyncio
import hashlib
import json
import logging
import os
import re
import sqlite3
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.erp_local import access, consulta, quem_fez
from app.erp_local.channels import ChannelFlow
from app.erp_local.core import ERPError, LocalERP
from app.erp_local.parity import parity_status
from app.erp_local.reference import ReferenceStore

ASSETS = Path(__file__).parent / "static"

# 01/12/2026: the screen's own files (36 scripts, 2 style sheets) were sent with "no-store" like
# every reply, so each opening of Pedidos 2 or Produtos 2 inside DaVinci downloaded all of them
# again: 5.2 s measured in production before anything could be drawn (and the opening animation
# played meanwhile). The page now names each file with a short hash of its content
# ("app.js?v=…") and a file asked with its current hash may be kept by the browser for good: a
# changed file gets another name, an unchanged one is not downloaded again, not even after a
# deploy. Logos and icons, asked by the scripts without a hash, are kept for a day. Everything
# else, the data above all, stays "no-store".
ASSET_REFERENCE = re.compile(r'(src|href)="/assets/([^"?#]+)"')
KEPT_A_DAY = {"png", "svg", "ico", "jpg", "jpeg", "webp", "woff2"}
# The only other site these screens may call: the Flex carrier's public tracking (TRACKen).
FLEX_CARRIER = "https://tracken.app.br"
# Inside DaVinci (?embed=1) the page comes without the opening animation and with the frame
# already saying "Carregando…": the animation replayed at every first visit of a screen and, with
# the files kept by the browser, there is no wait left for it to cover.
OPENING = re.compile(
    r'\s*<!-- A abertura do DaVinci.*?-->\s*<div class="abertura".*?</div>(?=\s*</body>)', re.S
)
EMPTY_CONTENT = '<main id="content" aria-label="Conteúdo do ERP"></main>'
WAITING_CONTENT = (
    '<main id="content" aria-label="Conteúdo do ERP"><section class="native-list">'
    '<div class="p2-frame embed-espera">Carregando…</div></section></main>'
)
_asset_versions: dict[str, tuple[int, str]] = {}


def asset_version(name):
    """A short hash of a screen file's content, read again only when the file changes; None for
    what is not a file of the static folder."""
    root = ASSETS.resolve()
    path = (root / name).resolve()
    if root not in path.parents or not path.is_file():
        return None
    changed = path.stat().st_mtime_ns
    kept = _asset_versions.get(name)
    if kept is None or kept[0] != changed:
        kept = (changed, hashlib.sha256(path.read_bytes()).hexdigest()[:16])
        _asset_versions[name] = kept
    return kept[1]


def page_html(prefix="", embed=False):
    """index.html with every file named by its hash; behind the gate (`prefix`) the files come
    through the route the proxy lets in; `embed`: the page as DaVinci frames it."""

    def named(match):
        version = asset_version(match[2])
        return f'{match[1]}="{prefix}/assets/{match[2]}{"?v=" + version if version else ""}"'

    html = ASSET_REFERENCE.sub(named, (ASSETS / "index.html").read_text("utf-8"))
    if prefix:
        html = html.replace('"/assets/', f'"{prefix}/assets/')
        html = html.replace('class="brand" href="/"', f'class="brand" href="{prefix}"')
    if embed:
        html = OPENING.sub("", html)
        html = html.replace("<body>", '<body class="embedded">', 1)
        html = html.replace(EMPTY_CONTENT, WAITING_CONTENT, 1)
    return html


def cache_control(request, response):
    """What the browser may keep: a screen file asked with its current hash (for good) and the
    logos (a day). Nothing else."""
    path = request.url.path
    if request.method in {"GET", "HEAD"} and response.status_code in {200, 304}:
        for start in ("/assets/", "/erp/assets/"):
            if path.startswith(start):
                name = path[len(start) :]
                version = request.query_params.get("v")
                if version and version == asset_version(name):
                    return "private, max-age=31536000, immutable"
                if name.rsplit(".", 1)[-1].lower() in KEPT_A_DAY:
                    return "private, max-age=86400"
    return "no-store"


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_key: str = Field(min_length=1, max_length=120)
    kind: str = Field(min_length=1, max_length=80)
    payload: dict = Field(default_factory=dict)


# The screen's product list carries only what the lists, filters and forms read; the editor asks
# for the whole product (/products/{sku}/full). On the real base this took the state from 7.3 MB
# to about 2 MB (23/11).
# M-228 (02/12/2026): also the Real dimensions (as /full sends them, text: "20.000" = 20 cm), for
# the Produtos 2 list's columns and filters (comprimento, largura, altura, peso).
# M-488 (05/12/2026): tags, brand and stock_min left the product.
LIGHT_DETAILS = (
    "version",
    "status",
    "gtin",
    "unit",
    "length_cm",
    "width_cm",
    "height_cm",
    "gross_weight_kg",
)
LIGHT_ORIGIN = ("sellable", "stock_state")
# M-115 (27/11/2026): the list's Modelo and Número columns show what the editor shows (model,
# certificate_number), and the list asks DaVinci for every product at once with the line id
# (pricing_id, the `linha` of POST /api/produto-regras/lista). Missing key = none, as above.
# M-212 (01/12/2026): also the certificate's name — the list's "Modelo do certificado" falls back
# to this copy (when DaVinci does not answer) only for a product WITH a certificate, the name or
# the number, exactly as the editor does (product-list.js p2CopiaTemCertificado).
LIGHT_PRICE_TABLE = ("department", "pricing_id", "model", "certificate", "certificate_number")


def light_product(product):
    """What lists, filters and forms read, and nothing empty: a missing key means none."""
    out = {
        k: v
        for k, v in product.items()
        if k not in {"details", "tax", "structure", "price_table", "origin", "category"}
    }
    details = product.get("details") or {}
    out["details"] = {k: details[k] for k in LIGHT_DETAILS if details.get(k) not in (None, "", [])}
    origin = product.get("origin")
    if origin:
        out["origin"] = {k: origin.get(k) for k in LIGHT_ORIGIN}
    # M-491 (05/12/2026): no first photo any more: the product has no images in the ERP.
    data = (product.get("tax") or {}).get("data") or {}
    if data.get("ncm"):  # M-489: the item type left the product; only the NCM goes
        out["tax"] = {"data": {"ncm": data["ncm"]}}
    parts = (product.get("structure") or {}).get("components") or []
    if parts and product.get("kind") != "kit":
        out["structure"] = {"components": parts}
    line = product.get("price_table") or {}
    kept = {k: line[k] for k in LIGHT_PRICE_TABLE if line.get(k) not in (None, "")}
    if kept:
        out["price_table"] = kept
    category = product.get("category") or {}
    if category.get("id"):
        out["category"] = {"id": category["id"], "version": category.get("version", 0)}
    out["light"] = True
    return out


def _plain(value):
    """What FastAPI's encoder did for the few non-JSON values: numbers stay numbers."""
    from datetime import date, datetime
    from decimal import Decimal

    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, set | frozenset | tuple):
        return list(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


STATE_MODULES = (
    "upseller_import",
    "bank_statements",
    "bling_compat",
    "bling_coverage",
    "cash_register",
    "categories",
    "compat_shadow",
    "contacts",
    "finance",
    "finance_categories",
    "fiscal",
    "fiscal_invoices",
    "homolog",
    "inbound_invoices",
    "integration_registry",
    "inventory",
    "logistics",
    "multi_company",
    "native_ingest",
    "order_imeis",
    "payment_methods",
    "price_lists",
    "price_table",
    "procurement",
    "production",
    "proposals",
    "returns",
    "sellers",
    "stock_priority",
    "would",
)


def _state_json(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=_plain)


def create_app(database: str | Path, *, reference_source=None, refresh_seconds=300) -> FastAPI:
    from app.erp_local import fiscal_invoices

    erp = LocalERP(database)
    try:
        # M-298: the log GET /api/erp-local/stock-changes reads, made before anything moves.
        from app.erp_local import bling_mirror

        bling_mirror.ensure_changes(erp)
    except sqlite3.Error as error:  # the route answers 503 until the worker makes it
        logging.getLogger("erp.api").warning(
            "mudanças de saldo não preparadas: %s", type(error).__name__
        )
    reference = ReferenceStore(erp, reference_source)
    channels = ChannelFlow(erp)

    async def update_reference():
        while True:
            await asyncio.sleep(refresh_seconds)
            try:
                await asyncio.to_thread(reference.refresh)
            except ERPError:
                pass  # A previous successful snapshot remains available, with the failed attempt.

    def warm():
        """Behind the gate (production), the first page load should not pay for the imports and the
        cold read of the base: done once at start, in the background."""
        import importlib

        try:
            for name in STATE_MODULES:
                importlib.import_module("app.erp_local." + name)
            erp.snapshot()
            from app.erp_local import store_sales_filtros

            # Pedidos 2: the rows of the list are kept after the first build (M-175).
            with erp.connection() as db:
                store_sales_filtros.rows(db)
        except Exception as error:  # noqa: BLE001 - only a head start; the page works without it
            logging.getLogger("erp.api").info(
                "aquecimento da tela não concluído: %s", type(error).__name__
            )

    @asynccontextmanager
    async def lifespan(_app):
        await asyncio.to_thread(channels.recover, only_deferred=True)
        if access.enforced():
            asyncio.get_running_loop().run_in_executor(None, warm)
        task = asyncio.create_task(update_reference()) if reference_source else None
        yield
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(
        title="DaVinci ERP local", docs_url="/api/docs", redoc_url=None, lifespan=lifespan
    )
    app.state.erp = erp
    app.state.reference = reference
    app.state.channels = channels
    extra_hosts = [h for h in os.environ.get("ERP_ALLOWED_HOSTS", "").split(",") if h]
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", *extra_hosts]
    )
    # The state of a real base is several megabytes of JSON: compressed it crosses an SSH tunnel or
    # a slow link about ten times faster.
    app.add_middleware(GZipMiddleware, minimum_size=4096)

    def _access_denied(request):
        """Behind the gate every call is someone's. The command route checks the kind itself."""
        path = request.url.path
        if (
            not access.enforced()
            or not path.startswith("/api/erp-local/")
            or path.startswith("/api/erp-local/bling/v3/")
        ):
            return None
        actor = request.headers.get("x-erp-actor")
        role = request.headers.get("x-erp-role")
        try:
            with erp.connection() as db:
                if request.method in {"GET", "HEAD", "OPTIONS"} or path.endswith("/commands"):
                    if not access.who(db, actor, role):
                        raise ERPError("access_unknown", "Usuário sem acesso ao ERP.", 403)
                else:
                    access.require(
                        db,
                        actor,
                        access.route_area(path),
                        admin_only=path in access.ADMIN_ROUTES,
                        role=role,
                        write=not access.follows(path),
                    )
        except ERPError as error:
            return JSONResponse({"code": error.code, "message": error.message}, status_code=403)
        return None

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.url.netloc:
            return JSONResponse(
                {"code": "foreign_origin", "message": "Use a página local do ERP."}, status_code=403
            )
        denied = _access_denied(request)
        if denied:
            return denied
        if consulta.refuses(request.method, request.url.path):
            with erp.connection() as db:
                reading_only = consulta.active(db)
            if reading_only:
                if request.url.path.startswith("/api/erp-local/bling/v3/"):
                    return bling_compat._error(409, consulta.message(), code="CONSULTA")
                return JSONResponse(
                    {"code": "consulta", "message": consulta.message()}, status_code=409
                )
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            # The compat API authenticates each call with its own token instead.
            compat = request.url.path.startswith("/api/erp-local/bling/v3/")
            if not compat and request.headers.get("x-erp-local") != "1":
                return JSONResponse(
                    {"code": "local_header_required", "message": "Use a página local do ERP."},
                    status_code=403,
                )
            limit = 256_000
            if request.url.path in {
                "/api/erp-local/fiscal/xml",
                "/api/erp-local/inbound/xml",
                "/api/erp-local/finance/statements",
                "/api/erp-local/finance/import",
            }:
                limit = 8 * 1024 * 1024
            elif request.url.path == "/api/erp-local/catalog/images":
                limit = 3_000_000
            elif request.url.path == "/api/erp-local/bling-ocorrencias":
                # Up to 400 orders with their occurrences in one post (bling_occurrences).
                limit = 2 * 1024 * 1024
            elif request.url.path == "/api/erp-local/upseller-import":
                # upseller_import.MAX_BYTES (10 MB) and the form around it. With the general
                # 256 KB the Amazon sheet of Black Friday (28-29/11/2026) was turned away.
                limit = 11 * 1024 * 1024
            elif request.url.path.startswith(
                "/api/erp-local/logistics/"
            ) and request.url.path.endswith("/labels"):
                limit = 2 * 1024 * 1024
            elif request.url.path in {
                "/api/erp-local/store-sales/lista",
                "/api/erp-local/store-sales/excel",
                # M-1063: só o período ({"data_de", "data_ate"}); o mesmo teto das irmãs.
                "/api/erp-local/store-sales/por-hora",
            }:
                # Data > "Dia do envio": the numbers of the orders shipped in the period come in
                # the body (store_sales_filtros.MAX_ENVIADOS, about 1 MB of them). With the
                # general 256 KB a period of some 70 days was turned away. Both only read.
                limit = 2 * 1024 * 1024
            if len(await request.body()) > limit:
                return JSONResponse(
                    {"code": "payload_too_large", "message": "Operação acima do limite local."},
                    status_code=413,
                )
        response = await call_next(request)
        response.headers["Cache-Control"] = cache_control(request, response)
        response.headers["X-Content-Type-Options"] = "nosniff"
        # frame-ancestors 'self': only DaVinci itself, same site behind the same gate, shows these
        # screens inside its own pages ("Produtos 2", "Pedidos 2"; ?embed=1).
        # connect-src: besides this site, only the Flex carrier's public tracking (Produtos 2 › Flex ›
        # Pedidos Flex): it answers browsers in Brazil and refuses the server, so the page asks it.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            f"connect-src 'self' {FLEX_CARRIER}; img-src 'self' data:; "
            "frame-ancestors 'self'; form-action 'self'"
        )
        return response

    @app.exception_handler(ERPError)
    async def domain_error(_request: Request, exc: ERPError):
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status)

    @app.get("/api/erp-local/state")
    def snapshot(request: Request):
        from app.erp_local import (
            bank_statements,
            bling_coverage,
            cash_register,
            categories,
            compat_shadow,
            contacts,
            finance,
            finance_categories,
            fiscal,
            fiscal_invoices,
            homolog,
            inbound_invoices,
            integration_registry,
            inventory,
            logistics,
            multi_company,
            native_ingest,
            order_imeis,
            payment_methods,
            plataformas,
            price_lists,
            price_table,
            procurement,
            production,
            proposals,
            returns,
            sellers,
            stock_priority,
            upseller_import,
            would,
        )

        with erp.connection() as db:
            db.execute("BEGIN")
            operations = {
                "cash_register": cash_register.snapshot(erp, db),
                "contacts": contacts.snapshot(db),
                "categories": categories.snapshot(db),
                "price_lists": price_lists.snapshot(db),
                "payment_methods": payment_methods.snapshot(db),
                "inventory": inventory.snapshot(erp, db),
                "production": production.snapshot(db),
                "proposals": proposals.snapshot(db),
                "returns": returns.snapshot(erp, db),
                "sellers": sellers.snapshot(db),
                "finance": finance.snapshot(db),
                "finance_categories": finance_categories.snapshot(db),
                "homolog": homolog.info(db),
                "consulta": consulta.state(db),
                "bling_coverage": bling_coverage.latest(db),
                "compat_shadow": compat_shadow.latest(db),
                "cost_changes": price_table.cost_changes(db, limit=200),
                "price_table_gaps": price_table.gaps(db),
                "order_imeis": order_imeis.snapshot(db),
                "finance_lots": finance.lots(db),
                "finance_management": finance.management(db),
                "would": would.listing(db) if would.active() else [],
                "procurement": procurement.snapshot(erp, db),
                "fiscal": fiscal.snapshot(db, getattr(app.state, "fiscal_readiness", None)),
                "invoicing": fiscal_invoices.snapshot(db),
                "logistics": logistics.snapshot(db),
                "integration_registry": integration_registry.snapshot(db),
                "ingest": native_ingest.snapshot(db),
                "upseller_imports": upseller_import.latest(db),
                "stock_priority": stock_priority.snapshot(db),
                "access": access.snapshot(db),
                "inbound": inbound_invoices.snapshot(db),
                "multi_company": multi_company.snapshot(db),
                "situations": bling_compat.situations_snapshot(db),
                "statements": bank_statements.snapshot(db),
                # Prévia 144 (M-758, M-773, M-774, M-775, M-781; 11/12/2026): o cadastro Plataforma
                # (Cadastros › Contas › Plataforma, M-756) que o ERP recebe na cópia de leitura:
                # [{codigo, nome, ordem, simbolo}] na ordem do cadastro (sem leitura, as 11 de
                # reserva). As telas do ERP mostram o Nome por aqui (chrome.js, nomePlataforma); o
                # código continua a chave de tudo. Fora de STATE_AREAS: todo mundo que abre o ERP
                # recebe (só nomes).
                "plataformas_cadastro": plataformas.plataformas_do_cadastro(db),
            }
        base = erp.snapshot()
        base["products"] = [light_product(p) for p in base["products"]]
        payload = {
            **base,
            **operations,
            "reference": reference.info(),
            # Eventos e contas is hidden in consulta, and its snapshot searched the whole events
            # table (1,2 s of the 2,3 s of this route on 23/11).
            "channels": None if operations["consulta"]["active"] else channels.snapshot(),
            "parity": parity_status(),
        }
        if access.enforced():
            with erp.connection() as db:
                person = access.who(
                    db, request.headers.get("x-erp-actor"), request.headers.get("x-erp-role")
                )
                payload["access"] = access.snapshot(db)
            payload = {**access.filter_state(payload, person), "me": person}
        # Several megabytes on the real base: serialized straight, without FastAPI's per-value
        # conversion, which alone took most of the page load.
        return Response(_state_json(payload), media_type="application/json")

    def _numero(db, sku):
        """O produto do código que a tela mandou: com a base sem o armazém no código, dg019.sp é
        o produto dg019 (armazem.numero). 404 se não existe."""
        from app.erp_local import armazem

        numero = armazem.numero(db, sku)[0]
        erp.product(db, numero)
        return numero

    @app.get("/api/erp-local/products/{sku}/full")
    def product_full(sku: str, request: Request):
        """One product with everything the editor shows (details, tax, structure, Tabela de
        Preços, origin), asked when the product is opened. M-491: no images."""
        found = erp.snapshot(skus=[sku])["products"]
        if not found:
            raise ERPError("product_not_found", "Produto não encontrado.", 404)
        payload = {"products": found}
        if access.enforced():
            with erp.connection() as db:
                person = access.who(
                    db, request.headers.get("x-erp-actor"), request.headers.get("x-erp-role")
                )
            payload = access.filter_state(payload, person)
        products = payload.get("products") or []
        if not products:
            raise ERPError("product_hidden", "Sem acesso a produtos.", 403)
        return Response(_state_json(products[0]), media_type="application/json")

    @app.get("/api/erp-local/native-orders")
    def native_orders_of(channel: str = Query(max_length=40), store: str = Query(max_length=120)):
        """One store's direct reads and orders, asked when the store is opened on the screen."""
        from app.erp_local import native_orders

        with erp.connection() as db:
            db.execute("BEGIN")
            return Response(
                _state_json(native_orders.snapshot(db, channel=channel, store=store)),
                media_type="application/json",
            )

    @app.post("/api/erp-local/channels/events")
    def receive_event(body: dict):
        # This is local simulation, NOT a public authenticated provider webhook.
        return channels.receive(body, source="simulation")

    @app.get("/api/erp-local/orders/{identifier}/stock-allocation")
    def stock_allocation_options(identifier: str):
        from app.erp_local.stock_allocation import options

        with erp.connection() as db:
            db.execute("BEGIN")
            return options(erp, db, identifier)

    @app.get("/api/erp-local/products/{sku}/suppliers/history")
    def product_supplier_history(sku: str):
        from app.erp_local.product_suppliers import history

        with erp.connection() as db:
            db.execute("BEGIN")
            return {"sku": sku, "history": history(db, _numero(db, sku))}

    @app.get("/api/erp-local/fiscal/invoices/{identifier}/danfe")
    def invoice_danfe(identifier: str):
        """The note as printed. A prepared note is drawn too, marked "SEM VALOR FISCAL"."""
        from app.erp_local.danfe_draw import DanfeInvalida, gerar_pdf

        with erp.connection() as db:
            row = db.execute(
                "SELECT xml,signed_xml,authorized_xml,number FROM fiscal_invoices WHERE id=?",
                (identifier,),
            ).fetchone()
        if not row:
            raise ERPError("fiscal_invoice", "Nota não encontrada.", 404)
        content = row["authorized_xml"] or row["signed_xml"] or row["xml"]
        try:
            pdf = gerar_pdf(content.encode() if isinstance(content, str) else bytes(content))
        except DanfeInvalida as error:
            raise ERPError(
                "fiscal_danfe", "Não foi possível desenhar a DANFE desta nota.", 409
            ) from error
        return Response(
            pdf,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="DANFE-{row["number"]}.pdf"'},
        )

    @app.get("/api/erp-local/fiscal/invoices/{identifier}/xml")
    def invoice_xml(identifier: str):
        with erp.connection() as db:
            row = db.execute(
                "SELECT xml,signed_xml,authorized_xml,access_key FROM fiscal_invoices WHERE id=?",
                (identifier,),
            ).fetchone()
        if not row:
            raise ERPError("fiscal_invoice", "Nota não encontrada.", 404)
        return Response(
            row["authorized_xml"] or row["signed_xml"] or row["xml"],
            media_type="application/xml",
            headers={"Content-Disposition": f'attachment; filename="NFe{row["access_key"]}.xml"'},
        )

    def fiscal_context(uf, cnpj=None):
        """The certificate lives only where these variables exist: never on a workstation."""
        import os
        from pathlib import Path as FilePath

        from app.erp_local.nfe_sefaz import Sefaz

        folder = os.environ.get("ERP_NFE_CERT_DIR")
        if folder and cnpj:
            # One certificate per issuing company: <cnpj>.pfx, <cnpj>.pass and, if used, <cnpj>.pem.
            base = FilePath(folder)
            pfx, password = base / f"{cnpj}.pfx", base / f"{cnpj}.pass"
            if not (pfx.exists() and password.exists()):
                raise ERPError(
                    "fiscal_certificate_missing", "Empresa sem certificado no servidor.", 409
                )
            client = base / f"{cnpj}.pem"
            sefaz = Sefaz(
                uf,
                cert=str(client) if client.exists() else None,
                verify=os.environ.get("ERP_NFE_CA_BUNDLE", True),
            )
            return sefaz, pfx.read_bytes(), password.read_bytes().strip()
        certificate = os.environ.get("ERP_NFE_CERT_PATH")
        secret = os.environ.get("ERP_NFE_CERT_PASSWORD_FILE")
        if not certificate or not secret:
            raise ERPError(
                "fiscal_certificate_missing",
                "O certificado fica no servidor. A transmissão só roda onde ele está configurado.",
                409,
            )
        sefaz = Sefaz(
            uf,
            cert=os.environ.get("ERP_NFE_CLIENT_PEM"),
            verify=os.environ.get("ERP_NFE_CA_BUNDLE", True),
        )
        return sefaz, FilePath(certificate).read_bytes(), FilePath(secret).read_bytes().strip()

    def invoice_place(identifier):
        import json

        with erp.connection() as db:
            row = db.execute(
                "SELECT c.data FROM fiscal_invoices i JOIN fiscal_companies c ON c.id=i.company_id "
                "WHERE i.id=?",
                (identifier,),
            ).fetchone()
        if not row:
            raise ERPError("fiscal_invoice", "Nota não encontrada.", 404)
        data = json.loads(row[0])
        return data["address"]["uf"], data["cnpj"]

    @app.post("/api/erp-local/homolog/{kind}-sync")
    def homolog_sync(kind: str):
        from app.erp_local import would

        if not would.active():
            raise ERPError("homolog_only", "Só existe na homologação.", 409)
        if kind == "stock":
            return would.stock_sync(erp)
        if kind == "price":
            return would.price_sync(erp)
        raise ERPError("homolog_kind", "Ação desconhecida.", 404)

    @app.post("/api/erp-local/homolog/store-data")
    def homolog_store_data(body: dict = Body(...)):
        from app.erp_local import would

        if not would.active():
            raise ERPError("homolog_only", "Só existe na homologação.", 409)
        return would.store_data(erp, body.get("ids"))

    @app.get("/api/erp-local/homolog/plans/{kind}.csv")
    def homolog_plan(kind: str):
        from app.erp_local import would

        if kind not in {"stock", "price"}:
            raise ERPError("homolog_kind", "Ação desconhecida.", 404)
        with erp.connection() as db:
            content = would.plan_csv(db, kind)
        return Response(
            "\ufeff" + content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="o-que-faria-{kind}.csv"'},
        )

    @app.post("/api/erp-local/fiscal/invoices/{identifier}/transmit")
    def invoice_transmit(identifier: str):
        from app.erp_local import would

        if would.active():
            # Homologation: says what would be signed and sent, and keeps it for the day.
            return would.transmit(erp, identifier)
        return fiscal_invoices.transmit(
            erp, identifier, *fiscal_context(*invoice_place(identifier))
        )

    @app.post("/api/erp-local/fiscal/invoices/{identifier}/cancel")
    def invoice_cancel(identifier: str, body: dict = Body(...)):
        return fiscal_invoices.cancel(
            erp, identifier, body.get("reason"), *fiscal_context(*invoice_place(identifier))
        )

    @app.post("/api/erp-local/fiscal/invoices/{identifier}/correction")
    def invoice_correction(identifier: str, body: dict = Body(...)):
        return fiscal_invoices.correct(
            erp, identifier, body.get("text"), *fiscal_context(*invoice_place(identifier))
        )

    @app.post("/api/erp-local/fiscal/companies/{company_id}/void-numbers")
    def invoice_void(company_id: str, body: dict = Body(...)):
        import json

        with erp.connection() as db:
            row = db.execute(
                "SELECT data FROM fiscal_companies WHERE id=?", (company_id,)
            ).fetchone()
        if not row:
            raise ERPError("fiscal_company", "Empresa emissora não encontrada.", 404)
        return fiscal_invoices.void_numbers(
            erp,
            company_id,
            body.get("first"),
            body.get("last"),
            body.get("reason"),
            *fiscal_context(json.loads(row[0])["address"]["uf"], json.loads(row[0])["cnpj"]),
        )

    @app.get("/api/erp-local/catalog/usage")
    def catalog_usage(
        tag: list[str] = Query(default=[]), kits: bool = False, excluidos: bool = False
    ):
        """Products per category name and per SKU ending, for DaVinci's Cadastros › Produtos
        (M-29): it refuses to drop a category that products still use. M-208/M-210: `kits=1` also
        lists every kit with its line id and category (the Composição it shows by its code is in
        use). M-551: `excluidos=1` also counts the products in Excluídos ("com_excluidos"). Read
        only."""
        from app.erp_local import categories

        tags = [t.strip()[:60] for t in tag[:20] if t.strip()]
        with erp.connection() as db:
            db.execute("BEGIN")
            return categories.usage(db, tags, kits=kits, excluidos=excluidos)

    @app.get("/api/erp-local/catalog/categories")
    def catalog_categories():
        """07/12/2026 (M-596): the ERP's categories (id, name, parent, status and whether it and
        every category above it are active), for DaVinci's Devolução › Criar novo: the z is only
        created with a Categoria this ERP has and takes (`category.assign` refuses an inactive
        one). Read only, in Cadastros like catalog/usage."""
        from app.erp_local import categories

        keys = ("id", "name", "parent_id", "status", "effective_active")
        with erp.connection() as db:
            db.execute("BEGIN")
            return {"categories": [{k: c[k] for k in keys} for c in categories.snapshot(db)]}

    @app.get("/api/erp-local/catalog/tipos")
    def catalog_tipos():
        """M-518 (revisão, 06/12/2026): Simples ou kit de cada código sem "+", para o DaVinci
        recusar Compras no kit que só existe aqui (produtos_numeros_m518.tipos). Só lê."""
        from app.erp_local import produtos_numeros_m518

        with erp.connection() as db:
            db.execute("BEGIN")
            return {"produtos": produtos_numeros_m518.tipos(db)}

    @app.get("/api/erp-local/inventory/values")
    def inventory_values(request: Request, ate: str | None = Query(None, max_length=10)):
        """M-1062 (17/12/2026): o valor do Estoque de cada número no fim do dia `ate` (AAAA-MM-DD;
        sem ele ou de hoje em diante, o de agora), para a Valuation do DaVinci (Dashboard e Resumo).
        {"valores": {número: valor ou null}}; null = custo desconhecido. Só lê
        (estoque_valores). Atrás do portão, só para administradores, quem tem a área Compras e o
        próprio DaVinci (estoque_valores.pode_ler): é o custo médio que o /state esconde dos
        outros."""
        from datetime import date

        from app.erp_local import estoque_valores

        if access.enforced():
            with erp.connection() as db:
                if not estoque_valores.pode_ler(
                    db, request.headers.get("x-erp-actor"), request.headers.get("x-erp-role")
                ):
                    raise ERPError(
                        "access_denied", "Seu perfil não permite ver o valor do estoque.", 403
                    )
        dia = None
        if ate:
            try:
                dia = date.fromisoformat(ate)
            except ValueError:
                raise ERPError("data_invalida", "Data no formato AAAA-MM-DD.", 422) from None
        with erp.connection() as db:
            db.execute("BEGIN")
            return {"valores": estoque_valores.valores(db, dia)}

    @app.get("/api/erp-local/products/{sku}/links")
    def product_links(sku: str):
        from app.erp_local import price_table

        with erp.connection() as db:
            db.execute("BEGIN")
            _numero(db, sku)
            return {"sku": sku, "rows": price_table.listings(db, sku)}

    @app.post("/api/erp-local/listings/refresh")
    def listings_refresh():
        """Atualizar: read DaVinci's listings and products now, where the server can."""
        if os.environ.get("ERP_READ_TRANSPORT") != "local":
            raise ERPError(
                "listings_refresh",
                "Aqui os anúncios chegam sozinhos da base do DaVinci (de hora em hora; na "
                "homologação, a cada 10 minutos).",
                409,
            )
        from app.erp_local.reference import LocalReference

        return ReferenceStore(erp, LocalReference()).refresh()

    @app.get("/api/erp-local/cost-changes.csv")
    def cost_changes_csv():
        from app.erp_local import price_table

        with erp.connection() as db:
            body = price_table.cost_changes_csv(db)
        return Response(
            body.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="mudancas-de-custo.csv"'},
        )

    @app.get("/api/erp-local/products/{sku}/details/history")
    def product_details_history(sku: str):
        from app.erp_local.product_details import history

        with erp.connection() as db:
            db.execute("BEGIN")
            return {"sku": sku, "history": history(db, _numero(db, sku))}

    @app.get("/api/erp-local/products/{sku}/formato-composto")
    def product_to_kit_plan(sku: str):
        """M-508 (05/12/2026): Produtos 2, ficha do produto, ao escolher Composto no Formato: as
        peças lidas do código e a versão da estrutura, ou a frase da recusa (saldo, reserva, peça
        de outro kit, peça que não existe). Só lê; quem grava é o comando product.to_kit, só do
        administrador (access.ADMIN_COMMANDS)."""
        from app.erp_local.product_actions import to_kit_plan

        return to_kit_plan(erp, sku)

    @app.post("/api/erp-local/products/descricoes-curtas")
    def product_short_descriptions(body: dict | None = Body(None)):
        """Produtos 2 › Excel (M-487): the Descrição curta of the rows, in one read when the
        sheet is built (never in the page's state). Only reads (consulta.READ_POSTS)."""
        from app.erp_local.product_details import short_descriptions

        with erp.connection() as db:
            return short_descriptions(db, body)

    @app.post("/api/erp-local/produtos/recusas")
    def product_refusals(body: dict | None = Body(None)):
        """07/12/2026 (M-624): {skus} → {recusas: [{sku, nome, motivo}]}: os códigos (com a tag)
        que a exclusão recusaria, por estoque ou por quantidade em lote aberto da Compras, com a
        mesma função do product.delete (lotes_abertos.recusas). Só lê (consulta.READ_POSTS), com a
        permissão de excluir produto (Cadastros, access.ROUTE_AREAS; quem só acompanha, não).
        Código fora do cadastro não dá erro. Sem a cópia dos lotes em dia: o aviso, para tudo."""
        from app.erp_local import lotes_abertos

        return lotes_abertos.rota(erp, body)

    @app.get("/api/erp-local/products/{sku}/tax/history")
    def product_tax_history(sku: str):
        from app.erp_local.product_tax import history

        with erp.connection() as db:
            db.execute("BEGIN")
            return {"sku": sku, "history": history(db, _numero(db, sku))}

    @app.post("/api/erp-local/catalog/images")
    async def upload_catalog_image(
        request: Request, name: str = Query(min_length=1, max_length=120)
    ):
        from app.erp_local.product_images import upload

        return upload(erp, await request.body(), name)

    def _actor(request):
        """Behind the gate, the proxy says who is acting; a direct request cannot claim that."""
        forwarded = request.headers.get("x-erp-actor")
        return forwarded if forwarded and access.enforced() else None

    @app.post("/api/erp-local/catalog/bulk-category")
    def bulk_category(request: Request, body: dict = Body(...)):
        """Produtos 2 › Configuração: one category for the selected products (M-45). Accepted
        with consulta on (consulta.CONSULTA_WRITES); the category stays in the ERP."""
        from app.erp_local import categories

        return categories.bulk_assign(erp, body, _actor(request))

    @app.post("/api/erp-local/catalog/bulk-price")
    def bulk_price(request: Request, body: dict = Body(...)):
        """Produtos 2 › Configuração: the ERP's own price of the selected products (M-47).
        Accepted with consulta on; sent to no store and no listing. M-490 (05/12/2026): the own
        price left the product: accepted and ignored, nothing changes (product_actions)."""
        from app.erp_local import product_actions

        return product_actions.bulk_price(erp, body, _actor(request))

    # Estoque sem a ponte do Bling (estoque_proprio, 03/12/2026): the twins of DaVinci's routes the
    # Estoque screen used to call (Entrada, Saída, Transferir, Trocar a tag, Copiar produto). Same
    # answers, written here only. The Idempotency-Key of the window is the operation's key: the
    # same send repeated gets the first answer. Administrators only (access.ADMIN_ROUTES); with
    # the bridge on and consulta active they are refused like any other change.
    def _own(request, kind, payload):
        from uuid import uuid4

        sent = (request.headers.get("idempotency-key") or "").strip()[:120]
        key = f"estoque:{sent or uuid4()}"
        actor = _actor(request)
        if actor:
            return erp.command(key, kind, payload, actor=actor)
        return erp.command(key, kind, payload)

    def _own_manual(request, body, kind):
        if not isinstance(body, dict):
            raise ERPError("estoque_campos", "Informe produto e quantidade.", 422)
        payload = {
            "sku": body.get("sku"),
            "type": kind,
            "quantity": body.get("quantidade"),
            "note": body.get("observacao"),
        }
        return _own(request, "stock.own.post", payload)

    @app.post("/api/erp-local/estoque/entradas")
    def own_entry(request: Request, body: dict = Body(...)):
        return _own_manual(request, body, "E")

    @app.post("/api/erp-local/estoque/saidas")
    def own_exit(request: Request, body: dict = Body(...)):
        return _own_manual(request, body, "S")

    # M-739 (10/12/2026): só leitura — as Entradas com a observação do lote da Compras
    # ("Lote AG001"), para o Fechar lote do DaVinci não lançar de novo o que já entrou à mão.
    @app.get("/api/erp-local/estoque/entradas")
    def own_entries_noted(observacao: str = Query(..., max_length=200)):
        from app.erp_local import estoque_proprio

        return estoque_proprio.entries_noted(erp, observacao)

    # M-739: só leitura — se a Entrada de cada código (produto + armazém) entra e com que código.
    @app.post("/api/erp-local/estoque/entradas/conferir")
    def own_entries_check(body: dict = Body(...)):
        from app.erp_local import estoque_proprio

        return estoque_proprio.entries_check(erp, body)

    # 07/12/2026: the stores' balance from the ERP. Read only, asked every minute by DaVinci's
    # worker (services/saldo_lojas_erp.py): the key and, while it is on with both engines on (the
    # reservation and the physical exit by the orders), the available of every code. With the
    # key off the balances come empty and DaVinci keeps Bling's number.
    @app.get("/api/erp-local/estoque/saldo-lojas")
    def stores_balance():
        from app.erp_local import saldo_lojas

        return saldo_lojas.leitura(erp)

    @app.get("/api/erp-local/estoque/disponivel")
    def own_available(sku: str = Query(..., max_length=120)):
        from app.erp_local import estoque_proprio

        return estoque_proprio.available(erp, sku)

    # M-540 (06/12/2026): the day's report of the reservation by the orders, built here by the
    # worker's round after 10:50 UTC (reserva_pedidos.relatorio_do_dia). Read only: DaVinci's
    # worker asks for it at 08:15 BRT and warns the administrators. 404 still says the key's
    # state, so DaVinci tells "not out yet" (key on) from "off" and from an ERP without this route
    # (FastAPI's own 404, without "chave").
    # 10/12/2026 (Marco): the item comes without the armazém in its code and the reservation
    # chooses where it leaves from. Read only: DaVinci's worker asks every minute for what changed
    # and keeps the armazém beside the order's item (bling_orders.item_armazem), where the
    # separation, the label and the fence by team read it.
    @app.get("/api/erp-local/estoque/reserva-pedidos/saidas")
    def reserva_pedidos_saidas(depois: str = Query("", max_length=40)):
        from app.erp_local import reserva_pedidos

        with erp.connection() as db:
            db.execute("BEGIN")
            return reserva_pedidos.saidas_para_o_davinci(db, depois.strip())

    # M-708 (10/12/2026): the NF lock (key Ligado) checks each order of its round by what the
    # reservation by the orders holds for it (reserva_conferencia). Read only.
    @app.get("/api/erp-local/estoque/reserva-pedidos/conferencia")
    def reserva_pedidos_conferencia(bling_ids: str = Query("", max_length=20000)):
        from app.erp_local import reserva_conferencia

        partes = [p.strip() for p in bling_ids.split(",") if p.strip()]
        if not all(p.isdigit() for p in partes) or len(partes) > reserva_conferencia.LIMITE:
            raise ERPError(
                "reserva_conferencia",
                f"bling_ids: números separados por vírgula, até {reserva_conferencia.LIMITE}.",
                422,
            )
        with erp.connection() as db:
            db.execute("BEGIN")
            return reserva_conferencia.conferencia(db, [int(p) for p in partes])

    @app.get("/api/erp-local/estoque/reserva-pedidos/relatorio")
    def reserva_pedidos_report(dia: str = Query("", max_length=10)):
        from datetime import UTC, date, datetime

        from app.erp_local import reserva_pedidos

        try:
            day = date.fromisoformat(dia).isoformat() if dia else datetime.now(UTC).date()
        except ValueError:
            raise ERPError("reserva_dia", "Informe o dia como AAAA-MM-DD.", 422) from None
        day = str(day)
        with erp.connection() as db:
            db.execute("BEGIN")
            chave, dados = reserva_pedidos.relatorio_guardado(db, day)
        if dados is None:
            return JSONResponse(
                {
                    "chave": chave,
                    "dia": day,
                    "code": "reserva_sem_relatorio",
                    "message": "O resumo da reserva pelos pedidos deste dia não foi feito.",
                },
                status_code=404,
            )
        return {"chave": chave, "dia": day, "relatorio": dados}

    @app.post("/api/erp-local/estoque/transferencias/conferir")
    def own_transfer_check(body: dict = Body(...)):
        from app.erp_local import estoque_proprio

        return estoque_proprio.transfer_check(erp, body)

    @app.post("/api/erp-local/estoque/transferencias")
    def own_transfer(request: Request, body: dict = Body(...)):
        payload = {
            "linhas": body.get("linhas"),
            "observacao": body.get("observacao"),
            "tags": body.get("tags"),
        }
        return _own(request, "stock.own.transfer", payload)

    # Regra sem tag de armazém (10/12/2026): Trocar a tag em massa desligada. As duas rotas
    # respondem 410 sem ler o corpo e sem gravar (estoque_proprio.OFF); o acesso (só
    # administrador) e a consulta continuam valendo antes, no middleware.
    def _own_off(kind):
        from app.erp_local import estoque_proprio

        return JSONResponse({"detail": estoque_proprio.OFF[kind]}, status_code=410)

    @app.post("/api/erp-local/estoque/trocar-tag/previa")
    def own_retag_preview():
        return _own_off("product.retag")

    @app.post("/api/erp-local/estoque/trocar-tag")
    def own_retag():
        return _own_off("product.retag")

    # M-741 (10/12/2026): o Copiar produto saiu; as duas rotas ficam só com o 410.
    @app.post("/api/erp-local/estoque/copiar/previa")
    @app.post("/api/erp-local/estoque/copiar")
    def own_copy_gone():
        from app.erp_local import estoque_proprio

        return estoque_proprio.copy_gone()

    # M-741: Incluir › Novo produto. Quem chama é a rota do DaVinci (POST /api/produtos-incluir),
    # que confere os obrigatórios, grava o que mora lá e manda os kits do celular; aqui o produto
    # e os kits nascem numa gravação só, sem armazém (produto_novo.py).
    @app.post("/api/erp-local/estoque/incluir/previa")
    def own_include_preview(body: dict = Body(...)):
        from app.erp_local import produto_novo

        return produto_novo.previa(erp, body)

    @app.post("/api/erp-local/estoque/incluir")
    def own_include(request: Request, body: dict = Body(...)):
        from app.erp_local import produto_novo

        payload = {k: body[k] for k in produto_novo.CAMPOS if k in body}
        return _own(request, "product.include", payload)

    # The search of Anúncios and of the Vincular menu takes a whole listing name pasted from the
    # "Nome do anúncio" column (the longest in DaVinci has 189 letters); the boxes stop at the same.
    search_max = 300
    # Each list of the filters by code (M-269); the two at the cap stay well under the address
    # limit of the server in front.
    codes_max = 4000
    # M-359: the tags of Cadastros › Tag de envio, comma between them (".ci,.pi,.ra,.sa,.sp…").
    tags_max = 2000

    @app.get("/api/erp-local/anuncios")
    def anuncios_list(
        q: str = Query("", max_length=search_max),
        plataforma: str = Query("", max_length=200),
        conta: str = Query("", max_length=4000),
        # The teams come from the registry now (M-939): any number of them.
        equipe: str = Query("", max_length=400),
        # The four values together have 44 letters; the screen sends them (30/11).
        # M-812: five values (79 letters with every box checked); room for the old keys.
        situacao: str = Query("", max_length=200),
        estoque_anuncio: str = Query("", max_length=40),
        virtual: str = Query("", max_length=20),
        estoque_produto: str = Query("", max_length=40),
        # Código do anúncio / Código do produto (M-269): "so" or "menos" (listings refuses any
        # other with 422) and the codes, one per line, "__branco__" for "(em branco)".
        codigo_anuncio_modo: str = Query("", max_length=10),
        codigo_anuncio: str = Query("", max_length=codes_max),
        codigo_produto_modo: str = Query("", max_length=10),
        codigo_produto: str = Query("", max_length=codes_max),
        offset: int = Query(0, ge=0),
        limit: int = Query(100, ge=1),
        todas: int = Query(0, ge=0, le=1),
        # M-359: Código do produto and Estoque produto by número (the code without the tag),
        # with the tags the screen read from DaVinci; without them, the answer of before.
        por_numero: int = Query(0, ge=0, le=1),
        tags_envio: str = Query("", max_length=tags_max),
        # M-709: the filters of Estoque Flex and Flex (the checked ones) and the order by them.
        flex: str = Query("", max_length=40),
        estoque_flex: str = Query("", max_length=40),
        ordem: str = Query("", max_length=20),
        # M-709: Estoque produto (column and filter) as the Estoque de venda; without it, the
        # count of the screen of today (M-359 with por_numero).
        estoque_de_venda: int = Query(0, ge=0, le=1),
    ):
        """Produtos 2 › Anúncios (M-161/M-162): one row per listing variation, linked or not,
        from DaVinci's copy. Read only; `todas=1` brings every filtered row (Excel). M-709: each
        row with the Flex of its account and, with `estoque_de_venda=1`, its Estoque de venda as
        Estoque produto; nothing is sent to a store."""
        from app.erp_local import listings

        # Built here (not by FastAPI's encoder): with todas=1 it is every row of the tab.
        return JSONResponse(
            listings.anuncios(
                erp,
                q=q,
                plataforma=plataforma,
                conta=conta,
                equipe=equipe,
                situacao=situacao,
                estoque_anuncio=estoque_anuncio,
                virtual=virtual,
                estoque_produto=estoque_produto,
                codigo_anuncio_modo=codigo_anuncio_modo,
                codigo_anuncio=codigo_anuncio,
                codigo_produto_modo=codigo_produto_modo,
                codigo_produto=codigo_produto,
                offset=offset,
                limit=limit,
                todas=bool(todas),
                por_numero=bool(por_numero),
                tags_envio=tags_envio,
                flex=flex,
                estoque_flex=estoque_flex,
                ordem=ordem,
                estoque_de_venda=bool(estoque_de_venda),
            )
        )

    @app.get("/api/erp-local/anuncios/venda")
    def anuncios_venda(
        produto_sku: str = Query("", max_length=300),
        integration_id: str = Query("", max_length=100),
    ):
        """M-709: Estoque produto, Estoque Flex and Flex of a row the screen has just linked to
        `produto_sku` in the account `integration_id` (the copy brings the link later). Read only;
        the permission is the one of GET /anuncios."""
        from app.erp_local import listings

        return listings.venda_da_linha(erp, produto_sku=produto_sku, integration_id=integration_id)

    @app.get("/api/erp-local/anuncios/produtos")
    def anuncios_produtos(
        q: str | None = Query(None, max_length=search_max),
        chave_id: str = Query("", max_length=1000),
        exato: int = Query(0, ge=0, le=1),
        todos: int = Query(0, ge=0, le=1),
    ):
        """The products the "Vincular" menu offers (M-163), with the suggestion when only the
        punctuation of the SKU differs. `exato=1` (M-269): only the product whose code is `q`,
        or `motivo`. The link itself is DaVinci's route.
        M-982 (16/12/2026): `todos=1`, every product that matches, not only the first 50: DaVinci's
        API asks so for whoever sees only some cost centers and cuts to 50 after its own fence
        (cut first, a person of Mala got the 50 first of Celular and an empty menu). The screen
        never sends it: without it, the answer of before."""
        from app.erp_local import listings

        return listings.produtos_para_vincular(
            erp, q=q, chave_id=chave_id, exato=bool(exato), limit=None if todos else 50
        )

    @app.get("/api/erp-local/anuncios/codigos")
    def anuncios_codigos(
        coluna: str = Query("", max_length=20),
        q: str = Query("", max_length=search_max),
        limite: int = Query(50, ge=1, le=50),
        por_numero: int = Query(0, ge=0, le=1),
        tags_envio: str = Query("", max_length=tags_max),
        todos: int = Query(0, ge=0, le=1),
    ):
        """The codes of the filter by Código do anúncio or Código do produto (M-269), from the
        rows of DaVinci's copy. Read only; the permission is the one of GET /anuncios.
        M-359: `por_numero=1` with `tags_envio`, Código do produto lists the números.
        M-982 (16/12/2026): `todos=1`, every code with `q`, not only `limite` (DaVinci's API, for
        whoever sees only some cost centers: it cuts after its own fence). The screen never sends
        it: without it, the answer of before."""
        from app.erp_local import listings

        return listings.codigos(
            erp,
            coluna=coluna,
            q=q,
            limite=limite,
            por_numero=bool(por_numero),
            tags_envio=tags_envio,
            todos=bool(todos),
        )

    @app.post("/api/erp-local/anuncios/releitura", status_code=202)
    def anuncios_releitura(request: Request):
        """Atualizar (M-161 item 6): asks the worker to read DaVinci's copy again on its next
        quick round. Only DaVinci is read; accepted with consulta on (consulta.READ_POSTS)."""
        return reference.request_refresh(_actor(request))

    @app.get("/api/erp-local/produto-anuncio")
    def produto_anuncio():
        """Produtos 2 › Produto x Anúncio (M-164): every row at once; the screen filters."""
        from app.erp_local import listings

        return JSONResponse(listings.produto_anuncio(erp))

    @app.get("/api/erp-local/catalog/images")
    def catalog_image_library(
        q: str = Query(default="", max_length=120), offset: int = Query(default=0, ge=0, le=1000000)
    ):
        from app.erp_local.product_images import library

        with erp.connection() as db:
            db.execute("BEGIN")
            return library(db, q, offset)

    @app.get("/api/erp-local/catalog/images/{identifier}")
    def catalog_image(identifier: str):
        from app.erp_local.product_images import MEDIA
        from app.erp_local.product_images import identifier as image_id

        with erp.connection() as db:
            row = db.execute(
                "SELECT body,format FROM catalog_image_assets WHERE id=?", (image_id(identifier),)
            ).fetchone()
        if not row:
            raise ERPError("image_missing", "Imagem não encontrada.", 404)
        return Response(bytes(row["body"]), media_type=MEDIA[row["format"]])

    # M-491 (05/12/2026): GET /products/{sku}/images/history left with the product's images (no
    # screen read it). The old versions stay in product_image_history, as they were.

    @app.post("/api/erp-local/logistics/{identifier}/labels")
    async def import_shipping_label(identifier: str, request: Request, format: str):
        from app.erp_local.logistics import import_label

        return import_label(erp, identifier, format, await request.body())

    @app.get("/api/erp-local/logistics/labels/{identifier}")
    def shipping_label(identifier: str):
        with erp.connection() as db:
            row = db.execute(
                "SELECT format,content FROM logistics_labels WHERE id=?", (identifier,)
            ).fetchone()
        if not row:
            raise ERPError("label_not_found", "Documento não encontrado.", 404)
        return Response(
            bytes(row["content"]),
            media_type="application/pdf" if row["format"] == "pdf" else "application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="documento-original.{row["format"]}"'
            },
        )

    @app.get("/api/erp-local/store-sales")
    def store_sales_list(
        q: str = "",
        offset: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=100),
        situation: int | None = None,
    ):
        from app.erp_local import bling_compat, store_sales

        with erp.connection() as db:
            reply = store_sales.listing(db, q, offset, limit, situation)
            # Bling's names for the situation ids, for lists outside this screen (DaVinci).
            reply["situations"] = bling_compat.situation_names(db)[0]
            return reply

    @app.post("/api/erp-local/store-sales/lista")
    def store_sales_lista(body: dict | None = Body(None)):
        """Pedidos 2 › lista das contas (M-175): the filters of the bar and of Layout, the page, the
        total that passes them and the options of the menus. Only reads (consulta.READ_POSTS)."""
        from app.erp_local import store_sales_filtros

        with erp.connection() as db:
            db.execute("BEGIN")
            return store_sales_filtros.lista(db, body)

    @app.post("/api/erp-local/store-sales/por-hora")
    def store_sales_por_hora(body: dict | None = Body(None)):
        """M-1063 (17/12/2026): as vendas do período por hora do dia, para a Valuation do DaVinci
        (Dashboard › Vendas por horário). Only reads (consulta.READ_POSTS)."""
        from app.erp_local import store_sales_filtros

        with erp.connection() as db:
            db.execute("BEGIN")
            return store_sales_filtros.por_hora(db, body)

    @app.post("/api/erp-local/store-sales/excel")
    def store_sales_excel(body: dict | None = Body(None)):
        """Pedidos 2 › Excel (M-175 item 5): the marked sales or every filtered one, with the
        columns ticked in Layout. Only reads (consulta.READ_POSTS)."""
        from app.erp_local import store_sales_excel

        with erp.connection() as db:
            db.execute("BEGIN")
            content, _count = store_sales_excel.workbook(db, body)
        return Response(
            content,
            media_type=store_sales_excel.MEDIA,
            headers={"Content-Disposition": f'attachment; filename="{store_sales_excel.FILENAME}"'},
        )

    @app.get("/api/erp-local/store-sales/resumo")
    def store_sale_resumo(
        channel: str = Query(..., max_length=40),
        store: str = Query(..., max_length=120),
        number: str = Query(..., max_length=120),
    ):
        """Pedidos 2 › resumo do pedido (M-179): the sale's detail with each kit's parts."""
        from app.erp_local import store_sales_resumo

        with erp.connection() as db:
            return store_sales_resumo.resumo(db, channel, store, number)

    @app.get("/api/erp-local/store-sales/ocorrencias")
    def store_sale_occurrences(numero: str = Query(..., max_length=20)):
        """Pedidos 2 › Situações do pedido: Bling's own occurrences of the order, as the reader
        brought them (bling_occurrences)."""
        from app.erp_local import bling_occurrences

        with erp.connection() as db:
            return bling_occurrences.for_order(db, numero)

    @app.post("/api/erp-local/bling-ocorrencias")
    def bling_occurrences_intake(body: dict | None = Body(None)):
        """The reader (a browser logged into Bling) posts the occurrences it read: the ERP only
        stores them, nothing goes to Bling (consulta.READ_POSTS)."""
        from app.erp_local import bling_occurrences

        return bling_occurrences.store(erp, body)

    @app.get("/api/erp-local/bling-ocorrencias/pendentes")
    def bling_occurrences_pending(limite: int | None = Query(None, ge=1, le=20000)):
        """Orders whose occurrences the reader still has to read (never read, or the situation
        changed since)."""
        from app.erp_local import bling_occurrences

        with erp.connection() as db:
            return bling_occurrences.pending(db, limite)

    @app.get("/api/erp-local/products/list")
    def products_list(
        q: str = Query("", max_length=120),
        offset: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=100),
        kind: str = Query("", max_length=10),
    ):
        """One page of products with their stock totals, for lists outside this screen
        (DaVinci's "Produtos 2"). Only the page is built in full."""
        from decimal import Decimal

        text = q.strip().casefold()
        with erp.connection() as db:
            rows = db.execute("SELECT sku,name,kind FROM r_products ORDER BY sku").fetchall()
        matched = [
            r["sku"]
            for r in rows
            if (not kind or r["kind"] == kind)
            and (not text or text in r["sku"].casefold() or text in (r["name"] or "").casefold())
        ]
        page = matched[offset : offset + limit]
        products = erp.snapshot(skus=page)["products"] if page else []

        def total(balances, key):
            values = [b[key] for b in balances if b["in_total"]]
            if not values or any(v is None for v in values):
                return None
            return str(sum((Decimal(v) for v in values), Decimal(0)))

        items = []
        for product in products:
            details = product.get("details") or {}
            items.append(
                {
                    "sku": product["sku"],
                    "name": product["name"],
                    "kind": product["kind"],
                    "status": details.get("status") or "active",
                    "unit": details.get("unit") or "",
                    "gtin": details.get("gtin") or "",
                    # M-490: no "price" (the product has no own price any more).
                    "cost_price": product.get("cost_price"),
                    "physical": total(product["balances"], "physical"),
                    "reserved": None
                    if product["kind"] == "kit"
                    else total(product["balances"], "reserved"),
                    "available": total(product["balances"], "available"),
                    "components": [
                        {"sku": c["sku"], "quantity": c["quantity"]}
                        for c in product.get("components") or []
                    ],
                    # M-491: no "image" (the product has no images in the ERP).
                }
            )
        return {"items": items, "total": len(matched), "offset": offset}

    @app.post("/api/erp-local/store-sales/labels")
    def store_sales_labels(body: dict = Body(...)):
        from app.erp_local import store_labels

        pdf, failures = store_labels.batch(erp, body.get("items"))
        return Response(
            pdf,
            media_type="application/pdf",
            headers={
                "Content-Disposition": 'attachment; filename="etiquetas.pdf"',
                "X-Labels-Missing": str(len(failures)),
            },
        )

    @app.get("/api/erp-local/orders/{order_id}/occurrences")
    def order_occurrences(order_id: str):
        from app.erp_local import bling_compat

        with erp.connection() as db:
            erp.document(db, order_id, "order")
            current = db.execute(
                "SELECT situation_id FROM compat_order_situations WHERE order_id=?", (order_id,)
            ).fetchone()
            return {
                "items": bling_compat.occurrences(db, order_id),
                "situation_id": current["situation_id"] if current else None,
            }

    @app.get("/api/erp-local/store-objects")
    def store_objects_list(
        channel: str = "",
        store: str = "",
        q: str = "",
        offset: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=200),
        lot: str = Query("", max_length=8),
    ):
        from app.erp_local import store_objects

        with erp.connection() as db:
            return store_objects.listing(db, channel, store, q, offset, limit, lot)

    @app.get("/api/erp-local/bling-objects")
    def bling_objects_list(
        logistics: str = Query("", max_length=20),
        q: str = Query("", max_length=120),
        date_from: str = Query("", alias="from", max_length=10),
        date_to: str = Query("", alias="to", max_length=10),
        offset: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=200),
    ):
        from app.erp_local import bling_objects

        with erp.connection() as db:
            reply = bling_objects.listing(db, logistics, q, date_from, date_to, offset, limit)
            reply["own_tracking"] = bling_objects.compare(db)
        return reply

    @app.get("/api/erp-local/store-sales/detail")
    def store_sale_detail(channel: str, store: str, number: str):
        from app.erp_local import store_sales_docs

        with erp.connection() as db:
            return store_sales_docs.as_json(store_sales_docs.detail(db, channel, store, number))

    @app.post("/api/erp-local/store-sales/comprador")
    def store_sale_buyer(request: Request, body: dict = Body(...)):
        """The sale's window › Alterar: the buyer and the delivery address corrected by a person,
        kept in the ERP only (recipient_capture.correct; accepted with consulta on,
        consulta.ORDER_WRITES). Answers the window again, as store_sale_detail does."""
        from app.erp_local import recipient_capture, store_sales_docs

        channel, store = str(body.get("channel") or ""), str(body.get("store") or "")
        number = str(body.get("number") or "")
        done = recipient_capture.correct(
            erp,
            channel,
            store,
            number,
            {side: body.get(side) for side in recipient_capture.EDITABLE},
            _actor(request),
        )
        with erp.connection() as db:
            sale = store_sales_docs.as_json(store_sales_docs.detail(db, channel, store, number))
        return {**sale, "changed": done["changed"]}

    @app.post("/api/erp-local/store-sales/comprador-por-numero")
    def store_sale_buyers_by_number(body: dict = Body(...)):
        """M-1008: the buyer and the delivery address of up to 200 sales, by the number the store
        sells under, for DaVinci's invoice (services/nf_emissao_gerar). Read only: accepted with
        consulta on (consulta.READ_POSTS)."""
        from app.erp_local import store_sales_docs

        with erp.connection() as db:
            return store_sales_docs.buyers_by_number(db, body.get("numbers"))

    @app.post("/api/erp-local/store-sales/papers/{kind}")
    def store_sale_papers(kind: str, body: dict = Body(...)):
        from app.erp_local import store_sales_docs

        makers = {
            "sheet": (store_sales_docs.sheet_csv, "text/csv", "vendas.csv"),
            "addresses": (store_sales_docs.addresses_csv, "text/csv", "enderecos.csv"),
            "production": (store_sales_docs.production_html, "text/html", ""),
            "declarations": (store_sales_docs.declaration_html, "text/html", ""),
        }
        if kind not in makers:
            raise ERPError("paper_unknown", "Documento não disponível.", 404)
        make, media, filename = makers[kind]
        with erp.connection() as db:
            content = make(db, body.get("items"))
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'} if filename else {}
        return Response(content, media_type=media + "; charset=utf-8", headers=headers)

    @app.post("/api/erp-local/store-sales/tracking")
    def store_sales_tracking(body: dict = Body(...)):
        from app.erp_local import store_labels

        return store_labels.tracking(
            erp, str(body.get("channel")), str(body.get("store")), str(body.get("number"))
        )

    @app.get("/api/erp-local/guides")
    def guides(date_from: str, date_to: str):
        from app.erp_local import tax_guides

        with erp.connection() as db:
            return tax_guides.report(db, date_from, date_to)

    @app.get("/api/erp-local/guides/gnre.xml")
    def guides_batch(company_id: str, date_from: str, date_to: str, due: str, payment: str):
        from app.erp_local import tax_guides

        with erp.connection() as db:
            batch = tax_guides.batch_from_db(db, company_id, date_from, date_to, due, payment)
        return Response(
            batch["xml"],
            media_type="application/xml",
            headers={"Content-Disposition": 'attachment; filename="lote-gnre.xml"'},
        )

    @app.post("/api/erp-local/finance/statements")
    async def import_statement(request: Request, bank_id: str = Query(...)):
        import hashlib

        raw = await request.body()
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeError:
            content = raw.decode("latin-1")
        return erp.command(
            "statement-" + hashlib.sha256(bank_id.encode() + raw).hexdigest(),
            "bank.statement.import",
            {"bank_id": bank_id, "content": content},
        )

    @app.post("/api/erp-local/finance/import")
    async def import_accounts(
        request: Request, commit: int = Query(0), kind: str = Query("payable")
    ):
        """Bling's spreadsheet import: preview first (nothing written), then import."""
        from app.erp_local import finance_import

        raw = await request.body()
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeError:
            content = raw.decode("latin-1")
        lines = finance_import.parse(content, "receivable" if kind == "receivable" else "payable")
        if commit:
            return finance_import.commit(erp, lines)
        rows = finance_import.preview(erp, lines)
        return {
            "lines": rows,
            "valid": sum(1 for r in rows if r["ok"]),
            "refused": sum(1 for r in rows if not r["ok"]),
        }

    def _adopted_companies():
        import json

        with erp.connection() as db:
            return [
                json.loads(row["data"]) for row in db.execute("SELECT data FROM fiscal_companies")
            ]

    @app.post("/api/erp-local/inbound/sync")
    def inbound_sync_run():
        from app.erp_local import inbound_sync

        report = {}
        for company in _adopted_companies():
            sefaz, _, _ = fiscal_context(company["address"]["uf"], company["cnpj"])
            report[company["cnpj"]] = inbound_sync.run_company(erp, company, sefaz)
        return report

    @app.post("/api/erp-local/inbound/{key}/manifest")
    def inbound_manifest(key: str, body: dict = Body(...)):
        from app.erp_local import inbound_sync

        with erp.connection() as db:
            row = db.execute("SELECT cnpj FROM inbound_summaries WHERE key=?", (key,)).fetchone()
        if not row:
            raise ERPError("inbound_not_found", "Nota não encontrada na busca da SEFAZ.", 404)
        company = next(c for c in _adopted_companies() if c["cnpj"] == row["cnpj"])
        return inbound_sync.manifest(
            erp,
            key,
            body.get("kind"),
            body.get("reason"),
            company,
            *fiscal_context(company["address"]["uf"], company["cnpj"]),
        )

    @app.post("/api/erp-local/inbound/xml")
    async def import_inbound(request: Request):
        import hashlib

        raw = await request.body()
        try:
            xml = raw.decode("utf-8-sig")
        except UnicodeError:
            raise ERPError("invalid_xml", "O XML deve usar UTF-8.") from None
        return erp.command(
            "inbound-" + hashlib.sha256(raw).hexdigest(), "inbound.import", {"xml": xml}
        )

    @app.post("/api/erp-local/fiscal/xml")
    async def import_xml(request: Request):
        import hashlib

        raw = await request.body()
        try:
            xml = raw.decode("utf-8-sig")
        except UnicodeError:
            raise ERPError("invalid_xml", "O XML deve usar UTF-8.") from None
        return erp.command(
            "xml-" + hashlib.sha256(raw).hexdigest(), "fiscal.xml.import", {"xml": xml}
        )

    @app.get("/api/erp-local/fiscal/{identifier}/danfe")
    def danfe(identifier: str):
        from app.erp_local.fiscal import render

        return Response(
            render(erp, identifier),
            media_type="application/pdf",
            headers={"Content-Disposition": 'inline; filename="DANFE.pdf"'},
        )

    @app.get("/api/erp-local/fiscal/{identifier}/xml")
    def export_xml(identifier: str):
        with erp.connection() as db:
            row = db.execute("SELECT xml FROM fiscal_xml WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise ERPError("fiscal_not_found", "XML não encontrado no arquivo próprio.", 404)
        return Response(
            bytes(row[0]),
            media_type="application/xml",
            headers={"Content-Disposition": 'attachment; filename="nota-original.xml"'},
        )

    @app.post("/api/erp-local/channels/recover")
    def recover_events():
        return channels.recover()

    @app.post("/api/erp-local/channels/prepare-routes")
    def prepare_routes():
        return channels.prepare_routes(reference)

    @app.post("/api/erp-local/upseller-import")
    def upseller_intake(
        arquivo: UploadFile = File(...),  # noqa: B008 - FastAPI's way to take a file
        plataforma: str = Form(...),
        filtro: str = Form(""),
    ):
        """UpSeller's export (Temu orders, Temu and Amazon buyers): the robot on the other PC or
        a person from Integrações. Answers counts and order numbers only, nothing personal."""
        from app.erp_local import upseller_import

        content = arquivo.file.read(upseller_import.MAX_BYTES + 1)
        platform = plataforma.strip().casefold()
        try:
            return upseller_import.import_sheet(erp, content, platform, filtro)
        except ERPError as error:
            # The robot gets the reason in the reply; it stays here too, for whoever looks at
            # the server (code and message only: never anything about the buyer).
            logging.getLogger("erp.api").warning(
                "upseller recusada: %s %s %s", platform, error.code, error.message
            )
            raise

    @app.post("/api/erp-local/upseller-import/rodada-vazia")
    def upseller_empty_round(plataforma: str = Form(...), filtro: str = Form("")):
        """The robot's round found no order of this platform in its window: Integrações shows the
        platform up to date instead of late."""
        from app.erp_local import upseller_import

        return upseller_import.empty_round(erp, plataforma.strip().casefold(), filtro)

    @app.post("/api/erp-local/channels/prepare-policies")
    def prepare_policies():
        from app.erp_local.integration_registry import prepare

        return prepare(erp, reference)

    @app.get("/api/erp-local/reference")
    def reference_info():
        return reference.info()

    @app.get("/api/erp-local/reference/{kind}")
    def reference_rows(
        kind: str, q: str = "", offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)
    ):
        return reference.rows(kind, q, offset, limit)

    @app.post("/api/erp-local/reference-refresh")
    def refresh_reference():
        return reference.refresh()

    @app.get("/api/erp-local/bling-payables")
    def bling_payables_copy():
        from app.erp_local import bling_payables

        with erp.connection() as db:
            return {**bling_payables.snapshot(db), "import": bling_payables.import_preview(db)}

    @app.post("/api/erp-local/bling-payables/import")
    def bling_payables_import():
        """At the switch, once: Bling's open bills become the ERP's. Refused in consulta."""
        from app.erp_local import bling_payables

        return bling_payables.import_all(erp)

    @app.post("/api/erp-local/commands")
    def command(body: Command, request: Request):
        from app.erp_local import reserva_pedidos

        # M-540: the reservation by the orders is written only by the worker's round and by the
        # one-off correction, never through this door (not even by an administrator).
        if body.kind in reserva_pedidos.COMMANDS:
            return JSONResponse(
                {
                    "code": "comando_interno",
                    "message": "A reserva pelos pedidos só é gravada pelo próprio ERP.",
                },
                status_code=403,
            )
        from app.erp_local import baixa_pedidos

        # 07/12/2026: the same for the physical exit by the orders (baixa_pedidos).
        if body.kind in baixa_pedidos.COMMANDS:
            return JSONResponse(
                {
                    "code": "comando_interno",
                    "message": "A baixa pelos pedidos só é gravada pelo próprio ERP.",
                },
                status_code=403,
            )
        from app.erp_local import estoque_proprio

        # Regra sem tag de armazém (10/12/2026): Copiar produto, Clonar e Trocar a tag também não
        # entram por esta porta (nem pelo administrador): o mesmo 410 das rotas da tela. O Copiar
        # e o Clonar respondem como as rotas do Copiar do M-741 ({"code","message"}).
        if body.kind in estoque_proprio.COMMANDS_OFF:
            text = estoque_proprio.COMMANDS_OFF[body.kind]
            if text == estoque_proprio.COPIAR_SAIU:
                return JSONResponse({"code": "copiar_saiu", "message": text}, status_code=410)
            return JSONResponse({"detail": text}, status_code=410)
        # Behind the gate, the proxy says who is acting; a direct request cannot claim that.
        forwarded = request.headers.get("x-erp-actor")
        actor = forwarded if forwarded and os.environ.get("ERP_TRUST_PROXY") == "1" else None
        # Consulta: only the product register's commands pass (consulta.PRODUCT_COMMANDS).
        if consulta.refuses_command(body.kind):
            with erp.connection() as db:
                reading_only = consulta.active(db)
            if reading_only:
                return JSONResponse(
                    {"code": "consulta", "message": consulta.message()}, status_code=409
                )
        if actor:
            with erp.connection() as db:
                access.check_command(db, actor, body.kind, request.headers.get("x-erp-role"))
            result = erp.command(body.operation_key, body.kind, body.payload, actor=actor)
        else:
            result = erp.command(body.operation_key, body.kind, body.payload)
        from app.erp_local import would

        if would.active() and body.kind in would.DISPATCHES and not result.get("replayed"):
            # Homologation: the store's notice of dispatch is only said, never sent.
            would.dispatch_notice(erp, body.kind, body.payload)
        return result

    @app.post("/api/erp-local/price-preview")
    def preview_prices(body: dict):
        from app.erp_local import price_lists

        if set(body) != {"price_list_id", "skus", "context"}:
            raise ERPError("price_preview_fields", "Campos de prévia inválidos.")
        with erp.connection() as db:
            db.execute("BEGIN")
            return price_lists.quote(erp, db, body["price_list_id"], body["skus"], body["context"])

    @app.get("/api/erp-local/orders.csv")
    def export_orders():
        import csv
        import io

        stream = io.StringIO()
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["Número", "Canal", "Conta", "Criado em", "Total", "Situação"])
        for order in erp.snapshot()["orders"]:
            d = order["data"]
            values = [
                d["external_id"],
                d["channel"],
                d["store"],
                d.get("created_at", ""),
                d["total"],
                order["status"],
            ]
            writer.writerow(
                [
                    "'" + str(v) if str(v).lstrip().startswith(("=", "+", "-", "@")) else v
                    for v in values
                ]
            )
        return Response(
            stream.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="pedidos-proprios.csv"'},
        )

    @app.get("/api/erp-local/contacts.csv")
    def export_contacts():
        import csv
        import io

        stream = io.StringIO()
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(
            ["Código", "Nome", "Fantasia", "CPF/CNPJ", "E-mail", "Telefone", "Cidade", "UF"]
            + ["Tipos", "Situação"]
        )
        roles = {
            "customer": "Cliente",
            "supplier": "Fornecedor",
            "carrier": "Transportador",
            "technician": "Técnico",
            "accountant": "Contador",
            "seller": "Vendedor",
        }
        states = {"active": "Ativo", "inactive": "Inativo", "idle": "Sem movimento"}
        from app.erp_local import contacts as contact_register

        with erp.connection() as db:
            rows = contact_register.snapshot(db)
        for row in rows:
            d = row["data"]
            values = [
                row.get("code", ""),
                d.get("name", ""),
                d.get("trade_name", ""),
                d.get("document", ""),
                d.get("email", ""),
                d.get("phone") or d.get("mobile") or "",
                d.get("city", ""),
                d.get("state", ""),
                ", ".join(roles.get(r, r) for r in d.get("roles") or []),
                states.get(d.get("status"), d.get("status", "")),
            ]
            writer.writerow(
                [
                    "'" + str(v) if str(v).lstrip().startswith(("=", "+", "-", "@")) else v
                    for v in values
                ]
            )
        return Response(
            stream.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="contatos.csv"'},
        )

    @app.get("/api/erp-local/purchases.csv")
    def export_purchases():
        import csv
        import io

        stream = io.StringIO()
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(
            ["Número", "Ordem de compra", "Data", "Previsão", "Fornecedor", "Total", "Situação"]
        )
        for row in erp.snapshot()["purchases"]:
            d = row["data"]
            writer.writerow(
                [
                    "'" + str(v) if str(v).lstrip().startswith(("=", "+", "-", "@")) else v
                    for v in [
                        d.get("number", row["id"]),
                        d.get("purchase_order", ""),
                        d.get("date", ""),
                        d.get("expected_date", ""),
                        d["supplier"],
                        d["total"],
                        row["status"],
                    ]
                ]
            )
        return Response(
            stream.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="compras-proprias.csv"'},
        )

    @app.get("/api/erp-local/purchases/print")
    def print_purchases(ids: str):
        from datetime import date
        from decimal import Decimal
        from html import escape

        from app.erp_local.logistics import ids as validate_ids

        selected = validate_ids(ids.split(","))
        purchases = {p["id"]: p for p in erp.snapshot()["purchases"]}
        if any(identifier not in purchases for identifier in selected):
            raise ERPError("purchase_not_found", "Compra própria não encontrada.", 404)
        sections = []
        esc = lambda value: escape(str(value))  # noqa: E731 - local output escaping

        def date_text(value):
            return date.fromisoformat(value).strftime("%d/%m/%Y") if value else "Não informada"

        def decimal_text(value, places=2):
            return (
                format(Decimal(value), f",.{places}f")
                .replace(",", "_")
                .replace(".", ",")
                .replace("_", ".")
            )

        for identifier in selected:
            p = purchases[identifier]
            d = p["data"]
            items = "".join(
                "<tr>"
                + "".join(
                    "<td>" + esc(v) + "</td>"
                    for v in [
                        i["sku"],
                        d.get("supplier_items", {}).get(i["sku"], {}).get("code", ""),
                        d.get("supplier_items", {}).get(i["sku"], {}).get("description", ""),
                        decimal_text(i["quantity"], 3),
                        decimal_text(i["unit_price"], 4),
                    ]
                )
                + "</tr>"
                for i in d["items"]
            )
            installments = "".join(
                "<li>"
                + esc(date_text(i["due_date"]))
                + " · R$ "
                + esc(decimal_text(i["amount"]))
                + "</li>"
                for i in d.get("installments", [])
            )
            sections.append(
                "<section><h2>Pedido de compra " + esc(d.get("number", identifier)) + "</h2>"
                "<p>Fornecedor: "
                + esc(d["supplier"])
                + "</p><p>Data: "
                + esc(date_text(d.get("date")))
                + " · Prevista: "
                + esc(date_text(d.get("expected_date")))
                + " · Ordem de compra: "
                + esc(d.get("purchase_order", ""))
                + " · Situação: "
                + esc(
                    {
                        "open": "Em aberto",
                        "partial": "Parcial",
                        "received": "Recebido e contas lançadas",
                        "cancelled": "Cancelado",
                    }.get(p["status"], p["status"])
                )
                + "</p>"
                "<table><thead><tr><th>SKU</th><th>Código no fornecedor</th>"
                "<th>Descrição no fornecedor</th><th>Quantidade</th>"
                "<th>Preço unitário</th></tr></thead><tbody>"
                + items
                + "</tbody></table><p>Frete: R$ "
                + esc(decimal_text(d.get("freight", "0"), 2))
                + " · Desconto: R$ "
                + esc(decimal_text(d.get("discount", "0"), 2))
                + " · Encargos: R$ "
                + esc(decimal_text(d.get("charges", "0"), 2))
                + " · Total: R$ "
                + esc(decimal_text(d["total"]))
                + "</p>"
                "<h3>Pagamento</h3><ul>"
                + installments
                + "</ul><p>Transportador: "
                + esc(d.get("carrier_name", ""))
                + " · Volumes: "
                + esc(decimal_text(d.get("packages", "0"), 0))
                + " · Peso bruto: "
                + esc(decimal_text(d.get("gross_weight", "0"), 3))
                + " kg</p><p>"
                + esc(d.get("notes", ""))
                + "</p></section>"
            )
        return Response(
            '<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
            "<title>DaVinci · Pedidos de compra</title>"
            '<link rel="stylesheet" href="/assets/print.css">'
            "<h1>DaVinci · Pedidos de compra</h1>"
            "<p>Documento da base própria. Não é documento fiscal.</p>"
            + "".join(sections)
            + "</html>",
            media_type="text/html",
        )

    @app.get("/api/erp-local/products-structure.csv")
    def export_product_structures():
        import csv
        import io

        stream = io.StringIO()
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["Código", "Descrição", "Tipo de estoque", "Componente", "Quantidade"])
        for product in erp.snapshot()["products"]:
            for part in product["structure"]["components"]:
                writer.writerow(
                    [
                        "'" + str(v) if str(v).lstrip().startswith(("=", "+", "-", "@")) else v
                        for v in [
                            product["sku"],
                            product["name"],
                            product["structure"]["mode"],
                            part["sku"],
                            part["quantity"],
                        ]
                    ]
                )
        return Response(
            stream.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="estrutura-produtos.csv"'},
        )

    @app.get("/api/erp-local/products.csv")
    def export_products():
        """M-488 (05/12/2026): without the columns of the fields that left the product (Marca, DUN,
        Peso líquido, Volumes, Itens por caixa, Condição, Produção, Validade, Frete grátis,
        Departamento, Estoque mínimo/máximo, Crossdocking, Localização, Tags, Link externo, Vídeo,
        Observações). M-489 (05/12/2026): nor the CEST column (it left the product). M-490
        (05/12/2026): nor "Preço próprio" (the own price left the product). The others
        keep their names (Descrição is the name; NCM and Origem as before); whoever reads this file
        (services/produto_ncm_carga) reads by the column's name."""
        import csv
        import io

        stream = io.StringIO()
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(
            [
                "Código",
                "Descrição",
                "Tipo",
                "Situação",
                "Unidade",
                # M-490: no "Preço próprio" column (the own price left the product).
                "Custo inicial",
                "GTIN",
                "GTIN tributário",
                "Peso bruto",
                "Largura cm",
                "Altura cm",
                "Profundidade cm",
                "Categoria",
                "NCM",
                "Origem",
            ]
        )
        for product in erp.snapshot()["products"]:
            d = product["details"]
            tax = product["tax"]["data"]
            values = [
                product["sku"],
                product["name"],
                product["kind"],
                d["status"],
                d["unit"],
                product["cost_price"],
                d["gtin"],
                d["gtin_tax"],
                d["gross_weight_kg"],
                d["width_cm"],
                d["height_cm"],
                d["length_cm"],
                " > ".join(p["name"] for p in product["category"]["path"]),
                tax.get("ncm", ""),
                tax.get("origin", ""),
            ]
            writer.writerow(
                [
                    "'" + str(v)
                    if str(v).lstrip().startswith(("=", "+", "-", "@"))
                    else ("" if v is None else v)
                    for v in values
                ]
            )
        return Response(
            stream.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="produtos-proprios.csv"'},
        )

    @app.get("/api/erp-local/stock-movements")
    def stock_movements(sku: str, depot: str = ""):
        from decimal import Decimal, InvalidOperation

        from app.erp_local import bling_mirror, reserva_pedidos

        with erp.connection() as db:
            db.execute("BEGIN")
            erp.product(db, sku)
            if depot:
                erp.depot(db, depot)
            rows = db.execute(
                "SELECT m.*,e.kind,e.payload FROM r_movements m "
                "JOIN events e ON e.operation_key=m.operation_key "
                "WHERE m.sku=? AND (?='' OR m.depot=?) ORDER BY m.id",
                (sku, depot, depot),
            ).fetchall()
            # Sales behind each exit, as Bling shows "V <número>", with the moment each one left
            # (bling_mirror.attribute). M-232 (02/12/2026): a transfer's side (bling_mirror.
            # transfers, "T12") goes apart, in transferencias, never as a sale. M-253: an entry or
            # exit made by hand (bling_mirror.manuals, "E3"/"S7") goes apart too, in manuais,
            # with who launched it.
            try:
                linked, moved, by_hand = {}, {}, {}
                quem = quem_fez.tradutor(db)  # M-957: by name (movement_orders keeps the key)
                for link in db.execute(
                    "SELECT o.* FROM movement_orders o "
                    "JOIN r_movements m ON m.id=o.movement_id WHERE m.sku=? ORDER BY o.rowid",
                    (sku,),
                ):
                    link = dict(link)
                    if link["source"] == bling_mirror.TRANSFER:
                        moved.setdefault(link["movement_id"], []).append(
                            {
                                "numero": link["number"],
                                "quantidade": link["quantity"],
                                "observacao": link.get("note") or "",
                                "lancada_em": link.get("shipped_at"),
                            }
                        )
                        continue
                    if link["source"] in bling_mirror.MANUAL:
                        by_hand.setdefault(link["movement_id"], []).append(
                            {
                                "tipo": link["source"],
                                "numero": link["number"],
                                "quantidade": link["quantity"],
                                "observacao": link.get("note") or "",
                                "quem": quem(link.get("who") or ""),
                                "lancada_em": link.get("shipped_at"),
                            }
                        )
                        continue
                    linked.setdefault(link["movement_id"], []).append(
                        {
                            "number": link["number"],
                            "quantity": link["quantity"],
                            "shipped_at": link.get("shipped_at"),
                        }
                    )
            except sqlite3.OperationalError:
                linked, moved, by_hand = {}, {}, {}
            running, items, booked = Decimal(0), [], []
            for row in rows:
                running += Decimal(row["physical_delta"])
                item = {
                    **dict(row),
                    "balance": str(running),
                    "orders": linked.get(row["id"], []),
                    "transferencias": moved.get(row["id"], []),
                    "manuais": by_hand.get(row["id"], []),
                }
                payload = json.loads(item.pop("payload") or "{}")
                item["purchase_price"] = payload.get("purchase_price") or None
                try:
                    cost = Decimal(row["unit_cost"])
                    item["unit_cost"] = str(cost) if cost.is_finite() else None
                except (InvalidOperation, TypeError):
                    item["unit_cost"] = None
                # M-540 (06/12/2026): a line of the reservation by the orders (physical 0) says
                # its order (the "V" on the screen; the correction's lines too) and how much it
                # reserved or let go. Only these: the Bling mirror's reservation-only lines stay
                # as before (in the window of the others, and the screen skips them).
                if row["kind"] in reserva_pedidos.COMMANDS:
                    numero = payload.get("numero")
                    item["pedido"] = str(numero) if numero not in (None, "") else None
                    reserved = Decimal(row["reserved_delta"])
                    item["reserva"] = format(reserved.normalize(), "f") if reserved else "0"
                    booked.append(item)
                else:
                    items.append(item)
        deltas = [Decimal(r["physical_delta"]) for r in rows]
        entries = sum((d for d in deltas if d > 0), Decimal(0))
        exits = sum((-d for d in deltas if d < 0), Decimal(0))
        from app.erp_local import estoque_proprio

        with erp.connection() as db:
            by_orders = reserva_pedidos.do_livro(db)
            # 03/12/2026: with the Estoque's bridge cut the copied balance is no longer the
            # product's (what is launched here moves only the ERP's): the screen shows the ERP's.
            # M-540: neither while the Reservado comes from DaVinci's orders (the mirror copies
            # only the Estoque then, and Bling's Reservado is not this one).
            cut = estoque_proprio.cut() or by_orders
            bling = None if cut else bling_mirror.stock_of(db, sku)
            # The sales the Reservado is made of, to show beside it: with the reservation by the
            # orders on (or paused), the live orders of its book (M-540); else Bling's.
            if by_orders:
                held = reserva_pedidos.reservando(db, sku)
            else:
                held = bling_mirror.reserving(db, sku) if bling else []
        # M-540: the reservation lines have a window of their own (the last 100), so a day of
        # orders coming and going never pushes the Entradas and Saídas out of the last 100.
        window = sorted(items[-100:] + booked[-100:], key=lambda m: m["id"])
        # M-1019 (Prévia 178): the platform and the order's number on it, only for the orders
        # this answer carries (never the whole history): {Bling number: {canal, plataforma,
        # numero_loja}}. A failed read is {} and the screen keeps the "V".
        from app.erp_local import pedido_plataforma

        numeros = (
            {o["number"] for m in window for o in m["orders"]}
            | {m["pedido"] for m in window if m.get("pedido")}
            | {h["number"] for h in held}
        )
        try:
            with erp.connection() as db:
                pedidos = pedido_plataforma.dos_pedidos(db, numeros)
        except sqlite3.Error:
            pedidos = {}
        return {
            "items": list(reversed(window)),
            "total": len(rows),
            "bling": bling,
            "reserving": held,
            "entries": str(entries),
            "exits": str(exits),
            "sku": sku,
            "depot": depot,
            "pedidos": pedidos,
        }

    # M-298 (02/12/2026): what changed in the stock after a mark, so the Estoque screen changes
    # only those numbers instead of reading the whole state. Read only, from this base; the same
    # access as /stock-movements. See bling_mirror.changes for the answer.
    @app.get("/api/erp-local/stock-changes")
    def stock_changes(desde: str = ""):
        from app.erp_local import bling_mirror

        try:
            with erp.connection() as db:
                db.execute("BEGIN")
                payload = bling_mirror.changes(erp, db, desde[:40])
        except sqlite3.Error:
            raise ERPError(
                "stock_changes_unavailable", "Mudanças de saldo indisponíveis.", 503
            ) from None
        return Response(_state_json(payload), media_type="application/json")

    # M-253 (02/12/2026): Estoque › Movimentação. Read only, asked by DaVinci's server over the
    # internal network: the screen calls DaVinci's /api/estoque/movimentacao*, which fence each
    # person by tag (this ERP has no tags per person).
    @app.get("/api/erp-local/movimentacao")
    def movement_summary(de: str = "", ate: str = ""):
        from app.erp_local import movement_report

        with erp.connection() as db:
            db.execute("BEGIN")
            return movement_report.summary(db, de, ate)

    # M-380 (03/12/2026): the orders of every product's exits in the period, in one read.
    @app.get("/api/erp-local/movimentacao/pedidos")
    def movement_shipped_orders(de: str = "", ate: str = ""):
        from app.erp_local import movement_report

        with erp.connection() as db:
            db.execute("BEGIN")
            return movement_report.shipped_orders(db, de, ate)

    @app.get("/api/erp-local/movimentacao/lancamentos")
    def movement_postings(sku: str = "", de: str = "", ate: str = ""):
        from app.erp_local import movement_report

        with erp.connection() as db:
            db.execute("BEGIN")
            return movement_report.postings(db, sku[:120], de, ate)

    # 05/12/2026: Estoque › Produtos for who only consults. Read only, asked by DaVinci's server
    # (GET /api/estoque/consulta, which fences each person by tag), without cost.
    # M-549 (06/12/2026): ?situacao=todas also brings the inactive products (DaVinci's rule of
    # the stock clearance adds up a number's codes, active or not); any other value, the actives.
    @app.get("/api/erp-local/estoque-consulta")
    def stock_consult_products(
        situacao: str = Query("", max_length=10),
        sku: list[str] | None = Query(None),
        saldos: bool = False,
    ):
        from app.erp_local import stock_consult

        with erp.connection() as db:
            db.execute("BEGIN")
            return stock_consult.products(
                erp, db, todas=situacao == stock_consult.TODAS, skus=sku, saldos=saldos
            )

    # 11/12/2026: the product page of the same tab (one product, the codes of its number, the
    # Real measures and the cost, read only; no price, supplier or tax). Asked only by DaVinci's
    # server (GET and PUT /api/estoque/consulta/produto), after it fenced the person by tag.
    @app.get("/api/erp-local/estoque-consulta/produto")
    def stock_consult_product(sku: str = Query(min_length=1, max_length=120)):
        from app.erp_local import stock_consult

        with erp.connection() as db:
            db.execute("BEGIN")
            return stock_consult.produto(erp, db, sku)

    # M-528 (06/12/2026): tela Vendas, the columns Comprimento/Largura/Altura/Peso real and
    # Categoria. Read only, asked by DaVinci's server (GET /api/pricing/grid), in one call.
    @app.get("/api/erp-local/vendas-cadastro")
    def sales_grid_catalog():
        from app.erp_local import vendas_cadastro

        with erp.connection() as db:
            db.execute("BEGIN")
            return vendas_cadastro.products(db)

    @app.get("/api/erp-local/orders/{order_id}/print")
    def print_one_order(order_id: str, mode: str = "detail"):
        """Bling's "Imprimir c/ detalhes" and "Imprimir comprovante" for one order."""
        from html import escape

        from app.erp_local import bling_compat

        if mode not in {"detail", "receipt"}:
            raise ERPError("print_mode", "Escolha detalhes ou comprovante.", 404)
        with erp.connection() as db:
            doc, data = erp.document(db, order_id, "order")
            number = bling_compat.own_number(bling_compat.numeric_id(db, "order", doc["id"]))
            db.commit()
        e = lambda v: escape(str(v if v is not None else ""))  # noqa: E731
        money = lambda v: e(f"{float(v or 0):.2f}".replace(".", ","))  # noqa: E731
        place = data.get("recipient") or data.get("contact") or {}
        address = " · ".join(
            x
            for x in [
                ", ".join(p for p in [place.get("street"), place.get("number")] if p),
                place.get("complement"),
                place.get("district"),
                " / ".join(p for p in [place.get("city"), place.get("state")] if p),
                place.get("postal_code"),
            ]
            if x
        )
        snaps = data.get("product_snapshots") or {}
        rows = ""
        for i in data["items"]:
            name = (snaps.get(i["sku"]) or {}).get("name") or i["sku"]
            line = float(i["quantity"]) * float(i["unit_price"])
            cells = [e(name), e(i["sku"]), e(i["quantity"]), money(i["unit_price"]), money(line)]
            rows += "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
        payment = e((data.get("payment_method") or {}).get("name")) or "—"
        transport = data.get("transport") or {}
        carrier = e(transport.get("carrier")) or "—"
        volumes = e(transport.get("volumes")) or "—"
        when = e(data.get("date"))
        head = (
            f"<p>Pedido nº {e(number)} · nº no marketplace {e(data.get('external_id'))} · data {when}</p>"
            f"<p>Cliente: {e(data.get('customer_name'))}<br>Entrega: {e(address) or '—'}</p>"
        )
        total = money(data.get("total"))
        if mode == "receipt":
            body = (
                head
                + f"<p>Total: R$ {total} · Pagamento: {payment}</p>"
                + "<p>Recebi os produtos deste pedido em perfeito estado.</p>"
                + "<p>Data: ____/____/______ &nbsp; Assinatura: ______________________________</p>"
            )
            title = "Comprovante do pedido"
        else:
            sums = (
                f"Itens: R$ {money(data.get('subtotal'))} · Frete: R$ {money(data.get('freight'))}"
                f" · Desconto: R$ {money(data.get('discount'))} · Total: R$ {total}"
            )
            body = (
                head
                + "<table><thead><tr><th>Descrição</th><th>Código</th><th>Qtd</th>"
                + f"<th>Preço un</th><th>Total</th></tr></thead><tbody>{rows}</tbody></table>"
                + f"<p>{sums}</p>"
                + f"<p>Pagamento: {payment} · Transportador: {carrier} · Volumes: {volumes}</p>"
                + (f"<p>Observações: {e(data.get('notes'))}</p>" if data.get("notes") else "")
            )
            title = "Pedido de venda"
        return Response(
            '<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
            f"<title>DaVinci · {title}</title>"
            '<link rel="stylesheet" href="/assets/print.css">'
            f"<h1>DaVinci · {title}</h1>{body}",
            media_type="text/html; charset=utf-8",
        )

    @app.get("/api/erp-local/orders/print")
    def print_orders(ids: str):
        from html import escape

        from app.erp_local.logistics import ids as validate_ids

        selected = validate_ids(ids.split(","))
        orders = {o["id"]: o for o in erp.snapshot()["orders"]}
        if any(identifier not in orders for identifier in selected):
            raise ERPError("order_not_found", "Pedido próprio não encontrado.", 404)
        rows = []
        for identifier in selected:
            o = orders[identifier]
            d = o["data"]
            lines = "<br>".join(escape(i["quantity"] + " × " + i["sku"]) for i in d["items"])
            rows.append(
                "<tr>"
                + "".join(
                    "<td>" + escape(str(v)) + "</td>"
                    for v in [
                        d["external_id"],
                        d["channel"] + " · " + d["store"],
                        d.get("customer_name", "Não informado"),
                    ]
                )
                + "<td>"
                + lines
                + "</td><td>"
                + escape(d["total"])
                + "</td></tr>"
            )
        return Response(
            '<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
            "<title>DaVinci · Pedidos selecionados</title>"
            '<link rel="stylesheet" href="/assets/print.css">'
            "<h1>DaVinci · Pedidos selecionados</h1>"
            "<p>Relatório interno da base própria. "
            "Não é documento fiscal ou etiqueta de postagem.</p>"
            "<p>Use Imprimir no navegador para imprimir ou salvar este relatório.</p>"
            "<table><thead><tr><th>Número</th><th>Canal / conta</th><th>Cliente</th>"
            "<th>Itens vendidos</th><th>Total (R$)</th></tr></thead><tbody>"
            + "".join(rows)
            + "</tbody></table></html>",
            media_type="text/html",
        )

    @app.get("/api/erp-local/pos/{identifier}/print")
    def print_pos_receipt(identifier: str):
        from app.erp_local.pos import print_html

        with erp.connection() as db:
            html = print_html(erp, db, identifier)
        return Response(html, media_type="text/html")

    @app.get("/api/erp-local/cash-register/{identifier}/print")
    def print_cash_register(identifier: str):
        from app.erp_local.cash_register import print_html

        with erp.connection() as db:
            html = print_html(erp, db, identifier)
        return Response(html, media_type="text/html")

    @app.get("/api/erp-local/proposals/{identifier}/print")
    def print_proposal(identifier: str):
        from app.erp_local.proposals import print_html

        with erp.connection() as db:
            html = print_html(db, identifier)
        return Response(html, media_type="text/html")

    @app.get("/api/erp-local/proposals.csv")
    def export_proposals():
        import csv
        import io

        from app.erp_local.proposals import snapshot

        stream = io.StringIO()
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["Número", "Revisão", "Data", "Cliente", "Total", "Situação"])
        with erp.connection() as db:
            for row in snapshot(db):
                d = row["data"]
                writer.writerow(
                    [
                        "'" + str(v) if str(v).lstrip().startswith(("=", "+", "-", "@")) else v
                        for v in [
                            d["number"],
                            d["revision"],
                            d["date"],
                            d["customer_name"],
                            d["total"],
                            row["status"],
                        ]
                    ]
                )
        return Response(
            stream.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="propostas.csv"'},
        )

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "mode": "local",
            "external_connections": reference_source is not None,
            "external_writes": False,
        }

    @app.get("/api/erp-local/readiness")
    def readiness_report():
        from app.erp_local import readiness

        with erp.connection() as db:
            return readiness.report(db)

    @app.get("/api/erp-local/release-check")
    def release_check():
        from app.erp_local.release import inspect_database

        return inspect_database(erp.database)

    @app.get("/erp")
    def erp_page(request: Request):
        # Same page behind the gate: its files come through the route the proxy lets in.
        html = page_html("/erp", embed=request.query_params.get("embed") == "1")
        # M-258: atrás do portão, a tela pergunta ao DaVinci (/api/auth/me) o nível de quem abre antes
        # de desenhar (static/nivel.js). A marca não abre nada: o portão e as rotas conferem sempre.
        if access.enforced():
            html = html.replace("<body", '<body data-erp-portao="1"', 1)
        return Response(html, media_type="text/html; charset=utf-8")

    @app.get("/")
    def index(request: Request):
        html = page_html(embed=request.query_params.get("embed") == "1")
        return Response(html, media_type="text/html; charset=utf-8")

    from app.erp_local import bling_compat

    app.include_router(bling_compat.router(erp))
    app.mount("/assets", StaticFiles(directory=ASSETS), name="assets")
    app.mount("/erp/assets", StaticFiles(directory=ASSETS), name="erp_assets")
    return app
