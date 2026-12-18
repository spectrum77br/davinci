from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_active_user, require_admin
from app.models import AcessoGrupo, User, UserRole, UserStatus
from app.models.user import LOGIN_DE_GERENTE
from app.schemas.permissions import Permissions
from app.schemas.users import (
    GrupoDoUsuario,
    GruposDoUsuarioIn,
    MePermissionsOut,
    PasswordSet,
    PermissionsPatch,
    UserCreate,
    UserListOut,
    UserOut,
    UserPatch,
    _normalize_marketing_teams,
    _normalize_sales_teams,
)
from app.security.password import hash_password
from app.services import acesso_grupos, apagar_usuario, nome_usuario, senha_trava, threema
from app.services import centros_custo as centros_custo_svc
from app.services import imobilizado as imobilizado_svc
from app.services import sistema_mudancas as mudancas_svc
from app.services.equipes import conferir_equipes
from app.services.excluir_varios import LIMITE as LIMITE_LOTE
from app.services.excluir_varios import MOTIVO_LIMITE, LoteIn, id_uuid, motivo_de, responder_lote
from app.services.quem_fez import nome_do_usuario
from app.services.sku_tag_envio import tags_de_envio

_settings = get_settings()

logger = structlog.get_logger()
router = APIRouter(prefix="/api/users", tags=["users"])


def _threema_normalizado(valor: str | None) -> str | None:
    """O campo Threema: vazio = sem Threema; preenchido, só no formato do
    Threema (8 letras/números, ou `*` + 7 do Gateway), em maiúsculas. Antes
    (tarefa 16, C7) aceitava qualquer texto, e um ID digitado errado calava
    o aviso sem ninguém ver: o Threema responde 404 e a pessoa não recebe."""
    rid = (valor or "").strip().upper()
    if not rid:
        return None
    if not threema.threema_id_valido(rid):
        raise HTTPException(
            422,
            detail={
                "code": "threema_invalido",
                "message": "O ID do Threema tem 8 letras/números (ex.: ABCD1234): confira.",
            },
        )
    return rid


MSG_ADMIN_SEM_EQUIPE = "Administrador vê todas as contas: não entra em equipe."


def _recusar_equipe_em_admin(u: User, data: dict) -> None:
    """M-945 (15/12/2026): administrador já vê tudo e não entra em equipe — a equipe dele só
    servia para a Cobrança das Tarefas ir também para ele. Recusa (como o admin_sem_grupo), em
    vez de limpar calado. `null` e `[]` passam: é assim que se tira a equipe. Desde a M-977 a
    equipe é só a das Contas (`sales_teams`)."""
    if u.role != UserRole.ADMIN:
        return
    if data.get("sales_teams"):
        raise HTTPException(
            422,
            detail={"code": "admin_sem_equipe", "mensagem": MSG_ADMIN_SEM_EQUIPE},
        )


MSG_ADMIN_TODOS_CENTROS = "Administrador vê todos os centros de custo."
MSG_CENTRO_OBRIGATORIO = "Marque ao menos um centro de custo."
MSG_CENTRO_INEXISTENTE = "Esse centro de custo não existe mais em Cadastros › Centro de custo."


async def _centros_custo(
    session: AsyncSession, u: User, pedidos: list[str] | None
) -> list[str] | None:
    """M-982 (16/12/2026): os centros de custo que a pessoa vê. null = todos (também os criados
    depois); todos marcados também vira null. Lista vazia: 400 centro_obrigatorio. Id que não está
    em Cadastros › Centro de custo: 400 centro_inexistente. Administrador vê todos: só o null passa
    (422 admin_todos_centros, como a M-945 nas equipes). Grava os id em texto, na ordem do cadastro
    (Celular, Eletro, Mala e os novos A–Z)."""
    if pedidos is None:
        return None
    if u.role == UserRole.ADMIN:
        raise HTTPException(
            422, detail={"code": "admin_todos_centros", "mensagem": MSG_ADMIN_TODOS_CENTROS}
        )
    if not pedidos:
        raise HTTPException(
            400, detail={"code": "centro_obrigatorio", "mensagem": MSG_CENTRO_OBRIGATORIO}
        )
    ordem = [c.id for c, _ in await centros_custo_svc.listar(session)]
    ids: set[UUID] = set()
    for valor in pedidos:
        try:
            ids.add(UUID(str(valor).strip()))
        except ValueError:
            ids.add(uuid4())  # não é id: cai no "não existe" abaixo
    if ids - set(ordem):
        raise HTTPException(
            400, detail={"code": "centro_inexistente", "mensagem": MSG_CENTRO_INEXISTENTE}
        )
    if ids == set(ordem):
        return None
    return [str(i) for i in ordem if i in ids]


