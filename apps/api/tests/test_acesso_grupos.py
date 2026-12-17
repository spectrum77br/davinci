# ruff: noqa: S608 — o schema de rascunho do teste da migration vem do próprio teste
"""Cadastros › Usuários grupos (08/12/2026): as permissões por grupo.

Pedido do Marco (08/12/2026): as permissões saem das caixinhas por pessoa e passam a ser de
grupos; a pessoa entra em um ou mais e abre a SOMA deles; administrador segue com tudo.

- a conta (services/acesso_grupos): a soma liga a tela que algum grupo liga, com a cascata; o que
  não é tela de grupo em `users.permissions` (as duas do e-mail e as chaves soltas) nunca muda;
- a migration 0592: uma ponta só, sobe igual ao model, não cria grupo nem mexe em pessoa, e não
  desce com grupo cadastrado;
- as rotas (só administrador): criar (nome único sem diferenciar maiúsculas, tela que não existe
  é recusada, copiar de uma pessoa), alterar (as pessoas do grupo são recalculadas com TODOS os
  grupos delas; o "só conferir" não grava), excluir vários (o grupo com pessoas não sai);
- os grupos da pessoa (PUT /api/users/{id}/grupos): o "só conferir" devolve o que ela ganha e
  perde sem gravar; gravar deixa as permissões iguais à soma; a lista vazia apaga as telas de
  grupo; quem nunca entrou em grupo não muda; administrador não entra em grupo;
- as caixinhas antigas (PATCH /api/users/{id}/permissions): recusadas para quem está em grupo e
  sem apagar as chaves soltas de quem não está.
- as colunas das tabelas (09/12/2026, migration 0593, services/acesso_colunas): o grupo guarda só
  o que foge do padrão; na pessoa vale o mais aberto entre os grupos que abrem a tela; o /me
  manda o resultado; em Contas o servidor corta o dado e não revela a senha.
Só usuários e grupos criados pelo próprio teste (banco de teste).
"""

import importlib.util
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps.auth import require_admin
from app.historico import nomes
from app.main import app
from app.models import AcessoGrupo, AcessoGrupoMembro, StoreInfo, User, UserRole
from app.models.acesso_grupo import DESCRICAO_MAX, NOME_MAX
from app.models.base import Base
from app.schemas.permissions import RESOURCES
from app.security.cipher import encrypt
from app.services import acesso_colunas
from app.services import acesso_grupos as svc

_RAIZ = Path(__file__).resolve().parents[1]
_MIGRATION = _RAIZ / "alembic" / "versions" / "0592_acesso_grupos.py"
_MIGRATION_COLUNAS = _RAIZ / "alembic" / "versions" / "0593_acesso_grupos_colunas.py"
URL = "/api/acesso/grupos"

VER = {"view": True, "edit": False, "delete": False}
EDITAR = {"view": True, "edit": True, "delete": False}
TUDO = {"view": True, "edit": True, "delete": True}
NADA = {"view": False, "edit": False, "delete": False}


