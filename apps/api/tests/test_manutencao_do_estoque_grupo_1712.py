# ruff: noqa: F811
"""17/12/2026 (Eduardo: "preciso que aquele negocio de incluir na manutenção, nao fique so para
admin"): o POST /api/pedidos-venda/manutencao/do-estoque também pela caixinha do grupo — a
linha Pedidos › Manutenção "editar" (`pedidos_manutencao` desde a M-1015; antes, `erp_pedidos`)
com a aba Produtos do Estoque
(`estoque_produtos` ver e uma tag de estoque) —, só com um código das tags e dos centros de custo
da pessoa. O /me diz à tela (`erp_manutencao_do_estoque`). O cenário é o do botão do
administrador (16/12)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import Devolution
from app.services import centro_custo_acesso, devolucao_erp, erp_acesso
from app.services import estoque_movimentacao as mov
from tests.test_manutencao_do_estoque_1612 import MALA, URL, _mala_com_saldo
from tests.test_manutencao_finalizar_m838 import (  # noqa: F401
    ROTA,
    _no_erp,
    _saldo_erp,
    _sem_bling,
    cena,
    erp,
    pytestmark,
)


@pytest.fixture(autouse=True)
def _a_pagina_le_o_mesmo_erp(erp, monkeypatch):
    """A conferência da página do produto (services/estoque_consulta_produto) lê o ERP pelo
    transporte da Movimentação: o mesmo ERP de mentira do cenário."""
    monkeypatch.setattr(mov, "_TRANSPORTE_ERP", devolucao_erp._TRANSPORTE_ERP)


EDITA = {
    "pedidos_manutencao": {"view": True, "edit": True, "delete": False},
    "estoque_produtos": {"view": True, "edit": False, "delete": False},
}


# M-1015: a linha Pedidos com Ver, Editar e Excluir e a Manutenção desmarcada.
SO_PEDIDOS = {"erp_pedidos": {"view": True, "edit": True, "delete": True}}


async def _pessoa(db, make_user, permissions, tags=("mala",)):
    u = await make_user(permissions=permissions)
    u.stock_tags = list(tags)
    await db.commit()
    return u


async def _mandar(client, chave="grupo-mala-0001", **corpo):
    return await client.post(
        URL,
        json={"sku": MALA, "quantidade": 1, **corpo},
        headers={"Idempotency-Key": chave} if chave else {},
    )


async def test_a_regra_e_a_caixinha_do_grupo(db, make_user, cena):
    ok = await _pessoa(db, make_user, EDITA)
    assert erp_acesso.manda_do_estoque(cena.harry) is True
    assert erp_acesso.manda_do_estoque(ok) is True
    # Excluir liga Editar (acesso_grupos._uma): vale também.
    exclui = await _pessoa(
        db,
        make_user,
        {**EDITA, "pedidos_manutencao": {"view": True, "edit": False, "delete": True}},
    )
    assert erp_acesso.manda_do_estoque(exclui) is True
    for perms, tags in (
        (
            {**EDITA, "pedidos_manutencao": {"view": True, "edit": False, "delete": False}},
            ("mala",),
        ),
        (
            {**EDITA, "pedidos_manutencao": {"view": False, "edit": True, "delete": False}},
            ("mala",),
        ),
        ({"pedidos_manutencao": EDITA["pedidos_manutencao"]}, ("mala",)),  # sem a aba Produtos
        (EDITA, ()),  # sem tag de estoque
        # M-1015: só a linha Pedidos (`erp_pedidos`, com tudo), sem a Manutenção: sem o botão.
        ({**SO_PEDIDOS, "estoque_produtos": EDITA["estoque_produtos"]}, ("mala",)),
    ):
        u = await _pessoa(db, make_user, perms, tags)
        assert erp_acesso.manda_do_estoque(u) is False, (perms, tags)


async def test_o_grupo_com_editar_manda_e_a_peca_entra_na_manutencao(
    client, db, cena, erp, auth_as, make_user
):
    _mala_com_saldo(erp)
    pessoa = await _pessoa(db, make_user, EDITA)
    auth_as(pessoa)

    me = (await client.get("/api/auth/me")).json()
    assert me["erp_manutencao_do_estoque"] is True

    r = await _mandar(client, observacao="alça solta")

    assert r.status_code == 200, r.text
    assert r.json()["texto"] == "b007.18 saiu do estoque e está em Pedidos › Manutenção."
    assert _saldo_erp(erp, MALA) == 2
    (row,) = list(await db.scalars(select(Devolution).execution_options(populate_existing=True)))
    assert (row.sku, row.quantidade, row.pedido_bling, row.peca_salva_por) == (
        MALA,
        1,
        None,
        pessoa.id,
    )
    # A pessoa vê a peça na subaba Manutenção.
    assert [i["codigo"] for i in (await client.get(ROTA)).json()["itens"]] == [MALA]
    # A repetição com a mesma chave não tira de novo.
    assert (await _mandar(client, observacao="alça solta")).status_code == 200
    assert _saldo_erp(erp, MALA) == 2
    _sem_bling(cena)


async def test_sem_a_caixinha_403_e_nada_sai(client, db, cena, erp, auth_as, make_user):
    _mala_com_saldo(erp)
    for perms in (
        {**EDITA, "pedidos_manutencao": {"view": True, "edit": False, "delete": False}},
        {"pedidos_manutencao": EDITA["pedidos_manutencao"]},
        {**SO_PEDIDOS, "estoque_produtos": EDITA["estoque_produtos"]},  # M-1015: só a Pedidos
    ):
        u = await _pessoa(db, make_user, perms)
        auth_as(u)
        assert (await client.get("/api/auth/me")).json()["erp_manutencao_do_estoque"] is False
        r = await _mandar(client)
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "erp_sem_acesso"), perms
    assert _saldo_erp(erp, MALA) == 3
    assert list(await db.scalars(select(Devolution))) == []


async def test_codigo_fora_das_tags_ou_do_centro_404_e_nada_sai(
    client, db, cena, erp, auth_as, make_user, monkeypatch
):
    _mala_com_saldo(erp)
    _no_erp(erp, "dg009.pi", "Uranyx F100", "500")
    erp.command(
        "e-dg", "stock.own.post", {"sku": "dg009.pi", "type": "E", "quantity": 2, "note": "carga"}
    )
    auth_as(await _pessoa(db, make_user, EDITA, tags=("mala",)))

    r = await _mandar(client, sku="dg009.pi")
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == {
        "code": "produto_nao_encontrado",
        "message": "Produto não encontrado.",
    }
    assert _saldo_erp(erp, "dg009.pi") == 2

    # Nas tags, mas de outro centro de custo da pessoa (M-982): o mesmo 404.
    async def _nenhum(_session, _cerca, _skus):
        return set()

    monkeypatch.setattr(centro_custo_acesso, "codigos_permitidos", _nenhum)
    r = await _mandar(client, chave="grupo-mala-0002")
    assert r.status_code == 404, r.text
    assert _saldo_erp(erp, MALA) == 3
    assert list(await db.scalars(select(Devolution))) == []


async def test_o_administrador_continua_como_antes(client, db, cena, erp, auth_as):
    _mala_com_saldo(erp)
    auth_as(cena.harry)
    assert (await client.get("/api/auth/me")).json()["erp_manutencao_do_estoque"] is True
    r = await _mandar(client, chave="admin-mala-0001")
    assert r.status_code == 200, r.text
    assert _saldo_erp(erp, MALA) == 2


async def test_codigo_com_espaco_no_meio_ou_de_outro_jeito(
    client, db, cena, erp, auth_as, make_user
):
    """Revisão (17/12): "b007 .18" o ERP acharia como b007.18, mas a cerca leria outra base; o
    código tem que ser um dos da página, e a linha leva o código como o ERP o escreve."""
    _mala_com_saldo(erp)
    auth_as(await _pessoa(db, make_user, EDITA))
    for torto in ("b007 .18", "b007\t.18"):
        r = await _mandar(client, sku=torto, chave=f"torto-{len(torto)}-0001")
        assert r.status_code == 404, (torto, r.text)
    assert _saldo_erp(erp, MALA) == 3

    r = await _mandar(client, sku="B007.18", chave="maiuscula-0001")
    assert r.status_code == 200, r.text
    (row,) = list(await db.scalars(select(Devolution)))
    assert row.sku == MALA
    assert _saldo_erp(erp, MALA) == 2


async def test_estoque_fora_na_conferencia_503_e_nada_sai(
    client, db, cena, erp, auth_as, make_user, monkeypatch
):
    _mala_com_saldo(erp)
    auth_as(await _pessoa(db, make_user, EDITA))

    async def _fora(_rota, _params):
        raise mov.ErpForaError

    monkeypatch.setattr(mov, "ler_erp", _fora)
    r = await _mandar(client)
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "estoque_fora")
    assert _saldo_erp(erp, MALA) == 3
    assert list(await db.scalars(select(Devolution))) == []
