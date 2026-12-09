"""Portas do túnel e a conversa com o controle do celular.

Portas (fixas, decididas pelo id do celular, 1 a 999):
- tela:     15900 + id  →  no celular, 127.0.0.1:5900 (droidVNC-NG)
- controle: 16900 + id  →  no celular, 127.0.0.1:5901 (ouvinte do Termux)
Elas só existem DENTRO do contêiner `celulares_tunel` (rede `celulares_net`,
que só a api alcança); nada disso é publicado no servidor.

Protocolo do controle (o script do celular segue este contrato):
- a api conecta, manda UMA linha ASCII: "start\\n", "stop\\n" ou "status\\n";
- o celular responde UMA linha e fecha:
    "ok ligado"     → a tela está sendo servida em 127.0.0.1:5900;
    "ok desligado"  → nada escuta em 127.0.0.1:5900 (captura parada);
    "erro <motivo>" → não conseguiu (ex.: "erro nao_ligou": pediu o start e a
                      porta 5900 não abriu a tempo).
- "start" e "stop" são idempotentes ("start" com a tela já ligada = "ok ligado").

"Online" (a bolinha verde) = o controle respondeu ao "status". Sondar a porta da
tela não serve: com a captura parada ("Encerrar" desliga o servidor VNC inteiro)
nada escuta lá, e com ela ligada a sonda conta como cliente e acende a tela.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass
from typing import Literal

import structlog

from app.config import get_settings

logger = structlog.get_logger()

PORTA_VNC_BASE = 15900
PORTA_CTL_BASE = 16900
ID_MAX = 999

CONECTAR_S = 4.0
# O celular leva até ~21 s no start e ~9 s no stop (infra/celulares-prontidao/celular/termux/
# comum.sh) mais a ida e volta Alemanha↔Brasil: folga de ~9 s e ~6 s. O front espera 45 s e 25 s.
ESPERA_S = {"start": 30.0, "stop": 15.0, "status": 3.0}
LINHA_MAX = 200
# A lista é recarregada pela tela a cada poucos segundos: a resposta do "status"
# vale este tempo (não martela os celulares nem o túnel).
CACHE_STATUS_S = 10.0

Comando = Literal["start", "stop", "status"]


def porta_vnc(celular_id: int) -> int:
    return PORTA_VNC_BASE + int(celular_id)


def porta_ctl(celular_id: int) -> int:
    return PORTA_CTL_BASE + int(celular_id)


# As duas funções abaixo são o único lugar que diz ONDE conectar (os testes as
# trocam por servidores de mentira).
def endereco_vnc(celular_id: int) -> tuple[str, int]:
    return get_settings().celulares_tunel_host, porta_vnc(celular_id)


def endereco_ctl(celular_id: int) -> tuple[str, int]:
    return get_settings().celulares_tunel_host, porta_ctl(celular_id)


class ControleError(Exception):
    """`code`: celular_offline (nada no túnel), celular_sem_resposta (túnel de
    pé, controle calado), celular_erro (respondeu "erro …"),
    celular_resposta_invalida."""

    def __init__(self, code: str, detalhe: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detalhe = detalhe


async def comando(celular_id: int, cmd: Comando, *, espera: float | None = None) -> str:
    """Manda o comando e devolve a resposta "ok …" (ou levanta ControleError)."""
    if cmd not in ESPERA_S:
        raise ValueError(cmd)
    host, porta = endereco_ctl(celular_id)
    try:
        leitor, escritor = await asyncio.wait_for(asyncio.open_connection(host, porta), CONECTAR_S)
    except (OSError, TimeoutError) as e:
        raise ControleError("celular_offline") from e
    try:
        escritor.write(f"{cmd}\n".encode())
        await escritor.drain()
        linha = await asyncio.wait_for(
            leitor.readline(), espera if espera is not None else ESPERA_S[cmd]
        )
    except TimeoutError as e:
        raise ControleError("celular_sem_resposta", "demorou") from e
    except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError) as e:
        raise ControleError("celular_sem_resposta") from e
    finally:
        escritor.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(escritor.wait_closed(), 2)
    texto = linha[:LINHA_MAX].decode("ascii", "replace").strip()
    if not texto:
        # O túnel aceitou (o ssh do celular está de pé), mas o ouvinte do
        # Termux não respondeu: a conexão fecha vazia.
        raise ControleError("celular_sem_resposta")
    if texto == "ok" or texto.startswith("ok "):
        return texto
    if texto == "erro" or texto.startswith("erro "):
        raise ControleError("celular_erro", texto[5:65])
    raise ControleError("celular_resposta_invalida", texto[:60])


@dataclass(frozen=True)
class Sinal:
    """O que a sonda viu. `estado`: pronto | offline | sem_resposta."""

    estado: str
    tela_ligada: bool | None = None
    detalhe: str | None = None

    @property
    def online(self) -> bool:
        return self.estado == "pronto"


_cache: dict[int, tuple[float, Sinal]] = {}


def esquecer(celular_id: int) -> None:
    """Depois de start/stop a resposta guardada do "status" não vale mais."""
    _cache.pop(int(celular_id), None)


async def sondar(celular_id: int) -> Sinal:
    agora = time.monotonic()
    guardado = _cache.get(celular_id)
    if guardado and agora - guardado[0] < CACHE_STATUS_S:
        return guardado[1]
    try:
        resposta = await comando(celular_id, "status")
    except ControleError as e:
        sinal = Sinal("offline" if e.code == "celular_offline" else "sem_resposta", None, e.code)
    else:
        sinal = Sinal("pronto", resposta == "ok ligado")
    _cache[celular_id] = (time.monotonic(), sinal)
    return sinal
