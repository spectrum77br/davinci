"""11/12/2026: o Custo do kit é a soma das peças (custo_kit.py).

Marco: "Faço o kit seguir a soma das peças no Estoque e na Vendas?" — "Sim, faz". O kit guardava
um custo à parte que não acompanhava as peças; quem lê o produto (a lista, o CSV que a Vendas e a
Compras leem, a API compatível) passa a receber a soma de Qtde × Custo. Com peça sem custo
guardado vale o custo guardado no kit, e nada é regravado. Só dados falsos."""

import csv
import io
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from app.erp_local import custo_kit
from app.erp_local.api import create_app

STATIC = Path(__file__).resolve().parents[1] / "app" / "erp_local" / "static"


def simples(erp, sku, custo):
    erp.command(
        str(uuid4()),
        "product.create",
        {"sku": sku, "name": "Mala " + sku, "kind": "simple", "cost_price": custo},
    )


def kit(erp, sku, custo, *partes):
    erp.command(
        str(uuid4()),
        "product.create",
        {
            "sku": sku,
            "name": "Kit " + sku,
            "kind": "kit",
            "cost_price": custo,
            "components": [{"sku": s, "quantity": str(q)} for s, q in partes],
        },
    )


def lido(erp, sku):
    return next(p for p in erp.snapshot()["products"] if p["sku"] == sku)


def guardado(erp, sku):
    with erp.connection() as db:
        return db.execute("SELECT cost_price FROM product_pricing WHERE sku=?", (sku,)).fetchone()[
            0
        ]


def test_pela_soma():
    custos = {"t.12": "36.0000", "t.24": "155", "t.8": "0", "t.vazio": "", "t.nada": None}
    um = [{"sku": "t.12", "quantity": "1"}, {"sku": "t.24", "quantity": "1"}]
    assert custo_kit.pela_soma(um, custos) == "191.0000"
    assert custo_kit.pela_soma([{"sku": "t.12", "quantity": "2.5"}], custos) == "90.0000"
    # Zero é custo (a peça de brinde); vazio, sem linha ou texto que não é número não são.
    assert custo_kit.pela_soma([*um, {"sku": "t.8", "quantity": "3"}], custos) == "191.0000"
    for peca in ("t.vazio", "t.nada", "t.fora"):
        assert custo_kit.pela_soma([*um, {"sku": peca, "quantity": "1"}], custos) is None
    assert custo_kit.pela_soma(um, {**custos, "t.24": "abc"}) is None
    assert custo_kit.pela_soma(um, {**custos, "t.24": "-1"}) is None
    # Sem peça, ou com quantidade que não é número acima de zero: o custo guardado no kit.
    assert custo_kit.pela_soma([], custos) is None
    assert custo_kit.pela_soma(None, custos) is None
    for quantidade in ("0", "", None, "x"):
        assert custo_kit.pela_soma([{"sku": "t.12", "quantity": quantidade}], custos) is None


def test_o_kit_le_a_soma_das_pecas_e_acompanha_a_peca(erp):
    simples(erp, "t.12", "26")
    simples(erp, "t.24", "155")
    kit(erp, "t.12.24", "181", ("t.12", 1), ("t.24", 1))
    kit(erp, "t.conj", "999", ("t.12", 2), ("t.24", 1))
    assert lido(erp, "t.12.24")["cost_price"] == "181.0000"
    assert lido(erp, "t.conj")["cost_price"] == "207.0000"  # 2 × 26 + 155, não os 999 guardados
    assert lido(erp, "t.12.24")["cost_from_parts"] is True
    # O simples segue com o custo dele, e não é "soma".
    assert lido(erp, "t.12")["cost_price"] == "26.0000"
    assert lido(erp, "t.12")["cost_from_parts"] is False

    # O custo da peça muda (o caso do Marco): os dois kits acompanham na hora…
    with erp.connection() as db:
        db.execute("UPDATE product_pricing SET cost_price='36.0000' WHERE sku='t.12'")
    assert lido(erp, "t.12.24")["cost_price"] == "191.0000"
    assert lido(erp, "t.conj")["cost_price"] == "227.0000"
    # … também no produto aberto sozinho (a tela abre um de cada vez)…
    so_um = erp.snapshot(skus=["t.12.24"])["products"]
    assert [(p["sku"], p["cost_price"]) for p in so_um] == [("t.12.24", "191.0000")]
    # … e o número guardado no kit fica onde está: nada é regravado.
    assert guardado(erp, "t.12.24") == "181.0000"
    assert guardado(erp, "t.conj") == "999.0000"

    # Peça sem custo guardado: vale o custo guardado no kit, e o campo volta a ser dele.
    with erp.connection() as db:
        db.execute("UPDATE product_pricing SET cost_price='' WHERE sku='t.24'")
    sem = lido(erp, "t.12.24")
    assert (sem["cost_price"], sem["cost_from_parts"]) == ("181.0000", False)


def test_o_csv_que_a_vendas_le_traz_a_soma(tmp_path):
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        erp = c.app.state.erp
        simples(erp, "t.12", "36")
        simples(erp, "t.24", "155")
        kit(erp, "t.12.24", "181", ("t.12", 1), ("t.24", 1))
        answer = c.get("/api/erp-local/products.csv")
        assert answer.status_code == 200
        rows = list(csv.reader(io.StringIO(answer.content.decode("utf-8-sig")), delimiter=";"))
        custo = rows[0].index("Custo inicial")
        por_codigo = {r[0]: r[custo] for r in rows[1:]}
        assert por_codigo["t.12.24"] == "191.0000"
        assert por_codigo["t.12"] == "36.0000"


def test_na_tela_o_custo_do_kit_e_so_leitura():
    js = (STATIC / "product-details.js").read_text(encoding="utf-8")
    assert "const soma=!!product.cost_from_parts" in js
    assert "${consulta||soma?' readonly':''}" in js
    assert "O custo do kit é a soma das peças (aba Estrutura)." in js
