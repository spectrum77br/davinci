"""A liberação de 15/12/2026 de ponta a ponta: o rascunho do agente no banco → `ia._talvez_enviar`.

O que a liberação solta SAI de verdade (o assunto fora das listas do canal, a ação de pessoa que
fica para depois do envio, a ressalva do verificador) e a conversa continua marcada na Caixa
Humano; o que ela não solta continua preso; com a chave desligada tudo fica como antes.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services.atendimento import constantes, humano, ia
from tests import test_atendimento_agente_ligacao as _lig
from tests import test_atendimento_ia as _base_ia

pytestmark = pytest.mark.asyncio

ia_ligada = _base_ia.ia_ligada
envios = _base_ia.envios
agente_ligado = _lig.agente_ligado
_sem_a_regua_dos_dias = _lig._sem_a_regua_dos_dias


@pytest.fixture(autouse=True)
def _sem_limites():
    ia.esquecer_limites()
    yield
    ia.esquecer_limites()


@pytest.fixture
def solto(monkeypatch):
    monkeypatch.setattr(get_settings(), "atendimento_agente_solto", True)


async def _envia(db, make_user, agente_ligado, *, categoria="rastreio", **agente_fatos):
    conversa, gatilho = await _lig._cenario_envio(
        db, make_user, agente_ligado, auto_categorias=["rastreio"]
    )
    r = await _lig._rascunho(
        db, conversa, gatilho, categoria=categoria, agente_fatos=agente_fatos or None
    )
    await ia._talvez_enviar(db, conversa, r)
    await db.refresh(conversa)
    return conversa, r


async def test_o_assunto_fora_das_listas_sai_com_a_liberacao(
    db: AsyncSession, make_user, agente_ligado, envios, solto
):
    _, r = await _envia(db, make_user, agente_ligado, categoria="garantia", solto=True)
    assert _lig._decisao(r) == "enviado"
    assert [e["texto"] for e in envios] == [r.texto]


async def test_sem_a_marca_do_rascunho_o_assunto_continua_preso(
    db: AsyncSession, make_user, agente_ligado, envios, solto
):
    # O rascunho nascido antes da liberação (sem `fatos.agente.solto`) fica como estava.
    _, r = await _envia(db, make_user, agente_ligado, categoria="garantia")
    assert _lig._decisao(r) != "enviado" and envios == []


async def test_com_a_chave_desligada_a_marca_nao_solta(
    db: AsyncSession, make_user, agente_ligado, envios
):
    _, r = await _envia(db, make_user, agente_ligado, categoria="garantia", solto=True)
    assert _lig._decisao(r) != "enviado" and envios == []


async def test_a_acao_deixada_para_depois_sai_e_a_conversa_fica_marcada(
    db: AsyncSession, make_user, agente_ligado, envios, solto
):
    conversa, r = await _envia(
        db,
        make_user,
        agente_ligado,
        categoria="garantia",
        solto=True,
        acoes_pos_envio=[constantes.ACAO_DADO_INDISPONIVEL],
    )
    assert _lig._decisao(r) == "enviado" and len(envios) == 1
    marca = (conversa.dados or {}).get(humano.CHAVE_POS_ENVIO) or {}
    assert marca.get("solto") is True
    assert constantes.ACAO_DADO_INDISPONIVEL in (marca.get("acoes") or [])


async def test_a_ressalva_da_liberacao_sai(
    db: AsyncSession, make_user, agente_ligado, envios, solto
):
    from app.services.atendimento.agente import verificador

    texto = "Olá! Pode acompanhar pelo app, em Minhas compras."
    registro = {
        "rodou": True,
        "ok": True,
        "texto_sha": verificador.assinatura_do_texto(texto),
        "ressalvas": {"problemas": [verificador.SEM_LASTRO], "na_liberacao": True},
    }
    _, r = await _envia(db, make_user, agente_ligado, solto=True, verificador=registro)
    assert _lig._decisao(r) == "enviado" and len(envios) == 1


@pytest.mark.parametrize(
    "acao", [constantes.ACAO_JURIDICO_FRAUDE_OFENSA, constantes.ACAO_AG_CANCELAMENTO]
)
async def test_a_acao_perigosa_continua_presa(
    db: AsyncSession, make_user, agente_ligado, envios, solto, acao
):
    _, r = await _envia(db, make_user, agente_ligado, solto=True, acoes_pessoa=[acao])
    assert _lig._decisao(r) != "enviado" and envios == []


async def test_o_nao_do_verificador_continua_preso(
    db: AsyncSession, make_user, agente_ligado, envios, solto
):
    from app.services.atendimento.agente import verificador

    texto = "Olá! Pode acompanhar pelo app, em Minhas compras."
    registro = {"rodou": True, "ok": False, "texto_sha": verificador.assinatura_do_texto(texto)}
    _, r = await _envia(db, make_user, agente_ligado, solto=True, verificador=registro)
    assert _lig._decisao(r) == verificador.TRAVA_REPROVOU and envios == []
