"""The single list of platforms in the ERP (M-756, Prévia 144, 11/12/2026).

DaVinci's Cadastros › Contas › Plataforma (code, name, order) comes in the read-only copy
(reference.sql / reference.py, kind `plataformas`, refreshed with the rest every few minutes). Every
ERP screen that shows a platform's name or orders by platform reads it here:

    lista = plataformas_do_cadastro(db)       # db = the ERP's sqlite connection
    nome_da_plataforma("ml", lista)          # "ML" ("mercadolivre" counts as ml)
    nome_da_plataforma("xyz", lista)         # "xyz": a code outside the list stays as it is
    nome_da_plataforma("xyz", lista, padrao="Texto de hoje")

The CODE stays the key of everything stored, compared or filtered; the NAME is only shown. With
no copy yet (or an empty one, or a failed read) the 11 of before the register hold (RESERVA), the
same as DaVinci's services/plataformas.RESERVA_PLATAFORMAS.
"""

from __future__ import annotations

import json
import sqlite3

RESERVA = tuple(
    {"codigo": codigo, "nome": nome, "ordem": ordem, "simbolo": ""}
    for ordem, (codigo, nome) in enumerate(
        (
            ("ml", "ML"),
            ("shopee", "Shopee"),
            ("amazon", "Amazon"),
            ("aliexpress", "AliExpress"),
            ("temu", "Temu"),
            ("tiktok", "TikTok"),
            ("shein", "Shein"),
            ("magalu", "Magalu"),
            ("carrefour", "Carrefour"),
            ("netshoes", "Netshoes"),
            ("site", "Site"),
        ),
        1,
    )
)
ORDEM_FORA = 9999
APELIDOS = {"mercadolivre": "ml", "mercado_livre": "ml"}


def codigo_da_plataforma(valor):
    """Lower case without spaces; "mercadolivre"/"Mercado Livre" → ml."""
    if valor is None:
        return ""
    codigo = "".join(str(valor).split()).lower()
    return APELIDOS.get(codigo, codigo)


def plataformas_do_cadastro(db):
    """[{codigo, nome, ordem, simbolo}] in the register's order, from the read-only copy. No copy,
    an empty one or a failed read → the 11 of before (RESERVA)."""
    try:
        rows = db.execute(
            "SELECT data FROM reference_rows WHERE kind='plataformas'"
        ).fetchall()
    except sqlite3.Error:
        rows = []
    lista = []
    for row in rows:
        try:
            p = json.loads(row[0])
            lista.append(
                {
                    "codigo": str(p["codigo"]),
                    "nome": str(p["nome"]),
                    "ordem": int(p["ordem"]),
                    "simbolo": str(p.get("simbolo") or ""),
                }
            )
        except (TypeError, ValueError, KeyError, json.JSONDecodeError):
            continue
    if not lista:
        return [dict(p) for p in RESERVA]
    return sorted(lista, key=lambda p: (p["ordem"], p["codigo"]))


def nome_da_plataforma(codigo, lista=None, padrao=None):
    """The register's name for the code; outside it, `padrao` or the code as it came."""
    alvo = codigo_da_plataforma(codigo)
    for p in lista if lista is not None else RESERVA:
        if p["codigo"] == alvo:
            return p["nome"]
    if padrao is not None:
        return padrao
    return "" if codigo is None else str(codigo)


def ordem_da_plataforma(codigo, lista=None):
    """The register's order for the code; outside it, 9999 (goes last)."""
    alvo = codigo_da_plataforma(codigo)
    for p in lista if lista is not None else RESERVA:
        if p["codigo"] == alvo:
            return int(p["ordem"])
    return ORDEM_FORA


def nomes_das_plataformas(lista=None):
    """{codigo: nome} in the register's order (the map a screen takes with its data)."""
    return {p["codigo"]: p["nome"] for p in (lista if lista is not None else RESERVA)}
