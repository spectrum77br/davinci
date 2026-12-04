"""Quais pedidos contam no faturamento — a régua da aba Faturamento, num lugar só.

Saiu de routers/faturamento.py na M-423 (04/12/2026) para as vendas da Conferência (ML, Amazon e
TikTok: services/conferencia_shopee/vendas.py) usarem os MESMOS pedidos. O `total` se repete em
cada linha de item do pedido: quem soma conta uma vez só por pedido (max(total) por bling_id +
loja)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.models import BlingOrder

# Bling situação IDs que contam pro faturamento da empresa:
#   '6'     → Em aberto
#   '15'    → Em andamento
#   '83953' → Entregue
# Demais status (etiqueta gerada, em rota, devolução, cancelado…) são ignorados.
SITUACOES_FATURAVEIS = ("6", "15", "83953")


def filtros_faturaveis(start: datetime, end: datetime) -> tuple[Any, ...]:
    """As condições sobre `bling_orders` dos pedidos que contam em [start, end)."""
    return (
        BlingOrder.situacao.in_(SITUACOES_FATURAVEIS),
        BlingOrder.data >= start,
        BlingOrder.data < end,
    )
