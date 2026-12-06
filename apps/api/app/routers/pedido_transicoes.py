"""Cadastros › Pedidos transições (M-172): o quadro de transições de situação dos pedidos.

Arquivo da frente SIT (o esqueleto e o registro em app/main.py vieram da BASE, para as frentes
não mexerem juntas no main.py). Contrato: ~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md
§SIT-1 — rotas, permissões e o JSON exato. Tabela: models/pedido_situacao.PedidoTransicao
(migration 0532); regras em services/pedido_transicoes.

- Ver (GET da lista e das situações): `cadastro_produtos` view — a mesma da Categoria de venda e
  das outras sub-abas de produtos de Cadastros.
- As caixinhas, na ordem da tela (M-543): `estornar_contas`, `lancar_contas`, `estornar_estoque`,
  `lancar_estoque`, `retornar_reserva`, `lancar_reserva`; e o Status `ativa`. No POST e no PUT,
  caixinha ausente (ou nula) = desmarcada; Status ausente = Ativa. EXCEÇÃO (M-543): no PUT, as
  três novas (`lancar_contas`, `retornar_reserva`, `lancar_reserva`) AUSENTES do corpo ficam como
  a linha já tem — a tela de antes da M-543 (aba aberta sem recarregar) não as manda e, ao salvar
  só o Status, apagaria as caixinhas de reserva que a regra do Reservado (M-544) lê. Nula, no PUT,
  continua desmarcada.
- Criar, editar e excluir: só administrador. A mudança entra sozinha no Sistema › Histórico (a
  tabela tem o gatilho; quem clicou marca a transação pelo login).
- Em paralelo ao Bling: o quadro não recusa troca nem executa ação nenhuma.

Erros: `{"detail": {"code", "message"}}` (o `message` é a frase da tela, sem citar o Bling).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin, require_permission
from app.models import User, UserRole
from app.services import pedido_transicoes as svc

router = APIRouter(prefix="/api/pedido-transicoes", tags=["cadastros"])

_ver = require_permission("cadastro_produtos", "view")


class TransicaoIn(BaseModel):
    """Campos ausentes (ou nulos): ações desmarcadas e Status Ativa (no PUT, as três da M-543
    ausentes ficam como estão: `dados(manter_ausentes=True)`)."""

    origem_id: int | None = None
    destino_id: int | None = None
    estornar_contas: bool | None = None
    lancar_contas: bool | None = None  # M-543
    estornar_estoque: bool | None = None
    lancar_estoque: bool | None = None
    retornar_reserva: bool | None = None  # M-543
    lancar_reserva: bool | None = None  # M-543
    ativa: bool | None = None

    def dados(self, *, manter_ausentes: bool = False) -> svc.Dados:
        """`manter_ausentes` (só o PUT): as três da M-543 que não vieram no corpo vão como None =
        o serviço deixa o valor que a linha já tem."""

        def nova(campo: str) -> bool | None:
            if manter_ausentes and campo not in self.model_fields_set:
                return None
            return bool(getattr(self, campo))

        return svc.Dados(
            origem_id=self.origem_id,
            destino_id=self.destino_id,
            estornar_contas=bool(self.estornar_contas),
            lancar_contas=nova("lancar_contas"),
            estornar_estoque=bool(self.estornar_estoque),
            lancar_estoque=bool(self.lancar_estoque),
            retornar_reserva=nova("retornar_reserva"),
            lancar_reserva=nova("lancar_reserva"),
            ativa=True if self.ativa is None else bool(self.ativa),
        )


def _erro(e: svc.TransicaoRecusada) -> HTTPException:
    return HTTPException(e.status, detail={"code": e.code, "message": e.message})


def _repetida() -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        detail={"code": "transicao_repetida", "message": svc.MSG_REPETIDA},
    )


@router.get("")
async def listar(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ver)],
) -> dict:
    return {
        "transicoes": await svc.listar(session),
        "pode_editar": user.role == UserRole.ADMIN,
    }


@router.get("/situacoes")
async def situacoes(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_ver)],
) -> dict:
    return {"situacoes": await svc.situacoes_ativas(session)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def criar(
    body: TransicaoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> dict:
    try:
        t = await svc.criar(session, body.dados(), por=user.id)
        await session.commit()
    except svc.TransicaoRecusada as e:
        await session.rollback()
        raise _erro(e) from e
    except IntegrityError as e:  # a corrida: outro salvou o mesmo par no meio
        await session.rollback()
        if is_unique_violation(e):
            raise _repetida() from e
        raise
    return await svc.uma(session, t.id)


@router.put("/{transicao_id}")
async def editar(
    transicao_id: UUID,
    body: TransicaoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> dict:
    try:
        await svc.editar(session, transicao_id, body.dados(manter_ausentes=True), por=user.id)
        await session.commit()
    except svc.TransicaoRecusada as e:
        await session.rollback()
        raise _erro(e) from e
    except IntegrityError as e:
        await session.rollback()
        if is_unique_violation(e):
            raise _repetida() from e
        raise
    return await svc.uma(session, transicao_id)


@router.delete("/{transicao_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(
    transicao_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_admin)],
) -> Response:
    try:
        await svc.excluir(session, transicao_id)
        await session.commit()
    except svc.TransicaoRecusada as e:
        await session.rollback()
        raise _erro(e) from e
    return Response(status_code=status.HTTP_204_NO_CONTENT)
