"""M-576 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Financeiro › Consórcio
exclui as linhas MARCADAS de uma vez — POST /api/financeiro/consorcio/excluir-varios (contrato em
app/services/excluir_varios.py). A lixeira de cada linha saiu da tela; o DELETE de hoje continua.

Cada linha passa pela MESMA exclusão do DELETE de hoje (`_excluir_consorcio`), sem regra nova:
- a mesma permissão (Consórcio › excluir, ou administrador): quem só vê ou só edita recebe 403
  "forbidden" e nada sai; quem tem "excluir" sem ser administrador exclui, como hoje;
- a que não existe mais volta recusada ("Linha não encontrada (já tinha saído).") e não para as
  outras; a que dá erro no meio volta inteira e as outras seguem;
- a exclusão é FÍSICA, como hoje: a linha sai do banco de vez;
- até 1.000 de uma vez: 1.001 recusa todas sem apagar nenhuma;
- o "só conferir" (a mesma URL): a tela não tem detalhe por linha, então a rota recusa sem apagar;
- o Histórico registra cada linha como hoje registra a exclusão de uma (o gatilho da tabela), da
  pessoa, também a que passa depois de uma recusada — nada a mais.
Só linhas criadas pelo próprio teste, com "TESTE P542" na Observação (como o pedido).
"""

from __future__ import annotations

import uuid
from collections import Counter
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.historico.instalar import instalar
from app.models import FinanceiroConsorcio, HistoricoAlteracao, UserRole
from app.routers import financeiro as rota
from app.security.jwt import issue_session_token
from app.services.excluir_varios import (
    LIMITE,
    MOTIVO_FALHA,
    MOTIVO_LIMITE,
    MOTIVO_NAO_ENCONTRADO,
    MOTIVO_SEM_CONFERENCIA,
)
from tests.conftest import TEST_SCHEMA

BASE = "/api/financeiro/consorcio"
URL = f"{BASE}/excluir-varios"
SUMIU = "Linha não encontrada (já tinha saído)."
MARCA = "TESTE P542"


async def _criar(client: AsyncClient, **campos) -> str:
    """Como o "+ Incluir" da tela: a linha em branco; depois a Observação, gravada na célula."""
    r = await client.post(BASE, json={"emp": "", "alienacao": ""})
    assert r.status_code == 201, r.text
    id_ = r.json()["id"]
    r = await client.patch(f"{BASE}/{id_}", json={"obs": MARCA, **campos})
    assert r.status_code == 200, r.text
    return id_


async def _ids_no_banco(db: AsyncSession) -> set[str]:
    stmt = select(FinanceiroConsorcio.id).execution_options(populate_existing=True)
    return {str(i) for i in (await db.execute(stmt)).scalars().all()}


# ─────────────────────────────────────────── excluir as marcadas


