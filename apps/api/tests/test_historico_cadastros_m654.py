"""M-654 (08/12/2026): seis sub-abas de Cadastros no padrão "tabela + o que é".
Nomes atuais e históricos.

Só o nome muda: as rotas (/cadastros/categoria-venda, /cadastros/produtos-…), as tabelas e o banco
ficam. Os registros antigos seguem gravados com o nome de antes e o filtro por tela acha os dois
(TELAS_RENOMEADAS, como na M-517 e na M-527).
M-692 (10/12/2026): os nomes da M-654 também mudaram (as sub-abas viraram grupos: "Cadastros ›
Estoque categoria" → "Cadastros › Estoque › Categoria"). Os registros da M-654 e os de antes dela
chegam ao nome de hoje pela cadeia (test_historico_cadastros_m692.py).
"""

from app.historico import nomes

# (caminho, nome de antes, nome da M-654)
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


# M-692: o nome de hoje de cada nome da M-654 (grupo › aba).
HOJE_M692 = {
    "Cadastros › Venda categoria": "Cadastros › Venda › Categoria",
    "Cadastros › Estoque categoria": "Cadastros › Estoque › Categoria",
    "Cadastros › Estoque condições": "Cadastros › Estoque › Condições",
    "Cadastros › Estoque cor": "Cadastros › Estoque › Cor",
    "Cadastros › Estoque composição": "Cadastros › Estoque › Composição",
    "Cadastros › Estoque modelo": "Cadastros › Estoque › Modelo",
}


def test_m654_pagina_grava_o_nome_novo():
    # Desde a M-692, o nome de hoje é o do grupo › aba.
    for caminho, _antes, m654 in RENOMEADAS:
        assert nomes.tela_da_pagina(caminho) == HOJE_M692[m654], caminho
    # Centro de custo (a nova aba de entrada): com o grupo dela (M-966).
    assert nomes.tela_da_pagina("/cadastros/centro-custo") == (
        "Cadastros › Conciliação › Centro de custo"
    )


def test_m654_registros_antigos_aparecem_pelo_nome_novo():
    for _caminho, antes, m654 in RENOMEADAS:
        # A M-654 continua no registro: o nome de antes virou o dela.
        assert nomes.TELAS_RENOMEADAS[antes] == m654
        hoje = HOJE_M692[m654]
        assert nomes.tela_de_hoje(antes) == hoje
        assert nomes.tela_de_hoje(m654) == hoje
        for qualquer in (hoje, m654, antes):
            assert nomes.telas_do_filtro(qualquer) == [hoje, antes, m654]
    # As de antes continuam valendo.
    assert nomes.telas_do_filtro("Compras") == ["Compras", "Importação"]
    assert nomes.telas_do_filtro("Cadastros › Threema") == [
        "Cadastros › Threema",
        "Cadastros › Envios Threema",
    ]


def test_m654_nenhuma_pagina_de_hoje_tem_o_nome_velho():
    velhos = {nome for _caminho, antes, m654 in RENOMEADAS for nome in (antes, m654)}
    assert not velhos & set(nomes.PAGINAS.values())
    assert not velhos & set(nomes.API.values())
