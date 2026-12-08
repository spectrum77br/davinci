"""Vínculo manual por variação (M-158, 29/11/2026) — Produtos › editar, com a cerca da equipe.

    POST /api/vinculos/manual           liga UMA variação (ou o anúncio sem variação) a um produto
                                        ativo, mesmo com SKU diferente, e envia o estoque na hora
    POST /api/vinculos/manual/desfazer  deixa a variação "Sem vínculo"
    POST /api/vinculos/desfazer-por-produtos  M-616: os vínculos dos produtos excluídos no
                                        cadastro (simular lista; gravar zera o anúncio com
                                        estoque e desfaz, em todas as contas)

POST (não PATCH): o `davinciPost` do ERP (Produtos 2) só faz POST. As respostas trazem o vínculo
como ficou — a linha da tela muda com elas, sem esperar a cópia. Recusa = {code, message} em
português.
Regras em services/vinculo_manual.py.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user, require_permission
from app.models import User
from app.schemas.vinculos import (
    DesfazerIn,
    DesfazerOut,
    DesfazerPorProdutosIn,
    VincularIn,
    VincularOut,
)
from app.services import erp_acesso
from app.services import vinculo_manual as svc

router = APIRouter(prefix="/api/vinculos", tags=["products"])


def _http(e: svc.VinculoError) -> HTTPException:
    return HTTPException(e.status, detail={"code": e.code, "message": e.message})


@router.post("/manual", response_model=VincularOut)
async def vincular_manual(
    body: VincularIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "edit"))],
) -> dict:
    try:
        return await svc.vincular(
            session,
            user,
            integration_id=body.integration_id,
            external_id=body.external_id,
            variation_id=body.variation_id,
            product_id=body.product_id,
        )
    except svc.VinculoError as e:
        raise _http(e) from e


@router.post("/manual/desfazer", response_model=DesfazerOut)
async def desfazer_manual(
    body: DesfazerIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "edit"))],
) -> dict:
    try:
        return await svc.desfazer(
            session,
            user,
            integration_id=body.integration_id,
            external_id=body.external_id,
            variation_id=body.variation_id,
        )
    except svc.VinculoError as e:
        raise _http(e) from e


@router.post("/desfazer-por-produtos")
async def desfazer_por_produtos(
    body: DesfazerPorProdutosIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> dict:
    """M-616: os vínculos anúncio → produto dos códigos dados (com a tag), em TODAS as contas.
    Só quem pode excluir produto no Estoque › Produtos (a porta do ERP, `erp_acesso.liberado`).
    `simular` (o padrão) só lista — é o que a janela da lixeira mostra antes de excluir; gravando,
    só mexe em código que já está excluído no cadastro (os outros voltam em `ignorados`)."""
    if not erp_acesso.liberado(user):
        raise HTTPException(
            403,
            detail={
                "code": "sem_permissao",
                "message": "Só quem pode excluir produto no Estoque › Produtos usa esta rota.",
            },
        )
    return await svc.desfazer_por_produtos(
        session, body.skus, simular=body.simular, ator_id=user.id
    )
