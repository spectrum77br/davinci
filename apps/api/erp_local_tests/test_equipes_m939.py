"""M-939 (15/12/2026, Prévia 165): the ERP reads Cadastros › Venda › Equipe from the read-only copy
(kind `equipes`, reference.sql/reference.py), through erp_local/equipes.py, with the 3 of before as
the fallback. The team's number is still the key of everything; the name is only shown."""

# ruff: noqa: F811 - fixtures imported from the shared suites

import json
import sqlite3
from pathlib import Path

import pytest
from test_anuncios import (
    ATLAS_M,
    ATLAS_S,
    EVERY,
    capture,
    scenario,
    tab,  # noqa: F401
)
from test_bling_presencial import order
from test_store_sales_lista import (
    MARQUEZINI,
    VORTAN,
    base,  # noqa: F401
    cold,  # noqa: F401
    lista,
    numbers,
    reference,
)

from app.erp_local import bling_presencial, listings, store_sales_filtros
from app.erp_local import equipes as e
from app.erp_local.core import ERPError
from app.erp_local.reference import FIELDS, ReferenceStore, validate_reference

TRES = [
    {"id": "1", "nome": "Equipe 1"},
    {"id": "2", "nome": "Equipe 2"},
    {"id": "3", "nome": "Equipe 3"},
]
QUATRO = [
    {"id": "1", "nome": "Londres"},
    {"id": "2", "nome": "Equipe 2"},
    {"id": "3", "nome": "Equipe 10"},
    {"id": "4", "nome": "África"},
]


def _db(rows):
    db = sqlite3.connect(":memory:")
    db.execute(
        "CREATE TABLE reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL, "
        "search TEXT NOT NULL, PRIMARY KEY(kind,id))"
    )
    for i, r in enumerate(rows):
        texto = r if isinstance(r, str) else json.dumps(r)
        db.execute("INSERT INTO reference_rows VALUES ('equipes',?,?,'')", (str(i), texto))
    return db


# ---------------------------------------------------------------- the register


def test_sem_copia_vazia_ou_com_erro_vale_a_reserva():
    assert e.equipes_do_cadastro(_db([])) == TRES
    # No table at all (an ERP before the first copy) and only broken rows: the same fallback.
    assert e.equipes_do_cadastro(sqlite3.connect(":memory:")) == TRES
    ruins = [
        "não é json",
        "null",
        "[]",
        {"id": "1"},
        {"id": "2", "nome": " "},
        {"nome": "X"},
        {"id": None, "nome": "Y"},
    ]
    assert e.equipes_do_cadastro(_db(ruins)) == TRES
    # Whoever reads it may change the list without changing the fallback.
    e.equipes_do_cadastro(_db([]))[0]["nome"] = "outro"
    assert e.equipes_do_cadastro(_db([])) == TRES


def test_le_da_copia_em_az_sem_acento_e_com_o_numero_pelo_valor():
    assert [x["nome"] for x in e.equipes_do_cadastro(_db(QUATRO))] == [
        "África",
        "Equipe 2",
        "Equipe 10",
        "Londres",
    ]
    # Same name but for the capitals: the number decides. A broken row is skipped.
    rows = [{"id": "10", "nome": "norte"}, {"id": "4", "nome": "Norte"}, {"id": "5"}]
    assert [x["id"] for x in e.equipes_do_cadastro(_db(rows))] == ["4", "10"]


def test_a_copia_traz_as_equipes():
    assert FIELDS["equipes"] == {"id", "nome"}
    sql = (Path(e.__file__).with_name("reference.sql")).read_text()
    assert "'equipes',(SELECT coalesce(json_agg(t),'[]') FROM (" in sql
    assert "SELECT numero::text AS id,nome FROM davinci.equipes ORDER BY numero" in sql


def test_copia_sem_equipes_nao_derruba_o_erp_nem_a_lista(tab):
    """An empty register is a good copy and the fallback holds; a copy without the kind at all is
    refused whole, as before, and the last good one stays."""
    assert listings.anuncios(tab)["equipes_cadastro"] == TRES
    linhas = listings.anuncios(tab, todas=True, situacao=EVERY)["total"]
    sem = capture(**scenario())
    sem.pop("equipes")
    with pytest.raises(ERPError):
        ReferenceStore(tab).replace(sem)
    depois = listings.anuncios(tab, todas=True, situacao=EVERY)
    assert depois["total"] == linhas > 0 and depois["equipes_cadastro"] == TRES
    assert validate_reference(capture(**scenario(), equipes=QUATRO))["equipes"] == QUATRO


# ---------------------------------------------------------------- Estoque › Anúncios


