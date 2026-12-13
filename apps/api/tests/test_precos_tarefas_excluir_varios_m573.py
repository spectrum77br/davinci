"""M-573 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Vendas › Tarefas exclui as
tarefas MARCADAS de uma vez — POST /api/pricing/tarefas/excluir-varios (contrato em
app/services/excluir_varios.py). A lixeira de cada linha saiu da tela; o DELETE de hoje continua.

Cada tarefa passa pela MESMA exclusão do DELETE de hoje (`_excluir_tarefa`), sem regra nova:
- só administrador (a mesma dependência; quem vê as Tarefas sem ser administrador: 403
  "admin_only" e nada sai);
- a que não existe mais volta recusada ("Tarefa não encontrada (já tinha saído).") e não para as
  outras; a que dá erro no meio volta inteira (nada dela sai, nem os centros) e as outras seguem;
- os efeitos de hoje: a linha sai, os centros dela saem junto (CASCADE) e o Resumo já gravado fica,
  sem a tarefa (tarefa_id NULL); com ela fora do banco, o disparo não a acha mais — a cobrança e o
  informativo pelo Threema param de sair;
- até 1.000 de uma vez: 1.001 recusa todas sem apagar nenhuma;
- o "só conferir" (a mesma URL): a tela não tem detalhe por tarefa, então a rota recusa sem apagar;
- o Histórico registra cada tarefa como hoje registra a exclusão de uma (os gatilhos das tabelas),
  da pessoa, também a que passa depois de uma recusada — nada a mais.
As linhas de teste são as do pedido: Plataforma Amazon, uma conta, Cobrança "Nenhuma", Informativo
"Nenhum" (nada sai no Threema, no sino nem no Resumo). Só tarefas criadas pelo próprio teste.
"""

# Os fixtures do cenário e do disparo vêm por import (como o disparo faz com o `cenario`).
# ruff: noqa: F811
from __future__ import annotations

import uuid
from collections import Counter
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.deps.auth import require_admin
from app.historico.instalar import instalar
from app.main import app
from app.models import (
    HistoricoAlteracao,
    PricingTarefa,
    PricingTarefaCentro,
    PricingTarefaResumo,
)
from app.routers import pricing_tarefas as rota
from app.security.jwt import issue_session_token
from app.services import precos_tarefas_disparo as disparo
from app.services.excluir_varios import (
    LIMITE,
    MOTIVO_FALHA,
    MOTIVO_LIMITE,
    MOTIVO_SEM_CONFERENCIA,
)
from tests.conftest import TEST_SCHEMA
from tests.test_precos_tarefas import _ids, cenario  # noqa: F401 — o fixture do cenário
from tests.test_precos_tarefas_disparo import (  # noqa: F401 — fixtures (o falso é autouse)
    _alertas,
    _linhas,
    _tarefa,
    _Threema,
    c,
    sp,
    threema_falso,
)

URL = "/api/pricing/tarefas/excluir-varios"
SUMIU = "Tarefa não encontrada (já tinha saído)."


def _corpo_teste(c: dict, texto: str, **kw) -> dict:
    """A linha de teste do pedido: Amazon, uma conta, Cobrança "Nenhuma", Informativo "Nenhum"."""
    corpo = {
        "segment_ids": [str(c["celular"].id)],
        "plataformas": ["amazon"],
        "conta_ids": _ids(c, "atlas"),
        "tarefa": texto,
        "vezes_por_dia": 1,
        "fim_de_semana": False,
        "cobranca_tipo": "nenhuma",
        "informativo_tipo": "nenhum",
    }
    corpo.update(kw)
    return corpo


async def _criar_teste(client: AsyncClient, c: dict, texto: str, **kw) -> str:
    r = await client.post("/api/pricing/tarefas", json=_corpo_teste(c, texto, **kw))
    assert r.status_code == 201, r.text
    assert (r.json()["cobranca_tipo"], r.json()["informativo_tipo"]) == ("nenhuma", "nenhum")
    return r.json()["id"]