async def _tags_de_envio(
    session: AsyncSession, pedidas: list[str] | None, ja_tem: list[str] | None = None
) -> list[str] | None:
    """As tags de envio da pessoa (M-949): sem o ponto, sem repetir, em A–Z; vazio = None. Valem as
    do cadastro Tag de envio (a tag nova de lá entra sozinha) e as que a pessoa já tem. Outra
    qualquer recusa tudo: nada é jogado fora calado."""
    tags = sorted({t.strip().lower().lstrip(".") for t in pedidas or ()} - {""})
    if tags:
        validas = {t.lstrip(".") for t in await tags_de_envio(session)} | set(ja_tem or ())
        fora = [t for t in tags if t not in validas]
        if fora:
            raise HTTPException(
                422,
                detail={
                    "code": "tag_invalida",
                    "message": "Não existe no cadastro Tag de envio: "
                    + ", ".join(f".{t}" for t in fora),
                },
            )
    return tags or None


def _to_out(u: User, grupos: list[AcessoGrupo] | tuple[AcessoGrupo, ...] = ()) -> UserOut:
    return UserOut(
        id=str(u.id),
        open_id=u.open_id,
        email=u.email,
        name=u.name,
        role=u.role.value,
        status=u.status.value,
        tuta=u.tuta,
        upseller=u.upseller,
        bling_login=u.bling_login,
        adspower=u.adspower,
        threema=u.threema,
        stock_tags=u.stock_tags or None,
        sales_teams=u.sales_teams or None,
        marketing_teams=u.marketing_teams or None,
        centros_custo=u.centros_custo,
        permissions=u.permissions or {},
        grupos=[GrupoDoUsuario(id=g.id, nome=g.nome) for g in grupos],
        has_password=u.password_hash is not None,
        last_login_at=u.last_login_at,
        disabled_at=u.disabled_at,
        created_at=getattr(u, "created_at", None),
        updated_at=getattr(u, "updated_at", None),
    )


async def _saida(session: AsyncSession, u: User) -> UserOut:
    """A pessoa com os grupos dela (Cadastros › Usuários grupos)."""
    return _to_out(u, (await acesso_grupos.grupos_das_pessoas(session, [u.id]))[u.id])


async def _avisar_imobilizado(session: AsyncSession, u: User, ignorar: bool) -> None:
    """RN08 do Imobilizado: desativar quem ainda responde por bens ativos
    devolve 409 com a lista, para a tela oferecer a transferência. A tela
    repete o pedido com `ignorar_imobilizado=true` se a pessoa quiser seguir
    sem transferir."""
    if ignorar:
        return
    itens = await imobilizado_svc.itens_ativos_de(session, u.id)
    if itens:
        raise HTTPException(
            409,
            detail={
                "code": "responsavel_imobilizado",
                "itens": [
                    {
                        "id": i.id,
                        "numero": i.numero,
                        "descricao": i.descricao,
                        "valor": imobilizado_svc.texto_valor(i.valor),
                    }
                    for i in itens
                ],
            },
        )


async def _count_active_admins(session: AsyncSession, exclude_id: UUID | None = None) -> int:
    stmt = select(func.count()).select_from(User).where(
        User.role == UserRole.ADMIN,
        User.disabled_at.is_(None),
        User.open_id.not_like(f"{LOGIN_DE_GERENTE}%"),  # a IA do Gerentão não entra pela tela
    )
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    res = await session.execute(stmt)
    return int(res.scalar_one())


@router.get("/me/permissions", response_model=MePermissionsOut)
async def my_permissions(
    user: Annotated[User, Depends(require_active_user)],
) -> MePermissionsOut:
    perms = Permissions.from_jsonb(user.permissions).to_jsonb()
    return MePermissionsOut(
        role=user.role.value,
        is_admin=user.role == UserRole.ADMIN,
        permissions=perms,
    )


