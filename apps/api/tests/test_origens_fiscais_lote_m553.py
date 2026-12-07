"""M-553 (06/12/2026): Cadastros › Origem fiscal — excluir várias de uma vez
(POST /api/origens-fiscais/excluir-varios, a peça da M-550).

Os TESTES do pedido que tocam o servidor, só no banco descartável (create_all com as 9 origens; o
fim de cada teste põe as 9 de volta). O Código da linha nova NÃO aceita 9 (0 a 8: a rota, a
CHECK do banco e a produção), então a "9 de teste" do pedido vira aqui uma origem de 1 a 8 sem uso
NESTE banco — nunca na produção:
(d) marcar a livre e a 0: o "só conferir" mostra o uso de cada uma e não apaga nada; Excluir: a
    livre sai, a 0 fica com "Origem 0 não pode ser excluída" (não "Em uso", mesmo em uso);
(e) produto de teste na origem: "Em uso por 1 produto" e fica; o produto de volta na 0: sai;
(g) 1.001 ids (inexistentes + uma livre) recusam tudo; ids que não existem são recusados; sem
    ser administrador, a rota recusa (os dois modos) e nada sai.
E mais: as travas são as do DELETE de um só (o DELETE segue com as frases de hoje); a corrida (um
produto grava a origem entre a conferência e a exclusão) volta como "Em uso" e as outras seguem;
o Histórico fica como o do DELETE de um só (uma linha por origem que saiu, com quem excluiu; o
"só conferir" e o lote todo recusado não registram nada).
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    HistoricoAlteracao,
    HistoricoEvento,
    OrigemFiscal,
    ProdutoRegra,
    UserRole,
)
from app.models import origem_fiscal as modelo
from app.security.jwt import issue_session_token
from app.services import produto_origem_fiscal as pof
from app.services.excluir_varios import LIMITE, MOTIVO_LIMITE

pytestmark = pytest.mark.asyncio

ROTA = "/api/origens-fiscais"
LOTE = f"{ROTA}/excluir-varios"
ZERO = "Origem 0 não pode ser excluída"
TEXTOS = dict(modelo.ORIGENS)


@pytest_asyncio.fixture(autouse=True)
async def _cadastro_de_fabrica(db: AsyncSession):
    """O cadastro nasce no create_all (as 9 origens) e o conftest não o limpa: quem mexe nele
    volta às 9 de fábrica no fim."""
    yield
    await db.rollback()
    await db.execute(update(ProdutoRegra).values(origem_fiscal=None))
    tabela = OrigemFiscal.__table__
    stmt = insert(tabela).values([{"codigo": c, "descricao": d} for c, d in modelo.ORIGENS])
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=["codigo"], set_={"descricao": stmt.excluded.descricao}
        )
    )
    await db.commit()


def _logar(client, user) -> None:
    """Login de verdade (cookie), para o gatilho do Histórico gravar quem mudou."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _lote(client, ids, **extra) -> dict:
    r = await client.post(LOTE, json={"ids": [str(i) for i in ids], **extra})
    assert r.status_code == 200, r.text
    return r.json()


async def _codigos(db: AsyncSession) -> list[int]:
    await db.commit()
    q = select(OrigemFiscal.codigo).order_by(OrigemFiscal.codigo)
    return list((await db.execute(q)).scalars())


async def _produtos(db: AsyncSession, **por_sku: int) -> None:
    for sku, origem in por_sku.items():
        db.add(ProdutoRegra(sku_base=sku, origem_fiscal=origem))
    await db.commit()


def _nome(c: int) -> str:
    return f"{c} - {TEXTOS[c]}"


# ================================================================ (d) a livre e a 0


async def test_d_conferir_mostra_o_uso_e_excluir_tira_a_livre_e_recusa_a_0(client, db, make_user):
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    # A 0 em uso (todo produto está nela na produção) e a 1 em uso por 2: a 0 é recusada pela
    # trava dela, antes do uso.
    await _produtos(db, t553a=0, t553b=0, t553c=1, t553d=1)

    conf = await _lote(client, [8, 0, 1], so_conferir=True)
    assert conf == {
        "detalhes": {"8": "Sem uso", "0": ZERO, "1": "Em uso por 2 produtos"},
        "recusados": [],
    }
    assert await _codigos(db) == list(range(9)), "conferir nunca apaga"
    # O "só conferir" não registra nada no Histórico.
    assert (await db.execute(select(HistoricoEvento))).scalars().all() == []

    r = await _lote(client, [8, 0])
    assert r == {
        "excluidos": ["8"],
        "recusados": [{"id": "0", "nome": _nome(0), "motivo": ZERO}],
        "notas": [],
    }
    assert await _codigos(db) == list(range(8)), "a 8 saiu; a 0 ficou"

    # O Histórico como o do DELETE de um só: uma linha da origem que saiu, com quem excluiu.
    apagadas = (
        (
            await db.execute(
                select(HistoricoAlteracao).where(
                    HistoricoAlteracao.tabela == "origens_fiscais",
                    HistoricoAlteracao.operacao == "D",
                )
            )
        )
        .scalars()
        .all()
    )
    assert [(x.antes["codigo"], x.antes["descricao"]) for x in apagadas] == [(8, TEXTOS[8])]
    assert {str(x.ator_id) for x in apagadas} == {str(eu.id)}


async def test_d_tudo_recusado_nao_apaga_nem_registra(client, db, make_user):
    _logar(client, await make_user(role=UserRole.ADMIN))
    await _produtos(db, t553a=3)
    r = await _lote(client, [0, 3])
    assert r["excluidos"] == []
    assert {x["id"]: x["motivo"] for x in r["recusados"]} == {
        "0": ZERO,
        "3": "Em uso por 1 produto",
    }
    assert await _codigos(db) == list(range(9))
    assert (await db.execute(select(HistoricoAlteracao))).scalars().all() == []
    assert (await db.execute(select(HistoricoEvento))).scalars().all() == []


