"""Avisos da vigia do túnel: a chave de um celular usada em dois lugares.

O celular fica sem bloqueio de tela (decisão do dono), então quem estiver na
casa pode copiar a chave do Termux. Com a cópia, outra máquina entra no túnel
com a mesma chave e, quando a porta do celular solta, serve uma tela falsa
(o admin digitaria ali o login do Mercado Livre). A vigia do túnel
(infra/celulares-prontidao/tunel/vigia.sh) percebe e escreve na pasta
"publico" (CELULARES_PUBLICO_DIR) uma linha por aviso:

    <epoch> SHA256:<impressão da chave> <motivo>

- duas_conexoes: a mesma chave em duas conexões vivas ao mesmo tempo (a vigia
  derruba as duas);
- disputa: a chave tentou entrar de novo, por mais de 90 s, enquanto outra
  conexão dela segurava as portas.

Enquanto houver aviso mais novo que `alerta_liberado_em`, o Abrir daquele
celular fica bloqueado. Sai de duas formas: preparar o celular de novo (chave
nova, a impressão muda) ou alguém conferir e liberar (Editar, com o segundo
código).

O túnel de São Paulo (app/celulares/sp.py) roda a mesma vigia, que escreve no
disco de lá: a ponte da SP manda o arquivo inteiro a cada minuto (POST
/api/celulares-sp/estado) e os avisos dela contam aqui como os daqui (a mesma
chave serve nos dois túneis). Ficam só na memória: a api reiniciou = sem os
avisos da SP até o próximo relato (a SP também não é oferecida até lá).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import structlog

from app.celulares import chaves
from app.config import get_settings

logger = structlog.get_logger()

ARQUIVO = "alertas"
# A vigia guarda as 500 linhas mais novas; isto sobra.
LER_MAX = 256 * 1024
_RX = re.compile(r"^(\d{9,11}) (SHA256:[A-Za-z0-9+/]{43}) (duas_conexoes|disputa)$")

TEXTOS = {
    "duas_conexoes": "A chave deste celular estava em duas conexões ao mesmo tempo.",
    "disputa": "A chave deste celular tentou entrar de outro lugar enquanto ele estava conectado.",
}


@dataclass(frozen=True)
class Alerta:
    quando: datetime
    motivo: str


def interpretar(texto: str, avisos: dict[str, Alerta] | None = None) -> dict[str, Alerta]:
    """Impressão da chave → o aviso mais novo dela (linha fora do formato é
    ignorada). Com `avisos`, junta neles."""
    avisos = {} if avisos is None else avisos
    for linha in texto.splitlines():
        m = _RX.match(linha.strip())
        if not m:
            continue
        a = Alerta(datetime.fromtimestamp(int(m.group(1)), UTC), m.group(3))
        atual = avisos.get(m.group(2))
        if atual is None or a.quando >= atual.quando:
            avisos[m.group(2)] = a
    return avisos


# Os avisos da vigia do túnel de São Paulo, como a ponte de lá relatou por último.
_DA_SP: dict[str, Alerta] = {}


def guardar_da_sp(texto: str) -> None:
    """O arquivo de avisos do túnel de São Paulo (substitui o relato anterior)."""
    global _DA_SP
    _DA_SP = interpretar(texto[-LER_MAX:])


def _do_arquivo() -> str:
    pasta = (get_settings().celulares_publico_dir or "").strip()
    if not pasta:
        return ""
    try:
        with open(Path(pasta) / ARQUIVO, "rb") as f:
            f.seek(0, 2)
            tam = f.tell()
            f.seek(max(0, tam - LER_MAX))
            return f.read().decode("ascii", "replace")
    except FileNotFoundError:
        return ""
    except OSError:
        logger.warning("celulares_alertas_ilegivel")
        return ""


def ler() -> dict[str, Alerta]:
    """Impressão da chave → o aviso mais novo dela, da vigia daqui (sem pasta ou
    sem arquivo = nada) e da de São Paulo (o último relato)."""
    return interpretar(_do_arquivo(), dict(_DA_SP))


def do_celular(celular, avisos: dict[str, Alerta]) -> Alerta | None:
    """O aviso que ainda vale para este celular (chave atual, depois do último "liberar")."""
    if not getattr(celular, "chave_publica", None):
        return None
    a = avisos.get(chaves.impressao(celular.chave_publica) or "")
    if a is None:
        return None
    liberado = getattr(celular, "alerta_liberado_em", None)
    if liberado is not None and a.quando <= liberado:
        return None
    return a
