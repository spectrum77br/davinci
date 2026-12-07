"""M-550: o jeito comum de excluir vários (services/excluir_varios). Sem banco e sem dado real: o
`fazer_um` é um dublê que recusa como a exclusão de um item recusa hoje (HTTPException)."""

from __future__ import annotations

from fastapi import HTTPException

from app.services.excluir_varios import (
    LIMITE,
    MOTIVO_FALHA,
    MOTIVO_LIMITE,
    LoteIn,
    excluir_varios,
    motivo_de,
)

NOMES = {"1": "Azul", "2": "Verde", "3": "Vermelho"}


def _duble(recusar: dict[str, Exception] | None = None):
    recusar = recusar or {}
    chamados: list[str] = []

    async def fazer_um(id_: str) -> None:
        chamados.append(id_)
        if id_ in recusar:
            raise recusar[id_]

    return fazer_um, chamados


async def test_dois_passam_e_um_recusado_com_o_motivo_de_hoje():
    em_uso = HTTPException(409, detail={"code": "em_uso", "message": "Em uso em 3 produtos."})
    fazer_um, chamados = _duble({"3": em_uso})
    r = await excluir_varios(["1", "2", "3"], fazer_um, nomes=NOMES)
    assert r == {
        "excluidos": ["1", "2"],
        "recusados": [{"id": "3", "nome": "Vermelho", "motivo": "Em uso em 3 produtos."}],
    }
    # Não é tudo ou nada: cada um foi conferido sozinho, na ordem.
    assert chamados == ["1", "2", "3"]


async def test_acima_de_mil_recusa_todos_sem_tentar_nenhum():
    fazer_um, chamados = _duble()
    ids = [str(i) for i in range(LIMITE + 1)]
    r = await excluir_varios(ids, fazer_um)
    assert r["excluidos"] == []
    assert len(r["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in r["recusados"]} == {MOTIVO_LIMITE}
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


async def test_sem_nome_usa_o_id_e_a_chave_dos_extras():
    fazer_um, _ = _duble({"9": HTTPException(404, detail="Não encontrado.")})
    r = await excluir_varios(["1", "9"], fazer_um, nomes=NOMES, chave="arquivados")
    assert r == {
        "arquivados": ["1"],
        "recusados": [{"id": "9", "nome": "9", "motivo": "Não encontrado."}],
    }


def test_motivo_de_cada_formato_de_recusa():
    assert motivo_de(HTTPException(403, detail="Só administrador.")) == "Só administrador."
    assert motivo_de(HTTPException(409, detail={"mensagem": "Travado."})) == "Travado."
    assert motivo_de(HTTPException(409, detail={"code": "em_uso"})) == "em_uso"
    assert motivo_de(HTTPException(409, detail={})) == MOTIVO_FALHA
    assert motivo_de(ValueError("x")) == MOTIVO_FALHA


def test_corpo_aceita_texto_e_numero():
    assert LoteIn(ids=["a", 2]).ids_texto() == ["a", "2"]
    assert LoteIn().ids_texto() == []
