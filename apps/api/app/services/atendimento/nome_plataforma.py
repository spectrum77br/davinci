"""O nome da plataforma nos TEXTOS que o Atendimento monta (M-763, 11/12/2026).

O dono (11/12): os lugares que usavam a lista fixa de marketplace passam a
seguir o cadastro "Plataforma" (Cadastros › Contas › Plataforma, M-756). O
CÓDIGO (ml, shopee…) continua a chave de tudo o que se grava, compara ou
filtra; só o TEXTO vem do Nome do cadastro (`services/plataformas.py`: a última
leitura deste processo; sem nenhuma, as 11 de reserva). Instagram, Facebook,
WhatsApp e site ficam fixos; fora do cadastro, cada lugar mostra o texto de
hoje (`hoje`) — nada some. A IA não passa por aqui (o texto dela não muda).
"""

from __future__ import annotations

from collections.abc import Mapping

from app.services import plataformas as cadastro

FIXAS = frozenset({"site", "instagram", "facebook", "whatsapp"})
# A resposta de "fora do cadastro" (nenhum Nome do cadastro tem esse texto).
_FORA = "\x00fora-do-cadastro"


def nome_no_texto(
    codigo: str | None, hoje: Mapping[str, str] | None = None, *, cru: bool = True
) -> str | None:
    """O Nome do cadastro do `codigo`. PURA (lê só a última leitura do cadastro).

    As fixas e o código fora do cadastro: o texto de hoje (`hoje[codigo]`); sem
    ele, o código cru (`cru=True`) ou None (`cru=False`, o selo sem sigla).
    """
    c = (codigo or "").strip().lower()
    hoje = hoje or {}
    padrao = hoje[c] if c in hoje else (codigo if cru else None)
    if not c or c in FIXAS:
        return padrao
    nome = cadastro.nome_da_plataforma(c, padrao=_FORA)
    return padrao if nome == _FORA else nome
