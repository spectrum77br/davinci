"""Admin › Celulares (09/12/2026): ver e mexer na tela do celular de prontidão.

Ver app/celulares/__init__.py (o caminho inteiro) e o plano do dono em
relatorios/celulares_prontidao/plano.md.

Só o dono e os admins de CELULARES_USUARIOS (app/celulares/acesso.py). Todas
as respostas saem com `Cache-Control: no-store`.

M-975 (Prévia 172, dono 16/12/2026): a LISTA e a ficha de um celular (os dois
GET) também para quem tem a caixinha `celulares` Ver do grupo
(`acesso.ve_a_lista`), mas sem a configuração: chave (impressão), se tem chave
e senha da tela, portas, o aviso da chave em dois lugares e o da VPN vêm
vazios (`_saida`, `completo=False`). Todo o resto (cadastrar, editar,
/servidor, abrir, encerrar e a tela) continua só de `acesso.liberado`.

- GET    /api/celulares                    lista (com a bolinha: o controle respondeu?)
- POST   /api/celulares                    cadastra
- GET    /api/celulares/servidor           o que o preparo precisa (host, porta, chave do servidor)
- GET    /api/celulares/{id}               um celular
- PATCH  /api/celulares/{id}               edita / desativa (`ativo`)
- POST   /api/celulares/{id}/abrir         segundo código → liga a captura e devolve o ticket
- POST   /api/celulares/{id}/encerrar      para a captura e fecha a sessão
- WS     /api/celulares/{id}/tela          a tela (noVNC); ticket no subprotocolo "tkt.<ticket>"

Com a ponte de São Paulo ligada (CELULARES_SP_*) e em dia com este celular
(app/celulares/sp.py `fora_de_dia`), o Abrir devolve também
`ws_url_sp`: o navegador tenta a tela por lá primeiro (os bytes ficam no
Brasil) e, se não abrir, cai na de cima com o mesmo ticket. A SP gasta o
ticket e devolve o fim pelas rotas de máquina /api/celulares-sp
(routers/celulares_sp.py), que usam as mesmas conferências e o mesmo fim de
sessão daqui (`_conferir_entrada`, `_fim_da_tela`).

Todo "stop" que falha (celular fora do ar, calado, com erro) fica pendente: a
vigia de app/celulares/pendentes.py manda de novo quando ele voltar. A lista
também marca a tela que a sonda vê ligada sem sessão nenhuma
(`_marcar_sem_sessao`); depois de a api reiniciar, uma varredura única faz o
mesmo sem ninguém abrir a lista (`ligar_no_boot`, `varrer_no_boot`).

Sem sinal por causa da VPN (10/12/2026): o intermediário do "IP no celular"
anota quando o túnel chega pelo IP de uma loja (o Hiddify levando o Termux). A
lista mostra `vpn_suspeita` no celular sem sinal e o Abrir que falha com o
celular fora do ar diz a causa provável (`detalhe: "vpn"`; app/celulares/vpn.py).

O segundo código (a senha extra) vale para o Abrir e também para tudo que muda
para ONDE a tela leva: cadastrar ou trocar a chave do túnel ou a senha da tela,
reativar e liberar o aviso de "chave usada em dois lugares". Sem isso, um
cookie roubado bastaria para apontar as portas de um celular para outra máquina.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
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
from app.celulares import (
    acesso,
    alertas,
    chaves,
    controle,
    historico,
    pendentes,
    ponte,
    sessao,
    sp,
    vpn,
)
from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_active_user, require_admin
from app.models import User
from app.models.celular import Celular
from app.routers.auth import _client_ip
from app.security import senha_extra
from app.security.cipher import decrypt_bytes, encrypt_bytes
from app.security.jwt import decode_session_token
from app.services.quem_fez import nome_do_usuario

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
# Reserva que não virou tela (o WebSocket nunca chegou): passado isto do Abrir,
# o servidor manda o "stop" e grava o fim (o ticket vence em 60 s).
NAO_CONECTOU_S = sessao.TICKET_S + 15
# Start sem resposta: o celular pode ligar a tela depois; o "stop" vai em
# segundo plano, com esta pausa entre as tentativas.
PARAR_PAUSA_S = 5.0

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


async def require_celulares_ver(user: Annotated[User, Depends(require_active_user)]) -> User:
    """M-975: só para os dois GET (a lista e a ficha). Quem não abre recebe sem a configuração."""
    if not acesso.ve_a_lista(user):
        raise HTTPException(403, detail={"code": "celulares_restrito"}, headers=SEM_CACHE)
    return user


def _sem_cache(response: Response) -> None:
    response.headers.update(SEM_CACHE)


router = APIRouter(prefix="/api/celulares", tags=["celulares"], dependencies=[Depends(_sem_cache)])
# O WebSocket fica num roteador à parte: sem as dependências HTTP.
router_tela = APIRouter(prefix="/api/celulares", tags=["celulares"])

Liberado = Annotated[User, Depends(require_celulares)]
Ve = Annotated[User, Depends(require_celulares_ver)]
Sessao = Annotated[AsyncSession, Depends(get_session)]
CelularId = Annotated[int, Path(ge=1, le=controle.ID_MAX)]


def _erro(status: int, code: str, **extra: Any) -> HTTPException:
    return HTTPException(status, detail={"code": code, **extra}, headers=SEM_CACHE)


# ------------------------------------------------------------------ esquemas


class CelularIn(BaseModel):
    """`password` = o segundo código, obrigatório quando vem chave ou senha da tela."""

    model_config = ConfigDict(extra="forbid")

    nome: str = Field(max_length=60)
    titular: str = Field(max_length=120)
    lojas: str | None = Field(default=None, max_length=500)
    observacao: str | None = Field(default=None, max_length=1000)
    chave_publica: str | None = Field(default=None, max_length=1000)
    senha_vnc: str | None = Field(default=None, max_length=64)
    password: str | None = Field(default=None, max_length=200)


class CelularEditar(BaseModel):
    """Campo ausente ou null = fica como está. "" = apaga (lojas, observação,
    chave_publica, senha_vnc). `password` = o segundo código, obrigatório para
    trocar a chave ou a senha da tela, reativar e `liberar_alerta`."""

    model_config = ConfigDict(extra="forbid")

    nome: str | None = Field(default=None, max_length=60)
    titular: str | None = Field(default=None, max_length=120)
    lojas: str | None = Field(default=None, max_length=500)
    observacao: str | None = Field(default=None, max_length=1000)
    chave_publica: str | None = Field(default=None, max_length=1000)
    senha_vnc: str | None = Field(default=None, max_length=64)
    ativo: bool | None = None
    liberar_alerta: bool | None = None
    password: str | None = Field(default=None, max_length=200)


class SessaoOut(BaseModel):
    por: str | None = None
    desde: str | None = None
    estado: str | None = None
    minha: bool = False


class AlertaOut(BaseModel):
    """A vigia do túnel viu a chave deste celular em dois lugares."""

    quando: datetime
    motivo: str
    texto: str


class VpnSuspeitaOut(BaseModel):
    """O intermediário do "IP no celular" recusou o túnel do DaVinci chegando
    pelo IP de uma loja depois do último sinal deste celular: a VPN do Hiddify
    provavelmente está levando o Termux (app/celulares/vpn.py). Não dá para
    saber QUAL celular foi: é a causa provável. `loja` = None quando não se
    achou o nome."""

    quando: datetime
    loja: str | None = None


class CelularOut(BaseModel):
    """M-975: para quem só vê a lista (sem `acesso.liberado`), a configuração vem vazia (None):
    tem_chave, impressao_chave, tem_senha_vnc, porta_vnc, porta_ctl, alerta, vpn_suspeita e
    chaves_gravadas (`CONFIGURACAO`)."""

    id: int
    nome: str
    titular: str
    lojas: str | None = None
    observacao: str | None = None
    ativo: bool
    tem_chave: bool | None = None
    impressao_chave: str | None = None
    tem_senha_vnc: bool | None = None
    porta_vnc: int | None = None
    porta_ctl: int | None = None
    # inativo | sem_chave | offline | sem_resposta | pronto | em_uso | nao_sondado
    estado: str
    online: bool
    tela_ligada: bool | None = None
    ultimo_sinal_em: datetime | None = None
    sessao: SessaoOut | None = None
    # Aviso da vigia ainda não conferido: o Abrir fica bloqueado.
    alerta: AlertaOut | None = None
    # Sem sinal e o túnel chegou pela VPN até 2 h depois do último sinal (só
    # aviso: não bloqueia nada). Só na lista e no GET de um celular.
    vpn_suspeita: VpnSuspeitaOut | None = None
    # Só no cadastro/edição: False = o authorized_keys do túnel NÃO foi gravado
    # (a chave antiga pode continuar valendo); None = não se aplica.
    chaves_gravadas: bool | None = None
    criado_em: datetime | None = None
    atualizado_em: datetime | None = None


# M-975: o que quem só vê a lista NÃO recebe (vem None). O teste confere campo por campo.
CONFIGURACAO: frozenset[str] = frozenset(
    {
        "tem_chave",
        "impressao_chave",
        "tem_senha_vnc",
        "porta_vnc",
        "porta_ctl",
        "alerta",
        "vpn_suspeita",
        "chaves_gravadas",
    }
)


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
    # A mesma tela pela ponte de São Paulo (wss://…/<id>, mesmos subprotocolos).
    # None = SP desligada: só a de cima.
    ws_url_sp: str | None = None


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


async def _carregar(session: AsyncSession, celular_id: int) -> Celular:
    c = await session.get(Celular, celular_id)
    if c is None:
        raise _erro(404, "celular_nao_encontrado")
    return c


async def _conferir_repetidos(
    session: AsyncSession, nome: str, chave: str | None, *, fora: int | None = None
) -> None:
    """Roda ANTES de mexer no objeto da sessão: com ele já alterado, o autoflush
    mandaria o UPDATE antes do SELECT e o Postgres recusaria pelo índice único
    (erro 500 em vez do 409)."""
    q = select(Celular.id).where(func.lower(Celular.nome) == nome.lower())
    if fora is not None:
        q = q.where(Celular.id != fora)
    if (await session.execute(q)).first():
        raise _erro(409, "nome_repetido")
    if chave:
        q = select(Celular.id).where(Celular.chave_publica == chave)
        if fora is not None:
            q = q.where(Celular.id != fora)
        if (await session.execute(q)).first():
            raise _erro(409, "chave_repetida")


async def _conferir_codigo(senha: str | None, user: User) -> None:
    """O segundo código (a senha extra, escopo "celulares"). 403 e não 401: 401
    derruba a sessão no navegador (mesmo motivo do certificado em
    company_certificates). Vazio = 403 codigo_obrigatorio (não conta como erro)."""
    if not (senha or "").strip():
        raise _erro(403, "codigo_obrigatorio")
    try:
        await senha_extra.conferir_senha(senha, user_id=user.id, escopo="celulares")
    except HTTPException as e:
        code = (e.detail or {}).get("code") if isinstance(e.detail, dict) else None
        raise _erro(429 if e.status_code == 429 else 403, code or "wrong_password") from None


_TAREFAS: set[asyncio.Task] = set()


def _em_segundo_plano(coro) -> None:
    """Roda depois da resposta, sem segurar o pedido (os testes trocam esta função)."""
    t = asyncio.create_task(coro)
    _TAREFAS.add(t)
    t.add_done_callback(_TAREFAS.discard)


async def _depois(segundos: float, fazer) -> None:
    try:
        await asyncio.sleep(segundos)
        await fazer()
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001 - tarefa de fundo: só o log
        logger.warning("celulares_tarefa_falhou", erro=type(e).__name__)


async def _stop_pendente(celular_id: int, erro: str | None, *, nome: str | None) -> bool:
    """O "stop" não chegou ao celular (ControleError `erro`): marca, e a vigia
    manda de novo quando ele voltar (app/celulares/pendentes.py). Devolve se
    ficou marcado (vai ao Histórico de quem chamou)."""
    if not await pendentes.stop_falhou(celular_id, erro, nome=nome):
        return False
    pendentes.ligar_vigia(_em_segundo_plano)
    return True


async def _parar_com_insistencia(
    celular_id: int, *, tentativas: int = 3, nome: str | None = None
) -> bool:
    """Depois de um "start" sem resposta: o celular pode ter ligado a tela depois.
    Manda "stop" (o celular aceita repetido); "erro ocupado" (o start ainda
    rodando lá) → espera e tenta de novo. Se alguém abriu o celular nesse meio
    tempo (trava nova), não mexe. Desistiu (fora do ar, ou calado/ocupado nas
    `tentativas`): marca o stop pendente (`nome` = quem clicou em Abrir)."""
    erro = None
    for i in range(tentativas):
        if i:
            await asyncio.sleep(PARAR_PAUSA_S)
        if await _trava(celular_id) is not None:
            return False  # a sessão nova é dona da captura: sem marca
        try:
            await controle.comando(celular_id, "stop")
            return True
        except controle.ControleError as e:
            erro = e.code
            if e.code == "celular_offline":
                break
        finally:
            controle.esquecer(celular_id)
    if erro != "celular_offline":
        logger.warning("celulares_stop_sem_resposta", celular_id=celular_id)
    await _stop_pendente(celular_id, erro, nome=nome)
    return False


async def _conferir_reserva(celular_id: int, sid: str, *, user, celular, ip: str | None) -> bool:
    """O Abrir ligou a captura, mas a tela nunca conectou (aba fechada na espera,
    rede caiu, navegador travou): solta a reserva, manda o "stop" e grava o fim.
    Devolve se havia o que fechar."""
    trava = await _trava(celular_id)
    if not trava or trava.get("sid") != sid or trava.get("estado") != "reservada":
        return False
    if not await sessao.soltar(celular_id, sid):
        return False
    erro = None
    try:
        await controle.comando(celular_id, "stop")
    except controle.ControleError as e:
        erro = e.code
    finally:
        controle.esquecer(celular_id)
    pendente = await _stop_pendente(celular_id, erro, nome=_nome(user)) if erro else False
    inicio = _quando(trava.get("inicio"))
    fim = datetime.now(UTC)
    itens = [
        f"{historico.hora(inicio)}–{historico.hora(fim)}",
        historico.duracao(inicio, fim),
        historico.MOTIVOS["nao_conectou"],
    ]
    if erro:
        motivo_stop = historico.MOTIVOS.get(erro, erro)
        itens.append(f"{historico.MOTIVOS['desligar_falhou']} ({motivo_stop})")
    if pendente:
        itens.append(historico.MOTIVOS["stop_pendente"])
    await historico.registrar(
        user=user,
        acao=historico.FECHOU,
        celular=celular,
        status=200,
        itens=itens,
        rota="/api/celulares/{celular_id}/abrir",
        caminho=f"/api/celulares/{celular_id}/abrir",
        ip=ip,
    )
    return True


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


def _alerta(c: Celular, avisos: dict[str, alertas.Alerta]) -> AlertaOut | None:
    a = alertas.do_celular(c, avisos)
    if a is None:
        return None
    return AlertaOut(quando=a.quando, motivo=a.motivo, texto=alertas.TEXTOS.get(a.motivo, a.motivo))


def _saida(
    c: Celular,
    *,
    user: User,
    trava: dict | None,
    sinal: controle.Sinal | None,
    avisos: dict[str, alertas.Alerta] | None = None,
    chaves_gravadas: bool | None = None,
    suspeita: vpn.Suspeita | None = None,
    completo: bool = True,
) -> CelularOut:
    """`completo=False` (M-975, quem só vê a lista): sem nada de `CONFIGURACAO`."""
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
    saida = CelularOut(
        id=c.id,
        nome=c.nome,
        titular=c.titular,
        lojas=c.lojas,
        observacao=c.observacao,
        ativo=c.ativo,
        tem_chave=bool(c.chave_publica),
        impressao_chave=chaves.impressao(c.chave_publica),
        tem_senha_vnc=c.senha_vnc_enc is not None,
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
        alerta=_alerta(c, avisos if avisos is not None else alertas.ler()),
        vpn_suspeita=(
            VpnSuspeitaOut(quando=suspeita.quando, loja=suspeita.loja) if suspeita else None
        ),
        chaves_gravadas=chaves_gravadas,
        criado_em=c.criado_em,
        atualizado_em=c.atualizado_em,
    )
    if completo:
        return saida
    return saida.model_copy(update=dict.fromkeys(CONFIGURACAO))


async def _marcar_sem_sessao(vistos: Iterable[tuple[int, controle.Sinal | None]]) -> list[int]:
    """Rede de segurança (10/12/2026), da lista e da varredura do boot. Recebe
    (id, sinal) de celulares SEM trava. Tela LIGADA sem trava nenhuma = um
    "stop" que não chegou e ninguém marcou (ex.: a api reiniciou no meio da
    sessão): marca e a vigia para a captura. Ela age só passados ~20 s,
    pergunta o "status" e confere a trava logo antes do "stop": a sonda pode
    ter visto a tela no meio de um Abrir (a trava já existe quando a vigia
    olha) ou de um Encerrar (o "status" já diz desligada). A marca que já
    existe não muda (HSETNX: nem a idade nem as tentativas da vigia). A
    corrida que sobra está em app/celulares/pendentes.py. Devolve os marcados."""
    marcados = []
    for cid, s in vistos:
        if s is not None and s.online and s.tela_ligada and await pendentes.captura_sem_sessao(cid):
            marcados.append(cid)
    if marcados:
        pendentes.ligar_vigia(_em_segundo_plano)
    return marcados


# A varredura única depois de a api subir: toda trava de antes já venceu (a
# reservada dura RESERVA_S; a ativa, TRAVA_S).
VARRER_BOOT_S = sessao.RESERVA_S + 5


def ligar_no_boot() -> None:
    """A api subiu (lifespan de app/main.py). Liga a vigia do stop pendente sem
    ler o Redis antes: sem marca ela desliga sozinha na 1ª volta e, com o Redis
    fora, tenta de novo a cada volta (a subida não espera). E agenda a
    varredura única (`varrer_no_boot`)."""
    pendentes.ligar_vigia(_em_segundo_plano)
    _em_segundo_plano(_depois(VARRER_BOOT_S, varrer_no_boot))


async def varrer_no_boot() -> list[int]:
    """A api reiniciou: as sessões e as conferências da reserva deste processo
    morreram sem mandar o "stop" (ex.: Abrir feito, a tela ainda sem conectar;
    a sessão pela SP com a trava já vencida). VARRER_BOOT_S depois da subida,
    sonda os celulares ativos, com chave e sem trava, e marca os que estão com
    a tela LIGADA (`_marcar_sem_sessao`, a mesma da lista). Sem precisar de
    ninguém abrir a lista. Devolve os marcados."""
    async with _db.SessionLocal() as s:
        ids = list(
            (
                await s.execute(
                    select(Celular.id).where(
                        Celular.ativo.is_(True), Celular.chave_publica.is_not(None)
                    )
                )
            ).scalars()
        )
    # Redis fora: o erro sobe (só o log de _depois); marcar sem ver a trava não.
    travas = await asyncio.gather(*(sessao.ler_trava(cid) for cid in ids))
    alvos = [cid for cid, t in zip(ids, travas, strict=True) if t is None]
    sinais = await asyncio.gather(*(controle.sondar(cid) for cid in alvos))
    marcados = await _marcar_sem_sessao(zip(alvos, sinais, strict=True))
    logger.info("celulares_varredura_do_boot", sondados=len(alvos), marcados=len(marcados))
    return marcados


async def _com_sinal(
    session: AsyncSession, lista: list[Celular], user: User, sondar: bool
) -> list[CelularOut]:
    completo = acesso.liberado(user)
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
    await _marcar_sem_sessao((lista[i].id, sinais[i]) for i, _ in alvos)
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
    avisos = alertas.ler()
    # Sem sinal e sem sessão: o túnel chegou pela VPN até 2 h depois do último
    # sinal? (o último sinal dos sem sinal não mudou acima: só os vistos agora).
    suspeitas = await vpn.suspeitas(
        c for i, c in enumerate(lista) if vpn.candidato(c, trava=travas[i], sinal=sinais[i])
    )
    return [
        _saida(
            c,
            user=user,
            trava=travas[i],
            sinal=sinais[i],
            avisos=avisos,
            suspeita=suspeitas.get(c.id),
            completo=completo,
        )
        for i, c in enumerate(lista)
    ]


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
    Devolve se havia alguma. O stop que falha fica pendente (a vigia manda de novo)."""
    viva = sessao.pedir_parada(celular_id, motivo, por=por)
    trava = None
    with contextlib.suppress(Exception):
        trava = await sessao.soltar_qualquer(celular_id)
    if viva is None and trava is not None:
        try:
            await controle.comando(celular_id, "stop", espera=5)
        except controle.ControleError as e:
            await _stop_pendente(celular_id, e.code, nome=trava.get("nome"))
        finally:
            controle.esquecer(celular_id)
    return viva is not None or trava is not None


