"""DaVinci's real Bling client against the own ERP, in process, with no network."""
# ruff: noqa: S105, S106 - Tokens below are synthetic test fixtures.

import asyncio
import hashlib
import hmac
import importlib
import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from test_core import balance, order, run

from app.erp_local import finance
from app.erp_local.api import create_app
from app.erp_local.bling_compat import FIRST_OWN_ID, TOKEN_ENV
from app.erp_local.core import dumps

TOKEN = "synthetic-compat-token"


BASE = "http://127.0.0.1:8765/api/erp-local/bling/v3"


@pytest.fixture
def bling(monkeypatch):
    """The real client file, with only its settings replaced: the same switch used in production."""
    name = "app.services.marketplaces"
    keys = [name, name + ".base", name + ".bling", "app.config"]
    previous = {key: sys.modules.get(key) for key in keys}
    package = ModuleType(name)
    package.__path__ = [str(Path(__file__).parents[1] / "app/services/marketplaces")]
    config = ModuleType("app.config")
    settings = SimpleNamespace(bling_api_base=BASE, bling_api_token=TOKEN)
    config.get_settings = lambda: settings
    monkeypatch.setitem(sys.modules, name, package)
    monkeypatch.setitem(sys.modules, "app.config", config)
    for key in keys[1:3]:
        sys.modules.pop(key, None)
    module = importlib.import_module(name + ".bling")
    yield module
    for key in keys[1:3]:
        if previous[key] is None:
            sys.modules.pop(key, None)


@pytest.fixture
def client(erp, bling, tmp_path, monkeypatch):
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    app = create_app(erp.database)
    original = httpx.AsyncClient

    def transport(**kwargs):
        return original(transport=httpx.ASGITransport(app=app), **kwargs)

    async def no_gate(*_args, **_kwargs):
        return None

    monkeypatch.setattr(bling.httpx, "AsyncClient", transport)
    monkeypatch.setattr(bling, "_acquire_bling_rate_slot", no_gate)
    bling._DEFAULT_DEPOSIT_CACHE.clear()
    # An expired Bling login must not matter once the switch points at the ERP.
    return bling.BlingClient({"access_token": "velho", "expires_at": 1})


def go(awaitable):
    return asyncio.run(awaitable)


def test_requires_the_integration_token(erp, monkeypatch):
    app = create_app(erp.database)
    http = TestClient(app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False)
    assert http.get("/api/erp-local/bling/v3/produtos").status_code == 401
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    headers = {"Authorization": "Bearer outro"}
    assert http.get("/api/erp-local/bling/v3/produtos", headers=headers).status_code == 401
    headers = {"Authorization": "Bearer " + TOKEN}
    assert http.get("/api/erp-local/bling/v3/produtos", headers=headers).status_code == 200
    denied = http.post("/api/erp-local/bling/v3/produtos", json={"codigo": "x", "nome": "y"})
    assert denied.status_code == 401
    assert http.post("/api/erp-local/commands", json={}).status_code == 403


def test_m1007_a_401_with_the_fixed_token_is_not_renewed_and_without_it_renews_as_before(
    bling, monkeypatch
):
    original = httpx.AsyncClient
    sent = []

    def refused(request):
        sent.append(request.headers["Authorization"])
        return httpx.Response(401, json={"error": {"type": "invalid_token"}})

    def transport(**kwargs):
        return original(transport=httpx.MockTransport(refused), **kwargs)

    async def no_gate(*_args, **_kwargs):
        return None

    renewed = []

    async def refresh(self):
        renewed.append(1)

    monkeypatch.setattr(bling.httpx, "AsyncClient", transport)
    monkeypatch.setattr(bling, "_acquire_bling_rate_slot", no_gate)
    monkeypatch.setattr(bling.BlingClient, "refresh", refresh)
    creds = {"access_token": "do-bling", "refresh_token": "rt", "expires_at": 9999999999}
    # The ERP's fixed token: the 401 goes back to the caller, no Bling OAuth is asked.
    answer = go(bling.BlingClient(creds)._request("GET", "/produtos"))
    assert answer.status_code == 401 and renewed == [] and sent == ["Bearer " + TOKEN]
    # Today (no fixed token): renewed once and tried again, as always.
    monkeypatch.setattr(bling.get_settings(), "bling_api_token", "")
    sent.clear()
    answer = go(bling.BlingClient(creds)._request("GET", "/produtos"))
    assert answer.status_code == 401 and renewed == [1] and sent == ["Bearer do-bling"] * 2


def test_catalog_reads_through_the_real_client(erp, client, bling):
    run(
        erp,
        "product.update",
        {
            "sku": "demo.aparelho",
            "version": 0,
            "data": {
                "price": "99.5",
                "cost_price": "40",
                "unit": "UN",
                "brand": "Marca",
                "gtin": "4006381333931",
                "gross_weight_kg": "1.5",
                "width_cm": "30",
                "dimension_unit": "m",
                "stock_min": "2",
                "condition": "new",
            },
        },
    )
    # M-488 (05/12/2026): brand, dimension_unit, stock_min and condition left the product (sent,
    # accepted and not stored); the answer is the one of a product with them empty. M-490: so did
    # the own price (sent, ignored); the answer is the one of a product without price (0.0).
    pages = go(client.list_products_page(pagina=1, limite=2))
    assert len(pages) == 2 and all(p["id"] > FIRST_OWN_ID for p in pages)
    found = go(client.find_active_product_by_sku("demo.aparelho"))
    assert found["sku"] == "demo.aparelho" and found["name"]
    assert go(client.product_exists_by_sku("demo.aparelho")) is True
    assert go(client.product_exists_by_sku("nao.existe")) is False
    assert go(client.cost_by_skus({"demo.aparelho"})) == {"demo.aparelho": 40.0}
    detail = go(client.get_product(found["id"]))
    assert detail["codigo"] == "demo.aparelho" and detail["marca"] == ""
    assert detail["gtin"] == "4006381333931" and detail["pesoBruto"] == 1.5
    assert detail["pesoLiquido"] == 1.5  # the net weight is the gross one
    assert detail["dimensoes"] == {
        "largura": 30.0,
        "altura": 0.0,
        "profundidade": 0.0,
        "unidadeMedida": 1,
    }
    assert detail["condicao"] == 0 and detail["estoque"]["minimo"] == 0.0
    parsed = bling.parse_bling_product(detail)
    assert parsed["sku"] == "demo.aparelho" and parsed["price"] == 0.0 and detail["preco"] == 0.0
    assert parsed["cost_price"] == 40.0
    assert parsed["stock"] == 8 and parsed["situacao"] == "A" and parsed["formato"] == "S"
    assert go(client.test_connection()).ok is True
    before = erp.snapshot()["products"]
    assert go(client.update_price(found["id"], 120)) == {"id": found["id"]}
    assert erp.snapshot()["products"] == before  # M-490: the PATCH of prices changes nothing


