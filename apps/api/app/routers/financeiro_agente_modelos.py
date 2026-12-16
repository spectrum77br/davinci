"""M-971 (Prévia 171, 16/12/2026): Cadastros › Financeiro › Cliente modelo e Fornecedor modelo.

/api/financeiro/agente-modelos/cliente e …/fornecedor: os dois cadastros são iguais (uma tabela,
`financeiro_agente_modelos`, separada pelo papel). Prefixo próprio, fora de
/api/financeiro/agentes (o Histórico casa por trecho inteiro do caminho).

Iguais às da Marketing › Tipos (routers/marketing_insumos.router_tipos, M-788):
- GET: A–Z (sem diferenciar maiúscula), cada um com quantos clientes/fornecedores do papel usam;
- POST {nome}; PATCH /{id} {nome}; DELETE /{id}; POST /excluir-varios (a lixeira, M-550).
- Nome repetido no mesmo papel: 409 "Já existe um modelo com este nome." (o mesmo nome no Cliente e
  no Fornecedor pode).
- Excluir (um ou na lixeira) o modelo em uso é recusado com o motivo ("Em uso em 3 clientes.");
  sem uso, APAGA de vez.

Quem vê e mexe: só administrador (require_admin), como o resto de Cadastros › Financeiro. O
Histórico grava pelo gatilho da migration 0675 ("Cadastros › Financeiro › Cliente modelo" / "›
Fornecedor modelo", historico/nomes.py).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin
from app.models import User
from app.models.financeiro_contas import FinanceiroAgenteModelo
from app.schemas.financeiro_agentes import ModeloIn, ModeloOut, Papel
from app.services import financeiro_agentes as regras
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

logger = structlog.get_logger()
router = APIRouter(prefix="/api/financeiro/agente-modelos", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]


def _repetido() -> HTTPException:
    return regras.recusa("modelo_repetido", regras.MSG_MODELO_REPETIDO, 409)


def _modelo_out(m: FinanceiroAgenteModelo, usos: int = 0) -> ModeloOut:
    out = ModeloOut.model_validate(m)
    out.usos = usos
    return out


async def _modelo(
    session: AsyncSession, papel: str, modelo_id: UUID, *, travar: bool = False
) -> FinanceiroAgenteModelo:
    m = await session.get(FinanceiroAgenteModelo, modelo_id, with_for_update=travar or None)
    if m is None or m.papel != papel:
        raise regras.recusa("modelo_nao_encontrado", regras.MSG_MODELO_NAO_ENCONTRADO, 404)
    return m


async def _ja_existe(
    session: AsyncSession, papel: str, nome: str, *, menos: UUID | None = None
) -> bool:
    q = select(FinanceiroAgenteModelo.id).where(
        FinanceiroAgenteModelo.papel == papel,
        func.lower(FinanceiroAgenteModelo.nome) == nome.lower(),
    )
    if menos is not None:
        q = q.where(FinanceiroAgenteModelo.id != menos)
    return (await session.execute(q.limit(1))).scalar_one_or_none() is not None


async def _gravar(session: AsyncSession) -> None:
    """Commit; dois salvamentos ao mesmo tempo com o mesmo nome: o índice único barra o segundo e
    a resposta é a mesma recusa (409), em vez de erro 500."""
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if not is_unique_violation(e):
            raise
        raise _repetido() from e


@router.get("/{papel}", response_model=list[ModeloOut])
async def listar_modelos(papel: Papel, session: Sessao, _admin: Admin) -> list[ModeloOut]:
    """Os modelos do papel em A–Z (sem diferenciar maiúscula), com quantos usam cada um."""
    usos = await regras.usos_por_modelo(session, papel)
    modelos = (
        await session.scalars(
            select(FinanceiroAgenteModelo)
            .where(FinanceiroAgenteModelo.papel == papel)
            .order_by(func.lower(FinanceiroAgenteModelo.nome), FinanceiroAgenteModelo.id)
        )
    ).all()
    return [_modelo_out(m, usos.get(m.id, 0)) for m in modelos]


@router.post("/{papel}", response_model=ModeloOut, status_code=status.HTTP_201_CREATED)
async def incluir_modelo(papel: Papel, body: ModeloIn, session: Sessao, _admin: Admin) -> ModeloOut:
    if await _ja_existe(session, papel, body.nome):
        raise _repetido()
    m = FinanceiroAgenteModelo(papel=papel, nome=body.nome)
    session.add(m)
    await _gravar(session)
    await session.refresh(m)
    logger.info("financeiro_agente_modelo_incluido", id=str(m.id), papel=papel)
    return _modelo_out(m)


@router.patch("/{papel}/{modelo_id}", response_model=ModeloOut)
async def renomear_modelo(
    papel: Papel, modelo_id: UUID, body: ModeloIn, session: Sessao, _admin: Admin
) -> ModeloOut:
    m = await _modelo(session, papel, modelo_id, travar=True)
    if await _ja_existe(session, papel, body.nome, menos=m.id):
        raise _repetido()
    if m.nome != body.nome:
        m.nome = body.nome
    await _gravar(session)
    await session.refresh(m)
    return _modelo_out(m, await regras.usos_do_modelo(session, m.id))


async def _remover(session: AsyncSession, papel: str, modelo_id: UUID) -> None:
    """Apaga de vez o modelo sem uso; o usado é recusado ("Em uso em 3 clientes.")."""
    m = await _modelo(session, papel, modelo_id, travar=True)
    n = await regras.usos_do_modelo(session, m.id)
    if n:
        raise regras.recusa("modelo_em_uso", regras.frase_uso_do_modelo(papel, n), 409)
    await session.delete(m)
    try:
        await session.flush()
    except IntegrityError as e:
        # Alguém escolheu o modelo entre a conferência e o apagar: a chave (RESTRICT) segura.
        await session.rollback()
        n = await regras.usos_do_modelo(session, modelo_id)
        raise regras.recusa(
            "modelo_em_uso", regras.frase_uso_do_modelo(papel, max(n, 1)), 409
        ) from e
    logger.info("financeiro_agente_modelo_excluido", id=str(modelo_id), papel=papel)


@router.delete("/{papel}/{modelo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_modelo(papel: Papel, modelo_id: UUID, session: Sessao, _admin: Admin) -> Response:
    await _remover(session, papel, modelo_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{papel}/excluir-varios")
async def excluir_varios_modelos(
    papel: Papel, body: LoteIn, session: Sessao, _admin: Admin
) -> dict:
    """A lixeira (um ou vários): cada modelo sem uso é apagado de vez; o usado é recusado com o
    motivo. Com `so_conferir`, a janela mostra antes o uso de cada um ("em uso em 3 clientes")."""

    async def conferir_um(id_: str) -> str:
        m = await _modelo(session, papel, id_uuid(id_))
        return regras.texto_uso_do_modelo(papel, await regras.usos_do_modelo(session, m.id))

    async def fazer_um(id_: str) -> None:
        await _remover(session, papel, id_uuid(id_))

    async def nomes(ids: list[str]) -> dict[str, str]:
        uids: dict[UUID, str] = {}
        for i in ids:
            try:
                uids[UUID(str(i))] = i
            except (ValueError, TypeError, AttributeError):
                continue
        if not uids:
            return {}
        q = select(FinanceiroAgenteModelo.id, FinanceiroAgenteModelo.nome).where(
            FinanceiroAgenteModelo.id.in_(list(uids)), FinanceiroAgenteModelo.papel == papel
        )
        return {uids[i]: n for i, n in (await session.execute(q)).all()}

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, nomes=nomes, sessao=session
    )
