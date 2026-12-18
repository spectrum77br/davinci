"""Pedidos 2 › Excel (M-175 item 5): marked or filtered sales, Layout columns, no limit of 200."""

# ruff: noqa: F811 - the fixtures come from test_store_sales_lista

import io

import pytest
from test_store_sales_lista import (  # noqa: F401 - fixtures
    LOCAL,
    SEM_EQUIPE,
    VORTAN,
    app_with_one_sale,
    base,
    cold,
    one_sale_in,
    prazos,
    volume,
)

from app.erp_local import (
    bling_mirror,
    consulta,
    store_sales_excel,
    store_sales_filtros,
    store_sales_resumo,
)
from app.erp_local.core import ERPError


def sheet_of(content):
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(content))
    # M-693 (10/12/2026): a tela é "Pedidos" e a planilha também (era "Pedidos de venda").
    return [[c.value for c in row] for row in book["Pedidos"].iter_rows()]


def test_excel_has_the_layout_columns_in_the_screen_order(base):
    body = {
        "situacoes": [6, 9],
        "colunas": [
            "pedido_marketplace",
            "data",
            "cliente",
            "total",
            "situacao",
            "plataforma",
            "conta",
            "produtos",
            "sku",
            "produtos_categoria",
            "produtos_condicoes",
            "centro_custo",
            "tag_envio",
            "cep",
            "etiqueta",
            "chamado",
        ],
        "por_sku": {
            "centro_custo": {"b112.16.20.24": "Mala"},
            "condicoes": {"DG090.pi+a001.pi": "Novo"},
        },
        "chamados": {"310854": "Encerrado"},
    }
    with base.connection() as db:
        content, count = store_sales_excel.workbook(db, body)
    rows = sheet_of(content)
    assert count == 2
    assert rows[0] == [
        "Pedido marketplace",
        "Data",
        "Cliente",
        "Total (R$)",
        "Situação",
        "Plataforma",  # M-785: o nome escrito, antes da Conta
        "Conta",
        "Descrição",
        "Código",
        "Produtos categoria",
        "Produtos condições",
        "Centro de custo",
        "Tag de envio",
        "CEP",
        "Etiqueta",
        "Chamado",
    ]
    assert rows[1] == [
        "261130KQCTTCRB",
        "29/11/2026",
        "Alex Douglas Oliveira Pinto",
        3095.0,
        "Em aberto",
        "Shopee",
        "vortan",  # M-785: a Conta só com o nome
        "Kit Celular Doogee 90 com fone",
        "dg090.pi+a001.pi",
        "Celular Kit",
        "Novo",
        "—",
        ".pi",
        "01310-100",
        "Aguardando",
        "—",
    ]
    assert rows[2] == [
        "2000016301250687",
        "27/11/2026",
        "—",
        3095.0,
        "Atendido",
        "ML",
        "marquezini",
        "b115.16.20.24\nKit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa",
        "b115.16.20.24\nb112.16.20.24",
        "—\nMala Kit",
        "—\n—",
        "—\nMala",
        "—\n—",
        "—",
        "—",
        "Encerrado",
    ]


