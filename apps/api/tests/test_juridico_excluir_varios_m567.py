# ruff: noqa: E501
"""M-567 (06/12/2026, pedido do dono; regra 18, a peça da M-550): Ouvidoria › Jurídico apaga os
processos MARCADOS de uma vez — POST /api/juridico/processos/excluir-varios (contrato em
app/services/excluir_varios.py).

Cada processo passa pelas MESMAS conferências e pela MESMA exclusão do "apagar processo" de hoje
(DELETE /api/juridico/processos/{id}, `_apagar_um`):
- a mesma permissão (excluir da Denúncia): sem ela, 403 "sem permissão" e nada muda — mesmo com a
  de editar; quem tem a de excluir sem ser administrador apaga;
- só o processo incluído à mão sai: o ligado a um caso da Denúncia ou a um chamado é recusado com
  o motivo de hoje ("esse processo veio de um caso/chamado e voltaria sozinho; não dá pra
  apagar") e fica no banco; a Origem sozinha não decide (o de Logística incluído à mão sai);
- os mesmos efeitos: as movimentações do processo saem junto (CASCADE), como no DELETE;
- o recusado volta com o Nº do processo (sem nº: o Pedido / Ref. da tabela; na Denúncia, o caso);
- o id que não existe (já saiu, número estragado) é recusado sem parar os outros;
- até 1.000 de uma vez: 1.001 recusa todos sem mexer em nenhum;
- o "só conferir" (a mesma URL) só lê: a Origem de cada um e "será recusado" no ligado a caso ou
  chamado; nunca apaga;
- o Histórico registra cada processo como registra a exclusão de um hoje (o gatilho da tabela),
  também o que passa depois de um recusado.
Só processos criados pelo próprio teste (TESTE-JUR-…, chamado de pedido inexistente; banco de teste).
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from app.config import get_settings
from app.models import Chamado, DenunciaRemetente, HistoricoAlteracao, UserRole
from app.models.juridico import JuridicoMovimentacao, JuridicoProcesso
from app.routers.juridico import MOTIVO_AUTOMATICO, MOTIVO_NAO_ENCONTRADO
from app.security.jwt import issue_session_token
from app.services.excluir_varios import LIMITE, MOTIVO_LIMITE

URL = "/api/juridico/processos/excluir-varios"
TOKEN = "dnc_juridico_lote_m567_" + uuid.uuid4().hex
H = {"Authorization": f"Bearer {TOKEN}"}
PEDIDO_CHAMADO = "TESTE-JUR-CH-900567"
EXCLUI = {"denuncia": {"view": True, "edit": True, "delete": True}}
SO_EDITA = {"denuncia": {"view": True, "edit": True}}

_TABELAS = (
    "juridico_movimentacoes",
    "juridico_processos",
    "denuncia_anuncios",
    "denuncia_casos",
    "denuncia_compras",
    "denuncia_remetentes",
    "denuncia_robo_comandos",
    "denuncia_casos_extra",
    "denuncia_juridico_pastas",
)


@pytest_asyncio.fixture(autouse=True)
async def _limpa(db):
    for t in _TABELAS:
        await db.execute(text(f"DELETE FROM {t}"))  # noqa: S608
    await db.execute(text("DELETE FROM chamados WHERE pedido_bling = :p"), {"p": PEDIDO_CHAMADO})
    db.add(
        DenunciaRemetente(
            nome="mini lote juridico", token_hash=hashlib.sha256(TOKEN.encode()).hexdigest()
        )
    )
    await db.commit()
    yield
    for t in _TABELAS:
        await db.execute(text(f"DELETE FROM {t}"))  # noqa: S608
    await db.execute(text("DELETE FROM chamados WHERE pedido_bling = :p"), {"p": PEDIDO_CHAMADO})
    await db.commit()


async def _sync(client, tabela, linhas):
    r = await client.post(f"/api/denuncia/sync/{tabela}", json={"linhas": linhas}, headers=H)
    assert r.status_code == 200, r.text


async def _lista(client) -> dict[str, dict]:
    r = await client.get("/api/juridico/processos")
    assert r.status_code == 200, r.text
    return {str(p["id"]): p for p in r.json()["itens"]}


async def _criar(client, **corpo) -> str:
    r = await client.post("/api/juridico/processos", json=corpo)
    assert r.status_code == 200, r.text
    return str(r.json()["processo"]["id"])


async def _quatro(client, db) -> dict[str, str]:
    """(e) do pedido: 1 Manual, 1 de Origem Logística incluído à mão, 1 ligado a caso (Caso 906,
    que foi ao advogado) e 1 ligado a chamado (encaminhado ao jurídico). Os dois primeiros sem nº
    (Pedido / Ref.), os ligados também sem nº."""
    manual = await _criar(client, origem="manual", pedido="TESTE-JUR-1")
    logistica = await _criar(
        client, origem="logistica", pedido="TESTE-JUR-L1", numero="0000567-01.2026.8.26.0001"
    )
    await _sync(
        client,
        "anuncios",
        [
            {
                "id": "A906",
                "marketplace": "Shopee",
                "shop_id": "906",
                "loja": "Loja de teste",
                "titulo": "Produto de teste",
                "propria": 0,
                "grupo": "GRUPO 1",
            },
        ],
    )
    await _sync(
        client,
        "casos",
        [
            {
                "id": 906,
                "codigo": "Caso 906",
                "anuncio_id": "A906",
                "titulo": "Caso de teste",
                "status": "Com jurídico",
                "aberto_em": "2026-12-01",
                "juridico": "Dr. Teste",
                "juridico_enviado_em": "2026-12-02 10:00:00",
            },
        ],
    )
    db.add(
        Chamado(
            origem="logistica",
            pedido_bling=PEDIDO_CHAMADO,
            canal="Mercado Livre",
            juridico_enviado_at=datetime(2026, 12, 3, 13, 0, tzinfo=UTC),
            juridico_obs="teste",
        )
    )
    await db.commit()
    lista = await _lista(client)  # a lista põe no painel o caso e o chamado (como hoje)
    caso = next(i for i, p in lista.items() if p["denuncia_caso_id"] == 906)
    chamado = next(i for i, p in lista.items() if p["pedido"] == PEDIDO_CHAMADO)
    assert lista[chamado]["origem"] == "logistica" and lista[chamado]["chamado_id"]
    return {"manual": manual, "logistica": logistica, "caso": caso, "chamado": chamado}


async def _ids_no_banco(db) -> set[str]:
    q = select(JuridicoProcesso.id).execution_options(populate_existing=True)
    return {str(i) for i in (await db.execute(q)).scalars().all()}


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


# ─────────────────────────────────────────── (e) o lote do pedido


@pytest.mark.asyncio
async def test_lote_sai_o_incluido_a_mao_e_o_ligado_a_caso_ou_chamado_volta_recusado(
    client, db, make_user, auth_as
):
    auth_as(await make_user(permissions=EXCLUI))
    p = await _quatro(client, db)
    ids = [p["manual"], p["logistica"], p["caso"], p["chamado"]]

    r = await client.post(URL, json={"ids": ids})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["excluidos"] == [p["manual"], p["logistica"]], (
        "saem os 2 incluídos à mão (a Origem não decide)"
    )
    assert out["notas"] == []
    assert out["recusados"] == [
        {"id": p["caso"], "nome": "Caso 906", "motivo": MOTIVO_AUTOMATICO},
        {"id": p["chamado"], "nome": PEDIDO_CHAMADO, "motivo": MOTIVO_AUTOMATICO},
    ], "o recusado volta com o motivo de hoje e o Pedido / Ref."
    assert (
        MOTIVO_AUTOMATICO
        == "esse processo veio de um caso/chamado e voltaria sozinho; não dá pra apagar"
    )
    assert await _ids_no_banco(db) == {p["caso"], p["chamado"]}, "os recusados ficam no banco"
    # a lista seguinte não traz de volta o que saiu (nem duplica os ligados)
    assert set(await _lista(client)) == {p["caso"], p["chamado"]}


@pytest.mark.asyncio
async def test_recusado_com_nº_volta_pelo_nº(client, db, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    p = await _quatro(client, db)
    r = await client.put(
        f"/api/juridico/processos/{p['caso']}", json={"numero": "0000906-00.2026.8.26.0100"}
    )
    assert r.status_code == 200, r.text
    out = (await client.post(URL, json={"ids": [p["caso"]]})).json()
    assert out == {
        "excluidos": [],
        "recusados": [
            {"id": p["caso"], "nome": "0000906-00.2026.8.26.0100", "motivo": MOTIVO_AUTOMATICO}
        ],
        "notas": [],
    }


@pytest.mark.asyncio
async def test_os_mesmos_efeitos_do_apagar_de_hoje_movimentacoes_saem_junto(
    client, db, make_user, auth_as
):
    auth_as(await make_user(permissions=EXCLUI))
    a = await _criar(client, origem="manual", pedido="TESTE-JUR-1")
    b = await _criar(client, origem="manual", pedido="TESTE-JUR-2")
    for pid in (a, b):
        r = await client.post(
            f"/api/juridico/processos/{pid}/movimentacoes",
            json={"data": "2026-12-05", "texto": "teste"},
        )
        assert r.status_code == 200, r.text
    out = (await client.post(URL, json={"ids": [a]})).json()
    assert out["excluidos"] == [a]
    q = select(JuridicoMovimentacao.processo_id).execution_options(populate_existing=True)
    assert [str(x) for x in (await db.execute(q)).scalars().all()] == [b], (
        "a movimentação do apagado sai junto; a do outro fica"
    )


@pytest.mark.asyncio
async def test_o_delete_de_hoje_continua_igual(client, db, make_user, auth_as):
    """O "apagar processo" de um (a rota de hoje) recusa o ligado com o mesmo código e apaga o à mão."""
    auth_as(await make_user(permissions=EXCLUI))
    p = await _quatro(client, db)
    r = await client.delete(f"/api/juridico/processos/{p['caso']}")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "juridico_processo_automatico"
    r = await client.delete(f"/api/juridico/processos/{p['chamado']}")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "juridico_processo_automatico"
    assert (await client.delete(f"/api/juridico/processos/{p['manual']}")).status_code == 200
    assert (await client.delete("/api/juridico/processos/999999999")).status_code == 404
    assert await _ids_no_banco(db) == {p["logistica"], p["caso"], p["chamado"]}


# ─────────────────────────────────────────── recusas que não param os outros


@pytest.mark.asyncio
async def test_id_que_nao_existe_e_recusado_e_os_outros_seguem(client, db, make_user, auth_as):
    auth_as(await make_user(permissions=EXCLUI))
    a = await _criar(client, origem="manual", pedido="TESTE-JUR-1")
    b = await _criar(client, origem="manual", pedido="TESTE-JUR-2")
    assert (await client.delete(f"/api/juridico/processos/{b}")).status_code == 200  # já saiu
    out = (await client.post(URL, json={"ids": [b, "abc", "99999999999999999999999", a]})).json()
    assert out["excluidos"] == [a]
    assert [(x["id"], x["motivo"]) for x in out["recusados"]] == [
        (b, MOTIVO_NAO_ENCONTRADO),
        ("abc", MOTIVO_NAO_ENCONTRADO),
        ("99999999999999999999999", MOTIVO_NAO_ENCONTRADO),
    ]
    assert await _ids_no_banco(db) == set()


@pytest.mark.asyncio
async def test_limite_de_1000(client, db, make_user, auth_as):
    auth_as(await make_user(permissions=EXCLUI))
    a = await _criar(client, origem="manual", pedido="TESTE-JUR-1")
    ids = [a] + [str(10_000_000 + i) for i in range(LIMITE)]
    assert len(ids) == LIMITE + 1
    out = (await client.post(URL, json={"ids": ids})).json()
    assert out["excluidos"] == []
    assert len(out["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in out["recusados"]} == {MOTIVO_LIMITE}
    assert await _ids_no_banco(db) == {a}, "nenhum sai"
    # 1.000 passa (os que não existem são recusados um a um; o de verdade sai)
    out = (await client.post(URL, json={"ids": ids[:LIMITE]})).json()
    assert out["excluidos"] == [a] and len(out["recusados"]) == LIMITE - 1


# ─────────────────────────────────────────── permissão


@pytest.mark.asyncio
async def test_sem_a_de_excluir_da_denuncia_sem_permissao_e_nada_muda(
    client, db, make_user, auth_as
):
    """(h) Com a de ver e editar da Denúncia, mas sem a de excluir: o servidor responde "sem
    permissão" (403, como o DELETE de hoje), também no "só conferir"; nada sai."""
    auth_as(await make_user(permissions=EXCLUI))
    a = await _criar(client, origem="manual", pedido="TESTE-JUR-1")
    auth_as(await make_user(permissions=SO_EDITA))
    for corpo in ({"ids": [a]}, {"ids": [a], "so_conferir": True}):
        r = await client.post(URL, json=corpo)
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["code"] == "forbidden"
    assert (await client.delete(f"/api/juridico/processos/{a}")).status_code == 403
    assert await _ids_no_banco(db) == {a}
    # sem nenhuma da Denúncia, também não
    auth_as(await make_user(permissions={"chamados": {"view": True, "delete": True}}))
    assert (await client.post(URL, json={"ids": [a]})).status_code == 403
    assert await _ids_no_banco(db) == {a}


