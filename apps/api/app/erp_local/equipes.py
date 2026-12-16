"""The sales teams in the ERP (M-939, Prévia 165, 15/12/2026).

DaVinci's Cadastros › Venda › Equipe (table davinci.equipes, M-916) comes in the read-only copy
(reference.sql / reference.py, kind `equipes`, refreshed with the rest every few minutes). Every
ERP screen that shows a team reads it here:

    lista = equipes_do_cadastro(db)      # db = the ERP's sqlite connection → [{id, nome}]

`id` is the team's NUMBER as text ("1"): the key of everything in the ERP (the filter, the fence,
the copy's `teams` and `contas_equipe`). The NAME is only shown. With no copy yet (or one from
before the register, an empty one, or a failed read) the 3 of before hold (RESERVA), the same as
DaVinci's services/equipes.RESERVA_EQUIPES.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata

RESERVA = (
    {"id": "1", "nome": "Equipe 1"},
    {"id": "2", "nome": "Equipe 2"},
    {"id": "3", "nome": "Equipe 3"},
)


def chave_az(nome):
    """A–Z without accents or capitals, and a number by its value: Equipe 2 before Equipe 10."""
    texto = unicodedata.normalize("NFKD", str(nome or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).casefold().strip()
    return [
        (0, int(parte), "") if parte.isdecimal() else (1, 0, parte)
        for parte in re.split(r"(\d+)", texto)
        if parte
    ]


def equipes_do_cadastro(db):
    """[{id, nome}] A–Z by name, from the read-only copy. No copy, an empty one or a failed read →
    the 3 of before (RESERVA)."""
    try:
        rows = db.execute("SELECT data FROM reference_rows WHERE kind='equipes'").fetchall()
    except sqlite3.Error:
        rows = []
    lista = []
    for row in rows:
        try:
            e = json.loads(row[0])
            numero, nome = str(e["id"] or "").strip(), str(e["nome"] or "").strip()
        except (TypeError, ValueError, KeyError):
            continue
        if numero and nome:
            lista.append({"id": numero, "nome": nome})
    if not lista:
        lista = [dict(e) for e in RESERVA]
    return sorted(lista, key=lambda e: (chave_az(e["nome"]), chave_az(e["id"])))
