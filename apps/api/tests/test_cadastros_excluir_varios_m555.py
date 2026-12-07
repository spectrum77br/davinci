"""M-555 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Cadastros › Contas e-mail,
celular e servidor excluem as contas MARCADAS de uma vez — POST /api/cadastros/excluir-varios, uma
rota para as três sub-abas (contrato em app/services/excluir_varios.py). O DELETE de um por vez
continua.

Em cada id, a MESMA exclusão do DELETE de hoje, sem trava nova:
- a permissão de excluir de hoje (`cadastro` › excluir; quem não tem: 403 e nada sai);
- a conta existe e é do tipo da sub-aba (a de outra sub-aba volta recusada e fica);
- a confirmação de hoje ("esta ação é irreversível") só vale para a conta cuja janela mostrou os
  vínculos — e os mesmos de agora;
- os efeitos de hoje: a conta sai e os vínculos com as plataformas saem junto (cadastros_stores);
  o que está em Cadastros › Contas (store_info) fica como hoje;
- até 1.000 de uma vez; o "só conferir" devolve os vínculos de cada conta sem apagar;
- o Histórico registra cada conta como hoje registra a exclusão de uma (o gatilho do banco).
Só contas TESTE criadas pelo próprio teste (banco de teste).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.main import app
from app.models import (
    Cadastro,
    CadastroStore,
    CadastroTipo,
    Company,
    HistoricoAlteracao,
    Marketplace,
    Store,
    StoreInfo,
    StoreStatus,
    UserRole,
)
from app.routers import cadastros as rota
from app.security.jwt import issue_session_token
from app.services.excluir_varios import LIMITE, MOTIVO_FALHA, MOTIVO_LIMITE

URL = "/api/cadastros/excluir-varios"
TODAS = {"cadastro": {"view": True, "edit": True, "delete": True}}
# O campo de Cadastros › Contas (store_info) que liga a conta de cada tipo (a grade lê dele).
CAMPO = {"email": "email", "fone": "phone", "servidor": "server"}
CODIGO = {"email": "teste-{}@davinci-test.com", "fone": "1190000{}", "servidor": "TESTE-{}"}


async def _contas(db, tipo: str, *letras: str) -> dict[str, Cadastro]:
    cs = {
        x: Cadastro(tipo=CadastroTipo(tipo), codigo=CODIGO[tipo].format(x), label=f"TESTE-{x}")
        for x in letras
    }
    db.add_all(cs.values())
    await db.commit()
    return cs


async def _loja(db, dono, apelido: str = "TESTE-LOJA") -> Store:
    co = Company(razao_social=f"{apelido} LTDA", apelido=apelido)
    db.add(co)
    await db.flush()
    s = Store(company_id=co.id, marketplace=Marketplace.ML, status=StoreStatus.ACTIVE)
    db.add(s)
    await db.commit()
    return s


async def _conta_ml(db, dono, tipo: str, codigo: str, nome: str = "TESTE-LOJA") -> StoreInfo:
    """Cadastros › Contas: a conta ML sem integração, com o E-mail/Fone/Servidor = a conta."""
    si = StoreInfo(user_id=dono.id, platform="ml", account_name=nome, **{CAMPO[tipo]: codigo})
    db.add(si)
    await db.commit()
    return si


async def _existem(db) -> set[str]:
    q = select(Cadastro.id).execution_options(populate_existing=True)
    return {str(i) for i in (await db.execute(q)).scalars().all()}


async def _links(db) -> set[tuple[str, str]]:
    q = select(CadastroStore.cadastro_id, CadastroStore.store_id)
    return {(str(a), str(b)) for a, b in (await db.execute(q)).all()}


async def _conferir(client, tipo: str, ids: list[str]) -> dict:
    r = await client.post(URL, json={"tipo": tipo, "ids": ids, "so_conferir": True})
    assert r.status_code == 200, r.text
    return r.json()


async def _excluir(client, tipo: str, ids: list[str], vistos: dict[str, str] | None = None):
    """Como a tela manda: os ids, os confirmados (o detalhe que a janela mostrou) e o texto."""
    vistos = vistos if vistos is not None else (await _conferir(client, tipo, ids))["detalhes"]
    return await client.post(
        URL, json={"tipo": tipo, "ids": ids, "confirmados": list(vistos), "vistos": vistos}
    )


async def _eu(make_user, auth_as, **kw):
    eu = await make_user(**({"role": UserRole.ADMIN} | kw))
    auth_as(eu)
    return eu


# ─────────────────────────────────────────── excluir as marcadas


@pytest.mark.asyncio
@pytest.mark.parametrize("tipo", ["email", "fone", "servidor"])
async def test_exclui_so_as_marcadas_e_desfaz_os_vinculos(db, client, make_user, auth_as, tipo):
    """(b)…(h) em cada sub-aba: TESTE-A ligada à TESTE-LOJA (ML) em Cadastros › Contas e por um
    vínculo; TESTE-B sem vínculo; TESTE-X não marcada. A janela mostra "ML TESTE-LOJA" e "sem
    vínculo"; Excluir apaga só as duas, os vínculos delas saem junto (como no DELETE) e a conta de
    Cadastros › Contas fica como está."""
    eu = await _eu(make_user, auth_as)
    c = await _contas(db, tipo, "A", "B", "X")
    a, b, x = (str(c[k].id) for k in "ABX")
    loja = await _loja(db, eu)
    si = await _conta_ml(db, eu, tipo, c["A"].codigo)
    db.add(CadastroStore(cadastro_id=c["X"].id, store_id=loja.id))
    db.add(CadastroStore(cadastro_id=c["B"].id, store_id=loja.id, alias="TESTE-LOJA"))
    await db.commit()

    conf = await _conferir(client, tipo, [a, b])
    assert conf == {"detalhes": {a: "ML TESTE-LOJA", b: "ML TESTE-LOJA"}, "recusados": []}
    assert await _existem(db) == {a, b, x}, "o só conferir não apaga"

    r = await _excluir(client, tipo, [a, b])
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [a, b], "recusados": [], "notas": []}
    assert await _existem(db) == {x}, "só as marcadas saem"
    assert await _links(db) == {(x, str(loja.id))}, "o vínculo da B saiu junto; o da X fica"
    await db.refresh(si)
    assert getattr(si, CAMPO[tipo]) == c["A"].codigo, "Cadastros › Contas fica como hoje"

    g = (await client.get("/api/cadastros/grid")).json()
    assert [row["cadastro"]["id"] for row in g["rows"]] == [x], "a grade já não mostra as duas"


@pytest.mark.asyncio
async def test_sem_vinculo_e_mais_de_um_na_mesma_coluna(db, client, make_user, auth_as):
    eu = await _eu(make_user, auth_as)
    c = await _contas(db, "email", "A", "B")
    a, b = str(c["A"].id), str(c["B"].id)
    for nome in ("zeta", "Alfa"):
        loja = await _loja(db, eu, nome)
        db.add(CadastroStore(cadastro_id=c["A"].id, store_id=loja.id))
    await db.commit()
    assert (await _conferir(client, "email", [a, b]))["detalhes"] == {
        a: "ML Alfa, ML zeta",
        b: rota.SEM_VINCULO,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("como", ["fone", "servidor"])
async def test_conta_de_outra_sub_aba_e_recusada_e_fica(db, client, make_user, auth_as, como):
    """(j) TESTE-C de Contas e-mail mandada como celular (e como servidor): recusada com o motivo
    do tipo errado, também no só conferir; continua existindo."""
    await _eu(make_user, auth_as)
    c = await _contas(db, "email", "C")
    cid = str(c["C"].id)
    motivo = f"É conta de e-mail, não de {'celular' if como == 'fone' else 'servidor'}."

    conf = await _conferir(client, como, [cid])
    assert conf == {"detalhes": {}, "recusados": [{"id": cid, "nome": c["C"].codigo, "motivo": motivo}]}
    # Nem com a confirmação forjada (a tela não manda: o detalhe falhou).
    r = await client.post(
        URL, json={"tipo": como, "ids": [cid], "confirmados": [cid], "vistos": {cid: "sem vínculo"}}
    )
    assert r.json() == {
        "excluidos": [],
        "recusados": [{"id": cid, "nome": c["C"].codigo, "motivo": motivo}],
        "notas": [],
    }
    assert await _existem(db) == {cid}


@pytest.mark.asyncio
@pytest.mark.parametrize("como", ["email", "fone", "servidor"])
async def test_conta_de_dominio_nao_sai_por_nenhuma_sub_aba(db, client, make_user, auth_as, como):
    """Revisão M-555: o cadastro de domínio não aparece em nenhuma das três sub-abas; mandado por
    qualquer uma delas (mesmo com a confirmação forjada), volta recusado e continua existindo."""
    await _eu(make_user, auth_as)
    d = Cadastro(tipo=CadastroTipo.DOMINIO, codigo="teste-dominio.com.br", label="TESTE-D")
    db.add(d)
    await db.commit()
    did = str(d.id)
    rotulo = {"email": "e-mail", "fone": "celular", "servidor": "servidor"}[como]
    motivo = f"É conta de domínio, não de {rotulo}."

    assert (await _conferir(client, como, [did]))["recusados"] == [
        {"id": did, "nome": d.codigo, "motivo": motivo}
    ]
    r = await client.post(
        URL, json={"tipo": como, "ids": [did], "confirmados": [did], "vistos": {did: "sem vínculo"}}
    )
    assert r.json() == {
        "excluidos": [],
        "recusados": [{"id": did, "nome": d.codigo, "motivo": motivo}],
        "notas": [],
    }
    assert await _existem(db) == {did}


@pytest.mark.asyncio
async def test_validas_e_recusadas_no_mesmo_lote(db, client, make_user, auth_as):
    """Não é tudo ou nada: a que não existe, a de outro tipo e o texto que não é id voltam
    recusados com o motivo; as outras saem."""
    await _eu(make_user, auth_as)
    e = await _contas(db, "email", "A", "B")
    f = await _contas(db, "fone", "F")
    a, b, fone = str(e["A"].id), str(e["B"].id), str(f["F"].id)
    sumida = str(uuid.uuid4())
    vistos = {a: "sem vínculo", b: "sem vínculo"}

    r = await client.post(
        URL,
        json={
            "tipo": "email",
            "ids": [sumida, a, fone, "nao-e-id", b, a],
            "confirmados": [a, b],
            "vistos": vistos,
        },
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [a, b], "repetida conta uma vez"
    assert corpo["recusados"] == [
        {"id": sumida, "nome": sumida, "motivo": rota.MSG_CONTA_SUMIU},
        {"id": fone, "nome": f["F"].codigo, "motivo": "É conta de celular, não de e-mail."},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": rota.MSG_CONTA_SUMIU},
    ]
    assert await _existem(db) == {fone}


@pytest.mark.asyncio
async def test_sem_a_janela_ou_com_vinculos_mudados_nao_sai(db, client, make_user, auth_as):
    """A confirmação de hoje só vale para a conta cuja janela mostrou os vínculos (os mesmos de
    agora): sem ela, ou com um vínculo novo depois que a janela abriu, a conta fica."""
    eu = await _eu(make_user, auth_as)
    c = await _contas(db, "fone", "A", "B")
    a, b = str(c["A"].id), str(c["B"].id)
    vistos = (await _conferir(client, "fone", [a, b]))["detalhes"]
    assert vistos == {a: "sem vínculo", b: "sem vínculo"}

    # Sem nada confirmado (a rota chamada sem a janela).
    r = await client.post(URL, json={"tipo": "fone", "ids": [a, b]})
    assert r.json()["excluidos"] == []
    assert {x["motivo"] for x in r.json()["recusados"]} == {rota.MSG_SEM_JANELA}

    # A janela mostrou "sem vínculo"; a A ganhou um vínculo antes do Excluir.
    await _conta_ml(db, eu, "fone", c["A"].codigo)
    r = await _excluir(client, "fone", [a, b], vistos=vistos)
    assert r.json()["excluidos"] == [b]
    assert r.json()["recusados"] == [
        {"id": a, "nome": c["A"].codigo, "motivo": rota.MSG_VINCULOS_MUDARAM}
    ]
    assert await _existem(db) == {a}
    # De novo, com a janela de agora: sai.
    r = await _excluir(client, "fone", [a])
    assert r.json()["excluidos"] == [a]


@pytest.mark.asyncio
async def test_conta_com_erro_no_meio_volta_inteira(db, client, make_user, auth_as, monkeypatch):
    """A B apaga e então quebra: volta inteira (ela e o vínculo dela), com a frase simples; A e C
    saem."""
    eu = await _eu(make_user, auth_as)
    c = await _contas(db, "servidor", "A", "B", "C")
    a, b, cc = (str(c[k].id) for k in "ABC")
    loja = await _loja(db, eu)
    db.add(CadastroStore(cadastro_id=c["B"].id, store_id=loja.id))
    await db.commit()
    original = rota._apagar

    async def quebra_na_b(session, cad):
        await original(session, cad)
        if str(cad.id) == b:
            raise RuntimeError("quebrou no meio")

    monkeypatch.setattr(rota, "_apagar", quebra_na_b)
    r = await _excluir(client, "servidor", [a, b, cc])
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [a, cc]
    assert r.json()["recusados"] == [{"id": b, "nome": c["B"].codigo, "motivo": MOTIVO_FALHA}]
    assert await _existem(db) == {b}, "a B não sai pela metade"
    assert await _links(db) == {(b, str(loja.id))}, "nem o vínculo dela"


@pytest.mark.asyncio
async def test_mil_e_uma_recusa_todas_sem_apagar(db, client, make_user, auth_as):
    """(j) 1.001 ids (inexistentes e uma de verdade): recusa todas, nada sai."""
    await _eu(make_user, auth_as)
    c = await _contas(db, "email", "A")
    a = str(c["A"].id)
    ids = [a, *(str(uuid.uuid4()) for _ in range(LIMITE))]
    r = await client.post(
        URL, json={"tipo": "email", "ids": ids, "confirmados": [a], "vistos": {a: "sem vínculo"}}
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _existem(db) == {a}
    # O só conferir também recusa todas.
    conf = await _conferir(client, "email", ids)
    assert conf["detalhes"] == {} and len(conf["recusados"]) == LIMITE + 1


@pytest.mark.asyncio
async def test_so_conferir_nao_apaga_nem_com_confirmados(db, client, make_user, auth_as):
    await _eu(make_user, auth_as)
    c = await _contas(db, "email", "A")
    a = str(c["A"].id)
    r = await client.post(
        URL,
        json={
            "tipo": "email",
            "ids": [a],
            "so_conferir": True,
            "confirmados": [a],
            "vistos": {a: "sem vínculo"},
        },
    )
    assert r.json() == {"detalhes": {a: "sem vínculo"}, "recusados": []}
    assert await _existem(db) == {a}


@pytest.mark.asyncio
@pytest.mark.parametrize("tipo", ["", "dominio", "x"])
async def test_tipo_fora_das_tres_sub_abas(db, client, make_user, auth_as, tipo):
    await _eu(make_user, auth_as)
    c = await _contas(db, "email", "A")
    a = str(c["A"].id)
    r = await client.post(URL, json={"tipo": tipo, "ids": [a], "confirmados": [a]})
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["code"] == "tipo_invalid"
    assert await _existem(db) == {a}


@pytest.mark.asyncio
async def test_lista_vazia_nao_faz_nada(db, client, make_user, auth_as):
    await _eu(make_user, auth_as)
    c = await _contas(db, "email", "A")
    r = await client.post(URL, json={"tipo": "email", "ids": []})
    assert r.json() == {"excluidos": [], "recusados": [], "notas": []}
    assert await _existem(db) == {str(c["A"].id)}


# ─────────────────────────────────────────── a permissão de hoje


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "permissoes",
    [
        {"cadastro": {"view": True, "edit": True}},  # inclui e edita, mas não exclui
        {"cadastro": {"view": True}},
        {},
    ],
)
async def test_sem_a_permissao_de_excluir_e_recusado(db, client, make_user, auth_as, permissoes):
    """A permissão do DELETE de hoje (`cadastro` › excluir): quem não tem leva 403 no lote, no só
    conferir e no DELETE, e nada sai."""
    c = await _contas(db, "email", "A")
    a = str(c["A"].id)
    await _eu(make_user, auth_as, role=UserRole.USER, permissions=permissoes)
    for corpo in (
        {"tipo": "email", "ids": [a], "confirmados": [a], "vistos": {a: "sem vínculo"}},
        {"tipo": "email", "ids": [a], "so_conferir": True},
    ):
        r = await client.post(URL, json=corpo)
        assert r.status_code == 403, r.text
        assert r.json()["detail"] == {"code": "forbidden", "resource": "cadastro", "action": "delete"}
    assert (await client.delete(f"/api/cadastros/{a}")).status_code == 403
    assert await _existem(db) == {a}


@pytest.mark.asyncio
async def test_quem_tem_a_permissao_de_hoje_exclui(db, client, make_user, auth_as):
    c = await _contas(db, "email", "A", "B")
    a, b = str(c["A"].id), str(c["B"].id)
    await _eu(make_user, auth_as, role=UserRole.USER, permissions=TODAS)
    r = await _excluir(client, "email", [a])
    assert r.json()["excluidos"] == [a]
    # O DELETE de hoje continua igual (204 e, de novo, 404 "cadastro_not_found").
    assert (await client.delete(f"/api/cadastros/{b}")).status_code == 204
    r = await client.delete(f"/api/cadastros/{b}")
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "cadastro_not_found"}
    assert await _existem(db) == set()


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
    return (await db.execute(q)).scalars().all()


@pytest.mark.asyncio
async def test_historico_registra_cada_conta_como_a_exclusao_de_uma(db, client, make_user):
    """Hoje a exclusão de uma conta fica no Histórico (o gatilho da tabela, com a pessoa, e o
    vínculo que sai junto). No lote, o mesmo por conta, da pessoa — também a que passa depois de
    uma recusada."""
    app.dependency_overrides.clear()
    eu = await make_user(role=UserRole.USER, permissions=TODAS)
    _logar(client, eu)
    c = await _contas(db, "email", "A", "B", "C")
    a, b, cc = (str(c[k].id) for k in "ABC")
    loja = await _loja(db, eu)
    for k in "AB":
        db.add(CadastroStore(cadastro_id=c[k].id, store_id=loja.id))
    await db.commit()

    # Hoje (uma conta): o DELETE.
    assert (await client.delete(f"/api/cadastros/{a}")).status_code == 204
    de_uma = await _exclusoes(db, "cadastros")
    assert [x.registro_id for x in de_uma] == [a]
    assert de_uma[0].ator_id == eu.id
    assert de_uma[0].antes["codigo"] == c["A"].codigo
    vinculos_de_uma = await _exclusoes(db, "cadastros_stores")
    assert len(vinculos_de_uma) == 1, "o vínculo da A saiu junto e ficou registrado"

    # As marcadas: a 1ª já saiu (recusada); as duas seguintes passam.
    vistos = {b: "ML TESTE-LOJA", cc: "sem vínculo"}
    r = await client.post(
        URL,
        json={"tipo": "email", "ids": [a, b, cc], "confirmados": [b, cc], "vistos": vistos},
    )
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [b, cc]
    assert r.json()["recusados"] == [{"id": a, "nome": a, "motivo": rota.MSG_CONTA_SUMIU}]
    novas = (await _exclusoes(db, "cadastros"))[1:]
    assert sorted(x.registro_id for x in novas) == sorted([b, cc])
    assert {x.ator_id for x in novas} == {eu.id}
    assert {x.antes["codigo"] for x in novas} == {c["B"].codigo, c["C"].codigo}
    # O vínculo que sai junto fica registrado do mesmo jeito que no DELETE de uma.
    vinculos_lote = (await _exclusoes(db, "cadastros_stores"))[len(vinculos_de_uma):]
    assert len(vinculos_lote) == 1, "o da B (a C não tinha)"
    assert {x.ator_id for x in vinculos_lote} <= {eu.id}
