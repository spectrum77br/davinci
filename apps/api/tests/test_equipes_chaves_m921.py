"""M-921 (Prévia 165 E2, 15/12/2026): contas, usuários e respostas prontas só apontam para equipe
que existe no cadastro (migration 0659 e os models).

Roda a migration de verdade no schema de teste, que nasce do model: primeiro a volta (o "antes":
sem as chaves e com o CHECK 1, 2, 3), depois a subida, e o resultado tem de ser igual ao do model.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import Base
from tests.colunas_antes_da_0676 import colunas_de_antes

_RAIZ = Path(__file__).resolve().parent.parent
S = Base.metadata.schema
CHAVES = {
    "fk_users_commercial_team_equipes": ("commercial_team", "numero", "RESTRICT"),
    "fk_store_info_commercial_team_equipes": ("commercial_team", "numero", "RESTRICT"),
    "fk_store_info_sales_team_equipes": ("sales_team", "id", "RESTRICT"),
    "fk_atendimento_modelos_equipe_equipes": ("equipe", "id", "RESTRICT"),
    "fk_atendimento_modelos_desativados_equipe_equipes": ("equipe", "id", "CASCADE"),
}
CHECKS = {"ck_users_commercial_team_valid", "ck_store_info_commercial_team_valid"}


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0659", _RAIZ / "alembic/versions/0659_equipes_chaves.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = S
    return mod


mod = _carregar()


async def _rodar(db, passo: str) -> None:
    def _executar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    conn = await db.connection()
    await conn.run_sync(_executar)
    await db.commit()


async def _travas(db) -> dict[str, tuple[str, bool]]:
    """nome → (definição, validada): as chaves para `equipes` e os CHECKs de `commercial_team`. As
    das tabelas da Comissão (M-955) vêm depois, com a migration delas."""
    linhas = await db.execute(
        text(
            "SELECT c.conname, pg_get_constraintdef(c.oid), c.convalidated FROM pg_constraint c"
            " JOIN pg_namespace n ON n.oid = c.connamespace WHERE n.nspname = :n"
            " AND (c.confrelid = to_regclass(:e) OR c.conname LIKE 'ck_%commercial_team%')"
            " AND c.conname NOT LIKE 'fk_comissao_%'"
        ),
        {"n": S, "e": f'"{S}".equipes'},
    )
    achadas = {
        nome: (re.sub(rf'"?{re.escape(S)}"?\.', "", definicao), ok)
        for nome, definicao, ok in linhas
    }
    await db.commit()
    return achadas


async def _sql(db, consulta: str, **p) -> None:
    await db.execute(text(consulta.format(s=f'"{S}"')), p)
    await db.commit()


async def _recusa(db, consulta: str, nome: str, **p) -> None:
    with pytest.raises(IntegrityError, match=nome):
        await _sql(db, consulta, **p)
    await db.rollback()


async def _limpar(db) -> None:
    for tabela in ("atendimento_modelos_desativados", "atendimento_modelos", "store_info"):
        await _sql(db, f"DELETE FROM {{s}}.{tabela}")
    await _sql(db, "UPDATE {s}.users SET commercial_team = NULL")
    await _sql(db, "DELETE FROM {s}.equipes WHERE id > 103")


@pytest.fixture
async def do_model(db):
    """As travas do model; deixa o banco como era ANTES da 0659 e, no fim, como é no model. A
    Equipe do usuário (e a chave dela), que saiu na 0676 (M-977), volta só durante o teste."""
    async with colunas_de_antes(db):
        travas = await _travas(db)
        await _rodar(db, "downgrade")
        yield travas
        await db.rollback()
        if not CHAVES.keys() <= (await _travas(db)).keys():
            await _limpar(db)
            await _rodar(db, "upgrade")


def test_revisao_e_uma_ponta_so():
    assert (mod.revision, mod.down_revision) == ("0659_equipes_chaves", "0658_equipes")
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1


async def test_sobe_igual_ao_model_e_desce_para_o_de_antes(db, do_model):
    antes = await _travas(db)
    assert antes.keys() == CHECKS
    for definicao, _ok in antes.values():
        assert definicao == "CHECK ((commercial_team = ANY (ARRAY[1, 2, 3])))"

    await _rodar(db, "upgrade")
    depois = await _travas(db)
    assert depois == do_model
    assert depois == {
        nome: (f"FOREIGN KEY ({coluna}) REFERENCES equipes({alvo}) ON DELETE {regra}", True)
        for nome, (coluna, alvo, regra) in CHAVES.items()
    }
    await _rodar(db, "downgrade")
    assert await _travas(db) == antes


async def _conta(db, dono, **campos) -> str:
    id_ = str(uuid4())
    colunas = ", ".join(campos)
    valores = ", ".join(f":{c}" for c in campos)
    await _sql(
        db,
        f"INSERT INTO {{s}}.store_info (id, user_id, platform, {colunas})"
        f" VALUES (CAST(:id AS uuid), :dono, 'shopee', {valores})",
        id=id_,
        dono=dono,
        **campos,
    )
    return id_


async def _resposta(db, equipe: int | None) -> str:
    id_ = str(uuid4())
    await _sql(
        db,
        "INSERT INTO {s}.atendimento_modelos (id, titulo, texto, equipe)"
        " VALUES (CAST(:id AS uuid), 'Resposta de teste', 'Olá', :e)",
        id=id_,
        e=equipe,
    )
    return id_


async def test_so_equipe_do_cadastro_e_a_que_esta_em_uso_nao_sai(db, do_model, make_user):
    dono = (await make_user()).id
    await _conta(db, dono, sales_team=101, commercial_team=1)
    conta = await _conta(db, dono, sales_team=None)
    sem_equipe = await _resposta(db, None)
    await _rodar(db, "upgrade")

    # Sem a Equipe 4 no cadastro, nenhum dos cinco aceita.
    u = "UPDATE {s}."
    await _recusa(
        db, u + "store_info SET sales_team = 104 WHERE id = :i", "fk_store_info_sales_team", i=conta
    )
    await _recusa(db, u + "store_info SET commercial_team = 4", "fk_store_info_commercial_team")
    await _recusa(db, u + "users SET commercial_team = 4", "fk_users_commercial_team")
    await _recusa(db, u + "atendimento_modelos SET equipe = 104", "fk_atendimento_modelos_equipe")
    desativa = (
        "INSERT INTO {s}.atendimento_modelos_desativados (modelo_id, equipe)"
        " VALUES (CAST(:m AS uuid), :e)"
    )
    await _recusa(db, desativa, "desativados_equipe", m=sem_equipe, e=104)
    # Nem o número no lugar do código.
    await _recusa(db, u + "store_info SET sales_team = 1", "fk_store_info_sales_team")

    # Com ela, os dois números são aceitos (antes, o CHECK recusava o 4) e, em uso, ela não sai:
    # cada um dos quatro segura sozinho.
    await _sql(db, "INSERT INTO {s}.equipes (id, numero, nome) VALUES (104, 4, 'Norte')")
    await _sql(db, desativa, m=sem_equipe, e=104)
    await _sql(db, desativa, m=sem_equipe, e=102)
    apaga = "DELETE FROM {s}.equipes WHERE id = 104"
    for tabela, coluna, valor, linha in (
        ("store_info", "sales_team", 104, conta),
        ("store_info", "commercial_team", 4, conta),
        ("users", "commercial_team", 4, dono),
        ("atendimento_modelos", "equipe", 104, sem_equipe),
    ):
        await _sql(db, f"{u}{tabela} SET {coluna} = {valor} WHERE id = :i", i=linha)
        await _recusa(db, apaga, f"fk_{tabela}_{coluna}_equipes")
        await _sql(db, f"{u}{tabela} SET {coluna} = NULL WHERE id = :i", i=linha)
    # Sem uso, sai e leva as desativações dela (as da outra equipe ficam).
    await _sql(db, apaga)
    sobrou = await db.execute(
        text(f'SELECT equipe FROM "{S}".atendimento_modelos_desativados ORDER BY 1')
    )
    assert [x for (x,) in sobrou] == [102]
    await db.commit()


@pytest.mark.parametrize(
    ("semente", "achado"),
    [
        ("UPDATE {s}.store_info SET sales_team = 7", r"store_info\.sales_team = 7: 1 linha"),
        ("UPDATE {s}.store_info SET sales_team = 1", r"store_info\.sales_team = 1: 1 linha"),
        (
            "INSERT INTO {s}.atendimento_modelos (id, titulo, texto, equipe)"
            " VALUES (gen_random_uuid(), 'x', 'x', 104)",
            r"atendimento_modelos\.equipe = 104: 1 linha",
        ),
    ],
)
async def test_valor_fora_do_cadastro_para_tudo_e_nada_muda(
    db, do_model, make_user, semente, achado
):
    await _conta(db, (await make_user()).id, sales_team=101, commercial_team=1)
    await _sql(db, semente)
    antes = await _travas(db)
    with pytest.raises(RuntimeError, match=achado) as erro:
        await _rodar(db, "upgrade")
    assert "há equipe que não está no cadastro. Nada feito." in str(erro.value)
    await db.rollback()
    assert await _travas(db) == antes


@pytest.mark.parametrize("onde", ["store_info", "users"])
async def test_a_volta_com_equipe_4_em_uso_para_e_sem_ela_volta_o_check(
    db, do_model, make_user, onde
):
    dono = (await make_user()).id
    await _conta(db, dono, sales_team=103, commercial_team=3)
    await _rodar(db, "upgrade")
    await _sql(db, "INSERT INTO {s}.equipes (id, numero, nome) VALUES (104, 4, 'Norte')")
    await _sql(db, f"UPDATE {{s}}.{onde} SET commercial_team = 4")
    com_chaves = await _travas(db)
    with pytest.raises(RuntimeError, match=rf"{onde}\.commercial_team = 4: 1 linha"):
        await _rodar(db, "downgrade")
    await db.rollback()
    assert await _travas(db) == com_chaves

    await _sql(db, f"UPDATE {{s}}.{onde} SET commercial_team = 3")
    await _rodar(db, "downgrade")
    assert (await _travas(db)).keys() == CHECKS
    await _recusa(db, f"UPDATE {{s}}.{onde} SET commercial_team = 4", f"ck_{onde}_commercial_team")
