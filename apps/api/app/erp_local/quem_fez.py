"""Who did it, by NAME (M-957, Prévia 167, 15/12/2026).

The ERP keeps storing the person's key: the gate's X-ERP-Actor, the e-mail of the DaVinci user, or
their open_id ("usuario:<uuid>") for whoever has no e-mail. That key is also what access_users and
ERP_ADMINS compare, so it never changes. Only what a screen, a print or a sheet SHOWS goes through
here, when read:

    quem = tradutor(db)      # db = the ERP's sqlite connection
    quem("ana@x.com")        # → "Ana"; no such person, or a person with no name → "—"
    quem("espelho do Bling") # → the same text: not a person's key (robots, names, "ERP", "")

The names come in the read-only copy (kind `usuarios`, reference.sql), one row per DaVinci user.
"""

from __future__ import annotations

import json
import re
import sqlite3

from app.erp_local.equipes import chave_az

SEM_NOME = "—"
_UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+")


def chave_de_pessoa(valor):
    """The key as it is compared (no capitals, without open_id's "email:"), or None when the value
    is not the key of a person."""
    texto = str(valor or "").strip().casefold().removeprefix("email:")
    sem_prefixo = texto.removeprefix("usuario:")
    if _UUID.fullmatch(sem_prefixo) or _EMAIL.fullmatch(texto):
        return texto
    return None


def usuarios(db):
    """The DaVinci users of the read-only copy; [] with no copy yet or a failed read."""
    try:
        rows = db.execute("SELECT data FROM reference_rows WHERE kind='usuarios'").fetchall()
    except sqlite3.Error:
        return []
    lista = []
    for row in rows:
        try:
            u = json.loads(row[0])
            lista.append({**u, "nome": str(u["nome"] or "").strip(), "id": str(u["id"] or "")})
        except (TypeError, ValueError, KeyError):
            continue
    return lista


def _nomes(db):
    nomes = {}
    for u in usuarios(db):
        for valor in (u["id"], "usuario:" + u["id"], u.get("open_id"), u.get("email")):
            if chave := chave_de_pessoa(valor):
                nomes[chave] = u["nome"]
    return nomes


def tradutor(db):
    """key → name for one reading. The copy is read once, and only if a person's key shows up."""
    nomes = None

    def quem(valor):
        nonlocal nomes
        chave = chave_de_pessoa(valor)
        if chave is None:
            return valor
        if nomes is None:
            nomes = _nomes(db)
        return nomes.get(chave) or SEM_NOME

    return quem


def traduzir(valor, quem):
    """A copy of `valor` (dicts and lists) with who did it by name (`actor`, `…_by`)."""
    if isinstance(valor, list):
        return [traduzir(v, quem) for v in valor]
    if not isinstance(valor, dict):
        return valor
    return {
        k: quem(v)
        if isinstance(v, str) and (k == "actor" or k.endswith("_by"))
        else traduzir(v, quem)
        for k, v in valor.items()
    }


def pessoas(db, ja_na_lista=()):
    """Who can be chosen in Cadastros › Usuários e perfis: [{chave, nome}], A–Z. The active users
    with a name, and whoever is already in the ERP's list. The key is the one the gate sends (the
    e-mail, or the open_id without it), as access_users keeps it."""
    tem = {chave_de_pessoa(a) for a in ja_na_lista} - {None}
    lista = []
    for u in usuarios(db):
        chave = chave_de_pessoa(u.get("email")) or chave_de_pessoa(u.get("open_id"))
        if not chave or not u["nome"]:
            continue
        if chave in tem or (
            u.get("ativo") is True and not str(u.get("open_id") or "").startswith("system:")
        ):
            lista.append({"chave": chave, "nome": u["nome"]})
    return sorted(lista, key=lambda p: (chave_az(p["nome"]), p["chave"]))
