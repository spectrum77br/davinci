"""O que as coletas dizem de cada conta: quando foi lida, o que cobriu e por que falhou.

Uma função só para o Resumo (M-426) e para a Observação da lista de contas (M-432). Só lê o banco.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConferenciaShopeeColeta, ConferenciaShopeeExecucao
from app.services.conferencia_shopee import calculo, fila
from app.services.conferencia_shopee.periodos import domingo_da_semana, no_fuso


@dataclass(frozen=True)
class Situacao:
    """As coletas de uma conta. Lida = coleta `ok` ou `parcial`."""

    lida_em: datetime | None = None
    # Lida na última rodada pronta da plataforma, ou hoje.
    em_dia: bool = False
    # As semanas (início, fim) que as leituras cobrem, só as de domingo a sábado (desde 30/10/2026).
    semanas: frozenset[tuple[date, date]] = frozenset()
    # A última leitura disse que a conta não tem Ads na plataforma.
    sem_ads: bool = False
    # O erro da última falha, só se ela veio depois da última leitura.
    motivo: str | None = None


async def situacao_das_contas(
    session: AsyncSession, plataforma: str, contas: Collection[UUID], hoje: date
) -> dict[UUID, Situacao]:
    """{id da conta: situação}; conta sem coleta encerrada não vem."""
    c, e = ConferenciaShopeeColeta, ConferenciaShopeeExecucao
    ultima_rodada = (
        await session.execute(
            select(e.id)
            .where(e.plataforma == plataforma, e.status == "pronto", ~fila.SO_DIAS)
            .order_by(e.criado_em.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    coletas: dict[UUID, list] = {}
    for linha in (
        await session.execute(
            select(c.id, c.conta_id, c.execucao_id, c.status, c.erro, c.concluido_em, e.semanas)
            .join(e, e.id == c.execucao_id)
            .where(
                c.conta_id.in_(contas),
                c.status.not_in(fila.NA_FILA),
                c.concluido_em.is_not(None),
                e.status != "cancelado",
                ~fila.SO_DIAS,
            )
            .order_by(c.concluido_em.desc())
        )
    ).all():
        coletas.setdefault(linha.conta_id, []).append(linha)
    boas = {
        conta: [x for x in linhas if x.status in calculo.STATUS_COM_DADOS]
        for conta, linhas in coletas.items()
    }
    sem_ads = set(
        (
            await session.execute(
                select(c.conta_id).where(
                    c.id.in_([lidas[0].id for lidas in boas.values() if lidas]),
                    c.dados["sem_ads"].astext == "true",
                )
            )
        ).scalars()
    )
    saida = {}
    for conta, linhas in coletas.items():
        lidas = boas[conta]
        saida[conta] = Situacao(
            lida_em=lidas[0].concluido_em if lidas else None,
            em_dia=any(
                x.execucao_id == ultima_rodada or no_fuso(x.concluido_em).date() == hoje
                for x in lidas
            ),
            semanas=frozenset(
                (inicio, date.fromisoformat(s["fim"]))
                for x in lidas
                for s in x.semanas
                if (inicio := date.fromisoformat(s["inicio"])) == domingo_da_semana(inicio)
            ),
            sem_ads=conta in sem_ads,
            motivo=None if linhas[0].status in calculo.STATUS_COM_DADOS else linhas[0].erro,
        )
    return saida
