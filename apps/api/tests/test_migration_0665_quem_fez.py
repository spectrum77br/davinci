"""M-958: a migration 0665 troca o e-mail gravado como "quem fez" pelo nome, uma vez só, e desfaz.

Roda de verdade num schema descartável com uma cópia (sem chaves estrangeiras) das tabelas do model:
cada coluna da lista recebe uma linha de cada caso. Só pessoas e endereços inventados.
"""

# ruff: noqa: S608  (schema de teste, nada de fora)

from __future__ import annotations

import importlib.util
import itertools
import json
import re
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

from app.config import get_settings
from app.models import Base

_ARQUIVO = Path(__file__).parents[1] / "alembic/versions/0665_quem_fez_com_nome.py"
RASCUNHO = "m958_rascunho"


def _modulo():
    spec = importlib.util.spec_from_file_location("migration_0665", _ARQUIVO)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = RASCUNHO
    return mod


M = _modulo()
COLUNAS = [(t, c) for t, colunas in M.COLUNAS.items() for c in colunas]

ANA, SEM = "ana.inventada@teste.invalid", "sem.nome@teste.invalid"
FORA = "cliente@fora.invalid"  # não é de usuário nenhum
# o gravado → o que fica
CASOS = {
    ANA: "Ana Inventada",
    f" {ANA.upper()} ": "Ana Inventada",
    SEM: "—",
    FORA: FORA,
    "Ana Inventada": "Ana Inventada",
    "sistema": "sistema",
    f"feito por {ANA} em 01/12": "feito por Ana Inventada em 01/12",
    f"Devoluções ({SEM})": "Devoluções (—)",
}


def _tabelas() -> dict[str, sa.Table]:
    return {t.name: t for t in Base.metadata.tables.values()}


def test_a_lista_bate_com_o_model_e_nenhuma_coluna_de_quem_fez_ficou_de_fora():
    tabelas = _tabelas()
    listadas = {*COLUNAS, *((t, c) for t, (c, _) in {**M.FRASES, **M.JSONS}.items())}
    for tabela, coluna in listadas:
        assert coluna in tabelas[tabela].c, f"{tabela}.{coluna}"
    # Texto com nome de "quem fez" que NÃO guarda a pessoa, e por quê.
    de_proposito = {
        ("mail_message_meta", "vinculado_por"),  # o jeito: "pedido", "manual"…
        ("historico_evento", "ator_nome"),  # o Histórico lê o nome pelo id (M-953)
        ("chamado_propostas", "por_onde"),  # o caminho da proposta
        ("nf_faturador", "usuario"),  # o login da ferramenta
        ("garantia_log", "user_nome"),  # só aceita linha nova: o gatilho recusa o UPDATE
    }
    nome_de_quem_fez = re.compile(
        r"(_por|^por|_por_nome|_por_anterior|^ator_nome|^autor_nome|^user_nome|^usuario_nome)$"
    )
    achadas = {
        (t.name, c.name)
        for t in tabelas.values()
        for c in t.columns
        if isinstance(c.type, sa.String)
        and not isinstance(c.type, sa.Enum)
        and (
            nome_de_quem_fez.search(c.name)
            or c.name in ("por_onde",)
            or (t.name, c.name) in {("nf_faturador", "usuario")}
        )
    }
    assert achadas - listadas == de_proposito


def test_uma_cabeca_so():
    raiz = Path(__file__).parents[1]
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert script.get_revision("0665_quem_fez_com_nome") is not None


