"""Estoque (antigo Produtos 2) › painel de estoque › "Saída" (M-252, dono 02/12/2026) — só admin.

Saída manual de estoque, até o disponível, guardando quem lançou (do login) com data e hora. No
molde da entrada (routers/estoque_entradas.py); regras e o passo a passo em
`services/estoque_saida.py`.

  POST /api/estoque/saidas         {sku, quantidade, observacao} + Idempotency-Key (8 a 100,
                                   vista antes do resto). Resposta {id, sku, quantidade, estado,
                                   texto}; estado: ok | pendente | enviando | falhou |
                                   sem_confirmacao. Recusas (nada gravado): 422 idempotency_key,
                                   quantidade, observacao, kit, nao_simples, inativo, sem_bling,
                                   nao_encontrado, sem_disponivel; 409 idempotency_velha,
                                   idempotency_conflito; 503 bling_not_connected,
                                   saldo_indisponivel; 403 admin_only.
  GET  /api/estoque/saidas?sku=    últimas saídas (do produto), mais recente primeiro, com
                                   observacao, criado_em e criado_por.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import EstoqueSaida, User
from app.services import estoque_saida as svc

logger = structlog.get_logger()

router = APIRouter(prefix="/api/estoque/saidas", tags=["estoque"])

Admin = Annotated[User, Depends(require_admin)]
Sessao = Annotated[AsyncSession, Depends(get_session)]


class SaidaIn(BaseModel):
    # Tipos soltos de propósito: a Idempotency-Key é vista antes do resto, e cada recusa sai com
    # o código e o texto da saída (1,5, "1,5" e 100.001 → 422 `quantidade`).
    sku: Any = None
    quantidade: Any = None
    observacao: Any = None


class SaidaOut(BaseModel):
    id: UUID
    sku: str
    quantidade: int
    estado: str
    texto: str


class SaidaListaOut(SaidaOut):
    observacao: str | None
    criado_em: datetime
    criado_por: str | None


def _out(s: EstoqueSaida) -> SaidaOut:
    estado, texto = svc.situacao(s)
    return SaidaOut(id=s.id, sku=s.sku, quantidade=s.quantidade, estado=estado, texto=texto)


def _erro(code: str, message: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


async def _client(session: AsyncSession):
    from app.services.devolution_stock_return import _get_bling_client

    client = await _get_bling_client(session)
    if client is None:
        raise _erro("bling_not_connected", svc.SEM_CONEXAO, 503)
    return client


async def _recarregar(session: AsyncSession, saida_id: UUID) -> EstoqueSaida:
    return (
        await session.execute(
            select(EstoqueSaida)
            .where(EstoqueSaida.id == saida_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


@router.post("", response_model=SaidaOut)
async def lancar(
    body: SaidaIn,
    session: Sessao,
    user: Admin,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SaidaOut:
    chave = (idempotency_key or "").strip()
    if not (8 <= len(chave) <= 100):
        raise _erro("idempotency_key", svc.TEXTO_CHAVE)
    sku = body.sku if isinstance(body.sku, str) else ""
    # A tela repetiu o POST (clique duplo, rede): a mesma saída, sem lançar nem reler o saldo.
    # Chave de saída criada há mais de 15 min, ou com outro pedido: 409, nada lançado.
    existente = await svc.por_idem(session, chave)
    if existente is not None:
        try:
            svc.conferir_repeticao(existente, sku, body.quantidade)
        except svc.SaidaInvalidaError as exc:
            raise _erro(exc.code, exc.message, exc.status) from exc
        return _out(existente)
    if svc.quantidade_valida(body.quantidade) is None:
        raise _erro("quantidade", svc.TEXTO_QUANTIDADE)
    obs = body.observacao
    if obs is not None and not isinstance(obs, str):
        raise _erro("observacao", svc.TEXTO_OBSERVACAO)
    if len((obs or "").strip()) > svc.MAX_OBSERVACAO:
        raise _erro("observacao", svc.TEXTO_OBSERVACAO)
    client = await _client(session)
    try:
        s, nova = await svc.criar(
            session,
            client,
            idem_key=chave,
            # Quem lançou vem SEMPRE do login, nunca do corpo.
            user_id=user.id,
            user_nome=(user.name or "").strip() or user.email,
            sku=sku,
            quantidade=body.quantidade,
            observacao=obs,
        )
    except svc.SaidaInvalidaError as exc:
        await session.rollback()
        raise _erro(exc.code, exc.message, exc.status) from exc
    if nova:
        logger.info(
            "estoque_saida_criada",
            numero=s.numero,
            user=str(user.id),
            sku=s.sku,
            qtd=s.quantidade,
        )
        await svc.executar(client, s.id)
    return _out(await _recarregar(session, s.id))


@router.get("", response_model=list[SaidaListaOut])
async def listar(
    session: Sessao,
    _u: Admin,
    sku: Annotated[str | None, Query(max_length=80)] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SaidaListaOut]:
    q = select(EstoqueSaida)
    if sku and sku.strip():
        q = q.where(func.lower(EstoqueSaida.sku) == svc.norm(sku))
    rows = (
        (await session.execute(q.order_by(EstoqueSaida.created_at.desc()).limit(limite)))
        .scalars()
        .all()
    )
    out = []
    for s in rows:
        estado, texto = svc.situacao(s)
        out.append(
            SaidaListaOut(
                id=s.id,
                sku=s.sku,
                quantidade=s.quantidade,
                estado=estado,
                texto=texto,
                observacao=s.observacao,
                criado_em=s.created_at,
                criado_por=s.criado_por_nome,
            )
        )
    return out
