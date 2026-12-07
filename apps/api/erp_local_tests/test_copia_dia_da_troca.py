"""A cópia do dia da troca traz também o pedido que espera uma decisão de cancelamento
(07/12/2026, Marco: "Sim, incluir").

Até aqui cutover.import_open_orders só trazia Em aberto, Em andamento e Em digitação. O pedido em
Aguardando Cancelamento (83955, a espera da margem) ou em Verificar Cancelamento (83962, cancelado
na loja) ficava só no Bling: a aprovação da margem e o Robô da Logística do DaVinci, depois da
troca, não achariam o pedido no ERP. Aqui o caminho inteiro, com o cliente de verdade do DaVinci e
os dois motores "pelos pedidos" ligados como no dia da troca: o motor já conhece o pedido pelo
número do Bling, a cópia não mexe no saldo e a decisão conta uma vez só.
"""

# ruff: noqa: F811 - the fixtures come from test_bling_compat

import pytest
import test_reserva_pedidos as tr
from test_bling_compat import bling, client, go  # noqa: F401 - fixtures
from test_cutover import raw_order
from test_pedido_estoque import SKU, Troca, documento, movimentos, saldo

from app.erp_local import cutover, pedido_estoque
from app.erp_local import reserva_pedidos as rp
from app.erp_local.bling_compat import local_id

BID = 555


@pytest.fixture
def dv(erp, client, monkeypatch):
    tr.produto(erp, SKU, 5)
    return Troca(erp, client, monkeypatch)


def no_bling(dv, situacao):
    """O pedido antes da troca: nasceu Em aberto no Bling, o motor reservou as 2 peças pelo espelho
    do DaVinci, e o pedido foi para a situação de espera."""
    dv.reserva.pedido(BID, "6", itens=((SKU, 2),), numero="1000")
    dv.baixa.pedido(BID, "1000", (SKU, 2))
    dv.rodar()
    assert saldo(dv.erp) == (5, 2)
    dv.reserva.troca(BID, 6, situacao)
    dv.baixa.troca(BID, 6, situacao)
    dv.rodar()


def avisos(erp):
    with erp.connection() as db:
        return db.execute("SELECT count(*) FROM compat_outbox").fetchone()[0]


def copiar(dv, situacao):
    """O passo 4 do roteiro. Devolve o pedido do ERP que ficou com o número do Bling."""
    antes = avisos(dv.erp)
    feito = cutover.import_open_orders(
        dv.erp, [raw_order(BID, situation=situacao, sku=SKU)], depot="geral"
    )
    assert feito["imported"] == 1 and feito["waiting"] == 1 and feito["blocked"] == []
    assert avisos(dv.erp) == antes  # o DaVinci já tem o pedido e o saldo não mudou: nada a avisar
    with dv.erp.connection() as db:
        pedido = local_id(db, "order", BID)
    status, data = documento(dv.erp, pedido)
    assert status == "reserved" and data[pedido_estoque.MARCA] is True
    assert go(dv.client.get_order(BID))["situacao"]["id"] == situacao
    return pedido


def situacao_no_erp(dv):
    return go(dv.client.get_order(BID))["situacao"]["id"]


def test_aguardando_cancelamento_copiado_e_aprovado_volta_a_reservar_uma_vez(dv):
    erp = dv.erp
    no_bling(dv, 83955)
    assert saldo(erp) == (5, 0)  # a espera da margem solta a reserva
    pedido = copiar(dv, 83955)
    assert saldo(erp) == (5, 0)  # a cópia não mexe no saldo
    dv.situacao(BID, 83955, 9, 6)  # a aprovação da margem: Atendido → Em aberto
    assert situacao_no_erp(dv) == 6 and documento(erp, pedido)[0] == "reserved"
    assert saldo(erp) == (5, 2)
    assert all(fisico == 0 for fisico, _reservado, _motivo in movimentos(erp))
    with erp.connection() as db:
        assert rp.invariante(db) == []


def test_aguardando_cancelamento_copiado_e_cancelado_nao_mexe_no_saldo(dv):
    erp = dv.erp
    no_bling(dv, 83955)
    pedido = copiar(dv, 83955)
    dv.situacao(BID, 83955, 12)
    assert situacao_no_erp(dv) == 12 and documento(erp, pedido)[0] == "cancelled"
    assert saldo(erp) == (5, 0)
    # Uma reserva e uma soltura, as duas do motor e de antes da cópia.
    assert [reservado for _fisico, reservado, _motivo in movimentos(erp)] == [2, -2]


def test_verificar_cancelamento_copiado_segura_a_reserva_ate_virar_cancelado(dv):
    erp = dv.erp
    no_bling(dv, 83962)
    assert saldo(erp) == (5, 2)  # cancelado na loja: a peça fica presa até alguém conferir
    pedido = copiar(dv, 83962)
    assert saldo(erp) == (5, 2)
    dv.situacao(BID, 83962, 12)  # o Robô da Logística, pela regra da aba Status
    assert situacao_no_erp(dv) == 12 and documento(erp, pedido)[0] == "cancelled"
    assert saldo(erp) == (5, 0)
    assert [reservado for _fisico, reservado, _motivo in movimentos(erp)] == [2, -2]
    with erp.connection() as db:
        assert rp.invariante(db) == []


def test_com_os_motores_desligados_o_copiado_segura_as_pecas_e_segue_a_decisao(
    erp, client, monkeypatch
):
    """Fora do plano do dia da troca (os motores ficam ligados), mas a cópia não pode quebrar: o
    pedido copiado reserva aqui, como o pedido próprio nessas duas situações, e a decisão do
    DaVinci acerta o saldo."""
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    tr.produto(erp, SKU, 5)
    raws = [raw_order(71, situation=83955, sku=SKU), raw_order(72, situation=83962, sku=SKU)]
    assert cutover.import_open_orders(erp, raws, depot="geral")["waiting"] == 2
    assert saldo(erp) == (5, 4)
    for para in (9, 6):  # a margem aprovada
        assert go(client.update_order_situacao(71, para)) is True
    assert saldo(erp) == (5, 4)
    assert go(client.update_order_situacao(72, 12)) is True  # o cancelamento conferido
    assert saldo(erp) == (5, 2)
    with erp.connection() as db:
        assert documento(erp, local_id(db, "order", 71))[0] == "reserved"
