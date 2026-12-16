"""16/12/2026: quem tem a senha de antes é chamado a trocar ao abrir o site.

O servidor diz quem (`pedir_senha_nova` no /me); a janela é a Trocar senha da M-951. A 0671 marcou
quem tinha a senha de antes dos 4 números; a 0677 (M-978) marca TODOS com senha, para a de letras e
números, e o administrador também troca (a senha longa saiu)."""

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.models import Base, User, UserRole
from app.models.user import LOGIN_DE_GERENTE
from app.services import rate_limit
from tests.login_de_teste import RedisDeMentira, entrar, pessoa

HOJE = "senha-de-hoje"
ARQUIVO = Path(__file__).parents[1] / "alembic/versions/0671_pedir_senha_nova.py"
ARQUIVO_0677 = Path(__file__).parents[1] / "alembic/versions/0677_senha_letras_e_numeros.py"
NOVA = "casa47"


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    r = RedisDeMentira()
    monkeypatch.setattr("app.redis_client.redis", r)
    monkeypatch.setattr(rate_limit, "redis", r)
    return r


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
    # A de 4 números, a incompleta e a fácil não desligam (M-978).
    for corpo in ({"senha_nova": "1234"}, {"senha_nova": "48"}, {"senha_nova": "abc123"}):
        assert (await client.post("/api/auth/senha", json=corpo)).status_code == 422
        assert await pede(client) is True
    # Só a nova (Eduardo, 16/12).
    assert (await client.post("/api/auth/senha", json={"senha_nova": NOVA})).status_code == 204
    assert await pede(client) is False
    await db.refresh(u)
    assert u.pedir_senha_nova is False
    assert (await entrar(client, {"nome": "azeroth", "senha": NOVA})).status_code == 200


async def test_sem_entrar_ninguem_troca(client, db):
    await antiga(db, "azeroth")
    client.cookies.clear()
    r = await client.post("/api/auth/senha", json={"senha_nova": NOVA})
    assert r.status_code == 401


async def test_a_senha_posta_pelo_administrador_tambem_desliga(client, db):
    await pessoa(db, "chefe", role=UserRole.ADMIN)
    u = await antiga(db, "azeroth")
    await entrar(client, {"nome": "chefe", "senha": HOJE})
    assert await pede(client) is False, "a senha dele não foi marcada"
    r = await client.post(f"/api/users/{u.id}/password", json={"password": NOVA})
    assert r.status_code == 204
    await db.refresh(u)
    assert u.pedir_senha_nova is False


async def test_o_administrador_tambem_e_chamado_e_a_senha_longa_saiu(client, db):
    """M-978: a senha longa do administrador saiu; ele troca como todos."""
    await antiga(db, "chefe", role=UserRole.ADMIN)
    await entrar(client, {"nome": "chefe", "senha": HOJE})
    eu = (await client.get("/api/auth/me")).json()
    assert eu["pedir_senha_nova"] is True
    assert "senha_longa" not in eu
    r = await client.post("/api/auth/senha", json={"senha_nova": "senha-de-amanha"})
    assert r.status_code == 422, "nem o administrador fica com a longa sem números"
    assert (await client.post("/api/auth/senha", json={"senha_nova": NOVA})).status_code == 204
    assert await pede(client) is False


async def test_sem_senha_nao_ha_o_que_trocar(client, db):
    u = await antiga(db, "azeroth")
    await entrar(client, {"nome": "azeroth", "senha": HOJE})
    u.password_hash = None
    await db.commit()
    assert await pede(client) is False


async def test_quem_e_incluido_agora_ja_nasce_com_a_nova(client, db):
    await pessoa(db, "chefe", role=UserRole.ADMIN)
    await entrar(client, {"nome": "chefe", "senha": HOJE})
    r = await client.post("/api/users", json={"name": "novata", "password": NOVA})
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


def _carregar(arquivo: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _rodar(db, mod, passo: str) -> None:
    def rodar(conexao):
        with Operations.context(MigrationContext.configure(conexao)):
            getattr(mod, passo)()

    await (await db.connection()).run_sync(rodar)
    await db.commit()


async def test_migration_0677_todos_com_senha_trocam_no_proximo_acesso(client, db):
    """M-978: depois da 0677 o /me traz `pedir_senha_nova` para todos com senha (o administrador
    também). Sem senha, Gerentão e sistema ficam de fora. Roda no schema de teste de verdade."""
    mod = _carregar(ARQUIVO_0677, "m0677")
    mod.SCHEMA = Base.metadata.schema
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    comum = await pessoa(db, "azeroth")
    ja = await antiga(db, "londres")
    sem = await pessoa(db, "sem senha", senha=None)
    gerente = await pessoa(db, "gerentao", email="gerentao@davinci-test.com")
    gerente.open_id = f"{LOGIN_DE_GERENTE}teste"
    sistema = await pessoa(db, "robo", email="robo@davinci-test.com")
    sistema.open_id = "system:robo"
    await db.commit()

    await entrar(client, {"nome": "azeroth", "senha": HOJE})
    assert await pede(client) is False
    await _rodar(db, mod, "upgrade")
    for nome in ("chefe", "azeroth", "londres"):
        assert (await entrar(client, {"nome": nome, "senha": HOJE})).status_code == 200, nome
        assert await pede(client) is True, nome
    for u in (chefe, comum, ja, sem, gerente, sistema):
        await db.refresh(u)
    assert [u.pedir_senha_nova for u in (chefe, comum, ja, sem, gerente, sistema)] == [
        True, True, True, False, False, False,
    ]
    # Descer não desmarca ninguém.
    await _rodar(db, mod, "downgrade")
    await db.refresh(comum)
    assert comum.pedir_senha_nova is True