async def _ids_no_banco(db: AsyncSession) -> set[str]:
    stmt = select(PricingTarefa.id).execution_options(populate_existing=True)
    return {str(i) for i in (await db.execute(stmt)).scalars().all()}


async def _centros_no_banco(db: AsyncSession) -> set[str]:
    stmt = select(PricingTarefaCentro.tarefa_id).execution_options(populate_existing=True)
    return {str(i) for i in (await db.execute(stmt)).scalars().all()}


def _resumo(c: dict, tarefa_id: str, texto: str) -> PricingTarefaResumo:
    return PricingTarefaResumo(
        lote_id=uuid.uuid4(),
        tarefa_id=uuid.UUID(tarefa_id),
        conta_id=c["contas"]["atlas"].id,
        segment_id=c["celular"].id,
        plataforma="amazon",
        conta="atlas",
        tarefa=texto,
        equipes=[2],
        modo="equipe",
        resumo="Cobrança enviada à equipe 2 (israel)",
    )


# ─────────────────────────────────────────── excluir as marcadas


@pytest.mark.asyncio
async def test_exclui_so_as_marcadas_com_os_efeitos_do_delete_de_hoje(
    db: AsyncSession, client: AsyncClient, auth_as, cenario
):
    c = cenario
    auth_as(c["admin"])
    a = await _criar_teste(client, c, "TESTE lote A")
    b = await _criar_teste(client, c, "TESTE lote B")
    fica = await _criar_teste(client, c, "TESTE lote C")
    # O Resumo já gravado da A (como se tivesse disparado antes).
    db.add(_resumo(c, a, "TESTE lote A"))
    await db.commit()
    assert await _centros_no_banco(db) == {a, b, fica}

    r = await client.post(URL, json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [a, b], "recusados": [], "notas": []}
    assert await _ids_no_banco(db) == {fica}, "só as marcadas saem"
    assert await _centros_no_banco(db) == {fica}, "os centros saem junto, como no DELETE"
    stmt = select(PricingTarefaResumo).execution_options(populate_existing=True)
    linha = (await db.execute(stmt)).scalar_one()
    assert (linha.tarefa_id, linha.tarefa, linha.conta) == (None, "TESTE lote A", "atlas"), (
        "o Resumo fica como a exclusão de hoje deixa"
    )

    # A lista de hoje não tem mais as duas.
    r = await client.get("/api/pricing/tarefas")
    assert [t["id"] for t in r.json()] == [fica]

    # O DELETE de hoje (uma por vez) continua igual: 204 e, de novo, 404 "tarefa_not_found".
    assert (await client.delete(f"/api/pricing/tarefas/{fica}")).status_code == 204
    r = await client.delete(f"/api/pricing/tarefas/{fica}")
    assert (r.status_code, r.json()["detail"]) == (404, {"code": "tarefa_not_found"})
    assert await _ids_no_banco(db) == set()


