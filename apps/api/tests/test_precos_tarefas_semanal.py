"""Tabela de Preços › Tarefas: 1x por semana no dia escolhido, às 09:00, e 12x/24x novos
recusados (M-345, 03/12/2026).

Datas de Brasília em 2026: 30/11 segunda, 01/12 terça, 03/12 quinta, 05/12 sábado, 06/12
domingo, 07/12 segunda. O cenário das rotas é o da M-218 (`tests/test_precos_tarefas.cenario`).
O disparo no banco usa tarefas "Direto na plataforma" (só grava o último disparo, sem mensagem).
"""

# ruff: noqa: F811 — o fixture `cenario` vem importado e entra como parâmetro dos testes
from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as _db
from app.models import PricingTarefa
from app.models.pricing_tarefa import VEZES_GRAVAVEIS, VEZES_POR_DIA
from app.services import precos_tarefas as svc
from app.services import precos_tarefas_disparo as disparo
from app.services.precos_tarefas import SP_TZ
from tests.test_precos_tarefas import (  # noqa: F401 — o fixture do cenário
    TAREFA,
    _corpo,
    _criar,
    _quantas,
    cenario,
)


def sp(dia: int, hora: int, minuto: int = 0, mes: int = 12) -> datetime:
    return datetime(2026, mes, dia, hora, minuto, tzinfo=SP_TZ)


def _t(vezes=1, *, dia=None, fim_de_semana=False, criado_em=None, ultimo=None) -> SimpleNamespace:
    return SimpleNamespace(
        vezes_por_dia=vezes,
        dia_da_semana=dia,
        fim_de_semana=fim_de_semana,
        criado_em=criado_em or sp(1, 0, mes=11),
        ultimo_disparo_em=ultimo,
    )


alvo = disparo.horario_a_disparar


# ------------------------------------------------------------------ as listas (item 4)


def test_duas_listas_a_de_gravar_sem_12_e_24():
    assert VEZES_GRAVAVEIS == (1, 2, 3, 4, 6, 8)
    assert VEZES_POR_DIA == (1, 2, 3, 4, 6, 8, 12, 24)


# ------------------------------------------------------------------ o horário da semanal (item 5)


def test_os_7_dias_as_9_horas_de_brasilia():
    # Semana de 07/12 (segunda) a 13/12 (domingo): cada dia no seu, às 09:00.
    for d in range(7):
        semana_passada = sp(30, 9, mes=11) + timedelta(days=d)
        assert alvo(_t(dia=d, ultimo=semana_passada), sp(7 + d, 9)) == sp(7 + d, 9), d
        assert alvo(_t(dia=d, ultimo=semana_passada), sp(7 + d, 8, 59)) is None, d
        # Nos outros dias da semana, nada.
        for outro in range(7):
            if outro != d:
                assert alvo(_t(dia=d, ultimo=sp(7 + d, 9)), sp(7 + outro, 12)) is None, (d, outro)


def test_segunda_0859_nada_e_0900_sai():
    t = _t(dia=0, ultimo=sp(30, 9, mes=11))
    assert alvo(t, sp(7, 8, 59)) is None
    assert alvo(t, sp(7, 9)) == sp(7, 9)
    assert alvo(t, sp(7, 9, 4)) == sp(7, 9)


def test_domingo_22h_e_segunda_em_utc_mas_nao_sai():
    t = _t(dia=0, ultimo=sp(30, 9, mes=11))
    assert alvo(t, sp(6, 22)) is None
    # 06/12 22:00 de Brasília = 07/12 01:00 UTC: vale a data de Brasília.
    assert alvo(t, datetime(2026, 12, 7, 1, 0, tzinfo=UTC)) is None
    assert alvo(t, datetime(2026, 12, 7, 12, 0, tzinfo=UTC)) == sp(7, 9)


def test_sabado_e_domingo_saem_sem_fim_de_semana():
    assert alvo(_t(dia=5, fim_de_semana=False), sp(5, 9, 1)) == sp(5, 9)
    assert alvo(_t(dia=6, fim_de_semana=False), sp(6, 9, 1)) == sp(6, 9)
    assert alvo(_t(dia=5, fim_de_semana=True), sp(5, 9, 1)) == sp(5, 9)


