"""O Local do Histórico: o caminho inteiro da tela, do menu até a subaba (M-966, 16/12/2026).

O site e o ERP mandam em cada pedido o cabeçalho `X-DaVinci-Local` com o caminho da tela aberta
("Cadastros › Integrações › Alertas"), codificado (encodeURIComponent: cabeçalho não aceita "›" nem
acento). Só entra no Histórico o nome que está aqui ou em `nomes.py`; o resto segue a regra de antes
(a página do Referer ou o endereço da API).

Aba nova numa tela: acrescente em `ABAS` (as fileiras de `lib/navGroups.ts` são conferidas por
tests/test_historico_local.py).
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from urllib.parse import unquote

from app.historico import nomes

CABECALHO = b"x-davinci-local"
MAIOR = 120
SEPARADOR = " › "

_DEPARTAMENTOS = ("Celular", "Eletro", "Mala")
_GERENTE = {"Gerente": ("Tarefas", "Resumo", "Chamados")}

# tela (o nome dela em nomes.py) → as abas; a aba com subabas é um dicionário.
ABAS: dict[str, dict] = {
    "Atendimento": {
        **_GERENTE, "Caixa": (), "E-mail": (), "Garantia": (), "Métricas": (),
        "Redes sociais": (), "Sites": (), "Zap": (),
    },
    "Auditoria de pedidos": {},
    "App Uranyx": {
        "Catálogo": (), "Exceções": (), "Receitas": (), "Smart Cooking": (),
        "Apps recomendados": (), "Contas": (), "Fila do SAC": (),
    },
    "Cadastros › Contabilidade": {"Compra": (), "Emissão de Serviço": ()},
    "Cadastros › Integrações": {"Alertas": (), "Automações": (), "Sincronizações": ()},
    "Cadastros › Threema": {"Contatos externos": (), "Envios": (), "Grupos": ()},
    "Cadastros › Usuários": {"Grupos": (), "Histórico": (), "Tarefas": ()},
    # Os grupos de Cadastros › Cadastros, sem a aba.
    "Cadastros › Atendimento": {},
    "Cadastros › Conciliação": {},
    # M-1116 (19/12/2026): a aba Contas do Financeiro, com as subabas (Categoria, Grupo e Tipo,
    # em nomes.py).
    "Cadastros › Financeiro": {"Contas": ()},
    "Cadastros › Marketing": {},
    "Cadastros › Pedidos": {},
    "Cadastros › Venda": {},
    "Chamados": {"Gerente": ("Casos", *_GERENTE["Gerente"]), "IA de Chamado": ()},
    "Compras": {
        **_GERENTE, "Lote": (), "Certificações": (),
        **dict.fromkeys(
            _DEPARTAMENTOS, ("Compras", "Resumo", "Cotação", "Certificações", "Frete")
        ),
    },
    "Conciliação": {**_GERENTE, "Extrato do dia": (), "Margem": (), "Pedidos": (), "Resumo": ()},
    "Configurações": {
        "Geral": (), "Conta": (), "Notificações": (), "Segurança": (), "API e webhooks": (),
        "Tokens pessoais": (),
    },
    "Estoque": {
        **_GERENTE, "Anúncios": (), "Conferência": (), "Movimentação": (),
        "Produto x Anúncio": (), "Produtos": (),
    },
    "Faturador": {"Etiqueta": (), "Impressão": (), "Upload NF": (), "Faturamento NF": ()},
    "Financeiro › Contas": {**_GERENTE, "Consórcio": (), "Pagar": (), "Receber": ()},
    "Logística": {
        "Mercado Livre": (), "Shopee": (), "Amazon": (), "TikTok": (), "Temu": (), "Flex": (),
        "Notas fiscais": (),
    },
    "Marketing": {**_GERENTE, "Criativos": (), "Desempenho": (), "Lives": (), "Roteiros": ()},
    "Mudanças": {},
    "Ouvidoria › Denúncia": {"Anúncios e denúncias": (), "Casos": (), "Robô": ()},
    "Ouvidoria › Jurídico": {**_GERENTE, "Processos": ()},
    "Ouvidoria › Robôs": {"Ocorrências": ()},
    "Pedidos": {
        **_GERENTE, "Devolução": (), "Logística": (), "Manutenção": (), "Reembolsos": (),
    },
    "Produtos": {"Anúncios": (), "Sem departamento": (), **dict.fromkeys(_DEPARTAMENTOS, ())},
    "Valuation": {**_GERENTE, "A Receber": (), "Estoque": (), "Resumo": ()},
    "Vendas": {
        **_GERENTE, "Ads": (), "Contas": (), "Faturamento": ("Comissão",),
        **dict.fromkeys(_DEPARTAMENTOS, ("Vendas", "Contas", "Ads")),
    },
}


def _das_abas() -> Iterator[str]:
    for tela, abas in ABAS.items():
        yield tela
        for aba, subabas in abas.items():
            yield f"{tela}{SEPARADOR}{aba}"
            for sub in subabas:
                yield f"{tela}{SEPARADOR}{aba}{SEPARADOR}{sub}"


@lru_cache(maxsize=1)
def conhecidos() -> frozenset[str]:
    """Todo nome de Local que o Histórico aceita, sempre o de hoje."""
    gerentes = (f"{t}{SEPARADOR}Gerente" for t in nomes.GERENTE_DAS_AREAS.values())
    todos = [*nomes.PAGINAS.values(), *nomes.API.values(), *gerentes, *_das_abas(), "Dashboard"]
    return frozenset(nomes.tela_de_hoje(t) for t in todos)


def do_cabecalho(valor: str | None) -> str | None:
    """O Local que veio no cabeçalho, se for um nome conhecido."""
    # Codificada, cada letra vira até 9 sinais ("›" = %E2%80%BA).
    if not valor or len(valor) > MAIOR * 9:
        return None
    niveis: list[str] = []
    for nivel in unquote(valor).split("›"):
        nivel = nivel.strip()
        if not niveis or nivel != niveis[-1]:  # "Cadastros › Usuários › Usuários"
            niveis.append(nivel)
    local = SEPARADOR.join(niveis)
    if len(local) > MAIOR:
        return None
    local = nomes.tela_de_hoje(local)
    return local if local in conhecidos() else None


def do_pedido(cabecalho: str | None, pagina: str | None, caminho: str) -> str | None:
    """O Local gravado no evento: o do cabeçalho; sem ele, a página ou o endereço da API."""
    sem_cabecalho = nomes.tela_da_pagina(pagina) or nomes.tela_da_api(caminho)
    local = do_cabecalho(cabecalho)
    if local is None:
        return sem_cabecalho
    # A tela mandou só o começo do caminho ("Vendas") e o endereço sabe mais ("Vendas › Contas").
    if sem_cabecalho and sem_cabecalho.startswith(local + SEPARADOR):
        return sem_cabecalho
    return local