@router.get("", response_model=UserListOut)
async def list_users(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    q: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    include_disabled: bool = Query(False),
) -> UserListOut:
    stmt = select(User)
    count_stmt = select(func.count()).select_from(User)

    # Usuários-sistema (open_id "system:…", ex.: aprovação via Threema) não
    # são contas gerenciáveis — ficam fora da tela de Usuários.
    filters = [User.open_id.notlike("system:%")]
    if not include_disabled:
        filters.append(User.disabled_at.is_(None))
    else:
        # O gerente do OpenBot revogado (gerentes_openbot grava disabled_at para ele SAIR da lista)
        # não volta como "Inativo": a lixeira não o tira (M-976; revisão da junção).
        filters.append(
            or_(User.disabled_at.is_(None), User.open_id.notlike(f"{LOGIN_DE_GERENTE}%"))
        )
    if q:
        like = f"%{q.lower()}%"
        filters.append(
            or_(
                func.lower(User.email).like(like),
                func.lower(func.coalesce(User.name, "")).like(like),
                func.lower(func.coalesce(User.tuta, "")).like(like),
            )
        )
    if status_filter:
        try:
            filters.append(User.status == UserStatus(status_filter))
        except ValueError:
            raise HTTPException(400, detail={"code": "invalid_status"})

    for f in filters:
        stmt = stmt.where(f)
        count_stmt = count_stmt.where(f)

    stmt = stmt.order_by(desc(User.created_at)).limit(per_page).offset((page - 1) * per_page)

    total = int((await session.execute(count_stmt)).scalar_one())
    rows = (await session.execute(stmt)).scalars().all()
    grupos = await acesso_grupos.grupos_das_pessoas(session, [u.id for u in rows])
    return UserListOut(
        items=[_to_out(u, grupos[u.id]) for u in rows],
        total=total,
        page=page,
        per_page=per_page,
    )


