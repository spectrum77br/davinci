"""Pedidos 2 › Situações do pedido (M-173 item 7): o histórico de situação pelo número do pedido.

Arquivo da frente SIT (o esqueleto e o registro em app/main.py vieram da BASE). Contrato:
~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md §SIT-2.

`GET /api/pedidos-venda/{numero}/situacoes` — o `numero` é o "Número" do Pedidos 2 (o número
do pedido no sistema, `bling_orders.numero`); a tela do ERP chama com o login da pessoa. Quem
pode: quem vê o Pedidos 2 (`deps/erp.require_erp_pedidos`). Da mais nova para a mais antiga: data
e hora de Brasília, de e para (id e nome), usuário, observação e `fora_da_tabela` (vai na
resposta; a tela não mostra). Número sem trocas (ou que não existe) = lista vazia — o histórico
começa no dia em que for ao ar. Só leitura.

30/11/2026 (pedido do dono): a situação também MUDA por aqui. O GET passou a dizer `situacao`
(a do espelho), `destinos` (para onde pode ir, do quadro de Cadastros › Pedidos transições),
`pode_mudar` e `motivo`. `POST /api/pedidos-venda/{numero}/situacao` {"de", "para", "observacao"}
faz a troca (regras em `services/pedido_situacao_manual.py`): quem pode é quem pode alterar o
produto; recusa → 409 {"detail": {"code", "message"}} com nada mudado.

M-304 (02/12/2026): com a chave da DUIMP ou do NCM em "ativo", o destino de seguir em frente do
pedido sem DUIMP ou sem NCM no produto vem no GET com `bloqueado: true`, `motivo_bloqueio` (a
frase) e `produto_bloqueio` (o 1º código); o POST para ele recusa com 409 `falta_duimp_ncm` e a
mesma frase, sem chamar nada fora e sem gravar. Chaves desligadas ou em "observar": como antes.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_erp_pedidos
from app.models import User
from app.services import pedido_alteracoes
from app.services import pedido_situacao_historico as historico
from app.services import pedido_situacao_manual as manual
from app.services.atendimento import troca

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

_NUMERO = re.compile(r"^[0-9]{1,20}$")


@router.get("/{numero}/situacoes")
async def situacoes_do_pedido(
    numero: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_erp_pedidos)],
) -> dict:
    numero = _numero_valido(numero)
    return {
        "numero": numero,
        "trocas": await historico.listar_por_numero(session, numero),
        **await manual.consultar(session, numero, pode=troca.pode_escrever(user)),
    }


def _numero_valido(numero: str) -> str:
    numero = (numero or "").strip()
    if not _NUMERO.match(numero):
        raise HTTPException(
            422, detail={"code": "numero_invalido", "message": "Número do pedido inválido."}
        )
    return numero


class MudarSituacaoIn(BaseModel):
    de: int = Field(..., ge=1)
    para: int = Field(..., ge=1)
    observacao: str | None = Field(None, max_length=2000)


@router.post("/{numero}/situacao")
async def mudar_situacao(
    numero: str,
    body: MudarSituacaoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_erp_pedidos)],
) -> dict:
    numero = _numero_valido(numero)
    if not troca.pode_escrever(user):
        raise HTTPException(
            403, detail={"code": "sem_permissao", "message": manual.TEXTOS["sem_permissao"]}
        )
    # Antes do serviço: a recusa faz rollback e expira o usuário (a mesma sessão da autenticação).
    usuario_id, usuario_nome = user.id, pedido_alteracoes.nome_de_quem(user)
    try:
        await manual.mudar(
            session,
            numero=numero,
            de=body.de,
            para=body.para,
            observacao=body.observacao,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )
    except manual.MudancaRecusada as e:
        await session.rollback()  # solta o lock do pedido
        raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from e
    return {
        "numero": numero,
        "trocas": await historico.listar_por_numero(session, numero),
        **await manual.consultar(session, numero, pode=True),
    }
