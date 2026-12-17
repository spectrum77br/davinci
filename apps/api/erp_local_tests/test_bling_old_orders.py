"""Bling's orders of the last 180 days in Pedidos 2 (30/11/2026; 6 months until 07/12/2026, then 92 days
until the M-831 of 14/12/2026): the hourly reading, the number and situation of the sales read more than 30 days ago, and the orders
the ERP did not read shown as copies. Nothing here reads DaVinci, Bling or the network."""

# ruff: noqa: F811 - the fixtures come from test_store_sales_lista

import json
from datetime import UTC, datetime, timedelta

import pytest
from test_store_sales_lista import (  # noqa: F401 - fixtures
    MARQUEZINI,
    SEM_EQUIPE,
    VORTAN,
    account,
    base,
    catalog,
    cold,
    lista,
    mirror,
    reference,
    sale,
)

from app.erp_local import bling_old_orders, store_sales_filtros, store_sales_resumo
from app.erp_local.core import ERPError

NOW = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)
# Bling's store codes: vortan (an account the ERP reads), an old Shopee store the ERP never
# read, and the store of returns and stock counts (not a marketplace).
LOJA_VORTAN, LOJA_VELHA, LOJA_BALANCO = "204438129", "205018889", "205660518"


def raw(store_number, number, situation="83953", day="2026-08-12", store=LOJA_VORTAN, **more):
    return {
        "store_number": store_number,
        "number": number,
        "situation": situation,
        "day": day,
        "store": store,
        "total": "3095.00",
        "items": [{"sku": "dg090.pi+a001.pi", "quantity": "1", "price": "3095.00"}],
        **more,
    }


def stores(erp):
    """DaVinci's stores (vortan's Bling code) and Bling's own list of stores with their kind."""
    reference(
        erp,
        "stores",
        [{"id": "s1", "bling_store_id": LOJA_VORTAN, "integration_id": VORTAN, "name": "vortan"}],
    )
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS bling_channel_copy "
            "(id INTEGER PRIMARY KEY, data TEXT NOT NULL, seen_at TEXT NOT NULL)"
        )
        for code, name, kind in (
            (LOJA_VORTAN, "Shopee Vortan", "Shopee"),
            (LOJA_VELHA, "Shopee KFA.", "Shopee"),
            (LOJA_BALANCO, "Devolução/Balanço", "LojaFisica"),
        ):
            db.execute(
                "INSERT OR REPLACE INTO bling_channel_copy VALUES (?,?,?)",
                (code, json.dumps({"id": int(code), "descricao": name, "tipo": kind}), "x"),
            )


def read(erp, rows, now=NOW):
    return bling_old_orders.run(erp, reader=lambda sql: rows, now=now)


def by_number(reply):
    return {s["number"]: s for s in reply["items"]}


# ---------------------------------------------------------------- the reading


def test_reading_keeps_what_reads_well_and_only_once_an_hour(erp):
    asked = []

    def reader(sql):
        asked.append(sql)
        return [
            raw("A1", "300001"),
            raw("A2", "300002", situation="12", total=None),
            raw("", "300003"),  # no number at the marketplace
            raw("A4", "30x004"),  # Bling's number is not a number
            raw("A5", "300005", day="12/08/2026"),
            raw("A6", "300006", items=[{"sku": "", "quantity": "1"}]),
            raw("A7", "300007", items=[{"sku": "x", "quantity": "0"}]),
            raw("A8", "300008", store="loja"),
            "lixo",
        ]

    assert bling_old_orders.run(erp, reader=reader, now=NOW) == {
        "orders": 2,
        "unreadable": 7,
        "changed": True,
    }
    assert "current_date - 180" in asked[0] and "bling_orders" in asked[0]
    assert "current_date - 92" not in asked[0]
    assert bling_old_orders.DAYS == 180  # M-831, 14/12/2026 (92 days since 07/12, 6 months before)
    assert asked[0].lstrip().upper().startswith("SELECT")
    with erp.connection() as db:
        assert bling_old_orders.one(db, "A1") == (
            "300001",
            "83953",
            "2026-08-12",
            LOJA_VORTAN,
            "3095.00",
            '[{"sku":"dg090.pi+a001.pi","quantity":"1","price":"3095.00"}]',
        )
        assert bling_old_orders.one(db, "A2")[4] == ""  # no total: kept without it
        assert bling_old_orders.link(db, "A2") == {"number": "300002", "situation": "12"}
        assert bling_old_orders.link(db, "A4") == {} and bling_old_orders.one(db, "nada") is None
        assert set(bling_old_orders.all_orders(db)) == {"A1", "A2"}
    # Inside the hour: nothing is asked. After it: asked again.
    assert bling_old_orders.run(erp, reader=reader, now=NOW + timedelta(minutes=59)) is None
    assert len(asked) == 1
    assert bling_old_orders.run(erp, reader=reader, now=NOW + timedelta(minutes=61))["orders"] == 2
    assert len(asked) == 2


