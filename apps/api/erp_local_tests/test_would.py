"""Homologação: o que sairia para fora vira uma resposta do que seria feito, sem sair."""

import json

import pytest
from fastapi.testclient import TestClient

from app.erp_local import (
    fiscal_invoices,
    native_ingest,
    recipient_capture,
    store_labels,
    would,
)
from app.erp_local.api import create_app
from app.erp_local.core import ERPError


@pytest.fixture
def homolog(monkeypatch):
    monkeypatch.setenv("ERP_HOMOLOG", "1")


def test_labels_become_pages_saying_what_would_be_printed(erp, homolog, monkeypatch):
    order = {"status": "READY_TO_SHIP", "items": [{"seller_sku": "mala.p", "quantity": 2}]}
    unit = {"261111ABC": {"261111ABC": order}}
    monkeypatch.setattr(native_ingest, "_units", lambda db, channel, store: unit)
    monkeypatch.setattr(store_labels, "reference", lambda db, c, s, n: "SHP-77")
    monkeypatch.setattr(
        recipient_capture, "for_order", lambda db, c, s, n: {"name": "Comprador", "city": "X"}
    )

    def never(**_kw):
        raise AssertionError("a loja não pode ser chamada na homologação")

    monkeypatch.setattr(store_labels, "host_reader", lambda: never)
    pdf, failures = store_labels.batch(
        erp, [{"channel": "shopee", "store": "loja", "number": "261111ABC"}]
    )
    assert pdf.startswith(b"%PDF") and failures == {}
    with erp.connection() as db:
        done = would.listing(db)
    assert done[0]["action"] == "label" and "envio SHP-77" in done[0]["detail"]["would"]
    assert done[0]["detail"]["items"] == ["2 × mala.p"]


def test_a_label_the_store_has_not_arranged_says_why(erp, homolog, monkeypatch):
    monkeypatch.setattr(native_ingest, "_units", lambda db, channel, store: {})
    monkeypatch.setattr(recipient_capture, "for_order", lambda *a: None)

    def not_ready(*_a):
        raise ERPError("label_reference", "A loja ainda não organizou o envio.", 409)

    monkeypatch.setattr(store_labels, "reference", not_ready)
    store_labels.batch(erp, [{"channel": "ml", "store": "loja", "number": "1"}])
    with erp.connection() as db:
        assert would.listing(db)[0]["detail"]["would"].startswith("Não pediria etiqueta")


def test_outside_homologation_labels_still_go_to_the_store(erp, monkeypatch):
    monkeypatch.delenv("ERP_HOMOLOG", raising=False)
    with pytest.raises(ERPError, match="compradores"):
        store_labels.batch(erp, [{"channel": "ml", "store": "loja", "number": "1"}])


def test_sending_a_note_says_what_would_go_to_sefaz(tmp_path, homolog, monkeypatch):
    plan = {"number": 12, "series": 1, "status": "draft", "would": "Assinaria e enviaria."}
    monkeypatch.setattr(would, "invoice_plan", lambda db, identifier: plan)

    def never(*_a, **_k):
        raise AssertionError("a SEFAZ não pode ser chamada na homologação")

    monkeypatch.setattr(fiscal_invoices, "transmit", never)
    client = TestClient(create_app(tmp_path / "erp.sqlite3"), base_url="http://localhost")
    reply = client.post(
        "/api/erp-local/fiscal/invoices/nota-1/transmit", headers={"X-ERP-Local": "1"}
    )
    assert reply.status_code == 200
    assert reply.json() == {
        "id": "nota-1",
        "status": "draft",
        "would": True,
        "message": "Assinaria e enviaria.",
    }
    state = client.get("/api/erp-local/state").json()
    assert state["would"][0]["target"] == "NF 12/1"


