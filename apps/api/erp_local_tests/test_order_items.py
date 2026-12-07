"""Changing an own order's items (30/11/2026): the ERP's command and DaVinci's real requests.

The day the stores move to the ERP, DaVinci's swap, gift, Alterar, Incluir and trash send their PUT
here instead of to Bling. The bodies below are built by DaVinci's own code (in its own process, as
the order mapper of test_bling_compat) and sent by its real Bling client, with no network."""

# ruff: noqa: F811 - the fixtures come from test_bling_compat

import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from test_bling_compat import bling, client, go  # noqa: F401 - fixtures
from test_core import balance, order, run

from app.erp_local import order_items
from app.erp_local.core import ERPError

TWO = [
    {"sku": "demo.aparelho", "quantity": "1", "unit_price": "100.00"},
    {"sku": "demo.fone", "quantity": "2", "unit_price": "20.00"},
]


def doc(erp, identifier):
    with erp.connection() as db:
        row, data = erp.document(db, identifier, "order")
        return row["status"], data


def held(erp):
    return balance(erp, "demo.aparelho")[1], balance(erp, "demo.fone")[1]


def change(erp, identifier, items, **more):
    return run(erp, "order.items", {"id": identifier, "items": items, "reason": "teste", **more})


# ---------------------------------------------------------------- the command


def test_swap_releases_what_left_and_holds_what_entered(erp):
    created = order(erp, external="P1", sku="demo.aparelho")
    assert held(erp) == (Decimal(1), Decimal(0))
    reply = change(
        erp, created["id"], [{"sku": "demo.fone", "quantity": "1", "unit_price": "10.00"}]
    )
    assert reply["version"] == 1 and reply["requirements"] == {"demo.fone": "1.000"}
    assert held(erp) == (Decimal(0), Decimal(1))
    status, data = doc(erp, created["id"])
    assert status == "reserved" and data["version"] == 1
    assert [i["sku"] for i in data["items"]] == ["demo.fone"]
    assert data["external_id"] == "P1" and data["total"] == "10.00"
    assert set(data["product_snapshots"]) == {"demo.aparelho", "demo.fone"}
    with erp.connection() as db:
        (kept,) = order_items.history(db, created["id"])
    assert kept["reason"] == "teste" and kept["version"] == 1
    assert [i["sku"] for i in kept["items_before"]] == ["demo.aparelho"]
    assert [i["sku"] for i in kept["items"]] == ["demo.fone"]
    assert (kept["total_before"], kept["total"]) == ("10.00", "10.00")
    assert kept["requirements_before"] == {"demo.aparelho": "1.000"}


def test_adding_a_line_with_the_discount_raised_keeps_the_total(erp):
    """The gift and Pedidos 2's Incluir: R$ 0,01 a unit and the order's discount up the same."""
    created = order(
        erp, external="P2", items=[{"sku": "demo.aparelho", "quantity": "1", "unit_price": "100"}]
    )
    reply = change(
        erp,
        created["id"],
        [
            {"sku": "demo.aparelho", "quantity": "1", "unit_price": "100"},
            {"sku": "demo.fone", "quantity": "2", "unit_price": "0.01"},
        ],
        discount="0.02",
    )
    assert reply["total"] == "100.00" and held(erp) == (Decimal(1), Decimal(2))
    _, data = doc(erp, created["id"])
    assert (data["subtotal"], data["discount"], data["total"]) == ("100.02", "0.02", "100.00")


def test_taking_a_line_out_lowers_the_total_and_frees_its_stock(erp):
    created = order(erp, external="P3", items=TWO)
    assert held(erp) == (Decimal(1), Decimal(2))
    reply = change(erp, created["id"], [TWO[0]])
    assert reply["total"] == "100.00" and held(erp) == (Decimal(1), Decimal(0))
    _, data = doc(erp, created["id"])
    assert data["requirements"] == {"demo.aparelho": "1.000"} and data["subtotal"] == "100.00"


