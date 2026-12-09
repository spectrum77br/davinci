"""Pedidos 2 › resumo do pedido (M-179): detail, buyer's address, kit parts and totals."""

# ruff: noqa: F811 - the fixtures come from test_store_sales_lista

import json

import pytest
from test_store_sales_lista import (  # noqa: F401 - fixtures
    MARQUEZINI,
    VORTAN,
    app_with_one_sale,
    base,
    catalog,
    cold,
    one_sale_in,
    reference,
)

from app.erp_local import bling_mirror, store_sales_resumo
from app.erp_local.core import ERPError


def test_resumo_joins_detail_buyer_and_kit_parts(base):
    with base.connection() as db:
        summary = store_sales_resumo.resumo(db, "shopee", VORTAN, "261130KQCTTCRB")
    assert summary["bling_number"] == "311299" and summary["plataforma"] == "Shopee"
    assert summary["store"] == "vortan" and summary["source"] is None
    assert summary["cliente"] == {
        "nome": "Alex Douglas Oliveira Pinto",
        "endereco": "Rua Augusta, 100 · apto 4 · Consolação",
        "cep": "01310-100",
        "cidade": "São Paulo / SP",
    }
    (kit,) = summary["produtos"]
    assert kit["sku"] == "dg090.pi+a001.pi" and kit["valor_total"] == "100.00"
    assert kit["kit"] is True and [c["sku"] for c in kit["componentes"]] == ["dg090.pi", "a001.pi"]
    assert summary["totais"] == {"produtos": "100.00", "desconto": None, "total": "3095.00"}
    text = json.dumps(summary)
    assert "12345678909" not in text and "11999990000" not in text


def test_resumo_of_mercado_livre_has_the_coupon_as_discount(base):
    with base.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO store_tracking VALUES ('ml',?,?,?,?)",
            (
                MARQUEZINI,
                "2000016301250687",
                json.dumps({"status": "shipped", "cost": "0", "seller_coupon": "3.00"}),
                "x",
            ),
        )
        summary = store_sales_resumo.resumo(db, "ml", MARQUEZINI, "2000016301250687")
    assert summary["totais"] == {"produtos": "200.00", "desconto": "3.00", "total": "197.00"}
    assert summary["cliente"] == {"nome": "", "endereco": "", "cep": "", "cidade": ""}
    assert [p["kit"] for p in summary["produtos"]] == [False, True]
    assert [
        (c["sku"], c["quantidade"], c["por_kit"]) for c in summary["produtos"][1]["componentes"]
    ] == [("b112.16", "1", "1"), ("b112.20", "1", "1"), ("b112.24", "1", "1")]


def test_resumo_of_a_copy_and_of_nothing(erp):
    catalog(erp)
    reference(
        erp,
        "orders",
        [
            {
                "id": "t1",
                "number": "303455",
                "store_number": "PO-029-08888714599033690",
                "situation": "15",
                "store": "205925390",
                "date": "2026-11-09T03:00:00+00:00",
                "total": "47.93",
                "items": [{"sku": "a001.pi", "quantity": 2, "unit_price": "18.965"}],
            }
        ],
    )
    with erp.connection() as db:
        summary = store_sales_resumo.resumo(db, "temu", "205925390", "PO-029-08888714599033690")
        with pytest.raises(ERPError) as missing:
            store_sales_resumo.resumo(db, "ml", "x", "999")
    assert summary["source"] == "bling_copy" and summary["bling_number"] == "303455"
    assert summary["cliente"]["nome"] == "" and summary["produtos"][0]["valor_total"] == "37.93"
    assert summary["totais"] == {"produtos": "37.93", "desconto": None, "total": "47.93"}
    assert missing.value.status == 404 and missing.value.code == "store_sale_not_found"


def test_resumo_writes_nothing(base):
    with base.connection() as db:
        before = db.total_changes
        store_sales_resumo.resumo(db, "shopee", VORTAN, "261130KQCTTCRB")
        assert db.total_changes == before


def test_copia_da_referencia_preserva_descricao_e_preco_quando_o_cadastro_muda(erp):
    catalog(erp)
    number = "PO-029-08888714599033690"
    reference(
        erp,
        "orders",
        [
            {
                "id": "t1",
                "number": "303455",
                "store_number": number,
                "situation": "15",
                "store": "205925390",
                "date": "2026-11-09",
                "total": "40.00",
                "items": [
                    {"sku": "a001.pi", "name": "Nome na cópia", "quantity": 1, "unit_price": "10"},
                    {"sku": "a001.pi", "name": "Outro item", "quantity": 1, "unit_price": "30"},
                ],
            }
        ],
    )
    with erp.connection() as db:
        db.execute("UPDATE products SET name='Cadastro alterado' WHERE sku='a001.pi'")
        original = store_sales_resumo.resumo(db, "temu", "205925390", number)
        assert [p["nome"] for p in original["produtos"]] == ["Nome na cópia", "Outro item"]
        assert [p["valor_total"] for p in original["produtos"]] == ["10.00", "30.00"]
    bling_mirror.apply_orders(
        erp,
        [
            {
                "store_number": number,
                "number": "303455",
                "situation": "15",
                "display_items": [
                    {"sku": "a001.pi", "quantity": "1", "name": "Com desconto", "price": "10"},
                    {"sku": "a001.pi", "quantity": "1", "name": "Outra linha"},
                ],
            }
        ],
    )
    with erp.connection() as db:
        corrigida = store_sales_resumo.resumo(db, "temu", "205925390", number)
    assert [p["nome"] for p in corrigida["produtos"]] == ["Com desconto", "Outra linha"]
    assert [p["valor_total"] for p in corrigida["produtos"]] == ["10.00", None]
    assert corrigida["totais"] == original["totais"]


def test_route_of_the_resumo(tmp_path, monkeypatch):
    with app_with_one_sale(tmp_path, monkeypatch) as c:
        one_sale_in(c)
        summary = c.get(
            "/api/erp-local/store-sales/resumo",
            params={"channel": "shopee", "store": VORTAN, "number": "261130KQCTTCRB"},
        )
        assert summary.status_code == 200 and summary.json()["produtos"][0]["kit"] is True
        missing = c.get(
            "/api/erp-local/store-sales/resumo",
            params={"channel": "shopee", "store": VORTAN, "number": "nada"},
        )
        assert missing.status_code == 404 and missing.json()["code"] == "store_sale_not_found"
