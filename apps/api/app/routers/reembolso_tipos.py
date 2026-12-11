"""M-746 (Prévia 142, Parte A, 11/12/2026): Cadastros › Pedidos › Reembolso.

GET /api/reembolso-tipos: os tipos de reembolso (hoje os 5 do dono: Cliente, Extraviado, Logística,
Manutenção, Sucata), em A–Z sem olhar acento nem maiúscula. É a fonte do campo "Tipo do reembolso"
e do filtro Tipo de reembolso da subaba Pedidos › Reembolsos (Partes C a F).

A tela é só de ver, como a Situação ao lado (Layout, Excel, Atualizar e Selecionar todos): não há
rota que grave. Vê quem vê os Cadastros vizinhos (`cadastro_produtos`).
"""

from __future__ import annotations

import unicodedata
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission
from app.models import User
from app.models.reembolso import ReembolsoTipo

router = APIRouter(prefix="/api/reembolso-tipos", tags=["cadastros"])


def chave_az(nome: str) -> str:
    """A–Z em português: sem acento e sem maiúscula (Logística entre Extraviado e Manutenção)."""
    sem_acento = unicodedata.normalize("NFKD", nome or "")
    return "".join(c for c in sem_acento if not unicodedata.combining(c)).casefold()


async def tipos_em_ordem(session: AsyncSession) -> list[ReembolsoTipo]:
    tipos = (await session.execute(select(ReembolsoTipo))).scalars().all()
    return sorted(tipos, key=lambda t: (chave_az(t.nome), str(t.id)))


@router.get("")
async def listar(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("cadastro_produtos", "view"))],
) -> dict:
    return {"tipos": [{"id": str(t.id), "nome": t.nome} for t in await tipos_em_ordem(session)]}
