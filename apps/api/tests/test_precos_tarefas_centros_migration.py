"""A 0573 (M-501, 05/12/2026): os centros de custo da tarefa (`pricing_tarefa_centros`).

Só aditiva: a tabela de ligação (tarefa × centro, o par é a chave; FK CASCADE na tarefa e
RESTRICT no segmento; índice por centro) e a cópia do `segment_id` de cada tarefa de hoje. Aqui
ela roda de verdade num schema rascunho com `segments` e `pricing_tarefas` mínimas e as 9
tarefas da produção em 05/12/2026 (8 Celular e 1 Eletro): cada uma fica com UM centro, igual ao
`segment_id` (o teste (a) do pedido). O catálogo da tabela nova (colunas, constraints e índices)
sai igual ao do model; o downgrade apaga a tabela e o upgrade sobe de novo — e a tarefa que tinha
dois centros volta só com o `segment_id` (o conta_ids não muda). Também: a 0573 numa ponta só, e a
migration irmã (mesma mãe, o caso da M-498/499) acusada pelo nome.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import os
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
REVISAO = "0573_pricing_tarefa_centros"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0573", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _roteiro(*pastas_extras: Path) -> ScriptDirectory:
    """As migrations do projeto (e, no teste da irmã, mais uma pasta com migrations de mentira)."""
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    if pastas_extras:
        pastas = [_RAIZ / "alembic" / "versions", *pastas_extras]
        cfg.set_main_option("version_locations", os.pathsep.join(str(p) for p in pastas))
    return ScriptDirectory.from_config(cfg)


def _problema_na_corrente(roteiro: ScriptDirectory) -> str | None:
    """None quando a corrente tem UMA ponta e a 0573 está nela. Com duas pontas, o `alembic
    upgrade head` do deploy recusa: diz quais são e qual migration divide a mãe com a 0573."""
    pontas = sorted(roteiro.get_heads())
    if len(pontas) != 1:
        mae = roteiro.get_revision(REVISAO).down_revision
        irmas = sorted(
            r.revision
            for r in roteiro.walk_revisions()
            if r.down_revision == mae and r.revision != REVISAO
        )
        return (
            f"{len(pontas)} pontas ({', '.join(pontas)}); a mãe {mae} também é de {irmas}: "
            "quem publicar por último troca o down_revision para a ponta do main"
        )
    corrente = {r.revision for r in roteiro.walk_revisions("base", pontas[0])}
    if REVISAO not in corrente:
        return f"a 0573 ficou fora da corrente da ponta {pontas[0]}"
    return None


def test_0573_numa_ponta_so_depois_de_uma_migration_que_existe():
    # Revisão da M-501 (05/12/2026): o teste não fixa a mãe (era a 0569). Se a M-498/499 (0571 e
    # 0572, também depois da 0569) entrar antes no main, troca-se só o down_revision da 0573.
    mod = _carregar()
    assert mod.revision == REVISAO
    roteiro = _roteiro()
    assert roteiro.get_revision(mod.down_revision) is not None
    assert _problema_na_corrente(roteiro) is None


def test_migration_irma_da_0573_e_acusada_e_a_juncao_resolve(tmp_path: Path):
    """O caso da M-498/499 (05/12/2026): outra migration com a MESMA mãe da 0573 dá duas pontas
    no main (o `alembic upgrade head` do deploy recusa). O teste de cima pega e diz o nome dela;
    reencadear (ou uma migration de junção, como a 0262) volta a uma ponta só."""
    mae = _carregar().down_revision
    irma = tmp_path / "0571_irma_de_teste.py"
    irma.write_text(
        f'revision = "0571_irma_de_teste"\ndown_revision = "{mae}"\n'
        "branch_labels = None\ndepends_on = None\n\n\n"
        "def upgrade():\n    pass\n\n\ndef downgrade():\n    pass\n"
    )
    problema = _problema_na_corrente(_roteiro(tmp_path))
    assert problema is not None
    assert "2 pontas" in problema and "0571_irma_de_teste" in problema

    # A junção une a irmã à ponta de hoje do main (a 0573 até a M-504; desde 05/12/2026, a 0574
    # vem em cima dela), não à 0573 fixa.
    (ponta,) = _roteiro().get_heads()
    juncao = tmp_path / "9999_juncao_de_teste.py"
    juncao.write_text(
        f'revision = "9999_juncao_de_teste"\n'
        f'down_revision = ("{ponta}", "0571_irma_de_teste")\n'
        "branch_labels = None\ndepends_on = None\n\n\n"
        "def upgrade():\n    pass\n\n\ndef downgrade():\n    pass\n"
    )
    assert _problema_na_corrente(_roteiro(tmp_path)) is None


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
            f'segment_id uuid NOT NULL REFERENCES "{rascunho}".segments(id), tarefa text, '
            "conta_ids uuid[] NOT NULL DEFAULT '{}')"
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

        # Revisão da M-501 (05/12/2026): a "frete" com dois centros (Celular, o segment_id, e
        # Eletro) e uma conta de cada no conta_ids, para ver o que desfazer e refazer faz.
        frete = next(tid for tid, (_, nome) in tarefas.items() if nome == "frete")
        conta_cel, conta_ele = uuid.uuid4(), uuid.uuid4()
        await db.execute(
            text(f'INSERT INTO "{rascunho}".{TABELA} VALUES (:t, :s)'), {"t": frete, "s": eletro}
        )
        await db.execute(
            text(f'UPDATE "{rascunho}".pricing_tarefas SET conta_ids = :c WHERE id = :i'),
            {"c": [conta_cel, conta_ele], "i": frete},
        )
        await db.commit()
        assert sorted((await _centros())[frete]) == sorted([celular, eletro])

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
        # Subir de novo NÃO devolve o Eletro da "frete": o upgrade só copia o segment_id (o
        # DOWNGRADE da 0573 diz isso). O conta_ids fica como estava, com a conta do Eletro.
        assert (await _centros())[frete] == [celular]
        assert (
            await db.execute(
                text(f'SELECT conta_ids FROM "{rascunho}".pricing_tarefas WHERE id = :i'),
                {"i": frete},
            )
        ).scalar_one() == [conta_cel, conta_ele]
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
