import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import structlog
from arq.connections import ArqRedis
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import AliasChoices, BaseModel, EmailStr, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.celulares import acesso as celulares_acesso
from app.config import get_settings
from app.db import get_session
from app.deps.auth import get_current_user, require_active_user
from app.historico import acesso as historico_acesso
from app.models import AuthCode, HistoricoAcesso, Imobilizado, User, UserRole, UserStatus
from app.security.jwt import issue_session_token
from app.security.otp import (
    generate_code,
    generate_nonce,
    generate_prefix,
    hash_code,
    verify_code,
)
from app.security.password import dummy_verify, verify_password
from app.services import (
    acesso_colunas,
    centro_custo_acesso,
    erp_acesso,
    nome_usuario,
    senha_trava,
    sistema_mudancas,
)
from app.services.app_uranyx import acesso as app_uranyx_acesso
from app.services.atendimento import acesso as atendimento_acesso
from app.services.equipes import equipes_do_cadastro
from app.services.rate_limit import RateLimitError, sliding_window_check
from app.services.turnstile import verify_turnstile
from app.worker_pool import get_arq_pool

logger = structlog.get_logger()
_settings = get_settings()
NONCE_COOKIE = "otp_nonce"
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RequestOtpBody(BaseModel):
    email: EmailStr
    turnstile_token: str | None = None


class RequestOtpResp(BaseModel):
    prefix: str
    expires_at: datetime


class VerifyOtpBody(BaseModel):
    email: EmailStr
    code: str = Field(min_length=4, max_length=16)


class LoginBody(BaseModel):
    """{nome, senha}. O corpo de antes ({email, password}) continua aceito na transição: uma aba
    aberta antes da publicação ainda o manda (M-950)."""

    nome: str = Field(max_length=255, validation_alias=AliasChoices("nome", "email"))
    senha: str = Field(
        min_length=1, max_length=128, validation_alias=AliasChoices("senha", "password")
    )


class TrocarSenhaBody(BaseModel):
    senha_nova: str = Field(max_length=128)


class UserOut(BaseModel):
    id: str
    open_id: str
    email: str | None
    name: str | None
    role: str
    status: str
    permissions: dict
    # Operator-of-stock tag — front-end uses this in auth.global to
    # detect "operador" users and lock them to /controle-estoque.
    stock_tags: list[str] | None = None


class VerifyOtpResp(BaseModel):
    user: UserOut
    requires_approval: bool


def _client_ip(req: Request) -> str | None:
    fwd = req.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return req.client.host if req.client else None


def _set_session_cookie(resp: Response, token: str, exp: datetime) -> None:
    max_age = max(1, int((exp - datetime.now(UTC)).total_seconds()))
    resp.set_cookie(
        key=_settings.cookie_name,
        value=token,
        max_age=max_age,
        httponly=True,
        secure=_settings.is_prod,
        samesite="lax",
        path="/",
        domain=_settings.cookie_domain or None,
    )


def _set_nonce_cookie(resp: Response, nonce: str, ttl_seconds: int) -> None:
    # SameSite=Lax (not Strict) so cookie persists across cross-port fetches in dev
    # (e.g. web :3000 → api :8001). Lax still blocks third-party CSRF.
    resp.set_cookie(
        key=NONCE_COOKIE,
        value=nonce,
        max_age=ttl_seconds,
        httponly=True,
        secure=_settings.is_prod,
        samesite="lax",
        path="/",
    )


def _clear_cookie(resp: Response, name: str) -> None:
    resp.delete_cookie(name, path="/")


