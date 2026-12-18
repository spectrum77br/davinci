"""Revisão de 18/12/2026 do botão Flex (M-1112 a M-1114): os problemas que a revisão confirmou.

1. Religar a tag com o desligamento ainda rodando: 409 "espere o desligamento terminar"; e o job
   confere a tag no começo, a cada passo e dentro da trava de cada anúncio — religada, para.
2. A lista do que voltar ao religar (`flex_tag_desligou`) é gravada na hora de cada DESLIGAR (o job,
   a emergência e a rodada): o que a rodada desliga com a tag desligada entra; o job que morre no
   meio não perde o que já desligou; o job para sozinho no prazo e a rodada faz o resto.
5. "Tentar de novo": com a tag ligada e o que não voltou na lista, o PUT ligado=true põe o job de
   ligar de novo (a janela mostra "N não voltaram").
9. "Desligando… 0 de 0": o PUT grava um total provisório (os ligados conhecidos).
Nenhuma chamada externa: os clientes falsos de tests/test_flex_motor.
"""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, update

from app.models import FlexEmergencia, FlexTagDesligada, FlexTagDesligou
from app.services import flex_motor
from app.services.marketplaces import flex_api
from app.services.marketplaces.flex_api import ResultadoFlex
from tests.test_estoque_venda_flex_m707 import (  # noqa: F401 — fixtures
    LIGADA,
    _leitura,
    _rodadas,
    _sem_bling_nem_products,
    estoque,
)
from tests.test_flex_botao_tags_m1112 import (  # noqa: F401 — a fixture das chaves
    CD,
    Relogio,
    _admin,
    _cenario,
    _chaves,
    _trabalhos,
)
from tests.test_flex_motor import FakeML
from tests.test_flex_tag_conta_m365 import c  # noqa: F401 — a fixture

pytestmark = pytest.mark.flex_pelo_estoque

LIGADOS = sorted(f"MLB{n}1" for n in CD)


async def _lista(db) -> list[str]:
    await db.rollback()
    q = select(FlexTagDesligou.external_id).order_by(FlexTagDesligou.external_id)
    return list((await db.execute(q)).scalars())


async def _pronto(c, db, estoque, monkeypatch, *, rodar: bool = True):
    relogio = Relogio(monkeypatch)
    await _cenario(c)
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2, "b025.cd": 5})
    _sem_bling_nem_products(c)
    if rodar:
        await _rodadas()
    c.ml.chamadas.clear()
    return relogio


async def _put(client, db, admin, c, tag, ligado):
    await db.refresh(admin)
    return await client.put(f"/api/flex/tags/{c.tags[tag]}", json={"ligado": ligado})


# ---- 1. Religar com o desligamento rodando -----------------------------------------------------


async def test_ligar_com_o_desligamento_rodando_leva_409_e_o_total_ja_aparece(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    await _pronto(c, db, estoque, monkeypatch)
    admin = await _admin(db, make_user, auth_as)
    # A .cd ainda não foi lida (espera liberação): o PUT ainda não sabe quantos estão ligados.
    r = await _put(client, db, admin, c, ".sp", False)
    assert r.status_code == 200, r.text
    # Item 9: o total provisório (os 3 ligados conhecidos da .sp) — nada de "Desligando… 0 de 0".
    assert r.json()["tags"][1]["andamento"]["total"] == 3
    r = await _put(client, db, admin, c, ".cd", False)
    assert r.status_code == 200, r.text
    assert r.json()["tags"][0]["andamento"]["total"] == 0  # a tela mostra só "Desligando…"
    r = await _put(client, db, admin, c, ".cd", True)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "desligando"), r.text
    assert r.json()["detail"]["detalhe"].startswith("espere o desligamento terminar")
    await db.rollback()
    assert await db.get(FlexTagDesligada, c.tags[".cd"], populate_existing=True) is not None
    job = (await _trabalhos(db))[-1]
    assert job.tag_id == c.tags[".cd"]
    await flex_motor.executar_emergencia(job.id)
    # Terminado: liga.
    r = await _put(client, db, admin, c, ".cd", True)
    assert r.status_code == 200, r.text
    assert r.json()["tags"][0]["ligado"] is True