@pytest.mark.asyncio
async def test_exclui_de_vez_so_as_marcadas(
    db: AsyncSession, client: AsyncClient, auth_as, make_user
):
    auth_as(await make_user(role=UserRole.ADMIN))
    fica = await _criar(client, emp="KIA", grupo=1513, cota=143, credito="131042.96")
    a = await _criar(client)
    b = await _criar(client)
    c = await _criar(client)
    assert await _ids_no_banco(db) == {fica, a, b, c}

    r = await client.post(URL, json={"ids": [a, b, c]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [a, b, c], "recusados": [], "notas": []}
    assert await _ids_no_banco(db) == {fica}, "só as marcadas saem, e saem do banco de vez"
    # A lista da tela volta igual à de antes das 3.
    lista = (await client.get(BASE)).json()
    assert [x["id"] for x in lista] == [fica]
    assert (lista[0]["emp"], lista[0]["grupo"], lista[0]["cota"], lista[0]["credito"]) == (
        "KIA",
        1513,
        143,
        "131042.96",
    )


@pytest.mark.asyncio
async def test_a_que_ja_saiu_e_recusada_e_as_outras_seguem(
    db: AsyncSession, client: AsyncClient, auth_as, make_user
):
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client)
    b = await _criar(client, emp="KIA", grupo=1513, cota=143, credito="131042.96")
    d = await _criar(client)
    # Outra pessoa já excluiu a A (o DELETE de hoje).
    assert (await client.delete(f"{BASE}/{a}")).status_code == 204

    r = await client.post(URL, json={"ids": [a, "nao-e-id", b, d]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [b, d]
    assert corpo["recusados"] == [
        {"id": a, "nome": a, "motivo": SUMIU},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": MOTIVO_NAO_ENCONTRADO},
    ]
    assert await _ids_no_banco(db) == set()
    # O DELETE de hoje continua com o código de hoje.
    r = await client.delete(f"{BASE}/{b}")
    assert (r.status_code, r.json()) == (404, {"detail": {"code": "consorcio_not_found"}})


@pytest.mark.asyncio
async def test_linha_com_erro_no_meio_volta_inteira(
    db: AsyncSession, client: AsyncClient, auth_as, make_user, monkeypatch
):
    """A B sai e então quebra (erro inesperado): ela volta (rollback) e sai com a frase simples e
    o nome Empresa · Grupo · Cota · Crédito · Observação; A e C saem."""
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client)
    b = await _criar(client, emp="KIA", grupo=1513, cota=143, credito="131042.96")
    c = await _criar(client)
    original = rota._excluir_consorcio

    async def quebra_na_b(session, row_id):
        await original(session, row_id)
        if str(row_id) == b:
            raise RuntimeError("quebrou no meio")

    monkeypatch.setattr(rota, "_excluir_consorcio", quebra_na_b)
    r = await client.post(URL, json={"ids": [a, b, c]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [a, c]
    assert corpo["recusados"] == [
        {"id": b, "nome": "KIA · 1513 · 143 · R$ 131.042,96 · TESTE P542", "motivo": MOTIVO_FALHA}
    ]
    assert await _ids_no_banco(db) == {b}, "a B não sai"


@pytest.mark.asyncio
async def test_sem_a_permissao_de_excluir_nada_sai(
    db: AsyncSession, client: AsyncClient, auth_as, make_user
):
    """A mesma permissão do DELETE de hoje: Consórcio › excluir. Quem só vê ou vê e edita é
    recusado (403) e nada sai; quem tem excluir (sem ser administrador) exclui, como hoje."""
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client)
    b = await _criar(client)
    for perm in ({"view": True}, {"view": True, "edit": True}):
        auth_as(await make_user(permissions={"financeiro_consorcio": perm}))
        assert (await client.get(BASE)).status_code == 200, "vê a lista"
        r = await client.post(URL, json={"ids": [a]})
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["code"] == "forbidden"
        assert r.json()["detail"]["action"] == "delete"
        r = await client.delete(f"{BASE}/{a}")
        assert r.status_code == 403, "o DELETE de hoje recusa do mesmo jeito"
        assert await _ids_no_banco(db) == {a, b}

    auth_as(await make_user(permissions={"financeiro_consorcio": {"view": True, "delete": True}}))
    r = await client.post(URL, json={"ids": [a]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [a]
    assert await _ids_no_banco(db) == {b}


@pytest.mark.asyncio
async def test_mil_e_uma_recusa_todas_sem_apagar(
    db: AsyncSession, client: AsyncClient, auth_as, make_user
):
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client)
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
async def test_so_conferir_nao_apaga(db: AsyncSession, client: AsyncClient, auth_as, make_user):
    """Sem detalhe por linha (a janela liga o Excluir assim que abre): o "só conferir" é recusado
    sem apagar nada."""
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client)
    r = await client.post(URL, json={"ids": [a], "so_conferir": True})
    assert (r.status_code, r.json()) == (400, {"detail": MOTIVO_SEM_CONFERENCIA})
    assert await _ids_no_banco(db) == {a}


@pytest.mark.asyncio
async def test_lista_vazia_nao_faz_nada(db: AsyncSession, client: AsyncClient, auth_as, make_user):
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client)
    for corpo in ({}, {"ids": []}, {"ids": ["", "  "]}):
        r = await client.post(URL, json=corpo)
        assert r.json() == {"excluidos": [], "recusados": [], "notas": []}
    assert await _ids_no_banco(db) == {a}


@pytest.mark.asyncio
async def test_nome_da_linha_com_vazios_em_branco(db: AsyncSession):
    """O nome na janela e nos recusados: Empresa · Grupo · Cota · Crédito · Observação, campo
    vazio = "(em branco)" (o mesmo da tela)."""
    nome = rota.nome_consorcio
    cheia = FinanceiroConsorcio(
        emp=" KIA ", grupo=1513, cota=143, credito=Decimal("131042.96"), obs="TESTE P542"
    )
    assert nome(cheia) == "KIA · 1513 · 143 · R$ 131.042,96 · TESTE P542"
    em_branco = "(em branco) · (em branco) · (em branco) · (em branco) · (em branco)"
    assert nome(FinanceiroConsorcio(emp="", obs="  ")) == em_branco
    assert nome(FinanceiroConsorcio(credito=Decimal("0"), grupo=0, cota=0)) == (
        "(em branco) · 0 · 0 · R$ 0,00 · (em branco)"
    )
    assert nome(FinanceiroConsorcio(credito=Decimal("1234567.5"))).split(" · ")[3] == (
        "R$ 1.234.567,50"
    )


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
async def test_historico_registra_cada_linha_como_a_exclusao_de_uma(
    db: AsyncSession, client: AsyncClient, make_user
):
    """Hoje a exclusão de uma linha fica no Histórico (o gatilho de `financeiro_consorcio`, com a
    pessoa). No lote, o MESMO registro por linha, da pessoa (pelo login de verdade, não pelo
    `auth_as`) — também a que passa depois de uma recusada. Nada a mais."""
    await db.commit()
    _, faltando = await instalar(_db.engine, TEST_SCHEMA)
    assert "financeiro_consorcio" not in faltando
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    a = await _criar(client)
    b = await _criar(client)
    d = await _criar(client)

    # Hoje (uma linha): o DELETE.
    marco = await _ultimo_id(db)
    assert (await client.delete(f"{BASE}/{a}")).status_code == 204
    de_uma = await _exclusoes(db, marco)
    assert Counter(x.tabela for x in de_uma) == Counter({"financeiro_consorcio": 1})
    assert {x.ator_id for x in de_uma} == {eu.id}
    assert [x.antes["obs"] for x in de_uma] == [MARCA]

    # As marcadas: a 1ª já saiu (recusada, rollback); as duas seguintes passam.
    marco = await _ultimo_id(db)
    r = await client.post(URL, json={"ids": [a, b, d]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [b, d]
    assert r.json()["recusados"] == [{"id": a, "nome": a, "motivo": SUMIU}]
    novas = await _exclusoes(db, marco)
    assert Counter(x.tabela for x in novas) == Counter({"financeiro_consorcio": 2}), (
        "um registro por linha, o mesmo da exclusão de uma"
    )
    assert {x.ator_id for x in novas} == {eu.id}
    assert sorted(x.registro_id for x in novas) == sorted([b, d])
    assert {x.antes["obs"] for x in novas} == {MARCA}