def test_nao_repete_na_mesma_semana():
    t = _t(dia=0, ultimo=sp(7, 9))
    assert alvo(t, sp(7, 9, 5)) is None
    assert alvo(t, sp(13, 23, 59)) is None
    assert alvo(t, sp(14, 9)) == sp(14, 9)


def test_servidor_fora_de_domingo_a_terca_sai_uma_vez_na_volta():
    t = _t(dia=0, ultimo=sp(30, 9, mes=11))
    assert alvo(t, sp(8, 10)) == sp(7, 9)
    t.ultimo_disparo_em = sp(7, 9)
    assert alvo(t, sp(8, 10, 5)) is None
    # Fora mais de uma semana: só a mais recente.
    t = _t(dia=0, ultimo=sp(23, 9, mes=11))
    assert alvo(t, sp(8, 10)) == sp(7, 9)


def test_criada_depois_do_horario_comeca_na_proxima_semana():
    # Criada hoje (quinta, 03/12) às 14:00 para quinta: a primeira é 10/12.
    t = _t(dia=3, criado_em=sp(3, 14))
    assert alvo(t, sp(3, 14, 5)) is None
    assert alvo(t, sp(9, 23)) is None
    assert alvo(t, sp(10, 9)) == sp(10, 9)
    # Criada antes das 09:00 do dia: sai no mesmo dia.
    assert alvo(_t(dia=3, criado_em=sp(3, 8)), sp(3, 9)) == sp(3, 9)


def test_12x_e_24x_gravadas_seguem_disparando():
    # 12x: 09, 11, 13 … 07
    assert alvo(_t(12), sp(1, 11, 5)) == sp(1, 11)
    assert alvo(_t(12), sp(2, 0, 30)) == sp(1, 23)
    assert alvo(_t(24), sp(1, 14, 59)) == sp(1, 14)


def test_ultimo_horario_semanal_fora_de_0_a_6_levanta():
    with pytest.raises(ValueError):
        disparo.ultimo_horario_semanal(7, sp(7, 9))


# ------------------------------------------------------------------ trocar a frequência (item 7)


def _tarefa_em_memoria(vezes=1, *, dia=None, fim_de_semana=False, ultimo=None) -> PricingTarefa:
    return PricingTarefa(
        segment_id=uuid.uuid4(),
        plataformas=["amazon"],
        conta_ids=[],
        tarefa=TAREFA,
        vezes_por_dia=vezes,
        dia_da_semana=dia,
        fim_de_semana=fim_de_semana,
        cobranca_tipo="plataforma",
        criado_em=sp(1, 0, mes=11),
        ultimo_disparo_em=ultimo,
    )


async def _troca(db: AsyncSession, t: PricingTarefa, agora: datetime, **dados: Any) -> None:
    await svc.aplicar(db, t, dados, nova=False, agora=agora)


@pytest.mark.asyncio
async def test_1x_para_3x_as_20h_nao_manda_o_das_17h(db: AsyncSession):
    t = _tarefa_em_memoria(1, ultimo=sp(3, 9))
    await _troca(db, t, sp(3, 20), vezes_por_dia=3)
    assert t.ultimo_disparo_em == sp(3, 17)
    assert alvo(t, sp(3, 20, 5)) is None
    assert alvo(t, sp(4, 1, 1)) == sp(4, 1)