# M-488 (05/12/2026): what GET /produtos/{id} answered for a product with each removed field empty.
EMPTY_ANSWER = {
    "volumes": 0,
    "itensPorCaixa": 0.0,
    "tipoProducao": "P",
    "condicao": 0,
    "freteGratis": False,
    "marca": "",
    "descricaoComplementar": "",
    "linkExterno": "",
    "observacoes": "",
    "dataValidade": "0000-00-00",
    "departamento": "",
}
EMPTY_STOCK = {"minimo": 0.0, "maximo": 0.0, "crossdocking": 0, "localizacao": ""}
OLD_BLING_BODY = {
    "marca": "Marca",
    "pesoLiquido": 0.4,
    "volumes": 2,
    "itensPorCaixa": 10,
    "tipoProducao": "T",
    "condicao": 1,
    "freteGratis": True,
    "descricaoComplementar": "<p>Complementar</p>",
    "linkExterno": "https://exemplo.test/p",
    "observacoes": "Nota",
    "dataValidade": "2027-01-31",
    "departamento": "adultoU",
    "estoque": {"minimo": 2, "maximo": 9, "crossdocking": 3, "localizacao": "A1"},
    "dimensoes": {"largura": 0.3, "altura": 0.05, "profundidade": 0.17, "unidadeMedida": 0},
    "midia": {"video": {"url": "https://exemplo.test/v"}},
}


def test_m488_removed_fields_answer_as_empty_never_500_and_old_bodies_are_accepted(
    erp, monkeypatch
):
    """(c) The translator reads, creates and changes products with the old fields in the body
    without a 500; a product not cleaned yet (old row with the 23 fields) answers as empty; the
    net weight is the gross one and the dimensions are in cm."""
    with erp.connection() as db:
        db.execute(
            "INSERT INTO product_details VALUES (?,?,?,?)",
            (
                "demo.aparelho",
                1,
                dumps(
                    {
                        "unit": "UN",
                        "gtin": "",
                        "gtin_tax": "",
                        "status": "active",
                        "height_cm": "5.000",
                        "width_cm": "9.000",
                        "length_cm": "17.000",
                        "gross_weight_kg": "0.450",
                        "short_description_html": "",
                        "brand": "Marca",
                        "net_weight_kg": "0.400",
                        "volumes": 2,
                        "items_per_box": "10.000",
                        "production": "third_party",
                        "condition": "new",
                        "free_shipping": True,
                        "complementary_html": "<p>Complementar</p>",
                        "description": "Complementar",
                        "external_link": "https://exemplo.test/p",
                        "notes": "Nota",
                        "expiry_date": "2027-01-31",
                        "department": "adultoU",
                        "stock_min": "2.000",
                        "stock_max": "9.000",
                        "crossdocking": 3,
                        "location": "A1",
                        "dimension_unit": "mm",
                        "video_url": "https://exemplo.test/v",
                        "dun": [],
                        "tags": ["Azul"],
                        "weight_kg": "0.500",
                        "voltage": "bivolt",
                    }
                ),
                "2026-11-05T00:00:00Z",
            ),
        )
    app = create_app(erp.database)
    http = TestClient(app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False)
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    headers = {"Authorization": "Bearer " + TOKEN}
    listed = http.get("/api/erp-local/bling/v3/produtos", headers=headers).json()["data"]
    part = next(p["id"] for p in listed if p["codigo"] == "demo.aparelho")
    answer = http.get(f"/api/erp-local/bling/v3/produtos/{part}", headers=headers)
    assert answer.status_code == 200
    detail = answer.json()["data"]
    assert {k: detail[k] for k in EMPTY_ANSWER} == EMPTY_ANSWER
    assert {k: detail["estoque"][k] for k in EMPTY_STOCK} == EMPTY_STOCK
    assert detail["pesoBruto"] == detail["pesoLiquido"] == 0.45
    assert detail["dimensoes"] == {
        "largura": 9.0,
        "altura": 5.0,
        "profundidade": 17.0,
        "unidadeMedida": 1,
    }
    assert detail["midia"]["video"] == {"url": ""}
    created = http.post(
        "/api/erp-local/bling/v3/produtos",
        json={"codigo": "novo.m488", "nome": "Novo", "preco": 10, **OLD_BLING_BODY},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    new_id = created.json()["data"]["id"]
    changed = http.patch(
        f"/api/erp-local/bling/v3/produtos/{new_id}/precos",
        json={"preco": 12, **OLD_BLING_BODY},
        headers=headers,
    )
    assert changed.status_code == 200, changed.text  # M-490: the price is ignored
    again = http.get(f"/api/erp-local/bling/v3/produtos/{new_id}", headers=headers)
    assert again.status_code == 200
    new = again.json()["data"]
    assert {k: new[k] for k in EMPTY_ANSWER} == EMPTY_ANSWER
    assert {k: new["estoque"][k] for k in EMPTY_STOCK} == EMPTY_STOCK
    assert new["pesoLiquido"] == new["pesoBruto"] == 0.0 and new["preco"] == 0.0
    assert new["dimensoes"]["unidadeMedida"] == 1
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "novo.m488")
    # Nothing stored: the removed fields are ignored and (M-490) the PATCH of prices is too.
    assert product["details"]["version"] == 0 and "price" not in product


