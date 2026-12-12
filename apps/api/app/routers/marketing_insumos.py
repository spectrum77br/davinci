"""M-788 (Prévia 145, 11/12/2026): Cadastros › Marketing › Tipos e Insumos.

Dois prefixos próprios, nunca embaixo de /api/marketing (o casamento do Histórico é por trecho
inteiro do caminho, e as rotas de /api/marketing de hoje não mudam):

- /api/marketing-tipos: GET (A–Z, com quantos insumos usam), POST, PATCH /{id}, DELETE /{id},
  POST /excluir-varios. Nome único sem diferenciar maiúscula. Tipo em uso por algum insumo não sai
  (um ou na lixeira): a recusa diz quantos insumos usam.
- /api/marketing-insumos: GET (A–Z pelo nome, empate pelo vencimento; com o nome do Tipo),
  GET /vencendo-count (a bolinha da subaba Insumos), POST, PATCH /{id}, DELETE /{id},
  POST /excluir-varios. Tipo e Nome obrigatórios; o nome pode repetir.

Excluir APAGA de vez (como a Contas), não desliga. Quem vê e mexe: só administrador
(require_admin, como routers/financeiro_contas.py). O Histórico grava pelo gatilho da migration
0620 ("Cadastros › Marketing › Tipos" e "› Insumos", historico/nomes.py).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, nulls_last, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin
from app.models import User
from app.models.marketing_insumos import MarketingInsumo, MarketingTipo
from app.schemas.marketing_insumos import InsumoIn, InsumoOut, InsumoPatch, TipoIn, TipoOut
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

logger = structlog.get_logger()
router_tipos = APIRouter(prefix="/api/marketing-tipos", tags=["marketing_insumos"])
router_insumos = APIRouter(prefix="/api/marketing-insumos", tags=["marketing_insumos"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]

MSG_TIPO_NAO_ENCONTRADO = "Tipo não encontrado."
MSG_INSUMO_NAO_ENCONTRADO = "Insumo não encontrado."


def recusa(codigo: str, mensagem: str, status_code: int = 422) -> HTTPException:
    return HTTPException(status_code, detail={"code": codigo, "mensagem": mensagem})


def frase_em_uso(n: int) -> str:
    """'1 insumo usa este tipo.' / '3 insumos usam este tipo.'"""
    return f"{n} insumo usa este tipo." if n == 1 else f"{n} insumos usam este tipo."


def _mensagem_duplicado(nome: str) -> str:
    return f"Já existe o tipo “{nome}”."


# ───────────────────────────── Tipos ─────────────────────────────


async def _uso_por_tipo(session: AsyncSession) -> dict[UUID, int]:
    linhas = (
        await session.execute(
            select(MarketingInsumo.tipo_id, func.count()).group_by(MarketingInsumo.tipo_id)
        )
    ).all()
    return {tipo_id: int(n) for tipo_id, n in linhas}


async def _uso_do_tipo(session: AsyncSession, tipo_id: UUID) -> int:
    n = (
        await session.execute(
            select(func.count())
            .select_from(MarketingInsumo)
            .where(MarketingInsumo.tipo_id == tipo_id)
        )
    ).scalar_one()
    return int(n or 0)


def _tipo_out(t: MarketingTipo, insumos: int = 0) -> TipoOut:
    out = TipoOut.model_validate(t)
    out.insumos = insumos
    return out


async def _tipo(session: AsyncSession, tipo_id: UUID, *, travar: bool = False) -> MarketingTipo:
    t = await session.get(MarketingTipo, tipo_id, with_for_update=travar or None)
    if t is None:
        raise recusa("tipo_nao_encontrado", MSG_TIPO_NAO_ENCONTRADO, 404)
    return t


async def _tipo_com_nome(
    session: AsyncSession, nome: str, *, menos: UUID | None = None
) -> MarketingTipo | None:
    q = select(MarketingTipo).where(func.lower(MarketingTipo.nome) == nome.lower())
    if menos is not None:
        q = q.where(MarketingTipo.id != menos)
    return (await session.scalars(q)).first()


async def _gravar_tipo(session: AsyncSession, nome: str) -> None:
    """Commit do tipo; dois ao mesmo tempo com o mesmo nome: o índice único recusa (409)."""
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if not is_unique_violation(e):
            raise
        outro = await _tipo_com_nome(session, nome)
        raise recusa(
            "tipo_ja_existe", _mensagem_duplicado(outro.nome if outro else nome), 409
        ) from e


@router_tipos.get("", response_model=list[TipoOut])
async def listar_tipos(session: Sessao, _admin: Admin) -> list[TipoOut]:
    """Os tipos em A–Z (sem diferenciar maiúscula), com quantos insumos usam cada um."""
    uso = await _uso_por_tipo(session)
    tipos = (
        await session.scalars(
            select(MarketingTipo).order_by(func.lower(MarketingTipo.nome), MarketingTipo.id)
        )
    ).all()
    return [_tipo_out(t, uso.get(t.id, 0)) for t in tipos]


@router_tipos.post("", response_model=TipoOut, status_code=status.HTTP_201_CREATED)
async def incluir_tipo(body: TipoIn, session: Sessao, _admin: Admin) -> TipoOut:
    ja = await _tipo_com_nome(session, body.nome)
    if ja is not None:
        raise recusa("tipo_ja_existe", _mensagem_duplicado(ja.nome), 409)
    t = MarketingTipo(nome=body.nome)
    session.add(t)
    await _gravar_tipo(session, body.nome)
    await session.refresh(t)
    logger.info("marketing_tipo_incluido", id=str(t.id))
    return _tipo_out(t)


@router_tipos.patch("/{tipo_id}", response_model=TipoOut)
async def renomear_tipo(tipo_id: UUID, body: TipoIn, session: Sessao, _admin: Admin) -> TipoOut:
    t = await _tipo(session, tipo_id, travar=True)
    ja = await _tipo_com_nome(session, body.nome, menos=t.id)
    if ja is not None:
        raise recusa("tipo_ja_existe", _mensagem_duplicado(ja.nome), 409)
    if t.nome != body.nome:
        t.nome = body.nome
    await _gravar_tipo(session, body.nome)
    await session.refresh(t)
    return _tipo_out(t, await _uso_do_tipo(session, t.id))


async def _conferir_uso(session: AsyncSession, t: MarketingTipo) -> None:
    n = await _uso_do_tipo(session, t.id)
    if n:
        raise recusa("tipo_em_uso", frase_em_uso(n), 409)


async def _remover_tipo(session: AsyncSession, tipo_id: UUID) -> None:
    """Apaga de vez o tipo sem uso (o tipo usado é recusado, dizendo quantos insumos usam)."""
    t = await _tipo(session, tipo_id, travar=True)
    await _conferir_uso(session, t)
    await session.delete(t)
    try:
        await session.flush()
    except IntegrityError as e:
        # Um insumo entrou com este tipo entre a conferência e o apagar: a chave (RESTRICT) segura.
        await session.rollback()
        n = await _uso_do_tipo(session, tipo_id)
        raise recusa("tipo_em_uso", frase_em_uso(max(n, 1)), 409) from e
    logger.info("marketing_tipo_excluido", id=str(tipo_id))


@router_tipos.delete("/{tipo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_tipo(tipo_id: UUID, session: Sessao, _admin: Admin) -> Response:
    await _remover_tipo(session, tipo_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _uuids(ids: list[str]) -> dict[UUID, str]:
    validos: dict[UUID, str] = {}
    for id_ in ids:
        try:
            validos[UUID(str(id_))] = id_
        except (ValueError, TypeError, AttributeError):
            continue
    return validos


async def _nomes_tipos(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    validos = _uuids(ids)
    if not validos:
        return {}
    linhas = (
        await session.execute(
            select(MarketingTipo.id, MarketingTipo.nome).where(MarketingTipo.id.in_(validos))
        )
    ).all()
    return {validos[i]: nome for i, nome in linhas}


@router_tipos.post("/excluir-varios")
async def excluir_varios_tipos(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    """A lixeira (um ou vários): cada tipo sem uso é apagado de vez; o usado é recusado ("2
    insumos usam este tipo."). Com `so_conferir`, a janela mostra antes a recusa de cada um."""

    async def conferir_um(id_: str) -> str:
        t = await _tipo(session, id_uuid(id_))
        await _conferir_uso(session, t)
        return "sem uso"

    async def fazer_um(id_: str) -> None:
        await _remover_tipo(session, id_uuid(id_))

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: _nomes_tipos(session, ids),
    )


