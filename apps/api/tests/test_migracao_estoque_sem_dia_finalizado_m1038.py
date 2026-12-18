"""A 0696 (M-1038) rodada de verdade: sai a tabela `estoque_dia_finalizado` e as colunas
`origem`, `saldo_fisico`, `saldo_virtual` e `product_name` de `stock_movements`; a volta recria
tudo vazio. O resto de `stock_movements` (e o que já está gravado nele) não muda.
"""

# ruff: noqa: S608  (o schema é o de teste, constante)

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from app.models import Base, StockMovement

_MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "0696_estoque_sem_dia_finalizado.py"
)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0696", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = Base.metadata.schema
    return mod


async def _rodar(db, passo: str) -> None:
    mod = _carregar()

    def _executar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    conn = await db.connection()
    await conn.run_sync(_executar)
    await db.commit()


async def _colunas(db) -> set[str]:
    rows = await db.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = :s AND table_name = 'stock_movements'"
        ),
        {"s": Base.metadata.schema},
    )
    return {r[0] for r in rows}


async def _tem_tabela(db) -> bool:
    return bool(
        await db.scalar(
            text(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema = :s AND table_name = 'estoque_dia_finalizado'"
            ),
            {"s": Base.metadata.schema},
        )
    )


def test_cabeca_da_migracao():
    mod = _carregar()
    assert mod.revision == "0696_estoque_sem_dia_finalizado"
    assert mod.down_revision == "0695_reembolso_sem_operacao"


@pytest.mark.asyncio
async def test_0696_apaga_a_tabela_e_as_4_colunas_e_a_volta_recria_vazias(db):
    db.add(StockMovement(
        bling_product_id=1696, sku="mig.sa", date=datetime(2026, 12, 17, 12, tzinfo=UTC),
        tipo="S", quantidade=2, observacao="fica",
    ))
    await db.commit()

    quatro = {"origem", "saldo_fisico", "saldo_virtual", "product_name"}
    # O schema de teste nasce do model novo: nem a tabela nem as 4 colunas existem.
    assert not await _tem_tabela(db)
    assert not (await _colunas(db)) & quatro

    await db.rollback()
    await _rodar(db, "downgrade")
    try:
        assert await _tem_tabela(db)
        assert quatro <= await _colunas(db)
        assert await db.scalar(
            text(f'SELECT count(*) FROM "{Base.metadata.schema}".estoque_dia_finalizado')
        ) == 0
        await db.execute(
            text(f'INSERT INTO "{Base.metadata.schema}".estoque_dia_finalizado (data) VALUES (:d)'),
            {"d": datetime(2026, 12, 1).date()},
        )
        await db.execute(text(
            f'UPDATE "{Base.metadata.schema}".stock_movements '
            "SET origem = 'manual-note', saldo_fisico = 9, saldo_virtual = 7, product_name = 'x' "
            "WHERE sku = 'mig.sa'"
        ))
        await db.commit()
    finally:
        await db.rollback()
        await _rodar(db, "upgrade")

    assert not await _tem_tabela(db)
    assert not (await _colunas(db)) & quatro
    mov = (
        await db.execute(select(StockMovement).where(StockMovement.sku == "mig.sa"))
    ).scalar_one()
    assert (mov.tipo, mov.quantidade, mov.observacao) == ("S", 2, "fica")
