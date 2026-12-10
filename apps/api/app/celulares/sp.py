"""A ponte de São Paulo (10/12/2026): os bytes da tela sem cruzar o Atlântico.

Pela Alemanha, cada quadro da tela atravessa o oceano duas vezes (o RFB é
pedido/resposta) e a tela fica lenta. Um servidor em São Paulo (a "SP",
infra/celulares-prontidao/sp) passa os BYTES direto: navegador ⇄ SP ⇄ celular,
tudo no Brasil. TODA a regra continua aqui: o ticket, a trava de uma sessão
por celular, o "Encerrar", o Histórico e o "stop" da captura. A SP é só um
cano com pulso; ela fala com esta api por /api/celulares-sp (routers/celulares_sp.py):

- entrar: gasta o ticket e confere tudo como a rota WebSocket da tela;
- pulso (a cada 2 s): a sessão ainda vale? Senão, o motivo de parar;
- fim: o motivo do fim; aqui solta a trava, manda o "stop" e grava o Histórico;
- chaves: o authorized_keys do túnel da SP (só a porta da tela);
- estado (a cada volta do laço de chaves): o authorized_keys que está no
  disco da SP e o arquivo de avisos da vigia do túnel de lá.

A SP só é oferecida a um celular (Abrir → `ws_url_sp`; o "entrar" confere de
novo, antes de gastar o ticket) com o relato em dia: recebido há menos de
ESTADO_PRAZO_S e com a linha DESTE celular igual à do cadastro. Sem isso a
chave velha (trocada há pouco, ou a busca de lá falhando) poderia valer lá,
e o aviso "chave usada em dois lugares" da vigia de lá não chegaria aqui (ver
alertas.py): o navegador vai pela Alemanha, como antes.

Sessão da SP sem pulso por mais de SEM_PULSO_S (a SP caiu, a rede caiu): a
vigia daqui a fecha com "ponte_sp_parou" (solta a trava e manda o "stop", se
ninguém abriu o celular nesse meio tempo: ver routers/celulares.py `_fim_da_tela`).

Configuração (app/config.py): CELULARES_SP_WS_URL (vazio = SP desligada, tudo
como antes), CELULARES_SP_TOKEN (o Bearer da SP; vazio ou curto = as rotas
respondem 404) e CELULARES_SP_IPS (de onde a SP chama; vazio = não confere).
"""

from __future__ import annotations

import asyncio
import ipaddress
import time
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import structlog

from app.celulares import alertas, chaves, ponte, sessao
from app.config import get_settings

logger = structlog.get_logger()

TOKEN_MIN = 32
# A SP manda o pulso a cada 2 s; sem nenhum por isto, a sessão é dada como perdida.
SEM_PULSO_S = 30.0
VIGIA_S = 5.0
# O tempo máximo é a SP quem fecha; se ela não fechar, o pulso manda parar
# passado este tanto do limite.
FOLGA_MAX_S = 15.0
# A SP relata o estado a cada 60 s; sem relato por isto, ela não é oferecida.
ESTADO_PRAZO_S = 150.0
# O authorized_keys que a SP relata (o de lá aceita até isto).
CHAVES_MAX = 1 << 20

# Motivos de fim que a SP pode mandar (os da ponte de lá); outro vira "erro".
MOTIVOS_FIM = frozenset(
    {
        "fechou",
        "tempo_maximo",
        "ocioso",
        "sem_tela",
        "celular_caiu",
        "erro",
        "grande",
        "botao",
        "desativado",
        "substituida",
        "sumiu",
    }
)

_avisados: set[str] = set()


def _avisar(evento: str, **extra: Any) -> None:
    """Aviso de configuração, uma vez por processo (sem o valor: pode ser segredo)."""
    if evento not in _avisados:
        _avisados.add(evento)
        logger.warning(evento, **extra)


# ------------------------------------------------------------ configuração


def token() -> str:
    """O segredo da SP, ou "" (vazio ou curto demais = SP desligada)."""
    t = (get_settings().celulares_sp_token or "").strip()
    if t and len(t) < TOKEN_MIN:
        _avisar("celulares_sp_token_curto", minimo=TOKEN_MIN)
        return ""
    return t


def endereco(celular_id: int) -> str | None:
    """O endereço da tela pela SP, ou None (SP desligada na configuração)."""
    base = (get_settings().celulares_sp_ws_url or "").strip().rstrip("/")
    if not base or not token():
        return None
    if urlsplit(base).scheme not in ("ws", "wss"):
        _avisar("celulares_sp_ws_url_invalida")
        return None
    return f"{base}/{int(celular_id)}"


def ws_url(celular) -> str | None:
    """O endereço da tela pela SP que o Abrir devolve, ou None: SP desligada,
    ou a SP não está em dia para este celular (o navegador vai pela Alemanha)."""
    url = endereco(celular.id)
    if url is None:
        return None
    motivo = fora_de_dia(celular)
    if motivo is not None:
        logger.warning("celulares_sp_nao_oferecida", celular_id=celular.id, motivo=motivo)
        return None
    return url


def normalizar_ip(texto: str | None) -> str | None:
    """O IP em forma única (IPv4 dentro de IPv6 vira IPv4), ou None se não for IP."""
    if not texto:
        return None
    try:
        ip = ipaddress.ip_address(texto.strip())
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return str(ip)


def ips() -> frozenset[str] | None:
    """Os IPs aceitos nas rotas da SP. None = não confere. Configurado só com
    entradas inválidas = conjunto vazio (ninguém passa): um erro de digitação
    não pode desligar a conferência."""
    bruto = (get_settings().celulares_sp_ips or "").strip()
    if not bruto:
        return None
    aceitos = set()
    for e in bruto.split(","):
        if not e.strip():
            continue
        n = normalizar_ip(e)
        if n is None:
            _avisar("celulares_sp_ips_entrada_ignorada")
        else:
            aceitos.add(n)
    return frozenset(aceitos)


