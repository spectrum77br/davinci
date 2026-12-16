"""M-527 (06/12/2026): a Tabela de preços virou "Vendas" — os nomes do Histórico.

Só o nome muda: a rota (/pricing, /api/pricing) e as tabelas ficam. Os registros antigos
seguem gravados com "Tabela de preços" e o filtro por tela acha os dois (como na M-517).
"""

from app.historico import nomes


def test_m527_tela_vendas_pela_pagina_e_pela_api():
    assert nomes.tela_da_pagina("/pricing") == "Vendas"
    assert nomes.tela_da_pagina("/pricing/celular") == "Vendas"
    assert nomes.tela_da_pagina("/pricing/contas") == "Vendas › Contas"
    assert nomes.tela_da_pagina("/pricing/produtos") == "Vendas › Produtos"
    # M-956 (15/12/2026): a subaba Comissão tem o nome dela, e o Faturamento fica com o de sempre.
    assert nomes.tela_da_pagina("/pricing/faturamento") == "Vendas › Faturamento"
    assert nomes.tela_da_pagina("/pricing/comissao") == "Vendas › Faturamento › Comissão"
    assert nomes.tela_da_api("/api/pricing") == "Vendas"
    assert nomes.tela_da_api("/api/pricing/grid") == "Vendas"
    # Cadastros › Contas continua com o nome dela (prefixo mais longo vence).
    assert nomes.tela_da_api("/api/pricing/store-info") == "Cadastros › Contas"


def test_m527_registros_antigos_com_tabela_de_precos_aparecem_em_vendas():
    assert nomes.tela_de_hoje("Tabela de preços") == "Vendas"
    assert nomes.telas_do_filtro("Vendas") == ["Vendas", "Tabela de preços"]
    assert nomes.telas_do_filtro("Tabela de preços") == ["Vendas", "Tabela de preços"]
    for aba in ("Contas", "Produtos", "Concorrência", "Faturamento"):
        assert nomes.telas_do_filtro(f"Vendas › {aba}") == [
            f"Vendas › {aba}",
            f"Tabela de preços › {aba}",
            # M-966: a aba Faturamento gravava só o nome dela.
            *(["Faturamento"] if aba == "Faturamento" else []),
        ]
    # As de antes continuam valendo.
    assert nomes.telas_do_filtro("Compras") == ["Compras", "Importação"]


def test_m527_nomes_das_tabelas_de_vendas():
    for tabela in (
        "pricing_accounts",
        "pricing_products",
        "audit_dismissed_skus",
        "pricing_product_variant",
        "pricing_conferencia_margem",
        "pricing_conferencia_margem_produto",
        "pricing_ads_conta",
        "pricing_ads_produto",
        "pricing_tarefas",
        "pricing_tarefas_resumo",
        "pricing_tarefa_centros",
    ):
        nome = nomes.TABELAS[tabela]
        assert nome.endswith("(Vendas)"), tabela
        assert "abela de pre" not in nome, tabela
    # A caixinha do Centro de custo (coluna tabela_precos) também se chama Vendas.
    assert nomes.nome_campo("tabela_precos") == "Vendas"


def test_m527_nenhum_nome_de_hoje_diz_tabela_de_precos():
    """Fora a lista dos nomes de antes (TELAS_RENOMEADAS), nada do Histórico mostra o nome velho."""
    hoje = [
        *nomes.PAGINAS.values(),
        *nomes.API.values(),
        *nomes.TABELAS.values(),
        *nomes.CAMPOS.values(),
        *nomes.ACOES.values(),
        *nomes.FRASES.values(),
    ]
    assert not [n for n in hoje if "abela de pre" in n.lower()]
