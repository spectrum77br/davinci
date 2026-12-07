"""M-550: o contrato comum das rotas de lote (services/excluir_varios), base dos pedidos de cada
tela (M-551 a M-580). Sem dado real:
- a parte de cima usa um dublê no lugar da exclusão de um item (recusa como a de hoje recusa: com
  HTTPException);
- a de baixo monta uma rota de lote de verdade (POST, require_admin, AsyncSession) sobre duas
  tabelas criadas e apagadas pelo próprio teste no banco descartável, com a "exclusão de hoje" de
  mentira: fixo não sai, em uso não sai, a que pede confirmação só sai confirmada, os filhos saem
  junto. Os casos do pedido: (d) 2 passam e 1 recusado com o motivo; (e) 1.001 ids recusam tudo;
  (f) o "só conferir" devolve o detalhe e nunca apaga, e só o detalhe mostrado confirma; (g) sem
  permissão, a rota recusa (a peça mostra "Só administrador." em cada um).
"""

from __future__ import annotations

from typing import Annotated

import pytest
import pytest_asyncio
from fastapi import APIRouter, Depends, FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.main import app
from app.models import User, UserRole
from app.services.excluir_varios import (
    LIMITE,
    MOTIVO_FALHA,
    MOTIVO_LIMITE,
    MOTIVO_NAO_ENCONTRADO,
    LoteIn,
    conferir_varios,
    excluir_varios,
    id_inteiro,
    id_uuid,
    motivo_de,
    responder_lote,
)

NOMES = {"1": "Azul", "2": "Verde", "3": "Vermelho"}


def _duble(recusar: dict[str, Exception] | None = None, notas: dict[str, str] | None = None):
    recusar = recusar or {}
    notas = notas or {}
    chamados: list[str] = []

    async def fazer_um(id_: str) -> str | None:
        chamados.append(id_)
        if id_ in recusar:
            raise recusar[id_]
        return notas.get(id_)

    return fazer_um, chamados


# ---------------------------------------------------------------- o contrato, sem banco


async def test_dois_passam_e_um_recusado_com_o_motivo_de_hoje():
    em_uso = HTTPException(409, detail={"code": "em_uso", "mensagem": "Em uso em 3 produtos."})
    fazer_um, chamados = _duble({"3": em_uso})
    r = await excluir_varios(["1", "2", "3"], fazer_um, nomes=NOMES)
    assert r == {
        "excluidos": ["1", "2"],
        "recusados": [{"id": "3", "nome": "Vermelho", "motivo": "Em uso em 3 produtos."}],
        "notas": [],
    }
    # Não é tudo ou nada: cada um foi conferido sozinho, na ordem.
    assert chamados == ["1", "2", "3"]


