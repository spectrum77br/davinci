"""Produtos 2 › Incluir › Copiar produto (M-230, 02/12/2026): SAIU em 10/12/2026 (M-741).

O Estoque deixou de ter o armazém no código do produto: um produto por número, e o armazém é só
onde o saldo fica. Copiar um produto "com outra tag" deixou de existir: o produto novo entra pelo
Incluir › Novo produto (`routers/produtos_incluir.py`) e o armazém se abre na 1ª Entrada ou no
Transferir. As duas rotas respondem só o 410, com a frase da tela, e não criam nada em lugar
nenhum (antes criavam o produto no Bling, que hoje é só consultado).

  POST /api/produtos-copiar/previa   410
  POST /api/produtos-copiar          410

`services/produto_copiar.py` continua no código só pelo que o robô ainda termina das cópias
antigas (`terminar_limpezas`).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.deps.auth import require_admin
from app.models import User

router = APIRouter(prefix="/api/produtos-copiar", tags=["products"])

Admin = Annotated[User, Depends(require_admin)]

MSG_SAIU = "O Copiar produto saiu: use Incluir › Novo produto ou a Entrada no armazém."


@router.post("/previa")
@router.post("")
async def saiu(_u: Admin) -> None:
    raise HTTPException(410, detail={"code": "copiar_saiu", "message": MSG_SAIU})
