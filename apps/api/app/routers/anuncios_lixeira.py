"""Lixeira dos anúncios (M-813) — Estoque › Anúncios do ERP.

    POST /api/anuncios-lixeira/excluir-varios    exclui as linhas marcadas SÓ do DaVinci (a loja
                                                 não muda); o contrato da M-550 (`LoteIn`,
                                                 `so_conferir` dá "vinculado"/"sem vínculo" ou a
                                                 recusa de cada uma)
    GET  /api/anuncios-lixeira                   os anúncios na lixeira
    POST /api/anuncios-lixeira/restaurar-varios  devolve os marcados da lixeira como estavam

POST (não DELETE): o `davinciPost` do ERP só faz POST. Quem pode: quem pode excluir produto no
Estoque › Produtos (`erp_acesso.liberado`, a porta do ERP — hoje, administrador da lista). Regras
em services/anuncios_lixeira.py.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user
from app.models import User
from app.services import anuncios_lixeira as svc
from app.services import erp_acesso
from app.services.excluir_varios import LoteIn, responder_lote

router = APIRouter(prefix="/api/anuncios-lixeira", tags=["products"])

SEM_PERMISSAO = "Só quem pode excluir produto no Estoque › Produtos (administrador)."


def _so_quem_pode(user: User) -> None:
    if not erp_acesso.liberado(user):
        raise HTTPException(403, detail={"code": "sem_permissao", "message": SEM_PERMISSAO})


@router.post("/excluir-varios")
async def excluir_varios(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> dict:
    _so_quem_pode(user)

    async def conferir_um(chave_id: str) -> str:
        return await svc.conferir(session, chave_id)

    async def fazer_um(chave_id: str) -> str | None:
        # Contrato da M-550: só sai como a janela mostrou (o detalhe de agora = o que ela viu).
        return await svc.excluir_um(
            session,
            user,
            chave_id,
            confirmado=lambda detalhe: body.confirmado(chave_id, detalhe=detalhe),
        )

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        nomes=lambda ids: svc.nomes(session, ids),
        sessao=session,
    )


@router.get("")
async def lixeira(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> dict:
    _so_quem_pode(user)
    return await svc.listar(session)


@router.post("/restaurar-varios")
async def restaurar_varios(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> dict:
    _so_quem_pode(user)

    async def fazer_um(id_: str) -> str | None:
        return await svc.restaurar_um(session, user, id_)

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        nomes=lambda ids: svc.nomes_da_lixeira(session, ids),
        sessao=session,
        chave="restaurados",
    )
