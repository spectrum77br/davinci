from typing import Annotated, Literal

import jwt
from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.historico.contexto import identificar
from app.models import User, UserRole, UserStatus
from app.models.user import LOGIN_DE_GERENTE
from app.security.jwt import decode_session_token
from app.services import gerente_api

_settings = get_settings()


async def get_current_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    token: Annotated[str | None, Cookie(alias=_settings.cookie_name)] = None,
) -> User | None:
    # O Gerentão (OpenBot) entra com a senha dele, sem cookie: os avisos antes de gravar e o que
    # é só do Eduardo estão em services/gerente_api (15/12/2026).
    if (senha := request.headers.get(gerente_api.CABECALHO)) is not None:
        return await gerente_api.entrar(request, session, senha)
    if not token:
        return None
    try:
        payload = decode_session_token(token)
    except jwt.PyJWTError:
        return None
    sub = payload.get("sub")
    # O usuário de um gerente do OpenBot só entra pela senha dele, nunca pela tela.
    if not sub or sub.startswith(LOGIN_DE_GERENTE):
        return None
    res = await session.execute(select(User).where(User.open_id == sub))
    user = res.scalar_one_or_none()
    # Histórico: diz quem é a pessoa deste pedido (só marca o banco em escrita).
    await identificar(session, user)
    return user


async def require_user(
    user: Annotated[User | None, Depends(get_current_user)],
) -> User:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "unauthenticated"})
    return user


async def require_active_user(user: Annotated[User, Depends(require_user)]) -> User:
    if user.status != UserStatus.ACTIVE:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={"code": "not_active", "status": user.status.value},
        )
    return user


async def require_admin(user: Annotated[User, Depends(require_active_user)]) -> User:
    if user.role != UserRole.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "admin_only"})
    return user


async def require_owner(user: Annotated[User, Depends(require_active_user)]) -> User:
    """Restringe ao dono da conta (spectrum77) — identificado pelo
    `owner_open_id` do settings. Mais estrito que require_admin (que cobre
    qualquer admin)."""
    if user.open_id != _settings.owner_open_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "owner_only"})
    return user


def require_permission(resource: str, action: Literal["view", "edit", "delete"]):
    async def dep(user: Annotated[User, Depends(require_active_user)]) -> User:
        if user.role == UserRole.ADMIN:
            return user
        perm = (user.permissions or {}).get(resource, {})
        if not perm.get(action, False):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail={"code": "forbidden", "resource": resource, "action": action},
            )
        return user

    return dep


def require_permission_any(
    resources: tuple[str, ...], action: Literal["view", "edit", "delete"]
):
    """Como `require_permission`, mas libera se QUALQUER um dos recursos tiver a
    ação. Pra endpoints compartilhados por mais de uma tela/permissão — ex.
    `/pricing/store-info`: a tela Lojas é liberada por `lojas_info`, mas o
    endpoint nasceu na Tabela de Preços (`tabela_precos`) e usuários antigos só
    têm essa. O 403 reporta o primeiro recurso da tupla (o "principal")."""

    async def dep(user: Annotated[User, Depends(require_active_user)]) -> User:
        if user.role == UserRole.ADMIN:
            return user
        perms = user.permissions or {}
        for resource in resources:
            if (perms.get(resource) or {}).get(action, False):
                return user
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "resource": resources[0], "action": action},
        )

    return dep


def centros_marcados(user) -> bool:
    """M-982 (16/12/2026): se a pessoa PODE ter a cerca dos centros de custo — não é administrador
    e tem `users.centros_custo` gravado (NULL = todos os centros). Sem isso, nenhuma consulta a mais
    e tudo como antes da M-982. Com a lista de todos os centros a cerca também não vale: o filtro
    de `user_scope` sabe disso no próprio SQL (a mesma regra de centro_custo_acesso.da_pessoa)."""
    return user.role != UserRole.ADMIN and getattr(user, "centros_custo", None) is not None