async def test_acima_de_mil_recusa_todos_sem_tentar_nenhum():
    fazer_um, chamados = _duble()
    nomes_pedidos: list[list[str]] = []

    async def nomes(ids: list[str]) -> dict[str, str]:
        nomes_pedidos.append(ids)
        return {}

    ids = [str(i) for i in range(LIMITE + 1)]
    r = await excluir_varios(ids, fazer_um, nomes=nomes)
    assert r["excluidos"] == []
    assert len(r["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in r["recusados"]} == {MOTIVO_LIMITE}
    assert chamados == []
    assert nomes_pedidos == [], "nem os nomes são lidos"
    # O mesmo no "só conferir".
    c = await conferir_varios(ids, fazer_um)
    assert c["detalhes"] == {}
    assert len(c["recusados"]) == LIMITE + 1
    assert chamados == []


async def test_mil_ids_ainda_passam():
    fazer_um, chamados = _duble()
    r = await excluir_varios(range(LIMITE), fazer_um)
    assert len(r["excluidos"]) == LIMITE
    assert r["recusados"] == []
    assert len(chamados) == LIMITE


async def test_repetidos_e_vazios_contam_uma_vez():
    fazer_um, chamados = _duble()
    r = await excluir_varios(["1", 1, " 2 ", "", None, "2"], fazer_um)
    assert r["excluidos"] == ["1", "2"]
    assert chamados == ["1", "2"]


async def test_erro_inesperado_recusa_so_o_item_e_desfaz_a_sessao():
    fazer_um, _ = _duble({"2": RuntimeError("caiu a conexão")})
    desfeitos: list[bool] = []

    async def rollback() -> None:
        desfeitos.append(True)

    r = await excluir_varios(["1", "2", "3"], fazer_um, nomes=NOMES, ao_falhar=rollback)
    assert r["excluidos"] == ["1", "3"]
    assert r["recusados"] == [{"id": "2", "nome": "Verde", "motivo": MOTIVO_FALHA}]
    assert desfeitos == [True]


async def test_recusa_tambem_desfaz_e_o_que_passou_grava_um_por_um():
    """Com a sessão: commit depois de cada um que passou, rollback depois de cada recusa."""
    passos: list[str] = []

    class Sessao:
        async def commit(self) -> None:
            passos.append("commit")

        async def rollback(self) -> None:
            passos.append("rollback")

    fazer_um, _ = _duble({"2": HTTPException(409, detail="Em uso.")})
    r = await excluir_varios(["1", "2", "3"], fazer_um, sessao=Sessao())
    assert r["excluidos"] == ["1", "3"]
    assert passos == ["commit", "rollback", "commit"]


async def test_sem_nome_usa_o_id_e_a_chave_dos_extras():
    fazer_um, _ = _duble({"9": HTTPException(404, detail="Não encontrado.")})
    r = await excluir_varios(["1", "9"], fazer_um, nomes=NOMES, chave="arquivados")
    assert r == {
        "arquivados": ["1"],
        "recusados": [{"id": "9", "nome": "9", "motivo": "Não encontrado."}],
        "notas": [],
    }


async def test_feito_com_nota_sai_da_selecao_e_leva_o_texto():
    """Ex. M-556: a marca que já estava inativa conta como feita, com "já estava inativa"."""
    fazer_um, _ = _duble(notas={"2": "já estava inativa"})
    r = await excluir_varios(["1", "2"], fazer_um, nomes=NOMES, chave="inativados")
    assert r == {
        "inativados": ["1", "2"],
        "recusados": [],
        "notas": [{"id": "2", "nome": "Verde", "motivo": "já estava inativa"}],
    }


async def test_nomes_que_falham_nao_derrubam_o_lote():
    async def nomes(_ids: list[str]) -> dict[str, str]:
        raise RuntimeError("fora do ar")

    fazer_um, _ = _duble({"2": HTTPException(409, detail="Em uso.")})
    r = await excluir_varios(["1", "2"], fazer_um, nomes=nomes)
    assert r["excluidos"] == ["1"]
    assert r["recusados"] == [{"id": "2", "nome": "2", "motivo": "Em uso."}]


def test_motivo_de_cada_formato_de_recusa():
    assert motivo_de(HTTPException(403, detail="Só administrador.")) == "Só administrador."
    assert motivo_de(HTTPException(409, detail={"mensagem": "Travado."})) == "Travado."
    assert motivo_de(HTTPException(409, detail={"message": "Travado."})) == "Travado."
    # As dependências de permissão mandam só o código: vira a frase.
    assert motivo_de(HTTPException(403, detail={"code": "admin_only"})) == "Só administrador."
    assert motivo_de(HTTPException(403, detail={"code": "forbidden"})) == "Sem permissão."
    assert motivo_de(HTTPException(409, detail={"code": "em_uso"})) == "em_uso"
    assert motivo_de(HTTPException(409, detail={})) == MOTIVO_FALHA
    assert motivo_de(ValueError("x")) == MOTIVO_FALHA


def test_ids_da_tela():
    assert id_inteiro(" 7 ") == 7
    assert str(id_uuid("6f1c6d8e-5d0a-4d6f-9a43-0d0f3e5b1a11")).startswith("6f1c6d8e")
    for errado in ("abc", "", "1.5"):
        with pytest.raises(HTTPException) as e:
            id_inteiro(errado)
        assert motivo_de(e.value) == MOTIVO_NAO_ENCONTRADO
    with pytest.raises(HTTPException) as e:
        id_uuid("abc")
    assert e.value.status_code == 404


def test_corpo_aceita_texto_e_numero_e_so_confirma_o_marcado():
    assert LoteIn(ids=["a", 2]).ids_texto() == ["a", "2"]
    assert LoteIn().ids_texto() == []
    corpo = LoteIn(ids=[1, "2"], confirmados=["1", 3])
    assert corpo.confirmado("1") and corpo.confirmado(1)
    assert not corpo.confirmado("2"), "marcado sem o detalhe mostrado: não confirma"
    assert not corpo.confirmado("3"), "confirmado que não está entre os marcados: nada"
    assert not LoteIn(ids=[1]).confirmado(1), "nunca por padrão"
    assert LoteIn().so_conferir is False


async def test_responder_lote_sem_conferencia_recusa_o_so_conferir():
    fazer_um, chamados = _duble()
    with pytest.raises(HTTPException) as e:
        await responder_lote(LoteIn(ids=[1], so_conferir=True), fazer_um=fazer_um, sessao=None)
    assert e.value.status_code == 400
    assert chamados == []


# ---------------------------------------------------------------- uma rota de verdade, com banco

ITENS = "lote_m550_itens"
FILHOS = "lote_m550_filhos"


async def _uma_linha(session: AsyncSession, n: int):
    return (
        await session.execute(
            text(f"SELECT id, nome, em_uso, pede_confirmacao, fixo FROM {ITENS} WHERE id = :id"),  # noqa: S608
            {"id": n},
        )
    ).first()


async def _excluir_hoje(session: AsyncSession, id_: str, *, confirmado: bool) -> None:
    """A "exclusão de um item de hoje" de mentira: as travas e os efeitos que o lote repete."""
    n = id_inteiro(id_)
    linha = await _uma_linha(session, n)
    if linha is None:
        raise HTTPException(404, detail={"code": "not_found"})
    if linha.fixo:
        raise HTTPException(409, detail={"code": "fixo", "mensagem": "fixo, não pode sair"})
    if linha.em_uso:
        raise HTTPException(
            409, detail={"code": "em_uso", "mensagem": f"em uso em {linha.em_uso} produtos"}
        )
    if linha.pede_confirmacao and not confirmado:
        raise HTTPException(
            409,
            detail={
                "code": "precisa_confirmar",
                "precisa_confirmar": True,
                "mensagem": "Em uso por 2 contas: confirme antes.",
            },
        )
    # Os filhos saem junto (como as redes sociais de uma marca)…
    await session.execute(text(f"DELETE FROM {FILHOS} WHERE item_id = :id"), {"id": n})  # noqa: S608
    # …e o erro depois disso não pode deixar o item pela metade.
    if linha.nome == "Recusa no meio":
        raise HTTPException(409, detail={"mensagem": "recusado depois de apagar os filhos"})
    if linha.nome == "Erro no meio":
        raise RuntimeError("caiu no meio")
    await session.execute(text(f"DELETE FROM {ITENS} WHERE id = :id"), {"id": n})  # noqa: S608


async def _conferir_hoje(session: AsyncSession, id_: str) -> str:
    """O detalhe por item ("em uso em 3 produtos"). Esta escreve de propósito: o "só conferir"
    tem que desfazer até o que uma conferência errada gravasse."""
    n = id_inteiro(id_)
    linha = await _uma_linha(session, n)
    if linha is None:
        raise HTTPException(404, detail={"code": "not_found"})
    await session.execute(text(f"DELETE FROM {FILHOS} WHERE item_id = :id"), {"id": n})  # noqa: S608
    if linha.fixo:
        return "fixo, não pode sair"
    if linha.em_uso:
        return f"em uso em {linha.em_uso} produtos"
    if linha.pede_confirmacao:
        return "em uso por 2 contas"
    return "sem uso"


rota = APIRouter()


@rota.post("/teste-m550/excluir-varios")
async def _rota_excluir_varios(
    body: LoteIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    async def nomes(ids: list[str]) -> dict[str, str]:
        numeros = [int(i) for i in ids if i.isdigit()]
        linhas = await session.execute(
            text(f"SELECT id, nome FROM {ITENS} WHERE id = ANY(:ids)"),  # noqa: S608
            {"ids": numeros},
        )
        return {str(i): nome for i, nome in linhas}

    async def fazer_um(id_: str) -> None:
        await _excluir_hoje(session, id_, confirmado=body.confirmado(id_))

    async def conferir_um(id_: str) -> str:
        return await _conferir_hoje(session, id_)

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, nomes=nomes, sessao=session
    )


_mini = FastAPI()
_mini.include_router(rota)
# Os desvios de login do conftest (auth_as) valem aqui também.
_mini.dependency_overrides = app.dependency_overrides


@pytest_asyncio.fixture
async def tabelas(db: AsyncSession):
    await db.execute(text(f"DROP TABLE IF EXISTS {FILHOS}, {ITENS}"))
    await db.execute(
        text(
            f"CREATE TABLE {ITENS} (id serial PRIMARY KEY, nome text NOT NULL,"
            " em_uso int NOT NULL DEFAULT 0, pede_confirmacao bool NOT NULL DEFAULT false,"
            " fixo bool NOT NULL DEFAULT false)"
        )
    )
    await db.execute(
        text(
            f"CREATE TABLE {FILHOS} (id serial PRIMARY KEY,"
            f" item_id int NOT NULL REFERENCES {ITENS}(id) ON DELETE RESTRICT, nome text)"
        )
    )
    await db.commit()
    yield
    await db.rollback()
    await db.execute(text(f"DROP TABLE IF EXISTS {FILHOS}, {ITENS}"))
    await db.commit()


@pytest_asyncio.fixture
async def mini() -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=_mini), base_url="http://test") as c:
        yield c


