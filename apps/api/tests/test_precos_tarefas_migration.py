"""A 0542 cria as Tarefas e o Resumo da Tabela de Preços igual ao model (M-218/M-221, 01/12/2026).

O conftest monta o schema de teste pelo `create_all` do model, nunca pela migration. Aqui a
migration roda de verdade num schema rascunho (com só o que ela toca de fora: users, segments,
pricing_accounts, o enum alert_type e alerts) e o catálogo das duas tabelas — colunas,
constraints e índices — tem de sair igual ao do model. Confere também o valor novo do
alert_type, a permissão `tabela_precos_tarefas` (view) para quem já via a Tabela de Preços, e o
downgrade (permissão, alertas do tipo novo e tabelas saem) e o upgrade de novo.

Em cima da 0542 roda a 0554 (M-345, 03/12/2026: o dia da semana da tarefa 1x por semana) e a
0574 (M-504, 05/12/2026: a cobrança "nenhuma" e o Informativo): o model é o das três juntas. A
0554 sozinha (coluna, CHECK, sobe e desce) fica em `test_precos_tarefas_semanal_migration.py`; a
0574, em `test_precos_tarefas_informativo_migration.py`. M-718 (10/12/2026): por cima, a 0608 (a
área das tarefas e do Resumo); ela sozinha fica em `test_gerentes_area_m718.py`. M-722
(10/12/2026): e a 0609 (a tarefa da Marketing, sem centro, com marcas e redes); ela sozinha fica em
`test_gerentes_marketing_m722.py`. M-728 (10/12/2026): e a 0612 (a tarefa da Contas: centros do
cadastro, o Agente e os CHECKs `so_na_contas` e `contas_observacao`); ela sozinha fica em
`test_gerentes_contas_m728.py`. M-801 (11/12/2026): e a 0625 (as áreas Valuation e Compras nos 3
CHECKs de área e de centro); ela sozinha fica em `test_gerentes_valuation_compras_m801.py`.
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
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Base

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0542_precos_tarefas_resumo.py"
_MIGRATION_SEMANAL = _RAIZ / "alembic" / "versions" / "0554_precos_tarefas_semanal.py"
_MIGRATION_INFORMATIVO = _RAIZ / "alembic" / "versions" / "0574_pricing_tarefa_informativo.py"
_MIGRATION_AREA = _RAIZ / "alembic" / "versions" / "0608_pricing_tarefas_area.py"
_MIGRATION_MKT = _RAIZ / "alembic" / "versions" / "0609_pricing_tarefas_marketing.py"
_MIGRATION_CONTAS = _RAIZ / "alembic" / "versions" / "0612_pricing_tarefas_contas.py"
_MIGRATION_VAL_COMPRAS = (
    _RAIZ / "alembic" / "versions" / "0625_pricing_tarefas_valuation_compras.py"
)
# M-825 (13/12/2026): a área 'juridico' nas regras das Tarefas e do Resumo.
_MIGRATION_JURIDICO = _RAIZ / "alembic" / "versions" / "0632_pricing_tarefas_juridico.py"
# M-828/M-830 (13/12/2026): a Melhoria da equipe no Resumo e a área 'chamados'.
_MIGRATION_MELHORIA_EQUIPE = (
    _RAIZ / "alembic" / "versions" / "0638_pricing_resumo_melhoria_equipe.py"
)
TABELAS = ("pricing_tarefas", "pricing_tarefas_resumo")
# Os valores do alert_type antes da 0542 (produção, 01/12/2026).
ALERTAS_ANTES = (
    "low_stock",
    "sync_failure",
    "listing_banned",
    "requires_review",
    "daily_sync_completed",
    "token_expiring",
    "generic",
    "tarefa_atribuida",
)
VER = '{"view": true, "edit": false, "delete": false}'
TUDO = '{"view": true, "edit": true, "delete": false}'


def _carregar(caminho: Path = _MIGRATION):
    spec = importlib.util.spec_from_file_location(f"migration_{caminho.stem[:4]}", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db: AsyncSession, schema: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT table_name, column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns "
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
        "colunas": [tuple(r[:4]) + (limpo(r[4]),) for r in colunas],
        "constraints": [(r[0], r[1], r[2], limpo(r[3])) for r in constraints],
        "indices": [(r[0], r[1], limpo(r[2])) for r in indices],
    }


async def _permissoes(db: AsyncSession, schema: str) -> dict[str, dict | None]:
    rows = (
        await db.execute(
            text(
                f"SELECT email, permissions -> 'tabela_precos_tarefas' "
                f'FROM "{schema}".users ORDER BY email'
            )
        )
    ).all()
    return {r[0]: r[1] for r in rows}


def test_0542_e_a_unica_ponta_depois_da_0541():
    mod = _carregar()
    assert mod.revision == "0542_precos_tarefas_resumo"
    assert mod.down_revision == "0541_etiqueta_rastreio_impresso"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    # Uma ponta só (com duas, o `alembic upgrade head` do deploy recusa).
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()
    corrente = {r.revision for r in roteiro.walk_revisions("base", roteiro.get_heads()[0])}
    assert "0542_precos_tarefas_resumo" in corrente
    assert list(mod.VEZES_POR_DIA) == [1, 2, 3, 4, 6, 8, 12, 24]
    from app.models.pricing_tarefa import MODOS_RESUMO, TIPOS_COBRANCA, VEZES_POR_DIA

    assert mod.VEZES_POR_DIA == VEZES_POR_DIA
    # M-504 (0574): a cobrança ganhou "nenhuma"; o `modo` do Resumo continua com os 3 da 0542.
    assert mod.TIPOS_COBRANCA == MODOS_RESUMO
    assert TIPOS_COBRANCA == (*mod.TIPOS_COBRANCA, "nenhuma")


async def _agente_so_todos(db: AsyncSession, schema: str) -> None:
    """M-1099 (18/12/2026): a 0700 (que precisa do cadastro Financeiro, fora deste rascunho) troca o
    CHECK do Agente da tarefa para só "todos"; aqui, só essa troca, igual à dela."""
    tabela = f'"{schema}".pricing_tarefas'
    await db.execute(text(f"ALTER TABLE {tabela} DROP CONSTRAINT ck_pricing_tarefas_agente_tipo"))
    await db.execute(
        text(
            f"ALTER TABLE {tabela} ADD CONSTRAINT ck_pricing_tarefas_agente_tipo"
            " CHECK (agente_tipo = 'todos')"
        )
    )
    await db.commit()


@pytest.mark.asyncio
async def test_0542_cria_igual_ao_model_libera_a_aba_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0542"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # Só o que a 0542 toca fora das tabelas dela (na produção role é enum; aqui texto).
    valores = ", ".join(f"'{v}'" for v in ALERTAS_ANTES)
    for ddl in (
        f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), '
        "name text, email text UNIQUE, role text NOT NULL, permissions jsonb)",
        f'CREATE TABLE "{rascunho}".segments (id uuid PRIMARY KEY)',
        f'CREATE TABLE "{rascunho}".pricing_accounts (id uuid PRIMARY KEY)',
        f'CREATE TYPE "{rascunho}".alert_type AS ENUM ({valores})',
        f'CREATE TABLE "{rascunho}".alerts (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), '
        f'type "{rascunho}".alert_type NOT NULL, dedupe_key text)',
    ):
        await db.execute(text(ddl))
    pessoas = {
        "vendedor@x": ("user", f'{{"tabela_precos": {TUDO}}}'),
        "so_ver@x": ("user", f'{{"tabela_precos": {VER}, "margem": {VER}}}'),
        "ja_tinha@x": (
            "user",
            f'{{"tabela_precos": {VER}, "tabela_precos_tarefas": {TUDO}}}',
        ),
        "admin@x": ("admin", f'{{"tabela_precos": {VER}}}'),
        "sem_tabela@x": ("user", f'{{"margem": {VER}}}'),
        "sem_view@x": ("user", '{"tabela_precos": {"view": false}}'),
        "nada@x": ("user", None),
    }
    for email, (role, perms) in pessoas.items():
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".users (name, email, role, permissions) '
                "VALUES (:e, :e, :r, CAST(:p AS jsonb))"
            ),
            {"e": email, "r": role, "p": perms},
        )
    await db.execute(text(f"INSERT INTO \"{rascunho}\".alerts (type) VALUES ('generic')"))
    await db.commit()

    semanal = _carregar(_MIGRATION_SEMANAL)
    informativo = _carregar(_MIGRATION_INFORMATIVO)
    area = _carregar(_MIGRATION_AREA)
    mkt = _carregar(_MIGRATION_MKT)
    contas = _carregar(_MIGRATION_CONTAS)
    val_compras = _carregar(_MIGRATION_VAL_COMPRAS)
    juridico = _carregar(_MIGRATION_JURIDICO)
    melhoria_equipe = _carregar(_MIGRATION_MELHORIA_EQUIPE)

    def _rodar(conn, passo: str, modulos=(mod,)) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            for m in modulos:
                getattr(m, passo)()

    mod.SCHEMA = rascunho
    semanal.SCHEMA = rascunho
    informativo.SCHEMA = rascunho
    area.SCHEMA = rascunho
    mkt.SCHEMA = rascunho
    contas.SCHEMA = rascunho
    val_compras.SCHEMA = rascunho
    juridico.SCHEMA = rascunho
    melhoria_equipe.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(
            _rodar,
            "upgrade",
            (
                mod,
                semanal,
                informativo,
                area,
                mkt,
                contas,
                val_compras,
                juridico,
                melhoria_equipe,
            ),
        )
        await db.commit()
        await _agente_so_todos(db, rascunho)

        da_migration = await _catalogo(db, rascunho)
        assert da_migration["colunas"], "a migration não criou as tabelas"
        assert da_migration == await _catalogo(db, modelo)

        valores_depois = (
            await db.execute(text(f'SELECT enum_range(NULL::"{rascunho}".alert_type)::text[]'))
        ).scalar_one()
        assert valores_depois == [*ALERTAS_ANTES, "tabela_precos_melhoria"]

        ver = {"view": True, "edit": False, "delete": False}
        assert await _permissoes(db, rascunho) == {
            "admin@x": None,
            "ja_tinha@x": {"view": True, "edit": True, "delete": False},  # não mexe
            "nada@x": None,
            "sem_tabela@x": None,
            "sem_view@x": None,
            "so_ver@x": ver,
            "vendedor@x": ver,
        }
        # O resto do JSON fica como estava.
        margem = (
            await db.execute(
                text(
                    f"SELECT permissions -> 'margem' FROM \"{rascunho}\".users "
                    "WHERE email = 'so_ver@x'"
                )
            )
        ).scalar_one()
        assert margem == {"view": True, "edit": False, "delete": False}

        # O tipo novo de alerta grava (o valor já foi confirmado no commit do upgrade).
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".alerts (type, dedupe_key) '
                "VALUES ('tabela_precos_melhoria', 'precos_resumo:x')"
            )
        )
        await db.commit()

        conn = await db.connection()
        await conn.run_sync(
            _rodar,
            "downgrade",
            (
                melhoria_equipe,
                juridico,
                val_compras,
                contas,
                mkt,
                area,
                informativo,
                semanal,
                mod,
            ),
        )
        await db.commit()
        assert (await _catalogo(db, rascunho))["colunas"] == []
        assert all(v is None for v in (await _permissoes(db, rascunho)).values())
        tipos = (
            (await db.execute(text(f'SELECT type::text FROM "{rascunho}".alerts'))).scalars().all()
        )
        assert tipos == ["generic"]

        conn = await db.connection()
        await conn.run_sync(
            _rodar,
            "upgrade",
            (
                mod,
                semanal,
                informativo,
                area,
                mkt,
                contas,
                val_compras,
                juridico,
                melhoria_equipe,
            ),
        )
        await db.commit()
        await _agente_so_todos(db, rascunho)
        assert await _catalogo(db, rascunho) == await _catalogo(db, modelo)
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
