# ruff: noqa: S608 — o schema de rascunho é o do teste (conftest), não do usuário.
"""M-549 (06/12/2026), revisão de segurança dos dados: a regra mexe sozinha no Vendas da produção a
cada 5 min, então os caminhos em que ela poderia errar sem ninguém ver:

  * o ERP manda um código com uma situação que não conhecemos: o código entra como DESCONHECIDO
    (não sai da soma — sair faria o número parecer sem peça e o Vendas desligaria);
  * duas rodadas ao mesmo tempo (o cron atrasado e o seguinte, dois workers): a segunda espera a
    trava da linha da primeira e não grava nada por cima — um desligamento e um Histórico por
    número;
  * a migration 0586 com `produto_regras` presa por uma leitura longa: desiste em 5 s (o
    lock_timeout) em vez de travar a tabela para todo mundo atrás dela.
Dados FALSOS: a cena da queima (tests/test_vendas_queima_m549).
"""

from __future__ import annotations

import asyncio
import time
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as app_db
from app.models import Base
from app.services import disponivel_erp as derp
from app.services import vendas_queima as queima
from tests import test_vendas_queima_m549 as q

# As fixtures da M-526 e da cena da queima (as autouse — redis_falso e fila — precisam vir junto).
cena, carregada, redis_falso, fila, queima_cena = (
    q.cena,
    q.carregada,
    q.redis_falso,
    q.fila,
    q.queima_cena,
)


# ================================================================ a resposta do ERP


def test_situacao_que_nao_conhecemos_entra_como_desconhecida_e_nao_sai_da_soma():
    saldos = derp.ler_resposta(
        {
            "situacoes": "todas",
            "produtos": [
                {"sku": "z2950.ci", "situacao": "active", "kit": False, "disponivel": "0"},
                # Uma situação nova do ERP (ou sem situação): o saldo não decide nada.
                {"sku": "z2950.sp", "situacao": "rascunho", "kit": False, "disponivel": "3"},
                {"sku": "z2951.ci", "situacao": "active", "kit": False, "disponivel": "2"},
                {"sku": "z2951.sp", "kit": False, "disponivel": "x"},
                {"sku": "z2952.ci", "situacao": "deleted", "kit": False, "disponivel": "4"},
            ],
        }
    )
    assert saldos == [
        derp.SaldoCodigo("z2950.ci", False, True, Decimal(0)),
        derp.SaldoCodigo("z2950.sp", False, False, None),
        derp.SaldoCodigo("z2951.ci", False, True, Decimal(2)),
        derp.SaldoCodigo("z2951.sp", False, False, None),
    ]
    d = derp.por_numero(saldos, q.TAGS)
    assert d["z2950"].total is None, "0 + desconhecido: não desliga"
    assert d["z2951"].total == 2, "2 + desconhecido: conta > 0"
    assert "z2952" not in d, "o excluído fica fora"
    plano = queima.decidir([q._n("z2950", False), q._n("z2951", False)], d)
    assert plano.trocas == []
    assert plano.desconhecidos == ["z2950: Disponível desconhecido (z2950.ci 0 + z2950.sp — = —)"]


# ================================================================ duas rodadas ao mesmo tempo


async def test_duas_rodadas_ao_mesmo_tempo_gravam_uma_vez(db: AsyncSession, queima_cena):
    plano = queima.decidir(
        await queima._ler_cadastro(db, q.PRODUTOS), derp.por_numero(q.SALDOS, q.TAGS)
    )
    await db.rollback()
    assert [(t.numero, t.acao) for t in plano.trocas] == [
        ("z2815", queima.DESLIGAR),
        ("z2900", queima.DESLIGAR),
    ]
    async with app_db.SessionLocal() as a, app_db.SessionLocal() as b:
        primeira = await queima._gravar(a, plano.trocas)
        segunda = asyncio.create_task(queima._gravar(b, plano.trocas))
        try:
            await asyncio.sleep(0.5)
            assert not segunda.done(), "a segunda espera a trava da linha da primeira"
            await a.commit()
            resultado = await asyncio.wait_for(segunda, 20)
            await b.commit()
        finally:
            if not segunda.done():
                await a.rollback()
                segunda.cancel()
    assert primeira == (["z2815", "z2900"], [])
    assert resultado == ([], []), "a segunda não grava por cima"
    regras = await q._regras(db)
    assert (regras["z2815"], regras["z2900"]) == ((False, True), (False, True))
    eventos = await q._eventos_da_queima(db)
    assert [e.rota for e in eventos] == [
        "/api/produto-regras/z2815",
        "/api/produto-regras/z2900",
    ], "um Histórico por número"


# ================================================================ a migration 0586 e a trava


async def test_0586_desiste_em_5s_com_a_tabela_presa(db: AsyncSession):
    mod = q._carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0586t"
    t = f'"{rascunho}".produto_regras'

    def subir(conn) -> None:
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        with Operations.context(MigrationContext.configure(conn)):
            mod.upgrade()

    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE {t} (LIKE "{modelo}".produto_regras INCLUDING ALL)'))
    await db.execute(text(f"ALTER TABLE {t} DROP COLUMN {mod.COLUNA}"))
    await db.commit()
    original = mod.SCHEMA
    mod.SCHEMA = rascunho
    try:
        async with app_db.SessionLocal() as leitor:
            # Uma leitura longa de alguém (a tela, um robô) segura a tabela.
            await leitor.execute(text(f"LOCK TABLE {t} IN ACCESS SHARE MODE"))
            inicio = time.monotonic()
            with pytest.raises(DBAPIError, match="lock timeout"):
                await (await db.connection()).run_sync(subir)
            assert time.monotonic() - inicio < 15
            await db.rollback()
            await leitor.rollback()
        colunas = (
            await db.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'produto_regras' AND column_name = :c"
                ),
                {"s": rascunho, "c": mod.COLUNA},
            )
        ).scalar_one()
        assert colunas == 0, "nada ficou pela metade"
        # Solta a tabela: sobe.
        await (await db.connection()).run_sync(subir)
        await db.commit()
    finally:
        mod.SCHEMA = original
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
