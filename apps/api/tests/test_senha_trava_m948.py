"""M-948 (15/12/2026): a senha de 4 números, a recusa das fáceis e a trava por pessoa.

Aqui o login é de verdade (cookie, banco, bcrypt): nada de `auth_as`. O Redis é de mentira."""

# ruff: noqa: S608 — SQL montado só com o nome do schema de teste
import asyncio
import importlib.util
from pathlib import Path

import pytest
import pytest_asyncio
import structlog
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.config import get_settings
from app.historico.sql import a_cobrir, a_descobrir
from app.main import app
from app.models import Alert, Base, SenhaTrava, User, UserRole, UserStatus
from app.security.password import verify_password
from app.services import rate_limit, senha_trava
from app.worker_pool import get_arq_pool
from tests import login_de_teste
from tests.login_de_teste import FilaDeEmail, RedisDeMentira, Relogio, pessoa

HOJE = "senha-de-hoje"  # a senha de antes, com mais de 8 letras


@pytest.fixture
def redis(monkeypatch):
    r = RedisDeMentira()
    monkeypatch.setattr("app.redis_client.redis", r)
    monkeypatch.setattr(rate_limit, "redis", r)
    return r


@pytest.fixture
def relogio(monkeypatch, redis):
    rel = Relogio()
    monkeypatch.setattr(senha_trava, "_agora", rel)
    redis.agora = rel.segundos
    return rel


@pytest_asyncio.fixture
async def fila():
    f = FilaDeEmail()
    app.dependency_overrides[get_arq_pool] = lambda: f
    yield f
    app.dependency_overrides.pop(get_arq_pool, None)


async def entrar(client, email, senha):
    return await login_de_teste.entrar(client, {"email": email, "password": senha})


async def errar(client, u, vezes):
    return [await entrar(client, u.email, f"errada-{i}") for i in range(vezes)]


