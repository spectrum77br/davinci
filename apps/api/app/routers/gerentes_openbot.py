"""Os gerentes do OpenBot: o cadastro das senhas da porta de leitura (`/api/gerentes-openbot`).

Eduardo, 14/12/2026: porta de leitura dos gerentes do OpenBot. O administrador cadastra cada
gerente, escolhe as áreas que ele lê e revoga a senha (Cadastros › Usuários › Tarefas › Gerentes do
OpenBot). Só administrador: é o mesmo alcance da aba Gerente, sem caixinha nos grupos.

A SENHA NUNCA PASSA PELO DAVINCI: ela nasce no computador do agente (`porta.py senha`, em
apps/gerente-porta) e só a digital dela (o sha256) vem para cá. A digital também não volta: a lista
não a mostra, e o Histórico não guarda o corpo do pedido (`historico/nomes.SEM_CORPO`).

As rotas que o agente usa com a senha: routers/gerente_agente.py. Com `api_toda` (Eduardo,
15/12/2026: "pode liberar ela toda"), a senha entra na API inteira e o gerente ganha um usuário
administrador com o nome dele, para o Histórico dizer que foi ele (services/gerente_api.py).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import AfterValidator, BaseModel, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin
from app.models import GerenteAgente, User, UserStatus
from app.services import gerente_api, gerente_porta
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger()
router = APIRouter(prefix="/api/gerentes-openbot", tags=["gerentes-openbot"])


def _areas_validas(areas: list[str]) -> list[str]:
    """Só as áreas da porta, ao menos uma; sai sem repetir e na ordem da lista."""
    if not areas:
        raise ValueError("escolha ao menos uma área")
    if desconhecidas := sorted(set(areas) - set(gerente_porta.AREAS_DA_PORTA)):
        raise ValueError(f"área desconhecida: {', '.join(desconhecidas)}")
    return gerente_porta.areas_em_ordem(areas)


AreasEscolhidas = Annotated[list[str], AfterValidator(_areas_validas)]


class GerenteIn(BaseModel):
    nome: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    areas: AreasEscolhidas
    # A API inteira, com aviso antes de cada gravação, em vez de só ler as áreas.
    api_toda: bool = False
    # O sha256 da senha, em hexadecimal.
    digital: Annotated[
        str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[0-9a-fA-F]{64}$")
    ]


class GerenteEditar(BaseModel):
    areas: AreasEscolhidas


class AreaOut(BaseModel):
    chave: str
    rotulo: str


class GerenteOut(BaseModel):
    """Sem a digital: ela só entra."""

    id: UUID
    nome: str
    areas: list[str]
    api_toda: bool
    criado_por: str | None
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class GerentesOut(BaseModel):
    areas: list[AreaOut]
    itens: list[GerenteOut]


Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]


def _out(g: GerenteAgente, criador: User | None) -> GerenteOut:
    return GerenteOut(
        id=g.id,
        nome=g.nome,
        areas=list(g.areas),
        api_toda=g.api_toda,
        criado_por=nome_do_usuario(criador) if criador else None,
        created_at=g.created_at,
        last_used_at=g.last_used_at,
        revoked_at=g.revoked_at,
    )


async def _gerente(session: AsyncSession, gerente_id: UUID) -> tuple[GerenteAgente, User | None]:
    achado = (
        await session.execute(
            select(GerenteAgente, User)
            .outerjoin(User, User.id == GerenteAgente.created_by)
            .where(GerenteAgente.id == gerente_id)
        )
    ).one_or_none()
    if achado is None:
        raise HTTPException(404, detail={"code": "not_found"})
    return achado[0], achado[1]


async def _repetido(session: AsyncSession, nome: str, digital: str) -> str | None:
    """O que já está na tabela: o nome de um gerente ativo, sem diferenciar maiúscula (o do revogado
    pode voltar, com a senha nova), ou a digital (o revogado conta: a senha cortada não volta)."""
    if (
        await session.execute(
            select(GerenteAgente.id)
            .where(
                func.lower(GerenteAgente.nome) == func.lower(nome),
                GerenteAgente.revoked_at.is_(None),
            )
            .limit(1)
        )
    ).first():
        return "nome_repetido"
    if (
        await session.execute(
            select(GerenteAgente.id).where(GerenteAgente.token_hash == digital).limit(1)
        )
    ).first():
        return "digital_repetida"
    return None


@router.get("", response_model=GerentesOut)
async def listar(session: Sessao, _admin: Admin) -> GerentesOut:
    """As áreas que dá para escolher e os gerentes: os ativos, depois os revogados; novos antes."""
    rows = (
        await session.execute(
            select(GerenteAgente, User)
            .outerjoin(User, User.id == GerenteAgente.created_by)
            .order_by(
                GerenteAgente.revoked_at.is_not(None),
                GerenteAgente.created_at.desc(),
                GerenteAgente.id,
            )
        )
    ).all()
    return GerentesOut(
        areas=[AreaOut(**a) for a in gerente_porta.areas_out(gerente_porta.AREAS_DA_PORTA)],
        itens=[_out(g, criador) for g, criador in rows],
    )


@router.post("", response_model=GerenteOut, status_code=status.HTTP_201_CREATED)
async def criar(body: GerenteIn, session: Sessao, admin: Admin) -> GerenteOut:
    if codigo := await _repetido(session, body.nome, body.digital):
        raise HTTPException(409, detail={"code": codigo})
    g = GerenteAgente(
        id=uuid4(),
        nome=body.nome,
        areas=body.areas,
        token_hash=body.digital,
        api_toda=body.api_toda,
        created_by=admin.id,
    )
    try:
        if body.api_toda:
            usuario = await gerente_api.usuario_para(session, g)
            if usuario is None:
                raise HTTPException(409, detail={"code": "nome_de_usuario"})
            await session.flush()
            g.user_id = usuario.id
        session.add(g)
        await session.commit()
    except IntegrityError as e:
        # Dois cadastros ao mesmo tempo: quem chegou depois recebe o mesmo 409 da conferência.
        await session.rollback()
        if not is_unique_violation(e):
            raise
        codigo = await _repetido(session, body.nome, body.digital) or "nome_de_usuario"
        raise HTTPException(409, detail={"code": codigo}) from e
    await session.refresh(g)
    logger.info(
        "gerente_agente_criado",
        id=str(g.id),
        areas=g.areas,
        api_toda=g.api_toda,
        por=str(admin.id),
    )
    return _out(g, admin)


@router.patch("/{gerente_id}", response_model=GerenteOut)
async def trocar_areas(
    gerente_id: UUID, body: GerenteEditar, session: Sessao, admin: Admin
) -> GerenteOut:
    g, criador = await _gerente(session, gerente_id)
    if g.revoked_at is not None:
        raise HTTPException(409, detail={"code": "revogada"})
    g.areas = body.areas
    await session.commit()
    await session.refresh(g)
    logger.info("gerente_agente_areas", id=str(g.id), areas=g.areas, por=str(admin.id))
    return _out(g, criador)


@router.delete("/{gerente_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revogar(gerente_id: UUID, session: Sessao, admin: Admin) -> Response:
    """Corta a senha na hora. A linha fica (o nome e o último uso); repetir não muda a data. O
    usuário do gerente da API toda fica suspenso, não apagado: o que ele fez continua com o nome."""
    g, _ = await _gerente(session, gerente_id)
    if g.revoked_at is None:
        g.revoked_at = datetime.now(UTC)
        if g.user_id and (usuario := await session.get(User, g.user_id)):
            usuario.status = UserStatus.SUSPENDED
            usuario.disabled_at = g.revoked_at  # sai da lista de Usuários
        await session.commit()
        logger.info("gerente_agente_revogado", id=str(g.id), por=str(admin.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