def _carregar(arquivo: Path = _MIGRATION):
    spec = importlib.util.spec_from_file_location(f"migration_{arquivo.stem[:4]}", arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _admin(make_user, auth_as) -> User:
    eu = await make_user(role=UserRole.ADMIN)
    auth_as(eu)
    app.dependency_overrides.pop(require_admin, None)  # a permissão de verdade
    return eu


async def _pessoa(make_user, **kw) -> User:
    return await make_user(email=f"g-{uuid.uuid4().hex[:8]}@davinci-test.com", **kw)


async def _com_nome(db: AsyncSession, pessoa: User, nome: str) -> User:
    pessoa.name = nome
    await db.commit()
    await db.refresh(pessoa)
    return pessoa


async def _relida(db: AsyncSession, pessoa: User) -> User:
    return (
        await db.execute(
            select(User).where(User.id == pessoa.id).execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _grupo(client, nome: str, permissoes: dict | None = None, **extra) -> dict:
    r = await client.post(URL, json={"nome": nome, "permissoes": permissoes or {}, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _nome() -> str:
    return f"Grupo {uuid.uuid4().hex[:8]}"


# ================================================================ a conta (sem banco)


def test_as_telas_de_grupo_sao_todas_menos_as_duas_do_email():
    assert set(svc.TELAS) == set(RESOURCES) - set(svc.FORA_DOS_GRUPOS)
    assert svc.FORA_DOS_GRUPOS == ("atendimento_email_leitura", "atendimento_email_operacao")
    assert set(svc.FORA_DOS_GRUPOS) <= set(RESOURCES)


def test_limpar_guarda_so_o_que_o_grupo_liga_com_a_cascata():
    limpo = svc.limpar(
        {
            "chamados": {"delete": True},
            "devolucoes": {"edit": True},
            "produtos": {"view": True},
            "margem": {"view": False, "edit": False},
            "atendimento_email_leitura": {"view": True},  # não é tela de grupo
            "controle_estoque_see_all": True,  # chave solta
        }
    )
    assert limpo == {"chamados": TUDO, "devolucoes": EDITAR, "produtos": VER}
    assert svc.limpar(None) == svc.limpar("x") == {}
    assert svc.desconhecidas({"chamados": VER, "nao_existe": VER, "outra": VER}) == [
        "nao_existe",
        "outra",
    ]
    assert svc.telas_ligadas({"chamados": VER, "produtos": TUDO, "margem": NADA}) == 2


def test_a_soma_liga_o_que_algum_grupo_liga():
    s = svc.soma([{"chamados": VER, "produtos": EDITAR}, {"chamados": TUDO}, {}])
    assert set(s) == set(svc.TELAS)
    assert s["chamados"] == TUDO and s["produtos"] == EDITAR
    assert all(p == NADA for t, p in s.items() if t not in ("chamados", "produtos"))
    assert all(p == NADA for p in svc.soma([]).values())


def test_calcular_troca_so_as_telas_de_grupo_e_guarda_o_resto():
    atual = {
        "chamados": TUDO,
        "margem": VER,
        "atendimento_email_leitura": VER,
        "controle_estoque_see_all": True,
        "auditoria": VER,  # chave antiga, que não é mais tela
    }
    novo = svc.calcular(atual, [{"produtos": EDITAR}])
    assert novo["produtos"] == EDITAR
    assert novo["chamados"] == novo["margem"] == NADA
    assert novo["atendimento_email_leitura"] == VER
    assert novo["controle_estoque_see_all"] is True and novo["auditoria"] == VER
    assert atual["chamados"] == TUDO  # a de antes não é mexida
    assert svc.diferenca(atual, novo) == {
        "ganha": [{"tela": "produtos", "acao": "view"}, {"tela": "produtos", "acao": "edit"}],
        "perde": [
            *({"tela": "chamados", "acao": a} for a in ("view", "edit", "delete")),
            {"tela": "margem", "acao": "view"},
        ]
        if RESOURCES.index("chamados") < RESOURCES.index("margem")
        else [
            {"tela": "margem", "acao": "view"},
            *({"tela": "chamados", "acao": a} for a in ("view", "edit", "delete")),
        ],
    }
    assert svc.diferenca(novo, novo) == {"ganha": [], "perde": []}


# ================================================================ a migration 0592


def test_migracoes_de_acesso_financeiro_e_estoque_na_cadeia_unica_e_constantes_do_grupo():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert mod.revision == "0592_acesso_grupos"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    # Uma ponta só: com duas, o `alembic upgrade head` do deploy recusa.
    roteiro = ScriptDirectory.from_config(cfg)
    ponta = roteiro.get_current_head()
    assert ponta is not None
    revisoes = {r.revision for r in roteiro.walk_revisions("base", ponta)}
    assert {mod.revision, "0592_conferencia_catalogo", "0592_contas_a_receber"} <= revisoes
    colunas = _carregar(_MIGRATION_COLUNAS)
    assert colunas.revision == "0593_acesso_grupos_colunas"
    assert colunas.down_revision == mod.revision
    assert colunas.revision in revisoes
    assert colunas.GRUPOS == AcessoGrupo.__tablename__ and colunas.USUARIOS == User.__tablename__
    assert colunas.COLUNAS in AcessoGrupo.__table__.columns
    assert colunas.COLUNAS_DA_PESSOA in User.__table__.columns
    assert (mod.NOME_MAX, mod.DESCRICAO_MAX) == (NOME_MAX, DESCRICAO_MAX)
    assert mod.GRUPOS == AcessoGrupo.__tablename__
    assert mod.MEMBROS == AcessoGrupoMembro.__tablename__
    assert mod.UQ_NOME in {i.name for i in AcessoGrupo.__table__.indexes}
    assert nomes.TABELAS["acesso_grupos"] and nomes.TABELAS["acesso_grupo_membros"]


async def _colunas(db: AsyncSession, schema: str) -> list[tuple]:
    rows = await db.execute(
        text(
            "SELECT table_name, column_name, udt_name, is_nullable,"
            # o nextval vem com ou sem o schema, conforme o search_path da sessão
            " replace(replace(coalesce(column_default, ''), '\"' || :s || '\".', ''),"
            " :s || '.', ''), character_maximum_length"
            " FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name IN ('acesso_grupos', 'acesso_grupo_membros') ORDER BY 1, 2"
        ),
        {"s": schema},
    )
    return [tuple(r) for r in rows.all()]


async def _amarras(db: AsyncSession, schema: str) -> list[tuple]:
    rows = await db.execute(
        text(
            "SELECT c.conname, c.contype, c.confdeltype::text FROM pg_constraint c"
            " JOIN pg_namespace n ON n.oid = c.connamespace WHERE n.nspname = :s"
            " AND c.conrelid::regclass::text LIKE '%acesso_grupo%' ORDER BY 1"
        ),
        {"s": schema},
    )
    indices = await db.execute(
        text(
            "SELECT indexname, replace(indexdef, :s, 'S') FROM pg_indexes WHERE schemaname = :s"
            " AND tablename IN ('acesso_grupos', 'acesso_grupo_membros') ORDER BY 1"
        ),
        {"s": schema},
    )
    return [tuple(r) for r in rows.all()] + [tuple(r) for r in indices.all()]


async def test_0592_sobe_igual_ao_model_nao_mexe_em_ninguem_e_so_desce_vazia(db: AsyncSession):
    mod = _carregar()
    mod93 = _carregar(_MIGRATION_COLUNAS)  # a 0593, as colunas das tabelas (09/12/2026)
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0592"

    async def passo(nome: str, de=mod) -> None:
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        def rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(de, nome)()

        await (await db.connection()).run_sync(rodar)
        await db.commit()

    async def coluna_da_pessoa() -> tuple | None:
        linha = await db.execute(
            text(
                "SELECT udt_name, is_nullable FROM information_schema.columns"
                " WHERE table_schema = :s AND table_name = 'users'"
                " AND column_name = 'colunas_grupo'"
            ),
            {"s": rascunho},
        )
        achada = linha.first()
        return tuple(achada) if achada else None

    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (LIKE "{modelo}".users INCLUDING ALL)'))
    # O users do rascunho nasce do model de hoje; a coluna da 0593 sai para ela mesma criar.
    await db.execute(text(f'ALTER TABLE "{rascunho}".users DROP COLUMN colunas_grupo'))
    quem = uuid.uuid4()
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".users (id, open_id, email, role, status, permissions)'
            " VALUES (:id, 'email:m0592@davinci-test.com', 'm0592@davinci-test.com', 'user',"
            " 'active', '{\"chamados\": {\"view\": true}}'::jsonb)"
        ),
        {"id": quem},
    )
    await db.commit()
    mod.SCHEMA = mod93.SCHEMA = rascunho
    try:
        await passo("upgrade")
        assert await coluna_da_pessoa() is None
        await passo("upgrade", mod93)
        assert await coluna_da_pessoa() == ("jsonb", "YES")
        assert await db.scalar(text(f'SELECT colunas_grupo FROM "{rascunho}".users')) is None
        assert await _colunas(db, rascunho) == await _colunas(db, modelo)
        assert await _amarras(db, rascunho) == await _amarras(db, modelo)
        # Nenhum grupo nasce e a pessoa fica como estava.
        assert await db.scalar(text(f'SELECT count(*) FROM "{rascunho}".acesso_grupos')) == 0
        perms = await db.scalar(text(f'SELECT permissions FROM "{rascunho}".users'))
        assert perms == {"chamados": {"view": True}}
        # O nome é único sem diferenciar maiúsculas.
        await db.execute(text(f"INSERT INTO \"{rascunho}\".acesso_grupos (nome) VALUES ('Vendas')"))
        await db.commit()
        with pytest.raises(Exception, match="uq_acesso_grupos_nome"):
            await db.execute(
                text(f"INSERT INTO \"{rascunho}\".acesso_grupos (nome) VALUES ('VENDAS')")
            )
        await db.rollback()
        # O grupo nasce sem coluna desligada; com alguma, a 0593 não desce.
        assert await db.scalar(text(f'SELECT colunas FROM "{rascunho}".acesso_grupos')) == {}
        await db.execute(
            text(
                f'UPDATE "{rascunho}".acesso_grupos SET colunas ='
                " '{\"contas\": {\"ocultas\": [\"password\"], \"sem_layout\": false}}'::jsonb"
            )
        )
        await db.commit()
        with pytest.raises(RuntimeError, match="0593 não desce"):
            await passo("downgrade", mod93)
        await db.rollback()
        assert await coluna_da_pessoa() == ("jsonb", "YES")
        await db.execute(text(f"UPDATE \"{rascunho}\".acesso_grupos SET colunas = '{{}}'::jsonb"))
        await db.commit()
        # Com grupo cadastrado não desce (e nada muda).
        with pytest.raises(RuntimeError, match="0592 não desce"):
            await passo("downgrade")
        await db.rollback()
        assert await db.scalar(text(f'SELECT count(*) FROM "{rascunho}".acesso_grupos')) == 1
        # Apagar a pessoa leva a linha dela no grupo; apagar o grupo, as pessoas dele.
        gid = await db.scalar(text(f'SELECT id FROM "{rascunho}".acesso_grupos'))
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".acesso_grupo_membros (grupo_id, user_id) VALUES (:g, :u)'
            ),
            {"g": gid, "u": quem},
        )
        await db.execute(text(f'DELETE FROM "{rascunho}".acesso_grupos'))
        await db.commit()
        assert await db.scalar(text(f'SELECT count(*) FROM "{rascunho}".acesso_grupo_membros')) == 0
        # Vazia, desce (a 0593 primeiro) e sobe de novo.
        await passo("downgrade", mod93)
        assert await coluna_da_pessoa() is None
        assert "colunas" not in {c[1] for c in await _colunas(db, rascunho)}
        await passo("downgrade")
        assert await _colunas(db, rascunho) == []
        await passo("upgrade")
        await passo("upgrade", mod93)
        assert await _colunas(db, rascunho) == await _colunas(db, modelo)
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ================================================================ as rotas dos grupos


async def test_so_administrador(client, make_user, auth_as, db):
    pessoa = await _pessoa(make_user, permissions={"chamados": TUDO})
    auth_as(pessoa)
    for metodo, url, corpo in (
        ("get", URL, None),
        ("post", URL, {"nome": "x"}),
        ("patch", f"{URL}/1", {"nome": "y"}),
        ("post", f"{URL}/excluir-varios", {"ids": [1]}),
        ("put", f"/api/users/{pessoa.id}/grupos", {"grupo_ids": []}),
    ):
        r = await getattr(client, metodo)(url, **({"json": corpo} if corpo is not None else {}))
        assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only", (metodo, url)
    assert (await _relida(db, pessoa)).permissions == {"chamados": TUDO}


async def test_criar_listar_e_as_recusas(client, make_user, auth_as):
    await _admin(make_user, auth_as)
    nome = _nome()
    g = await _grupo(
        client,
        f"  {nome}  ",
        {"chamados": {"view": False, "edit": True, "delete": False}, "produtos": VER},
        descricao=" time  de vendas ",
    )
    assert (g["nome"], g["descricao"], g["telas"], g["pessoas"]) == (nome, "time de vendas", 2, [])
    assert set(g["permissoes"]) == set(svc.TELAS)
    assert g["permissoes"]["chamados"] == EDITAR and g["permissoes"]["produtos"] == VER
    assert g["permissoes"]["margem"] == NADA

    lista = (await client.get(URL)).json()
    assert lista["telas"] == list(svc.TELAS)
    assert lista["fora_dos_grupos"] == list(svc.FORA_DOS_GRUPOS)
    achado = next(x for x in lista["grupos"] if x["id"] == g["id"])
    assert achado == g
    nomes_em_ordem = [x["nome"].lower() for x in lista["grupos"]]
    assert nomes_em_ordem == sorted(nomes_em_ordem)

    for corpo, codigo, status_ in (
        ({"nome": nome.upper()}, "grupo_repetido", 409),
        ({"nome": "   "}, "nome_vazio", 400),
        ({"nome": "n" * (NOME_MAX + 1)}, "nome_longo", 400),
        ({"nome": _nome(), "descricao": "d" * (DESCRICAO_MAX + 1)}, "descricao_longa", 400),
        ({"nome": _nome(), "permissoes": {"nao_existe": VER}}, "tela_desconhecida", 400),
        ({"nome": _nome(), "copiar_de": str(uuid.uuid4())}, "user_not_found", 404),
    ):
        r = await client.post(URL, json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (status_, codigo), corpo
    assert len((await client.get(URL)).json()["grupos"]) == len(lista["grupos"])


async def test_copiar_de_uma_pessoa_traz_as_telas_dela_sem_colocar_no_grupo(
    client, make_user, auth_as, db
):
    eu = await _admin(make_user, auth_as)
    antes = {
        "chamados": EDITAR,
        "produtos": VER,
        "margem": NADA,
        "atendimento_email_leitura": VER,
        "controle_estoque_see_all": True,
    }
    pessoa = await _pessoa(make_user, permissions=antes)
    g = await _grupo(client, _nome(), {"devolucoes": TUDO}, copiar_de=str(pessoa.id))
    assert g["telas"] == 2 and g["pessoas"] == []
    assert g["permissoes"]["chamados"] == EDITAR and g["permissoes"]["produtos"] == VER
    assert g["permissoes"]["devolucoes"] == NADA  # as telas são as da pessoa
    assert (await _relida(db, pessoa)).permissions == antes
    r = await client.post(URL, json={"nome": _nome(), "copiar_de": str(eu.id)})
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "copiar_de_admin")


async def test_os_grupos_da_pessoa_so_conferir_gravar_e_tirar(client, make_user, auth_as, db):
    await _admin(make_user, auth_as)
    antes = {
        "chamados": TUDO,
        "margem": VER,
        "atendimento_email_leitura": VER,
        "atendimento_email_operacao": VER,
        "controle_estoque_see_all": True,
        "auditoria": VER,
    }
    pessoa = await _pessoa(make_user, permissions=dict(antes))
    vendas = await _grupo(client, _nome(), {"chamados": VER, "produtos": EDITAR})
    extra = await _grupo(client, _nome(), {"chamados": EDITAR, "devolucoes": VER})
    url = f"/api/users/{pessoa.id}/grupos"

    # Só conferir: o que ela ganha e perde, sem gravar.
    r = await client.put(f"{url}?so_conferir=true", json={"grupo_ids": [vendas["id"]]})
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"ganha", "perde"}
    assert r.json()["ganha"] == [
        {"tela": "produtos", "acao": "view"},
        {"tela": "produtos", "acao": "edit"},
    ]
    assert {(x["tela"], x["acao"]) for x in r.json()["perde"]} == {
        ("chamados", "edit"),
        ("chamados", "delete"),
        ("margem", "view"),
    }
    assert (await _relida(db, pessoa)).permissions == antes
    assert (await client.get(f"/api/users/{pessoa.id}")).json()["grupos"] == []

    # Gravar os dois: a soma deles; o que não é tela de grupo fica.
    r = await client.put(url, json={"grupo_ids": [extra["id"], vendas["id"], vendas["id"]]})
    assert r.status_code == 200, r.text
    usuario = r.json()["usuario"]
    assert {g["id"] for g in usuario["grupos"]} == {vendas["id"], extra["id"]}
    assert [g["nome"].lower() for g in usuario["grupos"]] == sorted(
        g["nome"].lower() for g in usuario["grupos"]
    )
    gravado = (await _relida(db, pessoa)).permissions
    assert usuario["permissions"] == gravado
    assert gravado["chamados"] == EDITAR and gravado["produtos"] == EDITAR
    assert gravado["devolucoes"] == VER and gravado["margem"] == NADA
    assert gravado["atendimento_email_leitura"] == gravado["atendimento_email_operacao"] == VER
    assert gravado["controle_estoque_see_all"] is True and gravado["auditoria"] == VER
    assert {t for t in svc.TELAS if gravado[t]["view"]} == {"chamados", "produtos", "devolucoes"}

    # A lista de usuários e a página da pessoa trazem os grupos; o grupo, a pessoa.
    lista = (await client.get("/api/users?per_page=200")).json()["items"]
    assert next(u for u in lista if u["id"] == str(pessoa.id))["grupos"] == usuario["grupos"]
    grupos = (await client.get(URL)).json()["grupos"]
    assert [p["id"] for p in next(g for g in grupos if g["id"] == vendas["id"])["pessoas"]] == [
        str(pessoa.id)
    ]

    # Ficar só num: as telas do outro saem.
    r = await client.put(url, json={"grupo_ids": [vendas["id"]]})
    assert {(x["tela"], x["acao"]) for x in r.json()["perde"]} == {
        ("chamados", "edit"),
        ("devolucoes", "view"),
    }
    assert r.json()["ganha"] == []
    # Tirar de todos: as telas de grupo se apagam; o resto fica.
    r = await client.put(url, json={"grupo_ids": []})
    assert r.status_code == 200 and r.json()["usuario"]["grupos"] == []
    gravado = (await _relida(db, pessoa)).permissions
    assert all(gravado[t] == NADA for t in svc.TELAS)
    assert gravado["atendimento_email_leitura"] == VER and gravado["auditoria"] == VER
    assert (
        await db.scalar(
            select(AcessoGrupoMembro.grupo_id).where(AcessoGrupoMembro.user_id == pessoa.id)
        )
    ) is None


