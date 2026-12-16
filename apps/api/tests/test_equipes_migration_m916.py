"""M-916 (Prévia 165 E1, 15/12/2026): a tabela `equipes` (migration 0658 e o model).

Num schema rascunho, com o mínimo das tabelas que a 0658 lê:
- uma ponta só; a tabela, as travas e o índice iguais aos do model; o gatilho do Histórico;
- as 3 de hoje (101/1, 102/2, 103/3) e a próxima, a 4;
- código de equipe fora das três em conta, resposta pronta ou usuário: para e nada muda (201 e
  10001 em `users.sales_teams` passam);
- nenhuma tabela de hoje é mexida;
- o downgrade recusa com equipe além das 3 e, sem ela, apaga a tabela e a sequência.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text

from app.models import Base, Equipe

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0658_equipes.py"
DE_HOJE = [(101, 1, "Equipe 1"), (102, 2, "Equipe 2"), (103, 3, "Equipe 3")]
# As que mexem na mesma tabela depois da 0658: o model já tem as colunas delas.
DEPOIS = ("0661_equipes_fornecedor", "0662_equipes_comissao")


def _carregar(nome: str = "0658_equipes"):
    caminho = _MIGRATION.with_name(f"{nome}.py")
    spec = importlib.util.spec_from_file_location(f"migration_{nome}_m916", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0658_uma_ponta_e_so_a_tabela_nova():
    mod = _carregar()
    assert mod.revision == "0658_equipes"
    assert mod.down_revision == "0657_reembolso_novo_na_margem"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()

    codigo = _MIGRATION.read_text(encoding="utf-8").split('"""', 2)[2]
    codigo = "\n".join(linha.split("#")[0] for linha in codigo.splitlines())
    subida = codigo.split("def downgrade")[0]
    assert not re.search(
        r"\bUPDATE\s+\S+\s+SET\b|\bDELETE\s+FROM\b|\bALTER\s+TABLE\b|\bDROP\s+"
        r"|op\.(alter|add_column|drop|create_foreign_key|create_check)",
        subida,
    ), "nenhuma tabela de hoje é mexida"
    inseridos = re.findall(r'INSERT INTO "\{SCHEMA\}"\.(\S+)', subida)
    assert inseridos == ["{TABELA}"] and mod.TABELA == "equipes"
    assert "lock_timeout" in subida


async def _catalogo(db, schema: str) -> dict:
    def limpo(s):
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    p = {"s": schema, "t": "equipes"}
    colunas = await db.execute(
        text(
            "SELECT column_name, udt_name, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema = :s AND table_name = :t "
            "ORDER BY column_name"
        ),
        p,
    )
    constraints = await db.execute(
        text(
            "SELECT co.conname, co.contype::text, pg_get_constraintdef(co.oid) "
            "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
            "JOIN pg_namespace n ON n.oid = cl.relnamespace "
            "WHERE n.nspname = :s AND cl.relname = :t ORDER BY co.conname"
        ),
        p,
    )
    indices = await db.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = :s AND tablename = :t ORDER BY indexname"
        ),
        p,
    )
    sequencia = await db.execute(
        text(
            "SELECT sequencename, data_type::text, start_value, increment_by FROM pg_sequences "
            "WHERE schemaname = :s AND sequencename = 'equipes_numero_seq'"
        ),
        p,
    )
    return {
        "colunas": [(*r[:3], limpo(r[3])) for r in colunas.all()],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints.all()],
        "indices": [(r[0], limpo(r[1])) for r in indices.all()],
        "sequencia": [tuple(r) for r in sequencia.all()],
    }


@pytest_asyncio.fixture
async def rascunho(db):
    """Um schema só do teste, com o mínimo das tabelas que a 0658 lê, e `rodar(passo)`."""
    schema = f"{Base.metadata.schema}_m0658"
    mod = _carregar()
    mods = {m: _carregar(m) for m in DEPOIS} | {"": mod}
    for m in mods.values():
        m.SCHEMA = schema
    for comando in (
        f'DROP SCHEMA IF EXISTS "{schema}" CASCADE',
        f'CREATE SCHEMA "{schema}"',
        f'CREATE TABLE "{schema}".users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), '
        "sales_teams jsonb, commercial_team int)",
        f'CREATE TABLE "{schema}".store_info (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), '
        "sales_team int, commercial_team int)",
        f'CREATE TABLE "{schema}".atendimento_modelos (id uuid DEFAULT gen_random_uuid(), '
        "equipe int)",
        f'CREATE TABLE "{schema}".atendimento_modelos_desativados (equipe int)',
        f'CREATE TABLE "{schema}".alerts (equipe int)',
        f'CREATE TABLE "{schema}".financeiro_agentes (id uuid PRIMARY KEY)',
        f'CREATE FUNCTION "{schema}".historico_captura() RETURNS trigger LANGUAGE plpgsql '
        "AS $$ BEGIN RETURN NULL; END $$",
        # Como na produção: contas das três e sem equipe, código solto, lista vazia e JSON null.
        f'INSERT INTO "{schema}".store_info (sales_team, commercial_team) VALUES '
        "(101, 1), (101, 1), (102, 2), (103, 3), (NULL, NULL)",
        f'INSERT INTO "{schema}".users (sales_teams, commercial_team) VALUES '
        "('[101]', 1), ('[201, 10001]', NULL), ('[]', NULL), ('null', NULL), (NULL, NULL)",
        f'INSERT INTO "{schema}".atendimento_modelos (equipe) VALUES (103), (NULL)',
        f'INSERT INTO "{schema}".atendimento_modelos_desativados (equipe) VALUES (103)',
        f'INSERT INTO "{schema}".alerts (equipe) VALUES (101), (NULL)',
    ):
        await db.execute(text(comando))
    await db.commit()

    def _passo(conn, passo: str, qual: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mods[qual], passo)()

    async def rodar(passo: str, qual: str = "") -> None:
        conn = await db.connection()
        try:
            await conn.run_sync(_passo, passo, qual)
        except Exception:
            await db.rollback()
            raise
        await db.commit()

    yield schema, rodar
    await db.rollback()
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
    await db.commit()


