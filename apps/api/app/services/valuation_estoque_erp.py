"""O valor do Estoque do DaVinci (o ERP) por número, num dia (M-1062, Prévia 156, 17/12/2026).

O Estoque do Giro da Valuation era a foto do Bling (valuation_estoque_bling_diario), parada desde
03/12/2026 (erp_local/estoque_proprio: o Estoque deixou de copiar o Bling). O dono quer o "% vendido
do estoque" e os "Meses para vender o estoque" com o estoque de verdade: o do ERP, lido aqui pela
rota só de leitura GET /api/erp-local/inventory/values?ate=AAAA-MM-DD (erp_local/estoque_valores),
pela rede interna, como as outras leituras do ERP (services/pedidos_consulta._ler).

Usam: o Dashboard (services/valuation_dashboard) e a tabela por categoria do Resumo
(routers/financeiro._agg_to_secoes, M-1065).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

import structlog

from app.services import pedidos_consulta

logger = structlog.get_logger()

ROTA = "/api/erp-local/inventory/values"
# O Estoque deixou de copiar o Bling em 03/12/2026: antes disso o ERP não tem o estoque daquele dia.
DESDE = date(2026, 12, 3)


async def valores_do_estoque(ate: date) -> dict[str, Decimal | None] | None:
    """{número (minúsculo): valor ou None (custo desconhecido)} do Estoque no fim de `ate` (de hoje
    em diante: o de agora). None = o ERP não respondeu (quem chama mostra "—", nunca zero)."""
    try:
        dados = await pedidos_consulta._ler(ROTA, {"ate": ate.isoformat()})
    except pedidos_consulta.ErpForaError:
        logger.warning("valuation_estoque_erp.fora", ate=ate.isoformat())
        return None
    brutos = (dados or {}).get("valores")
    if not isinstance(brutos, dict):
        logger.warning("valuation_estoque_erp.resposta", ate=ate.isoformat())
        return None
    saida: dict[str, Decimal | None] = {}
    for numero, valor in brutos.items():
        try:
            saida[str(numero).strip().lower()] = None if valor is None else Decimal(str(valor))
        except (InvalidOperation, TypeError, ValueError):
            saida[str(numero).strip().lower()] = None
    return saida


def soma(valores: dict[str, Decimal | None], numeros=None) -> Decimal:
    """A soma dos valores (todos, ou só dos `numeros`); o desconhecido soma como 0."""
    if numeros is None:
        return sum((v for v in valores.values() if v is not None), Decimal(0))
    return sum((valores[n] for n in numeros if valores.get(n) is not None), Decimal(0))
