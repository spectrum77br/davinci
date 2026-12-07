"""A venda lida vira pedido no laço de produção (07/12/2026, Marco: "Sim, encaixar").

Até aqui só a homologação criava o pedido a partir da venda lida, numa cópia (homolog.auto_import).
Na produção a conta trocada lia a venda e não nascia pedido nenhum. Agora a rodada de cada conta
(native_ingest.service_round) cria, atrás de três travas: a variável do servidor
(ERP_ALLOW_AUTHORITY_SWITCH=1), a conta em autoridade `own` e o momento que o set_authority gravou.
Sem as três, nada muda.
"""

# ruff: noqa: F811 - the fixtures come from test_bling_compat and test_native_ingest

import json
from datetime import timedelta

import pytest
import test_reserva_pedidos as tr
from test_bling_compat import bling, client  # noqa: F401 - fixtures
from test_bling_compat import go as esperar
from test_core import balance, order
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
from app.erp_local.core import ERPError

CANAL = "ml"


@pytest.fixture
def trocada(ml_account, monkeypatch):
    """A conta trocada pelo set_authority, valendo para as vendas feitas desde 3 h antes."""
    monkeypatch.setenv(native_ingest.SWITCH_ENV, "1")
    native_ingest.set_authority(
        ml_account, CANAL, ML_STORE, "own", since=NOW - timedelta(hours=3), now=NOW
    )
    return ml_account


def venda(erp, externo, *, comprador=True, **campos):
    observe_orders(erp, CANAL, ML_STORE, sale(externo, **campos))
    if comprador:
        capture_buyer(erp, externo)


def criar(erp):
    return native_ingest.promote_due(erp, CANAL, ML_STORE)


def pedidos(erp):
    """O número da loja de cada pedido que existe no ERP."""
    with erp.connection() as db:
        return [
            json.loads(r["data"])["external_id"]
            for r in db.execute("SELECT data FROM documents WHERE kind='order' ORDER BY rowid")
        ]


# ------------------------------------------------------------------------------ as travas


def test_sem_as_tres_travas_nada_nasce(ml_account, monkeypatch):
    erp = ml_account  # autoridade `own` posta à mão no banco, sem o set_authority
    venda(erp, "A1")
    monkeypatch.delenv(native_ingest.SWITCH_ENV, raising=False)
    assert criar(erp) is None  # a variável do servidor
    monkeypatch.setenv(native_ingest.SWITCH_ENV, "1")
    assert criar(erp) == {"created": [], "waiting": {"sem_inicio": 1}}  # o momento da troca
    with erp.connection() as db:
        db.execute("UPDATE ingest_accounts SET authority='bling'")
    assert criar(erp) is None  # a conta ainda no Bling
    assert pedidos(erp) == []


def test_a_troca_guarda_o_momento_e_a_volta_esquece(ml_account, monkeypatch):
    erp = ml_account
    monkeypatch.setenv(native_ingest.SWITCH_ENV, "1")
    for ruim in (NOW + timedelta(minutes=1), NOW - timedelta(hours=25)):
        with pytest.raises(ERPError, match="últimas 24 horas"):
            native_ingest.set_authority(erp, CANAL, ML_STORE, "own", since=ruim, now=NOW)
    with pytest.raises(ERPError, match="Conta sem recepção"):
        native_ingest.set_authority(erp, CANAL, "nao-existe", "own", now=NOW)
    native_ingest.set_authority(erp, CANAL, ML_STORE, "own", now=NOW)  # sem `since`: de agora
    with erp.connection() as db:
        assert native_ingest.own_since(db, CANAL, ML_STORE) == NOW
    venda(erp, "A1")  # feita 2 h antes da troca: é da cópia do Bling, não nasce aqui
    assert criar(erp) == {"created": [], "waiting": {}}
    native_ingest.set_authority(erp, CANAL, ML_STORE, "bling")
    with erp.connection() as db:
        assert native_ingest.own_since(db, CANAL, ML_STORE) is None
    assert criar(erp) is None and pedidos(erp) == []


