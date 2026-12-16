"""M-978 (16/12/2026): a senha nova tem letras e números, pelo menos 2 de cada, de 4 a 128.

Pedido do dono: "obrigar usuário a ter senha alfanumérica, mínimo de 2 letras e 2 números". Vale
para as três portas (a senha que o administrador põe, o + Incluir e a Trocar senha da própria
pessoa) e para todos: a "senha longa do administrador" saiu. O login é de verdade."""

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.config import Settings
from app.models import User, UserRole
from app.security.password import verify_password
from app.services import rate_limit, senha_trava
from tests.login_de_teste import RedisDeMentira, entrar, pessoa

HOJE = "senha-de-hoje"
FRACA = (
    422,
    {
        "code": "senha_fraca",
        "mensagem": "A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).",
    },
)
OBVIA = (422, {"code": "senha_obvia", "mensagem": "Senha fácil demais. Escolha outra."})
O_NOME = (422, {"code": "senha_obvia", "mensagem": "A senha não pode ser o seu nome."})

# As do texto do Harry primeiro; depois sem 2 de cada, com o que não é letra nem número, com acento,
# os algarismos e letras de outros alfabetos, o espaço e a quebra nas pontas, e a de 129.
RECUSADAS = [
    "1234", "abcd", "a123", "ab1", "ab 12",
    "", "12", "abc1", "1abc", "4827", "senha-de-hoje", "cavalo-amarelo", "cavaloamarelo",
    "ab-12", "ab_12", "ab12!", "ação12", "ab١٢", "ａｂ１２", " ab12", "ab12 ", "ab12\n", "ab\t12",
    "a" * 127 + "12",
]
ACEITAS = ["ab12", "AB12", "a1b2", "12ab", "Casa2026", "x9Y8", "a" * 126 + "12"]


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    r = RedisDeMentira()
    monkeypatch.setattr("app.redis_client.redis", r)
    monkeypatch.setattr(rate_limit, "redis", r)


def lido(r):
    return (r.status_code, r.json()["detail"] if r.status_code >= 400 else None)


async def pelas_tres_portas(client, chefe, alvo, nova, *, nome="novo"):
    """O administrador (chefe) pondo a senha de alvo, incluindo alguém e trocando a própria. As três
    respondem igual; a pessoa que entrou continua sendo o chefe."""
    a = lido(await client.post(f"/api/users/{alvo.id}/password", json={"password": nova}))
    b = lido(await client.post("/api/users", json={"name": nome, "password": nova}))
    c = lido(await client.post("/api/auth/senha", json={"senha_nova": nova}))
    return a, b, c


def test_a_senha_longa_do_administrador_saiu():
    assert "senha_longa_do_administrador" not in Settings.model_fields
    assert not hasattr(senha_trava, "senha_longa")


@pytest.mark.parametrize("senha", RECUSADAS)
def test_recusadas_pela_regra(senha):
    with pytest.raises(HTTPException) as e:
        senha_trava.conferir_senha_nova(senha)
    assert (e.value.status_code, e.value.detail) == FRACA


@pytest.mark.parametrize("senha", ACEITAS)
def test_aceitas_pela_regra(senha):
    senha_trava.conferir_senha_nova(senha, nome="fulano")


def test_as_fracas_da_lista_e_o_ab12_do_exemplo():
    assert {"abc123", "senha123", "1234ab", "abcd12"} <= senha_trava.SENHAS_FRACAS
    assert "ab12" not in senha_trava.SENHAS_FRACAS
    for fraca in sorted(senha_trava.SENHAS_FRACAS):
        assert senha_trava._SO_LETRAS_E_NUMEROS.fullmatch(fraca), "todas passam na regra..."
        assert sum(c.isalpha() for c in fraca) >= 2 and sum(c.isdigit() for c in fraca) >= 2
        for escrita in (fraca, fraca.upper(), fraca.capitalize()):
            with pytest.raises(HTTPException) as e:  # ...e mesmo assim são recusadas
                senha_trava.conferir_senha_nova(escrita)
            assert (e.value.status_code, e.value.detail) == OBVIA, escrita


