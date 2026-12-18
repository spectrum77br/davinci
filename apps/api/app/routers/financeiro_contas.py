"""M-727: Financeiro › Contas — abas Pagar e Receber (Prévia 137, 10/12/2026).

Uma tabela só (`financeiro_contas`), separada pelo tipo da rota (`pagar` | `receber`). Substitui
as telas Contas a pagar (/api/faturas) e Contas a receber (/api/financeiro/contas-a-receber): as
linhas de lá são copiadas pelo roteiro scripts/financeiro_carga.py, com o OK do Eduardo.

- GET    /api/financeiro/contas/vencendo-count  → a bolinha do menu Contas (só a Pagar);
- GET    /api/financeiro/contas/{tipo}           → as contas, mais perto do vencimento primeiro;
- POST   /api/financeiro/contas/{tipo}/previa    → a lista que o Incluir vai lançar (não grava);
- POST   /api/financeiro/contas/{tipo}           → lança (uma ou várias, numa transação só);
- PATCH  /api/financeiro/contas/{tipo}/{id}      → edita UMA conta;
- DELETE /api/financeiro/contas/{tipo}/{id}      → exclui uma;
- POST   /api/financeiro/contas/{tipo}/excluir-varios → a lixeira (a peça da M-550);
- POST   /api/financeiro/contas/pagar/{id}/pago  → a baixa (o botão Pago, 15/12/2026);
- DELETE /api/financeiro/contas/pagar/{id}/pago  → desfaz a baixa.

A conta paga continua na lista (a tela separa Em aberto e Pagas), sai da bolinha e dos avisos e não
se edita nem se exclui: antes é preciso desfazer o Pago.

Quem vê e mexe (M-973, Prévia 172, dono 16/12/2026: "Tudo liberado"): o administrador e quem tem a
caixinha da aba no grupo (`financeiro_pagar` na Pagar, `financeiro_receber` na Receber;
services/contas_acesso.py). Ver = a lista e a prévia; Editar = incluir, editar, Pago e desfazer o
Pago; Excluir = excluir uma ou várias. A bolinha conta para quem vê a Pagar. A IA do Gerentão segue
sem PIX e com o Pago e o desfazer bloqueados (services/gerente_rotas).
Sem a senha extra das telas de antes (valuation_locked): decisão do Eduardo, 10/12/2026 — o
Valuation e as Empresas continuam com a delas.
"""

from datetime import date, timedelta
from typing import Annotated
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user
from app.models import User
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroConta
from app.schemas.financeiro_contas import (
    ContaIn,
    ContaOut,
    ContaPatch,
    PagoIn,
    PreviaItem,
    TipoConta,
)
from app.services import contas_acesso as acesso
from app.services import financeiro_contas as regras
from app.services import manutencao_financeiro
from app.services.excluir_varios import LoteIn, responder_lote

