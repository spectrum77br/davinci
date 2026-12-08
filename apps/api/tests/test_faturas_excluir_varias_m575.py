"""M-575 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Configurações › Faturas
exclui as faturas MARCADAS de uma vez — POST /api/faturas/excluir-varios (contrato em
app/services/excluir_varios.py). O "remover" saiu da janela "Editar fatura"; o DELETE de uma
continua.

Tela de risco (dinheiro): cada id passa pela MESMA exclusão do "remover" de hoje
(`routers/faturas._remover`), sem regra nova e sem afrouxar nada:
- a permissão de hoje: só administrador; quem não é leva 403 e nada sai;
- a fatura que já saiu (ou o que não é id) volta recusada como não encontrada — como o 404 do
  DELETE de hoje — e não para as outras; a recusada fica;
- os mesmos efeitos: apaga de vez (não há como desfazer), as outras faturas ficam iguais (serviço,
  valor, vencimento);
- a que quebra no meio volta inteira e as outras seguem;
- até 1.000 de uma vez: 1.001 recusa todas sem apagar nenhuma;
- sem detalhe por fatura: o "só conferir" é recusado sem apagar (nem com `confirmados`);
- o Histórico registra cada uma como hoje registra o "remover" de uma (o gatilho da tabela, com a
  pessoa); nada a mais.
Só faturas criadas pelo próprio teste (banco de teste), "TESTE fatura …", vencimento 31/12/2030.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.main import app
from app.models import Fatura, HistoricoAlteracao, UserRole
from app.routers import faturas as rota_faturas
from app.security import senha_extra
from app.security.jwt import issue_session_token
from app.services.excluir_varios import LIMITE, MOTIVO_FALHA, MOTIVO_LIMITE, MOTIVO_SEM_CONFERENCIA

URL = "/api/faturas/excluir-varios"
SUMIU = "Fatura não encontrada."
VENC = date(2030, 12, 31)


async def _criar(db, *faturas: tuple[str, str | None, str | None]) -> dict[str, str]:
    """Faturas de teste: (serviço, detalhes, valor)."""
    objs = {
        servico: Fatura(
            servico=servico,
            detalhes=detalhes,
            valor=Decimal(valor) if valor is not None else None,
            data_vencimento=VENC,
        )
        for servico, detalhes, valor in faturas
    }
    db.add_all(objs.values())
    await db.commit()
    return {n: str(o.id) for n, o in objs.items()}


async def _faturas(db) -> dict[str, tuple]:
    q = select(Fatura).execution_options(populate_existing=True)
    return {
        str(f.id): (f.servico, f.detalhes, f.plano, f.valor, f.data_vencimento)
        for f in (await db.execute(q)).scalars().all()
    }


async def _admin(client, make_user, auth_as):
    client.headers["X-Valuation-Token"] = senha_extra.fazer_token("valuation")[0]
    eu = await make_user(role=UserRole.ADMIN)
    auth_as(eu)
    return eu


# ─────────────────────────────────────────── excluir as marcadas


@pytest.mark.asyncio
async def test_exclui_so_as_marcadas_como_o_remover_de_hoje(db, client, make_user, auth_as):
    """(f) As 2 TESTE marcadas saem; a não marcada (a "real" do teste) fica igual: serviço,
    detalhes, valor e vencimento."""
    await _admin(client, make_user, auth_as)
    c = await _criar(
        db,
        ("TESTE fatura A", None, "1.00"),
        ("TESTE fatura B", "item 1\nitem 2", "2.00"),
        ("TESTE fatura fica", "hadken.com", None),
    )
    antes = await _faturas(db)

    r = await client.post(URL, json={"ids": [c["TESTE fatura A"], c["TESTE fatura B"]]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "excluidos": [c["TESTE fatura A"], c["TESTE fatura B"]],
        "recusados": [],
        "notas": [],
    }
    depois = await _faturas(db)
    assert depois == {c["TESTE fatura fica"]: antes[c["TESTE fatura fica"]]}, "só as marcadas"

    # O DELETE de hoje (uma por vez) continua igual: 204 e, de novo, 404 com o código de sempre.
    r = await client.delete(f"/api/faturas/{c['TESTE fatura fica']}")
    assert r.status_code == 204, r.text
    r = await client.delete(f"/api/faturas/{c['TESTE fatura fica']}")
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "fatura_not_found"}
    assert await _faturas(db) == {}


@pytest.mark.asyncio
async def test_recusada_fica_e_nao_para_as_outras(db, client, make_user, auth_as):
    """A que já saiu, o que não é id e o repetido: só a aceita sai; a recusada volta com o motivo
    de hoje (não encontrada) e o id; a repetida conta uma vez."""
    await _admin(client, make_user, auth_as)
    c = await _criar(db, ("TESTE fatura A", None, "1.00"), ("TESTE fatura B", None, "2.00"))
    sumida = str(uuid.uuid4())

    r = await client.post(
        URL, json={"ids": [sumida, c["TESTE fatura A"], "nao-e-id", c["TESTE fatura A"]]}
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [c["TESTE fatura A"]]
    assert corpo["recusados"] == [
        {"id": sumida, "nome": sumida, "motivo": SUMIU},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": SUMIU},
    ]
    assert set(await _faturas(db)) == {c["TESTE fatura B"]}, "a não marcada fica"


@pytest.mark.asyncio
async def test_a_que_quebra_no_meio_volta_inteira(db, client, make_user, auth_as, monkeypatch):
    """A TESTE B apaga e então quebra (erro inesperado no meio): volta inteira, com a frase simples
    e o nome (serviço · 1º detalhe · vencimento); as outras saem."""
    await _admin(client, make_user, auth_as)
    c = await _criar(
        db,
        ("TESTE fatura A", None, "1.00"),
        ("TESTE fatura B", "hadken.com / gestaoestoque.com", "2.00"),
        ("TESTE fatura C", None, None),
    )
    original = rota_faturas._remover

    async def quebra_na_b(session, f):
        if str(f.id) == c["TESTE fatura B"]:
            await session.delete(f)
            await session.flush()
            raise RuntimeError("quebrou no meio")
        await original(session, f)

    monkeypatch.setattr(rota_faturas, "_remover", quebra_na_b)
    r = await client.post(URL, json={"ids": list(c.values())})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [c["TESTE fatura A"], c["TESTE fatura C"]]
    assert r.json()["recusados"] == [
        {
            "id": c["TESTE fatura B"],
            "nome": "TESTE fatura B · hadken.com · 31/12/2030",
            "motivo": MOTIVO_FALHA,
        }
    ]
    assert set(await _faturas(db)) == {c["TESTE fatura B"]}, "a B não sai pela metade"


# ─────────────────────────────────────────── a permissão de hoje


@pytest.mark.asyncio
async def test_sem_ser_administrador_e_recusado(db, client, make_user, auth_as):
    """(i) Quem não é administrador não exclui nada: 403 "só administrador", como o DELETE de hoje
    (nem com a permissão de ver/editar/excluir de outras telas)."""
    pessoa = await make_user(
        permissions={"nf_faturador": {"view": True, "edit": True, "delete": True}}
    )
    c = await _criar(db, ("TESTE fatura A", None, "1.00"))
    auth_as(pessoa)
    assert pessoa.role == UserRole.USER

    r = await client.post(URL, json={"ids": [c["TESTE fatura A"]]})
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == {"code": "admin_only"}
    r = await client.post(URL, json={"ids": [c["TESTE fatura A"]], "so_conferir": True})
    assert r.status_code == 403
    r = await client.delete(f"/api/faturas/{c['TESTE fatura A']}")
    assert r.status_code == 403, "o DELETE de hoje recusa do mesmo jeito"
    r = await client.get("/api/faturas")
    assert r.status_code == 403, "a lista continua só de administrador"
    assert set(await _faturas(db)) == {c["TESTE fatura A"]}


@pytest.mark.asyncio
async def test_sem_login_e_recusado(db, client, auth_as):
    c = await _criar(db, ("TESTE fatura A", None, "1.00"))
    auth_as(None)
    r = await client.post(URL, json={"ids": [c["TESTE fatura A"]]})
    assert r.status_code == 401, r.text
    assert set(await _faturas(db)) == {c["TESTE fatura A"]}


# ─────────────────────────────────────────── limite, só conferir, lista vazia


@pytest.mark.asyncio
async def test_mil_e_uma_recusa_todas_sem_apagar(db, client, make_user, auth_as):
    await _admin(client, make_user, auth_as)
    c = await _criar(db, ("TESTE fatura A", None, "1.00"))
    ids = [c["TESTE fatura A"], *(str(uuid.uuid4()) for _ in range(LIMITE))]

    r = await client.post(URL, json={"ids": ids})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == []
    assert [x["id"] for x in corpo["recusados"]] == ids
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert set(await _faturas(db)) == {c["TESTE fatura A"]}

    # Mil cabem: a TESTE sai, as que não existem voltam recusadas.
    r = await client.post(URL, json={"ids": ids[:LIMITE]})
    assert r.json()["excluidos"] == [c["TESTE fatura A"]]
    assert len(r.json()["recusados"]) == LIMITE - 1
    assert {x["motivo"] for x in r.json()["recusados"]} == {SUMIU}
    assert await _faturas(db) == {}


@pytest.mark.asyncio
async def test_so_conferir_nao_apaga(db, client, make_user, auth_as):
    """Sem detalhe por fatura (o Excluir liga ao abrir): o "só conferir" na mesma URL é recusado e
    nada sai — nem com os ids em `confirmados`."""
    await _admin(client, make_user, auth_as)
    c = await _criar(db, ("TESTE fatura A", None, "1.00"), ("TESTE fatura B", None, "2.00"))
    ids = list(c.values())
    r = await client.post(URL, json={"ids": ids, "so_conferir": True, "confirmados": ids})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert set(await _faturas(db)) == set(ids)


@pytest.mark.asyncio
async def test_lista_vazia_nao_faz_nada(db, client, make_user, auth_as):
    await _admin(client, make_user, auth_as)
    c = await _criar(db, ("TESTE fatura A", None, "1.00"))
    r = await client.post(URL, json={"ids": []})
    assert r.json() == {"excluidos": [], "recusados": [], "notas": []}
    assert set(await _faturas(db)) == {c["TESTE fatura A"]}


def test_nome_da_fatura():
    """O nome nas recusas: o mesmo serviço aparece em várias linhas (10 "hostinguer" hoje)."""
    assert rota_faturas.nome_da_fatura("hostinguer", "hadken.com\nx.com", VENC) == (
        "hostinguer · hadken.com · 31/12/2030"
    )
    assert rota_faturas.nome_da_fatura("hostinguer", " a.com / b.com", VENC) == (
        "hostinguer · a.com · 31/12/2030"
    )
    assert rota_faturas.nome_da_fatura("Higgsfield", None, VENC) == "Higgsfield · 31/12/2030"


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _exclusoes(db) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == "faturas", HistoricoAlteracao.operacao == "D")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(q)).scalars().all())


@pytest.mark.asyncio
async def test_historico_registra_cada_uma_como_o_remover_de_uma(db, client, make_user):
    """(h) Hoje o "remover" de uma fatura fica no Histórico (o gatilho da tabela, com a pessoa). No
    lote, uma exclusão por fatura, da pessoa (pelo login de verdade) — também a que passa depois
    de uma recusada (a pessoa é relida depois do rollback). Nada a mais."""
    eu = await make_user(role=UserRole.ADMIN)
    app.dependency_overrides.clear()
    _logar(client, eu)
    client.headers["X-Valuation-Token"] = senha_extra.fazer_token("valuation")[0]
    c = await _criar(
        db,
        ("TESTE fatura hoje", None, "5.00"),
        ("TESTE fatura A", None, "1.00"),
        ("TESTE fatura B", None, "2.00"),
    )

    # Hoje (uma): o DELETE.
    r = await client.delete(f"/api/faturas/{c['TESTE fatura hoje']}")
    assert r.status_code == 204, r.text
    de_uma = await _exclusoes(db)
    assert [x.registro_id for x in de_uma] == [c["TESTE fatura hoje"]]
    assert de_uma[0].ator_id == eu.id
    assert de_uma[0].antes["servico"] == "TESTE fatura hoje"

    # As marcadas: a 1ª já saiu (recusada, rollback); as duas seguintes passam.
    r = await client.post(URL, json={"ids": list(c.values())})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [c["TESTE fatura A"], c["TESTE fatura B"]]
    assert r.json()["recusados"] == [
        {"id": c["TESTE fatura hoje"], "nome": c["TESTE fatura hoje"], "motivo": SUMIU}
    ]
    novas = (await _exclusoes(db))[1:]
    assert sorted(x.registro_id for x in novas) == sorted(
        [c["TESTE fatura A"], c["TESTE fatura B"]]
    )
    assert {x.ator_id for x in novas} == {eu.id}
    assert {x.antes["servico"] for x in novas} == {"TESTE fatura A", "TESTE fatura B"}
    # o valor que saiu fica no registro
    assert {float(x.antes["valor"]) for x in novas} == {1.0, 2.0}
