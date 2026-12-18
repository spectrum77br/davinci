"""M-1093 (Financeiro fase 2, prévia 188 aprovada pelo dono em 17/12/2026): Cadastros › Financeiro
› Categoria, a categoria financeira.

/api/financeiro/categorias:
- GET: todas, A–Z pelo nome, com o nome do grupo (`grupo`) e quantas há dentro (`filhas`);
- POST {nome, parent_id?, tipo, ativa?}; PATCH /{id} (só o que veio); DELETE /{id};
  POST /excluir-varios (a lixeira, a peça da M-550, com o "só conferir").
- Grupo = categoria sem grupo (um nível só); nome único dentro do mesmo grupo (409).
- Excluir só quando nada usa a categoria; o que não pode sair (o grupo com categorias dentro, a
  Categoria sugerida de um Parceiro modelo e, desde a M-1101, a usada numa conta a pagar/receber)
  é recusado com o motivo, e a tela oferece desativar. Sem uso, APAGA de vez. Na lixeira, as de
  dentro saem antes do grupo (marcar o grupo e as dele tira tudo).

Quem vê e mexe: só administrador (require_admin), a mesma permissão dos outros cadastros de
Cadastros › Financeiro (Cliente, Fornecedor). A IA do Gerente lê, inclui com aviso e NÃO altera nem
exclui (services/gerente_rotas.py, BLOQUEADAS). O Histórico grava pelo gatilho da migration 0699 e
a frase de cada ação (historico/nomes.py, "Cadastros › Financeiro › Categoria").

M-1101 (fase 3, 18/12/2026): a conta a pagar/receber tem a categoria (migration 0702).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin
from app.models import User
from app.models.financeiro_contas import FinanceiroCategoria
from app.schemas.financeiro_categorias import CategoriaIn, CategoriaOut, CategoriaPatch
from app.services import financeiro_categorias as regras
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

logger = structlog.get_logger()
router = APIRouter(prefix="/api/financeiro/categorias", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]


async def _gravar(session: AsyncSession) -> None:
    """Flush; dois salvamentos ao mesmo tempo com o mesmo nome no mesmo grupo: o índice único
    barra o segundo e a resposta é a mesma recusa (409), em vez de erro 500."""
    try:
        await session.flush()
    except IntegrityError as e:
        await session.rollback()
        if not is_unique_violation(e):
            raise
        raise regras.repetida() from e


@router.get("", response_model=list[CategoriaOut])
async def listar_categorias(session: Sessao, _admin: Admin) -> list[CategoriaOut]:
    return await regras.listar(session)


@router.post("", response_model=CategoriaOut, status_code=status.HTTP_201_CREATED)
async def incluir_categoria(body: CategoriaIn, session: Sessao, _admin: Admin) -> CategoriaOut:
    await regras.conferir_grupo(session, None, body.parent_id)
    if await regras.ja_existe(session, body.nome, body.parent_id):
        raise regras.repetida()
    c = FinanceiroCategoria(
        nome=body.nome, parent_id=body.parent_id, tipo=body.tipo, ativa=body.ativa
    )
    session.add(c)
    await _gravar(session)
    await session.refresh(c)
    saida = await regras.uma(session, c)
    await session.commit()
    logger.info("financeiro_categoria_incluida", id=str(c.id))
    return saida


@router.patch("/{categoria_id}", response_model=CategoriaOut)
async def editar_categoria(
    categoria_id: UUID, body: CategoriaPatch, session: Sessao, _admin: Admin
) -> CategoriaOut:
    c = await regras.obter(session, categoria_id, travar=True)
    mudou = body.model_dump(exclude_unset=True)
    parent_id = mudou.get("parent_id", c.parent_id)
    if "parent_id" in mudou and parent_id != c.parent_id:
        await regras.conferir_grupo(session, c, parent_id)
    nome = mudou.get("nome", c.nome)
    if (nome != c.nome or parent_id != c.parent_id) and await regras.ja_existe(
        session, nome, parent_id, menos=c.id
    ):
        raise regras.repetida()
    for campo, valor in mudou.items():
        if getattr(c, campo) != valor:
            setattr(c, campo, valor)
    await _gravar(session)
    await session.refresh(c)
    saida = await regras.uma(session, c)
    await session.commit()
    return saida


async def _remover(session: AsyncSession, categoria_id: UUID) -> None:
    """Apaga de vez a categoria sem uso; a usada é recusada com o motivo (409)."""
    c = await regras.obter(session, categoria_id, travar=True)
    if n := await regras.uso(session, c.id):
        raise regras.recusa("categoria_em_uso", regras.frase_em_uso(n), 409)
    await session.delete(c)
    try:
        await session.flush()
    except IntegrityError as e:
        # Alguém pôs uma categoria dentro dela (ou a escolheu num Parceiro modelo, M-1100) entre a
        # conferência e o apagar: a FK (RESTRICT) segura.
        await session.rollback()
        n = await regras.uso(session, categoria_id)
        raise regras.recusa("categoria_em_uso", regras.frase_em_uso(n), 409) from e
    logger.info("financeiro_categoria_excluida", id=str(categoria_id))


@router.delete("/{categoria_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_categoria(categoria_id: UUID, session: Sessao, _admin: Admin) -> Response:
    await _remover(session, categoria_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/excluir-varios")
async def excluir_varias_categorias(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    """A lixeira (uma ou várias): cada uma sem uso sai de vez; a usada é recusada com o motivo.
    Com `so_conferir`, a janela mostra antes o uso de cada uma ("grupo de 4 categorias")."""

    def _uuid(i: object) -> UUID | None:
        try:
            return UUID(str(i))
        except (ValueError, TypeError, AttributeError):
            return None

    # As de dentro de um grupo antes dos grupos: marcar o grupo e as dele tira tudo.
    uids = [u for u in (_uuid(i) for i in body.ids) if u is not None]
    com_grupo: set[str] = set()
    if uids:
        com_grupo = {
            str(i)
            for i in (
                await session.scalars(
                    select(FinanceiroCategoria.id).where(
                        FinanceiroCategoria.id.in_(uids), FinanceiroCategoria.parent_id.is_not(None)
                    )
                )
            ).all()
        }
    body.ids = sorted(body.ids, key=lambda i: str(_uuid(i)) not in com_grupo)

    async def conferir_um(id_: str) -> str:
        c = await regras.obter(session, id_uuid(id_))
        return regras.texto_de_uso(await regras.uso(session, c.id))

    async def fazer_um(id_: str) -> None:
        await _remover(session, id_uuid(id_))

    async def nomes(ids: list[str]) -> dict[str, str]:
        por_uuid = {u: i for i in ids if (u := _uuid(i)) is not None}
        if not por_uuid:
            return {}
        q = select(FinanceiroCategoria.id, FinanceiroCategoria.nome).where(
            FinanceiroCategoria.id.in_(list(por_uuid))
        )
        return {por_uuid[i]: n for i, n in (await session.execute(q)).all()}

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, nomes=nomes, sessao=session
    )