# ─────────────────────────────────────────── só conferir (a janela)


@pytest.mark.asyncio
async def test_so_conferir_mostra_a_origem_e_sera_recusado_sem_apagar(
    client, db, make_user, auth_as
):
    auth_as(await make_user(permissions=EXCLUI))
    p = await _quatro(client, db)
    ids = [p["manual"], p["logistica"], p["caso"], p["chamado"], "424242424"]
    r = await client.post(URL, json={"ids": ids, "so_conferir": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["detalhes"] == {
        p["manual"]: "Manual",
        p["logistica"]: "Logística",
        p["caso"]: "Denúncia · será recusado: veio de um caso e voltaria sozinho",
        p["chamado"]: "Logística · será recusado: veio de um chamado e voltaria sozinho",
    }
    assert out["recusados"] == [
        {"id": "424242424", "nome": "424242424", "motivo": MOTIVO_NAO_ENCONTRADO}
    ]
    assert await _ids_no_banco(db) == {p["manual"], p["logistica"], p["caso"], p["chamado"]}, (
        "só conferir nunca apaga"
    )


# ─────────────────────────────────────────── o Histórico, como hoje


async def _exclusoes(db) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(
            HistoricoAlteracao.tabela == "juridico_processos", HistoricoAlteracao.operacao == "D"
        )
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(q)).scalars().all()


@pytest.mark.asyncio
async def test_historico_registra_cada_processo_como_a_exclusao_de_um(client, db, make_user):
    """A exclusão de hoje registra no Histórico (o gatilho da tabela, com a pessoa): o lote
    registra uma exclusão por processo que saiu, da mesma pessoa — também o que passa depois de
    um recusado — e nada do recusado."""
    eu = await make_user(permissions=EXCLUI)
    _logar(client, eu)
    p = await _quatro(client, db)
    c = await _criar(client, origem="manual", pedido="TESTE-JUR-3")

    # Hoje (um): o "apagar processo".
    assert (await client.delete(f"/api/juridico/processos/{c}")).status_code == 200
    de_um = await _exclusoes(db)
    assert [x.registro_id for x in de_um] == [c]
    assert de_um[0].ator_id == eu.id

    # O lote: o recusado no meio não registra; os dois incluídos à mão, sim.
    out = (
        await client.post(URL, json={"ids": [p["caso"], p["manual"], p["chamado"], p["logistica"]]})
    ).json()
    assert out["excluidos"] == [p["manual"], p["logistica"]]
    novas = (await _exclusoes(db))[len(de_um) :]
    assert sorted(x.registro_id for x in novas) == sorted([p["manual"], p["logistica"]])
    assert {x.ator_id for x in novas} == {eu.id}
    assert {x.antes["pedido"] for x in novas} == {"TESTE-JUR-1", "TESTE-JUR-L1"}