def test_anuncios_manda_os_numeros_do_cadastro_e_os_nomes(tab):
    copia = scenario()
    copia["teams"] = [{"id": ATLAS_S, "team": "4"}, {"id": ATLAS_M, "team": "1"}]
    ReferenceStore(tab).replace(capture(**copia, equipes=QUATRO))
    reply = listings.anuncios(tab, todas=True, situacao=EVERY)
    assert sorted(reply["equipes"]) == ["1", "2", "3", "4"]
    assert reply["equipes_cadastro"] == [
        {"id": "4", "nome": "África"},
        {"id": "2", "nome": "Equipe 2"},
        {"id": "3", "nome": "Equipe 10"},
        {"id": "1", "nome": "Londres"},
    ]
    # The filter is still by number: the fourth team finds the listings of its account.
    so_a_4 = listings.anuncios(tab, todas=True, situacao=EVERY, equipe="4")
    assert so_a_4["total"] > 0
    assert {r["equipe"] for r in so_a_4["rows"]} == {"4"}
    assert [c["integration_id"] for c in so_a_4["contas_visiveis"]] == [ATLAS_S]


def test_renomear_a_equipe_troca_so_o_nome_nos_anuncios(tab):
    ReferenceStore(tab).replace(capture(**scenario(), equipes=TRES))
    antes = listings.anuncios(tab, todas=True, situacao=EVERY)
    renomeada = [{"id": "1", "nome": "Norte"}, *TRES[1:]]
    ReferenceStore(tab).replace(capture(**scenario(), equipes=renomeada))
    depois = listings.anuncios(tab, todas=True, situacao=EVERY)
    assert {"id": "1", "nome": "Norte"} in depois["equipes_cadastro"]
    assert [(r["chave_id"], r["equipe"]) for r in depois["rows"]] == [
        (r["chave_id"], r["equipe"]) for r in antes["rows"]
    ]


# ---------------------------------------------------------------- Operação › Pedidos


def test_pedidos_sem_copia_manda_a_reserva_e_tudo_o_mais_igual(base):
    assert lista(base)["equipes_cadastro"] == TRES


def test_pedidos_manda_os_nomes_e_filtra_e_cerca_pelo_numero(base):
    antes = lista(base)
    reference(base, "equipes", QUATRO)
    reference(base, "teams", [{"id": VORTAN, "team": "4"}, {"id": MARQUEZINI, "team": "1"}])
    reply = lista(base)
    assert [x["nome"] for x in reply["equipes_cadastro"]] == [
        "África",
        "Equipe 2",
        "Equipe 10",
        "Londres",
    ]
    assert numbers(reply) == numbers(antes)
    assert reply["opcoes"]["equipes"] == ["1", "4"], "the numbers the orders have"
    da_4 = [r["number"] for r in reply["items"] if r["equipe"] == "4"]
    assert da_4 == [r["number"] for r in antes["items"] if r["store_id"] == VORTAN] != []
    assert numbers(lista(base, {"equipes": ["4"]})) == da_4
    cercada = lista(base, {"cerca": {"equipes": ["4"]}})
    assert numbers(cercada) == da_4
    # The fence cuts the orders and the menu, not the names.
    assert cercada["opcoes"]["equipes"] == ["4"]
    assert cercada["equipes_cadastro"] == reply["equipes_cadastro"]


def test_renomear_a_equipe_chega_aos_pedidos_sem_mexer_nas_linhas(base):
    reference(base, "equipes", TRES)
    antes = lista(base)
    reference(base, "equipes", [{"id": "2", "nome": "Norte"}])
    depois = lista(base)
    assert {"id": "2", "nome": "Norte"} in depois["equipes_cadastro"]
    assert depois["items"] == antes["items"] and depois["opcoes"] == antes["opcoes"]


def test_a_lista_le_o_cadastro_uma_vez_por_montagem(base, monkeypatch):
    """Pedidos is the most used screen: the register is read with the rest of the copy, never once
    per request or per row."""
    vezes = []
    de_verdade = store_sales_filtros.equipes_do_cadastro
    monkeypatch.setattr(
        store_sales_filtros, "equipes_do_cadastro", lambda db: vezes.append(1) or de_verdade(db)
    )
    for body in ({}, {"equipes": ["2"]}, {"q": "a001"}):
        lista(base, body)
    assert len(vezes) == 1


# ---------------------------------------------------------------- Venda Presencial


def test_venda_presencial_pega_o_numero_que_veio_do_cadastro(base):
    sem = {**order("205004", [("a001.pi", "Sem equipe")]), "equipe_numero": None}
    sem["sales_team"] = None
    vendas = [
        order("205001", [("a001.pi", "Da 3")]),
        order("205002", [("a001.pi", "Da 4")], equipe=4),
        sem,
    ]
    assert bling_presencial.run(base, reader=lambda _: vendas) == {"orders": 3}
    items = lista(base, {"plataformas": ["presencial"]})["items"]
    assert {r["bling_number"]: r["equipe"] for r in items} == {
        "205001": "3",
        "205002": "4",
        "205004": None,
    }
    sql = bling_presencial.SQL
    assert "LEFT JOIN davinci.equipes q ON q.id = c.sales_team" in sql
    assert "q.numero::text AS equipe_numero" in sql
    assert "GROUP BY v.numero, c.name, c.sales_team, q.numero" in sql
