"""M-756 (11/12/2026): the single list of platforms in the ERP (erp_local/plataformas.py), read
from the read-only copy (kind `plataformas`, reference.sql/reference.py)."""

import json
import sqlite3
from pathlib import Path

from app.erp_local import plataformas as p
from app.erp_local.reference import FIELDS

ONZE = ["ml", "shopee", "amazon", "aliexpress", "temu", "tiktok", "shein", "magalu", "carrefour",
        "netshoes", "site"]


def _db(rows):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL, "
               "search TEXT NOT NULL, PRIMARY KEY(kind,id))")
    for r in rows:
        db.execute("INSERT INTO reference_rows VALUES ('plataformas',?,?,'')",
                   (r["id"], json.dumps(r)))
    return db


def test_sem_copia_vale_a_reserva():
    assert [x["codigo"] for x in p.plataformas_do_cadastro(_db([]))] == ONZE
    assert p.plataformas_do_cadastro(_db([]))[0] == {"codigo": "ml", "nome": "ML", "ordem": 1,
                                                    "simbolo": ""}
    # No table at all (an ERP before the first copy): the same fallback.
    assert [x["codigo"] for x in p.plataformas_do_cadastro(sqlite3.connect(":memory:"))] == ONZE


def test_le_da_copia_na_ordem_do_cadastro():
    rows = [
        {"id": "shopee", "codigo": "shopee", "nome": "Shopee", "ordem": 2, "simbolo": ""},
        {"id": "ml", "codigo": "ml", "nome": "Mercado Livre", "ordem": 1, "simbolo": ""},
        {"id": "kwai", "codigo": "kwai", "nome": "Kwai", "ordem": 3,
         "simbolo": "/api/plataformas/kwai/simbolo?v=5"},
        {"id": "ruim", "codigo": "ruim"},  # a broken row is skipped
    ]
    lista = p.plataformas_do_cadastro(_db(rows))
    assert [x["codigo"] for x in lista] == ["ml", "shopee", "kwai"]
    assert p.nome_da_plataforma("mercadolivre", lista) == "Mercado Livre"
    assert p.nome_da_plataforma("Kwai", lista) == "Kwai"
    assert p.nome_da_plataforma("amazon", lista) == "amazon", "fora do cadastro: o código cru"
    assert p.nome_da_plataforma("amazon", lista, padrao="Amazon BR") == "Amazon BR"
    assert p.ordem_da_plataforma("kwai", lista) == 3
    assert p.ordem_da_plataforma("amazon", lista) == 9999
    assert p.nomes_das_plataformas(lista) == {"ml": "Mercado Livre", "shopee": "Shopee",
                                              "kwai": "Kwai"}
    assert lista[2]["simbolo"] == "/api/plataformas/kwai/simbolo?v=5"
    # Without a list: the fallback.
    assert p.nome_da_plataforma("tiktok") == "TikTok"
    assert p.nome_da_plataforma(None) == ""


def test_a_copia_traz_as_plataformas():
    assert FIELDS["plataformas"] == {"id", "codigo", "nome", "ordem", "simbolo"}
    sql = (Path(p.__file__).with_name("reference.sql")).read_text()
    assert "'plataformas',(SELECT coalesce(json_agg(t),'[]') FROM (" in sql
    assert "FROM davinci.plataformas ORDER BY ordem,codigo" in sql
