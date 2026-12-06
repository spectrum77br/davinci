# ruff: noqa: S608 — o schema rascunho da migration é o do teste (conftest), não do usuário.
"""M-499 (05/12/2026): migration 0584 — a cópia de segment_special_dates e o DROP dela.

O conftest monta o schema de teste pelo `create_all` do modelo (já sem a tabela). Aqui a 0584 roda
de verdade num schema rascunho com `segment_special_dates` montada pelas migrations 0233, 0256 e
0257 (como na produção) e as 227 linhas da leitura de 05/12/2026 (7 categorias, 3 de Celular e 4 de
Mala; 7 terminando em 06/11/2026 e 220 em 10/11/2026): (a) a trava do pedido não acha condição
vigente; (b) a cópia tem as mesmas linhas, coluna a coluna, e a tabela sai; o downgrade devolve a
tabela igual (colunas, chave, FK, índice, CHECKs) e as linhas. A cópia nunca é sobrescrita e
`segments` não muda.
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico.sql import EXCLUIDAS
from app.models import Base
from tests.test_margem_sem_condicao_segmento_m499 import criar_tabela_de_hoje
from tests.test_segments_medidas_migration_m498 import _passo

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0584_segmento_sem_condicao_especial.py"
TABELA = "segment_special_dates"
COPIA = "segment_special_dates_backup_m499_20261205"
COLUNAS = (
    "id",
    "segment_id",
    "date_start",
    "date_end",
    "min_margin",
    "created_at",
    "updated_at",
    "nome_contem",
    "sku_contem",
)
# A trava do item 1 do pedido, no schema dado.
TRAVA = (
    "SELECT s.name, count(*) FROM {r}.segment_special_dates sd JOIN {r}.segments s"
    " ON s.id = sd.segment_id WHERE sd.date_end IS NULL OR sd.date_end >= current_date GROUP BY 1"
)
# As 7 categorias com condição na leitura de 05/12/2026.
CATEGORIAS = {
    "Celular": ["Acessórios", "Regular", "Robusto"],
    "Mala": ["Acessórios", "frasqueira", "mala bordo", "mala despacho"],
}


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0584", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0584_depois_da_0583_e_uma_ponta_so():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0584_segmento_sem_condicao_especial",
        "0583_segments_sem_medidas",
    )
    assert (mod.TABELA, mod.COPIA, mod.COLUNAS) == (TABELA, COPIA, COLUNAS)
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    # Uma ponta só (com duas, o `alembic upgrade head` do deploy recusa), e a 0584 nela.
    (ponta,) = script.get_heads()
    assert mod.revision in {r.revision for r in script.iterate_revisions(ponta, "base")}


def test_a_copia_fica_fora_do_historico():
    # "backup" no nome: o garantir_gatilhos do worker nunca põe o gatilho do Histórico nela.
    assert EXCLUIDAS.search(COPIA)


async def _sql(db: AsyncSession, comando: str, **valores):
    res = await db.execute(text(comando), valores)
    await db.commit()
    return res


async def _schema_rascunho(db: AsyncSession, nome: str) -> str:
    modelo = Base.metadata.schema
    r = f"{modelo}_{nome}"
    await _sql(db, f'DROP SCHEMA IF EXISTS "{r}" CASCADE')
    await _sql(db, f'CREATE SCHEMA "{r}"')
    await _sql(db, f'CREATE TABLE "{r}".segments (LIKE "{modelo}".segments INCLUDING ALL)')
    return r


async def _estrutura(db: AsyncSession, schema: str, tabela: str) -> dict[str, list[tuple]]:
    """Colunas (ordem, tipo, NOT NULL, padrão), restrições e índices da tabela."""
    alvo = f'"{schema}".{tabela}'
    colunas = await db.execute(
        text(
            "SELECT a.attnum, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,"
            " pg_get_expr(d.adbin, d.adrelid) FROM pg_attribute a LEFT JOIN pg_attrdef d"
            " ON d.adrelid = a.attrelid AND d.adnum = a.attnum"
            " WHERE a.attrelid = to_regclass(:t) AND a.attnum > 0 AND NOT a.attisdropped"
            " ORDER BY a.attnum"
        ),
        {"t": alvo},
    )
    restricoes = await db.execute(
        text(
            "SELECT conname, contype::text, pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conrelid = to_regclass(:t) ORDER BY conname"
        ),
        {"t": alvo},
    )
    indices = await db.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s AND tablename = :t"
            " ORDER BY indexname"
        ),
        {"s": schema, "t": tabela},
    )
    return {
        "colunas": [tuple(x) for x in colunas],
        "restricoes": [tuple(x) for x in restricoes],
        "indices": [tuple(x) for x in indices],
    }


async def _linhas(db: AsyncSession, alvo: str) -> list[tuple]:
    res = await db.execute(text(f"SELECT {', '.join(COLUNAS)} FROM {alvo} ORDER BY id"))
    return [tuple(x) for x in res]


async def test_migration_0584_copia_apaga_e_volta(db: AsyncSession):
    mod = _carregar()
    r = await _schema_rascunho(db, "m0584")
    tabela, copia, seg = f'"{r}".{TABELA}', f'"{r}".{COPIA}', f'"{r}".segments'
    await criar_tabela_de_hoje(db, r)

    quando = datetime(2026, 11, 1, 12, tzinfo=UTC)
    raizes: dict[str, uuid.UUID] = {}
    categorias: list[uuid.UUID] = []
    for ordem_raiz, (raiz, filhas) in enumerate(CATEGORIAS.items()):
        raizes[raiz] = uuid.uuid4()
        await db.execute(
            text(
                f"INSERT INTO {seg} (id, name, slug, sort_order, active, obedece_margem_minima,"
                " created_at, updated_at) VALUES (:id, :n, :n, :o, true, true, :q, :q)"
            ),
            {"id": raizes[raiz], "n": raiz, "o": ordem_raiz, "q": quando},
        )
        for ordem, filha in enumerate(filhas):
            sid = uuid.uuid4()
            categorias.append(sid)
            await db.execute(
                text(
                    f"INSERT INTO {seg} (id, parent_id, name, slug, sort_order, active,"
                    " obedece_margem_minima, created_at, updated_at)"
                    " VALUES (:id, :pai, :n, :slug, :o, true, true, :q, :q)"
                ),
                {
                    "id": sid,
                    "pai": raizes[raiz],
                    "n": filha,
                    "slug": f"{raiz}-{filha}".lower().replace(" ", "-"),
                    "o": ordem,
                    "q": quando,
                },
            )
    # 227 condições: 7 terminando em 06/11/2026 e 220 em 10/11/2026, de todos os jeitos.
    for i in range(227):
        fim = date(2026, 11, 6) if i < 7 else date(2026, 11, 10)
        await db.execute(
            text(
                f"INSERT INTO {tabela} (segment_id, date_start, date_end, min_margin, nome_contem,"
                " sku_contem, created_at, updated_at)"
                " VALUES (:s, :de, :ate, :piso, :nome, :sku, :q, :q2)"
            ),
            {
                "s": categorias[i % len(categorias)],
                "de": fim - timedelta(days=i % 9),
                "ate": fim,
                "piso": None if i % 3 else Decimal("-0.15") + Decimal(i) / 10000,
                "nome": "M3" if i % 5 == 0 else None,
                "sku": f"a{i:03d}" if i % 4 == 0 else None,
                "q": quando + timedelta(minutes=i),
                "q2": quando + timedelta(minutes=i, seconds=30),
            },
        )
    await db.commit()

    antes_estrutura = await _estrutura(db, r, TABELA)
    antes = await _linhas(db, tabela)
    antes_seg = [tuple(x) for x in await _sql(db, f"SELECT * FROM {seg} ORDER BY id")]
    assert len(antes) == 227
    assert [c[1] for c in antes_estrutura["colunas"]] == list(COLUNAS)
    # A FK e os CHECKs de hoje (os nomes que o downgrade tem de repor).
    assert {c[0] for c in antes_estrutura["restricoes"] if c[1] in ("p", "f", "c")} == {
        "pk_segment_special_dates",
        "fk_segment_special_dates_segment_id_segments",
        "ck_segment_special_dates_ck_segment_special_dates_condicao",
        "ck_segment_special_dates_ck_segment_special_dates_periodo_par",
    }
    # (a) a trava do pedido: nenhuma condição vigente.
    assert (await _sql(db, TRAVA.format(r=f'"{r}"'))).all() == []

    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")

        # (b) a cópia: as 227 linhas, coluna a coluna; a tabela saiu; segments igual.
        assert await _linhas(db, copia) == antes
        assert [c[1] for c in (await _estrutura(db, r, COPIA))["colunas"]] == list(COLUNAS)
        sumiu = await _sql(db, "SELECT to_regclass(:t)", t=tabela)
        assert sumiu.scalar_one() is None
        assert [tuple(x) for x in await _sql(db, f"SELECT * FROM {seg} ORDER BY id")] == antes_seg
        comentario = await _sql(db, "SELECT obj_description(to_regclass(:t), 'pg_class')", t=copia)
        assert "M-499" in comentario.scalar_one()

        # Uma categoria excluída depois do upgrade (pela lixeira da Categoria de venda).
        saiu = categorias[0]
        await _sql(db, f"DELETE FROM {seg} WHERE id = :id", id=saiu)

        # O downgrade: a tabela igual à de antes e as linhas de volta, menos as da excluída.
        await _passo(db, mod, "downgrade")
        assert await _estrutura(db, r, TABELA) == antes_estrutura
        voltaram = await _linhas(db, tabela)
        assert voltaram == [x for x in antes if x[1] != saiu]
        assert len(voltaram) == 227 - 33  # 227 em 7 categorias: a 1ª tinha 33
        # A cópia continua no banco, inteira.
        assert await _linhas(db, copia) == antes
        # A FK voltou: excluir a categoria leva as condições dela, como antes.
        await _sql(db, f"DELETE FROM {seg} WHERE id = :id", id=categorias[1])
        assert all(x[1] != categorias[1] for x in await _linhas(db, tabela))

        # Subir de novo com a cópia lá: para e avisa, sem mudar nada.
        com_tabela = await _linhas(db, tabela)
        with pytest.raises(DBAPIError, match="já existe"):
            await _passo(db, mod, "upgrade")
        await db.rollback()
        assert await _linhas(db, tabela) == com_tabela
        assert await _linhas(db, copia) == antes
    finally:
        mod.SCHEMA = "davinci"
        await db.rollback()
        await _sql(db, f'DROP SCHEMA IF EXISTS "{r}" CASCADE')


async def test_tabela_vazia_tambem_ganha_a_copia(db: AsyncSession):
    mod = _carregar()
    r = await _schema_rascunho(db, "m0584v")
    await criar_tabela_de_hoje(db, r)
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        assert await _linhas(db, f'"{r}".{COPIA}') == []
        sumiu = await _sql(db, "SELECT to_regclass(:t)", t=f'"{r}".{TABELA}')
        assert sumiu.scalar_one() is None
        await _passo(db, mod, "downgrade")
        assert await _linhas(db, f'"{r}".{TABELA}') == []
    finally:
        mod.SCHEMA = "davinci"
        await db.rollback()
        await _sql(db, f'DROP SCHEMA IF EXISTS "{r}" CASCADE')


async def test_downgrade_sem_a_copia_para_sem_mudar_nada(db: AsyncSession):
    mod = _carregar()
    r = await _schema_rascunho(db, "m0584b")
    mod.SCHEMA = r
    try:
        with pytest.raises(DBAPIError, match="não existe"):
            await _passo(db, mod, "downgrade")
        await db.rollback()
        sem = await _sql(db, "SELECT to_regclass(:t)", t=f'"{r}".{TABELA}')
        assert sem.scalar_one() is None
    finally:
        mod.SCHEMA = "davinci"
        await db.rollback()
        await _sql(db, f'DROP SCHEMA IF EXISTS "{r}" CASCADE')
