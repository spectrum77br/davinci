"""Ajudante dos testes (M-1118, 19/12/2026): os cadastros Categoria e Banco da conta financeira.

Desde a migration 0712 a conta financeira (`bancos`) aponta para a categoria (obrigatória) e, no
tipo banco, para o banco do cadastro. O `_wipe` do conftest grava a carga da migration (as
categorias banco, caixa e carteira e os 11 bancos). Os testes que gravam uma conta financeira
direto pelo ORM pegam os ids por aqui; os que usam um banco fora da carga ("Itaú", "Bradesco"…) o
põem no cadastro antes (`no_cadastro`).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.banco import ContaFinanceiraBanco, ContaFinanceiraCategoria


async def categoria(db: AsyncSession, nome: str = "banco") -> ContaFinanceiraCategoria:
    """A categoria da carga pelo nome (banco, caixa, carteira)."""
    return (
        await db.scalars(
            select(ContaFinanceiraCategoria).where(ContaFinanceiraCategoria.nome == nome)
        )
    ).one()


async def no_cadastro(
    db: AsyncSession, *nomes: str, categoria_nome: str = "banco", ativo: bool = True
) -> list[ContaFinanceiraBanco]:
    """Os bancos do cadastro com estes nomes (sem diferenciar maiúscula), criados na categoria se
    faltarem (em minúsculas, como o servidor grava)."""
    cat = await categoria(db, categoria_nome)
    saida = []
    for nome in nomes:
        achado = await db.scalar(
            select(ContaFinanceiraBanco).where(
                func.lower(ContaFinanceiraBanco.nome) == func.lower(nome.strip())
            )
        )
        if achado is None:
            achado = ContaFinanceiraBanco(
                nome=nome.strip().lower(), categoria_id=cat.id, ativo=ativo
            )
            db.add(achado)
            await db.flush()
        saida.append(achado)
    await db.commit()
    return saida


async def ligacoes(
    db: AsyncSession, banco: str | None = None, *, tipo: str = "banco"
) -> dict[str, UUID | None]:
    """Os campos novos de uma conta financeira gravada direto pelo ORM: `categoria_id` (a do tipo)
    e, com `banco`, o `banco_cadastro_id` (o banco é posto no cadastro se faltar)."""
    cat = await categoria(db, tipo)
    banco_id = None
    if banco is not None and tipo != "caixa":
        (b,) = await no_cadastro(db, banco, categoria_nome=tipo)
        banco_id = b.id
    return {"categoria_id": cat.id, "banco_cadastro_id": banco_id}