def test_a_sale_the_store_has_not_released_has_no_label_yet(erp, homolog, monkeypatch):
    unit = {"9": {"9": {"status": "UNPAID", "items": []}}}
    monkeypatch.setattr(native_ingest, "_units", lambda db, channel, store: unit)
    monkeypatch.setattr(recipient_capture, "for_order", lambda *a: None)
    store_labels.batch(erp, [{"channel": "shopee", "store": "loja", "number": "9"}])
    with erp.connection() as db:
        text = would.listing(db)[0]["detail"]["would"]
    assert text.startswith("Não pediria etiqueta: a conta ainda não liberou o envio")
    assert "UNPAID" in text


def test_homologation_adopts_a_company_without_technical_and_the_note_omits_it(erp, homolog):
    from app.erp_local import multi_company, nfe_xml

    with erp.connection() as db:
        db.executescript(multi_company.SCHEMA)
    candidate = {
        "cnpj": "11222333000181",
        "name": "Empresa da loja",
        "fantasy": "",
        "ie": "123456789012",
        "crt": "1",
        "address": {
            "street": "Rua A",
            "number": "1",
            "complement": "",
            "district": "Centro",
            "city_code": "3550308",
            "city": "São Paulo",
            "uf": "SP",
            "zip": "01001000",
            "phone": "",
        },
        "series": 2,
        "last_number": 41,
        "notes_30_days": 3,
        "last_note_on": "2026-11-10",
    }
    erp.command("cand", "fiscal.candidates.load", {"rows": [candidate]})
    erp.command("adopt", "fiscal.company.adopt", {"cnpj": "11222333000181"})
    with erp.connection() as db:
        company = db.execute("SELECT data FROM fiscal_companies").fetchone()[0]
    assert '"technical":{}' in company and '"next_number":42' in company
    from erp_local_tests.test_nfe import spec_for

    spec = {**spec_for(), "technical": {}}
    assert "infRespTec" not in nfe_xml.build(spec)["xml"]
    assert "infRespTec" in nfe_xml.build(spec_for())["xml"]


def test_outside_homologation_the_technical_contact_is_still_required(erp, monkeypatch):
    from app.erp_local import multi_company

    monkeypatch.delenv("ERP_HOMOLOG", raising=False)
    with erp.connection() as db:
        db.executescript(multi_company.SCHEMA)
        db.execute(
            "INSERT INTO fiscal_company_candidates VALUES ('11222333000181','{}','2026-11-10')"
        )
    with pytest.raises(ERPError, match="responsável técnico"):
        erp.command("adopt", "fiscal.company.adopt", {"cnpj": "11222333000181"})


def test_invoice_plan_reads_value_cfop_and_destination_from_the_note(erp, homolog):
    from app.erp_local import fiscal_invoices as fi

    with erp.connection() as db:
        db.executescript(fi.SCHEMA)
        db.execute(
            "INSERT INTO fiscal_companies VALUES ('c1',1,?,?)",
            ('{"name":"Empresa","cnpj":"11222333000181","address":{"uf":"SP"}}', erp.now()),
        )
        xml = (
            "<NFe><det><prod><CFOP>6102</CFOP></prod></det>"
            "<dest><enderDest><UF>MG</UF></enderDest></dest></NFe>"
        )
        db.execute(
            "INSERT INTO fiscal_invoices VALUES "
            "('n1','o1','c1',2,1004,'k','draft',1,?,?,NULL,NULL,?)",
            ('{"total":"1094.74","recipient":"Comprador"}', xml, erp.now()),
        )
        plan = would.invoice_plan(db, "n1")
    assert plan["recipient"] == "Comprador" and plan["cfops"] == ["6102"]
    assert "R$ 1094.74, CFOP 6102, para MG, à SEFAZ de SP" in plan["would"]


def _reference(erp, links, products, stores):
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL,"
            " search TEXT NOT NULL, PRIMARY KEY(kind,id))"
        )
        for kind, rows in (("links", links), ("products", products), ("integrations", stores)):
            for row in rows:
                db.execute(
                    "INSERT INTO reference_rows VALUES (?,?,?,'')",
                    (kind, str(row["id"]), json.dumps(row)),
                )


