"""Estoque › Incluir › Novo produto (M-741, 10/12/2026) — só administrador.

O produto novo, com os campos obrigatórios e os kits do celular criados sozinhos. Regras, recusas e
o passo a passo em `services/produto_incluir.py`.

  GET  /api/produtos-incluir/opcoes                  as listas de Cadastros do cadastro em branco
  POST /api/produtos-incluir/previa   {sku, kind?}   as peças e o Custo somado (não grava nada)
  POST /api/produtos-incluir          o cadastro     confere tudo e cria (Idempotency-Key)

Recusa = 4xx com {"detail": {"code", "message"}}; a mensagem é a da tela. Faltou obrigatório:
422 "Falta preencher: Cor, NCM." (e `faltam`, a lista na ordem do cadastro) e nada é criado.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user, require_admin
from app.models import User, UserRole
from app.services import pedidos_consulta
from app.services import produto_incluir as svc

router = APIRouter(prefix="/api/produtos-incluir", tags=["products"])

Admin = Annotated[User, Depends(require_admin)]
Sessao = Annotated[AsyncSession, Depends(get_session)]
Corpo = Annotated[dict[str, Any], Body()]


class KitOut(BaseModel):
    nome: str
    sku: str


class IncluidoOut(BaseModel):
    sku_abrir: str
    kits: list[KitOut]


def _erro(exc: svc.RecusaError) -> HTTPException:
    return HTTPException(exc.status, detail=exc.detail())


async def _admin_ou_devolucao(user: Annotated[User, Depends(require_active_user)]) -> User:
    """17/12/2026: as listas de Cadastros (cores, condições, centros) também para quem faz a
    devolução pela tela Pedidos: o Perdimento cadastra o produto que veio na janela da devolução
    (quem grava é o Salvar dela, routers/pedido_devolucao.py). Só lê."""
    if user.role == UserRole.ADMIN or pedidos_consulta.faz_devolucao(user):
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "admin_only"})


@router.get("/opcoes")
async def opcoes(session: Sessao, _u: Annotated[User, Depends(_admin_ou_devolucao)]) -> dict:
    return await svc.opcoes(session)


@router.post("/previa")
async def previa(corpo: Corpo, user: Admin) -> dict:
    try:
        return await svc.previa(user, corpo)
    except svc.RecusaError as exc:
        raise _erro(exc) from exc


@router.post("", response_model=IncluidoOut)
async def incluir(
    corpo: Corpo,
    session: Sessao,
    user: Admin,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict:
    chave = (idempotency_key or "").strip()
    if not (8 <= len(chave) <= 100):
        raise HTTPException(422, detail={"code": "idempotency_key", "message": svc.MSG_CHAVE})
    try:
        return await svc.criar(session, user, corpo, chave)
    except svc.RecusaError as exc:
        await session.rollback()
        raise _erro(exc) from exc
