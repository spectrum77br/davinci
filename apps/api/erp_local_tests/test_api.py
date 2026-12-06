import csv
import io
import json
from uuid import uuid4

from fastapi.testclient import TestClient

from app.erp_local.api import create_app


def client(tmp_path):
    return TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765")


def test_serves_ui_and_local_health(tmp_path):
    with client(tmp_path) as c:
        assert "<title>DaVinci ERP</title>" in c.get("/").text
        behind = c.get("/erp").text
        assert 'href="/erp/assets/style.css?v=' in behind and 'class="brand" href="/erp"' in behind
        assert c.get("/api/health").json()["external_connections"] is False
        assert c.get("/assets/app.js").status_code == 200
        assert c.get("/assets/style.css").status_code == 200


def test_screen_files_are_named_by_content_and_kept_by_the_browser(tmp_path):
    """01/12/2026: every opening of Pedidos 2 downloaded the 36 scripts again (5.2 s). The page
    names each file with a hash of its content and only a file asked with its current hash may be
    kept; the data and the page itself are never kept."""
    import re

    from app.erp_local import api

    with client(tmp_path) as c:
        page = c.get("/erp")
        assert page.headers["cache-control"] == "no-store", "the page itself is always read again"
        files = re.findall(r'(?:src|href)="(/erp/assets/[^"]+)"', page.text)
        scripts = [f for f in files if ".js?" in f]
        assert len(scripts) == len(re.findall(r"<script src=", page.text)) >= 30
        assert all(re.fullmatch(r"/erp/assets/[\w./-]+\?v=[0-9a-f]{16}", f) for f in files), files
        assert '"/assets/' not in page.text, "behind the gate every file comes through /erp"
        # The local page names them the same way, through /assets.
        local = re.findall(r'src="(/assets/[^"]+)"', c.get("/").text)
        assert [f.replace("/assets/", "/erp/assets/") for f in local if ".js?" in f] == scripts
        kept = "private, max-age=31536000, immutable"
        for address in (scripts[0], scripts[-1], local[0], files[0]):
            reply = c.get(address)
            assert reply.status_code == 200 and reply.headers["cache-control"] == kept, address
        name = scripts[0].split("?")[0]
        assert c.get(name).headers["cache-control"] == "no-store", "without the hash: not kept"
        assert c.get(name + "?v=0000000000000000").headers["cache-control"] == "no-store"
        assert c.get("/erp/assets/nao-existe.js?v=1").headers["cache-control"] == "no-store"
        # Logos, asked by the scripts without a hash: a day. Data: never.
        logo = c.get("/erp/assets/logos/mercado-livre.png")
        assert logo.status_code == 200 and logo.headers["cache-control"] == "private, max-age=86400"
        assert c.get("/api/erp-local/state").headers["cache-control"] == "no-store"
        assert c.get("/api/health").headers["cache-control"] == "no-store"
    # A changed file gets another name; nothing outside the static folder has one.
    assert api.asset_version("app.js") == api.asset_version("app.js")
    assert api.asset_version("../api.py") is None and api.asset_version("nao-existe.js") is None


def test_inside_davinci_the_page_comes_without_the_opening_and_already_waiting(tmp_path):
    """01/12/2026 (owner: "aparecer direto as tabelas em pedidos e produtos sem a animação do
    davinci erp de entrada"): with ?embed=1 the page has no opening animation, is already marked
    as embedded and shows the frame "Carregando…" until the screen draws. Alone it stays as it
    was."""
    with client(tmp_path) as c:
        for address in ("/erp?embed=1", "/?embed=1"):
            framed = c.get(address).text
            assert "abertura" not in framed and "DaVinci <span>ERP</span>" not in framed
            assert '<body class="embedded">' in framed
            assert '<div class="p2-frame embed-espera">Carregando…</div>' in framed
            assert framed.rstrip().endswith("</body>\n</html>") and "navigation.js?v=" in framed
        for address in ("/erp", "/", "/erp?embed=0"):
            alone = c.get(address).text
            assert '<div class="abertura" id="abertura"' in alone and "<body>" in alone
            assert "embed-espera" not in alone
            assert '<main id="content" aria-label="Conteúdo do ERP"></main>' in alone


