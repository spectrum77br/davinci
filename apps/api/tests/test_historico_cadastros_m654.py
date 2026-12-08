"""M-654 (08/12/2026): seis sub-abas de Cadastros no padrão "tabela + o que é".
Nomes atuais e históricos.

Só o nome muda: as rotas (/cadastros/categoria-venda, /cadastros/produtos-…), as tabelas e o banco
ficam. Os registros antigos seguem gravados com o nome de antes e o filtro por tela acha os dois
(TELAS_RENOMEADAS, como na M-517 e na M-527).
"""

from app.historico import nomes

# (caminho, nome de antes, nome de hoje)
RENOMEADAS = [
    ("/cadastros/categoria-venda", "Cadastros › Categoria de venda", "Cadastros › Venda categoria"),
    (
        "/cadastros/produtos-categoria",
        "Cadastros › Produtos categoria",
        "Cadastros › Estoque categoria",
    ),
    (
        "/cadastros/produtos-condicoes",
        "Cadastros › Produtos condições",
        "Cadastros › Estoque condições",
    ),
    ("/cadastros/produtos-cor", "Cadastros › Produtos cor", "Cadastros › Estoque cor"),
    (
        "/cadastros/produtos-composicao",
        "Cadastros › Produtos composição",
        "Cadastros › Estoque composição",
    ),
    ("/cadastros/produtos-modelo", "Cadastros › Produtos modelo", "Cadastros › Estoque modelo"),
]


def test_m654_pagina_grava_o_nome_novo():
    for caminho, _antes, hoje in RENOMEADAS:
        assert nomes.tela_da_pagina(caminho) == hoje, caminho
    # Centro de custo (a nova aba de entrada) não muda de nome.
    assert nomes.tela_da_pagina("/cadastros/centro-custo") == "Cadastros › Centro de custo"


def test_m654_registros_antigos_aparecem_pelo_nome_novo():
    for _caminho, antes, hoje in RENOMEADAS:
        assert nomes.tela_de_hoje(antes) == hoje
        assert nomes.telas_do_filtro(hoje) == [hoje, antes]
        assert nomes.telas_do_filtro(antes) == [hoje, antes]
    # As de antes continuam valendo.
    assert nomes.telas_do_filtro("Compras") == ["Compras", "Importação"]
    assert nomes.telas_do_filtro("Cadastros › Threema") == [
        "Cadastros › Threema",
        "Cadastros › Envios Threema",
    ]


def test_m654_nenhuma_pagina_de_hoje_tem_o_nome_velho():
    velhos = {antes for _caminho, antes, _hoje in RENOMEADAS}
    assert not velhos & set(nomes.PAGINAS.values())
    assert not velhos & set(nomes.API.values())
