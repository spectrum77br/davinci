"""M-948: a senha NOVA do administrador, dos dois jeitos. Quem decide é uma chave só,
`senha_longa_do_administrador` (False = 4 números, como a de todos; True = 8 letras ou mais)."""

import pytest

from app.config import Settings, get_settings
from app.models import UserRole
from app.security.password import verify_password
from app.services import rate_limit
from tests.login_de_teste import RedisDeMentira, entrar, pessoa

HOJE = "senha-de-hoje"
LONGA = "cavalo-amarelo"
QUATRO = (422, {"code": "senha_4_digitos", "mensagem": "A senha tem 4 números."})
CURTA = (
    422,
    {"code": "senha_curta", "mensagem": "A senha de administrador tem 8 letras ou mais."},
)


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    r = RedisDeMentira()
    monkeypatch.setattr("app.redis_client.redis", r)
    monkeypatch.setattr(rate_limit, "redis", r)


@pytest.fixture
def chave(monkeypatch):
    return lambda v: monkeypatch.setattr(get_settings(), "senha_longa_do_administrador", v)


def lido(r):
    return (r.status_code, r.json()["detail"] if r.status_code >= 400 else None)


async def pelos_dois_caminhos(client, u, atual, nova):
    """Trocar senha, e o campo Senha do próprio cadastro. Os dois têm de responder igual."""
    a = await client.post("/api/auth/senha", json={"senha_atual": atual, "senha_nova": nova})
    if a.status_code >= 400:
        b = await client.post(f"/api/users/{u.id}/password", json={"password": nova})
        assert lido(a) == lido(b)
    return lido(a)


def test_como_vai_no_ar():
    # O texto da M-948: 4 números para todos. Trocar aqui e no config.py, e em mais nada.
    assert Settings.model_fields["senha_longa_do_administrador"].default is False


@pytest.mark.parametrize(
    ("longa", "boa", "recusadas"),
    [
        (False, "4827", {LONGA: QUATRO, "48271": QUATRO, "": QUATRO}),
        (True, LONGA, {"4827": CURTA, "1234567": CURTA, "": CURTA}),
    ],
)
async def test_o_administrador_dos_dois_jeitos(client, db, chave, longa, boa, recusadas):
    chave(longa)
    u = await pessoa(db, "chefe", role=UserRole.ADMIN)
    # A senha de hoje entra dos dois jeitos.
    assert (await entrar(client, {"nome": "chefe", "senha": HOJE})).status_code == 200
    assert (await client.get("/api/auth/me")).json()["senha_longa"] is longa
    for nova, esperado in recusadas.items():
        assert await pelos_dois_caminhos(client, u, HOJE, nova) == esperado, nova
    await db.refresh(u)
    assert verify_password(HOJE, u.password_hash), "recusada não troca"

    assert await pelos_dois_caminhos(client, u, HOJE, boa) == (204, None)
    r = await client.post(f"/api/users/{u.id}/password", json={"password": boa})
    assert r.status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 200, "a sessão não cai"
    assert (await entrar(client, {"nome": "chefe", "senha": boa})).status_code == 200
    assert (await entrar(client, {"nome": "chefe", "senha": HOJE})).status_code == 401


@pytest.mark.parametrize("longa", [False, True])
async def test_os_outros_sao_sempre_4_numeros(client, db, chave, longa):
    chave(longa)
    await pessoa(db, "chefe", role=UserRole.ADMIN)
    u = await pessoa(db, "fulano")
    # O administrador pondo a senha de outra pessoa, e incluindo alguém: a regra é a da pessoa.
    assert (await entrar(client, {"nome": "chefe", "senha": HOJE})).status_code == 200
    rota = f"/api/users/{u.id}/password"
    assert lido(await client.post(rota, json={"password": LONGA})) == QUATRO
    assert lido(await client.post(rota, json={"password": "1234"}))[1]["code"] == "senha_obvia"
    assert (await client.post(rota, json={"password": "4827"})).status_code == 204
    novo = {"name": "novo", "password": LONGA}
    assert lido(await client.post("/api/users", json=novo)) == QUATRO
    r = await client.post("/api/users", json={**novo, "password": "7392"})
    assert r.status_code == 201, r.text
    # E a própria pessoa.
    assert (await entrar(client, {"nome": "fulano", "senha": "4827"})).status_code == 200
    assert (await client.get("/api/auth/me")).json()["senha_longa"] is False
    r = await client.post("/api/auth/senha", json={"senha_atual": "4827", "senha_nova": LONGA})
    assert lido(r) == QUATRO


async def test_virar_a_chave_nao_tira_ninguem(client, db, chave):
    """Quem já trocou para 4 números continua entrando depois que a regra volta a ser a longa."""
    chave(False)
    u = await pessoa(db, "chefe", role=UserRole.ADMIN)
    assert (await entrar(client, {"nome": "chefe", "senha": HOJE})).status_code == 200
    assert await pelos_dois_caminhos(client, u, HOJE, "4827") == (204, None)
    chave(True)
    assert (await client.get("/api/auth/me")).json()["senha_longa"] is True
    assert (await entrar(client, {"nome": "chefe", "senha": "4827"})).status_code == 200
    assert await pelos_dois_caminhos(client, u, "4827", LONGA) == (204, None)
    assert (await entrar(client, {"nome": "chefe", "senha": LONGA})).status_code == 200
