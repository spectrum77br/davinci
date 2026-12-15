"""Pedidos 2 › resumo do pedido: o Frete da plataforma (M-179 item 8).

O frete é o `venda_frete` da Conciliação (`conciliacao_pedidos`, pelo `pedido_bling`), que mora
no banco do DaVinci: a tela do ERP o lê aqui com o login da pessoa, como o Produtos 2 lê o
/api/produto-regras/lista, e junta ao resumo que o ERP monta (detalhe da venda + composições dos
kits). Só leitura; a Conciliação e o cálculo do frete não mudam.

Arquivo da frente P2SRV (o esqueleto e o registro em app/main.py vieram da BASE). Contrato:
~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md §P2SRV-4 — GET /{numero}/frete, para
quem vê o Pedidos 2 (`deps/erp.require_erp_pedidos`).
"""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_erp_pedidos
from app.models import ConciliacaoPedido, User

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

# O número do pedido no sistema (`bling_orders.numero`): só dígitos, como as outras rotas da leva.
NUMERO = re.compile(r"[0-9]{1,20}")


def numero_valido(numero: str) -> str:
    if not NUMERO.fullmatch(numero or ""):
        raise HTTPException(
            422, detail={"code": "numero_invalido", "message": "Número do pedido inválido."}
        )
    return numero


async def frete_da_conciliacao(session: AsyncSession, numero: str) -> float | None:
    """O Frete da plataforma do pedido (o `venda_frete` da Conciliação), em reais; None sem linha ou
    sem cálculo. Um pedido em duas contas (não acontece hoje: 0 em 29/11/2026) usa a linha com
    frete calculado, a mais recente. Quem lê: a rota daqui e a ficha da Caixa do Atendimento
    (services/atendimento/ficha_pedido.py, M-882)."""
    frete = (
        await session.execute(
            select(ConciliacaoPedido.venda_frete)
            .where(ConciliacaoPedido.pedido_bling == numero)
            .order_by(
                ConciliacaoPedido.venda_frete.is_(None),
                ConciliacaoPedido.updated_at.desc(),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    return None if frete is None else float(frete)


@router.get("/{numero}/frete")
async def frete_da_plataforma(
    numero: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_erp_pedidos)],
) -> dict:
    """`{"numero": "310854", "frete_plataforma": 135.75}`; sem linha na Conciliação ou sem cálculo,
    `null` (a tela mostra "—")."""
    numero = numero_valido(numero)
    return {"numero": numero, "frete_plataforma": await frete_da_conciliacao(session, numero)}