# ---------------------------------------------------------------------------- o que nasce


def test_venda_da_conta_trocada_nasce_em_aberto_uma_vez_e_avisa_o_davinci(trocada, client):
    erp = trocada
    venda(erp, "A1")
    livre = balance(erp)
    feito = criar(erp)
    assert len(feito["created"]) == 1 and feito["waiting"] == {}
    assert documento(erp, feito["created"][0])[0] == "reserved"
    assert balance(erp) != livre  # motores desligados: o pedido reserva sozinho
    achado = esperar(client.list_pedidos_vendas(numeros_lojas=["A1"]))[0]
    assert esperar(client.get_order(achado["id"]))["situacao"]["id"] == 6  # Em aberto
    with erp.connection() as db:
        aviso = db.execute(
            "SELECT body FROM compat_outbox WHERE event='pedido.alteracao' ORDER BY id DESC"
        ).fetchone()
    assert json.loads(aviso["body"])["dados"]["id"] == achado["id"]
    # A rodada seguinte não cria de novo.
    assert criar(erp) == {"created": [], "waiting": {}}
    assert pedidos(erp) == ["A1"]


def test_so_nasce_a_venda_feita_desde_o_momento_da_troca(trocada):
    erp = trocada
    venda(erp, "VELHA", created=NOW - timedelta(hours=4))
    venda(erp, "NOVA", created=NOW - timedelta(hours=1))
    assert len(criar(erp)["created"]) == 1
    assert pedidos(erp) == ["NOVA"]


def test_venda_que_a_copia_do_dia_da_troca_ja_trouxe_nao_nasce_de_novo(trocada):
    """A cópia dos pedidos abertos guarda a loja do Bling quando não conhece a conta: o mesmo
    número sob outro nome. No carrinho, o número de qualquer pedido dele."""
    erp = trocada
    order(erp, external="A1", sku="demo.aparelho")
    order(erp, external="B1", sku="demo.aparelho")
    venda(erp, "A1")
    venda(erp, "B1", pack="CARRINHO-9")
    assert criar(erp) == {"created": [], "waiting": {}}
    assert pedidos(erp) == ["A1", "B1"]


def test_o_que_falta_espera_a_proxima_rodada_e_o_que_nao_esta_aberto_fica_de_fora(trocada):
    erp = trocada
    venda(erp, "SEM-COMPRADOR", comprador=False)
    venda(erp, "NAO-PAGA", status="payment_required")
    venda(erp, "CANCELADA", status="cancelled")
    venda(erp, "ENVIADA", status="shipped")
    assert criar(erp) == {"created": [], "waiting": {"ingest_recipient": 1}}
    capture_buyer(erp, "SEM-COMPRADOR")
    assert len(criar(erp)["created"]) == 1
    assert pedidos(erp) == ["SEM-COMPRADOR"]


# ------------------------------------------------------------------------ a rodada inteira


def test_a_rodada_de_producao_cria_e_so_fala_de_pedidos_com_as_travas_abertas(trocada, monkeypatch):
    erp = trocada
    monkeypatch.setattr(native_ingest, "run_account", lambda *a, **k: {"state": "complete"})
    monkeypatch.setattr(native_ingest, "run_lookback", lambda *a, **k: None)
    venda(erp, "A1")
    rodada = native_ingest.service_round(erp, CANAL, ML_STORE, None)
    assert len(rodada["orders"]["created"]) == 1 and rodada["status"] == {"flagged": []}
    monkeypatch.delenv(native_ingest.SWITCH_ENV)
    assert "orders" not in native_ingest.service_round(erp, CANAL, ML_STORE, None)