def _linhas_dos_centros(user):
    """M-982: o filtro das linhas da Vendas (`pricing_products`) de quem tem centros marcados — só
    as das categorias de venda (folhas) cujas raízes são as dos centros dela, a MESMA régua do
    GET /grid e /products (routers/pricing._folhas_da_cerca com centro_custo_acesso.da_pessoa): o
    departamento de uma linha é o slug da raiz dela; um centro abre o slug da raiz dele
    (`centros_custo.segment_id`, raiz sem pai); centro sem raiz (Insumos) ou que saiu do cadastro
    não abre nada; linha do Catálogo (raiz sem centro) fica de fora. Com todos os centros que
    existem marcados: sem cerca (true). Tudo em subconsultas, sem `await` (user_scope é
    síncrona)."""
    from sqlalchemy import and_, exists, or_, select
    from sqlalchemy.orm import aliased

    from app.models import CentroCusto, PricingProduct, Segment  # import tardio evita ciclo
    from app.services.centro_custo_acesso import ids_gravados

    ids = ids_gravados(user.centros_custo) or []
    centro = aliased(CentroCusto)
    raiz_do_centro = aliased(Segment)
    departamentos = (
        select(raiz_do_centro.slug)
        .join(centro, centro.segment_id == raiz_do_centro.id)
        .where(centro.id.in_(ids), raiz_do_centro.parent_id.is_(None))
        .correlate(None)
    )
    folha = aliased(Segment)
    raiz = aliased(Segment)
    folhas = (
        select(folha.id)
        .join(raiz, folha.parent_id == raiz.id)
        .where(raiz.parent_id.is_(None), raiz.slug.in_(departamentos))
        .correlate(None)
    )
    qualquer = aliased(CentroCusto)
    fora_da_lista = aliased(CentroCusto)
    todos = and_(
        exists(select(qualquer.id).correlate(None)),
        ~exists(select(fora_da_lista.id).where(fora_da_lista.id.not_in(ids)).correlate(None)),
    )
    return or_(todos, PricingProduct.segment_id.in_(folhas))


def user_scope(model, user, *, centros_de_custo: bool = True):
    """SQLAlchemy where-predicate.

    Fase 1 (escopo por equipe): admin e usuário sem equipe veem tudo.
    Usuário com equipe só enxerga lojas (store_info) cuja sales_team está
    entre user.sales_teams. Demais tabelas seguem sem filtro (Fase 2
    estende módulo a módulo).

    M-982 (16/12/2026, "ele so conseguira ver os produtos do centro de custo que ele tiver
    acesso"): nas linhas da Vendas (`PricingProduct`), quem tem centros marcados só enxerga as das
    raízes dos centros dela (`_linhas_dos_centros`) — todas as rotas que leem ou gravam linha por
    aqui (stock-map, sales-map, estoque-vendas, actual-prices, o PATCH/DELETE da linha, as células,
    o envio de preço, as fotos do MEGA) ficam com a mesma cerca do /grid. Administrador e NULL:
    como antes (true). `centros_de_custo=False` = sem essa cerca: só para quem lê a linha como
    apoio de um produto que outra régua já cercou ou que não muda (a lista de regras que a lista
    de Pedidos lê; as Fotos do Estoque › Produtos, que cerca pelo centro do PRODUTO e não pela raiz
    da linha). As conferências da Vendas (routers/pricing_conferencia) não passam por aqui: cercam
    pelo `department` (centro_custo_acesso.exigir_departamento).
    """
    from sqlalchemy import true

    from app.models.pricing import PricingProduct, StoreInfo  # import tardio evita ciclo

    # Admin vê tudo.
    if user.role == UserRole.ADMIN:
        return true()

    teams = user.sales_teams or []

    # Escopo por equipe só na tabela de Lojas, por enquanto.
    if model is StoreInfo and teams:
        return StoreInfo.sales_team.in_(teams)

    # M-982: as linhas da Vendas, pelos centros de custo da pessoa (NULL: sem cerca).
    if model is PricingProduct and centros_de_custo and centros_marcados(user):
        return _linhas_dos_centros(user)

    # Sem equipe, ou qualquer outra tabela: comportamento atual (vê tudo).
    return true()
