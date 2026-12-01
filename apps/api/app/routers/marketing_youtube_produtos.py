"""A porta do robô que marca produto nos Shorts do YouTube (01/12/2026).

Mesmo padrão do executor do TikTok: o robô do Mac PUXA (nunca recebe
conexão) com o `X-Agent-Token` = `MARKETING_AGENT_TOKEN`. A regra de qual
anúncio vai em cada vídeo mora em `services/marketing/youtube_produtos.py`.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.routers.marketing import _require_agent_token
from app.services.marketing import youtube_produtos as svc

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/marketing/youtube-produtos",
    tags=["marketing_youtube_produtos"],
    dependencies=[Depends(_require_agent_token)],
)


class LeaseIn(BaseModel):
    limite: int = Field(default=5, ge=1, le=20)


class ResultadoIn(BaseModel):
    # marcado: o robô marcou; ja_tinha: o vídeo já tinha o(s) produto(s);
    # falhou: o Studio não deixou (volta à fila até MAX_TENTATIVAS).
    status: Literal["marcado", "ja_tinha", "falhou"]
    itens: list[str] = Field(default_factory=list, max_length=60)
    erro: str | None = Field(default=None, max_length=2000)


def _contas() -> list[str]:
    return [c for c in (get_settings().youtube_produtos_contas or "").split(",") if c.strip()]


@router.post("/lease")
async def lease(
    body: LeaseIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    itens = await svc.lease(
        session,
        contas=_contas(),
        loja_preferida=get_settings().youtube_produtos_loja_preferida,
        limite=body.limite,
    )
    if itens:
        logger.info("youtube_produtos_lease", quantidade=len(itens))
    return {"itens": itens}


@router.post("/{postagem_id}/resultado")
async def resultado(
    postagem_id: UUID,
    body: ResultadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    p = await svc.resultado(
        session, postagem_id, status=body.status, itens=body.itens, erro=body.erro
    )
    if p is None:
        raise HTTPException(404, detail={"code": "postagem_nao_encontrada"})
    logger.info(
        "youtube_produtos_resultado",
        postagem_id=str(postagem_id),
        status=body.status,
        itens=len(body.itens),
    )
    return {"ok": True, "estado": (p.opcoes or {}).get(svc.CHAVE)}