# M-489 (05/12/2026): what GET /produtos/{id} answered in "tributacao" for a product with each of
# the 12 fiscal fields that left the product empty.
EMPTY_TAX = {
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
}


def test_m489_fiscal_fields_answer_as_empty_never_500_and_old_bodies_are_accepted(erp, monkeypatch):
    """(c) The translator answers the same keys, as for a product with them empty, also for a sheet
    stored before M-489 with values in them (never read, never a 500); NCM and origin as before. A
    body in Bling's format with them (Importação, kit, Copiar, devolução) is accepted as before."""
    old = {
        "origin": "1",
        "ncm": "85171300",
        "cest": "2106400",
        "item_type": "00",
        "service_code": "01.01",
        "approximate_tax_percent": "12.5000",
        "icms_st_retention_base": "1.0000",
        "icms_st_retention_value": "2.0000",
        "icms_substitute_value": "3.0000",
        "tipi_exception": "001",
        "pis_fixed_value": "0.5000",
        "cofins_fixed_value": "0.7000",
        "additional_info": "Informação",
        "product_group": "Grupo",
    }
    with erp.connection() as db:
        db.execute(
            "INSERT INTO product_tax VALUES ('demo.aparelho',2,?,'2026-11-05T00:00:00Z')",
            (dumps(old),),
        )
    app = create_app(erp.database)
    http = TestClient(app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False)
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    headers = {"Authorization": "Bearer " + TOKEN}
    listed = http.get("/api/erp-local/bling/v3/produtos", headers=headers).json()["data"]
    part = next(p["id"] for p in listed if p["codigo"] == "demo.aparelho")
    answer = http.get(f"/api/erp-local/bling/v3/produtos/{part}", headers=headers)
    assert answer.status_code == 200
    assert answer.json()["data"]["tributacao"] == {"origem": 1, "ncm": "8517.13.00", **EMPTY_TAX}
    created = http.post(
        "/api/erp-local/bling/v3/produtos",
        json={
            "codigo": "novo.m489",
            "nome": "Novo",
            "preco": 10,
            "tributacao": {"origem": 2, "ncm": "4202.12.10", "cest": "2106400"},
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    again = http.get(
        f"/api/erp-local/bling/v3/produtos/{created.json()['data']['id']}", headers=headers
    )
    assert again.status_code == 200
    assert again.json()["data"]["tributacao"] == {"origem": 0, "ncm": "", **EMPTY_TAX}


def test_m490_own_price_answers_as_none_never_500_and_price_bodies_are_ignored(erp, client):
    """M-490 (05/12/2026): the translator answers "preco" as for a product without price (0.0),
    also for a price stored before the cleanup, never a 500; a body with "preco" (Importação, kit,
    Copiar, the PATCH of prices, also with idLoja) is accepted and stores no price; the cost that
    comes with it, or through the supplier, is written as before."""
    with erp.connection() as db:
        db.execute("INSERT INTO product_pricing VALUES ('demo.aparelho','1.00','40.0000')")
    found = go(client.find_active_product_by_sku("demo.aparelho"))
    detail = go(client.get_product(found["id"]))
    assert detail["preco"] == 0.0 and detail["precoCusto"] == 40.0
    listed = go(client.list_products_page(pagina=1, limite=100))
    assert {p["preco"] for p in listed} == {0.0}
    created = go(client.create_product(name="Novo", sku="novo.m490", price=99.9))
    assert go(client.get_product(created["id"]))["preco"] == 0.0
    assert go(client.update_price(found["id"], 120)) == {"id": found["id"]}
    assert go(client.update_price(found["id"], 130, bling_store_id=5)) == {"id": found["id"]}
    http = TestClient(create_app(erp.database), base_url="http://127.0.0.1:8765")
    headers = {"Authorization": "Bearer " + TOKEN}
    both = http.patch(
        f"/api/erp-local/bling/v3/produtos/{found['id']}/precos",
        json={"preco": "abc", "precoCusto": 30},
        headers=headers,
    )
    assert both.status_code == 200, both.text
    missing = http.patch("/api/erp-local/bling/v3/produtos/1/precos", json={}, headers=headers)
    assert missing.status_code == 404
    contact = run(
        erp, "contact.save", {"data": {"name": "Fornecedor M490", "roles": ["supplier"]}}
    )["id"]
    supplier = go(client.find_contato_id_by_name("Fornecedor M490"))
    go(client.link_supplier_to_product(product_id=found["id"], supplier_id=supplier, cost_price=35))
    with erp.connection() as db:
        rows = {
            r["sku"]: (r["price"], r["cost_price"])
            for r in db.execute(
                "SELECT * FROM product_pricing WHERE sku IN (?,?)",
                (
                    "demo.aparelho",
                    "novo.m490",
                ),
            )
        }
    # The price stored before stays until limpar_preco_m490; nothing new is stored as price.
    assert rows == {"demo.aparelho": ("1.00", "35.0000"), "novo.m490": (None, "0.0000")}
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    assert "price" not in product and product["suppliers"]["rows"][0]["contact_id"] == contact


def test_m491_images_answer_as_none_never_500_and_davinci_keeps_its_photo(erp, client, bling):
    """M-491 (05/12/2026): the product has no images in the ERP. The translator answers imagemURL
    "" and no image in "midia" (what a product without one answered), also for a product with
    images stored before limpar_imagens_m491, never a 500. DaVinci reads no photo from it, so the
    refresh (sync_orchestrator writes only a filled one) keeps the photo DaVinci has."""
    body = b"frente"
    asset = "11111111-1111-4111-8111-111111111111"
    stored = dumps([{"id": asset, "alt": "Frente"}])
    with erp.connection() as db:
        db.execute(
            "INSERT INTO catalog_image_assets VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                asset,
                hashlib.sha256(body).hexdigest(),
                "PNG",
                8,
                6,
                len(body),
                "f.png",
                body,
                "x",
                None,
            ),
        )
        db.execute("INSERT INTO product_images VALUES ('demo.aparelho',1,?,'x')", (stored,))
        db.execute(
            "INSERT INTO product_image_history VALUES ('demo.aparelho',1,?,'Foto',NULL,'x')",
            (stored,),
        )
    found = go(client.find_active_product_by_sku("demo.aparelho"))
    detail = go(client.get_product(found["id"]))
    assert detail["imagemURL"] == ""
    assert detail["midia"]["imagens"] == {"externas": [], "internas": []}
    assert not bling.parse_bling_product(detail)["image_url"]
    listed = go(client.list_products_page(pagina=1, limite=100))
    assert {p["imagemURL"] for p in listed} == {""}
    with erp.connection() as db:  # nothing read was changed
        assert db.execute("SELECT data FROM product_images").fetchone()[0] == stored


def test_origin_ids_are_kept_so_davinci_rows_stay_valid(erp, client):
    with erp.connection() as db:
        db.execute(
            "INSERT INTO catalog_origin VALUES (?,?)",
            (
                "demo.fone",
                dumps(
                    {
                        "bling_product_id": "16710802485",
                        "catalog_state": "ready",
                        "sellable": True,
                        "stock_state": "known",
                        "source_status": "A",
                    }
                ),
            ),
        )
    assert go(client.get_product(16710802485))["codigo"] == "demo.fone"
    found = go(client.find_active_product_by_sku("demo.fone"))
    assert found["id"] == 16710802485


def test_product_structure_category_and_supplier_writes_use_erp_rules(erp, client, bling):
    category = go(client.find_or_create_category("Malas"))
    assert go(client.get_category_id_by_name("Malas")) == category
    assert go(client.find_or_create_category("malas")) == category
    part = go(client.find_active_product_by_sku("demo.aparelho"))["id"]
    created = go(
        client.create_product(
            name="Kit novo",
            sku="kit.novo",
            price=50,
            category_id=category,
            formato="E",
            estrutura={
                "tipoEstoque": "V",
                "lancamentoEstoque": "P",
                "componentes": [{"produto": {"id": part}, "quantidade": 2}],
            },
        )
    )
    products = {p["sku"]: p for p in erp.snapshot()["products"]}
    assert products["kit.novo"]["kind"] == "kit"
    assert products["kit.novo"]["category"]["path"][0]["name"] == "Malas"
    assert go(client.get_product(created["id"]))["estrutura"]["componentes"][0]["quantidade"] == 2
    go(
        client.update_product_estrutura(
            product_id=created["id"],
            estrutura={
                "tipoEstoque": "V",
                "lancamentoEstoque": "P",
                "componentes": [{"produto": {"id": part}, "quantidade": 3}],
            },
        )
    )
    products = {p["sku"]: p for p in erp.snapshot()["products"]}
    assert products["kit.novo"]["components"] == [{"sku": "demo.aparelho", "quantity": "3.000"}]
    contact = run(
        erp,
        "contact.save",
        {"data": {"name": "Fornecedor ACME", "roles": ["supplier"]}},
    )["id"]
    supplier = go(client.find_contato_id_by_name("fornecedor acme"))
    assert supplier and supplier > FIRST_OWN_ID
    assert go(client.get_contato(supplier))["nome"] == "Fornecedor ACME"
    go(client.link_supplier_to_product(product_id=part, supplier_id=supplier, cost_price=12.5))
    go(client.link_supplier_to_product(product_id=part, supplier_id=supplier, cost_price=13))
    rows = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")["suppliers"][
        "rows"
    ]
    assert len(rows) == 1 and rows[0]["contact_id"] == contact
    assert rows[0]["cost_price"] == "13.0000"
    entry = go(
        client.create_conta_pagar(
            contato_id=supplier, valor=100.5, vencimento="2027-01-10", historico="Parcela DI"
        )
    )
    assert entry["id"] > FIRST_OWN_ID
    with erp.connection() as db:
        accounts = finance.snapshot(db)["installments"]
    assert any(i["kind"] == "payable" and i["amount"] == "100.50" for i in accounts)