def test_the_page_may_call_only_this_site_and_the_flex_carrier(tmp_path):
    """02/12/2026 (Produtos 2 › Flex › Pedidos Flex): the Flex carrier's public tracking answers
    browsers and refuses the server, so the page asks it. It is the ONLY other site the screens may
    call; scripts, styles, forms and frames stay limited to this site."""
    with client(tmp_path) as c:
        for address in ("/erp?embed=1", "/assets/app.js", "/api/erp-local/state"):
            policy = dict(
                part.strip().split(" ", 1)
                for part in c.get(address).headers["Content-Security-Policy"].split(";")
            )
            assert policy["connect-src"] == "'self' https://tracken.app.br"
            assert policy["default-src"] == policy["script-src"] == policy["style-src"] == "'self'"
            assert policy["frame-ancestors"] == policy["form-action"] == "'self'"


def test_stock_allocation_read_does_not_mutate_and_cross_origin_is_refused(tmp_path):
    from test_core import run
    from test_stock_allocation import sale

    with client(tmp_path) as c:
        erp = c.app.state.erp
        run(erp, "demo.seed", {})
        identifier = sale(erp)
        before = erp.snapshot()
        url = f"/api/erp-local/orders/{identifier}/stock-allocation"
        response = c.get(url)
        assert response.status_code == 200 and response.json()["version"] == 1
        assert response.json()["items"][0]["commercial_sku"] == "a.ci+f.ci"
        assert c.get(url, headers={"Origin": "https://evil.invalid"}).status_code == 403
        assert erp.snapshot() == before


def test_local_command_and_snapshot(tmp_path):
    with client(tmp_path) as c:
        r = c.post(
            "/api/erp-local/commands",
            json={"operation_key": str(uuid4()), "kind": "demo.seed", "payload": {}},
            headers={"X-ERP-Local": "1"},
        )
        assert r.status_code == 200
        assert len(c.get("/api/erp-local/state").json()["products"]) == 3


def test_cross_origin_commands_are_rejected(tmp_path):
    with client(tmp_path) as c:
        r = c.post(
            "/api/erp-local/commands",
            json={"operation_key": "x", "kind": "demo.seed"},
            headers={"X-ERP-Local": "1", "Origin": "https://example.com"},
        )
        assert r.status_code == 403 and r.json()["code"] == "foreign_origin"
        assert c.get("/api/erp-local/state").json()["products"] == []


def test_browser_form_posts_without_local_header_are_rejected(tmp_path):
    with client(tmp_path) as c:
        assert (
            c.post(
                "/api/erp-local/commands", json={"operation_key": "x", "kind": "demo.seed"}
            ).status_code
            == 403
        )


def test_external_actions_and_tokens_are_not_accepted(tmp_path):
    with client(tmp_path) as c:
        headers = {"X-ERP-Local": "1"}
        r = c.post(
            "/api/erp-local/commands",
            json={"operation_key": "x", "kind": "bling.publish", "payload": {}},
            headers=headers,
        )
        assert r.status_code == 422
        assert r.json()["code"] == "unsupported_command"
        assert (
            c.post(
                "/api/erp-local/commands",
                json={"operation_key": "y", "kind": "demo.seed", "access_token": "synthetic"},
                headers=headers,
            ).status_code
            == 422
        )


def test_oversized_payload_is_rejected_before_execution(tmp_path):
    with client(tmp_path) as c:
        r = c.post(
            "/api/erp-local/commands",
            json={"operation_key": "x", "kind": "demo.seed", "payload": {"x": "a" * 256001}},
            headers={"X-ERP-Local": "1"},
        )
        assert r.status_code == 413


def test_logistics_upload_download_and_origin_protection(tmp_path):
    from test_logistics import packed, prepared

    with client(tmp_path) as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        identifier = packed(erp, prepared(erp))
        raw = b"^XA^FDTESTE SEM POSTAGEM^FS^XZ"
        url = f"/api/erp-local/logistics/{identifier}/labels?format=zpl"
        assert c.post(url, content=raw).status_code == 403
        assert (
            c.post(
                url, content=raw, headers={"X-ERP-Local": "1", "Origin": "https://example.com"}
            ).status_code
            == 403
        )
        response = c.post(url, content=raw, headers={"X-ERP-Local": "1"})
        assert response.status_code == 200 and response.json()["verified"] is False
        result = c.get("/api/erp-local/logistics/labels/" + response.json()["id"])
        assert result.content == raw and "attachment" in result.headers["content-disposition"]
        state = c.get("/api/erp-local/state").json()
        assert state["logistics"]["external_writes"] is False
        assert "content" not in state["logistics"]["labels"][0]
        assert (
            c.post(
                url, content=b"x" * (2 * 1024 * 1024 + 1), headers={"X-ERP-Local": "1"}
            ).status_code
            == 413
        )


