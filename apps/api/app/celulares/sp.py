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

A ponte desiste do "entrar" em 4 s. Se a resposta daqui chegou depois disso, a
sessão ficou registrada sem ninguém lá: ela nunca pulsa. O navegador cai para
a tela daqui com o MESMO ticket (já gasto) e a tela daqui a assume em silêncio
(`retomar`, pelo marcador de sessao.py; sem "stop" nem FECHOU, a trava e a
captura passam para lá). A tela daqui confere a trava e o celular ANTES de
tirar a sessão daqui (routers/celulares.py `_retomar_da_sp`): o que não bate
fica para a vigia. Se o navegador nem vier (aba fechada), a vigia fecha a
sessão que nunca pulsou em NUNCA_PULSOU_S, com "nao_conectou" (o mesmo fim:
solta a trava, "stop", Histórico).

As sessões são deste processo (SESSOES). A api reiniciada com uma sessão
aberta pela SP não a conhece: o pulso e o /fim dela soltam a trava e marcam a
captura para a vigia do stop pendente (routers/celulares_sp.py
`_sessao_desconhecida`).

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
# A 1ª vez vem 2 s depois de a SP abrir; com a rede engasgando, a ponte tenta de
# novo e ela chega em ~9 ou ~16 s (a SP tolera 30 s sem resposta). Sem nenhuma
# por isto, a ponte desistiu do "entrar" (ver o começo) e o navegador não veio
# pela Alemanha.
NUNCA_PULSOU_S = 25.0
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
    # Até o 1º pulso, a tela daqui pode assumir a sessão (`retomar`): a SP
    # pode ter desistido do "entrar" sem ver a resposta.
    pulsou: bool = False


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
    s.pulsou = True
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


# As sessões que a tela daqui assumiu (`retomar`): sid → quando. O sid e a
# trava continuam os mesmos; um pulso ou /fim atrasado da SP com esse sid não
# pode soltar a trava da tela daqui (ver `foi_retomada`).
RETOMADAS: dict[str, float] = {}


def situacao_retomada(sid: str, celular_id: int) -> str:
    """Sem mexer em nada, o que `retomar` faria:
    - "livre": registrada e NUNCA pulsou (a tela daqui pode assumir);
    - "em_uso": pulsou, é de outro celular ou já tem ordem de parar (o
      Encerrar, a desativação, aberta de novo: o fim dela segue pela vigia);
    - "nao_existe": não registrada (o "entrar" ainda no meio, ou não registrou)."""
    s = SESSOES.get(sid)
    if s is None:
        return "nao_existe"
    if s.pulsou or s.viva.celular_id != celular_id or s.viva.parar_motivo:
        return "em_uso"
    return "livre"


def retomar(sid: str, celular_id: int) -> str:
    """A tela daqui (Alemanha) assume a sessão que o "entrar" registrou para
    uma ponte que já tinha desistido. Só a que NUNCA pulsou: com pulso, a SP
    está passando a tela. Quem chama confere a trava e o celular antes, sem
    await entre a conferência e esta chamada (routers/celulares.py).
    - "retomada": tirada em silêncio, sem ponte._finalizar (nada de "stop" nem
      FECHOU: a trava e a captura são as que a tela daqui vai usar);
    - "em_uso" | "nao_existe": como `situacao_retomada` (não mexe)."""
    estado = situacao_retomada(sid, celular_id)
    if estado != "livre":
        return estado
    s = SESSOES.pop(sid)
    sessao.desregistrar(s.viva)
    agora = time.monotonic()
    # A tela daqui dura no máximo o tempo máximo da sessão: depois disso a trava
    # já foi solta por ela e a guarda não serve mais.
    guarda = ponte.limites()[0] + SEM_PULSO_S
    for velho in [k for k, t in RETOMADAS.items() if agora - t > guarda]:
        del RETOMADAS[velho]
    RETOMADAS[sid] = agora
    return "retomada"


def foi_retomada(sid: str) -> bool:
    """A tela daqui assumiu esta sessão (o sid e a trava agora são dela)?"""
    return sid in RETOMADAS


async def varrer(agora: float | None = None) -> list[str]:
    """Fecha as sessões sem pulso há mais de SEM_PULSO_S ("ponte_sp_parou") e
    as que nunca pulsaram em NUNCA_PULSOU_S ("nao_conectou"). Devolve os sids
    fechados."""
    agora = time.monotonic() if agora is None else agora
    vencidas: list[tuple[str, str]] = []
    for sid, s in SESSOES.items():
        # Sem pulso nenhum, ultimo_pulso é a hora em que a sessão nasceu.
        if not s.pulsou and agora - s.ultimo_pulso > NUNCA_PULSOU_S:
            vencidas.append((sid, "nao_conectou"))
        elif agora - s.ultimo_pulso > SEM_PULSO_S:
            vencidas.append((sid, "ponte_sp_parou"))
    for sid, motivo in vencidas:
        try:
            await encerrar(sid, motivo)
        except Exception as e:  # noqa: BLE001 - uma sessão com erro não segura as outras
            logger.warning("celulares_sp_vigia_falhou", erro=type(e).__name__)
    return [sid for sid, _ in vencidas]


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
