"""M-743 (10/12/2026): a coluna Descrição de Pedidos › Pedidos. A tela mostra a Descrição do cadastro
(pedidos2-descricao-m743.cjs); aqui, o servidor: a busca acha o pedido também pela Descrição do produto
no cadastro (e continua achando pelo título do anúncio e pelo código), e o Excel chama a coluna de
"Descrição". Os dados do pedido não mudam (o item segue com o título do anúncio)."""

from decimal import Decimal

from app.erp_local import store_sales_excel, store_sales_filtros
from app.erp_local.store_sales_filtros import fold


def _src():
    return {
        "items": {},
        "products": {
            "dg010.ci": ("Uranyx WP60 5G 24.256", "simple", []),
            "a001.ci": ("Uranyx Fone com fio", "simple", []),
            "dg086.ci+a001.ci": (
                "Uranyx F112 Pro 5G 24.256 + Fone",
                "kit",
                [{"sku": "dg086.ci", "quantity": "1"}, {"sku": "a001.ci", "quantity": "1"}],
            ),
        },
        "categories": {},
        "tags_envio": (".ci",),
    }


def _texto(facets):
    return " ".join(facets[3])


def test_m743_a_busca_acha_pela_descricao_do_cadastro_e_segue_pelo_titulo():
    src = _src()
    # O item sem o armazém no código, com o registro escolhido (dg010.ci): a Descrição dele entra na busca.
    item, facets = store_sales_filtros._item(
        src, "dg010", "Oukitel Wp60 Celular Robusto", Decimal(1), ("dg010.ci", ".ci")
    )
    texto = _texto(facets)
    assert fold("WP60 5G") in texto and fold("Uranyx WP60 5G 24.256") in texto
    assert fold("Oukitel") in texto and "dg010" in texto
    assert item["nome"] == "Oukitel Wp60 Celular Robusto", "o pedido continua com o título do anúncio"
    # O código igual ao do cadastro (kit): a Descrição do kit; as peças como antes.
    _, kit = store_sales_filtros._item(src, "dg086.ci+a001.ci", "Kit F112 + Fone", Decimal(1))
    assert fold("F112 Pro 5G 24.256 + Fone") in _texto(kit) and fold("Kit F112 + Fone") in _texto(kit)
    # Sem produto no cadastro: só o título e o código, nada a mais.
    _, sem = store_sales_filtros._item(src, "zz123", "Produto sem cadastro", Decimal(1))
    assert sem[3] == [fold("zz123"), fold("Produto sem cadastro")]


def test_m743_sem_o_registro_acha_pelo_numero_so_pelas_tags_de_cadastros():
    src = _src()
    src["products"]["z2827"] = ("Mala nova Z2827", "simple", [])
    # Sem a reserva (sem saida): dg010 acha dg010.ci pelo número; o item traz a descrição e a busca a acha.
    item, facets = store_sales_filtros._item(src, "dg010", "Oukitel Wp60", Decimal(1))
    assert item["descricao"] == "Uranyx WP60 5G 24.256" and fold("WP60 5G") in _texto(facets)
    # O kit pelo kit, sem o armazém em nenhuma peça.
    kit, _ = store_sales_filtros._item(src, "dg086+a001", "Kit F112 + Fone", Decimal(1))
    assert kit["descricao"] == "Uranyx F112 Pro 5G 24.256 + Fone"
    # .us não é armazém de Cadastros: o usado não pega a Descrição do novo (fica o título na tela).
    for sku in ("dg010.us", "z2827.us"):
        usado, _ = store_sales_filtros._item(src, sku, "Usado de vitrine", Decimal(1))
        assert usado["descricao"] == "", sku
    # Sem a lista de Cadastros lida, só o código exato.
    sem_lista = {**_src(), "tags_envio": ()}
    item, _ = store_sales_filtros._item(sem_lista, "dg010", "Oukitel Wp60", Decimal(1))
    assert item["descricao"] == ""
    # A lista projeta a descrição do item (com_estoque não troca uma descrição achada).
    projetado = store_sales_filtros.com_estoque({**item, "descricao": "X"}, {})
    assert projetado["descricao"] == "X"


def test_m743_o_excel_chama_a_coluna_de_descricao_com_a_chave_de_sempre():
    assert store_sales_excel.COLUMNS["produtos"][0] == "Descrição"
