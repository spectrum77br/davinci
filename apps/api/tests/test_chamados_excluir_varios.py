"""M-564 (06/12/2026, pedido do dono, regra 18): Chamados sem a lixeira no Raio-X e na
conversa; a aba usa a peça comum de seleção (M-550) e a janela junta os marcados por
pedido. A rota nova POST /api/chamados/excluir-varios:

- `so_conferir`: a prévia de hoje de cada chamado marcado (só lê);
- senão: UMA linha da janela — os chamados de um pedido (ou um chamado sem pedido), a
  nova situação e os lançamentos marcados. Cada chamado passa pelas MESMAS travas da
  lixeira de hoje antes de qualquer efeito; a situação troca uma vez por pedido e cada
  lançamento sai uma vez; se algo é recusado no meio, os chamados da linha ficam todos,
  com o mesmo motivo e os passos já feitos (nada é desfeito);
- a mesma permissão da lixeira de hoje (`chamados.delete`, não só administrador); até
  1.000 ids (acima, recusa todos sem tocar em nada).

Só linhas criadas e apagadas pelo próprio teste; o Bling e o estorno são dublês."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import BlingOrder, Chamado, ChamadoMensagem, Devolution
from app.services import devolution_stock_return as dsr
from app.services.excluir_varios import LIMITE, MOTIVO_LIMITE
from tests.test_chamados import _FakeBling, _seed_pedido
from tests.test_chamados_excluir import (
    PEDIDO,
    _existe,
    _perms,
    _seed_chamado,
    _seed_devolucao,
    _wire_bling,
)

pytestmark = pytest.mark.asyncio

URL = "/api/chamados/excluir-varios"
OUTRO = "294264"


async def _seed_outro_pedido(db, numero: str = OUTRO, bling_id: int = 123457) -> None:
    """Um segundo pedido no espelho (as situações já vêm do `_seed_pedido`)."""
    db.add(
        BlingOrder(
            id=uuid4(),
            numero=numero,
            numeroloja="2000099",
            bling_id=bling_id,
            situacao="83960",
            loja="55",
            data=datetime(2026, 9, 2, 12, 0, tzinfo=UTC),
            item_index=0,
            item_codigo="a001",
            item_descricao="embalagem",
            item_quantidade=1,
        )
    )
    await db.commit()


def _linha(chs, *, situacao=None, devolucoes=(), confirmados=None) -> dict:
    ids = [str(c.id) for c in chs]
    return {
        "ids": ids,
        "situacao": situacao,
        "devolucoes": [str(d.id) for d in devolucoes],
        "confirmados": ids if confirmados is None else confirmados,
    }


async def _mundo(db, user, monkeypatch):
    await _seed_pedido(db, user, numero=PEDIDO)
    fake = _FakeBling()
    _wire_bling(monkeypatch, fake)
    return fake


async def test_conferir_traz_a_previa_de_cada_um_e_nao_apaga_nada(
    client, make_user, auth_as, db, monkeypatch
):
    user = await make_user(permissions=_perms())
    auth_as(user)
    fake = await _mundo(db, user, monkeypatch)
    d1 = await _seed_devolucao(db, motivo="Não recebido")
    d2 = await _seed_devolucao(db, sku="a001", motivo="Item Incorreto")
    a = await _seed_chamado(db)
    b = await _seed_chamado(db)
    origem = await _seed_devolucao(db, pedido=None)
    sem = await _seed_chamado(db, pedido=None, origem_ref=str(origem.id))
    sumido = str(uuid4())

    r = await client.post(
        URL, json={"ids": [str(a.id), str(b.id), str(sem.id), sumido, "abc"], "so_conferir": True}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["detalhes"]) == {str(a.id), str(b.id), str(sem.id)}
    pa = body["detalhes"][str(a.id)]
    # a prévia de hoje: situação viva, obrigatória, lançamentos do pedido (marcados por padrão
    # os que abrem chamado)
    assert pa["pedido_bling"] == PEDIDO
    assert pa["status_bling_atual"] == "Problemas"
    assert pa["exige_situacao"] is True
    assert pa["pode_excluir_lancamentos"] is True
    assert [x["id"] for x in pa["lancamentos"]] == [str(d1.id), str(d2.id)]
    # o chamado de devolução mais velho do pedido foi substituído pelo mais novo: só a prévia
    # do novo pré-marca (a janela junta as duas na linha do pedido)
    assert [x["marcado_padrao"] for x in pa["lancamentos"]] == [False, False]
    pb = body["detalhes"][str(b.id)]
    assert [x["id"] for x in pb["lancamentos"]] == [str(d1.id), str(d2.id)]
    assert [x["marcado_padrao"] for x in pb["lancamentos"]] == [True, False]
    # chamado sem pedido: linha própria, sem situação nem lançamentos
    ps = body["detalhes"][str(sem.id)]
    assert ps["exige_situacao"] is False
    assert ps["lancamentos"] == []
    motivos = {x["id"]: x["motivo"] for x in body["recusados"]}
    assert motivos == {sumido: "Chamado não encontrado (já tinha saído).", "abc": "Não encontrado."}
    # o "só conferir" é a MESMA URL da exclusão: com a situação e os lançamentos no corpo, ele
    # continua só lendo (nunca troca a situação nem apaga)
    r = await client.post(
        URL,
        json={
            "ids": [str(a.id), str(sem.id)],
            "so_conferir": True,
            "situacao": "Resolvido",
            "devolucoes": [str(d1.id), str(d2.id)],
            "confirmados": [str(a.id), str(sem.id)],
        },
    )
    assert r.status_code == 200, r.text
    assert set(r.json()["detalhes"]) == {str(a.id), str(sem.id)}
    assert "excluidos" not in r.json()
    # só leu
    assert fake.situacao_set == []
    for row_id in (a.id, b.id, sem.id):
        assert await _existe(db, Chamado, row_id)
    for row_id in (d1.id, d2.id, origem.id):
        assert await _existe(db, Devolution, row_id)


async def test_linha_do_pedido_troca_a_situacao_uma_vez_e_cada_lancamento_uma_vez(
    client, make_user, auth_as, db, monkeypatch
):
    user = await make_user(permissions=_perms())
    auth_as(user)
    fake = await _mundo(db, user, monkeypatch)
    d1 = await _seed_devolucao(db)
    d2 = await _seed_devolucao(db, sku="a001")
    a = await _seed_chamado(db)
    b = await _seed_chamado(db)
    db.add(
        ChamadoMensagem(
            chamado_id=b.id,
            direcao="sistema",
            tipo="sistema",
            texto="x",
            canal="manual",
            status="registrada",
        )
    )
    await db.commit()
    apagados: list = []
    original = dsr.reverse_stock_movement

    async def _conta(session, row):
        apagados.append(row.id)
        return await original(session, row)

    monkeypatch.setattr(dsr, "reverse_stock_movement", _conta)

    r = await client.post(URL, json=_linha([a, b], situacao="Resolvido", devolucoes=[d1, d2, d1]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["excluidos"] == [str(a.id), str(b.id)]
    assert body["recusados"] == []
    # o que foi feito, em cada chamado que saiu
    assert [n["id"] for n in body["notas"]] == [str(a.id), str(b.id)]
    for n in body["notas"]:
        assert n["motivo"] == "situação do pedido → Resolvido · 2 lançamentos removidos"
        assert n["nome"] == f"pedido {PEDIDO} · chamado sem nº"
    assert "prejuizos_mantidos" not in body
    # UMA troca de situação para o pedido; os lançamentos (sem movimento) saíram uma vez cada
    assert fake.situacao_set == [(123456, 545902)]
    assert apagados == []
    for row_id in (a.id, b.id):
        assert not await _existe(db, Chamado, row_id)
    for row_id in (d1.id, d2.id):
        assert not await _existe(db, Devolution, row_id)
    assert (
        await db.execute(select(ChamadoMensagem.id).where(ChamadoMensagem.chamado_id == b.id))
    ).first() is None


async def test_chamado_sem_pedido_sem_situacao_nem_lancamentos(
    client, make_user, auth_as, db, monkeypatch
):
    user = await make_user(permissions=_perms())
    auth_as(user)
    fake = await _mundo(db, user, monkeypatch)
    origem = await _seed_devolucao(db, pedido=None)
    sem = await _seed_chamado(db, pedido=None, origem_ref=str(origem.id))
    outro_sem = await _seed_chamado(db, pedido=None)

    # o lançamento de origem não vai junto (a linha sem pedido não tem lançamentos)
    r = await client.post(URL, json=_linha([sem], devolucoes=[origem]))
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == []
    assert r.json()["recusados"][0]["motivo"].startswith("Lançamento escolhido não é deste pedido")
    assert await _existe(db, Chamado, sem.id)

    # dois sem pedido não são uma linha só
    r = await client.post(URL, json=_linha([sem, outro_sem]))
    assert [x["motivo"] for x in r.json()["recusados"]] == [
        "Os chamados não são do mesmo pedido: abra a janela de novo."
    ] * 2

    r = await client.post(URL, json=_linha([sem]))
    assert r.json() == {"excluidos": [str(sem.id)], "recusados": [], "notas": []}
    assert not await _existe(db, Chamado, sem.id)
    assert await _existe(db, Devolution, origem.id)
    assert await _existe(db, Chamado, outro_sem.id)
    assert fake.situacao_set == []


async def test_travas_de_hoje_em_cada_chamado_recusam_a_linha_inteira(
    client, make_user, auth_as, db, monkeypatch
):
    user = await make_user(permissions=_perms())
    auth_as(user)
    fake = await _mundo(db, user, monkeypatch)
    await _seed_outro_pedido(db)
    dev = await _seed_devolucao(db)
    conferindo = await _seed_devolucao(db, sku="a001")
    conferindo.estoque_status = dsr.ESTOQUE_CONFERINDO
    await db.commit()
    a = await _seed_chamado(db)
    b = await _seed_chamado(db)
    c = await _seed_chamado(db, pedido=OUTRO)
    sumido = SimpleNamespace(id=uuid4())  # já tinha saído

    casos = [
        # um chamado da linha já não existe: o outro também fica
        (_linha([a, sumido], situacao="Resolvido"), "Chamado não encontrado (já tinha saído)."),
        # sem a nova situação (obrigatória com pedido)
        (_linha([a, b], devolucoes=[dev]), "Escolha a nova situação do pedido."),
        # lançamento de outro pedido
        (
            _linha([c], situacao="Resolvido", devolucoes=[dev]),
            "Lançamento escolhido não é deste pedido: feche e abra a janela de novo.",
        ),
        # entrada no estoque ainda em conferência
        (
            _linha([a, b], situacao="Resolvido", devolucoes=[conferindo]),
            "A entrada no estoque de um desses lançamentos ainda está sendo conferida: "
            "espere até 10 min.",
        ),
        # pedidos diferentes numa linha
        (
            _linha([a, c], situacao="Resolvido"),
            "Os chamados não são do mesmo pedido: abra a janela de novo.",
        ),
        # lançamento sem a prévia mostrada na janela (a confirmação por item): nunca por padrão
        (
            _linha([a, b], situacao="Resolvido", devolucoes=[dev], confirmados=[str(a.id)]),
            "Os lançamentos só saem com a prévia deste pedido na janela: abra a janela de novo.",
        ),
    ]
    for corpo, motivo in casos:
        r = await client.post(URL, json=corpo)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["excluidos"] == [], motivo
        assert [x["id"] for x in body["recusados"]] == corpo["ids"]
        assert {x["motivo"] for x in body["recusados"]} == {motivo}
    # nada foi feito
    assert fake.situacao_set == []
    for row_id in (a.id, b.id, c.id):
        assert await _existe(db, Chamado, row_id)
    for row_id in (dev.id, conferindo.id):
        assert await _existe(db, Devolution, row_id)


async def test_estorno_recusado_os_do_pedido_ficam_com_o_mesmo_motivo_e_passos(
    client, make_user, auth_as, db, monkeypatch
):
    """Teste (f) do pedido: 2 chamados num pedido com 1 devolução que voltou ao estoque e 1
    sem pedido; o estorno é recusado: sai só o sem pedido; os 2 do pedido ficam, recusados
    com o mesmo motivo e os passos (a situação já trocada, 1 lançamento já excluído)."""
    user = await make_user(permissions=_perms())
    auth_as(user)
    fake = await _mundo(db, user, monkeypatch)
    sem_mov = await _seed_devolucao(db, sku="a001")
    com_mov = await _seed_devolucao(db, movimento=True)
    a = await _seed_chamado(db)
    b = await _seed_chamado(db)
    sem = await _seed_chamado(db, pedido=None)

    async def _falha(session, row):
        return {"ok": False, "message": "x"}

    monkeypatch.setattr(dsr, "reverse_stock_movement", _falha)
    r = await client.post(
        URL, json=_linha([a, b], situacao="Resolvido", devolucoes=[sem_mov, com_mov])
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["excluidos"] == []
    assert [x["id"] for x in body["recusados"]] == [str(a.id), str(b.id)]
    motivos = {x["motivo"] for x in body["recusados"]}
    assert len(motivos) == 1
    motivo = motivos.pop()
    assert "NÃO foi excluído" in motivo
    assert motivo.endswith(
        " · situação do pedido já trocada para Resolvido · 1 lançamento já excluído; "
        "o chamado ficou"
    )
    assert fake.situacao_set == [(123456, 545902)]
    assert not await _existe(db, Devolution, sem_mov.id)
    assert await _existe(db, Devolution, com_mov.id)
    assert await _existe(db, Chamado, a.id)
    assert await _existe(db, Chamado, b.id)

    r = await client.post(URL, json=_linha([sem]))
    assert r.json()["excluidos"] == [str(sem.id)]
    assert not await _existe(db, Chamado, sem.id)


async def test_bling_recusa_a_situacao_nada_e_feito(client, make_user, auth_as, db, monkeypatch):
    user = await make_user(permissions=_perms())
    auth_as(user)
    await _mundo(db, user, monkeypatch)
    dev = await _seed_devolucao(db)
    a = await _seed_chamado(db)

    r = await client.post(URL, json=_linha([a], situacao="Nada", devolucoes=[dev]))
    assert r.json()["recusados"][0]["motivo"] == "Situação desconhecida."
    assert await _existe(db, Chamado, a.id)
    assert await _existe(db, Devolution, dev.id)


async def test_permissoes_a_de_excluir_chamado_e_a_dos_lancamentos(
    client, make_user, auth_as, db, monkeypatch
):
    dono = await make_user(permissions=_perms())
    fake = await _mundo(db, dono, monkeypatch)
    dev = await _seed_devolucao(db)
    a = await _seed_chamado(db)

    # sem a de excluir chamado: a rota recusa (conferir e excluir)
    sem_excluir = {
        "chamados": {"view": True, "edit": True, "delete": False},
        "devolucoes": {"view": True, "edit": True, "delete": True},
    }
    auth_as(await make_user(permissions=sem_excluir))
    for corpo in (
        {"ids": [str(a.id)], "so_conferir": True},
        _linha([a], situacao="Resolvido", devolucoes=[dev]),
    ):
        r = await client.post(URL, json=corpo)
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["code"] == "forbidden"

    # sem a de excluir lançamentos: a linha com lançamento é recusada; sem lançamento, sai
    auth_as(await make_user(permissions=_perms(devolucoes_delete=False)))
    previa = (await client.post(URL, json={"ids": [str(a.id)], "so_conferir": True})).json()
    assert previa["detalhes"][str(a.id)]["pode_excluir_lancamentos"] is False
    r = await client.post(URL, json=_linha([a], situacao="Resolvido", devolucoes=[dev]))
    assert r.json()["recusados"][0]["motivo"] == (
        "Sem permissão para excluir lançamentos de devolução."
    )
    assert fake.situacao_set == []
    assert await _existe(db, Chamado, a.id)

    # quem não é administrador, com a de excluir chamado: exclui (não é "Só administrador")
    r = await client.post(URL, json=_linha([a], situacao="Resolvido"))
    assert r.json()["excluidos"] == [str(a.id)]
    assert not await _existe(db, Chamado, a.id)
    assert await _existe(db, Devolution, dev.id)


async def test_equipe_so_exclui_chamado_da_sua_loja(client, make_user, auth_as, db, monkeypatch):
    dono = await make_user(permissions=_perms())
    fake = await _mundo(db, dono, monkeypatch)
    a = await _seed_chamado(db)
    # equipe sem loja nenhuma: não enxerga o chamado (a régua da lista)
    equipe = await make_user(permissions=_perms())
    equipe.sales_teams = [104]
    await db.commit()
    auth_as(equipe)

    r = await client.post(URL, json={"ids": [str(a.id)], "so_conferir": True})
    assert r.json()["recusados"][0]["motivo"] == "Esse chamado não é de uma loja da sua equipe."
    r = await client.post(URL, json=_linha([a], situacao="Resolvido"))
    assert r.json()["recusados"][0]["motivo"] == "Esse chamado não é de uma loja da sua equipe."
    assert fake.situacao_set == []
    assert await _existe(db, Chamado, a.id)


async def test_mais_de_mil_recusa_todos_sem_tocar_em_nada(
    client, make_user, auth_as, db, monkeypatch
):
    user = await make_user(permissions=_perms())
    auth_as(user)
    fake = await _mundo(db, user, monkeypatch)
    a = await _seed_chamado(db)
    ids = [str(a.id)] + [str(uuid4()) for _ in range(LIMITE)]
    assert len(ids) == 1001

    r = await client.post(URL, json={"ids": ids, "situacao": "Resolvido"})
    body = r.json()
    assert body["excluidos"] == []
    assert len(body["recusados"]) == 1001
    assert {x["motivo"] for x in body["recusados"]} == {MOTIVO_LIMITE}

    r = await client.post(URL, json={"ids": ids, "so_conferir": True})
    assert r.json()["detalhes"] == {}
    assert len(r.json()["recusados"]) == 1001

    assert fake.situacao_set == []
    assert await _existe(db, Chamado, a.id)


async def test_a_lixeira_de_um_chamado_continua_igual(client, make_user, auth_as, db, monkeypatch):
    """A exclusão de hoje saiu da rota para as funções que as duas usam: a rota de um chamado
    continua aceitando o lançamento de origem do chamado sem pedido (como sempre)."""
    user = await make_user(permissions=_perms())
    auth_as(user)
    await _mundo(db, user, monkeypatch)
    origem = await _seed_devolucao(db, pedido=None)
    sem = await _seed_chamado(db, pedido=None, origem_ref=str(origem.id))

    previa = (await client.get(f"/api/chamados/{sem.id}/exclusao")).json()
    assert [x["id"] for x in previa["lancamentos"]] == [str(origem.id)]
    r = await client.post(f"/api/chamados/{sem.id}/excluir", json={"devolucoes": [str(origem.id)]})
    assert r.status_code == 200, r.text
    assert r.json()["lancamentos_excluidos"] == 1
    assert not await _existe(db, Chamado, sem.id)
    assert not await _existe(db, Devolution, origem.id)
