"""O ERP relê as descrições de exibição e conserva os itens usados pelas reservas."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.erp_local import bling_mirror, bling_old_orders
from app.models import BlingOrder, PedidoAjusteLocal


def _local(consulta: str) -> str:
    """O search_path da conexão de teste aponta para as tabelas descartáveis da suíte."""
    return consulta.replace("davinci.bling_orders", "bling_orders").replace(
        "davinci.pedido_ajuste_local", "pedido_ajuste_local"
    )


@pytest.mark.parametrize(
    "consulta", [bling_mirror.ORDERS_SQL, bling_old_orders.SQL], ids=["30d", "180d"]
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
    vendas = (await db.execute(text(_local(consulta)))).scalar_one()
    venda = next(v for v in vendas if v["store_number"] == "TESTE-LINHAS-ERP")
    assert [(i["sku"], i["quantity"]) for i in venda["items"]] == [("SKU-do-canal", "2")]
    assert [(i["sku"], i["name"], i["quantity"]) for i in venda["display_items"]] == [
        ("KIT.pi", "Descrição editada da primeira", "1"),
        ("KIT.pi", "Descrição da segunda unidade", "1"),
        ("brinde.pi", "Brinde separado", "1"),
    ]


async def test_venda_presencial_sem_marketplace_mantem_linhas_e_somente_a_loja_de_venda(db):
    from app.erp_local import bling_presencial

    await db.execute(
        text(
            "CREATE TEMP TABLE loja_presencial_teste "
            "(account_name text, sales_team int, platform text, bling_store_id text)"
        )
    )
    await db.execute(
        text(
            "INSERT INTO loja_presencial_teste VALUES "
            "('Loja alterada',103,'presencial',:loja),"
            "('Devolução/Balanço',102,'presencial','987654321')"
        ),
        {"loja": bling_presencial.STORE},
    )
    for version, num, channel_number, store, status, idx, sku in [
        (5000, "998000", None, bling_presencial.STORE, "15", 0, "antigo"),
        (5001, "998000", None, bling_presencial.STORE, "15", 0, "repetido"),
        (5001, "998000", None, bling_presencial.STORE, "15", 1, "repetido"),
        (5001, "998000", None, bling_presencial.STORE, "excluido", 2, "removido"),
        (5002, "998001", None, "987654321", "15", 0, "balanco"),
        (5003, "998002", "market-1", bling_presencial.STORE, "15", 0, "com-plataforma"),
        (5004, "998003", None, bling_presencial.STORE, "15", 0, "versao-antiga"),
        (5005, "998003", None, bling_presencial.STORE, "excluido", 0, "versao-removida"),
    ]:
        db.add(
            BlingOrder(
                bling_id=version,
                numero=num,
                numeroloja=channel_number,
                loja=store,
                situacao=status,
                data=datetime.now(UTC),
                total=0,
                item_index=idx,
                item_codigo=sku,
                item_descricao=f"Linha {idx}",
                item_quantidade=idx,
                itemvalor=0,
            )
        )
    await db.flush()
    sql = (
        bling_presencial.SQL.replace("davinci.bling_orders", "bling_orders")
        .replace("davinci.store_info", "loja_presencial_teste")
        .replace("davinci.equipes", "equipes")
    )
    result = (await db.execute(text(sql))).scalar_one()
    # M-939: o número da equipe vem do cadastro (davinci.equipes), na mesma leitura.
    assert [(r["number"], r["name"], r["sales_team"], r["equipe_numero"]) for r in result] == [
        ("998000", "Loja alterada", 103, "3")
    ]
    assert [(i["sku"], i["name"], i["quantity"]) for i in result[0]["items"]] == [
        ("repetido", "Linha 0", "1"),
        ("repetido", "Linha 1", "1"),
    ]


async def test_m831_a_copia_e_a_venda_presencial_alcancam_180_dias_e_nao_mais(db):
    """M-831 (14/12/2026): a cópia dos pedidos antigos e a Venda Presencial vão até 180 dias (eram 92).
    Um pedido de ~4 meses (como o de 01/08/2026 visto em 13/12) passa a vir; um de mais de 180, não."""
    from app.erp_local import bling_presencial

    await db.execute(
        text(
            "CREATE TEMP TABLE loja_presencial_m831 "
            "(account_name text, sales_team int, platform text, bling_store_id text)"
        )
    )
    await db.execute(
        text("INSERT INTO loja_presencial_m831 VALUES ('Presencial',103,'presencial',:loja)"),
        {"loja": bling_presencial.STORE},
    )
    agora = datetime.now(UTC)
    idades = {"M831-30": 30, "M831-100": 100, "M831-134": 134, "M831-179": 179, "M831-182": 182}
    for n, (loja_numero, dias) in enumerate(idades.items()):
        for loja, numeroloja, numero in (
            ("100", loja_numero, str(831000 + n)),
            (bling_presencial.STORE, None, str(832000 + n)),
        ):
            db.add(
                BlingOrder(
                    bling_id=8310 + n if loja == "100" else 8320 + n,
                    numero=numero,
                    numeroloja=numeroloja,
                    situacao="9",
                    data=agora - timedelta(days=dias),
                    loja=loja,
                    total=10,
                    item_index=0,
                    item_codigo="dg113",
                    item_descricao="Linha",
                    item_quantidade=1,
                    itemvalor=10,
                    itens=[{"codigo": "dg113", "quantidade": "1", "valor": "10"}],
                )
            )
    await db.flush()
    copia = (await db.execute(text(_local(bling_old_orders.SQL)))).scalar_one()
    assert sorted(v["store_number"] for v in copia if v["store_number"].startswith("M831-")) == [
        "M831-100",
        "M831-134",
        "M831-179",
        "M831-30",
    ]
    sql = (
        bling_presencial.SQL.replace("davinci.bling_orders", "bling_orders")
        .replace("davinci.store_info", "loja_presencial_m831")
        .replace("davinci.equipes", "equipes")
    )
    presencial = (await db.execute(text(sql))).scalar_one()
    assert sorted(r["number"] for r in presencial) == ["832000", "832001", "832002", "832003"]
    assert bling_old_orders.DAYS == 180 and "current_date - 180" in bling_presencial.SQL


@pytest.mark.parametrize(
    ("consulta", "dias"),
    [(bling_mirror.ORDERS_SQL, 0), (bling_old_orders.SQL, 40)],
    ids=["30d", "180d"],
)
async def test_o_pedido_que_a_lixeira_esvaziou_vai_ao_erp_como_sem_produto(db, consulta, dias):
    """17/12/2026, o pedido fake: a lixeira do DaVinci tirou o único produto (a retirada sem quem
    receba) e o espelho guarda só a linha do pedido, com `itens` vazio. O ERP lê `sem_produto` e
    para de mostrar os itens da venda na loja. Sem a retirada (o pedido sem item por outro
    motivo), ou com `itens` que não é lista, a marca é falsa — e a leitura nunca quebra. Vale
    também na leitura dos 180 dias (`bling_old_orders`): passados os 30 do espelho vivo, a venda
    não volta a mostrar o produto da loja."""
    agora = datetime.now(UTC) - timedelta(days=dias)
    for bling_id, loja, itens in (
        (970001, "FAKE-VAZIO", []),
        (970002, "SEM-ITEM-DA-CONTA", []),
        (970003, "ITENS-ESTRANHOS", {"codigo": "x"}),
        (970004, "COM-PRODUTO", [{"codigo": "dg090.pi", "quantidade": "1"}]),
    ):
        db.add(
            BlingOrder(
                bling_id=bling_id,
                numero=str(bling_id),
                numeroloja=loja,
                situacao="83953",
                data=agora,
                total=12,
                item_index=0,
                item_codigo="dg090.pi" if loja == "COM-PRODUTO" else None,
                itens=itens,
            )
        )
    for bling_id in (970001, 970004):
        db.add(PedidoAjusteLocal(bling_id=bling_id, tipo="tirar", codigo="x", codigo_recebe=""))
    db.add(PedidoAjusteLocal(bling_id=970002, tipo="tirar", codigo="y", codigo_recebe="z"))
    await db.flush()
    vendas = (await db.execute(text(_local(consulta)))).scalar_one()
    marca = {v["store_number"]: v["sem_produto"] for v in vendas}
    assert {k: marca[k] for k in ("FAKE-VAZIO", "SEM-ITEM-DA-CONTA", "ITENS-ESTRANHOS")} == {
        "FAKE-VAZIO": True,
        "SEM-ITEM-DA-CONTA": False,
        "ITENS-ESTRANHOS": False,
    }
    assert marca["COM-PRODUTO"] is False
    vazio = next(v for v in vendas if v["store_number"] == "FAKE-VAZIO")
    assert (vazio["items"], vazio["display_items"]) == ([], None)
