"""A 0573 (M-501, 05/12/2026): os centros de custo da tarefa (`pricing_tarefa_centros`).

Só aditiva: a tabela de ligação (tarefa × centro, o par é a chave; FK CASCADE na tarefa e
RESTRICT no segmento; índice por centro) e a cópia do `segment_id` de cada tarefa de hoje. Aqui
ela roda de verdade num schema rascunho com `segments` e `pricing_tarefas` mínimas e as 9
tarefas da produção em 05/12/2026 (8 Celular e 1 Eletro): cada uma fica com UM centro, igual ao
`segment_id` (o teste (a) do pedido). O catálogo da tabela nova (colunas, constraints e índices)
sai igual ao do model; o downgrade apaga a tabela e o upgrade sobe de novo.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Base

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0573_pricing_tarefa_centros.py"
TABELA = "pricing_tarefa_centros"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0573", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0573_vem_depois_da_0569_numa_ponta_so():
    mod = _carregar()
    assert mod.revision == "0573_pricing_tarefa_centros"
    assert mod.down_revision == "0569_prioridade_dv"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    # Uma ponta só (com duas, o `alembic upgrade head` do deploy recusa).
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()
    corrente = {r.revision for r in roteiro.walk_revisions("base", roteiro.get_heads()[0])}
    assert "0573_pricing_tarefa_centros" in corrente


async def _catalogo(db: AsyncSession, schema: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t ORDER BY column_name"
            ),
            {"s": schema, "t": TABELA},
        )
    ).all()
    constraints = (
        await db.execute(
            text(
                "SELECT co.conname, co.contype::text, pg_get_constraintdef(co.oid) "
                "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = :t ORDER BY co.conname"
            ),
            {"s": schema, "t": TABELA},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = :t ORDER BY indexname"
            ),
            {"s": schema, "t": TABELA},
        )
    ).all()
    return {
        "colunas": [tuple(r) for r in colunas],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


@pytest.mark.asyncio
async def test_0573_copia_o_centro_de_cada_tarefa_igual_ao_model_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0573"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # Só o que a 0573 toca: as raízes e as tarefas como a 0542 as deixou (o que importa aqui).
    await db.execute(
        text(f'CREATE TABLE "{rascunho}".segments (id uuid PRIMARY KEY, name text NOT NULL)')
    )
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".pricing_tarefas (id uuid PRIMARY KEY, '
            f'segment_id uuid NOT NULL REFERENCES "{rascunho}".segments(id), tarefa text)'
        )
    )
    celular, eletro, mala = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    for sid, nome in ((celular, "Celular"), (eletro, "Eletro"), (mala, "Mala")):
        await db.execute(
            text(f'INSERT INTO "{rascunho}".segments (id, name) VALUES (:i, :n)'),
            {"i": sid, "n": nome},
        )
    # As 9 tarefas da produção em 05/12/2026: 8 do Celular e a "ads" do Eletro.
    tarefas = {
        uuid.uuid4(): (celular, nome)
        for nome in (
            "afiliados",
            "cupom",
            "oferta relampago",
            "desconto ml",
            "desconto amazon",
            "frete",
            "avaliaçao",
            "anuncio",
        )
    }
    ads = uuid.uuid4()
    tarefas[ads] = (eletro, "ads")
    for tid, (sid, nome) in tarefas.items():
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".pricing_tarefas (id, segment_id, tarefa) '
                "VALUES (:i, :s, :t)"
            ),
            {"i": tid, "s": sid, "t": nome},
        )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    async def _centros() -> dict[uuid.UUID, list[uuid.UUID]]:
        rows = (
            await db.execute(
                text(f'SELECT tarefa_id, segment_id FROM "{rascunho}".{TABELA} ORDER BY 1, 2')
            )
        ).all()
        saida: dict[uuid.UUID, list[uuid.UUID]] = {}
        for tid, sid in rows:
            saida.setdefault(tid, []).append(sid)
        return saida

    mod.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()

        # (a) As 9 tarefas de hoje: um centro cada, igual ao segment_id.
        assert await _centros() == {tid: [sid] for tid, (sid, _) in tarefas.items()}
        # O segment_id da tarefa não muda.
        segs = dict(
            (
                await db.execute(text(f'SELECT id, segment_id FROM "{rascunho}".pricing_tarefas'))
            ).all()
        )
        assert segs == {tid: sid for tid, (sid, _) in tarefas.items()}

        da_migration = await _catalogo(db, rascunho)
        assert da_migration["colunas"], "a migration não criou a tabela"
        assert da_migration == await _catalogo(db, modelo)
        assert [c[0] for c in da_migration["colunas"]] == ["segment_id", "tarefa_id"]
        assert ("pk_pricing_tarefa_centros", "p") in {c[:2] for c in da_migration["constraints"]}

        # O par não repete; centro que não existe não entra; a tarefa ganha o 2º centro.
        with pytest.raises(IntegrityError):
            await db.execute(
                text(f'INSERT INTO "{rascunho}".{TABELA} VALUES (:t, :s)'),
                {"t": ads, "s": eletro},
            )
        await db.rollback()
        with pytest.raises(IntegrityError):
            await db.execute(
                text(f'INSERT INTO "{rascunho}".{TABELA} VALUES (:t, :s)'),
                {"t": ads, "s": uuid.uuid4()},
            )
        await db.rollback()
        await db.execute(
            text(f'INSERT INTO "{rascunho}".{TABELA} VALUES (:t, :s)'), {"t": ads, "s": celular}
        )
        await db.commit()
        assert sorted((await _centros())[ads]) == sorted([celular, eletro])
        # O centro com tarefa não se apaga (RESTRICT); apagar a tarefa leva os centros dela.
        with pytest.raises(IntegrityError):
            await db.execute(
                text(f'DELETE FROM "{rascunho}".segments WHERE id = :i'), {"i": eletro}
            )
        await db.rollback()
        await db.execute(
            text(f'DELETE FROM "{rascunho}".pricing_tarefas WHERE id = :i'), {"i": ads}
        )
        await db.commit()
        assert ads not in await _centros()
        assert len(await _centros()) == 8

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert (await _catalogo(db, rascunho))["colunas"] == []
        # As tarefas ficam (só a ligação sai).
        assert (
            len((await db.execute(text(f'SELECT id FROM "{rascunho}".pricing_tarefas'))).all()) == 8
        )

        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _catalogo(db, rascunho) == await _catalogo(db, modelo)
        assert await _centros() == {tid: [sid] for tid, (sid, _) in tarefas.items() if tid != ads}
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