@pytest.mark.asyncio
async def test_diaria_para_semanal_e_de_volta(db: AsyncSession):
    # O EXEMPLO: afiliados (1x, sem fim de semana) trocada hoje (quinta 03/12, 14:00) para
    # segunda: nada agora; sai 07/12 e 14/12, às 09:00.
    t = _tarefa_em_memoria(1, ultimo=sp(3, 9))
    await _troca(db, t, sp(3, 14), dia_da_semana=0)
    assert t.ultimo_disparo_em == sp(3, 9)  # nunca recua para a segunda passada
    assert alvo(t, sp(3, 14, 5)) is None
    assert alvo(t, sp(6, 23)) is None
    assert alvo(t, sp(7, 9)) == sp(7, 9)
    t.ultimo_disparo_em = sp(7, 9)
    assert alvo(t, sp(14, 9, 1)) == sp(14, 9)

    # De volta a diária na quarta 09/12 às 10:00 (o último foi segunda): o 09:00 de hoje
    # não volta; o próximo é quinta 10/12.
    t.ultimo_disparo_em = sp(7, 9)
    await _troca(db, t, sp(9, 10), dia_da_semana=None)
    assert (t.vezes_por_dia, t.dia_da_semana) == (1, None)
    assert t.ultimo_disparo_em == sp(9, 9)
    assert alvo(t, sp(9, 10, 5)) is None
    assert alvo(t, sp(10, 9)) == sp(10, 9)


@pytest.mark.asyncio
async def test_trocada_hoje_14h_para_quinta_a_primeira_e_10_12(db: AsyncSession):
    t = _tarefa_em_memoria(1, ultimo=sp(3, 9))
    await _troca(db, t, sp(3, 14), dia_da_semana=3)
    assert alvo(t, sp(3, 14, 5)) is None
    assert alvo(t, sp(10, 9)) == sp(10, 9)
    # Mesmo sem o 09:00 de hoje ter saído (tarefa parada até agora): nada para trás.
    t = _tarefa_em_memoria(1, ultimo=sp(1, 9))
    await _troca(db, t, sp(3, 14), dia_da_semana=3)
    assert t.ultimo_disparo_em == sp(3, 9)
    assert alvo(t, sp(3, 14, 5)) is None


@pytest.mark.asyncio
async def test_no_domingo_para_sabado_so_no_proximo_sabado(db: AsyncSession):
    # Diária sem fim de semana: o último foi sexta 04/12. Domingo 06/12 trocada para sábado.
    t = _tarefa_em_memoria(1, ultimo=sp(4, 9))
    await _troca(db, t, sp(6, 10), dia_da_semana=5)
    assert t.ultimo_disparo_em == sp(5, 9)  # sem olhar o fim de semana
    assert alvo(t, sp(6, 10, 5)) is None
    assert alvo(t, sp(12, 9)) == sp(12, 9)


@pytest.mark.asyncio
async def test_segunda_para_terca_sai_amanha(db: AsyncSession):
    t = _tarefa_em_memoria(1, dia=0, ultimo=sp(7, 9))
    await _troca(db, t, sp(7, 10), dia_da_semana=1)
    assert t.ultimo_disparo_em == sp(7, 9)
    assert alvo(t, sp(7, 10, 5)) is None
    assert alvo(t, sp(8, 9)) == sp(8, 9)


@pytest.mark.asyncio
async def test_sem_ultimo_disparo_nada_para_tras_e_o_proximo_sai_uma_vez(db: AsyncSession):
    t = _tarefa_em_memoria(1)
    await _troca(db, t, sp(3, 20), vezes_por_dia=2)
    assert t.ultimo_disparo_em == sp(3, 9)
    assert alvo(t, sp(3, 20, 5)) is None
    assert alvo(t, sp(3, 21)) == sp(3, 21)
    t.ultimo_disparo_em = sp(3, 21)
    assert alvo(t, sp(3, 21, 5)) is None


@pytest.mark.asyncio
async def test_troca_nunca_recua_o_ultimo_disparo(db: AsyncSession):
    # 2x, o das 21:00 já saiu; às 22:00 vira semanal de quinta (o vencido é 09:00): fica 21:00.
    t = _tarefa_em_memoria(2, ultimo=sp(3, 21))
    await _troca(db, t, sp(3, 22), vezes_por_dia=1, dia_da_semana=3)
    assert t.ultimo_disparo_em == sp(3, 21)


