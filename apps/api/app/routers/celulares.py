"""Admin › Celulares (09/12/2026): ver e mexer na tela do celular de prontidão.

Ver app/celulares/__init__.py (o caminho inteiro) e o plano do dono em
relatorios/celulares_prontidao/plano.md.

Só o dono e os admins de CELULARES_USUARIOS (app/celulares/acesso.py). Todas
as respostas saem com `Cache-Control: no-store`.

- GET    /api/celulares                    lista (com a bolinha: o controle respondeu?)
- POST   /api/celulares                    cadastra
- GET    /api/celulares/servidor           o que o preparo precisa (host, porta, chave do servidor)
- GET    /api/celulares/{id}               um celular
- PATCH  /api/celulares/{id}               edita / desativa (`ativo`)
- POST   /api/celulares/{id}/abrir         segundo código → liga a captura e devolve o ticket
- POST   /api/celulares/{id}/encerrar      para a captura e fecha a sessão
- WS     /api/celulares/{id}/tela          a tela (noVNC); ticket no subprotocolo "tkt.<ticket>"
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import urlsplit

import jwt
import structlog
from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response, WebSocket
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

import app.db as _db
from app.celulares import acesso, chaves, controle, historico, ponte, sessao
from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_admin
from app.models import User
from app.models.celular import Celular
from app.routers.auth import _client_ip
from app.security import senha_extra
from app.security.cipher import decrypt_bytes, encrypt_bytes
from app.security.jwt import decode_session_token

logger = structlog.get_logger()

SEM_CACHE = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

# Freio do "Abrir" por pessoa (além dos 5 erros de código da senha extra).
ABRIR_LIMITE = 10
ABRIR_JANELA_S = 600
# A lista grava o "último sinal" no máximo uma vez por minuto por celular.
SINAL_GRAVAR_S = 60
USUARIO_TUNEL = "tunel"
HOST_KEY_ALIAS = "davinci-tunel"
CHAVE_SERVIDOR_ARQUIVO = "ssh_host_ed25519_key.pub"

_RX_SENHA_VNC = re.compile(r"^[\x21-\x7e]{6,8}$")
_RX_CHAVE_ACESSO = re.compile(r"^[A-Za-z0-9._-]{8,128}$")

# Origens aceitas no WebSocket (o cookie vai junto em qualquer site: sem esta
# conferência, outra página poderia abrir a tela com a sessão de quem a visita).
_ORIGENS_DEV = {
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:3001",
    "http://127.0.0.1:3001",
}
_ORIGENS_PROD = {"https://gestaoestoque.com", "https://www.gestaoestoque.com"}


async def require_celulares(user: Annotated[User, Depends(require_admin)]) -> User:
    if not acesso.liberado(user):
        raise HTTPException(403, detail={"code": "celulares_restrito"}, headers=SEM_CACHE)
    return user


def _sem_cache(response: Response) -> None:
    response.headers.update(SEM_CACHE)


router = APIRouter(prefix="/api/celulares", tags=["celulares"], dependencies=[Depends(_sem_cache)])
# O WebSocket fica num roteador à parte: sem as dependências HTTP.
router_tela = APIRouter(prefix="/api/celulares", tags=["celulares"])

Liberado = Annotated[User, Depends(require_celulares)]
Sessao = Annotated[AsyncSession, Depends(get_session)]
CelularId = Annotated[int, Path(ge=1, le=controle.ID_MAX)]


def _erro(status: int, code: str, **extra: Any) -> HTTPException:
    return HTTPException(status, detail={"code": code, **extra}, headers=SEM_CACHE)


# ------------------------------------------------------------------ esquemas


class CelularIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: str = Field(max_length=60)
    titular: str = Field(max_length=120)
    lojas: str | None = Field(default=None, max_length=500)
    observacao: str | None = Field(default=None, max_length=1000)
    chave_publica: str | None = Field(default=None, max_length=1000)
    senha_vnc: str | None = Field(default=None, max_length=64)
    chave_acesso: str | None = Field(default=None, max_length=200)


class CelularEditar(BaseModel):
    """Campo ausente ou null = fica como está. "" = apaga (lojas, observação,
    chave_publica, senha_vnc, chave_acesso)."""

    model_config = ConfigDict(extra="forbid")

    nome: str | None = Field(default=None, max_length=60)
    titular: str | None = Field(default=None, max_length=120)
    lojas: str | None = Field(default=None, max_length=500)
    observacao: str | None = Field(default=None, max_length=1000)
    chave_publica: str | None = Field(default=None, max_length=1000)
    senha_vnc: str | None = Field(default=None, max_length=64)
    chave_acesso: str | None = Field(default=None, max_length=200)
    ativo: bool | None = None


class SessaoOut(BaseModel):
    por: str | None = None
    desde: str | None = None
    estado: str | None = None
    minha: bool = False


class CelularOut(BaseModel):
    id: int
    nome: str
    titular: str
    lojas: str | None = None
    observacao: str | None = None
    ativo: bool
    tem_chave: bool
    impressao_chave: str | None = None
    tem_senha_vnc: bool
    tem_chave_acesso: bool
    porta_vnc: int
    porta_ctl: int
    # inativo | sem_chave | offline | sem_resposta | pronto | em_uso | nao_sondado
    estado: str
    online: bool
    tela_ligada: bool | None = None
    ultimo_sinal_em: datetime | None = None
    sessao: SessaoOut | None = None
    criado_em: datetime | None = None
    atualizado_em: datetime | None = None


class AbrirIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(max_length=200)


class AbrirOut(BaseModel):
    ticket: str
    senha_vnc: str
    ws_path: str
    subprotocolos: list[str]
    sessao_id: str
    ticket_expira_s: int
    sessao_max_s: int
    ocioso_s: int
    substituiu: bool


class EncerrarOut(BaseModel):
    ok: bool = True
    parou: bool
    erro: str | None = None
    havia_sessao: bool


class ServidorOut(BaseModel):
    host: str
    porta: int
    usuario: str
    host_key_alias: str
    chave_servidor: str | None = None
    known_hosts: str | None = None
    # sem_pasta | sem_arquivo | ok | diferente | erro
    arquivo_chaves: str


# ------------------------------------------------------------------ ajudantes


def _limpo(texto: str | None) -> str | None:
    if texto is None:
        return None
    texto = texto.strip()
    return texto or None


def _obrigatorio(texto: str | None, code: str) -> str:
    v = _limpo(texto)
    if not v:
        raise _erro(422, code)
    return v


def _chave(texto: str) -> str:
    try:
        return chaves.normalizar(texto)
    except chaves.ChaveInvalidaError as e:
        raise _erro(422, "chave_invalida", motivo=str(e)) from None


def _senha_vnc(texto: str) -> bytes:
    if not _RX_SENHA_VNC.match(texto):
        # O VNC só usa os 8 primeiros caracteres: mais que isso seria enganar.
        raise _erro(422, "senha_vnc_invalida")
    return encrypt_bytes(texto.encode())


def _chave_acesso(texto: str) -> bytes:
    if not _RX_CHAVE_ACESSO.match(texto):
        raise _erro(422, "chave_acesso_invalida")
    return encrypt_bytes(texto.encode())


async def _carregar(session: AsyncSession, celular_id: int) -> Celular:
    c = await session.get(Celular, celular_id)
    if c is None:
        raise _erro(404, "celular_nao_encontrado")
    return c


async def _conferir_repetidos(session: AsyncSession, c: Celular) -> None:
    q = select(Celular.id).where(func.lower(Celular.nome) == c.nome.lower())
    if c.id is not None:
        q = q.where(Celular.id != c.id)
    if (await session.execute(q)).first():
        raise _erro(409, "nome_repetido")
    if c.chave_publica:
        q = select(Celular.id).where(Celular.chave_publica == c.chave_publica)
        if c.id is not None:
            q = q.where(Celular.id != c.id)
        if (await session.execute(q)).first():
            raise _erro(409, "chave_repetida")


def _integridade(e: IntegrityError) -> HTTPException:
    texto = str(e.orig) if e.orig is not None else str(e)
    if "id_faixa" in texto:
        return _erro(409, "limite_celulares")
    if "chave_publica" in texto:
        return _erro(409, "chave_repetida")
    if "nome" in texto:
        return _erro(409, "nome_repetido")
    return _erro(409, "conflito")


async def _trava(celular_id: int) -> dict | None:
    try:
        return await sessao.ler_trava(celular_id)
    except Exception:  # noqa: BLE001 - Redis fora: a lista mostra sem a sessão
        logger.warning("celulares_redis_indisponivel")
        return None


def _saida(
    c: Celular, *, user: User, trava: dict | None, sinal: controle.Sinal | None
) -> CelularOut:
    if not c.ativo:
        estado, online, tela = "inativo", False, None
    elif not c.chave_publica:
        estado, online, tela = "sem_chave", False, None
    elif trava is not None:
        estado, online, tela = "em_uso", True, None
    elif sinal is None:
        estado, online, tela = "nao_sondado", False, None
    else:
        estado, online, tela = sinal.estado, sinal.online, sinal.tela_ligada
    return CelularOut(
        id=c.id,
        nome=c.nome,
        titular=c.titular,
        lojas=c.lojas,
        observacao=c.observacao,
        ativo=c.ativo,
        tem_chave=bool(c.chave_publica),
        impressao_chave=chaves.impressao(c.chave_publica),
        tem_senha_vnc=c.senha_vnc_enc is not None,
        tem_chave_acesso=c.chave_acesso_enc is not None,
        porta_vnc=controle.porta_vnc(c.id),
        porta_ctl=controle.porta_ctl(c.id),
        estado=estado,
        online=online,
        tela_ligada=tela,
        ultimo_sinal_em=c.ultimo_sinal_em,
        sessao=(
            SessaoOut(
                por=trava.get("nome"),
                desde=trava.get("inicio"),
                estado=trava.get("estado"),
                minha=trava.get("u") == str(user.id),
            )
            if trava
            else None
        ),
        criado_em=c.criado_em,
        atualizado_em=c.atualizado_em,
    )


async def _com_sinal(
    session: AsyncSession, lista: list[Celular], user: User, sondar: bool
) -> list[CelularOut]:
    travas = await asyncio.gather(*(_trava(c.id) for c in lista))
    alvos = [
        (i, c)
        for i, c in enumerate(lista)
        if sondar and c.ativo and c.chave_publica and travas[i] is None
    ]
    sinais: list[controle.Sinal | None] = [None] * len(lista)
    if alvos:
        vistos = await asyncio.gather(*(controle.sondar(c.id) for _, c in alvos))
        for (i, _), s in zip(alvos, vistos, strict=True):
            sinais[i] = s
    agora = datetime.now(UTC)
    vistos_agora = [
        c
        for i, c in enumerate(lista)
        if ((sinais[i] is not None and sinais[i].online) or travas[i] is not None)
        and (
            c.ultimo_sinal_em is None
            or agora - c.ultimo_sinal_em > timedelta(seconds=SINAL_GRAVAR_S)
        )
    ]
    if vistos_agora:
        # UPDATE direto: o "último sinal" não é edição (não mexe no atualizado_em)
        # e a leitura (GET) não marca o Histórico.
        try:
            await session.execute(
                update(Celular)
                .where(Celular.id.in_([c.id for c in vistos_agora]))
                .values(ultimo_sinal_em=agora, atualizado_em=Celular.atualizado_em)
                .execution_options(synchronize_session=False)
            )
            await session.commit()
            for c in vistos_agora:
                set_committed_value(c, "ultimo_sinal_em", agora)
        except Exception:  # noqa: BLE001 - o sinal é só informação
            await session.rollback()
            logger.warning("celulares_sinal_nao_gravado")
    return [_saida(c, user=user, trava=travas[i], sinal=sinais[i]) for i, c in enumerate(lista)]


def _host_publico() -> str:
    s = get_settings()
    if s.celulares_tunel_host_publico:
        return s.celulares_tunel_host_publico
    return urlsplit(s.app_url).hostname or "localhost"


def _chave_servidor() -> str | None:
    pasta = (get_settings().celulares_publico_dir or "").strip()
    if not pasta:
        return None
    try:
        with open(f"{pasta}/{CHAVE_SERVIDOR_ARQUIVO}", encoding="ascii") as f:
            return chaves.normalizar(f.read(2000))
    except (OSError, UnicodeDecodeError, chaves.ChaveInvalidaError):
        return None


async def _encerrar_sessao(celular_id: int, motivo: str, *, por: str | None) -> bool:
    """Para a sessão aberta (se houver): marca a viva e tira a trava. Sem ponte
    rodando aqui (só reservada), manda o stop (com ponte, ela manda ao fechar).
    Devolve se havia alguma."""
    viva = sessao.pedir_parada(celular_id, motivo, por=por)
    trava = None
    with contextlib.suppress(Exception):
        trava = await sessao.soltar_qualquer(celular_id)
    if viva is None and trava is not None:
        with contextlib.suppress(controle.ControleError):
            await controle.comando(celular_id, "stop", espera=5)
        controle.esquecer(celular_id)
    return viva is not None or trava is not None


def _nome(user: User) -> str:
    return user.name or user.email or str(user.id)


# ------------------------------------------------------------------ rotas


@router.get("", response_model=list[CelularOut])
async def listar(session: Sessao, user: Liberado, sondar: bool = True) -> list[CelularOut]:
    lista = list(
        (
            await session.execute(
                select(Celular).order_by(Celular.ativo.desc(), func.lower(Celular.nome))
            )
        )
        .scalars()
        .all()
    )
    return await _com_sinal(session, lista, user, sondar)


@router.post("", response_model=CelularOut, status_code=201)
async def cadastrar(body: CelularIn, session: Sessao, user: Liberado) -> CelularOut:
    c = Celular(
        nome=_obrigatorio(body.nome, "nome_vazio"),
        titular=_obrigatorio(body.titular, "titular_vazio"),
        lojas=_limpo(body.lojas),
        observacao=_limpo(body.observacao),
        chave_publica=_chave(body.chave_publica) if _limpo(body.chave_publica) else None,
        senha_vnc_enc=_senha_vnc(body.senha_vnc) if body.senha_vnc else None,
        chave_acesso_enc=_chave_acesso(body.chave_acesso) if body.chave_acesso else None,
        ativo=True,
    )
    await _conferir_repetidos(session, c)
    session.add(c)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise _integridade(e) from None
    await session.refresh(c)
    await chaves.sincronizar(session)
    return _saida(c, user=user, trava=None, sinal=None)


@router.get("/servidor", response_model=ServidorOut)
async def servidor(session: Sessao, _user: Liberado) -> ServidorOut:
    s = get_settings()
    chave = _chave_servidor()
    celulares = (await session.execute(select(Celular))).scalars().all()
    return ServidorOut(
        host=_host_publico(),
        porta=s.celulares_tunel_porta_publica,
        usuario=USUARIO_TUNEL,
        host_key_alias=HOST_KEY_ALIAS,
        chave_servidor=chave,
        known_hosts=f"{HOST_KEY_ALIAS} {chave}" if chave else None,
        arquivo_chaves=chaves.situacao_arquivo(chaves.conteudo(celulares)),
    )


@router.get("/{celular_id}", response_model=CelularOut)
async def ver(celular_id: CelularId, session: Sessao, user: Liberado) -> CelularOut:
    c = await _carregar(session, celular_id)
    return (await _com_sinal(session, [c], user, True))[0]


@router.patch("/{celular_id}", response_model=CelularOut)
async def editar(
    celular_id: CelularId, body: CelularEditar, session: Sessao, user: Liberado
) -> CelularOut:
    c = await _carregar(session, celular_id)
    chave_antes, ativo_antes = c.chave_publica, c.ativo
    if body.nome is not None:
        c.nome = _obrigatorio(body.nome, "nome_vazio")
    if body.titular is not None:
        c.titular = _obrigatorio(body.titular, "titular_vazio")
    if body.lojas is not None:
        c.lojas = _limpo(body.lojas)
    if body.observacao is not None:
        c.observacao = _limpo(body.observacao)
    if body.chave_publica is not None:
        c.chave_publica = _chave(body.chave_publica) if _limpo(body.chave_publica) else None
    if body.senha_vnc is not None:
        c.senha_vnc_enc = _senha_vnc(body.senha_vnc) if body.senha_vnc else None
    if body.chave_acesso is not None:
        c.chave_acesso_enc = _chave_acesso(body.chave_acesso) if body.chave_acesso else None
    if body.ativo is not None:
        c.ativo = body.ativo
    await _conferir_repetidos(session, c)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise _integridade(e) from None
    await session.refresh(c)
    if (ativo_antes and not c.ativo) or (chave_antes and chave_antes != c.chave_publica):
        # Desativado ou com a chave trocada: a sessão aberta cai já (o túnel
        # derruba a conexão SSH antiga quando o arquivo muda).
        await _encerrar_sessao(c.id, "desativado", por=_nome(user))
    await chaves.sincronizar(session)
    return _saida(c, user=user, trava=await _trava(c.id), sinal=None)


@router.post("/{celular_id}/abrir", response_model=AbrirOut)
async def abrir(
    celular_id: CelularId, body: AbrirIn, request: Request, session: Sessao, user: Liberado
) -> AbrirOut:
    c = await _carregar(session, celular_id)
    ip = _client_ip(request)
    caminho = f"/api/celulares/{celular_id}/abrir"

    async def falha(status: int, code: str, **extra: Any) -> HTTPException:
        motivo = historico.MOTIVOS.get(code, code)
        if extra.get("detalhe"):
            motivo = f"{motivo} ({extra['detalhe']})"
        await historico.registrar(
            user=user,
            acao=historico.NAO_ABRIU,
            celular=c,
            status=status,
            itens=[motivo],
            rota="/api/celulares/{celular_id}/abrir",
            caminho=caminho,
            ip=ip,
        )
        return _erro(status, code, **extra)

    if not await sessao.contar_abertura(user.id, limite=ABRIR_LIMITE, janela_s=ABRIR_JANELA_S):
        raise await falha(429, "muitas_aberturas")
    try:
        await senha_extra.conferir_senha(body.password, user_id=user.id, escopo="celulares")
    except HTTPException as e:
        code = (e.detail or {}).get("code") if isinstance(e.detail, dict) else None
        # 403 e não 401: 401 derruba a sessão no navegador (mesmo motivo do
        # certificado em company_certificates).
        raise await falha(429 if e.status_code == 429 else 403, code or "wrong_password") from None
    if not c.ativo:
        raise await falha(409, "inativo")
    if not c.chave_publica:
        raise await falha(409, "sem_chave")
    if c.senha_vnc_enc is None:
        raise await falha(409, "sem_senha_vnc")
    try:
        senha_vnc = decrypt_bytes(c.senha_vnc_enc).decode()
    except Exception:  # noqa: BLE001
        logger.error("celulares_senha_vnc_decrypt_falhou", celular_id=c.id)
        raise await falha(500, "decrypt_failed") from None

    try:
        trava, anterior = await sessao.reservar(c.id, user_id=user.id, nome=_nome(user))
    except sessao.EmUsoError as e:
        raise await falha(
            409, "em_uso", por=e.trava.get("nome"), desde=e.trava.get("inicio")
        ) from None
    except Exception:  # noqa: BLE001 - sem Redis não há ticket nem trava
        logger.warning("celulares_redis_indisponivel")
        raise await falha(503, "redis_indisponivel") from None
    if anterior is not None:
        # A mesma pessoa abriu de novo: a sessão velha fecha sozinha (sem
        # parar a captura, que a nova vai usar).
        sessao.pedir_parada(c.id, "substituida", por=_nome(user))

    try:
        resposta = await controle.comando(c.id, "start")
        if resposta not in ("ok", "ok ligado"):
            raise controle.ControleError("celular_erro", resposta[:40])
    except controle.ControleError as e:
        with contextlib.suppress(Exception):
            await sessao.soltar(c.id, trava["sid"])
        status = 504 if e.code == "celular_sem_resposta" else 502
        raise await falha(status, e.code, detalhe=e.detalhe or None) from None
    finally:
        controle.esquecer(c.id)

    ticket = await sessao.criar_ticket(user_id=user.id, celular_id=c.id, sid=trava["sid"])
    s = get_settings()
    itens = [f"início {historico.hora(datetime.now(UTC))}"]
    if anterior is not None:
        itens.append("abriu de novo (a aba anterior fecha)")
    await historico.registrar(
        user=user,
        acao=historico.ABRIU,
        celular=c,
        status=200,
        itens=itens,
        rota="/api/celulares/{celular_id}/abrir",
        caminho=caminho,
        ip=ip,
    )
    return AbrirOut(
        ticket=ticket,
        senha_vnc=senha_vnc,
        ws_path=f"/api/celulares/{c.id}/tela",
        subprotocolos=["binary", f"tkt.{ticket}"],
        sessao_id=trava["sid"],
        ticket_expira_s=sessao.TICKET_S,
        sessao_max_s=max(1, s.celulares_sessao_max_min) * 60,
        ocioso_s=max(1, s.celulares_ocioso_min) * 60,
        substituiu=anterior is not None,
    )


@router.post("/{celular_id}/encerrar", response_model=EncerrarOut)
async def encerrar(
    celular_id: CelularId, request: Request, session: Sessao, user: Liberado
) -> EncerrarOut:
    c = await _carregar(session, celular_id)
    # Marca a sessão viva ANTES do stop: ao cair por causa dele, a ponte já
    # sabe que foi o botão (não grava de novo nem manda outro stop).
    viva = sessao.pedir_parada(c.id, "botao", por=_nome(user))
    trava = None
    with contextlib.suppress(Exception):
        trava = await sessao.soltar_qualquer(c.id)
    inicio = viva.inicio if viva is not None else _quando(trava.get("inicio") if trava else None)
    parou, erro = True, None
    try:
        await controle.comando(c.id, "stop")
    except controle.ControleError as e:
        parou, erro = False, e.code
    finally:
        controle.esquecer(c.id)
    fim = datetime.now(UTC)
    havia = viva is not None or trava is not None
    itens = []
    if havia:
        itens += [f"{historico.hora(inicio)}–{historico.hora(fim)}", historico.duracao(inicio, fim)]
        dono = (viva.nome if viva is not None else (trava or {}).get("nome")) or ""
        if dono and dono != _nome(user):
            itens.append(f"sessão de {dono}")
    else:
        itens.append("sem sessão aberta")
    if not parou:
        motivo_stop = historico.MOTIVOS.get(erro, erro)
        itens.append(f"{historico.MOTIVOS['desligar_falhou']} ({motivo_stop})")
    await historico.registrar(
        user=user,
        acao=historico.ENCERROU,
        celular=c,
        status=200,
        itens=itens,
        rota="/api/celulares/{celular_id}/encerrar",
        caminho=f"/api/celulares/{celular_id}/encerrar",
        ip=_client_ip(request),
    )
    return EncerrarOut(parou=parou, erro=erro, havia_sessao=havia)


def _quando(texto: str | None) -> datetime | None:
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto)
    except ValueError:
        return None


# ------------------------------------------------------------------ a tela (WebSocket)


def origem_permitida(origem: str | None) -> bool:
    if not origem:
        return False
    s = get_settings()
    partes = urlsplit(s.app_url)
    permitidas = {f"{partes.scheme}://{partes.netloc}".lower()}
    permitidas |= _ORIGENS_PROD if s.is_prod else _ORIGENS_DEV
    return origem.strip().rstrip("/").lower() in permitidas


async def _usuario_do_cookie(token: str | None) -> User | None:
    """Como deps.auth.get_current_user, mas com sessão de banco curta: a tela
    fica aberta por minutos e não pode segurar uma conexão do banco."""
    if not token:
        return None
    try:
        payload = decode_session_token(token)
    except jwt.PyJWTError:
        return None
    sub = payload.get("sub")
    if not sub:
        return None
    async with _db.SessionLocal() as s:
        return (await s.execute(select(User).where(User.open_id == sub))).scalar_one_or_none()


async def _celular(celular_id: int) -> Celular | None:
    async with _db.SessionLocal() as s:
        return await s.get(Celular, celular_id)


def _ip_ws(ws: WebSocket) -> str | None:
    fwd = ws.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return ws.client.host if ws.client else None


@router_tela.websocket("/{celular_id}/tela")
async def tela(websocket: WebSocket, celular_id: int) -> None:
    rota = "/api/celulares/{celular_id}/tela"
    caminho = f"/api/celulares/{celular_id}/tela"
    # Antes de aceitar: origem e pessoa. Recusa aqui = o navegador vê 403.
    if not (1 <= celular_id <= controle.ID_MAX) or not origem_permitida(
        websocket.headers.get("origin")
    ):
        await websocket.close(code=1008)
        return
    user = await _usuario_do_cookie(websocket.cookies.get(get_settings().cookie_name))
    if not acesso.liberado(user):
        await websocket.close(code=1008)
        return
    protocolos = list(websocket.scope.get("subprotocols") or [])
    do_protocolo = next((p for p in protocolos if p.startswith("tkt.")), None)
    ticket = do_protocolo[4:] if do_protocolo else websocket.query_params.get("ticket")
    escolhido = "binary" if "binary" in protocolos else do_protocolo
    await websocket.accept(subprotocol=escolhido)
    ip = _ip_ws(websocket)

    c = await _celular(celular_id)

    async def recusar(code: str, ws_code: int, texto: str, status: int) -> None:
        await historico.registrar(
            user=user,
            acao=historico.NAO_ABRIU,
            celular=c or Celular(id=celular_id, nome=f"celular {celular_id}", titular=""),
            status=status,
            itens=[historico.MOTIVOS.get(code, code)],
            rota=rota,
            caminho=caminho,
            metodo="GET",
            ip=ip,
        )
        with contextlib.suppress(Exception):
            await websocket.close(code=ws_code, reason=texto)

    try:
        dados = await sessao.usar_ticket(ticket)
        trava = await sessao.ler_trava(celular_id)
    except Exception:  # noqa: BLE001
        logger.warning("celulares_redis_indisponivel")
        await websocket.close(code=4500, reason="Erro na ponte")
        return
    if not dados or dados.get("u") != str(user.id) or dados.get("c") != celular_id:
        await recusar("ticket_invalido", 4401, "Ticket inválido", 403)
        return
    if c is None or not c.ativo:
        await recusar("inativo", 4404, "Celular desativado", 404)
        return
    if not trava or trava.get("sid") != dados.get("s"):
        await recusar("sessao_trocada", 4409, "Sessão não está mais reservada", 409)
        return
    with contextlib.suppress(Exception):
        await sessao.renovar(celular_id, trava["sid"])

    viva = sessao.SessaoViva(
        celular_id=celular_id,
        sid=trava["sid"],
        user_id=str(user.id),
        nome=_nome(user),
        inicio=_quando(trava.get("inicio")) or datetime.now(UTC),
    )

    async def ao_terminar(motivo: str) -> None:
        fim = datetime.now(UTC)
        erro_stop = None
        # Substituída: a sessão nova da mesma pessoa usa a captura. Botão: o
        # "Encerrar" já mandou o stop.
        if motivo != "substituida" and viva.parar_motivo != "botao":
            try:
                await controle.comando(celular_id, "stop")
            except controle.ControleError as e:
                erro_stop = e.code
            finally:
                controle.esquecer(celular_id)
        if motivo == "botao":
            return  # o "Encerrar" já gravou no Histórico
        texto = historico.MOTIVOS.get(motivo, motivo)
        if motivo == "tempo_maximo":
            texto += f" ({get_settings().celulares_sessao_max_min} min)"
        elif motivo == "ocioso":
            texto += f" por {get_settings().celulares_ocioso_min} min"
        elif viva.por and motivo in ("desativado", "substituida"):
            texto += f" por {viva.por}"
        itens = [
            f"{historico.hora(viva.inicio)}–{historico.hora(fim)}",
            historico.duracao(viva.inicio, fim),
            texto,
        ]
        if erro_stop:
            motivo_stop = historico.MOTIVOS.get(erro_stop, erro_stop)
            itens.append(f"{historico.MOTIVOS['desligar_falhou']} ({motivo_stop})")
        await historico.registrar(
            user=user,
            acao=historico.FECHOU,
            celular=c,
            status=200,
            itens=itens,
            rota=rota,
            caminho=caminho,
            metodo="GET",
            ip=ip,
        )

    await ponte.rodar(websocket, viva=viva, ao_terminar=ao_terminar)


# ------------------------------------------------------------------ logs

_RX_TICKET_LOG = re.compile(r"((?:[?&]ticket=)|(?:tkt\.))[A-Za-z0-9_-]+")


def mascarar_ticket_no_log() -> None:
    """O ticket (uso único, 60 s) nunca deve aparecer em log. O jeito certo é o
    subprotocolo, mas se vier no endereço (?ticket=), o uvicorn escreve o
    endereço ao aceitar o WebSocket (logger "uvicorn.error") e no log de acesso."""

    class _Mascara(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            args = record.args
            if isinstance(args, tuple) and args:
                record.args = tuple(
                    _RX_TICKET_LOG.sub(r"\1***", a) if isinstance(a, str) else a for a in args
                )
            if isinstance(record.msg, str):
                record.msg = _RX_TICKET_LOG.sub(r"\1***", record.msg)
            return True

    for nome in ("uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(nome)
        if not any(getattr(f, "_celulares", False) for f in lg.filters):
            f = _Mascara()
            f._celulares = True  # type: ignore[attr-defined]
            lg.addFilter(f)