# ───────────────────────────── Insumos ─────────────────────────────


def _insumo_out(i: MarketingInsumo, tipo: str) -> InsumoOut:
    return InsumoOut(
        id=i.id,
        tipo_id=i.tipo_id,
        tipo=tipo,
        nome=i.nome,
        vencimento=i.vencimento,
        valor=i.valor,
        obs=i.obs,
        created_at=i.created_at,
        updated_at=i.updated_at,
    )


async def _nome_do_tipo(session: AsyncSession, tipo_id: UUID) -> str:
    return (
        await session.execute(select(MarketingTipo.nome).where(MarketingTipo.id == tipo_id))
    ).scalar_one()


async def _conferir_tipo(session: AsyncSession, tipo_id: UUID) -> None:
    """O Tipo tem de existir (o menu da tela só oferece os do cadastro)."""
    existe = (
        await session.execute(select(MarketingTipo.id).where(MarketingTipo.id == tipo_id))
    ).scalar_one_or_none()
    if existe is None:
        raise recusa("tipo_nao_encontrado", "Escolha um Tipo do cadastro.", 422)


_BRASIL = ZoneInfo("America/Sao_Paulo")


@router_insumos.get("/vencendo-count")
async def vencendo_count(session: Sessao, _admin: Admin) -> dict[str, int]:
    """Insumos vencidos ou vencendo (vencimento até amanhã): a bolinha da subaba Insumos (e, por
    ela, de Marketing e de Cadastros). Sem vencimento não conta. A mesma regra da Pagar
    (routers/financeiro_contas.vencendo_count), com o "hoje" do Brasil (o container roda em UTC:
    das 21h à meia-noite o date.today() já seria amanhã)."""
    limite = datetime.now(_BRASIL).date() + timedelta(days=1)
    n = (
        await session.execute(
            select(func.count())
            .select_from(MarketingInsumo)
            .where(MarketingInsumo.vencimento <= limite)
        )
    ).scalar_one()
    return {"count": int(n or 0)}