@router.post("/request", response_model=RequestOtpResp)
async def request_otp(
    body: RequestOtpBody,
    req: Request,
    resp: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    arq: Annotated[ArqRedis, Depends(get_arq_pool)],
) -> RequestOtpResp:
    email = body.email.lower().strip()
    ip = _client_ip(req)
    ua = req.headers.get("user-agent")

    if not EMAIL_RE.match(email):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail={"code": "invalid_email"})

    if not await verify_turnstile(body.turnstile_token, remote_ip=ip):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail={"code": "turnstile_failed"})

    try:
        if ip:
            await sliding_window_check(
                key=f"otp:rl:ip:{ip}",
                limit=_settings.otp_rate_per_ip,
                window_seconds=3600,
            )
        await sliding_window_check(
            key=f"otp:rl:email:{email}",
            limit=_settings.otp_rate_per_email,
            window_seconds=3600,
        )
    except RateLimitError as e:
        resp.headers["Retry-After"] = str(e.retry_after)
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "rate_limited", "retry_after": e.retry_after},
        ) from None

    code = generate_code()
    prefix = generate_prefix()
    nonce = generate_nonce()
    ttl_ms = _settings.otp_code_ttl_ms
    expires_at = datetime.now(UTC) + timedelta(milliseconds=ttl_ms)

    auth_code = AuthCode(
        email=email,
        code_hash=hash_code(code),
        prefix=prefix,
        session_nonce=nonce,
        expires_at=expires_at,
        ip=ip,
        user_agent=(ua or "")[:512] or None,
    )
    session.add(auth_code)
    await session.commit()

    _set_nonce_cookie(resp, nonce, ttl_seconds=int(ttl_ms / 1000))

    await arq.enqueue_job(
        "send_otp_email",
        email=email,
        prefix=prefix,
        code=code,
        ttl_minutes=int(ttl_ms / 60000),
    )

    logger.info("otp_requested", email=email, prefix=prefix, ip=ip)
    return RequestOtpResp(prefix=prefix, expires_at=expires_at)


@router.post("/verify", response_model=VerifyOtpResp)
async def verify_otp(
    body: VerifyOtpBody,
    req: Request,
    resp: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    nonce_cookie: Annotated[str | None, Cookie(alias=NONCE_COOKIE)] = None,
) -> VerifyOtpResp:
    email = body.email.lower().strip()
    code_input = body.code.strip().upper()

    res = await session.execute(
        select(AuthCode)
        .where(
            AuthCode.email == email,
            AuthCode.consumed_at.is_(None),
            AuthCode.expires_at > datetime.now(UTC),
        )
        .order_by(desc(AuthCode.created_at))
        .limit(1)
    )
    row = res.scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "code_not_found"})

    if not nonce_cookie or nonce_cookie != row.session_nonce:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "nonce_mismatch"})

    if row.attempts >= _settings.otp_max_attempts:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "too_many_attempts"},
        )

    row.attempts += 1
    if not verify_code(code_input, row.code_hash):
        await session.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "code_invalid"})

    row.consumed_at = datetime.now(UTC)

    open_id = f"email:{email}"
    is_owner = open_id == _settings.owner_open_id

    user_res = await session.execute(select(User).where(User.email == email))
    user = user_res.scalar_one_or_none()
    if user is None:
        user = User(
            open_id=open_id,
            email=email,
            role=UserRole.ADMIN if is_owner else UserRole.USER,
            status=UserStatus.ACTIVE if is_owner else UserStatus.PENDING,
            permissions={},
        )
        session.add(user)
        await session.flush()
    else:
        if is_owner and user.role != UserRole.ADMIN:
            user.role = UserRole.ADMIN
            user.status = UserStatus.ACTIVE
            # Administrador vê todas as contas: não entra em equipe (M-945).
            user.sales_teams = None
        if user.status == UserStatus.SUSPENDED:
            await session.commit()
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "suspended"})

    user.last_login_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(user)

    token, exp, _jti = issue_session_token(sub=user.open_id, role=user.role.value)
    _set_session_cookie(resp, token, exp)
    _clear_cookie(resp, NONCE_COOKIE)

    logger.info("otp_verified", email=email, role=user.role.value, status=user.status.value)

    return VerifyOtpResp(
        user=UserOut(
            id=str(user.id),
            open_id=user.open_id,
            email=user.email,
            name=user.name,
            role=user.role.value,
            status=user.status.value,
            permissions=user.permissions,
            stock_tags=user.stock_tags or None,
        ),
        requires_approval=user.status == UserStatus.PENDING,
    )


async def _limite_por_hora(chave: str, limite: int) -> None:
    try:
        await sliding_window_check(key=chave, limit=limite, window_seconds=3600)
    except RateLimitError as e:
        raise senha_trava.muitas_tentativas(e.retry_after) from None


def _senha_errada() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "invalid_credentials"})


