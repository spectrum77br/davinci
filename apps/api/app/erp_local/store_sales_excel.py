"""Pedidos 2 › Excel (M-175 item 5): the sales of the list as a spreadsheet, as shown on screen.

The marked sales, or, without any marked, every sale that passes the list's filters (no limit of
200 as the old CSV). The columns are the ones ticked in Layout, in the screen's order and with its
names; "Número" always comes first. One row per sale, its items one per line inside the cell.

Centro de custo, Produtos condições and Chamado live in DaVinci: the browser already has them (it
read them for the list) and sends them along (`por_sku`, `chamados`); the ERP does not read DaVinci
here. Only reads: nothing changes.

M-696 (10/12/2026): and Reembolso, right after Total: the repair value typed in the Manutenção entry of
the order in DaVinci's Devolução (`devolutions.custo_manutencao`). The browser reads every order that
has one (POST /api/pedidos-venda/reembolso with `numeros: null`, a few dozen) and sends them in
`reembolsos` ({system or marketplace number: value}). A number in the cell, like Total; an order
without a value gets an EMPTY cell, not "—" (the owner's rule for this column). It enters no other sum.
M-693 (10/12/2026): the screen is "Pedidos" now ("Pedidos de venda" left every place): the sheet
and the file too.
M-785 (11/12/2026): "Plataforma" is a column of its own, with the platform's name written (Shopee,
Mercado Livre…), and "Conta" carries only the account's name, as on screen (before: "Shopee · conta"
in one cell). M-786 took "Número" and "Rastreamento" off the screen, so it no longer asks for them;
the keys stay here for a tab opened before the change.
M-970 (16/12/2026): "Conta" is the name of Cadastros › Contas (the sale's `conta`), as on screen.
"""

import io
from decimal import Decimal, InvalidOperation

from app.erp_local import stock_consult, store_sales_filtros
from app.erp_local.core import ERPError

COLUMNS = {
    "numero": ("Número", 12),
    "data": ("Data", 12),
    "cliente": ("Cliente", 32),
    "total": ("Total (R$)", 13),
    "reembolso": ("Reembolso", 13),
    "situacao": ("Situação", 18),
    "previsao_entrega": ("Previsão de entrega", 18),
    "plataforma": ("Plataforma", 16),
    "conta": ("Conta", 26),
    "pedido_marketplace": ("Pedido marketplace", 24),
    "produtos": ("Descrição", 48),  # M-743: a Descrição do cadastro (chave igual)
    "sku": ("Código", 26),
    "qtd": ("Quantidade", 12),
    "estoque": ("Estoque", 12),
    "categoria_venda": ("Categoria de venda", 20),
    "produtos_categoria": ("Produtos categoria", 20),
    "produtos_condicoes": ("Produtos condições", 20),
    "centro_custo": ("Centro de custo", 20),
    "tag_envio": ("Tag de envio", 14),
    "cep": ("CEP", 12),
    "etiqueta": ("Etiqueta", 13),
    "rastreamento": ("Rastreamento", 22),
    "chamado": ("Chamado", 12),
}
EMPTY = "—"
# A text that starts like a formula stays text, as it came (a buyer named "=HYPERLINK(…)" comes
# from the store): the guard of the ERP's other sheets (=, +, - and @), here without the "'" in
# the text — the cell is written as text and Excel shows it as is (as DaVinci's conciliação).
FORMULA_START = ("=", "+", "-", "@")
MAX_MARKED = 20000
MAX_SKUS = 100000
MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FILENAME = "pedidos.xlsx"


def _fail(code, message):
    return ERPError(code, message, 422)


def columns(value):
    """The ticked columns in the screen's order. The order's number at the account always comes
    first, even if the screen left it out: since 30/11/2026 it is what names the order; the
    system's own number goes only when ticked."""
    if value is None:
        chosen = list(COLUMNS)
    else:
        if not isinstance(value, list) or len(value) > 50:
            raise _fail("colunas_invalidas", "Colunas do Excel inválidas.")
        chosen = []
        for key in value:
            if not isinstance(key, str) or key not in COLUMNS:
                raise _fail("coluna_desconhecida", f"Coluna desconhecida no Excel: {key}.")
            if key not in chosen:
                chosen.append(key)
    if "pedido_marketplace" in chosen:
        chosen.remove("pedido_marketplace")
    return ["pedido_marketplace", *chosen]


