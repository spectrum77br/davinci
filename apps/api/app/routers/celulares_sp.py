"""Rotas da ponte de São Paulo (10/12/2026): máquina, não pessoa.

Ver app/celulares/sp.py (o porquê e o caminho). A SP (tela-sp.hadken.com)
passa os bytes da tela; aqui ficam a regra e o Histórico:

- GET  /api/celulares-sp/chaves   o authorized_keys do túnel da SP (só a porta da tela)
- POST /api/celulares-sp/estado   o que a SP tem: o authorized_keys do disco de lá e
                                  os avisos da vigia do túnel de lá (a cada 60 s)
- POST /api/celulares-sp/entrar   gasta o ticket e confere tudo, como a rota WebSocket da tela
- POST /api/celulares-sp/pulso    a sessão ainda vale? ({"parar": null} ou o motivo)
- POST /api/celulares-sp/fim      o fim da sessão (solta a trava, "stop", Histórico)

Sem cookie e sem admin: quem chama é a ponte da SP, com o segredo dividido
no `Authorization: Bearer` (o Caddy daqui não grava esse cabeçalho no log) e,
se configurado, só dos IPs de CELULARES_SP_IPS. Qualquer falha nisso = o
mesmo 404 de rota que não existe (nem diz que a porta existe), antes de ler
o corpo. Método errado, barra no fim ou outro caminho debaixo do prefixo
também (sem o 405/307 de sempre, que diriam que a rota existe). Fora do
openapi. Nunca vai ao log o segredo nem o ticket.

A SP desiste do "entrar" em 4 s e o navegador cai para a tela daqui com o
MESMO ticket. Se a desistência chegou aqui antes de registrar a sessão, ela
não é registrada e o ticket volta (até 20 s, nunca além dos 60 s dele). Se
chegou depois (a sessão já registrada, a resposta não achou ninguém), o
marcador gravado logo depois de gastar o ticket deixa a tela daqui assumir a
sessão, que nunca pulsou (routers/celulares.py `_retomar_da_sp`); se o
navegador nem vier, a vigia a fecha como "não conectou" (app/celulares/sp.py).

A api reiniciada não conhece as sessões de antes: o pulso responde "sumiu" e,
como o /fim, solta a trava da sessão e marca a captura para a vigia do stop
pendente (`_sessao_desconhecida`).

O "entrar" de um celular com que a SP não está em dia (sem relato recente,
chave diferente, aviso da vigia: ver app/celulares/sp.py) responde 503 ANTES
de gastar o ticket: a SP devolve 502 ao navegador, que cai na tela daqui com
o mesmo ticket.

Recusa no "entrar" (ticket gasto, outra pessoa, celular desativado, sessão
trocada…) responde 200 com {"ok": false, "ws_code", "texto"}: a SP aceita o
WebSocket e fecha com esse código, como a rota daqui faria (mesmos códigos,
mesmo Histórico).
"""

from __future__ import annotations

import contextlib
import hmac
from types import SimpleNamespace
from typing import Annotated, Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.celulares import acesso, alertas, chaves, controle, pendentes, ponte, sessao, sp
from app.db import get_session
from app.models import User
from app.models.celular import Celular
from app.routers import celulares as rota
from app.routers.auth import _client_ip

logger = structlog.get_logger()

# Recusa antes de conferir o ticket (origem, pessoa): a rota daqui fecha com
# 1008 sem texto; a SP precisa de um.
TEXTO_1008 = "Acesso recusado"


def _nao_existe() -> HTTPException:
    # O mesmo 404 (e o mesmo corpo) de um endereço que não existe.
    return HTTPException(404)


async def _autenticar(request: Request) -> None:
    token = sp.token()
    if not token:
        raise _nao_existe()
    ip = _client_ip(request)
    aceitos = sp.ips()
    if aceitos is not None and sp.normalizar_ip(ip) not in aceitos:
        logger.warning("celulares_sp_negado", motivo="ip", ip=ip)
        raise _nao_existe()
    esquema, _, valor = (request.headers.get("authorization") or "").partition(" ")
    if esquema.lower() != "bearer" or not hmac.compare_digest(
        valor.strip().encode(), token.encode()
    ):
        logger.warning("celulares_sp_negado", motivo="token", ip=ip)
        raise _nao_existe()


async def _sem_cache(response: Response) -> None:
    response.headers.update(rota.SEM_CACHE)


PREFIXO = "/api/celulares-sp"

router_sp = APIRouter(
    prefix=PREFIXO,
    tags=["celulares"],
    include_in_schema=False,
    dependencies=[Depends(_autenticar), Depends(_sem_cache)],
)

Sessao = Annotated[AsyncSession, Depends(get_session)]


