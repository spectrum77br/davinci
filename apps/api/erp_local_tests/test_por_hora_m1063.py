"""M-1063 (Prévia 156, 17/12/2026): POST /api/erp-local/store-sales/por-hora, a soma por hora da
Valuation do DaVinci. Só as vendas lidas direto das contas (a hora da compra, em Brasília); na venda
contam só os pedidos fora de cancelado e de não pago. Só lê. Só dados FALSOS.
"""

from test_store_sales_lista import (
    LOCAL,
    MARQUEZINI,
    VORTAN,
    account,
    app_with_one_sale,
    catalog,
    sale,
)

from app.erp_local import store_sales_filtros


def _base(erp):
    catalog(erp)
    account(erp, "shopee", VORTAN, "vortan")
    account(erp, "ml", MARQUEZINI, "marquezini")
    # 10/12 15:30 UTC = 12:30 em Brasília.
    sale(
        erp,
        "shopee",
        VORTAN,
        "S1",
        "READY_TO_SHIP",
        [("dg090.pi+a001.pi", 1)],
        created="2026-12-10T15:30:00+00:00",
        total="300.00",
    )
    # Um carrinho do ML: um pedido pago (200) e um cancelado (100): vale só o pago.
    sale(
        erp,
        "ml",
        MARQUEZINI,
        "M1",
        "paid",
        [("b112.20", 1)],
        pack="P1",
        created="2026-12-11T22:10:00+00:00",
        total="200.00",
    )
    sale(
        erp,
        "ml",
        MARQUEZINI,
        "M2",
        "cancelled",
        [("b112.24", 1)],
        pack="P1",
        created="2026-12-11T22:15:00+00:00",
        total="100.00",
    )
    # Não pago: sai. Cópia do Bling: sai (não tem a hora da compra).
    sale(
        erp, "shopee", VORTAN, "S2", "UNPAID", [("b112.16", 1)], created="2026-12-11T12:00:00+00:00"
    )
    sale(erp, "shopee", VORTAN, "S3", "BLING_COPY", [("b112.16", 1)], created="2026-12-11T12:00:00")
    # Hora sem fuso conta como UTC: 03:00 UTC = 00h em Brasília.
    sale(
        erp,
        "shopee",
        VORTAN,
        "S4",
        "READY_TO_SHIP",
        [("b007.20", 2)],
        created="2026-12-12T03:00:00",
        total="50.00",
    )
    # Fora do período.
    sale(
        erp,
        "shopee",
        VORTAN,
        "S5",
        "READY_TO_SHIP",
        [("b112.16", 1)],
        created="2026-12-20T15:00:00Z",
    )


def test_hora_em_brasilia():
    assert store_sales_filtros._hora("2026-12-10T15:30:00+00:00") == 12
    assert store_sales_filtros._hora("2026-12-10T02:59:00Z") == 23
    assert store_sales_filtros._hora("2026-12-10T03:00:00") == 0
    assert store_sales_filtros._hora("2026-12-10") is None
    assert store_sales_filtros._hora("") is None
    assert store_sales_filtros._hora(None) is None


def test_por_hora_so_vendas_lidas_com_pedidos_validos(erp):
    _base(erp)
    with erp.connection() as db:
        reply = store_sales_filtros.por_hora(
            db, {"data_de": "2026-12-01", "data_ate": "2026-12-15"}
        )
    vendas = sorted(reply["vendas"], key=lambda v: v["valor"])
    assert [(v["hora"], v["channel"], v["valor"]) for v in vendas] == [
        (19, "ml", "200.00"),
        (12, "shopee", "300.00"),
        (0, "shopee", "50.00"),
    ]
    kit = next(v for v in vendas if v["valor"] == "300.00")
    assert kit["itens"] == [
        {
            "sku": "dg090.pi+a001.pi",
            "descricao": kit["itens"][0]["descricao"],
            "categoria": "Celular Kit",
        }
    ]
    assert kit["itens"][0]["descricao"]


def test_rota_responde_em_consulta(tmp_path, monkeypatch):
    with app_with_one_sale(tmp_path, monkeypatch) as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        _base(erp)
        r = c.post(
            "/api/erp-local/store-sales/por-hora",
            json={"data_de": "2026-12-10", "data_ate": "2026-12-10"},
            headers=LOCAL,
        )
        assert r.status_code == 200, r.text
        assert [v["valor"] for v in r.json()["vendas"]] == ["300.00"]
        assert (
            c.post(
                "/api/erp-local/store-sales/por-hora", json={"data_de": "ontem"}, headers=LOCAL
            ).status_code
            == 422
        )