def test_excel_reembolso_right_after_total_a_number_or_an_empty_cell(base):
    """M-696 (10/12/2026): Reembolso, the repair value typed in the Manutenção entry of the order in
    DaVinci's Devolução, comes from the browser (`reembolsos`, by the system's or the marketplace's
    number). A number with the Total's format; an order without a value gets an empty cell, never "—".
    """
    from openpyxl import load_workbook

    body = {
        "situacoes": [6, 9],
        "colunas": ["total", "reembolso"],
        # The system's number wins over the marketplace's (the screen looks them up in this order).
        "reembolsos": {"310854": 70.0, "2000016301250687": 999.0},
    }
    with base.connection() as db:
        content, count = store_sales_excel.workbook(db, body)
    assert count == 2
    assert sheet_of(content) == [
        ["Pedido marketplace", "Total (R$)", "Reembolso"],
        ["261130KQCTTCRB", 3095.0, None],
        ["2000016301250687", 3095.0, 70.0],
    ]
    cells = list(load_workbook(io.BytesIO(content))["Pedidos"].iter_rows(min_row=3))[0]
    assert (cells[2].data_type, cells[2].number_format) == ("n", "#,##0.00")
    # Only the marketplace's number (no case): found too.
    body["reembolsos"] = {"261130kqcttcrb": 1234.56}
    with base.connection() as db:
        content, _ = store_sales_excel.workbook(db, body)
    assert [r[2] for r in sheet_of(content)] == ["Reembolso", 1234.56, None]
    # Without the column, the values sent change nothing.
    body["colunas"] = ["total"]
    with base.connection() as db:
        content, _ = store_sales_excel.workbook(db, body)
    assert sheet_of(content)[0] == ["Pedido marketplace", "Total (R$)"]


def test_excel_sem_colunas_nao_tem_numero_rastreamento_nem_estoque(base):
    """M-1044 (17/12/2026, Prévia 185): sem colunas pedidas vão todas as do Layout, e o nº do
    sistema, o Rastreamento e o Estoque não estão mais entre elas. A 1ª coluna nomeia o pedido pelo
    nº na plataforma; a coluna antiga pedida por uma aba velha é recusada pelo nome."""
    with base.connection() as db:
        content, count = store_sales_excel.workbook(db, {"situacoes": [6, 9]})
    rows = sheet_of(content)
    assert count == 2
    assert rows[0][0] == "Pedido marketplace"
    assert not {"Número", "Rastreamento", "Estoque"}.intersection(rows[0])
    assert len(rows[0]) == len(store_sales_excel.COLUMNS)
    assert [r[0] for r in rows[1:]] == ["261130KQCTTCRB", "2000016301250687"]
    for antiga in ("numero", "rastreamento", "estoque"):
        with base.connection() as db, pytest.raises(ERPError) as refused:
            store_sales_excel.workbook(db, {"colunas": [antiga]})
        assert refused.value.code == "coluna_desconhecida"
        assert refused.value.message == f"Coluna desconhecida no Excel: {antiga}."


def test_excel_marked_ones_ignore_filters_and_the_account_number_comes_first(base):
    body = {
        "situacoes": [6],
        "marcados": [{"channel": "shopee", "store_id": SEM_EQUIPE, "number": "V2"}],
        "colunas": ["sku", "produtos"],
    }
    with base.connection() as db:
        content, count = store_sales_excel.workbook(db, body)
    assert count == 1
    assert sheet_of(content) == [
        ["Pedido marketplace", "Código", "Descrição"],
        ["V2", "2× b007.20", "2× Mala Escudo tamanho 20 - Preta"],
    ]


def test_excel_holds_the_fence_for_the_filtered_and_for_the_marked_ones(base):
    # 09/12/2026: the fence of who is not an administrator (store_sales_filtros.within). The marked
    # ones ignore the filters, never the fence.
    def numbers(body):
        with base.connection() as db:
            content, count = store_sales_excel.workbook(db, {"colunas": ["sku"], **body})
        rows = sheet_of(content)[1:]
        assert count == len(rows)
        return [r[0] for r in rows]

    assert numbers({"cerca": {"tags": ["pi"]}}) == ["261130KQCTTCRB"]
    marked = [{"channel": "shopee", "store_id": SEM_EQUIPE, "number": "V2"}]
    assert numbers({"marcados": marked, "cerca": {"tags": ["mala"]}}) == ["V2"]
    assert numbers({"marcados": marked, "cerca": {"tags": ["pi"]}}) == []
    assert numbers({"marcados": marked, "cerca": {"tags": ["mala"], "equipes": ["1"]}}) == []


