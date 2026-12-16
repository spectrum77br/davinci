"""M-950 (15/12/2026): entrar com o nome, nome obrigatório e sem repetir, e a pessoa sem e-mail.

O login é de verdade (cookie, banco, bcrypt). O Redis é de mentira."""

# ruff: noqa: S608 — SQL montado só com o nome do schema de teste
import asyncio
import importlib.util
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from app.models import Base, SenhaTrava, User, UserRole, UserStatus
from app.routers import auth as auth_router
from app.services import (
    acesso_grupos,
    chamados_devolucao,
    claude_tarefas,
    erp_acesso,
    nome_usuario,
    rate_limit,
)
from app.services.atendimento import ficha_pedido
from app.services.mail_atendimento import usuarios as usuarios_do_email
from tests.login_de_teste import RedisDeMentira, entrar, pessoa

HOJE = "senha-de-hoje"


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    r = RedisDeMentira()
    monkeypatch.setattr("app.redis_client.redis", r)
    monkeypatch.setattr(rate_limit, "redis", r)
    return r


async def quem_entrou(client, nome, senha=HOJE):
    r = await entrar(client, {"nome": nome, "senha": senha})
    return r.json()["user"]["id"] if r.status_code == 200 else (r.status_code, r.json()["detail"])


NAO = (401, {"code": "invalid_credentials"})


# --------------------------------------------------------------------------- entrar


async def test_entra_pelo_nome_com_acento_espaco_e_maiuscula(client, db):
    joao = await pessoa(db, "João da Conceição", email="j@davinci-test.com")
    bill = await pessoa(db, "bill gates", email="b@davinci-test.com", role=UserRole.ADMIN)
    for digitado in (
        "João da Conceição",
        "joão da conceição",
        "JOÃO DA CONCEIÇÃO",
        "  João   da Conceição ",
        "João da Conceição",  # espaço colado do WhatsApp
        unicodedata.normalize("NFD", "João da Conceição"),
    ):
        assert await quem_entrou(client, digitado) == str(joao.id), repr(digitado)
        assert (await client.get("/api/auth/me")).json()["name"] == "João da Conceição"
    for digitado in ("bill gates", "Bill Gates", "bill gates "):  # o celular põe maiúscula e espaço
        assert await quem_entrou(client, digitado) == str(bill.id)
    for digitado in ("joao da conceicao", "billgates", "bill", "gates", "%", "bill_gates"):
        assert await quem_entrou(client, digitado) == NAO


async def test_na_transicao_o_email_continua_entrando(client, db, monkeypatch):
    u = await pessoa(db, "fulano", email="fulano@davinci-test.com")
    for digitado in ("fulano@davinci-test.com", " Fulano@DaVinci-Test.com "):
        assert await quem_entrou(client, digitado) == str(u.id)
    # A aba aberta antes da publicação manda o corpo de antes.
    r = await entrar(client, {"email": "FULANO@davinci-test.com", "password": HOJE})
    assert (r.status_code, r.json()["user"]["id"]) == (200, str(u.id))
    assert (await client.get("/api/auth/me")).json()["email"] == "fulano@davinci-test.com"

    # LOGIN_ACEITA_EMAIL desligado: só o nome, e o e-mail responde como quem não existe.
    monkeypatch.setattr(auth_router._settings, "login_aceita_email", False)
    assert await quem_entrou(client, "fulano@davinci-test.com") == NAO
    r = await entrar(client, {"email": "fulano@davinci-test.com", "password": HOJE})
    assert (r.status_code, r.json()["detail"]) == NAO
    assert await quem_entrou(client, "fulano") == str(u.id)


async def test_o_email_de_uma_pessoa_vence_o_nome_igual_de_outra(client, db):
    dona = await pessoa(db, "fulana", email="fulana@davinci-test.com")
    await pessoa(db, "fulana@davinci-test.com", email="outra@davinci-test.com", senha="outra-senha")
    assert await quem_entrou(client, "fulana@davinci-test.com") == str(dona.id)
    assert await quem_entrou(client, "fulana@davinci-test.com", "outra-senha") == NAO


