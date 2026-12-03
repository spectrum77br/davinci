"""M-368 (03/12/2026): GET /api/flex/tag-por-conta, o que o robô do Flex ligaria e desligaria em
cada conta pela tag de envio dela (services/flex_conferencia).

Só administrador e SÓ LEITURA (transação somente-leitura), em qualquer modo da chave. Abre direto no
navegador de quem está logado. Filtros no endereço, todos opcionais:
- `conta` (o id da integração) e `plataforma` (ml ou shopee);
- `pagina` (500 anúncios cada) ou `formato=xlsx` (o Excel, com todos).
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.encoders import jsonable_encoder
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import User
from app.services import flex_conferencia, flex_local
from app.services.prioridade_conferencia import hoje

# Fora do router do Flex, que responde 404 a quem não o vê.
router = APIRouter(prefix="/api/flex", tags=["flex"], include_in_schema=False)


@router.get("/tag-por-conta", response_model=None)
async def conferir(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_admin)],
    conta: UUID | None = None,
    plataforma: Literal["ml", "shopee"] | None = None,
    pagina: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    formato: Literal["json", "xlsx"] = "json",
) -> Any:
    excel = formato == "xlsx"
    local = await flex_local.carregar(forcar=True)
    # Uma foto só do banco: uma venda no meio não pode virar "diferente de hoje". (A transação do
    # login acaba antes: o isolamento só muda no começo.)
    await session.commit()
    await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
    with flex_local.fixar(local):
        dados = await flex_conferencia.conferir(
            session, conta=conta, plataforma=plataforma, pagina=None if excel else pagina
        )
    if not excel:
        return jsonable_encoder(
            dados, custom_encoder={datetime: lambda d: d.strftime("%d/%m/%Y %H:%M")}
        )
    # Fora do laço da API: milhares de anúncios levam alguns segundos para virar planilha.
    arquivo = await asyncio.to_thread(flex_conferencia.planilha, dados)
    nome = f"conferencia-flex-{hoje()}.xlsx"
    return Response(
        arquivo,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )
