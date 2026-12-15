"""A Métricas por CONTA com "Datas específicas" (M-729, 10/12/2026).

O Eduardo: "Data com 7, 15, 30 dias e Datas específicas (De/Até)"; a linha "Todas as contas"
soma só as contas que o filtro deixa na tela (por isso `tempo_soma_min`, `no_prazo` e
`vencidas` vão junto de cada conta). Sem `de`/`ate`, a rota responde como sempre (`dias`).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserRole
from app.routers.atendimento_metricas_equipe import MAX_DIAS, periodo_das_datas
from app.services.atendimento import constantes, gravar, metricas_equipe
from tests.test_atendimento_ia import _conversa
from tests.test_atendimento_metricas_equipe import AGORA, _agente_no_auto, _cenario, _cliente

SP = ZoneInfo("America/Sao_Paulo")


def test_o_periodo_das_datas_vai_do_comeco_do_de_ao_fim_do_ate_em_sao_paulo():
    agora = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
    desde, fim, dias = periodo_das_datas(date(2026, 12, 1), date(2026, 12, 2), agora)
    # São Paulo é UTC-3: o dia 01 começa às 03:00 UTC e o dia 02 acaba às 03:00 UTC do dia 03.
    assert desde == datetime(2026, 12, 1, 3, 0, tzinfo=UTC)
    assert fim == datetime(2026, 12, 3, 3, 0, tzinfo=UTC)
    assert dias == 2


def test_o_periodo_que_chega_em_hoje_para_em_agora():
    agora = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
    _desde, fim, dias = periodo_das_datas(date(2026, 12, 10), date(2026, 12, 10), agora)
    assert (fim, dias) == (agora, 1)


def test_datas_invertidas_ou_longas_demais_sao_422():
    agora = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
    with pytest.raises(HTTPException) as e:
        periodo_das_datas(date(2026, 12, 5), date(2026, 12, 4), agora)
    assert (e.value.status_code, e.value.detail["code"]) == (422, "periodo_invertido")
    with pytest.raises(HTTPException) as e:
        periodo_das_datas(date(2026, 9, 1), date(2026, 12, 1), agora)
    assert (e.value.status_code, e.value.detail["code"]) == (422, "periodo_longo")
    # 90 dias cabem.
    de = date(2026, 12, 1) - timedelta(days=MAX_DIAS - 1)
    assert periodo_das_datas(de, date(2026, 12, 1), agora)[2] == MAX_DIAS


def test_cada_conta_leva_as_contas_por_tras_do_tempo_e_do_no_prazo():
    n = metricas_equipe.Numeros(tempos=[10.0, 50.0], no_prazo=1, vencidas=1)
    j = n.para_json()
    assert (j["tempo_soma_min"], j["no_prazo"], j["vencidas"]) == (60.0, 1, 1)
    # O que já existia continua igual.
    assert (j["tempo_medio_min"], j["pct_no_prazo"]) == (30.0, 33.3)


async def test_a_rota_com_de_e_ate_conta_so_o_periodo(db: AsyncSession, make_user, client, auth_as):
    _londres, loja_a, loja_b = await _cenario(db, make_user)
    # 15/12/2026: a rota conta só as contas em que o agente responde sozinho — as duas aqui.
    await _agente_no_auto(db, loja_a, loja_b)
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    hoje = AGORA.astimezone(SP).date()
    # O cenário é de 1–2 horas atrás: ontem e hoje pegam tudo.
    resp = await client.get(
        f"/api/atendimento/metricas/equipes?de={hoje - timedelta(days=1)}&ate={hoje}"
    )
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert (corpo["de"], corpo["ate"]) == (str(hoje - timedelta(days=1)), str(hoje))
    assert corpo["total"]["respostas"] == 4 and corpo["total"]["decisoes"] == 5
    for conta in corpo["lojas"]:
        assert {"tempo_soma_min", "no_prazo", "vencidas"} <= set(conta)
    # Dez dias atrás: nada.
    velho = hoje - timedelta(days=10)
    resp = await client.get(f"/api/atendimento/metricas/equipes?de={velho}&ate={velho}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["total"]["respostas"] == 0 and resp.json()["total"]["decisoes"] == 0


async def test_a_rota_sem_as_duas_datas_ou_com_datas_erradas_e_422(
    db: AsyncSession, make_user, client, auth_as
):
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    r = await client.get("/api/atendimento/metricas/equipes?de=2026-12-01")
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "periodo_incompleto")
    r = await client.get("/api/atendimento/metricas/equipes?de=2026-12-05&ate=2026-12-01")
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "periodo_invertido")
    # Sem datas, o de sempre: sem `de`/`ate` na resposta.
    r = await client.get("/api/atendimento/metricas/equipes?dias=30")
    assert r.status_code == 200, r.text
    assert "de" not in r.json() and "ate" not in r.json()


async def test_o_fim_do_periodo_corta_a_espera_que_comecou_depois(db: AsyncSession, make_user):
    from app.deps.team_scope import TeamScope
    from app.routers import atendimento as rota

    t0 = AGORA - timedelta(hours=6)
    conversa = await _conversa(db, make_user, externo_id="m729-1", comprador_nome="Maria Souza")
    # 1ª espera: o cliente às t0, a loja 10 min depois.
    await _cliente(db, conversa, "1", t0)
    await gravar.gravar_mensagem(
        db,
        conversa,
        externo_id=f"{conversa.externo_id}-l1",
        autor="loja",
        texto="Bom dia! Como posso ajudar?",
        enviada_em=t0 + timedelta(minutes=10),
        origem=constantes.ORIGEM_HUMANO,
    )
    # 2ª espera, 3 horas depois: o cliente de novo, a loja 40 min depois.
    await _cliente(db, conversa, "2", t0 + timedelta(hours=3))
    await gravar.gravar_mensagem(
        db,
        conversa,
        externo_id=f"{conversa.externo_id}-l2",
        autor="loja",
        texto="Seu pedido já saiu, segue o rastreio.",
        enviada_em=t0 + timedelta(hours=3, minutes=40),
        origem=constantes.ORIGEM_HUMANO,
    )
    await db.commit()
    escopo = TeamScope(unrestricted=True)
    desde = AGORA - timedelta(days=1)

    tudo = await rota._turnos_das_lojas(db, escopo, desde, AGORA)
    (sem_corte,) = [v for k, v in tudo.items() if k[0] == conversa.integration_id]
    assert sorted(sem_corte["tempos"]) == [10.0, 40.0]

    cortado = await rota._turnos_das_lojas(db, escopo, desde, AGORA, ate=t0 + timedelta(hours=1))
    (com_corte,) = [v for k, v in cortado.items() if k[0] == conversa.integration_id]
    assert com_corte["tempos"] == [10.0], "a espera que começou depois do Até fica fora"
