"""O endereço PÚBLICO das imagens do Atendimento (M-855 item 13, Prévia 152) — SEM login.

Só a imagem (o logo da marca, o símbolo de uma rede do cadastro, o símbolo de um número do Zap):
nenhum outro dado sai daqui e nada lista ids. "Não existe" e "sem imagem" dão o MESMO 404, sem
dizer qual. Serve para a assinatura do e-mail (que abre fora do DaVinci) e para as telas.

  GET /api/publico/marca/{marca_id}/logo
  GET /api/publico/rede/{rede_id}/simbolo
  GET /api/publico/zap/{linha_id}/simbolo

Mesmas proteções do símbolo da Plataforma (M-783): o tipo é o que o servidor conferiu na gravação,
nosniff + Content-Security-Policy sandbox (um SVG aberto direto não roda nada).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Marca
from app.models.atendimento_zap_linha import AtendimentoZapLinha
from app.models.rede_social_cadastro import RedeSocialCadastro
from app.services.simbolo_upload import resposta_imagem

router = APIRouter(prefix="/api/publico", tags=["publico"])

_SEM_IMAGEM = HTTPException(404, detail={"code": "sem_imagem"})


def _imagem(linha) -> Response:
    if linha is None or not linha[0] or not linha[1]:
        raise _SEM_IMAGEM
    return resposta_imagem(linha[0], linha[1], publica=True)


@router.get("/marca/{marca_id}/logo")
async def logo_da_marca(
    marca_id: UUID, session: Annotated[AsyncSession, Depends(get_session)]
) -> Response:
    return _imagem(
        (
            await session.execute(select(Marca.logo, Marca.logo_mime).where(Marca.id == marca_id))
        ).one_or_none()
    )


@router.get("/rede/{rede_id}/simbolo")
async def simbolo_da_rede(
    rede_id: UUID, session: Annotated[AsyncSession, Depends(get_session)]
) -> Response:
    return _imagem(
        (
            await session.execute(
                select(RedeSocialCadastro.simbolo, RedeSocialCadastro.simbolo_mime).where(
                    RedeSocialCadastro.id == rede_id
                )
            )
        ).one_or_none()
    )


@router.get("/zap/{linha_id}/simbolo")
async def simbolo_do_zap(
    linha_id: UUID, session: Annotated[AsyncSession, Depends(get_session)]
) -> Response:
    return _imagem(
        (
            await session.execute(
                select(AtendimentoZapLinha.simbolo, AtendimentoZapLinha.simbolo_mime).where(
                    AtendimentoZapLinha.id == linha_id
                )
            )
        ).one_or_none()
    )
