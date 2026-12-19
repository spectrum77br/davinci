"""M-554 (07/12/2026): Cadastros › Banco — excluir vários de uma vez
(POST /api/bancos/excluir-varios, a peça da M-550).

Os testes do pedido que tocam o servidor, só no banco descartável (linhas "TESTE PADRAO", criadas e
apagadas aqui; nunca na produção):
(d)/(e) TESTE PADRAO 3 ligado a uma cota de teste do Consórcio (Grupo 0000, Cota 0000, Observação
    "TESTE PADRAO"): o "só conferir" diz "sem uso" do 1 e do 2 e "em uso em 1 cota do Consórcio" do
    3, e não apaga nada;
(f) a exclusão com os mesmos ids tira o 1 e o 2 e recusa o 3 com a frase de hoje ("Banco em uso em
    1 cota do Consórcio; troque antes de excluir"); o 3 e a cota ficam;
(h) quem não é administrador: a rota recusa os dois modos como o DELETE de hoje e nada sai;
(i) a exclusão de hoje registra no Histórico ("excluiu uma conta financeira", M-1118; pela ação: a
    tabela fica fora do gatilho), então o lote também: um evento com os 2 que saíram, pelo nome,
    sem agência e conta; o "só conferir" e o lote todo recusado não registram nada;
(j) só as linhas de teste: a cota de teste e o TESTE PADRAO 3 saem no fim.
E mais: a conferência de cada item é a do DELETE (contas, as arquivadas também, e cotas, contadas
como no 409; banco que não existe; id que nem é id), a recusa no meio não para os seguintes, e
1.001 ids recusam tudo sem apagar nada.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models import Banco, Company, FinanceiroConsorcio, HistoricoEvento, StoreInfo, UserRole
from app.services.excluir_varios import LIMITE, MOTIVO_LIMITE
from tests.cadastro_conta_financeira import no_cadastro
from tests.test_historico import _liberar, _logar

pytestmark = pytest.mark.asyncio

BASE = "/api/bancos"
LOTE = f"{BASE}/excluir-varios"
SEM_USO = "sem uso"
EM_USO_COTA = "Banco em uso em 1 cota do Consórcio; troque antes de excluir"


@pytest_asyncio.fixture(autouse=True)
async def _cadastro(db):
    """M-1118: os bancos de teste no cadastro Banco da conta financeira (o servidor grava o nome
    de lá, em minúsculas)."""
    await no_cadastro(db, *(f"TESTE PADRAO {n}" for n in range(1, 9)))


@pytest_asyncio.fixture
async def empresa(db) -> str:
    e = Company(razao_social="Teste Padrão LTDA", apelido="7buyers")
    db.add(e)
    await db.commit()
    return str(e.id)


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _banco(client, empresa_id: str, nome: str, agencia="0000", conta="0000-1") -> str:
    corpo = {"company_id": empresa_id, "banco": nome, "agencia": agencia, "conta": conta}
    r = await client.post(BASE, json=corpo)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _lote(client, ids, **extra) -> dict:
    r = await client.post(LOTE, json={"ids": [str(i) for i in ids], **extra})
    assert r.status_code == 200, r.text
    return r.json()


async def _nomes(client) -> list[str]:
    r = await client.get(BASE)
    assert r.status_code == 200, r.text
    return [x["banco"] for x in r.json()]


async def _cota_teste(db, banco_id: str) -> FinanceiroConsorcio:
    cota = FinanceiroConsorcio(grupo=0, cota=0, obs="TESTE PADRAO", banco_id=uuid.UUID(banco_id))
    db.add(cota)
    await db.commit()
    return cota


async def _eventos_lote(db) -> list[HistoricoEvento]:
    await db.commit()
    q = select(HistoricoEvento).where(HistoricoEvento.rota == LOTE).order_by(HistoricoEvento.id)
    return list((await db.execute(q.execution_options(populate_existing=True))).scalars().all())


# ================================================================ (d)–(f) e (j) do pedido


async def test_conferir_nao_apaga_e_excluir_tira_os_livres_e_recusa_o_em_uso(
    client, db, make_user, auth_as, empresa
):
    await _admin(make_user, auth_as)
    t1, t2, t3 = [await _banco(client, empresa, f"teste padrao {n}") for n in (1, 2, 3)]
    cota = await _cota_teste(db, t3)
    antes = await _nomes(client)
    assert antes == ["teste padrao 1", "teste padrao 2", "teste padrao 3"]

    # (e) 1ª chamada: a consulta (só conferir). Nada sai.
    conf = await _lote(client, [t1, t2, t3], so_conferir=True)
    assert conf == {
        "detalhes": {t1: SEM_USO, t2: SEM_USO, t3: "em uso em 1 cota do Consórcio"},
        "recusados": [],
    }
    assert await _nomes(client) == antes, "conferir nunca apaga"

    # (f) 2ª: a exclusão com os mesmos ids. O 1 e o 2 saem; o 3, recusado com a frase de hoje.
    r = await _lote(client, [t1, t2, t3], confirmados=[t3], vistos={t3: "em uso em 1 cota"})
    assert r == {
        "excluidos": [t1, t2],
        "recusados": [{"id": t3, "nome": "teste padrao 3 de 7buyers", "motivo": EM_USO_COTA}],
        "notas": [],
    }
    assert await _nomes(client) == ["teste padrao 3"]
    # A mesma frase do DELETE de um só (que não muda).
    d = await client.delete(f"{BASE}/{t3}")
    assert (d.status_code, d.json()) == (409, {"detail": EM_USO_COTA})

    # (j) só as linhas de teste: a cota de teste e o teste padrao 3.
    await db.delete(cota)
    await db.commit()
    assert (await _lote(client, [t3], so_conferir=True))["detalhes"] == {t3: SEM_USO}
    assert (await _lote(client, [t3]))["excluidos"] == [t3]
    assert await _nomes(client) == []
    assert await db.scalar(select(func.count()).select_from(FinanceiroConsorcio)) == 0


async def test_travas_por_item_num_lote_so(client, db, make_user, auth_as, empresa):
    """Num lote só: o em uso (contas, a arquivada também, e cota, contados como no 409), o livre, o
    que não existe e o que nem é id — cada um pela conferência do DELETE; a recusa do 1º não para
    os seguintes."""
    eu = await _admin(make_user, auth_as)
    usado = await _banco(client, empresa, "teste padrao 4")
    livre = await _banco(client, empresa, "teste padrao 5")
    for quando in (None, datetime.now(UTC)):
        conta = StoreInfo(user_id=eu.id, platform="ml", banco_id=uuid.UUID(usado))
        conta.archived_at = quando
        db.add(conta)
    await db.commit()
    await _cota_teste(db, usado)
    sumido = str(uuid.uuid4())
    ids = [usado, livre, sumido, "nao-e-id"]

    conf = await _lote(client, ids, so_conferir=True)
    assert conf["detalhes"] == {usado: "em uso em 2 contas e 1 cota do Consórcio", livre: SEM_USO}
    assert conf["recusados"] == [
        {"id": sumido, "nome": sumido, "motivo": "Banco não encontrado"},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": "Não encontrado."},
    ]
    r = await _lote(client, ids)
    assert r["excluidos"] == [livre]
    assert {x["id"]: x["motivo"] for x in r["recusados"]} == {
        usado: "Banco em uso em 2 contas e 1 cota do Consórcio; troque antes de excluir",
        sumido: "Banco não encontrado",
        "nao-e-id": "Não encontrado.",
    }
    assert await _nomes(client) == ["teste padrao 4"]
    # O DELETE de um só diz o mesmo uso (com o "Banco" do começo).
    d = await client.delete(f"{BASE}/{usado}")
    frase = "Banco em uso em 2 contas e 1 cota do Consórcio; troque antes de excluir"
    assert (d.status_code, d.json()) == (409, {"detail": frase})


async def test_contas_no_singular_e_no_plural(client, db, make_user, auth_as, empresa):
    eu = await _admin(make_user, auth_as)
    b = await _banco(client, empresa, "teste padrao 6")
    db.add(StoreInfo(user_id=eu.id, platform="ml", banco_id=uuid.UUID(b)))
    await db.commit()
    assert (await _lote(client, [b], so_conferir=True))["detalhes"] == {b: "em uso em 1 conta"}
    db.add(StoreInfo(user_id=eu.id, platform="ml", banco_id=uuid.UUID(b)))
    await db.commit()
    assert (await _lote(client, [b], so_conferir=True))["detalhes"] == {b: "em uso em 2 contas"}
    r = await _lote(client, [b])
    assert r["recusados"][0]["motivo"] == "Banco em uso em 2 contas; troque antes de excluir"


# ================================================================ 1.001 e (h) não administrador


async def test_mais_de_mil_recusa_tudo(client, db, make_user, auth_as, empresa):
    await _admin(make_user, auth_as)
    livre = await _banco(client, empresa, "teste padrao 7")
    ids = [str(uuid.uuid4()) for _ in range(LIMITE)] + [livre]
    assert len(ids) == 1001
    for extra in ({}, {"so_conferir": True}):
        r = await _lote(client, ids, **extra)
        assert len(r["recusados"]) == 1001
        assert {x["motivo"] for x in r["recusados"]} == {MOTIVO_LIMITE}
        assert not r.get("excluidos") and not r.get("detalhes")
    assert await _nomes(client) == ["teste padrao 7"]


async def test_h_nao_administrador_recusado_nos_dois_modos(client, db, make_user, auth_as, empresa):
    await _admin(make_user, auth_as)
    livre = await _banco(client, empresa, "teste padrao 8")
    telas = ("lojas_info", "financeiro_consorcio", "empresa")
    tudo = {"view": True, "edit": True, "delete": True}
    auth_as(await make_user(permissions=dict.fromkeys(telas, tudo)))
    for extra in ({}, {"so_conferir": True}):
        r = await client.post(LOTE, json={"ids": [livre], **extra})
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "admin_only")
    # O mesmo do DELETE de um só, de hoje.
    r = await client.delete(f"{BASE}/{livre}")
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "admin_only")
    assert (await db.execute(select(Banco.banco))).scalars().all() == ["teste padrao 8"]


# ================================================================ (i) Histórico


async def test_i_historico_como_o_do_delete(client, db, make_user, empresa):
    """O DELETE de hoje registra "excluiu uma conta financeira" (pela ação; M-1118). O lote
    registra um evento com os que saíram, pelo nome; nunca a agência e a conta; o "só conferir" e
    o lote todo recusado não registram nada."""
    eu = await make_user(role=UserRole.ADMIN)
    await _liberar(db, eu)
    _logar(client, eu)
    t1, t2, t3 = [
        await _banco(client, empresa, f"teste padrao {n}", f"AG-55{n}", f"CC-77{n}")
        for n in (1, 2, 3)
    ]
    cota = await _cota_teste(db, t3)

    await _lote(client, [t1, t2, t3], so_conferir=True)
    assert await _eventos_lote(db) == [], "conferir não registra"
    r = await _lote(client, [t3])
    assert r["excluidos"] == []
    assert await _eventos_lote(db) == [], "o lote todo recusado não registra"

    r = await _lote(client, [t1, t2, t3])
    assert r["excluidos"] == [t1, t2]
    [evento] = await _eventos_lote(db)
    assert (evento.acao, evento.itens_texto, evento.n_alteracoes, evento.corpo) == (
        "excluiu contas financeiras (várias de uma vez)",
        "teste padrao 1 de 7buyers · teste padrao 2 de 7buyers",
        0,
        None,
    )
    assert str(evento.ator_id) == str(eu.id)

    tela = await client.get("/api/historico")
    assert tela.status_code == 200, tela.text
    assert not any(x in tela.text for x in ("AG-55", "CC-77")), "sem agência e conta"
    item = tela.json()["items"][0]
    assert (item["acao"], item["itens"], item["tela"]) == (
        "excluiu contas financeiras (várias de uma vez)",
        "teste padrao 1 de 7buyers · teste padrao 2 de 7buyers",
        "Cadastros › Financeiro › Conta financeira",
    )

    # (j) e o DELETE de hoje segue igual: sem a cota de teste, o 3 sai com "excluiu uma conta
    # financeira" (M-1118: a frase diz conta financeira).
    await db.delete(cota)
    await db.commit()
    assert (await client.delete(f"{BASE}/{t3}")).status_code == 204
    excluiu = (await client.get("/api/historico")).json()["items"][0]["acao"]
    assert excluiu == "excluiu uma conta financeira"
    assert len(await _eventos_lote(db)) == 1