async def trava_de(db, u) -> SenhaTrava:
    return (
        await db.execute(
            select(SenhaTrava)
            .where(SenhaTrava.user_id == u.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


def _sem_limite_por_hora(redis):
    """Os 10 erros levam mais de 1 hora por causa do limite por hora: aqui ele é esvaziado."""
    for k in [k for k in redis.dados if k.startswith("login:rl:")]:
        del redis.dados[k]


# --------------------------------------------------------------------------- a senha nova

FACEIS = [str(n) * 4 for n in range(10)] + (
    "0123 1234 2345 3456 4567 5678 6789 9876 8765 7654 6543 5432 4321 3210".split()
)


def test_as_faceis_sao_as_24_do_pedido():
    assert sorted(senha_trava.SENHAS_OBVIAS) == sorted(FACEIS)
    assert len(FACEIS) == 24


@pytest.mark.parametrize(
    "senha",
    ["", "482", "48271", "48a7", " 4827", "4827 ", "4827\n", "senha-de-hoje", "４８２７", "٤٨٢٧"],
)
async def test_senha_nova_tem_4_numeros(client, db, auth_as, senha):
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    alvo = await pessoa(db, "fulano")
    antes = alvo.password_hash
    auth_as(chefe)
    for r in (
        await client.post(f"/api/users/{alvo.id}/password", json={"password": senha}),
        await client.post(
            "/api/users", json={"email": "n@davinci-test.com", "name": "novo", "password": senha}
        ),
    ):
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {
            "code": "senha_4_digitos",
            "mensagem": "A senha tem 4 números.",
        }
    await db.refresh(alvo)
    assert alvo.password_hash == antes


async def test_senha_facil_e_recusada(client, db, auth_as):
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    auth_as(chefe)
    for senha in FACEIS:
        r = await client.post(f"/api/users/{chefe.id}/password", json={"password": senha})
        assert r.status_code == 422, senha
        assert r.json()["detail"] == {
            "code": "senha_obvia",
            "mensagem": "Senha fácil demais. Escolha outra.",
        }
    r = await client.post(
        "/api/users", json={"email": "n@davinci-test.com", "name": "novo", "password": "1234"}
    )
    assert r.json()["detail"]["code"] == "senha_obvia"


async def test_a_senha_de_4_numeros_entra_e_o_hash_continua_bcrypt(client, db, auth_as, redis):
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    alvo = await pessoa(db, "fulano")
    auth_as(chefe)
    r = await client.post(f"/api/users/{alvo.id}/password", json={"password": "0417"})
    assert r.status_code == 204, r.text
    auth_as(None)
    await db.refresh(alvo)
    assert alvo.password_hash.startswith("$2b$12$") and verify_password("0417", alvo.password_hash)
    assert (await entrar(client, alvo.email, "0417")).status_code == 200
    assert (await entrar(client, alvo.email, HOJE)).status_code == 401  # a de antes saiu
    assert (await entrar(client, alvo.email, "417")).status_code == 401  # o zero conta


async def test_um_administrador_continua_sem_trocar_a_senha_de_outro(client, db, auth_as):
    um = await pessoa(db, "um", role=UserRole.ADMIN)
    outro = await pessoa(db, "outro", role=UserRole.ADMIN)
    auth_as(um)
    r = await client.post(f"/api/users/{outro.id}/password", json={"password": "4827"})
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "cannot_set_admin_password")


# --------------------------------------------------------------------------- a trava


async def test_a_senha_de_hoje_continua_entrando(client, db, redis):
    for nome, papel in (("chefe", UserRole.ADMIN), ("fulano", UserRole.USER)):
        u = await pessoa(db, nome, role=papel)
        r = await entrar(client, u.email.upper(), HOJE)
        assert r.status_code == 200, r.text
        assert r.json()["user"]["role"] == papel.value
        assert (await client.get("/api/auth/me")).json()["id"] == str(u.id)


async def test_5_erros_seguidos_bloqueiam_15_minutos_ate_com_a_senha_certa(
    client, db, redis, relogio
):
    u = await pessoa(db, "fulano")
    rs = await errar(client, u, 5)
    assert [r.status_code for r in rs] == [401, 401, 401, 401, 429]
    assert all(r.json()["detail"] == {"code": "invalid_credentials"} for r in rs[:4])
    assert rs[4].json()["detail"] == {"code": "rate_limited", "retry_after": 900}
    assert rs[4].headers["retry-after"] == "900"

    relogio.andar(minutes=10)
    r = await entrar(client, u.email, HOJE)
    assert r.status_code == 429
    assert 290 <= r.json()["detail"]["retry_after"] <= 300  # o tempo que falta, e não 15 de novo
    # Insistir não conta nem empurra o fim.
    assert (await trava_de(db, u)).erros_seguidos == 0
    assert len((await trava_de(db, u)).erros_em) == 5

    relogio.andar(minutes=5, seconds=1)
    assert (await entrar(client, u.email, HOJE)).status_code == 200


async def test_reiniciar_o_servidor_nao_solta_ninguem(client, db, redis):
    u = await pessoa(db, "fulano")
    await errar(client, u, 5)
    redis.dados.clear()
    assert (await entrar(client, u.email, HOJE)).status_code == 429


async def test_acertar_zera_so_os_seguidos(client, db, redis, relogio):
    u = await pessoa(db, "fulano")
    for _ in range(2):
        await errar(client, u, 4)
        _sem_limite_por_hora(redis)
        assert (await entrar(client, u.email, HOJE)).status_code == 200
    t = await trava_de(db, u)
    assert (t.erros_seguidos, len(t.erros_em), t.travado_em) == (0, 8, None)
    # Os das 24 horas ficam: o 10º trava mesmo sem 5 seguidos.
    _sem_limite_por_hora(redis)
    rs = await errar(client, u, 2)
    assert [r.status_code for r in rs] == [401, 403]


async def test_o_erro_de_mais_de_24_horas_nao_conta(client, db, redis, relogio):
    u = await pessoa(db, "fulano")
    for _ in range(4):
        await errar(client, u, 4)  # 4 por dia, sem nunca acertar 5 seguidos…
        await entrar(client, u.email, HOJE)
        relogio.andar(hours=24, seconds=1)
        redis.dados.clear()
    t = await trava_de(db, u)
    assert (t.travado_em, len(t.erros_em)) == (None, 4)


async def test_10_erros_travam_e_avisam_os_administradores_uma_vez(client, db, redis, relogio):
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    u = await pessoa(db, "joão da silva")
    await errar(client, u, 5)
    relogio.andar(minutes=16)
    _sem_limite_por_hora(redis)
    rs = await errar(client, u, 5)
    assert [r.status_code for r in rs] == [401, 401, 401, 401, 403]
    assert rs[4].json()["detail"] == {
        "code": "acesso_travado",
        "mensagem": "Acesso travado. Procure um administrador.",
    }
    # Nem a senha certa, nem depois de um mês.
    relogio.andar(days=30)
    redis.dados.clear()
    assert (await entrar(client, u.email, HOJE)).status_code == 403

    avisos = (await db.execute(select(Alert))).scalars().all()
    assert len(avisos) == 1
    a = avisos[0]
    assert a.title == "joão da silva errou a senha 10 vezes em 24 horas"
    assert a.message == "Acesso travado até um administrador pôr senha nova."
    assert (a.escopo, a.user_id, a.severity.value) == ("adm", None, "warning")

    # O administrador vê no sino; quem não é administrador, não.
    assert (await entrar(client, chefe.email, HOJE)).status_code == 200
    assert "joão da silva" in (await client.get("/api/alerts")).text
    ve_alertas = {"alertas": {"view": True, "edit": False, "delete": False}}
    outro = await pessoa(db, "beltrano", permissions=ve_alertas)
    assert (await entrar(client, outro.email, HOJE)).status_code == 200
    r = await client.get("/api/alerts")
    assert (r.status_code, "joão da silva" in r.text) == (200, False)


async def test_senha_nova_do_administrador_destrava_e_zera_tudo(client, db, redis, relogio):
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    u = await pessoa(db, "fulano")
    await errar(client, u, 5)
    relogio.andar(minutes=16)
    _sem_limite_por_hora(redis)
    await errar(client, u, 5)
    assert (await trava_de(db, u)).travado_em is not None

    assert (await entrar(client, chefe.email, HOJE)).status_code == 200
    r = await client.post(f"/api/users/{u.id}/password", json={"password": "4827"})
    assert r.status_code == 204, r.text
    t = await trava_de(db, u)
    assert (t.travado_em, t.bloqueado_ate, t.erros_seguidos, t.erros_em) == (None, None, 0, [])
    assert (await entrar(client, u.email, "4827")).status_code == 200


async def test_errar_o_nome_do_gerentao_nao_trava_nem_avisa(client, db, relogio):
    """A IA tem um usuário com nome e sem senha: na tela Entrar é como um nome que não existe."""
    g = await pessoa(db, "Gerentão", role=UserRole.ADMIN)
    g.open_id, g.password_hash = f"gerente:{g.id}", None
    await db.commit()
    for _ in range(5):
        r = await entrar(client, "gerentão", "4827")
    assert r.status_code == 429
    assert (await db.scalars(select(SenhaTrava))).all() == []


def test_o_gatilho_do_historico_sai_da_senha_travas():
    assert a_descobrir(["senha_travas", "users"]) == ["senha_travas"]


async def test_senha_nova_zera_tambem_o_limite_por_hora(client, db, redis, relogio, monkeypatch):
    """8 erros na mesma hora: a senha que o administrador acabou de pôr entra na hora, e o limite
    das outras pessoas fica como estava."""
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    u, outra = await pessoa(db, "fulano"), await pessoa(db, "beltrana")
    for quem in (u, outra):
        await errar(client, quem, 5)
    relogio.andar(minutes=16)
    for quem in (u, outra):
        await errar(client, quem, 3)
        assert (await entrar(client, quem.email, HOJE)).status_code == 429

    assert (await entrar(client, chefe.email, HOJE)).status_code == 200
    r = await client.post(f"/api/users/{u.id}/password", json={"password": "4827"})
    assert r.status_code == 204, r.text
    assert (await entrar(client, u.email, "4827")).status_code == 200
    assert (await entrar(client, outra.email, HOJE)).status_code == 429

    # O Redis que falha na hora de zerar não desfaz a senha nova.
    async def fora(*_):
        raise ConnectionError

    assert (await entrar(client, chefe.email, HOJE)).status_code == 200
    monkeypatch.setattr(redis, "delete", fora)
    r = await client.post(f"/api/users/{u.id}/password", json={"password": "7392"})
    assert r.status_code == 204, r.text
    assert (await entrar(client, u.email, "7392")).status_code == 200


@pytest.mark.parametrize("antes", [0, 1])
async def test_dois_erros_ao_mesmo_tempo_contam_dois(client, db, redis, antes):
    """Com a linha da pessoa ainda por nascer (0) e com ela já lá (1)."""
    u = await pessoa(db, "fulano")
    await errar(client, u, antes)

    async def um():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            return await entrar(c, u.email, "errada")

    rs = await asyncio.gather(*(um() for _ in range(2)))
    assert [r.status_code for r in rs] == [401, 401]
    t = await trava_de(db, u)
    assert (t.erros_seguidos, len(t.erros_em)) == (antes + 2, antes + 2)


async def test_muitos_ao_mesmo_tempo_nao_furam_os_5(db, redis):
    """Com tudo junto, só 5 chegam a conferir a senha: a certa no meio das erradas não passa."""
    u = await pessoa(db, "fulano")

    async def um(senha):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            return await entrar(c, u.email, senha)

    rs = await asyncio.gather(*(um(f"errada-{i}") for i in range(7)))
    assert sorted(r.status_code for r in rs) == [401] * 4 + [429] * 3
    assert len((await trava_de(db, u)).erros_em) == 5


async def test_o_codigo_por_email_do_administrador_ignora_a_trava(client, db, redis, relogio, fila):
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    await errar(client, chefe, 5)
    relogio.andar(minutes=16)
    _sem_limite_por_hora(redis)
    await errar(client, chefe, 5)
    assert (await trava_de(db, chefe)).travado_em is not None

    client.cookies.clear()
    r = await client.post("/api/auth/request", json={"email": chefe.email})
    assert r.status_code == 200, r.text
    r = await client.post(
        "/api/auth/verify", json={"email": chefe.email, "code": fila.codigos[-1]["code"]}
    )
    assert r.status_code == 200, r.text
    assert (await client.get("/api/auth/me")).json()["id"] == str(chefe.id)
    # Entrar pelo código não destrava a senha…
    assert (await trava_de(db, chefe)).travado_em is not None
    # … e a senha nova posta por ele mesmo, sim.
    r = await client.post(f"/api/users/{chefe.id}/password", json={"password": "4827"})
    assert r.status_code == 204, r.text
    assert (await entrar(client, chefe.email, "4827")).status_code == 200


async def test_a_sessao_aberta_nao_cai(client, db, redis, relogio):
    """Nem com a pessoa bloqueada, nem travada, nem com a senha trocada."""
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    u = await pessoa(db, "fulano")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as aberta:
        assert (await entrar(aberta, u.email, HOJE)).status_code == 200

        async def dentro():
            return ((await aberta.get("/api/auth/me")).json() or {}).get("id") == str(u.id)

        assert await dentro()
        await errar(client, u, 5)
        assert await dentro()
        relogio.andar(minutes=16)
        _sem_limite_por_hora(redis)
        await errar(client, u, 5)
        assert (await trava_de(db, u)).travado_em is not None
        assert await dentro()
        _sem_limite_por_hora(redis)
        assert (await entrar(client, chefe.email, HOJE)).status_code == 200
        r = await client.post(f"/api/users/{u.id}/password", json={"password": "4827"})
        assert r.status_code == 204
        assert await dentro()


async def test_quem_nao_existe_responde_igual_ao_que_existe(client, db, redis, relogio):
    """Sem isto, errar 5 vezes diria quem existe."""
    u = await pessoa(db, "fulano")
    sem_senha = await pessoa(db, "beltrano", senha=None)

    async def roteiro(email):
        saida = []
        for passo in range(2):
            for i in range(6):
                r = await entrar(client, email, f"errada-{i}")
                saida.append((r.status_code, r.json(), r.headers.get("retry-after")))
            if not passo:
                relogio.andar(minutes=16)
                _sem_limite_por_hora(redis)
        return saida

    existe = await roteiro(u.email)
    assert [s for s, _, _ in existe] == [401] * 4 + [429] * 2 + [401] * 4 + [403] * 2
    assert await roteiro("ninguem@davinci-test.com") == existe
    assert await roteiro(sem_senha.email) == existe


async def test_o_limite_por_hora_e_por_ip_continuam(client, db, redis):
    s = get_settings()
    assert (s.login_rate_per_ip, s.login_rate_per_pessoa) == (20, 8)
    u = await pessoa(db, "fulano")
    for _ in range(8):
        assert (await entrar(client, u.email, HOJE)).status_code == 200
    r = await entrar(client, u.email, HOJE)
    assert (r.status_code, r.json()["detail"]["code"]) == (429, "rate_limited")
    # Por IP: 20 por hora, seja quem for.
    client.cookies.clear()
    for i in range(21):
        r = await client.post(
            "/api/auth/login",
            json={"email": f"x{i}@davinci-test.com", "password": "x"},
            headers={"x-forwarded-for": "10.9.9.9"},
        )
        assert r.status_code == (401 if i < 20 else 429)


async def test_conta_suspensa_responde_como_antes(client, db, redis):
    u = await pessoa(db, "fulano", status=UserStatus.SUSPENDED)
    r = await entrar(client, u.email, HOJE)
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "suspended"})


