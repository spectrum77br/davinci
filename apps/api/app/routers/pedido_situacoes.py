"""Pedidos 2 › Situações do pedido (M-173 item 7): o histórico de situação pelo número do pedido.

Arquivo da frente SIT (o esqueleto e o registro em app/main.py vieram da BASE). Contrato:
~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md §SIT-2.

`GET /api/pedidos-venda/{numero}/situacoes` — o `numero` é o "Número" do Pedidos 2 (o número
do pedido no sistema, `bling_orders.numero`); a tela do ERP chama com o login da pessoa. Quem
pode: quem vê o Pedidos 2 (`deps/erp.require_erp_pedidos`). Da mais nova para a mais antiga: data
e hora de Brasília, de e para (id e nome), usuário, observação e `fora_da_tabela` (vai na
resposta; a tela não mostra). Número sem trocas (ou que não existe) = lista vazia — o histórico
começa no dia em que for ao ar. Só leitura.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_erp_pedidos
from app.models import User
from app.services import pedido_situacao_historico as historico

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

_NUMERO = re.compile(r"^[0-9]{1,20}$")


@router.get("/{numero}/situacoes")
async def situacoes_do_pedido(
    numero: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_erp_pedidos)],
) -> dict:
    numero = (numero or "").strip()
    if not _NUMERO.match(numero):
        raise HTTPException(
            422, detail={"code": "numero_invalido", "message": "Número do pedido inválido."}
        )
    return {"numero": numero, "trocas": await historico.listar_por_numero(session, numero)}