def _nome(user: User) -> str:
    return nome_do_usuario(user)


# ------------------------------------------------------------------ rotas


@router.get("", response_model=list[CelularOut])
async def listar(session: Sessao, user: Ve, sondar: bool = True) -> list[CelularOut]:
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
    nome = _obrigatorio(body.nome, "nome_vazio")
    titular = _obrigatorio(body.titular, "titular_vazio")
    chave = _chave(body.chave_publica) if _limpo(body.chave_publica) else None
    senha = _senha_vnc(body.senha_vnc) if body.senha_vnc else None
    if chave or senha:
        await _conferir_codigo(body.password, user)
    await _conferir_repetidos(session, nome, chave)
    c = Celular(
        nome=nome,
        titular=titular,
        lojas=_limpo(body.lojas),
        observacao=_limpo(body.observacao),
        chave_publica=chave,
        senha_vnc_enc=senha,
        ativo=True,
    )
    session.add(c)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise _integridade(e) from None
    await session.refresh(c)
    gravou = await chaves.sincronizar(session)
    return _saida(
        c, user=user, trava=None, sinal=None, chaves_gravadas=_gravou(gravou, bool(chave))
    )


def _gravou(gravou: bool, importa: bool) -> bool | None:
    """O que vai em `chaves_gravadas`: só diz algo quando a chave/ativo mudou e
    a pasta do túnel está configurada (na máquina local não há arquivo)."""
    if not importa or chaves.pasta_configurada() is None:
        return None
    return gravou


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
async def ver(celular_id: CelularId, session: Sessao, user: Ve) -> CelularOut:
    c = await _carregar(session, celular_id)
    return (await _com_sinal(session, [c], user, True))[0]