@router.post("/login", response_model=VerifyOtpResp)
async def login_password(
    body: LoginBody,
    req: Request,
    resp: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> VerifyOtpResp:
    """Login por nome + senha (definida pelo admin). Erros são genéricos
    (`invalid_credentials`) e o caminho de usuário inexistente roda um
    bcrypt decoy — nada vaza quais nomes existem. O OTP (POST /request +
    /verify) continua disponível como recuperação.

    M-950: na transição o mesmo campo aceita o e-mail (services/nome_usuario).

    M-948: a trava das tentativas é por pessoa e fica no banco
    (services/senha_trava); quem não existe passa pela mesma contagem, no Redis."""
    ip = _client_ip(req)

    if ip:
        await _limite_por_hora(f"login:rl:ip:{ip}", _settings.login_rate_per_ip)

    user = await nome_usuario.achar(session, body.nome, aceita_email=_settings.login_aceita_email)
    if user is not None and user.e_gerente_openbot:
        # A IA do Gerentão não entra pela tela: errar o nome dela não trava nem avisa ninguém.
        user = None

    if user is None:
        digitado = nome_usuario.arrumar(body.nome).lower()
        await senha_trava.barrar_nome_desconhecido(digitado)
        await _limite_por_hora(
            f"login:rl:{senha_trava.chave_do_nome(digitado)}", _settings.login_rate_per_pessoa
        )
        # Spend the same bcrypt cost as a real verify (anti-enumeration).
        dummy_verify()
        await senha_trava.nome_desconhecido(digitado)
        raise _senha_errada()

    trava = await senha_trava.segurar(session, user)
    senha_trava.barrar(trava)
    await _limite_por_hora(senha_trava.chave_por_hora(user.id), _settings.login_rate_per_pessoa)

    if user.password_hash is None:
        dummy_verify()
        certa = False
    else:
        certa = verify_password(body.senha, user.password_hash)
    if not certa:
        await senha_trava.errou(session, trava, user)
        # O 5º erro já responde com os 15 minutos, e o 10º com o acesso travado.
        senha_trava.barrar(trava)
        raise _senha_errada()
    senha_trava.acertou(trava)

    if user.status == UserStatus.SUSPENDED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "suspended"})

    user.last_login_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(user)

    token, exp, _jti = issue_session_token(sub=user.open_id, role=user.role.value)
    _set_session_cookie(resp, token, exp)

    logger.info(
        "password_login",
        user_id=str(user.id),
        role=user.role.value,
        status=user.status.value,
    )

    return VerifyOtpResp(
        user=UserOut(
            id=str(user.id),
            open_id=user.open_id,
            email=user.email,
            name=user.name,
            role=user.role.value,
            status=user.status.value,
            permissions=user.permissions,
            stock_tags=user.stock_tags or None,
        ),
        requires_approval=user.status == UserStatus.PENDING,
    )