def _marked(value):
    if value is None or value == []:
        return None
    if not isinstance(value, list) or len(value) > MAX_MARKED:
        raise _fail("marcados_invalidos", "Vendas marcadas inválidas.")
    picked = set()
    for item in value:
        if not isinstance(item, dict):
            raise _fail("marcados_invalidos", "Vendas marcadas inválidas.")
        fields = tuple(str(item.get(k) or "").strip() for k in ("channel", "store_id", "number"))
        if not all(fields) or any(len(f) > 120 for f in fields):
            raise _fail("marcados_invalidos", "Vendas marcadas inválidas.")
        picked.add(fields)
    return picked


def _texts(value, name, limit):
    """A map of texts sent by the browser ({SKU or number: text})."""
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > limit:
        raise _fail("excel_invalido", f"Dados do Excel inválidos: {name}.")
    out = {}
    for key, text in value.items():
        if not isinstance(text, str) or len(str(key)) > 120 or len(text) > 200:
            raise _fail("excel_invalido", f"Dados do Excel inválidos: {name}.")
        out[store_sales_filtros.fold(str(key).strip())] = text.strip()
    return out


def _values(value, name, limit):
    """A map of numbers sent by the browser ({number of the order: value}), as `_texts`."""
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > limit:
        raise _fail("excel_invalido", f"Dados do Excel inválidos: {name}.")
    out = {}
    for key, number in value.items():
        if (
            isinstance(number, bool)
            or not isinstance(number, (int, float))
            or number != number  # NaN
            or abs(number) > 1e12
            or len(str(key)) > 120
        ):
            raise _fail("excel_invalido", f"Dados do Excel inválidos: {name}.")
        out[store_sales_filtros.fold(str(key).strip())] = float(number)
    return out


def _times(quantity):
    try:
        many = Decimal(str(quantity).replace(",", ".")) > 1
    except InvalidOperation:
        many = False
    return f"{quantity}× " if many else ""


def _quantity(items):
    """Quantidade: a number in the cell for the sale of one item, so the column sums; with several
    items, one quantity per line beside its product, as the other columns of items."""
    if len(items) == 1:
        try:
            number = Decimal(str(items[0]["quantidade"]).replace(",", "."))
        except InvalidOperation:
            return EMPTY
        return int(number) if number == number.to_integral_value() else float(number)
    return _lines([i["quantidade"] for i in items])


def _stock_cell(items):
    if len(items) == 1 and items[0]["estoque"] is not None:
        return Decimal(items[0]["estoque"])
    return _lines(
        [i["estoque"].replace(".", ",") if i["estoque"] is not None else EMPTY for i in items]
    )


def _lines(values):
    shown = [v or EMPTY for v in values]
    return "\n".join(shown) if shown else EMPTY


def _cells(row, keys, situations, por_sku, chamados, catalogo, reembolsos):
    items = row["itens"]
    cost, terms, sale_categories = por_sku
    if catalogo is not None:
        items = [store_sales_filtros.com_estoque(i, catalogo) for i in items]

    def per_item(text_of):
        return _lines([text_of(i) for i in items])

    def descricao(i):
        # M-743: a Descrição do produto no cadastro (o registro do item); sem ele, o título do anúncio.
        if i.get("descricao"):
            return i["descricao"]
        p = catalogo.get(stock_consult.registro_do_item(i)) if catalogo is not None else None
        return (p or {}).get("nome") or i["nome"] or i["sku"]

    situation = row["bling_situation"]
    day = row["_day"]
    values = {
        "numero": lambda: row["bling_number"] or EMPTY,
        "data": lambda: "/".join(reversed(day.split("-"))) if day else EMPTY,
        "cliente": lambda: row["buyer"] or EMPTY,
        "total": lambda: float(row["total"]) if row["total"] not in (None, "") else EMPTY,
        # M-696: by the system's number first, then the marketplace's (as Chamado); none = empty cell.
        "reembolso": lambda: reembolsos.get(
            store_sales_filtros.fold(row["bling_number"]),
            reembolsos.get(store_sales_filtros.fold(row["number"])),
        ),
        "situacao": lambda: (
            EMPTY
            if situation is None
            else situations.get(str(situation)) or f"Situação {situation}"
        ),
        "previsao_entrega": lambda: row.get("previsao_entrega") or EMPTY,
        "plataforma": lambda: row["plataforma"] or EMPTY,
        "conta": lambda: row["conta"] or EMPTY,
        "pedido_marketplace": lambda: row["number"] or EMPTY,
        "produtos": lambda: per_item(lambda i: _times(i["quantidade"]) + descricao(i)),
        "sku": lambda: per_item(lambda i: _times(i["quantidade"]) + i["sku"] if i["sku"] else ""),
        "qtd": lambda: _quantity(items),
        "estoque": lambda: _stock_cell(items),
        "categoria_venda": lambda: per_item(
            lambda i: sale_categories.get(store_sales_filtros.fold(i["sku"]), "")
        ),
        "produtos_categoria": lambda: per_item(lambda i: i["categoria"]),
        "produtos_condicoes": lambda: per_item(
            lambda i: terms.get(store_sales_filtros.fold(i["sku"]), "")
        ),
        "centro_custo": lambda: per_item(
            lambda i: cost.get(store_sales_filtros.fold(i["sku"]), "")
        ),
        "tag_envio": lambda: per_item(lambda i: i["tag"]),
        "cep": lambda: row["cep"] or EMPTY,
        "etiqueta": lambda: store_sales_filtros.LABELS.get(row["etiqueta"], EMPTY),
        "rastreamento": lambda: row["rastreio"] or EMPTY,
        "chamado": lambda: (
            chamados.get(row["bling_number"])
            or chamados.get(store_sales_filtros.fold(row["number"]))
            or EMPTY
        ),
    }
    return [values[k]() for k in keys]


