"""Porta de entrada do DaVinci ERP: o Caddy pergunta aqui quem é a pessoa.

Por enquanto só thorfinn e heisenberg (services/erp_acesso), em modo consulta enquanto o Bling
manda. O que cada um pode fazer lá dentro é decidido pelo próprio ERP, nos perfis de acesso.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.deps.auth import require_active_user
from app.models import User
from app.services import erp_acesso

router = APIRouter(prefix="/api/erp-gate", tags=["erp"])


async def pessoa(user: Annotated[User, Depends(require_active_user)]) -> User:
    """15/12/2026: a IA do Gerentão não passa daqui. Este portão só vê um GET, e uma gravação no ERP
    sairia sem o aviso e sem o Histórico (services/gerente_api.py). Ela usa a API do DaVinci."""
    if getattr(user, "e_gerente_openbot", False):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_so_pessoa"})
    return user


@router.get("/authorize", status_code=204)
async def authorize(user: Annotated[User, Depends(pessoa)]) -> Response:
    if not erp_acesso.liberado(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return Response(
        status_code=204,
        headers={"X-ERP-Actor": user.email or user.open_id, "X-ERP-Role": "admin"},
    )


# M-258: o portão da PÁGINA /erp e dos arquivos da tela (/erp/assets/*), que deixa entrar os dois
# níveis (services/erp_acesso.nivel). A página não traz dado nenhum dentro (index.html com os nomes dos
# arquivos); os dados do ERP (/api/erp-local/*) e o resto de /erp continuam no /authorize, só o
# completo. Com a chave da Movimentação desligada, é igual ao /authorize.
@router.get("/authorize-tela", status_code=204)
async def authorize_tela(user: Annotated[User, Depends(pessoa)]) -> Response:
    nivel = erp_acesso.nivel(user)
    if nivel is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    papel = "admin" if nivel == "completo" else "movimentacao"
    return Response(
        status_code=204, headers={"X-ERP-Actor": user.email or user.open_id, "X-ERP-Role": papel}
    )
