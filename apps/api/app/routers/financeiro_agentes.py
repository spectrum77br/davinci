"""M-726 (Prévia 137, 10/12/2026): Cadastros › Financeiro › Fornecedor e Cliente.

/api/financeiro/agentes/fornecedor e /api/financeiro/agentes/cliente: os dois cadastros eram iguais
(uma tabela, `financeiro_agentes`, separada pelo papel).

M-747 (Prévia 142, Parte B, 11/12/2026): os dados de pagamento (Forma, Chave PIX, Banco, Agência,
Conta), opcionais; a resposta traz `com_dados_de_pagamento` (a regra que a conta a pagar de
reembolso usa, M-750).

A lixeira (POST …/excluir-varios, a peça da M-550) tira cada um pela exclusão de um só: o
que está em uso é recusado com o motivo ("em uso em 3 contas"). M-728: também o marcado numa tarefa
da Contas › Gerente ("em uso em 1 tarefa da Contas › Gerente").

M-971 (Prévia 171, 16/12/2026): cada um tem o seu modelo; a resposta traz também `modelo_nome`.

M-1099 (Financeiro passo 3, 18/12/2026): Fornecedor e Cliente viraram o PARCEIRO
(/api/financeiro/parceiros, routers/financeiro_parceiros.py, onde mora a regra). Estas rotas ficam,
SEM prazo, para a tela antiga e quem mais chamar: respondem como as novas e NÃO filtram pelo papel
(o `{papel}` do endereço só vale para gravar a informação de onde o parceiro nasceu no POST). Ler:
quem vê a Pagar OU a Receber; gravar: só administrador; o PIX e a conta do banco, só quem vê a Pagar
(nunca a IA do Gerentão).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import User
from app.routers import financeiro_parceiros as parceiros
from app.schemas.financeiro_agentes import AgenteCreate, AgenteOut, AgentePatch, Papel
from app.services.excluir_varios import LoteIn

router = APIRouter(prefix="/api/financeiro/agentes", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]


@router.get("/{papel}", response_model=list[AgenteOut])
async def listar(
    papel: Papel, session: Sessao, quem: Annotated[User, Depends(parceiros.ve_parceiros)]
) -> list[AgenteOut]:
    return await parceiros.listar_todos(session, quem, ativos=False)


@router.post("/{papel}", response_model=AgenteOut, status_code=status.HTTP_201_CREATED)
async def incluir(
    papel: Papel,
    body: AgenteCreate,
    session: Sessao,
    admin: Annotated[User, Depends(require_admin)],
) -> AgenteOut:
    return await parceiros.incluir_um(session, body, admin, papel=papel)


@router.patch("/{papel}/{id_}", response_model=AgenteOut)
async def editar(
    papel: Papel,
    id_: UUID,
    body: AgentePatch,
    session: Sessao,
    admin: Annotated[User, Depends(require_admin)],
) -> AgenteOut:
    return await parceiros.editar_um(session, id_, body, admin)


@router.delete("/{papel}/{id_}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(
    papel: Papel,
    id_: UUID,
    session: Sessao,
    _admin: Annotated[User, Depends(require_admin)],
) -> None:
    await parceiros.remover(session, id_)


@router.post("/{papel}/excluir-varios")
async def excluir_varios(
    papel: Papel,
    body: LoteIn,
    session: Sessao,
    _admin: Annotated[User, Depends(require_admin)],
) -> dict:
    return await parceiros.excluir_lote(session, body)
