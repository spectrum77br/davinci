"""M-971 (Prévia 171, 16/12/2026): Cadastros › Financeiro › Cliente modelo e Fornecedor modelo.
M-1100 (Financeiro passo 3, 18/12/2026, prévias 189/190): um cadastro só, o PARCEIRO MODELO.

/api/financeiro/parceiro-modelos (`router_parceiro`), só administrador (require_admin):
- GET: A–Z (sem diferenciar maiúscula), cada um com quantos parceiros usam e a Categoria sugerida
  (o id e o nome com o grupo, "Compras › IMPORTADO");
- POST {nome, categoria_id?}; PATCH /{id} {nome, categoria_id?} (a categoria só muda se vier);
  DELETE /{id}; POST /excluir-varios (a lixeira da M-550, com o "só conferir").
- Nome repetido: 409 "Já existe uma categoria de parceiro com este nome." (na tabela inteira;
  M-1117).
- Categoria escolhida: existe e está ATIVA (senão 422 "Categoria não encontrada."); a já gravada que
  foi desativada depois continua aparecendo e não é recusada no editar.
- Excluir (um ou na lixeira) o modelo em uso é recusado com o motivo ("Em uso em 3 parceiros.");
  sem uso, APAGA de vez.

As rotas antigas /api/financeiro/agente-modelos/{papel} (`router`) ficam, SEM prazo
(compatibilidade), e respondem como as novas, sem filtrar pelo papel. Prefixos próprios, fora de
/api/financeiro/agentes e /api/financeiro/parceiros (o Histórico casa por trecho inteiro do
caminho). O Histórico grava pelo gatilho da migration 0675 ("Cadastros › Financeiro › Parceiro
modelo", historico/nomes.py).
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
router_parceiro = APIRouter(prefix="/api/financeiro/parceiro-modelos", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]


def _repetido() -> HTTPException:
    return regras.recusa("modelo_repetido", regras.MSG_MODELO_REPETIDO, 409)


async def _saida(
    session: AsyncSession, modelos: list[FinanceiroAgenteModelo], usos: dict[UUID, int]
) -> list[ModeloOut]:
    nomes = await regras.categorias_com_grupo(
        session, {m.categoria_id for m in modelos if m.categoria_id is not None}
    )
    saida = []
    for m in modelos:
        out = ModeloOut.model_validate(m)
        out.usos = usos.get(m.id, 0)
        out.categoria_nome = nomes.get(m.categoria_id) if m.categoria_id is not None else None
        saida.append(out)
    return saida


async def _modelo(
    session: AsyncSession, modelo_id: UUID, *, travar: bool = False
) -> FinanceiroAgenteModelo:
    m = await session.get(FinanceiroAgenteModelo, modelo_id, with_for_update=travar or None)
    if m is None:
        raise regras.recusa("modelo_nao_encontrado", regras.MSG_MODELO_NAO_ENCONTRADO, 404)
    return m


async def _ja_existe(session: AsyncSession, nome: str, *, menos: UUID | None = None) -> bool:
    q = select(FinanceiroAgenteModelo.id).where(
        func.lower(FinanceiroAgenteModelo.nome) == nome.lower()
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


async def listar(session: AsyncSession) -> list[ModeloOut]:
    """Os modelos em A–Z (sem diferenciar maiúscula), com quantos parceiros usam cada um."""
    usos = await regras.usos_por_modelo(session)
    modelos = (
        await session.scalars(
            select(FinanceiroAgenteModelo).order_by(
                func.lower(FinanceiroAgenteModelo.nome), FinanceiroAgenteModelo.id
            )
        )
    ).all()
    return await _saida(session, list(modelos), usos)


async def incluir(session: AsyncSession, body: ModeloIn) -> ModeloOut:
    if await _ja_existe(session, body.nome):
        raise _repetido()
    await regras.conferir_categoria(session, body.categoria_id)
    m = FinanceiroAgenteModelo(nome=body.nome, categoria_id=body.categoria_id)
    session.add(m)
    await _gravar(session)
    await session.refresh(m)
    logger.info("financeiro_agente_modelo_incluido", id=str(m.id))
    return (await _saida(session, [m], {}))[0]


async def editar(session: AsyncSession, modelo_id: UUID, body: ModeloIn) -> ModeloOut:
    m = await _modelo(session, modelo_id, travar=True)
    if await _ja_existe(session, body.nome, menos=m.id):
        raise _repetido()
    if m.nome != body.nome:
        m.nome = body.nome
    # A categoria só muda se veio; a já gravada (mesmo desativada depois) não é conferida de novo.
    if "categoria_id" in body.model_fields_set and body.categoria_id != m.categoria_id:
        await regras.conferir_categoria(session, body.categoria_id)
        m.categoria_id = body.categoria_id
    await _gravar(session)
    await session.refresh(m)
    return (await _saida(session, [m], {m.id: await regras.usos_do_modelo(session, m.id)}))[0]


async def _remover(session: AsyncSession, modelo_id: UUID) -> None:
    """Apaga de vez o modelo sem uso; o usado é recusado ("Em uso em 3 parceiros.")."""
    m = await _modelo(session, modelo_id, travar=True)
    n = await regras.usos_do_modelo(session, m.id)
    if n:
        raise regras.recusa("modelo_em_uso", regras.frase_uso_do_modelo(n), 409)
    await session.delete(m)
    try:
        await session.flush()
    except IntegrityError as e:
        # Alguém escolheu o modelo entre a conferência e o apagar: a chave (RESTRICT) segura.
        await session.rollback()
        n = await regras.usos_do_modelo(session, modelo_id)
        raise regras.recusa("modelo_em_uso", regras.frase_uso_do_modelo(max(n, 1)), 409) from e
    logger.info("financeiro_agente_modelo_excluido", id=str(modelo_id))


async def excluir(session: AsyncSession, modelo_id: UUID) -> Response:
    await _remover(session, modelo_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def excluir_lote(session: AsyncSession, body: LoteIn) -> dict:
    """A lixeira (um ou vários): cada modelo sem uso é apagado de vez; o usado é recusado com o
    motivo. Com `so_conferir`, a janela mostra antes o uso de cada um ("em uso em 3 parceiros")."""

    async def conferir_um(id_: str) -> str:
        m = await _modelo(session, id_uuid(id_))
        return regras.texto_uso_do_modelo(await regras.usos_do_modelo(session, m.id))

    async def fazer_um(id_: str) -> None:
        await _remover(session, id_uuid(id_))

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
            FinanceiroAgenteModelo.id.in_(list(uids))
        )
        return {uids[i]: n for i, n in (await session.execute(q)).all()}

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, nomes=nomes, sessao=session
    )


# ─────────────── M-1100: /api/financeiro/parceiro-modelos ───────────────


@router_parceiro.get("", response_model=list[ModeloOut])
async def listar_parceiro_modelos(session: Sessao, _admin: Admin) -> list[ModeloOut]:
    return await listar(session)


@router_parceiro.post("", response_model=ModeloOut, status_code=status.HTTP_201_CREATED)
async def incluir_parceiro_modelo(body: ModeloIn, session: Sessao, _admin: Admin) -> ModeloOut:
    return await incluir(session, body)


@router_parceiro.patch("/{modelo_id}", response_model=ModeloOut)
async def editar_parceiro_modelo(
    modelo_id: UUID, body: ModeloIn, session: Sessao, _admin: Admin
) -> ModeloOut:
    return await editar(session, modelo_id, body)


@router_parceiro.delete("/{modelo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_parceiro_modelo(modelo_id: UUID, session: Sessao, _admin: Admin) -> Response:
    return await excluir(session, modelo_id)


@router_parceiro.post("/excluir-varios")
async def excluir_varios_parceiro_modelos(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    return await excluir_lote(session, body)


# ─────────── as antigas: /api/financeiro/agente-modelos/{papel} (sem filtrar o papel) ───────────


@router.get("/{papel}", response_model=list[ModeloOut])
async def listar_modelos(papel: Papel, session: Sessao, _admin: Admin) -> list[ModeloOut]:
    return await listar(session)


@router.post("/{papel}", response_model=ModeloOut, status_code=status.HTTP_201_CREATED)
async def incluir_modelo(papel: Papel, body: ModeloIn, session: Sessao, _admin: Admin) -> ModeloOut:
    return await incluir(session, body)


@router.patch("/{papel}/{modelo_id}", response_model=ModeloOut)
async def renomear_modelo(
    papel: Papel, modelo_id: UUID, body: ModeloIn, session: Sessao, _admin: Admin
) -> ModeloOut:
    return await editar(session, modelo_id, body)


@router.delete("/{papel}/{modelo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_modelo(papel: Papel, modelo_id: UUID, session: Sessao, _admin: Admin) -> Response:
    return await excluir(session, modelo_id)


@router.post("/{papel}/excluir-varios")
async def excluir_varios_modelos(
    papel: Papel, body: LoteIn, session: Sessao, _admin: Admin
) -> dict:
    return await excluir_lote(session, body)