def test_a_kit_for_one_of_its_parts_needs_no_free_stock(erp):
    """Everything free is held by other orders: what leaves is released before what enters."""
    created = order(erp, external="P4", sku="demo.kit")
    order(erp, external="OUTRO", sku="demo.aparelho", quantity="7")
    assert balance(erp, "demo.aparelho")[2] == 0, "no free unit left"
    change(erp, created["id"], [{"sku": "demo.aparelho", "quantity": "1", "unit_price": "10.00"}])
    assert held(erp) == (Decimal(8), Decimal(0))


def test_without_free_stock_nothing_changes(erp):
    created = order(erp, external="P5", sku="demo.aparelho")
    before = held(erp), doc(erp, created["id"])
    with pytest.raises(ERPError) as refused:
        change(
            erp,
            created["id"],
            [
                {"sku": "demo.aparelho", "quantity": "1", "unit_price": "10.00"},
                {"sku": "demo.fone", "quantity": "6", "unit_price": "0.01"},
            ],
        )
    assert refused.value.code == "insufficient_stock" and refused.value.status == 409
    assert "demo.fone" in refused.value.message
    assert (held(erp), doc(erp, created["id"])) == before
    with erp.connection() as db:
        assert order_items.history(db, created["id"]) == []


def test_what_is_refused(erp):
    created = order(erp, external="P6", items=TWO)
    one = [TWO[0]]
    for payload, code in (
        ({"id": created["id"], "items": one}, "order_items_fields"),
        ({"id": created["id"], "items": one, "reason": "x", "outro": 1}, "order_items_fields"),
        ({"id": created["id"], "items": None, "reason": "x"}, "invalid_items"),
        ({"id": created["id"], "items": [TWO[0]] * 201, "reason": "x"}, "invalid_items"),
        ({"id": created["id"], "items": one, "reason": "x", "version": 3}, "order_items_version"),
        (
            {"id": created["id"], "items": one, "reason": "x", "discount": "100.01"},
            "order_discount",
        ),
        (
            {
                "id": created["id"],
                "items": [{"sku": "nao.existe", "quantity": "1", "unit_price": "1"}],
                "reason": "x",
            },
            "product_not_found",
        ),
    ):
        with pytest.raises(ERPError) as refused:
            run(erp, "order.items", payload)
        assert refused.value.code == code, payload
    assert doc(erp, created["id"])[1].get("version", 0) == 0 and held(erp) == (
        Decimal(1),
        Decimal(2),
    )
    # The same items and discount: nothing to do, no version spent.
    assert change(erp, created["id"], TWO)["unchanged"] is True
    assert change(erp, created["id"], TWO, version=0, discount="0")["unchanged"] is True


def test_only_before_the_stock_leaves(erp):
    shipped = order(erp, external="P7", sku="demo.aparelho")
    run(erp, "order.ship", {"id": shipped["id"]})
    cancelled = order(erp, external="P8", sku="demo.aparelho")
    run(erp, "order.cancel", {"id": cancelled["id"]})
    for identifier in (shipped["id"], cancelled["id"]):
        with pytest.raises(ERPError) as refused:
            change(erp, identifier, [{"sku": "demo.fone", "quantity": "1", "unit_price": "1"}])
        assert refused.value.code == "order_items_stage" and refused.value.status == 409
    invoiced = order(erp, external="P9", sku="demo.aparelho")
    with erp.connection() as db:
        columns = [c[1] for c in db.execute("PRAGMA table_info(fiscal_invoices)")]
        values = {"id": "nf-1", "order_id": invoiced["id"], "status": "authorized"}
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("PRAGMA ignore_check_constraints=ON")
        db.execute(
            f"INSERT INTO fiscal_invoices ({','.join(columns)}) "  # noqa: S608 - test table
            f"VALUES ({','.join('?' * len(columns))})",
            [values.get(c, "") for c in columns],
        )
        db.commit()
    with pytest.raises(ERPError) as refused:
        change(erp, invoiced["id"], [{"sku": "demo.fone", "quantity": "1", "unit_price": "1"}])
    assert refused.value.code == "order_items_invoice"


