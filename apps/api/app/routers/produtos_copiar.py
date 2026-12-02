"""Produtos 2 › Incluir › Copiar produto (M-230, 02/12/2026) — só administrador.

Copia um produto (simples ou kit) com outra tag de envio, criando no cadastro o novo e as peças
que faltam. Regras, recusas e o passo a passo em `services/produto_copiar.py`.

  POST /api/produtos-copiar/previa   {sku, tag?}  o que será criado (não grava nada)
  POST /api/produtos-copiar          {sku, tag}   confere de novo e cria (Idempotency-Key)

Recusa = 4xx com {"detail": {"code", "message"}}; a mensagem é a da tela e não cita o Bling.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import User
from app.services import produto_copiar as svc

router = APIRouter(prefix="/api/produtos-copiar", tags=["products"])

Admin = Annotated[User, Depends(require_admin)]
Sessao = Annotated[AsyncSession, Depends(get_session)]


class PreviaIn(BaseModel):
    sku: str = Field(..., min_length=1, max_length=120, pattern=r"\S")
    tag: str | None = Field(None, max_length=60)


class CopiarIn(BaseModel):
    sku: str = Field(..., min_length=1, max_length=120, pattern=r"\S")
    tag: str = Field(..., max_length=60)


class TagOut(BaseModel):
    tag: str
    codigo: str
    # "tag de hoje" | "já existe" | "livre"
    situacao: str


class PecaOut(BaseModel):
    hoje: str
    nova: str
    quantidade: int | float
    existe: bool


class PreviaOut(BaseModel):
    sku: str
    nome: str | None
    prazo_min: int
    tags: list[TagOut]
    # Só com tag:
    tag: str | None = None
    codigo: str | None = None
    kit: bool | None = None
    pecas: list[PecaOut] | None = None
    avisos: list[str] | None = None


class CopiaOut(BaseModel):
    codigo: str
    pecas_criadas: list[str]
    avisos: list[str]
    prazo_min: int


def _erro(exc: svc.CopiaRecusadaError) -> HTTPException:
    return HTTPException(exc.status, detail={"code": exc.code, "message": exc.message})


def _fabrica(session: AsyncSession):
    async def conexao() -> svc.Conexao:
        c = await svc.obter_conexao(session)
        if c is None:
            raise svc.CopiaRecusadaError("conferir", svc.MSG_CONFERIR, 409)
        return c

    return conexao


@router.post("/previa", response_model=PreviaOut, response_model_exclude_none=True)
async def previa(body: PreviaIn, session: Sessao, _u: Admin) -> dict:
    try:
        return await svc.previa(session, _fabrica(session), body.sku, body.tag)
    except svc.CopiaRecusadaError as exc:
        raise _erro(exc) from exc


@router.post("", response_model=CopiaOut)
async def copiar(
    body: CopiarIn,
    session: Sessao,
    user: Admin,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict:
    chave = (idempotency_key or "").strip()
    if not (8 <= len(chave) <= 100):
        raise HTTPException(422, detail={"code": "idempotency_key", "message": svc.MSG_CHAVE})
    try:
        return await svc.criar(
            session,
            _fabrica(session),
            idem_key=chave,
            user_id=user.id,
            user_nome=user.name or user.email,
            sku=body.sku,
            tag=body.tag,
        )
    except svc.CopiaRecusadaError as exc:
        await session.rollback()
        raise _erro(exc) from exc
