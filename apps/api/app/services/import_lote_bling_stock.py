"""O lançamento de estoque do lote fechado para FORA do DaVinci — desligado na M-739 (10/12/2026).

Até aqui, fechar um lote de Celular ou Mala enfileirava `push_lote_stock_to_bling_job`, que lançava
cada item fora do DaVinci. Desde a M-739 o lote fechado lança a Entrada só no Estoque do DaVinci,
dividida entre os armazéns escolhidos (services/importacao_fechar.py), e nada sai do DaVinci.

O nome do job fica registrado no worker só para um job que ainda estivesse na fila na hora da
publicação terminar sem fazer nada.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import structlog

logger = structlog.get_logger()


async def push_lote_stock_to_bling(lote_id: UUID | str) -> dict[str, Any]:
    """Não lança mais nada (M-739): devolve `{ok, desligado}`."""
    logger.info("import_lote_stock_desligado", lote_id=str(lote_id))
    return {"ok": True, "desligado": True}


async def push_lote_stock_to_bling_job(ctx: dict, lote_id: str) -> dict[str, Any]:
    """ARQ wrapper. Recebe lote_id como string (JSON-safe)."""
    return await push_lote_stock_to_bling(lote_id)
