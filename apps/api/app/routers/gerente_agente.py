"""A porta de leitura dos gerentes do OpenBot: as rotas do AGENTE (`/api/gerente-agente`).

Eduardo, 14/12/2026: porta de leitura dos gerentes do OpenBot. Cada gerente lê, com a senha dele, o
que é das áreas dele: quem ele é, as ocorrências e os robôs da Ouvidoria, os trabalhos que
falharam, os alertas do sino e as Tarefas e o Resumo do Gerente.

SÓ LEITURA: aqui só entra GET, e nenhuma rota muda o banco (o único registro é o carimbo do último
uso da senha). A senha vai no cabeçalho `X-Gerente-Token` e é de uma tabela própria
(`gerente_agentes`): nenhuma outra senha do DaVinci entra aqui (nem a do cérebro, nem a do
faturador). Só a do gerente com a API toda (`api_toda`, o Gerentão) entra também nas rotas de
pessoa, com aviso antes de gravar (services/gerente_api.py). O cadastro está em
routers/gerentes_openbot.py.

De quem é cada coisa, a máscara dos textos e as consultas: services/gerente_porta.py.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import GerenteAgente
from app.services import gerente_api, gerente_porta, gerente_regras

router = APIRouter(prefix="/api/gerente-agente", tags=["gerente-agente"])

Sessao = Annotated[AsyncSession, Depends(get_session)]


async def _agente(
    session: Sessao,
    x_gerente_token: Annotated[str | None, Header(alias="X-Gerente-Token")] = None,
) -> GerenteAgente:
    """O gerente dono da senha (401 se não vale, 429 se chama demais)."""
    return await gerente_api.agente_da_senha(session, x_gerente_token)


Agente = Annotated[GerenteAgente, Depends(_agente)]


async def _areas(
    agente: Agente,
    area: Annotated[str | None, Query(description="Só uma das suas áreas")] = None,
) -> list[str]:
    """As áreas do pedido: a do parâmetro, se for do gerente, ou todas as dele."""
    suas = gerente_porta.areas_em_ordem(agente.areas)
    if area is None:
        return suas
    if area not in suas:
        raise HTTPException(403, detail={"code": "area_nao_permitida"})
    return [area]


Areas = Annotated[list[str], Depends(_areas)]


@router.get("/eu")
async def eu(agente: Agente, session: Sessao) -> dict[str, Any]:
    """Quem é o gerente: as áreas, os robôs que respondem a elas e a hora do servidor."""
    areas = gerente_porta.areas_em_ordem(agente.areas)
    robos = await gerente_porta.robos_das_areas(session, areas)
    return {
        "nome": agente.nome,
        "api_toda": agente.api_toda,
        "areas": gerente_porta.areas_out(areas),
        "robos": [
            {"chave": r.chave, "nome": r.nome, "area": gerente_porta.area_do_robo(r.chave)}
            for r in robos
        ],
        "agora": gerente_porta.agora_iso(),
    }


@router.get("/regras")
async def regras(_agente: Agente) -> dict[str, Any]:
    """As regras do Eduardo, o que é só dele e os cuidados de cada rota que grava."""
    return gerente_regras.manual()


@router.get("/ocorrencias")
async def ocorrencias(
    areas: Areas,
    session: Sessao,
    situacao: Annotated[Literal["abertas", "fechadas", "todas"], Query(alias="status")] = "abertas",
    robo: str | None = None,
    precisa_pessoa: bool | None = None,
    dias: Annotated[int, Query(ge=1, le=60, description="Só para as fechadas")] = 7,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    achado = await gerente_porta.listar_ocorrencias(
        session,
        areas,
        status=situacao,
        robo=robo,
        precisa_pessoa=precisa_pessoa,
        dias=dias,
        limit=limit,
    )
    if achado is None:
        raise HTTPException(404, detail={"code": "robo_nao_encontrado"})
    return achado


@router.get("/robos")
async def robos(areas: Areas, session: Sessao) -> dict[str, Any]:
    return await gerente_porta.listar_robos(session, areas)


@router.get("/robos/{chave}")
async def robo(chave: str, areas: Areas, session: Sessao) -> dict[str, Any]:
    """O robô e as últimas 20 rodadas. O de outra área é 404, como o que não existe."""
    achado = await gerente_porta.detalhe_do_robo(session, areas, chave)
    if achado is None:
        raise HTTPException(404, detail={"code": "robo_nao_encontrado"})
    return achado


@router.get("/jobs-falhos")
async def jobs_falhos(
    areas: Areas,
    session: Sessao,
    horas: Annotated[int, Query(ge=1, le=168)] = 24,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    return await gerente_porta.jobs_falhos(session, areas, horas=horas, limit=limit)


@router.get("/alertas")
async def alertas(
    areas: Areas,
    session: Sessao,
    dias: Annotated[int, Query(ge=1, le=60)] = 7,
    so_nao_lidos: bool = True,
    limit: Annotated[int, Query(ge=1, le=300)] = 100,
) -> dict[str, Any]:
    return await gerente_porta.listar_alertas(
        session, areas, dias=dias, so_nao_lidos=so_nao_lidos, limit=limit
    )


@router.get("/tarefas")
async def tarefas(areas: Areas, session: Sessao, inativas: bool = False) -> dict[str, Any]:
    return await gerente_porta.listar_tarefas(session, areas, inativas=inativas)


@router.get("/resumo")
async def resumo(
    areas: Areas,
    session: Sessao,
    dias: Annotated[int, Query(ge=1, le=30)] = 3,
    so_erro: bool = False,
    limit: Annotated[int, Query(ge=1, le=1000)] = 300,
) -> dict[str, Any]:
    return await gerente_porta.listar_resumo(
        session, areas, dias=dias, so_erro=so_erro, limit=limit
    )
