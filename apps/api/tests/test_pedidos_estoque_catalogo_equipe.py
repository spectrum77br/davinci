"""O catálogo de Pedidos inclui o estoque atual da equipe, mesmo sem vendas no período."""

from unittest.mock import AsyncMock

import pytest

from app.services import estoque_movimentacao as mov

URL = "/api/estoque/pedidos/catalogo"


@pytest.mark.asyncio
async def test_saldo_atual_so_da_equipe_mesmo_sem_pedido(
    client, db, auth_as, make_user, monkeypatch
):
    pessoa = await make_user(
        permissions={
            "controle_estoque": {"view": True},
            "controle_estoque_pedidos_todas_tags": True,
        }
    )
    pessoa.stock_tags = ["pi"]
    await db.commit()
    auth_as(pessoa)
    dados = {
        "produtos": [
            {
                "sku": "a11.pi",
                "nome": "Peça sem venda",
                "fisico": "7.5",
                "reserva": "1.5",
                "disponivel": "6",
                "custo": 111,
            },
            {
                "sku": "a12.pi",
                "nome": "Sem saldo",
                "fisico": "0",
                "reserva": "0",
                "disponivel": "0",
            },
            {
                "sku": "a13.pi+a14.pi",
                "nome": "Kit",
                "fisico": None,
                "reserva": None,
                "disponivel": None,
            },
            {
                "sku": "a15.ci",
                "nome": "Outra equipe",
                "fisico": "432",
                "reserva": "0",
                "disponivel": "432",
            },
        ]
    }
    leitura = AsyncMock(return_value=dados)
    monkeypatch.setattr(mov, "ler_erp", leitura)
    r = await client.get(URL, params={"tag": "ci"})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "private, no-store"
    assert r.json()["data"] == [
        {
            "sku": "a11.pi",
            "produto": "Peça sem venda",
            "tag": "pi",
            "fisico": 7.5,
            "reserva": 1.5,
            "disponivel": 6,
        },
        {
            "sku": "a12.pi",
            "produto": "Sem saldo",
            "tag": "pi",
            "fisico": 0,
            "reserva": 0,
            "disponivel": 0,
        },
        {
            "sku": "a13.pi+a14.pi",
            "produto": "Kit",
            "tag": "pi",
            "fisico": None,
            "reserva": None,
            "disponivel": None,
        },
    ]
    leitura.assert_awaited_once_with("/api/erp-local/estoque-consulta", {"saldos": "1"})
    leitura.return_value = {"produtos": [{"sku": "a11.pi", "nome": "Resposta incompleta"}]}
    assert (await client.get(URL)).status_code == 503
    pessoa.stock_tags = []
    await db.commit()
    assert (await client.get(URL)).status_code == 403
    leitura.reset_mock()
    auth_as(await make_user(permissions={}))
    assert (await client.get(URL)).status_code == 403
    leitura.assert_not_awaited()
