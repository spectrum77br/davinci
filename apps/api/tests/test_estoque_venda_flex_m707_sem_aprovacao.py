"""M-707 item 6 (10/12/2026): o Flex SEM aprovação, em qualquer posição da chave "Estoque de
venda" — só com a chave das regras novas (ESTOQUE_VENDA_PRIORIDADE_FLEX) em "ligado", que este
arquivo liga. Com ela desligada (o padrão), vale tests/test_flex_aprovar_sozinho.py, como sempre.

  • piloto/ativo: o anúncio que a regra quer ligado liga sozinho, com ou sem
    a chave "Aprovar sozinho" (ela segue gravada, o motor não a consulta);
  • em observar nada é escrito e nada fica "esperando aprovação";
  • o anúncio que uma pessoa desligou (no painel da plataforma ou no
    "Desligar selecionados") volta pela regra — não há mais "desligado à mão";
  • a chave continua trocada na tela (Chaves do Flex) até a tela sair (M-709).

Nenhuma chamada externa: os clientes falsos de tests/test_flex_motor.
"""

# ruff: noqa: F811
from __future__ import annotations

from collections.abc import Callable

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import FlexAjuste, FlexLog, UserRole
from app.services import flex_config, flex_motor
from tests.test_flex_motor import (  # noqa: F401 — fixtures
    _estados,
    _trilha,
    mundo,
)


@pytest.fixture(autouse=True)
def _regras_novas_ligadas(monkeypatch):
    monkeypatch.setattr(get_settings(), "estoque_venda_prioridade_flex", "ligado")


@pytest.fixture(autouse=True)
def _flex_visivel(monkeypatch):
    monkeypatch.setattr(flex_config, "pode_ver", lambda user: True)


async def _estoque_sp(db: AsyncSession, n: int) -> None:
    await db.execute(text("UPDATE products SET stock = :n WHERE sku = 'dg053.sp'"), {"n": n})
    await db.commit()


def _ligar_sozinho(mundo, monkeypatch, modo: str = "piloto") -> None:
    monkeypatch.setattr(mundo["cfg"], "flex_modo", modo)
    monkeypatch.setattr(mundo["cfg"], "flex_aprovar_sozinho", True, raising=False)


async def _aprovacoes(db: AsyncSession) -> list:
    db.expire_all()
    return (await db.execute(select(FlexLog).where(FlexLog.acao == "aprovar"))).scalars().all()


@pytest.mark.asyncio
async def test_sem_a_chave_liga_sem_aprovacao(db, mundo, monkeypatch):
    """M-707 item 6: a chave "Aprovar sozinho" desligada não faz mais esperar."""
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "piloto")
    assert flex_config.aprovar_sozinho() is False
    ml = mundo["ml"]
    await flex_motor.rodar_motor()
    assert ("ligar", "MLB1") in ml.escritas and ("ligar", "MLB2") in ml.escritas
    est = await _estados(db)
    assert (est["MLB1"].observado, est["MLB1"].aguardando_aprovacao) == ("ligado", False)
    assert est["MLB1"].aprovado_em is None
    assert await _aprovacoes(db) == []


@pytest.mark.asyncio
async def test_liga_sem_aprovar_com_a_conta_relida(db, mundo, monkeypatch):
    """1ª rodada: a conta é lida agora (sem cache) e liga na mesma rodada, sem
    passo de aprovação na trilha."""
    _ligar_sozinho(mundo, monkeypatch)
    ml = mundo["ml"]
    resumo = await flex_motor.rodar_motor()
    assert ("ligar", "MLB1") in ml.escritas and ("ligar", "MLB2") in ml.escritas
    assert "aprovado_sozinho" not in resumo
    est = await _estados(db)
    for ext in ("MLB1", "MLB2"):
        assert est[ext].observado == "ligado"
        assert (est[ext].aguardando_aprovacao, est[ext].aprovado_em) == (False, None)
    trilha = await _trilha(db, "MLB1")
    assert ("ligar", "ok") in trilha
    assert not [t for t in trilha if t[0] in ("aprovar", "pedir_aprovacao")]
    assert await _aprovacoes(db) == []


@pytest.mark.asyncio
async def test_em_observar_nao_escreve_e_nada_espera(db, mundo, monkeypatch):
    _ligar_sozinho(mundo, monkeypatch, modo="observar")
    ml = mundo["ml"]
    await flex_motor.rodar_motor()
    assert ml.escritas == []
    est = await _estados(db)
    assert (est["MLB1"].aguardando_aprovacao, est["MLB1"].aprovado_em) == (False, None)
    assert not any(e.aguardando_aprovacao for e in est.values())