def test_table_is_rewritten_only_when_something_changed(erp):
    assert read(erp, [raw("A1", "300001"), raw("A2", "300002")])["changed"] is True
    with erp.connection() as db:
        before = db.execute(bling_old_orders.SIGNATURE_SQL).fetchone()[0]
        rowids = db.execute("SELECT rowid FROM bling_old_orders ORDER BY 1").fetchall()
    later = NOW + timedelta(hours=2)
    # The same orders in another order: the same content, nothing rewritten.
    assert read(erp, [raw("A2", "300002"), raw("A1", "300001")], later)["changed"] is False
    with erp.connection() as db:
        assert db.execute(bling_old_orders.SIGNATURE_SQL).fetchone()[0] == before
        assert db.execute("SELECT rowid FROM bling_old_orders ORDER BY 1").fetchall() == rowids
    # A situation changed and an order left the 180 days.
    reply = read(erp, [raw("A1", "300001", situation="83957")], later + timedelta(hours=2))
    assert reply == {"orders": 1, "unreadable": 0, "changed": True}
    with erp.connection() as db:
        assert db.execute(bling_old_orders.SIGNATURE_SQL).fetchone()[0] != before
        assert bling_old_orders.link(db, "A1")["situation"] == "83957"
        assert bling_old_orders.one(db, "A2") is None


def test_source_down_keeps_what_was_read(erp):
    read(erp, [raw("A1", "300001")])

    def down(sql):
        raise ERPError("source_unavailable", "Não foi possível ler o espelho do Bling.", 502)

    later = NOW + timedelta(hours=2)
    assert bling_old_orders.run(erp, reader=down, now=later) == {"state": "source_unavailable"}
    assert bling_old_orders.run(erp, reader=lambda sql: {"x": 1}, now=later) == {
        "state": "source_unavailable"
    }
    with erp.connection() as db:
        assert bling_old_orders.link(db, "A1") == {"number": "300001", "situation": "83953"}
    # Not marked as read: the next round asks again.
    assert read(erp, [raw("A1", "300001")], later)["orders"] == 1


def test_before_the_first_reading_nothing_breaks(base):
    with base.connection() as db:
        assert bling_old_orders.all_orders(db) == {} and bling_old_orders.link(db, "x") == {}
    assert lista(base)["total"] == 4


# ---------------------------------------------------------------- the list


def test_a_sale_read_long_ago_gets_its_number_and_situation_back(base):
    """The live mirror only has 30 days: an older sale showed no number and no situation."""
    sale(
        base,
        "shopee",
        VORTAN,
        "2608VELHO",
        "COMPLETED",
        [("dg090.pi", 1)],
        created="2026-08-12T14:00:00+00:00",
    )
    old = by_number(lista(base))["2608VELHO"]
    assert (old["bling_number"], old["bling_situation"]) == ("", None)
    read(base, [raw("2608VELHO", "290111"), raw("261130KQCTTCRB", "999999", situation="12")])
    reply = by_number(lista(base))
    old = reply["2608VELHO"]
    assert (old["bling_number"], old["bling_situation"]) == ("290111", 83953)
    assert old["copia"] is False and old["store"] == "vortan", (
        "still the sale read from the account"
    )
    # The live mirror wins for a sale of the last 30 days.
    assert reply["261130KQCTTCRB"]["bling_number"] == "311299"
    assert reply["261130KQCTTCRB"]["bling_situation"] == 6
    assert lista(base)["total"] == 5, "what the ERP read is not shown twice"


