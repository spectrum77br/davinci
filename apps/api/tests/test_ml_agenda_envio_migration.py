"""A 0536 cria `ml_agenda_envio` e `ml_prazo_agenda` iguais ao model (dono, 30/11/2026).

O conftest monta o schema de teste pelo `create_all` do model, nunca pela migration. Aqui a
migration roda de verdade num schema rascunho e o catálogo das tabelas novas — colunas,
constraints e índices — tem de sair igual ao do model. Depois, com dados: os CHECKs (dia da
semana, dia de trabalho com horários, campo da referência), o UNIQUE por conta+tipo+dia, a PK
por pedido e o downgrade (as tabelas saem); sobe de novo.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import uuid
from datetime import time
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import Base
from app.models.ml_agenda_envio import CHECK_CAMPO, CHECK_DIA, CHECK_HORARIOS

_MIGRATION = (
    Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0536_ml_agenda_envio.py"
)
_TABELAS = ("ml_agenda_envio", "ml_prazo_agenda")


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0536", _MIGRATION)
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
        "colunas": [tuple(r) for r in colunas],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


async def _existem(db, schema: str) -> set[str]:
    return {
        r[0]
        for r in (
            await db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = :s AND table_name IN ('ml_agenda_envio', "
                    "'ml_prazo_agenda')"
                ),
                {"s": schema},
            )
        ).all()
    }


@pytest.mark.asyncio
async def test_0536_cria_igual_ao_model_e_desce(db):
    mod = _carregar()
    assert mod.revision == "0536_ml_agenda_envio"
    assert mod.down_revision == "0535_pedido_cep_loja"
    assert (mod.CHECK_DIA, mod.CHECK_HORARIOS, mod.CHECK_CAMPO) == (
        CHECK_DIA,
        CHECK_HORARIOS,
        CHECK_CAMPO,
    )

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0536"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # A FK aponta para `integrations` do mesmo schema: no rascunho, só a PK basta.
    await db.execute(text(f'CREATE TABLE "{rascunho}".integrations (id uuid PRIMARY KEY)'))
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
        for tabela in _TABELAS:
            da_migration = await _catalogo(db, rascunho, tabela)
            assert da_migration["colunas"], f"a migration não criou {tabela}"
            assert da_migration == await _catalogo(db, modelo, tabela), tabela

        s = f'"{rascunho}"'
        conta = uuid.uuid4()
        await db.execute(text(f"INSERT INTO {s}.integrations (id) VALUES (:c)"), {"c": conta})
        ins_dia = (
            f"INSERT INTO {s}.ml_agenda_envio (id, integration_id, logistic_type, dia_semana,"
            " trabalha, vendido_ate, envie_ate, lida_em)"
            " VALUES (:id, :c, 'xd_drop_off', :d, :t, :v, :e, now())"
        )
        await db.execute(
            text(ins_dia),
            {"id": uuid.uuid4(), "c": conta, "d": 0, "t": True, "v": time(8), "e": time(13)},
        )
        await db.execute(
            text(ins_dia),
            {"id": uuid.uuid4(), "c": conta, "d": 5, "t": False, "v": None, "e": None},
        )
        await db.commit()
        mudou = (
            await db.execute(
                text(f"SELECT bool_and(mudou_em IS NOT NULL) FROM {s}.ml_agenda_envio")
            )
        ).scalar_one()
        assert mudou is True  # mudou_em = now() por padrão
        ruins = (
            {"d": 7, "t": False, "v": None, "e": None},  # dia fora de 0..6
            {"d": 1, "t": True, "v": time(8), "e": None},  # trabalha sem envie até
            {"d": 0, "t": True, "v": time(9), "e": time(13)},  # mesmo conta+tipo+dia
        )
        for ruim in ruins:
            with pytest.raises(IntegrityError):
                await db.execute(text(ins_dia), {"id": uuid.uuid4(), "c": conta, **ruim})
            await db.rollback()

        ins_prazo = (
            f"INSERT INTO {s}.ml_prazo_agenda (bling_id, integration_id, logistic_type,"
            " referencia, referencia_campo, prazo, vendido_ate, envie_ate)"
            " VALUES (:b, :c, 'xd_drop_off', now(), :campo, now(), '08:00', '13:00')"
        )
        await db.execute(text(ins_prazo), {"b": 1, "c": conta, "campo": "liberacao_etiqueta"})
        await db.commit()
        with pytest.raises(IntegrityError):  # campo fora da lista
            await db.execute(text(ins_prazo), {"b": 2, "c": conta, "campo": "sla"})
        await db.rollback()
        with pytest.raises(IntegrityError):  # um prazo por pedido
            await db.execute(text(ins_prazo), {"b": 1, "c": conta, "campo": "pagamento"})
        await db.rollback()
        # A conta que sai: a agenda vai junto (CASCADE); o prazo fica, sem a conta (SET NULL).
        await db.execute(text(f"DELETE FROM {s}.integrations"))
        await db.commit()
        assert (
            await db.execute(text(f"SELECT count(*) FROM {s}.ml_agenda_envio"))
        ).scalar_one() == 0
        assert (
            await db.execute(text(f"SELECT integration_id FROM {s}.ml_prazo_agenda"))
        ).scalar_one() is None

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert await _existem(db, rascunho) == set()
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _existem(db, rascunho) == set(_TABELAS)
    finally:
        mod.SCHEMA = "davinci"
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
