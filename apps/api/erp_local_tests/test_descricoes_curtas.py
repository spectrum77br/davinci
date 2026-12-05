"""Produtos 2 › Excel (M-487): the Descrição curta of the rows in one read, as plain text, only
when the sheet is built; the light product of the page's state never carries it."""

import pytest
from test_consulta import LOCAL, app_client, mirrored
from test_core import run

from app.erp_local import access, consulta, product_details
from app.erp_local.core import ERPError

ROUTE = "/api/erp-local/products/descricoes-curtas"


def curta(erp, sku, html):
    run(erp, "product.update", {"sku": sku, "version": 0, "data": {"short_description_html": html}})


def test_one_read_gives_the_plain_text_of_the_codes_asked_that_have_one(erp):
    curta(erp, "demo.aparelho", "<p>Celular <b>robusto</b></p><p>IP68 &amp; 5G</p>")
    curta(erp, "demo.fone", "<p>Fone</p>")
    asked = ["demo.aparelho", "demo.kit", "nao.existe", "demo.aparelho"]
    with erp.connection() as db:
        got = product_details.short_descriptions(db, {"skus": asked})
    # demo.kit has none; nao.existe is no product; demo.fone was not asked.
    assert got == {"descricoes": {"demo.aparelho": "Celular robusto\nIP68 & 5G"}}
    with erp.connection() as db:
        assert product_details.short_descriptions(db, {"skus": []}) == {"descricoes": {}}


def test_a_table_keeps_its_cells_apart(erp):
    curta(
        erp,
        "demo.aparelho",
        "<p>Ficha</p><table><tbody><tr><th>Tela</th><td>6,5 polegadas</td></tr>"
        "<tr><td>Bateria</td><td>5000 mAh</td></tr></tbody></table><p>Fim</p>",
    )
    with erp.connection() as db:
        got = product_details.short_descriptions(db, {"skus": ["demo.aparelho"]})
    assert got == {
        "descricoes": {"demo.aparelho": "Ficha\nTela 6,5 polegadas\nBateria 5000 mAh\nFim"}
    }


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"skus": "demo.aparelho"},
        {"skus": [7]},
        {"skus": [""]},
        {"skus": ["x" * 121]},
        {"skus": ["demo.aparelho"] * (product_details.SHORT_DESCRIPTIONS_MAX + 1)},
    ],
)
def test_a_bad_list_is_refused(erp, body):
    with erp.connection() as db, pytest.raises(ERPError) as refused:
        product_details.short_descriptions(db, body)
    assert refused.value.code == "invalid_skus"


def test_the_route_reads_in_consulta_and_the_light_state_never_carries_it(tmp_path):
    with app_client(tmp_path) as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        curta(erp, "demo.aparelho", "<p>Curta</p>")
        mirrored(erp)
        state = c.get("/api/erp-local/state").json()
        assert state["consulta"]["active"] is True
        got = c.post(ROUTE, json={"skus": ["demo.aparelho", "demo.fone"]}, headers=LOCAL)
        assert got.status_code == 200, got.text
        assert got.json() == {"descricoes": {"demo.aparelho": "Curta"}}
        assert c.post(ROUTE, json={"skus": ["demo.aparelho"]}).status_code == 403
        bad = c.post(ROUTE, json={"skus": 1}, headers=LOCAL)
        assert bad.status_code == 422 and bad.json()["code"] == "invalid_skus"
        aparelho = next(p for p in state["products"] if p["sku"] == "demo.aparelho")
        assert "short_description_html" not in aparelho.get("details", {})
        full = c.get("/api/erp-local/products/demo.aparelho/full").json()
        assert full["details"]["short_description_html"] == "<p>Curta</p>"
    assert ROUTE in consulta.READ_POSTS and not consulta.refuses("POST", ROUTE)
    assert access.route_area(ROUTE) == "cadastros"
    assert ROUTE.startswith(access.FOLLOW_POSTS) and ROUTE not in access.ADMIN_ROUTES