def test_o_excel_da_lista_filtrada_segue_os_enviados(base):
    """11/12/2026, Data > "Dia do envio": a planilha da lista filtrada sai com os mesmos pedidos
    da tela (os números dos enviados no período); com pedidos marcados os filtros não contam."""

    def numbers(body):
        with base.connection() as db:
            content, count = store_sales_excel.workbook(db, {"colunas": ["data"], **body})
            na_lista = store_sales_filtros.filtered(db, body) if "marcados" not in body else None
        rows = sheet_of(content)[1:]
        assert count == len(rows)
        if na_lista is not None:  # a planilha e a lista saem do mesmo filtro
            assert [r[0] for r in rows] == [r["number"] for r in na_lista]
        return [r[0] for r in rows]

    assert numbers({"enviados": ["310854"]}) == ["2000016301250687"]
    assert numbers({"enviados": ["311299", "310854"], "situacoes": [6]}) == ["261130KQCTTCRB"]
    assert numbers({"enviados": []}) == []
    assert numbers({"enviados": ["V2", "261130KQCTTCRB"]}) == []
    # A cerca vem antes: enviado no período, mas de outra tag, não vai para a planilha.
    assert numbers({"enviados": ["311299", "310854"], "cerca": {"tags": ["pi"]}}) == [
        "261130KQCTTCRB"
    ]
    assert numbers({"enviados": ["310854"], "cerca": {"tags": ["pi"]}}) == []
    # Os marcados: os filtros não contam (como os outros), a cerca sim.
    marked = [{"channel": "shopee", "store_id": SEM_EQUIPE, "number": "V2"}]
    assert numbers({"marcados": marked, "enviados": ["310854"]}) == ["V2"]
    assert numbers({"marcados": marked, "enviados": [], "cerca": {"tags": ["pi"]}}) == []
    # O dia que a Data filtra nunca chega ao ERP, nem com marcados.
    for body in ({"data_por": "envio"}, {"data_por": "envio", "marcados": marked}):
        with base.connection() as db, pytest.raises(ERPError) as refused:
            store_sales_excel.workbook(db, {"colunas": ["data"], **body})
        assert refused.value.status == 422 and refused.value.code == "filtro_invalido"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"total": {"op": "maior", "valor": "1000.00"}}, ["AMANHA", "SEM"]),
        ({"previsao": {"grupos": ["hoje", "amanha"]}}, ["HOJE", "AMANHA"]),
        ({"previsao": {"de": "2026-12-17", "ate": "2026-12-31"}}, ["DEPOIS", "ATENDIDA"]),
        (
            {"total": {"op": "igual", "valor": "1000.00"}, "previsao": {"grupos": ["hoje"]}},
            ["HOJE"],
        ),
        ({"previsao": {"grupos": []}}, []),
    ],
)
def test_m908_o_excel_da_lista_filtrada_segue_o_total_e_a_previsao(prazos, body, expected):
    """M-908: a planilha sai com os mesmos pedidos da lista; com marcados, só eles."""
    with prazos.connection() as db:
        content, count = store_sales_excel.workbook(db, {**body, "colunas": []})
        na_lista = [r["number"] for r in store_sales_filtros.lista(db, body)["items"]]
        marcado = [{"channel": "shopee", "store_id": VORTAN, "number": "ONTEM"}]
        marcados, _ = store_sales_excel.workbook(db, {**body, "colunas": [], "marcados": marcado})
    assert [r[0] for r in sheet_of(content)[1:]] == expected == na_lista and count == len(expected)
    assert [r[0] for r in sheet_of(marcados)[1:]] == ["ONTEM"]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            {"sim_nao": {"reembolso": {"numeros": ["311299", "V2"], "quer": "sim"}}},
            ["V2", "261130KQCTTCRB"],
        ),
        (
            {"sim_nao": {"video_envio": {"numeros": ["311299", "V2"], "quer": "nao"}}},
            ["2000016301250687", "V3"],
        ),
        ({"sim_nao": {"devolucao": {"numeros": ["311299"], "quer": "nenhum"}}}, []),
        (
            {"status_plataforma": {"casos": {"Caso": ["311299"]}, "fora": ["Caso", "Cancelado"]}},
            ["V2", "2000016301250687"],
        ),
    ],
)
def test_m909_o_excel_da_lista_filtrada_segue_o_sim_nao_e_o_status(base, body, expected):
    """M-909: os mesmos pedidos da lista; com marcados, só eles (os filtros não contam)."""
    with base.connection() as db:
        content, count = store_sales_excel.workbook(db, {**body, "colunas": []})
        na_lista = [r["number"] for r in store_sales_filtros.lista(db, body)["items"]]
        marcado = [{"channel": "shopee", "store_id": SEM_EQUIPE, "number": "V3"}]
        marcados, _ = store_sales_excel.workbook(db, {**body, "colunas": [], "marcados": marcado})
    assert [r[0] for r in sheet_of(content)[1:]] == expected == na_lista and count == len(expected)
    assert [r[0] for r in sheet_of(marcados)[1:]] == ["V3"]


