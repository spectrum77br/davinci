"""M-946 (Prévia 165 F, 15/12/2026): o Fornecedor da equipe — a migration 0661 e a trava do
cadastro Financeiro (o fornecedor usado em equipe não sai). As rotas de /api/equipes estão em
tests/test_equipes_cadastro.py. Nomes inventados."""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.historico import leitura, nomes
from app.models import Base, Equipe, UserRole
from app.models.financeiro_contas import FinanceiroAgente
from app.services import financeiro_agentes
from app.services import financeiro_carga as carga

_RAIZ = Path(__file__).resolve().parent.parent
FORN = "/api/financeiro/agentes/fornecedor"


# ------------------------------------------------------------------ a migration 0661


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0661", _RAIZ / "alembic/versions/0661_equipes_fornecedor.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _passo(db, mod, nome):
    def _rodar(conn):
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def _estrutura(db, schema) -> dict[str, list]:
    """A coluna, a chave e o índice do Fornecedor em `equipes`, sem o nome do schema."""
    p = {"s": schema}
    coluna = await db.execute(
        text(
            "SELECT udt_name, is_nullable, column_default FROM information_schema.columns"
            " WHERE table_schema = :s AND table_name = 'equipes'"
            " AND column_name = 'fornecedor_id'"
        ),
        p,
    )
    chave = await db.execute(
        text(
            "SELECT c.conname, pg_get_constraintdef(c.oid), c.convalidated FROM pg_constraint c"
            " JOIN pg_namespace n ON n.oid = c.connamespace WHERE n.nspname = :s"
            " AND c.conname LIKE '%equipes_fornecedor%'"
        ),
        p,
    )
    indice = await db.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s"
            " AND indexname LIKE '%equipes_fornecedor%'"
        ),
        p,
    )

    def limpo(linhas):
        return [
            tuple(
                v.replace(f'"{schema}".', "").replace(f"{schema}.", "") if isinstance(v, str) else v
                for v in linha
            )
            for linha in linhas
        ]

    return {"coluna": limpo(coluna), "chave": limpo(chave), "indice": limpo(indice)}


async def test_migration_0661_sobe_igual_ao_model_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == ("0661_equipes_fornecedor", "0660_admin_sem_equipe")
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    modelo = Base.metadata.schema
    r = f"{modelo}_m0661"
    for comando in (
        f'DROP SCHEMA IF EXISTS "{r}" CASCADE',
        f'CREATE SCHEMA "{r}"',
        f'CREATE TABLE "{r}".financeiro_agentes (id uuid PRIMARY KEY)',
        f'CREATE TABLE "{r}".equipes (id int PRIMARY KEY, nome text NOT NULL)',
        f"INSERT INTO \"{r}\".equipes VALUES (101, 'Equipe 1'), (102, 'Equipe 2')",
        f'INSERT INTO "{r}".financeiro_agentes VALUES (gen_random_uuid())',
    ):
        await db.execute(text(comando))
    await db.commit()
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        nova = await _estrutura(db, r)
        assert nova == await _estrutura(db, modelo)
        assert nova["coluna"] == [("uuid", "YES", None)]
        assert [len(v) for v in nova.values()] == [1, 1, 1]
        assert "ON DELETE RESTRICT" in nova["chave"][0][1]
        # Sem carga: as equipes ficam sem fornecedor.
        vazias = text(f'SELECT count(*) FROM "{r}".equipes WHERE fornecedor_id IS NULL')
        assert await db.scalar(vazias) == 2
        await db.execute(
            text(
                f'UPDATE "{r}".equipes SET fornecedor_id ='
                f' (SELECT id FROM "{r}".financeiro_agentes) WHERE id = 101'
            )
        )
        await db.commit()
        with pytest.raises(IntegrityError, match="fk_equipes_fornecedor_id_financeiro_agentes"):
            await db.execute(text(f'DELETE FROM "{r}".financeiro_agentes'))
        await db.rollback()
        await _passo(db, mod, "downgrade")
        assert await _estrutura(db, r) == {"coluna": [], "chave": [], "indice": []}
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".equipes')) == 2
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


