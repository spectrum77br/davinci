"""Apoio dos testes que criam categoria financeira direto no banco (M-1115, 19/12/2026).

Desde a migration 0711 a categoria aponta para um Tipo (obrigatório) e um Grupo (opcional) dos
cadastros, que o banco de teste (o do model) não traz carregados: `tipo_id` acha (ou cria) o tipo da
carga pelo tipo da lista fixa de antes ('despesa' = Despesa, 'receita' = Receita, 'fora_resultado' =
Fora do resultado) e `grupo_id` acha (ou cria) o grupo pelo nome. Só dados FALSOS.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financeiro_contas import FinanceiroCategoriaGrupo
from app.services.financeiro_categoria_cadastros import tipo_da_carga


async def tipo_id(db: AsyncSession, antigo: str = "despesa") -> UUID:
    t = await tipo_da_carga(db, antigo, criar=True)
    assert t is not None
    return t.id


async def grupo_id(db: AsyncSession, nome: str) -> UUID:
    g = await db.scalar(
        select(FinanceiroCategoriaGrupo).where(
            func.lower(FinanceiroCategoriaGrupo.nome) == nome.lower()
        )
    )
    if g is None:
        g = FinanceiroCategoriaGrupo(nome=nome)
        db.add(g)
        await db.flush()
    return g.id


async def categorias_de_antes_da_0711(db: AsyncSession, schema: str) -> None:
    """Num schema rascunho com `financeiro_categorias` copiada do model (LIKE … INCLUDING ALL), deixa
    a tabela como era antes da migration 0711: sem `grupo_id` nem `tipo_id`, o `tipo` obrigatório,
    o nome único pelo `parent_id` e a FK do `parent_id` (os testes das migrations de antes, que
    gravam categoria com o grupo e o tipo de antes)."""
    t = f'"{schema}".financeiro_categorias'
    for comando in (
        f"ALTER TABLE {t} DROP COLUMN grupo_id",
        f"ALTER TABLE {t} DROP COLUMN tipo_id",
        f"ALTER TABLE {t} ALTER COLUMN tipo SET NOT NULL",
        f"CREATE UNIQUE INDEX uq_financeiro_categorias_grupo_nome ON {t} "
        "(coalesce(parent_id, '00000000-0000-0000-0000-000000000000'::uuid), lower(nome))",
        f"ALTER TABLE {t} ADD CONSTRAINT fk_financeiro_categorias_parent_id_financeiro_categorias"
        f" FOREIGN KEY (parent_id) REFERENCES {t} (id) ON DELETE RESTRICT",
    ):
        await db.execute(text(comando))