def test_excel_qtd_is_a_number_for_one_item_and_a_line_per_item_for_several(base):
    """08/12/2026 (Marco, beside the QTD of Controle de Estoque): the Qtd column of the Layout, and
    the rows in its order (the sale with more units first)."""
    body = {"situacoes": [6, 9, "sem"], "colunas": ["qtd", "sku"], "ordem": "qtd_desc"}
    with base.connection() as db:
        content, count = store_sales_excel.workbook(db, body)
    assert count == 4
    assert sheet_of(content) == [
        ["Pedido marketplace", "Quantidade", "Código"],
        ["V2", 2, "2× b007.20"],
        ["2000016301250687", "1\n1", "b115.16.20.24\nb112.16.20.24"],
        ["261130KQCTTCRB", 1, "dg090.pi+a001.pi"],
        ["V3", 1, "café-especial"],
    ]


def test_lista_e_excel_leem_estoque_atual_por_item_da_tabela_nova(base):
    query = {"situacoes": [6, 9, "sem"], "colunas": ["produtos", "categoria_venda"]}
    query["por_sku"] = {"categoria_venda": {"B007.20": "Viagem"}}
    with base.connection() as db:
        db.execute("INSERT INTO balances VALUES ('b007.20','geral','4.5','2')")
        db.execute("INSERT INTO balances VALUES ('dg090.pi','geral','11','3')")
        db.execute("INSERT INTO balances VALUES ('a001.pi','geral','6','3')")
        tela = store_sales_filtros.lista(db, query)
        itens = {p["number"]: p["itens"] for p in tela["items"]}
        assert [(i["quantidade"], i["estoque"]) for i in itens["V2"]] == [("2", "2.5")]
        assert [i["estoque"] for i in itens["261130KQCTTCRB"]] == ["3"]
        assert [i["estoque"] for i in itens["2000016301250687"]] == [None, "0"]
        db.execute("UPDATE balances SET physical='2' WHERE sku='b007.20'")
        db.execute("UPDATE products SET name='Nome atual' WHERE sku='b007.20'")
        atualizada = store_sales_filtros.lista(db, query)
        [v2] = [p["itens"][0] for p in atualizada["items"] if p["number"] == "V2"]
        assert (v2["nome"], v2["estoque"]) == ("Nome atual", "0")
        planilha = {r[0]: r[1:] for r in sheet_of(store_sales_excel.workbook(db, query)[0])}
        assert planilha["V2"] == ["2× Nome atual", "Viagem"]
        assert planilha["261130KQCTTCRB"][1:] == ["—"]
        assert planilha["2000016301250687"][1:] == ["—\n—"]


