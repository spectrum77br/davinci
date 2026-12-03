"""M-361 (03/12/2026): a Cidade de cada Tag de envio (Cadastros › Tag de envio).

De onde cada tag sai (.cd → Saltinho), para o Flex do Mercado Livre. Só cadastro: só
`flex_tag_conta`, que nada muda, lê.
A tabela vem da migration 0556; as rotas conferem `tabela_existe` antes de chamar as outras funções
e, sem ela, trabalham como antes, sem cidade.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.produto_cadastro import ProdutoTagCidade


async def tabela_existe(session: AsyncSession) -> bool:
    """A 0556 já rodou neste banco?"""
    t = ProdutoTagCidade.__table__
    r = await session.execute(
        text("SELECT to_regclass(:nome) IS NOT NULL"), {"nome": f'"{t.schema}".{t.name}'}
    )
    return bool(r.scalar_one())


async def cidades(session: AsyncSession) -> dict[UUID, str]:
    """{id da tag: cidade}, só das tags com cidade."""
    q = select(ProdutoTagCidade.produto_cadastro_id, ProdutoTagCidade.cidade)
    return dict((await session.execute(q)).tuples().all())


async def cidade_de(session: AsyncSession, cadastro_id: UUID) -> str | None:
    """A cidade de uma tag (None sem cidade)."""
    linha = await session.get(ProdutoTagCidade, cadastro_id)
    return linha.cidade if linha is not None else None


async def gravar(session: AsyncSession, cadastro_id: UUID, cidade: str | None) -> None:
    """Põe, troca ou (None) tira a cidade da tag, na transação de quem chama (sem commit). Duas
    gravações ao mesmo tempo: vale a última."""
    if cidade is None:
        await session.execute(
            delete(ProdutoTagCidade).where(ProdutoTagCidade.produto_cadastro_id == cadastro_id)
        )
        return
    await session.execute(
        insert(ProdutoTagCidade)
        .values(produto_cadastro_id=cadastro_id, cidade=cidade)
        .on_conflict_do_update(
            index_elements=[ProdutoTagCidade.produto_cadastro_id],
            set_={"cidade": cidade, "updated_at": func.now()},
        )
    )