async def test_job_que_parecia_morto_e_a_tag_religada_antes_dele_nao_desliga_nada(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    """A prova da revisão: desliga, o job demora (parece morto), liga de novo e o job de ligar
    roda antes do de desligar terminar. O de desligar confere a tag no começo e não desliga."""
    await _pronto(c, db, estoque, monkeypatch)
    admin = await _admin(db, make_user, auth_as)
    assert (await _put(client, db, admin, c, ".cd", False)).status_code == 200
    (desliga,) = await _trabalhos(db)
    velho = datetime.now(UTC) - timedelta(minutes=11)
    await db.execute(
        update(FlexEmergencia)
        .where(FlexEmergencia.id == desliga.id)
        .values(pedido_em=velho, atualizado_em=velho)
    )
    await db.commit()
    r = await _put(client, db, admin, c, ".cd", True)
    assert r.status_code == 200, r.text
    liga = (await _trabalhos(db))[-1]
    assert (await flex_motor.executar_emergencia(liga.id))["alvos"] == 0
    resumo = await flex_motor.executar_emergencia(desliga.id)
    assert resumo["motivo"] == "a tag foi ligada de novo antes de desligar"
    assert c.ml.escritas == [] and all(c.ml.estado[e] for e in LIGADOS)
    assert await _lista(db) == []


async def test_tag_religada_no_meio_do_desligamento_o_job_para(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    """Religada entre duas escritas (conferida dentro da trava do anúncio): o job para, o que já
    desligou está na lista e o job de ligar volta exatamente esses."""
    await _pronto(c, db, estoque, monkeypatch)
    monkeypatch.setattr(flex_motor, "_EMERGENCIA_PARALELO", 1)
    admin = await _admin(db, make_user, auth_as)
    assert (await _put(client, db, admin, c, ".cd", False)).status_code == 200
    (job,) = await _trabalhos(db)
    desligar = FakeML.desligar_flex  # a marquezini tem um FakeML próprio (fixture `estoque`)

    async def desligar_e_religar_na_2a(ml, item):
        res = await desligar(ml, item)
        if len([e for e in c.ml.escritas if e[0] == "desligar"]) == 2:
            # Um administrador liga a tag (o 409 só vale com o job vivo; aqui, direto no banco).
            async with flex_motor.session_scope() as s:
                await s.execute(
                    delete(FlexTagDesligada).where(FlexTagDesligada.tag_id == c.tags[".cd"])
                )
        return res

    monkeypatch.setattr(FakeML, "desligar_flex", desligar_e_religar_na_2a)
    resumo = await flex_motor.executar_emergencia(job.id)
    feitos = sorted(e for a, e in c.ml.escritas if a == "desligar")
    assert len(feitos) == 2 and resumo["desligados"] == 2
    # 8 alvos (nenhum lido antes): 2 desligados, 2 lidos desligados; os outros 4 param.
    assert (resumo["ja_desligados"], resumo["parados_tag_ligada"], resumo["restantes"]) == (2, 4, 4)
    assert resumo["motivo"] == "a tag foi ligada de novo: o desligamento parou"
    assert await _lista(db) == feitos
    # A tag já está ligada (direto no banco) e os 2 não voltaram: a janela mostra; o "Tentar de
    # novo" (PUT ligado=true) põe o job de ligar, que volta os mesmos 2.
    await db.refresh(admin)
    cd = (await client.get("/api/flex/tags")).json()["tags"][0]
    assert (cd["ligado"], cd["andamento"], cd["nao_voltaram"]) == (True, None, 2)
    r = await _put(client, db, admin, c, ".cd", True)
    assert r.status_code == 200, r.text
    assert r.json()["tags"][0]["andamento"]["total"] == 2
    liga = (await _trabalhos(db))[-1]
    assert liga.acao == "ligar"
    c.ml.chamadas.clear()
    assert (await flex_motor.executar_emergencia(liga.id))["ligados"] == 2
    assert sorted(e for _a, e in c.ml.escritas) == feitos
    assert all(c.ml.estado[e] for e in LIGADOS) and await _lista(db) == []


async def test_desligar_de_novo_com_o_ligar_rodando_para_o_ligar(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    """O inverso: a tag desligada de novo no meio do job de ligar — ele para (conferido dentro da
    trava), e o que ele já ligou saiu da lista na hora; o desligar seguinte guarda de novo."""
    await _pronto(c, db, estoque, monkeypatch)
    monkeypatch.setattr(flex_motor, "_EMERGENCIA_PARALELO", 1)
    admin = await _admin(db, make_user, auth_as)
    assert (await _put(client, db, admin, c, ".cd", False)).status_code == 200
    (job,) = await _trabalhos(db)
    await flex_motor.executar_emergencia(job.id)
    assert await _lista(db) == LIGADOS
    assert (await _put(client, db, admin, c, ".cd", True)).status_code == 200
    liga = (await _trabalhos(db))[-1]
    ligar = FakeML.ligar_flex

    async def ligar_e_desligar_a_tag(ml, item):
        res = await ligar(ml, item)
        async with flex_motor.session_scope() as s:
            if await s.get(FlexTagDesligada, c.tags[".cd"]) is None:
                s.add(FlexTagDesligada(tag_id=c.tags[".cd"], desligada_em=datetime.now(UTC)))
        return res

    monkeypatch.setattr(FakeML, "ligar_flex", ligar_e_desligar_a_tag)
    c.ml.chamadas.clear()
    resumo = await flex_motor.executar_emergencia(liga.id)
    assert resumo["ligados"] == 1 and resumo["parados_tag_desligada"] == 3
    (ligou,) = [e for a, e in c.ml.escritas if a == "ligar"]
    assert await _lista(db) == [e for e in LIGADOS if e != ligou]


# ---- 2. A lista gravada na hora de cada DESLIGAR -----------------------------------------------


async def test_o_que_a_rodada_desliga_com_a_tag_desligada_volta_ao_ligar(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    """A prova da revisão: desliga a .cd e a rodada passa antes do job. Ela desliga os 4 (a tag
    desligada tira o bloqueio da conta) e agora guarda na lista; o job acha tudo desligado; ligar a
    tag volta os 4."""
    relogio = await _pronto(c, db, estoque, monkeypatch)
    admin = await _admin(db, make_user, auth_as)
    assert (await _put(client, db, admin, c, ".cd", False)).status_code == 200
    relogio.passa(minutes=16)
    await _rodadas(1)
    assert sorted(e for a, e in c.ml.escritas if a == "desligar") == LIGADOS
    assert await _lista(db) == LIGADOS
    (job,) = await _trabalhos(db)
    resumo = await flex_motor.executar_emergencia(job.id)
    assert resumo["desligados"] == 0
    assert (await _put(client, db, admin, c, ".cd", True)).status_code == 200
    liga = (await _trabalhos(db))[-1]
    c.ml.chamadas.clear()
    assert (await flex_motor.executar_emergencia(liga.id))["ligados"] == 4
    assert all(c.ml.estado[e] for e in LIGADOS) and await _lista(db) == []


async def test_job_que_morre_no_meio_nao_perde_o_que_ja_desligou(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    await _pronto(c, db, estoque, monkeypatch)
    monkeypatch.setattr(flex_motor, "_EMERGENCIA_PARALELO", 1)
    admin = await _admin(db, make_user, auth_as)
    assert (await _put(client, db, admin, c, ".cd", False)).status_code == 200
    (job,) = await _trabalhos(db)
    desligar = FakeML.desligar_flex

    async def morre_na_3a(ml, item):
        if len([e for e in c.ml.escritas if e[0] == "desligar"]) == 2:
            raise asyncio.CancelledError  # o timeout do worker / o reinício do deploy
        return await desligar(ml, item)

    monkeypatch.setattr(FakeML, "desligar_flex", morre_na_3a)
    with pytest.raises(asyncio.CancelledError):
        await flex_motor.executar_emergencia(job.id)
    assert await _lista(db) == sorted(e for a, e in c.ml.escritas if a == "desligar")
    assert len(await _lista(db)) == 2


async def test_o_job_para_no_prazo_e_a_rodada_desliga_e_guarda_o_resto(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    relogio = await _pronto(c, db, estoque, monkeypatch)
    monkeypatch.setattr(flex_motor, "_PRAZO_BOTAO_FLEX_S", 0)
    admin = await _admin(db, make_user, auth_as)
    assert (await _put(client, db, admin, c, ".cd", False)).status_code == 200
    (job,) = await _trabalhos(db)
    resumo = await flex_motor.executar_emergencia(job.id)
    assert resumo["adiados_prazo"] == resumo["alvos"] == resumo["restantes"]
    assert "a varredura desliga" in resumo["motivo"]
    assert c.ml.escritas == []
    relogio.passa(minutes=16)
    await _rodadas(1)
    assert await _lista(db) == LIGADOS


async def test_o_ml_nunca_lido_e_lido_antes_e_so_o_ligado_entra_na_lista(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    """Sem rodada antes (nada lido): o job lê cada anúncio do ML antes de escrever; o desligado não
    é escrito; o ligado é desligado e guardado."""
    await _pronto(c, db, estoque, monkeypatch, rodar=False)
    admin = await _admin(db, make_user, auth_as)
    assert (await _put(client, db, admin, c, ".cd", False)).status_code == 200
    (job,) = await _trabalhos(db)
    resumo = await flex_motor.executar_emergencia(job.id)
    assert resumo["lidos_antes"] == 8 and resumo["ja_desligados"] == 4
    assert sorted(e for a, e in c.ml.escritas if a == "desligar") == LIGADOS
    assert await _lista(db) == LIGADOS


# ---- 5. "Tentar de novo" ------------------------------------------------------------------------


async def test_o_que_nao_voltou_aparece_e_o_ligar_com_a_tag_ligada_tenta_de_novo(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    await _pronto(c, db, estoque, monkeypatch)
    admin = await _admin(db, make_user, auth_as)
    assert (await _put(client, db, admin, c, ".cd", False)).status_code == 200
    (job,) = await _trabalhos(db)
    await flex_motor.executar_emergencia(job.id)
    falha = LIGADOS[0]
    c.ml.ligar_resposta[falha] = ResultadoFlex(flex_api.ERRO, status_http=500, detalhe="erro")
    assert (await _put(client, db, admin, c, ".cd", True)).status_code == 200
    liga = (await _trabalhos(db))[-1]
    resumo = await flex_motor.executar_emergencia(liga.id)
    assert (resumo["ligados"], resumo["falhas"]) == (3, 1)
    assert await _lista(db) == [falha]
    await db.refresh(admin)
    cd = (await client.get("/api/flex/tags")).json()["tags"][0]
    assert (cd["ligado"], cd["andamento"], cd["nao_voltaram"]) == (True, None, 1)
    # Tentar de novo: o PUT ligado=true com a tag ligada põe o job de ligar de novo.
    del c.ml.ligar_resposta[falha]
    r = await _put(client, db, admin, c, ".cd", True)
    assert r.status_code == 200, r.text
    cd = r.json()["tags"][0]
    assert cd["andamento"]["acao"] == "ligar" and cd["andamento"]["total"] == 1
    assert cd["nao_voltaram"] == 0  # com o trabalho rodando, a tela mostra o andamento
    de_novo = (await _trabalhos(db))[-1]
    assert de_novo.id != liga.id
    assert ("flex_emergencia_run", f"flex_emergencia:{de_novo.id}") in estoque.jobs
    c.ml.chamadas.clear()
    assert (await flex_motor.executar_emergencia(de_novo.id))["ligados"] == 1
    assert c.ml.escritas == [("ligar", falha)] and await _lista(db) == []
    # Nada mais na lista: ligar de novo não cria trabalho.
    n = len(await _trabalhos(db))
    assert (await _put(client, db, admin, c, ".cd", True)).status_code == 200
    assert len(await _trabalhos(db)) == n
    await db.rollback()
    q = select(func.count()).select_from(FlexTagDesligou)
    assert (await db.execute(q)).scalar() == 0


async def test_o_batimento_mantem_o_job_vivo_sem_mexer_no_andamento(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    await _pronto(c, db, estoque, monkeypatch)
    admin = await _admin(db, make_user, auth_as)
    assert (await _put(client, db, admin, c, ".cd", False)).status_code == 200
    (job,) = await _trabalhos(db)
    velho = datetime.now(UTC) - timedelta(minutes=30)
    await db.execute(
        update(FlexEmergencia)
        .where(FlexEmergencia.id == job.id)
        .values(status="rodando", atualizado_em=velho, resumo={"total": 7})
    )
    await db.commit()
    monkeypatch.setattr(flex_motor, "_BATIMENTO_S", 0.01)
    tarefa = asyncio.create_task(flex_motor._batimento(job.id))
    await asyncio.sleep(0.2)
    tarefa.cancel()
    linha = (await _trabalhos(db))[0]
    assert linha.atualizado_em > velho + timedelta(minutes=20)
    assert linha.resumo == {"total": 7}