async def test_nome_e_email_contam_na_mesma_trava(client, db):
    u = await pessoa(db, "fulano", email="fulano@davinci-test.com")
    for digitado in ("fulano", "fulano@davinci-test.com", "FULANO", "fulano"):
        assert await quem_entrou(client, digitado, "errada") == NAO
    s, d = await quem_entrou(client, "fulano@davinci-test.com", "errada")
    assert (s, d["code"]) == (429, "rate_limited")
    assert await quem_entrou(client, "fulano") == (429, d)  # nem com a senha certa
    t = (await db.execute(select(SenhaTrava))).scalar_one()
    assert (t.user_id, len(t.erros_em)) == (u.id, 5)


async def test_dois_erros_ao_mesmo_tempo_por_nome_e_por_email(db):
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    await pessoa(db, "fulano", email="fulano@davinci-test.com")

    async def um(digitado):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            return await quem_entrou(c, digitado, "errada")

    assert await asyncio.gather(um("fulano"), um("fulano@davinci-test.com")) == [NAO, NAO]
    t = (await db.execute(select(SenhaTrava))).scalar_one()
    assert (t.erros_seguidos, len(t.erros_em)) == (2, 2)


async def test_campo_vazio_nao_acha_quem_esta_sem_nome(client, db):
    """Existe gente sem nome no banco (os 2 suspensos e quem pediu código sem cadastro)."""
    await pessoa(db, None, email="a@davinci-test.com")
    await pessoa(db, "", email="b@davinci-test.com")
    await pessoa(db, "  ", email="c@davinci-test.com")
    for digitado in ("", " ", " ", "\x00", "None", "null"):
        assert await quem_entrou(client, digitado) == NAO, repr(digitado)
    assert await quem_entrou(client, "a@davinci-test.com") != NAO


async def test_nome_que_nao_existe_responde_igual(client, db):
    await pessoa(db, "fulano")

    async def seis(digitado):
        return [await quem_entrou(client, digitado, "errada") for _ in range(6)]

    existe = await seis("fulano")
    assert existe[:4] == [NAO] * 4 and existe[4][0] == 429
    # Maiúscula e espaço não dão tentativa nova.
    nomes = ["Ninguém", "ninguém", " ninguém ", "NINGUÉM", "ninguém", "ninguém"]
    assert [await quem_entrou(client, n, "errada") for n in nomes] == existe


async def test_corpo_incompleto_continua_422(client):
    for corpo in ({}, {"nome": "fulano"}, {"senha": "x"}, {"nome": "fulano", "senha": ""}):
        assert (await entrar(client, corpo)).status_code == 422, corpo


# --------------------------------------------------------------------------- incluir e editar


@pytest.fixture
async def chefe(client, db):
    u = await pessoa(db, "chefe", role=UserRole.ADMIN)
    assert await quem_entrou(client, "chefe") == str(u.id)
    return u


async def test_incluir_so_com_nome_e_senha(client, db, chefe):
    r = await client.post("/api/users", json={"name": "  maria   joana ", "password": "pe4827"})
    assert r.status_code == 201, r.text
    u = r.json()
    assert (u["name"], u["email"], u["open_id"]) == ("maria joana", None, f"usuario:{u['id']}")
    assert (u["role"], u["status"], u["has_password"]) == ("user", "pending", True)
    # Outra pessoa sem e-mail cabe (o único de hoje aceita vários NULL) e '' nunca é gravado.
    r = await client.post("/api/users", json={"name": "jose", "password": "pe4827", "email": " "})
    assert r.status_code == 201, r.text
    assert await db.scalar(text("SELECT count(*) FROM users WHERE email IS NULL")) == 2
    assert await db.scalar(text("SELECT count(*) FROM users WHERE btrim(email) = ''")) == 0

    # Entra, abre o /me e aparece na lista e na ficha.
    r = await client.patch(f"/api/users/{u['id']}", json={"status": "active"})
    assert (r.status_code, r.json()["email"]) == (200, None)
    lista = (await client.get("/api/users")).json()["items"]
    assert {x["name"]: x["email"] for x in lista} == {
        "chefe": "chefe@davinci-test.com",
        "maria joana": None,
        "jose": None,
    }
    assert (await client.get("/api/users", params={"q": "maria"})).json()["total"] == 1
    assert (await client.get(f"/api/users/{u['id']}")).json()["email"] is None
    r = await entrar(client, {"nome": "Maria Joana", "senha": "pe4827"})
    assert (r.status_code, r.json()["user"]["email"]) == (200, None)
    eu = (await client.get("/api/auth/me")).json()
    assert (eu["id"], eu["email"], eu["role"], eu["erp"]) == (u["id"], None, "user", False)


