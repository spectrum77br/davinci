"""Que centro de custo a Conferência aceita (M-433, 04/12/2026).

Sem lista fixa: vale todo centro ativo com a caixinha "Tabela de Preços" em
Cadastros › Centro de custo. Centro novo entra sem migration. O id é o da RAIZ
em Segmentos (`centros_custo.segment_id`), não o da linha do centro.

O relatório de hoje só entende os grupos "mala" e "celular": por isso a rota da
conta (PUT /contas/{id}) continua só com os dois. `conferir_grupo` é para quem
gravar conta de centro novo.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CentroCusto, Segment
from app.models.conferencia_shopee import CONFERENCIA_GRUPOS


async def raizes_aceitas(session: AsyncSession) -> dict[str, str]:
    """{id da raiz: slug} dos centros de custo aceitos."""
    linhas = (
        await session.execute(
            select(Segment.id, Segment.slug)
            .join(CentroCusto, CentroCusto.segment_id == Segment.id)
            .where(
                Segment.parent_id.is_(None),
                Segment.active.is_(True),
                # Celular, Eletro e Mala: sempre marcados (centros_custo.marcado).
                or_(CentroCusto.fixo, CentroCusto.tabela_precos),
            )
        )
    ).all()
    return {str(raiz_id): slug for raiz_id, slug in linhas}


async def conferir_grupo(session: AsyncSession, valor: str) -> str | None:
    """O grupo como é gravado na conta, ou None se não vale: "mala", "celular"
    ou o id de um centro de custo aceito. O id de Mala ou de Celular vira o nome
    de sempre, que é o que o relatório lê."""
    if valor in CONFERENCIA_GRUPOS:
        return valor
    try:
        raiz_id = str(UUID(valor))
    except ValueError:
        return None
    slug = (await raizes_aceitas(session)).get(raiz_id)
    if slug is None:
        return None
    return slug if slug in CONFERENCIA_GRUPOS else raiz_id
