# ruff: noqa: F811
"""16/12/2026 — o botão "Manutenção" do quadro do Estoque (POST
/api/pedidos-venda/manutencao/do-estoque): a peça sai do Estoque do DaVinci e entra em Pedidos ›
Manutenção sem pedido; a repetição não tira duas vezes; a recusa do Estoque não deixa linha; o
Finalizar funciona sem pedido; quem é do estoque a vê, a equipe de vendas não.

O cenário (o ERP de verdade em SQLite, o Bling de mentira) é o do Finalizar (M-838)."""

from __future__ import annotations

import httpx
from sqlalchemy import delete, func, select

from app.models import Chamado, Devolution, Refund
from app.services import devolucao_erp
from tests.test_manutencao_finalizar_m838 import (  # noqa: F401
    ROTA,
    VER,
    _entradas_erp,
    _finalizar,
    _linha,
    _no_erp,
    _saldo_erp,
    _sem_bling,
    cena,
    erp,
    pytestmark,
)

URL = f"{ROTA}/do-estoque"
CHAVE = {"Idempotency-Key": "tela-estoque-0001"}
MALA = "b007.18"


def _mala_com_saldo(base, n: int = 3) -> None:
    _no_erp(base, MALA, "Mala Media M1 - Preto", "80")
    base.command(
        "e-mala", "stock.own.post", {"sku": MALA, "type": "E", "quantity": n, "note": "carga"}
    )
    assert _saldo_erp(base, MALA) == n


async def _linhas(db) -> list[Devolution]:
    return list(await db.scalars(select(Devolution).execution_options(populate_existing=True)))


async def _mandar(client, chave=CHAVE, **corpo):
    return await client.post(URL, json={"sku": MALA, "quantidade": 1, **corpo}, headers=chave)


async def test_sai_do_estoque_e_entra_na_manutencao_sem_pedido(client, db, cena, erp, auth_as):
    _mala_com_saldo(erp)
    auth_as(cena.harry)

    r = await _mandar(client, observacao="rodinha quebrada")

    assert r.status_code == 200, r.text
    assert r.json()["texto"] == "b007.18 saiu do estoque e está em Pedidos › Manutenção."
    assert _saldo_erp(erp, MALA) == 2
    assert _entradas_erp(erp, "Manutenção · rodinha quebrada") == 1
    (item,) = (await client.get(ROTA)).json()["itens"]
    assert (item["codigo"], item["quantidade"], item["pedido_bling"], item["conta"]) == (
        MALA,
        1,
        None,
        "Estoque",
    )
    assert (item["do_estoque"], item["defeito"]) == (True, "rodinha quebrada")
    assert item["data"] and item["entrada"] and item["finalizado"] is None
    assert item["pode_finalizar"] is True
    # Nenhum reembolso, nenhum chamado, nada ao Bling.
    assert await db.scalar(select(func.count()).select_from(Refund)) == 0
    assert await db.scalar(select(func.count()).select_from(Chamado)) == 0
    _sem_bling(cena)


async def test_repetir_o_envio_nao_tira_duas_vezes(client, db, cena, erp, auth_as):
    _mala_com_saldo(erp)
    auth_as(cena.harry)

    a, b = await _mandar(client), await _mandar(client)

    assert (a.status_code, b.status_code) == (200, 200), b.text
    assert a.json()["id"] == b.json()["id"]
    assert _saldo_erp(erp, MALA) == 2
    assert len(await _linhas(db)) == 1
    # A mesma chave com outra quantidade: recusada, nada muda.
    c = await _mandar(client, quantidade=2)
    assert (c.status_code, c.json()["detail"]["code"]) == (409, "idempotency_conflito")
    assert _saldo_erp(erp, MALA) == 2