def test_stock_writes_keep_the_ledger_and_refuse_services(erp, client):
    run(erp, "product.create", {"sku": "serv", "name": "Serviço", "kind": "service"})
    part = go(client.find_active_product_by_sku("demo.aparelho"))["id"]
    service = go(client.find_active_product_by_sku("serv"))["id"]
    depot = go(client.get_default_deposit_id())
    assert depot > FIRST_OWN_ID
    before = balance(erp)
    go(client.update_stock_by_id(part, 3, operation="E", observacao="Entrada DaVinci", custo=9.5))
    after = balance(erp)
    assert after != before
    with pytest.raises(httpx.HTTPStatusError):
        go(client.update_stock_by_id(service, 1, operation="E"))
    assert balance(erp) == after
    stock = go(client.get_product(part))["estoque"]["saldoVirtualTotal"]
    assert stock == 11.0


def test_order_reads_and_situations_match_the_client_expectations(erp, client):
    created = order(erp, external="LOJA-777", sku="demo.aparelho")
    before = balance(erp)
    rows = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-777"]))
    assert len(rows) == 1 and rows[0]["situacao"]["id"] == 6
    assert rows[0]["numeroLoja"] == "LOJA-777"
    assert list(go(client.pedidos_por_numero_loja(["LOJA-777", "OUTRO"]))) == ["LOJA-777"]
    assert go(client.list_pedidos_vendas(id_situacao=12)) == []
    assert go(client.list_pedidos_vendas(data_inicial="2999-01-01")) == []
    # The hourly re-read asks for what changed in the last hours (São Paulo time).
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    now = datetime.now(ZoneInfo("America/Sao_Paulo"))
    fmt = "%Y-%m-%d %H:%M:%S"
    recent = go(
        client.list_pedidos_vendas(
            data_alteracao_inicial=(now - timedelta(hours=2)).strftime(fmt),
            data_alteracao_final=(now + timedelta(minutes=1)).strftime(fmt),
        )
    )
    assert [r["numeroLoja"] for r in recent] == ["LOJA-777"]
    old_window = go(
        client.list_pedidos_vendas(
            data_alteracao_inicial="2026-01-01 00:00:00",
            data_alteracao_final="2026-01-02 00:00:00",
        )
    )
    assert old_window == []
    identifier = rows[0]["id"]
    detail = go(client.get_order(identifier))
    assert detail["itens"][0]["codigo"] == "demo.aparelho" and detail["id"] == identifier
    go(client.update_order(identifier, {**detail, "observacoes": "Nota do DaVinci"}))
    assert go(client.get_order(identifier))["observacoes"] == "Nota do DaVinci"
    changed = {**detail, "itens": [{**detail["itens"][0], "quantidade": 9}]}
    with pytest.raises(httpx.HTTPStatusError):
        go(client.update_order(identifier, changed))
    # A label moves nothing; only cancellation releases the reservation.
    assert go(client.update_order_situacao(identifier, 83955)) is True
    assert go(client.update_order_situacao(identifier, 83955)) is False
    assert balance(erp) == before
    assert go(client.get_order(identifier))["situacao"]["id"] == 83955
    assert go(client.update_order_situacao(identifier, 12)) is True
    assert balance(erp) != before
    assert next(o for o in erp.snapshot()["orders"] if o["id"] == created["id"])["status"] == (
        "cancelled"
    )
    with pytest.raises(httpx.HTTPStatusError):
        go(client.update_order_situacao(identifier, 424242))