# ------------------------------------------------------------ o estado da SP


@dataclass
class EstadoSP:
    """O último relato da SP: o authorized_keys do disco de lá (None = sem
    arquivo) e quando chegou. Os avisos da vigia de lá vão para alertas.py."""

    authorized_keys: str | None
    recebido: float = field(default_factory=time.monotonic)


ESTADO: EstadoSP | None = None


def relatar(authorized_keys: str | None, avisos: str) -> None:
    global ESTADO
    alertas.guardar_da_sp(avisos)
    ESTADO = EstadoSP(authorized_keys=authorized_keys)


def fora_de_dia(celular, agora: float | None = None) -> str | None:
    """None = a SP pode servir a tela deste celular; senão o porquê (vai ao log)."""
    agora = time.monotonic() if agora is None else agora
    e = ESTADO
    if e is None:
        return "sem_relato"
    if agora - e.recebido > ESTADO_PRAZO_S:
        return "relato_velho"
    if e.authorized_keys is None or not chaves.bate(e.authorized_keys, celular, so_tela=True):
        return "chaves"
    if alertas.do_celular(celular, alertas.ler()) is not None:
        return "alerta"
    return None


# ------------------------------------------------------------ sessões deste processo


@dataclass
class SessaoSP:
    """Uma sessão de tela que passa pela SP. `viva` também fica em
    sessao.VIVAS, para o "Encerrar"/desativar/abrir de novo marcarem."""

    viva: sessao.SessaoViva
    user: Any
    celular: Any
    ip: str | None
    max_s: float
    ao_terminar: Callable[[str], Awaitable[None]]
    ultimo_pulso: float = field(default_factory=time.monotonic)
    renovado: float = field(default_factory=time.monotonic)


SESSOES: dict[str, SessaoSP] = {}


def _estado_da_trava(trava: dict | None, sid: str) -> str:
    """Como sessao.renovar responde, sem renovar."""
    if trava is None:
        return "sumiu"
    return "ok" if trava.get("sid") == sid else "substituida"


async def pulso(sid: str, celular_id: int) -> str | None:
    """None = segue; senão o motivo de parar (a SP fecha com o código dele e
    chama o fim). Redis fora = segue (como a ponte daqui)."""
    s = SESSOES.get(sid)
    if s is None or s.viva.celular_id != celular_id:
        return "sumiu"
    agora = time.monotonic()
    s.ultimo_pulso = agora
    viva = s.viva
    if viva.parar_motivo:
        return viva.parar_motivo
    if agora - viva.iniciada_mono >= s.max_s + FOLGA_MAX_S:
        return "tempo_maximo"
    try:
        # A trava é conferida a cada pulso (outra aba, Encerrar em outra tela),
        # mas o prazo dela só é renovado a cada RENOVAR_S.
        if agora - s.renovado >= ponte.RENOVAR_S:
            estado = await sessao.renovar(celular_id, sid)
            if estado == "ok":
                s.renovado = agora
        else:
            estado = _estado_da_trava(await sessao.ler_trava(celular_id), sid)
    except Exception:  # noqa: BLE001 - Redis piscou: tenta no próximo pulso
        logger.warning("celulares_trava_renovar_falhou", celular_id=celular_id)
        return None
    return None if estado == "ok" else estado


async def encerrar(sid: str, motivo: str) -> bool:
    """Fecha a sessão da SP (o fim que ela mandou, ou a vigia). O "Encerrar" (e
    o desativar, o abrir de novo) vence o motivo recebido, como na ponte daqui.
    Devolve se havia a sessão (fim repetido não faz nada)."""
    s = SESSOES.pop(sid, None)
    if s is None:
        return False
    viva = s.viva
    if viva.parar_motivo:
        motivo = viva.parar_motivo
    sessao.desregistrar(viva)
    logger.info("celulares_sp_fim", celular_id=viva.celular_id, motivo=motivo)
    # Solta a trava desta sessão, manda o "stop" (menos substituída/botão) e grava o fim.
    await ponte._finalizar(viva, motivo, s.ao_terminar)
    return True


async def varrer(agora: float | None = None) -> list[str]:
    """Fecha as sessões sem pulso há mais de SEM_PULSO_S. Devolve os sids fechados."""
    agora = time.monotonic() if agora is None else agora
    vencidas = [sid for sid, s in SESSOES.items() if agora - s.ultimo_pulso > SEM_PULSO_S]
    for sid in vencidas:
        try:
            await encerrar(sid, "ponte_sp_parou")
        except Exception as e:  # noqa: BLE001 - uma sessão com erro não segura as outras
            logger.warning("celulares_sp_vigia_falhou", erro=type(e).__name__)
    return vencidas


_vigia_ligada = False


async def vigiar() -> None:
    """Roda enquanto houver sessão da SP (uma vigia por processo)."""
    global _vigia_ligada
    try:
        while SESSOES:
            await asyncio.sleep(VIGIA_S)
            await varrer()
    finally:
        _vigia_ligada = False


def ligar_vigia(agendar: Callable[[Coroutine[Any, Any, None]], None]) -> None:
    """Liga a vigia, se ainda não estiver rodando. `agendar` = o
    _em_segundo_plano do roteador (os testes o trocam)."""
    global _vigia_ligada
    if _vigia_ligada:
        return
    _vigia_ligada = True
    agendar(vigiar())