async def test_sem_saldo_ou_campo_errado_nao_grava_nada(client, db, cena, erp, auth_as):
    _mala_com_saldo(erp, 1)
    auth_as(cena.harry)

    r = await _mandar(client, quantidade=2)
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "estoque_recusou")
    assert "1" in r.json()["detail"]["message"]
    for corpo in ({"quantidade": 0}, {"quantidade": True}, {"quantidade": 1.5}, {"sku": " "}):
        assert (await _mandar(client, **corpo)).status_code == 422, corpo
    assert (await _mandar(client, chave={})).status_code == 422

    assert _saldo_erp(erp, MALA) == 1
    assert await _linhas(db) == []


async def test_resposta_perdida_repete_sem_tirar_de_novo(
    client, db, cena, erp, auth_as, monkeypatch
):
    """O Estoque tirou a peça, mas a resposta se perdeu: nada fica na lista, e o mesmo envio,
    repetido, põe a peça na Manutenção sem tirar outra."""
    _mala_com_saldo(erp)
    auth_as(cena.harry)
    verdadeiro = devolucao_erp._TRANSPORTE_ERP

    class _Perde(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            await verdadeiro.handle_async_request(request)
            raise httpx.ReadTimeout("perdida", request=request)

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", _Perde())
    r = await _mandar(client)
    assert r.status_code == 503 and "não sai duas vezes" in r.json()["detail"]["message"]
    assert await _linhas(db) == []
    assert _saldo_erp(erp, MALA) == 2

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", verdadeiro)
    r = await _mandar(client)
    assert r.status_code == 200, r.text
    assert _saldo_erp(erp, MALA) == 2
    assert len(await _linhas(db)) == 1


async def test_finalizar_novo_volta_ao_estoque_sem_pedido(client, db, cena, erp, auth_as):
    _no_erp(erp, "dg009.pi", "Uranyx F100", "500")
    erp.command(
        "e-dg", "stock.own.post", {"sku": "dg009.pi", "type": "E", "quantity": 2, "note": "carga"}
    )
    auth_as(cena.harry)
    assert (await _mandar(client, sku="dg009.pi")).status_code == 200
    assert _saldo_erp(erp, "dg009.pi") == 1
    (row,) = await _linhas(db)

    r = await _finalizar(client, row, armazem=".pi", condicao="Novo")

    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["estoque_status"] == "ok", corpo
    assert "pedido" not in corpo["mensagem"].lower(), corpo["mensagem"]
    row = await _linha(db, row)
    assert (row.peca_situacao_id, row.pedido_bling) == (545902, None)
    assert _saldo_erp(erp, "dg009.pi") == 2
    (item,) = (await client.get(ROTA)).json()["itens"]
    assert item["finalizado"] is not None
    _sem_bling(cena)


async def test_servico_e_valor_da_peca_sem_pedido(client, db, cena, erp, auth_as):
    from app.models.pedido_servico import PedidoServico

    _mala_com_saldo(erp)
    db.add(PedidoServico(nome="Rodinha", valor_maximo=40))
    await db.commit()
    auth_as(cena.harry)
    feito = (await _mandar(client)).json()

    r = await client.patch(
        f"{ROTA}/{feito['id']}", json={"servicos": [{"nome": "Rodinha", "valor": 25}]}
    )
    # Esta tabela não é limpa entre os arquivos de teste.
    await db.execute(delete(PedidoServico))
    await db.commit()

    assert r.status_code == 200, r.text
    assert r.json()["valor"] == 25
    assert "chamado" not in r.json()


async def test_quem_manda_e_quem_ve(client, db, cena, erp, auth_as, make_user):
    _mala_com_saldo(erp)
    estoque = await make_user(permissions=VER)
    estoque.stock_tags = ["pi", "ra"]
    await db.commit()
    vendas = await make_user(permissions=VER)
    auth_as(cena.harry)
    assert (await _mandar(client)).status_code == 200

    auth_as(estoque)
    assert [i["codigo"] for i in (await client.get(ROTA)).json()["itens"]] == [MALA]
    assert (await _mandar(client, chave={"Idempotency-Key": "outra-0002"})).status_code == 403
    auth_as(vendas)
    r = await client.get(ROTA)
    assert r.status_code == 403 or r.json()["itens"] == []
    assert _saldo_erp(erp, MALA) == 2