def test_o_endereco_no_meio_da_frase_nao_muda():
    """A caixa pode ter o mesmo endereço do e-mail de um usuário: só o lugar de quem fez muda."""
    nomes = {ANA: "Ana Inventada", SEM: "—"}
    for igual in (f"E-mail recebido na caixa {ANA}", f"para: {ANA}", f"({ANA})", f"a por{ANA}"):
        assert M._trocar_frase(igual, nomes) == igual
    for antes, depois in {
        f"E-mail vinculado ao pedido 9 por {ANA}.": (
            "E-mail vinculado ao pedido 9 por Ana Inventada."
        ),
        f"Chamado SC-1 agrupado neste por {SEM}.": "Chamado SC-1 agrupado neste por —.",
        f"tirada do robô por {ANA}": "tirada do robô por Ana Inventada",
        f"Comentário ocultado no Instagram pelo DaVinci ({ANA}).": (
            "Comentário ocultado no Instagram pelo DaVinci (Ana Inventada)."
        ),
        f"Brinde adicionado ao pedido 1: x (por {ANA}).": (
            "Brinde adicionado ao pedido 1: x (por Ana Inventada)."
        ),
        f"vinculado por {FORA}, caixa {ANA}": f"vinculado por {FORA}, caixa {ANA}",
    }.items():
        assert M._trocar_frase(antes, nomes) == depois
    # JSON: as frases de dentro; um endereço solto fica; com chave, só ela.
    alertas = [{"codigo": "x", "texto": f"ignorado por {ANA}", "para": ANA, "n": 2}]
    assert M._trocar_json(alertas, nomes, None) == [
        {"codigo": "x", "texto": "ignorado por Ana Inventada", "para": ANA, "n": 2}
    ]
    assert M._trocar_json({"atribuida_por": SEM, "outro": ANA}, nomes, "atribuida_por") == {
        "atribuida_por": "—",
        "outro": ANA,
    }


@pytest.fixture
async def rascunho(db):
    """As tabelas da lista num schema à parte, só com a chave obrigatória."""
    con = await db.connection()
    origem = get_settings().database_schema
    await con.execute(sa.text(f"DROP SCHEMA IF EXISTS {RASCUNHO} CASCADE"))
    await con.execute(sa.text(f"CREATE SCHEMA {RASCUNHO}"))
    nomes = {"users", *M.COLUNAS, *M.FRASES, *M.JSONS}
    tabelas = _tabelas()
    for nome in sorted(nomes):
        await con.execute(
            sa.text(f'CREATE TABLE {RASCUNHO}.{nome} (LIKE "{origem}".{nome} INCLUDING INDEXES)')
        )
        chave = {c.name for c in tabelas[nome].primary_key}
        for c in tabelas[nome].columns:
            if c.name not in chave and not c.nullable:
                await con.execute(
                    sa.text(f'ALTER TABLE {RASCUNHO}.{nome} ALTER "{c.name}" DROP NOT NULL')
                )
    for email, nome in ((ANA, " Ana Inventada "), (SEM, None)):
        await con.execute(
            sa.text(f"INSERT INTO {RASCUNHO}.users (id, email, name) VALUES (:i, :e, :n)"),
            {"i": uuid4(), "e": email, "n": nome},
        )
    yield con


_n = itertools.count(1)


def _chave(tabela: str) -> dict:
    """Uma chave primária nova, do tipo de cada coluna."""
    n, saida = next(_n), {}
    for c in _tabelas()[tabela].primary_key:
        tipo = c.type.python_type
        saida[c.name] = (
            uuid4()
            if tipo.__name__ == "UUID"
            else date(2026, 1, 1) + timedelta(days=n)
            if tipo is date
            else n
            if tipo is int
            else f"k{n}"
        )
    return saida


async def _por(con, tabela: str, **valores) -> dict:
    chave = _chave(tabela)
    tudo = {**chave, **valores}
    cols = ", ".join(f'"{c}"' for c in tudo)
    vals = ", ".join(
        f"CAST(:{c} AS jsonb)" if isinstance(v, (dict, list)) else f":{c}" for c, v in tudo.items()
    )
    await con.execute(
        sa.text(f"INSERT INTO {RASCUNHO}.{tabela} ({cols}) VALUES ({vals})"),
        {c: json.dumps(v) if isinstance(v, (dict, list)) else v for c, v in tudo.items()},
    )
    return chave


async def _ler(con, tabela: str, coluna: str, chave: dict):
    onde = " AND ".join(f'"{c}" = :{c}' for c in chave)
    sql = f'SELECT "{coluna}" FROM {RASCUNHO}.{tabela} WHERE {onde}'
    return await con.scalar(sa.text(sql), chave)


async def _rodar(con, funcao) -> None:
    def _f(sinc):
        with Operations.context(MigrationContext.configure(sinc)):
            funcao()

    await con.run_sync(_f)


