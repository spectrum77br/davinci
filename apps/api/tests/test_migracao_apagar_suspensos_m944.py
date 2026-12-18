"""M-944 (16/12/2026): a 0670 apaga de vez os 2 usuários suspensos sem nome, e só eles.

Roda a migration de verdade no schema de teste (as chaves para `users.id` são as do model), com
pessoas FABRICADAS com os ids da lista: nunca a produção. Cada um sai sozinho; quem tem alguma coisa
que o segura fica, com o motivo no log, e os outros seguem. Os testes somam o africa e o cairo à lista
para provar quem é segurado; na de verdade os dois não estão.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
import pytest_asyncio
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text

from app.historico import nomes, sistema
from app.models import (
    BackgroundJob,
    BackgroundJobType,
    Base,
    BlingOrder,
    HistoricoAlteracao,
    HistoricoEvento,
    Imobilizado,
    MailMailbox,
    MailMailboxSettings,
    StockCheck,
    StoreInfo,
    Tarefa,
    User,
    UserRole,
    UserSettings,
    UserStatus,
)
from app.models.garantia import Garantia, GarantiaLog
from tests.colunas_antes_da_0676 import colunas_de_antes

_RAIZ = Path(__file__).resolve().parent.parent


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0670", _RAIZ / "alembic/versions/0670_apagar_usuarios_suspensos.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = Base.metadata.schema
    return mod


mod = _carregar()
DE_VERDADE = mod.PESSOAS
mod.PESSOAS = (
    ("7ec91f06-5ffe-4cb2-877e-c12ca0681c02", "africa"),
    ("9f89ffdb-9bf0-4062-8845-742f3ad603e1", "cairo"),
    *DE_VERDADE,
)
AFRICA, CAIRO, SEM_1, SEM_2 = (UUID(i) for i, _ in mod.PESSOAS)


@pytest_asyncio.fixture
async def colunas(db):
    """A 0670 lê `users.commercial_team`, que saiu na 0676 (M-977): de volta só no teste."""
    async with colunas_de_antes(db):
        yield


async def _rodar(db, passo: str) -> None:
    def _executar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    conn = await db.connection()
    await conn.run_sync(_executar)
    await db.commit()
    db.expire_all()


async def _semear(db, **mudar) -> None:
    """Os 4 como na produção em 15/12, mais um administrador, uma pessoa ativa e outra suspensa que
    não está na lista. `mudar` = {"africa": {campo: valor}}."""
    valores = {
        # A Equipe única saiu do usuário na M-977 (0676): só as das contas.
        "africa": {"id": AFRICA, "name": " Africa ", "sales_teams": [101]},
        "cairo": {"id": CAIRO, "name": "cairo", "sales_teams": [201, 10001]},
        "sem1": {"id": SEM_1, "name": None},
        "sem2": {"id": SEM_2, "name": "  "},
        "adm": {"name": "adm", "role": UserRole.ADMIN, "status": UserStatus.ACTIVE},
        "ativo": {"name": "ativo", "status": UserStatus.ACTIVE},
        "outro suspenso": {"name": "outro suspenso"},
    }
    for chave, campos in valores.items():
        email = f"{chave.replace(' ', '')}@davinci-test.com"
        base = {
            "open_id": f"email:{email}",
            "email": email,
            "role": UserRole.USER,
            "status": UserStatus.SUSPENDED,
        }
        db.add(User(**{**base, **campos, **mudar.get(chave, {})}))
    await db.commit()


async def _ids(db) -> set[str]:
    return {u.email.split("@")[0] for u in (await db.execute(select(User))).scalars()}


TODOS = {"africa", "cairo", "sem1", "sem2", "adm", "ativo", "outrosuspenso"}
FICAM = {"adm", "ativo", "outrosuspenso"}


async def _de(db, email: str) -> User:
    return (
        await db.execute(select(User).where(User.email == f"{email}@davinci-test.com"))
    ).scalar_one()


def test_revisao_e_uma_ponta_so():
    assert mod.revision == "0670_apagar_usuarios_suspensos"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1
    assert mod.revision in {r.revision for r in roteiro.walk_revisions()}
    # Só os 2 sem nome: africa e cairo ficam.
    assert [(i[:8], nome) for i, nome in DE_VERDADE] == [("ee8a880e", ""), ("7e72b4c5", "")]
    # Cada tabela da lista existe e tem mesmo uma chave CASCADE para `users`.
    cascade = {
        t.name
        for t in Base.metadata.tables.values()
        for fk in t.foreign_keys
        if fk.column.table.name == "users" and (fk.ondelete or "").upper() == "CASCADE"
    }
    # M-1037 (17/12/2026): organizar_previas saiu do model (a 0693 apaga a tabela).
    assert mod.LEVA_JUNTO - {"organizar_previas"} <= cascade


async def test_sem_nada_que_segure_os_quatro_saem(db, colunas, capsys):
    await _semear(db)
    ativo = await _de(db, "ativo")
    caixa = MailMailbox(
        owner_user_id=(await _de(db, "adm")).id,
        label="caixa de teste",
        config_enc=b"x",
        agent_token_hash="h" * 64,
    )
    vazia = MailMailbox(
        owner_user_id=(await _de(db, "adm")).id,
        label="caixa de teste 2",
        config_enc=b"x",
        agent_token_hash="i" * 64,
    )
    db.add_all([caixa, vazia])
    await db.flush()
    db.add_all(
        [
            MailMailboxSettings(
                mailbox_id=caixa.id, leitores=[str(AFRICA), str(ativo.id), str(SEM_2)]
            ),
            MailMailboxSettings(mailbox_id=vazia.id, leitores=[str(CAIRO)]),
            # SET NULL e as tabelas da pessoa não seguram.
            UserSettings(user_id=SEM_2),
            BackgroundJob(type=BackgroundJobType.SYNC_ALL, created_by=SEM_2),
            BlingOrder(bling_id=944, aprovado_por=SEM_2),
        ]
    )
    await db.commit()
    lidas, so_dele = caixa.id, vazia.id

    await _rodar(db, "upgrade")
    assert await _ids(db) == FICAM
    leitores = {
        s.mailbox_id: s.leitores for s in (await db.execute(select(MailMailboxSettings))).scalars()
    }
    assert leitores == {lidas: [str((await _de(db, "ativo")).id)], so_dele: []}
    # O pedido fica, só sem o id de quem aprovou.
    pedido = (await db.execute(select(BlingOrder).where(BlingOrder.bling_id == 944))).scalar_one()
    assert pedido.aprovado_por is None

    evento = (await db.execute(select(HistoricoEvento))).scalar_one()
    assert (evento.ator_id, evento.ator_nome, evento.via, evento.metodo, evento.status) == (
        None,
        sistema.NOME_SISTEMA,
        sistema.VIA_SISTEMA,
        "DELETE",
        200,
    )
    assert (evento.rota, evento.caminho) == ("/api/users", "/api/users")
    assert evento.tela == nomes.tela_da_api("/api/users") == "Cadastros › Usuários"
    assert evento.acao == "apagou de vez os usuários suspensos"
    assert evento.n_alteracoes == 4
    assert evento.itens_texto == ("Africa | cairo | sem1@davinci-test.com | sem2@davinci-test.com")
    alteracoes = (
        (await db.execute(select(HistoricoAlteracao).order_by(HistoricoAlteracao.id)))
        .scalars()
        .all()
    )
    assert {a.req_id for a in alteracoes} == {evento.req_id}
    assert [(a.tabela, a.operacao, a.ator_id, a.registro_id, a.rotulo) for a in alteracoes] == [
        ("users", "D", sistema.ATOR_SISTEMA, str(AFRICA), "Africa"),
        ("users", "D", sistema.ATOR_SISTEMA, str(CAIRO), "cairo"),
        ("users", "D", sistema.ATOR_SISTEMA, str(SEM_1), "sem1@davinci-test.com"),
        ("users", "D", sistema.ATOR_SISTEMA, str(SEM_2), "sem2@davinci-test.com"),
    ]
    assert all(a.item == a.rotulo and a.depois is None for a in alteracoes)
    assert alteracoes[0].antes == {
        "name": " Africa ",
        "email": "africa@davinci-test.com",
        "role": "user",
        "status": "suspended",
        "sales_teams": [101],
    }
    assert set(alteracoes[2].antes) == {"email", "role", "status"}
    saida = capsys.readouterr().out
    assert "[0670] saíram: africa, cairo, sem nome (ee8a880e), sem nome (7e72b4c5);" in saida
    assert "ficaram: ninguém" in saida
    assert "ficou sem o id: bling_orders.aprovado_por (1); saiu junto: background_jobs" in saida
    assert "@" not in saida  # nenhum e-mail no log do deploy

    # De novo: já não existem, e nada é gravado. A volta só avisa.
    await _rodar(db, "upgrade")
    assert capsys.readouterr().out.count("já não existe") == 4
    await _rodar(db, "downgrade")
    assert "não volta" in capsys.readouterr().out
    assert await _ids(db) == FICAM
    assert len((await db.execute(select(HistoricoEvento))).scalars().all()) == 1


async def _prende(db, o_que: str) -> None:
    """Uma linha que segura o cairo."""
    if o_que == "garantia_log.user_id":
        g = Garantia(
            origem="robo",
            pedido_bling="944001",
            pedido_marketplace="MKT944001",
            nf_numero="944",
            cliente_nome="Cliente Exemplo",
            cpf="52998224725",
            itens=[],
        )
        db.add(g)
        await db.flush()
        db.add(GarantiaLog(garantia_id=g.id, acao="consultou", user_id=CAIRO, user_nome="cairo"))
    elif o_que == "imobilizado.responsavel_id":
        db.add(
            Imobilizado(
                numero="T944-1",
                descricao="Item",
                valor=Decimal("1.00"),
                responsavel_id=CAIRO,
                criado_por=(await _de(db, "adm")).id,
            )
        )
    elif o_que == "tarefas.responsavel_id":
        db.add(Tarefa(responsavel_id=CAIRO, data_inicio=date(2026, 12, 1), tarefa="conferir"))
    elif o_que == "mail_mailboxes.owner_user_id":
        db.add(
            MailMailbox(
                owner_user_id=CAIRO, label="caixa", config_enc=b"x", agent_token_hash="j" * 64
            )
        )
    elif o_que == "store_info.user_id":
        db.add(StoreInfo(user_id=CAIRO, platform="shopee"))
    elif o_que == "stock_checks.user_id":
        db.add(
            StockCheck(
                user_id=CAIRO,
                section="estoque",
                reference_id="x1",
                reference_date=date(2026, 5, 22),
                conferido=True,
            )
        )
    await db.commit()


@pytest.mark.parametrize(
    "o_que",
    [
        "garantia_log.user_id",  # RESTRICT
        "imobilizado.responsavel_id",  # RESTRICT
        "tarefas.responsavel_id",  # RESTRICT
        "mail_mailboxes.owner_user_id",  # NO ACTION
        "store_info.user_id",  # CASCADE: apagaria a conta junto
        "stock_checks.user_id",  # CASCADE: apagaria a conferência junto (o caso da produção)
    ],
)
async def test_quem_tem_algo_que_segura_fica_e_os_outros_saem(db, colunas, capsys, o_que):
    await _semear(db)
    await _prende(db, o_que)
    await _rodar(db, "upgrade")
    assert await _ids(db) == FICAM | {"cairo"}
    cairo = await _de(db, "cairo")
    assert (cairo.status, cairo.sales_teams) == (UserStatus.SUSPENDED, [201, 10001])
    tabela, coluna = o_que.split(".")
    n = await db.scalar(
        text(f'SELECT count(*) FROM "{mod.SCHEMA}".{tabela} WHERE {coluna} = :id'), {"id": CAIRO}
    )
    assert n == 1  # o que o segura continua lá
    saida = capsys.readouterr().out
    assert f"[0670] cairo NÃO APAGOU: precisa da equipe — segurado por {o_que} (1)" in saida
    assert "saíram: africa, sem nome (ee8a880e), sem nome (7e72b4c5); ficaram: cairo" in saida
    evento = (await db.execute(select(HistoricoEvento))).scalar_one()
    assert evento.n_alteracoes == 3 and "cairo" not in evento.itens_texto


@pytest.mark.parametrize(
    ("mudar", "motivo"),
    [
        ({"role": UserRole.ADMIN}, "o papel é admin"),
        ({"status": UserStatus.ACTIVE}, "o status é active"),
        ({"status": UserStatus.PENDING}, "o status é pending"),
        ({"name": "outra pessoa"}, "o nome não é o esperado"),
        ({"name": None}, "o nome não é o esperado"),
        ({"open_id": "system:africa"}, "é usuário do sistema"),
    ],
)
async def test_quem_nao_e_mais_o_da_lista_fica(db, colunas, capsys, mudar, motivo):
    await _semear(db, africa=mudar)
    await _rodar(db, "upgrade")
    assert await _ids(db) == FICAM | {"africa"}
    assert f"[0670] africa NÃO APAGOU: precisa da equipe — {motivo}" in capsys.readouterr().out


async def test_sem_nome_que_ganhou_nome_fica_e_ninguem_saindo_nao_ha_evento(db, colunas, capsys):
    ativo = {"status": UserStatus.ACTIVE}
    await _semear(db, sem1={"name": "fulano"}, africa=ativo, cairo=ativo, sem2=ativo)
    await _rodar(db, "upgrade")
    assert await _ids(db) == TODOS
    assert (await db.execute(select(HistoricoEvento))).scalars().all() == []
    assert (await db.execute(select(HistoricoAlteracao))).scalars().all() == []
    assert "[0670] saíram: ninguém; ficaram: africa" in capsys.readouterr().out


async def test_erro_do_banco_numa_pessoa_volta_so_a_dela(db, colunas, capsys):
    """Um erro no meio (aqui, um gatilho que recusa o cairo) não leva o que já foi feito nos
    outros, e a lista de leitores dele volta junto."""
    await _semear(db)
    caixa = MailMailbox(
        owner_user_id=(await _de(db, "adm")).id,
        label="caixa",
        config_enc=b"x",
        agent_token_hash="k" * 64,
    )
    db.add(caixa)
    await db.flush()
    db.add(MailMailboxSettings(mailbox_id=caixa.id, leitores=[str(CAIRO)]))
    s = mod.SCHEMA
    await db.execute(
        text(
            f'CREATE FUNCTION "{s}".recusa_944() RETURNS trigger LANGUAGE plpgsql AS '
            f"$$ BEGIN IF OLD.id = '{CAIRO}' THEN RAISE EXCEPTION 'recusado no teste'; END IF; "
            "RETURN OLD; END $$"
        )
    )
    await db.execute(
        text(
            f'CREATE TRIGGER recusa_944 BEFORE DELETE ON "{s}".users FOR EACH ROW'
            f' EXECUTE FUNCTION "{s}".recusa_944()'
        )
    )
    await db.commit()
    try:
        await _rodar(db, "upgrade")
        assert await _ids(db) == FICAM | {"cairo"}
        assert await db.scalar(select(MailMailboxSettings.leitores)) == [str(CAIRO)]
        saida = capsys.readouterr().out
        assert "[0670] cairo NÃO APAGOU: precisa da equipe" in saida
        assert "recusado no teste" in saida
        registros = (await db.execute(select(HistoricoAlteracao.registro_id))).scalars().all()
        assert set(registros) == {str(AFRICA), str(SEM_1), str(SEM_2)}
    finally:
        await db.rollback()
        await db.execute(text(f'DROP TRIGGER recusa_944 ON "{s}".users'))
        await db.execute(text(f'DROP FUNCTION "{s}".recusa_944()'))
        await db.commit()


async def test_a_lista_de_usuarios_com_suspensos_nao_traz_mais_os_quatro(
    client, db, colunas, auth_as
):
    await _semear(db)
    auth_as(await _de(db, "adm"))
    filtro = {"include_disabled": "true", "status": "suspended"}
    antes = (await client.get("/api/users", params=filtro)).json()
    assert antes["total"] == 5
    await _rodar(db, "upgrade")
    auth_as(await _de(db, "adm"))
    depois = (await client.get("/api/users", params=filtro)).json()
    assert [u["name"] for u in depois["items"]] == ["outro suspenso"]
