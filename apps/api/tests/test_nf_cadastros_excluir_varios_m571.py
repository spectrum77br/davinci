"""M-571 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): NF Faturador › Cadastros
(Faturador, Etiqueta e Impressão) exclui os cadastros MARCADOS de uma vez — POST
/api/nf-cadastro/excluir-varios, com o `tipo` da sub-aba (contrato em
app/services/excluir_varios.py). O "remover" saiu da janela de edição; os três DELETE continuam.

Cada id passa pela MESMA exclusão do "remover" de hoje (`routers/nf._remover`), sem regra nova:
- a permissão de hoje: `nf_faturador` › excluir (administrador sempre); quem só vê ou edita leva
  403 e nada sai;
- o id é procurado SÓ na tabela do tipo: o de outra sub-aba (a etiqueta mandada como faturador) e o
  que já saiu voltam recusados como não encontrados, e não param os outros; o recusado fica;
- os mesmos efeitos do DELETE de hoje: sem conferência de uso — a conta que usava fica sem o
  cadastro (FK SET NULL), a impressão adicional da conta sai junto (cascata);
- o item que quebra no meio volta inteiro e os outros seguem;
- até 1.000 de uma vez: 1.001 recusa todos sem apagar nenhum;
- sem detalhe por item: o "só conferir" é recusado sem apagar;
- o Histórico registra cada um como hoje registra o "remover" de um (o gatilho da tabela), com a
  pessoa.
Só cadastros criados pelo próprio teste (banco de teste), com nomes "TESTE-".
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.main import app
from app.models import (
    HistoricoAlteracao,
    NfEtiqueta,
    NfFaturador,
    NfImpressao,
    StoreInfo,
    StoreInfoImpressao,
    UserRole,
)
from app.routers import nf as rota_nf
from app.security.jwt import issue_session_token
from app.services.excluir_varios import LIMITE, MOTIVO_FALHA, MOTIVO_LIMITE, MOTIVO_SEM_CONFERENCIA

URL = "/api/nf-cadastro/excluir-varios"
SUMIU = {
    "faturador": "Faturador não encontrado.",
    "etiqueta": "Etiqueta não encontrada.",
    "impressao": "Impressão não encontrada.",
}
MODELO = {"faturador": NfFaturador, "etiqueta": NfEtiqueta, "impressao": NfImpressao}
CAMPO_NOME = {"faturador": "nome", "etiqueta": "plataforma", "impressao": "tipo"}
ROTA_DELETE = {"faturador": "faturadores", "etiqueta": "etiquetas", "impressao": "impressoes"}
TIPOS = ("faturador", "etiqueta", "impressao")


async def _criar(db, tipo: str, *nomes: str) -> dict[str, str]:
    """Cadastros de teste do tipo, pelo nome da 1ª coluna (Nome, Plataforma, Tipo)."""
    objs = {}
    for n in nomes:
        if tipo == "faturador":
            objs[n] = NfFaturador(nome=n, modo="bling")
        elif tipo == "etiqueta":
            objs[n] = NfEtiqueta(plataforma=n)
        else:
            objs[n] = NfImpressao(tipo=n)
    db.add_all(objs.values())
    await db.commit()
    return {n: str(o.id) for n, o in objs.items()}


async def _ids(db, tipo: str) -> set[str]:
    m = MODELO[tipo]
    q = select(m.id).execution_options(populate_existing=True)
    return {str(i) for i in (await db.execute(q)).scalars().all()}


async def _admin(make_user, auth_as):
    eu = await make_user(role=UserRole.ADMIN)
    auth_as(eu)
    return eu


# ─────────────────────────────────────────── excluir as marcadas, nas três sub-abas


@pytest.mark.asyncio
@pytest.mark.parametrize("tipo", TIPOS)
async def test_exclui_so_as_marcadas_como_o_remover_de_hoje(db, client, make_user, auth_as, tipo):
    await _admin(make_user, auth_as)
    c = await _criar(db, tipo, "TESTE-1", "TESTE-2", "TESTE-3")

    r = await client.post(URL, json={"tipo": tipo, "ids": [c["TESTE-1"], c["TESTE-2"]]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [c["TESTE-1"], c["TESTE-2"]], "recusados": [], "notas": []}
    assert await _ids(db, tipo) == {c["TESTE-3"]}, "só as marcadas saem"

    # O DELETE de hoje (um por vez) continua igual: 204 e, de novo, 404 com o código de sempre.
    r = await client.delete(f"/api/nf-cadastro/{ROTA_DELETE[tipo]}/{c['TESTE-3']}")
    assert r.status_code == 204, r.text
    r = await client.delete(f"/api/nf-cadastro/{ROTA_DELETE[tipo]}/{c['TESTE-3']}")
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": f"nf_{tipo}_not_found"}
    assert await _ids(db, tipo) == set()


@pytest.mark.asyncio
@pytest.mark.parametrize("tipo", TIPOS)
async def test_recusado_fica_e_nao_para_os_outros(db, client, make_user, auth_as, tipo):
    """O que já saiu, o que não é id e o repetido: só a aceita sai; a recusada (que já não
    existia) volta com o motivo e o id; a repetida conta uma vez."""
    await _admin(make_user, auth_as)
    c = await _criar(db, tipo, "TESTE-1", "TESTE-2")
    sumida = str(uuid.uuid4())

    r = await client.post(
        URL, json={"tipo": tipo, "ids": [sumida, c["TESTE-1"], "nao-e-id", c["TESTE-1"]]}
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [c["TESTE-1"]]
    assert corpo["recusados"] == [
        {"id": sumida, "nome": sumida, "motivo": SUMIU[tipo]},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": SUMIU[tipo]},
    ]
    assert await _ids(db, tipo) == {c["TESTE-2"]}, "a não marcada fica"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tipo_do_id", "tipo_pedido"),
    [(a, b) for a in TIPOS for b in TIPOS if a != b],
)
async def test_tipo_errado_e_recusado_como_nao_encontrado(
    db, client, make_user, auth_as, tipo_do_id, tipo_pedido
):
    """(g) A etiqueta TESTE- mandada como faturador (e todas as trocas): o id é procurado só na
    tabela do tipo pedido, então volta "não encontrado" e NADA sai de nenhuma das tabelas; a do
    tipo certo, no mesmo lote, sai."""
    await _admin(make_user, auth_as)
    errado = (await _criar(db, tipo_do_id, "TESTE-outra-aba"))["TESTE-outra-aba"]
    certo = (await _criar(db, tipo_pedido, "TESTE-certo"))["TESTE-certo"]

    r = await client.post(URL, json={"tipo": tipo_pedido, "ids": [errado, certo]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [certo]
    assert r.json()["recusados"] == [{"id": errado, "nome": errado, "motivo": SUMIU[tipo_pedido]}]
    assert await _ids(db, tipo_do_id) == {errado}, "a da outra sub-aba fica"
    assert await _ids(db, tipo_pedido) == set()


@pytest.mark.asyncio
@pytest.mark.parametrize("tipo", ["", "faturadores", "conta", "FATURADOR "])
async def test_tipo_invalido_recusa_o_pedido_inteiro(db, client, make_user, auth_as, tipo):
    await _admin(make_user, auth_as)
    c = await _criar(db, "faturador", "TESTE-1")
    r = await client.post(URL, json={"tipo": tipo, "ids": [c["TESTE-1"]]})
    if tipo == "FATURADOR ":  # o tipo sem diferença de maiúscula e espaço vale
        assert r.status_code == 200, r.text
        assert r.json()["excluidos"] == [c["TESTE-1"]]
        return
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == {
        "code": "tipo_invalido",
        "mensagem": "Escolha Faturador, Etiqueta ou Impressão.",
    }
    assert await _ids(db, "faturador") == {c["TESTE-1"]}


@pytest.mark.asyncio
async def test_mesmos_efeitos_do_remover_de_hoje_nas_contas(db, client, make_user, auth_as):
    """Sem conferência de uso (como hoje): a conta que usava o faturador, a etiqueta e a impressão
    fica sem eles (SET NULL) e a impressão adicional dela sai junto (cascata) — o MESMO que o
    DELETE de hoje faz com um cadastro do mesmo jeito. Só banco de teste, conta de teste."""
    eu = await _admin(make_user, auth_as)
    fat = await _criar(db, "faturador", "TESTE-lote", "TESTE-hoje")
    etq = await _criar(db, "etiqueta", "TESTE-lote", "TESTE-hoje")
    imp = await _criar(db, "impressao", "TESTE-lote", "TESTE-hoje", "TESTE-fica")

    def conta(n: str) -> StoreInfo:
        return StoreInfo(
            user_id=eu.id,
            platform="ml",
            account_name=f"TESTE-conta-{n}",
            nf_faturador_id=uuid.UUID(fat[n]),
            nf_faturador_produto_id=uuid.UUID(fat[n]),
            nf_etiqueta_id=uuid.UUID(etq[n]),
            nf_impressao_id=uuid.UUID(imp["TESTE-fica"]),
        )

    contas = {n: conta(n) for n in ("TESTE-lote", "TESTE-hoje")}
    db.add_all(contas.values())
    await db.flush()
    db.add_all(
        StoreInfoImpressao(store_info_id=contas[n].id, nf_impressao_id=uuid.UUID(imp[n]))
        for n in contas
    )
    await db.commit()

    for tipo, c in (("faturador", fat), ("etiqueta", etq), ("impressao", imp)):
        r = await client.post(URL, json={"tipo": tipo, "ids": [c["TESTE-lote"]]})
        assert r.json()["excluidos"] == [c["TESTE-lote"]], r.text
        r = await client.delete(f"/api/nf-cadastro/{ROTA_DELETE[tipo]}/{c['TESTE-hoje']}")
        assert r.status_code == 204, r.text

    for n, si in contas.items():
        await db.refresh(si)
        assert (si.nf_faturador_id, si.nf_faturador_produto_id, si.nf_etiqueta_id) == (
            None,
            None,
            None,
        ), n
        assert si.nf_impressao_id == uuid.UUID(imp["TESTE-fica"]), "a impressão não marcada fica"
    adicionais = (await db.execute(select(StoreInfoImpressao))).scalars().all()
    assert adicionais == [], "a impressão adicional sai junto, no lote como no DELETE"


@pytest.mark.asyncio
async def test_item_que_quebra_no_meio_volta_inteiro(db, client, make_user, auth_as, monkeypatch):
    """O TESTE-2 apaga e então quebra (erro inesperado no meio do item): volta inteiro, com a
    frase simples e o nome; os outros saem."""
    await _admin(make_user, auth_as)
    c = await _criar(db, "etiqueta", "TESTE-1", "TESTE-2", "TESTE-3")
    original = rota_nf._remover

    async def quebra_no_2(session, obj, evento):
        if str(obj.id) == c["TESTE-2"]:
            await session.delete(obj)
            await session.flush()
            raise RuntimeError("quebrou no meio")
        await original(session, obj, evento)

    monkeypatch.setattr(rota_nf, "_remover", quebra_no_2)
    ids = [c["TESTE-1"], c["TESTE-2"], c["TESTE-3"]]
    r = await client.post(URL, json={"tipo": "etiqueta", "ids": ids})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [c["TESTE-1"], c["TESTE-3"]]
    assert r.json()["recusados"] == [
        {"id": c["TESTE-2"], "nome": "TESTE-2", "motivo": MOTIVO_FALHA}
    ]
    assert await _ids(db, "etiqueta") == {c["TESTE-2"]}, "o TESTE-2 não sai pela metade"


# ─────────────────────────────────────────── a permissão de hoje


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "permissao",
    [
        None,
        {"view": True},
        {"view": True, "edit": True},
        {"view": True, "edit": True, "delete": False},
    ],
)
async def test_sem_a_permissao_de_excluir_e_recusado(db, client, make_user, auth_as, permissao):
    """Quem não tem `nf_faturador` › excluir (só vê, ou vê e edita) não exclui nada: 403, como o
    DELETE de hoje."""
    pessoa = await make_user(permissions={"nf_faturador": permissao} if permissao else None)
    c = await _criar(db, "faturador", "TESTE-1")
    auth_as(pessoa)
    assert pessoa.role == UserRole.USER

    r = await client.post(URL, json={"tipo": "faturador", "ids": [c["TESTE-1"]]})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "forbidden"
    r = await client.delete(f"/api/nf-cadastro/faturadores/{c['TESTE-1']}")
    assert r.status_code == 403, "o DELETE de hoje recusa do mesmo jeito"
    assert await _ids(db, "faturador") == {c["TESTE-1"]}


@pytest.mark.asyncio
async def test_com_a_permissao_de_excluir_quem_nao_e_administrador_exclui(
    db, client, make_user, auth_as
):
    """A permissão de hoje, não "só administrador": quem tem `nf_faturador` › excluir exclui (como
    no DELETE de hoje). Ninguém ganha nem perde acesso."""
    pessoa = await make_user(
        permissions={"nf_faturador": {"view": True, "edit": False, "delete": True}}
    )
    c = await _criar(db, "impressao", "TESTE-1", "TESTE-2")
    auth_as(pessoa)
    r = await client.post(URL, json={"tipo": "impressao", "ids": [c["TESTE-1"]]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [c["TESTE-1"]]
    r = await client.delete(f"/api/nf-cadastro/impressoes/{c['TESTE-2']}")
    assert r.status_code == 204
    assert await _ids(db, "impressao") == set()


# ─────────────────────────────────────────── limite, só conferir, lista vazia


@pytest.mark.asyncio
async def test_mil_e_um_recusa_todos_sem_apagar(db, client, make_user, auth_as):
    await _admin(make_user, auth_as)
    c = await _criar(db, "faturador", "TESTE-1")
    ids = [c["TESTE-1"], *(str(uuid.uuid4()) for _ in range(LIMITE))]

    r = await client.post(URL, json={"tipo": "faturador", "ids": ids})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _ids(db, "faturador") == {c["TESTE-1"]}

    # 1.001 ids que não existem: recusa todos (pelo limite, antes de procurar).
    inexistentes = [str(uuid.uuid4()) for _ in range(LIMITE + 1)]
    r = await client.post(URL, json={"tipo": "etiqueta", "ids": inexistentes})
    assert r.json()["excluidos"] == []
    assert [x["id"] for x in r.json()["recusados"]] == inexistentes
    assert {x["motivo"] for x in r.json()["recusados"]} == {MOTIVO_LIMITE}

    # Mil cabem: o primeiro sai, os que não existem voltam recusados.
    r = await client.post(URL, json={"tipo": "faturador", "ids": ids[:LIMITE]})
    assert r.json()["excluidos"] == [c["TESTE-1"]]
    assert len(r.json()["recusados"]) == LIMITE - 1


@pytest.mark.asyncio
async def test_so_conferir_nao_apaga(db, client, make_user, auth_as):
    """Sem detalhe por item (o Excluir liga logo): a consulta "só conferir" na mesma URL é recusada
    e nada sai — nem com os ids em `confirmados`."""
    await _admin(make_user, auth_as)
    c = await _criar(db, "faturador", "TESTE-1", "TESTE-2")
    ids = list(c.values())
    r = await client.post(
        URL, json={"tipo": "faturador", "ids": ids, "so_conferir": True, "confirmados": ids}
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert await _ids(db, "faturador") == set(ids)


@pytest.mark.asyncio
async def test_lista_vazia_nao_faz_nada(db, client, make_user, auth_as):
    await _admin(make_user, auth_as)
    c = await _criar(db, "etiqueta", "TESTE-1")
    r = await client.post(URL, json={"tipo": "etiqueta", "ids": []})
    assert r.json() == {"excluidos": [], "recusados": [], "notas": []}
    assert await _ids(db, "etiqueta") == {c["TESTE-1"]}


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


@pytest.mark.asyncio
@pytest.mark.parametrize("tipo", TIPOS)
async def test_historico_registra_cada_um_como_o_remover_de_um(db, client, make_user, tipo):
    """Hoje o "remover" de um cadastro fica no Histórico (o gatilho da tabela, com a pessoa). No
    lote, uma exclusão por cadastro, da pessoa (pelo login de verdade) — também o que passa depois
    de um recusado (a pessoa é relida depois do rollback)."""
    eu = await make_user(role=UserRole.ADMIN)
    app.dependency_overrides.clear()
    _logar(client, eu)
    c = await _criar(db, tipo, "TESTE-1", "TESTE-2", "TESTE-3")
    tabela = MODELO[tipo].__tablename__

    # Hoje (um): o DELETE.
    r = await client.delete(f"/api/nf-cadastro/{ROTA_DELETE[tipo]}/{c['TESTE-1']}")
    assert r.status_code == 204, r.text
    de_um = await _exclusoes(db, tabela)
    assert [x.registro_id for x in de_um] == [c["TESTE-1"]]
    assert de_um[0].ator_id == eu.id
    assert de_um[0].antes[CAMPO_NOME[tipo]] == "TESTE-1"

    # As marcadas: o 1º já saiu (recusado, rollback); os dois seguintes passam.
    r = await client.post(URL, json={"tipo": tipo, "ids": list(c.values())})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [c["TESTE-2"], c["TESTE-3"]]
    assert r.json()["recusados"] == [
        {"id": c["TESTE-1"], "nome": c["TESTE-1"], "motivo": SUMIU[tipo]}
    ]
    novas = (await _exclusoes(db, tabela))[1:]
    assert sorted(x.registro_id for x in novas) == sorted([c["TESTE-2"], c["TESTE-3"]])
    assert {x.ator_id for x in novas} == {eu.id}
    assert {x.antes[CAMPO_NOME[tipo]] for x in novas} == {"TESTE-2", "TESTE-3"}
