"""Descrição única do produto, compartilhada com a lista, documentos e a migração M-646.

Funções puras: o ERP não importa o serviço de consultas ao DaVinci para criar uma venda.
O porte de product-title.js permanece acessível como estoque_movimentacao.titulo_limpo.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

# ------------------------------------------------------------------ título limpo (a Descrição)
# Porte de erp_local/static/product-title.js (tituloLimpo), a Descrição da lista Produtos: a do
# p2TituloOf com as colunas Cor e Produto modelo à vista e sem Condição (o nome sem a cor e sem o
# que os dados da China já guardam no parêntese do fornecedor). As regras estão comentadas lá.

# M-462: o AVULSO do fim sai sempre; estas, só com a condição marcada.
_TITULO_CONDICOES = {"salvado": ("SALVADO", "AVARIADO")}
_TITULO_COR_APELIDOS = {"azul tiffany": ("tiffany",), "burgundy": ("bordo",)}
_TITULO_COND_FIM = re.compile(r"\s+(AVULSO|SALVADO|AVARIADO)$", re.IGNORECASE)
_TITULO_PAREN_FIM = re.compile(r"\s*\([^()]*\)$")


def titulo_norm(v: Any) -> str:
    texto = unicodedata.normalize("NFD", "" if v is None else str(v))
    texto = "".join(c for c in texto if not 0x300 <= ord(c) <= 0x36F)
    return re.sub(r"\s+", " ", texto.lower()).strip()


def _chave(v: Any) -> str:
    return re.sub(r"[\s-]+", "", titulo_norm(v))


def _paren_china(paren: str, china: dict) -> str | None:
    modelo, cor = _chave(china.get("modelo")), _chave(china.get("cor"))
    fornecedor = _chave(china.get("fornecedor"))
    partes = [x.strip() for x in paren[1:-1].split(" - ")]
    fica = [True] * len(partes)
    sigla = _chave(partes[0])
    tem_sigla = len(sigla) > 1 and fornecedor.startswith(sigla)
    tirou = False
    for campo, com_sigla in ((modelo, tem_sigla), (cor, False)):
        if not campo:
            continue
        for n, x in enumerate(partes):
            if fica[n] and (
                _chave(x) == campo or (com_sigla and n > 0 and sigla + _chave(x) == campo)
            ):
                fica[n] = False
                tirou = True
                break
    if not tirou:
        return None
    if fica[0] and tem_sigla:
        fica[0] = False
    sobra = [x for n, x in enumerate(partes) if fica[n]]
    return f"({' - '.join(sobra)})" if sobra else ""


def _mesma_cor(texto: str, cor: str) -> bool:
    a, b = titulo_norm(texto).split(" "), titulo_norm(cor).split(" ")
    return (
        bool(b[0])
        and len(a) == len(b)
        and all(
            w == b[i]
            or (len(w) > 1 and w.endswith("a") and b[i].endswith("o") and w[:-1] == b[i][:-1])
            for i, w in enumerate(a)
        )
    )


def _titulo_limpo_base(
    nome: Any, cor_nome: Any = None, condicoes: list[str] | None = None, china: Any = None
) -> str:
    """A regra de antes da M-515 (tituloLimpoBase)."""
    original = "" if nome is None else str(nome)
    cor = titulo_norm(cor_nome)
    marcadas = {titulo_norm(c) for c in condicoes or []}
    tira = {"AVULSO", *(w for k, ws in _TITULO_CONDICOES.items() if k in marcadas for w in ws)}
    com_china = isinstance(china, dict) and bool(
        _chave(china.get("modelo")) or _chave(china.get("cor"))
    )
    t = re.sub(r"\s+", " ", original).strip()
    tirou_cor = tirou_condicao = tirou_china = paren = False
    fim: list[str] = []
    while True:
        m = _TITULO_COND_FIM.search(t)
        if m:
            if m.group(1).upper() in tira:
                tirou_condicao = True
            else:
                fim.insert(0, m.group(1))
            t = t[: m.start()]
            continue
        m = None if paren else _TITULO_PAREN_FIM.search(t)
        if m:
            paren = True
            texto = m.group(0).strip()
            sem = _paren_china(texto, china) if com_china else None
            if sem is not None:
                tirou_china = True
                texto = sem
            if texto:
                fim.insert(0, texto)
            t = t[: m.start()]
            continue
        break
    if cor:
        mais = t.find(" + ")
        principal, resto = (t, "") if mais < 0 else (t[:mais], t[mais:])
        traco = principal.rfind(" - ")
        sem_cor: str | None = None
        cores = [cor, *_TITULO_COR_APELIDOS.get(cor, ())]
        if traco >= 0:
            if any(_mesma_cor(principal[traco + 3 :], c) for c in cores):
                sem_cor = principal[:traco]
        else:
            palavras = principal.split(" ")
            for c in cores:
                n = len(c.split(" "))
                if len(palavras) > n and _mesma_cor(" ".join(palavras[-n:]), c):
                    sem_cor = re.sub(r"[\s-]+$", "", " ".join(palavras[:-n]))
                    break
        if sem_cor is not None and sem_cor.strip():
            t = sem_cor.rstrip() + resto
            tirou_cor = True
    if (not tirou_cor and not tirou_condicao and not tirou_china) or not t.strip():
        return original
    return " ".join([t.strip(), *fim])


# M-515 (06/12/2026): a regra da mala, só no Centro de custo Mala (os passos 0–4 estão comentados no
# product-title.js). `produto` = {"modelo": o Produto modelo, "centro": o Centro de custo que vale,
# "composto": é kit}. Os padrões são os do JS ([0-9] e \Z no lugar de \d e $, que aqui pegam mais).
_MALA_CARACTERISTICAS = ("premium", "trava tripla", "trava dupla", "duplo")
_MALA_DT = re.compile(r"\([^()]*\)|(^|\s)dt(?=\s|\Z)", re.IGNORECASE)
_MALA_TAMANHO_FIM = re.compile(r"\s+tamanho\s+([0-9]+(?:\.[0-9]+)*)\s*\Z", re.IGNORECASE)
_MALA_PECAS = re.compile(r"\([^()]*\)|[^\s()]+")
_MALA_KIT = re.compile(r"^Mala(\s+tamanho\s+[0-9]+(?:\.[0-9]+)+)(?=\s|\Z)", re.IGNORECASE)


def _da_mala(produto: Any) -> bool:
    return isinstance(produto, dict) and titulo_norm(produto.get("centro")) == "mala"


def _mala_antes(nome: str) -> str:
    """Passo 0: sem o "dt" solto (fora de parêntese) e sem o "tamanho N" repetido no fim."""
    t = _MALA_DT.sub(lambda m: m.group(0) if m.group(0).startswith("(") else m.group(1), nome)
    m = _MALA_TAMANHO_FIM.search(t)
    if m and re.search(
        r"(^|\s)tamanho\s+" + re.escape(m.group(1)) + r"(?=\s|\Z)", t[: m.start()], re.IGNORECASE
    ):
        return t[: m.start()]
    return t


def _mala_depois(texto: str, produto: dict) -> str:
    """Passos 1 a 4, sobre a Descrição de hoje."""
    palavras = {w for w in titulo_norm(produto.get("modelo")).split(" ") if w}

    def peca(m: re.Match) -> str:
        x = m.group(0)
        if not x.startswith("("):
            return "" if titulo_norm(x) in palavras else x
        fica = [
            p.strip()
            for p in x[1:-1].split(" - ")
            if titulo_norm(p.strip()) in _MALA_CARACTERISTICAS
        ]
        return f"({' - '.join(fica)})" if fica else ""

    t = re.sub(r"\s+", " ", _MALA_PECAS.sub(peca, texto)).strip()
    return _MALA_KIT.sub(r"Kit Malas\1", t) if produto.get("composto") else t


def titulo_limpo(
    nome: Any,
    cor_nome: Any = None,
    condicoes: list[str] | None = None,
    china: Any = None,
    produto: Any = None,
) -> str:
    """tituloLimpo(nome, corNome, condicoesNomes, china, produto).texto."""
    hoje = _titulo_limpo_base(nome, cor_nome, condicoes, china)
    if not _da_mala(produto):
        return hoje
    original = "" if nome is None else str(nome)
    antes = _mala_antes(original)
    base = hoje if antes == original else _titulo_limpo_base(antes, cor_nome, condicoes, china)
    return _mala_depois(base, produto) or hoje


NFE_NAME_LIMIT = 120


def contains_color(description: str, color: str) -> bool:
    """Cor inteira, sem distinguir maiúsculas/acento; 'Rosa' não casa com 'Rosado'."""
    color = titulo_norm(color)
    return (
        bool(color)
        and re.search(r"(?<!\w)" + re.escape(color) + r"(?!\w)", titulo_norm(description))
        is not None
    )


def document_title(name: str, metadata: dict, *, composed: bool = False) -> dict:
    """A cópia nova: Descrição da lista + Cor, sem duplicar a cor já escrita."""
    color = str(metadata.get("cor") or "").strip()
    description = titulo_limpo(
        name,
        color,
        metadata.get("condicoes"),
        metadata.get("china"),
        {"modelo": metadata.get("modelo"), "centro": metadata.get("centro"), "composto": composed},
    )
    suffix = " - " + color if color and not contains_color(description, color) else ""
    return {
        "version": 1,
        "description": description,
        "color": color,
        "suffix": suffix,
        "name": description + suffix,
    }


def fiscal_name(snapshot: dict) -> str:
    """Só a cópia M-645 é limitada; pedidos anteriores e importados mantêm seu texto.

    O mesmo valor chega ao XML local e ao faturador pelo tradutor do pedido. Recibo e orçamento
    continuam com o texto completo guardado em name. O sufixo da Cor nunca é cortado.
    """
    name = snapshot.get("name") or snapshot.get("sku", "")
    title = snapshot.get("document_title")
    if not isinstance(title, dict) or title.get("version") != 1 or len(name) <= NFE_NAME_LIMIT:
        return name
    suffix = title["suffix"]
    if len(suffix) >= NFE_NAME_LIMIT:
        from app.erp_local.core import ERPError

        raise ERPError("document_color", "A Cor não cabe na descrição da nota fiscal.", 409)
    return title["description"][: NFE_NAME_LIMIT - len(suffix)].rstrip() + suffix
