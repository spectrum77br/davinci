"""O cancelamento que vem da loja, no pedido próprio (07/12/2026, Marco: "Sim, conferir").

Como é com o Bling hoje (30 dias até 07/12/2026: 30 pedidos entraram em Verificar Cancelamento
"Fora do DaVinci" e 44 saíram dela para Cancelado pelo Robô da Logística): a loja cancela, o Bling
põe o pedido em Verificar Cancelamento (83962) sem mexer no estoque e avisa o DaVinci; o Robô da
Logística lê a situação AO VIVO (logistica_bling._resolve_status), casa a regra da aba Status e
leva a Cancelado (12), que estorna o estoque.

No ERP o caminho é o mesmo: a leitura da conta marca o pedido (native_ingest.sync_promoted), o
aviso sai pela fila da API compatível e o Cancelado vem do DaVinci pela mesma API. O pedido não
vira Cancelado sozinho dentro do ERP, de propósito.
"""

# ruff: noqa: F811 - the fixtures come from test_bling_compat and test_native_ingest

import json

import test_baixa_pedidos as tb
import test_reserva_pedidos as tr
from test_bling_compat import bling, client  # noqa: F401 - fixtures
from test_bling_compat import go as esperar
from test_core import balance
from test_native_ingest import (
    ML_STORE,
    NOW,
    capture_buyer,
    ml_account,  # noqa: F401 - fixture
    observe_orders,
    sale,
)
from test_pedido_estoque import Troca, documento, saldo

from app.erp_local import native_ingest, pedido_estoque
from app.erp_local import reserva_pedidos as rp

VERIFICAR, CANCELADO = native_ingest.VERIFY_CANCELLATION, 12


def nasce(erp, externo, sku="demo.aparelho"):
    observe_orders(erp, "ml", ML_STORE, sale(externo, sku=sku))
    capture_buyer(erp, externo)
    return native_ingest.promote(erp, "ml", ML_STORE, externo, depot="geral")


def loja_cancela(erp, externo, sku="demo.aparelho"):
    from datetime import timedelta

    observe_orders(
        erp,
        "ml",
        ML_STORE,
        {
            **sale(externo, status="cancelled", sku=sku),
            "updated_at": (NOW + timedelta(hours=1)).isoformat(),
        },
    )
    return native_ingest.sync_promoted(erp, "ml", ML_STORE)["flagged"]


def avisos(erp):
    """Os números de pedido que a fila de avisos ao DaVinci tem, na ordem."""
    with erp.connection() as db:
        return [
            json.loads(r["body"])["dados"]["id"]
            for r in db.execute(
                "SELECT body FROM compat_outbox WHERE event='pedido.alteracao' ORDER BY id"
            )
        ]


def no_davinci(client, externo):
    achado = esperar(client.list_pedidos_vendas(numeros_lojas=[externo]))[0]
    return achado["id"], esperar(client.get_order(achado["id"]))["situacao"]["id"]


def test_cancelado_na_loja_vai_para_verificar_cancelamento_e_avisa_o_davinci(ml_account, client):
    erp = ml_account
    criado = nasce(erp, "A1")
    reservado = balance(erp)
    bid, situacao = no_davinci(client, "A1")
    assert situacao == 6
    antes = avisos(erp)
    assert loja_cancela(erp, "A1") == [criado["id"]]
    # Não virou Cancelado sozinho: fica marcado, com a reserva, até o DaVinci decidir.
    assert documento(erp, criado["id"])[0] == "reserved"
    assert no_davinci(client, "A1") == (bid, VERIFICAR)
    assert balance(erp) == reservado
    # O DaVinci fica sabendo, como no aviso que o Bling manda.
    assert avisos(erp) == [*antes, bid]
    # A rodada seguinte não marca nem avisa de novo.
    assert native_ingest.sync_promoted(erp, "ml", ML_STORE)["flagged"] == []
    assert avisos(erp) == [*antes, bid]


def test_robo_da_logistica_leva_a_cancelado_e_a_reserva_sai(ml_account, client):
    erp = ml_account
    livre = balance(erp)
    criado = nasce(erp, "A1")
    assert balance(erp) != livre
    loja_cancela(erp, "A1")
    bid, _situacao = no_davinci(client, "A1")
    # Regra "Verificar Cancelamento → Cancelado" da aba Status, pelo cliente de verdade do DaVinci.
    assert esperar(client.update_order_situacao(bid, CANCELADO)) is True
    assert documento(erp, criado["id"])[0] == "cancelled"
    assert no_davinci(client, "A1") == (bid, CANCELADO)
    assert balance(erp) == livre
    assert native_ingest.sync_promoted(erp, "ml", ML_STORE)["flagged"] == []


def test_dia_da_troca_o_cancelamento_da_loja_solta_a_reserva_uma_vez(
    ml_account, client, monkeypatch
):
    """Com os dois motores ligados a reserva é do motor: fica em Verificar Cancelamento e sai uma
    vez só quando o DaVinci leva o pedido a Cancelado."""
    erp = ml_account
    tr.produto(erp, "a1", 5)
    dv = Troca(erp, client, monkeypatch)
    criado = nasce(erp, "A1", sku="a1")
    assert documento(erp, criado["id"])[1][pedido_estoque.MARCA] is True
    bid = dv.espelhar("A1", 1)
    assert saldo(erp) == (5, 1)
    assert loja_cancela(erp, "A1", sku="a1") == [criado["id"]]
    assert avisos(erp)[-1] == bid
    # O aviso chega e o DaVinci grava a troca "fora" no histórico: sem caixinha, a reserva fica.
    dv.reserva.troca(bid, 6, VERIFICAR)
    dv.baixa.troca(bid, 6, VERIFICAR)
    dv.rodar()
    assert saldo(erp) == (5, 1)
    dv.situacao(bid, VERIFICAR, CANCELADO)
    assert saldo(erp) == (5, 0)
    assert documento(erp, criado["id"])[0] == "cancelled"
    with erp.connection() as db:
        assert rp.invariante(db) == []
    assert tb.livro(erp, bid) is None
