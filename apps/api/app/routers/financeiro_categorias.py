"""M-1093 (Financeiro fase 2, prévia 188 aprovada pelo dono em 17/12/2026): Cadastros › Financeiro
› Categoria, a categoria financeira.

/api/financeiro/categorias:
- GET: todas, A–Z pelo nome, com o grupo (`grupo_id`, `grupo`) e o tipo (`tipo_id`, `tipo_nome`,
  `aparece_em`, `efeito`); e os campos de antes (`parent_id`, `tipo`, `filhas`) até a M-1116;
- POST {nome, grupo_id?, tipo_id, ativa?} (ou, da tela de antes, {nome, parent_id?, tipo});
  PATCH /{id} (só o que veio); DELETE /{id}; POST /excluir-varios (a lixeira, a peça da M-550, com
  o "só conferir").
- M-1115 (19/12/2026): o Grupo e o Tipo são cadastros próprios (routers/financeiro_categoria_
  cadastros); o escolhido agora tem que estar ativo. Nome único dentro do mesmo grupo (409).
- Excluir só quando nada usa a categoria; o que não pode sair (a Categoria sugerida de um Parceiro
  modelo e, desde a M-1101, a usada numa conta a pagar/receber; a Regra de lançamento saiu na
  M-1121) é recusado com o motivo, e a tela oferece desativar. Sem uso, APAGA de vez.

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


async def _grupo_e_tipo(session: AsyncSession, veio: dict, c: FinanceiroCategoria | None) -> dict:
    """O que veio, com o grupo e o tipo de antes (`parent_id`, `tipo`) já traduzidos para os do
    cadastro, e o grupo/tipo escolhido agora conferido (existe e está ativo)."""
    mudou = dict(veio)
    atual_grupo = c.grupo_id if c is not None else None
    atual_tipo = c.tipo_id if c is not None else None
    if "parent_id" in mudou:
        mudou["grupo_id"] = await regras.grupo_da_categoria_pai(
            session, mudou.pop("parent_id"), categoria_id=c.id if c is not None else None
        )
    if "tipo" in mudou:
        mudou["tipo_id"] = await regras.tipo_do_antigo(session, mudou.pop("tipo"), atual=atual_tipo)
    if "grupo_id" in mudou and (c is None or mudou["grupo_id"] != atual_grupo):
        await regras.conferir_grupo(session, mudou["grupo_id"], atual=atual_grupo)
    if "tipo_id" in mudou and (c is None or mudou["tipo_id"] != atual_tipo):
        await regras.conferir_tipo(session, mudou["tipo_id"], atual=atual_tipo)
    return mudou


@router.post("", response_model=CategoriaOut, status_code=status.HTTP_201_CREATED)
async def incluir_categoria(body: CategoriaIn, session: Sessao, _admin: Admin) -> CategoriaOut:
    veio = await _grupo_e_tipo(session, body.model_dump(exclude_unset=True), None)
    grupo_id = veio.get("grupo_id")
    if await regras.ja_existe(session, body.nome, grupo_id):
        raise regras.repetida()
    c = FinanceiroCategoria(
        nome=body.nome, grupo_id=grupo_id, tipo_id=veio["tipo_id"], ativa=body.ativa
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
    mudou = await _grupo_e_tipo(session, body.model_dump(exclude_unset=True), c)
    grupo_id = mudou.get("grupo_id", c.grupo_id)
    nome = mudou.get("nome", c.nome)
    if (nome != c.nome or grupo_id != c.grupo_id) and await regras.ja_existe(
        session, nome, grupo_id, menos=c.id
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
        # Alguém a escolheu (num Parceiro modelo, numa conta…) entre a conferência e o apagar: a FK
        # (RESTRICT) segura.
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
    Com `so_conferir`, a janela mostra antes o uso de cada uma ("em 3 contas a pagar/receber")."""

    def _uuid(i: object) -> UUID | None:
        try:
            return UUID(str(i))
        except (ValueError, TypeError, AttributeError):
            return None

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