def test_erro_ao_criar_nao_para_a_leitura_nem_a_conferencia_de_cancelados(trocada, monkeypatch):
    erp = trocada
    monkeypatch.setattr(native_ingest, "run_account", lambda *a, **k: {"state": "complete"})
    monkeypatch.setattr(native_ingest, "run_lookback", lambda *a, **k: None)

    def quebra(*_a, **_k):
        raise ERPError("ingest_store", "Conta sem recepção configurada.", 404)

    monkeypatch.setattr(native_ingest, "promote_due", quebra)
    rodada = native_ingest.service_round(erp, CANAL, ML_STORE, None)
    assert rodada["orders"] == {"created": [], "waiting": {}, "error": "ingest_store"}
    assert rodada["status"] == {"flagged": []}


def test_dia_da_troca_o_pedido_nasce_sem_mexer_no_saldo_e_o_motor_reserva_uma_vez(
    trocada, client, monkeypatch
):
    erp = trocada
    tr.produto(erp, "a1", 5)
    dv = Troca(erp, client, monkeypatch)
    venda(erp, "A1", sku="a1")
    (novo,) = criar(erp)["created"]
    assert documento(erp, novo)[1][pedido_estoque.MARCA] is True
    assert saldo(erp) == (5, 0)  # nasceu: ainda ninguém reservou
    dv.espelhar("A1", 1)  # o DaVinci recebeu o aviso e copiou o pedido
    assert saldo(erp) == (5, 1)
    assert criar(erp) == {"created": [], "waiting": {}}
    assert saldo(erp) == (5, 1)


# ------------------------------------------------------------ quem envia é a plataforma


def envio(erp, externo, tipo):
    """O tipo de logística que o Mercado Livre disse no envio (guardado como `carrier`)."""
    with erp.connection() as db:
        onde = "channel='ml' AND store=? AND number=?"
        (dados,) = db.execute(
            f"SELECT data FROM store_tracking WHERE {onde}",  # noqa: S608
            (ML_STORE, externo),
        ).fetchone()
        db.execute(
            f"UPDATE store_tracking SET data=? WHERE {onde}",  # noqa: S608
            (json.dumps({**json.loads(dados), "carrier": tipo}), ML_STORE, externo),
        )


def test_venda_full_do_mercado_livre_nao_vira_pedido_nem_mexe_no_saldo(trocada):
    """Full: a peça sai do depósito do Mercado Livre, não do nosso (07/12/2026, Marco: "venda
    Full/FBA não foi examinada, veja isso")."""
    erp = trocada
    venda(erp, "F1")
    envio(erp, "F1", "fulfillment")
    venda(erp, "A1")
    envio(erp, "A1", "xd_drop_off")  # agência: é nossa, nasce
    reservado = balance(erp)[1]
    feito = criar(erp)
    assert len(feito["created"]) == 1 and feito["waiting"] == {"ingest_store_ships": 1}
    assert pedidos(erp) == ["A1"]
    assert balance(erp)[1] - reservado == 1  # só a venda nossa reservou
    with erp.connection() as db:
        plano = native_ingest.promotion_plan(db, CANAL, ML_STORE)
    assert plano["blocked"] == {"store_ships": 1}
    with pytest.raises(ERPError, match="Full/FBA"):
        native_ingest.promote(erp, CANAL, ML_STORE, "F1", depot="geral")


@pytest.mark.parametrize("quem", ["AMAZON", "SHOPEE", "TIKTOK"])
def test_venda_que_a_plataforma_diz_que_ela_envia_nao_vira_pedido(trocada, quem):
    """FBA da Amazon e o Full da Shopee e do TikTok vêm na própria venda (`fulfilled_by`)."""
    erp = trocada
    observe_orders(erp, CANAL, ML_STORE, {**sale("F2"), "fulfilled_by": quem})
    capture_buyer(erp, "F2")
    observe_orders(erp, CANAL, ML_STORE, {**sale("A2"), "fulfilled_by": "MERCHANT"})
    capture_buyer(erp, "A2")
    feito = criar(erp)
    assert len(feito["created"]) == 1 and feito["waiting"] == {"ingest_store_ships": 1}
    assert pedidos(erp) == ["A2"]