def workbook(db, body):
    """The .xlsx of the marked or filtered sales (bytes)."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    if body is None:
        body = {}
    if not isinstance(body, dict):
        raise _fail("excel_invalido", "Dados do Excel inválidos.")
    keys = columns(body.get("colunas"))
    picked = _marked(body.get("marcados"))
    por_sku = body.get("por_sku") or {}
    if not isinstance(por_sku, dict):
        raise _fail("excel_invalido", "Dados do Excel inválidos: por_sku.")
    maps = (
        _texts(por_sku.get("centro_custo"), "centro de custo", MAX_SKUS),
        _texts(por_sku.get("condicoes"), "condições", MAX_SKUS),
        _texts(por_sku.get("categoria_venda"), "categoria de venda", MAX_SKUS),
    )
    chamados = _texts(body.get("chamados"), "chamados", MAX_MARKED * 2)
    reembolsos = _values(body.get("reembolsos"), "reembolso", MAX_MARKED * 2)
    wanted = store_sales_filtros.filters(body)
    built = store_sales_filtros.rows(db)
    wanted = store_sales_filtros.contas_inteiras(wanted, built)
    visible = store_sales_filtros.scoped_rows(built["rows"], wanted["cerca"])
    if picked is None:
        chosen = [r for r in visible if store_sales_filtros.passes(r, wanted)]
    else:  # the marked ones only, the filters do not count (approved by the owner)
        chosen = [
            r
            for r in visible
            if (r["channel"], r["store_id"], r["number"] or r["bling_number"]) in picked
        ]
    # 08/12/2026: the rows come in the order of the screen (the header clicked there).
    chosen = store_sales_filtros.ordered(chosen, wanted["ordem"])
    catalogo = (
        stock_consult.dos_pedidos(db, chosen)
        if {"produtos", "estoque"}.intersection(keys)
        else None
    )
    situations = built["situations"]
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Pedidos")
    for index, key in enumerate(keys, 1):
        sheet.column_dimensions[get_column_letter(index)].width = COLUMNS[key][1]
    sheet.freeze_panes = "B2"
    bold, wrap = Font(bold=True), Alignment(wrap_text=True, vertical="top")
    header = []
    for key in keys:
        cell = WriteOnlyCell(sheet, value=COLUMNS[key][0])
        cell.font = bold
        header.append(cell)
    sheet.append(header)
    money_at = {keys.index(k) for k in ("total", "reembolso") if k in keys}
    for row in chosen:
        values = _cells(row, keys, situations, maps, chamados, catalogo, reembolsos)
        cells = []
        for index, value in enumerate(values):
            cell = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str) and value.lstrip().startswith(FORMULA_START):
                cell.data_type = "s"  # openpyxl takes every text starting with "=" as a formula
                cell.quotePrefix = True
            if index in money_at and isinstance(value, float):
                cell.number_format = "#,##0.00"
            elif isinstance(value, str) and "\n" in value:
                cell.alignment = wrap
            cells.append(cell)
        sheet.append(cells)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue(), len(chosen)