def test_stock_and_price_sync_say_what_each_listing_would_get(erp, homolog):
    _reference(
        erp,
        links=[
            {
                "id": 1,
                "product_id": 10,
                "integration_id": "s1",
                "platform": "shopee",
                "external_id": "A1",
                "variation_id": "",
                "stock": 7,
                "price": "99.90",
            },
            {
                "id": 2,
                "product_id": 11,
                "integration_id": "s1",
                "platform": "shopee",
                "external_id": "A2",
                "variation_id": "",
                "stock": 0,
                "price": "10.00",
            },
        ],
        products=[
            {
                "id": 10,
                "sku": "demo.aparelho",
                "stock": 7,
                "situacao": "A",
                "bling_product_id": None,
            },
            {"id": 11, "sku": "fora.do.erp", "stock": 3, "situacao": "A", "bling_product_id": None},
        ],
        stores=[{"id": "s1", "name": "Loja teste", "archived_at": None, "vacation_mode": False}],
    )
    # M-490 (05/12/2026): a price stored before the cleanup and a cost: neither is sent.
    with erp.connection() as db:
        db.execute("INSERT OR REPLACE INTO product_pricing VALUES ('demo.aparelho','1.00','80')")
    stock = would.stock_sync(erp)
    assert stock["would"] and "Mandaria o estoque do ERP a 2 anúncios" in stock["message"]
    price = would.price_sync(erp)
    assert price["message"] == (
        "Mandaria o preço de cadastro do ERP a 0 anúncios: o produto não tem mais preço próprio."
        " Sem preço no ERP: 2. Nada foi enviado às contas."
    )
    assert price["csv"] == "/api/erp-local/homolog/plans/price.csv"
    with erp.connection() as db:
        csv_text = would.plan_csv(db, "price")
        actions = [w["action"] for w in would.listing(db)]
        stored = db.execute("SELECT price,cost_price FROM product_pricing").fetchall()
        assert [tuple(row) for row in stored] == [("1.00", "80")]
    assert csv_text == ""  # the list to download is empty: no listing would get a price
    assert actions[:2] == ["price", "stock"]


def test_sync_routes_exist_only_in_homologation(tmp_path, monkeypatch):
    monkeypatch.delenv("ERP_HOMOLOG", raising=False)
    client = TestClient(create_app(tmp_path / "erp.sqlite3"), base_url="http://localhost")
    reply = client.post("/api/erp-local/homolog/stock-sync", headers={"X-ERP-Local": "1"})
    assert reply.status_code == 409


def test_a_prepared_note_gets_a_danfe_marked_without_fiscal_value(tmp_path):
    from app.erp_local import fiscal_invoices as fi
    from app.erp_local import nfe_xml
    from app.erp_local.danfe_draw import gerar_pdf
    from erp_local_tests.test_nfe import spec_for

    built = nfe_xml.build(spec_for())
    pdf = gerar_pdf(built["xml"].encode())
    assert pdf.startswith(b"%PDF")
    import pymupdf

    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        text = document[0].get_text()
    assert "SEM VALOR FISCAL" in text

    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    with erp.connection() as db:
        db.executescript(fi.SCHEMA)
        db.execute("INSERT INTO fiscal_companies VALUES ('c1',1,'{}',?)", (erp.now(),))
        db.execute(
            "INSERT INTO fiscal_invoices VALUES "
            "('n1','o1','c1',1,7,?,'draft',1,'{}',?,NULL,NULL,?)",
            (built["key"], built["xml"], erp.now()),
        )
    client = TestClient(app, base_url="http://localhost")
    reply = client.get("/api/erp-local/fiscal/invoices/n1/danfe")
    assert reply.status_code == 200 and reply.content.startswith(b"%PDF")
    assert client.get("/api/erp-local/fiscal/invoices/nada/danfe").status_code == 404


def _store_order(erp, external="2000013912345678"):
    from test_core import run

    identifier = run(
        erp,
        "order.import",
        {
            "channel": "ml",
            "store": "loja-ml",
            "external_id": external,
            "depot": "geral",
            "items": [{"sku": "demo.kit", "quantity": "1", "unit_price": "10.00"}],
        },
    )["id"]
    return identifier


