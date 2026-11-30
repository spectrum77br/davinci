"""A 0535 cria o `pedido_cep_loja` igual ao model (dono, 30/11/2026 — pedido 311099).

O conftest monta o schema de teste pelo `create_all` do model, nunca pela migration.
Aqui a migration roda de verdade num schema rascunho e o catálogo da tabela nova —
colunas, constraints e índices — tem de sair igual ao do model. Depois, com dados: o
CHECK do CEP (só 8 dígitos), a PK por pedido e o downgrade (a tabela sai); sobe de novo.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import Base
from app.models.pedido_cep_loja import CHECK_CEP

_MIGRATION = (
    Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0535_pedido_cep_loja.py"
)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0535", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db, schema: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = 'pedido_cep_loja' ORDER BY column_name"
            ),
            {"s": schema},
        )
    ).all()
    constraints = (
        await db.execute(
            text(
                "SELECT co.conname, co.contype::text, pg_get_constraintdef(co.oid) "
                "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = 'pedido_cep_loja' ORDER BY co.conname"
            ),
            {"s": schema},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = 'pedido_cep_loja' ORDER BY indexname"
            ),
            {"s": schema},
        )
    ).all()
    return {
        "colunas": [tuple(r) for r in colunas],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


async def _existe(db, schema: str) -> bool:
    return bool(
        (
            await db.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = :s AND table_name = 'pedido_cep_loja'"
                ),
                {"s": schema},
            )
        ).scalar_one()
    )


@pytest.mark.asyncio
async def test_0535_cria_igual_ao_model_e_desce(db):
    mod = _carregar()
    assert mod.revision == "0535_pedido_cep_loja"
    assert mod.down_revision == "0534_conciliacao_rateio"
    assert mod.CHECK_CEP == CHECK_CEP

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0535"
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
        assert da_migration["colunas"], "a migration não criou a tabela"
        assert da_migration == await _catalogo(db, modelo)

        s = f'"{rascunho}"'
        await db.execute(
            text(
                f"INSERT INTO {s}.pedido_cep_loja (bling_id, numero, cep)"
                " VALUES (1, '311099', '02849020')"
            )
        )
        await db.commit()
        lido = (
            await db.execute(text(f"SELECT lido_em IS NOT NULL FROM {s}.pedido_cep_loja"))
        ).scalar_one()
        assert lido is True  # lido_em = now() por padrão
        for ruim in ("02849-020", "0284902", "0284****"):
            with pytest.raises(IntegrityError):
                await db.execute(
                    text(f"INSERT INTO {s}.pedido_cep_loja (bling_id, cep) VALUES (2, :c)"),
                    {"c": ruim},
                )
            await db.rollback()
        with pytest.raises(IntegrityError):  # um CEP por pedido
            await db.execute(
                text(f"INSERT INTO {s}.pedido_cep_loja (bling_id, cep) VALUES (1, '01001000')")
            )
        await db.rollback()

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert not await _existe(db, rascunho)
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _existe(db, rascunho)
    finally:
        mod.SCHEMA = "davinci"
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