def test_pedido_gravado_rele_linhas_do_controle_na_lista_resumo_e_excel(base):
    venda = {
        "store_number": "V2",
        "number": "123456",
        "situation": "6",
        "items": [{"sku": "b007.20", "quantity": "2"}],
    }
    bling_mirror.apply_orders(base, [venda])
    with base.connection() as db:
        lista = store_sales_filtros.lista(db, {"q": "V2"})["items"]
        assert lista[0]["itens"][0]["nome"] == "Mala Escudo tamanho 20 - Preta"
        antes = store_sales_resumo.resumo(db, "shopee", SEM_EQUIPE, "V2")["totais"]
        db.execute("UPDATE products SET name='Cadastro renomeado' WHERE sku='b007.20'")
        db.execute("INSERT INTO balances VALUES ('b007.20','geral','10','3')")
    venda["display_items"] = [
        {"sku": "b007.20", "quantity": "1", "name": "Mala da venda — primeira", "price": "10"},
        {"sku": "b007.20", "quantity": "1", "name": "Mala da venda — segunda", "price": "11"},
        {"sku": "brinde.teste", "quantity": "1", "name": "Brinde do pedido", "price": "0"},
        {"sku": "troca.teste", "quantity": "1", "name": "Substituição registrada", "price": "2.70"},
        {"sku": "sem.preco", "quantity": "1", "name": "Item sem preço"},
    ]
    bling_mirror.apply_orders(base, [venda])
    with base.connection() as db:
        assert bling_mirror.items(db, "V2") == venda["items"]
        esperados = [i["name"] for i in venda["display_items"]]
        linhas = store_sales_filtros.lista(db, {"q": "V2"})["items"][0]["itens"]
        assert [i["nome"] for i in linhas] == esperados
        assert [i["estoque"] for i in linhas] == ["7", "7", None, None, None]
        assert [i["quantidade"] for i in linhas] == ["1"] * 5
        planilha, n = store_sales_excel.workbook(db, {"q": "V2", "colunas": ["produtos", "sku"]})
        assert n == 1
        # M-743: a coluna Descrição traz a Descrição do cadastro (b007.20 renomeado); sem cadastro, o nome do pedido.
        descricoes = ["Cadastro renomeado", "Cadastro renomeado", *esperados[2:]]
        assert sheet_of(planilha)[1][1:] == [
            "\n".join(descricoes),
            "\n".join(i["sku"] for i in venda["display_items"]),
        ]
        resumo = store_sales_resumo.resumo(db, "shopee", SEM_EQUIPE, "V2")
        assert [p["nome"] for p in resumo["produtos"]] == esperados
        assert [p["valor_total"] for p in resumo["produtos"]] == [
            "100.00",
            "100.00",
            "0.00",
            "2.70",
            None,
        ]
        assert resumo["totais"] == antes


def test_excel_rows_come_in_the_order_of_the_screen(base):
    """08/12/2026: the header clicked on the screen (`ordem`) orders the spreadsheet too, the
    marked ones included."""
    body = {"situacoes": [6, 9, "sem"], "colunas": ["data"], "ordem": "data_asc"}
    with base.connection() as db:
        content, count = store_sales_excel.workbook(db, body)
    assert count == 4
    assert [r[0] for r in sheet_of(content)[1:]] == [
        "V3",
        "2000016301250687",
        "261130KQCTTCRB",
        "V2",
    ]
    body["marcados"] = [
        {"channel": "shopee", "store_id": SEM_EQUIPE, "number": "V2"},
        {"channel": "shopee", "store_id": SEM_EQUIPE, "number": "V3"},
    ]
    with base.connection() as db:
        content, _ = store_sales_excel.workbook(db, body)
    assert [r[0] for r in sheet_of(content)[1:]] == ["V3", "V2"]
    with base.connection() as db, pytest.raises(ERPError) as refused:
        store_sales_excel.workbook(db, {"colunas": ["data"], "ordem": "cliente"})
    assert refused.value.status == 422


