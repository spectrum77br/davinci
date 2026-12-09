"""O ERP relê as descrições de exibição e conserva os itens usados pelas reservas."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app.erp_local import bling_mirror, bling_old_orders
from app.models import BlingOrder


@pytest.mark.parametrize(
    "consulta", [bling_mirror.ORDERS_SQL, bling_old_orders.SQL], ids=["30d", "92d"]
)
async def test_espelho_le_linhas_da_versao_viva_ordenadas_por_item_index(db, consulta):
    raw = [
        {
            "codigo": "SKU-do-canal",
            "quantidade": "2",
            "descricao": "Texto antes da edição",
            "valor": "10",
        }
    ]
    for versao, indice, sku, descricao, situacao in (
        (900001, 0, "ANTIGO", "Versão anterior", "6"),
        (900002, 1, "KIT.pi", "Descrição da segunda unidade", "6"),
        (900002, 0, "KIT.pi", "Descrição editada da primeira", "6"),
        (900002, 2, "brinde.pi", "Brinde separado", "6"),
        (900002, 3, "removido", "Linha removida", "excluido"),
        (900003, 0, "removido", "Versão removida", "excluido"),
    ):
        db.add(
            BlingOrder(
                bling_id=versao,
                numero="777001",
                numeroloja="TESTE-LINHAS-ERP",
                situacao=situacao,
                data=datetime.now(UTC),
                loja="100",
                total=20,
                item_index=indice,
                item_codigo=sku,
                item_descricao=descricao,
                item_quantidade=None if sku == "brinde.pi" else 1,
                itemvalor=10,
                itens=raw,
            )
        )
    await db.flush()

    # O search_path da conexão de teste aponta para as tabelas descartáveis da suíte.
    vendas = (
        await db.execute(text(consulta.replace("davinci.bling_orders", "bling_orders")))
    ).scalar_one()
    venda = next(v for v in vendas if v["store_number"] == "TESTE-LINHAS-ERP")
    assert [(i["sku"], i["quantity"]) for i in venda["items"]] == [("SKU-do-canal", "2")]
    assert [(i["sku"], i["name"], i["quantity"]) for i in venda["display_items"]] == [
        ("KIT.pi", "Descrição editada da primeira", "1"),
        ("KIT.pi", "Descrição da segunda unidade", "1"),
        ("brinde.pi", "Brinde separado", "1"),
    ]