def test_orders_the_erp_did_not_read_come_as_copies_in_their_account(base):
    stores(base)
    read(
        base,
        [
            raw("2608NAOLIDO", "290222", day="2026-08-12"),
            raw("2607KFA", "280333", situation="12", day="2026-07-03", store=LOJA_VELHA),
            raw("BAL-1", "280444", store=LOJA_BALANCO),  # not a marketplace: out
            raw("2606SEMLOJA", "270555", store="299999999"),  # a store Bling no longer lists: out
            raw("261130KQCTTCRB", "311299", situation="6"),  # read by the ERP: once
        ],
    )
    reply = lista(base, {"limit": 50})
    assert reply["total"] == 6
    rows = by_number(reply)
    old = rows["2608NAOLIDO"]
    # In vortan's own account (its Bling code is linked to it in DaVinci): its name and team.
    assert (old["channel"], old["store_id"], old["store"]) == ("shopee", VORTAN, "vortan")
    assert (old["plataforma"], old["equipe"]) == ("Shopee", "2")
    assert (old["bling_number"], old["bling_situation"], old["total"]) == (
        "290222",
        83953,
        "3095.00",
    )
    assert (
        old["copia"] is True and old["source"] == "bling_copy" and old["status"] == "Cópia do Bling"
    )
    assert old["blocked"] == [bling_old_orders.NOTE] and old["buyer"] == "" and old["cep"] == ""
    assert old["etiqueta"] is None or isinstance(old["etiqueta"], str)
    # Bling's day is the day shown (no day lost to the time zone); the items with the catalog.
    assert old["data"] == "12/08/2026"
    assert [(i["sku"], i["nome"], i["quantidade"], i["kit"]) for i in old["itens"]] == [
        ("dg090.pi+a001.pi", "Kit Celular Doogee 90 com fone", "1", True)
    ]
    assert [c["sku"] for c in old["itens"][0]["componentes"]] == ["dg090.pi", "a001.pi"]
    # A store the ERP never read: Bling's code and name, the channel by Bling's kind of store.
    velha = rows["2607KFA"]
    assert (velha["channel"], velha["store_id"], velha["store"]) == (
        "shopee",
        LOJA_VELHA,
        "Shopee KFA.",
    )
    assert (
        velha["bling_situation"] == 12 and velha["equipe"] is None and velha["data"] == "03/07/2026"
    )
    assert "BAL-1" not in rows and "2606SEMLOJA" not in rows
    # Newest first with the others; the menus know the old store.
    assert [s["number"] for s in reply["items"]][-2:] == ["2608NAOLIDO", "2607KFA"]
    assert {"channel": "shopee", "store_id": LOJA_VELHA} in [
        {"channel": c["channel"], "store_id": c["store_id"]} for c in reply["opcoes"]["contas"]
    ]
    assert {12, 83953} <= {s["id"] for s in reply["opcoes"]["situacoes"]}


def test_copies_of_old_orders_pass_the_filters_and_the_search(base):
    stores(base)
    read(
        base,
        [
            raw("2608NAOLIDO", "290222", day="2026-08-12"),
            raw("2607KFA", "280333", situation="12", day="2026-07-03", store=LOJA_VELHA),
        ],
    )

    def found(body):
        return sorted(s["number"] for s in lista(base, {"limit": 50, **body})["items"])

    assert found({"q": "290222"}) == ["2608NAOLIDO"], "by Bling's number"
    assert found({"q": "2607kfa"}) == ["2607KFA"], "by the number at the marketplace"
    assert found({"situacoes": [12]}) == ["2607KFA"]
    assert found({"data_de": "2026-07-01", "data_ate": "2026-08-31"}) == ["2607KFA", "2608NAOLIDO"]
    assert found({"contas": [{"channel": "shopee", "store_id": LOJA_VELHA}]}) == ["2607KFA"]
    assert "2608NAOLIDO" in found({"contas": [{"channel": "shopee", "store_id": VORTAN}]})