async def test_incluir_com_email_continua_igual(client, db, chefe):
    r = await client.post("/api/users", json={"name": "ana", "email": "Ana@davinci-test.com"})
    assert r.status_code == 201, r.text
    assert (r.json()["email"], r.json()["open_id"]) == (
        "ana@davinci-test.com",
        "email:ana@davinci-test.com",
    )
    r = await client.post("/api/users", json={"name": "bia", "email": "ana@davinci-test.com"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "email_exists")


OBRIGATORIO = {"code": "nome_obrigatorio", "mensagem": "Preencha o nome."}
REPETIDO = {"code": "nome_repetido", "mensagem": "Já existe um usuário com este nome."}


async def test_nome_vazio_e_recusado(client, db, chefe):
    alvo = await pessoa(db, "fulano")
    for nome in (None, "", "   ", " "):
        for r in (
            await client.post("/api/users", json={"name": nome, "password": "pe4827"}),
            await client.patch(f"/api/users/{alvo.id}", json={"name": nome}),
        ):
            assert (r.status_code, r.json()["detail"]) == (422, OBRIGATORIO)
    r = await client.post("/api/users", json={"email": "x@davinci-test.com"})
    assert (r.status_code, r.json()["detail"]) == (422, OBRIGATORIO)
    await db.refresh(alvo)
    assert alvo.name == "fulano"


async def test_nome_repetido_e_recusado(client, db, chefe):
    alvo = await pessoa(db, "Fulano")
    # Vale também o nome de quem está suspenso ou desligado.
    await pessoa(db, "joão suspenso", status=UserStatus.SUSPENDED)
    for nome in ("CHEFE", " chefe ", "JOÃO  suspenso", "joão suspenso"):
        for r in (
            await client.post("/api/users", json={"name": nome, "password": "pe4827"}),
            await client.patch(f"/api/users/{alvo.id}", json={"name": nome}),
        ):
            assert (r.status_code, r.json()["detail"]) == (409, REPETIDO), nome
    # O próprio nome, ou só a maiúscula dele, pode.
    for nome in ("Fulano", "fulano"):
        r = await client.patch(f"/api/users/{alvo.id}", json={"name": nome})
        assert (r.status_code, r.json()["name"]) == (200, nome)


async def test_nome_de_quem_esta_desabilitado_diz_isso(client, db, chefe):
    """A lista de Usuários não mostra os desabilitados: a frase diz por que o nome não serve."""
    u = await pessoa(db, "cairo")
    u.status, u.disabled_at = UserStatus.SUSPENDED, datetime.now(UTC)
    await db.commit()
    r = await client.post("/api/users", json={"name": " Cairo ", "password": "pe4827"})
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {
            "code": "nome_repetido",
            "mensagem": "Este nome é de um usuário desabilitado. Use outro.",
        },
    )


async def test_nome_comprido_demais_nao_e_erro_do_servidor(client, db, chefe):
    u = await pessoa(db, "beltrana")
    for n, incluir, editar in ((255, 201, 200), (256, 422, 422)):
        r = await client.post("/api/users", json={"name": "a" * n, "password": "pe4827"})
        assert r.status_code == incluir, r.text
        r = await client.patch(f"/api/users/{u.id}", json={"name": "b" * n})
        assert r.status_code == editar, r.text


async def test_dois_administradores_com_o_mesmo_nome_ao_mesmo_tempo(client, db, chefe, monkeypatch):
    """Os dois passam na conferência; quem segura é o índice do banco, com a mesma frase."""

    async def nao_viu(_session, nome, *, menos=None):
        return nome_usuario.arrumar(nome)

    monkeypatch.setattr(nome_usuario, "conferir", nao_viu)
    corpo = {"name": "maria", "password": "pe4827"}
    rs = await asyncio.gather(*(client.post("/api/users", json=corpo) for _ in range(2)))
    assert sorted(r.status_code for r in rs) == [201, 409]
    alvo = await pessoa(db, "fulano")
    r = await client.patch(f"/api/users/{alvo.id}", json={"name": "MARIA"})
    assert (r.status_code, r.json()["detail"]) == (409, REPETIDO)
    assert await db.scalar(text("SELECT count(*) FROM users WHERE lower(name) = 'maria'")) == 1