def test_release_check_and_csv_do_not_execute_commands(tmp_path):
    from test_core import order

    with client(tmp_path) as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        order(erp, external="=SUM(1+1)", store="@formula")
        before = erp.snapshot()
        report = c.get("/api/erp-local/release-check").json()
        assert report["ledger_ok"] and report["production_ready"] is False
        csv = c.get("/api/erp-local/orders.csv")
        assert "'=SUM(1+1)" in csv.text and "'@formula" in csv.text
        assert erp.snapshot() == before


def test_selected_order_print_escapes_customer_and_excludes_other_orders(tmp_path):
    from test_core import order, run

    with client(tmp_path) as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        selected = run(
            erp,
            "order.import",
            {
                "channel": "local",
                "store": "demo",
                "external_id": "P1",
                "depot": "geral",
                "items": [{"sku": "demo.kit", "quantity": "1", "unit_price": "10"}],
                "customer_name": "<script>never()</script>",
                "date": "2026-11-05",
                "expected_date": "2026-11-07",
            },
        )
        order(erp, external="UNSELECTED")
        before = erp.snapshot()
        response = c.get("/api/erp-local/orders/print", params={"ids": selected["id"]})
        assert response.status_code == 200
        assert "&lt;script&gt;never()&lt;/script&gt;" in response.text
        assert "<script>never()" not in response.text and "UNSELECTED" not in response.text
        assert erp.snapshot() == before
        assert c.get("/api/erp-local/orders/print", params={"ids": "absent"}).status_code == 404
        one = f"/api/erp-local/orders/{selected['id']}/print"
        detail = c.get(one, params={"mode": "detail"})
        receipt = c.get(one, params={"mode": "receipt"})
        assert detail.status_code == 200 and "Pedido de venda" in detail.text
        assert "demo.kit" in detail.text and "&lt;script&gt;" in detail.text
        assert receipt.status_code == 200 and "Comprovante do pedido" in receipt.text
        assert c.get(one, params={"mode": "carne"}).status_code == 404


def test_purchase_exports_preserve_selection_escape_content_and_do_not_post_effects(tmp_path):
    from test_purchase_documents import purchase

    with client(tmp_path) as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        selected, _ = purchase(
            erp,
            supplier="=FORMULA",
            notes="<script>never()</script>",
            internal_notes="PRIVATE-INTERNAL-NOTE",
            purchase_order="@formula",
        )
        purchase(erp, "OTHER-UNSELECTED", supplier="Outro fornecedor")
        before = erp.snapshot()
        output = c.get("/api/erp-local/purchases/print", params={"ids": selected["id"]})
        assert output.status_code == 200
        assert "&lt;script&gt;never()&lt;/script&gt;" in output.text
        assert "<script>never()" not in output.text
        assert "PRIVATE-INTERNAL-NOTE" not in output.text and "OTHER-UNSELECTED" not in output.text
        assert "05/11/2026" in output.text and "R$ 20,00" in output.text
        assert "Situação: Em aberto" in output.text
        csv = c.get("/api/erp-local/purchases.csv")
        assert "'=FORMULA" in csv.text and "'@formula" in csv.text
        assert c.get("/api/erp-local/purchases/print", params={"ids": "absent"}).status_code == 404
        assert erp.snapshot() == before


def test_stock_history_reconstructs_balance_per_depot_without_business_writes(tmp_path):
    from test_core import run

    with client(tmp_path) as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        run(
            erp,
            "stock.transfer",
            {
                "sku": "demo.aparelho",
                "depot": "geral",
                "destination": "retornos",
                "quantity": "2",
                "reason": "Transferência local",
            },
        )
        before = erp.snapshot()
        geral = c.get(
            "/api/erp-local/stock-movements", params={"sku": "demo.aparelho", "depot": "geral"}
        ).json()
        retornos = c.get(
            "/api/erp-local/stock-movements", params={"sku": "demo.aparelho", "depot": "retornos"}
        ).json()
        all_depots = c.get("/api/erp-local/stock-movements", params={"sku": "demo.aparelho"}).json()
        assert float(geral["items"][0]["balance"]) == 6
        assert float(retornos["items"][0]["balance"]) == 2
        assert float(all_depots["items"][0]["balance"]) == 8
        assert erp.snapshot() == before
        assert c.get("/api/erp-local/stock-movements", params={"sku": "unknown"}).status_code == 404


