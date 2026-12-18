"""M-1105 (Financeiro fase 3, 18/12/2026): Cadastros › Financeiro › Regra de lançamento.

- GET /api/financeiro/juncoes → as 7 junções em A–Z (regra do valor como vale agora, empresa,
  categoria(s), centro e parceiro, com os nomes);
- PATCH /api/financeiro/juncoes/{chave} → só o que mudou (null tira; a regra do valor vai inteira);
  devolve a junção. Recusas com `mensagem`: 404 juncao_nao_encontrada; 422 campo_fora_da_juncao,
  regra_invalida, empresa_invalida, categoria_invalida, categoria_outro_tipo, centro_invalido,
  agente_invalido.

Só administrador (sem permissão nova; nada inclui nem exclui junção). As regras:
services/financeiro_juncoes."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import User
from app.services import financeiro_juncoes as juncoes

router = APIRouter(prefix="/api/financeiro/juncoes", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]


@router.get("", response_model=list[juncoes.JuncaoOut])
async def listar_juncoes(session: Sessao, _admin: Admin) -> list[juncoes.JuncaoOut]:
    return await juncoes.listar(session)


@router.patch("/{chave}", response_model=juncoes.JuncaoOut)
async def editar_juncao(
    chave: str, body: juncoes.JuncaoPatch, session: Sessao, admin: Admin
) -> juncoes.JuncaoOut:
    return await juncoes.editar(session, chave, body, admin)
