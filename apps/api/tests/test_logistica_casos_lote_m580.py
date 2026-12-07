"""M-580 (07/12/2026, pedido do dono; regra 18, a peça da M-550): Logística › Casos (abas Mercado
Livre, Shopee, Amazon, TikTok, Temu e Flex) remove do acompanhamento os casos MARCADOS de uma vez —
POST /api/logistica/excluir-varios (contrato em app/services/excluir_varios.py).

Cada caso passa pelas MESMAS conferências e pela MESMA remoção do DELETE de hoje (`_remover_caso`):
- a mesma permissão (logistica:edit; não há permissão própria de remover): quem só vê a Logística
  (ou nem isso) é recusado por inteiro e nada muda; quem edita sem ser administrador remove;
- o id tem que ser de um caso: o que já saiu, o id de outra coisa (uma regra da aba Status) e o id
  estragado são recusados com o motivo, sem parar os outros;
- a mesma cerca da equipe de hoje: o caso de outra equipe é recusado (sem revelar o nome) e fica;
- os mesmos efeitos: só a linha do acompanhamento sai (com o registro das mensagens ao comprador
  daquele caso, em cascata, como no DELETE); o pedido e o chamado da aba Chamados não mudam; o
  pedido vivo dos últimos 60 dias volta na próxima rodada da importação, sem as anotações;
- cada caso sai inteiro ou não sai: o que cai no meio volta inteiro;
- hoje não há trava de "em uso" nem confirmação extra por caso: nenhum caso é recusado por ter
  chamado (o chamado só aparece na janela, como detalhe);
- até 1.000 de uma vez: 1.001 recusa todos sem mexer em nenhum;
- o "só conferir" (a mesma URL) só lê: "com chamado N" ou "sem chamado" de cada caso; nunca remove;
- o Histórico registra cada caso como registra a remoção de um hoje (o gatilho da tabela), também
  o que passa depois de um recusado.
Só casos criados pelo próprio teste ("TESTE-0001"…, pedidos inexistentes; banco de teste).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import (
    BlingOrder,
    Chamado,
    HistoricoAlteracao,
    Logistica,
    LogisticaMensagemCliente,
    LogisticaStatus,
    SituacaoBling,
    StoreInfo,
    UserRole,
)
from app.routers import logistica as rota_logistica
from app.security.jwt import issue_session_token
from app.services import logistica_ingest
from app.services.excluir_varios import LIMITE, MOTIVO_FALHA, MOTIVO_LIMITE

URL = "/api/logistica/excluir-varios"
NAO_ENCONTRADO = "Caso não encontrado (já foi removido?)."
EDITA = {"logistica": {"view": True, "edit": True}}
SO_VE = {"logistica": {"view": True}}
DIA = date(2026, 12, 5)


async def _casos(db, *numeros: str, conta: str = "teste", **extra) -> dict[str, Logistica]:
    """Os casos de teste da aba Mercado Livre: Nº na plataforma = o número (pedido inexistente),
    sem chamado; o primeiro com uma mensagem ao comprador registrada (cai junto com o caso)."""
    casos = {
        n: Logistica(
            data=DIA,
            pedido_bling=f"B-{n}",
            pedido_marketplace=n,
            plataforma="Mercado Livre",
            conta=conta,
            meli_status={},
            **extra,
        )
        for n in numeros
    }
    db.add_all(casos.values())
    await db.flush()
    db.add(LogisticaMensagemCliente(logistica_id=casos[numeros[0]].id, evento="entregue"))
    await db.commit()
    return casos


async def _ids_que_ficaram(db) -> set[str]:
    linhas = (
        (await db.execute(select(Logistica.id).execution_options(populate_existing=True)))
        .scalars()
        .all()
    )
    return {str(i) for i in linhas}


async def _mensagens(db) -> list[str]:
    q = select(LogisticaMensagemCliente.logistica_id).execution_options(populate_existing=True)
    return [str(i) for i in (await db.execute(q)).scalars().all()]


async def _foto(db):
    """Tudo o que a remoção mexe (e o que ela não pode mexer): nada muda quando a rota recusa."""
    return {
        m.__name__: (
            await db.execute(
                select(*m.__table__.columns).order_by(*m.__table__.primary_key.columns)
            )
        ).all()
        for m in (Logistica, LogisticaMensagemCliente, Chamado, LogisticaStatus)
    }


# ─────────────────────────────────────────── remover os marcados


@pytest.mark.asyncio
async def test_remove_os_marcados_como_o_delete_de_hoje(db, client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    c = await _casos(db, "TESTE-0001", "TESTE-0002", "TESTE-0003")
    x1, x2, x3 = (str(c[n].id) for n in ("TESTE-0001", "TESTE-0002", "TESTE-0003"))

    resp = await client.post(URL, json={"ids": [x1, x2]})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"excluidos": [x1, x2], "recusados": [], "notas": []}

    assert await _ids_que_ficaram(db) == {x3}, "só os marcados saem"
    assert await _mensagens(db) == [], "o registro das mensagens do caso sai junto, como no DELETE"
    lista = {x["id"] for x in (await client.get("/api/logistica?plataforma=ml")).json()}
    assert lista == {x3}


@pytest.mark.asyncio
async def test_quem_edita_sem_ser_administrador_remove_como_hoje(db, client, make_user, auth_as):
    """A permissão de hoje é logistica:edit (a mesma do novo caso), não "só administrador"."""
    auth_as(await make_user(permissions=EDITA))
    c = await _casos(db, "TESTE-0001", "TESTE-0002")
    x1, x2 = str(c["TESTE-0001"].id), str(c["TESTE-0002"].id)

    resp = await client.post(URL, json={"ids": [x1, x2]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["excluidos"] == [x1, x2]
    assert await _ids_que_ficaram(db) == set()


@pytest.mark.asyncio
async def test_pedido_e_chamado_nao_mudam(db, client, make_user, auth_as):
    """O caso com chamado sai como pelo DELETE de hoje (nenhuma trava de "em uso"): o chamado da
    aba Chamados e o pedido do cliente ficam como estavam."""
    auth_as(await make_user(role=UserRole.ADMIN))
    c = await _casos(db, "TESTE-0001", chamado="PROT-1")
    x1 = str(c["TESTE-0001"].id)
    db.add_all(
        [
            Chamado(pedido_bling="B-TESTE-0001", origem="logistica", chamado="777"),
            BlingOrder(numero="B-TESTE-0001", numeroloja="TESTE-0001", loja="loja-teste"),
        ]
    )
    await db.commit()
    antes = {k: v for k, v in (await _foto(db)).items() if k == "Chamado"}
    pedido_antes = (
        await db.execute(select(BlingOrder.numero, BlingOrder.numeroloja, BlingOrder.loja))
    ).all()

    resp = await client.post(URL, json={"ids": [x1]})
    assert resp.json() == {"excluidos": [x1], "recusados": [], "notas": []}
    assert await _ids_que_ficaram(db) == set()
    assert {k: v for k, v in (await _foto(db)).items() if k == "Chamado"} == antes
    pedido_depois = (
        await db.execute(select(BlingOrder.numero, BlingOrder.numeroloja, BlingOrder.loja))
    ).all()
    assert pedido_depois == pedido_antes


# ─────────────────────────────────────────── as travas por caso


@pytest.mark.asyncio
async def test_caso_que_ja_saiu_e_recusado_e_os_outros_seguem(db, client, make_user, auth_as):
    """O caso removido "em outra aba", um id que não existe, um id estragado e o id de uma REGRA da
    aba Status (não é caso) são recusados com o motivo; o outro marcado sai."""
    auth_as(await make_user(role=UserRole.ADMIN))
    c = await _casos(db, "TESTE-0001", "TESTE-0002")
    x1, x2 = str(c["TESTE-0001"].id), str(c["TESTE-0002"].id)
    assert (await client.delete(f"/api/logistica/{x2}")).status_code == 204  # outra aba
    regra = LogisticaStatus(plataforma="Shopee", status_plataforma="TESTE-XYZ-1")
    db.add(regra)
    await db.commit()
    regra_id = str(regra.id)
    sumido = str(uuid.uuid4())

    resp = await client.post(URL, json={"ids": [x2, x1, sumido, "abc", regra_id]})
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert corpo["excluidos"] == [x1]
    assert corpo["recusados"] == [
        {"id": x2, "nome": x2, "motivo": NAO_ENCONTRADO},
        {"id": sumido, "nome": sumido, "motivo": NAO_ENCONTRADO},
        {"id": "abc", "nome": "abc", "motivo": NAO_ENCONTRADO},
        {"id": regra_id, "nome": regra_id, "motivo": NAO_ENCONTRADO},
    ]
    assert await _ids_que_ficaram(db) == set()
    regras = {r["id"] for r in (await client.get("/api/logistica/status")).json()}
    assert regra_id in regras, "a regra não é mexida"


@pytest.mark.asyncio
async def test_caso_com_erro_no_meio_volta_inteiro(db, client, make_user, auth_as, monkeypatch):
    """O caso que cai depois de começar a sair não fica pela metade (nem ele nem o registro das
    mensagens dele); o outro sai. O recusado tem o nome "data · Nº · conta" para a tela."""
    auth_as(await make_user(role=UserRole.ADMIN))
    c = await _casos(db, "TESTE-0001", "TESTE-0002")
    x1, x2 = str(c["TESTE-0001"].id), str(c["TESTE-0002"].id)
    original = rota_logistica._remover_caso

    async def cai_no_1(session, logistica_id):
        await original(session, logistica_id)
        await session.flush()  # o caso e a mensagem dele já saíram na transação…
        if str(logistica_id) == x1:
            raise RuntimeError("caiu no meio")  # …e caiu antes do commit

    monkeypatch.setattr(rota_logistica, "_remover_caso", cai_no_1)
    resp = await client.post(URL, json={"ids": [x1, x2]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["excluidos"] == [x2]
    assert resp.json()["recusados"] == [
        {"id": x1, "nome": "05/12/2026 · TESTE-0001 · teste", "motivo": MOTIVO_FALHA}
    ]
    assert await _ids_que_ficaram(db) == {x1}, "o recusado continua"
    assert await _mensagens(db) == [x1], "com o registro das mensagens dele"


@pytest.mark.asyncio
@pytest.mark.parametrize("permissoes", [SO_VE, {}])
async def test_sem_a_permissao_de_editar_e_recusado(db, client, make_user, auth_as, permissoes):
    """Quem só vê a Logística (ou nem isso) — e não é administrador — é recusado como no DELETE
    de hoje (403) e nenhum caso muda; o só conferir também."""
    c = await _casos(db, "TESTE-0001", "TESTE-0002")
    auth_as(await make_user(permissions=permissoes))
    antes = await _foto(db)
    ids = [str(x.id) for x in c.values()]

    resp = await client.post(URL, json={"ids": ids})
    assert resp.status_code == 403, resp.text
    resp = await client.post(URL, json={"ids": ids, "so_conferir": True})
    assert resp.status_code == 403, resp.text
    assert await _foto(db) == antes
    # O DELETE de hoje recusa do mesmo jeito.
    um = await client.delete(f"/api/logistica/{c['TESTE-0001'].id}")
    assert um.status_code == 403
    assert await _foto(db) == antes


@pytest.mark.asyncio
async def test_mil_e_um_casos_recusa_todos_sem_mexer(db, client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    c = await _casos(db, "TESTE-0001")
    ids = [str(c["TESTE-0001"].id), *(str(uuid.uuid4()) for _ in range(LIMITE))]
    antes = await _foto(db)

    resp = await client.post(URL, json={"ids": ids})
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert corpo["excluidos"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _foto(db) == antes


# ─────────────────────────────────────────── a cerca da equipe, como no DELETE de hoje


async def _duas_equipes(db, make_user):
    """Uma loja e um caso de cada equipe (Londres 101 pela conta, Israel 102 pelo pedido)."""
    dono = await make_user(role=UserRole.ADMIN)
    db.add_all(
        [
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name="vortan",
                bling_store_id="b-lon",
                sales_team=101,
            ),
            StoreInfo(
                user_id=dono.id,
                platform="ml",
                account_name="atv",
                bling_store_id="b-isr",
                sales_team=102,
            ),
            BlingOrder(numero="910102", numeroloja="MKT-ISR", loja="b-isr"),
        ]
    )
    lon = Logistica(
        data=DIA,
        pedido_bling="910101",
        pedido_marketplace="MKT-LON",
        plataforma="Shopee",
        conta="vortan",
    )
    isr = Logistica(
        data=DIA,
        pedido_bling="910102",
        pedido_marketplace="MKT-ISR",
        plataforma="Mercado Livre",
        conta="atv",
    )
    db.add_all([lon, isr])
    await db.commit()
    return str(lon.id), str(isr.id)


@pytest.mark.asyncio
async def test_caso_de_outra_equipe_e_recusado_sem_revelar(db, client, make_user, auth_as):
    """Quem é da equipe Londres não remove o caso da Israel (o DELETE de hoje é 404 para ele): o
    caso fica, a recusa não mostra o nome (só o id) e o da própria equipe sai."""
    lon, isr = await _duas_equipes(db, make_user)
    eu = await make_user(permissions=EDITA)
    eu.sales_teams = [101]
    await db.commit()
    auth_as(eu)
    assert (await client.delete(f"/api/logistica/{isr}")).status_code == 404  # hoje

    conf = await client.post(URL, json={"ids": [isr, lon], "so_conferir": True})
    assert conf.status_code == 200, conf.text
    assert conf.json() == {
        "detalhes": {lon: "sem chamado"},
        "recusados": [{"id": isr, "nome": isr, "motivo": NAO_ENCONTRADO}],
    }

    resp = await client.post(URL, json={"ids": [isr, lon]})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "excluidos": [lon],
        "recusados": [{"id": isr, "nome": isr, "motivo": NAO_ENCONTRADO}],
        "notas": [],
    }
    assert await _ids_que_ficaram(db) == {isr}


# ─────────────────────────────────────────── o "só conferir" nunca remove nada


@pytest.mark.asyncio
async def test_so_conferir_mostra_o_chamado_e_nao_remove_nada(db, client, make_user, auth_as):
    """A consulta "só conferir" usa a MESMA URL da remoção e só lê: o chamado ligado a cada caso
    (o protocolo do caso; sem ele, o do chamado da aba Chamados do mesmo pedido) ou "sem chamado";
    o que não existe vem recusado com o motivo. Nenhum caso sai — nem com tudo "confirmado"."""
    auth_as(await make_user(role=UserRole.ADMIN))
    c = await _casos(db, "TESTE-0001", "TESTE-0002", "TESTE-0003", "TESTE-0004")
    c["TESTE-0001"].chamado = "PROT-1"
    db.add_all(
        [
            Chamado(pedido_bling="B-TESTE-0002", origem="logistica", chamado="777"),
            Chamado(pedido_bling="B-TESTE-0004", origem="logistica", chamado=None),
        ]
    )
    await db.commit()
    x1, x2, x3, x4 = (str(c[f"TESTE-000{i}"].id) for i in range(1, 5))
    sumido = str(uuid.uuid4())
    ids = [x1, x2, x3, x4, sumido]
    antes = await _foto(db)

    resp = await client.post(
        URL,
        json={
            "ids": ids,
            "so_conferir": True,
            "confirmados": ids,
            "vistos": dict.fromkeys(ids, "sem chamado"),
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "detalhes": {
            x1: "com chamado PROT-1",
            x2: "com chamado 777",
            x3: "sem chamado",
            x4: "com chamado (sem número)",
        },
        "recusados": [{"id": sumido, "nome": sumido, "motivo": NAO_ENCONTRADO}],
    }
    assert await _foto(db) == antes
    assert await _ids_que_ficaram(db) == {x1, x2, x3, x4}, "nenhum saiu"


# ─────────────────────────────────────────── o pedido vivo volta, como depois do DELETE de hoje


@pytest.mark.asyncio
async def test_pedido_vivo_volta_na_proxima_rodada_sem_as_anotacoes(db, client, make_user, auth_as):
    """O que a janela diz sobre o pedido: o pedido dos últimos 60 dias que não está Cancelado,
    Resolvido ou Perdimento volta na próxima rodada da importação (sem as anotações do caso); o
    caso de teste (pedido inexistente) não volta."""
    dono = await make_user(role=UserRole.ADMIN)
    auth_as(dono)
    db.add(StoreInfo(user_id=dono.id, platform="ml", account_name="atlas", bling_store_id="9901"))
    if await db.get(SituacaoBling, 6) is None:
        db.add(SituacaoBling(id=6, nome="Em aberto"))
    db.add(
        BlingOrder(
            bling_id=99010,
            numero="990101",
            numeroloja="2000990101",
            loja="9901",
            situacao="6",
            data=datetime.now(UTC) - timedelta(days=3),
            item_index=0,
        )
    )
    await db.commit()
    await logistica_ingest._ingest_platform(db, "ml", 60)
    vivo = (
        await db.execute(select(Logistica).where(Logistica.pedido_bling == "990101"))
    ).scalar_one()
    vivo.observacao = "anotação do caso"
    await db.commit()
    teste = await _casos(db, "TESTE-0001")
    ids = [str(vivo.id), str(teste["TESTE-0001"].id)]

    resp = await client.post(URL, json={"ids": ids})
    assert resp.json()["excluidos"] == ids
    assert await _ids_que_ficaram(db) == set()

    assert await logistica_ingest._ingest_platform(db, "ml", 60) == 1
    de_volta = (
        (await db.execute(select(Logistica).execution_options(populate_existing=True)))
        .scalars()
        .all()
    )
    assert [(x.pedido_bling, x.observacao) for x in de_volta] == [("990101", None)]


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _remocoes(db) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == "logistica", HistoricoAlteracao.operacao == "D")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(q)).scalars().all()


@pytest.mark.asyncio
async def test_historico_registra_cada_caso_como_a_remocao_de_um(db, client, make_user):
    """O Histórico de cada caso do lote é o mesmo da remoção de um hoje: uma remoção por caso,
    da pessoa (pelo login de verdade, não pelo `auth_as`)."""
    eu = await make_user(permissions=EDITA)
    _logar(client, eu)
    c = await _casos(db, "TESTE-0001", "TESTE-0002", "TESTE-0003")
    x1, x2, x3 = (str(c[n].id) for n in ("TESTE-0001", "TESTE-0002", "TESTE-0003"))

    # Hoje (um caso): o "remover" da janela do caso.
    assert (await client.delete(f"/api/logistica/{x3}")).status_code == 204
    de_um = await _remocoes(db)
    assert [x.registro_id for x in de_um] == [x3]
    assert de_um[0].ator_id == eu.id

    # Os marcados: os dois.
    resp = await client.post(URL, json={"ids": [x1, x2]})
    assert resp.json()["excluidos"] == [x1, x2]
    novas = (await _remocoes(db))[len(de_um) :]
    assert sorted(x.registro_id for x in novas) == sorted([x1, x2])
    assert {x.ator_id for x in novas} == {eu.id}
    assert {x.antes["pedido_marketplace"] for x in novas} == {"TESTE-0001", "TESTE-0002"}


@pytest.mark.asyncio
async def test_recusado_no_comeco_nao_atrapalha_os_seguintes(db, client, make_user):
    """Pelo login de verdade (a pessoa lida na mesma sessão do lote): o 1º marcado já tinha saído
    (recusado, rollback); os dois seguintes saem e o Histórico de cada um é da pessoa."""
    eu = await make_user(permissions=EDITA)
    _logar(client, eu)
    c = await _casos(db, "TESTE-0001", "TESTE-0002")
    x1, x2 = str(c["TESTE-0001"].id), str(c["TESTE-0002"].id)
    sumido = str(uuid.uuid4())

    resp = await client.post(URL, json={"ids": [sumido, x1, x2]})
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert corpo["excluidos"] == [x1, x2]
    assert corpo["recusados"] == [{"id": sumido, "nome": sumido, "motivo": NAO_ENCONTRADO}]
    novas = [x for x in await _remocoes(db) if x.registro_id in (x1, x2)]
    assert sorted(x.registro_id for x in novas) == sorted([x1, x2])
    assert {x.ator_id for x in novas} == {eu.id}
