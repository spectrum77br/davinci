"""O Local do Histórico (M-966): o caminho inteiro da tela, do menu até a subaba."""

import re
from itertools import pairwise
from pathlib import Path
from urllib.parse import quote

import pytest

from app.historico import locais, nomes

NAV = Path(__file__).parents[2] / "web" / "lib" / "navGroups.ts"


def test_paginas_com_o_caminho_inteiro():
    for pagina, nome in {
        "/alertas": "Cadastros › Integrações › Alertas",
        "/sincronizacoes": "Cadastros › Integrações › Sincronizações",
        "/integrations": "Cadastros › Integrações",
        "/historico": "Cadastros › Usuários › Histórico",
        "/usuarios-historico": "Cadastros › Usuários › Histórico",
        "/threema-envios": "Cadastros › Threema › Envios",
        "/usuarios": "Cadastros › Usuários",
        "/usuarios-grupos": "Cadastros › Usuários › Grupos",
        "/tarefas": "Cadastros › Usuários › Tarefas",
        "/cadastros/centro-custo": "Cadastros › Conciliação › Centro de custo",
        "/cadastros/tag-envio": "Cadastros › Estoque › Tag de envio",
        "/financeiro/contas/consorcio": "Financeiro › Contas › Consórcio",
        "/pricing/conferencia": "Vendas › Ads",
        "/gerente?area=contas": "Financeiro › Contas › Gerente",
    }.items():
        assert nomes.tela_da_pagina(pagina) == nome, pagina
    assert nomes.tela_da_api("/api/historico") == "Cadastros › Usuários › Histórico"
    assert nomes.tela_da_api("/api/alerts/3") == "Cadastros › Integrações › Alertas"


def test_nome_de_antes_sai_com_o_de_hoje():
    for antes, hoje in {
        "Integrações › Alertas": "Cadastros › Integrações › Alertas",
        "Sistema › Histórico": "Cadastros › Usuários › Histórico",
        "Configurações › Permissões": "Cadastros › Usuários › Grupos",  # dois passos
        "Cadastros › Lojas": "Cadastros › Contas",
        "Admin › Celulares": "Celulares",
        "Vendas": "Vendas",  # sem a subaba: fica como foi gravado
    }.items():
        assert nomes.tela_de_hoje(antes) == hoje


def test_nenhum_nome_gravado_hoje_e_de_antes():
    """Nome que está em TELAS_RENOMEADAS não pode voltar a ser gravado: sairia trocado na tela."""
    gravados = {*nomes.PAGINAS.values(), *nomes.API.values(), *locais.conhecidos()}
    assert sorted(g for g in gravados if nomes.tela_de_hoje(g) != g) == []
    assert all(len(g) <= locais.MAIOR for g in gravados)
    # nível repetido ("Cadastros › Contas › Contas") não existe
    repetem = [g for g in gravados if any(a == b for a, b in pairwise(g.split(" › ")))]
    assert repetem == []


def test_ninguem_cita_o_sistema_de_fora():
    frases = [*nomes.ACOES.values(), *nomes.FRASES.values(), *nomes.REVELACOES.values()]
    frases += [*nomes.FRASES_RENOMEADAS.values(), *locais.conhecidos()]
    assert [f for f in frases if "bling" in f.lower()] == []


