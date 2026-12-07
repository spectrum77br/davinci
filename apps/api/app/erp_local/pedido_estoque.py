"""Um dono só para o estoque do pedido (07/12/2026, Marco: "Sim, fechar" a contagem em dobro do dia
da troca; era o risco aberto da T48).

Com a loja trocada (autoridade `own`) o pedido nasce aqui e o DaVinci o copia para o espelho dele
(aviso `pedido.alteracao`). Sem esta regra dois lugares mexeriam no estoque do mesmo pedido:

  * o pedido próprio do ERP: reserva ao nascer (order.import, order.save, order.confirm), solta ao
    cancelar ou voltar à digitação, sai quando a situação muda pela API compatível (order.stock /
    order.ship), volta no estorno (order.reverse_stock) e acompanha a troca de itens (order.items)
    e a escolha do lote (order.stock_priority);
  * os motores "pelos pedidos" (reserva_pedidos, M-540, e baixa_pedidos), que seguem o espelho e o
    histórico de situações do DaVinci pelo quadro de Cadastros › Pedidos transições.

O dono é o motor. É ele que roda em produção desde 07/12/2026 e bate com o Bling pedido a pedido
(conferência T58), e a regra dele é o quadro que o dono mantém, não a regra fixa da API compatível.
Com qualquer um dos dois motores fora de "desligada" (a reserva pausada conta: ela retoma de onde
parou), o pedido próprio segue mudando de situação (reservado, despachado, cancelado), lança conta
e avisa o DaVinci como antes, mas NÃO mexe no saldo: quem reserva e quem baixa é o motor, uma vez
só, quando o pedido e a troca chegam ao espelho e ao histórico do DaVinci.

Por isso o motor da reserva não pausa mais sozinho quando uma loja é trocada para o ERP (era a D10
da M-540, do tempo em que a venda da loja reservava por order.import): com a regra daqui a pausa
deixava a reserva sem dono, nem o motor nem o pedido (achado em 07/12/2026 pelo teste
test_cancelamento_da_loja, que troca a loja de verdade; os testes de antes criavam o pedido sem
trocar loja nenhuma). Pausar o motor À MÃO com loja trocada tem o mesmo efeito enquanto durar a
pausa: os pedidos nascem marcados e o motor os reserva ao retomar.

O pedido que deixou de mexer uma vez fica marcado (`estoque_pelos_pedidos` no documento) e não
volta a mexer nem com os motores desligados depois: a reserva que ele soltaria nunca foi dele.

Ficam de fora, mexendo no saldo como sempre:
  * a venda da frente de caixa (`pos`): sai na hora, sem passar pelo quadro;
  * a devolução (order.return e returns.py): a entrada da peça devolvida não é do motor.

Com os dois motores desligados (demonstração local, testes, homologação sem o DaVinci) nada muda: o
pedido próprio reserva e baixa sozinho, como no Bling.

Consequência para o dia da troca: o pedido só segura estoque depois que o DaVinci o tem no espelho.
Os avisos do ERP (ERP_COMPAT_WEBHOOK_URL) têm de estar ligados antes do `set_authority` da loja.
"""

import sqlite3

MARCA = "estoque_pelos_pedidos"


def motores_mandam(db) -> bool:
    """Algum dos dois motores "pelos pedidos" fora de desligada."""
    from app.erp_local import baixa_pedidos, reserva_pedidos

    if reserva_pedidos.meta(db)["estado"] != "desligada":
        return True
    try:
        return baixa_pedidos.meta(db)["estado"] != "desligada"
    except (sqlite3.OperationalError, TypeError):  # base antiga, só leitura: a chave não existe
        return False


def do_motor(db, pedido) -> bool:
    """True = o estoque deste pedido é do motor: o ERP não mexe no saldo por ele."""
    if pedido.get("pos"):
        return False
    return bool(pedido.get(MARCA)) or motores_mandam(db)


def mover(erp, db, pedido, key, sku, depot, physical, reserved, reason, unit_cost=None) -> bool:
    """O movimento de estoque de um pedido próprio. Com o estoque do pedido no motor não lança nada
    e marca o pedido (quem chama grava o documento em seguida); senão é o `erp.move` de sempre.
    Devolve se lançou."""
    if do_motor(db, pedido):
        pedido[MARCA] = True
        return False
    erp.move(db, key, sku, depot, physical, reserved, reason, unit_cost)
    return True
