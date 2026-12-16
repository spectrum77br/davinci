"""M-966 (16/12/2026): a migration 0674 — o índice da primeira alteração no lugar do de antes, igual
ao do model, sem mudar nenhuma linha, e o downgrade."""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models import Base

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0674_historico_primeira_alteracao.py"
NOVO, ANTES = "ix_historico_alteracao_primeira", "ix_historico_alteracao_req"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0674", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0674_uma_ponta_e_so_o_indice():
    mod = _carregar()
    assert mod.revision == "0674_historico_primeira_alteracao"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()
    anteriores = [r.revision for r in roteiro.iterate_revisions(mod.revision, "base")]
    assert {"0331_historico", "0669_fim_da_trava_de_video"} <= set(anteriores)
    codigo = _MIGRATION.read_text(encoding="utf-8").split('"""', 2)[2]
    assert codigo.count("SET LOCAL lock_timeout") == 2
    assert set(re.findall(r"op\.(\w+)\(", codigo)) == {"execute", "create_index", "drop_index"}


@pytest_asyncio.fixture
async def rascunho(db):
    schema, mod = f"{Base.metadata.schema}_m0674", _carregar()
    mod.SCHEMA = schema
    for comando in (
        f'DROP SCHEMA IF EXISTS "{schema}" CASCADE',
        f'CREATE SCHEMA "{schema}"',
        f'CREATE TABLE "{schema}".historico_alteracao'
        " (id bigserial PRIMARY KEY, req_id uuid, operacao text, tabela text)",
        f'CREATE INDEX {ANTES} ON "{schema}".historico_alteracao (req_id)',
        f'INSERT INTO "{schema}".historico_alteracao (req_id, operacao, tabela)'
        " VALUES (gen_random_uuid(), 'U', 'bancos')",
    ):
        await db.execute(text(comando))
    await db.commit()

    def _passo(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    async def rodar(passo: str) -> None:
        conn = await db.connection()
        await conn.run_sync(_passo, passo)
        await db.commit()

    yield schema, rodar
    await db.rollback()
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
    await db.commit()


async def _indices(db, schema: str) -> dict[str, str]:
    linhas = await db.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes"
            " WHERE schemaname = :s AND tablename = 'historico_alteracao'"
        ),
        {"s": schema},
    )
    return {nome: re.sub(r'"?\w+"?\.historico_alteracao', "T", como) for nome, como in linhas}


@pytest.mark.asyncio
async def test_0674_troca_o_indice_e_volta(db, rascunho):
    schema, rodar = rascunho
    antes = await _indices(db, schema)
    assert ANTES in antes

    await rodar("upgrade")
    depois = await _indices(db, schema)
    assert ANTES not in depois
    assert depois[NOVO].endswith("(req_id, id) INCLUDE (operacao, tabela)")
    do_model = await _indices(db, Base.metadata.schema)  # as tabelas do teste vêm do model
    assert do_model[NOVO] == depois[NOVO]
    assert ANTES not in do_model
    quantas = text(f'SELECT count(*) FROM "{schema}".historico_alteracao')
    assert (await db.execute(quantas)).scalar_one() == 1

    await rodar("downgrade")
    assert await _indices(db, schema) == antes
