"""M-1115 (19/12/2026, Prévia 201 aprovada pelo dono): o Grupo e o Tipo da categoria financeira,
cadastros próprios (antes, o grupo era outra categoria e o tipo uma lista fixa no código).

/api/financeiro/categoria-grupos e /api/financeiro/categoria-tipos, as duas iguais:
- GET: todos (ativos e inativos), A–Z pelo nome;
- POST (grupo: {nome, ativo?}; tipo: {nome, aparece_em, efeito, ativo?}); PATCH /{id} (só o que
  veio); DELETE /{id}; POST /excluir-varios (a lixeira, a peça da M-550, com o "só conferir").
- Nome único sem diferenciar maiúscula (409).
- Em uso (com categoria) não sai: recusa com o motivo ("Em uso em 4 categorias.") e a tela oferece
  desativar. Inativo some das listas de escolha; quem já tem continua.
- Tipo: mudar o "Aparece em" recusa se tirar o lado (Pagar ou Receber) em que já existe conta com
  categoria dele, dizendo quantas (409). (A Regra de lançamento também contava até a M-1121.)

Quem vê e mexe: só administrador (require_admin), como a Categoria. A IA do Gerente lê, inclui com
aviso e NÃO altera nem exclui (services/gerente_rotas.py, BLOQUEADAS). O Histórico grava pelo
gatilho da migration 0711 e a frase de cada ação (historico/nomes.py).
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin
from app.models import User
from app.schemas.financeiro_categorias import (
    GrupoIn,
    GrupoOut,
    GrupoPatch,
    TipoIn,
    TipoOut,
    TipoPatch,
)
from app.services import financeiro_categoria_cadastros as regras
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

logger = structlog.get_logger()
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]


def _id(i: object) -> UUID | None:
    try:
        return UUID(str(i))
    except (ValueError, TypeError, AttributeError):
        return None


async def _gravar(session: AsyncSession, cad: regras.Cadastro) -> None:
    """Flush; dois salvamentos ao mesmo tempo com o mesmo nome: o índice único barra o segundo e a
    resposta é a mesma recusa (409), em vez de erro 500."""
    try:
        await session.flush()
    except IntegrityError as e:
        await session.rollback()
        if not is_unique_violation(e):
            raise
        raise cad.recusa("repetido", cad.repetido, 409) from e


async def _incluir(session: AsyncSession, cad: regras.Cadastro, campos: dict[str, Any]) -> Any:
    if await regras.ja_existe(session, cad, campos["nome"]):
        raise cad.recusa("repetido", cad.repetido, 409)
    linha = cad.modelo(**campos)
    session.add(linha)
    await _gravar(session, cad)
    await session.refresh(linha)
    await session.commit()
    logger.info(f"financeiro_categoria_{cad.chave}_incluido", id=str(linha.id))
    return linha


async def _editar(
    session: AsyncSession, cad: regras.Cadastro, id_: UUID, mudou: dict[str, Any]
) -> Any:
    linha = await regras.obter(session, cad, id_, travar=True)
    nome = mudou.get("nome", linha.nome)
    if nome.lower() != linha.nome.lower() and await regras.ja_existe(
        session, cad, nome, menos=linha.id
    ):
        raise cad.recusa("repetido", cad.repetido, 409)
    if "aparece_em" in mudou and mudou["aparece_em"] != linha.aparece_em:
        await regras.conferir_aparece_em(session, linha, mudou["aparece_em"])
    for campo, valor in mudou.items():
        if getattr(linha, campo) != valor:
            setattr(linha, campo, valor)
    await _gravar(session, cad)
    await session.refresh(linha)
    await session.commit()
    return linha


async def _remover(session: AsyncSession, cad: regras.Cadastro, id_: UUID) -> None:
    """Apaga de vez o que não tem categoria; o usado é recusado com o motivo (409)."""
    linha = await regras.obter(session, cad, id_, travar=True)
    if n := await regras.categorias_de(session, cad, linha.id):
        raise cad.recusa("em_uso", regras.frase_em_uso(n), 409)
    await session.delete(linha)
    try:
        await session.flush()
    except IntegrityError as e:
        # Uma categoria o escolheu entre a conferência e o apagar: a FK (RESTRICT) segura.
        await session.rollback()
        n = await regras.categorias_de(session, cad, id_)
        raise cad.recusa("em_uso", regras.frase_em_uso(max(n, 1)), 409) from e
    logger.info(f"financeiro_categoria_{cad.chave}_excluido", id=str(id_))


async def _lixeira(session: AsyncSession, cad: regras.Cadastro, body: LoteIn) -> dict:
    """A lixeira (um ou vários): cada um sem categoria sai de vez; o usado é recusado com o motivo.
    Com `so_conferir`, a janela mostra antes o uso de cada um ("em uso em 4 categorias")."""

    async def conferir_um(id_: str) -> str:
        linha = await regras.obter(session, cad, id_uuid(id_))
        return regras.texto_de_uso(await regras.categorias_de(session, cad, linha.id))

    async def fazer_um(id_: str) -> None:
        await _remover(session, cad, id_uuid(id_))

    async def nomes(ids: list[str]) -> dict[str, str]:
        por_uuid = {u: i for i in ids if (u := _id(i)) is not None}
        if not por_uuid:
            return {}
        q = select(cad.modelo.id, cad.modelo.nome).where(cad.modelo.id.in_(list(por_uuid)))
        return {por_uuid[i]: n for i, n in (await session.execute(q)).all()}

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, nomes=nomes, sessao=session
    )


# ------------------------------------------------------------------ Grupo

grupos = APIRouter(prefix="/api/financeiro/categoria-grupos", tags=["financeiro"])


@grupos.get("", response_model=list[GrupoOut])
async def listar_grupos(session: Sessao, _admin: Admin) -> list[Any]:
    return await regras.listar(session, regras.GRUPO)


@grupos.post("", response_model=GrupoOut, status_code=status.HTTP_201_CREATED)
async def incluir_grupo(body: GrupoIn, session: Sessao, _admin: Admin) -> Any:
    return await _incluir(session, regras.GRUPO, body.model_dump())


@grupos.patch("/{grupo_id}", response_model=GrupoOut)
async def editar_grupo(grupo_id: UUID, body: GrupoPatch, session: Sessao, _admin: Admin) -> Any:
    return await _editar(session, regras.GRUPO, grupo_id, body.model_dump(exclude_unset=True))


@grupos.delete("/{grupo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_grupo(grupo_id: UUID, session: Sessao, _admin: Admin) -> Response:
    await _remover(session, regras.GRUPO, grupo_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@grupos.post("/excluir-varios")
async def excluir_varios_grupos(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    return await _lixeira(session, regras.GRUPO, body)


# ------------------------------------------------------------------ Tipo

tipos = APIRouter(prefix="/api/financeiro/categoria-tipos", tags=["financeiro"])


@tipos.get("", response_model=list[TipoOut])
async def listar_tipos(session: Sessao, _admin: Admin) -> list[Any]:
    return await regras.listar(session, regras.TIPO)


@tipos.post("", response_model=TipoOut, status_code=status.HTTP_201_CREATED)
async def incluir_tipo(body: TipoIn, session: Sessao, _admin: Admin) -> Any:
    return await _incluir(session, regras.TIPO, body.model_dump())


@tipos.patch("/{tipo_id}", response_model=TipoOut)
async def editar_tipo(tipo_id: UUID, body: TipoPatch, session: Sessao, _admin: Admin) -> Any:
    return await _editar(session, regras.TIPO, tipo_id, body.model_dump(exclude_unset=True))


@tipos.delete("/{tipo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_tipo(tipo_id: UUID, session: Sessao, _admin: Admin) -> Response:
    await _remover(session, regras.TIPO, tipo_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@tipos.post("/excluir-varios")
async def excluir_varios_tipos(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    return await _lixeira(session, regras.TIPO, body)
