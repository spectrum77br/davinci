"""As colunas que a 0676 (M-977, 16/12/2026) tirou do usuário — `commercial_team`, com a chave
para `equipes.numero`, e `duoke` — de volta SÓ durante o teste de uma migration antiga que mexe
nelas (0445, 0659, 0660, 0670). O schema de teste nasce do model, que não as tem mais.

Voltam pela própria 0676 (o downgrade: vazias) e saem no fim (o upgrade), passe ou falhe o teste.
As linhas da coluna se gravam por SQL: o model não a conhece.
"""

from __future__ import annotations

import importlib.util
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.models import Base

_MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "0676_usuario_sem_equipe_unica_e_duoke.py"
)


def carregar_0676(schema: str | None = None):
    spec = importlib.util.spec_from_file_location("migration_0676", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = schema or Base.metadata.schema
    return mod


async def rodar_0676(db, passo: str, schema: str | None = None) -> None:
    mod = carregar_0676(schema)

    def _executar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    conn = await db.connection()
    await conn.run_sync(_executar)
    await db.commit()


@asynccontextmanager
async def colunas_de_antes(db) -> AsyncIterator[None]:
    """Dentro: `users.commercial_team` (com a chave) e `users.duoke` existem, vazios."""
    await db.rollback()
    await rodar_0676(db, "downgrade")
    try:
        yield
    finally:
        await db.rollback()
        await rodar_0676(db, "upgrade")