@pytest.mark.asyncio
async def test_regravar_a_mesma_ou_so_o_fim_de_semana_nao_mexe(db: AsyncSession):
    t = _tarefa_em_memoria(1, dia=0)
    await _troca(db, t, sp(3, 14), vezes_por_dia=1, dia_da_semana=0)
    assert t.ultimo_disparo_em is None
    t = _tarefa_em_memoria(1)
    await _troca(db, t, sp(5, 14), fim_de_semana=True)
    assert t.ultimo_disparo_em is None
    # Como hoje: ligado o fim de semana no sábado, o 09:00 de sábado sai.
    assert alvo(t, sp(5, 14, 5)) == sp(5, 9)
    t = _tarefa_em_memoria(1, ultimo=sp(3, 9))
    await _troca(db, t, sp(3, 14), tarefa="outro texto", dia_da_semana=None)
    assert t.ultimo_disparo_em == sp(3, 9)


# ------------------------------------------------------------------ o disparo no banco


async def _no_banco(
    db: AsyncSession, c: dict, *, vezes=1, dia=None, criado_em=None, ultimo=None
) -> PricingTarefa:
    t = PricingTarefa(
        segment_id=c["celular"].id,
        plataformas=["amazon"],
        conta_ids=[c["contas"]["kia"].id],
        tarefa=TAREFA,
        vezes_por_dia=vezes,
        dia_da_semana=dia,
        fim_de_semana=False,
        cobranca_tipo="plataforma",
        criado_em=criado_em or sp(30, 8, mes=11),
        ultimo_disparo_em=ultimo,
    )
    db.add(t)
    await db.commit()
    return t


async def _ultimo(db: AsyncSession, t: PricingTarefa) -> datetime | None:
    await db.commit()
    return (await db.get(PricingTarefa, t.id, populate_existing=True)).ultimo_disparo_em


@pytest.mark.asyncio
async def test_disparo_semanal_so_na_segunda(db: AsyncSession, cenario):
    t = await _no_banco(db, cenario, dia=0)
    assert (await disparo.disparar(sp(30, 9, 2, mes=11)))["disparadas"] == 1
    assert await _ultimo(db, t) == sp(30, 9, mes=11)
    for dia in range(1, 7):  # terça a domingo
        assert (await disparo.disparar(sp(dia, 9, 2)))["disparadas"] == 0, dia
    assert (await disparo.disparar(sp(7, 8, 59)))["disparadas"] == 0
    assert (await disparo.disparar(sp(7, 9, 1)))["disparadas"] == 1
    assert (await disparo.disparar(sp(7, 9, 6)))["disparadas"] == 0
    assert await _ultimo(db, t) == sp(7, 9)


@pytest.mark.asyncio
async def test_dois_workers_ao_mesmo_tempo_mandam_uma_vez(db: AsyncSession, cenario):
    t = await _no_banco(db, cenario, dia=0)
    outs = await asyncio.gather(disparo.disparar(sp(7, 9, 1)), disparo.disparar(sp(7, 9, 1)))
    assert sum(o["disparadas"] for o in outs) == 1
    assert await _ultimo(db, t) == sp(7, 9)


@pytest.mark.asyncio
async def test_12x_gravada_segue_disparando_no_banco(db: AsyncSession, cenario):
    t = await _no_banco(db, cenario, vezes=12)
    assert (await disparo.disparar(sp(1, 11, 2)))["disparadas"] == 1
    assert await _ultimo(db, t) == sp(1, 11)


# ------------------------------------------------------------------ as rotas (itens 2 e 3)


