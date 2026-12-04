"""O que as coletas dizem de cada conta: quando foi lida, o que cobriu e por que falhou.

Uma função só para o Resumo (M-426) e para a Observação da lista de contas (M-432). Só lê o banco.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConferenciaShopeeColeta, ConferenciaShopeeExecucao
from app.services.conferencia_shopee import calculo, fila
from app.services.conferencia_shopee.periodos import domingo_da_semana, no_fuso


@dataclass(frozen=True)
class Situacao:
    """As coletas de uma conta, em duas trilhas: a rodada e a leitura diária do robô do Mac
    (leituras.py; a carga do passado não conta). Lida = `ok` ou `parcial` na rodada; na diária, só
    `ok`: ali `parcial` é dia ou número que faltou."""

    # A última vez que foi lida. Se uma trilha falhou depois, vale a data dela.
    lida_em: datetime | None = None
    # Lida na última rodada pronta da plataforma, ou hoje, e a leitura diária não falhou.
    em_dia: bool = False
    # A última leitura disse que a conta não tem Ads na plataforma.
    sem_ads: bool = False
    # O erro da última falha, só se ela veio depois da última leitura.
    motivo: str | None = None

    # Só das rodadas: quando a conta foi lida, se foi na última (ou hoje) e as semanas (início, fim)
    # que as leituras cobrem, só as de domingo a sábado (desde 30/10/2026).
    rodada_em: datetime | None = None
    na_rodada: bool = False
    semanas: frozenset[tuple[date, date]] = frozenset()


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
    # Conta → as coletas da rodada e as leituras diárias, a mais nova primeiro.
    coletas: dict[UUID, tuple[list, list]] = {}
    for linha in (
        await session.execute(
            select(c.id, c.conta_id, c.execucao_id, c.status, c.erro, c.concluido_em, e.semanas)
            .outerjoin(e, e.id == c.execucao_id)
            .where(
                c.conta_id.in_(contas),
                c.status.not_in(fila.NA_FILA),
                c.concluido_em.is_not(None),
                or_(and_(e.status != "cancelado", ~fila.SO_DIAS), c.leitura == "diaria"),
            )
            .order_by(c.concluido_em.desc())
        )
    ).all():
        coletas.setdefault(linha.conta_id, ([], []))[linha.execucao_id is None].append(linha)
    com_dados = {
        conta: [[x for x in trilha if x.status in calculo.STATUS_COM_DADOS] for trilha in trilhas]
        for conta, trilhas in coletas.items()
    }
    sem_ads = set(
        (
            await session.execute(
                select(c.conta_id).where(
                    c.id.in_([t[0].id for trilhas in com_dados.values() for t in trilhas if t]),
                    c.dados["sem_ads"].astext == "true",
                )
            )
        ).scalars()
    )
    saida = {}
    for conta, (rodadas, diarias) in coletas.items():
        lidas, _ = com_dados[conta]
        completas = [x for x in diarias if x.status == "ok"]
        lida, completa = next(iter(lidas), None), next(iter(completas), None)
        diaria_falhou = next(iter(diarias), None) != completa
        if next(iter(rodadas), None) != lida:
            falha, boa = rodadas[0], lida or completa
        elif diaria_falhou:
            falha, boa = diarias[0], completa or lida
        else:
            falha = None
            boa = max((x for x in (lida, completa) if x), key=lambda x: x.concluido_em)
        na_rodada = any(
            x.execucao_id == ultima_rodada or no_fuso(x.concluido_em).date() == hoje for x in lidas
        )
        saida[conta] = Situacao(
            lida_em=boa.concluido_em if boa else None,
            em_dia=na_rodada and not diaria_falhou,
            sem_ads=conta in sem_ads,
            motivo=falha.erro if falha else None,
            rodada_em=lida.concluido_em if lida else None,
            na_rodada=na_rodada,
            semanas=frozenset(
                (inicio, date.fromisoformat(s["fim"]))
                for x in lidas
                for s in x.semanas
                if (inicio := date.fromisoformat(s["inicio"])) == domingo_da_semana(inicio)
            ),
        )
    return saida