class EntrarIn(BaseModel):
    # Campo a mais (versão nova da SP) não derruba a tela.
    model_config = ConfigDict(extra="ignore")

    ticket: str = Field(max_length=200)
    celular_id: int
    ip: str | None = Field(default=None, max_length=100)
    origem: str | None = Field(default=None, max_length=300)


class PulsoIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sid: str = Field(max_length=100)
    celular_id: int


class FimIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sid: str = Field(max_length=100)
    celular_id: int
    motivo: str = Field(max_length=60)


class EstadoIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # O authorized_keys do disco da SP (None = não existe/não se lê).
    authorized_keys: str | None = Field(default=None, max_length=sp.CHAVES_MAX)
    # O arquivo de avisos da vigia do túnel de lá (o fim dele; "" = nenhum).
    alertas: str = Field(default="", max_length=alertas.LER_MAX)


async def _corpo[M: BaseModel](request: Request, modelo: type[M]) -> M:
    """O corpo só é lido DEPOIS da autenticação (o 422 do FastAPI viria antes
    e diria que a rota existe) e o erro não devolve o que veio (o ticket)."""
    try:
        return modelo.model_validate_json(await request.body())
    except ValidationError:
        raise HTTPException(
            422, detail={"code": "corpo_invalido"}, headers=rota.SEM_CACHE
        ) from None


def _recusa(ws_code: int, texto: str) -> dict[str, Any]:
    return {"ok": False, "ws_code": ws_code, "texto": texto}


async def _usuario(uid: object) -> User | None:
    try:
        user_id = UUID(str(uid))
    except ValueError:
        return None
    async with _db.SessionLocal() as s:
        return await s.get(User, user_id)


# ------------------------------------------------------------------ rotas


@router_sp.get("/chaves")
async def chaves_sp(session: Sessao) -> dict[str, str]:
    celulares = (await session.execute(select(Celular))).scalars().all()
    return {"authorized_keys": chaves.conteudo(celulares, so_tela=True)}


@router_sp.post("/estado")
async def estado(request: Request) -> dict[str, bool]:
    body = await _corpo(request, EstadoIn)
    sp.relatar(body.authorized_keys, body.alertas)
    return {"ok": True}


@router_sp.post("/entrar")
async def entrar(request: Request) -> dict[str, Any]:
    """O que a rota WebSocket da tela faz depois de aceitar, para a SP."""
    body = await _corpo(request, EntrarIn)
    cid = body.celular_id
    ip = sp.normalizar_ip(body.ip)

    # Origem: a do navegador, que a SP repassa. Recusa aqui gasta o ticket
    # (como a rota daqui).
    if not (1 <= cid <= controle.ID_MAX) or not rota.origem_permitida(body.origem):
        with contextlib.suppress(Exception):
            await sessao.usar_ticket(body.ticket)
        return _recusa(1008, TEXTO_1008)
    c = await rota._celular(cid)
    motivo = sp.fora_de_dia(c) if c is not None and c.ativo else None
    if motivo is not None:
        # A SP não está em dia com este celular (o Abrir também não a ofereceria
        # agora): o ticket fica intacto e o navegador cai na tela daqui.
        logger.warning("celulares_sp_entrar_fora_de_dia", celular_id=cid, motivo=motivo)
        raise HTTPException(503, detail={"code": "sp_fora_de_dia"}, headers=rota.SEM_CACHE)
    try:
        dados = await sessao.usar_ticket(body.ticket)
        if dados:
            # Já: a tela daqui pode chegar com este ticket enquanto este
            # "entrar" ainda corre (a SP desistiu no meio). Sem o marcador, a
            # sessão que ele registrar ficaria órfã.
            with contextlib.suppress(Exception):
                await sessao.marcar_retomada(body.ticket, dados)
        trava = await sessao.ler_trava(cid)
    except Exception:  # noqa: BLE001
        logger.warning("celulares_redis_indisponivel")
        return _recusa(4500, "Erro na ponte")
    # A pessoa vem do ticket (a SP não tem o cookie). Ticket que não vale =
    # não se sabe quem: qualquer um na internet pode mandar um inventado pela
    # SP, então NÃO vai ao Histórico (não enche a tela de "não abriu" sem
    # pessoa); fica só o log, sem o ticket. A SP castiga o IP que insiste.
    if not dados:
        logger.warning("celulares_sp_ticket_invalido", celular_id=cid, ip=ip)
        ws_code, texto, _status = rota.RECUSAS_TELA["ticket_invalido"]
        return _recusa(ws_code, texto)
    user = await _usuario(dados.get("u"))
    if not acesso.liberado(user):
        return _recusa(1008, TEXTO_1008)
    code = rota._conferir_entrada(cid, dados=dados, trava=trava, user=user, celular=c)
    if code is not None:
        ws_code, texto, status = rota.RECUSAS_TELA[code]
        await rota._nao_abriu_na_tela(
            user=user, celular=c, celular_id=cid, code=code, status=status, ip=ip
        )
        return _recusa(ws_code, texto)
    # A SP desiste do "entrar" em 4 s (entrar_s da ponte_sp) e o navegador cai
    # para a tela daqui com o MESMO ticket. Se a SP já foi embora (esta
    # resposta não chegaria a ninguém), não registra a sessão (ficaria órfã
    # segurando a trava até a vigia) e devolve o ticket para essa queda. Se
    # ela for embora depois daqui, quem resolve é o marcador (ver o começo).
    if await request.is_disconnected():
        with contextlib.suppress(Exception):
            await sessao.devolver_ticket(body.ticket, dados)
        logger.warning("celulares_sp_entrar_desistiu", celular_id=cid)
        return _recusa(4500, "Erro na ponte")
    with contextlib.suppress(Exception):
        await sessao.renovar(cid, trava["sid"])

    viva = rota._sessao_viva(cid, trava, user)
    # Retratos: a sessão dura minutos e não segura objeto do banco.
    quem = SimpleNamespace(id=user.id, name=user.name, email=user.email)
    qual = SimpleNamespace(id=c.id, nome=c.nome, titular=c.titular)
    max_s, ocioso_s = ponte.limites()
    sessao.registrar(viva)
    sp.SESSOES[viva.sid] = sp.SessaoSP(
        viva=viva,
        user=quem,
        celular=qual,
        ip=ip,
        max_s=max_s,
        ao_terminar=rota._fim_da_tela(viva, user=quem, celular=qual, ip=ip, via_sp=True),
    )
    sp.ligar_vigia(rota._em_segundo_plano)
    logger.info("celulares_sp_entrou", celular_id=cid)
    return {"ok": True, "sid": viva.sid, "max_s": int(max_s), "ocioso_s": int(ocioso_s)}