@pytest.mark.asyncio
async def test_cria_semanal_e_a_lista_sempre_devolve_o_dia(client: AsyncClient, auth_as, cenario):
    c = cenario
    auth_as(c["admin"])
    assert (await _criar(client, c, dia_da_semana=0))["dia_da_semana"] == 0
    assert (await _criar(client, c, dia_da_semana=6, tarefa="b"))["dia_da_semana"] == 6
    assert (await _criar(client, c, dia_da_semana=None, tarefa="c"))["dia_da_semana"] is None
    corpo = _corpo(c, tarefa="d")
    assert "dia_da_semana" not in corpo
    r = await client.post("/api/pricing/tarefas", json=corpo)
    assert r.status_code == 201 and r.json()["dia_da_semana"] is None
    r = await client.get("/api/pricing/tarefas", params={"segment_id": str(c["celular"].id)})
    lista = r.json()
    assert len(lista) == 4 and all("dia_da_semana" in t for t in lista)
    assert sorted((t["tarefa"], t["dia_da_semana"]) for t in lista) == [
        (TAREFA, 0),
        ("b", 6),
        ("c", None),
        ("d", None),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mudanca", "frase"),
    [
        ({"dia_da_semana": 7}, svc.FRASE_DIA),
        ({"dia_da_semana": -1}, svc.FRASE_DIA),
        ({"dia_da_semana": True}, svc.FRASE_DIA),
        ({"dia_da_semana": False}, svc.FRASE_DIA),
        ({"dia_da_semana": "3"}, svc.FRASE_DIA),
        ({"dia_da_semana": 3.0}, svc.FRASE_DIA),
        ({"dia_da_semana": [3]}, svc.FRASE_DIA),
        ({"dia_da_semana": 2, "vezes_por_dia": 2}, svc.FRASE_SEMANAL_1X),
        ({"vezes_por_dia": 12}, svc.FRASE_VEZES),
        ({"vezes_por_dia": 24}, svc.FRASE_VEZES),
    ],
)
async def test_recusas_ao_criar_nao_gravam_nada(
    client: AsyncClient, auth_as, cenario, db: AsyncSession, mudanca, frase
):
    auth_as(cenario["admin"])
    r = await client.post("/api/pricing/tarefas", json=_corpo(cenario, **mudanca))
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == frase
    assert await _quantas(db) == 0


async def _guardada(db: AsyncSession, tarefa_id: str) -> PricingTarefa:
    await db.commit()
    return await db.get(PricingTarefa, uuid.UUID(tarefa_id), populate_existing=True)


@pytest.mark.asyncio
async def test_editar_dia_e_vezes_sobre_a_tarefa_como_ficaria(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    c = cenario
    auth_as(c["admin"])
    duas = await _criar(client, c, vezes_por_dia=2)
    url = f"/api/pricing/tarefas/{duas['id']}"
    # Só o dia numa 2x: 422, nada muda.
    r = await client.patch(url, json={"dia_da_semana": 3})
    assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_SEMANAL_1X)
    g = await _guardada(db, duas["id"])
    assert (g.vezes_por_dia, g.dia_da_semana) == (2, None)
    # Vezes 1 e o dia juntos: vira semanal.
    r = await client.patch(url, json={"vezes_por_dia": 1, "dia_da_semana": 3})
    assert r.status_code == 200, r.text
    assert (r.json()["vezes_por_dia"], r.json()["dia_da_semana"]) == (1, 3)
    # Só as vezes 2 na semanal: 422.
    r = await client.patch(url, json={"vezes_por_dia": 2})
    assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_SEMANAL_1X)
    # Outro campo não mexe no dia (ausente = não mexe).
    r = await client.patch(url, json={"tarefa": "outro texto", "fim_de_semana": True})
    assert (r.json()["dia_da_semana"], r.json()["fim_de_semana"]) == (3, True)
    # {vezes: 2, dia: null}: volta a diária 2x.
    r = await client.patch(url, json={"vezes_por_dia": 2, "dia_da_semana": None})
    assert r.status_code == 200, r.text
    assert (r.json()["vezes_por_dia"], r.json()["dia_da_semana"]) == (2, None)
    # Dia inválido na edição: 422 com a frase, nada muda.
    for ruim in (7, -1, True, "3", 3.0):
        r = await client.patch(url, json={"vezes_por_dia": 1, "dia_da_semana": ruim})
        assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_DIA), ruim
    g = await _guardada(db, duas["id"])
    assert (g.vezes_por_dia, g.dia_da_semana, g.tarefa) == (2, None, "outro texto")