def test_o_historico_mostra_o_nome_do_fornecedor():
    assert leitura.fks("equipes")["fornecedor_id"].name == "financeiro_agentes"
    assert nomes.nome_campo("fornecedor_id") == "Fornecedor"


# ------------------------------------------------------------------ o uso no cadastro Financeiro


def test_o_texto_dos_usos_com_equipe():
    t, f = financeiro_agentes.texto_dos_usos, financeiro_agentes.frase_dos_usos
    assert t(0, 0, 0) == "sem uso"
    assert t(0, 0, 1) == "em uso em 1 equipe (Cadastros › Venda › Equipe)"
    assert t(0, 0, 2) == "em uso em 2 equipes (Cadastros › Venda › Equipe)"
    assert t(1, 0, 1) == "em uso em 1 conta e 1 equipe (Cadastros › Venda › Equipe)"
    assert t(2, 3, 1) == (
        "em uso em 2 contas, 3 tarefas da Contas › Gerente e 1 equipe (Cadastros › Venda › Equipe)"
    )
    assert f(0, 0, 1) == "Em uso em 1 equipe (Cadastros › Venda › Equipe)."


async def test_fornecedor_de_equipe_nao_sai_do_cadastro(client, db, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    usado = (await client.post(FORN, json={"nome": f"Usado {uuid4().hex[:6]}"})).json()["id"]
    livre = (await client.post(FORN, json={"nome": f"Livre {uuid4().hex[:6]}"})).json()["id"]
    equipe = await db.get(Equipe, 102)
    equipe.fornecedor_id = usado
    await db.commit()

    r = await client.delete(f"{FORN}/{usado}")
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "em_uso"
    assert "Em uso em 1 equipe (Cadastros › Venda › Equipe)." in str(r.json()["detail"])
    lote = {"ids": [usado, livre]}
    r = await client.post(f"{FORN}/excluir-varios", json={**lote, "so_conferir": True})
    assert r.json()["detalhes"] == {
        usado: "em uso em 1 equipe (Cadastros › Venda › Equipe)",
        livre: "sem uso",
    }
    r = await client.post(f"{FORN}/excluir-varios", json=lote)
    assert r.json()["excluidos"] == [livre]
    assert [x["id"] for x in r.json()["recusados"]] == [usado]

    # Tirado da equipe, sai.
    await db.refresh(equipe)
    assert str(equipe.fornecedor_id) == usado
    equipe.fornecedor_id = None
    await db.commit()
    assert (await client.delete(f"{FORN}/{usado}")).status_code == 204


async def test_o_desfazer_da_carga_deixa_o_fornecedor_da_equipe(db):
    """O cadastro que a carga criou e virou o Fornecedor de uma equipe fica, e os outros saem: nem
    o plano nem o DELETE (que o RESTRICT derrubaria inteiro) o levam."""
    nome = f"Da equipe {uuid4().hex[:6]}"
    agentes = [
        FinanceiroAgente(papel="fornecedor", nome=n, origem=carga.ORIGEM_CARGA)
        for n in (nome, f"Solto {uuid4().hex[:6]}")
    ]
    db.add_all(agentes)
    await db.commit()
    plano_antes = await carga.planejar_desfazer(db)
    assert {a.id for a in agentes} <= set(plano_antes.ids)

    equipe = await db.get(Equipe, 101)
    equipe.fornecedor_id = agentes[0].id
    await db.commit()
    plano = await carga.planejar_desfazer(db)
    assert agentes[0].id not in plano.ids and agentes[1].id in plano.ids
    assert ("fornecedor", nome, "em uso em 1 equipe (Cadastros › Venda › Equipe)") in plano.ficam

    # O plano feito ANTES da equipe escolher também não o leva: o DELETE confere na hora.
    _, cadastros = await carga.desfazer(db, plano_antes)
    await db.commit()
    assert cadastros == len(plano_antes.ids) - 1
    ficou = (await db.scalars(select(FinanceiroAgente.id))).all()
    assert agentes[0].id in ficou and agentes[1].id not in ficou