@router.post("/senha", status_code=status.HTTP_204_NO_CONTENT)
async def trocar_senha(
    body: TrocarSenhaBody,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> None:
    """A pessoa troca a própria senha (M-951), só com a nova: a atual saiu por decisão do Eduardo
    (16/12/2026), avisado de que num computador aberto qualquer um troca. A regra da nova é a de
    services/senha_trava. Quem foi travado e tem a sessão aberta se destrava por aqui. Nenhuma
    sessão cai."""
    if user.password_hash is None:
        # Entrou pelo código do e-mail e nunca teve senha: não é erro de senha, não conta.
        raise HTTPException(
            422,
            detail={
                "code": "sem_senha",
                "mensagem": "Você ainda não tem senha. Peça uma a um administrador.",
            },
        )
    await senha_trava.por_senha(session, user, body.senha_nova)
    await session.commit()
    await senha_trava.zerar_limites(user.id)
    logger.info("senha_trocada", user_id=str(user.id))


@router.post("/resend")
async def resend_otp(
    body: RequestOtpBody,
    req: Request,
    resp: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    arq: Annotated[ArqRedis, Depends(get_arq_pool)],
) -> RequestOtpResp:
    return await request_otp(body, req, resp, session, arq)


@router.post("/logout")
async def logout(resp: Response) -> dict:
    _clear_cookie(resp, _settings.cookie_name)
    _clear_cookie(resp, NONCE_COOKIE)
    return {"ok": True}


@router.get("/me", response_model=UserOut | None)
async def me(
    user: Annotated[User | None, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    if user is None:
        return None
    out = UserOut(
        id=str(user.id),
        open_id=user.open_id,
        email=user.email,
        name=user.name,
        role=user.role.value,
        status=user.status.value,
        permissions=user.permissions,
        stock_tags=user.stock_tags or None,
    )
    # Cadastros › Usuários › Histórico: `historico` só aparece para quem está na lista ou tem a
    # caixinha do grupo (M-966), e `historico_threema` (os envios do Threema) só para quem está na
    # lista — para os outros (inclusive admin) nem o nome dos campos existe na resposta.
    # Falha aqui (ex. migration que não rodou) nunca pode trancar o login.
    try:
        async with session.begin_nested():
            na_lista = await session.get(HistoricoAcesso, user.id) is not None
    except Exception:  # noqa: BLE001
        logger.warning("historico_me_falhou")
        na_lista = False
    extra: dict[str, Any] = {}
    if na_lista or historico_acesso.pelo_grupo(user):
        extra["historico"] = True
    if na_lista:
        extra["historico_threema"] = True
    # As colunas das tabelas fechadas pelos grupos da pessoa (09/12/2026): por tabela, as
    # desligadas e se o Layout saiu. Vem SEMPRE; vazio para administrador e para quem não tem
    # nada fechado (composables/useColunasDoGrupo, no web).
    extra["colunas"] = acesso_colunas.da_pessoa(user)
    # A senha ainda é a de antes da regra de letras e números (M-978): o site abre a telinha da
    # senha nova, sem "Agora não". Vem SEMPRE. (O `senha_longa` saiu com a senha longa.)
    extra["pedir_senha_nova"] = senha_trava.pedir_senha_nova(user)
    # /atendimento: a mesma regra da trava da API (menu e página leem isto).
    # Fase de observação (07/10/2026): `atendimento` = entra no Atendimento;
    # `atendimento_mexe` = responde e muda
    # a caixa (ATENDIMENTO_USUARIOS). Quem vê e não mexe lê, pede a sugestão
    # da IA e dá 👍/👎. As duas vêm SEMPRE, true ou false.
    # M-959 (16/12/2026): entra quem vê alguma subaba pelos grupos; `atendimento_abas` diz quais
    # ("caixa", "garantia", "metricas"). Vem SEMPRE.
    extra["atendimento"] = atendimento_acesso.pode_ver(user)
    extra["atendimento_abas"] = atendimento_acesso.abas(user)
    extra["atendimento_mexe"] = extra["atendimento"] and atendimento_acesso.pode_mexer(user)
    # 28/10/2026: `atendimento_responde` = responde e cuida da conversa (toda a
    # equipe que vê a Caixa); `atendimento_mexe` fica para configurar a caixa.
    extra["atendimento_responde"] = extra["atendimento"] and atendimento_acesso.pode_responder(
        user
    )
    # Módulo App Uranyx (06/10/2026): a mesma regra da trava da API. Vem
    # SEMPRE, true ou false (contrato conteudo-e-catalogo-v1, seção 6).
    extra["app_uranyx"] = app_uranyx_acesso.liberado(user)
    # DaVinci ERP (18/11/2026): a mesma regra do portão do Caddy. Vem SEMPRE.
    extra["erp"] = erp_acesso.liberado(user)
    # Admin › Celulares (09/12/2026): o dono e os admins de CELULARES_USUARIOS
    # (a mesma regra das rotas /api/celulares). Vem SEMPRE, true ou false.
    extra["celulares"] = celulares_acesso.liberado(user)
    # M-975 (16/12/2026): vê a lista (quem abre ou a caixinha `celulares` Ver do grupo): o menu e
    # a página leem esta; os botões Abrir, Cadastrar e Editar, a `celulares`. Vem SEMPRE.
    extra["celulares_ver"] = celulares_acesso.ve_a_lista(user)
    # M-258: o segundo nível, só a aba Movimentação do Estoque (nunca junto com `erp`). Vem SEMPRE.
    extra["erp_movimentacao"] = erp_acesso.so_movimentacao(user)
    # 05/12/2026: a aba Produtos do Estoque só para consultar (estoque_produtos). Vem SEMPRE.
    extra["erp_produtos"] = erp_acesso.ve_produtos(user)
    # 11/12/2026: e altera, na página do produto, os campos da lista combinada (o Editar do grupo).
    extra["erp_produtos_editar"] = erp_acesso.produtos_edita(user)
    # 17/12/2026: e manda a peça do Estoque para a Manutenção (o botão da página do produto; a linha
    # Pedidos › Manutenção "editar" do grupo, `pedidos_manutencao` desde a M-1015,
    # erp_acesso.manda_do_estoque). Vem SEMPRE.
    extra["erp_manutencao_do_estoque"] = erp_acesso.manda_do_estoque(user)
    extra["erp_pedidos_estoque"] = erp_acesso.ve_pedidos_estoque(user)
    extra["sales_teams"] = user.sales_teams or None
    # M-982 (16/12/2026): os centros de custo da pessoa (`centros_custo`, os id) e os departamentos
    # que eles abrem na Vendas e na Compras (`centros_departamentos`, os slugs). Vêm SEMPRE; os dois
    # null = todos (administrador e quem não tem cerca). A tela só esconde as abas: quem cerca é a
    # API (services/centro_custo_acesso).
    # Falha aqui nunca tranca o login: a tela fica com todas as abas e a API continua cercando.
    try:
        async with session.begin_nested():
            extra.update(await centro_custo_acesso.para_o_me(session, user))
    except Exception:  # noqa: BLE001
        logger.warning("centros_me_falhou")
        extra.update({"centros_custo": None, "centros_departamentos": None})
    # 09/12/2026: Operação › Pedidos só para consultar (erp_pedidos, pelos grupos). Vem SEMPRE.
    extra["erp_pedidos"] = erp_acesso.ve_pedidos(user)
    # M-959 (16/12/2026): Pedidos › Devolução pelos grupos (`devolucoes` Ver). Vem SEMPRE.
    extra["erp_devolucao"] = erp_acesso.ve_devolucao(user)
    # M-1015 (17/12/2026): Pedidos › Manutenção pelos grupos (`pedidos_manutencao` Ver, com a cerca
    # de tag). Quem só tem ela entra na tela Pedidos e vê só esta subaba. Vem SEMPRE.
    extra["erp_manutencao"] = erp_acesso.ve_manutencao(user)
    # 18/12/2026 (Eduardo: "O usuário thatcher não tem acesso para poder finalizar o produto"): e
    # grava nela (Técnico, Serviço, Valor e o Finalizar) pela caixinha Editar da mesma linha
    # (erp_acesso.edita_manutencao); a tela deixa sair o PATCH e o Finalizar. Vem SEMPRE.
    extra["erp_manutencao_editar"] = erp_acesso.edita_manutencao(user)
    # 11/12/2026: as abas Anúncios e Produto x Anúncio do Estoque (`produtos` ver). Vem SEMPRE.
    extra["erp_anuncios"] = erp_acesso.ve_anuncios(user)
    await equipes_do_cadastro(session)  # M-917: os nomes e os números de agora
    # 11/12/2026: Alterar, Incluir e Tirar produto no painel do pedido (o administrador com o
    # Pedidos inteiro e as equipes de venda do cadastro, M-925). Vem SEMPRE.
    extra["erp_pedido_produtos"] = erp_acesso.altera_produtos_do_pedido(user)
    # Sistema › Mudanças (17/11/2026): como o Histórico, a chave só aparece
    # para quem aprova; falha aqui nunca tranca o login.
    # 18/12/2026: `mudancas_ver` = abre a tela (a lista e o detalhe): quem aprova e quem tem a
    # caixinha Mudanças (Ver) do cadastro. `mudancas` continua só de quem aprova (os botões).
    # Para os outros, as duas nem existem.
    try:
        async with session.begin_nested():
            if await sistema_mudancas.pode_aprovar(session, user):
                extra["mudancas"] = True
                extra["mudancas_ver"] = True
            elif sistema_mudancas.so_ve(user):
                extra["mudancas_ver"] = True
    except Exception:  # noqa: BLE001
        logger.warning("mudancas_me_falhou")
    # Prévia 176 (17/12/2026, dono: "Caixinha ou responsável"): a aba Cadastros › Imobilizado é de
    # quem tem a caixinha ou responde por algum bem, de qualquer status (a tela mostra os baixados
    # ao responsável). Vem SEMPRE, true ou false; falha aqui nunca tranca o login (fica false).
    extra["imobilizado_responsavel"] = False
    try:
        async with session.begin_nested():
            extra["imobilizado_responsavel"] = (
                await session.scalar(
                    select(Imobilizado.id).where(Imobilizado.responsavel_id == user.id).limit(1)
                )
            ) is not None
    except Exception:  # noqa: BLE001
        logger.warning("imobilizado_me_falhou")
        extra["imobilizado_responsavel"] = False
    return JSONResponse({**out.model_dump(mode="json"), **extra})