def test_channel_intake_is_local_simulation_and_rejects_foreign_origin(tmp_path):
    from test_channels import event

    with client(tmp_path) as c:
        headers = {"X-ERP-Local": "1"}
        c.post(
            "/api/erp-local/commands",
            json={"operation_key": "seed", "kind": "demo.seed", "payload": {}},
            headers=headers,
        )
        response = c.post("/api/erp-local/channels/events", json=event(), headers=headers)
        assert response.status_code == 200 and response.json()["source"] == "simulation"
        assert c.get("/api/erp-local/state").json()["channels"]["external_writes"] is False
        assert (
            c.post(
                "/api/erp-local/channels/events",
                json=event(),
                headers={**headers, "Origin": "https://example.com"},
            ).status_code
            == 403
        )
        assert (
            c.post("/api/erp-local/channels/publish", json={}, headers=headers).status_code == 404
        )


def test_app_start_recovers_durable_unprocessed_receipts(tmp_path, monkeypatch):
    from test_channels import event

    database = tmp_path / "restart.sqlite3"
    application = create_app(database)
    application.state.erp.command("seed", "demo.seed", {})
    flow = application.state.channels

    def interrupted(_identifier):
        raise RuntimeError("interrupted")

    monkeypatch.setattr(flow, "process", interrupted)
    import pytest

    with pytest.raises(RuntimeError):
        flow.receive(event())
    with TestClient(create_app(database), base_url="http://127.0.0.1:8765") as c:
        state = c.get("/api/erp-local/state").json()
        assert state["channels"]["inbox_counts"] == {"processed": 1}
        assert len(state["orders"]) == 1


def test_stock_entry_keeps_the_purchase_price_in_the_history(tmp_path):
    from app.erp_local.core import LocalERP

    database = tmp_path / "price.sqlite3"
    erp = LocalERP(database)
    erp.command("seed", "demo.seed", {})
    erp.command(
        "e1",
        "stock.post",
        {
            "sku": "demo.aparelho",
            "depot": "geral",
            "type": "E",
            "quantity": "2",
            "reason": "compra",
            "unit_cost": "40",
            "purchase_price": "38.5",
        },
    )
    with TestClient(create_app(database), base_url="http://127.0.0.1:8765") as c:
        items = c.get("/api/erp-local/stock-movements", params={"sku": "demo.aparelho"}).json()[
            "items"
        ]
    entry = next(i for i in items if i["reason"] == "compra")
    assert entry["purchase_price"] == "38.5" and float(entry["unit_cost"]) == 40


def test_screen_state_sends_light_products_and_the_editor_asks_for_the_whole_one(tmp_path):
    from test_core import run

    with client(tmp_path) as c:
        run(c.app.state.erp, "demo.seed", {})
        # M-228 (02/12/2026): the Real dimensions go in the light product too, for the Produtos 2
        # list's Dimensões column and filter.
        dims = {"length_cm": "20", "width_cm": "15", "height_cm": "8", "gross_weight_kg": "0.5"}
        run(c.app.state.erp, "product.update", {"sku": "demo.aparelho", "version": 0, "data": dims})
        state = c.get("/api/erp-local/state").json()
        product = next(p for p in state["products"] if p["sku"] == "demo.aparelho")
        assert product["light"] is True and product["balances"]
        assert set(product["details"]) <= {
            "version",
            "status",
            "gtin",
            "unit",
            "length_cm",
            "width_cm",
            "height_cm",
            "gross_weight_kg",
        }
        assert set(product.get("tax", {}).get("data", {})) <= {"ncm"}  # M-489: sem item_type
        assert "history" not in product.get("structure", {})
        full = c.get("/api/erp-local/products/demo.aparelho/full").json()
        assert "light" not in full and full["sku"] == "demo.aparelho"
        assert len(full["details"]) > len(product["details"]) and "history" not in product
        assert full["balances"] == product["balances"]
        # Same value and text as /full ("20.000" = 20 cm).
        assert {k: product["details"][k] for k in dims} == {k: full["details"][k] for k in dims}
        assert product["details"]["length_cm"] == full["details"]["length_cm"] == "20.000"
        assert c.get("/api/erp-local/products/nao.existe/full").status_code == 404


