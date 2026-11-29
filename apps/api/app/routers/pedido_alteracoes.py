"""Pedidos 2 › resumo do pedido › ALTERAÇÕES e "Alterar" o produto (M-180).

Arquivo da frente ALT (o esqueleto e o registro em app/main.py vieram da BASE). Contrato:
~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md §ALT — GET /{numero}/alteracoes (quem
vê o Pedidos 2) e POST /{numero}/trocar-produto (quem vê o Pedidos 2 E pode a troca do
Atendimento, `services/atendimento/troca.pode_escrever`). Tabela: models/pedido_situacao.
PedidoAlteracao (migration 0532).
"""

from fastapi import APIRouter

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])