async def test_as_tres_portas_com_o_texto_do_harry(client, db):
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    alvo = await pessoa(db, "fulano")
    assert (await entrar(client, {"nome": "chefe", "senha": HOJE})).status_code == 200
    for nova in ("1234", "abcd", "a123", "ab1", "ab 12"):
        assert await pelas_tres_portas(client, chefe, alvo, nova) == (FRACA, FRACA, FRACA), nova
    assert await pelas_tres_portas(client, chefe, alvo, "abc123") == (OBVIA, OBVIA, OBVIA)
    for u in (chefe, alvo):
        await db.refresh(u)
        assert verify_password(HOJE, u.password_hash), "recusada não troca"
    # "ab12" entra pelas três (o + Incluir cria o "novo").
    assert await pelas_tres_portas(client, chefe, alvo, "ab12") == (
        (204, None),
        (201, None),
        (204, None),
    )
    assert (await entrar(client, {"nome": "fulano", "senha": "ab12"})).status_code == 200
    assert (await entrar(client, {"nome": "novo", "senha": "ab12"})).status_code == 200
    assert (await entrar(client, {"nome": "chefe", "senha": "ab12"})).status_code == 200
    assert (await entrar(client, {"nome": "chefe", "senha": HOJE})).status_code == 401


async def test_criar_usuario_com_1234_e_recusado_e_nao_cria(client, db):
    await pessoa(db, "chefe", role=UserRole.ADMIN)
    assert (await entrar(client, {"nome": "chefe", "senha": HOJE})).status_code == 200
    r = await client.post("/api/users", json={"name": "novata", "password": "1234"})
    assert lido(r) == FRACA
    assert await db.scalar(select(User.id).where(User.name == "novata")) is None


async def test_a_senha_igual_ao_nome_e_recusada(client, db):
    """Sem diferença de maiúscula e sem os espaços do nome. Parecida não é igual."""
    await pessoa(db, "chefe", role=UserRole.ADMIN)
    loja = await pessoa(db, "Loja 77")
    assert (await entrar(client, {"nome": "chefe", "senha": HOJE})).status_code == 200
    for nova in ("Loja77", "loja77", "LOJA77"):
        r = await client.post(f"/api/users/{loja.id}/password", json={"password": nova})
        assert lido(r) == O_NOME, nova
    corpo = {"name": "vendas 12", "password": "Vendas12"}
    assert lido(await client.post("/api/users", json=corpo)) == O_NOME
    # A própria pessoa.
    r = await client.post(f"/api/users/{loja.id}/password", json={"password": "loja778"})
    assert r.status_code == 204
    assert (await entrar(client, {"nome": "Loja 77", "senha": "loja778"})).status_code == 200
    r = await client.post("/api/auth/senha", json={"senha_nova": "loja77"})
    assert lido(r) == O_NOME


async def test_o_administrador_segue_a_mesma_regra(client, db):
    """Antes (M-948) a chave deixava o administrador com 8 letras sem números: saiu."""
    await pessoa(db, "chefe", role=UserRole.ADMIN)
    assert (await entrar(client, {"nome": "chefe", "senha": HOJE})).status_code == 200
    eu = (await client.get("/api/auth/me")).json()
    assert "senha_longa" not in eu
    for nova in ("cavalo-amarelo", "cavaloamarelo", "1234"):
        assert lido(await client.post("/api/auth/senha", json={"senha_nova": nova})) == FRACA
    r = await client.post("/api/auth/senha", json={"senha_nova": "cavalo2amarelo3"})
    assert r.status_code == 204
    assert (await entrar(client, {"nome": "chefe", "senha": "cavalo2amarelo3"})).status_code == 200


async def test_a_senha_de_4_numeros_de_hoje_continua_entrando(client, db):
    """A regra é só para a senha NOVA: quem tem 4 números entra e é chamado a trocar (0677)."""
    u = await pessoa(db, "fulano", senha="4827")
    assert (await entrar(client, {"nome": "fulano", "senha": "4827"})).status_code == 200
    await db.refresh(u)
    assert verify_password("4827", u.password_hash)