async def test_recusas_dos_grupos_da_pessoa(client, make_user, auth_as, db):
    eu = await _admin(make_user, auth_as)
    antes = {"chamados": TUDO}
    pessoa = await _pessoa(make_user, permissions=dict(antes))
    g = await _grupo(client, _nome(), {"produtos": VER})
    for ids in ([g["id"], 987654321], [0], [2**31]):
        r = await client.put(f"/api/users/{pessoa.id}/grupos", json={"grupo_ids": ids})
        assert (r.status_code, r.json()["detail"]["code"]) == (404, "grupo_nao_encontrado"), ids
    r = await client.put(f"/api/users/{uuid.uuid4()}/grupos", json={"grupo_ids": []})
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "user_not_found")
    outro_admin = await _pessoa(make_user, role=UserRole.ADMIN)
    for alvo in (eu, outro_admin):
        r = await client.put(f"/api/users/{alvo.id}/grupos", json={"grupo_ids": [g["id"]]})
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "admin_sem_grupo")
    assert (await _relida(db, pessoa)).permissions == antes
    assert (await client.get(URL)).json()["grupos"]
    assert (
        next(x for x in (await client.get(URL)).json()["grupos"] if x["id"] == g["id"])["pessoas"]
        == []
    )


async def test_mudar_o_grupo_recalcula_as_pessoas_dele(client, make_user, auth_as, db):
    await _admin(make_user, auth_as)
    a = await _grupo(client, _nome(), {"chamados": VER, "produtos": EDITAR})
    b = await _grupo(client, _nome(), {"produtos": VER, "devolucoes": VER})
    so_a = await _com_nome(db, await _pessoa(make_user), "Ana")
    a_e_b = await _com_nome(
        db, await _pessoa(make_user, permissions={"controle_estoque_see_all": True}), "Bia"
    )
    de_fora = await _pessoa(make_user, permissions={"chamados": TUDO})
    await client.put(f"/api/users/{so_a.id}/grupos", json={"grupo_ids": [a["id"]]})
    await client.put(f"/api/users/{a_e_b.id}/grupos", json={"grupo_ids": [a["id"], b["id"]]})

    novas = {"chamados": EDITAR, "margem": VER}  # sai Produtos, entra Margem, Chamados sobe
    r = await client.patch(f"{URL}/{a['id']}?so_conferir=true", json={"permissoes": novas})
    assert r.status_code == 200, r.text
    conferido = {m["nome"]: m for m in r.json()["mudancas"]}
    assert set(conferido) == {"Ana", "Bia"}
    assert {(x["tela"], x["acao"]) for x in conferido["Ana"]["perde"]} == {
        ("produtos", "view"),
        ("produtos", "edit"),
    }
    # A Bia continua vendo Produtos pelo outro grupo: só perde o editar.
    assert [(x["tela"], x["acao"]) for x in conferido["Bia"]["perde"]] == [("produtos", "edit")]
    assert {(x["tela"], x["acao"]) for x in conferido["Bia"]["ganha"]} == {
        ("chamados", "edit"),
        ("margem", "view"),
    }
    # Nada foi gravado.
    assert (await _relida(db, so_a)).permissions["produtos"] == EDITAR
    assert (
        next(x for x in (await client.get(URL)).json()["grupos"] if x["id"] == a["id"])[
            "permissoes"
        ]["produtos"]
        == EDITAR
    )

    r = await client.patch(
        f"{URL}/{a['id']}", json={"permissoes": novas, "descricao": "novo", "nome": a["nome"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["mudancas"] == list(conferido.values())
    assert (r.json()["telas"], r.json()["descricao"]) == (2, "novo")
    assert [p["nome"] for p in r.json()["pessoas"]] == ["Ana", "Bia"]
    ana, bia = (await _relida(db, so_a)).permissions, (await _relida(db, a_e_b)).permissions
    assert ana["chamados"] == EDITAR and ana["margem"] == VER and ana["produtos"] == NADA
    assert bia["chamados"] == EDITAR and bia["produtos"] == VER and bia["devolucoes"] == VER
    assert bia["controle_estoque_see_all"] is True
    assert (await _relida(db, de_fora)).permissions == {"chamados": TUDO}

    # Só o nome ou a descrição: ninguém é recalculado; o nome de outro grupo é recusado.
    r = await client.patch(f"{URL}/{a['id']}", json={"nome": f"{a['nome']} 2"})
    assert r.status_code == 200 and r.json()["mudancas"] == []
    r = await client.patch(f"{URL}/{a['id']}", json={"nome": b["nome"].upper()})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "grupo_repetido")
    r = await client.patch(f"{URL}/{a['id']}", json={"permissoes": {"nao_existe": VER}})
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "tela_desconhecida")
    for sumido in (987654321, 0, 2**31):
        r = await client.patch(f"{URL}/{sumido}", json={"nome": "x"})
        assert (r.status_code, r.json()["detail"]["code"]) == (404, "grupo_nao_encontrado")


async def test_excluir_varios_o_grupo_com_pessoas_fica(client, make_user, auth_as, db):
    await _admin(make_user, auth_as)
    vazio = await _grupo(client, _nome(), {"chamados": VER})
    cheio = await _grupo(client, _nome(), {"produtos": VER})
    pessoa = await _pessoa(make_user)
    await client.put(f"/api/users/{pessoa.id}/grupos", json={"grupo_ids": [cheio["id"]]})
    ids = [vazio["id"], cheio["id"], 987654321]

    r = await client.post(f"{URL}/excluir-varios", json={"ids": ids, "so_conferir": True})
    assert r.status_code == 200, r.text
    assert r.json()["detalhes"] == {str(vazio["id"]): "Sem pessoas", str(cheio["id"]): "1 pessoa"}
    assert [x["id"] for x in r.json()["recusados"]] == ["987654321"]
    assert len([g for g in (await client.get(URL)).json()["grupos"] if g["id"] in ids]) == 2

    r = await client.post(f"{URL}/excluir-varios", json={"ids": ids})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [str(vazio["id"])]
    recusados = {x["id"]: x for x in r.json()["recusados"]}
    assert recusados[str(cheio["id"])]["nome"] == cheio["nome"]
    assert recusados[str(cheio["id"])]["motivo"].startswith("Tem 1 pessoa: tire do grupo antes")
    assert set(recusados) == {str(cheio["id"]), "987654321"}
    assert [g["id"] for g in (await client.get(URL)).json()["grupos"] if g["id"] in ids] == [
        cheio["id"]
    ]
    assert (await _relida(db, pessoa)).permissions["produtos"] == VER

    # Sem a pessoa, sai.
    await client.put(f"/api/users/{pessoa.id}/grupos", json={"grupo_ids": []})
    r = await client.post(f"{URL}/excluir-varios", json={"ids": [cheio["id"]]})
    assert r.json()["excluidos"] == [str(cheio["id"])]


async def test_as_caixinhas_antigas_recusam_quem_esta_em_grupo_e_guardam_as_chaves_soltas(
    client, make_user, auth_as, db
):
    await _admin(make_user, auth_as)
    solta = await _pessoa(make_user, permissions={"controle_estoque_see_all": True, "margem": VER})
    r = await client.patch(
        f"/api/users/{solta.id}/permissions", json={"permissions": {"chamados": TUDO}}
    )
    assert r.status_code == 200, r.text
    gravado = (await _relida(db, solta)).permissions
    assert gravado["chamados"] == TUDO and gravado["margem"] == NADA
    assert gravado["controle_estoque_see_all"] is True

    g = await _grupo(client, _nome(), {"produtos": VER})
    await client.put(f"/api/users/{solta.id}/grupos", json={"grupo_ids": [g["id"]]})
    r = await client.patch(
        f"/api/users/{solta.id}/permissions", json={"permissions": {"chamados": TUDO}}
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "usuario_em_grupos")
    assert (await _relida(db, solta)).permissions["chamados"] == NADA


# ================================================================ as colunas das tabelas

SO_SENHA = {"contas": {"ocultas": ["password"], "sem_layout": False}}
CONTAS_VER = {"lojas_info": VER}


def test_colunas_limpar_guarda_so_o_que_foge_do_padrao():
    contas = acesso_colunas.POR_CHAVE["contas"]
    assert contas.tela == "lojas_info" and contas.tela in RESOURCES
    assert len(set(contas.chaves)) == len(contas.chaves)
    # A ordem é a da tabela; coluna repetida conta uma vez; o que não é lista vira nada.
    pedido = {"contas": {"ocultas": ["phone", "password", "phone"], "sem_layout": False}}
    assert acesso_colunas.limpar(pedido, CONTAS_VER) == {
        "contas": {"ocultas": ["phone", "password"], "sem_layout": False}
    }
    # Nada desligado e o Layout no lugar = nem fica gravado.
    assert acesso_colunas.limpar({"contas": {"ocultas": [], "sem_layout": False}}, CONTAS_VER) == {}
    assert acesso_colunas.limpar({"contas": {"ocultas": "password"}}, CONTAS_VER) == {}
    assert acesso_colunas.limpar({"contas": {"sem_layout": True}}, CONTAS_VER) == {
        "contas": {"ocultas": [], "sem_layout": True}
    }
    # A tabela de uma tela que o grupo não abre sai.
    assert acesso_colunas.limpar(SO_SENHA, {"chamados": TUDO}) == {}
    assert acesso_colunas.limpar(SO_SENHA, {"lojas_info": NADA}) == {}
    assert acesso_colunas.limpar(None, CONTAS_VER) == {}
    # O que não existe é apontado (tabela ou "tabela.coluna").
    assert acesso_colunas.desconhecidas(SO_SENHA) == []
    assert acesso_colunas.desconhecidas(
        {"contas": {"ocultas": ["nao_existe", "email"]}, "outra": {"ocultas": []}}
    ) == ["contas.nao_existe", "outra"]


def test_colunas_da_pessoa_vale_o_mais_aberto_entre_os_grupos_que_abrem_a_tela():
    senha_e_fone = {"contas": {"ocultas": ["password", "phone"], "sem_layout": True}}
    # Um grupo só: o que ele fecha.
    assert acesso_colunas.resultado([(CONTAS_VER, senha_e_fone)]) == {
        "contas": {"ocultas": ["phone", "password"], "sem_layout": True}
    }
    # Dois que abrem a tela: só some o que os dois desligam; o Layout só sai se os dois tiram.
    assert acesso_colunas.resultado([(CONTAS_VER, senha_e_fone), (CONTAS_VER, SO_SENHA)]) == {
        "contas": {"ocultas": ["password"], "sem_layout": False}
    }
    # O outro abre a tela sem fechar nada: a pessoa vê tudo.
    assert acesso_colunas.resultado([(CONTAS_VER, senha_e_fone), (CONTAS_VER, {})]) is None
    # O outro grupo não abre a tela: não conta.
    assert acesso_colunas.resultado([(CONTAS_VER, SO_SENHA), ({"chamados": TUDO}, {})]) == SO_SENHA
    # Nenhum grupo, ou nenhum que abra a tela: nada fechado.
    assert acesso_colunas.resultado([]) is None
    assert acesso_colunas.resultado([({"chamados": TUDO}, SO_SENHA)]) is None


def test_colunas_o_que_o_servidor_corta_e_administrador_ve_tudo():
    pessoa = User(role=UserRole.USER, colunas_grupo={
        "contas": {"ocultas": ["password", "banco", "platform"], "sem_layout": False},
        "tabela_que_saiu": {"ocultas": ["x"], "sem_layout": True},
    })
    assert acesso_colunas.da_pessoa(pessoa) == {
        "contas": {"ocultas": ["platform", "banco", "password"], "sem_layout": False}
    }
    assert acesso_colunas.ocultas(pessoa, "contas") == {"password", "banco", "platform"}
    # Plataforma só some da tela; Banco e Senha o servidor também corta.
    assert acesso_colunas.campos_cortados(pessoa, "contas") == {
        "has_password", "banco_id", "banco_nome"
    }
    admin = User(role=UserRole.ADMIN, colunas_grupo=dict(pessoa.colunas_grupo))
    assert acesso_colunas.da_pessoa(admin) == {}
    assert acesso_colunas.campos_cortados(admin, "contas") == frozenset()
    for sem in (User(role=UserRole.USER, colunas_grupo=None), None):
        assert acesso_colunas.da_pessoa(sem) == {}
    # A janela do grupo recebe as tabelas com a marca do que o servidor corta.
    (contas,) = [t for t in acesso_colunas.para_a_tela() if t["chave"] == "contas"]
    assert contas["tela"] == "lojas_info" and contas["nome"] == "Contas"
    marcadas = {c["chave"] for c in contas["colunas"] if c["servidor"]}
    assert {"password", "email", "phone", "cnpj", "banco"} <= marcadas
    assert "platform" not in marcadas and "account_name" not in marcadas


def test_colunas_do_estoque_cada_tabela_na_tela_que_a_abre():
    """09/12/2026 (Marco): as tabelas do Estoque também entram na janela do grupo."""
    mov = acesso_colunas.POR_CHAVE["estoque_movimentacao"]
    cons = acesso_colunas.POR_CHAVE["estoque_produtos"]
    assert (mov.tela, mov.layout) == ("controle_estoque", True)
    assert (cons.tela, cons.layout) == ("estoque_produtos", False)
    for t in (mov, cons):
        assert t.tela in RESOURCES and len(set(t.chaves)) == len(t.chaves)
        # Só somem da tela (o dado é o mesmo do estoque): nada para o servidor cortar.
        assert all(not c.campos for c in t.colunas)
    estoque = {"controle_estoque": VER, "estoque_produtos": VER}
    pedido = {
        "estoque_movimentacao": {"ocultas": ["saldo", "code"], "sem_layout": True},
        "estoque_produtos": {"ocultas": ["fotos"], "sem_layout": True},
    }
    # A de colunas paradas não tem Layout para tirar: o "sem_layout" dela não fica gravado.
    assert acesso_colunas.limpar(pedido, estoque) == {
        "estoque_movimentacao": {"ocultas": ["code", "saldo"], "sem_layout": True},
        "estoque_produtos": {"ocultas": ["fotos"], "sem_layout": False},
    }
    assert acesso_colunas.limpar({"estoque_produtos": {"sem_layout": True}}, estoque) == {}
    # Cada tabela segue a tela dela: quem só abre a Movimentação não leva a regra da consulta.
    assert acesso_colunas.limpar(pedido, {"controle_estoque": VER}) == {
        "estoque_movimentacao": {"ocultas": ["code", "saldo"], "sem_layout": True}
    }
    na_tela = {t["chave"]: t for t in acesso_colunas.para_a_tela()}
    com_layout = {chave: t["layout"] for chave, t in na_tela.items()}
    assert com_layout == {
        "contas": True,
        "estoque_movimentacao": True,
        "estoque_produtos": False,
        "pedidos": True,
    }
    assert not any(c["servidor"] for c in na_tela["estoque_movimentacao"]["colunas"])


def test_colunas_do_pedidos_de_consulta():
    """09/12/2026 (Marco): o Pedidos só para consultar (a tela erp_pedidos) também entra na janela
    do grupo; Cliente, Total, CEP e (17/12/2026) Previsão de entrega o servidor também deixa de
    mandar."""
    t = acesso_colunas.POR_CHAVE["pedidos"]
    assert (t.tela, t.nome, t.layout) == ("erp_pedidos", "Pedidos", True)
    # 10/12/2026: + Status na plataforma, Envio e Chamado (as colunas que o Controle de Estoque tinha).
    # M-785 e M-786 (11/12/2026): + Plataforma; sem Número e sem Rastreamento (saíram da tela).
    # M-836 (13/12/2026): + Devolução (o "Iniciar" e a data da devolução por peça).
    # 14/12/2026 (Marco): + Reembolso (a soma e a janela do pedido, de quem tem a subaba
    # Reembolsos), antes do Chamado, como no Layout da tela. M-911 (15/12/2026): os dois por
    # último, no grupo Problemas do Layout, depois da Devolução.
    # 16/12/2026 (Eduardo): + Localização e Monitorar (Logística) e Nota (Envio); depois, +
    # Categoria de venda, Produtos condições e Centro de custo (Estoque), logo depois da Produtos
    # categoria.
    assert t.tela in RESOURCES and len(t.chaves) == 30 == len(set(t.chaves))
    i = t.chaves.index("produtos_categoria")
    assert t.chaves[i + 1 : i + 4] == ("categoria_venda", "produtos_condicoes", "centro_custo")
    assert t.chaves[-4:] == ("video_devolucao", "devolucao", "reembolso", "chamado")
    assert {"status", "envio", "chamado", "plataforma"} <= set(t.chaves)
    assert not {"numero", "rastreamento"} & set(t.chaves)
    assert t.chaves.index("plataforma") + 1 == t.chaves.index("conta")
    cortes = {c.chave: c.campos for c in t.colunas if c.campos}
    # 17/12/2026: + a Previsão de entrega (fechada, o filtro e a contagem dela também saem:
    # services/pedidos_consulta.FILTROS_DAS_COLUNAS).
    assert cortes == {
        "cliente": ("buyer",),
        "total": ("total",),
        "cep": ("cep",),
        "previsao_entrega": ("previsao_entrega",),
    }
    pedido = {"pedidos": {"ocultas": ["cep", "cliente", "saldo"], "sem_layout": True}}
    # "saldo" não é coluna desta tabela: sai; sem a tela, a regra inteira sai.
    assert acesso_colunas.limpar(pedido, {"erp_pedidos": VER}) == {
        "pedidos": {"ocultas": ["cliente", "cep"], "sem_layout": True}
    }
    assert acesso_colunas.limpar(pedido, {"controle_estoque": VER}) == {}
    na_tela = {x["chave"]: x for x in acesso_colunas.para_a_tela()}["pedidos"]
    assert [c["chave"] for c in na_tela["colunas"] if c["servidor"]] == [
        "cliente",
        "cep",
        "total",
        "previsao_entrega",
    ]


async def test_colunas_do_grupo_gravar_recusar_e_recalcular_as_pessoas(
    client, make_user, auth_as, db
):
    await _admin(make_user, auth_as)
    # A lista traz as tabelas; o grupo nasce com as colunas pedidas (só o que foge do padrão).
    lista = (await client.get(URL)).json()
    assert [t["chave"] for t in lista["tabelas"]] == list(acesso_colunas.POR_CHAVE)
    vendas = await _grupo(client, _nome(), CONTAS_VER, colunas=SO_SENHA)
    assert vendas["colunas"] == SO_SENHA
    sem_nada = await _grupo(client, _nome(), CONTAS_VER)
    assert sem_nada["colunas"] == {}
    # Tabela de tela que o grupo não abre não fica; coluna que não existe é recusada.
    assert (await _grupo(client, _nome(), {"chamados": VER}, colunas=SO_SENHA))["colunas"] == {}
    r = await client.post(
        URL,
        json={"nome": _nome(), "permissoes": CONTAS_VER, "colunas": {"contas": {"ocultas": ["x"]}}},
    )
    assert r.status_code == 400 and r.json()["detail"]["code"] == "coluna_desconhecida"
    r = await client.patch(f"{URL}/{vendas['id']}", json={"colunas": {"nada": {"ocultas": []}}})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "coluna_desconhecida"

    # Entrar no grupo fecha a coluna para a pessoa; quem está fora não muda.
    ana = await _pessoa(make_user)
    de_fora = await _pessoa(make_user, permissions={"lojas_info": VER})
    r = await client.put(f"/api/users/{ana.id}/grupos", json={"grupo_ids": [vendas["id"]]})
    assert r.status_code == 200
    assert (await _relida(db, ana)).colunas_grupo == SO_SENHA
    assert (await _relida(db, de_fora)).colunas_grupo is None

    # Mudar as colunas do grupo regrava a pessoa (sem mexer nas telas dela).
    antes = (await _relida(db, ana)).permissions
    novas = {"contas": {"ocultas": ["email", "password"], "sem_layout": True}}
    r = await client.patch(f"{URL}/{vendas['id']}", json={"colunas": novas})
    assert r.status_code == 200, r.text
    assert r.json()["colunas"] == {"contas": {"ocultas": ["email", "password"], "sem_layout": True}}
    assert r.json()["mudancas"] == []
    relida = await _relida(db, ana)
    fechadas = {"contas": {"ocultas": ["email", "password"], "sem_layout": True}}
    assert relida.colunas_grupo == fechadas
    assert relida.permissions == antes
    # O "só conferir" não grava as colunas.
    r = await client.patch(f"{URL}/{vendas['id']}?so_conferir=true", json={"colunas": {}})
    assert r.status_code == 200 and r.json() == {"mudancas": []}
    assert (await _relida(db, ana)).colunas_grupo == relida.colunas_grupo
    # Mudar só o nome não mexe nas colunas.
    r = await client.patch(f"{URL}/{vendas['id']}", json={"nome": _nome()})
    assert r.json()["colunas"] == novas | fechadas

    # Outro grupo que abre a tela sem fechar nada: a pessoa volta a ver tudo.
    r = await client.put(
        f"/api/users/{ana.id}/grupos", json={"grupo_ids": [vendas["id"], sem_nada["id"]]}
    )
    assert r.status_code == 200, r.text
    assert (await _relida(db, ana)).colunas_grupo is None
    # Esse outro passa a desligar a Senha e tirar o Layout: some só o que os dois fecham.
    r = await client.patch(
        f"{URL}/{sem_nada['id']}",
        json={"colunas": {"contas": {"ocultas": ["password", "phone"], "sem_layout": True}}},
    )
    assert r.status_code == 200, r.text
    assert (await _relida(db, ana)).colunas_grupo == {
        "contas": {"ocultas": ["password"], "sem_layout": True}
    }

    # O grupo deixa de abrir a tela: as colunas dela saem do grupo, e a pessoa fica com o outro.
    r = await client.patch(f"{URL}/{sem_nada['id']}", json={"permissoes": {"chamados": VER}})
    assert r.status_code == 200, r.text
    assert r.json()["colunas"] == {}
    assert (await _relida(db, ana)).colunas_grupo == {
        "contas": {"ocultas": ["email", "password"], "sem_layout": True}
    }
    # Sair de todos os grupos: nada fechado (e nenhuma tela de grupo).
    r = await client.put(f"/api/users/{ana.id}/grupos", json={"grupo_ids": []})
    assert r.status_code == 200
    assert (await _relida(db, ana)).colunas_grupo is None


async def test_colunas_no_me_e_o_corte_em_contas(client, make_user, auth_as, db):
    admin = await _admin(make_user, auth_as)
    conta = StoreInfo(
        user_id=admin.id, platform="shopee", account_name=f"conta-{uuid.uuid4().hex[:6]}",
        email="loja@davinci-test.com", phone="11 90000-0000", cnpj="00.000.000/0001-00",
        cpf_name="Fulano", password_enc=encrypt("segredo-de-teste"),
    )
    db.add(conta)
    await db.commit()
    fechadas = {"contas": {"ocultas": ["password", "email", "platform"], "sem_layout": True}}
    grupo = await _grupo(client, _nome(), CONTAS_VER, colunas=fechadas)
    ana = await _pessoa(make_user)
    livre = await _pessoa(make_user, permissions={"lojas_info": VER})
    r = await client.put(f"/api/users/{ana.id}/grupos", json={"grupo_ids": [grupo["id"]]})
    assert r.status_code == 200

    def a_conta(resposta) -> dict:
        assert resposta.status_code == 200, resposta.text
        (achada,) = [c for c in resposta.json() if c["id"] == str(conta.id)]
        return achada

    # Administrador: tudo, e o /me sem coluna fechada.
    visto = a_conta(await client.get("/api/pricing/store-info"))
    assert visto["email"] == "loja@davinci-test.com" and visto["has_password"] is True
    assert (await client.get("/api/auth/me")).json()["colunas"] == {}
    r = await client.get(f"/api/pricing/store-info/{conta.id}/password")
    assert r.status_code == 200 and r.json() == {"password": "segredo-de-teste"}

    # Quem está no grupo: o /me diz o que fechou; o servidor não manda o e-mail nem a senha.
    auth_as(await _relida(db, ana))
    assert (await client.get("/api/auth/me")).json()["colunas"] == {
        "contas": {"ocultas": ["platform", "email", "password"], "sem_layout": True}
    }
    visto = a_conta(await client.get("/api/pricing/store-info"))
    assert visto["email"] is None and visto["has_password"] is False
    # O que continua ligado vem; Plataforma só some da tela (o dado segue na resposta).
    assert visto["phone"] == "11 90000-0000" and visto["cnpj"] == "00.000.000/0001-00"
    assert visto["cpf_name"] == "Fulano" and visto["platform"] == "shopee"
    r = await client.get(f"/api/pricing/store-info/{conta.id}/password")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "coluna_fechada"

    # Quem nunca entrou em grupo segue como estava.
    auth_as(await _relida(db, livre))
    assert (await client.get("/api/auth/me")).json()["colunas"] == {}
    visto = a_conta(await client.get("/api/pricing/store-info"))
    assert visto["email"] == "loja@davinci-test.com" and visto["has_password"] is True
    r = await client.get(f"/api/pricing/store-info/{conta.id}/password")
    assert r.status_code == 200 and r.json() == {"password": "segredo-de-teste"}


async def test_colunas_bling_id_saiu_de_contas_e_o_guardado_nao_trava_m996(
    client, make_user, auth_as, db
):
    """M-996 (17/12/2026, Prévia 176 Parte E): a coluna Bling ID saiu de Contas (tela e janela do
    grupo). O dado fica no banco e no GET de Contas para todos; o "bling_store_id" guardado de antes
    num grupo ou na pessoa é descartado, e o grupo continua gravando."""
    contas = acesso_colunas.POR_CHAVE["contas"]
    assert "bling_store_id" not in contas.todas and len(contas.chaves) == 24
    assert sum(1 for c in contas.colunas if c.campos) == 10  # os cadeados da janela do grupo

    admin = await _admin(make_user, auth_as)
    bling = f"9{uuid.uuid4().int % 10**9}"
    conta = StoreInfo(
        user_id=admin.id, platform="shopee", account_name=f"conta-{uuid.uuid4().hex[:6]}",
        email="loja@davinci-test.com", bling_store_id=bling,
    )
    db.add(conta)
    await db.commit()
    # O grupo e a pessoa como ficaram gravados antes da M-996 (com o Bling ID desligado).
    grupo = await _grupo(client, _nome(), CONTAS_VER, colunas={"contas": {"ocultas": ["email"]}})
    ana = await _pessoa(make_user)
    r = await client.put(f"/api/users/{ana.id}/grupos", json={"grupo_ids": [grupo["id"]]})
    assert r.status_code == 200, r.text
    antigo = {"contas": {"ocultas": ["bling_store_id", "email"], "sem_layout": False}}
    g = (
        await db.execute(
            select(AcessoGrupo)
            .where(AcessoGrupo.id == grupo["id"])
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    g.colunas = antigo
    pessoa = await _relida(db, ana)
    pessoa.colunas_grupo = {"contas": {"ocultas": ["email", "bling_store_id"], "sem_layout": False}}
    await db.commit()
    so_email = {"contas": {"ocultas": ["email"], "sem_layout": False}}

    # A janela do grupo: a tabela sem o Bling ID e o grupo sem ele.
    lista = (await client.get(URL)).json()
    (na_tela,) = [t for t in lista["tabelas"] if t["chave"] == "contas"]
    assert "bling_store_id" not in [c["chave"] for c in na_tela["colunas"]]
    assert len(na_tela["colunas"]) == 24
    (o_grupo,) = [x for x in lista["grupos"] if x["id"] == grupo["id"]]
    assert o_grupo["colunas"] == so_email

    # A pessoa: o /me sem o Bling ID; o GET de Contas continua trazendo o código (não é cortado).
    auth_as(await _relida(db, ana))
    assert (await client.get("/api/auth/me")).json()["colunas"] == so_email
    r = await client.get("/api/pricing/store-info")
    assert r.status_code == 200, r.text
    (vista,) = [c for c in r.json() if c["id"] == str(conta.id)]
    assert vista["bling_store_id"] == bling and vista["email"] is None

    # Gravar só as telas do grupo (sem "colunas"): 200, e o guardado sai limpo (grupo e pessoa).
    auth_as(admin)
    r = await client.patch(f"{URL}/{grupo['id']}", json={"permissoes": {"lojas_info": EDITAR}})
    assert r.status_code == 200, r.text
    assert r.json()["colunas"] == so_email
    await db.refresh(g)
    assert g.colunas == so_email
    assert (await _relida(db, ana)).colunas_grupo == so_email
    # Só o nome também grava.
    r = await client.patch(f"{URL}/{grupo['id']}", json={"nome": _nome()})
    assert r.status_code == 200, r.text

    # Pedir o Bling ID de novo é recusado (a coluna não existe mais) e nada muda.
    for corpo in (
        {"colunas": {"contas": {"ocultas": ["bling_store_id"]}}},
        {"permissoes": CONTAS_VER, "colunas": {"contas": {"ocultas": ["bling_store_id", "email"]}}},
    ):
        r = await client.patch(f"{URL}/{grupo['id']}", json=corpo)
        assert r.status_code == 400 and r.json()["detail"]["code"] == "coluna_desconhecida", r.text
        assert "contas.bling_store_id" in r.json()["detail"]["message"]
    r = await client.post(
        URL,
        json={
            "nome": _nome(), "permissoes": CONTAS_VER,
            "colunas": {"contas": {"ocultas": ["bling_store_id"]}},
        },
    )
    assert r.status_code == 400 and r.json()["detail"]["code"] == "coluna_desconhecida"
    await db.refresh(g)
    assert g.colunas == so_email

    # O administrador também segue vendo o código no GET de Contas.
    r = await client.get("/api/pricing/store-info")
    (vista,) = [c for c in r.json() if c["id"] == str(conta.id)]
    assert vista["bling_store_id"] == bling


def test_nomes_no_historico():
    assert nomes.tela_da_api("/api/acesso/grupos/3") == "Cadastros › Usuários › Grupos"
    assert nomes.tela_da_api("/api/users/abc/grupos") == "Cadastros › Usuários"
    assert nomes.tela_de_hoje("Configurações › Usuários") == "Cadastros › Usuários"
    assert nomes.tela_de_hoje("Configurações › Permissões") == "Cadastros › Usuários › Grupos"
    assert "Configurações › Usuários" in nomes.telas_do_filtro("Cadastros › Usuários")
