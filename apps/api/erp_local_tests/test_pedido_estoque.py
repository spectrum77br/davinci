"""Um dono só para o estoque do pedido próprio (07/12/2026, app/erp_local/pedido_estoque.py).

O dia da troca em miniatura: o pedido nasce no ERP, o DaVinci o copia para o espelho dele e muda a
situação pela API compatível (o cliente de verdade do DaVinci, sem rede), e os dois motores "pelos
pedidos" seguem o espelho e o histórico. Antes desta regra o mesmo pedido reservava e baixava duas
vezes: uma pelo pedido do ERP, outra pelo motor.
"""

# ruff: noqa: F811 - the fixtures come from test_bling_compat

from decimal import Decimal

import pytest
import test_baixa_pedidos as tb
import test_reserva_pedidos as tr
from test_bling_compat import bling, client, go  # noqa: F401 - fixtures
from test_core import order, run

from app.erp_local import baixa_pedidos as bp
from app.erp_local import pedido_estoque
from app.erp_local import reserva_pedidos as rp

SKU = "a1"


def saldo(erp, sku=SKU):
    """(Físico, Reservado)"""
    with erp.connection() as db:
        fisico, reservado = erp.balance(db, sku, "geral")
    return Decimal(fisico), Decimal(reservado)


def documento(erp, identifier):
    with erp.connection() as db:
        row, data = erp.document(db, identifier, "order")
    return row["status"], data


def movimentos(erp, sku=SKU):
    """(Físico ±, Reservado ±, motivo) de cada lançamento do código, fora a entrada inicial."""
    with erp.connection() as db:
        return [
            (Decimal(r["physical_delta"]), Decimal(r["reserved_delta"]), r["reason"])
            for r in db.execute(
                "SELECT physical_delta,reserved_delta,reason FROM movements "
                "WHERE sku=? ORDER BY id",
                (sku,),
            )
        ][1:]


def chave(erp, motor, estado):
    tabela = {"reserva": "reserva_pedidos_meta", "baixa": "baixa_pedidos_meta"}[motor]
    with erp.connection() as db:
        db.execute(f"UPDATE {tabela} SET estado=? WHERE id=1", (estado,))  # noqa: S608


@pytest.fixture
def peca(erp):
    tr.produto(erp, SKU, 5)
    return SKU


class Troca:
    """O DaVinci do dia da troca: copia o pedido do ERP para o espelho e, a cada situação, grava no
    ERP pela API compatível e deixa a linha no histórico que os dois motores leem."""

    def __init__(self, erp, client, monkeypatch):
        monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
        self.erp, self.client = erp, client
        self.reserva, self.baixa = tr.Davinci(), tb.Davinci()
        tr.ligar(erp)
        bp.ligar(erp, self.baixa, "teste", desde=tb.iso(tb.CORTE), schema="davinci")

    def espelhar(self, externo, quantidade):
        achado = go(self.client.list_pedidos_vendas(numeros_lojas=[externo]))[0]
        bid, numero = achado["id"], str(achado["numero"])
        self.reserva.pedido(bid, "6", itens=((SKU, quantidade),), numero=numero)
        self.baixa.pedido(bid, numero, (SKU, quantidade))
        self.rodar()
        return bid

    def situacao(self, bid, *caminho):
        for de, para in zip(caminho, caminho[1:], strict=False):
            assert go(self.client.update_order_situacao(bid, para)) is True
            self.reserva.troca(bid, de, para)
            self.baixa.troca(bid, de, para)
        self.rodar()

    def rodar(self):
        rp.rodada(self.erp, self.reserva, agora=tr.T0, schema="davinci")
        bp.rodada(self.erp, self.baixa, schema="davinci")


# ------------------------------------------------------------------------------- a regra


def test_com_os_motores_desligados_o_pedido_proprio_reserva_e_baixa_sozinho(erp, peca):
    criado = order(erp, external="L0", sku=SKU, quantity="2")
    assert saldo(erp) == (5, 2)
    run(erp, "order.stock", {"id": criado["id"]})
    assert saldo(erp) == (3, 0)
    assert pedido_estoque.MARCA not in documento(erp, criado["id"])[1]