# ---------------------------------------------------------------- DaVinci's real requests

DAVINCI = r"""
import json, sys
from datetime import date
from app.services.logistica_bling import build_observacoes_put_body, compose_observacoes
from app.services.prioridade_estoque import aplicar_trocas_nos_itens
from app.services import pedido_alteracoes
ask = json.load(sys.stdin)
order, what = ask["order"], ask["what"]
if what["kind"] == "trocar":
    hoje = date(2026, 11, 30)
    body = build_observacoes_put_body(
        order, compose_observacoes(order.get("observacoes"), what["line"], hoje=hoje)
    )
    body["itens"], done = aplicar_trocas_nos_itens(
        body.get("itens") or [],
        [{"antigo": what["antigo"], "alvo": what["sku"], "alvo_id": what["id"],
          "alvo_nome": what["sku"]}],
        substituir=True,
    )
    assert done
elif what["kind"] == "incluir":
    # Pedidos 2 › Incluir (M-188): Qtd 1 a 0,01 e o desconto do pedido +0,01.
    body = pedido_alteracoes.corpo_para_incluir(
        order, sku=what["sku"], produto={"id": what["id"]}, nome=what["sku"]
    )
    assert pedido_alteracoes.corpo_so_inclui(order, body, what["sku"])
elif what["kind"] == "tirar_o_unico":
    # Pedidos › lixeira no único produto (o pedido fake, 07/12): o pedido fica sem produto.
    body, _ = pedido_alteracoes.corpo_para_tirar_o_unico(order, sku=what["sku"])
    assert pedido_alteracoes.corpo_so_tira_o_unico(order, body, what["sku"])
else:
    # Pedidos 2 › lixeira (M-189): a linha sai e o valor dela passa para o `recebe`.
    body, _ = pedido_alteracoes.corpo_para_tirar(
        order, sku=what["sku"], sku_recebe=what["recebe"]
    )
    assert pedido_alteracoes.corpo_so_tira(order, body, what["sku"], what["recebe"])
print(json.dumps(body))
"""


def davinci_body(raw, **what):
    """The PUT body as DaVinci's own code builds it, in its own process (production settings)."""
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", DAVINCI],
        input=json.dumps({"order": raw, "what": what}),
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])},
    )
    return json.loads(done.stdout)


def test_davinci_swap_include_and_remove_change_the_own_order(erp, client):
    created = order(
        erp,
        external="LOJA-ITENS",
        items=[{"sku": "demo.aparelho", "quantity": "1", "unit_price": "639.73"}],
    )
    identifier = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-ITENS"]))[0]["id"]
    # What Pedidos 2 asks before including or swapping: the product, active, with its stock.
    fone = go(client.find_active_product_by_sku("demo.fone", estrito=True))
    assert fone["sku"] == "demo.fone" and fone["id"] and float(fone["stock"]) == 5

    # 1. Alterar (and the swap of Atendimento): the same line with another product.
    raw = go(client.get_order(identifier))
    body = davinci_body(
        raw, kind="trocar", antigo="demo.aparelho", sku="demo.fone", id=fone["id"], line="TROCA"
    )
    go(client.update_order(identifier, body))
    after = go(client.get_order(identifier))
    assert [(i["codigo"], i["quantidade"], i["valor"]) for i in after["itens"]] == [
        ("demo.fone", 1.0, 639.73)
    ]
    assert after["total"] == raw["total"] == 639.73 and after["situacao"]["id"] == 6
    assert after["observacoes"].startswith("30/11 - TROCA")
    assert held(erp) == (Decimal(0), Decimal(1))

    # 2. Incluir (M-188): Qtd 1 at R$ 0,01, the discount up the same, the total as it was.
    aparelho = go(client.find_active_product_by_sku("demo.aparelho", estrito=True))
    body = davinci_body(after, kind="incluir", sku="demo.aparelho", id=aparelho["id"])
    go(client.update_order(identifier, body))
    included = go(client.get_order(identifier))
    assert [(i["codigo"], i["quantidade"], i["valor"]) for i in included["itens"]] == [
        ("demo.fone", 1.0, 639.73),
        ("demo.aparelho", 1.0, 0.01),
    ]
    assert included["desconto"] == {"valor": 0.01, "unidade": "REAL"}
    assert included["total"] == 639.73 and included["totalProdutos"] == 639.74
    assert included["parcelas"][0]["valor"] == 639.73
    assert held(erp) == (Decimal(1), Decimal(1))

    # 3. The trash (M-189): the line goes and its value passes to the one that stays; the
    #    discount, the total and the installment as they were.
    body = davinci_body(included, kind="tirar", sku="demo.fone", recebe="demo.aparelho")
    go(client.update_order(identifier, body))
    removed = go(client.get_order(identifier))
    assert [(i["codigo"], i["quantidade"], i["valor"]) for i in removed["itens"]] == [
        ("demo.aparelho", 1.0, 639.74)
    ]
    assert removed["desconto"] == {"valor": 0.01, "unidade": "REAL"}
    assert removed["total"] == 639.73 and removed["parcelas"][0]["valor"] == 639.73
    assert held(erp) == (Decimal(1), Decimal(0))
    status, data = doc(erp, created["id"])
    assert status == "reserved" and data["version"] == 3 and data["external_id"] == "LOJA-ITENS"
    with erp.connection() as db:
        assert [h["version"] for h in order_items.history(db, created["id"])] == [3, 2, 1]


