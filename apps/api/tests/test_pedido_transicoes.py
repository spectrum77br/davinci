"""M-172 — Cadastros › Pedidos transições: as rotas do quadro de transições (contrato §4.2).

- listar (A–Z pela origem e depois pelo destino, ativas e inativas, `pode_editar` só para o
  administrador, `usos` pelo histórico de situação) e as situações ativas A–Z;
- criar, editar e excluir só administrador; ver com `cadastro_produtos` (view);
- as recusas na ordem do pedido: campo vazio (422), origem = destino (409), situação fora da lista
  (422), par repetido (409 — também a corrida do UNIQUE), transição que não existe (404);
- as mudanças entram no Sistema › Histórico (gatilho da tabela, login de verdade);
- M-543: as três caixinhas novas (Lançar contas, Retornar reserva, Lançar reserva) na lista, no
  criar e no editar, com as mesmas regras das de estoque (ausente = vazia; só administrador) e no
  Histórico com os nomes da tela.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, select, text

from app.config import get_settings
from app.models import HistoricoAlteracao, SituacaoBling, UserRole
from app.models.pedido_situacao import (
    SITUACOES_DA_CARGA,
    TRANSICOES_INICIAIS,
    PedidoSituacaoHistorico,
    PedidoTransicao,
)
from app.security.jwt import issue_session_token
from app.services.pedido_transicoes import chave_az

pytestmark = pytest.mark.asyncio

INATIVA = 999_001  # situação que a sincronização desligou (ativo = false)
# M-543 (migration 0585): as caixinhas novas, na ordem da tela.
_NOVAS = ("lancar_contas", "retornar_reserva", "lancar_reserva")


@pytest.fixture
async def carga(db):
    for sid, nome in SITUACOES_DA_CARGA.items():
        await db.merge(SituacaoBling(id=sid, nome=nome, ativo=True))
    await db.merge(SituacaoBling(id=INATIVA, nome="Antiga desligada", ativo=False))
    await db.commit()
    for o, d, ec, ee, le, at in TRANSICOES_INICIAIS:
        db.add(
            PedidoTransicao(
                origem_situacao_id=o,
                destino_situacao_id=d,
                estornar_contas=ec,
                estornar_estoque=ee,
                lancar_estoque=le,
                ativa=at,
            )
        )
    await db.commit()
    yield
    await db.rollback()
    await db.execute(
        delete(PedidoTransicao).where(
            (PedidoTransicao.origem_situacao_id == INATIVA)
            | (PedidoTransicao.destino_situacao_id == INATIVA)
        )
    )
    await db.execute(delete(SituacaoBling).where(SituacaoBling.id == INATIVA))
    await db.commit()


async def _admin(make_user):
    return await make_user(role=UserRole.ADMIN)


async def _id_de(db, origem: int, destino: int) -> str:
    return str(
        (
            await db.execute(
                select(PedidoTransicao.id).where(
                    PedidoTransicao.origem_situacao_id == origem,
                    PedidoTransicao.destino_situacao_id == destino,
                )
            )
        ).scalar_one()
    )


# ─────────────── ver ───────────────


async def test_lista_as_38_em_a_z_com_o_formato_do_contrato(client, db, make_user, auth_as, carga):
    auth_as(await _admin(make_user))
    r = await client.get("/api/pedido-transicoes")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pode_editar"] is True
    ts = body["transicoes"]
    assert len(ts) == 38
    assert sum(t["ativa"] for t in ts) == 36
    pares = [(t["origem"]["nome"], t["destino"]["nome"]) for t in ts]
    assert pares == sorted(pares, key=lambda p: (chave_az(p[0]), chave_az(p[1])))
    assert pares[:3] == [
        ("Aguardando Cancelamento", "Atendido"),
        ("Aguardando Cancelamento", "Cancelado"),
        ("Aguardando Cancelamento", "Em aberto"),
    ]
    nova = ts[2]
    assert set(nova) == {
        "id",
        "origem",
        "destino",
        "estornar_contas",
        "lancar_contas",
        "estornar_estoque",
        "lancar_estoque",
        "retornar_reserva",
        "lancar_reserva",
        "ativa",
        "usos",
        "criado_em",
        "atualizado_em",
    }
    assert nova["origem"] == {"id": 83955, "nome": "Aguardando Cancelamento"}
    assert nova["destino"] == {"id": 6, "nome": "Em aberto"}
    assert (nova["estornar_contas"], nova["estornar_estoque"], nova["lancar_estoque"]) == (
        False,
        False,
        False,
    )
    # M-543: antes da carga, as três novas vazias em todas.
    assert not any(t[c] for t in ts for c in _NOVAS)
    assert nova["ativa"] is True and nova["usos"] is None
    assert nova["criado_em"].endswith("-03:00")
    atendido = ts[0]
    assert atendido["lancar_estoque"] is True


async def test_quem_ve_cadastros_ve_e_nao_edita(client, make_user, auth_as, carga):
    u = await make_user(permissions={"cadastro_produtos": {"view": True}})
    auth_as(u)
    r = await client.get("/api/pedido-transicoes")
    assert r.status_code == 200 and r.json()["pode_editar"] is False
    r = await client.get("/api/pedido-transicoes/situacoes")
    assert r.status_code == 200
    r = await client.post("/api/pedido-transicoes", json={"origem_id": 9, "destino_id": 12})
    assert r.status_code == 403
    r = await client.delete("/api/pedido-transicoes/00000000-0000-0000-0000-000000000000")
    assert r.status_code == 403


async def test_sem_a_permissao_nao_ve(client, make_user, auth_as, carga):
    auth_as(await make_user(permissions={}))
    assert (await client.get("/api/pedido-transicoes")).status_code == 403
    assert (await client.get("/api/pedido-transicoes/situacoes")).status_code == 403


async def test_situacoes_so_as_ativas_em_a_z(client, make_user, auth_as, carga):
    auth_as(await _admin(make_user))
    r = await client.get("/api/pedido-transicoes/situacoes")
    sits = r.json()["situacoes"]
    ids = {s["id"] for s in sits}
    assert set(SITUACOES_DA_CARGA) <= ids and INATIVA not in ids
    nomes = [s["nome"] for s in sits]
    assert nomes == sorted(nomes, key=chave_az)
    assert sits[0] == {"id": 83955, "nome": "Aguardando Cancelamento"}


async def test_usos_pelo_historico(client, db, make_user, auth_as, carga):
    auth_as(await _admin(make_user))
    for quando in (
        datetime(2026, 10, 15, 14, 0, tzinfo=UTC),
        datetime(2026, 11, 30, 2, 30, tzinfo=UTC),  # 29/11 23:30 em Brasília
    ):
        db.add(
            PedidoSituacaoHistorico(
                bling_id=1,
                numero="1",
                de_id=83955,
                para_id=9,
                quando=quando,
                usuario_nome="Robô da Margem",
                origem="davinci",
            )
        )
    await db.commit()
    ts = (await client.get("/api/pedido-transicoes")).json()["transicoes"]
    assert ts[0]["usos"] == {"vezes": 2, "primeira": "15/10/2026", "ultima": "29/11/2026"}
    assert ts[1]["usos"] is None


# ─────────────── criar ───────────────


async def test_criar_e_as_recusas_na_ordem(client, db, make_user, auth_as, carga):
    auth_as(await _admin(make_user))
    url = "/api/pedido-transicoes"
    # Campo vazio (ou ausente).
    for corpo in ({}, {"origem_id": 9}, {"origem_id": None, "destino_id": 6}):
        r = await client.post(url, json=corpo)
        assert r.status_code == 422, corpo
        assert r.json()["detail"] == {
            "code": "campos_vazios",
            "message": "Escolha a situação de origem e a de destino.",
        }
    # Origem = destino vem antes da situação inválida.
    r = await client.post(url, json={"origem_id": 777, "destino_id": 777})
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "mesma_situacao",
        "message": "Escolha situações diferentes.",
    }
    # Situação que não existe, ou inativa.
    for o, d in ((9, 777), (INATIVA, 9)):
        r = await client.post(url, json={"origem_id": o, "destino_id": d})
        assert r.status_code == 422
        assert r.json()["detail"] == {
            "code": "situacao_invalida",
            "message": "Escolha uma situação da lista.",
        }
    # Par repetido (o 83955 → 6 já está na carga).
    r = await client.post(url, json={"origem_id": 83955, "destino_id": 6})
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "transicao_repetida",
        "message": "Essa transição já existe.",
    }
    assert await db.scalar(select(text("count(*)")).select_from(PedidoTransicao)) == 38

    # Nova: ausentes = ações desmarcadas e Ativa.
    r = await client.post(url, json={"origem_id": 9, "destino_id": 12, "estornar_estoque": True})
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["origem"] == {"id": 9, "nome": "Atendido"}
    assert t["destino"] == {"id": 12, "nome": "Cancelado"}
    assert (t["estornar_contas"], t["estornar_estoque"], t["lancar_estoque"], t["ativa"]) == (
        False,
        True,
        False,
        True,
    )
    linha = await db.get(PedidoTransicao, uuid.UUID(t["id"]))
    assert linha.criado_por is not None and linha.criado_por == linha.atualizado_por


async def test_par_repetido_na_corrida_vira_409(client, db, make_user, auth_as, carga, monkeypatch):
    """Dois salvando o mesmo par ao mesmo tempo: a conferência passou para os dois e o UNIQUE do
    banco recusa o segundo — a tela recebe a mesma frase."""
    from app.services import pedido_transicoes as svc

    auth_as(await _admin(make_user))
    original = svc._validar

    async def _sem_conferir(session, d, *, atual=None):
        return int(d.origem_id), int(d.destino_id)

    monkeypatch.setattr(svc, "_validar", _sem_conferir)
    r = await client.post("/api/pedido-transicoes", json={"origem_id": 83955, "destino_id": 6})
    monkeypatch.setattr(svc, "_validar", original)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "transicao_repetida"


async def test_id_alem_do_bigint_e_situacao_invalida(client, db, make_user, auth_as, carga):
    """Só um administrador chega aqui (a tela manda os ids da lista): id maior que o bigint do
    banco é uma situação que não existe — a mesma recusa, não um erro 500."""
    auth_as(await _admin(make_user))
    tid = await _id_de(db, 9, 6)
    enorme = 100000000000000000000
    for corpo in (
        {"origem_id": enorme, "destino_id": 6},
        {"origem_id": 9, "destino_id": -enorme},
        {"origem_id": 9, "destino_id": 2**63},
    ):
        for r in (
            await client.post("/api/pedido-transicoes", json=corpo),
            await client.put(f"/api/pedido-transicoes/{tid}", json=corpo),
        ):
            assert r.status_code == 422, (corpo, r.text)
            assert r.json()["detail"] == {
                "code": "situacao_invalida",
                "message": "Escolha uma situação da lista.",
            }
    assert await db.scalar(select(text("count(*)")).select_from(PedidoTransicao)) == 38


# ─────────────── editar e excluir ───────────────


async def test_editar(client, db, make_user, auth_as, carga):
    auth_as(await _admin(make_user))
    tid = await _id_de(db, 6, 9)  # Em aberto → Atendido (LE, Inativa)
    r = await client.put(
        f"/api/pedido-transicoes/{tid}",
        json={"origem_id": 6, "destino_id": 9, "lancar_estoque": False, "ativa": True},
    )
    assert r.status_code == 200, r.text
    t = r.json()
    assert (t["lancar_estoque"], t["ativa"]) == (False, True)
    assert t["atualizado_em"] >= t["criado_em"]
    # Mudar para um par que já existe.
    r = await client.put(f"/api/pedido-transicoes/{tid}", json={"origem_id": 6, "destino_id": 12})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "transicao_repetida"
    # Mesmas recusas.
    r = await client.put(f"/api/pedido-transicoes/{tid}", json={"origem_id": 6})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "campos_vazios"
    r = await client.put(f"/api/pedido-transicoes/{tid}", json={"origem_id": 6, "destino_id": 6})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "mesma_situacao"
    # Não existe.
    r = await client.put(
        "/api/pedido-transicoes/00000000-0000-0000-0000-000000000000",
        json={"origem_id": 6, "destino_id": 9},
    )
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "nao_encontrada", "message": "Transição não encontrada."}


async def test_editar_mantem_a_situacao_que_ficou_inativa(client, db, make_user, auth_as, carga):
    auth_as(await _admin(make_user))
    db.add(PedidoTransicao(origem_situacao_id=INATIVA, destino_situacao_id=6))
    await db.commit()
    tid = await _id_de(db, INATIVA, 6)
    r = await client.put(
        f"/api/pedido-transicoes/{tid}",
        json={"origem_id": INATIVA, "destino_id": 6, "ativa": False},
    )
    assert r.status_code == 200, r.text
    assert r.json()["origem"] == {"id": INATIVA, "nome": "Antiga desligada"}
    # Mas trocar PARA uma inativa que a linha não tinha, não.
    tid2 = await _id_de(db, 9, 6)
    r = await client.put(
        f"/api/pedido-transicoes/{tid2}", json={"origem_id": INATIVA, "destino_id": 9}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "situacao_invalida"


async def test_excluir(client, db, make_user, auth_as, carga):
    auth_as(await _admin(make_user))
    tid = await _id_de(db, 545902, 83957)
    r = await client.delete(f"/api/pedido-transicoes/{tid}")
    assert r.status_code == 204
    assert await db.scalar(select(text("count(*)")).select_from(PedidoTransicao)) == 37
    r = await client.delete(f"/api/pedido-transicoes/{tid}")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "nao_encontrada"


# ─────────────── Sistema › Histórico ───────────────


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def test_mudancas_entram_no_historico(client, db, make_user, carga):
    eu = await make_user(role=UserRole.ADMIN)
    eu_id = eu.id
    _logar(client, eu)
    r = await client.post("/api/pedido-transicoes", json={"origem_id": 9, "destino_id": 12})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    r = await client.put(
        f"/api/pedido-transicoes/{tid}", json={"origem_id": 9, "destino_id": 12, "ativa": False}
    )
    assert r.status_code == 200
    r = await client.delete(f"/api/pedido-transicoes/{tid}")
    assert r.status_code == 204
    linhas = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "pedido_transicoes")
                .order_by(HistoricoAlteracao.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    assert [a.operacao for a in linhas] == ["I", "U", "D"]
    assert all(str(a.ator_id) == str(eu_id) for a in linhas)
    assert (linhas[1].antes["ativa"], linhas[1].depois["ativa"]) == (True, False)


# ─────────────── M-543: Lançar contas, Retornar reserva, Lançar reserva ───────────────


async def test_m543_linha_nova_nasce_com_as_tres_vazias_e_o_post_grava_as_marcadas(
    client, db, make_user, auth_as, carga
):
    auth_as(await _admin(make_user))
    url = "/api/pedido-transicoes"
    # Sem as três (a tela de antes, ou caixinhas desmarcadas): vazias.
    r = await client.post(url, json={"origem_id": 9, "destino_id": 12, "estornar_estoque": True})
    assert r.status_code == 201, r.text
    t = r.json()
    assert [t[c] for c in _NOVAS] == [False, False, False]
    linha = await db.get(PedidoTransicao, uuid.UUID(t["id"]), populate_existing=True)
    assert (linha.lancar_contas, linha.retornar_reserva, linha.lancar_reserva) == (
        False,
        False,
        False,
    )
    # Nulas também valem vazias (como as de estoque).
    r = await client.post(
        url,
        json={
            "origem_id": 12,
            "destino_id": 15,
            "lancar_contas": None,
            "retornar_reserva": None,
            "lancar_reserva": None,
        },
    )
    assert r.status_code == 201 and [r.json()[c] for c in _NOVAS] == [False, False, False]
    # Marcadas: gravam e voltam.
    r = await client.post(
        url,
        json={
            "origem_id": 15,
            "destino_id": 6,
            "lancar_contas": True,
            "retornar_reserva": True,
            "lancar_reserva": True,
        },
    )
    assert r.status_code == 201, r.text
    t = r.json()
    assert [t[c] for c in _NOVAS] == [True, True, True]
    assert (t["estornar_contas"], t["estornar_estoque"], t["lancar_estoque"]) == (
        False,
        False,
        False,
    )
    # As recusas continuam as mesmas (as caixinhas não mudam a ordem delas).
    r = await client.post(url, json={"origem_id": 6, "lancar_reserva": True})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "campos_vazios"
    # A lista devolve as três (GET).
    ts = (await client.get(url)).json()["transicoes"]
    em_andamento_aberto = next(x for x in ts if (x["origem"]["id"], x["destino"]["id"]) == (15, 6))
    assert [em_andamento_aberto[c] for c in _NOVAS] == [True, True, True]


async def test_m543_put_marca_e_desmarca_e_volta_igual_ao_reabrir(
    client, db, make_user, auth_as, carga
):
    """(f) marcar e desmarcar em linha de teste grava e volta igual ao reabrir."""
    auth_as(await _admin(make_user))
    tid = await _id_de(db, 6, 21)  # Em aberto → Em digitação (sem ação)
    url = f"/api/pedido-transicoes/{tid}"
    for valores in (
        {"lancar_contas": False, "retornar_reserva": True, "lancar_reserva": False},
        {"lancar_contas": True, "retornar_reserva": True, "lancar_reserva": True},
        {"lancar_contas": False, "retornar_reserva": False, "lancar_reserva": True},
    ):
        r = await client.put(url, json={"origem_id": 6, "destino_id": 21, **valores})
        assert r.status_code == 200, r.text
        assert {c: r.json()[c] for c in _NOVAS} == valores
        # Reabrir (a lista): igual.
        ts = (await client.get("/api/pedido-transicoes")).json()["transicoes"]
        linha = next(x for x in ts if x["id"] == tid)
        assert {c: linha[c] for c in _NOVAS} == valores
        # As outras caixinhas e o Status não mudam.
        assert (linha["estornar_contas"], linha["estornar_estoque"], linha["lancar_estoque"]) == (
            False,
            False,
            False,
        )
        assert linha["ativa"] is True
    # Nulas no PUT = desmarcadas (a mesma regra das de estoque).
    r = await client.put(
        url, json={"origem_id": 6, "destino_id": 21, **dict.fromkeys(_NOVAS, None)}
    )
    assert r.status_code == 200 and [r.json()[c] for c in _NOVAS] == [False, False, False]


async def test_m543_put_da_tela_antiga_sem_as_tres_nao_apaga_a_reserva(
    client, db, make_user, auth_as, carga
):
    """A aba aberta com a tela de antes da M-543 (sem recarregar) manda no PUT só origem, destino,
    Estornar contas, Estornar/Lançar estoque e Status. Salvar a linha (ex.: só o Status) NÃO pode
    apagar Lançar contas, Retornar reserva e Lançar reserva: ausentes do corpo ficam como estão.
    As de estoque continuam com a regra de sempre (ausente = desmarcada)."""
    auth_as(await _admin(make_user))
    tid = await _id_de(db, 6, 21)
    url = f"/api/pedido-transicoes/{tid}"
    marcadas = {"lancar_contas": True, "retornar_reserva": True, "lancar_reserva": True}
    r = await client.put(url, json={"origem_id": 6, "destino_id": 21, **marcadas})
    assert r.status_code == 200, r.text
    # O corpo exato da tela antiga, mudando só o Status.
    r = await client.put(
        url,
        json={
            "origem_id": 6,
            "destino_id": 21,
            "estornar_contas": False,
            "estornar_estoque": False,
            "lancar_estoque": False,
            "ativa": False,
        },
    )
    assert r.status_code == 200, r.text
    assert {c: r.json()[c] for c in _NOVAS} == marcadas
    assert r.json()["ativa"] is False
    linha = await db.get(PedidoTransicao, uuid.UUID(tid), populate_existing=True)
    assert (linha.lancar_contas, linha.retornar_reserva, linha.lancar_reserva, linha.ativa) == (
        True,
        True,
        True,
        False,
    )
    # Só uma das três no corpo: ela muda, as outras duas ficam.
    r = await client.put(
        url, json={"origem_id": 6, "destino_id": 21, "ativa": True, "retornar_reserva": False}
    )
    assert r.status_code == 200, r.text
    assert {c: r.json()[c] for c in _NOVAS} == {
        "lancar_contas": True,
        "retornar_reserva": False,
        "lancar_reserva": True,
    }
    # O POST continua com ausente = vazia (linha nova nasce com as três vazias).
    r = await client.post(
        "/api/pedido-transicoes",
        json={"origem_id": 9, "destino_id": 12, "estornar_estoque": True, "ativa": True},
    )
    assert r.status_code == 201 and [r.json()[c] for c in _NOVAS] == [False, False, False]


async def test_m543_so_o_administrador_mexe_nas_tres(client, db, make_user, auth_as, carga):
    auth_as(await make_user(permissions={"cadastro_produtos": {"view": True, "edit": True}}))
    tid = await _id_de(db, 6, 21)
    r = await client.put(
        f"/api/pedido-transicoes/{tid}",
        json={"origem_id": 6, "destino_id": 21, "retornar_reserva": True},
    )
    assert r.status_code == 403
    r = await client.post(
        "/api/pedido-transicoes", json={"origem_id": 9, "destino_id": 12, "lancar_reserva": True}
    )
    assert r.status_code == 403
    linha = await db.get(PedidoTransicao, uuid.UUID(tid), populate_existing=True)
    assert linha.retornar_reserva is False


async def test_m543_as_tres_entram_no_historico_com_os_nomes_da_tela(client, db, make_user, carga):
    from app.historico import leitura

    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    tid = await _id_de(db, 6, 21)
    r = await client.put(
        f"/api/pedido-transicoes/{tid}",
        json={
            "origem_id": 6,
            "destino_id": 21,
            "lancar_contas": True,
            "retornar_reserva": True,
            "lancar_reserva": True,
        },
    )
    assert r.status_code == 200, r.text
    [a] = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(
                    HistoricoAlteracao.tabela == "pedido_transicoes",
                    HistoricoAlteracao.operacao == "U",
                )
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    assert {k: (a.antes[k], a.depois[k]) for k in _NOVAS} == dict.fromkeys(_NOVAS, (False, True))
    campos = {
        c["nome"]: (c["antes"], c["depois"]) for c in leitura.campos(a, {}) if c["campo"] in _NOVAS
    }
    assert campos == {
        "Lançar contas": ("não", "sim"),
        "Retornar reserva": ("não", "sim"),
        "Lançar reserva": ("não", "sim"),
    }
