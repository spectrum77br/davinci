"""M-364 (03/12/2026): GET /api/produto-regras/prioridade-regras/conferencia, o que as regras de
prioridade por dia e horário mudariam nos pedidos (services/prioridade_conferencia).

Só administrador e SÓ LEITURA (transação somente-leitura). Abre direto no navegador de quem está
logado. Filtros no endereço, todos opcionais:
- `de` e `ate` (aaaa-mm-dd, o dia em que o pedido entrou, os dois contam): até 60 dias; sem eles, os
  últimos 7;
- `so_mudanca=false`: também as linhas em que a tag não muda;
- `produto`: com ou sem a tag (dg054 = dg054.sp); o kit, inteiro;
- `pagina` (500 linhas cada) ou `formato=xlsx` (o Excel, com todas).
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.encoders import jsonable_encoder
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import User
from app.services import prioridade_conferencia as conferencia

router = APIRouter(prefix="/api/produto-regras", tags=["produto-regras"])


@router.get("/prioridade-regras/conferencia", response_model=None)
async def conferir(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_admin)],
    de: str | None = None,
    ate: str | None = None,
    so_mudanca: bool = True,
    produto: str = "",
    pagina: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    formato: Literal["json", "xlsx"] = "json",
) -> Any:
    try:
        inicio, fim = conferencia.periodo(de, ate)
    except (ValueError, OverflowError) as e:
        raise HTTPException(
            400,
            detail={
                "code": "periodo_invalido",
                "message": f"Período inválido. Escolha até {conferencia.DIAS_MAX} dias.",
            },
        ) from e
    excel = formato == "xlsx"
    await session.execute(text("SET TRANSACTION READ ONLY"))
    dados = await conferencia.conferir(
        session,
        inicio,
        fim,
        so_mudanca=so_mudanca,
        produto=produto,
        pagina=None if excel else pagina,
    )
    if not excel:
        return jsonable_encoder(
            dados, custom_encoder={datetime: lambda d: d.strftime("%d/%m/%Y %H:%M")}
        )
    regras = await conferencia.regras(session)
    # Fora do laço da API: 60 dias de pedidos levam alguns segundos para virar planilha.
    arquivo = await asyncio.to_thread(conferencia.planilha, dados, regras)
    nome = f"conferencia-prioridade-{conferencia.hoje()}.xlsx"
    return Response(
        arquivo,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )
