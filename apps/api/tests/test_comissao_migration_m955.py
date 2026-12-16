"""M-955 (15/12/2026): a migration 0664 — as três tabelas da Comissão, iguais às do model, com o
gatilho do Histórico só na foto, as travas, o que acontece ao excluir a conta e o downgrade."""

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
from sqlalchemy.exc import IntegrityError

from app.models import Base

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0664_comissao_pagamentos.py"
TABELAS = ("comissao_pagamentos", "comissao_pagamento_pedidos", "comissao_pendencias")
UUID_1, UUID_2, CONTA = (f"00000000-0000-0000-0000-00000000000{n}" for n in (1, 2, 3))


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0664", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0664_uma_ponta_e_so_as_tabelas_novas():
    mod = _carregar()
    assert mod.revision == "0664_comissao_pagamentos"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()
    anteriores = [r.revision for r in roteiro.iterate_revisions("0664_comissao_pagamentos", "base")]
    assert {"0658_equipes", "0661_equipes_fornecedor", "0662_equipes_comissao"} <= set(anteriores)

    subida = _MIGRATION.read_text(encoding="utf-8").split('"""', 2)[2].split("def downgrade")[0]
    assert "SET LOCAL lock_timeout" in subida
    assert not re.search(
        r"op\.(alter|add_column|drop|bulk)|ALTER TABLE|UPDATE \"|INSERT INTO", subida
    )