def test_davinci_gets_the_refusal_with_the_reason_and_nothing_changes(erp, client):
    created = order(erp, external="LOJA-RECUSA", sku="demo.aparelho")
    identifier = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-RECUSA"]))[0]["id"]
    raw = go(client.get_order(identifier))
    fone = go(client.find_active_product_by_sku("demo.fone", estrito=True))
    # Another order holds the 5 fones: Incluir (Qtd 1) finds no free balance.
    order(erp, external="LOJA-OUTRA", sku="demo.fone", quantity="5")
    body = davinci_body(raw, kind="incluir", sku="demo.fone", id=fone["id"])
    with pytest.raises(httpx.HTTPStatusError) as refused:
        go(client.update_order(identifier, body))
    assert refused.value.response.status_code == 409
    # The shape DaVinci reads the reason from (error.fields[].msg), with no "Bling" in it.
    error = refused.value.response.json()["error"]
    assert error["fields"] == [
        {"code": "insufficient_stock", "msg": "Saldo livre insuficiente para demo.fone."}
    ]
    assert go(client.get_order(identifier))["itens"] == raw["itens"]
    assert (
        held(erp) == (Decimal(1), Decimal(5)) and doc(erp, created["id"])[1].get("version", 0) == 0
    )
    # Emptied with a discount still on it, a percent discount and a line without a code are
    # refused too (an order left without product carries no discount: the fake order tests).
    for wrong in (
        {**body, "itens": []},
        {**body, "itens": raw["itens"], "desconto": {"valor": 5, "unidade": "PERCENTUAL"}},
        {**body, "itens": [{"quantidade": 1, "valor": 1}]},
    ):
        with pytest.raises(httpx.HTTPStatusError) as refused:
            go(client.update_order(identifier, wrong))
        assert refused.value.response.status_code == 422


def test_a_put_that_changes_no_item_is_still_only_the_notes(erp, client):
    created = order(erp, external="LOJA-OBS", items=TWO)
    identifier = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-OBS"]))[0]["id"]
    raw = go(client.get_order(identifier))
    # The items in another order and the same discount: nothing to change in the order.
    go(client.update_order(identifier, {**raw, "itens": raw["itens"][::-1], "observacoes": "nota"}))
    assert go(client.get_order(identifier))["observacoes"] == "nota"
    assert doc(erp, created["id"])[1].get("version", 0) == 0
    with erp.connection() as db:
        assert order_items.history(db, created["id"]) == []


# ---------------------------------------------------------------- the fake order (07/12/2026)