def test_excel_without_marked_has_no_limit_of_200(erp, volume):
    volume(sales=450, seed=3)
    with erp.connection() as db:
        content, count = store_sales_excel.workbook(db, {"colunas": ["total"]})
        listed = store_sales_filtros.lista(db, {})["total"]
    # 450 read from the accounts, 300 from the copy and 40 of Fioree (20 read twice show once).
    assert count == listed == 450 + 300 + 40 and len(sheet_of(content)) == count + 1


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"colunas": ["numero", "loja"]}, "coluna_desconhecida"),
        ({"colunas": "numero"}, "colunas_invalidas"),
        ({"marcados": [{"channel": "ml"}]}, "marcados_invalidos"),
        ({"por_sku": {"centro_custo": ["x"]}}, "excel_invalido"),
        ({"reembolsos": {"310854": "70,00"}}, "excel_invalido"),
        ({"reembolsos": {"310854": True}}, "excel_invalido"),
        ({"reembolsos": ["310854"]}, "excel_invalido"),
        ({"situacoes": ["x"]}, "filtro_invalido"),
    ],
)
def test_excel_refusals(base, body, code):
    with base.connection() as db, pytest.raises(ERPError) as refused:
        store_sales_excel.workbook(db, body)
    assert refused.value.code == code and refused.value.status == 422


def test_excel_texts_never_become_formulas(base):
    """A text from the store that starts like a formula stays text, as it came: a buyer named
    "=HYPERLINK(…)" must not turn into a clickable formula in the team's sheet (the guard of the
    ERP's other sheets, for =, +, - and @). The total stays a number."""
    import zipfile

    from openpyxl import load_workbook
    from test_store_sales_lista import VORTAN, buyer

    link = '=HYPERLINK("https://exemplo.invalid","Ver pedido")'
    buyer(base, "shopee", VORTAN, "261130KQCTTCRB", link, "01310100")
    buyer(base, "shopee", SEM_EQUIPE, "V2", "@cliente +55 -1", "01310100")
    body = {"q": "", "situacoes": None, "colunas": ["cliente", "total"]}
    with base.connection() as db:
        content, _ = store_sales_excel.workbook(db, body)
    xml = zipfile.ZipFile(io.BytesIO(content)).read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in xml and "HYPERLINK" in xml
    rows = {r[1].value: r for r in load_workbook(io.BytesIO(content)).active.iter_rows(min_row=2)}
    for name in (link, "@cliente +55 -1"):
        cell = rows[name][1]
        assert (cell.data_type, cell.value, cell.quotePrefix) == ("s", name, True)
    assert rows[link][2].value == 3095.0 and rows[link][2].data_type == "n"
    assert rows[link][0].quotePrefix is False  # the other texts as always


def test_excel_writes_nothing(base):
    with base.connection() as db:
        before = db.total_changes
        store_sales_excel.workbook(db, {"colunas": list(store_sales_excel.COLUMNS)})
        assert db.total_changes == before


def test_route_of_the_excel_answers_while_in_consulta(tmp_path, monkeypatch):
    with app_with_one_sale(tmp_path, monkeypatch) as c:
        one_sale_in(c)
        sheet = c.post("/api/erp-local/store-sales/excel", json={"colunas": ["sku"]}, headers=LOCAL)
        assert sheet.status_code == 200, sheet.text
        assert sheet.headers["content-type"] == store_sales_excel.MEDIA
        assert 'filename="pedidos.xlsx"' in sheet.headers["content-disposition"]  # M-693
        head, first = sheet_of(sheet.content)[:2]
        # The order's number at the account names the row; the system's own number is not there.
        assert head == ["Pedido marketplace", "Código"]
        assert first[0] not in ("", "—") and first[1] == "dg090.pi+a001.pi"
        refused = c.post(
            "/api/erp-local/store-sales/excel", json={"colunas": ["loja"]}, headers=LOCAL
        )
        assert refused.status_code == 422 and refused.json()["code"] == "coluna_desconhecida"
    assert "/api/erp-local/store-sales/excel" in consulta.READ_POSTS
