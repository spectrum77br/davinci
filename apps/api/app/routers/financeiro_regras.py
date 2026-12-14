"""M-865: as regras do Financeiro por tabela (a janela do botão Financeiro, "Salvar regra").

- GET /api/financeiro/regras/{tabela} → {"tabela", "regra": {campo: valor}} (sem nada gravado, o
  padrão; ler não grava);
- PUT /api/financeiro/regras/{tabela}  {campo: valor} → o mesmo corpo, já com o gravado.

Só administrador. O dinheiro sai como número (10.0). Recusas com `message` (a tela do ERP lê daí):
404 tabela_desconhecida; 422 regra_invalida. As tabelas e os campos: services/financeiro_regras."""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import User
from app.services import financeiro_regras as regras

router = APIRouter(prefix="/api/financeiro/regras", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]


@router.get("/{tabela}")
async def ler(tabela: str, session: Sessao, _admin: Admin) -> dict[str, Any]:
    return {"tabela": tabela, "regra": regras.para_tela(await regras.ler(session, tabela))}


@router.put("/{tabela}")
async def gravar(
    tabela: str, session: Sessao, admin: Admin, corpo: Annotated[Any, Body()] = None
) -> dict[str, Any]:
    regra = await regras.gravar(session, tabela, corpo, admin)
    await session.commit()
    return {"tabela": tabela, "regra": regras.para_tela(regra)}
