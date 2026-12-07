"""Coluna Condição da Tabela de Preços (M-195, 30/11/2026).

Pedido do Eduardo: "Acrescentar coluna condição. É a coluna que está dentro da tabela de produtos
2. Salvado, novo ou avulso." A linha da Tabela junta peças (`pricing_products.sku` = códigos
separados por vírgula, `pecas_da_linha`); cada peça é um produto do Produtos 2.

Regra (nenhuma nova): cada código sai IGUAL ao Produtos 2 — o `condicao_nomes` do POST
/api/produto-regras/lista, que é só o CAMPO (`produto_regra_condicoes` pela chave `sku_base`, A–Z;
o título não entra lá, então não entra aqui). Código que não serve de chave (a lista pula, em
`ignorados`) fica sem condição. A linha = as condições de todas as peças, sem repetir, A–Z.

M-547 (06/12/2026): a coluna Cor sai do mesmo leitor (`cor_da_linha`): a cor de TODOS os códigos
da linha, sem repetir, A–Z sem acento, e a de cada código (None = sem cor).

Puro: quem chama lê o `LeitorProduto` UMA vez (`carregar_leitor`) para a grade inteira.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from app.services.pricing.estoque_linha import pecas_da_linha
from app.services.produto_cadastros import ordem as ordem_nome
from app.services.produto_composicao import ordem_natural
from app.services.produto_condicao import LeitorProduto
from app.services.produto_regras import base_valida


@dataclass(frozen=True)
class CondicaoDaLinha:
    """`nomes` = as condições da linha (soma das peças, sem repetir, A–Z); `codigos` = cada peça
    da linha, na ordem dela, com as suas (vazio = sem condição)."""

    nomes: tuple[str, ...]
    codigos: tuple[tuple[str, tuple[str, ...]], ...]


# M-586 (07/12/2026): o nome fixo da Condição Salvado (produto_condicao: não se troca), comparado
# sem acento e em minúsculas — igual à tela (lib/cartaoVermelho.ts, `linhaSalvado`).
CONDICAO_SALVADO = "salvado"


def _sem_acento(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def codigo_salvado(nomes: Sequence[str]) -> bool:
    """M-586: o código tem a Condição Salvado e só ela (código sem condição = Novo; com Novo e
    Salvado, dos produtos de antes da regra de uma condição só = não é Salvado)."""
    limpos = [_sem_acento(str(n)).strip().lower() for n in nomes]
    return bool(limpos) and all(n == CONDICAO_SALVADO for n in limpos)


def linha_salvado(codigos: Sequence[tuple[str, Sequence[str]]]) -> bool:
    """M-586: a linha é Salvado quando TODOS os códigos dela são Salvado (`codigo_salvado`).
    Linha sem código ou com algum Novo (ou sem condição) segue a regra de antes. `codigos` =
    `CondicaoDaLinha.codigos` (o `condicao_codigos` do /grid)."""
    return bool(codigos) and all(codigo_salvado(nomes) for _, nomes in codigos)


def condicao_da_linha(leitor: LeitorProduto, sku_linha: str | None) -> CondicaoDaLinha:
    codigos: list[tuple[str, tuple[str, ...]]] = []
    todos: dict[str, None] = {}
    for peca in pecas_da_linha(sku_linha):
        nomes = leitor.nomes(peca) if base_valida(peca, leitor.tags) is not None else ()
        codigos.append((peca, nomes))
        for n in nomes:
            todos.setdefault(n, None)
    return CondicaoDaLinha(tuple(sorted(todos, key=ordem_nome)), tuple(codigos))


@dataclass(frozen=True)
class CorDaLinha:
    """M-547 (06/12/2026): a coluna Cor da tela Vendas. `cores` = as cores de TODOS os códigos da
    linha, sem repetir, A–Z sem acento (ex.: ("Azul", "Laranja", "Preto")); `por_codigo` = cada
    código, na ordem da coluna Código (A–Z com o número na ordem), com o nome da cor ou None."""

    cores: tuple[str, ...]
    por_codigo: tuple[tuple[str, str | None], ...]


def cor_da_linha(leitor: LeitorProduto, sku_linha: str | None) -> CorDaLinha:
    """Mesmo molde da Condição: a cor de cada código é a do Produtos 2 (`produto_regras.cor_id`,
    pela chave `sku_base`; o kit tem a sua). Código que não serve de chave fica sem cor. Não é o
    "resumir" da M-528 (só o valor mais comum): aqui entram todas."""
    por_codigo: list[tuple[str, str | None]] = []
    for peca in sorted(pecas_da_linha(sku_linha), key=ordem_natural):
        cor = leitor.cor(peca) if base_valida(peca, leitor.tags) is not None else None
        por_codigo.append((peca, (cor or "").strip() or None))
    cores = sorted({c for _, c in por_codigo if c}, key=ordem_nome)
    return CorDaLinha(tuple(cores), tuple(por_codigo))


def pecas_da_grade(skus_das_linhas: list[str | None]) -> list[str]:
    """Todas as peças das linhas, sem repetir (o que o leitor precisa ler)."""
    return list(dict.fromkeys(p for s in skus_das_linhas for p in pecas_da_linha(s)))
