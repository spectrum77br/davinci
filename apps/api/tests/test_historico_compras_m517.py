"""M-517 (05/12/2026): a tela Importação virou "Compras" — os nomes do Histórico.

Só o nome muda: a rota (/importacao, /api/importacao) e as tabelas ficam. Os registros antigos
seguem gravados com "Importação" e o filtro por tela acha os dois (como na M-350).
"""

from app.historico import nomes


def test_m517_tela_compras_pela_pagina_e_pela_api():
    assert nomes.tela_da_pagina("/importacao") == "Compras"
    assert nomes.tela_da_api("/api/importacao") == "Compras"
    assert nomes.tela_da_api("/api/importacao/lotes") == "Compras"


def test_m517_registros_antigos_com_importacao_aparecem_em_compras():
    assert nomes.tela_de_hoje("Importação") == "Compras"
    assert nomes.telas_do_filtro("Compras") == ["Compras", "Importação"]
    assert nomes.telas_do_filtro("Importação") == ["Compras", "Importação"]


def test_m517_nomes_das_tabelas_de_compras():
    for tabela in (
        "import_lotes",
        "import_lote_items",
        "import_products",
        "import_kit_bases",
        "import_kit_variations",
        "import_kit_marks",
        "import_config",
        "import_cotacao_params",
        "import_resumo",
        "financeiro_suprimento_skus",
    ):
        nome = nomes.TABELAS[tabela]
        assert "Compras" in nome or "compras" in nome, tabela
        assert "mportação" not in nome, tabela
