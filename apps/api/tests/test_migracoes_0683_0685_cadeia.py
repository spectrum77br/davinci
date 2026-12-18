"""As migrações da Prévia 177, Fase 1 (17/12/2026) sobem e descem JUNTAS, numa transação só, como o
alembic de verdade faz na publicação (alembic/env.py: um `begin_transaction` para todas):
0683 (store_info.codigo_vinculo, M-1005) → 0684 (pedido_situacao_local, M-1011) → 0685
(pedido_nota_linha, M-1012). Cada uma já tem o seu teste de subir, descer e subir; aqui é a cadeia.
Só dados falsos.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from app.models import StoreInfo, UserRole
from app.models.base import Base

pytestmark = pytest.mark.asyncio

VERSOES = Path(__file__).parents[1] / "alembic/versions"
CADEIA = (
    ("0683_store_info_codigo_vinculo", "0697_devolucao_sem_troca_sku"),
    ("0684_pedido_situacao_local", "0683_store_info_codigo_vinculo"),
    ("0685_pedido_nota_linha", "0684_pedido_situacao_local"),
)


def _carregar(nome: str):
    spec = importlib.util.spec_from_file_location(f"m{nome[:4]}_cadeia", VERSOES / f"{nome}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = Base.metadata.schema
    return mod


async def _numa_transacao(db, passos) -> None:
    def rodar(conexao):
        with Operations.context(MigrationContext.configure(conexao)):
            for mod, passo in passos:
                getattr(mod, passo)()

    await (await db.connection()).run_sync(rodar)
    await db.commit()


async def _o_que_existe(db) -> tuple:
    s = Base.metadata.schema
    coluna = await db.scalar(
        text(
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'store_info' AND column_name = 'codigo_vinculo'"
        ),
        {"s": s},
    )
    tabelas = [
        await db.scalar(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f'"{s}".{t}'})
        for t in ("pedido_situacao_local", "pedido_nota_linha")
    ]
    return (coluna == 1, *tabelas)


async def test_as_tres_sobem_e_descem_juntas_numa_transacao(db, make_user):
    mods = [_carregar(nome) for nome, _ in CADEIA]
    assert [(m.revision, m.down_revision) for m in mods] == list(CADEIA)
    dono = await make_user(role=UserRole.ADMIN)
    for n in range(2):
        db.add(StoreInfo(user_id=dono.id, platform="shopee", account_name=f"cadeia-{n}"))
    await db.commit()
    assert await _o_que_existe(db) == (True, True, True)
    # Desce as três (da última para a primeira), numa transação.
    await _numa_transacao(db, [(m, "downgrade") for m in reversed(mods)])
    try:
        assert await _o_que_existe(db) == (False, False, False)
    finally:
        # Sobe as três, numa transação, como a publicação.
        await _numa_transacao(db, [(m, "upgrade") for m in mods])
    assert await _o_que_existe(db) == (True, True, True)
    numeros = (
        await db.scalars(
            select(StoreInfo.codigo_vinculo).where(StoreInfo.account_name.like("cadeia-%"))
        )
    ).all()
    assert len(numeros) == 2 and len(set(numeros)) == 2 and None not in numeros
    for tabela in ("pedido_situacao_local", "pedido_nota_linha"):
        assert await db.scalar(text(f"SELECT count(*) FROM {tabela}")) == 0  # noqa: S608
