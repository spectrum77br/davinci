"""M-947 (Prévia 165 C, 15/12/2026): a Comissão (%) da equipe — a migration 0662, com a carga das
três do dono, e o nome no Histórico. As rotas estão em tests/test_equipes_cadastro.py."""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.historico import nomes
from app.models import Base

_RAIZ = Path(__file__).resolve().parent.parent


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0662", _RAIZ / "alembic/versions/0662_equipes_comissao.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _passo(db, mod, nome):
    def _rodar(conn):
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def _estrutura(db, schema) -> tuple[list, list]:
    """A coluna e o CHECK da Comissão em `equipes`."""
    p = {"s": schema}
    coluna = await db.execute(
        text(
            "SELECT udt_name, is_nullable, column_default, numeric_precision, numeric_scale"
            " FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'equipes' AND column_name = 'comissao_pct'"
        ),
        p,
    )
    check = await db.execute(
        text(
            "SELECT c.conname, pg_get_constraintdef(c.oid), c.convalidated FROM pg_constraint c"
            " JOIN pg_namespace n ON n.oid = c.connamespace WHERE n.nspname = :s"
            " AND c.conname LIKE '%equipes_comissao%'"
        ),
        p,
    )
    return [tuple(x) for x in coluna], [tuple(x) for x in check]


async def test_migration_0662_sobe_igual_ao_model_grava_as_tres_e_desce(db, capsys):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == ("0662_equipes_comissao", "0661_equipes_fornecedor")
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    modelo = Base.metadata.schema
    r = f"{modelo}_m0662"
    for comando in (
        f'DROP SCHEMA IF EXISTS "{r}" CASCADE',
        f'CREATE SCHEMA "{r}"',
        f'CREATE TABLE "{r}".equipes (id int PRIMARY KEY, numero int NOT NULL, nome text,'
        " atualizado_em timestamptz NOT NULL DEFAULT '2026-01-01')",
        # A 1 com outro nome (a carga é pelo número), a 4 fora da carga e a 3 faltando.
        f'INSERT INTO "{r}".equipes (id, numero, nome) VALUES'
        " (101, 1, 'Londres'), (102, 2, 'Equipe 2'), (104, 4, 'Equipe 3')",
    ):
        await db.execute(text(comando))
    await db.commit()
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        coluna, check = await _estrutura(db, r)
        assert (coluna, check) == await _estrutura(db, modelo)
        assert coluna == [("numeric", "YES", None, 5, 2)]
        assert [c[0] for c in check] == ["ck_equipes_comissao_pct"]
        linhas = text(
            f"SELECT numero, comissao_pct, atualizado_em > '2026-06-01' FROM \"{r}\".equipes"
            " ORDER BY numero"
        )
        # Número 3 que não existe não é criado, e a que se chama "Equipe 3" não ganha a dele.
        assert [tuple(x) for x in await db.execute(linhas)] == [
            (1, Decimal("0.40"), True),
            (2, Decimal("0.40"), True),
            (4, None, False),
        ]
        saida = capsys.readouterr().out
        assert "Londres (número 1): comissão 0,40%" in saida
        assert "a equipe de número 3 não existe: comissão não gravada" in saida
        for valor in ("-1", "100.01"):
            with pytest.raises(IntegrityError, match="ck_equipes_comissao_pct"):
                await db.execute(text(f'UPDATE "{r}".equipes SET comissao_pct = {valor}'))
            await db.rollback()
        for valor in ("0", "100"):
            await db.execute(text(f'UPDATE "{r}".equipes SET comissao_pct = {valor}'))
        await db.rollback()
        await _passo(db, mod, "downgrade")
        assert await _estrutura(db, r) == ([], [])
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".equipes')) == 3
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


def test_a_carga_e_a_do_dono():
    """15/12/2026: "A equipe 1 e 2 recebem 0,4% de comissão. A equipe 3 recebe 1% de comissão."."""
    assert {n: Decimal(v) for n, v in _carregar().CARGA} == {
        1: Decimal("0.4"),
        2: Decimal("0.4"),
        3: Decimal(1),
    }


def test_o_historico_tem_o_nome_da_comissao():
    assert nomes.nome_campo("comissao_pct") == "Comissão (%)"