@pytest.mark.asyncio
async def test_troca_em_cada_coluna_guarda_o_antigo_e_desfaz(rascunho, capsys):
    con = rascunho
    postos = [
        (t, c, antes, depois, await _por(con, t, **{c: antes}))
        for t, c in COLUNAS
        for antes, depois in CASOS.items()
    ]
    frase = f"Réplica cancelada por {ANA} antes de sair — caixa {SEM}"
    nova = f"Réplica cancelada por Ana Inventada antes de sair — caixa {SEM}"
    for t, quem in (("chamado_mensagem", "tipo"), ("atendimento_mensagens", "autor")):
        postos.append(
            (t, "texto", frase, nova, await _por(con, t, texto=frase, **{quem: "sistema"}))
        )
        # A mensagem de gente (cliente, loja) nunca muda, nem com a mesma frase.
        de_gente = "resposta" if quem == "tipo" else "cliente"
        postos.append(
            (t, "texto", frase, frase, await _por(con, t, texto=frase, **{quem: de_gente}))
        )
    for t, c, antes, depois in (
        (
            "mail_message_meta",
            "alertas",
            [{"texto": f"ignorado por {ANA}", "por": "u1"}],
            [{"texto": "ignorado por Ana Inventada", "por": "u1"}],
        ),
        (
            "atendimento_trocas",
            "passos",
            [{"passo": "iniciada", "ok": True, "detalhe": f"por {SEM}"}],
            [{"passo": "iniciada", "ok": True, "detalhe": "por —"}],
        ),
        (
            "alerts",
            "payload",
            {"atribuida_por": ANA, "tarefa": f"ligar para {ANA}"},
            {"atribuida_por": "Ana Inventada", "tarefa": f"ligar para {ANA}"},
        ),
        ("alerts", "payload", {"maiores": [FORA]}, {"maiores": [FORA]}),
    ):
        postos.append((t, c, antes, depois, await _por(con, t, **{c: antes})))
    usuarios = (await con.execute(sa.text(f"SELECT * FROM {RASCUNHO}.users ORDER BY id"))).all()

    await _rodar(con, M.upgrade)

    for t, c, _antes, depois, chave in postos:
        assert await _ler(con, t, c, chave) == depois, f"{t}.{c}"
    mudaram = [p for p in postos if p[2] != p[3]]
    copia = (
        await con.execute(
            sa.text(f"SELECT tabela, coluna, antes, depois FROM {RASCUNHO}.{M.COPIA}")
        )
    ).all()
    assert len(copia) == len(mudaram)
    assert {(t, c) for t, c, *_ in copia} == {(t, c) for t, c, *_ in mudaram}
    assert (
        await con.execute(sa.text(f"SELECT * FROM {RASCUNHO}.users ORDER BY id"))
    ).all() == usuarios
    saida = capsys.readouterr().out
    assert "@" not in saida and "não existe" not in saida, "a saída só conta, sem e-mail"

    # Desfazer: volta o antigo; o que alguém mudou depois da migration fica.
    t, c, _a, _d, chave_mexida = mudaram[0]
    onde = " AND ".join(f'"{k}" = :{k}' for k in chave_mexida)
    await con.execute(
        sa.text(f"UPDATE {RASCUNHO}.{t} SET \"{c}\" = 'Bia Inventada' WHERE {onde}"), chave_mexida
    )
    await _rodar(con, M.downgrade)
    assert await _ler(con, t, c, chave_mexida) == "Bia Inventada"
    for t, c, antes, _depois, chave in postos:
        if chave is not chave_mexida:
            assert await _ler(con, t, c, chave) == antes, f"{t}.{c}"
    assert await con.scalar(sa.text(f"SELECT to_regclass('{RASCUNHO}.{M.COPIA}')")) is None


@pytest.mark.asyncio
async def test_rodar_com_nada_para_trocar(rascunho):
    """O caso de quase todas as colunas em produção: nada igual a e-mail de usuário."""
    chave = await _por(rascunho, "conciliacao_pedidos", conferido_por="Ana Inventada")
    await _rodar(rascunho, M.upgrade)
    assert await rascunho.scalar(sa.text(f"SELECT count(*) FROM {RASCUNHO}.{M.COPIA}")) == 0
    assert await _ler(rascunho, "conciliacao_pedidos", "conferido_por", chave) == "Ana Inventada"
    await _rodar(rascunho, M.downgrade)