def test_an_order_can_be_left_without_product_and_holds_nothing(erp):
    """The fake order: in Bling it had to carry a fake product, because an order there is not
    saved without one. Here its product is simply taken out."""
    created = order(erp, external="FAKE-1", items=TWO)
    assert held(erp) == (Decimal(1), Decimal(2))
    out = change(erp, created["id"], [])
    assert (out["items"], out["total"], out["requirements"]) == ([], "0.00", {})
    assert held(erp) == (Decimal(0), Decimal(0))
    status, data = doc(erp, created["id"])
    assert status == "reserved" and data["items"] == [] and data["subtotal"] == "0.00"
    with erp.connection() as db:
        last = order_items.history(db, created["id"])[0]
    assert [i["sku"] for i in last["items_before"]] == ["demo.aparelho", "demo.fone"]
    assert last["items"] == []
    assert (last["total_before"], last["total"]) == ("140.00", "0.00")
    # The same request again changes nothing; a product can come back, as in any order.
    assert change(erp, created["id"], []).get("unchanged") is True
    change(erp, created["id"], TWO[:1])
    assert held(erp) == (Decimal(1), Decimal(0)) and doc(erp, created["id"])[1]["total"] == "100.00"


def test_without_product_the_discount_goes_with_it_unless_another_is_given(erp):
    created = order(erp, external="FAKE-2", items=TWO)
    change(erp, created["id"], TWO, discount="15.00")
    assert doc(erp, created["id"])[1]["total"] == "125.00"
    change(erp, created["id"], [])
    data = doc(erp, created["id"])[1]
    assert (data["discount"], data["total"]) == ("0.00", "0.00")
    with pytest.raises(ERPError) as refused:
        change(erp, created["id"], [], discount="1.00")
    assert refused.value.code == "order_discount"


def test_the_fake_order_goes_its_whole_way_without_touching_the_stock(erp, client):
    """DaVinci's PUT with "itens": [] and the situations after it: label ready, shipped, the
    margin wait and its way back, the cancellation. No product moves at any step."""
    created = order(erp, external="LOJA-FAKE", sku="demo.aparelho")
    start = balance(erp)
    identifier = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-FAKE"]))[0]["id"]
    raw = go(client.get_order(identifier))
    free = (start[0], start[1] - 1, start[2] + 1)
    # The body DaVinci's trash builds for the only product of the order (its own code).
    body = davinci_body(raw, kind="tirar_o_unico", sku="demo.aparelho")
    assert body["itens"] == [] and body["desconto"] == {"valor": 0, "unidade": "REAL"}
    go(client.update_order(identifier, body))
    after = go(client.get_order(identifier))
    assert after["parcelas"] == [] or sum(p["valor"] for p in after["parcelas"]) == 0
    assert (after["itens"], after["totalProdutos"], after["total"]) == ([], 0.0, 0.0)
    assert after["situacao"]["id"] == 6 and balance(erp) == free

    def status():
        return next(o for o in erp.snapshot()["orders"] if o["id"] == created["id"])["status"]

    def move(*situations):
        for situation in situations:
            assert go(client.update_order_situacao(identifier, situation)) is True

    move(83955, 9, 6, 21)  # the margin wait approved by the two steps, then the label
    assert balance(erp) == free and status() == "reserved"
    # An absent "itens" still changes nothing: the order stays without product.
    go(client.update_order(identifier, {k: v for k, v in after.items() if k != "itens"}))
    assert go(client.get_order(identifier))["itens"] == []
    move(15, 83953)  # shipped and delivered: nothing left the stock
    assert balance(erp) == free and status() == "shipped"
    listed = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-FAKE"]))[0]
    assert listed["id"] == identifier and listed["situacao"]["id"] == 83953
    # Another one, cancelled after its product was taken out.
    order(erp, external="LOJA-FAKE-2", sku="demo.aparelho")
    second = go(client.list_pedidos_vendas(numeros_lojas=["LOJA-FAKE-2"]))[0]["id"]
    go(client.update_order(second, {**go(client.get_order(second)), "itens": []}))
    assert go(client.update_order_situacao(second, 12)) is True
    assert balance(erp) == free
