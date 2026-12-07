"""Origem fiscal do produto e o cadastro das origens (M-532, 06/12/2026, migration 0581).

Pedido do dono (Prévia 104): "Crie um campo na tabela de produtos chamado origem fiscal. [...] crie
todas as origens fiscais conforme foto 1. Depois de criada, pode anexar todas as origens fiscais
como 0 nacional".

REGRAS:
* O cadastro (`origens_fiscais`, models/origem_fiscal) tem o Código (0 a 8, fixo e único) e a
  Descrição; nasce com as 9 origens da SEFAZ. O texto que a tela e o Excel mostram é
  "0 - Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8" (`texto`).
* O produto guarda o Código em `produto_regras.origem_fiscal`, pela chave sku_base, como o NCM:
  b113.20.ci e b113.20.sp são o mesmo número; o kit tem a sua e não herda das peças.
* Antes da carga da M-532 (scripts/produto_origem_fiscal_carga_m532.py), o produto sem origem
  gravada fica sem (None, "—"). Com a carga GRAVADA (a linha `CARGA_ORIGEM_M532` em
  `produto_regras_cargas`, que a carga grava e o --desfazer tira na mesma transação), a não gravada
  é lida como 0: é assim que o produto NOVO nasce com a 0 (o Incluir, o cadastro do ERP, o código
  que aparece na leitura do estoque), sem passo a mais, como o Vendas da M-530.
* Copiar produto e Troca de tag não criam número novo (a cópia é a mesma numeração com outra tag:
  services/produto_copiar.codigo_novo; a troca muda só a tag do fim), então levam a origem do
  número de onde saem — e, sem origem gravada, a 0 da regra acima. O código z da Devolução é número
  novo: `copiar_do_original` grava nele a origem do produto de onde ele sai (a 0, se ele está sem).
* A gravação pelo PUT do cadastro (só administrador, com Histórico) aceita só um Código que está no
  cadastro; vazio é recusado (`limpar`/`conferir`): todo produto tem origem depois da carga.
* NADA da nota fiscal lê o campo ou o cadastro (o NF Faturador e a NF-e do ERP continuam tirando a
  origem de onde tiram hoje; o `tax.origin` do ERP é outro campo e não muda).
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import OrigemFiscal, ProdutoRegra, ProdutoRegraCarga
from app.models.origem_fiscal import (
    CARGA_ORIGEM_M532,
    CODIGO_MAX,
    CODIGO_MIN,
    DESCRICAO_MAX,
    ORIGEM_PADRAO,
)

MSG_CODIGO = f"O Código da origem fiscal vai de {CODIGO_MIN} a {CODIGO_MAX}."
MSG_OBRIGATORIA = "Escolha uma origem fiscal (de 0 a 8)."
MSG_FORA_DO_CADASTRO = (
    "A origem fiscal {codigo} não está em Cadastros › Origem fiscal."
    " Feche e abra o produto de novo."
)
MSG_DESCRICAO_VAZIA = "Escreva a Descrição da origem fiscal."
MSG_DESCRICAO_LONGA = f"A Descrição pode ter até {DESCRICAO_MAX} letras."
MSG_DESCRICAO_CONTROLE = "A Descrição não pode ter quebra de linha nem tabulação."
_CONTROLE = re.compile(r"[\x00-\x1f\x7f]")


class OrigemRecusadaError(Exception):
    """A rota não grava (400 por padrão, no formato `_erro`)."""

    def __init__(self, code: str, mensagem: str, status: int = 400):
        super().__init__(mensagem)
        self.code = code
        self.mensagem = mensagem
        self.status = status


# --------------------------------------------------------------- leitura


async def carga_gravada(session: AsyncSession) -> bool:
    """Se a carga da M-532 está gravada (a origem não gravada passa a ser lida como 0)."""
    return (
        await session.execute(
            select(ProdutoRegraCarga.nome).where(ProdutoRegraCarga.nome == CARGA_ORIGEM_M532)
        )
    ).first() is not None


async def cadastro(session: AsyncSession) -> dict[int, str]:
    """{Código: Descrição}, na ordem do Código (0 a 8)."""
    return dict(
        (
            await session.execute(
                select(OrigemFiscal.codigo, OrigemFiscal.descricao).order_by(OrigemFiscal.codigo)
            )
        )
        .tuples()
        .all()
    )


def efetiva(gravada: int | None, carga: bool) -> int | None:
    """A origem que vale: a gravada; sem ela, a 0 depois da carga (antes, nenhuma)."""
    if gravada is not None:
        return gravada
    return ORIGEM_PADRAO if carga else None


def texto(codigo: int | None, descricoes: dict[int, str]) -> str | None:
    """ "0 - Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8" (None sem origem)."""
    if codigo is None:
        return None
    descricao = descricoes.get(codigo)
    return f"{codigo} - {descricao}" if descricao else str(codigo)


def campos(gravada: int | None, carga: bool, descricoes: dict[int, str]) -> dict[str, Any]:
    """O que o GET de um produto e a lista devolvem: o Código como texto ("0", como o NCM) e o
    texto do cadastro. None nos dois = sem origem (só antes da carga)."""
    codigo = efetiva(gravada, carga)
    return {
        "origem_fiscal": None if codigo is None else str(codigo),
        "origem_fiscal_texto": texto(codigo, descricoes),
    }


# --------------------------------------------------------------- gravação no produto


def limpar_codigo(v: Any, *, code: str = "origem_fiscal_invalida") -> int:
    """O Código como veio (3, "3" ou " 3 ") → 3. Vazio, número fora de 0 a 8, texto que não é
    número, fração ou verdadeiro/falso: recusa."""
    if v is None or (isinstance(v, str) and not v.strip()):
        raise OrigemRecusadaError(code, MSG_OBRIGATORIA)
    if isinstance(v, bool):
        raise OrigemRecusadaError(code, MSG_CODIGO)
    if isinstance(v, int):
        n = v
    elif isinstance(v, str) and v.strip().isdigit() and len(v.strip()) <= 2:
        n = int(v.strip())
    else:
        raise OrigemRecusadaError(code, MSG_CODIGO)
    if not CODIGO_MIN <= n <= CODIGO_MAX:
        raise OrigemRecusadaError(code, MSG_CODIGO)
    return n


async def conferir(session: AsyncSession, v: Any) -> int:
    """A origem que o PUT do produto grava: um Código que está no cadastro."""
    n = limpar_codigo(v)
    if await session.get(OrigemFiscal, n) is None:
        raise OrigemRecusadaError("origem_fiscal_invalida", MSG_FORA_DO_CADASTRO.format(codigo=n))
    return n


async def copiar_do_original(
    session: AsyncSession, sku_novo: str, sku_original: str | None, *, ator: UUID | None
) -> int | None:
    """O código z da Devolução (número novo) leva a origem do produto de onde sai; a 0 se ele está
    sem. Só preenche o vazio (numa nova tentativa, a que já está fica). Devolve a origem gravada
    (None = nada gravado). NÃO faz commit."""
    from app.services.produto_regras import base_valida
    from app.services.sku_tag_envio import tags_de_envio

    tags = await tags_de_envio(session)
    base_novo = base_valida(sku_novo, tags)
    if base_novo is None:
        return None
    base_original = base_valida(sku_original, tags) if (sku_original or "").strip() else None
    valor = (
        await session.scalar(
            select(ProdutoRegra.origem_fiscal).where(ProdutoRegra.sku_base == base_original)
        )
        if base_original is not None and base_original != base_novo
        else None
    )
    if valor is None:
        valor = ORIGEM_PADRAO
    novo = {"origem_fiscal": valor, "atualizado_por": ator, "atualizado_em": func.now()}
    r = await session.execute(
        insert(ProdutoRegra)
        .values(sku_base=base_novo, **novo)
        .on_conflict_do_update(
            index_elements=[ProdutoRegra.sku_base],
            set_=novo,
            where=ProdutoRegra.origem_fiscal.is_(None),
        )
    )
    return valor if r.rowcount else None


# --------------------------------------------------------------- Cadastros › Origem fiscal


def limpar_descricao(v: Any) -> str:
    if not isinstance(v, str) or not v.strip():
        raise OrigemRecusadaError("descricao_invalida", MSG_DESCRICAO_VAZIA)
    t = v.strip()
    if _CONTROLE.search(t):
        raise OrigemRecusadaError("descricao_invalida", MSG_DESCRICAO_CONTROLE)
    if len(t) > DESCRICAO_MAX:
        raise OrigemRecusadaError("descricao_invalida", MSG_DESCRICAO_LONGA)
    return t


async def uso(session: AsyncSession) -> dict[int, int]:
    """{Código: quantos produtos (números) gravaram essa origem}."""
    return dict(
        (
            await session.execute(
                select(ProdutoRegra.origem_fiscal, func.count())
                .where(ProdutoRegra.origem_fiscal.is_not(None))
                .group_by(ProdutoRegra.origem_fiscal)
            )
        )
        .tuples()
        .all()
    )


def msg_em_uso(codigo: int, n: int) -> str:
    produtos = "1 produto" if n == 1 else f"{n} produtos"
    return f"A origem fiscal {codigo} está em {produtos}: não pode ser excluída."


MSG_PADRAO = (
    f"A origem fiscal {ORIGEM_PADRAO} é a que todo produto novo recebe: não pode ser excluída."
)

# M-553: as frases do excluir vários (Cadastros › Origem fiscal, a peça da M-550), nas mesmas
# travas do excluir de um só: a recusa e o uso que a janela mostra.
MSG_LOTE_PADRAO = f"Origem {ORIGEM_PADRAO} não pode ser excluída"
MSG_LOTE_SEM_USO = "Sem uso"


def msg_lote_em_uso(n: int) -> str:
    return f"Em uso por {'1 produto' if n == 1 else f'{n} produtos'}"
