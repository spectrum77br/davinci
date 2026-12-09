"""Ticket de uso único e uma sessão por celular (Redis principal).

- Trava `davinci:celulares:trava:<id>`: quem está com a tela do celular. Nasce
  no "Abrir" (estado "reservada", vale RESERVA_S) e a ponte a renova enquanto
  a tela está aberta (estado "ativa", vale TRAVA_S). Outra pessoa recebe "em
  uso"; a MESMA pessoa que abre de novo (recarregou a página, outra aba)
  substitui a sessão: a velha percebe e fecha sozinha.
- Ticket `davinci:celulares:ticket:<t>`: 60 s, uso único (GETDEL), preso à
  pessoa, ao celular e à sessão. O navegador o manda no subprotocolo do
  WebSocket ("tkt.<t>"), não no endereço (o endereço vai para os logs).

Além do Redis, a ponte deixa a sessão viva num registro deste processo
(`VIVAS`): o "Encerrar" marca a sessão e a vigia da ponte fecha em menos de
1 s. A api roda num processo só; com mais de um, a trava apagada no Redis
fecha a sessão na renovação seguinte.

Nada aqui usa o Redis do IP da loja (ipcel_redis).
"""

from __future__ import annotations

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
    dados = json.dumps({"u": str(user_id), "c": int(celular_id), "s": sid})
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
