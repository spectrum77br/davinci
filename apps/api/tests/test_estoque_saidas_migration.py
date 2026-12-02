"""A 0547 cria a tabela da "Saída" do painel de estoque (M-252) igual ao model.

O conftest monta o schema de teste pelo `create_all` do model, nunca pela migration. Aqui a
migration roda de verdade num schema rascunho e o catálogo — colunas, defaults, constraints e
índices — tem de sair igual ao do model; depois desce (a tabela e a sequência saem) e sobe de
novo. Encadeada na 0546 (a última do main), uma ponta só no alembic.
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

_MIGRATION = (
    Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0547_estoque_saidas.py"
)
TABELAS = ("estoque_saidas",)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0547", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db, schema: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT table_name, column_name, udt_name, character_maximum_length, "
                "is_nullable, column_default FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = ANY(:t) "
                "ORDER BY table_name, column_name"
            ),
            {"s": schema, "t": list(TABELAS)},
        )
    ).all()
    constraints = (
        await db.execute(
            text(
                "SELECT cl.relname, co.conname, co.contype::text, pg_get_constraintdef(co.oid) "
                "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = ANY(:t) ORDER BY cl.relname, co.conname"
            ),
            {"s": schema, "t": list(TABELAS)},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT tablename, indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = ANY(:t) ORDER BY tablename, indexname"
            ),
            {"s": schema, "t": list(TABELAS)},
        )
    ).all()
    return {
        "colunas": [tuple(r[:5]) + (limpo(r[5]),) for r in colunas],
        "constraints": [(r[0], r[1], r[2], limpo(r[3])) for r in constraints],
        "indices": [(r[0], r[1], limpo(r[2])) for r in indices],
    }


@pytest.mark.asyncio
async def test_0547_cria_igual_ao_model_e_desce(db):
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from app.models import Base

    mod = _carregar()
    assert mod.revision == "0547_estoque_saidas"
    assert mod.down_revision == "0546_produto_modelo_fabricante"
    raiz = Path(__file__).resolve().parent.parent
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0547"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # A FK aponta para users: basta a chave.
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY)'))
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    s = rascunho
    colunas = "id, idem_key, sku, bling_product_id, quantidade, criado_por_nome"
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        da_migration = await _catalogo(db, rascunho)
        do_model = await _catalogo(db, modelo)
        assert da_migration["colunas"], "a migration não criou a tabela"
        assert da_migration == do_model

        # numero vem da sequência PRÓPRIA; status começa pendente.
        linhas = [
            (
                await db.execute(
                    text(
                        f'INSERT INTO "{s}".estoque_saidas ({colunas}) VALUES '
                        "(gen_random_uuid(), :k, 'z2825', 1, 1, 'harry potter') "
                        "RETURNING numero, status, custo"
                    ),
                    {"k": k},
                )
            ).one()
            for k in ("chave-a", "chave-b")
        ]
        assert linhas[1][0] == linhas[0][0] + 1
        assert [(x[1], x[2]) for x in linhas] == [("pendente", None)] * 2
        await db.commit()
        for sql, nome in (
            (
                f'INSERT INTO "{s}".estoque_saidas ({colunas}) VALUES '
                "(gen_random_uuid(), 'chave-c', 'x', 1, 100001, 'h')",
                "ck_estoque_saidas_quantidade",
            ),
            (
                f'INSERT INTO "{s}".estoque_saidas ({colunas}, status) VALUES '
                "(gen_random_uuid(), 'chave-d', 'x', 1, 1, 'h', 'conferindo')",
                "ck_estoque_saidas_status",
            ),
            (
                f'INSERT INTO "{s}".estoque_saidas ({colunas}) VALUES '
                "(gen_random_uuid(), 'chave-a', 'x', 1, 1, 'h')",
                "uq_estoque_saidas_idem_key",
            ),
            (
                f'INSERT INTO "{s}".estoque_saidas (id, idem_key, sku, bling_product_id, '
                "quantidade) VALUES (gen_random_uuid(), 'chave-e', 'x', 1, 1)",
                "criado_por_nome",
            ),
        ):
            with pytest.raises(IntegrityError, match=nome):
                await db.execute(text(sql))
            await db.rollback()

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert (await _catalogo(db, rascunho))["colunas"] == []
        sobrou = (
            await db.execute(
                text(
                    "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = :s AND c.relkind = 'S'"
                ),
                {"s": rascunho},
            )
        ).scalar_one()
        assert sobrou == 0

        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _catalogo(db, rascunho) == do_model
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