@pytest.mark.asyncio
async def test_a_que_ja_saiu_e_recusada_e_as_outras_seguem(
    db: AsyncSession, client: AsyncClient, auth_as, cenario
):
    c = cenario
    auth_as(c["admin"])
    a = await _criar_teste(client, c, "TESTE lote A")
    b = await _criar_teste(client, c, "TESTE lote B")
    sumida = str(uuid.uuid4())

    r = await client.post(URL, json={"ids": [sumida, a, "nao-e-id", b, a]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [a, b], "a repetida conta uma vez"
    assert corpo["recusados"] == [
        {"id": sumida, "nome": sumida, "motivo": SUMIU},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": SUMIU},
    ]
    assert await _ids_no_banco(db) == set()


@pytest.mark.asyncio
async def test_tarefa_com_erro_no_meio_volta_inteira(
    db: AsyncSession, client: AsyncClient, auth_as, cenario, monkeypatch
):
    """A B apaga e então quebra (erro inesperado): ela volta inteira (rollback, com os centros),
    sai com a frase simples e o nome "tarefa · Centro de custo · Plataforma"; A e C saem."""
    c = cenario
    auth_as(c["admin"])
    a = await _criar_teste(client, c, "TESTE lote A")
    b = await _criar_teste(
        client,
        c,
        "TESTE lote B 1.conferir",
        plataformas=["amazon", "mercadolivre"],
        conta_ids=_ids(c, "atlas", "forpaper"),
    )
    d = await _criar_teste(client, c, "TESTE lote C")
    original = rota._excluir_tarefa

    async def quebra_na_b(session, tarefa_id):
        await original(session, tarefa_id)
        if str(tarefa_id) == b:
            raise RuntimeError("quebrou no meio")

    monkeypatch.setattr(rota, "_excluir_tarefa", quebra_na_b)
    r = await client.post(URL, json={"ids": [a, b, d]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [a, d]
    assert corpo["recusados"] == [
        {"id": b, "nome": "TESTE lote B · Celular · Amazon, ML", "motivo": MOTIVO_FALHA}
    ]
    assert await _ids_no_banco(db) == {b}, "a B não sai pela metade"
    assert await _centros_no_banco(db) == {b}


@pytest.mark.asyncio
async def test_quem_nao_e_administrador_e_recusado(
    db: AsyncSession, client: AsyncClient, auth_as, cenario
):
    """Hoje só o administrador exclui (o DELETE exige administrador): quem vê as Tarefas sem ser
    administrador não exclui nenhuma, nem pelo lote."""
    c = cenario
    auth_as(c["admin"])
    a = await _criar_teste(client, c, "TESTE lote A")
    auth_as(c["londres"])
    assert require_admin not in app.dependency_overrides
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador; o londres (com o view das
    # Tarefas) não lê mais a lista (até 12/12 lia).
    r = await client.get("/api/pricing/tarefas")
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"})

    r = await client.post(URL, json={"ids": [a]})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "admin_only"
    r = await client.delete(f"/api/pricing/tarefas/{a}")
    assert r.status_code == 403, "o DELETE de hoje recusa do mesmo jeito"
    assert await _ids_no_banco(db) == {a}


@pytest.mark.asyncio
async def test_mil_e_uma_recusa_todas_sem_apagar(
    db: AsyncSession, client: AsyncClient, auth_as, cenario
):
    c = cenario
    auth_as(c["admin"])
    a = await _criar_teste(client, c, "TESTE lote A")
    ids = [a, *(str(uuid.uuid4()) for _ in range(LIMITE))]

    r = await client.post(URL, json={"ids": ids})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _ids_no_banco(db) == {a}

    # Mil cabem: a primeira sai, as que não existem voltam recusadas.
    r = await client.post(URL, json={"ids": ids[:LIMITE]})
    assert r.json()["excluidos"] == [a]
    assert len(r.json()["recusados"]) == LIMITE - 1
    assert await _ids_no_banco(db) == set()


@pytest.mark.asyncio
async def test_so_conferir_nao_apaga(db: AsyncSession, client: AsyncClient, auth_as, cenario):
    """A consulta "só conferir" usa a MESMA URL. A tela não tem detalhe por tarefa (o Excluir liga
    logo): a rota recusa a consulta (a frase da peça) e nenhuma sai — nem com `confirmados`."""
    c = cenario
    auth_as(c["admin"])
    ids = [
        await _criar_teste(client, c, "TESTE lote A"),
        await _criar_teste(client, c, "TESTE lote B"),
    ]

    r = await client.post(URL, json={"ids": ids, "so_conferir": True, "confirmados": ids})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert await _ids_no_banco(db) == set(ids)


@pytest.mark.asyncio
async def test_lista_vazia_nao_faz_nada(db: AsyncSession, client: AsyncClient, auth_as, cenario):
    c = cenario
    auth_as(c["admin"])
    a = await _criar_teste(client, c, "TESTE lote A")
    r = await client.post(URL, json={"ids": []})
    assert r.json() == {"excluidos": [], "recusados": [], "notas": []}
    assert await _ids_no_banco(db) == {a}


@pytest.mark.asyncio
async def test_nomes_repetidos_saem_com_centro_e_plataforma(db: AsyncSession, cenario):
    """Há nomes repetidos ("desconto · Celular · Amazon" e "desconto · Celular · ML"): o nome
    dos recusados é o da janela — o nome em negrito da célula (antes do "1."), o centro e as
    plataformas."""
    c = cenario
    t1 = PricingTarefa(
        segment_id=c["celular"].id,
        plataformas=["amazon"],
        conta_ids=[c["contas"]["atlas"].id],
        tarefa="desconto 1.se o produto nao tiver oferta",
        vezes_por_dia=1,
        cobranca_tipo="nenhuma",
    )
    t2 = PricingTarefa(
        segment_id=c["celular"].id,
        plataformas=["mercadolivre"],
        conta_ids=[c["contas"]["forpaper"].id],
        tarefa="desconto 1.se o produto nao tiver oferta",
        vezes_por_dia=1,
        cobranca_tipo="nenhuma",
    )
    t3 = PricingTarefa(
        segment_id=c["celular"].id,
        plataformas=["amazon"],
        conta_ids=[c["contas"]["atlas"].id],
        tarefa="x" * 120,
        vezes_por_dia=1,
        cobranca_tipo="nenhuma",
    )
    db.add_all([t1, t2, t3])
    await db.commit()
    nomes = await rota._nomes_tarefas(db, [str(t1.id), str(t2.id), str(t3.id), "nao-e-id"])
    assert nomes[str(t1.id)] == "desconto · Celular · Amazon"
    assert nomes[str(t2.id)] == "desconto · Celular · ML"
    assert nomes[str(t3.id)] == "x" * 79 + "… · Celular · Amazon"
    assert "nao-e-id" not in nomes


# ─────────────────────────────────────────── Threema, sino e Resumo (teste g do pedido)


@pytest.mark.asyncio
async def test_linha_de_teste_nao_manda_nada_e_a_excluida_para_de_cobrar(
    db: AsyncSession, client: AsyncClient, auth_as, c
):
    """(g) As linhas de teste (Cobrança "Nenhuma", Informativo "Nenhum") não mandam nada no
    Threema, no sino nem no Resumo; e a tarefa excluída pelo lote para de sair no Threema (a
    janela avisa: "A cobrança e o informativo pelo Threema destas tarefas param de sair.")."""
    auth_as(c["admin"])
    a = await _criar_teste(client, c, "TESTE lote A")
    b = await _criar_teste(client, c, "TESTE lote B")
    # Criadas pela API agora: o disparo de hoje às 09:00 ainda não vale para elas. Puxa o
    # "criado em" para trás, como as tarefas de verdade.
    for i in (a, b):
        t = await db.get(PricingTarefa, uuid.UUID(i))
        t.criado_em = sp(30, 8, mes=11)
    # Uma tarefa que cobra de verdade (equipes), para ver que depois do lote ela para.
    cobra = await _tarefa(db, c, contas=("kia",))
    await db.commit()

    out = await disparo.disparar(sp(1, 9, 2))
    assert (out["disparadas"], out["cobradas"], out["informativos"]) == (3, 1, 0)
    # Só a cobrança da kia (equipe 1: heisenberg e londres); nada das linhas de teste.
    assert sorted(d for _, _, ds in _Threema.envios for d in ds) == ["HEISEN01", "LONDRE01"]
    assert all("TESTE lote" not in texto for _, texto, _ in _Threema.envios)
    assert set(await _linhas(db)) == {"kia"}, "só a cobrança de verdade grava Resumo"
    assert all("TESTE lote" not in (x.title + (x.message or "")) for x in await _alertas(db))

    # O lote exclui as duas de teste e a que cobra.
    _Threema.envios.clear()
    r = await client.post(URL, json={"ids": [a, b, str(cobra.id)]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [a, b, str(cobra.id)]
    # O horário seguinte (e o dia seguinte): nada mais sai, nada de Resumo novo nem sino.
    alertas_antes = len(await _alertas(db))
    assert (await disparo.disparar(sp(2, 9, 2)))["disparadas"] == 0
    assert _Threema.envios == []
    linhas = await _linhas(db)
    assert set(linhas) == {"kia"} and linhas["kia"].tarefa_id is None, "o Resumo de antes fica"
    assert len(await _alertas(db)) == alertas_antes


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client: AsyncClient, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _exclusoes(db: AsyncSession, depois_de: int = 0) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.operacao == "D", HistoricoAlteracao.id > depois_de)
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(q)).scalars().all())


async def _ultimo_id(db: AsyncSession) -> int:
    q = select(func.coalesce(func.max(HistoricoAlteracao.id), 0))
    return (await db.execute(q)).scalar_one()


@pytest.mark.asyncio
async def test_historico_registra_cada_tarefa_como_a_exclusao_de_uma(
    db: AsyncSession, client: AsyncClient, cenario: dict[str, Any]
):
    """Hoje a exclusão de uma tarefa fica no Histórico (os gatilhos de `pricing_tarefas` e da
    ligação `pricing_tarefa_centros`, com a pessoa). No lote, as MESMAS linhas por tarefa, da
    pessoa (pelo login de verdade, não pelo `auth_as`) — também a que passa depois de uma
    recusada (a pessoa é relida depois do rollback). Nada a mais."""
    # Em produção as duas tabelas têm o gatilho (a 0331 e o worker, que cobre a tabela criada
    # depois). Na bateria, o teste da migration 0573 (test_precos_tarefas.py) desce e sobe a
    # migration e recria pricing_tarefa_centros sem ele: põe de volta como o worker faz.
    await db.commit()
    _, faltando = await instalar(_db.engine, TEST_SCHEMA)
    assert not {"pricing_tarefas", "pricing_tarefa_centros"} & set(faltando)
    c = cenario
    eu = c["admin"]
    _logar(client, eu)
    a = await _criar_teste(client, c, "TESTE lote A")
    b = await _criar_teste(client, c, "TESTE lote B")
    d = await _criar_teste(client, c, "TESTE lote C")

    # Hoje (uma tarefa): o DELETE.
    marco = await _ultimo_id(db)
    assert (await client.delete(f"/api/pricing/tarefas/{a}")).status_code == 204
    de_uma = await _exclusoes(db, marco)
    assert Counter(x.tabela for x in de_uma) == Counter(
        {"pricing_tarefas": 1, "pricing_tarefa_centros": 1}
    )
    assert {x.ator_id for x in de_uma} == {eu.id}
    assert [x.antes["tarefa"] for x in de_uma if x.tabela == "pricing_tarefas"] == ["TESTE lote A"]

    # As marcadas: a 1ª já saiu (recusada, rollback); as duas seguintes passam.
    marco = await _ultimo_id(db)
    r = await client.post(URL, json={"ids": [a, b, d]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [b, d]
    assert r.json()["recusados"] == [{"id": a, "nome": a, "motivo": SUMIU}]
    novas = await _exclusoes(db, marco)
    assert Counter(x.tabela for x in novas) == Counter(
        {"pricing_tarefas": 2, "pricing_tarefa_centros": 2}
    ), "o mesmo que a exclusão de uma, por tarefa"
    assert {x.ator_id for x in novas} == {eu.id}
    assert sorted(x.registro_id for x in novas if x.tabela == "pricing_tarefas") == sorted([b, d])
    assert {x.antes["tarefa"] for x in novas if x.tabela == "pricing_tarefas"} == {
        "TESTE lote B",
        "TESTE lote C",
    }