@router.patch("/{celular_id}", response_model=CelularOut)
async def editar(
    celular_id: CelularId, body: CelularEditar, session: Sessao, user: Liberado
) -> CelularOut:
    c = await _carregar(session, celular_id)
    chave_antes, ativo_antes = c.chave_publica, c.ativo
    # Tudo conferido ANTES de mexer no objeto (ver _conferir_repetidos).
    nome = _obrigatorio(body.nome, "nome_vazio") if body.nome is not None else c.nome
    titular = _obrigatorio(body.titular, "titular_vazio") if body.titular is not None else None
    chave = chave_antes
    if body.chave_publica is not None:
        chave = _chave(body.chave_publica) if _limpo(body.chave_publica) else None
    senha = None
    if body.senha_vnc:
        senha = _senha_vnc(body.senha_vnc)
    sensivel = (
        (chave is not None and chave != chave_antes)
        or senha is not None
        or (body.ativo is True and not ativo_antes)
        or body.liberar_alerta is True
    )
    if sensivel:
        await _conferir_codigo(body.password, user)
    await _conferir_repetidos(session, nome, chave, fora=c.id)

    c.nome = nome
    if titular is not None:
        c.titular = titular
    if body.lojas is not None:
        c.lojas = _limpo(body.lojas)
    if body.observacao is not None:
        c.observacao = _limpo(body.observacao)
    c.chave_publica = chave
    if body.senha_vnc is not None:
        c.senha_vnc_enc = senha
    if body.ativo is not None:
        c.ativo = body.ativo
    if body.liberar_alerta is True:
        c.alerta_liberado_em = datetime.now(UTC)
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
    gravou = await chaves.sincronizar(session)
    mexeu = chave_antes != c.chave_publica or ativo_antes != c.ativo
    if mexeu and not gravou and chaves.pasta_configurada() is not None:
        logger.error("celulares_chave_trocada_sem_arquivo", celular_id=c.id)
    return _saida(
        c,
        user=user,
        trava=await _trava(c.id),
        sinal=None,
        chaves_gravadas=_gravou(gravou, mexeu),
    )


