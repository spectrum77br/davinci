"""O nome do arquivo da etiqueta do pedido (M-1072, 17/12/2026).

A etiqueta guardada em `nf_etiqueta_arquivo` leva o nº do pedido NA PLATAFORMA
(`bling_orders.numeroloja`): `etiqueta_2612162AWPSD54.pdf`. Sem ele (balcão,
pedido fora do espelho), o nº que o pedido já tem: `etiqueta_314711.pdf`. A
chave da linha continua `pedido_bling`; as etiquetas já guardadas mantêm o
nome até serem regravadas.

O nome vai no `Content-Disposition` de quem serve o PDF (Controle de Estoque,
Melhor Envio): o que não cabe num nome de arquivo (barras, aspas, espaço,
acento…) vira "-".

A leitura do nº da plataforma nunca derruba quem grava a etiqueta: falhou, vale
o nome com o nº de hoje.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder

logger = structlog.get_logger()

# Fica só o que vale em qualquer nome de arquivo e num cabeçalho HTTP.
_FORA = re.compile(r"[^0-9A-Za-z._-]+")


def _limpo(valor: str | None) -> str:
    return _FORA.sub("-", (valor or "").strip()).strip("-.")


def nome_do_arquivo(numero: str, numeroloja: str | None = None) -> str:
    """`etiqueta_<nº da plataforma>.pdf`; sem ele, `etiqueta_<nº de hoje>.pdf`."""
    parte = _limpo(numeroloja) or _limpo(numero) or "pedido"
    return f"etiqueta_{parte}.pdf"


async def numeros_da_plataforma(session: AsyncSession, numeros: Iterable[str]) -> dict[str, str]:
    """Nº de hoje → nº do pedido na plataforma, numa consulta só (uma linha por item no
    espelho: o maior não vazio). Falha na leitura: {} (vale o nº de hoje)."""
    nums = sorted({str(n) for n in numeros if n})
    if not nums:
        return {}
    try:
        async with session.begin_nested():
            na_loja = func.max(func.nullif(func.trim(BlingOrder.numeroloja), ""))
            linhas = await session.execute(
                select(BlingOrder.numero, na_loja)
                .where(BlingOrder.numero.in_(nums))
                .group_by(BlingOrder.numero)
            )
            return {str(n): loja for n, loja in linhas if loja}
    except Exception as e:  # noqa: BLE001 — o nome nunca derruba a gravação da etiqueta
        logger.warning("nf_etiqueta_nome_sem_numeroloja", erro=type(e).__name__)
        return {}


async def nome_da_etiqueta(session: AsyncSession, numero: str) -> str:
    """O nome do arquivo da etiqueta de um pedido (lê o nº da plataforma no espelho)."""
    lojas = await numeros_da_plataforma(session, [numero])
    return nome_do_arquivo(numero, lojas.get(str(numero)))
