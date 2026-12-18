"""Physical Bling sales have a system number and no marketplace/order authority."""

# ruff: noqa: F811 - fixtures imported from the shared sales suite

import pytest
from test_store_sales_excel import sheet_of
from test_store_sales_lista import base, cold, lista  # noqa: F401

from app.erp_local import bling_presencial, store_sales_excel, store_sales_resumo
from app.erp_local.core import ERPError


def order(number, items, total="0.00", equipe=3):
    return {
        "number": number,
        "name": "Venda Presencial",
        "sales_team": 100 + equipe,
        "equipe_numero": str(equipe),
        "day": "2026-12-09",
        "total": total,
        "situation": "15",
        "items": [
            {"sku": sku, "name": name, "quantity": "2", "price": "0.00"} for sku, name in items
        ],
    }


def test_presencial_list_summary_excel_and_fences(base):
    a = order("205001", [("a001.pi", "Brinde da venda"), ("a001.pi", "Segundo brinde")])
    b = order("205002", [("a001.pi", "Primeiro item"), ("a001.ci", "Item de outra equipe")])
    assert bling_presencial.run(base, reader=lambda _: [a, b]) == {"orders": 2}
    rows = lista(base, {"plataformas": ["presencial"]})["items"]
    assert len(rows) == 2
    venda = next(row for row in rows if row["bling_number"] == a["number"])
    assert (venda["number"], venda["total"], venda["equipe"], venda["plataforma"]) == (
        "",
        "0.00",
        "3",
        "Presencial",
    )
    assert [i["nome"] for i in venda["itens"]] == ["Brinde da venda", "Segundo brinde"]
    fence = {"equipes": ["3"], "tags": ["pi"]}
    assert [
        r["bling_number"]
        for r in lista(base, {"plataformas": ["presencial"], "cerca": fence})["items"]
    ] == [a["number"]]
    assert lista(base, {"q": a["number"], "cerca": {"equipes": ["2"]}})["total"] == 0
    assert lista(base, {"q": b["number"], "cerca": fence})["total"] == 0
    with base.connection() as db:
        resumo = store_sales_resumo.resumo(db, "presencial", bling_presencial.STORE, a["number"])
        assert (resumo["number"], resumo["bling_number"], resumo["totais"]["total"]) == (
            "",
            a["number"],
            "0.00",
        )
        assert [p["nome"] for p in resumo["produtos"]] == ["Brinde da venda", "Segundo brinde"]
        with pytest.raises(ERPError):
            store_sales_resumo.resumo(db, "presencial", "12", a["number"])
        marked = [
            {"channel": "presencial", "store_id": bling_presencial.STORE, "number": a["number"]}
        ]
        content, size = store_sales_excel.workbook(
            db, {"cerca": fence, "colunas": [], "marcados": marked}
        )
        assert size == 1
        # M-1044: sem o nº da plataforma, a 1ª coluna leva o nº que a venda já tem (antes "—").
        assert sheet_of(content)[1] == [a["number"]]


def test_failed_read_preserves_last_good_copy_and_valid_empty_clears_it(base):
    original = order("205001", [("a001.pi", "A")])
    bling_presencial.run(base, reader=lambda _: [original])
    for invalid in (None, [original, original], [{"other": True}]):
        assert "state" in bling_presencial.run(base, reader=lambda _, rows=invalid: rows)
        assert lista(base, {"plataformas": ["presencial"]})["total"] == 1
    bling_presencial.run(base, reader=lambda _: [])
    assert lista(base, {"plataformas": ["presencial"]})["total"] == 0


def test_venda_lida_no_canal_tem_preferencia_pelo_numero_bling_sem_confundir_o_do_marketplace(base):
    # Base has a Mercado Livre sale with external number 2000016301250687 and Bling 310854.
    arrived = order("310854", [("a001.pi", "Snapshot anterior")])
    other = order("2000016301250687", [("a001.pi", "Outra venda presencial")])
    bling_presencial.run(base, reader=lambda _: [arrived, other])
    rows = lista(base, {"plataformas": ["presencial"]})["items"]
    assert [r["bling_number"] for r in rows] == ["2000016301250687"]
    original = lista(base, {"q": "310854"})["items"]
    assert len(original) == 1 and original[0]["channel"] == "ml"
