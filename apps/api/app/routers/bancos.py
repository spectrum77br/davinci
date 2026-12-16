"""Cadastros › Banco (M-439): o CRUD, só de administrador, e a lista de escolha das Contas e do
Consórcio, que cada tela lê com a permissão dela e vem sem agência, conta e CNPJ.

M-554 (07/12/2026, pedido do dono): excluir vários de uma vez (a peça comum da M-550,
services/excluir_varios). POST /api/bancos/excluir-varios, só administrador (como o DELETE): os ids
marcados, até 1.000; cada um pela MESMA exclusão do DELETE de um só (`svc.excluir`): o banco em uso
em Contas (as arquivadas também) ou no Consórcio é recusado com a frase de hoje ("Banco em uso em 1
cota do Consórcio; troque antes de excluir"). Não é tudo ou nada: cada um sai inteiro ou não sai, e
os recusados voltam com o motivo. Com `so_conferir`, só lê: o uso de cada um para a janela ("em uso
em 2 contas e 1 cota do Consórcio", contado como no 409, ou "sem uso"), nada sai. O Histórico fica
como o do DELETE (a tabela `bancos` fica fora do gatilho e o evento é pela ação): um evento com os
bancos que saíram ("Itaú de alfa · …", sem agência e conta); o "só conferir" e o lote todo recusado
não registram nada.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user, require_admin, require_permission, user_scope
from app.historico.contexto import anotar_itens
from app.models import Banco, StoreInfo, User
from app.schemas.bancos import BancoIn, BancoOpcaoOut, BancoOut
from app.services import bancos as svc
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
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
    admin: Annotated[User, Depends(require_admin)],
) -> list[BancoOut]:
    saida = [_out(banco, apelido) for banco, apelido in await svc.listar(session)]
    if admin.e_gerente_openbot:  # 15/12/2026: a IA do Gerentão não lê agência e conta
        saida = [b.model_copy(update={"agencia": "", "conta": ""}) for b in saida]
    return saida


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


@router.post("/excluir-varios")
async def excluir_varios(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> dict:
    """M-554: excluir os bancos marcados (até 1.000), cada um pela exclusão do DELETE de um só; com
    `so_conferir`, só o uso de cada um para a janela (nada sai)."""
    nomes: dict[str, str] = {}

    async def ler_nomes(ids: list[str]) -> dict[str, str]:
        nomes.update(await svc.nomes_para_lote(session, ids))
        return nomes

    async def conferir_um(id_: str) -> str:
        return await svc.uso_para_excluir(session, id_uuid(id_))

    async def fazer_um(id_: str) -> None:
        await svc.excluir(session, id_uuid(id_))

    resposta = await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, sessao=session, nomes=ler_nomes
    )
    # O Histórico como o do DELETE: só os que saíram, pelo nome (lido antes de saírem).
    saiu = [] if body.so_conferir else resposta.get("excluidos", [])
    anotar_itens([nomes.get(i, i) for i in saiu])
    return resposta