async def _criar(db: AsyncSession, nome: str, *, filhos: int = 0, **campos) -> str:
    cols = ", ".join(["nome", *campos])
    vals = ", ".join([":nome", *(f":{k}" for k in campos)])
    n = (
        await db.execute(
            text(f"INSERT INTO {ITENS} ({cols}) VALUES ({vals}) RETURNING id"),  # noqa: S608
            {"nome": nome, **campos},
        )
    ).scalar_one()
    for i in range(filhos):
        await db.execute(
            text(f"INSERT INTO {FILHOS} (item_id, nome) VALUES (:id, :nome)"),  # noqa: S608
            {"id": n, "nome": f"{nome} filho {i}"},
        )
    await db.commit()
    return str(n)


async def _existem(db: AsyncSession) -> dict[str, int]:
    """nome → quantos filhos (das linhas que ainda existem)."""
    await db.rollback()  # lê o que as outras sessões gravaram
    linhas = await db.execute(
        text(
            f"SELECT i.nome, count(f.id) FROM {ITENS} i LEFT JOIN {FILHOS} f ON f.item_id = i.id"  # noqa: S608
            " GROUP BY i.nome"
        )
    )
    return {str(nome): int(n) for nome, n in linhas}


@pytest_asyncio.fixture
async def admin(make_user, auth_as) -> User:
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def test_d_lote_dois_passam_um_recusado_com_o_motivo(db, tabelas, mini, admin):
    azul = await _criar(db, "Azul", filhos=1)
    verde = await _criar(db, "Verde")
    vermelho = await _criar(db, "Vermelho", em_uso=3)
    r = await mini.post("/teste-m550/excluir-varios", json={"ids": [azul, verde, vermelho]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "excluidos": [azul, verde],
        "recusados": [{"id": vermelho, "nome": "Vermelho", "motivo": "em uso em 3 produtos"}],
        "notas": [],
    }
    assert await _existem(db) == {"Vermelho": 0}, "Azul (com o filho) e Verde saíram"


async def test_cada_item_sai_inteiro_ou_nao_sai(db, tabelas, mini, admin):
    """A recusa ou o erro depois de apagar os filhos desfaz só aquele item; os outros ficam."""
    antes = await _criar(db, "Antes", filhos=1)
    recusa = await _criar(db, "Recusa no meio", filhos=2)
    erro = await _criar(db, "Erro no meio", filhos=1)
    depois = await _criar(db, "Depois", filhos=1)
    r = await mini.post(
        "/teste-m550/excluir-varios", json={"ids": [antes, recusa, erro, depois, "999999", "abc"]}
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [antes, depois]
    assert corpo["recusados"] == [
        {"id": recusa, "nome": "Recusa no meio", "motivo": "recusado depois de apagar os filhos"},
        {"id": erro, "nome": "Erro no meio", "motivo": MOTIVO_FALHA},
        {"id": "999999", "nome": "999999", "motivo": MOTIVO_NAO_ENCONTRADO},
        {"id": "abc", "nome": "abc", "motivo": MOTIVO_NAO_ENCONTRADO},
    ]
    assert await _existem(db) == {"Recusa no meio": 2, "Erro no meio": 1}, "os filhos voltaram"


async def test_e_mil_e_um_ids_recusa_tudo_e_nao_apaga_nada(db, tabelas, mini, admin):
    reais = [await _criar(db, "Azul"), await _criar(db, "Verde")]
    ids = reais + [str(900000 + i) for i in range(LIMITE - 1)]
    assert len(ids) == LIMITE + 1
    r = await mini.post("/teste-m550/excluir-varios", json={"ids": ids})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _existem(db) == {"Azul": 0, "Verde": 0}
    # Com 1.000, os dois saem (e os 998 inexistentes voltam "Não encontrado.").
    r = await mini.post("/teste-m550/excluir-varios", json={"ids": ids[:LIMITE]})
    assert r.json()["excluidos"] == reais
    assert len(r.json()["recusados"]) == LIMITE - 2
    assert await _existem(db) == {}


async def test_f_so_conferir_devolve_o_detalhe_e_nunca_apaga(db, tabelas, mini, admin):
    livre = await _criar(db, "Teste 3", filhos=1)
    usada = await _criar(db, "Teste 4", em_uso=1, filhos=1)
    fixa = await _criar(db, "Celular", fixo=True)
    r = await mini.post(
        "/teste-m550/excluir-varios",
        json={"ids": [fixa, livre, usada, "424242"], "so_conferir": True},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "detalhes": {fixa: "fixo, não pode sair", livre: "sem uso", usada: "em uso em 1 produtos"},
        "recusados": [{"id": "424242", "nome": "424242", "motivo": MOTIVO_NAO_ENCONTRADO}],
    }
    # A conferência de mentira apagou os filhos sem querer: nada ficou gravado.
    assert await _existem(db) == {"Teste 3": 1, "Teste 4": 1, "Celular": 0}
    # Depois, a exclusão com os mesmos ids: a livre sai; fixa e usada recusadas.
    r = await mini.post("/teste-m550/excluir-varios", json={"ids": [fixa, livre, usada]})
    assert r.json()["excluidos"] == [livre]
    assert [x["motivo"] for x in r.json()["recusados"]] == [
        "fixo, não pode sair",
        "em uso em 1 produtos",
    ]
    assert await _existem(db) == {"Teste 4": 1, "Celular": 0}


async def test_f_confirmacao_extra_so_com_o_detalhe_mostrado(db, tabelas, mini, admin):
    """O que hoje pede confirmação por item só sai se a janela mostrou o detalhe DELE."""
    tag_a = await _criar(db, "Tag A", pede_confirmacao=True)
    tag_b = await _criar(db, "Tag B", pede_confirmacao=True)
    # Sem `confirmados`: nunca por padrão.
    r = await mini.post("/teste-m550/excluir-varios", json={"ids": [tag_a, tag_b]})
    assert r.json()["excluidos"] == []
    assert {x["motivo"] for x in r.json()["recusados"]} == {"Em uso por 2 contas: confirme antes."}
    # Confirmado que não está entre os marcados não confirma nada; o B, mostrado, sai.
    r = await mini.post(
        "/teste-m550/excluir-varios", json={"ids": [tag_b], "confirmados": [tag_a, tag_b]}
    )
    assert r.json()["excluidos"] == [tag_b]
    assert await _existem(db) == {"Tag A": 0}


async def test_g_sem_permissao_a_rota_recusa_e_nada_sai(db, tabelas, mini, make_user, auth_as):
    azul = await _criar(db, "Azul")
    comum = await make_user(role=UserRole.USER)
    auth_as(comum)
    for corpo in ({"ids": [azul]}, {"ids": [azul], "so_conferir": True}):
        r = await mini.post("/teste-m550/excluir-varios", json=corpo)
        assert r.status_code == 403
        assert r.json()["detail"] == {"code": "admin_only"}
    assert await _existem(db) == {"Azul": 0}


rota_pessoa = APIRouter()


@rota_pessoa.post("/teste-m550/excluir-varios-com-usuario")
async def _rota_com_usuario(
    body: LoteIn,
    admin_: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """Como na produção: a pessoa vem da MESMA sessão da rota (get_current_user) e a exclusão de
    hoje lê um campo dela (a permissão, quem excluiu). A recusa de um item (rollback) não pode
    derrubar os seguintes."""
    pessoa = await session.get(User, admin_.id)
    assert pessoa is not None

    async def fazer_um(id_: str) -> None:
        if pessoa.role != UserRole.ADMIN:
            raise HTTPException(403, detail={"code": "admin_only"})
        await _excluir_hoje(session, id_, confirmado=body.confirmado(id_))

    return await responder_lote(body, fazer_um=fazer_um, sessao=session)


_mini.include_router(rota_pessoa)


async def test_recusa_no_meio_nao_derruba_os_seguintes_que_leem_a_pessoa(db, tabelas, mini, admin):
    azul = await _criar(db, "Azul")
    usada = await _criar(db, "Usada", em_uso=2)
    verde = await _criar(db, "Verde")
    r = await mini.post(
        "/teste-m550/excluir-varios-com-usuario", json={"ids": [azul, usada, verde]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [azul, verde], r.json()
    assert await _existem(db) == {"Usada": 0}


rota_banco = APIRouter()


@rota_banco.post("/teste-m550/conferir-com-erro-de-banco")
async def _rota_conferir_erro_banco(
    body: LoteIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """Uma conferência que dá erro NO BANCO num item (ex. tempo esgotado): o Postgres trava a
    transação até o rollback, e sem ele os itens seguintes também cairiam."""

    async def conferir_um(id_: str) -> str:
        linha = await _uma_linha(session, id_inteiro(id_))
        if linha is None:
            raise HTTPException(404, detail={"code": "not_found"})
        if linha.nome == "Erro no banco":
            await session.execute(text("SELECT 1/0"))
        return "sem uso"

    async def fazer_um(id_: str) -> None:
        await _excluir_hoje(session, id_, confirmado=False)

    return await responder_lote(body, fazer_um=fazer_um, conferir_um=conferir_um, sessao=session)


_mini.include_router(rota_banco)


async def test_so_conferir_erro_de_banco_num_item_nao_derruba_os_seguintes(
    db, tabelas, mini, admin
):
    ruim = await _criar(db, "Erro no banco")
    boa = await _criar(db, "Boa")
    r = await mini.post(
        "/teste-m550/conferir-com-erro-de-banco", json={"ids": [ruim, boa], "so_conferir": True}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "detalhes": {boa: "sem uso"},
        "recusados": [{"id": ruim, "nome": ruim, "motivo": MOTIVO_FALHA}],
    }
    assert await _existem(db) == {"Erro no banco": 0, "Boa": 0}


def test_confirmado_com_o_detalhe_de_agora_so_vale_se_e_o_mesmo_da_janela():
    """M-551: tag em uso sai confirmada só com a MESMA contagem que a janela mostrou."""
    corpo = LoteIn(
        ids=["1", "2", "3"],
        confirmados=["1", "2"],
        vistos={"1": "em uso em 3 produtos", "2": "em uso em 5 produtos", "3": "sem uso"},
    )
    assert corpo.confirmado("1", detalhe="em uso em 3 produtos")
    assert corpo.confirmado(1, detalhe={"texto": "em uso em 3 produtos", "produtos": 3})
    assert not corpo.confirmado("2", detalhe="em uso em 6 produtos"), "a contagem mudou"
    assert not corpo.confirmado("3", detalhe="sem uso"), "visto sem estar em confirmados"
    assert corpo.confirmado("2"), "sem o detalhe de agora: só a lista"
    assert not LoteIn(ids=["1"], confirmados=["1"]).confirmado("1", detalhe="sem uso")
