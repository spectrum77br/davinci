"""A 0597 cria a tabela `celulares` igual ao model (o conftest monta pelo create_all).

A migration roda de verdade num schema rascunho; o catálogo (colunas, identidade, constraints e
índices) tem de sair igual ao do model. O id fica entre 1 e 999 (as portas do túnel saem dele) e
desce/sobe limpo. Uma ponta só no alembic.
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

_MIGRATION = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0597_celulares.py"
TABELA = "celulares"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0597", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db, schema: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default, is_identity, "
                "identity_generation, identity_start FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t ORDER BY column_name"
            ),
            {"s": schema, "t": TABELA},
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
            {"s": schema, "t": TABELA},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = :t ORDER BY indexname"
            ),
            {"s": schema, "t": TABELA},
        )
    ).all()
    return {
        "colunas": [tuple(r[:3]) + (limpo(r[3]),) + tuple(r[4:]) for r in colunas],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


@pytest.mark.asyncio
async def test_0597_cria_igual_ao_model_e_desce(db):
    mod = _carregar()
    assert mod.revision == "0597_celulares"
    # Depois da ponta do main (0596_financeiro_estoque_flex junta a 0594 e a 0595).
    assert mod.down_revision == "0596_financeiro_estoque_flex"
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    raiz = Path(__file__).resolve().parent.parent
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    assert ScriptDirectory.from_config(cfg).get_heads() == ["0597_celulares"]

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0597"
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
        da_migration = await _catalogo(db, rascunho)
        do_model = await _catalogo(db, modelo)
        assert da_migration["colunas"], "a migration não criou a tabela"
        assert da_migration == do_model

        s = rascunho
        novo = (
            await db.execute(
                text(
                    f'INSERT INTO "{s}".celulares (nome, titular) '  # noqa: S608
                    "VALUES ('A', 'B') RETURNING id, ativo"
                )
            )
        ).one()
        assert novo.id >= 1 and novo.ativo is True
        await db.commit()
        with pytest.raises(IntegrityError):
            await db.execute(
                text(
                    f'INSERT INTO "{s}".celulares (id, nome, titular) '  # noqa: S608
                    "OVERRIDING SYSTEM VALUE VALUES (1000, 'C', 'D')"
                )
            )
        await db.rollback()

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert (await _catalogo(db, rascunho))["colunas"] == []

        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _catalogo(db, rascunho) == do_model
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
