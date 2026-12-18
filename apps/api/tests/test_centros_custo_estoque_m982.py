# ruff: noqa: F811 (as fixtures `erp`, `cena` e `variantes` vêm de test_estoque_movimentacao)
"""M-982 (16/12/2026): no Estoque, a pessoa só vê os produtos dos centros de custo dela.

Estoque › Produtos (a lista e a página do produto, também o gravar) e a Movimentação (a lista, o
detalhe e o Conferido de hoje). O ERP é o de verdade, como em test_estoque_movimentacao.py.
O centro do produto é o da coluna Centro de custo (o escolhido no produto; senão a linha da
Vendas; senão a categoria). O administrador e quem tem todos os centros: como antes.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models import CentroCusto, Product, ProdutoRegra, UserRole
from app.services import estoque_movimentacao as mov
from tests.test_estoque_consulta import _saldo
from tests.test_estoque_consulta_produto import NAO_ENCONTRADO, ROTA
from tests.test_estoque_movimentacao import (  # noqa: F401 (fixtures)
    DIA,
    SO_NO_ERP,
    VER,
    _pegar,
    _usuario,
    brasilia,
    cena,
    erp,
    lancar,
    variantes,
)

pytestmark = pytest.mark.asyncio

PRODUTOS = {"estoque_produtos": {"view": True, "edit": True}}


@pytest_asyncio.fixture
async def centros(db, erp, cena, variantes):
    """a001 = Mala (escolhido no produto), a002 e c001 = Celular; b009 sem centro."""
    erp.command("criar-c001.pi", "product.create", {"sku": "c001.pi", "name": "Capa C001",
                                                     "kind": "simple"})  # fmt: skip
    mala = CentroCusto(nome="Mala")
    celular = (await db.scalars(select(CentroCusto).where(CentroCusto.nome == "Celular"))).one()
    db.add(mala)
    await db.flush()
    a001 = (await db.scalars(select(ProdutoRegra).where(ProdutoRegra.sku_base == "a001"))).one()
    a001.centro_custo_id = mala.id
    db.add_all(
        [
            ProdutoRegra(sku_base="a002", centro_custo_id=celular.id),
            ProdutoRegra(sku_base="c001", centro_custo_id=celular.id),
            Product(user_id=cena.admin.id, sku="c001.pi", name="Capa C001", stock=3,
                    reserved_stock=0, min_stock=0, situacao="A", formato="S"),
        ]
    )  # fmt: skip
    await db.commit()
    return {"mala": mala.id, "celular": celular.id}


async def _com_centros(db, u, ids):
    u.centros_custo = None if ids is None else [str(i) for i in ids]
    await db.commit()
    return u


async def _pessoa(db, make_user, ids, tags=("pi",), permissions=PRODUTOS):
    u = await make_user(role=UserRole.USER, permissions=permissions)
    u.stock_tags = list(tags)
    return await _com_centros(db, u, ids)


async def test_estoque_produtos_lista_so_os_do_centro(
    db, client, auth_as, make_user, erp, cena, centros
):
    _saldo(erp, "a001.pi", 7)
    _saldo(erp, "c001.pi", 3)

    async def skus(u):
        auth_as(u)
        r = await client.get("/api/estoque/consulta")
        assert r.status_code == 200, r.text
        return {p["sku"] for p in r.json()["data"]}

    todos = await skus(await _pessoa(db, make_user, None))
    assert {"a001.pi", "c001.pi"} <= todos
    so_mala = await skus(await _pessoa(db, make_user, [centros["mala"]]))
    assert "a001.pi" in so_mala and "c001.pi" not in so_mala
    so_celular = await skus(await _pessoa(db, make_user, [centros["celular"]]))
    assert "c001.pi" in so_celular and "a001.pi" not in so_celular
    # Os dois = todos os centros que existem = sem cerca.
    assert await skus(await _pessoa(db, make_user, list(centros.values()))) == todos
    assert so_mala | so_celular <= todos


async def test_pagina_do_produto_de_outro_centro_e_o_mesmo_404(
    db, client, auth_as, make_user, erp, cena, centros
):
    _saldo(erp, "a001.pi", 7)
    auth_as(await _pessoa(db, make_user, [centros["mala"]]))
    r = await client.get(ROTA, params={"sku": "a001.pi"})
    assert r.status_code == 200, r.text
    assert [c["sku"] for c in r.json()["codigos"]] == ["a001.pi"]
    for sku in ("c001.pi", "a002.pi", "naoexiste.pi"):
        r = await client.get(ROTA, params={"sku": sku})
        assert (r.status_code, r.json()) == (404, NAO_ENCONTRADO), sku
    # Gravar também: o mesmo 404, nada muda.
    r = await client.put(ROTA, json={"sku": "c001.pi", "ean": "7891234567895"})
    assert (r.status_code, r.json()) == (404, NAO_ENCONTRADO)
    # Celular abre a c001 e não a a001.
    auth_as(await _pessoa(db, make_user, [centros["celular"]]))
    assert (await client.get(ROTA, params={"sku": "c001.pi"})).status_code == 200
    r = await client.get(ROTA, params={"sku": "a001.pi"})
    assert (r.status_code, r.json()) == (404, NAO_ENCONTRADO)


async def test_movimentacao_so_os_do_centro(db, client, auth_as, erp, cena, centros, monkeypatch):
    monkeypatch.setattr(mov, "SO_ADMINISTRADOR", False)
    lancar(erp, "a001.pi", -2, brasilia(DIA, 10))
    lancar(erp, "c001.pi", -1, brasilia(DIA, 11))
    so_pi = await _usuario(db, "operador pi", UserRole.USER, tags=["pi"])
    auth_as(so_pi)
    todas = [x["sku"] for x in (await _pegar(client, "", de=DIA, ate=DIA)).json()["data"]]
    assert todas == ["a001.pi", "a002.pi", "b009.pi", "c001.pi"]
    # Só Mala: a a001 (Mala); a a002 e a c001 são Celular; a b009 não tem centro.
    await _com_centros(db, so_pi, [centros["mala"]])
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    assert [x["sku"] for x in r.json()["data"]] == ["a001.pi"]
    r = await _pegar(client, "/saidas", sku="a001.pi", de=DIA, ate=DIA)
    assert r.status_code == 200 and [x["quantidade"] for x in r.json()] == [2]
    for rota in ("/entradas", "/saidas"):
        r = await _pegar(client, rota, sku="c001.pi", de=DIA, ate=DIA)
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"}), rota
    # O Conferido de hoje usa a mesma lista.
    assert set(await mov.na_lista(db, so_pi, ["a001.pi", "c001.pi", "b009.pi"])) == {"a001.pi"}
    # Só Celular.
    await _com_centros(db, so_pi, [centros["celular"]])
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert [x["sku"] for x in r.json()["data"]] == ["a002.pi", "c001.pi"]
    # Administrador e NULL: como antes.
    await _com_centros(db, so_pi, None)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert [x["sku"] for x in r.json()["data"]] == todas
    auth_as(cena.admin)
    # 17/12/2026: + os 2 que só o ERP tem (o cenário dele), sem centro de custo para cercar.
    assert len((await _pegar(client, "", de=DIA, ate=DIA)).json()["data"]) == 6 + len(SO_NO_ERP)