@router.get("/{user_id}", response_model=UserOut)
async def get_user(
    user_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> UserOut:
    res = await session.execute(select(User).where(User.id == user_id))
    u = res.scalar_one_or_none()
    if u is None:
        raise HTTPException(404, detail={"code": "user_not_found"})
    return await _saida(session, u)


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> UserOut:
    nome = await nome_usuario.conferir(session, body.name)
    novo_id = uuid4()
    # Sem e-mail (M-950): a identidade é interna, nunca um e-mail inventado.
    email, open_id = None, f"usuario:{novo_id}"
    if body.email:
        email = body.email.lower().strip()
        open_id = f"email:{email}"
        exists = await session.execute(select(User).where(User.email == email))
        if exists.scalar_one_or_none():
            raise HTTPException(409, detail={"code": "email_exists"})

    perms = (body.permissions or Permissions.from_jsonb({})).to_jsonb()
    # A caixinha Mudanças (18/12/2026) não vem por aqui: quem não é administrador a ganha pelo
    # grupo; o administrador, pela janela dele (só os aprovadores mudam).
    perms[mudancas_svc.CHAVE_VER] = dict(mudancas_svc.NAO_VE)

    password_hash = None
    if body.password is not None:
        senha_trava.conferir_senha_nova(body.password, nome=body.name)
        password_hash = hash_password(body.password)

    sales_teams = _normalize_sales_teams(body.sales_teams)
    await conferir_equipes(session, codigos=sales_teams)
    u = User(
        id=novo_id,
        open_id=open_id,
        email=email,
        name=nome,
        password_hash=password_hash,
        tuta=body.tuta,
        upseller=body.upseller,
        bling_login=body.bling_login,
        adspower=body.adspower,
        threema=_threema_normalizado(body.threema),
        stock_tags=await _tags_de_envio(session, body.stock_tags),
        sales_teams=sales_teams,
        marketing_teams=_normalize_marketing_teams(body.marketing_teams),
        role=UserRole.USER,
        status=UserStatus.PENDING,
        permissions=perms,
    )
    session.add(u)
    await nome_usuario.gravar(session)
    await session.refresh(u)
    logger.info("user_created", id=str(u.id), email=u.email)
    return _to_out(u)


@router.patch("/{user_id}", response_model=UserOut)
async def patch_user(
    user_id: UUID,
    body: UserPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
    ignorar_imobilizado: bool = False,
) -> UserOut:
    res = await session.execute(select(User).where(User.id == user_id))
    u = res.scalar_one_or_none()
    if u is None:
        raise HTTPException(404, detail={"code": "user_not_found"})

    data = body.model_dump(exclude_unset=True)
    if "sales_teams" in data:
        # Lista de números positivos, sem repetir e em ordem; lista vazia → null.
        data["sales_teams"] = _normalize_sales_teams(data["sales_teams"])
    _recusar_equipe_em_admin(u, data)
    await conferir_equipes(session, codigos=data.get("sales_teams"), ja_tinha=u.sales_teams)
    if "threema" in data:
        data["threema"] = _threema_normalizado(data["threema"])
    if "stock_tags" in data:
        data["stock_tags"] = await _tags_de_envio(session, data["stock_tags"], u.stock_tags)
    if "centros_custo" in data:
        data["centros_custo"] = await _centros_custo(session, u, data["centros_custo"])
    if "name" in data:
        data["name"] = await nome_usuario.conferir(session, data["name"], menos=u.id)

    if "email" in data and data["email"]:
        new_email = data["email"].lower().strip()
        if new_email != u.email:
            # O e-mail é a identidade (vira o open_id). Um admin não troca o e-mail de OUTRO admin
            # (mesma regra da senha, cannot_set_admin_password) e ninguém toma o e-mail do dono:
            # senão um admin poderia virar o dono, ou o admin de confiança de uma regra por e-mail
            # (Admin › Celulares, 09/12/2026).
            if u.role == UserRole.ADMIN and u.id != admin.id:
                raise HTTPException(
                    403,
                    detail={
                        "code": "cannot_edit_admin_email",
                        "mensagem": "Só o próprio administrador troca o e-mail dele.",
                    },
                )
            dono = _settings.owner_open_id
            if f"email:{new_email}" == dono and u.open_id != dono:
                raise HTTPException(
                    403,
                    detail={
                        "code": "email_reservado",
                        "mensagem": "Este e-mail é do dono da conta.",
                    },
                )
            dup = await session.execute(select(User).where(User.email == new_email))
            if dup.scalar_one_or_none():
                raise HTTPException(409, detail={"code": "email_exists"})
            u.email = new_email
            u.open_id = f"email:{new_email}"

    if "status" in data and data["status"]:
        new_status = UserStatus(data["status"])
        if u.role == UserRole.ADMIN and new_status != UserStatus.ACTIVE:
            remaining = await _count_active_admins(session, exclude_id=u.id)
            if remaining == 0:
                raise HTTPException(409, detail={"code": "last_admin"})
        if u.status == UserStatus.ACTIVE and new_status != UserStatus.ACTIVE:
            await _avisar_imobilizado(session, u, ignorar_imobilizado)
        # Reativar quem a lixeira de antes desabilitou (o "Inativo" da lista, M-976): volta inteiro,
        # sem o `disabled_at` que o deixava fora das escolhas de usuário (Cobrança, Threema,
        # Mudanças, Imobilizado…). O gerente do OpenBot tem a reativação dele (gerente_api).
        if new_status == UserStatus.ACTIVE and not u.e_gerente_openbot:
            u.disabled_at = None
        u.status = new_status

    for field in ("name", "tuta", "upseller", "bling_login", "adspower", "threema"):
        if field in data:
            setattr(u, field, data[field])

    # stock_tags: as tags do cadastro Tag de envio (M-949); lista vazia → null.
    if "stock_tags" in data:
        u.stock_tags = data["stock_tags"]

    if "sales_teams" in data:
        u.sales_teams = data["sales_teams"]

    # M-982: os centros de custo (null = todos).
    if "centros_custo" in data:
        u.centros_custo = data["centros_custo"]

    # marketing_teams: nomes livres de equipe. Mesma semântica.
    if "marketing_teams" in data:
        u.marketing_teams = _normalize_marketing_teams(data["marketing_teams"])

    await nome_usuario.gravar(session)
    await session.refresh(u)
    return await _saida(session, u)


@router.patch("/{user_id}/permissions", response_model=UserOut)
async def patch_permissions(
    user_id: UUID,
    body: PermissionsPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> UserOut:
    res = await session.execute(select(User).where(User.id == user_id))
    u = res.scalar_one_or_none()
    if u is None:
        raise HTTPException(404, detail={"code": "user_not_found"})

    if u.role == UserRole.ADMIN and u.id != admin.id:
        raise HTTPException(403, detail={"code": "cannot_edit_admin_permissions"})

    # 08/12/2026: quem está em grupo abre a soma dos grupos (services/acesso_grupos); as
    # caixinhas por pessoa seriam apagadas na próxima mudança de grupo.
    if (await acesso_grupos.grupos_das_pessoas(session, [u.id]))[u.id]:
        raise HTTPException(
            409,
            detail={
                "code": "usuario_em_grupos",
                "message": "Esta pessoa está em grupos: as telas dela são as dos grupos "
                "(Cadastros › Usuários › Grupos).",
            },
        )

    # As chaves que não são tela (`controle_estoque_see_all`…) ficam como estavam: antes desta
    # data o salvar das caixinhas as apagava sem ninguém ver.
    novo = dict(u.permissions or {})
    recebidas = body.permissions.to_jsonb()
    # A caixinha Mudanças (18/12/2026) fica como estava: só muda pelo grupo ou, no administrador,
    # pela janela dele com um aprovador (PUT /api/sistema-mudancas/quem-ve). Senão o próprio
    # administrador se daria a tela por aqui.
    chave = mudancas_svc.CHAVE_VER
    recebidas[chave] = novo.get(chave) or dict(mudancas_svc.NAO_VE)
    novo.update(recebidas)
    u.permissions = novo
    # JSONB columns can fail to mark dirty when the new dict compares equal
    # by identity to the previous value — force SQLAlchemy to emit the UPDATE.
    flag_modified(u, "permissions")
    await session.commit()
    await session.refresh(u)
    return _to_out(u)


# ============================== Os grupos da pessoa (Cadastros › Usuários, 08/12/2026)
# Pedido do Marco: as permissões são dos grupos; a pessoa entra em um ou mais e abre a soma deles
# (services/acesso_grupos). O PUT põe a pessoa EXATAMENTE nos grupos mandados e regrava as
# permissões dela; a lista vazia tira de todos (as telas de grupo dela se apagam). Com
# `?so_conferir=true` nada é gravado: só o que ela ganharia e perderia, para a tela avisar antes.
# Administrador abre tudo sem grupo: não entra em nenhum.
MSG_ADMIN_SEM_GRUPO = "Administrador já abre tudo: não entra em grupo."
MSG_GRUPO_SUMIU = "Um dos grupos não existe mais: atualize a tela."


@router.put("/{user_id}/grupos")
async def trocar_grupos(
    user_id: UUID,
    body: GruposDoUsuarioIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    so_conferir: bool = False,
) -> dict:
    u = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if u is None:
        raise HTTPException(404, detail={"code": "user_not_found"})
    if u.role == UserRole.ADMIN:
        raise HTTPException(
            409, detail={"code": "admin_sem_grupo", "message": MSG_ADMIN_SEM_GRUPO}
        )
    ids = sorted(set(body.grupo_ids))
    sumiu = HTTPException(404, detail={"code": "grupo_nao_encontrado", "message": MSG_GRUPO_SUMIU})
    if any(not 0 < i < 2**31 for i in ids):
        raise sumiu
    grupos = (
        list(
            (
                await session.execute(
                    select(AcessoGrupo)
                    .where(AcessoGrupo.id.in_(ids))
                    .order_by(func.lower(AcessoGrupo.nome), AcessoGrupo.id)
                )
            )
            .scalars()
            .all()
        )
        if ids
        else []
    )
    if len(grupos) != len(ids):
        raise sumiu
    r = await acesso_grupos.trocar_grupos(session, u, grupos, gravar=not so_conferir)
    mudou = {"ganha": r["ganha"], "perde": r["perde"]}
    if so_conferir:
        return mudou
    await session.commit()
    await session.refresh(u)
    logger.info("user_grupos", id=str(u.id), grupos=ids)
    return {**mudou, "usuario": (await _saida(session, u)).model_dump(mode="json")}


@router.post("/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
async def set_user_password(
    user_id: UUID,
    body: PasswordSet,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> None:
    """Admin define ou reseta a senha de um usuário. Senha em claro nunca
    é logada/retornada. Um admin não pode mexer na senha de OUTRO admin
    (só na própria) — mesma regra de patch_permissions.

    M-948: a senha nova segue a regra da pessoa (services/senha_trava) e a destrava."""
    res = await session.execute(select(User).where(User.id == user_id))
    u = res.scalar_one_or_none()
    if u is None:
        raise HTTPException(404, detail={"code": "user_not_found"})

    if u.role == UserRole.ADMIN and u.id != admin.id:
        raise HTTPException(403, detail={"code": "cannot_set_admin_password"})

    await senha_trava.por_senha(session, u, body.password)
    await session.commit()
    await senha_trava.zerar_limites(u.id)
    logger.info("user_password_set", id=str(u.id), by=str(admin.id))
    return None


async def _desabilitar_um(
    session: AsyncSession,
    admin_id: UUID,
    user_id: UUID,
    *,
    ignorar_imobilizado: bool,
) -> bool:
    """O "excluir" de UM usuário de hoje: DESABILITA (não apaga). Usado pelo DELETE de hoje e pelo
    Desabilitar das marcadas (M-574): as mesmas travas, na mesma ordem — nunca a si mesmo, o que
    não existe, nunca o último administrador ativo, o Imobilizado (RN08) — e o mesmo efeito
    (`disabled_at` + suspenso). Não faz commit (quem chama faz). Devolve False se já estava
    desabilitado (nada muda, como hoje)."""
    if user_id == admin_id:
        raise HTTPException(409, detail={"code": "cannot_delete_self"})

    res = await session.execute(select(User).where(User.id == user_id))
    u = res.scalar_one_or_none()
    if u is None:
        raise HTTPException(404, detail={"code": "user_not_found"})
    if u.disabled_at is not None:
        return False

    if u.role == UserRole.ADMIN:
        remaining = await _count_active_admins(session, exclude_id=u.id)
        if remaining == 0:
            raise HTTPException(409, detail={"code": "last_admin"})

    await _avisar_imobilizado(session, u, ignorar_imobilizado)
    u.disabled_at = datetime.now(UTC)
    u.status = UserStatus.SUSPENDED
    return True


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> None:
    """APAGA a pessoa (M-976, 16/12/2026; até ali desabilitava): as recusas e o motivo são os de
    services/apagar_usuario, os mesmos da lixeira."""
    await apagar_usuario.apagar(session, admin.id, user_id)
    await session.commit()
    logger.info("user_deleted", id=str(user_id), by=str(admin.id))
    return None


# ==================================== M-574: Desabilitar os usuários marcados
# Harry 06/12/2026, pedido do dono (regra 18, a peça da M-550: services/excluir_varios.py): a
# lixeira da lista de Usuários DESABILITA os marcados (não apaga), como o "excluir" da página da
# pessoa fazia. Cada marcado passa pela MESMA função do DELETE de hoje (`_desabilitar_um`): só
# administrador, nunca o próprio usuário, nunca o último administrador ativo, a trava do
# Imobilizado (quem responde por itens ativos é recusado: a janela de transferência é a da página
# da pessoa) e o mesmo log. Um commit por usuário; o recusado volta inteiro e não para os outros.
# Nada é apagado. O Histórico fica como hoje (o gatilho da tabela marca cada transação da pessoa).
# Sem detalhe por usuário: o "só conferir" é recusado sem ler nem gravar nada.
MSG_PROPRIO_USUARIO = "Você não pode desabilitar o próprio usuário."
MSG_USUARIO_NAO_ENCONTRADO = "Usuário não encontrado (já saiu da lista?)."
MSG_ULTIMO_ADMIN = "É o último administrador ativo: não pode ser desabilitado."
NOTA_JA_DESABILITADO = "já estava desabilitado"


def _recusa_desabilitar(e: HTTPException) -> HTTPException:
    """A recusa de hoje (só o código) com a frase para a tela; o código continua o mesmo."""
    d = e.detail if isinstance(e.detail, dict) else {}
    code = d.get("code")
    if code == "cannot_delete_self":
        msg = MSG_PROPRIO_USUARIO
    elif code == "user_not_found":
        msg = MSG_USUARIO_NAO_ENCONTRADO
    elif code == "last_admin":
        msg = MSG_ULTIMO_ADMIN
    elif code == "responsavel_imobilizado":
        n = len(d.get("itens") or [])
        itens = "item ativo" if n == 1 else "itens ativos"
        msg = (
            f"Responde por {n} {itens} do Imobilizado: transfira antes de desabilitar "
            "(na janela da pessoa, ao trocar o Status)."
        )
    else:
        return e
    return HTTPException(e.status_code, detail={"code": code, "mensagem": msg})


async def _nomes_dos_usuarios(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """id → o nome (sem nome: "—"), como o título da página da pessoa."""
    uuids: list[UUID] = []
    for i in ids:
        try:
            uuids.append(UUID(i))
        except ValueError:
            continue
    if not uuids:
        return {}
    linhas = (
        await session.execute(select(User.id, User.name).where(User.id.in_(uuids)))
    ).all()
    return {str(x.id): nome_do_usuario(x) for x in linhas}


@router.post("/desabilitar-varios")
async def desabilitar_varios(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> dict:
    admin_id = admin.id
    desabilitados_agora: set[str] = set()

    async def fazer_um(id_: str) -> str | None:
        try:
            mudou = await _desabilitar_um(
                session, admin_id, id_uuid(id_), ignorar_imobilizado=False
            )
        except HTTPException as e:
            raise _recusa_desabilitar(e) from e
        if not mudou:
            return NOTA_JA_DESABILITADO
        desabilitados_agora.add(id_)
        return None

    r = await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes_dos_usuarios(session, ids),
        chave="desabilitados",
    )
    for id_ in r.get("desabilitados", []):
        if id_ in desabilitados_agora:
            logger.info("user_disabled", id=id_)
    return r


# ==================================== M-976: Excluir os usuários marcados (APAGA)
# Prévia 172 (4 de 6), pedido do dono 16/12/2026: "excluir os usuários inativos, quando excluir o
# usuário, exclua do banco de dados do DaVinci". A lixeira da lista APAGA os marcados; cada um passa
# pela MESMA função do DELETE (services/apagar_usuario.apagar): só administrador, nunca o próprio,
# administrador, sistema e gerente do OpenBot, nem quem tem tarefa, garantia, Imobilizado, e-mail ou
# dado do negócio em nome dele (o motivo vai na janela). Um commit por usuário; o recusado não para
# os outros. A prévia (GET …/previa e o "só conferir" do POST) diz, por usuário, "pode excluir" ou o
# motivo, sem apagar nada. Desativar continua pelo Status, na janela da pessoa.


@router.get("/excluir-varios/previa")
async def excluir_varios_previa(
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
    ids: list[str] = Query(default_factory=list),
) -> dict:
    """?ids=a&ids=b (ou ?ids=a,b): por usuário, `pode` e o `motivo` de ficar. Só lê."""
    lista = list(dict.fromkeys(i.strip() for v in ids for i in v.split(",") if i.strip()))
    if len(lista) > LIMITE_LOTE:
        raise HTTPException(422, detail={"code": "muitos", "mensagem": MOTIVO_LIMITE})
    nomes = await _nomes_dos_usuarios(session, lista)
    itens = []
    for id_ in lista:
        try:
            await apagar_usuario.previa(session, admin.id, id_uuid(id_))
            itens.append({"id": id_, "nome": nomes.get(id_, id_), "pode": True, "motivo": None})
        except HTTPException as e:
            itens.append(
                {"id": id_, "nome": nomes.get(id_, id_), "pode": False, "motivo": motivo_de(e)}
            )
    return {"itens": itens}


@router.post("/excluir-varios")
async def excluir_varios(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> dict:
    admin_id = admin.id

    async def conferir_um(id_: str) -> str:
        return await apagar_usuario.previa(session, admin_id, id_uuid(id_))

    async def fazer_um(id_: str) -> None:
        await apagar_usuario.apagar(session, admin_id, id_uuid(id_))

    r = await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: _nomes_dos_usuarios(session, ids),
    )
    for id_ in r.get("excluidos", []):
        logger.info("user_deleted", id=id_, by=str(admin_id))
    return r