def test_a_whole_number_searched_shows_whatever_the_filters_say(base):
    """The list opens on "Em aberto": an old order, delivered long ago, was not found by its
    number. Only the whole number does it; a part of one still obeys the filters."""
    stores(base)
    read(
        base,
        [
            raw("2608NAOLIDO", "290222", day="2026-08-12"),
            raw("2607KFA", "280333", situation="12", day="2026-07-03", store=LOJA_VELHA),
        ],
    )

    def ask(q, **more):
        reply = lista(base, {"situacoes": [6], "limit": 50, "q": q, **more})
        found = [(s["number"], s.get("fora_do_filtro", False)) for s in reply["items"]]
        return found, reply["total"], reply["fora_do_filtro"]

    assert ask("2608NAOLIDO") == ([("2608NAOLIDO", True)], 1, 1), "the marketplace's number"
    assert ask(" 2608naolido ") == ([("2608NAOLIDO", True)], 1, 1), "as the search folds it"
    assert ask("290222") == ([("2608NAOLIDO", True)], 1, 1), "the system's number"
    assert ask("2608NAOLID") == ([], 0, 0) and ask("29022") == ([], 0, 0), "a part obeys"
    # A sale the filters already let through is not marked, and nothing comes twice.
    assert ask("261130KQCTTCRB") == ([("261130KQCTTCRB", False)], 1, 0)
    assert ask("311299") == ([("261130KQCTTCRB", False)], 1, 0)
    # Whatever the filters: another account, another date, a label state.
    other = {"contas": [{"channel": "shopee", "store_id": VORTAN}], "data_de": "2026-11-01"}
    assert ask("2607KFA", etiqueta=["disponivel"], **other) == ([("2607KFA", True)], 1, 1)
    # Without a search nothing is added; the Excel takes the same sales as the screen.
    reply = lista(base, {"situacoes": [6], "limit": 50})
    assert reply["fora_do_filtro"] == 0
    assert all("fora_do_filtro" not in s for s in reply["items"])
    with base.connection() as db:
        chosen = store_sales_filtros.filtered(db, {"situacoes": [6], "q": "290222"})
    assert [r["number"] for r in chosen] == ["2608NAOLIDO"]


def test_the_live_mirror_and_the_hourly_reading_keep_the_copy_current(base):
    stores(base)
    read(base, [raw("2611COPIA", "311000", situation="6", day="2026-11-10")])
    with base.connection() as db:
        first = store_sales_filtros.rows(db)
        row = next(r for r in first["rows"] if r["number"] == "2611COPIA")
        assert store_sales_filtros.rows(db) is first, "nothing changed: the same build"
    assert row["bling_situation"] == 6
    # The live mirror (every round) says more than the hourly reading.
    mirror(base, "2611COPIA", "311000", "15")
    assert by_number(lista(base, {"limit": 50}))["2611COPIA"]["bling_situation"] == 15
    # The next hourly reading changes one order: only that row is rebuilt.
    read(
        base,
        [
            raw("2611COPIA", "311000", situation="6", day="2026-11-10"),
            raw("2608NAOLIDO", "290222"),
        ],
        NOW + timedelta(hours=2),
    )
    with base.connection() as db:
        again = store_sales_filtros.rows(db)
    kept = next(r for r in again["rows"] if r["number"] == "2611COPIA")
    assert any(r["number"] == "2608NAOLIDO" for r in again["rows"])
    assert kept is next(r for r in store_sales_filtros._cache.values()).get("old_rows")["2611COPIA"]
    # The ERP reads that sale later: the copy leaves, the sale stays once.
    sale(base, "shopee", VORTAN, "2611COPIA", "SHIPPED", [("dg090.pi", 1)])
    reply = lista(base, {"limit": 50})
    assert [s["copia"] for s in reply["items"] if s["number"] == "2611COPIA"] == [False]


# ---------------------------------------------------------------- the summary


def test_a_fake_order_emptied_by_davinci_stays_empty_after_the_30_days(base):
    """17/12/2026, the fake order: DaVinci's bin took the sale's only product out. Past the live
    mirror's 30 days the sale lives in this copy: the hourly reading keeps the empty list
    (`sem_produto`), so the list, the resumo and the SKU filter do not bring the store's item
    back. Without the mark (an order with no item for another reason) the store's items stand."""
    sale(
        base,
        "shopee",
        VORTAN,
        "2608VELHO",
        "COMPLETED",
        [("dg090.pi", 1)],
        created="2026-08-12T14:00:00+00:00",
    )
    por_sku = {"listas_skus": {"produtos": ["dg090.pi"]}}
    vazio = {"items": [], "display_items": None}
    read(base, [raw("2608VELHO", "290111", **vazio, sem_produto=True)])
    with base.connection() as db:
        assert store_sales_resumo.resumo(db, "shopee", VORTAN, "2608VELHO")["produtos"] == []
    venda = by_number(lista(base))["2608VELHO"]
    assert (venda["itens"], venda["bling_number"]) == ([], "290111")
    assert "2608VELHO" not in by_number(lista(base, por_sku))

    read(
        base,
        [raw("2608VELHO", "290111", **vazio, sem_produto=False)],
        now=NOW + timedelta(hours=2),
    )
    with base.connection() as db:
        resumo = store_sales_resumo.resumo(db, "shopee", VORTAN, "2608VELHO")
    assert [p["sku"] for p in resumo["produtos"]] == ["dg090.pi"]
    assert [i["sku"] for i in by_number(lista(base))["2608VELHO"]["itens"]] == ["dg090.pi"]
    assert "2608VELHO" in by_number(lista(base, por_sku))


