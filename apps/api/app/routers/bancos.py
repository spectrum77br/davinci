"""Cadastros › Banco (M-439): o CRUD, só de administrador, e a lista de escolha das Contas e do
Consórcio, que cada tela lê com a permissão dela e vem sem agência, conta e CNPJ.

M-1067 (Financeiro fase 1, 17/12/2026): a linha é a conta financeira (services/bancos.py). O CRUD
devolve e grava tipo, nome, saldo inicial (com a senha extra), data do saldo, ativa, plataforma e a
conta de marketplace da carteira; a lista diz também, na carteira, para qual conta financeira ela
saca (`saca_para`) e, no banco, as contas de Cadastros › Contas ligadas a ele
(`contas_marketplace`). A lista de escolha segue só com o que tem banco. A IA do Gerente não
cadastra, não altera nem exclui conta financeira (services/gerente_rotas.py, BLOQUEADAS).

M-1118 (19/12/2026): a Categoria e o Banco vêm dos cadastros próprios
(routers/contas_financeiras_cadastros.py). O POST e o PATCH aceitam `categoria_id` e
`banco_cadastro_id` (e, até a tela nova, o tipo e o texto do banco que batem com o cadastro); o GET,
o POST e o PATCH devolvem também a categoria (id, nome e `funciona_como`) e o id do banco do
cadastro. Os campos de hoje ficam.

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
from app.models.banco import ContaFinanceiraCategoria
from app.schemas.bancos import BancoIn, BancoOpcaoOut, BancoOut, ContaMarketplaceOut
from app.services import bancos as svc
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.pedido_transicoes import chave_az

router = APIRouter(prefix="/api/bancos", tags=["bancos"])


def _out(
    banco: Banco,
    apelido: str | None,
    saca: dict[UUID, str] | None = None,
    contas: dict[UUID, list[dict]] | None = None,
    categorias: dict[UUID, ContaFinanceiraCategoria] | None = None,
) -> BancoOut:
    categoria = (categorias or {}).get(banco.categoria_id)
    return BancoOut(
        id=banco.id,
        company_id=banco.company_id,
        empresa=apelido,
        banco=banco.banco,
        agencia=banco.agencia,
        conta=banco.conta,
        # M-1067: a conta financeira.
        tipo=banco.tipo,
        nome=banco.nome,
        saldo_inicial=banco.saldo_inicial,
        data_saldo=banco.data_saldo,
        ativa=banco.ativa,
        plataforma=banco.plataforma,
        store_info_id=banco.store_info_id,
        saca_para=(saca or {}).get(banco.id),
        contas_marketplace=[ContaMarketplaceOut(**c) for c in (contas or {}).get(banco.id, [])],
        # M-1118
        categoria_id=banco.categoria_id,
        categoria=categoria.nome if categoria else None,
        funciona_como=categoria.funciona_como if categoria else None,
        banco_cadastro_id=banco.banco_cadastro_id,
    )


async def _um(session: AsyncSession, banco: Banco, apelido: str | None) -> BancoOut:
    saca, contas = await svc.extras(session, [banco])
    return _out(banco, apelido, saca, contas, await svc.cadastros_das_contas(session, [banco]))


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
        # M-1067: só as que têm banco (as de hoje); as carteiras novas não entram.
        todos = await svc.opcoes_de_escolha(session)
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
    linhas = await svc.listar(session)
    saca, contas = await svc.extras(session, [banco for banco, _ in linhas])
    categorias = await svc.cadastros_das_contas(session, [banco for banco, _ in linhas])
    saida = [_out(banco, apelido, saca, contas, categorias) for banco, apelido in linhas]
    if admin.e_gerente_openbot:  # 15/12/2026: a IA do Gerentão não lê agência e conta
        saida = [b.model_copy(update={"agencia": "", "conta": ""}) for b in saida]
    return saida


@router.post("", response_model=BancoOut, status_code=status.HTTP_201_CREATED)
async def criar(
    body: BancoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> BancoOut:
    banco = Banco()
    apelido = await svc.gravar(session, banco, body.model_dump(), admin)
    return await _um(session, banco, apelido)


@router.patch("/{banco_id}", response_model=BancoOut)
async def mudar(
    banco_id: UUID,
    body: BancoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> BancoOut:
    banco = await svc.obter(session, banco_id)
    apelido = await svc.gravar(session, banco, body.model_dump(exclude_unset=True), admin)
    return await _um(session, banco, apelido)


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
