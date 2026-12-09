from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import ContaAReceber
from app.schemas.contas_a_receber import ContaAReceberCreate, ContaAReceberOut, ContaAReceberPatch
from app.security.senha_extra import require_valuation_unlock
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

router = APIRouter(
    prefix="/api/financeiro/contas-a-receber",
    tags=["financeiro"],
    dependencies=[Depends(require_admin), Depends(require_valuation_unlock)],
)
Sessao = Annotated[AsyncSession, Depends(get_session)]


async def _salvar(session: AsyncSession, conta: ContaAReceber) -> ContaAReceberOut:
    await session.flush()
    await session.refresh(conta)
    resposta = ContaAReceberOut.model_validate(conta)
    await session.commit()
    return resposta


@router.get("", response_model=list[ContaAReceberOut])
async def listar(session: Sessao):
    stmt = select(ContaAReceber).order_by(
        ContaAReceber.vencimento,
        ContaAReceber.descricao,
        ContaAReceber.id,
    )
    return (await session.scalars(stmt)).all()


@router.post("", response_model=ContaAReceberOut, status_code=status.HTTP_201_CREATED)
async def incluir(body: ContaAReceberCreate, session: Sessao):
    conta = ContaAReceber(**body.model_dump())
    session.add(conta)
    return await _salvar(session, conta)


async def buscar_para_alterar(id_: UUID, session: AsyncSession) -> ContaAReceber:
    conta = await session.get(ContaAReceber, id_, with_for_update=True)
    if conta is None:
        raise HTTPException(404, detail="Conta a receber não encontrada.")
    return conta


@router.patch("/{id_}", response_model=ContaAReceberOut)
async def editar(id_: UUID, body: ContaAReceberPatch, session: Sessao):
    conta = await buscar_para_alterar(id_, session)
    for campo, valor in body.model_dump(exclude_unset=True).items():
        setattr(conta, campo, valor)
    return await _salvar(session, conta)


async def remover(id_: UUID, session: AsyncSession) -> None:
    conta = await buscar_para_alterar(id_, session)
    await session.delete(conta)
    await session.commit()


@router.delete("/{id_}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(id_: UUID, session: Sessao) -> None:
    await remover(id_, session)


@router.post("/excluir-varias")
async def excluir_varias(body: LoteIn, session: Sessao) -> dict:
    async def fazer_um(id_: str) -> None:
        await remover(id_uuid(id_), session)

    return await responder_lote(body, fazer_um=fazer_um, sessao=session)