def _invoice_and_tracking(erp, identifier):
    from test_core import run

    run(erp, "logistics.prepare", {"id": identifier, "service": "Mercado Envios"})
    with erp.connection() as db:
        db.executescript(fiscal_invoices.SCHEMA)
        company = {"cnpj": "11222333000181", "name": "Empresa teste", "address": {"uf": "SP"}}
        db.execute(
            "INSERT INTO fiscal_companies VALUES ('emp',1,?,'2026-11-23')", (json.dumps(company),)
        )
        db.execute(
            "INSERT INTO fiscal_invoices(id,order_id,company_id,series,number,access_key,status,"
            "version,data,xml,updated_at) VALUES ('nf1',?,'emp',1,321,?,'authorized',1,'{}','',"
            "'2026-11-23')",
            (identifier, "3" * 44),
        )
        data = json.loads(
            db.execute("SELECT data FROM logistics_shipments WHERE id=?", (identifier,)).fetchone()[
                0
            ]
        )
        db.execute(
            "UPDATE logistics_shipments SET data=? WHERE id=?",
            (json.dumps({**data, "tracking_code": "BR123456789"}), identifier),
        )


def test_store_data_says_what_the_store_would_get_and_sends_nothing(erp, homolog):
    bare = _store_order(erp, "2000000000000001")
    full = _store_order(erp)
    _invoice_and_tracking(erp, full)
    reply = would.store_data(erp, [full, bare, full])
    assert reply["would"] is True and len(reply["plans"]) == 2
    told = {p["order"]: p["would"] for p in reply["plans"]}
    assert told[full] == (
        "Mandaria à Mercado Livre (loja-ml), na venda 2000013912345678, "
        f"a NF-e 321/1 (chave {'3' * 44}) e o rastreio BR123456789."
    )
    assert told[bare].startswith("Nada a mandar à Mercado Livre na venda 2000000000000001")
    with erp.connection() as db:
        kept = would.listing(db)
    assert {k["action"] for k in kept} == {"store_data"}
    assert kept[0]["name"] == "Dados para a loja virtual"
    with pytest.raises(ERPError):
        would.store_data(erp, [])


def test_dispatch_in_homologation_records_the_store_notice_only(tmp_path, homolog):
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    identifier = _store_order(erp)
    _invoice_and_tracking(erp, identifier)
    with erp.connection() as db:
        db.execute("UPDATE logistics_shipments SET stage='packed' WHERE id=?", (identifier,))
    client = TestClient(app, base_url="http://localhost")
    headers = {"X-ERP-Local": "1"}
    reply = client.post(
        "/api/erp-local/commands",
        json={
            "operation_key": "despacho-1",
            "kind": "logistics.dispatch",
            "payload": {"id": identifier, "proof": "Comprovante local"},
        },
        headers=headers,
    )
    assert reply.status_code == 200, reply.text
    state = client.get("/api/erp-local/state").json()
    notices = [w for w in state["would"] if w["action"] == "dispatch"]
    assert [n["detail"]["would"] for n in notices] == [
        "Avisaria à Mercado Livre (loja-ml) que a venda 2000013912345678 saiu, "
        "com o rastreio BR123456789."
    ]
    # The route exists only in homologation.
    assert (
        client.post(
            "/api/erp-local/homolog/store-data", json={"ids": [identifier]}, headers=headers
        ).json()["plans"][0]["order"]
        == identifier
    )


def test_store_data_route_is_refused_outside_homologation(tmp_path, monkeypatch):
    monkeypatch.delenv("ERP_HOMOLOG", raising=False)
    client = TestClient(create_app(tmp_path / "erp.sqlite3"), base_url="http://localhost")
    reply = client.post(
        "/api/erp-local/homolog/store-data", json={"ids": ["x"]}, headers={"X-ERP-Local": "1"}
    )
    assert reply.status_code == 409
