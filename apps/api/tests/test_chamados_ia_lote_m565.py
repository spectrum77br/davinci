"""M-565 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Chamados › IA de Chamado
(Manual) apaga, desativa e ativa as regras MARCADAS de uma vez — POST
/api/chamados/ia/regras/excluir-varios, /desativar-varios e /ativar-varios (contrato em
app/services/excluir_varios.py). Saíram da linha o "desativar", o lápis e a lixeira; o PATCH e o
DELETE de hoje continuam.

Cada regra passa pelo MESMO caminho de hoje, sem regra nova:
- a mesma permissão (editar chamados): quem só vê leva 403 e nada muda;
- a regra que não existe mais volta recusada ("Regra não encontrada (já foi excluída?).") e não
  para as outras; o erro no meio de uma volta inteira (nada dela muda) e as outras seguem;
- apagar = o DELETE de hoje; desativar/ativar = a gravação do PATCH {ativa} (ativa e quem mexeu);
  a que já está desativada é recusada com "já desativada" (no Ativar, "já ativa");
- a IA continua lendo só as ativas (o manual que vai a ela a cada passada);
- até 1.000 de uma vez: 1.001 recusa todas sem mexer em nenhuma;
- o "só conferir" (a mesma URL): sem detalhe por regra, a rota recusa sem apagar nem desativar;
- o Histórico registra cada regra como hoje (o gatilho da tabela `chamados_ia_regras`), da pessoa.
Só regras criadas pelo próprio teste ("TESTE PADRÃO, nunca aplicar" / "nada"), no banco de teste.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import ChamadoCerebro, ChamadoIaRegra, HistoricoAlteracao, UserRole
from app.routers import chamados_ia as rota
from app.security.jwt import issue_session_token
from app.services.excluir_varios import LIMITE, MOTIVO_FALHA, MOTIVO_LIMITE, MOTIVO_SEM_CONFERENCIA

pytestmark = pytest.mark.asyncio

BASE = "/api/chamados/ia/regras"
SUMIU = "Regra não encontrada (já foi excluída?)."
QUANDO = "TESTE PADRÃO, nunca aplicar"
_HERMES = "cerebro_hermes_m565"  # noqa: S105


def _quem_edita() -> dict:
    total = {"view": True, "edit": True, "delete": True}
    return {"chamados": total, "chamados_ia": total}  # a IA tem a caixinha dela (16/12/2026)


async def _regras(db, *nomes: str, ativa: bool = True) -> dict[str, str]:
    """Regras de teste ("T1"…): Quando "TESTE PADRÃO, nunca aplicar · T1", Faça "nada"."""
    rs = {n: ChamadoIaRegra(quando=f"{QUANDO} · {n}", faca="nada", ativa=ativa) for n in nomes}
    db.add_all(rs.values())
    await db.commit()
    return {n: str(r.id) for n, r in rs.items()}


async def _no_banco(db) -> dict[str, bool]:
    """id → ativa, relido do banco."""
    linhas = (
        await db.execute(
            select(ChamadoIaRegra.id, ChamadoIaRegra.ativa).execution_options(
                populate_existing=True
            )
        )
    ).all()
    return {str(i): a for i, a in linhas}


@pytest.fixture
async def eu(make_user, auth_as):
    u = await make_user(permissions=_quem_edita())
    auth_as(u)
    return u


# ─────────────────────────────────────────── apagar as marcadas


async def test_apaga_so_as_marcadas_como_o_delete_de_hoje(db, client, eu):
    t = await _regras(db, "T1", "T2", "T3")
    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [t["T1"], t["T2"]]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [t["T1"], t["T2"]], "recusados": [], "notas": []}
    assert await _no_banco(db) == {t["T3"]: True}, "só as marcadas saem"

    # O DELETE de hoje (uma por vez) continua igual: 204 e, de novo, 404 "regra_nao_encontrada".
    assert (await client.delete(f"{BASE}/{t['T3']}")).status_code == 204
    assert await _no_banco(db) == {}
    r = await client.delete(f"{BASE}/{t['T3']}")
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "regra_nao_encontrada"}


async def test_a_que_ja_saiu_e_recusada_e_as_outras_seguem(db, client, eu):
    t = await _regras(db, "T1", "T2")
    sumida = str(uuid.uuid4())
    r = await client.post(
        f"{BASE}/excluir-varios", json={"ids": [sumida, t["T1"], "nao-e-id", t["T2"], t["T1"]]}
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [t["T1"], t["T2"]], "repetida conta uma vez"
    assert corpo["recusados"] == [
        {"id": sumida, "nome": sumida, "motivo": SUMIU},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": SUMIU},
    ]
    assert await _no_banco(db) == {}


async def test_erro_inesperado_numa_regra_nao_para_as_outras(db, client, eu, monkeypatch):
    """A T2 quebra antes de apagar: volta recusada com a frase simples e o "quando" resumido; T1 e
    T3 saem."""
    t = await _regras(db, "T1", "T2", "T3")
    original = rota._regra

    async def quebra_na_t2(session, regra_id):
        if str(regra_id) == t["T2"]:
            raise RuntimeError("quebrou")
        return await original(session, regra_id)

    monkeypatch.setattr(rota, "_regra", quebra_na_t2)
    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [t["T1"], t["T2"], t["T3"]]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [t["T1"], t["T3"]]
    assert corpo["recusados"] == [{"id": t["T2"], "nome": f"{QUANDO} · T2", "motivo": MOTIVO_FALHA}]
    assert await _no_banco(db) == {t["T2"]: True}


# ─────────────────────────────────────────── desativar e ativar as marcadas


async def test_desativa_e_ativa_as_marcadas_como_o_botao_de_hoje(db, client, eu):
    hermes = ChamadoCerebro(
        nome="IA de Chamado", token_hash=hashlib.sha256(_HERMES.encode()).hexdigest(), ligada=True
    )
    db.add(hermes)
    await db.commit()
    t = await _regras(db, "T1", "T2")
    t3 = await _regras(db, "T3", ativa=False)
    t.update(t3)

    async def manual_da_ia() -> list[str]:
        r = await client.post(
            "/api/chamados/agent/cerebro", headers={"X-Agent-Token": _HERMES}, json={}
        )
        assert r.status_code == 200, r.text
        # (T1 e T2 nascem na mesma transação: mesma hora de criação, a ordem entre elas varia)
        return sorted(x["quando"] for x in r.json()["regras"])

    assert await manual_da_ia() == [f"{QUANDO} · T1", f"{QUANDO} · T2"]

    # Desativar T1 e T3 (já desativada): T1 desativa; T3 recusada "já desativada"; T2 nem é tocada.
    r = await client.post(f"{BASE}/desativar-varios", json={"ids": [t["T1"], t["T3"]]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "desativados": [t["T1"]],
        "recusados": [{"id": t["T3"], "nome": f"{QUANDO} · T3", "motivo": "já desativada"}],
        "notas": [],
    }
    assert await _no_banco(db) == {t["T1"]: False, t["T2"]: True, t["T3"]: False}
    regra = await db.get(ChamadoIaRegra, uuid.UUID(t["T1"]), populate_existing=True)
    assert regra.updated_by == eu.id, "quem mexeu, como o PATCH de hoje"
    # A desativada continua na aba (na lista, com o "desativada"), e a IA não a lê mais.
    est = (await client.get("/api/chamados/ia")).json()
    assert {x["id"]: x["ativa"] for x in est["regras"]} == {
        t["T1"]: False,
        t["T2"]: True,
        t["T3"]: False,
    }
    assert await manual_da_ia() == [f"{QUANDO} · T2"]

    # Ativar (o "ativar" de hoje) as marcadas desativadas; a já ativa é recusada.
    r = await client.post(f"{BASE}/ativar-varios", json={"ids": [t["T1"], t["T3"], t["T2"]]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "ativados": [t["T1"], t["T3"]],
        "recusados": [{"id": t["T2"], "nome": f"{QUANDO} · T2", "motivo": "já ativa"}],
        "notas": [],
    }
    assert await _no_banco(db) == {t["T1"]: True, t["T2"]: True, t["T3"]: True}
    assert await manual_da_ia() == [f"{QUANDO} · T1", f"{QUANDO} · T2", f"{QUANDO} · T3"]

    # A que não existe mais, nos dois: recusada com a frase da tela.
    sumida = str(uuid.uuid4())
    for acao, chave in (("desativar-varios", "desativados"), ("ativar-varios", "ativados")):
        r = await client.post(f"{BASE}/{acao}", json={"ids": [sumida]})
        assert r.json() == {
            chave: [],
            "recusados": [{"id": sumida, "nome": sumida, "motivo": SUMIU}],
            "notas": [],
        }


async def test_erro_no_meio_do_desativar_volta_inteira(db, client, eu, monkeypatch):
    """A T2 é desativada e então quebra: o rollback a devolve ativa; T1 e T3 desativam."""
    t = await _regras(db, "T1", "T2", "T3")
    original = rota._ativa_do_lote

    async def quebra_na_t2(session, regra_id, ativa, user):
        await original(session, regra_id, ativa, user)
        if str(regra_id) == t["T2"]:
            raise RuntimeError("quebrou no meio")

    monkeypatch.setattr(rota, "_ativa_do_lote", quebra_na_t2)
    r = await client.post(f"{BASE}/desativar-varios", json={"ids": [t["T1"], t["T2"], t["T3"]]})
    assert r.status_code == 200, r.text
    assert r.json()["desativados"] == [t["T1"], t["T3"]]
    assert r.json()["recusados"] == [
        {"id": t["T2"], "nome": f"{QUANDO} · T2", "motivo": MOTIVO_FALHA}
    ]
    assert await _no_banco(db) == {t["T1"]: False, t["T2"]: True, t["T3"]: False}


# ─────────────────────────────────────────── permissão, limite e "só conferir"


async def test_quem_so_ve_chamados_e_recusado(db, client, make_user, auth_as):
    """Hoje só quem edita chamados vê o desativar/lápis/lixeira (e o PATCH/DELETE exigem): quem só
    vê leva 403 nas três rotas e nada muda."""
    t = await _regras(db, "T1")
    t.update(await _regras(db, "T2", ativa=False))
    auth_as(await make_user(permissions={"chamados_ia": {"view": True, "edit": False}}))
    for acao, ids in (
        ("excluir-varios", [t["T1"], t["T2"]]),
        ("desativar-varios", [t["T1"]]),
        ("ativar-varios", [t["T2"]]),
    ):
        r = await client.post(f"{BASE}/{acao}", json={"ids": ids})
        assert r.status_code == 403, (acao, r.text)
        assert r.json()["detail"]["code"] == "forbidden"
    assert (await client.delete(f"{BASE}/{t['T1']}")).status_code == 403, "o DELETE de hoje igual"
    assert await _no_banco(db) == {t["T1"]: True, t["T2"]: False}


async def test_mil_e_uma_recusa_todas_sem_mexer(db, client, eu):
    t = await _regras(db, "T1")
    ids = [t["T1"], *(str(uuid.uuid4()) for _ in range(LIMITE))]
    for acao in ("excluir-varios", "desativar-varios"):
        r = await client.post(f"{BASE}/{acao}", json={"ids": ids})
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert next(v for k, v in corpo.items() if k not in ("recusados", "notas")) == []
        assert len(corpo["recusados"]) == LIMITE + 1
        assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _no_banco(db) == {t["T1"]: True}

    # Mil cabem: a de verdade sai, as que não existem voltam recusadas.
    r = await client.post(f"{BASE}/excluir-varios", json={"ids": ids[:LIMITE]})
    assert r.json()["excluidos"] == [t["T1"]]
    assert len(r.json()["recusados"]) == LIMITE - 1


async def test_so_conferir_nao_apaga_nem_desativa(db, client, eu):
    """A tela não tem detalhe por regra (Excluir liga logo): o "só conferir" na mesma URL é
    recusado e nenhuma regra muda — nem com os ids em `confirmados`."""
    t = await _regras(db, "T1", "T2")
    ids = list(t.values())
    for acao in ("excluir-varios", "desativar-varios", "ativar-varios"):
        r = await client.post(
            f"{BASE}/{acao}", json={"ids": ids, "so_conferir": True, "confirmados": ids}
        )
        assert r.status_code == 400, (acao, r.text)
        assert r.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert await _no_banco(db) == {t["T1"]: True, t["T2"]: True}


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _historico(db, operacao: str) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(
            HistoricoAlteracao.tabela == "chamados_ia_regras",
            HistoricoAlteracao.operacao == operacao,
        )
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(q)).scalars().all()


async def test_historico_registra_cada_regra_como_hoje(db, client, make_user):
    """Hoje apagar e desativar uma regra ficam no Histórico (o gatilho da tabela, com a pessoa). No
    lote, um registro por regra, da pessoa (pelo login de verdade) — também a que passa depois de
    uma recusada (a pessoa é relida depois do rollback)."""
    pessoa = await make_user(role=UserRole.ADMIN)
    _logar(client, pessoa)
    t = await _regras(db, "T1", "T2", "T3", "T4", "T5")

    # Hoje (uma regra): o DELETE e o PATCH {ativa: false}.
    assert (await client.delete(f"{BASE}/{t['T1']}")).status_code == 204
    r = await client.patch(f"{BASE}/{t['T2']}", json={"ativa": False})
    assert r.status_code == 200, r.text
    apagadas = await _historico(db, "D")
    assert [x.registro_id for x in apagadas] == [t["T1"]]
    assert apagadas[0].ator_id == pessoa.id
    mudadas = await _historico(db, "U")
    assert [x.registro_id for x in mudadas] == [t["T2"]]
    assert mudadas[0].ator_id == pessoa.id

    # As marcadas: a 1ª já saiu (recusada, rollback); as duas seguintes passam.
    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [t["T1"], t["T3"], t["T4"]]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [t["T3"], t["T4"]]
    assert r.json()["recusados"] == [{"id": t["T1"], "nome": t["T1"], "motivo": SUMIU}]
    novas = (await _historico(db, "D"))[1:]
    assert sorted(x.registro_id for x in novas) == sorted([t["T3"], t["T4"]])
    assert {x.ator_id for x in novas} == {pessoa.id}
    assert {x.antes["quando"] for x in novas} == {f"{QUANDO} · T3", f"{QUANDO} · T4"}

    # Desativar: a T2 (já desativada) recusada; a T5 registrada como o PATCH de hoje.
    r = await client.post(f"{BASE}/desativar-varios", json={"ids": [t["T2"], t["T5"]]})
    assert r.json()["desativados"] == [t["T5"]]
    novas = (await _historico(db, "U"))[1:]
    assert [x.registro_id for x in novas] == [t["T5"]]
    assert novas[0].ator_id == pessoa.id
    assert novas[0].antes["ativa"] is True and novas[0].depois["ativa"] is False