@pytest.mark.asyncio
async def test_12x_e_24x_antigas_so_regravando_o_mesmo_valor(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(client, c, vezes_por_dia=2)
    url = f"/api/pricing/tarefas/{criada['id']}"
    # 12 novo (de 2 para 12): 422.
    r = await client.patch(url, json={"vezes_por_dia": 12})
    assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_VEZES)
    # A 12x gravada antes da M-345 (direto no banco, como as de hoje).
    await db.execute(
        text("UPDATE pricing_tarefas SET vezes_por_dia = 12 WHERE id = :id"),
        {"id": uuid.UUID(criada["id"])},
    )
    await db.commit()
    r = await client.patch(url, json={"tarefa": "texto novo", "conta_ids": []})
    assert r.status_code == 200, r.text
    assert r.json()["vezes_por_dia"] == 12
    r = await client.patch(url, json={"vezes_por_dia": 12})
    assert r.status_code == 200, r.text
    # 12 para 24: 422.
    r = await client.patch(url, json={"vezes_por_dia": 24})
    assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_VEZES)
    # 12 com dia: 422 (semanal só 1x).
    r = await client.patch(url, json={"vezes_por_dia": 12, "dia_da_semana": 0})
    assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_SEMANAL_1X)
    g = await _guardada(db, criada["id"])
    assert (g.vezes_por_dia, g.dia_da_semana) == (12, None)
    # Sai do 12 para um da lista nova: passa.
    r = await client.patch(url, json={"vezes_por_dia": 8})
    assert r.status_code == 200 and r.json()["vezes_por_dia"] == 8


@pytest.mark.asyncio
async def test_trocar_a_frequencia_pela_rota_grava_o_ultimo_vencido(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(client, c)
    url = f"/api/pricing/tarefas/{criada['id']}"
    # Regravar a mesma frequência: não mexe.
    r = await client.patch(url, json={"vezes_por_dia": 1, "dia_da_semana": None})
    assert r.json()["ultimo_disparo_em"] is None
    # Só o fim de semana: como hoje (não mexe).
    r = await client.patch(url, json={"fim_de_semana": True})
    assert r.json()["ultimo_disparo_em"] is None
    antes = datetime.now(UTC)
    r = await client.patch(url, json={"dia_da_semana": 4})
    assert r.status_code == 200, r.text
    ultimo = datetime.fromisoformat(r.json()["ultimo_disparo_em"])
    depois = datetime.now(UTC)
    assert ultimo in {
        disparo.ultimo_horario_semanal(4, antes),
        disparo.ultimo_horario_semanal(4, depois),
    }
    assert ultimo.astimezone(SP_TZ).weekday() == 4
    assert ultimo.astimezone(SP_TZ).hour == 9
    assert disparo.horario_a_disparar(await _guardada(db, criada["id"]), datetime.now(UTC)) is None


@pytest.mark.asyncio
async def test_edicao_trava_a_linha_e_le_o_horario_que_o_disparo_gravou(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    """O disparo reservou a linha (FOR UPDATE) e ainda não gravou: a edição espera e compara
    com o horário que ele gravou — sem a trava, ela leria o vazio e gravaria por cima um
    horário mais antigo."""
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(client, c)
    tarefa_id = uuid.UUID(criada["id"])
    futuro = datetime.now(UTC) + timedelta(days=2)
    async with _db.SessionLocal() as worker:
        await worker.execute(
            text("SELECT id FROM pricing_tarefas WHERE id = :id FOR UPDATE"), {"id": tarefa_id}
        )
        edicao = asyncio.create_task(
            client.patch(f"/api/pricing/tarefas/{criada['id']}", json={"vezes_por_dia": 2})
        )
        await asyncio.sleep(0.5)
        assert not edicao.done(), "a edição não esperou a linha travada"
        await worker.execute(
            text("UPDATE pricing_tarefas SET ultimo_disparo_em = :h WHERE id = :id"),
            {"h": futuro, "id": tarefa_id},
        )
        await worker.commit()
    r = await asyncio.wait_for(edicao, timeout=10)
    assert r.status_code == 200, r.text
    assert datetime.fromisoformat(r.json()["ultimo_disparo_em"]) == futuro
    g = (
        await db.execute(
            select(PricingTarefa)
            .where(PricingTarefa.id == tarefa_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert (g.vezes_por_dia, g.ultimo_disparo_em) == (2, futuro)
