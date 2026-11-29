"""Quem vê o Pedidos 2 (e o Produtos 2): a mesma régua do portão do DaVinci ERP.

As rotas do DaVinci que a tela do ERP chama com o login da pessoa (M-173 situações do pedido,
M-179 frete, M-180 alterações) valem para quem abre o Pedidos 2 — e o Pedidos 2 só abre para quem
passa em `services/erp_acesso.liberado` (o Caddy pergunta em /api/erp-gate/authorize e o menu lê a
chave `erp` do /api/auth/me pela MESMA função). Assim as três nunca discordam: quem não entra no
ERP também não lê estas rotas por fora.
"""

from typing import Annotated

from fastapi import Depends, HTTPException, status

from app.deps.auth import require_active_user
from app.models import User
from app.services import erp_acesso


async def require_erp_pedidos(user: Annotated[User, Depends(require_active_user)]) -> User:
    if not erp_acesso.liberado(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user
