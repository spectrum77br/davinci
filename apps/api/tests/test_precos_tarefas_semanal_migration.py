"""A 0554 (M-345, 03/12/2026): o dia da semana da tarefa 1x por semana.

Só aditiva: `pricing_tarefas.dia_da_semana` SMALLINT NULL, sem padrão, CHECK de 0 a 6. Aqui ela
roda de verdade num schema rascunho com uma `pricing_tarefas` mínima e linhas já gravadas
(diárias 1x, 2x e 12x): nenhuma muda, o dia fica vazio; 0 e 6 gravam, -1 e 7 não; o downgrade
tira a coluna e o upgrade sobe de novo. Que a 0542 + a 0554 dão o model, confere
`test_precos_tarefas_migration.py`.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Base

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0554_precos_tarefas_semanal.py"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0554", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0554_vem_depois_da_0553_numa_ponta_so():
    mod = _carregar()
    assert mod.revision == "0554_precos_tarefas_semanal"
    assert mod.down_revision == "0553_conciliacao_lojas_novas"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    # Uma ponta só (com duas, o `alembic upgrade head` do deploy recusa).
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()
    corrente = {r.revision for r in roteiro.walk_revisions("base", roteiro.get_heads()[0])}
    assert "0554_precos_tarefas_semanal" in corrente


async def _coluna(db: AsyncSession, schema: str) -> tuple | None:
    return (
        await db.execute(
            text(
                "SELECT udt_name, is_nullable, column_default FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = 'pricing_tarefas' "
                "AND column_name = 'dia_da_semana'"
            ),
            {"s": schema},
        )
    ).first()


async def _check(db: AsyncSession, schema: str) -> str | None:
    return (
        await db.execute(
            text(
                "SELECT pg_get_constraintdef(co.oid) FROM pg_constraint co "
                "JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = 'pricing_tarefas' "
                "AND co.conname = 'ck_pricing_tarefas_dia_da_semana'"
            ),
            {"s": schema},
        )
    ).scalar_one_or_none()


@pytest.mark.asyncio
async def test_0554_so_acrescenta_recusa_fora_de_0_a_6_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0554"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # A tabela como a 0542 deixou, só com o que importa aqui.
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".pricing_tarefas (id serial PRIMARY KEY, tarefa text, '
            "vezes_por_dia smallint NOT NULL DEFAULT 1, fim_de_semana boolean NOT NULL, "
            "ultimo_disparo_em timestamptz)"
        )
    )
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".pricing_tarefas (tarefa, vezes_por_dia, fim_de_semana) '
            "VALUES ('ads', 2, true), ('afiliados', 1, false), ('antiga', 12, false)"
        )
    )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    async def _linhas() -> list[tuple]:
        return [
            tuple(r)
            for r in (
                await db.execute(
                    text(
                        "SELECT tarefa, vezes_por_dia, fim_de_semana, dia_da_semana "
                        f'FROM "{rascunho}".pricing_tarefas ORDER BY id'
                    )
                )
            ).all()
        ]

    async def _grava(dia: int) -> None:
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".pricing_tarefas '
                "(tarefa, fim_de_semana, dia_da_semana) VALUES ('nova', false, :d)"
            ),
            {"d": dia},
        )

    mod.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()

        # Igual à do model: smallint, aceita vazio, sem padrão; a CHECK de 0 a 6.
        assert await _coluna(db, rascunho) == ("int2", "YES", None)
        assert await _coluna(db, rascunho) == await _coluna(db, modelo)
        assert await _check(db, rascunho) == await _check(db, modelo)
        assert "0" in await _check(db, rascunho) and "6" in await _check(db, rascunho)

        # Nenhuma linha muda: todas continuam diárias.
        assert await _linhas() == [
            ("ads", 2, True, None),
            ("afiliados", 1, False, None),
            ("antiga", 12, False, None),
        ]
        for dia in (0, 6):
            await _grava(dia)
        await db.commit()
        for dia in (-1, 7):
            with pytest.raises(IntegrityError):
                await _grava(dia)
            await db.rollback()
        assert [r[3] for r in await _linhas()] == [None, None, None, 0, 6]

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert await _coluna(db, rascunho) is None
        assert await _check(db, rascunho) is None

        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _coluna(db, rascunho) == ("int2", "YES", None)
        assert [r[3] for r in await _linhas()] == [None] * 5
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
