# ruff: noqa: S608 — o schema rascunho da migration é o do teste (conftest), não do usuário.
"""M-498 (05/12/2026): migration 0583 — a cópia das 4 medidas do segmento e o DROP delas.

O conftest monta o schema de teste pelo `create_all` do modelo (já sem as 4 colunas). Aqui a 0583
roda de verdade num schema rascunho com `segments` como está HOJE (as 4 colunas, os 27 segmentos
da leitura de 05/12/2026, 9 deles com medida): (a) a cópia tem as 27 linhas e as 9 com os valores
de hoje; (b) `segments` fica com as mesmas linhas e as outras colunas iguais, linha a linha, e com
as colunas do modelo; (g) o downgrade devolve as 4 colunas com os 9 valores. A cópia nunca é
sobrescrita e `segment_special_dates` não muda.
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico.sql import EXCLUIDAS
from app.models import Base, Segment

D = Decimal
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0583_segments_sem_medidas.py"
MEDIDAS = ("altura", "largura", "comprimento", "peso")
COPIA = "segments_backup_m498_20261205"
# As colunas que ficam (as do modelo): iguais, linha a linha, antes e depois.
OUTRAS = [c.name for c in Segment.__table__.c]

# GET /api/segments de 05/12/2026 16:18: altura x largura x comprimento, peso (kg).
HOJE: dict[tuple[str, str], tuple[str, str, str, str]] = {
    ("Celular", "Acessórios"): ("10", "10", "10", "0.5"),
    ("Celular", "Regular"): ("10", "10", "20", "0.8"),
    ("Celular", "Robusto"): ("10", "10", "20", "1"),
    ("Eletro", "Acessórios"): ("27", "27", "15", "2"),
    ("Eletro", "airfryer"): ("27", "27", "30", "4"),
    ("Mala", "Acessórios"): ("15", "15", "20", "1"),
    ("Mala", "frasqueira"): ("18", "30", "33", "2"),
    ("Mala", "mala bordo"): ("23", "35", "52", "7"),
    ("Mala", "mala despacho"): ("23", "35", "52", "7"),
}
# 4 raízes + 23 filhas = 27; 18 sem medida (as raízes e as outras filhas).
ARVORE = {
    "Celular": ["Acessórios", "Diversos", "Regular", "Robusto", "salvado", "avulso"],
    "Eletro": ["Acessórios", "airfryer", "1", "salvado", "avulso"],
    "Mala": [
        "Acessórios",
        "frasqueira",
        "mala bordo",
        "mala despacho",
        "salvado",
        "avulso",
        "Queima de estoque",
    ],
    "Catálogo": ["Acessórios", "Diversos", "Regular", "Robusto", "Apple"],
}


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0583", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0583_depois_da_0582_e_uma_ponta_so():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert (mod.revision, mod.down_revision) == ("0583_segments_sem_medidas", "0582_segments_sem_min_margin")
    assert (mod.COPIA, mod.MEDIDAS) == (COPIA, MEDIDAS)
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    # Uma ponta só (com duas, o `alembic upgrade head` do deploy recusa), e a 0583 nela.
    (ponta,) = script.get_heads()
    assert mod.revision in {r.revision for r in script.iterate_revisions(ponta, "base")}


def test_a_copia_fica_fora_do_historico():
    # "backup" no nome: o garantir_gatilhos do worker nunca põe o gatilho do Histórico nela.
    assert EXCLUIDAS.search(COPIA)


async def _passo(db: AsyncSession, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def _colunas(db: AsyncSession, schema: str, tabela: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, udt_name, is_nullable, column_default,"
                    " numeric_precision, numeric_scale FROM information_schema.columns"
                    " WHERE table_schema = :s AND table_name = :t ORDER BY column_name"
                ),
                {"s": schema, "t": tabela},
            )
        ).all()
    ]


async def test_migration_0583_copia_apaga_e_volta(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0583"
    seg, datas = f'"{r}".segments', f'"{r}".segment_special_dates'

    async def sql(comando: str, **valores):
        res = await db.execute(text(comando), valores)
        await db.commit()
        return res

    await sql(f'DROP SCHEMA IF EXISTS "{r}" CASCADE')
    await sql(f'CREATE SCHEMA "{r}"')
    await sql(f'CREATE TABLE {seg} (LIKE "{modelo}".segments INCLUDING ALL)')
    # segment_special_dates como está hoje (0582), à mão e sem o LIKE: a M-499 tira o modelo dela,
    # e o schema do conftest deixa de ter a tabela. A FK para segments fica, como na produção.
    await sql(
        f"CREATE TABLE {datas} (id uuid PRIMARY KEY, segment_id uuid NOT NULL"
        f" REFERENCES {seg} (id) ON DELETE CASCADE, date_start date, date_end date,"
        " min_margin numeric(6, 4), nome_contem text, sku_contem text,"
        " created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL)"
    )
    # A tabela como está hoje (0582): as 4 colunas da 0149.
    for c in MEDIDAS:
        await sql(f"ALTER TABLE {seg} ADD COLUMN {c} NUMERIC(10, 3)")
    hoje_colunas = await _colunas(db, r, "segments")

    quando = datetime(2026, 12, 5, 16, 18, tzinfo=UTC)
    # (raiz, None) = a raiz; (raiz, filha) = a filha.
    ids: dict[tuple[str, str | None], uuid.UUID] = {}

    async def inserir(raiz: str, filha: str | None, ordem: int) -> None:
        sid = ids[(raiz, filha)] = uuid.uuid4()
        medidas = HOJE.get((raiz, filha)) or (None,) * 4
        await db.execute(
            text(
                f"INSERT INTO {seg} (id, parent_id, name, slug, sort_order, active,"
                " min_margin, obedece_margem_minima, duimp_padrao, created_at, updated_at,"
                " altura, largura, comprimento, peso) VALUES (:id, :pai, :nome, :slug,"
                " :ordem, :ativa, :minima, :obedece, :duimp, :quando, :quando,"
                " :a, :l, :c, :p)"
            ),
            {
                "id": sid,
                "pai": ids[(raiz, None)] if filha else None,
                "nome": filha or raiz,
                "slug": f"{raiz}-{filha or ''}".lower().replace(" ", "-"),
                "ordem": ordem,
                "ativa": filha != "Queima de estoque",
                "minima": D("0.15") if raiz == "Mala" and filha else None,
                "obedece": filha not in ("salvado", "avulso"),
                "duimp": f"duimp {filha or raiz}" if raiz == "Celular" else None,
                "quando": quando,
                **dict(zip("alcp", [D(v) if v else None for v in medidas], strict=True)),
            },
        )

    for ordem_raiz, (raiz, filhas) in enumerate(ARVORE.items()):
        await inserir(raiz, None, ordem_raiz)
        for ordem, filha in enumerate(filhas):
            await inserir(raiz, filha, ordem)
    bordo = ids[("Mala", "mala bordo")]
    await db.execute(
        text(
            f"INSERT INTO {datas} (id, segment_id, nome_contem, min_margin, created_at,"
            " updated_at) VALUES (gen_random_uuid(), :s, 'M3', -0.15, now(), now())"
        ),
        {"s": bordo},
    )
    await db.commit()

    async def outras() -> list[tuple]:
        return [tuple(x) for x in await sql(f"SELECT {', '.join(OUTRAS)} FROM {seg} ORDER BY id")]

    async def medidas_por_id(tabela: str) -> dict[uuid.UUID, tuple]:
        res = await sql(f"SELECT id, {', '.join(MEDIDAS)} FROM {tabela}")
        return {x[0]: tuple(x[1:]) for x in res}

    esperado = {
        sid: (tuple(D(v) for v in HOJE[chave]) if chave in HOJE else (None,) * 4)
        for chave, sid in ids.items()
    }
    antes_outras = await outras()
    antes_datas = [tuple(x) for x in await sql(f"SELECT * FROM {datas}")]
    assert len(antes_outras) == 27
    assert await medidas_por_id(seg) == esperado
    assert sum(v != (None,) * 4 for v in esperado.values()) == 9

    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")

        # (a) a cópia: as 27 linhas, 9 com medida, os valores de hoje; e o nome de cada uma.
        copia = await medidas_por_id(f'"{r}".{COPIA}')
        assert copia == esperado
        com_medida = await sql(
            f'SELECT count(*) FROM "{r}".{COPIA}'
            " WHERE coalesce(altura, largura, comprimento, peso) IS NOT NULL"
        )
        assert com_medida.scalar_one() == 9
        nomes = await sql(f'SELECT id, parent_id, name FROM "{r}".{COPIA}')
        assert {tuple(x) for x in nomes} == {(x[0], x[2], x[3]) for x in antes_outras}
        assert [c[0] for c in await _colunas(db, r, COPIA)] == sorted(
            ["id", "parent_id", "name", *MEDIDAS]
        )

        # (b) segments: mesmas linhas, outras colunas iguais linha a linha, colunas do modelo.
        assert await outras() == antes_outras
        assert await _colunas(db, r, "segments") == await _colunas(db, modelo, "segments")
        assert set(MEDIDAS).isdisjoint(c[0] for c in await _colunas(db, r, "segments"))
        assert [tuple(x) for x in await sql(f"SELECT * FROM {datas}")] == antes_datas

        # Um segmento criado depois do upgrade (pela tela de Categoria de venda).
        nova = uuid.uuid4()
        await sql(
            f"INSERT INTO {seg} (id, parent_id, name, slug, sort_order, active, created_at,"
            " updated_at) VALUES (:id, :pai, 'nova', 'nova', 9, true, now(), now())",
            id=nova,
            pai=ids[("Mala", None)],
        )

        # (g) o downgrade: as 4 colunas de volta, com os 9 valores de hoje; a nova sem medida.
        await _passo(db, mod, "downgrade")
        assert await _colunas(db, r, "segments") == hoje_colunas
        assert await medidas_por_id(seg) == esperado | {nova: (None,) * 4}
        await sql(f"DELETE FROM {seg} WHERE id = :id", id=nova)
        assert await outras() == antes_outras
        assert [tuple(x) for x in await sql(f"SELECT * FROM {datas}")] == antes_datas
        # A cópia continua no banco, inteira.
        assert await medidas_por_id(f'"{r}".{COPIA}') == esperado

        # Subir de novo com a cópia lá: para e avisa, sem mudar nada.
        with pytest.raises(DBAPIError, match="já existe"):
            await _passo(db, mod, "upgrade")
        await db.rollback()
        assert await _colunas(db, r, "segments") == hoje_colunas
        assert await medidas_por_id(seg) == esperado
        assert await medidas_por_id(f'"{r}".{COPIA}') == esperado
    finally:
        mod.SCHEMA = "davinci"
        await db.rollback()
        await sql(f'DROP SCHEMA IF EXISTS "{r}" CASCADE')


async def test_downgrade_sem_a_copia_para_sem_mudar_nada(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0583b"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(text(f'CREATE TABLE "{r}".segments (LIKE "{modelo}".segments INCLUDING ALL)'))
    await db.commit()
    mod.SCHEMA = r
    try:
        with pytest.raises(DBAPIError, match=COPIA):
            await _passo(db, mod, "downgrade")
        await db.rollback()
        assert set(MEDIDAS).isdisjoint(c[0] for c in await _colunas(db, r, "segments"))
    finally:
        mod.SCHEMA = "davinci"
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