async def test_a_senha_nunca_vai_para_o_log(client, db, redis):
    u = await pessoa(db, "fulano", senha="segredo-9317")
    with structlog.testing.capture_logs() as logs:
        await entrar(client, u.email, "chute-5521")
        await entrar(client, "ninguem@davinci-test.com", "chute-5521")
        await entrar(client, u.email, "segredo-9317")
    assert logs and "5521" not in str(logs) and "9317" not in str(logs)
    assert not any("ninguem" in k for k in redis.dados)  # o digitado fica só em resumo


def test_a_trava_fica_fora_do_historico():
    assert a_cobrir(["senha_travas", "users"]) == ["users"]


async def test_apagar_a_pessoa_leva_a_trava(client, db, redis):
    u = await pessoa(db, "fulano")
    await errar(client, u, 1)
    await db.execute(text("DELETE FROM users WHERE id = :i"), {"i": u.id})
    await db.commit()
    assert (await db.execute(select(SenhaTrava))).first() is None
    assert await db.get(User, u.id, populate_existing=True) is None


# --------------------------------------------------------------------------- a migration

_RAIZ = Path(__file__).resolve().parent.parent


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0667", _RAIZ / "alembic/versions/0667_trava_de_senha.py"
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
    colunas = await db.execute(
        text(
            "SELECT column_name, data_type, udt_name, is_nullable, column_default"
            " FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'senha_travas' ORDER BY ordinal_position"
        ),
        {"s": schema},
    )
    travas = await db.execute(
        text(
            "SELECT c.conname, replace(pg_get_constraintdef(c.oid), :p, '') FROM pg_constraint c"
            " JOIN pg_namespace n ON n.oid = c.connamespace JOIN pg_class t ON t.oid = c.conrelid"
            " WHERE n.nspname = :s AND t.relname = 'senha_travas' AND c.contype <> 'n' ORDER BY 1"
        ),
        {"s": schema, "p": f"{schema}."},
    )
    return [tuple(x) for x in colunas], [tuple(x) for x in travas]


async def test_migration_0667_sobe_igual_ao_modelo_e_desce(db):
    mod = _carregar()
    assert mod.revision == "0667_trava_de_senha"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    modelo = Base.metadata.schema
    r = f"{modelo}_m0667"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(text(f'CREATE TABLE "{r}".users (id uuid PRIMARY KEY)'))
    await db.execute(text(f'INSERT INTO "{r}".users VALUES (gen_random_uuid())'))
    await db.commit()
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        nova = await _estrutura(db, r)
        assert nova == await _estrutura(db, modelo)
        assert [len(x) for x in nova] == [5, 2]
        # Ninguém nasce travado.
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".senha_travas')) == 0
        await db.commit()
        await _passo(db, mod, "downgrade")
        assert await _estrutura(db, r) == ([], [])
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".users')) == 1
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