@pytest_asyncio.fixture
async def rascunho(db):
    schema, mod = f"{Base.metadata.schema}_m0664", _carregar()
    mod.SCHEMA = schema
    for comando in (
        f'DROP SCHEMA IF EXISTS "{schema}" CASCADE',
        f'CREATE SCHEMA "{schema}"',
        f'CREATE TABLE "{schema}".users (id uuid PRIMARY KEY)',
        f'CREATE TABLE "{schema}".financeiro_contas (id uuid PRIMARY KEY)',
        f'CREATE TABLE "{schema}".equipes (id int PRIMARY KEY)',
        f'CREATE FUNCTION "{schema}".historico_captura() RETURNS trigger LANGUAGE plpgsql '
        "AS $$ BEGIN RETURN NULL; END $$",
        f'INSERT INTO "{schema}".equipes VALUES (101), (102)',
        f"INSERT INTO \"{schema}\".financeiro_contas VALUES ('{CONTA}')",
    ):
        await db.execute(text(comando))
    await db.commit()

    def _passo(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    async def rodar(passo: str) -> None:
        try:
            await (await db.connection()).run_sync(_passo, passo)
        except Exception:
            await db.rollback()
            raise
        await db.commit()

    yield schema, rodar
    await db.rollback()
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
    await db.commit()


async def _estrutura(db, schema: str) -> dict[str, list]:
    p = {"s": schema, "t": list(TABELAS)}
    consultas = {
        "colunas": "SELECT table_name, column_name, udt_name, is_nullable, column_default,"
        " numeric_precision, numeric_scale, is_identity, identity_generation"
        " FROM information_schema.columns WHERE table_schema = :s AND table_name = ANY(:t)"
        " ORDER BY 1, 2",
        "travas": "SELECT c.conrelid::regclass::text, c.conname, pg_get_constraintdef(c.oid)"
        " FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid"
        " JOIN pg_namespace n ON n.oid = t.relnamespace"
        # As de NOT NULL (novas no Postgres 18) já estão nas colunas.
        " WHERE n.nspname = :s AND t.relname = ANY(:t) AND c.contype <> 'n' ORDER BY 1, 2",
        "indices": "SELECT tablename, indexname, indexdef FROM pg_indexes"
        " WHERE schemaname = :s AND tablename = ANY(:t) ORDER BY 1, 2",
    }
    return {
        nome: [
            tuple(re.sub(rf'"?{schema}"?\.', "", v) if isinstance(v, str) else v for v in linha)
            for linha in await db.execute(text(sql), p)
        ]
        for nome, sql in consultas.items()
    }


async def test_0664_sobe_igual_ao_model_e_com_o_gatilho_so_na_foto(db, rascunho):
    schema, rodar = rascunho
    await rodar("upgrade")
    da_migration = await _estrutura(db, schema)
    do_model = await _estrutura(db, Base.metadata.schema)
    for parte in ("colunas", "travas", "indices"):
        assert da_migration[parte] and da_migration[parte] == do_model[parte], parte
    assert {linha[0] for linha in da_migration["colunas"]} == set(TABELAS)
    gatilhos = await db.execute(
        text(
            "SELECT c.relname, t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = :s AND NOT t.tgisinternal"
        ),
        {"s": schema},
    )
    assert [tuple(g) for g in gatilhos] == [("comissao_pagamentos", "historico_captura")]
    await rodar("downgrade")
    assert await _estrutura(db, schema) == {"colunas": [], "travas": [], "indices": []}


def _foto(schema, id_=UUID_1, equipe=101, mes="2026-12-01", estorno="0", valor="4", conta="NULL"):
    return text(
        f'INSERT INTO "{schema}".comissao_pagamentos (id, equipe_id, competencia, faturamento,'
        " pedidos, sobrou, ads, custo, pct, comissao, estorno, valor, financeiro_conta_id) VALUES"
        f" ('{id_}', {equipe}, '{mes}', 1000, 1, 0, 0, 0, 0.4, 4, {estorno}, {valor}, {conta})"
    )


async def test_0664_travas_conta_excluida_e_downgrade(db, rascunho):
    schema, rodar = rascunho
    await rodar("upgrade")
    await db.execute(_foto(schema, conta=f"'{CONTA}'"))
    await db.execute(
        text(
            f'INSERT INTO "{schema}".comissao_pagamento_pedidos (pagamento_id, loja, bling_id,'
            f" total) VALUES ('{UUID_1}', gen_random_uuid(), 1, 1000)"
        )
    )
    await db.execute(
        text(f"INSERT INTO \"{schema}\".comissao_pendencias VALUES (102, '2026-12-01', 3)")
    )
    await db.commit()
    for campos, trava in (
        ({}, "uq_comissao_pagamentos_equipe_id_competencia"),
        ({"equipe": 102, "mes": "2026-12-02"}, "ck_comissao_pagamentos_competencia_dia_1"),
        ({"equipe": 102, "estorno": "-1", "valor": "5"}, "ck_comissao_pagamentos_estorno_positivo"),
        ({"equipe": 102, "valor": "3"}, "ck_comissao_pagamentos_valor_da_conta"),
        ({"equipe": 102, "conta": f"'{CONTA}'"}, "uq_comissao_pagamentos_financeiro_conta_id"),
        ({"equipe": 999}, "fk_comissao_pagamentos_equipe_id_equipes"),
    ):
        with pytest.raises(IntegrityError, match=trava):
            await db.execute(_foto(schema, id_=UUID_2, **campos))
        await db.rollback()
    # Equipe com comissão não sai; a que só tem a contagem diária, sim.
    with pytest.raises(IntegrityError, match="fk_comissao_pagamentos_equipe_id_equipes"):
        await db.execute(text(f'DELETE FROM "{schema}".equipes WHERE id = 101'))
    await db.rollback()
    await db.execute(text(f'DELETE FROM "{schema}".equipes WHERE id = 102'))
    await db.execute(text(f'DELETE FROM "{schema}".financeiro_contas'))
    await db.commit()
    foto = await db.execute(
        text(f'SELECT financeiro_conta_id, valor FROM "{schema}".comissao_pagamentos')
    )
    assert [tuple(f) for f in foto] == [(None, 4)]
    with pytest.raises(RuntimeError, match="1 comissão"):
        await rodar("downgrade")
    await db.execute(text(f'DELETE FROM "{schema}".comissao_pagamentos'))
    await db.commit()
    resto = await db.scalar(text(f'SELECT count(*) FROM "{schema}".comissao_pagamento_pedidos'))
    assert resto == 0
    await rodar("downgrade")