logger = structlog.get_logger()
router = APIRouter(prefix="/api/financeiro/contas", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Pessoa = Annotated[User, Depends(require_active_user)]


# M-973: a guarda de cada rota, pela caixinha da aba do endereço ({tipo}). O administrador passa.
async def _pode_ver(tipo: TipoConta, user: Pessoa) -> User:
    return acesso.exigir(user, acesso.CHAVE_DO_TIPO[tipo], "view")


async def _pode_editar(tipo: TipoConta, user: Pessoa) -> User:
    return acesso.exigir(user, acesso.CHAVE_DO_TIPO[tipo], "edit")


async def _pode_excluir(tipo: TipoConta, user: Pessoa) -> User:
    return acesso.exigir(user, acesso.CHAVE_DO_TIPO[tipo], "delete")


async def _ve_a_pagar(user: Pessoa) -> User:
    return acesso.exigir(user, acesso.PAGAR, "view")


async def _pago_na_pagar(user: Pessoa) -> User:
    """O Pago e o desfazer só existem na Pagar: pedem o Editar dela."""
    return acesso.exigir(user, acesso.PAGAR, "edit")


Ve = Annotated[User, Depends(_pode_ver)]
Edita = Annotated[User, Depends(_pode_editar)]
Exclui = Annotated[User, Depends(_pode_excluir)]
DaBaixa = Annotated[User, Depends(_pago_na_pagar)]


async def _ve_pix(user: Pessoa) -> bool:
    """15/12/2026: a IA do Gerentão não lê PIX nem conta de banco (igual a Fornecedor e Bancos).
    M-973: as rotas que mandam o PIX já passaram pela guarda da aba; a pessoa que tem a caixinha vê
    o PIX como o administrador ("Tudo liberado")."""
    return not user.e_gerente_openbot


VePix = Annotated[bool, Depends(_ve_pix)]

MSG_NAO_ENCONTRADA = "Conta não encontrada."


def _nao_encontrada():
    return regras.recusa("conta_nao_encontrada", MSG_NAO_ENCONTRADA, 404)


async def _saida(
    session: AsyncSession, contas: list[FinanceiroConta], ve_pix: bool
) -> list[ContaOut]:
    centros, agentes = await regras.nomes_dos_cadastros(session, contas)
    pagamentos = await regras.como_pagar(session, contas) if ve_pix else {}
    motivos = await regras.motivos_dos_reembolsos(session, contas)
    pagou = await regras.quem_pagou(session, contas)
    return [
        ContaOut(
            id=c.id,
            tipo=c.tipo,  # type: ignore[arg-type]
            centro_custo_id=c.centro_custo_id,
            centro_custo=centros.get(c.centro_custo_id) if c.centro_custo_id else None,
            agente_id=c.agente_id,
            agente=agentes.get(c.agente_id) if c.agente_id else None,
            observacao=c.observacao,
            emissao=c.emissao,
            vencimento=c.vencimento,
            valor=c.valor,
            parcela=regras.rotulo_da_conta(c),
            parcela_tipo=c.parcela_tipo,
            parcela_numero=c.parcela_numero,
            parcela_total=c.parcela_total,
            frequencia=c.frequencia,
            grupo_id=c.grupo_id,
            origem=c.origem,
            pagamento=pagamentos.get(c.agente_id) if c.tipo == "pagar" and c.agente_id else None,
            motivo=motivos.get(c.id) if c.tipo == "pagar" else None,
            pago_em=c.pago_em,
            pago_por=pagou.get(c.pago_por) if c.pago_por else None,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in contas
    ]


@router.get("/vencendo-count")
async def vencendo_count(
    session: Sessao, _user: Annotated[User, Depends(_ve_a_pagar)]
) -> dict[str, int]:
    """Contas a PAGAR vencidas ou vencendo (vencimento até amanhã): a bolinha do item Contas do
    menu (antes, do item Contas a pagar). Continua contando a vencida até ela ser paga, sair ou
    mudar de data. M-973: o administrador e quem vê a Pagar."""
    limite = date.today() + timedelta(days=1)
    n = (
        await session.execute(
            select(func.count())
            .select_from(FinanceiroConta)
            .where(
                FinanceiroConta.tipo == "pagar",
                FinanceiroConta.pago_em.is_(None),
                FinanceiroConta.vencimento <= limite,
            )
        )
    ).scalar_one()
    return {"count": int(n or 0)}


@router.get("/{tipo}", response_model=list[ContaOut])
async def listar(tipo: TipoConta, session: Sessao, _user: Ve, ve_pix: VePix) -> list[ContaOut]:
    q = (
        select(FinanceiroConta)
        .outerjoin(FinanceiroAgente, FinanceiroAgente.id == FinanceiroConta.agente_id)
        .where(FinanceiroConta.tipo == tipo)
        .order_by(
            FinanceiroConta.vencimento,
            func.lower(FinanceiroAgente.nome),
            FinanceiroConta.parcela_numero,
            FinanceiroConta.id,
        )
    )
    return await _saida(session, list((await session.scalars(q)).all()), ve_pix)


async def _conferir(session: AsyncSession, tipo: str, body: ContaIn) -> list[regras.Lancamento]:
    # M-1099: a conta incluída à mão pede o parceiro ATIVO (a prévia é a mesma conferência).
    await regras.conferir_agente(session, tipo, body.agente_id, exigir_ativo=True)
    await regras.conferir_centro(session, body.centro_custo_id)
    regras.conferir_valor(tipo, body.valor)
    return regras.lancamentos(body.vencimento, body.valor, body.repeticao)


@router.post("/{tipo}/previa", response_model=list[PreviaItem])
async def previa(tipo: TipoConta, body: ContaIn, session: Sessao, _user: Ve) -> list[PreviaItem]:
    """A lista que a janela mostra antes de lançar (Parcela, Vencimento, Valor). Não grava."""
    return [
        PreviaItem(parcela=x.rotulo(tipo), vencimento=x.vencimento, valor=x.valor)
        for x in await _conferir(session, tipo, body)
    ]


@router.post("/{tipo}", response_model=list[ContaOut], status_code=status.HTTP_201_CREATED)
async def incluir(
    tipo: TipoConta, body: ContaIn, session: Sessao, user: Edita, ve_pix: VePix
) -> list[ContaOut]:
    lista = await _conferir(session, tipo, body)
    grupo = uuid4() if len(lista) > 1 else None
    contas = [
        FinanceiroConta(
            tipo=tipo,
            centro_custo_id=body.centro_custo_id,
            agente_id=body.agente_id,
            observacao=body.observacao,
            emissao=body.emissao,
            vencimento=x.vencimento,
            valor=x.valor,
            parcela_tipo=x.parcela_tipo,
            parcela_numero=x.numero,
            parcela_total=x.total,
            frequencia=x.frequencia,
            grupo_id=grupo,
            created_by=user.id,
        )
        for x in lista
    ]
    session.add_all(contas)
    await session.flush()
    for c in contas:
        await session.refresh(c)
    saida = await _saida(session, contas, ve_pix)
    await session.commit()
    logger.info("financeiro_contas_incluidas", tipo=tipo, n=len(contas), grupo=str(grupo))
    return saida


async def _buscar(session: AsyncSession, tipo: str, id_: UUID) -> FinanceiroConta:
    conta = await session.get(FinanceiroConta, id_, with_for_update=True)
    if conta is None or conta.tipo != tipo:
        raise _nao_encontrada()
    return conta


@router.patch("/{tipo}/{id_}", response_model=ContaOut)
async def editar(
    tipo: TipoConta, id_: UUID, body: ContaPatch, session: Sessao, _user: Edita, ve_pix: VePix
) -> ContaOut:
    conta = await _buscar(session, tipo, id_)
    regras.conferir_aberta(conta)
    mudou = body.model_dump(exclude_unset=True)
    if "agente_id" in mudou and mudou["agente_id"] != conta.agente_id:
        # M-1099: trocar o parceiro pede um ATIVO; o que já está na conta continua (mesmo inativo).
        await regras.conferir_agente(session, tipo, mudou["agente_id"], exigir_ativo=True)
    if "centro_custo_id" in mudou:
        await regras.conferir_centro(session, mudou["centro_custo_id"])
    if "valor" in mudou:
        regras.conferir_valor(tipo, mudou["valor"])
    for campo, valor in mudou.items():
        if getattr(conta, campo) != valor:
            setattr(conta, campo, valor)
    await session.flush()
    await session.refresh(conta)
    (saida,) = await _saida(session, [conta], ve_pix)
    await session.commit()
    return saida


@router.post("/pagar/{id_}/pago", response_model=ContaOut)
async def marcar_paga(
    id_: UUID, body: PagoIn, session: Sessao, user: DaBaixa, ve_pix: VePix
) -> ContaOut:
    """A baixa. O 2º clique (ou outra pessoa ao mesmo tempo) é recusado com o dia que já está lá, e
    a conta que mudou enquanto a janela estava aberta, com o pedido de conferir."""
    conta = await _buscar(session, "pagar", id_)
    await regras.conferir_por_pagar(session, conta)
    if body.visto is not None:
        await regras.conferir_visto(session, conta, body.visto)
    conta.pago_em = regras.dia_do_pagamento(body.pago_em)
    conta.pago_por = user.id
    return await _gravar(session, conta, "financeiro_conta_paga", ve_pix)


@router.delete("/pagar/{id_}/pago", response_model=ContaOut)
async def desfazer_paga(id_: UUID, session: Sessao, _user: DaBaixa, ve_pix: VePix) -> ContaOut:
    conta = await _buscar(session, "pagar", id_)
    if conta.pago_em is None:
        raise regras.recusa("nao_paga", "Esta conta já está em aberto: atualize a lista.", 409)
    conta.pago_em = None
    conta.pago_por = None
    return await _gravar(session, conta, "financeiro_conta_reaberta", ve_pix)


async def _gravar(
    session: AsyncSession, conta: FinanceiroConta, evento: str, ve_pix: bool
) -> ContaOut:
    await session.flush()
    await session.refresh(conta)
    (saida,) = await _saida(session, [conta], ve_pix)
    await session.commit()
    logger.info(evento, id=str(saida.id), pago_em=str(saida.pago_em))
    return saida


async def _remover(session: AsyncSession, conta: FinanceiroConta) -> None:
    """Apaga a conta de vez (não há lixeira para voltar). O Histórico registra pelo gatilho. M-865:
    as peças da Manutenção que entraram nela voltam a poder ser lançadas, na mesma transação. A já
    paga não sai: o que entrou nela ficaria livre para ser pago de novo."""
    regras.conferir_aberta(conta)
    id_ = conta.id
    soltas = await manutencao_financeiro.soltar(session, id_)
    await session.delete(conta)
    await session.commit()
    logger.info("financeiro_conta_excluida", id=str(id_), pecas_soltas=soltas)


@router.delete("/{tipo}/{id_}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(tipo: TipoConta, id_: UUID, session: Sessao, _user: Exclui) -> None:
    await _remover(session, await _buscar(session, tipo, id_))


async def _nomes(session: AsyncSession, tipo: str, ids: list[str]) -> dict[str, str]:
    uids: dict[UUID, str] = {}
    for id_ in ids:
        try:
            uids[UUID(str(id_))] = id_
        except ValueError:
            continue
    if not uids:
        return {}
    contas = list(
        (
            await session.scalars(
                select(FinanceiroConta).where(
                    FinanceiroConta.id.in_(list(uids)), FinanceiroConta.tipo == tipo
                )
            )
        ).all()
    )
    _centros, agentes = await regras.nomes_dos_cadastros(session, contas)
    return {
        uids[c.id]: regras.nome_da_conta(
            agentes.get(c.agente_id) if c.agente_id else None,
            regras.rotulo_da_conta(c),
            c.vencimento,
        )
        for c in contas
    }


@router.post("/{tipo}/excluir-varios")
async def excluir_varios(tipo: TipoConta, body: LoteIn, session: Sessao, _user: Exclui) -> dict:
    """Excluir as contas marcadas (até 1.000), cada uma pela exclusão de uma só. A janela mostra
    o que já está na tela (sem detalhe por conta): o "só conferir" não apaga nada."""

    async def fazer_um(id_: str) -> None:
        try:
            uid = UUID(str(id_))
        except (ValueError, TypeError, AttributeError) as e:
            raise _nao_encontrada() from e
        await _remover(session, await _buscar(session, tipo, uid))

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes(session, tipo, ids),
    )
