"""Pedidos › subaba Reembolsos (M-748 a M-751, Prévia 142, Partes C a F).

  GET    /api/pedidos-venda/reembolsos                  a lista inteira (a tela filtra e pagina)
  GET    /api/pedidos-venda/reembolsos/pedido?numero=   os reembolsos de UM pedido (a janela)
  GET    /api/pedidos-venda/reembolsos/fornecedores     a lista da janela "Gerar conta a pagar"
  POST   /api/pedidos-venda/reembolsos                  Incluir (com `conta`, já gera a conta)
  POST   /api/pedidos-venda/reembolsos/excluir-varios   a lixeira ("—" e "Gerar conta")
  DELETE /api/pedidos-venda/reembolsos/{id}             Estornar da janela (o novo sem conta)
  POST   /api/pedidos-venda/reembolsos/{id}/conta       Gerar conta (Pagar ou Receber)
  DELETE /api/pedidos-venda/reembolsos/{id}/conta       Estornar a conta

Quem pode: quem abre o Pedidos inteiro (`deps.erp.require_erp_pedidos`), como a coluna Reembolso
da lista (routers/pedido_reembolso.py) e as contas de Financeiro › Contas (só administrador).

11/12/2026 (Marco, depois da virada: "ativa pedidos pra eles ver o reembolso", "quem usa hoje"):
as equipes de venda, que lançavam pela tela antiga, entram pelo Pedidos de consulta — quem tem o
Pedidos dos grupos (`erp_pedidos` "ver") E a permissão `reembolso` "ver" lê a lista e a janela do
pedido; com `reembolso` "editar", inclui e estorna o novo ainda sem conta. Sempre dentro da cerca
da equipe (services/reembolsos.clausula_da_equipe, a régua da tela antiga): a linha e o pedido de
outra equipe são "não encontrados" ou recusados. Gerar a conta de um reembolso que já existe,
estornar a conta, a lista de fornecedores e a lixeira continuam só de quem abre o Pedidos inteiro.

15/12/2026 (Eduardo: "preciso que coloque em uma tabela pro pessoal só, porque hoje eles não estão
colocando as informações necessárias para ir para os contas a pagar"): o Incluir leva também a
`conta` (vencimento e quem recebe) e grava o reembolso e a conta JUNTOS, numa transação só. Para a
equipe a `conta` é obrigatória; quem recebe é DIGITADO (a equipe não escolhe da lista nem vê os
dados gravados) e o CPF/CNPJ já cadastrado é reaproveitado. As regras: services/reembolsos.py.

O reembolso daqui desconta da Conciliação e da Margem do pedido (services/reembolso_sync): quem
inclui ou exclui relê a tela Margem do pedido depois da resposta (`_reler_a_margem`); a Conciliação
lê na rodada dela.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Annotated, Any
from uuid import UUID

import structlog
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Response,
    status,
)
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, session_scope
from app.deps.auth import require_active_user
from app.deps.erp import require_erp_pedidos
from app.deps.team_scope import TeamScope, resolve_team_scope
from app.historico.contexto import anotar_itens
from app.models import User
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroConta
from app.models.reembolso import Reembolso
from app.services import acesso_colunas, erp_acesso, financeiro_lancar, verificar_margem
from app.services import reembolsos as regras
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.reembolso_sync import muda_a_conta

logger = structlog.get_logger()

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

SITUACAO_OBRIGATORIA = (
    "Escolha a Situação do reembolso. "
    "Se a janela ainda pede o Tipo, aperte F5 para atualizar a tela."
)
# 15/12/2026: a equipe inclui com os dados da conta; quem manda sem eles é a aba aberta antes.
CONTA_OBRIGATORIA = (
    "Faltam os dados para o Contas a pagar (quem recebe, CPF / CNPJ, PIX ou banco e o vencimento). "
    "Se a janela não mostra esses campos, aperte F5 para atualizar a tela."
)


def _permissao(user: User, nivel: str) -> bool:
    return ((user.permissions or {}).get("reembolso") or {}).get(nivel) is True


def _da_equipe(user: User) -> bool:
    """O Pedidos dos grupos (`erp_pedidos` "ver", que abre a tela) com o Reembolso "ver"."""
    ver_pedidos = ((user.permissions or {}).get("erp_pedidos") or {}).get("view") is True
    return ver_pedidos and erp_acesso.ve_pedidos(user) and _permissao(user, "view")


async def require_reembolsos_ler(user: Annotated[User, Depends(require_active_user)]) -> User:
    if not (erp_acesso.liberado(user) or _da_equipe(user)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user


async def require_reembolsos_incluir(user: Annotated[User, Depends(require_active_user)]) -> User:
    if not (erp_acesso.liberado(user) or _da_equipe(user) and _permissao(user, "edit")):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user


Sessao = Annotated[AsyncSession, Depends(get_session)]
Quem = Annotated[User, Depends(require_erp_pedidos)]
QuemLe = Annotated[User, Depends(require_reembolsos_ler)]
QuemInclui = Annotated[User, Depends(require_reembolsos_incluir)]


async def _escopo(session: AsyncSession, user: User) -> TeamScope:
    """Sem cerca para o Pedidos inteiro; a equipe de venda, as lojas dela."""
    if erp_acesso.liberado(user):
        return TeamScope(unrestricted=True)
    return await resolve_team_scope(session, user)


def _pode(user: User) -> dict[str, bool]:
    """O que a tela oferece: incluir/estornar o novo (`pode_editar`) e a conta (`pode_conta`)."""
    inteiro = erp_acesso.liberado(user)
    return {"pode_editar": inteiro or _permissao(user, "edit"), "pode_conta": inteiro}


def _outra_equipe() -> HTTPException:
    return regras.recusa(
        "pedido_de_outra_equipe", "Este pedido é de uma loja de outra equipe.", 403
    )


class PagamentoIn(BaseModel):
    tipo_pessoa: str | None = Field(default=None, max_length=2)
    documento: str | None = Field(default=None, max_length=20)
    forma_pagamento: str | None = Field(default=None, max_length=20)
    chave_pix: str | None = Field(default=None, max_length=140)
    banco: str | None = Field(default=None, max_length=80)
    agencia: str | None = Field(default=None, max_length=20)
    conta: str | None = Field(default=None, max_length=30)


class ContaIn(BaseModel):
    vencimento: date
    agente_id: UUID | None = None
    fornecedor_novo: str | None = Field(default=None, max_length=200)
    pagamento: PagamentoIn | None = None

    def para_gerar(self) -> dict[str, Any]:
        return {
            "vencimento": self.vencimento,
            "agente_id": self.agente_id,
            "fornecedor_novo": self.fornecedor_novo,
            "dados_pagamento": (
                self.pagamento.model_dump(exclude_unset=True) if self.pagamento else None
            ),
        }


class IncluirIn(BaseModel):
    pedido: str = Field(max_length=60)
    # M-833: a Situação (Cadastros › Pedidos › Situação); `null` = "—" (sem situação). Tem de vir
    # no corpo: a aba antiga, sem F5, manda só o `tipo_id` (ignorado) e recebe a recusa.
    situacao_id: Any = None
    # Como a pessoa digitou ("1.500,00", "-50,00"): quem confere o formato é o servidor.
    valor: str | None = Field(default=None, max_length=30)
    observacoes: str | None = Field(default=None, max_length=1000)
    centro_custo_id: UUID | None = None
    # 15/12/2026, o formulário único: com ela, a conta nasce junto com o reembolso.
    conta: ContaIn | None = None


def _aviso_da_conta(conta: FinanceiroConta, agente: FinanceiroAgente) -> str:
    onde = "Pagar" if conta.tipo == "pagar" else "Receber"
    return (
        f"R$ {regras.brl(conta.valor)} em Contas › {onde} para {agente.nome},"
        f" vencimento {conta.vencimento.strftime('%d/%m/%Y')}"
    )


def _situacoes() -> list[dict[str, Any]]:
    """M-833: as opções do campo Situação (A–Z); a tela acrescenta "— (sem situação)"."""
    return [{"id": i, "nome": n} for i, n in regras.SITUACOES_DO_REEMBOLSO.items()]


async def _reler_a_margem(numeros: Iterable[str]) -> None:
    """A tela Margem guarda uma cópia do pedido, relida sozinha só nos últimos 20 dias: o reembolso
    de um pedido mais velho nunca chegaria lá. Roda depois da resposta (cada pedido leva uns 2 s e
    espera a vez atrás da releitura geral) e nunca derruba nada: o reembolso já está gravado.
    O pedido com a margem já decidida fica com os números da decisão (regra de 16/10,
    verificar_margem): nele o desconto aparece na Conciliação, e na Margem quando a pessoa pede
    para atualizar o pedido."""
    for numero in sorted(set(numeros)):
        async with session_scope() as session:
            await verificar_margem.refresh_silent(session, pedido_bling=numero)


async def _um(session: AsyncSession, r: Reembolso) -> dict[str, Any]:
    await session.refresh(r)
    return regras.saida(r, await regras._mapas(session, [r]))


@router.get("/reembolsos")
async def listar(session: Sessao, user: QuemLe) -> dict[str, Any]:
    await regras.em_dia(session)
    cerca = regras.clausula_da_equipe(await _escopo(session, user), user.id)
    return {
        "itens": await regras.lista(session, cerca),
        "situacoes": _situacoes(),
        **_pode(user),
    }


@router.get("/reembolsos/pedido")
async def do_pedido(
    response: Response,
    session: Sessao,
    user: QuemLe,
    numero: Annotated[str, Query(max_length=60)],
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"  # vai o CPF do cliente
    pedido = await regras.achar_pedido(session, numero)
    if pedido is None:
        raise regras.recusa(
            "pedido_nao_encontrado", "Pedido não encontrado: confira o número.", 404
        )
    if not await regras.pedido_da_equipe(session, await _escopo(session, user), pedido):
        raise _outra_equipe()
    await regras.em_dia(session)
    linhas = await regras.do_pedido(session, pedido)
    m = await regras._mapas(session, linhas)
    itens = [regras.saida(r, m) for r in linhas]
    centros = await regras.centros_do_pedido(session, pedido)
    plataforma = regras.plataforma_de(pedido.marketplace, None, pedido.apelido)
    cliente = await regras.cliente_da_plataforma(session, plataforma)
    pode = _pode(user)
    # O CPF já preenchido: só vai para quem pode incluir e vê o Cliente em Pedidos.
    ve_o_cliente = pode["pode_editar"] and "cliente" not in acesso_colunas.ocultas(user, "pedidos")
    return {
        "pedido": {
            "numero": pedido.numero,
            "pedido": pedido.do_marketplace,
            "conta": pedido.apelido,
            "plataforma": plataforma,
            # De quem é a conta a RECEBER deste pedido; null = a plataforma não tem um Cliente no
            # cadastro e o reembolso positivo entra sem conta.
            "recebe_de": cliente.nome if cliente is not None else None,
            "documento_do_cliente": (
                await regras.documento_do_cliente(session, pedido) if ve_o_cliente else None
            ),
            "data": regras._dia(pedido.data),
        },
        "centros": [{"id": str(c.id), "nome": c.nome} for c in centros],
        "situacoes": _situacoes(),
        "itens": itens,
        "soma": round(sum(i["valor"] or 0 for i in itens), 2),
        **pode,
    }


@router.get("/reembolsos/fornecedores")
async def fornecedores(session: Sessao, _user: Quem) -> dict[str, Any]:
    """Só o que a janela precisa: o nome e se já tem os dados de pagamento (e o Tipo e o CPF/CNPJ
    do cadastro, para completar). A chave PIX e a conta do banco não saem daqui. M-1099
    (18/12/2026): os PARCEIROS ativos (sem papel); o já escolhido que ficou inativo a janela mantém
    (a recusa, se houver, é a do servidor ao gravar)."""
    linhas = (
        (await session.execute(select(FinanceiroAgente).where(FinanceiroAgente.ativo.is_(True))))
        .scalars()
        .all()
    )
    return {
        "fornecedores": [
            {
                "id": str(a.id),
                "nome": a.nome,
                "tipo_pessoa": a.tipo_pessoa,
                "documento": a.documento,
                "com_dados_de_pagamento": a.com_dados_de_pagamento,
            }
            for a in sorted(linhas, key=lambda a: regras.chave(a.nome))
        ]
    }


@router.post("/reembolsos", status_code=status.HTTP_201_CREATED)
async def incluir(
    body: IncluirIn,
    session: Sessao,
    user: QuemInclui,
    depois: BackgroundTasks,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    """15/12/2026: com a `conta`, a tela manda a chave do envio; o MESMO envio repetido (a resposta
    se perdeu no caminho) devolve o que já foi gravado e não lança a conta duas vezes."""
    escopo = await _escopo(session, user)
    if not escopo.unrestricted:
        pedido = await regras.achar_pedido(session, body.pedido)
        if pedido is not None and not await regras.pedido_da_equipe(session, escopo, pedido):
            raise _outra_equipe()
    if "situacao_id" not in body.model_fields_set:
        # Sem o campo: a tela nova sempre manda (até a "—", null); quem não manda é a aba aberta
        # antes da M-833 (com o "Tipo"), que precisa do F5.
        raise regras.recusa("situacao_obrigatoria", SITUACAO_OBRIGATORIA)
    dados: dict[str, Any] = {
        "numero": body.pedido,
        "situacao_id": body.situacao_id,
        "valor": body.valor,
        "observacoes": body.observacoes,
        "centro_custo_id": body.centro_custo_id,
        "user_id": user.id,
    }
    # A permissão, e não a cerca: quem não tem equipe de vendas não tem cerca, mas também não abre o
    # Pedidos inteiro.
    inteiro = erp_acesso.liberado(user)
    if body.conta is None:
        if not inteiro:
            raise regras.recusa("conta_obrigatoria", CONTA_OBRIGATORIA)
        r = await regras.incluir(session, **dados)
        item = await _um(session, r)
        if muda_a_conta(r):
            depois.add_task(_reler_a_margem, [r.pedido_interno])
        await session.commit()
        logger.info("reembolso_incluido", id=item["id"])
        return item
    if body.conta.agente_id is not None and not inteiro:
        # A lista de fornecedores é de quem abre o Pedidos inteiro: a equipe digita quem recebe.
        raise regras.recusa("fornecedor_so_digitado", "Digite os dados de quem recebe.", 403)
    envio: tuple[str, str] | None = None
    if idempotency_key is not None:
        corpo = [str(user.id), body.model_dump(mode="json")]
        envio = (
            financeiro_lancar.chave_da_tela(idempotency_key),
            financeiro_lancar.assinatura("reembolsos", corpo),
        )
    antes = await regras.ja_incluido(session, envio) if envio else None
    r, conta, agente = antes or await regras.incluir_com_conta(
        session, **dados, **body.conta.para_gerar(), envio=envio, inteiro=inteiro
    )
    if conta is not None and agente is not None:
        aviso = f"Reembolso incluído: {_aviso_da_conta(conta, agente)}"
    elif antes is not None:
        aviso = "Este reembolso já estava incluído, sem conta (não foi gerada ou foi estornada)."
    else:
        aviso = (
            "Reembolso incluído sem conta a receber: a plataforma deste pedido não está em"
            " Cadastros › Financeiro › Parceiro."
        )
    if antes is not None:
        anotar_itens([])  # o envio repetido não mudou nada: sem um 2º evento no Histórico
    item = await _um(session, r)
    if antes is None and muda_a_conta(r):
        depois.add_task(_reler_a_margem, [r.pedido_interno])
    await session.commit()
    logger.info(
        "reembolso_incluido",
        id=item["id"],
        conta=conta.tipo if conta else None,
        repetido=antes is not None,
    )
    return {**item, "aviso": aviso}


@router.post("/reembolsos/excluir-varios")
async def excluir_varios(
    body: LoteIn, session: Sessao, _user: Quem, depois: BackgroundTasks
) -> dict[str, Any]:
    mudados: set[str] = set()  # os pedidos que deixaram de ter o desconto

    async def conferir_um(id_: str) -> str:
        r = await regras._buscar(session, id_uuid(id_))
        return regras.TEXTO_DO_ESTADO[regras.estado(r, await regras._conta_de(session, r))]

    async def fazer_um(id_: str) -> None:
        if pedido := await regras.excluir(session, id_uuid(id_)):
            mudados.add(pedido)

    async def nomes(ids: list[str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for i in ids:
            try:
                r = await session.get(Reembolso, UUID(i))
            except ValueError:
                r = None
            if r is not None:
                out[i] = f"{r.pedido or 'pedido interno'} · {regras.brl(r.valor)}"
        return out

    resposta = await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, nomes=nomes, sessao=session
    )
    if mudados:
        depois.add_task(_reler_a_margem, mudados)
    return resposta


@router.delete("/reembolsos/{id_}", status_code=status.HTTP_204_NO_CONTENT)
async def estornar(id_: UUID, session: Sessao, user: QuemInclui, depois: BackgroundTasks) -> None:
    """O Estornar da janela "Reembolsos do pedido": apaga o reembolso NOVO ainda sem conta."""
    cerca = regras.clausula_da_equipe(await _escopo(session, user), user.id)
    if not await regras.na_cerca(session, id_, cerca):
        raise regras.recusa("nao_encontrado", "Reembolso não encontrado: atualize a lista.", 404)
    if pedido := await regras.excluir(session, id_, so_novo=True):
        depois.add_task(_reler_a_margem, [pedido])
    await session.commit()
    logger.info("reembolso_estornado", id=str(id_))


@router.post("/reembolsos/{id_}/conta", status_code=status.HTTP_201_CREATED)
async def gerar_conta(id_: UUID, body: ContaIn, session: Sessao, user: Quem) -> dict[str, Any]:
    r, conta, agente = await regras.gerar_conta(session, id_, user_id=user.id, **body.para_gerar())
    aviso = _aviso_da_conta(conta, agente)
    item = await _um(session, r)
    await session.commit()
    logger.info("reembolso_conta_gerada", id=str(id_), tipo=conta.tipo)
    return {"item": item, "aviso": aviso}


@router.delete("/reembolsos/{id_}/conta")
async def estornar_conta(id_: UUID, session: Sessao, _user: Quem) -> dict[str, Any]:
    r = await regras.estornar_conta(session, id_)
    item = await _um(session, r)
    await session.commit()
    logger.info("reembolso_conta_estornada", id=str(id_))
    return {"item": item}
