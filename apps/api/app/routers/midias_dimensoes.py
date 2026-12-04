"""MEGA › pasta "dimensões" (M-453, 04/12/2026): vídeos e fotos de medidas, só administrador.

- POST /api/midias-dimensoes/upload (multipart, campo `files`, de 1 a 60) →
  [{nome, tamanho, link}] na ordem mandada; `link_antigo` junto quando substituiu um arquivo que já
  tinha link; {nome, erro} no que falhou. Todos falharam = 502.
- GET  /api/midias-dimensoes → [{nome, tamanho, link}] da pasta, A–Z.

O link é público e do ARQUIVO (os outros links do DaVinci são de pasta).
"""

from __future__ import annotations

from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from app.db import get_session
from app.deps.auth import require_admin
from app.models import User
from app.routers.pricing_mega import _sidecar_http_error
from app.services import midias_dimensoes as svc
from app.services.mega_fotos import MegaError
from app.services.mega_midias import extensao_aceita

logger = structlog.get_logger()
router = APIRouter(prefix="/api/midias-dimensoes", tags=["midias_dimensoes"])

ARQUIVOS_POR_ENVIO = 60

Admin = Annotated[User, Depends(require_admin)]
Sessao = Annotated[AsyncSession, Depends(get_session)]


def _erro(code: str, message: str) -> HTTPException:
    return HTTPException(400, detail={"code": code, "message": message})


def _conferir(files: list[UploadFile]) -> list[tuple[str, UploadFile]]:
    """Todas as recusas, antes de subir qualquer arquivo."""
    if not 1 <= len(files) <= ARQUIVOS_POR_ENVIO:
        raise _erro("quantidade_invalida", f"Mande de 1 a {ARQUIVOS_POR_ENVIO} arquivos")
    conferidos = []
    for f in files:
        nome = svc.nome_limpo(f.filename)
        if nome is None:
            raise _erro("nome_invalido", f"Nome de arquivo inválido: {f.filename or ''}")
        if not extensao_aceita("fotos", nome):
            raise _erro("tipo_nao_aceito", f"Tipo de arquivo não aceito: {f.filename}")
        conferidos.append((nome, f))
    return conferidos


@router.post("/upload")
async def enviar(request: Request, session: Sessao, user: Admin) -> list[dict[str, Any]]:
    await session.close()  # o envio pode levar 1 h: a conexão do banco volta antes
    # Lido à mão: sem o campo `files` a resposta é o 400 daqui, não o 422 do FastAPI. Ao sair do
    # `with`, os arquivos temporários são fechados e apagados, também na falha.
    async with request.form() as form:
        arquivos = _conferir([f for f in form.getlist("files") if isinstance(f, UploadFile)])
        itens = await svc.enviar(arquivos)
    falhas = sum("erro" in i for i in itens)
    logger.info(
        "midias_dimensoes_upload",
        enviados=len(itens) - falhas,
        falhas=falhas,
        user_id=str(user.id),
    )
    if falhas == len(itens):
        raise HTTPException(
            502,
            detail={
                "code": "mega_sidecar",
                "message": "Nenhum arquivo ficou pronto no MEGA",
                "arquivos": itens,
            },
        )
    return itens


@router.get("")
async def listar(session: Sessao, user: Admin) -> list[dict[str, Any]]:
    await session.close()  # o MEGA pode demorar: a conexão do banco volta antes
    try:
        return await svc.listar()
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc
