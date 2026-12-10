"""M-731 (10/12/2026): o grupo Atendimento no fim de Cadastros, com as abas Contas (as caixas de
todas as contas, que eram a aba "Contas e modo" do Atendimento, sem o Modo) e Zap (os números do
WhatsApp e, numa linha fechada, os Apps da Meta). Nomes no Histórico.

As duas páginas novas gravam "Cadastros › Atendimento › Contas" e "Cadastros › Atendimento › Zap".
A API do Zap (o plano B sem Referer) passa a gravar "Cadastros › Atendimento › Zap"; o nome de
antes ("Atendimento › Números do WhatsApp") fica em TELAS_RENOMEADAS, e o filtro por tela acha os
dois. Nada muda no banco.
"""

from app.historico import nomes


def test_m731_paginas_novas_gravam_grupo_e_aba():
    assert nomes.tela_da_pagina("/cadastros/atendimento-contas") == (
        "Cadastros › Atendimento › Contas"
    )
    assert nomes.tela_da_pagina("/cadastros/atendimento-zap") == "Cadastros › Atendimento › Zap"
    # As vizinhas não mudam.
    assert nomes.tela_da_pagina("/cadastros/categoria-venda") == "Cadastros › Venda › Categoria"
    assert nomes.tela_da_pagina("/cadastros") == "Cadastros › Cadastros"


def test_m731_api_do_zap_com_o_nome_novo_e_registros_antigos_no_filtro():
    hoje = "Cadastros › Atendimento › Zap"
    antes = "Atendimento › Números do WhatsApp"
    assert nomes.tela_da_api("/api/atendimento/zap/numeros") == hoje
    assert nomes.tela_da_api("/api/atendimento/zap/apps/abc/verify-token") == hoje
    assert nomes.TELAS_RENOMEADAS[antes] == hoje
    assert nomes.tela_de_hoje(antes) == hoje
    assert nomes.tela_de_hoje(hoje) == hoje
    assert nomes.telas_do_filtro(hoje) == [hoje, antes]
    assert nomes.telas_do_filtro(antes) == [hoje, antes]