@router_insumos.get("", response_model=list[InsumoOut])
async def listar_insumos(session: Sessao, _admin: Admin) -> list[InsumoOut]:
    """Os insumos em A–Z pelo nome, empate pelo vencimento (sem vencimento por último)."""
    linhas = (
        await session.execute(
            select(MarketingInsumo, MarketingTipo.nome)
            .join(MarketingTipo, MarketingTipo.id == MarketingInsumo.tipo_id)
            .order_by(
                func.lower(MarketingInsumo.nome),
                nulls_last(MarketingInsumo.vencimento.asc()),
                MarketingInsumo.id,
            )
        )
    ).all()
    return [_insumo_out(i, tipo) for i, tipo in linhas]


@router_insumos.post("", response_model=InsumoOut, status_code=status.HTTP_201_CREATED)
async def incluir_insumo(body: InsumoIn, session: Sessao, _admin: Admin) -> InsumoOut:
    await _conferir_tipo(session, body.tipo_id)
    i = MarketingInsumo(
        tipo_id=body.tipo_id,
        nome=body.nome,
        vencimento=body.vencimento,
        valor=body.valor,
        obs=body.obs,
    )
    session.add(i)
    await session.flush()
    await session.refresh(i)
    saida = _insumo_out(i, await _nome_do_tipo(session, i.tipo_id))
    await session.commit()
    logger.info("marketing_insumo_incluido", id=str(i.id))
    return saida


async def _insumo(session: AsyncSession, insumo_id: UUID) -> MarketingInsumo:
    i = await session.get(MarketingInsumo, insumo_id, with_for_update=True)
    if i is None:
        raise recusa("insumo_nao_encontrado", MSG_INSUMO_NAO_ENCONTRADO, 404)
    return i


@router_insumos.patch("/{insumo_id}", response_model=InsumoOut)
async def editar_insumo(
    insumo_id: UUID, body: InsumoPatch, session: Sessao, _admin: Admin
) -> InsumoOut:
    i = await _insumo(session, insumo_id)
    mudou = body.model_dump(exclude_unset=True)
    if "tipo_id" in mudou:
        await _conferir_tipo(session, mudou["tipo_id"])
    for campo, valor in mudou.items():
        if getattr(i, campo) != valor:
            setattr(i, campo, valor)
    await session.flush()
    await session.refresh(i)
    saida = _insumo_out(i, await _nome_do_tipo(session, i.tipo_id))
    await session.commit()
    return saida


async def _remover_insumo(session: AsyncSession, insumo_id: UUID) -> None:
    """Apaga de vez (não há lixeira para voltar). O Histórico registra pelo gatilho."""
    i = await _insumo(session, insumo_id)
    await session.delete(i)
    await session.flush()
    logger.info("marketing_insumo_excluido", id=str(insumo_id))


@router_insumos.delete("/{insumo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_insumo(insumo_id: UUID, session: Sessao, _admin: Admin) -> Response:
    await _remover_insumo(session, insumo_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _nomes_insumos(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    validos = _uuids(ids)
    if not validos:
        return {}
    linhas = (
        await session.execute(
            select(MarketingInsumo.id, MarketingInsumo.nome, MarketingInsumo.vencimento).where(
                MarketingInsumo.id.in_(validos)
            )
        )
    ).all()
    # O nome pode repetir (a hostinguer tem 10): o vencimento separa.
    return {
        validos[i]: f"{nome} · {venc.strftime('%d/%m/%Y')}" if venc else nome
        for i, nome, venc in linhas
    }


@router_insumos.post("/excluir-varios")
async def excluir_varios_insumos(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    """A lixeira (um ou vários, até 1.000): cada insumo marcado é apagado de vez."""

    async def fazer_um(id_: str) -> None:
        await _remover_insumo(session, id_uuid(id_))

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes_insumos(session, ids),
    )
