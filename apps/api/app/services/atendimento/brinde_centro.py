"""Os centros de custo da conta e a conta do brinde do pedido não pago (M-881, 14/12/2026).

O brinde da oferta é pela faixa do valor do pedido e pelo centro de custo da conta em que ele
foi feito (`automacoes_catalogo.BRINDE_FAIXAS`). As contas são as da Tabela de Preços
(`pricing_accounts`), ligadas à integração; o centro de custo é a raiz da árvore de segmentos
(Celular, Eletro, Mala), como na Margem (`routers/margens._CENTRO_DE_CUSTO_SQL`).

À parte do motor (`automacoes.py`) e do pagamento (`brinde.py`) para os dois lerem a mesma
conta. Só leitura, e nada do comprador.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import literal, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AtendimentoAutomacaoRegistro, AtendimentoPedidoComprador, Segment
from app.models.pricing import PricingAccount
from app.services.atendimento import automacoes_catalogo as cat
from app.services.atendimento.constantes import BRINDE_SKU

# As categorias de venda da conta: a principal e as 10 posições da Tabela de Preços.
_SEGMENTOS_DA_CONTA = (
    PricingAccount.segment_id,
    *(getattr(PricingAccount, f"slot{n}_segment_id") for n in range(1, 11)),
)
# A mesma folga da Margem: uma árvore em círculo não prende a consulta.
_NIVEIS_MAX = 20


async def centros_das_contas(
    session: AsyncSession, integration_ids: Iterable[UUID]
) -> dict[UUID, frozenset[str]]:
    """Loja → os centros de custo das contas dela ("mala", "celular", "eletro"…).

    O centro é o `slug` da raiz: o nome pode ser trocado na tela, o slug não. A loja sem
    conta ligada fica fora do resultado.
    """
    ids = set(integration_ids)
    if not ids:
        return {}
    folhas = union(
        *(
            select(PricingAccount.integration_id.label("loja"), coluna.label("segmento")).where(
                PricingAccount.integration_id.in_(ids), coluna.is_not(None)
            )
            for coluna in _SEGMENTOS_DA_CONTA
        )
    ).subquery()
    sobe = (
        select(folhas.c.loja, Segment.parent_id, Segment.slug, literal(0).label("nivel"))
        .join(Segment, Segment.id == folhas.c.segmento)
        .cte("brinde_sobe", recursive=True)
    )
    pai = Segment.__table__.alias("brinde_pai")
    sobe = sobe.union_all(
        select(sobe.c.loja, pai.c.parent_id, pai.c.slug, sobe.c.nivel + 1)
        .join(pai, pai.c.id == sobe.c.parent_id)
        .where(sobe.c.nivel < _NIVEIS_MAX)
    )
    linhas = await session.execute(
        select(sobe.c.loja, sobe.c.slug).where(sobe.c.parent_id.is_(None)).distinct()
    )
    saida: dict[UUID, set[str]] = {}
    for loja, slug in linhas:
        saida.setdefault(loja, set()).add((slug or "").strip().lower())
    return {loja: frozenset(centros) for loja, centros in saida.items()}


async def conta_do_pedido(
    session: AsyncSession, integration_id: UUID, pedido: str
) -> tuple[str | None, dict[str, Any] | None]:
    """A conta de AGORA de um pedido do índice (`cat.conta_do_brinde`). Sem ele, (None, None)."""
    p = AtendimentoPedidoComprador
    linha = (
        await session.execute(
            select(p.itens_resumo, p.total).where(
                p.integration_id == integration_id, p.pedido == pedido
            )
        )
    ).first()
    if linha is None:
        return None, None
    centros = await centros_das_contas(session, {integration_id})
    return cat.conta_do_brinde(centros.get(integration_id, ()), linha.itens_resumo, linha.total)


async def promessa_ou_conta(
    session: AsyncSession, registro: AtendimentoAutomacaoRegistro
) -> tuple[str | None, dict[str, Any] | None]:
    """(o brinde, a conta) da oferta: a promessa gravada no envio; sem ela, a conta de agora."""
    promessa = registro.brinde
    if isinstance(promessa, Mapping):
        tipo = next((t for t, sku in BRINDE_SKU.items() if sku == promessa.get("codigo")), None)
        if tipo is not None:
            return tipo, dict(promessa)
    if not registro.pedido:
        return None, None
    return await conta_do_pedido(session, registro.integration_id, registro.pedido)
