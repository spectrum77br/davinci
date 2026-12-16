"""M-951 (15/12/2026): a pessoa troca a própria senha (POST /api/auth/senha), só com a nova: a atual
saiu em 16/12/2026, por decisão do Eduardo.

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


async def trocar(client, nova):
    r = await client.post(ROTA, json={"senha_nova": nova})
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
    assert await trocar(client, "4827") == (204, None)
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
    assert (await trocar(client, "4827"))[0] == 401
    await pessoa(db, "pendente", status=UserStatus.PENDING)
    assert await logar(client, "pendente") == 200
    assert (await trocar(client, "4827"))[0] == 403


async def test_a_nova_segue_a_regra_e_nao_conta_como_erro(client, db):
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    for nova in ("", "482", "48271", "48a7", HOJE, "４８２７"):
        s, d = await trocar(client, nova)
        assert (s, d["code"], d["mensagem"]) == (422, "senha_4_digitos", "A senha tem 4 números.")
    for nova in ("1234", "0000", "9876"):
        s, d = await trocar(client, nova)
        assert (s, d["code"]) == (422, "senha_obvia")
        assert d["mensagem"] == "Senha fácil demais. Escolha outra."
    t = await trava_de(db, u)
    assert (t.erros_seguidos, t.erros_em) == (0, [])
    await db.refresh(u)
    assert verify_password(HOJE, u.password_hash), "recusada não troca"


async def test_a_aba_aberta_antes_ainda_manda_a_atual_e_funciona(client, db):
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    r = await client.post(ROTA, json={"senha_atual": "qualquer", "senha_nova": "4827"})
    assert r.status_code == 204
    await db.refresh(u)
    assert verify_password("4827", u.password_hash)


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
        # A recusada não destrava.
        assert (await trocar(client, "1234"))[0] == 422
        assert (await trava_de(db, u)).travado_em is not None
        assert await trocar(client, "4827") == (204, None)
        t = await trava_de(db, u)
        assert (t.travado_em, t.bloqueado_ate, t.erros_seguidos, t.erros_em) == (None, None, 0, [])
        assert await logar(fora, "fulano", "4827") == 200


async def test_duas_trocas_ao_mesmo_tempo(client, db):
    """Uma espera a outra; fica a senha de quem gravou por último, inteira."""
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    rs = await asyncio.gather(trocar(client, "4827"), trocar(client, "7392"))
    assert [s for s, _ in rs] == [204, 204]
    u = await db.get(User, u.id, populate_existing=True)
    assert sum(verify_password(nova, u.password_hash) for nova in ("4827", "7392")) == 1


async def test_quem_nao_tem_senha_nao_poe_uma_por_aqui(client, db):
    """Entrou pelo código: quem põe a primeira senha é um administrador."""
    u = await pessoa(db, "fulano")
    assert await logar(client, "fulano") == 200
    u.password_hash = None
    await db.commit()
    for _ in range(6):  # não bloqueia nem trava
        assert await trocar(client, "4827") == (
            422,
            {
                "code": "sem_senha",
                "mensagem": "Você ainda não tem senha. Peça uma a um administrador.",
            },
        )
    await db.refresh(u)
    assert u.password_hash is None
    assert (await trava_de(db, u)).erros_em == []


async def test_a_senha_nao_vai_para_o_log_nem_para_o_historico(client, db):
    await pessoa(db, "fulano", senha="segredo-9317")
    assert await logar(client, "fulano", "segredo-9317") == 200
    with structlog.testing.capture_logs() as logs:
        await trocar(client, "chute-5521")
        await trocar(client, "4827")
    texto = str(logs)
    assert "senha_trocada" in texto
    assert "5521" not in texto and "9317" not in texto and "4827" not in texto
    assert nomes.SEM_CORPO.search(ROTA)
    assert nomes.FRASES[("POST", ROTA)] == "trocou a própria senha"
