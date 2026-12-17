"""Pedidos › Pedidos: a devolução por peça (M-834, parte B de 8; a janela é a parte D, M-836).

`GET  /api/pedidos-venda/{numero}/devolucao` — a prévia da janela "Devolução do pedido N": as peças
(kit aberto, por unidade, código sem tag), custo, armazéns com Disponível, serviços do cadastro,
responsáveis e se pode salvar. O Pedidos inteiro ou Devoluções "ver" nos grupos
(`pedidos_consulta.ve_devolucao`).

`POST /api/pedidos-venda/{numero}/devolucao` — o Salvar, só com o pedido em Aguardando Devolução,
com a chave `Idempotency-Key` (2 cliques = 1 gravação). O Pedidos inteiro com a régua da M-836
(`troca.pode_escrever`) ou Devoluções "editar" nos grupos (`pedidos_consulta.faz_devolucao`).
Recusa: 409/422/503 com {"detail": {"code", "message"}} e nada gravado. Regras em
services/devolucao_pecas.py. Sem Bling.

17/12/2026 (Eduardo: "a thatcher precisa ver o botão iniciar, ela que vai fazer a devolução", "o
grupo dela no caso"): fora do Pedidos inteiro, o pedido tem que ser de loja da equipe da pessoa
(`_da_equipe`); a tag do estoque não corta a devolução (a decisão do mesmo dia). Fora: 404.
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_pedidos_ler
from app.models import BlingOrder, User
from app.services import acesso_colunas, erp_acesso, pedidos_consulta
from app.services import devolucao_pecas as dp

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

_NUMERO = re.compile(r"^[0-9]{1,20}$")
_CHAVE_MAX = 200


def _numero_valido(numero: str) -> str:
    numero = (numero or "").strip()
    if not _NUMERO.match(numero):
        raise HTTPException(
            422, detail={"code": "numero_invalido", "message": "Número do pedido inválido."}
        )
    return numero


def _http(e: dp.PecaRecusada) -> HTTPException:
    """A recusa; a da Entrada em dúvida leva `retomar` (a chave e o código) para a janela mandar
    de volta no Salvar seguinte (o mesmo do POST .../situacao)."""
    chave, sku = getattr(e, "duvida_chave", None), getattr(e, "duvida", None)
    if not (chave and sku):
        return HTTPException(e.status, detail={"code": e.code, "message": e.message})
    return HTTPException(
        e.status,
        detail={
            "code": e.code,
            "message": e.message,
            "retomar": {"chave": chave, "sku": sku},
        },
    )


def _sem_acesso() -> HTTPException:
    return HTTPException(403, detail={"code": "sem_permissao", "message": dp.MSG["sem_permissao"]})


async def _da_equipe(session: AsyncSession, user: User, numero: str) -> None:
    """Fora do Pedidos inteiro: o pedido (o mais novo com o número, como `dp._pedido`) tem que ser
    de loja da equipe da pessoa; senão 404, a mesma resposta do pedido que não existe. O número se
    repete entre anos e a janela lê as peças e as linhas salvas pelo número (`dp._pecas_vendidas`,
    `dp.linhas_do_pedido`): com outro pedido do mesmo número em loja de fora da equipe, 409 (a
    janela misturaria as peças dele); essa devolução fica com o administrador."""
    if erp_acesso.liberado(user):
        return
    from app.routers.estoque import _lojas_da_equipe

    lojas = await _lojas_da_equipe(session, user)
    if lojas is None:
        return
    linhas = (
        await session.execute(
            select(BlingOrder.loja)
            .where(BlingOrder.numero == numero, BlingOrder.bling_id.is_not(None))
            .order_by(BlingOrder.data.desc().nullslast())
        )
    ).all()
    if not linhas:
        return  # o serviço responde 404
    if str(linhas[0].loja or "") not in lojas:
        raise _http(dp.PecaRecusada(404, "pedido_nao_encontrado"))
    if any(str(r.loja or "") not in lojas for r in linhas[1:]):
        raise HTTPException(
            409,
            detail={
                "code": "numero_de_outra_equipe",
                "message": "Este número de pedido também é de um pedido de outra equipe. "
                "Peça ao administrador para fazer esta devolução.",
            },
        )


def _sem_o_cortado(user: User, previa: dict[str, Any]) -> dict[str, Any]:
    """O Total que o grupo da pessoa fecha na Pedidos não vem na prévia (como na lista)."""
    if erp_acesso.liberado(user):
        return previa
    if "total" in acesso_colunas.campos_cortados(user, pedidos_consulta.TABELA):
        return {**previa, "total": None}
    return previa


@router.get("/{numero}/devolucao")
async def previa(
    numero: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_pedidos_ler)],
) -> dict[str, Any]:
    numero = _numero_valido(numero)
    if not pedidos_consulta.ve_devolucao(user):
        raise _sem_acesso()
    await _da_equipe(session, user, numero)
    try:
        previa_ = await dp.previa(
            session,
            numero,
            pode=pedidos_consulta.faz_devolucao(user),
            eu=getattr(user, "id", None),
        )
    except dp.PecaRecusada as e:
        raise _http(e) from e
    return _sem_o_cortado(user, previa_)


@router.post("/{numero}/devolucao")
async def salvar(
    numero: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_pedidos_ler)],
    corpo: Annotated[dict, Body(...)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    numero = _numero_valido(numero)
    if not pedidos_consulta.faz_devolucao(user):
        raise _sem_acesso()
    await _da_equipe(session, user, numero)
    chave = (idempotency_key or "").strip()
    if not chave or len(chave) > _CHAVE_MAX or "|" in chave:
        raise HTTPException(422, detail={"code": "sem_chave", "message": dp.MSG["sem_chave"]})
    try:
        retomar = corpo.get("retomar") if isinstance(corpo.get("retomar"), dict) else None
        return await dp.salvar(session, numero, corpo, chave=chave, user=user, retomar=retomar)
    except dp.PecaRecusada as e:
        await session.rollback()  # solta a trava do pedido; nada gravado
        raise _http(e) from e
