"""Flex: anúncios em que o robô não mexe (0595, pedido do dono em 09/12/2026).

A airfryer uaf002m1 não tem lote de venda e o robô desligava a Entrega Direta
que a equipe ligava à mão na ATV e na mini. Na lista `flex_robo_nao_mexe`:
  • ligado sem peça/sem lote: o robô NÃO desliga (rodada);
  • desligado à mão: o robô NÃO religa nem pede aprovação;
  • venda Flex sem peça: NÃO desliga (fica a trilha "ignorado");
  • tirou da lista: volta a seguir a regra.
MLB9 do cenário = b009, produto SEM lote (o caso da airfryer).
"""

# ruff: noqa: F811
from __future__ import annotations

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FlexLog, FlexRoboNaoMexe
from app.services import flex_motor
from tests.test_flex_motor import (  # noqa: F401 — fixtures
    _estados,
    mundo,
)


async def _nao_mexe(db: AsyncSession, conta, ext: str) -> None:
    db.add(FlexRoboNaoMexe(integration_id=conta, external_id=ext, motivo="dono 09/12: teste"))
    await db.commit()


def _ativo(mundo, monkeypatch) -> None:
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "piloto")
    monkeypatch.setattr(mundo["cfg"], "flex_aprovar_sozinho", True, raising=False)


def test_decidir_segue_o_que_a_plataforma_mostra():
    from uuid import uuid4

    from app.services.flex_motor import Anuncio, ConfigFlex, Variacao

    cfg = ConfigFlex()
    v = Variacao(sku="uaf002m1.110", estoque_publicado=5)
    base = Anuncio(uuid4(), "1", "shopee", variacoes=(v,), observado="ligado")
    d = flex_motor.decidir(base, {}, cfg)
    assert d.desejado == "inelegivel"
    for obs in ("ligado", "desligado"):
        a = Anuncio(
            uuid4(), "1", "shopee", variacoes=(v,), observado=obs, nao_mexe="dono: airfryer"
        )
        d = flex_motor.decidir(a, {}, cfg)
        assert d.desejado == obs
        assert d.motivo.startswith(flex_motor.MOTIVO_ROBO_NAO_MEXE)
        assert "sem lote de venda" in d.motivo


@pytest.mark.asyncio
async def test_nao_desliga_o_ligado_sem_lote_e_volta_quando_sai_da_lista(db, mundo, monkeypatch):
    _ativo(mundo, monkeypatch)
    ml = mundo["ml"]
    await _nao_mexe(db, mundo["conta_id"], "MLB9")
    resumo = await flex_motor.rodar_motor()
    assert ("desligar", "MLB9") not in ml.escritas
    assert ("desligar", "MLB77") in ml.escritas  # o resto segue a regra
    assert ml.estado["MLB9"] is True
    assert resumo.get("robo_nao_mexe", 0) >= 1
    est = (await _estados(db))["MLB9"]
    assert (est.desejado, est.observado, est.aguardando_aprovacao) == ("ligado", "ligado", False)
    assert est.motivo.startswith(flex_motor.MOTIVO_ROBO_NAO_MEXE)

    # Outra rodada: continua ligado.
    await flex_motor.rodar_motor()
    assert ml.estado["MLB9"] is True

    # Saiu da lista: a regra volta a valer e desliga.
    await db.execute(delete(FlexRoboNaoMexe))
    await db.commit()
    await flex_motor.rodar_motor()
    assert ml.estado["MLB9"] is False


@pytest.mark.asyncio
async def test_desligado_a_mao_nao_religa_nem_pede_aprovacao(db, mundo, monkeypatch):
    """MLB1 tem peça (dg053.sp com 5): sem a lista o robô aprovaria e ligaria."""
    _ativo(mundo, monkeypatch)
    ml = mundo["ml"]
    await _nao_mexe(db, mundo["conta_id"], "MLB1")
    await flex_motor.rodar_motor()
    await flex_motor.rodar_motor()
    assert ("ligar", "MLB1") not in ml.chamadas
    assert ("ligar", "MLB2") in ml.chamadas  # o vizinho com a mesma peça liga
    est = (await _estados(db))["MLB1"]
    assert (est.desejado, est.observado) == ("desligado", "desligado")
    assert (est.aguardando_aprovacao, est.aprovado_em, est.desligado_mao_em) == (False, None, None)


@pytest.mark.asyncio
async def test_venda_sem_peca_nao_desliga(db, mundo, monkeypatch):
    ml = mundo["ml"]
    await flex_motor.rodar_motor()  # observar: assinatura e origem lidas
    _ativo(mundo, monkeypatch)
    await _nao_mexe(db, mundo["conta_id"], "MLB9")
    ml.chamadas.clear()
    res = await flex_motor.desligar_pela_venda(
        bling_id=123,
        numero="999",
        integration_id=mundo["conta_id"],
        plataforma="ml",
        codigos=["b009"],
        anuncios=["MLB9"],
    )
    assert ("desligar", "MLB9") not in ml.escritas
    assert ml.estado["MLB9"] is True
    assert ("MLB9", "ignorado") in res["anuncios"]
    log = (
        await db.execute(
            select(FlexLog).where(FlexLog.bling_id == 123, FlexLog.external_id == "MLB9")
        )
    ).scalar_one()
    assert (log.acao, log.resultado) == ("desligar", "ignorado")
    assert flex_motor.MOTIVO_ROBO_NAO_MEXE in log.motivo