def test_resumo_of_an_old_order_and_of_a_sale_read_long_ago(base):
    stores(base)
    sale(
        base,
        "shopee",
        VORTAN,
        "2608VELHO",
        "COMPLETED",
        [("dg090.pi", 1)],
        created="2026-08-12T14:00:00+00:00",
    )
    read(
        base,
        [
            raw("2608VELHO", "290111"),
            raw(
                "2608NAOLIDO",
                "290222",
                total="6190.01",
                items=[
                    {"sku": "dg090.pi+a001.pi", "quantity": "2", "price": "3095.00"},
                    {"sku": "sem.cadastro", "quantity": "1", "price": "0.01"},
                ],
            ),
        ],
    )
    with base.connection() as db:
        read_long_ago = store_sales_resumo.resumo(db, "shopee", VORTAN, "2608VELHO")
        old = store_sales_resumo.resumo(db, "shopee", VORTAN, "2608NAOLIDO")
        for wrong in (("ml", VORTAN), ("shopee", MARQUEZINI), ("shopee", LOJA_VORTAN)):
            with pytest.raises(ERPError) as refused:
                store_sales_resumo.resumo(db, *wrong, "2608NAOLIDO")
            assert refused.value.status == 404
    assert read_long_ago["bling_number"] == "290111" and read_long_ago["source"] is None
    assert old["bling_number"] == "290222" and old["source"] == "bling_copy"
    assert (old["store"], old["plataforma"], old["store_id"]) == ("vortan", "Shopee", VORTAN)
    assert old["created_at"] == "2026-08-12T12:00:00-03:00"
    assert old["cliente"] == {"nome": "", "endereco": "", "cep": "", "cidade": ""}
    assert [
        (p["sku"], p["nome"], p["quantidade"], p["valor_total"], p["kit"]) for p in old["produtos"]
    ] == [
        ("dg090.pi+a001.pi", "Kit Celular Doogee 90 com fone", "2", "6190.00", True),
        ("sem.cadastro", "", "1", "0.01", False),
    ]
    assert [c["quantidade"] for c in old["produtos"][0]["componentes"]] == ["2", "2"]
    assert old["totais"] == {"produtos": "6190.01", "desconto": None, "total": "6190.01"}


def test_nothing_about_the_buyer_is_kept(erp):
    read(erp, [raw("A1", "300001", nome="Fulano de Tal", cep="01310100", documento="123")])
    with erp.connection() as db:
        columns = [c[1] for c in db.execute("PRAGMA table_info(bling_old_orders)")]
        kept = json.dumps([tuple(r) for r in db.execute("SELECT * FROM bling_old_orders")])
    assert columns == ["store_number", "number", "situation", "day", "store", "total", "items"]
    assert "Fulano" not in kept and "01310100" not in kept
    for word in ("nome", "cpf", "cnpj", "documento", "endereco", "cep", "telefone", "email"):
        assert word not in bling_old_orders.SQL.lower()


def test_copia_antiga_rele_descricao_por_linha_sem_reescrever_origem(base):
    stores(base)
    order = raw("ANTIGO", "700001", items=[{"sku": "b007.20", "quantity": "2", "price": "23.00"}])
    read(base, [order])
    with base.connection() as db:
        original = bling_old_orders.one(db, "ANTIGO")
        before = store_sales_resumo.resumo(db, "shopee", VORTAN, "ANTIGO")["totais"]
    old_item = by_number(lista(base))["ANTIGO"]["itens"][0]
    assert old_item["nome"] == "Mala Escudo tamanho 20 - Preta"
    order["display_items"] = [
        {"sku": "b007.20", "name": "Mala antiga", "quantity": "1", "price": "23.00"},
        {"sku": "b007.20", "name": "Mala personalizada", "quantity": "1", "price": "23.00"},
    ]
    assert read(base, [order], NOW + timedelta(hours=1))["changed"]
    with base.connection() as db:
        db.execute("UPDATE products SET name='Cadastro atual' WHERE sku='b007.20'")
        assert bling_old_orders.one(db, "ANTIGO")[:6] == original
        atual = store_sales_resumo.resumo(db, "shopee", VORTAN, "ANTIGO")
    assert atual["totais"] == before
    nomes = ["Mala antiga", "Mala personalizada"]
    assert [p["nome"] for p in atual["produtos"]] == nomes
    assert [i["nome"] for i in by_number(lista(base))["ANTIGO"]["itens"]] == nomes