async def test_editar_sem_email_no_corpo_nao_mexe_nele(client, db, chefe):
    com = await pessoa(db, "fulano", email="fulano@davinci-test.com")
    r = await client.post("/api/users", json={"name": "maria", "password": "pe4827"})
    sem = r.json()
    for u, email, open_id in (
        (str(com.id), "fulano@davinci-test.com", "email:fulano@davinci-test.com"),
        (sem["id"], None, f"usuario:{sem['id']}"),
    ):
        for corpo in ({"tuta": "x"}, {"tuta": "x", "email": None}):
            r = await client.patch(f"/api/users/{u}", json=corpo)
            assert r.status_code == 200, r.text
            assert (r.json()["email"], r.json()["open_id"]) == (email, open_id)


async def test_quem_pediu_codigo_sem_cadastro_continua_podendo_ser_ativado(client, db, chefe):
    """Nasce sem nome. Mudar só a situação não pede o nome."""
    u = await pessoa(db, None, email="novo@davinci-test.com", status=UserStatus.PENDING)
    r = await client.patch(f"/api/users/{u.id}", json={"status": "active"})
    assert (r.status_code, r.json()["status"]) == (200, "active")


# --------------------------------------------------------------------------- quem não tem e-mail


async def sem_email(db, nome, **campos) -> User:
    u = await pessoa(db, nome, **campos)
    u.email, u.open_id = None, f"usuario:{u.id}"
    await db.commit()
    return u


