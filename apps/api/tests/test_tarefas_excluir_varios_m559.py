"""M-559 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Configurações › Tarefas
exclui as tarefas MARCADAS de uma vez — POST /api/tarefas/excluir-varios (contrato em
app/services/excluir_varios.py). O "deletar" saiu da janela da tarefa; o DELETE de hoje continua.

Cada tarefa passa pela MESMA exclusão do DELETE de hoje (`_excluir_tarefa`), sem regra nova:
- só administrador (quem não é: 403 "admin_only" e nada sai — nem a tarefa da própria pessoa);
- a que não existe mais volta recusada ("Tarefa não encontrada (já tinha saído).") e não para as
  outras; a que dá erro no meio volta inteira (nada dela sai) e as outras seguem;
- até 1.000 de uma vez: 1.001 recusa todas sem apagar nenhuma;
- o "só conferir" (a mesma URL): a tela não tem detalhe por tarefa, então a rota recusa sem apagar;
- o Histórico registra cada tarefa como hoje registra a exclusão de uma (o gatilho da tabela
  `tarefas`), da pessoa, também a que passa depois de uma recusada.
Só tarefas criadas pelo próprio teste (banco de teste).
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.deps.auth import require_admin
from app.main import app
from app.models import HistoricoAlteracao, Tarefa, UserRole
from app.routers import tarefas as rota_tarefas
from app.security.jwt import issue_session_token
from app.services.excluir_varios import LIMITE, MOTIVO_FALHA, MOTIVO_LIMITE, MOTIVO_SEM_CONFERENCIA

URL = "/api/tarefas/excluir-varios"
SUMIU = "Tarefa não encontrada (já tinha saído)."


async def _tarefas(db, responsavel, criador, *nomes: str) -> dict[str, Tarefa]:
    ts = {
        n: Tarefa(
            responsavel_id=responsavel.id,
            data_inicio=date(2026, 12, 6),
            tarefa=n,
            created_by=criador.id,
        )
        for n in nomes
    }
    db.add_all(ts.values())
    await db.commit()
    return ts


async def _ids_no_banco(db) -> set[str]:
    linhas = (
        (await db.execute(select(Tarefa.id).execution_options(populate_existing=True)))
        .scalars()
        .all()
    )
    return {str(i) for i in linhas}


async def _admin(make_user, auth_as):
    eu = await make_user(role=UserRole.ADMIN)
    auth_as(eu)
    app.dependency_overrides.pop(require_admin, None)  # a permissão de verdade
    return eu


# ─────────────────────────────────────────── excluir as marcadas


@pytest.mark.asyncio
async def test_exclui_so_as_marcadas_como_o_delete_de_hoje(db, client, make_user, auth_as):
    eu = await _admin(make_user, auth_as)
    pessoa = await make_user()
    t = await _tarefas(db, pessoa, eu, "TESTE padrão A", "TESTE padrão B", "TESTE padrão C")
    a, b, c = (str(t[n].id) for n in ("TESTE padrão A", "TESTE padrão B", "TESTE padrão C"))

    r = await client.post(URL, json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [a, b], "recusados": [], "notas": []}
    assert await _ids_no_banco(db) == {c}, "só as marcadas saem"

    # O DELETE de hoje (um por vez) continua igual: 204 e, de novo, 404 "tarefa_not_found".
    r = await client.delete(f"/api/tarefas/{c}")
    assert r.status_code == 204, r.text
    assert await _ids_no_banco(db) == set()
    r = await client.delete(f"/api/tarefas/{c}")
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "tarefa_not_found"}


@pytest.mark.asyncio
async def test_a_que_ja_saiu_e_recusada_e_as_outras_seguem(db, client, make_user, auth_as):
    eu = await _admin(make_user, auth_as)
    t = await _tarefas(db, eu, eu, "TESTE padrão A", "TESTE padrão B")
    a, b = str(t["TESTE padrão A"].id), str(t["TESTE padrão B"].id)
    sumida = str(uuid.uuid4())

    r = await client.post(URL, json={"ids": [sumida, a, "nao-e-id", b, a]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [a, b], "repetida conta uma vez"
    assert corpo["recusados"] == [
        {"id": sumida, "nome": sumida, "motivo": SUMIU},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": SUMIU},
    ]
    assert await _ids_no_banco(db) == set()


@pytest.mark.asyncio
async def test_tarefa_com_erro_no_meio_volta_inteira(db, client, make_user, auth_as, monkeypatch):
    """A B apaga e então quebra (erro inesperado): ela volta inteira (rollback), sai com a frase
    simples e o nome "tarefa · responsável"; A e C saem."""
    eu = await _admin(make_user, auth_as)
    pessoa = await make_user(email=f"joana-{uuid.uuid4().hex[:6]}@davinci-test.com")
    t = await _tarefas(db, pessoa, eu, "TESTE padrão A", "TESTE padrão B", "TESTE padrão C")
    a, b, c = (str(t[n].id) for n in ("TESTE padrão A", "TESTE padrão B", "TESTE padrão C"))
    original = rota_tarefas._excluir_tarefa

    async def quebra_na_b(session, tarefa_id):
        await original(session, tarefa_id)
        if str(tarefa_id) == b:
            raise RuntimeError("quebrou no meio")

    monkeypatch.setattr(rota_tarefas, "_excluir_tarefa", quebra_na_b)
    r = await client.post(URL, json={"ids": [a, b, c]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [a, c]
    assert corpo["recusados"] == [
        {"id": b, "nome": f"TESTE padrão B · {pessoa.email}", "motivo": MOTIVO_FALHA}
    ]
    assert await _ids_no_banco(db) == {b}, "a B não sai pela metade"


@pytest.mark.asyncio
@pytest.mark.parametrize("responsavel_e_ele", [False, True])
async def test_quem_nao_e_administrador_e_recusado(
    db, client, make_user, auth_as, responsavel_e_ele
):
    """Hoje só o administrador vê o "deletar" (e o DELETE exige administrador): quem não é, nem
    a tarefa dele mesmo exclui."""
    dono = await make_user(role=UserRole.ADMIN)
    pessoa = await make_user()
    t = await _tarefas(db, pessoa if responsavel_e_ele else dono, dono, "TESTE padrão D")
    d = str(t["TESTE padrão D"].id)
    auth_as(pessoa)
    assert require_admin not in app.dependency_overrides

    r = await client.post(URL, json={"ids": [d]})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "admin_only"
    r = await client.delete(f"/api/tarefas/{d}")
    assert r.status_code == 403, "o DELETE de hoje recusa do mesmo jeito"
    assert await _ids_no_banco(db) == {d}


@pytest.mark.asyncio
async def test_mil_e_uma_recusa_todas_sem_apagar(db, client, make_user, auth_as):
    eu = await _admin(make_user, auth_as)
    t = await _tarefas(db, eu, eu, "TESTE padrão A")
    a = str(t["TESTE padrão A"].id)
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


@pytest.mark.asyncio
async def test_so_conferir_nao_apaga(db, client, make_user, auth_as):
    """A consulta "só conferir" usa a MESMA URL. A tela não tem detalhe por tarefa: a rota recusa
    a consulta (a frase da peça) e nenhuma tarefa sai — nem com os ids em `confirmados`."""
    eu = await _admin(make_user, auth_as)
    t = await _tarefas(db, eu, eu, "TESTE padrão A", "TESTE padrão B")
    ids = [str(x.id) for x in t.values()]

    r = await client.post(URL, json={"ids": ids, "so_conferir": True, "confirmados": ids})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert await _ids_no_banco(db) == set(ids)


@pytest.mark.asyncio
async def test_lista_vazia_nao_faz_nada(db, client, make_user, auth_as):
    eu = await _admin(make_user, auth_as)
    t = await _tarefas(db, eu, eu, "TESTE padrão A")
    r = await client.post(URL, json={"ids": []})
    assert r.json() == {"excluidos": [], "recusados": [], "notas": []}
    assert await _ids_no_banco(db) == {str(t["TESTE padrão A"].id)}


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _exclusoes(db) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == "tarefas", HistoricoAlteracao.operacao == "D")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(q)).scalars().all()


@pytest.mark.asyncio
async def test_historico_registra_cada_tarefa_como_a_exclusao_de_uma(db, client, make_user):
    """Hoje a exclusão de uma tarefa fica no Histórico (o gatilho da tabela, com a pessoa). No
    lote, uma exclusão por tarefa, da pessoa (pelo login de verdade, não pelo `auth_as`) — também
    a que passa depois de uma recusada (a pessoa é relida depois do rollback)."""
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    t = await _tarefas(db, eu, eu, "TESTE padrão A", "TESTE padrão B", "TESTE padrão C")
    a, b, c = (str(t[n].id) for n in ("TESTE padrão A", "TESTE padrão B", "TESTE padrão C"))

    # Hoje (uma tarefa): o DELETE.
    assert (await client.delete(f"/api/tarefas/{a}")).status_code == 204
    de_uma = await _exclusoes(db)
    assert [x.registro_id for x in de_uma] == [a]
    assert de_uma[0].ator_id == eu.id
    assert de_uma[0].antes["tarefa"] == "TESTE padrão A"

    # As marcadas: a 1ª já saiu (recusada, rollback); as duas seguintes passam.
    r = await client.post(URL, json={"ids": [a, b, c]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [b, c]
    assert r.json()["recusados"] == [{"id": a, "nome": a, "motivo": SUMIU}]
    novas = (await _exclusoes(db))[1:]
    assert sorted(x.registro_id for x in novas) == sorted([b, c])
    assert {x.ator_id for x in novas} == {eu.id}
    assert {x.antes["tarefa"] for x in novas} == {"TESTE padrão B", "TESTE padrão C"}
