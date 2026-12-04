"""Cadastros › Banco (M-439): o CRUD, só de administrador, e a lista de escolha das Contas e do
Consórcio, que cada tela lê com a permissão dela e vem sem agência, conta e CNPJ."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user, require_admin, require_permission, user_scope
from app.models import Banco, StoreInfo, User
from app.schemas.bancos import BancoIn, BancoOpcaoOut, BancoOut
from app.services import bancos as svc
from app.services.pedido_transicoes import chave_az

router = APIRouter(prefix="/api/bancos", tags=["bancos"])


def _out(banco: Banco, apelido: str) -> BancoOut:
    return BancoOut(
        id=banco.id,
        company_id=banco.company_id,
        empresa=apelido,
        banco=banco.banco,
        agencia=banco.agencia,
        conta=banco.conta,
    )


@router.get("/opcoes", response_model=list[BancoOpcaoOut], response_model_exclude_unset=True)
async def opcoes(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
    conta: str | None = None,
    para: str | None = None,
) -> list[BancoOpcaoOut]:
    """?conta={id da store_info}: os bancos do CNPJ da conta. ?para=consorcio: todos."""
    if (conta is None) == (para is None) or para not in (None, "consorcio"):
        raise HTTPException(400, "Informe conta ou para=consorcio")
    if conta is None:
        await require_permission("financeiro_consorcio", "view")(user)
        todos = await svc.listar(session)
        todos.sort(key=lambda x: chave_az(x[0].banco))  # e, no mesmo banco, por empresa
        return [BancoOpcaoOut(id=b.id, banco=b.banco, empresa=apelido) for b, apelido in todos]
    await require_permission("lojas_info", "view")(user)
    loja = (
        await session.execute(
            select(StoreInfo.cnpj).where(
                StoreInfo.id == svc.ler_uuid(conta), user_scope(StoreInfo, user)
            )
        )
    ).one_or_none()
    if loja is None:
        raise HTTPException(404, "Conta não encontrada")
    bancos = await svc.bancos_do_cnpj(session, loja.cnpj)
    return [BancoOpcaoOut(id=b.id, banco=b.banco) for b in bancos]


@router.get("", response_model=list[BancoOut])
async def listar(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> list[BancoOut]:
    return [_out(banco, apelido) for banco, apelido in await svc.listar(session)]


@router.post("", response_model=BancoOut, status_code=status.HTTP_201_CREATED)
async def criar(
    body: BancoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> BancoOut:
    banco = Banco()
    return _out(banco, await svc.gravar(session, banco, body.model_dump()))


@router.patch("/{banco_id}", response_model=BancoOut)
async def mudar(
    banco_id: UUID,
    body: BancoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> BancoOut:
    banco = await svc.obter(session, banco_id)
    return _out(banco, await svc.gravar(session, banco, body.model_dump(exclude_unset=True)))


@router.delete("/{banco_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(
    banco_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> None:
    await svc.excluir(session, banco_id)
