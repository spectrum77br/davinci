"""M-951 (15/12/2026): a pessoa troca a própria senha (POST /api/auth/senha).

O login é de verdade (cookie, banco, bcrypt). O Redis é de mentira."""

import asyncio

import pytest
import structlog
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.historico import nomes
from app.main import app
from app.models import SenhaTrava, User, UserRole, UserStatus
from app.security.password import verify_password
from app.services import rate_limit, senha_trava
from tests.login_de_teste import RedisDeMentira, Relogio, entrar, pessoa

HOJE = "senha-de-hoje"  # a senha de antes, com letras e mais de 8
ROTA = "/api/auth/senha"


@pytest.fixture(autouse=True)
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


def outro_navegador():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def trocar(client, atual, nova):
    r = await client.post(ROTA, json={"senha_atual": atual, "senha_nova": nova})
    return (r.status_code, r.json()["detail"] if r.content else None)


async def trava_de(db, u) -> SenhaTrava:
    return (
        await db.execute(
            select(SenhaTrava)
            .where(SenhaTrava.user_id == u.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def logar(client, nome, senha=HOJE):
    return (await entrar(client, {"nome": nome, "senha": senha})).status_code


@pytest.mark.parametrize("papel", [UserRole.USER, UserRole.ADMIN])
async def test_troca_a_propria_senha(client, db, papel):
    u = await pessoa(db, "fulano", role=papel)
    outra = await pessoa(db, "beltrano")
    antes_da_outra = outra.password_hash
    assert await logar(client, "fulano") == 200
    assert await trocar(client, HOJE, "4827") == (204, None)
    # A sessão aberta não cai, aqui nem no outro aparelho.
    assert (await client.get("/api/auth/me")).json()["id"] == str(u.id)
    async with outro_navegador() as outro:
        assert await logar(outro, "fulano", HOJE) == 401
        assert await logar(outro, "fulano", "4827") == 200
    await db.refresh(u)
    await db.refresh(outra)
    assert verify_password("4827", u.password_hash)
    assert outra.password_hash == antes_da_outra


async def test_so_quem_esta_dentro_e_ativo(client, db):
    assert (await trocar(client, HOJE, "4827"))[0] == 401
    await pessoa(db, "pendente", status=UserStatus.PENDING)
    assert await logar(client, "pendente") == 200
    assert (await trocar(client, HOJE, "4827"))[0] == 403


async def test_a_nova_segue_a_regra_e_nao_conta_como_erro(client, db):
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    for nova in ("", "482", "48271", "48a7", HOJE, "４８２７"):
        s, d = await trocar(client, HOJE, nova)
        assert (s, d["code"], d["mensagem"]) == (422, "senha_4_digitos", "A senha tem 4 números.")
    for nova in ("1234", "0000", "9876"):
        s, d = await trocar(client, HOJE, nova)
        assert (s, d["code"]) == (422, "senha_obvia")
        assert d["mensagem"] == "Senha fácil demais. Escolha outra."
    assert await trocar(client, HOJE, "4827") == (204, None)
    igual = {"code": "senha_igual", "mensagem": "A nova senha é igual à atual."}
    assert await trocar(client, "4827", "4827") == (422, igual)
    t = await trava_de(db, u)
    assert (t.erros_seguidos, t.erros_em) == (0, [])


ERRADA = (422, {"code": "senha_atual_errada", "mensagem": "Senha atual errada."})


async def test_senha_atual_errada_conta_no_bloqueio(client, db, relogio):
    """A mesma conta da tela Entrar: 2 lá e 3 aqui dão os 5."""
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    async with outro_navegador() as fora:
        for _ in range(2):
            assert await logar(fora, "fulano", "errada") == 401
        assert await trocar(client, "errada", "4827") == ERRADA
        assert await trocar(client, "errada", "4827") == ERRADA
        s, d = await trocar(client, "errada", "4827")
        assert (s, d) == (429, {"code": "rate_limited", "retry_after": 900})
        # Bloqueado dos dois lados, nem com a certa; a sessão fica.
        assert (await trocar(client, HOJE, "4827"))[0] == 429
        assert await logar(fora, "fulano") == 429
        assert (await client.get("/api/auth/me")).json()["id"] == str(u.id)
        relogio.andar(minutes=15, seconds=1)
        assert await trocar(client, HOJE, "4827") == (204, None)
        assert await logar(fora, "fulano", "4827") == 200


async def test_quem_esta_travado_e_tem_a_sessao_aberta_se_destrava(client, db, relogio, redis):
    """Alguém de fora errou a senha dela de propósito até travar: quem está dentro troca a própria
    senha e volta a poder entrar, sem esperar um administrador."""
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    async with outro_navegador() as fora:
        for _ in range(2):
            for _ in range(5):
                await logar(fora, "fulano", "errada")
            relogio.andar(minutes=16)
            redis.dados.clear()
        assert await logar(fora, "fulano") == 403
        assert (await trava_de(db, u)).travado_em is not None
        # A errada continua contando e não destrava.
        assert await trocar(client, "errada", "4827") == ERRADA
        assert (await trava_de(db, u)).travado_em is not None
        assert await trocar(client, HOJE, "4827") == (204, None)
        t = await trava_de(db, u)
        assert (t.travado_em, t.bloqueado_ate, t.erros_seguidos, t.erros_em) == (None, None, 0, [])
        assert await logar(fora, "fulano", "4827") == 200


async def test_dois_erros_ao_mesmo_tempo_contam_dois(client, db):
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    rs = await asyncio.gather(*(trocar(client, "errada", "4827") for _ in range(2)))
    assert rs == [ERRADA, ERRADA]
    assert (await trava_de(db, u)).erros_seguidos == 2


async def test_duas_trocas_ao_mesmo_tempo_so_uma_vale(client, db):
    """A segunda confere a senha atual DEPOIS da primeira gravar."""
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    rs = await asyncio.gather(trocar(client, HOJE, "4827"), trocar(client, HOJE, "7392"))
    assert sorted(s for s, _ in rs) == [204, 422]
    nova = "4827" if rs[0][0] == 204 else "7392"
    u = await db.get(User, u.id, populate_existing=True)
    assert verify_password(nova, u.password_hash)


async def test_quem_nao_tem_senha_nao_poe_uma_por_aqui(client, db):
    """Entrou pelo código: quem põe a primeira senha é um administrador."""
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    u.password_hash = None
    await db.commit()
    for _ in range(6):  # não é erro de senha: não bloqueia nem trava
        assert await trocar(client, HOJE, "4827") == (
            422,
            {
                "code": "sem_senha",
                "mensagem": "Você ainda não tem senha. Peça uma a um administrador.",
            },
        )
    await db.refresh(u)
    assert u.password_hash is None
    assert (await trava_de(db, u)).erros_em == []


async def test_sao_20_tentativas_por_dia(client, db, relogio):
    """Num computador deixado aberto, ninguém descobre a senha tentando o dia todo. Nem a certa
    passa da 20ª; a senha nova do administrador solta."""
    chefe = await pessoa(db, "chefe", role=UserRole.ADMIN)
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    for _ in range(4):
        saidas = [(await trocar(client, "errada", "4827"))[0] for _ in range(5)]
        assert saidas == [422] * 4 + [429]
        relogio.andar(minutes=16)
    s, d = await trocar(client, HOJE, "4827")
    assert (s, d["code"]) == (429, "rate_limited") and d["retry_after"] > 20 * 3600
    async with outro_navegador() as adm:
        assert await logar(adm, chefe.name) == 200
        r = await adm.post(f"/api/users/{u.id}/password", json={"password": "4827"})
        assert r.status_code == 204, r.text
    assert await trocar(client, "4827", "7392") == (204, None)


async def test_a_senha_nao_vai_para_o_log_nem_para_o_historico(client, db):
    await pessoa(db, "fulano", senha="segredo-9317")
    assert await logar(client, "fulano", "segredo-9317") == 200
    with structlog.testing.capture_logs() as logs:
        await trocar(client, "chute-5521", "4827")
        await trocar(client, "segredo-9317", "4827")
    texto = str(logs)
    assert "senha_trocada" in texto
    assert "5521" not in texto and "9317" not in texto and "4827" not in texto
    assert nomes.SEM_CORPO.search(ROTA)
    assert nomes.FRASES[("POST", ROTA)] == "trocou a própria senha"
