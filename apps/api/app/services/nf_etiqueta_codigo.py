"""Código de rastreio IMPRESSO na etiqueta, guardado junto dela (01/12/2026).

Por que existe: a câmera da bancada (conferência por câmera, ~/conferencia-visao)
abre o pedido pelo código de barras da etiqueta de envio. Para Shopee, TikTok,
ML, Amazon e a Temu da Barbosa (API) o DaVinci já tem o código ligado ao pedido
(`logistica.rastreio`, nº do envio do ML, chave da NF-e…). Faltavam dois, que o
DaVinci só via dentro do PDF da etiqueta e não guardava:

* Temu sem API (Eron, JLAS, ATV) — etiqueta da Anjun Express, `AJ` + 15
  dígitos (ex. AJ261111162691701). O `nf_etiqueta_lote.ler_etiqueta_temu` só
  LOGAVA o código; o `temu_rastreio` relê o PDF a cada rodada;
* Shein — o pacote da Shein, `GC` + 16 dígitos (levantamento das etiquetas
  reais de 24–27/11 na bancada).

Agora a subida da etiqueta (`/agent/etiqueta` e `/agent/etiqueta-lote`) lê o
código no PDF CRU e grava em `nf_etiqueta_arquivo.rastreio_impresso`, na mesma
linha da etiqueta do pedido (nº do Bling). A câmera já lê essa linha.

Camada PURA (sem banco, sem rede). Só devolve código quando a etiqueta traz UM
código só — dois códigos diferentes (duas etiquetas no mesmo PDF) = None: abrir
o pedido errado na bancada é pior do que não abrir.
"""

from __future__ import annotations

import re

import fitz  # PyMuPDF

# Fronteiras nos dois lados: a etiqueta da Anjun traz também "Pedido: AJ" + 13
# (o mesmo código cortado), PK-<19 dígitos>, PO-029-<17> e a chave de 44
# dígitos — nenhum pedaço deles pode casar.
RE_ANJUN = re.compile(r"(?<![A-Z0-9])AJ\d{15}(?![A-Z0-9])")
RE_SHEIN = re.compile(r"(?<![A-Z0-9])GC\d{16}(?![A-Z0-9])")
FORMATOS: tuple[tuple[str, re.Pattern[str]], ...] = (("anjun", RE_ANJUN), ("shein", RE_SHEIN))


def codigos_no_texto(texto: str | None) -> list[str]:
    """Todos os códigos (Anjun/Shein) do texto, sem repetir, na ordem."""
    t = (texto or "").upper()
    achados: list[str] = []
    for _nome, rx in FORMATOS:
        achados += rx.findall(t)
    return list(dict.fromkeys(achados))


def codigo_no_texto(texto: str | None) -> str | None:
    """O código impresso na etiqueta, quando ela traz UM só (senão None)."""
    achados = codigos_no_texto(texto)
    return achados[0] if len(achados) == 1 else None


def texto_do_pdf(pdf: bytes | None) -> str:
    """Texto de todas as páginas (o PyMuPDF decodifica a fonte CID da Temu,
    que o grep cru não acha). PDF que não abre = ''."""
    if not pdf:
        return ""
    try:
        with fitz.open(stream=pdf, filetype="pdf") as doc:
            return "\n".join(p.get_text() for p in doc)
    except Exception:  # noqa: BLE001 — PDF corrompido vale "sem código"
        return ""


def codigo_no_pdf(pdf: bytes | None) -> str | None:
    """`codigo_no_texto` do PDF inteiro."""
    return codigo_no_texto(texto_do_pdf(pdf))