def _caminhos_do_menu() -> set[str]:
    """Os caminhos que as fileiras de lib/navGroups.ts montam: menu › aba › subaba."""
    texto = re.sub(r"^\s*//.*$", "", NAV.read_text(), flags=re.M)
    tabela = re.compile(r"export const (TABS_\w+): RouteTab\[\] = (.*?)^[\])]+\n", re.M | re.S)
    tabelas = dict(tabela.findall(texto))
    marca = re.compile(r"label: '([^']+)'|(\.\.\.)?\b(TABS_\w+)|([\[{])|([\]}])")

    def ler(nome: str, pai: str) -> set[str]:
        saida, abertos, fundo = set(), [pai], 0
        niveis: list[tuple[int, str]] = []
        for m in marca.finditer(tabelas[nome]):
            rotulo, _espalha, outra, abre, fecha = m.groups()
            if abre:
                fundo += 1
            elif fecha:
                fundo -= 1
                while niveis and niveis[-1][0] > fundo:
                    niveis.pop()
                    abertos.pop()
            elif rotulo:
                niveis.append((fundo, rotulo))
                abertos.append(f"{abertos[-1]} › {rotulo}")
                saida.add(abertos[-1])
            elif outra in tabelas:
                saida |= ler(outra, abertos[-1])
        return saida

    menus = {
        "TABS_CADASTROS": "Cadastros",
        "TABS_CONTAS": "Financeiro › Contas",
        "TABS_NF": "Faturador",
        "TABS_CONFIGURACOES": "Configurações",
    }
    return {c for tabela, menu in menus.items() for c in ler(tabela, menu)}


def test_toda_aba_do_menu_e_um_local_conhecido():
    """Falhou aqui? Aba nova em lib/navGroups.ts: acrescente o nome em historico/nomes.py (PAGINAS)
    ou em historico/locais.py (ABAS)."""
    caminhos = _caminhos_do_menu()
    assert "Cadastros › Integrações › Alertas" in caminhos
    assert "Cadastros › Cadastros › Estoque › Cor" in caminhos
    assert len(caminhos) > 45
    assert sorted(c for c in caminhos if locais.do_cabecalho(quote(c)) is None) == []


def test_cabecalho_conhecido():
    def ler(nome: str) -> str | None:
        return locais.do_cabecalho(quote(nome))

    assert ler("Cadastros › Integrações › Alertas") == "Cadastros › Integrações › Alertas"
    assert ler("Estoque › Movimentação") == "Estoque › Movimentação"
    assert ler("Pedidos › Gerente › Resumo") == "Pedidos › Gerente › Resumo"
    assert ler("Chamados › Gerente › Casos") == "Chamados › Gerente › Casos"
    assert ler("Pedidos › Gerente › Casos") is None  # só a Chamados tem
    # nível repetido, nome de antes e espaço sobrando
    assert ler("Cadastros › Usuários › Usuários") == "Cadastros › Usuários"
    assert ler("Cadastros › Cadastros › Venda › Categoria") == "Cadastros › Venda › Categoria"
    assert ler("Integrações › Alertas") == "Cadastros › Integrações › Alertas"
    assert ler(" Estoque ›  Produtos ") == "Estoque › Produtos"


@pytest.mark.parametrize(
    "valor",
    [None, "", "%", "%FF%FE", "Qualquer coisa", quote("Cadastros › Inventada"), quote("›"),
     quote("Estoque › " * 60), "x" * 5000, "Cadastros › Integrações"],
)
def test_cabecalho_desconhecido_segue_a_regra_de_antes(valor):
    if valor == "Cadastros › Integrações":  # sem codificar, se chegar, vale
        assert locais.do_cabecalho(valor) == valor
        return
    assert locais.do_cabecalho(valor) is None
    assert locais.do_pedido(valor, "/alertas", "/api/x") == "Cadastros › Integrações › Alertas"
    # M-1118: /api/bancos é a conta financeira ("Banco" ficou para o cadastro novo).
    conta_financeira = "Cadastros › Financeiro › Conta financeira"
    assert locais.do_pedido(valor, None, "/api/bancos/1") == conta_financeira


def test_o_endereco_completa_o_cabecalho_curto():
    # o site mandou só o item do menu e o endereço diz a aba
    assert locais.do_pedido("Vendas", "/pricing/contas", "/api/pricing/x") == "Vendas › Contas"
    # o ERP no quadro: o cabeçalho manda, e não o "Controle de Estoque" da API
    mov = quote("Estoque › Movimentação")
    assert nomes.tela_da_api("/api/estoque/movimentacao") == "Controle de Estoque"
    assert locais.do_pedido(mov, "/erp", "/api/estoque/movimentacao") == "Estoque › Movimentação"
