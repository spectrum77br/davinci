"""Pedidos › Pedidos: a devolução por peça (M-834, parte B de 8; a janela é a parte D, M-836).

`GET  /api/pedidos-venda/{numero}/devolucao` — a prévia da janela "Devolução do pedido N": as peças
(kit aberto, por unidade, código sem tag), custo, armazéns com Disponível, serviços do cadastro,
responsáveis e se pode salvar. Quem vê a Pedidos (`require_erp_pedidos`).

`POST /api/pedidos-venda/{numero}/devolucao` — o Salvar, só com o pedido em Aguardando Devolução,
com a chave `Idempotency-Key` (2 cliques = 1 gravação). Quem pode mudar a situação do pedido
(`troca.pode_escrever`, a mesma régua do POST .../situacao). Recusa: 409/422/503 com
{"detail": {"code", "message"}} e nada gravado. Regras em services/devolucao_pecas.py. Sem Bling.
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_erp_pedidos
from app.models import User
from app.services import devolucao_pecas as dp
from app.services.atendimento import troca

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
            "message": f"{e.message.rstrip()} {_SALVE_DE_NOVO}",
            "retomar": {"chave": chave, "sku": sku},
        },
    )


_SALVE_DE_NOVO = "Pode salvar de novo nesta janela: a entrada em dúvida não entra duas vezes."


@router.get("/{numero}/devolucao")
async def previa(
    numero: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_erp_pedidos)],
) -> dict[str, Any]:
    numero = _numero_valido(numero)
    try:
        return await dp.previa(
            session, numero, pode=troca.pode_escrever(user), eu=getattr(user, "id", None)
        )
    except dp.PecaRecusada as e:
        raise _http(e) from e


@router.post("/{numero}/devolucao")
async def salvar(
    numero: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_erp_pedidos)],
    corpo: Annotated[dict, Body(...)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    numero = _numero_valido(numero)
    if not troca.pode_escrever(user):
        raise HTTPException(
            403, detail={"code": "sem_permissao", "message": dp.MSG["sem_permissao"]}
        )
    chave = (idempotency_key or "").strip()
    if not chave or len(chave) > _CHAVE_MAX or "|" in chave:
        raise HTTPException(422, detail={"code": "sem_chave", "message": dp.MSG["sem_chave"]})
    try:
        retomar = corpo.get("retomar") if isinstance(corpo.get("retomar"), dict) else None
        return await dp.salvar(session, numero, corpo, chave=chave, user=user, retomar=retomar)
    except dp.PecaRecusada as e:
        await session.rollback()  # solta a trava do pedido; nada gravado
        raise _http(e) from e
