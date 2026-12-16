"""O PDF que a tela pede por POST, guardado por uns minutos para o navegador baixar por um endereço.

16/12/2026: no Safari do armazém, o PDF montado na página (endereço `blob:`) abria uma aba com
"O Safari não pode abrir a página" em vez de baixar. Um endereço normal do servidor, com o arquivo
como anexo, baixa em qualquer navegador.

Fica na memória da API (um processo só), nunca em disco: a etiqueta tem nome e endereço de cliente.
Só quem pediu baixa. A API reiniciou, ou passou o prazo: a pessoa imprime de novo.
"""

import secrets
from dataclasses import dataclass
from time import monotonic
from uuid import UUID

VALE_SEGUNDOS = 10 * 60
POR_PESSOA = 3
NO_TOTAL = 200 * 1024 * 1024


@dataclass(frozen=True)
class Guardado:
    dono: UUID
    nome: str
    conteudo: bytes
    ate: float


_guardados: dict[str, Guardado] = {}


def _limpar() -> None:
    agora = monotonic()
    for chave in [c for c, g in _guardados.items() if g.ate <= agora]:
        del _guardados[chave]


def guardar(dono: UUID, nome: str, conteudo: bytes) -> str:
    """Guarda e devolve a chave do endereço. Passou do limite, saem os mais antigos."""
    _limpar()
    da_pessoa = [c for c, g in _guardados.items() if g.dono == dono]
    for chave in da_pessoa[: max(0, len(da_pessoa) - POR_PESSOA + 1)]:
        del _guardados[chave]
    cabe = NO_TOTAL - len(conteudo)
    while _guardados and sum(len(g.conteudo) for g in _guardados.values()) > cabe:
        del _guardados[next(iter(_guardados))]
    chave = secrets.token_urlsafe(24)
    _guardados[chave] = Guardado(dono, nome, conteudo, monotonic() + VALE_SEGUNDOS)
    return chave


def pegar(dono: UUID, chave: str) -> Guardado | None:
    """O arquivo, só para quem pediu. Não apaga: o navegador pode pedir mais de uma vez."""
    _limpar()
    achado = _guardados.get(chave)
    return achado if achado and achado.dono == dono else None
