"""M-558 (07/12/2026, pedido do dono; regra 18, a peça da M-550): Cadastros › Threema › Grupos e
Contatos externos excluem os MARCADOS de uma vez — POST /api/threema/grupos/excluir-varios e
/api/threema/contatos/excluir-varios (contrato em app/services/excluir_varios.py).

Cada id passa pela MESMA exclusão do DELETE de hoje (`apagar_grupo` / `apagar_contato`):
- só administrador: quem não é recebe 403 nas duas rotas (também no "só conferir") e nada muda;
- o grupo usado por um envio e o contato numa lista (do Cadastro ou da configuração antiga) são
  recusados com a MESMA frase do 409 de hoje e ficam lá; os outros saem;
- o que já saiu / não existe: a frase do 404 de hoje; cada um sai inteiro ou não sai (o contato
  cujo espelho falha no meio volta inteiro) e a recusa não para os seguintes;
- até 1.000 de uma vez: 1.001 recusa todos sem mexer em nenhum;
- o "só conferir" (a mesma URL) só lê: o detalhe é o texto da coluna Uso de hoje ("usado em 1
  envio", "não está em nenhum envio"; no contato, as listas ou "—"), e nada sai;
- o Histórico fica como o do DELETE de um: uma exclusão por grupo/contato que sai, da pessoa; o
  "só conferir" não registra nada;
- nenhum ID do Threema inteiro sai na resposta.
Só grupos e contatos criados pelo próprio teste (banco de teste).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models import HistoricoAlteracao, ThreemaContato, ThreemaGrupo, UserRole
from app.routers import threema_envios as rota
from app.security.jwt import issue_session_token
from app.services import threema, threema_envios
from app.services.excluir_varios import LIMITE, MOTIVO_FALHA, MOTIVO_LIMITE
from app.services.threema_catalogo import K
from tests.test_threema_resolver import desmigrar
from tests.threema_cadastro_apoio import (  # noqa: F401 — fixture
    ID,
    limpar_ouvidoria,
    montar,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("limpar_ouvidoria")]

GRUPOS = "/api/threema/grupos/excluir-varios"
CONTATOS = "/api/threema/contatos/excluir-varios"
# Um envio do Mac (lê o Cadastro): pôr um grupo ou contato nele deixa "em uso".
_MAC = K.CHAMADOS_FRETE_ML_RELATORIO_NOITE


@pytest.fixture(autouse=True)
def _cache():
    threema_envios.limpar_cache()
    yield
    threema_envios.limpar_cache()


async def _grupo(client, nome: str) -> dict:
    r = await client.post("/api/threema/grupos", json={"nome": nome})
    assert r.status_code == 201, r.text
    return r.json()


async def _contato(client, nome: str, rid: str) -> dict:
    r = await client.post("/api/threema/contatos", json={"nome": nome, "threema_id": rid})
    assert r.status_code == 201, r.text
    return r.json()


async def _usar_no_mac(client, *refs: dict) -> None:
    r = await client.patch(f"/api/threema/envios/{_MAC}", json={"destinatarios": list(refs)})
    assert r.status_code == 200, r.text


async def _nomes(db, modelo) -> list[str]:
    q = select(modelo.nome).order_by(modelo.nome).execution_options(populate_existing=True)
    return list((await db.execute(q)).scalars())


def _sem_id(texto: str) -> None:
    for quem, rid in ID.items():
        assert rid not in texto, f"o ID de {quem} vazou"


# ─────────────────────────────────────────── grupos


async def test_grupos_marcados_saem_e_o_em_uso_e_recusado_com_a_frase_do_409(
    db, monkeypatch, client, make_user, auth_as
):
    """(c)/(d): C livre e D em uso por um envio; D é recusado com a frase do DELETE de hoje,
    fica lá, e o C sai. Liberado, o D sai também."""
    await montar(db, monkeypatch)
    auth_as(await make_user(role=UserRole.ADMIN))
    c = await _grupo(client, "TESTE C")
    d = await _grupo(client, "TESTE D")
    await _usar_no_mac(client, {"tipo": "grupo", "id": d["id"]})
    hoje = await client.delete(f"/api/threema/grupos/{d['id']}")
    assert hoje.status_code == 409
    frase_409 = hoje.json()["detail"]["message"]
    sumido = str(uuid.uuid4())

    r = await client.post(GRUPOS, json={"ids": [c["id"], d["id"], sumido, "nao-e-uuid"]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [c["id"]]
    recusados = {x["id"]: x for x in corpo["recusados"]}
    assert recusados[d["id"]] == {"id": d["id"], "nome": "TESTE D", "motivo": frase_409}
    assert recusados[sumido]["motivo"] == "Esse grupo não existe mais."
    assert recusados["nao-e-uuid"]["motivo"] == "Não encontrado."
    assert await _nomes(db, ThreemaGrupo) == ["TESTE D"]

    # liberar e excluir D
    await _usar_no_mac(client)
    r = await client.post(GRUPOS, json={"ids": [d["id"]]})
    assert r.json() == {"excluidos": [d["id"]], "recusados": [], "notas": []}
    assert await _nomes(db, ThreemaGrupo) == []
    # e o DELETE de um só continua
    e = await _grupo(client, "TESTE E")
    assert (await client.delete(f"/api/threema/grupos/{e['id']}")).status_code == 204


async def test_so_conferir_grupos_e_o_uso_da_tela_e_nao_apaga(
    db, monkeypatch, client, make_user, auth_as
):
    await montar(db, monkeypatch)
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _grupo(client, "TESTE A")
    b = await _grupo(client, "TESTE B")
    await _usar_no_mac(client, {"tipo": "grupo", "id": b["id"]})
    sumido = str(uuid.uuid4())

    r = await client.post(
        GRUPOS,
        json={
            "ids": [a["id"], b["id"], sumido],
            "so_conferir": True,
            "confirmados": [a["id"], b["id"]],
        },
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["detalhes"] == {a["id"]: "não está em nenhum envio", b["id"]: "usado em 1 envio"}
    assert corpo["recusados"] == [
        {"id": sumido, "nome": sumido, "motivo": "Esse grupo não existe mais."}
    ]
    assert await _nomes(db, ThreemaGrupo) == ["TESTE A", "TESTE B"], "conferir não apaga nada"
    # O mesmo texto da coluna Uso (da lista que a tela lê).
    lista = {g["id"]: g for g in (await client.get("/api/threema/pessoas")).json()["grupos"]}
    for g in (a, b):
        assert corpo["detalhes"][g["id"]] == rota.uso_grupo_texto(lista[g["id"]]["usado_em"])


async def test_texto_do_uso_igual_ao_da_tela():
    """Os envios distintos ("usado em 2 envios" com duas regras do mesmo envio contando uma)."""
    assert rota.uso_grupo_texto([]) == "não está em nenhum envio"
    assert rota.uso_grupo_texto([{"chave": "a", "nome": "A"}]) == "usado em 1 envio"
    usos = [{"chave": "a", "nome": "A"}, {"chave": "a", "nome": "A"}, {"chave": "b", "nome": "B"}]
    assert rota.uso_grupo_texto(usos) == "usado em 2 envios"
    assert rota.uso_contato_texto([]) == "—"
    assert rota.uso_contato_texto([{"nome": "A"}, {"nome": "grupo X"}]) == "A, grupo X"


# ─────────────────────────────────────────── contatos


async def test_contatos_marcados_saem_e_o_em_uso_e_recusado(
    db, monkeypatch, client, make_user, auth_as
):
    """(e)/(f): L livre sai (e sai do espelho antigo); M num grupo é recusado com a frase do 409
    de hoje e fica; o "só conferir" mostra as listas de M e "—" no L."""
    await montar(db, monkeypatch)
    auth_as(await make_user(role=UserRole.ADMIN))
    livre = await _contato(client, "TESTE L", "TSTK0011")
    usado = await _contato(client, "TESTE M", "TSTK0012")
    g = await _grupo(client, "TESTE G")
    r = await client.patch(
        f"/api/threema/grupos/{g['id']}", json={"membros": [{"tipo": "contato", "id": usado["id"]}]}
    )
    assert r.status_code == 200, r.text
    hoje = await client.delete(f"/api/threema/contatos/{usado['id']}")
    assert hoje.status_code == 409
    frase_409 = hoje.json()["detail"]["message"]

    r = await client.post(CONTATOS, json={"ids": [livre["id"], usado["id"]], "so_conferir": True})
    assert r.status_code == 200, r.text
    assert r.json()["detalhes"] == {livre["id"]: "—", usado["id"]: "grupo TESTE G"}
    assert "TESTE L" in await _nomes(db, ThreemaContato), "conferir não apaga nada"

    r = await client.post(CONTATOS, json={"ids": [livre["id"], usado["id"]]})
    assert r.status_code == 200, r.text
    _sem_id(r.text)
    corpo = r.json()
    assert corpo["excluidos"] == [livre["id"]]
    assert corpo["recusados"] == [{"id": usado["id"], "nome": "TESTE M", "motivo": frase_409}]
    assert "TESTE L" not in await _nomes(db, ThreemaContato)
    assert "TESTE M" in await _nomes(db, ThreemaContato)
    seletor = {x["id"] for x in await threema.diretorio(db)}
    assert "TSTK0011" not in seletor, "saiu do seletor antigo"

    # liberar e excluir
    await client.patch(f"/api/threema/grupos/{g['id']}", json={"membros": []})
    r = await client.post(CONTATOS, json={"ids": [usado["id"]]})
    assert r.json()["excluidos"] == [usado["id"]]
    assert await _nomes(db, ThreemaContato) == ["Roma"], "o Roma não foi tocado"


async def test_contato_da_configuracao_antiga_mostra_as_listas_e_e_recusado(
    db, monkeypatch, client, make_user, auth_as
):
    """O Roma recebe hoje pelas listas antigas: o detalhe é o Uso da tela (as listas) e a
    exclusão é recusada com a frase do 409 de hoje, sem o ID."""
    desmigrar(monkeypatch, K.DENUNCIA_RELATORIO_DIARIO, K.OUVIDORIA_VIGIA_CORREIOS)
    c = await montar(db, monkeypatch)
    auth_as(await make_user(role=UserRole.ADMIN))
    roma = str(c.roma.id)
    tela = {x["id"]: x for x in (await client.get("/api/threema/pessoas")).json()["contatos"]}
    uso_da_tela = ", ".join(u["nome"] for u in tela[roma]["usado_em"])
    assert "configuração antiga" in uso_da_tela
    hoje = await client.delete(f"/api/threema/contatos/{roma}")
    assert hoje.status_code == 409

    r = await client.post(CONTATOS, json={"ids": [roma], "so_conferir": True})
    _sem_id(r.text)
    assert r.json()["detalhes"] == {roma: uso_da_tela}

    r = await client.post(CONTATOS, json={"ids": [roma]})
    _sem_id(r.text)
    assert r.json()["recusados"] == [
        {"id": roma, "nome": "Roma", "motivo": hoje.json()["detail"]["message"]}
    ]
    assert await db.get(ThreemaContato, c.roma.id, populate_existing=True) is not None


async def test_contato_que_falha_no_meio_volta_inteiro_e_o_seguinte_sai(
    db, monkeypatch, client, make_user, auth_as
):
    """O espelho do seletor antigo cai no 1º: ele volta inteiro (continua lá e no espelho); o
    2º sai como hoje."""
    await montar(db, monkeypatch)
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _contato(client, "TESTE A", "TSTK0021")
    b = await _contato(client, "TESTE B", "TSTK0022")
    original = threema.espelhar_contatos
    vezes = {"n": 0}

    async def espelho_que_cai_uma_vez(session):
        vezes["n"] += 1
        if vezes["n"] == 1:
            raise RuntimeError("caiu")
        return await original(session)

    monkeypatch.setattr(threema, "espelhar_contatos", espelho_que_cai_uma_vez)
    r = await client.post(CONTATOS, json={"ids": [a["id"], b["id"]]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [b["id"]]
    assert corpo["recusados"] == [{"id": a["id"], "nome": "TESTE A", "motivo": MOTIVO_FALHA}]
    assert await _nomes(db, ThreemaContato) == ["Roma", "TESTE A"]
    rids = {x["id"] for x in await threema.diretorio(db)}
    assert "TSTK0021" in rids and "TSTK0022" not in rids


# ─────────────────────────────────────────── travas comuns às duas rotas


@pytest.mark.parametrize("url", [GRUPOS, CONTATOS])
async def test_nao_administrador_e_recusado(db, monkeypatch, client, make_user, auth_as, url):
    c = await montar(db, monkeypatch)
    auth_as(await make_user(role=UserRole.ADMIN))
    g = await _grupo(client, "TESTE A")
    ids = [g["id"], str(c.roma.id)]
    gerente = await make_user(email="sa.geral@tutamail.com", role=UserRole.USER)
    auth_as(gerente)
    for corpo in ({"ids": ids}, {"ids": ids, "so_conferir": True}):
        r = await client.post(url, json=corpo)
        assert r.status_code == 403, r.text
    assert await _nomes(db, ThreemaGrupo) == ["TESTE A"]
    assert await _nomes(db, ThreemaContato) == ["Roma"]


@pytest.mark.parametrize("url", [GRUPOS, CONTATOS])
async def test_mil_e_um_ids_recusa_todos_sem_mexer(
    db, monkeypatch, client, make_user, auth_as, url
):
    await montar(db, monkeypatch)
    auth_as(await make_user(role=UserRole.ADMIN))
    g = await _grupo(client, "TESTE A")
    livre = await _contato(client, "TESTE L", "TSTK0031")
    real = g["id"] if url == GRUPOS else livre["id"]
    ids = [real, *(str(uuid.uuid4()) for _ in range(LIMITE))]
    for corpo in ({"ids": ids}, {"ids": ids, "so_conferir": True}):
        r = await client.post(url, json=corpo)
        assert r.status_code == 200, r.text
        resposta = r.json()
        assert len(resposta["recusados"]) == LIMITE + 1
        assert {x["motivo"] for x in resposta["recusados"]} == {MOTIVO_LIMITE}
        assert not resposta.get("excluidos") and not resposta.get("detalhes")
    assert await _nomes(db, ThreemaGrupo) == ["TESTE A"]
    assert await _nomes(db, ThreemaContato) == ["Roma", "TESTE L"]


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _exclusoes(db, tabela: str) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == tabela, HistoricoAlteracao.operacao == "D")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(q)).scalars().all())


async def _registros(db) -> int:
    return (await db.execute(select(func.count()).select_from(HistoricoAlteracao))).scalar_one()


async def test_historico_registra_cada_um_como_o_delete_de_hoje(db, monkeypatch, client, make_user):
    """Pelo login de verdade (não pelo `auth_as`): o DELETE de um grupo registra uma exclusão da
    pessoa; o lote registra uma por grupo/contato que sai, da pessoa; o recusado e o "só
    conferir" não registram nada."""
    await montar(db, monkeypatch)
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    hoje = await _grupo(client, "TESTE HOJE")
    a = await _grupo(client, "TESTE A")
    b = await _grupo(client, "TESTE B")
    usado = await _grupo(client, "TESTE USADO")
    await _usar_no_mac(client, {"tipo": "grupo", "id": usado["id"]})
    contato = await _contato(client, "TESTE L", "TSTK0041")

    assert (await client.delete(f"/api/threema/grupos/{hoje['id']}")).status_code == 204
    de_um = await _exclusoes(db, "threema_grupo")
    assert [x.registro_id for x in de_um] == [hoje["id"]]
    assert de_um[0].ator_id == eu.id

    antes = await _registros(db)
    ids = [a["id"], usado["id"], b["id"]]
    r = await client.post(GRUPOS, json={"ids": ids, "so_conferir": True})
    assert r.status_code == 200 and len(r.json()["detalhes"]) == 3
    assert await _registros(db) == antes, "o só conferir não registra nada"

    sumido = str(uuid.uuid4())
    r = await client.post(GRUPOS, json={"ids": [sumido, *ids]})
    assert r.json()["excluidos"] == [a["id"], b["id"]]
    assert {x["id"] for x in r.json()["recusados"]} == {sumido, usado["id"]}
    novas = (await _exclusoes(db, "threema_grupo"))[len(de_um) :]
    assert sorted(x.registro_id for x in novas) == sorted([a["id"], b["id"]])
    assert {x.ator_id for x in novas} == {eu.id}
    assert {x.antes["nome"] for x in novas} == {"TESTE A", "TESTE B"}

    r = await client.post(CONTATOS, json={"ids": [contato["id"]]})
    assert r.json()["excluidos"] == [contato["id"]]
    saiu = await _exclusoes(db, "threema_contato")
    assert [(x.registro_id, x.ator_id) for x in saiu] == [(contato["id"], eu.id)]