def test_situation_catalog_and_store_list_come_back_in_client_shape(erp, client):
    modules = go(client.list_situacoes_modulos())
    assert modules[0]["nome"] == "Vendas"
    names = {s["id"]: s["nome"] for s in go(client.list_situacoes_modulo(modules[0]["id"]))}
    assert names[6] == "Em aberto" and names[83955] == "Aguardando Cancelamento"
    assert names[21] == "Em digitação"
    assert isinstance(go(client.list_lojas()), list)


def test_davinci_two_step_kit_creation_builds_a_virtual_kit(erp, client):
    part = go(client.find_active_product_by_sku("demo.aparelho"))["id"]
    created = go(client.create_product(sku="kit.duas.etapas", name="Kit", formato="E"))
    go(
        client.update_product_estrutura(
            product_id=created["id"],
            estrutura={
                "tipoEstoque": "V",
                "lancamentoEstoque": "P",
                "componentes": [{"produto": {"id": part}, "quantidade": 2}],
            },
        )
    )
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "kit.duas.etapas")
    assert product["kind"] == "kit"
    assert product["components"] == [{"sku": "demo.aparelho", "quantity": "2.000"}]
    assert go(client.get_product(created["id"]))["formato"] == "E"
    with pytest.raises(httpx.HTTPStatusError):
        go(
            client.update_product_estrutura(
                product_id=part,
                estrutura={
                    "tipoEstoque": "V",
                    "lancamentoEstoque": "P",
                    "componentes": [{"produto": {"id": created["id"]}, "quantidade": 1}],
                },
            )
        )


def test_davinci_real_order_mapper_reads_what_the_compat_api_returns(erp, client):
    contact = run(
        erp,
        "contact.save",
        {
            "data": {
                "name": "Comprador Teste",
                "roles": ["customer"],
                "person_type": "F",
                "document": "52998224725",
                "postal_code": "30110000",
                "state": "MG",
                "city": "Belo Horizonte",
                "district": "Centro",
                "street": "Rua Exemplo",
                "number": "20",
            }
        },
    )["id"]
    run(
        erp,
        "order.import",
        {
            "channel": "Teste",
            "store": "A",
            "external_id": "LOJA-1",
            "depot": "geral",
            "contact_id": contact,
            "date": "2026-11-06",
            "items": [{"sku": "demo.aparelho", "quantity": "2", "unit_price": "50"}],
            "purchase_order": "PC-9",
            "recipient": {"name": "Quem Recebe", "street": "Rua Entrega", "state": "RJ"},
            "channel_fees": {"base": "90", "shipping_cost": "12.5", "commission": "15"},
        },
    )
    rows = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-1"]))
    raw = go(client.get_order(rows[0]["id"]))
    # One installment carrying the order total, as the gift check in DaVinci reads it.
    assert len(raw["parcelas"]) == 1 and raw["parcelas"][0]["valor"] == raw["total"]
    # In its own process: the real mapper imports production settings, kept out of these tests.
    script = (
        "import json,sys\n"
        "from app.services.bling_orders import _row_from_item\n"
        "raw=json.load(sys.stdin)\n"
        "row=_row_from_item(raw,raw['itens'][0],item_index=0,store_id=None)\n"
        "print(json.dumps(row,default=str))\n"
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script],
        input=json.dumps(raw),
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])},
    )
    mapped = json.loads(done.stdout)
    assert mapped["bling_id"] == rows[0]["id"] and mapped["numeroloja"] == "LOJA-1"
    assert mapped["numero_documento"] == "PC-9"
    assert mapped["item_codigo"] == "demo.aparelho" and mapped["item_quantidade"] == 2
    assert float(mapped["itemvalor"]) == 50.0
    assert float(mapped["custofrete"]) == 12.5 and float(mapped["taxacomissao"]) == 15.0
    assert float(mapped["valorbase"]) == 90.0
    assert mapped["situacao"] == "6" and mapped["uf_destino"] == "RJ"
    assert mapped["endereco_destino"] == "Rua Entrega"