async def test_0658_igual_ao_model_com_as_tres_e_a_proxima_e_a_4(db, rascunho, capsys):
    schema, rodar = rascunho
    await rodar("upgrade")
    saida = capsys.readouterr().out
    assert "Equipe 1: 2 conta(s)" in saida and "avisos guardados da equipe 101: 1" in saida
    assert "ATENÇÃO" not in saida

    for qual in DEPOIS:
        await rodar("upgrade", qual)
    da_migration = await _catalogo(db, schema)
    assert da_migration["colunas"] and da_migration["sequencia"]
    assert da_migration == await _catalogo(db, Base.metadata.schema)
    linhas = await db.execute(text(f'SELECT id, numero, nome FROM "{schema}".equipes ORDER BY id'))
    assert [tuple(r) for r in linhas.all()] == DE_HOJE
    gatilho = await db.execute(
        text(
            "SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = :s "
            "AND c.relname = 'equipes' AND t.tgname = 'historico_captura'"
        ),
        {"s": schema},
    )
    assert gatilho.scalar_one() == 1

    for valores, trava in (
        ("(105, 4, 'Norte')", "ck_equipes_id_do_numero"),
        ("(104, 4, 'EQUIPE 1')", "uq_equipes_nome"),
        ("(104, 4, '  ')", "ck_equipes_nome_preenchido"),
        (f"(104, 4, '{'x' * 121}')", "ck_equipes_nome_tamanho"),
    ):
        with pytest.raises(Exception, match=trava):
            await db.execute(
                text(f'INSERT INTO "{schema}".equipes (id, numero, nome) VALUES {valores}')
            )
        await db.rollback()
    # A próxima é a 4 (o setval do insert recusado não conta: o número veio escrito).
    proximo = await db.execute(text(f"SELECT nextval('\"{schema}\".equipes_numero_seq')"))
    assert proximo.scalar_one() == 4
    await db.rollback()


@pytest.mark.parametrize(
    ("comando", "mensagem"),
    [
        ("INSERT INTO {s}.store_info (sales_team) VALUES (7)", r"store_info\.sales_team = 7"),
        ("INSERT INTO {s}.atendimento_modelos (equipe) VALUES (104)", r"modelos\.equipe = 104"),
        (
            "INSERT INTO {s}.atendimento_modelos_desativados (equipe) VALUES (99)",
            r"desativados\.equipe = 99",
        ),
        (
            "INSERT INTO {s}.users (sales_teams) VALUES ('[101, 555]')",
            r"users\.sales_teams com 555: 1 usuário",
        ),
    ],
)
async def test_0658_para_com_codigo_fora_das_tres(db, rascunho, comando, mensagem):
    schema, rodar = rascunho
    await db.execute(text(comando.format(s=f'"{schema}"')))
    await db.commit()
    with pytest.raises(RuntimeError, match=mensagem):
        await rodar("upgrade")
    vazio = await _catalogo(db, schema)
    assert vazio["colunas"] == [] and vazio["sequencia"] == []


async def test_0658_avisa_conta_com_os_dois_numeros_diferentes_e_segue(db, rascunho, capsys):
    schema, rodar = rascunho
    await db.execute(
        text(f'INSERT INTO "{schema}".store_info (sales_team, commercial_team) VALUES (102, 3)')
    )
    await db.commit()
    await rodar("upgrade")
    assert "ATENÇÃO, 1 conta(s) com commercial_team 3 e sales_team 102" in capsys.readouterr().out


async def test_0658_downgrade_recusa_com_a_104_e_sem_ela_apaga(db, rascunho):
    schema, rodar = rascunho
    await rodar("upgrade")
    await db.execute(
        text(f"INSERT INTO \"{schema}\".equipes (id, numero, nome) VALUES (104, 4, 'Norte')")
    )
    await db.commit()
    with pytest.raises(RuntimeError, match="além das três de hoje"):
        await rodar("downgrade")
    assert (await _catalogo(db, schema))["colunas"]
    await db.execute(text(f'DELETE FROM "{schema}".equipes WHERE id = 104'))
    await db.commit()
    await rodar("downgrade")
    depois = await _catalogo(db, schema)
    assert depois["colunas"] == [] and depois["sequencia"] == []


async def test_o_preparo_dos_testes_tem_as_tres_e_a_sequencia_em_4(db):
    linhas = (await db.execute(select(Equipe).order_by(Equipe.id))).scalars().all()
    assert [(e.id, e.numero, e.nome) for e in linhas] == DE_HOJE
    assert (await db.execute(text("SELECT nextval('equipes_numero_seq')"))).scalar_one() == 4
