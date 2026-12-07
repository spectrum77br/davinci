"""M-560 (06/12/2026, pedido do dono; regra 18, a peça da M-550): Logística › Status remove as
regras MARCADAS de uma vez — POST /api/logistica/status/excluir-varios (contrato em
app/services/excluir_varios.py).

Cada regra passa pela MESMA remoção do DELETE de hoje (`_remover_regra_status`):
- a mesma permissão (logistica:edit): quem só vê a Logística (ou nem isso) é recusado por inteiro
  e nada muda; quem edita sem ser administrador remove, como hoje;
- a regra tem que existir na aba Status: a que já saiu, o id de outra coisa (um caso) e o id
  estragado são recusados com o motivo, sem parar as outras;
- cada regra sai inteira (com as imagens dela) ou não sai: a que cai no meio volta inteira;
- a regra que casa com um caso sai como hoje: a remoção de hoje NÃO confere uso (nenhuma trava
  nova); o caso volta a ficar sem regra, como depois do DELETE de uma;
- até 1.000 de uma vez: 1.001 recusa todas sem mexer em nenhuma;
- o "só conferir" (a mesma URL): sem detalhe por regra, a rota recusa sem ler nem gravar nada;
- o Histórico registra cada regra como registra a remoção de uma hoje (o gatilho da tabela),
  também a que passa depois de uma recusada.
Só regras e casos criados pelo próprio teste ("TESTE-XYZ-…", banco de teste).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import HistoricoAlteracao, LogisticaStatus, LogisticaStatusAnexo, UserRole
from app.routers import logistica as rota_logistica
from app.security.jwt import issue_session_token
from app.services import logistica_rules
from app.services.excluir_varios import (
    LIMITE,
    MOTIVO_FALHA,
    MOTIVO_LIMITE,
    MOTIVO_SEM_CONFERENCIA,
)

URL = "/api/logistica/status/excluir-varios"
NAO_ENCONTRADA = "Regra não encontrada (já foi removida?)."
EDITA = {"logistica": {"view": True, "edit": True}}
SO_VE = {"logistica": {"view": True}}


async def _regras(db, *nomes: str, plataforma: str | None = "Shopee") -> dict[str, LogisticaStatus]:
    """As regras de teste (Alterar status, mensagens vazias; Monitorar e Abrir chamado = Não), a
    primeira com uma imagem anexada."""
    regras = {
        n: LogisticaStatus(
            plataforma=plataforma, status_plataforma=n, monitoramento=False, abrir_chamado=False
        )
        for n in nomes
    }
    db.add_all(regras.values())
    await db.flush()
    db.add(
        LogisticaStatusAnexo(
            status_id=regras[nomes[0]].id,
            filename="teste.png",
            content_type="image/png",
            size_bytes=1,
            blob=b"x",
        )
    )
    await db.commit()
    return regras


async def _ids_que_ficaram(db) -> set[str]:
    linhas = (
        (await db.execute(select(LogisticaStatus.id).execution_options(populate_existing=True)))
        .scalars()
        .all()
    )
    return {str(i) for i in linhas}


async def _anexos(db) -> list[str]:
    linhas = (
        (
            await db.execute(
                select(LogisticaStatusAnexo.status_id).execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    return [str(i) for i in linhas]


async def _foto(db):
    """Tudo o que a remoção mexe: nada pode mudar quando a rota recusa."""
    return {
        m.__name__: (
            await db.execute(
                select(*m.__table__.columns).order_by(*m.__table__.primary_key.columns)
            )
        ).all()
        for m in (LogisticaStatus, LogisticaStatusAnexo)
    }


# ─────────────────────────────────────────── remover as marcadas


@pytest.mark.asyncio
async def test_remove_as_marcadas_como_o_delete_de_hoje(db, client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await _regras(db, "TESTE-XYZ-1", "TESTE-XYZ-2", "TESTE-XYZ-3")
    x1, x2, x3 = (str(r[n].id) for n in ("TESTE-XYZ-1", "TESTE-XYZ-2", "TESTE-XYZ-3"))

    resp = await client.post(URL, json={"ids": [x1, x2]})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"excluidos": [x1, x2], "recusados": [], "notas": []}

    assert await _ids_que_ficaram(db) == {x3}, "só as marcadas saem"
    assert await _anexos(db) == [], "a imagem da regra sai junto, como no DELETE"
    lista = {s["id"] for s in (await client.get("/api/logistica/status")).json()}
    assert lista == {x3}


@pytest.mark.asyncio
async def test_quem_edita_sem_ser_administrador_remove_como_hoje(db, client, make_user, auth_as):
    """A permissão de hoje é logistica:edit, não "só administrador"."""
    auth_as(await make_user(permissions=EDITA))
    r = await _regras(db, "TESTE-XYZ-1", "TESTE-XYZ-2")
    x1, x2 = str(r["TESTE-XYZ-1"].id), str(r["TESTE-XYZ-2"].id)

    resp = await client.post(URL, json={"ids": [x1, x2]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["excluidos"] == [x1, x2]
    assert await _ids_que_ficaram(db) == set()


@pytest.mark.asyncio
async def test_regra_que_casa_com_caso_sai_como_hoje(db, client, make_user, auth_as):
    """A remoção de hoje não confere uso: a regra que casa com um caso (o caso de teste TESTE-0001,
    pedido inexistente, sem chamado) sai do mesmo jeito que pelo DELETE de uma, e o caso fica
    sem regra. A M-560 não cria trava de uso."""
    auth_as(await make_user(role=UserRole.ADMIN))
    meli = {"order_status": "paid"}
    chave = logistica_rules.assinatura_para("Mercado Livre", meli)
    assert chave, "a chave do caso de teste"
    r = await _regras(db, "TESTE-XYZ-1", plataforma="Mercado Livre")
    usada = LogisticaStatus(plataforma="Mercado Livre", status_plataforma=chave)
    db.add(usada)
    await db.commit()
    x1, x2 = str(r["TESTE-XYZ-1"].id), str(usada.id)
    caso = await client.post(
        "/api/logistica",
        json={"pedido_bling": "TESTE-0001", "plataforma": "Mercado Livre", "meli_status": meli},
    )
    assert caso.status_code == 201, caso.text
    caso_id = caso.json()["id"]

    def linha(lista):
        return next(c for c in lista if c["id"] == caso_id)

    antes = linha((await client.get("/api/logistica?plataforma=ml")).json())
    assert antes["acao_status_id"] == x2, "o caso casa com a regra (o 'em uso' do pedido)"

    resp = await client.post(URL, json={"ids": [x1, x2]})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"excluidos": [x1, x2], "recusados": [], "notas": []}
    depois = linha((await client.get("/api/logistica?plataforma=ml")).json())
    assert depois["acao_match"] is False and depois["acao_status_id"] is None
    assert (await client.delete(f"/api/logistica/{caso_id}")).status_code in (200, 204)


# ─────────────────────────────────────────── as travas por regra


@pytest.mark.asyncio
async def test_regra_que_ja_saiu_e_recusada_e_as_outras_seguem(db, client, make_user, auth_as):
    """A regra removida "em outra aba", um id que não existe, um id estragado e o id de um CASO
    (não é regra da aba Status) são recusados com o motivo; a outra marcada sai."""
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await _regras(db, "TESTE-XYZ-1", "TESTE-XYZ-2")
    x1, x2 = str(r["TESTE-XYZ-1"].id), str(r["TESTE-XYZ-2"].id)
    assert (await client.delete(f"/api/logistica/status/{x2}")).status_code == 204  # outra aba
    caso = await client.post("/api/logistica", json={"pedido_bling": "TESTE-0001"})
    caso_id = caso.json()["id"]
    sumida = str(uuid.uuid4())

    resp = await client.post(URL, json={"ids": [x2, x1, sumida, "abc", caso_id]})
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert corpo["excluidos"] == [x1]
    assert corpo["recusados"] == [
        {"id": x2, "nome": x2, "motivo": NAO_ENCONTRADA},
        {"id": sumida, "nome": sumida, "motivo": NAO_ENCONTRADA},
        {"id": "abc", "nome": "abc", "motivo": NAO_ENCONTRADA},
        {"id": caso_id, "nome": caso_id, "motivo": NAO_ENCONTRADA},
    ]
    assert await _ids_que_ficaram(db) == set()
    lista = {c["id"] for c in (await client.get("/api/logistica")).json()}
    assert caso_id in lista, "o caso não é mexido"
    assert (await client.delete(f"/api/logistica/{caso_id}")).status_code in (200, 204)


@pytest.mark.asyncio
async def test_regra_com_erro_no_meio_volta_inteira(db, client, make_user, auth_as, monkeypatch):
    """A regra que cai depois de começar a sair não fica pela metade (nem ela nem a imagem dela);
    a outra sai. A recusada tem o nome "Plataforma · Status plataforma" para a tela."""
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await _regras(db, "TESTE-XYZ-1", "TESTE-XYZ-2")
    x1, x2 = str(r["TESTE-XYZ-1"].id), str(r["TESTE-XYZ-2"].id)
    original = rota_logistica._remover_regra_status

    async def cai_na_1(session, status_id):
        await original(session, status_id)
        await session.flush()  # a regra e a imagem já saíram na transação…
        if str(status_id) == x1:
            raise RuntimeError("caiu no meio")  # …e caiu antes do commit

    monkeypatch.setattr(rota_logistica, "_remover_regra_status", cai_na_1)
    resp = await client.post(URL, json={"ids": [x1, x2]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["excluidos"] == [x2]
    assert resp.json()["recusados"] == [
        {"id": x1, "nome": "Shopee · TESTE-XYZ-1", "motivo": MOTIVO_FALHA}
    ]
    assert await _ids_que_ficaram(db) == {x1}, "a recusada continua"
    assert await _anexos(db) == [x1], "com a imagem dela"


@pytest.mark.asyncio
@pytest.mark.parametrize("permissoes", [SO_VE, {}])
async def test_sem_a_permissao_de_editar_e_recusado(db, client, make_user, auth_as, permissoes):
    """Quem só vê a Logística (ou nem isso) — e não é administrador — é recusado como no DELETE
    de hoje (403) e nenhuma regra muda."""
    r = await _regras(db, "TESTE-XYZ-1", "TESTE-XYZ-2")
    auth_as(await make_user(permissions=permissoes))
    antes = await _foto(db)

    resp = await client.post(URL, json={"ids": [str(x.id) for x in r.values()]})
    assert resp.status_code == 403, resp.text
    assert await _foto(db) == antes
    # O DELETE de hoje recusa do mesmo jeito.
    um = await client.delete(f"/api/logistica/status/{r['TESTE-XYZ-1'].id}")
    assert um.status_code == 403
    assert await _foto(db) == antes


@pytest.mark.asyncio
async def test_mil_e_uma_regras_recusa_todas_sem_mexer(db, client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await _regras(db, "TESTE-XYZ-1")
    ids = [str(r["TESTE-XYZ-1"].id), *(str(uuid.uuid4()) for _ in range(LIMITE))]
    antes = await _foto(db)

    resp = await client.post(URL, json={"ids": ids})
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert corpo["excluidos"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _foto(db) == antes


# ─────────────────────────────────────────── o "só conferir" nunca remove nada


@pytest.mark.asyncio
async def test_so_conferir_nao_remove_nada(db, client, make_user, auth_as):
    """A consulta "só conferir" usa a MESMA URL da remoção. A aba Status não tem detalhe por
    regra (a remoção de hoje não confere uso): a rota recusa a consulta (a frase da peça) e
    nenhuma regra nem imagem sai — nem com tudo "confirmado"."""
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await _regras(db, "TESTE-XYZ-1", "TESTE-XYZ-2")
    ids = [str(x.id) for x in r.values()]
    antes = await _foto(db)

    resp = await client.post(
        URL,
        json={
            "ids": ids,
            "so_conferir": True,
            "confirmados": ids,
            "vistos": dict.fromkeys(ids, "sem uso"),
        },
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert await _foto(db) == antes
    assert await _ids_que_ficaram(db) == set(ids), "nenhuma saiu"


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _remocoes(db) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == "logistica_status", HistoricoAlteracao.operacao == "D")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(q)).scalars().all()


@pytest.mark.asyncio
async def test_historico_registra_cada_regra_como_a_remocao_de_uma(db, client, make_user):
    """O Histórico de cada regra do lote é o mesmo da remoção de uma hoje: uma remoção por
    regra, da pessoa (pelo login de verdade, não pelo `auth_as`)."""
    eu = await make_user(permissions=EDITA)
    _logar(client, eu)
    r = await _regras(db, "TESTE-XYZ-1", "TESTE-XYZ-2", "TESTE-XYZ-3")
    x1, x2, x3 = (str(r[n].id) for n in ("TESTE-XYZ-1", "TESTE-XYZ-2", "TESTE-XYZ-3"))

    # Hoje (uma regra): a lixeira da linha.
    assert (await client.delete(f"/api/logistica/status/{x3}")).status_code == 204
    de_uma = await _remocoes(db)
    assert [x.registro_id for x in de_uma] == [x3]
    assert de_uma[0].ator_id == eu.id

    # As marcadas: as duas.
    resp = await client.post(URL, json={"ids": [x1, x2]})
    assert resp.json()["excluidos"] == [x1, x2]
    novas = (await _remocoes(db))[len(de_uma) :]
    assert sorted(x.registro_id for x in novas) == sorted([x1, x2])
    assert {x.ator_id for x in novas} == {eu.id}
    assert {x.antes["status_plataforma"] for x in novas} == {"TESTE-XYZ-1", "TESTE-XYZ-2"}


@pytest.mark.asyncio
async def test_recusada_no_comeco_nao_atrapalha_as_seguintes(db, client, make_user):
    """Pelo login de verdade (a pessoa lida na mesma sessão do lote): a 1ª marcada já tinha
    saído (recusada, rollback); as duas seguintes saem e o Histórico de cada uma é da pessoa."""
    eu = await make_user(permissions=EDITA)
    _logar(client, eu)
    r = await _regras(db, "TESTE-XYZ-1", "TESTE-XYZ-2")
    x1, x2 = str(r["TESTE-XYZ-1"].id), str(r["TESTE-XYZ-2"].id)
    sumida = str(uuid.uuid4())

    resp = await client.post(URL, json={"ids": [sumida, x1, x2]})
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert corpo["excluidos"] == [x1, x2]
    assert corpo["recusados"] == [{"id": sumida, "nome": sumida, "motivo": NAO_ENCONTRADA}]
    novas = [x for x in await _remocoes(db) if x.registro_id in (x1, x2)]
    assert sorted(x.registro_id for x in novas) == sorted([x1, x2])
    assert {x.ator_id for x in novas} == {eu.id}
