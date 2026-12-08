"""Estoque › aba Produtos só para consultar (05/12/2026) — só leitura, sem custo.

  GET /api/estoque/consulta   (permissão `estoque_produtos` ver; só as tags de estoque da pessoa)
      {"data": [{sku, kit, numero, tag_envio, nome, descricao, produto_modelo, cor,
      produto_modelo_fabricante, condicao, categoria, disponivel, fotos, videos, linha}],
      "tags_envio": [...]}
      (produto_modelo_fabricante: o digitado no cadastro, vazio = "", só para a busca: M-643)

Recusas: 403 no_stock_tag (pessoa sem tag de estoque); 503 consulta_indisponivel (ERP fora: nunca
zero). Regras e fontes em services/estoque_consulta.py.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission
from app.models import User
from app.services import estoque_consulta as svc
from app.services.estoque_movimentacao import ErpForaError

router = APIRouter(prefix="/api/estoque/consulta", tags=["estoque"])


@router.get("")
async def consulta(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("estoque_produtos", "view"))],
) -> dict[str, Any]:
    try:
        data, tags_envio = await svc.lista(session, user)
    except ErpForaError:
        raise HTTPException(
            503,
            detail={
                "code": "consulta_indisponivel",
                "message": "Não foi possível ler os produtos.",
            },
        ) from None
    return {"data": data, "tags_envio": tags_envio}
