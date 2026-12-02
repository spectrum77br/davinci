"""Coluna Prioridade da Tabela de Preços › Produtos, só leitura (M-296, 02/12/2026).

Pedido do dono (02/12/2026): "Em estoques, dentro do produto, acrescentar campo prioridade". Desde
a M-292 a prioridade é do PRODUTO (`produto_regras.prioridade_estoque`, pelo número sem a tag de
envio, `sku_base`: "sp" gravado no dg054 vale para dg054.ci, dg054.pi…) e é escolhida no Estoque,
dentro do produto (M-294); o robô da prioridade lê de lá (M-293). A coluna da Tabela de Preços só
MOSTRA o que o Estoque tem, para os números da linha; a coluna antiga
(`pricing_products.prioridade_estoque`) fica no banco, parada, e não entra aqui.

ORDEM (02/12/2026): este código só entra no main DEPOIS da M-292 (migration 0551, coluna
`ProdutoRegra.prioridade_estoque`; sem ela a lista, o POST e o PATCH da aba dão 500) e da M-293
(`_mapa_prioridades` lendo `produto_regras` e a carga "gravar" feita, com "conferir" dando 0
diferenças; sem ela a tela mostraria uma coisa e o robô faria outra). API, worker e web juntos.
tests/test_pricing_prioridade_produto.py confere as duas (fica vermelho sem elas).

Regra (molde da Condição, M-195, `condicao_linha`):
  * os itens da linha = as peças de `pecas_da_linha` (vírgula), cada uma sem a tag de envio
    (`base_valida`), sem repetir: "dg054.ci,dg054.sp" é um número só (dg054). Código que não serve
    de chave fica fora;
  * kit ("+") e peça com tag que não é de venda (.cd; o .us também, se entrar na lista "Tag de
    envio") contam no total, mas nunca com prioridade (02/12/2026): o Estoque mostra "—" neles
    (M-292, foto 1; o robô nunca troca .us/.cd, M-293 item 4). "dg052,dg010.pi+a020.pi" com
    dg052 = sp dá ".sp (1 de 2)", não ".sp". O mesmo número numa tag de venda e no .cd
    ("dg054.ci,dg054.cd") é um número só, e ele pode ter (pela peça .ci);
  * o texto pronto, por tag (sem repetir, A–Z):
      - todos os itens com a mesma tag: ".sp";
      - só parte: ".sp (2 de 4)" — 2 dos 4 itens da linha;
      - tags diferentes: ".ci (1 de 4) · .sp (2 de 4)";
      - nenhum (kit também): None, e a tela mostra "—".

Uma leitura para a tabela inteira (`carregar_prioridades`: a lista de tags + uma consulta em
`produto_regras` pelos números de todas as linhas), nunca uma por linha. Puro daí em diante
(`prioridade_da_linha`). Só leitura: nada daqui grava.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ProdutoRegra
from app.services.estoque_familia import LOTES_DE_VENDA
from app.services.pricing.estoque_linha import pecas_da_linha
from app.services.produto_regras import base_valida
from app.services.sku_tag_envio import tag_do_sku, tags_de_envio

_SEPARADOR_KIT = "+"


@dataclass(frozen=True)
class LeitorPrioridade:
    """A prioridade do produto (a tag, sem o ponto: "sp") de cada número lido, e a lista de tags de
    envio usada para achar o número de cada peça."""

    tags: tuple[str, ...]
    por_numero: Mapping[str, str] = field(default_factory=dict)


def item_da_peca(peca: str | None, tags: Sequence[str]) -> tuple[str, bool] | None:
    """(o item, pode ter prioridade) da peça: o item é o código sem a tag de envio, minúsculo
    ("dg054"; no kit, "dg010+a020"). Não pode ter (02/12/2026): kit ("+") e peça com tag que não é
    de venda (.cd). None = código que não serve de chave (fica fora da linha)."""
    base = base_valida(peca, tags)
    if base is None:
        return None
    if _SEPARADOR_KIT in base:
        return base, False
    tag = tag_do_sku(peca, list(tags))
    de_venda = tag is None or (tag.startswith(".") and tag[1:] in LOTES_DE_VENDA)
    return base, de_venda


def itens_da_linha(sku_linha: str | None, tags: Sequence[str]) -> dict[str, bool]:
    """Os itens da linha, na ordem dela, sem repetir: item → pode ter prioridade (o mesmo número
    numa tag de venda e no .cd pode, pela de venda)."""
    itens: dict[str, bool] = {}
    for peca in pecas_da_linha(sku_linha):
        achado = item_da_peca(peca, tags)
        if achado is not None:
            item, pode = achado
            itens[item] = itens.get(item, False) or pode
    return itens


def numeros_da_linha(sku_linha: str | None, tags: Sequence[str]) -> list[str]:
    """Os números da linha que podem ter prioridade (os que `carregar_prioridades` lê), na ordem
    dela, sem repetir."""
    return [item for item, pode in itens_da_linha(sku_linha, tags).items() if pode]


def _tag_limpa(valor: str | None) -> str | None:
    tag = (valor or "").strip().lower().lstrip(".")
    return tag or None


async def carregar_prioridades(
    session: AsyncSession, skus_das_linhas: Iterable[str | None]
) -> LeitorPrioridade:
    """A prioridade dos números de TODAS as linhas pedidas: duas consultas (a lista de tags de
    envio e `produto_regras`), não importa quantas linhas."""
    tags = tuple(await tags_de_envio(session))
    numeros = sorted({n for s in skus_das_linhas for n in numeros_da_linha(s, tags)})
    if not numeros:
        return LeitorPrioridade(tags)
    linhas = await session.execute(
        select(ProdutoRegra.sku_base, ProdutoRegra.prioridade_estoque).where(
            ProdutoRegra.sku_base.in_(numeros),
            ProdutoRegra.prioridade_estoque.is_not(None),
        )
    )
    por_numero = {base: tag for base, valor in linhas.tuples() if (tag := _tag_limpa(valor))}
    return LeitorPrioridade(tags, por_numero)


def prioridade_da_linha(leitor: LeitorPrioridade, sku_linha: str | None) -> str | None:
    """O texto da coluna Prioridade da linha (".sp", ".sp (2 de 4)", ".ci (1 de 4) · .sp (2 de
    4)") ou None (nenhum item com prioridade; a tela mostra "—"). O total conta todos os itens da
    linha, também o kit e o .cd, que nunca têm."""
    itens = itens_da_linha(sku_linha, leitor.tags)
    contagem: dict[str, int] = {}
    for item, pode in itens.items():
        tag = leitor.por_numero.get(item) if pode else None
        if tag:
            contagem[tag] = contagem.get(tag, 0) + 1
    if not contagem:
        return None
    total = len(itens)
    if len(contagem) == 1 and next(iter(contagem.values())) == total:
        return f".{next(iter(contagem))}"
    return " · ".join(f".{tag} ({qtd} de {total})" for tag, qtd in sorted(contagem.items()))
