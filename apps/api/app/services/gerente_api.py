"""A API inteira do DaVinci para o gerente que o administrador liberou (o Gerentão).

Eduardo, 15/12/2026: "pode liberar ela toda [...] só lembre de sempre avisar ele e orientar". O
gerente com `api_toda` entra nas rotas de pessoa com a senha dele (`X-Gerente-Token`), como um
administrador com nome próprio. Três coisas o servidor garante, sem depender de o agente lembrar:

1. SENHA, ACESSO E PAGAMENTO são do Eduardo: essas rotas respondem 403 (`gerente_regras`).
2. ANTES DE CADA GRAVAÇÃO ELE É AVISADO: a primeira chamada não grava nada e volta 428 com os
   cuidados daquela rota e um código. O código vale 10 minutos, uma vez, e só para a mesma ação
   (mesmo método, endereço, filtros e corpo). Na segunda chamada vão o código e o motivo.
3. TUDO FICA NO HISTÓRICO, com o nome do gerente, o motivo e "via gerente" (historico/middleware).

Quem chama é `deps/auth.get_current_user`, o único ponto por onde passa o login de pessoa. Rota que
não usa esse login (robôs, webhooks, links públicos) não aceita esta senha.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote

import structlog
from fastapi import HTTPException, Request, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from app.config import get_settings
from app.historico import nomes
from app.historico.contexto import ator_atual, identificar
from app.models import GerenteAgente, User, UserRole, UserStatus
from app.models.user import LOGIN_DE_GERENTE
from app.services import gerente_regras, nome_usuario
from app.services.rate_limit import RateLimitError, sliding_window_check

logger = structlog.get_logger()

CABECALHO = "x-gerente-token"
VIA = "gerente"  # o `via` do Histórico
DOMINIO = "openbot.hadken.com"  # da empresa e sem caixa de e-mail: nenhum código de login chega

CARIMBO = timedelta(minutes=1)  # o último uso da senha: no máximo uma escrita por minuto
CHAMADAS_POR_MINUTO = 120  # por gerente
VALE_SEGUNDOS = 10 * 60
MOTIVO_MINIMO = 10
MOTIVO_MAXIMO = 300
LEITURA = {"GET", "HEAD", "OPTIONS"}


async def agente_da_senha(session: AsyncSession, senha: str | None) -> GerenteAgente:
    """O gerente dono da senha: vazia, errada ou revogada = 401. Depois, o limite de chamadas (o
    Redis fora do ar não fecha a porta: ela existe para ver o que está com problema)."""
    senha = (senha or "").strip()
    row = None
    if senha:
        row = (
            await session.execute(
                select(GerenteAgente)
                .outerjoin(User, User.id == GerenteAgente.user_id)
                .where(
                    GerenteAgente.token_hash == hashlib.sha256(senha.encode()).hexdigest(),
                    GerenteAgente.revoked_at.is_(None),
                    # suspenso em Cadastros › Usuários: não entra em nada, nem na porta de leitura
                    or_(GerenteAgente.user_id.is_(None), User.status == UserStatus.ACTIVE),
                )
            )
        ).scalar_one_or_none()
    if row is None:
        raise HTTPException(401, detail={"code": "gerente_agente_unauthorized"})
    agora = datetime.now(UTC)
    if row.last_used_at is None or row.last_used_at < agora - CARIMBO:
        row.last_used_at = agora
        await session.commit()
    try:
        await sliding_window_check(
            key=f"gerente-agente:rl:{row.id}", limit=CHAMADAS_POR_MINUTO, window_seconds=60
        )
    except RateLimitError as e:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "muitas_chamadas"},
            headers={"Retry-After": str(e.retry_after)},
        ) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("gerente_agente_limite_sem_redis", err=type(e).__name__)
    return row


def usuario_do_gerente(agente: GerenteAgente) -> User:
    """O usuário administrador com que o gerente aparece no DaVinci (Histórico, "criado por")."""
    return User(
        open_id=f"{LOGIN_DE_GERENTE}{agente.id}",
        email=f"gerente-{agente.id.hex[:12]}@{DOMINIO}",
        name=nome_usuario.arrumar(agente.nome),
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
        permissions={},
    )


async def usuario_para(session: AsyncSession, agente: GerenteAgente) -> User:
    """O usuário do gerente que está sendo cadastrado. O nome não repete em Usuários (M-950): o do
    gerente revogado, que troca de senha com o mesmo nome, volta a valer. 409 com o nome de uma
    pessoa, ou de um gerente que ainda tem senha."""
    tem = await nome_usuario.achar(session, agente.nome, aceita_email=False)
    if tem is None:
        novo = usuario_do_gerente(agente)
        session.add(novo)
        return novo
    if not tem.e_gerente_openbot or tem.disabled_at is None:
        raise HTTPException(409, detail={"code": "nome_de_usuario"})
    # Cortado só em Cadastros › Usuários, sem revogar: a senha antiga voltaria a valer com ele.
    com_senha = select(GerenteAgente.id).where(
        GerenteAgente.user_id == tem.id, GerenteAgente.revoked_at.is_(None)
    )
    if await session.scalar(com_senha.limit(1)) is not None:
        raise HTTPException(409, detail={"code": "nome_repetido"})  # a frase manda revogar antes
    tem.status, tem.disabled_at = UserStatus.ACTIVE, None
    return tem


async def entrar(request: Request, session: AsyncSession, senha: str) -> User:
    """O usuário do gerente, para o pedido seguir como o de um administrador."""
    agente = await agente_da_senha(session, senha)
    if not agente.api_toda:
        raise HTTPException(403, detail={"code": "so_leitura_das_areas"})
    user = await session.get(User, agente.user_id) if agente.user_id else None
    if user is None or user.status != UserStatus.ACTIVE:
        raise HTTPException(401, detail={"code": "gerente_agente_unauthorized"})

    metodo, caminho = request.method, request.scope["path"]
    # O roteador aceita uma quebra de linha no fim do endereço, e ela esconderia a rota das regras.
    if any(ord(c) < 32 or ord(c) == 127 for c in caminho):
        raise HTTPException(400, detail={"code": "endereco_invalido"})
    if porque := gerente_regras.bloqueio(metodo, caminho):
        logger.warning("gerente_api_bloqueado", id=str(agente.id), metodo=metodo, caminho=caminho)
        raise HTTPException(403, detail={"code": "so_o_eduardo", "porque": porque})

    grava = metodo not in LEITURA or bool(nomes.GET_QUE_GRAVA.search(caminho))
    grava = grava or gerente_regras.leitura_que_grava(metodo, caminho)
    if grava and gerente_regras.so_consulta(metodo, caminho, request.query_params.multi_items()):
        grava = False
    motivo = await _confirmar(request, agente, metodo, caminho) if grava else None
    if grava and (ator := ator_atual()) is not None:
        # O Histórico decide pelo endereço se é ação de pessoa, e deixa de fora a leitura que grava
        # e o que a tela dispara sozinha. O que o gerente confirmou é ação dele, sempre.
        ator.motivo = motivo
        ator.escrita = ator.grava = True
    await identificar(session, user, via=VIA)
    if grava:
        logger.info("gerente_api_gravacao", id=str(agente.id), metodo=metodo, caminho=caminho)
    return user


async def _confirmar(request: Request, agente: GerenteAgente, metodo: str, caminho: str) -> str:
    """O aviso antes de gravar. Devolve o motivo, ou levanta 428 com os cuidados e o código novo."""
    if achado := gerente_regras.campo_so_dele(metodo, caminho, *await _campos(request)):
        raise HTTPException(
            403, detail={"code": "campo_so_do_eduardo", "campo": achado[0], "porque": achado[1]}
        )
    acao = await _impressao(request, agente)
    codigo = request.headers.get("x-gerente-confirma", "").strip()
    if not codigo or not _codigo_vale(codigo, acao):
        raise HTTPException(
            status.HTTP_428_PRECONDITION_REQUIRED,
            detail={
                "code": "confirme_antes" if not codigo else "confirmacao_nao_vale",
                "acao": f"{metodo} {caminho}",
                "cuidados": gerente_regras.cuidados(metodo, caminho),
                "confirmacao": _novo_codigo(acao),
                "vale_minutos": VALE_SEGUNDOS // 60,
            },
        )
    motivo = " ".join(unquote(request.headers.get("x-gerente-motivo", "")).split())[:MOTIVO_MAXIMO]
    if len(motivo) < MOTIVO_MINIMO:
        raise HTTPException(422, detail={"code": "motivo_obrigatorio", "minimo": MOTIVO_MINIMO})
    if not await _primeira_vez(codigo):
        raise HTTPException(409, detail={"code": "confirmacao_usada"})
    return motivo


def _e_formulario(request: Request) -> bool:
    tipo = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    return tipo in ("multipart/form-data", "application/x-www-form-urlencoded")


async def _campos(request: Request) -> tuple[object, list[str]]:
    """(o corpo aberto, os nomes do endereço e do formulário). Sem `content-type` o FastAPI também
    lê o corpo como JSON, então o tipo não decide nada aqui."""
    nomes = list(request.query_params)
    if _e_formulario(request):
        return None, [*nomes, *(await request.form())]
    try:
        return json.loads(await request.body() or b"null"), nomes
    except (ValueError, RecursionError):
        return None, nomes  # a rota também não abre


async def _impressao(request: Request, agente: GerenteAgente) -> str:
    """A ação exata: quem, método, endereço, filtros e corpo. Mudou algo, o código não vale."""
    corpo = hashlib.sha256()
    if _e_formulario(request):
        # O FastAPI já abriu o formulário (o corpo cru não dá para ler de novo): vale cada campo,
        # numa lista em JSON, para o fim de um não se confundir com o começo do outro.
        campos: list[list[str | None]] = []
        for nome, valor in (await request.form()).multi_items():
            if isinstance(valor, UploadFile):
                arquivo = hashlib.sha256()
                await valor.seek(0)
                while pedaco := await valor.read(1024 * 1024):
                    arquivo.update(pedaco)
                await valor.seek(0)
                campos.append([nome, arquivo.hexdigest(), valor.filename, valor.content_type])
            else:
                campos.append([nome, valor])
        corpo.update(json.dumps(campos).encode())
    else:
        corpo.update(await request.body())
    partes = (
        str(agente.id),
        request.method,
        request.scope["path"],
        request.scope.get("query_string", b"").decode("latin-1"),
        corpo.hexdigest(),
    )
    return hashlib.sha256("\n".join(partes).encode()).hexdigest()


def _assinar(acao: str, ts: int) -> str:
    chave = get_settings().jwt_secret.encode()
    return hmac.new(chave, f"gerente-confirma:{acao}:{ts}".encode(), hashlib.sha256).hexdigest()


def _novo_codigo(acao: str) -> str:
    ts = int(time.time())
    return f"{ts}.{_assinar(acao, ts)[:32]}"


def _codigo_vale(codigo: str, acao: str) -> bool:
    ts_txt, sep, assinatura = codigo.partition(".")
    # só o número como ele foi escrito: com um zero na frente, o mesmo código passaria por outro
    if not sep or not re.fullmatch(r"[1-9][0-9]{0,11}", ts_txt):
        return False
    idade = time.time() - int(ts_txt)
    if not -5 <= idade <= VALE_SEGUNDOS:
        return False
    return hmac.compare_digest(assinatura.encode(), _assinar(acao, int(ts_txt))[:32].encode())


async def _primeira_vez(codigo: str) -> bool:
    """O código serve uma vez só: repetir a chamada não repete a gravação. Sem Redis não há como
    saber, então não grava (503): nota ou mensagem em dobro é pior do que esperar."""
    from app.redis_client import redis

    chave = "gerente-api:usado:" + hashlib.sha256(codigo.encode()).hexdigest()
    try:
        return bool(await redis.set(chave, "1", ex=VALE_SEGUNDOS + 60, nx=True))
    except Exception as e:  # noqa: BLE001
        logger.warning("gerente_api_sem_redis", err=type(e).__name__)
        raise HTTPException(503, detail={"code": "sem_conferencia_agora"}) from e
