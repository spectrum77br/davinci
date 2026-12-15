"""As métricas por EQUIPE e a análise do dia (13/11/2026).

A aba Métricas do atendimento (`services/atendimento/metricas_equipe.py`): as % por equipe
(a divisão da planilha), as lojas todas no select, e a análise que o agente escreve uma vez
por dia. Só admin (o dono vê as equipes).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import User
from app.routers.atendimento import _nomes_das_lojas, _so_admin, _turnos_das_lojas
from app.services.atendimento import metricas_equipe
from app.services.atendimento.escopo import escopo_do_atendimento

# A mesma trava da caixa das outras rotas do atendimento e, por rota, só admin.
router = APIRouter(
    prefix="/api/atendimento/metricas", tags=["atendimento"], dependencies=[Depends(_so_admin)]
)


# As "Datas específicas" (M-729, 10/12/2026): os dias de São Paulo, De e Até inteiros, no máximo
# o mesmo tanto do `dias` (90).
FUSO = ZoneInfo("America/Sao_Paulo")
MAX_DIAS = 90


def periodo_das_datas(de: date, ate: date, agora: datetime) -> tuple[datetime, datetime, int]:
    """De 00:00 do `de` até 00:00 do dia seguinte ao `ate` (São Paulo), sem passar de `agora`;
    e quantos dias são. 422 se Até vem antes de De ou passa de 90 dias. PURA."""
    if ate < de:
        raise HTTPException(
            422, detail={"code": "periodo_invertido", "detail": "A data Até vem antes da De."}
        )
    dias = (ate - de).days + 1
    if dias > MAX_DIAS:
        raise HTTPException(
            422,
            detail={
                "code": "periodo_longo",
                "detail": f"Escolha no máximo {MAX_DIAS} dias entre De e Até.",
            },
        )
    desde = datetime.combine(de, time(0), tzinfo=FUSO).astimezone(UTC)
    fim = datetime.combine(ate + timedelta(days=1), time(0), tzinfo=FUSO).astimezone(UTC)
    return desde, min(fim, agora), dias


@router.get("/equipes")
async def por_equipe(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
    dias: Annotated[int, Query(ge=1, le=MAX_DIAS)] = 7,
    de: Annotated[date | None, Query()] = None,
    ate: Annotated[date | None, Query()] = None,
) -> dict:
    """As equipes com o que saiu sozinho, o tempo médio de resposta, o no prazo e a aprovação
    da IA; "sem equipe"; as lojas (16/11/2026: a conta de turnos do GET /metricas, do admin).

    M-729 (10/12/2026): com `de` e `ate` (AAAA-MM-DD, os dois juntos), o período é o das datas
    (`periodo_das_datas`) no lugar dos `dias` — a tabela por conta da aba Métricas.

    15/12/2026 (o Marco: "não contar Carrefour e o que não responde automático pelo agente"):
    só as contas em que o agente responde sozinho (um canal em `auto` com o agente ligado), nas
    linhas e nas somas; `contas_fora` = quantas contas com números no período ficaram de fora."""
    agora = datetime.now(UTC)
    if (de is None) != (ate is None):
        raise HTTPException(
            422, detail={"code": "periodo_incompleto", "detail": "Escolha as datas De e Até."}
        )
    if de is not None and ate is not None:
        desde, fim, dias = periodo_das_datas(de, ate, agora)
    else:
        desde, fim = agora - timedelta(days=dias), agora
    scope = await escopo_do_atendimento(session, user)
    # A vencida continua pelo relógio de agora; o fim do período corta as esperas novas.
    turnos = await _turnos_das_lojas(session, scope, desde, agora, ate=fim if fim < agora else None)
    nomes = await _nomes_das_lojas(session, {integ for integ, _, _ in turnos})
    saida = await metricas_equipe.resumo(
        session,
        dias=dias,
        agora=fim,
        desde=desde,
        turnos=turnos,
        nomes_das_lojas=nomes,
        so_agente_auto=True,
    )
    if de is not None and ate is not None:
        saida["de"], saida["ate"] = de.isoformat(), ate.isoformat()
    return saida


@router.get("/analise")
async def analise(_user: Annotated[User, Depends(require_admin)]) -> dict:
    """A análise mais recente do agente (`{"analise": null}` antes da primeira)."""
    return {"analise": await metricas_equipe.ultima_analise()}
