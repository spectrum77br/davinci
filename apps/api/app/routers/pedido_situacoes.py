"""Pedidos 2 › Situações do pedido (M-173 item 7): o histórico de situação pelo número do pedido.

Arquivo da frente SIT (o esqueleto e o registro em app/main.py vieram da BASE). Contrato:
~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md §SIT-2 — GET /{numero}/situacoes, para
quem vê o Pedidos 2 (`deps/erp.require_erp_pedidos`). Tabela: models/pedido_situacao.
PedidoSituacaoHistorico (migration 0532).
"""

from fastapi import APIRouter

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])
