"""NCM do produto (M-273, migration 0550): a regra de limpeza e de conferência, num lugar só.

Usada pelo PUT /api/produto-regras/{sku} (o administrador digita) e pela carga única da Importação
(services/produto_ncm_carga), para as duas gravarem com a MESMA regra:

* `limpar(v)` — o texto como a pessoa digitou → os 8 algarismos ("8517.13.00", "8517 13 00",
  "8517-13-00" e "85171300" gravam 85171300). Tira pontos, espaços e hífens; têm de sobrar
  exatamente 8 algarismos, não todos zero. Vazio (null, "" ou só espaços) → None (apaga). O resto
  (7 ou 9 números, letra, "00000000", número em vez de texto, só pontos…) é recusado com
  `NcmInvalidoError` e a mensagem da tela (`MSG_INVALIDO`).
* `formatar(ncm)` — 85171300 → "8517.13.00" (o jeito de mostrar; o banco guarda só os algarismos).
  O que não tem 8 algarismos sai como veio.

O CHECK do banco (`ck_produto_regras_ncm`) garante o mesmo formato; esta regra é a que dá a
mensagem.
"""

from __future__ import annotations

import re
from typing import Any

from app.models.produto_regras import NCM_TAMANHO

MSG_INVALIDO = (
    "NCM inválido: use os 8 números, com ou sem pontos (ex.: 8517.13.00). Nada foi gravado."
)

# Pontos, espaços (qualquer um, também o não separável) e hífens (o do teclado e os que o
# corretor troca sozinho: ‐ ‑ ‒ – — ―, e o sinal de menos −).
_SEPARADORES = re.compile(r"[.\s\-‐-―−]+")
_OITO = re.compile(rf"[0-9]{{{NCM_TAMANHO}}}")
_ZEROS = "0" * NCM_TAMANHO


class NcmInvalidoError(ValueError):
    """O NCM não tem 8 algarismos (ou é todo zero, ou não é texto): nada é gravado."""

    def __init__(self) -> None:
        super().__init__(MSG_INVALIDO)


def limpar(v: Any) -> str | None:
    """O NCM digitado → os 8 algarismos; vazio → None (apaga). Recusa o resto
    (`NcmInvalidoError`)."""
    if v is None:
        return None
    if not isinstance(v, str):
        raise NcmInvalidoError
    if not v.strip():
        return None
    texto = _SEPARADORES.sub("", v)
    if not _OITO.fullmatch(texto) or texto == _ZEROS:
        raise NcmInvalidoError
    return texto


def valido(v: Any) -> str | None:
    """`limpar` sem exceção: os 8 algarismos, ou None (vazio OU inválido)."""
    try:
        return limpar(v)
    except NcmInvalidoError:
        return None


def formatar(ncm: str | None) -> str | None:
    """85171300 → "8517.13.00". Vazio → None; o que não tem 8 algarismos sai como veio."""
    if ncm is None:
        return None
    texto = ncm.strip()
    if not texto:
        return None
    if _OITO.fullmatch(texto):
        return f"{texto[:4]}.{texto[4:6]}.{texto[6:]}"
    return texto