@router.post("/{celular_id}/abrir", response_model=AbrirOut)
async def abrir(
    celular_id: CelularId, body: AbrirIn, request: Request, session: Sessao, user: Liberado
) -> AbrirOut:
    c = await _carregar(session, celular_id)
    ip = _client_ip(request)
    caminho = f"/api/celulares/{celular_id}/abrir"

    async def falha(
        status: int, code: str, *, causa: str | None = None, **extra: Any
    ) -> HTTPException:
        """`causa`: texto do Histórico no lugar do `detalhe` (que vai só na resposta)."""
        motivo = historico.MOTIVOS.get(code, code)
        if causa or extra.get("detalhe"):
            motivo = f"{motivo} ({causa or extra['detalhe']})"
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
        await _conferir_codigo(body.password, user)
    except HTTPException as e:
        raise await falha(e.status_code, e.detail["code"]) from None
    if not c.ativo:
        raise await falha(409, "inativo")
    if not c.chave_publica:
        raise await falha(409, "sem_chave")
    if c.senha_vnc_enc is None:
        raise await falha(409, "sem_senha_vnc")
    if alertas.do_celular(c, alertas.ler()) is not None:
        # A vigia do túnel viu esta chave em dois lugares: a tela pode ser de outra máquina.
        raise await falha(409, "chave_em_dois_lugares")
    if chaves.linha_em_dia(c) is False:
        # O authorized_keys do túnel não bate com o cadastro deste celular (a
        # gravação falhou): uma chave velha pode estar valendo. Tenta de novo.
        await chaves.sincronizar(session)
        if chaves.linha_em_dia(c) is False:
            raise await falha(409, "chaves_desatualizadas")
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
        if e.code in ("celular_sem_resposta", "celular_resposta_invalida"):
            # Pode ter ligado a tela depois do tempo: manda o "stop" sem segurar a resposta.
            cid, quem_abriu = c.id, _nome(user)
            _em_segundo_plano(_depois(0, lambda: _parar_com_insistencia(cid, nome=quem_abriu)))
        status = 504 if e.code == "celular_sem_resposta" else 502
        extra: dict[str, Any] = {"detalhe": e.detalhe or None}
        causa = None
        if e.code == "celular_offline":
            # Fora do ar e o túnel chegou pela VPN até 2 h depois do último
            # sinal: diz a causa provável e o que fazer no Hiddify (app/celulares/vpn.py).
            suspeita = (await vpn.suspeitas([c])).get(c.id)
            if suspeita is not None:
                extra = {
                    "detalhe": "vpn",
                    "vpn": {"quando": suspeita.quando.isoformat(), "loja": suspeita.loja},
                }
                causa = vpn.texto_historico(suspeita)
        raise await falha(status, e.code, causa=causa, **extra) from None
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
    # Se a tela nunca conectar, a captura não fica ligada até o celular parar sozinho.
    sid = trava["sid"]
    quem = SimpleNamespace(id=user.id, name=user.name, email=user.email)
    qual = SimpleNamespace(id=c.id, nome=c.nome, titular=c.titular)
    _em_segundo_plano(
        _depois(
            NAO_CONECTOU_S,
            lambda: _conferir_reserva(qual.id, sid, user=quem, celular=qual, ip=ip),
        )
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
        ws_url_sp=sp.ws_url(c),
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
    dono = (viva.nome if viva is not None else (trava or {}).get("nome")) or ""
    dono_id = viva.user_id if viva is not None else (trava or {}).get("u")
    # A ponte, se houver, não manda outro stop (o motivo é o botão): a marca é daqui.
    pendente = await _stop_pendente(c.id, erro, nome=dono or _nome(user)) if not parou else False
    itens = []
    if havia:
        itens += [f"{historico.hora(inicio)}–{historico.hora(fim)}", historico.duracao(inicio, fim)]
        # Pela pessoa, não pelo nome: duas sem nome no cadastro aparecem as duas como "—" (M-953).
        if dono and str(dono_id) != str(user.id):
            itens.append(f"sessão de {dono}")
    else:
        itens.append("sem sessão aberta")
    if not parou:
        motivo_stop = historico.MOTIVOS.get(erro, erro)
        itens.append(f"{historico.MOTIVOS['desligar_falhou']} ({motivo_stop})")
    if pendente:
        itens.append(historico.MOTIVOS["stop_pendente"])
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


ROTA_TELA = "/api/celulares/{celular_id}/tela"
# Recusas depois de aceitar a tela (aqui ou na ponte de São Paulo):
# código do Histórico → (código do WebSocket, texto, status do Histórico).
RECUSAS_TELA: dict[str, tuple[int, str, int]] = {
    "ticket_invalido": (4401, "Ticket inválido", 403),
    "inativo": (4404, "Celular desativado", 404),
    "sessao_trocada": (4409, "Sessão não está mais reservada", 409),
}


def _conferir_entrada(
    celular_id: int, *, dados: dict | None, trava: dict | None, user, celular
) -> str | None:
    """O ticket (já gasto) é desta pessoa e deste celular, o celular está
    ativo e a trava ainda é da sessão do ticket? None = pode abrir; senão o
    código da recusa (RECUSAS_TELA)."""
    if not dados or dados.get("u") != str(user.id) or dados.get("c") != celular_id:
        return "ticket_invalido"
    if celular is None or not celular.ativo:
        return "inativo"
    if not trava or trava.get("sid") != dados.get("s"):
        return "sessao_trocada"
    return None


async def _nao_abriu_na_tela(
    *, user, celular, celular_id: int, code: str, status: int, ip: str | None
) -> None:
    await historico.registrar(
        user=user,
        acao=historico.NAO_ABRIU,
        celular=celular or Celular(id=celular_id, nome=f"celular {celular_id}", titular=""),
        status=status,
        itens=[historico.MOTIVOS.get(code, code)],
        rota=ROTA_TELA,
        caminho=f"/api/celulares/{celular_id}/tela",
        metodo="GET",
        ip=ip,
    )


def _sessao_viva(celular_id: int, trava: dict, user) -> sessao.SessaoViva:
    return sessao.SessaoViva(
        celular_id=celular_id,
        sid=trava["sid"],
        user_id=str(user.id),
        nome=_nome(user),
        inicio=_quando(trava.get("inicio")) or datetime.now(UTC),
    )


async def _trava_de_outra_sessao(celular_id: int, sid: str) -> bool:
    """A trava (já solta a desta sessão) é de outra sessão? Redis fora = não
    (sem Redis ninguém abre o celular: o "stop" segue)."""
    try:
        trava = await sessao.ler_trava(celular_id)
    except Exception:  # noqa: BLE001
        return False
    return trava is not None and trava.get("sid") != sid


def _fim_da_tela(
    viva: sessao.SessaoViva, *, user, celular, ip: str | None, via_sp: bool = False
) -> Callable[[str], Awaitable[None]]:
    """O fim de uma sessão de tela (a ponte daqui ou a de São Paulo): manda o
    "stop" e grava o FECHOU. `via_sp` põe "via São Paulo" no Histórico."""
    celular_id = viva.celular_id

    async def ao_terminar(motivo: str) -> None:
        fim = datetime.now(UTC)
        erro_stop = None
        de_outra = False
        # Substituída: a sessão nova da mesma pessoa usa a captura. Botão: o
        # "Encerrar" já mandou o stop.
        if motivo != "substituida" and viva.parar_motivo != "botao":
            # Pela SP a sessão pode ficar muda até a trava vencer (a vigia só a
            # fecha passados 30 s sem pulso, e o /fim pode chegar atrasado):
            # se outra sessão abriu o celular nesse meio tempo, a captura é dela.
            de_outra = via_sp and await _trava_de_outra_sessao(celular_id, viva.sid)
            if not de_outra:
                try:
                    await controle.comando(celular_id, "stop")
                except controle.ControleError as e:
                    erro_stop = e.code
                finally:
                    controle.esquecer(celular_id)
        # O stop não chegou (ex.: o celular perdeu a internet e por isso a
        # sessão caiu): a vigia manda de novo quando ele voltar.
        pendente = (
            await _stop_pendente(celular_id, erro_stop, nome=viva.nome) if erro_stop else False
        )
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
        if via_sp:
            itens.append(historico.VIA_SP)
        if de_outra:
            itens.append(historico.MOTIVOS["captura_de_outra_sessao"])
        if erro_stop:
            motivo_stop = historico.MOTIVOS.get(erro_stop, erro_stop)
            itens.append(f"{historico.MOTIVOS['desligar_falhou']} ({motivo_stop})")
        if pendente:
            itens.append(historico.MOTIVOS["stop_pendente"])
        await historico.registrar(
            user=user,
            acao=historico.FECHOU,
            celular=celular,
            status=200,
            itens=itens,
            rota=ROTA_TELA,
            caminho=f"/api/celulares/{celular_id}/tela",
            metodo="GET",
            ip=ip,
        )

    return ao_terminar


# A tela daqui com o ticket que o "entrar" da SP gastou (_retomar_da_sp): espera
# esse "entrar" terminar até isto, olhando a cada passo.
RETOMADA_ESPERA_S = 2.0
RETOMADA_PASSO_S = 0.1


async def _retomar_da_sp(
    ticket: str, celular_id: int, user, celular
) -> tuple[dict | None, dict | None]:
    """O ticket não valeu aqui porque o "entrar" da ponte de São Paulo o gastou,
    mas a ponte desistiu (4 s) e o navegador caiu para cá com ele. O marcador
    (sessao.marcar_retomada) diz de quem era. Desta pessoa e deste celular:
    - a sessão da SP existe e nunca pulsou: lê a trava e confere (celular
      ativo, trava da sessão do marcador) ANTES de tirar a sessão da SP. Bateu:
      a tela daqui fica com ela (sp.retomar, em silêncio). Não bateu (Abrir de
      novo no meio, Encerrar, desativado): não retoma; a sessão da SP fica
      para a vigia, que manda o "stop" (se a captura não for de outra sessão)
      e grava o FECHOU "via São Paulo". Redis fora nessa leitura: o erro sobe
      (a tela fecha com 4500) e a sessão da SP também fica para a vigia;
    - ainda não existe (o "entrar" no meio): espera até RETOMADA_ESPERA_S a
      sessão aparecer ou o ticket voltar (sessao.devolver_ticket).
    Devolve (dados, trava): os dados como usar_ticket (None = a recusa de
    sempre, 4401) e a trava que a tela confere (_conferir_entrada)."""
    marca = await sessao.usar_retomada(ticket)
    if not marca or marca.get("u") != str(user.id) or marca.get("c") != celular_id:
        return None, None
    sid = str(marca.get("s"))
    passos = max(1, round(RETOMADA_ESPERA_S / RETOMADA_PASSO_S))
    for i in range(passos + 1):
        if i:
            await asyncio.sleep(RETOMADA_PASSO_S)
        trava = await sessao.ler_trava(celular_id)
        # Daqui até o sp.retomar, nenhum await: nem a sessão da SP nem a
        # conferência mudam no meio.
        estado = sp.situacao_retomada(sid, celular_id)
        if estado == "em_uso":
            logger.warning("celulares_sp_retomada_recusada", celular_id=celular_id)
            return None, None
        if estado == "livre":
            code = _conferir_entrada(
                celular_id, dados=marca, trava=trava, user=user, celular=celular
            )
            if code is not None:
                logger.warning("celulares_sp_retomada_recusada", celular_id=celular_id, motivo=code)
                return marca, trava
            sp.retomar(sid, celular_id)
            logger.info("celulares_sp_retomada_na_alemanha", celular_id=celular_id)
            return marca, trava
        # O "entrar" viu que a SP foi embora antes de registrar: o ticket voltou.
        dados = await sessao.usar_ticket(ticket)
        if dados:
            return dados, await sessao.ler_trava(celular_id)
    logger.warning("celulares_sp_retomada_sem_sessao", celular_id=celular_id)
    return None, None


@router_tela.websocket("/{celular_id}/tela")
async def tela(websocket: WebSocket, celular_id: int) -> None:
    # O ticket só vale no subprotocolo ("tkt.<t>"). Um que venha no endereço
    # (?ticket=) é gasto e recusado: o endereço vai para os logs.
    protocolos = list(websocket.scope.get("subprotocols") or [])
    do_protocolo = next((p for p in protocolos if p.startswith("tkt.")), None)
    ticket = do_protocolo[4:] if do_protocolo else None
    no_endereco = websocket.query_params.get("ticket")

    async def gastar() -> None:
        # Toda recusa gasta o ticket apresentado: o que o Caddy grava no log
        # dele (o cabeçalho do subprotocolo) já está morto.
        for t in (ticket, no_endereco):
            if t:
                with contextlib.suppress(Exception):
                    await sessao.usar_ticket(t)

    # Antes de aceitar: origem e pessoa. Recusa aqui = o navegador vê 403.
    if not (1 <= celular_id <= controle.ID_MAX) or not origem_permitida(
        websocket.headers.get("origin")
    ):
        await gastar()
        await websocket.close(code=1008)
        return
    user = await _usuario_do_cookie(websocket.cookies.get(get_settings().cookie_name))
    if not acesso.liberado(user):
        await gastar()
        await websocket.close(code=1008)
        return
    if no_endereco:
        await gastar()
        ticket = None
    escolhido = "binary" if "binary" in protocolos else do_protocolo
    await websocket.accept(subprotocol=escolhido)
    ip = _ip_ws(websocket)

    c = await _celular(celular_id)

    try:
        dados = await sessao.usar_ticket(ticket)
        if dados is None and ticket:
            # Gasto pelo "entrar" da SP, que desistiu sem ver a resposta? A
            # trava vem de lá: lida antes de tirar a sessão da SP.
            dados, trava = await _retomar_da_sp(ticket, celular_id, user, c)
        else:
            trava = await sessao.ler_trava(celular_id)
    except Exception:  # noqa: BLE001
        logger.warning("celulares_redis_indisponivel")
        await websocket.close(code=4500, reason="Erro na ponte")
        return
    code = _conferir_entrada(celular_id, dados=dados, trava=trava, user=user, celular=c)
    if code is not None:
        ws_code, texto, status = RECUSAS_TELA[code]
        await _nao_abriu_na_tela(
            user=user, celular=c, celular_id=celular_id, code=code, status=status, ip=ip
        )
        with contextlib.suppress(Exception):
            await websocket.close(code=ws_code, reason=texto)
        return
    with contextlib.suppress(Exception):
        await sessao.renovar(celular_id, trava["sid"])

    viva = _sessao_viva(celular_id, trava, user)
    ao_terminar = _fim_da_tela(viva, user=user, celular=c, ip=ip)
    await ponte.rodar(websocket, viva=viva, ao_terminar=ao_terminar)


# ------------------------------------------------------------------ logs

_RX_TICKET_LOG = re.compile(r"((?:[?&]ticket=)|(?:tkt\.))[A-Za-z0-9_-]+")


def mascarar_ticket_no_log() -> None:
    """O ticket (uso único, 60 s) nunca deve aparecer em log. Ele só vale no
    subprotocolo; se alguém o puser no endereço (?ticket=), a rota o gasta e
    recusa, e aqui o uvicorn o escreve mascarado (logger "uvicorn.error" ao
    aceitar o WebSocket e o log de acesso)."""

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