def test_stock_balance_and_invoice_endpoints_follow_the_client_shape(erp, client):
    part = go(client.find_active_product_by_sku("demo.aparelho"))["id"]
    response = go(client._request("GET", "/estoques/saldos", params=[("idsProdutos[]", str(part))]))
    row = response.json()["data"][0]
    assert row["produto"]["id"] == part and row["saldoVirtualTotal"] == 8.0
    assert row["saldoFisicoTotal"] == 8.0 and row["depositos"][0]["saldoFisico"] == 8.0
    assert go(client._request("GET", "/nfe", params={"pagina": 1, "limite": 1})).json() == {
        "data": []
    }
    assert go(client._request("GET", "/nfe/1")).status_code == 404


def test_logistics_object_and_order_events_are_exposed(erp, client):
    created = order(erp, external="LOJA-2", sku="demo.aparelho")
    with erp.connection() as db:
        queued = db.execute(
            "SELECT event,body FROM compat_outbox WHERE event='pedido.alteracao' ORDER BY id DESC"
        ).fetchone()
    assert queued["event"] == "pedido.alteracao"
    run(erp, "logistics.prepare", {"id": created["id"], "service": "Correios"})
    rows = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-2"]))
    raw = go(client.get_order(rows[0]["id"]))
    assert json.loads(queued["body"])["dados"]["id"] == rows[0]["id"]
    volume = raw["transporte"]["volumes"][0]["id"]
    assert go(client.get_logistica_objeto(volume))["servico"]["nome"] == "Correios"


def test_outbox_delivers_signed_events_retries_and_never_repeats(erp, monkeypatch):
    from app.erp_local.bling_compat import deliver_outbox

    order(erp, external="LOJA-3", sku="demo.aparelho")
    seen = []

    def refuse(_body, _headers):
        return False

    first = deliver_outbox(erp, refuse, "segredo", now="2026-11-06T10:00:00+00:00")
    assert first == {"delivered": 0, "pending": first["pending"]} and first["pending"] >= 1
    waiting = deliver_outbox(erp, refuse, "segredo", now="2026-11-06T10:00:10+00:00")
    assert waiting == {"delivered": 0, "pending": 0}

    def accept(body, headers):
        expected = hmac.new(b"segredo", body, hashlib.sha256).hexdigest()
        assert headers["X-Bling-Signature"] == "sha256=" + expected
        seen.append(headers["X-Bling-Delivery"])
        return True

    done = deliver_outbox(erp, accept, "segredo", now="2026-11-06T10:05:00+00:00")
    assert done["delivered"] == len(seen) >= 1
    assert deliver_outbox(erp, accept, "segredo", now="2026-11-06T11:00:00+00:00")["delivered"] == 0


def test_stock_moves_announce_parts_and_kits_with_the_available_balance(erp):
    run(
        erp,
        "stock.post",
        {"sku": "demo.aparelho", "depot": "geral", "type": "E", "quantity": "2", "reason": "x"},
    )
    with erp.connection() as db:
        bodies = [
            json.loads(r[0])["dados"]
            for r in db.execute(
                "SELECT body FROM compat_outbox WHERE event='estoque.alteracao' ORDER BY id"
            )
        ]
    seen = {b["codigo"]: b["estoque"]["saldoVirtualTotal"] for b in bodies}
    assert seen["demo.aparelho"] == 10.0
    kit = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.kit")
    capacity = next(b for b in kit["balances"] if b["depot"] == "geral")["available"]
    assert seen["demo.kit"] == float(capacity)
    # As Bling's estoque notice: DaVinci's Controle de Estoque writes the day's entry from it.
    part = [b for b in bodies if b["codigo"] == "demo.aparelho"][-1]
    assert (part["operacao"], part["quantidade"], part["observacao"]) == ("E", 2.0, "x")
    assert part["saldoVirtualTotal"] == 10.0 and part["saldoFisicoTotal"] >= 10.0
    assert "operacao" not in [b for b in bodies if b["codigo"] == "demo.kit"][-1]


def test_real_catalog_shape_is_covered_by_the_compat_detail(erp, client):
    """Every field read from a real Bling product must exist in what we answer."""
    read = Path(__file__).resolve().parents[3] / "data/erp-local/bling-catalog-read.jsonl"
    if not read.exists():
        pytest.skip("Leitura do cadastro não está nesta máquina")
    rows = (json.loads(line) for line in read.read_text("utf-8").splitlines())
    sample = next(r["data"] for r in rows if r["kind"] == "product")
    part = go(client.find_active_product_by_sku("demo.aparelho"))["id"]
    mine = go(client.get_product(part))
    ignored = {"image_paths", "video_url", "descricaoEmbalagemDiscreta", "artigoPerigoso"}
    assert set(sample) - set(mine) - ignored == set()
    assert set(sample["tributacao"]) - set(mine["tributacao"]) <= {
        "nFCI",
        "codigoItem",
        "classeEnquadramentoIpi",
        "valorIpiFixo",
        "codigoSeloIpi",
        "codigoANP",
        "descricaoANP",
        "percentualGLP",
        "percentualGasNacional",
        "percentualGasImportado",
        "valorPartida",
        "tipoArmamento",
        "descricaoCompletaArmamento",
        "grupoProduto",
    }


def test_inactive_product_offers_nothing_but_keeps_its_physical_balance(erp, client):
    from app.erp_local import catalog_follow

    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
            ("demo.aparelho", json.dumps({"bling_product_id": "77", "stock_state": "known"})),
        )
    catalog_follow.follow_status(erp, [{"bling_product_id": "77", "situacao": "I"}])
    with erp.connection() as db:
        from app.erp_local.bling_compat import numeric_id

        part = numeric_id(db, "product", "demo.aparelho")
    response = go(client._request("GET", "/estoques/saldos", params=[("idsProdutos[]", str(part))]))
    row = response.json()["data"][0]
    assert row["saldoVirtualTotal"] == 0.0 and row["depositos"][0]["saldoVirtual"] == 0.0
    assert row["saldoFisicoTotal"] == 8.0


