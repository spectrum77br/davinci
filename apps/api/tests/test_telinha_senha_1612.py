"""16/12/2026: quem tem a senha de antes dos 4 números é chamado a trocar ao abrir o site.

O servidor diz quem (`pedir_senha_nova` no /me); a janela é a Trocar senha da M-951."""

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.config import get_settings
from app.models import Base, User, UserRole
from app.services import rate_limit
from tests.login_de_teste import RedisDeMentira, entrar, pessoa

HOJE = "senha-de-hoje"
ARQUIVO = Path(__file__).parents[1] / "alembic/versions/0671_pedir_senha_nova.py"


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    r = RedisDeMentira()
    monkeypatch.setattr("app.redis_client.redis", r)
    monkeypatch.setattr(rate_limit, "redis", r)
    return r


@pytest.fixture
def longa(monkeypatch):
    return lambda v: monkeypatch.setattr(get_settings(), "senha_longa_do_administrador", v)


async def antiga(db, nome, **campos) -> User:
    u = await pessoa(db, nome, **campos)
    u.pedir_senha_nova = True
    await db.commit()
    return u


async def pede(client) -> bool:
    return (await client.get("/api/auth/me")).json()["pedir_senha_nova"]


async def test_a_propria_troca_desliga_o_pedido(client, db):
    u = await antiga(db, "azeroth")
    assert (await entrar(client, {"nome": "azeroth", "senha": HOJE})).status_code == 200
    assert await pede(client) is True
    # Uma fácil não desliga; a aba de antes, que ainda manda a de hoje, é conferida como sempre.
    for corpo in (
        {"senha_nova": "1234"},
        {"senha_nova": "48"},
        {"senha_atual": "outra", "senha_nova": "4827"},
    ):
        assert (await client.post("/api/auth/senha", json=corpo)).status_code == 422
        assert await pede(client) is True
    # Só a nova (Eduardo, 16/12).
    assert (await client.post("/api/auth/senha", json={"senha_nova": "4827"})).status_code == 204
    assert await pede(client) is False
    await db.refresh(u)
    assert u.pedir_senha_nova is False
    assert (await entrar(client, {"nome": "azeroth", "senha": "4827"})).status_code == 200


async def test_sem_a_atual_so_uma_vez(client, db):
    """Depois da telinha, e para quem não foi chamado, o Trocar senha volta a pedir a atual."""
    u = await antiga(db, "azeroth")
    await entrar(client, {"nome": "azeroth", "senha": HOJE})
    assert (await client.post("/api/auth/senha", json={"senha_nova": "4827"})).status_code == 204
    r = await client.post("/api/auth/senha", json={"senha_nova": "5938"})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "falta_senha_atual")
    assert (await entrar(client, {"nome": "azeroth", "senha": "4827"})).status_code == 200
    r = await client.post("/api/auth/senha", json={"senha_atual": "4827", "senha_nova": "5938"})
    assert r.status_code == 204
    await db.refresh(u)
    assert u.pedir_senha_nova is False


async def test_sem_entrar_ninguem_troca(client, db):
    await antiga(db, "azeroth")
    client.cookies.clear()
    r = await client.post("/api/auth/senha", json={"senha_nova": "4827"})
    assert r.status_code == 401


async def test_a_senha_posta_pelo_administrador_tambem_desliga(client, db):
    await pessoa(db, "chefe", role=UserRole.ADMIN)
    u = await antiga(db, "azeroth")
    await entrar(client, {"nome": "chefe", "senha": HOJE})
    assert await pede(client) is False, "a senha dele não foi marcada"
    r = await client.post(f"/api/users/{u.id}/password", json={"password": "4827"})
    assert r.status_code == 204
    await db.refresh(u)
    assert u.pedir_senha_nova is False


async def test_administrador_que_fica_com_a_longa_nao_e_chamado(client, db, longa):
    await antiga(db, "chefe", role=UserRole.ADMIN)
    longa(False)
    await entrar(client, {"nome": "chefe", "senha": HOJE})
    assert await pede(client) is True
    longa(True)
    assert await pede(client) is False


async def test_sem_senha_nao_ha_o_que_trocar(client, db):
    u = await antiga(db, "azeroth")
    await entrar(client, {"nome": "azeroth", "senha": HOJE})
    u.password_hash = None
    await db.commit()
    assert await pede(client) is False


async def test_quem_e_incluido_agora_ja_nasce_com_a_de_4(client, db):
    await pessoa(db, "chefe", role=UserRole.ADMIN)
    await entrar(client, {"nome": "chefe", "senha": HOJE})
    r = await client.post("/api/users", json={"name": "novata", "password": "4827"})
    assert r.status_code in (200, 201), r.text
    novo = await db.execute(text("SELECT pedir_senha_nova FROM users WHERE name = 'novata'"))
    assert novo.scalar_one() is False


async def test_migration_0671_marca_quem_tem_senha_e_desce(db):
    spec = importlib.util.spec_from_file_location("m0671", ARQUIVO)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    r = mod.SCHEMA = f"{Base.metadata.schema}_m0671"

    async def passo(nome):
        def rodar(conexao):
            with Operations.context(MigrationContext.configure(conexao)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(rodar)
        await db.commit()

    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(
        text(f'CREATE TABLE "{r}".users (id int PRIMARY KEY, open_id text, password_hash text)')
    )
    await db.execute(
        text(
            f"""INSERT INTO "{r}".users VALUES (1, 'email:a', 'h'), (2, 'email:b', NULL),
            (3, 'gerente:x', 'h'), (4, 'system:y', 'h'), (5, 'usuario:z', 'h')"""
        )
    )
    await db.commit()
    try:
        await passo("upgrade")
        marcados = await db.execute(
            text(f'SELECT id FROM "{r}".users WHERE pedir_senha_nova ORDER BY id')
        )
        assert [x[0] for x in marcados] == [1, 5]
        await db.execute(text(f"""INSERT INTO "{r}".users VALUES (6, 'email:c', 'h')"""))
        novo = await db.execute(text(f'SELECT pedir_senha_nova FROM "{r}".users WHERE id = 6'))
        assert novo.scalar_one() is False
        await db.commit()
        await passo("downgrade")
        colunas = await db.execute(
            text("SELECT column_name FROM information_schema.columns WHERE table_schema = :s"),
            {"s": r},
        )
        assert sorted(x[0] for x in colunas) == ["id", "open_id", "password_hash"]
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
