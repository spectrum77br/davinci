"""Ticket de uso único e uma sessão por celular (Redis principal).

- Trava `davinci:celulares:trava:<id>`: quem está com a tela do celular. Nasce
  no "Abrir" (estado "reservada", vale RESERVA_S) e a ponte a renova enquanto
  a tela está aberta (estado "ativa", vale TRAVA_S). Outra pessoa recebe "em
  uso"; a MESMA pessoa que abre de novo (recarregou a página, outra aba)
  substitui a sessão: a velha percebe e fecha sozinha.
- Ticket `davinci:celulares:ticket:<t>`: 60 s, uso único (GETDEL), preso à
  pessoa, ao celular e à sessão. O navegador o manda no subprotocolo do
  WebSocket ("tkt.<t>"), não no endereço (o endereço vai para os logs). O
  vencimento vai junto ("exp", epoch). Gasto, só uma coisa o põe de volta: o
  "entrar" da ponte de São Paulo que a ponte abandonou antes da resposta
  (devolver_ticket), por até 20 s e nunca além dos 60 s originais.
- Marcador de retomada `davinci:celulares:retomada:<sha256 do ticket>`: o
  "entrar" da SP o grava logo depois de gastar o ticket ({u, c, s}, até 20 s,
  nunca além do ticket). Se a ponte desistiu DEPOIS da conferência, a sessão
  da SP ficou registrada sem ninguém do outro lado e o navegador cai para a
  tela daqui com o MESMO ticket, já gasto: o marcador deixa a tela daqui
  assumir essa sessão (routers/celulares.py `_retomar_da_sp`). A chave leva o
  hash: o ticket puro não fica no Redis depois de gasto.

Além do Redis, a ponte deixa a sessão viva num registro deste processo
(`VIVAS`): o "Encerrar" marca a sessão e a vigia da ponte fecha em menos de
1 s. A api roda num processo só; com mais de um, a trava apagada no Redis
fecha a sessão na renovação seguinte.

Nada aqui usa o Redis do IP da loja (ipcel_redis).
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

PREFIXO = "davinci:celulares:"
TICKET_S = 60
RESERVA_S = 90
TRAVA_S = 30
_RX_TICKET = re.compile(r"^[A-Za-z0-9_-]{32,64}$")


async def _redis():
    # Import tardio: os testes trocam esta função por um Redis de mentira.
    from app.redis_client import redis

    return redis


def k_trava(celular_id: int) -> str:
    return f"{PREFIXO}trava:{int(celular_id)}"


def k_ticket(ticket: str) -> str:
    return f"{PREFIXO}ticket:{ticket}"


def k_retomada(ticket: str) -> str:
    return f"{PREFIXO}retomada:{hashlib.sha256(ticket.encode()).hexdigest()}"


def k_abrir(user_id: object) -> str:
    return f"{PREFIXO}abrir:{user_id}"


class EmUsoError(Exception):
    def __init__(self, trava: dict) -> None:
        super().__init__("em_uso")
        self.trava = trava


def _ler_json(bruto) -> dict | None:
    if not bruto:
        return None
    try:
        d = json.loads(bruto)
    except (TypeError, ValueError):
        return None
    return d if isinstance(d, dict) else None


async def ler_trava(celular_id: int) -> dict | None:
    r = await _redis()
    return _ler_json(await r.get(k_trava(celular_id)))


async def reservar(celular_id: int, *, user_id: object, nome: str) -> tuple[dict, dict | None]:
    """Reserva o celular para esta pessoa. Devolve (trava nova, trava substituída
    da mesma pessoa ou None). Outra pessoa com a tela → EmUsoError."""
    r = await _redis()
    trava = {
        "sid": secrets.token_urlsafe(12),
        "u": str(user_id),
        "nome": nome,
        "inicio": datetime.now(UTC).isoformat(),
        "estado": "reservada",
    }
    texto = json.dumps(trava)
    if await r.set(k_trava(celular_id), texto, ex=RESERVA_S, nx=True):
        return trava, None
    anterior = await ler_trava(celular_id)
    if anterior is None:
        # Venceu entre o SET e o GET: tenta de novo uma vez.
        if await r.set(k_trava(celular_id), texto, ex=RESERVA_S, nx=True):
            return trava, None
        anterior = await ler_trava(celular_id) or {}
    if anterior.get("u") != str(user_id):
        raise EmUsoError(anterior)
    await r.set(k_trava(celular_id), texto, ex=RESERVA_S)
    return trava, anterior


async def renovar(celular_id: int, sid: str) -> str:
    """A ponte, enquanto a tela está aberta. "ok" | "substituida" (a trava é de
    outra sessão) | "sumiu" (alguém encerrou)."""
    r = await _redis()
    atual = await ler_trava(celular_id)
    if atual is None:
        return "sumiu"
    if atual.get("sid") != sid:
        return "substituida"
    if atual.get("estado") != "ativa":
        atual["estado"] = "ativa"
        await r.set(k_trava(celular_id), json.dumps(atual), ex=TRAVA_S)
    else:
        await r.expire(k_trava(celular_id), TRAVA_S)
    return "ok"


async def soltar(celular_id: int, sid: str) -> bool:
    """Apaga a trava só se ainda for desta sessão."""
    r = await _redis()
    atual = await ler_trava(celular_id)
    if atual is None or atual.get("sid") != sid:
        return False
    await r.delete(k_trava(celular_id))
    return True


async def soltar_qualquer(celular_id: int) -> dict | None:
    """O "Encerrar": tira a trava de quem estiver (devolve a que havia)."""
    r = await _redis()
    return _ler_json(await r.getdel(k_trava(celular_id)))


async def criar_ticket(*, user_id: object, celular_id: int, sid: str) -> str:
    r = await _redis()
    # "exp": o que devolve (devolver_ticket) ou marca (marcar_retomada) nunca
    # passa dele. Arredondado para baixo: nunca depois do prazo do Redis.
    exp = int(time.time()) + TICKET_S
    dados = json.dumps({"u": str(user_id), "c": int(celular_id), "s": sid, "exp": exp})
    for _ in range(3):
        ticket = secrets.token_urlsafe(32)
        if await r.set(k_ticket(ticket), dados, ex=TICKET_S, nx=True):
            return ticket
    raise RuntimeError("ticket_colidiu")  # 256 bits: não acontece


async def usar_ticket(ticket: str | None) -> dict | None:
    """Gasta o ticket (uso único). None = inválido, vencido ou já usado."""
    if not ticket or not _RX_TICKET.match(ticket):
        return None
    r = await _redis()
    return _ler_json(await r.getdel(k_ticket(ticket)))


# O ticket devolvido e o marcador de retomada valem pouco: o navegador cai da
# SP para a Alemanha em segundos (ESPERA_SP_MS = 8 s, apps/web/lib/celulares.ts).
TICKET_DEVOLVIDO_S = 20
RETOMADA_S = 20


def _restante(dados: dict, teto: int) -> int:
    """Os segundos que cabem: `teto`, sem passar do vencimento do ticket
    ("exp"). 0 ou menos = já venceu. Ticket sem "exp" (de antes de 10/12) = `teto`."""
    exp = dados.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, int | float):
        return teto
    return min(teto, int(exp - time.time()))


async def devolver_ticket(ticket: str, dados: dict) -> bool:
    """Põe de volta um ticket gasto à toa: a ponte da SP desistiu do "entrar"
    antes da resposta, e o navegador vai usar o MESMO ticket na tela daqui.
    Vale até TICKET_DEVOLVIDO_S, nunca além do vencimento original; vencido não
    volta. NX: se a chave já existe, não mexe."""
    if not ticket or not _RX_TICKET.match(ticket):
        return False
    ex = _restante(dados, TICKET_DEVOLVIDO_S)
    if ex <= 0:
        return False
    r = await _redis()
    return bool(await r.set(k_ticket(ticket), json.dumps(dados), ex=ex, nx=True))


async def marcar_retomada(ticket: str, dados: dict) -> bool:
    """O "entrar" da SP, logo depois de gastar o ticket: guarda de quem ele era
    ({u, c, s}) para a tela daqui, se a ponte desistir sem ver a resposta.
    Vale até RETOMADA_S, nunca além do vencimento do ticket."""
    if not ticket or not _RX_TICKET.match(ticket):
        return False
    ex = _restante(dados, RETOMADA_S)
    if ex <= 0:
        return False
    marca = {"u": dados.get("u"), "c": dados.get("c"), "s": dados.get("s")}
    r = await _redis()
    return bool(await r.set(k_retomada(ticket), json.dumps(marca), ex=ex))


async def usar_retomada(ticket: str | None) -> dict | None:
    """A tela daqui, com um ticket que não valeu: o marcador dele (uso único,
    GETDEL), ou None."""
    if not ticket or not _RX_TICKET.match(ticket):
        return None
    r = await _redis()
    return _ler_json(await r.getdel(k_retomada(ticket)))


async def contar_abertura(user_id: object, *, limite: int, janela_s: int) -> bool:
    """Freio do "Abrir": no máximo `limite` por pessoa na janela. Redis fora =
    não freia (a senha extra continua contando os erros)."""
    try:
        r = await _redis()
        n = int(await r.incr(k_abrir(user_id)))
        await r.expire(k_abrir(user_id), janela_s, nx=True)
    except Exception:  # noqa: BLE001
        return True
    return n <= limite


# ------------------------------------------------------------ sessões deste processo


@dataclass
class SessaoViva:
    celular_id: int
    sid: str
    user_id: str
    nome: str
    inicio: datetime
    iniciada_mono: float = field(default_factory=time.monotonic)
    # O "Encerrar" (ou a desativação) marca aqui; a vigia da ponte fecha.
    parar_motivo: str | None = None
    por: str | None = None


VIVAS: dict[int, SessaoViva] = {}


def registrar(viva: SessaoViva) -> None:
    VIVAS[viva.celular_id] = viva


def desregistrar(viva: SessaoViva) -> None:
    if VIVAS.get(viva.celular_id) is viva:
        VIVAS.pop(viva.celular_id, None)


def pedir_parada(celular_id: int, motivo: str, *, por: str | None = None) -> SessaoViva | None:
    viva = VIVAS.get(int(celular_id))
    if viva is not None and viva.parar_motivo is None:
        viva.parar_motivo = motivo
        viva.por = por
    return viva
