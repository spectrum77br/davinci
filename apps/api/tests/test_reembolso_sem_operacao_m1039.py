"""M-1039 (17/12/2026): sai a coluna refunds.operacao (a "Operação" do Reembolso antigo).

- a migration 0695 (filha da 0694) apaga a coluna; o downgrade traz de volta, vazia;
- o model não tem mais o campo; a tabela refunds e as outras colunas ficam;
- a "operacao" das outras tabelas (Histórico) não muda.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.models import Base, Refund

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0695_reembolso_sem_operacao.py"
FICAM = {"pedido_bling", "conta", "tipo", "prejuizo", "reembolso", "chamado", "chamado_url",
         "chamado_resolvido", "conferido", "observacao", "created_by"}


def _carregar(schema: str):
    spec = importlib.util.spec_from_file_location("migration_0695", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = schema
    return mod


async def _rodar(db, passo: str) -> None:
    mod = _carregar(Base.metadata.schema)

    def _executar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    conn = await db.connection()
    await conn.run_sync(_executar)
    await db.commit()


async def _colunas(db, tabela: str) -> set[str]:
    r = await db.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = :s AND table_name = :t"
        ),
        {"s": Base.metadata.schema, "t": tabela},
    )
    return set(r.scalars().all())


def test_uma_head_so_e_a_0695_filha_da_0694():
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1
    rev = roteiro.get_revision("0695_reembolso_sem_operacao")
    assert rev.down_revision == "0694_produtos_sem_observacao"


def test_o_model_nao_tem_mais_a_operacao():
    colunas = set(Refund.__table__.columns.keys())
    assert "operacao" not in colunas
    assert FICAM <= colunas, sorted(FICAM - colunas)


@pytest.mark.asyncio
async def test_migration_apaga_e_o_downgrade_traz_vazia(db):
    antes = await _colunas(db, "refunds")
    assert "operacao" not in antes
    historico = await _colunas(db, "historico_alteracao")
    await db.rollback()
    await _rodar(db, "downgrade")
    try:
        assert "operacao" in await _colunas(db, "refunds")
        cheias = (
            await db.execute(
                text(
                    f'SELECT count(*) FROM "{Base.metadata.schema}".refunds '  # noqa: S608
                    "WHERE operacao IS NOT NULL"
                )
            )
        ).scalar_one()
        assert cheias == 0
    finally:
        await db.rollback()
        await _rodar(db, "upgrade")
    assert await _colunas(db, "refunds") == antes
    # A "operacao" do Histórico (outra tabela) não foi tocada.
    assert await _colunas(db, "historico_alteracao") == historico