# ================================================================ (e) produto de teste na origem


async def test_e_produto_de_teste_na_origem_recusa_e_de_volta_na_0_sai(
    client, db, make_user, auth_as
):
    auth_as(await make_user(role=UserRole.ADMIN))
    await _produtos(db, zteste_origem=7)

    conf = await _lote(client, [7], so_conferir=True)
    assert conf == {"detalhes": {"7": "Em uso por 1 produto"}, "recusados": []}
    r = await _lote(client, [7])
    assert r == {
        "excluidos": [],
        "recusados": [{"id": "7", "nome": _nome(7), "motivo": "Em uso por 1 produto"}],
        "notas": [],
    }
    assert 7 in await _codigos(db)

    # O produto de volta na 0: a 7 sai.
    await db.execute(
        update(ProdutoRegra).where(ProdutoRegra.sku_base == "zteste_origem").values(origem_fiscal=0)
    )
    await db.commit()
    assert (await _lote(client, [7], so_conferir=True))["detalhes"] == {"7": "Sem uso"}
    assert (await _lote(client, [7]))["excluidos"] == ["7"]
    assert 7 not in await _codigos(db)
    # A produção não muda: o produto continua na 0.
    assert (
        await db.scalar(
            select(ProdutoRegra.origem_fiscal).where(ProdutoRegra.sku_base == "zteste_origem")
        )
    ) == 0


async def test_as_travas_sao_as_do_delete_de_um_so(client, db, make_user, auth_as):
    """O DELETE de um só segue com as frases de hoje; o lote, com as do pedido, nas mesmas
    travas e na mesma ordem (a 0 antes do uso)."""
    auth_as(await make_user(role=UserRole.ADMIN))
    await _produtos(db, t553a=0, t553b=2)
    r = await client.delete(f"{ROTA}/0")
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {"code": "origem_padrao", "message": pof.MSG_PADRAO},
    )
    r = await client.delete(f"{ROTA}/2")
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {
            "code": "origem_em_uso",
            "message": "A origem fiscal 2 está em 1 produto: não pode ser excluída.",
            "produtos": 1,
        },
    )
    lote = await _lote(client, [0, 2])
    assert [(x["id"], x["motivo"]) for x in lote["recusados"]] == [
        ("0", ZERO),
        ("2", "Em uso por 1 produto"),
    ]
    assert (await client.delete(f"{ROTA}/6")).status_code == 204
    assert await _codigos(db) == [0, 1, 2, 3, 4, 5, 7, 8]


async def test_corrida_produto_grava_a_origem_no_meio(client, db, make_user, auth_as, monkeypatch):
    """A conferência passa, mas um produto gravou a origem antes do Excluir: o FK RESTRICT segura,
    a origem volta recusada com o uso de agora e a seguinte sai."""
    auth_as(await make_user(role=UserRole.ADMIN))
    await _produtos(db, t553a=4)
    uso_de_verdade = pof.uso
    chamadas = {"n": 0}

    async def uso_atrasado(session):
        chamadas["n"] += 1
        return {} if chamadas["n"] == 1 else await uso_de_verdade(session)

    monkeypatch.setattr(pof, "uso", uso_atrasado)
    r = await _lote(client, [4, 5])
    assert r["excluidos"] == ["5"]
    assert r["recusados"] == [{"id": "4", "nome": _nome(4), "motivo": "Em uso por 1 produto"}]
    assert await _codigos(db) == [0, 1, 2, 3, 4, 6, 7, 8]


# ======================================================= (g) limite, inexistente, permissão


async def test_g_mil_e_um_ids_recusam_tudo(client, db, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    ids = [str(100 + i) for i in range(LIMITE)] + ["8"]
    for extra in ({}, {"so_conferir": True}):
        r = await _lote(client, ids, **extra)
        assert len(r["recusados"]) == LIMITE + 1
        assert {x["motivo"] for x in r["recusados"]} == {MOTIVO_LIMITE}
        assert r.get("excluidos", []) == [] and r.get("detalhes", {}) == {}
    assert await _codigos(db) == list(range(9)), "nem a livre sai"


async def test_g_ids_que_nao_existem_sao_recusados(client, db, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await _lote(client, ["9", "-1", "abc", "8"])
    assert r["excluidos"] == ["8"]
    assert {x["id"]: x["motivo"] for x in r["recusados"]} == {
        "9": "A origem fiscal 9 não está no cadastro: ela pode ter sido excluída.",
        "-1": "A origem fiscal -1 não está no cadastro: ela pode ter sido excluída.",
        "abc": "Não encontrado.",
    }
    # De novo a 8 (já saiu): recusada, sem erro.
    r = await _lote(client, ["8"], so_conferir=True)
    assert r["detalhes"] == {}
    assert r["recusados"][0]["motivo"].startswith("A origem fiscal 8 não está no cadastro")


async def test_g_so_administrador(client, db, make_user, auth_as):
    quase = await make_user(
        permissions={
            "tabela_precos_produtos": {"view": True, "edit": True, "delete": True},
            "estoque_produtos": {"view": True, "edit": True, "delete": True},
            "cadastro_produtos": {"view": True, "edit": True, "delete": True},
        }
    )
    auth_as(quase)
    for extra in ({}, {"so_conferir": True}):
        r = await client.post(LOTE, json={"ids": ["8"], **extra})
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"}), r.text
    auth_as(None)
    assert (await client.post(LOTE, json={"ids": ["8"]})).status_code == 401
    assert await _codigos(db) == list(range(9))