def test_reads_do_not_wait_while_the_store_reception_writes(erp, client):
    import sqlite3

    part = go(client.find_active_product_by_sku("demo.aparelho"))["id"]
    writer = sqlite3.connect(erp.database, timeout=0.1)
    writer.execute("BEGIN IMMEDIATE")
    try:
        assert go(client.get_product(part))["id"] == part
        assert go(client.list_pedidos_vendas(id_situacao=12)) == []
    finally:
        writer.rollback()
        writer.close()


def test_balances_copied_from_bling_queue_no_notice(erp):
    with erp.connection() as db:
        before = db.execute("SELECT count(*) FROM compat_outbox").fetchone()[0]
    erp.command(
        "mirror-v2:demo.aparelho:9:0:2026-11-12",
        "stock.mirror",
        {"sku": "demo.aparelho", "physical": "9", "reserved": "0"},
    )
    with erp.connection() as db:
        assert db.execute("SELECT count(*) FROM compat_outbox").fetchone()[0] == before


def test_a_notice_nobody_delivered_within_the_hour_is_dropped(erp):
    from datetime import datetime, timedelta

    from app.erp_local.bling_compat import deliver_outbox

    order(erp, external="LOJA-9", sku="demo.aparelho")
    later = (datetime.fromisoformat(erp.now()) + timedelta(hours=2)).isoformat()
    sent = []
    result = deliver_outbox(erp, lambda body, headers: sent.append(body) or True, "s", now=later)
    assert result == {"delivered": 0, "pending": 0} and sent == []
    with erp.connection() as db:
        assert db.execute("SELECT count(*) FROM compat_outbox").fetchone()[0] == 0


def test_notices_reach_davinci_only_once_the_switch_turns_them_on(erp, monkeypatch):
    import httpx

    from app.erp_local import service_loop

    order(erp, external="LOJA-10", sku="demo.aparelho")
    for name in ("ERP_COMPAT_WEBHOOK_URL", "ERP_COMPAT_WEBHOOK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    assert service_loop.deliver_notices(erp)["off"] is True
    monkeypatch.setenv("ERP_COMPAT_WEBHOOK_URL", "http://api:8000/api/webhooks/bling")
    monkeypatch.setenv("ERP_COMPAT_WEBHOOK_SECRET", "segredo")

    def down(*_a, **_k):
        raise httpx.ConnectError("fora do ar")

    monkeypatch.setattr(httpx, "post", down)
    assert service_loop.deliver_notices(erp)["delivered"] == 0
    with erp.connection() as db:
        db.execute("UPDATE compat_outbox SET next_attempt_at=NULL")
    posted = []

    def accept(url, *, content, headers, timeout):
        expected = hmac.new(b"segredo", content, hashlib.sha256).hexdigest()
        assert headers["X-Bling-Signature"] == "sha256=" + expected
        posted.append((url, headers["X-Bling-Event"]))
        return httpx.Response(200)

    monkeypatch.setattr(httpx, "post", accept)
    assert service_loop.deliver_notices(erp)["delivered"] == len(posted) >= 1
    assert {url for url, _ in posted} == {"http://api:8000/api/webhooks/bling"}
    assert "pedido.alteracao" in {event for _, event in posted}


def test_importacao_cost_and_lot_payable_land_as_in_bling(erp, client):
    """Novos procedimentos 11 (items 3 and 5) and 13 (item 6) once the Importação writes here:
    the default supplier's cost is the product cost and its change goes to the cost result;
    a DI instalment under Bling's "importado" category is a stock payable of its lot."""
    from app.erp_local import price_table

    part = go(client.find_active_product_by_sku("demo.aparelho"))["id"]
    run(erp, "contact.save", {"data": {"name": "Fornecedor Lote", "roles": ["supplier"]}})
    supplier = go(client.find_contato_id_by_name("fornecedor lote"))
    physical = balance(erp)[0]
    go(client.link_supplier_to_product(product_id=part, supplier_id=supplier, cost_price=10))
    before = "10"
    go(client.link_supplier_to_product(product_id=part, supplier_id=supplier, cost_price=21))
    with erp.connection() as db:
        cost = db.execute("SELECT cost_price FROM product_pricing WHERE sku='demo.aparelho'")
        assert cost.fetchone()[0] == "21.0000"
        change = price_table.cost_changes(db, limit=1)[0]
    assert change["sku"] == "demo.aparelho" and change["cost_to"] == "21.0000"
    from decimal import Decimal

    assert Decimal(change["result"]) == ((Decimal(21) - Decimal(before)) * physical).quantize(
        Decimal("0.01")
    )
    go(
        client.create_conta_pagar(
            contato_id=supplier,
            valor=500,
            vencimento="2027-01-10",
            historico="DI — lote mala04 — parcela 2/3",
            categoria_id=14693438796,
            numero_documento="mala04/2",
        )
    )
    with erp.connection() as db:
        lot = next(entry for entry in finance.lots(db) if entry["lot"] == "mala04")
    assert lot["payables"] == "500.00" and not lot["closed"]


def test_davinci_return_books_a_loose_item_as_a_z_sku_like_in_bling(erp, client):
    """D8, answered by DaVinci's Devolução panel: a returned piece that does not go back to its
    own lot SKU becomes `z000N.<tag>` named "... AVULSO", with the cost of the original, its
    default supplier and one stock entry. The ERP takes the same calls DaVinci sends to Bling."""
    category = go(client.find_or_create_category("Celulares"))
    run(erp, "contact.save", {"data": {"name": "Fornecedor Padrão", "roles": ["supplier"]}})
    supplier = go(client.find_contato_id_by_name("fornecedor padrão"))
    # DaVinci numbers from its own products table and asks the full code with the tag.
    assert go(client.product_exists_by_sku("z0001.sp")) is False
    created = go(
        client.create_product(
            sku="z0001.sp", name="Celular Demo AVULSO", price=480, category_id=category
        )
    )
    go(
        client.link_supplier_to_product(
            product_id=created["id"], supplier_id=supplier, cost_price=480
        )
    )
    go(
        client.update_stock_by_id(
            created["id"], 1, operation="E", observacao="Devolução pedido 123", custo=480
        )
    )
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "z0001.sp")
    assert product["name"] == "Celular Demo AVULSO" and product["kind"] == "simple"
    assert balance(erp, "z0001.sp")[0] == 1
    with erp.connection() as db:
        cost = db.execute("SELECT cost_price FROM product_pricing WHERE sku='z0001.sp'")
        assert cost.fetchone()[0] == "480.0000"
    assert go(client.product_exists_by_sku("z0001.sp")) is True