@pytest.mark.parametrize(
    ("motor", "estado"), [("reserva", "ligada"), ("reserva", "pausada"), ("baixa", "ligada")]
)
def test_com_um_motor_fora_de_desligada_o_pedido_proprio_nao_mexe_no_saldo(
    erp, peca, motor, estado
):
    chave(erp, motor, estado)
    criado = order(erp, external="L1", sku=SKU, quantity="2")
    status, data = documento(erp, criado["id"])
    assert status == "reserved" and data[pedido_estoque.MARCA] is True
    assert saldo(erp) == (5, 0)
    # A troca de itens, a saída, o estorno e o cancelamento mudam o pedido, não o saldo.
    run(
        erp,
        "order.items",
        {
            "id": criado["id"],
            "items": [{"sku": SKU, "quantity": "3", "unit_price": "10.00"}],
            "reason": "teste",
        },
    )
    assert documento(erp, criado["id"])[1]["requirements"] == {SKU: "3.000"}
    run(erp, "order.stock", {"id": criado["id"]})
    assert documento(erp, criado["id"])[0] == "shipped"
    run(erp, "order.reverse_stock", {"id": criado["id"]})
    assert documento(erp, criado["id"])[0] == "reserved"
    run(erp, "order.cancel", {"id": criado["id"]})
    assert documento(erp, criado["id"])[0] == "cancelled"
    assert saldo(erp) == (5, 0) and movimentos(erp) == []


def test_pedido_marcado_segue_sem_mexer_depois_de_desligar_os_motores(erp, peca):
    """A reserva que ele soltaria nunca foi dele: sem a marca o cancelamento seria recusado por
    saldo (Reservado abaixo de zero)."""
    chave(erp, "reserva", "ligada")
    criado = order(erp, external="L2", sku=SKU, quantity="2")
    chave(erp, "reserva", "desligada")
    run(erp, "order.cancel", {"id": criado["id"]})
    assert documento(erp, criado["id"])[0] == "cancelled" and saldo(erp) == (5, 0)
    # O pedido que nasce agora, com os motores desligados, volta a reservar sozinho.
    order(erp, external="L3", sku=SKU, quantity="1")
    assert saldo(erp) == (5, 1)


def test_devolucao_entra_e_frente_de_caixa_sai_mesmo_com_os_motores_ligados(erp, peca):
    chave(erp, "baixa", "ligada")
    criado = order(erp, external="L4", sku=SKU, quantity="2")
    run(erp, "order.stock", {"id": criado["id"]})
    assert saldo(erp) == (5, 0)  # a saída é do motor
    run(erp, "order.return", {"id": criado["id"], "destination": "geral", "condition": "new"})
    assert saldo(erp) == (7, 0)  # a peça devolvida entra pelo ERP
    with erp.connection() as db:
        assert pedido_estoque.do_motor(db, {"pos": {"cash_id": "c1"}}) is False
        assert pedido_estoque.do_motor(db, {}) is True


# --------------------------------------------------------------------- o dia da troca


def test_dia_da_troca_o_pedido_reserva_e_baixa_uma_vez_so(erp, client, peca, monkeypatch):
    dv = Troca(erp, client, monkeypatch)
    criado = order(erp, external="LOJA-1", sku=SKU, quantity="2")
    assert saldo(erp) == (5, 0)  # nasceu no ERP: ainda ninguém reservou
    bid = dv.espelhar("LOJA-1", 2)
    assert saldo(erp) == (5, 2)  # o motor reservou, uma vez
    dv.situacao(bid, 6, 21)
    assert saldo(erp) == (5, 2)
    dv.situacao(bid, 21, 15)  # Em andamento: Lançar estoque no quadro
    assert saldo(erp) == (3, 0)
    assert documento(erp, criado["id"])[0] == "shipped"
    assert go(client.get_order(bid))["situacao"]["id"] == 15
    numero = dv.reserva.pedidos[bid]["numero"]
    # Três lançamentos e nenhum do pedido do ERP ("reserva LOJA-1", "order.ship LOJA-1").
    assert movimentos(erp) == [
        (0, 2, f"Reserva pedido {numero}"),
        (0, -2, f"Reserva pedido {numero} saiu: Em digitação → Em andamento"),
        (-2, 0, f"Pedido {numero}"),
    ]
    assert tb.livro(erp, bid)["estado"] == "baixada"


def test_dia_da_troca_espera_da_margem_e_cancelamento_nao_contam_em_dobro(
    erp, client, peca, monkeypatch
):
    """Aguardando Cancelamento → Atendido → Em aberto (a aprovação da margem em dois passos) só
    reabre o pedido; o cancelamento solta a reserva uma vez."""
    dv = Troca(erp, client, monkeypatch)
    criado = order(erp, external="LOJA-2", sku=SKU, quantity="1")
    bid = dv.espelhar("LOJA-2", 1)
    assert saldo(erp) == (5, 1)
    dv.situacao(bid, 6, 83955)
    assert saldo(erp) == (5, 0)
    dv.situacao(bid, 83955, 9, 6)
    assert saldo(erp) == (5, 1)
    assert documento(erp, criado["id"])[0] == "reserved"
    dv.situacao(bid, 6, 12)
    assert saldo(erp) == (5, 0)
    assert documento(erp, criado["id"])[0] == "cancelled"
    assert all(fisico == 0 for fisico, _reservado, _motivo in movimentos(erp))
    assert tb.livro(erp, bid) is None
