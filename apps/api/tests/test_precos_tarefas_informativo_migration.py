"""A 0574 (M-504, 05/12/2026): a cobrança "nenhuma" e o Informativo da tarefa.

Aqui ela roda de verdade num schema rascunho com `users` e uma `pricing_tarefas` mínima como a
0542 deixou a cobrança (o CHECK dos 3 tipos e o de par), com as 9 tarefas da produção em
05/12/2026 (8 cobradas ao harry potter e a "ads" por equipe). O teste (k) do pedido: sobe — as 9
ficam com o informativo 'nenhum' e a cobrança igual; as colunas e os CHECKs saem iguais aos do
model —, desce ('nenhuma' vira 'plataforma', o informativo sai, o CHECK volta aos 3 tipos) e sobe
de novo. Também: a 0574 numa ponta só do alembic. Que a 0542 + 0554 + 0574 dão o model inteiro,
confere `test_precos_tarefas_migration.py`.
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
_MIGRATION = _RAIZ / "alembic" / "versions" / "0574_pricing_tarefa_informativo.py"
REVISAO = "0574_pricing_tarefa_informativo"
TABELA = "pricing_tarefas"
COLUNAS = ("cobranca_tipo", "cobranca_usuario_id", "informativo_tipo", "informativo_usuario_id")
CONSTRAINTS = (
    "ck_pricing_tarefas_cobranca_tipo",
    "ck_pricing_tarefas_cobranca_usuario_so_no_tipo_usuario",
    "ck_pricing_tarefas_informativo_tipo",
    "ck_pricing_tarefas_informativo_usuario_so_no_tipo_usuario",
    "fk_pricing_tarefas_cobranca_usuario_id_users",
    "fk_pricing_tarefas_informativo_usuario_id_users",
)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0574", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0574_numa_ponta_so_depois_de_uma_migration_que_existe():
    """Uma ponta só (com duas, o `alembic upgrade head` do deploy recusa), com a 0574 nela. Não
    fixa a mãe (é a 0573 em 05/12/2026; se a M-498/499 entrar antes, troca-se o down_revision),
    mas a 0574 tem de vir depois das que criaram a tabela (0542) e o dia da semana (0554)."""
    mod = _carregar()
    assert mod.revision == REVISAO
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert roteiro.get_revision(mod.down_revision) is not None
    pontas = roteiro.get_heads()
    assert len(pontas) == 1, pontas
    corrente = {r.revision for r in roteiro.walk_revisions("base", pontas[0])}
    assert REVISAO in corrente
    antes = {r.revision for r in roteiro.walk_revisions("base", REVISAO)}
    assert {"0542_precos_tarefas_resumo", "0554_precos_tarefas_semanal"} <= antes
    # Os tipos fixos da migration são os do model.
    from app.models.pricing_tarefa import TIPOS_COBRANCA, TIPOS_INFORMATIVO

    assert mod.TIPOS_COBRANCA == TIPOS_COBRANCA
    assert mod.TIPOS_INFORMATIVO == TIPOS_INFORMATIVO


async def _catalogo(db: AsyncSession, schema: str) -> dict:
    """As colunas da cobrança e do informativo e as constraints delas."""

    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t AND column_name = ANY(:c) "
                "ORDER BY column_name"
            ),
            {"s": schema, "t": TABELA, "c": list(COLUNAS)},
        )
    ).all()
    constraints = (
        await db.execute(
            text(
                "SELECT co.conname, co.contype::text, co.convalidated, "
                "pg_get_constraintdef(co.oid) "
                "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = :t AND co.conname = ANY(:c) "
                "ORDER BY co.conname"
            ),
            {"s": schema, "t": TABELA, "c": list(CONSTRAINTS)},
        )
    ).all()
    return {
        "colunas": [tuple(r) for r in colunas],
        "constraints": [(r[0], r[1], r[2], limpo(r[3])) for r in constraints],
    }


@pytest.mark.asyncio
async def test_0574_sobe_com_nenhum_nas_tarefas_de_hoje_desce_e_sobe_de_novo(db: AsyncSession):
    """(k) Sobe, confere o 'nenhum' nas tarefas existentes e a cobrança igual, desce ('nenhuma'
    vira 'plataforma') e sobe de novo."""
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0574"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # Só o que a 0574 toca, com os nomes da 0542 (o que importa aqui).
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY, name text)'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".pricing_tarefas ('
            "id uuid PRIMARY KEY, tarefa text NOT NULL, cobranca_tipo text NOT NULL, "
            "cobranca_usuario_id uuid, "
            "CONSTRAINT fk_pricing_tarefas_cobranca_usuario_id_users FOREIGN KEY "
            f'(cobranca_usuario_id) REFERENCES "{rascunho}".users(id) ON DELETE SET NULL, '
            "CONSTRAINT ck_pricing_tarefas_cobranca_tipo CHECK "
            "(cobranca_tipo IN ('plataforma', 'equipe', 'usuario')), "
            "CONSTRAINT ck_pricing_tarefas_cobranca_usuario_so_no_tipo_usuario CHECK "
            "(cobranca_tipo = 'usuario' OR cobranca_usuario_id IS NULL))"
        )
    )
    harry, teste = uuid.uuid4(), uuid.uuid4()
    for uid, nome in ((harry, "harry potter"), (teste, "teste")):
        await db.execute(
            text(f'INSERT INTO "{rascunho}".users (id, name) VALUES (:i, :n)'),
            {"i": uid, "n": nome},
        )
    # As 9 tarefas da produção em 05/12/2026: 8 do Celular cobradas ao harry potter e a "ads"
    # do Eletro por equipe.
    tarefas = {
        uuid.uuid4(): (nome, "usuario", harry)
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
    tarefas[ads] = ("ads", "equipe", None)
    for tid, (nome, tipo, uid) in tarefas.items():
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".pricing_tarefas '
                "(id, tarefa, cobranca_tipo, cobranca_usuario_id) VALUES (:i, :t, :c, :u)"
            ),
            {"i": tid, "t": nome, "c": tipo, "u": uid},
        )
    await db.commit()
    antes = await _catalogo(db, rascunho)
    (check_antes,) = [c for c in antes["constraints"] if c[0] == "ck_pricing_tarefas_cobranca_tipo"]

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    async def _passo(passo: str) -> None:
        conn = await db.connection()
        await conn.run_sync(_rodar, passo)
        await db.commit()

    async def _linhas(com_informativo: bool = True) -> dict[uuid.UUID, tuple]:
        extra = ", informativo_tipo, informativo_usuario_id" if com_informativo else ""
        rows = await db.execute(
            text(
                f"SELECT id, tarefa, cobranca_tipo, cobranca_usuario_id{extra} "
                f'FROM "{rascunho}".pricing_tarefas'
            )
        )
        return {r[0]: tuple(r[1:]) for r in rows}

    async def _recusa(sql: str, **params) -> None:
        with pytest.raises(IntegrityError):
            await db.execute(text(sql), params)
        await db.rollback()

    tabela = f'"{rascunho}".pricing_tarefas'
    mod.SCHEMA = rascunho
    try:
        await _passo("upgrade")

        # As 9 tarefas de hoje: informativo 'nenhum', sem usuário; a cobrança não muda.
        assert await _linhas() == {
            tid: (nome, tipo, uid, "nenhum", None) for tid, (nome, tipo, uid) in tarefas.items()
        }
        # Colunas e constraints iguais às do model (e todas validadas).
        depois = await _catalogo(db, rascunho)
        assert depois == await _catalogo(db, modelo)
        assert {c[0] for c in depois["constraints"]} == set(CONSTRAINTS)
        assert all(c[2] for c in depois["constraints"])
        assert ("informativo_tipo", "text", "NO", "'nenhum'::text") in depois["colunas"]

        # 'nenhuma' grava; um tipo que não existe, não.
        frete = next(tid for tid, (nome, _, _) in tarefas.items() if nome == "frete")
        await db.execute(
            text(
                f"UPDATE {tabela} SET cobranca_tipo = 'nenhuma', cobranca_usuario_id = NULL "
                "WHERE id = :i"
            ),
            {"i": frete},
        )
        await db.commit()
        await _recusa(f"UPDATE {tabela} SET cobranca_tipo = 'ninguem' WHERE id = :i", i=frete)
        await _recusa(
            f"UPDATE {tabela} SET cobranca_usuario_id = :u WHERE id = :i", u=harry, i=frete
        )
        # O informativo: só nenhum/equipe/usuario; usuário só no tipo 'usuario'.
        await _recusa(f"UPDATE {tabela} SET informativo_tipo = 'todos' WHERE id = :i", i=ads)
        await _recusa(
            f"UPDATE {tabela} SET informativo_tipo = 'equipe', informativo_usuario_id = :u "
            "WHERE id = :i",
            u=teste,
            i=ads,
        )
        await _recusa(
            f"UPDATE {tabela} SET informativo_tipo = 'usuario', informativo_usuario_id = :u "
            "WHERE id = :i",
            u=uuid.uuid4(),  # pessoa que não existe (FK)
            i=ads,
        )
        await db.execute(
            text(
                f"UPDATE {tabela} SET informativo_tipo = 'usuario', informativo_usuario_id = :u "
                "WHERE id = :i"
            ),
            {"u": teste, "i": ads},
        )
        await db.commit()
        # A pessoa apagada: o usuário do informativo fica vazio (SET NULL), o tipo fica.
        await db.execute(text(f'DELETE FROM "{rascunho}".users WHERE id = :u'), {"u": teste})
        await db.commit()
        assert (await _linhas())[ads] == ("ads", "equipe", None, "usuario", None)
        # Tarefa nova sem o campo: 'nenhum'.
        nova = uuid.uuid4()
        await db.execute(
            text(
                f"INSERT INTO {tabela} (id, tarefa, cobranca_tipo) VALUES (:i, 'nova', 'nenhuma')"
            ),
            {"i": nova},
        )
        await db.commit()
        assert (await _linhas())[nova] == ("nova", "nenhuma", None, "nenhum", None)

        await _passo("downgrade")
        # 'nenhuma' volta como 'plataforma'; as colunas do informativo saem; o CHECK da
        # cobrança volta ao da 0542.
        linhas = await _linhas(com_informativo=False)
        assert linhas[frete] == ("frete", "plataforma", None)
        assert linhas[nova] == ("nova", "plataforma", None)
        assert linhas[ads] == ("ads", "equipe", None)
        assert {tid: v for tid, v in linhas.items() if tid not in (frete, nova)} == {
            tid: v for tid, v in tarefas.items() if tid != frete
        }
        voltou = await _catalogo(db, rascunho)
        assert [c[0] for c in voltou["colunas"]] == ["cobranca_tipo", "cobranca_usuario_id"]
        assert check_antes in voltou["constraints"]
        assert voltou == antes
        await _recusa(f"UPDATE {tabela} SET cobranca_tipo = 'nenhuma' WHERE id = :i", i=ads)

        await _passo("upgrade")
        assert await _catalogo(db, rascunho) == await _catalogo(db, modelo)
        # Subir de novo não devolve o 'nenhuma' nem o informativo: todas 'nenhum'.
        linhas = await _linhas()
        assert {v[3] for v in linhas.values()} == {"nenhum"}
        assert {v[4] for v in linhas.values()} == {None}
        assert linhas[frete][1] == "plataforma"
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