def test_m488_full_product_state_and_csv_come_without_the_removed_fields(tmp_path):
    """(b) GET (state and /full) and the products CSV without the 23 fields that left the
    product, also for a row stored before M-488; the columns that stay keep their names."""
    from test_core import run

    from app.erp_local import product_details
    from app.erp_local.core import dumps

    with client(tmp_path) as c:
        erp = c.app.state.erp
        run(erp, "demo.seed", {})
        run(
            erp,
            "product.update",
            {
                "sku": "demo.aparelho",
                "version": 0,
                "data": {"name": "Aparelho", "unit": "UN", "gtin": "4006381333931"},
                "tax": {"version": 0, "data": {"ncm": "85171300"}, "reason": "teste"},
            },
        )
        with erp.connection() as db:
            stored = db.execute("SELECT data FROM product_details WHERE sku='demo.aparelho'")
            old = {
                **json.loads(stored.fetchone()[0]),
                "brand": "Marca",
                "net_weight_kg": "0.400",
                "gross_weight_kg": "0.450",
                "tags": ["Azul"],
                "stock_min": "2.000",
                "dimension_unit": "mm",
            }
            db.execute("UPDATE product_details SET data=? WHERE sku='demo.aparelho'", (dumps(old),))
        full = c.get("/api/erp-local/products/demo.aparelho/full").json()
        assert set(full["details"]) == {"version", *product_details.DETAIL_FIELDS}
        state = c.get("/api/erp-local/state").json()
        light = next(p for p in state["products"] if p["sku"] == "demo.aparelho")
        assert not set(light["details"]) & product_details.REMOVED_FIELDS
        answer = c.get("/api/erp-local/products.csv")
        assert answer.status_code == 200
        rows = list(csv.reader(io.StringIO(answer.content.decode("utf-8-sig")), delimiter=";"))
        assert rows[0] == [
            "Código",
            "Descrição",
            "Tipo",
            "Situação",
            "Unidade",
            "Custo inicial",  # M-490 (05/12/2026): sem a coluna "Preço próprio"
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
        line = dict(zip(rows[0], next(r for r in rows[1:] if r[0] == "demo.aparelho"), strict=True))
        assert line["Descrição"] == "Aparelho" and line["Situação"] == "active"
        assert line["GTIN"] == "4006381333931" and line["Peso bruto"] == "0.450"
        assert line["NCM"] == "85171300" and line["Unidade"] == "UN"
        assert all(len(r) == len(rows[0]) for r in rows)


def test_m489_full_state_and_csv_come_without_the_12_fiscal_fields(tmp_path):
    """(d) GET (state and /full) and the products CSV without CEST and the other 11 fiscal fields,
    also for a sheet stored before M-489 (with values in them); NCM and Origem as before."""
    from test_core import run

    from app.erp_local import product_tax
    from app.erp_local.core import dumps

    with client(tmp_path) as c:
        erp = c.app.state.erp
        run(erp, "demo.seed", {})
        run(
            erp,
            "product.tax.save",
            {
                "sku": "demo.aparelho",
                "version": 0,
                "data": {"ncm": "85171300", "origin": "1"},
                "reason": "teste",
            },
        )
        old = {
            "ncm": "85171300",
            "origin": "1",
            "cest": "2106400",
            "item_type": "00",
            "approximate_tax_percent": "12.5000",
            "additional_info": "Informação",
        }
        with erp.connection() as db:
            db.execute("UPDATE product_tax SET data=? WHERE sku='demo.aparelho'", (dumps(old),))
        full = c.get("/api/erp-local/products/demo.aparelho/full").json()
        assert full["tax"]["data"] == {"ncm": "85171300", "origin": "1"}
        state = c.get("/api/erp-local/state").json()
        light = next(p for p in state["products"] if p["sku"] == "demo.aparelho")
        assert light["tax"] == {"data": {"ncm": "85171300"}}
        history = c.get("/api/erp-local/products/demo.aparelho/tax/history").json()["history"]
        assert all(not set(r["data"]) & product_tax.REMOVED_FIELDS for r in history)
        answer = c.get("/api/erp-local/products.csv")
        assert answer.status_code == 200
        rows = list(csv.reader(io.StringIO(answer.content.decode("utf-8-sig")), delimiter=";"))
        assert "CEST" not in rows[0] and rows[0][-2:] == ["NCM", "Origem"]
        line = dict(zip(rows[0], next(r for r in rows[1:] if r[0] == "demo.aparelho"), strict=True))
        assert line["NCM"] == "85171300" and line["Origem"] == "1"
        assert "2106400" not in answer.content.decode("utf-8-sig")
        assert all(len(r) == len(rows[0]) for r in rows)


def test_consulta_state_skips_the_hidden_events_page(tmp_path, monkeypatch):
    with client(tmp_path) as c:
        assert c.get("/api/erp-local/state").json()["channels"] is not None
        monkeypatch.setenv("ERP_CONSULTA", "1")
        state = c.get("/api/erp-local/state").json()
        assert state["consulta"]["active"] is True and state["channels"] is None


def test_m258_behind_the_gate_the_page_says_so_and_asks_davinci_the_level(tmp_path, monkeypatch):
    """M-258 (02/12/2026): behind the gate (ERP_TRUST_PROXY=1) the /erp page carries
    data-erp-portao="1", so the screen asks DaVinci (/api/auth/me) who may see what before drawing
    (static/nivel.js, the first script). The local page and the ungated one stay as they were."""
    import re

    with client(tmp_path) as c:
        assert "data-erp-portao" not in c.get("/erp").text
        monkeypatch.setenv("ERP_TRUST_PROXY", "1")
        for address in ("/erp", "/erp?embed=1"):
            page = c.get(address).text
            assert page.count('data-erp-portao="1"') == 1
            assert re.search(r'<body data-erp-portao="1"( class="embedded")?>', page), address
        assert "data-erp-portao" not in c.get("/").text
        scripts = re.findall(r'<script src="/erp/assets/([\w.-]+)\?', c.get("/erp").text)
        assert scripts[0] == "nivel.js", "nivel.js runs before any other script asks the server"


def test_m540_stock_movements_bring_the_orders_reservation_in_a_window_of_its_own(
    tmp_path, monkeypatch
):
    """M-540 (06/12/2026): each line of the reservation by the orders (physical 0) comes with its
    order (the "V" on the screen) and how much it reserved or let go, in a window of its own: a day
    of orders never pushes the Entradas and Saídas out of the last 100. "Reservado em" comes from
    the book, and Bling's copied Reservado is not shown while the book has it."""
    from test_reserva_pedidos import Davinci, ligar, produto, rodar

    from app.erp_local import bling_mirror

    monkeypatch.delenv("ERP_ESTOQUE_PONTE", raising=False)
    with client(tmp_path) as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        produto(erp, "a1", 5)
        with erp.connection() as db:
            db.executescript(bling_mirror.SCHEMA)
            db.execute("INSERT INTO bling_mirror_stock VALUES ('a1','4','1','2026-12-07 10:00')")
            db.commit()

        def history():
            reply = c.get("/api/erp-local/stock-movements", params={"sku": "a1"})
            assert reply.status_code == 200, reply.text
            return reply.json()

        # Key off: as before (the copied balance, no reservation lines, nothing new per line).
        before = history()
        assert before["bling"]["reserved"] == "1" and before["reserving"] == []
        assert [i["reason"] for i in before["items"]] and all(
            "reserva" not in i and "pedido" not in i for i in before["items"]
        )

        ligar(erp)
        dv = Davinci()
        for n in range(1, 106):
            dv.pedido(n, "6", numero=str(312000 + n))
        rodar(erp, dv)
        dv.troca(1, 6, 15)  # Em aberto → Em andamento: Retornar reserva
        rodar(erp, dv)
        data = history()
        assert data["total"] == 107  # the entry, 105 reservations and the one that left
        reserva = [i for i in data["items"] if "reserva" in i]
        assert len(reserva) == 100 and len(data["items"]) == 101
        entry = data["items"][-1]
        assert (entry["physical_delta"], "reserva" in entry) == ("5", False), "the entry stays"
        assert [i["id"] for i in data["items"]] == sorted(
            (i["id"] for i in data["items"]), reverse=True
        )
        last = data["items"][0]
        assert (last["pedido"], last["reserva"], last["physical_delta"]) == ("312001", "-1", "0")
        assert last["reason"] == "Reserva pedido 312001 saiu: Em aberto → Em andamento"
        assert (reserva[1]["pedido"], reserva[1]["reserva"]) == ("312105", "1")
        assert reserva[1]["reason"] == "Reserva pedido 312105"
        # The totals stay by the physical only; "Reservado em" = the book's live orders, newest
        # first; Bling's copied Reservado is not this one.
        assert (data["entries"], data["exits"]) == ("5", "0")
        assert data["bling"] is None
        assert len(data["reserving"]) == 104
        assert data["reserving"][:2] == [
            {"number": "312105", "quantity": "1"},
            {"number": "312104", "quantity": "1"},
        ]
        assert {"number": "312001", "quantity": "1"} not in data["reserving"]


def test_m540_the_correction_lines_say_their_order_and_the_mirror_ones_stay_as_before(tmp_path):
    """M-540: the one-off correction writes one "Reserva pedido N" line per order (with its number
    for the "V") and one "tira o Reservado parado" without an order. The Bling mirror's
    reservation-only line (key off) keeps coming as before: no order, no reservation mark."""
    from test_reserva_pedidos import produto

    from app.erp_local import reserva_pedidos as rp

    with client(tmp_path) as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        produto(erp, "a2", 5)
        erp.command("espelho", "stock.mirror", {"sku": "a2", "physical": "5", "reserved": "3"})
        g = "20261207T113000-ab12cd"
        erp.command(
            f"m540:{g}:zera:a2",
            "stock.reserva.ajuste",
            {"sku": "a2", "alvo": "0", "motivo": rp.MOTIVO_ZERA.format(era="3"), "gravacao": g},
        )
        erp.command(
            f"m540:{g}:a2:77",
            "stock.reserva.correcao",
            {
                "sku": "a2",
                "bling_id": 77,
                "numero": "312635",
                "quantidade": "2",
                "gravacao": g,
                "nasceu_troca": "partida: Em aberto",
            },
        )
        items = c.get("/api/erp-local/stock-movements", params={"sku": "a2"}).json()["items"]
    correcao, zera, espelho = items[:3]
    assert (correcao["pedido"], correcao["reserva"], correcao["reason"]) == (
        "312635",
        "2",
        "Reserva pedido 312635",
    )
    assert (zera["pedido"], zera["reserva"]) == (None, "-3")
    assert zera["reason"] == "M-540: tira o Reservado parado (era 3)"
    assert espelho["reason"] == "Espelho do Bling" and espelho["physical_delta"] in ("0", "0.000")
    assert "reserva" not in espelho and "pedido" not in espelho


def test_m540_the_days_report_route_reads_only_and_always_says_the_key(tmp_path):
    """M-540: GET .../estoque/reserva-pedidos/relatorio gives DaVinci the day's report built by the
    worker's round; without it, 404 still says the key (DaVinci tells "not out" from "off")."""
    from datetime import UTC, datetime

    from test_reserva_pedidos import Davinci, ligar, produto, rodar

    from app.erp_local import reserva_pedidos as rp

    route = "/api/erp-local/estoque/reserva-pedidos/relatorio"
    with client(tmp_path) as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        off = c.get(route, params={"dia": "2026-12-07"})
        assert off.status_code == 404
        assert (off.json()["chave"], off.json()["dia"]) == ("desligada", "2026-12-07")
        assert c.get(route, params={"dia": "07/12/2026"}).status_code == 422
        today = c.get(route).json()
        assert today["dia"] == datetime.now(UTC).date().isoformat() and "relatorio" not in today

        produto(erp, "a1", 5)
        ligar(erp)
        dv = Davinci()
        dv.pedido(1, "6", numero="312001")
        rodar(erp, dv)
        moment = datetime(2026, 12, 7, 10, 55, tzinfo=UTC)
        rp.relatorio_do_dia(erp, "2026-12-07", agora=moment, pasta=tmp_path)
        before = erp.snapshot()
        reply = c.get(route, params={"dia": "2026-12-07"})
        assert reply.status_code == 200, reply.text
        body = reply.json()
        assert (body["chave"], body["dia"]) == ("ligada", "2026-12-07")
        assert body["relatorio"]["texto"].startswith(
            "Reserva pelos pedidos (ERP) 07/12: Reservado 0 → 1"
        )
        assert body["relatorio"]["por_situacao"]["6"]["pedidos"] == 1
        missing = c.get(route, params={"dia": "2026-12-08"})
        assert missing.status_code == 404 and missing.json()["chave"] == "ligada"
        assert erp.snapshot() == before
