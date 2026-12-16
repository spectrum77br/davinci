"""M-692 (10/12/2026): Cadastros › Cadastros — as 15 sub-abas viraram 6 grupos (Conciliação, Contas,
Estoque, Marketing, Pedidos, Venda) com a terceira fileira, e Pedidos ganhou a aba Situação (só de
ver). Nomes no Histórico.

Só o nome muda: os caminhos, as tabelas e o banco ficam. Onde o nome mostrado da aba mudou
("Contas celular" → Contas › Celular), o Histórico grava "Cadastros › Contas › Celular" e o nome de
antes fica em TELAS_RENOMEADAS: o filtro por tela acha os dois (e os da M-654, pela cadeia). Centro
de custo, Marcas, Origem fiscal, Redes sociais e Tag de envio não mudaram de nome. A aba nova:
"Cadastros › Pedidos › Situação".
"""

from app.historico import nomes

# (caminho, nome até a M-692, nome de hoje)
RENOMEADAS = [
    ("/cadastros/lojas-celular", "Cadastros › Contas celular", "Cadastros › Contas › Celular"),
    ("/cadastros/lojas-email", "Cadastros › Contas e-mail", "Cadastros › Contas › E-mail"),
    ("/cadastros/lojas-servidor", "Cadastros › Contas servidor", "Cadastros › Contas › Servidor"),
    (
        "/cadastros/produtos-categoria",
        "Cadastros › Estoque categoria",
        "Cadastros › Estoque › Categoria",
    ),
    (
        "/cadastros/produtos-composicao",
        "Cadastros › Estoque composição",
        "Cadastros › Estoque › Composição",
    ),
    (
        "/cadastros/produtos-condicoes",
        "Cadastros › Estoque condições",
        "Cadastros › Estoque › Condições",
    ),
    ("/cadastros/produtos-cor", "Cadastros › Estoque cor", "Cadastros › Estoque › Cor"),
    ("/cadastros/produtos-modelo", "Cadastros › Estoque modelo", "Cadastros › Estoque › Modelo"),
    (
        "/cadastros/pedidos-transicoes",
        "Cadastros › Pedidos transições",
        "Cadastros › Pedidos › Transições",
    ),
    ("/cadastros/categoria-venda", "Cadastros › Venda categoria", "Cadastros › Venda › Categoria"),
    # M-857 (13/12/2026): Marcas virou Marketing › Marcas x sites.
    ("/cadastros/marcas", "Cadastros › Marcas", "Cadastros › Marketing › Marcas x sites"),
]

# As que se chamam igual dentro do grupo: desde a M-966 (16/12/2026) com o caminho inteiro. Redes
# sociais saiu daqui na M-719 (virou "Marcas x redes sociais": tests/test_historico_redes_m719.py).
IGUAIS = {
    "/cadastros/centro-custo": "Cadastros › Conciliação › Centro de custo",
    "/cadastros/origem-fiscal": "Cadastros › Estoque › Origem fiscal",
    "/cadastros/tag-envio": "Cadastros › Estoque › Tag de envio",
}


def test_m692_pagina_grava_o_nome_do_grupo_e_da_aba():
    for caminho, _antes, hoje in RENOMEADAS:
        assert nomes.tela_da_pagina(caminho) == hoje, caminho
    for caminho, nome in IGUAIS.items():
        assert nomes.tela_da_pagina(caminho) == nome, caminho
    # A aba nova (só de ver) e a API das Transições (o plano B sem Referer).
    assert nomes.tela_da_pagina("/cadastros/pedidos-situacao") == "Cadastros › Pedidos › Situação"
    assert nomes.tela_da_api("/api/pedido-transicoes/situacoes") == (
        "Cadastros › Pedidos › Transições"
    )
    # /cadastros puro é o menu.
    assert nomes.tela_da_pagina("/cadastros") == "Cadastros"
    # M-857: o endereço antigo de Marcas segue a aba (Marcas x sites).
    assert nomes.tela_da_pagina("/marcas") == "Cadastros › Marketing › Marcas x sites"


def test_m692_registros_antigos_aparecem_pelo_nome_novo():
    for _caminho, antes, hoje in RENOMEADAS:
        assert nomes.TELAS_RENOMEADAS[antes] == hoje
        assert nomes.tela_de_hoje(antes) == hoje
        assert nomes.tela_de_hoje(hoje) == hoje
        filtro = nomes.telas_do_filtro(hoje)
        assert filtro[0] == hoje and antes in filtro
        assert nomes.telas_do_filtro(antes) == filtro
    # Com a M-654 no meio, os três nomes: o de hoje, o de antes da M-654 e o da M-654.
    assert nomes.telas_do_filtro("Cadastros › Estoque › Cor") == [
        "Cadastros › Estoque › Cor",
        "Cadastros › Produtos cor",
        "Cadastros › Estoque cor",
    ]
    assert nomes.telas_do_filtro("Cadastros › Categoria de venda") == [
        "Cadastros › Venda › Categoria",
        "Cadastros › Categoria de venda",
        "Cadastros › Venda categoria",
    ]
    # Só um nome antigo: [hoje, antes].
    assert nomes.telas_do_filtro("Cadastros › Contas celular") == [
        "Cadastros › Contas › Celular",
        "Cadastros › Contas celular",
    ]
    # As de antes continuam valendo; quem nunca mudou, só ele; e a M-966 pôs o grupo na frente.
    assert nomes.telas_do_filtro("Compras") == ["Compras", "Importação"]
    assert nomes.telas_do_filtro("Cadastros › Venda › Equipe") == ["Cadastros › Venda › Equipe"]
    origem = "Cadastros › Estoque › Origem fiscal"
    assert nomes.telas_do_filtro("Cadastros › Origem fiscal") == [
        origem,
        "Cadastros › Origem fiscal",
    ]
    assert nomes.tela_de_hoje("Cadastros › Origem fiscal") == origem
    # M-857: Marcas virou Marketing › Marcas x sites; o filtro acha os dois nomes.
    # A aba E-mails também saiu (a janela do e-mail da Marcas x sites): os nomes dela entram no mesmo filtro.
    assert nomes.telas_do_filtro("Cadastros › Marcas") == [
        "Cadastros › Marketing › Marcas x sites",
        "Cadastros › E-mails",
        "Cadastros › Atendimento › E-mails",
        "Cadastros › Marcas",
    ]
    assert nomes.tela_de_hoje("Cadastros › Atendimento › E-mails") == "Cadastros › Marketing › Marcas x sites"
    assert nomes.tela_da_api("/api/marca-emails/x/assinatura") == "Cadastros › Marketing › Marcas x sites"


def test_m692_nenhuma_pagina_de_hoje_tem_o_nome_velho():
    velhos = {antes for _caminho, antes, _hoje in RENOMEADAS}
    assert not velhos & set(nomes.PAGINAS.values())
    assert not velhos & set(nomes.API.values())
    # A cadeia sempre termina num nome que não é de antes (o de hoje).
    for antes in nomes.TELAS_RENOMEADAS:
        hoje = nomes.tela_de_hoje(antes)
        assert hoje not in nomes.TELAS_RENOMEADAS, antes
