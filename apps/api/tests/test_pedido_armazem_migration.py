"""A 0602 cria `pedido_item_armazem` e `pedido_item_armazem_leitura` iguais aos models.

A migration roda de verdade num schema rascunho; o catálogo (colunas, constraints e índices) tem
de sair igual ao do model (o conftest monta pelo create_all). A leitura só aceita a linha 1, e a
migration desce limpa.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import Base

_MIGRATION = (
    Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0602_pedido_item_armazem.py"
)
TABELAS = ("pedido_item_armazem", "pedido_item_armazem_leitura")


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0602", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db, schema: str, tabela: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t ORDER BY column_name"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    constraints = (
        await db.execute(
            text(
                "SELECT co.conname, co.contype::text, pg_get_constraintdef(co.oid) "
                "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = :t ORDER BY co.conname"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = :t ORDER BY indexname"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    return {
        "colunas": [tuple(r[:3]) + (limpo(r[3]),) for r in colunas],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


@pytest.mark.asyncio
async def test_0602_cria_igual_aos_models_e_desce(db):
    mod = _carregar()
    assert mod.revision == "0602_pedido_item_armazem"
    assert mod.down_revision == "0601_devolutions_servico"

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0602"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        for tabela in TABELAS:
            da_migration = await _catalogo(db, rascunho, tabela)
            assert da_migration["colunas"], f"a migration não criou {tabela}"
            assert da_migration == await _catalogo(db, modelo, tabela), tabela

        s = rascunho
        await db.execute(
            text(
                f'INSERT INTO "{s}".pedido_item_armazem (bling_id, item_codigo, armazem) '  # noqa: S608
                "VALUES (1, 'dg019+a001', '.sp')"
            )
        )
        await db.execute(text(f'INSERT INTO "{s}".pedido_item_armazem_leitura (id) VALUES (1)'))  # noqa: S608
        await db.commit()
        with pytest.raises(IntegrityError):
            await db.execute(
                text(f'INSERT INTO "{s}".pedido_item_armazem_leitura (id) VALUES (2)')  # noqa: S608
            )
        await db.rollback()

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        sobrou = (
            await db.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = :s AND table_name = ANY(:t)"
                ),
                {"s": rascunho, "t": list(TABELAS)},
            )
        ).scalar_one()
        assert sobrou == 0
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