def test_an_order_leaves_the_stock_when_davinci_marks_it_shipped_as_in_bling(erp, client):
    """Bling reserves while the order is Em aberto or Em digitação and books the exit when it moves
    on (15 Em andamento, set by DaVinci when the store shows it shipped)."""
    created = order(erp, external="LOJA-SAIDA", sku="demo.aparelho")
    physical, reserved, _ = balance(erp)
    identifier = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-SAIDA"]))[0]["id"]
    assert go(client.update_order_situacao(identifier, 21)) is True  # label ready
    assert balance(erp)[:2] == (physical, reserved)
    assert go(client.update_order_situacao(identifier, 15)) is True  # shipped
    quantity = physical - balance(erp)[0]
    assert quantity > 0 and reserved - balance(erp)[1] == quantity
    status = next(o for o in erp.snapshot()["orders"] if o["id"] == created["id"])["status"]
    assert status == "shipped"
    # Delivered later moves nothing more; a cancellation after the exit is refused, as before.
    assert go(client.update_order_situacao(identifier, 83953)) is True
    assert balance(erp)[0] == physical - quantity
    with pytest.raises(httpx.HTTPStatusError):
        go(client.update_order_situacao(identifier, 12))


def test_margin_hold_and_approval_bring_the_reservation_back(erp, client):
    """The margin wait as DaVinci drives it (routers/margens, services/liberacao_em_aberto): held
    in Aguardando Cancelamento, then approved straight to Em aberto or by the two steps through
    Atendido. Atendido books the exit and the way back undoes it, as Bling's Estornar estoque:
    the order reserves again and the real shipment books one exit only."""
    created = order(erp, external="LOJA-MARGEM", sku="demo.aparelho")
    physical, reserved, available = start = balance(erp)
    identifier = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-MARGEM"]))[0]["id"]
    quantity = Decimal(created_quantity(erp, created["id"], "demo.aparelho"))
    out = (physical - quantity, reserved - quantity, available)

    def status():
        return next(o for o in erp.snapshot()["orders"] if o["id"] == created["id"])["status"]

    def move(*situations):
        for situation in situations:
            assert go(client.update_order_situacao(identifier, situation)) is True

    # Held for the margin and approved straight: labels, the reservation never moved.
    move(83955, 6)
    assert balance(erp) == start and status() == "reserved"
    # Held again and approved by the two steps (what Bling's account does today).
    move(83955, 9)
    assert balance(erp) == out and status() == "shipped"
    move(6)
    assert balance(erp) == start and status() == "reserved"
    assert go(client.get_order(identifier))["situacao"]["id"] == 6
    # Approved outside the hold (Em aberto → Atendido → Em aberto), back to the label-ready step.
    move(9, 21)
    assert balance(erp) == start and status() == "reserved"
    # The same situation again is Bling's refusal, and moves nothing.
    assert go(client.update_order_situacao(identifier, 21)) is False
    assert balance(erp) == start
    # The real shipment books the exit once; what comes after is a label.
    move(15)
    assert balance(erp) == out and status() == "shipped"
    move(9, 83953)
    assert balance(erp) == out


def test_an_order_approved_through_atendido_can_still_be_cancelled(erp, client):
    """Before the way back undid the exit, the order stayed "shipped" after Atendido → Em aberto
    and its cancellation was refused ("Pedido já despachado")."""
    created = order(erp, external="LOJA-MARGEM-2", sku="demo.aparelho")
    physical, reserved, available = balance(erp)
    identifier = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-MARGEM-2"]))[0]["id"]
    quantity = Decimal(created_quantity(erp, created["id"], "demo.aparelho"))
    for situation in (83955, 9, 6, 83955, 12):
        assert go(client.update_order_situacao(identifier, situation)) is True
    assert balance(erp) == (physical, reserved - quantity, available + quantity)
    status = next(o for o in erp.snapshot()["orders"] if o["id"] == created["id"])["status"]
    assert status == "cancelled"


def test_the_way_back_is_refused_whole_when_the_exit_cannot_be_undone(erp, client):
    """A return already registered for the shipped order: the ERP does not undo the exit, so the
    situation stays where it was and DaVinci gets the refusal instead of a silent label."""
    created = order(erp, external="LOJA-MARGEM-3", sku="demo.aparelho")
    identifier = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-MARGEM-3"]))[0]["id"]
    assert go(client.update_order_situacao(identifier, 9)) is True
    shipped = balance(erp)
    run(erp, "returns.open", {"id": created["id"], "reason": "Devolução registrada"})
    with pytest.raises(httpx.HTTPStatusError) as refused:
        go(client.update_order_situacao(identifier, 6))
    assert refused.value.response.status_code == 409
    assert "devolução" in refused.value.response.json()["error"]["message"]
    assert balance(erp) == shipped
    assert go(client.get_order(identifier))["situacao"]["id"] == 9


def created_quantity(erp, order_id, sku):
    with erp.connection() as db:
        doc, data = erp.document(db, order_id, "order")
    return data["requirements"][sku]