async def test_autor_no_estoque_e_no_pedidos_e_o_open_id(client, db, monkeypatch):
    sem = await sem_email(db, "maria")
    com = await pessoa(db, "fulano", email="fulano@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "liberado", lambda _u: True)
    for u, ator in ((sem, f"usuario:{sem.id}"), (com, "fulano@davinci-test.com")):
        assert await quem_entrou(client, u.name) == str(u.id)
        for rota in ("/api/erp-gate/authorize", "/api/erp-gate/authorize-tela"):
            r = await client.get(rota)
            assert (r.status_code, r.headers["x-erp-actor"]) == (204, ator)
        assert ficha_pedido._ator(u) == ator


async def test_lista_por_email_nao_libera_quem_nao_tem(db, monkeypatch):
    """A lista vazia não pode virar "todo mundo sem e-mail"."""
    for bruto in ("", ",", " , a@davinci-test.com"):
        monkeypatch.setattr(
            erp_acesso,
            "get_settings",
            lambda b=bruto: SimpleNamespace(erp_usuarios=b, app_uranyx_usuarios=""),
        )
        u = SimpleNamespace(id="x", email=None, role=UserRole.ADMIN)
        assert erp_acesso.liberado(u) is False


async def test_email_do_operador_pula_quem_nao_tem(db, monkeypatch):
    monkeypatch.delenv("DEVOLUCAO_DISPUTE_EMAIL", raising=False)
    await sem_email(db, "chefe sem e-mail", role=UserRole.ADMIN)
    await pessoa(db, "fulano", email="fulano@davinci-test.com")
    await pessoa(db, "chefe", email="chefe@davinci-test.com", role=UserRole.ADMIN)
    assert await chamados_devolucao._email_operador(db) == "chefe@davinci-test.com"


async def test_telas_que_listam_pessoas_aceitam_quem_nao_tem_email(client, db):
    chefe = await sem_email(db, "chefe", role=UserRole.ADMIN)
    maria = await sem_email(db, "maria")
    assert await quem_entrou(client, "chefe") == str(chefe.id)
    for rota in (
        "/api/users",
        "/api/tarefas",
        "/api/threema/pessoas",
        "/api/acesso/grupos",
        "/api/alerts",
        f"/api/users/{maria.id}",
    ):
        r = await client.get(rota)
        assert r.status_code == 200, (rota, r.text)
    linhas = (await usuarios_do_email.listar(db))["usuarios"]
    assert {(x["nome"], x["login"]) for x in linhas} == {("chefe", None), ("maria", None)}
    assert (await claude_tarefas._resolver_responsavel(db, "Maria", chefe)).id == maria.id
    assert (await acesso_grupos.grupos_das_pessoas(db, [maria.id]))[maria.id] == []


# --------------------------------------------------------------------------- a migration

_RAIZ = Path(__file__).resolve().parent.parent


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0668", _RAIZ / "alembic/versions/0668_nome_para_entrar.py"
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


async def _estrutura(db, schema):
    indice = await db.scalar(
        text(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = :s AND indexname = 'uq_users_nome'"
        ),
        {"s": schema},
    )
    aceita_null = await db.scalar(
        text(
            "SELECT is_nullable FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'users' AND column_name = 'email'"
        ),
        {"s": schema},
    )
    return (indice or "").replace(f"{schema}.", "").replace(f'"{schema}".', ""), aceita_null


async def test_migration_0668_sobe_igual_ao_modelo_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == ("0668_nome_para_entrar", "0667_trava_de_senha")
    modelo = Base.metadata.schema
    r = mod.SCHEMA = f"{modelo}_m0668"

    async def linhas():
        return [
            tuple(x)
            for x in await db.execute(text(f'SELECT id, email, name FROM "{r}".users ORDER BY id'))
        ]

    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{r}".users (id int PRIMARY KEY, email varchar(255) NOT NULL UNIQUE,'
            " name varchar(255), open_id text DEFAULT '', disabled_at timestamptz)"
        )
    )
    await db.execute(
        text(
            f"""INSERT INTO "{r}".users VALUES (1,'a@x.com','Cairo'), (2,'b@x.com','cairo sa'),
            (3,'c@x.com',NULL), (4,'d@x.com',NULL), (5,'e@x.com',''), (6,'f@x.com',' cairo ')"""
        )
    )
    await db.commit()
    antes = await linhas()
    try:
        # Nome repetido: para sem mudar nada.
        with pytest.raises(RuntimeError, match="1 nome"):
            await _passo(db, mod, "upgrade")
        await db.rollback()
        assert await _estrutura(db, r) == ("", "NO")
        await db.execute(text(f"""UPDATE "{r}".users SET name = 'outro' WHERE id = 6"""))
        await db.commit()
        antes[5] = (6, "f@x.com", "outro")

        await _passo(db, mod, "upgrade")
        assert await _estrutura(db, r) == await _estrutura(db, modelo)
        assert (await _estrutura(db, r))[1] == "YES"
        assert await linhas() == antes  # ninguém perde o e-mail nem o nome

        await db.execute(text(f"""INSERT INTO "{r}".users VALUES (7, NULL, 'maria')"""))
        await db.commit()
        with pytest.raises(RuntimeError, match="1 pessoa"):
            await _passo(db, mod, "downgrade")
        await db.rollback()
        await db.execute(text(f'DELETE FROM "{r}".users WHERE id = 7'))
        await db.commit()
        await _passo(db, mod, "downgrade")
        assert await _estrutura(db, r) == ("", "NO")
        assert await linhas() == antes

        # Um e-mail vazio de antes vira NULL.
        await db.execute(text(f"""UPDATE "{r}".users SET email = '' WHERE id = 3"""))
        await db.commit()
        await _passo(db, mod, "upgrade")
        assert (await linhas())[2] == (3, None, None)
        await db.execute(text(f"""UPDATE "{r}".users SET email = 'c@x.com' WHERE id = 3"""))
        await db.commit()
        await _passo(db, mod, "downgrade")

        # O nome fica como a tela Entrar o procura, e o gerente revogado sai do caminho do novo.
        solto = unicodedata.normalize("NFD", "João")
        await db.execute(
            text(
                f"""INSERT INTO "{r}".users VALUES (8, 'g@x.com', :a, 'email:g@x.com', NULL),
                (9, 'h@x.com', 'Gerentão', 'gerente:a', now()),
                (10, 'i@x.com', 'Gerentão', 'gerente:b', NULL)"""
            ),
            {"a": f" {solto}  da   Silva"},
        )
        await db.commit()
        await _passo(db, mod, "upgrade")
        assert [n for i, _, n in await linhas() if i >= 8] == [
            "João da Silva",
            "Gerentão (revogado 9)",
            "Gerentão",
        ]
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