@pytest.mark.asyncio
async def test_desligado_no_painel_volta_pela_regra(db, mundo, monkeypatch):
    """Ligou; alguém desliga no painel do ML. Sem a marca "desligado à mão":
    a regra (tem peça) religa — na rodada que relê a conta."""
    _ligar_sozinho(mundo, monkeypatch)
    ml = mundo["ml"]
    await flex_motor.rodar_motor()
    assert ml.estado["MLB1"] is True

    ml.estado["MLB1"] = False
    for _ in range(2):
        await flex_motor.rodar_motor()
    assert ml.estado["MLB1"] is True
    est = (await _estados(db))["MLB1"]
    assert (est.observado, est.aguardando_aprovacao) == ("ligado", False)
    assert (est.desligado_mao_em, est.desligado_mao_por) == (None, None)
    assert await _aprovacoes(db) == []


@pytest.mark.asyncio
async def test_desligar_selecionado_volta_pela_regra(db, mundo, monkeypatch):
    _ligar_sozinho(mundo, monkeypatch)
    ml = mundo["ml"]
    await flex_motor.rodar_motor()
    res = await flex_motor.desligar(mundo["conta_id"], "MLB1", por=mundo["dono_id"])
    assert res["resultado"] == "ok"
    est = (await _estados(db))["MLB1"]
    assert est.observado == "desligado"
    assert (est.desligado_mao_em, est.desligado_mao_por) == (None, None)

    # A rodada seguinte quer ligar de novo (tem peça); a conta está no cache de
    # 1 h, então liga na outra, que relê a conta.
    ml.chamadas.clear()
    resumo = await flex_motor.rodar_motor()
    assert resumo["ligar_esperando_releitura"] == 1
    await flex_motor.rodar_motor()
    assert ("ligar", "MLB1") in ml.chamadas
    est = await _estados(db)
    assert (est["MLB1"].observado, est["MLB1"].aguardando_aprovacao) == ("ligado", False)
    assert est["MLB2"].observado == "ligado"  # o outro segue ligado


@pytest.mark.asyncio
async def test_sistema_desliga_por_falta_de_peca_e_religa_quando_volta(db, mundo, monkeypatch):
    """Quem desligou foi o SISTEMA (a peça acabou): quando a peça volta, liga
    sozinho de novo — na rodada que relê a conta (cache de 1 h)."""
    _ligar_sozinho(mundo, monkeypatch)
    ml = mundo["ml"]
    await flex_motor.rodar_motor()
    assert ml.estado["MLB1"] is True

    await _estoque_sp(db, 0)
    await flex_motor.rodar_motor()
    assert ml.estado["MLB1"] is False
    est = (await _estados(db))["MLB1"]
    assert est.desligado_mao_em is None

    await _estoque_sp(db, 5)
    ml.chamadas.clear()
    resumo = await flex_motor.rodar_motor()
    # A conta não foi relida agora (cache de 1 h): LIGAR espera a próxima —
    # que relê a conta por ter anúncio que a regra quer ligar.
    assert "aprovado_sozinho" not in resumo
    assert resumo["ligar_esperando_releitura"] == 2
    assert ("ligar", "MLB1") not in ml.chamadas
    await flex_motor.rodar_motor()
    assert ("ligar", "MLB1") in ml.chamadas
    assert ml.estado["MLB1"] is True


@pytest.mark.asyncio
async def test_tela_liga_aprovar_sozinho(
    client: AsyncClient, db: AsyncSession, make_user, auth_as: Callable
):
    auth_as(await make_user(role=UserRole.ADMIN))
    c = (await client.get("/api/flex/config")).json()
    assert (c["aprovar_sozinho"], c["ajustes"]["aprovar_sozinho_origem"]) == (False, "servidor")
    base = {"modo": "piloto", "shopee_escrita": False, "pedido_no_sp": False}
    r = await client.put(
        "/api/flex/ajustes",
        json={**base, "aprovar_sozinho": True, "aprovar_sozinho_antes": False},
    )
    assert r.status_code == 200, r.text
    assert r.json()["aprovar_sozinho_origem"] == "tela"
    assert (await client.get("/api/flex/config")).json()["aprovar_sozinho"] is True
    linha = await db.get(FlexAjuste, 1)
    await db.refresh(linha)
    assert linha.aprovar_sozinho is True

    # A tela antiga (sem o campo) não mexe na chave.
    r = await client.put("/api/flex/ajustes", json={**base, "modo": "ativo"})
    assert r.status_code == 200, r.text
    await db.refresh(linha)
    assert (linha.modo, linha.aprovar_sozinho) == ("ativo", True)
    # Quem abriu com "NÃO" na tela não sobrescreve: 409.
    r = await client.put(
        "/api/flex/ajustes",
        json={**base, "modo": "ativo", "aprovar_sozinho": False, "aprovar_sozinho_antes": False},
    )
    assert r.status_code == 409