async def _sessao_desconhecida(sid: str, celular_id: int) -> None:
    """Pulso ou /fim de uma sessão que esta api não conhece: ela reiniciou com
    a sessão aberta pela SP (sp.SESSOES e VIVAS são do processo) e ninguém
    mandaria o "stop". Se a trava ainda é dessa sessão, solta e marca a
    captura para a vigia do stop pendente (app/celulares/pendentes.py:
    pergunta o "status" e manda o "stop"). Soltar ANTES de marcar: com a
    trava velha de pé, a vigia a veria como dona e tiraria a marca sem "stop".
    Só quem soltou marca: o pulso seguinte e o /fim já não acham a trava.
    A sessão que a tela daqui assumiu (sp.retomar) tem o mesmo sid e a trava
    é dela: não mexe. Trava vencida (a subida demorou) fica para a varredura
    do boot (routers/celulares.py `varrer_no_boot`)."""
    viva = sessao.VIVAS.get(celular_id)
    if sid in sp.SESSOES or sp.foi_retomada(sid) or (viva is not None and viva.sid == sid):
        return
    try:
        if not await sessao.soltar(celular_id, sid):
            return
    except Exception:  # noqa: BLE001 - Redis fora: a trava vence e a varredura pega
        logger.warning("celulares_redis_indisponivel")
        return
    logger.warning("celulares_sp_sessao_desconhecida", celular_id=celular_id)
    if await pendentes.captura_sem_sessao(celular_id):
        pendentes.ligar_vigia(rota._em_segundo_plano)


@router_sp.post("/pulso")
async def pulso(request: Request) -> dict[str, str | None]:
    body = await _corpo(request, PulsoIn)
    if body.sid not in sp.SESSOES:
        await _sessao_desconhecida(body.sid, body.celular_id)
        return {"parar": "sumiu"}
    return {"parar": await sp.pulso(body.sid, body.celular_id)}


@router_sp.post("/fim")
async def fim(request: Request) -> dict[str, bool]:
    body = await _corpo(request, FimIn)
    s = sp.SESSOES.get(body.sid)
    if s is None:
        await _sessao_desconhecida(body.sid, body.celular_id)
    elif s.viva.celular_id == body.celular_id:
        motivo = body.motivo if body.motivo in sp.MOTIVOS_FIM else "erro"
        await sp.encerrar(body.sid, motivo)
    return {"ok": True}


# Por último (as rotas de cima casam antes): QUALQUER outro pedido debaixo do
# prefixo (método errado, barra no fim, outro caminho, o próprio prefixo) dá o
# mesmo 404 de endereço que não existe. Rota do Starlette com `methods=[]` =
# casa com todo método (com o FastAPI, o método errado viraria 405 com
# `Allow` e a barra no fim, 307: os dois diriam que a rota existe).
async def _nao_existe_rota(request: Request) -> Response:
    raise _nao_existe()


for _caminho in (PREFIXO, f"{PREFIXO}/{{resto:path}}"):
    router_sp.add_route(_caminho, _nao_existe_rota, methods=[], include_in_schema=False)
