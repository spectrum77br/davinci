"""A conversão única do Atendimento por equipe (M-963, migration 0673), rodada de verdade.

O que não pode falhar: só mudam a cairo sa, o thatcher, os três grupos e as permissões dos membros
deles; qualquer coisa diferente do esperado para ANTES de gravar; o log diz quem entra e quem sai,
com os números só pelo final; e a volta devolve tudo.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import UUID

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text

from app.models import (
    AcessoGrupo,
    AcessoGrupoMembro,
    AtendimentoCanal,
    AtendimentoLojaPessoa,
    Base,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.services import acesso_grupos
from app.services.atendimento import acesso, escopo
from tests.lojas_da_pessoa import chave, ligar_o_numero

pytestmark = pytest.mark.lojas_por_pessoa  # a regra de verdade, sem o legado do conftest

CAIRO = UUID("dc20330d-e9f6-47b7-acd8-9546e5cc5b04")
THATCHER = UUID("bd4b1a26-71ab-475c-a453-869b7a466a02")
VER = {"view": True, "edit": False, "delete": False}
EDITAR = {"view": True, "edit": True, "delete": False}


@pytest.fixture
async def m0673(db):
    arquivo = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "0673_atendimento_por_equipe.py"
    )
    spec = importlib.util.spec_from_file_location("m0673", arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = Base.metadata.schema
    yield mod
    await db.rollback()
    await db.execute(text(f'DROP TABLE IF EXISTS "{mod.SCHEMA}".{mod.ANTES}'))
    await db.execute(delete(AcessoGrupoMembro))
    await db.execute(delete(AcessoGrupo))
    await db.commit()


async def _passo(db, mod, passo: str) -> None:
    def _executar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    await (await db.connection()).run_sync(_executar)
    await db.commit()
    db.expire_all()


async def _retrato(db) -> dict:
    """Tudo o que a conversão pode mexer, como está."""
    db.expire_all()
    pessoas = (await db.scalars(select(User))).all()
    grupos = (await db.scalars(select(AcessoGrupo))).all()
    return {
        **{u.name: (u.sales_teams, acesso_grupos.limpar(u.permissions), u.status) for u in pessoas},
        **{g.nome: dict(g.permissoes) for g in grupos},
    }


@pytest.fixture
async def mundo(db):
    """As duas pessoas, a londres (Vendas), uma de outro grupo, os grupos e um número do Zap."""

    def pessoa(nome, ident=None, **campos):
        extra = {"id": ident} if ident else {}
        u = User(
            name=nome,
            email=f"{nome.replace(' ', '-')}@exemplo.test",
            open_id=f"t:{nome}",
            role=UserRole.USER,
            status=UserStatus.ACTIVE,
            permissions={},
            **extra,
            **campos,
        )
        db.add(u)
        return u

    caixa = {"atendimento_caixa": VER}
    grupos = {
        7: ("Cairo SA", {**caixa, "atendimento_sites": EDITAR}),
        5: ("Chamados e devoluções", {**caixa, "chamados": EDITAR}),
        2: ("Vendas", {**caixa, "produtos": VER}),
        6: ("Churchill", {**caixa, "margem": VER}),
    }
    db.add_all(AcessoGrupo(id=i, nome=n, permissoes=p) for i, (n, p) in grupos.items())
    cairo, thatcher = pessoa("cairo sa", CAIRO), pessoa("thatcher", THATCHER)
    londres, churchill = pessoa("londres", sales_teams=[101]), pessoa("churchill")
    await db.flush()
    for u, gids in ((cairo, [7]), (thatcher, [5]), (londres, [2, 6]), (churchill, [6])):
        db.add_all(AcessoGrupoMembro(grupo_id=g, user_id=u.id) for g in gids)
        u.permissions = acesso_grupos.calcular(
            {"controle_estoque_see_all": True}, [grupos[g][1] for g in gids]
        )
    contas = {
        "kia": StoreInfo(user_id=cairo.id, platform="shopee", account_name="kia", sales_team=101),
        "vita": StoreInfo(user_id=cairo.id, platform="ml", account_name="vita", sales_team=103),
        "agil": StoreInfo(user_id=cairo.id, platform="shopee", account_name="agil"),
    }
    db.add_all(contas.values())
    canais = {
        n: AtendimentoCanal(plataforma="whatsapp", canal="zap", externo_ref=f"zap:{n}")
        for n in ("1001", "1002")
    }
    db.add_all(canais.values())
    await db.flush()
    db.add_all(
        AtendimentoLojaPessoa(user_id=u.id, chave=chave("f", f.id))
        for u, fichas in ((cairo, contas.values()), (londres, [contas["kia"], contas["vita"]]))
        for f in fichas
    )
    await db.commit()
    await ligar_o_numero(db, canais["1001"], "+55 11 90000-4321", contas["kia"])
    await ligar_o_numero(db, canais["1002"], "+55 11 90000-8765", contas["agil"])
    # Só os ids: o teste recarrega tudo a cada passo.
    return {n: x.id for n, x in (contas | canais).items()}


async def test_sobe_e_desce_so_o_que_deve(db, m0673, mundo, capsys):
    antes = await _retrato(db)
    await _passo(db, m0673, "upgrade")
    depois = await _retrato(db)

    for nome in ("cairo sa", "thatcher"):
        assert depois[nome][0] == [101, 102, 103]
    assert depois["londres"][0] == [101]
    for grupo in ("Cairo SA", "Chamados e devoluções", "Vendas"):
        assert depois[grupo] == {**antes[grupo], "atendimento_zap": EDITAR}
    assert depois["Churchill"] == antes["Churchill"] and depois["churchill"] == antes["churchill"]
    for nome in ("cairo sa", "thatcher", "londres"):
        assert depois[nome][1] == {**antes[nome][1], "atendimento_zap": EDITAR}
    londres = await db.scalar(select(User).where(User.name == "londres"))
    assert londres.permissions["controle_estoque_see_all"] is True, "a chave solta fica"

    # O código de verdade, com o que a conversão gravou. Desde a M-981 (16/12/2026) a chave do Zap
    # dá TODOS os números ligados (o 1002 é de conta sem equipe); as contas seguem pela equipe.
    assert acesso.responde_zap(londres)
    todos = {mundo["1001"], mundo["1002"]}
    assert (await escopo.escopo_do_atendimento(db, londres)).canal_ids == todos
    thatcher = await db.get(User, THATCHER)
    s = await escopo.escopo_do_atendimento(db, thatcher)
    assert s.canal_ids == todos and mundo["agil"] not in s.store_info_ids

    log = capsys.readouterr().out
    assert "cairo sa: contas 3 → 2; entram 0; saem 1: shopee agil (sem equipe)" in log
    assert "londres: contas 2 → 1; entram 0; saem 1: ml vita (Equipe 3)" in log
    assert "thatcher: contas 0 → 2" in log and "londres: Zap 2 → 1" in log
    assert "4321" in log and "8765: contas 1: shopee agil (sem equipe); só administrador" in log
    assert "90000" not in log, "nunca o telefone inteiro"

    await _passo(db, m0673, "downgrade")
    assert await _retrato(db) == antes
    assert await db.scalar(select(AtendimentoLojaPessoa.user_id).limit(1)) is not None
    await _passo(db, m0673, "upgrade")  # e sobe de novo
    assert await _retrato(db) == depois


@pytest.mark.parametrize(
    ("estrago", "diz"),
    [
        ("UPDATE {s}.users SET name = 'cairo' WHERE name = 'cairo sa'", "cairo sa: o nome"),
        ("UPDATE {s}.users SET status = 'suspended' WHERE name = 'thatcher'", "thatcher: o nome"),
        ("UPDATE {s}.users SET role = 'admin' WHERE name = 'cairo sa'", "cairo sa: o nome"),
        ("UPDATE {s}.users SET sales_teams = '[102]' WHERE name = 'cairo sa'", "já tem as equipes"),
        ("UPDATE {s}.acesso_grupos SET nome = 'Vendedores' WHERE id = 2", "grupo 2"),
        (
            "UPDATE {s}.acesso_grupos SET permissoes = permissoes - 'atendimento_caixa'"
            " WHERE id = 5",
            "sem Atendimento › Caixa",
        ),
        (
            "UPDATE {s}.users SET permissions = permissions - 'margem' WHERE name = 'londres'",
            "londres ganha margem (view)",
        ),
    ],
)
async def test_para_sem_gravar_nada_se_algo_nao_bate(db, m0673, mundo, estrago, diz):
    await db.execute(text(estrago.format(s=f'"{m0673.SCHEMA}"')))
    await db.commit()
    antes = await _retrato(db)
    with pytest.raises(m0673.NaoBateError, match=diz.replace("(", r"\(").replace(")", r"\)")):
        await _passo(db, m0673, "upgrade")
    await db.rollback()
    assert await _retrato(db) == antes
    ficou = await db.scalar(
        text("SELECT to_regclass(:t)"), {"t": f'"{m0673.SCHEMA}".{m0673.ANTES}'}
    )
    assert ficou is None


async def test_num_banco_sem_ninguem_da_m963_nao_faz_nada(db, m0673, make_user, capsys):
    await make_user()
    await _passo(db, m0673, "upgrade")
    assert "nada a fazer" in capsys.readouterr().out
    await _passo(db, m0673, "downgrade")
    assert "nada foi gravado" in capsys.readouterr().out


def test_a_ordem_das_migracoes(m0673):
    assert m0673.revision == "0673_atendimento_por_equipe"
