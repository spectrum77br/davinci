"""Estoque sem a ponte do Bling (03/12/2026): nothing about products or balances is read from Bling,
and the screen's launches, tag change and copy are written here only. Orders stay in parallel."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.erp_local import (
    bling_mirror,
    catalog_follow,
    compat_shadow,
    consulta,
    estoque_proprio,
    service_loop,
)
from app.erp_local.api import create_app
from app.erp_local.core import ERPError

LOCAL = {"X-ERP-Local": "1"}
TAGS = [".cd", ".sp", ".us", ".ra"]


@pytest.fixture
def cut(monkeypatch):
    monkeypatch.setenv(estoque_proprio.ENV, "0")


def product(erp, sku, name="Produto de teste", units=0):
    erp.command(
        "c-" + sku,
        "product.create",
        {"sku": sku, "name": name, "kind": "simple", "price": "10", "cost_price": "4"},
    )
    if units:
        erp.command(
            "e-" + sku,
            "stock.own.post",
            {"sku": sku, "type": "E", "quantity": units, "note": None},
        )


def balance(erp, sku):
    with erp.connection() as db:
        row = db.execute(
            "SELECT physical,reserved FROM balances WHERE sku=? AND depot='geral'", (sku,)
        ).fetchone()
    return (int(float(row[0])), int(float(row[1]))) if row else None


def links(erp, sku):
    with erp.connection() as db:
        return [
            dict(r)
            for r in db.execute(
                "SELECT o.number,o.quantity,o.source,o.note,o.who,m.physical_delta,m.reason "
                "FROM movement_orders o JOIN movements m ON m.id=o.movement_id WHERE m.sku=? "
                "ORDER BY o.rowid",
                (sku,),
            )
        ]


# ---- the mark


def test_the_bridge_is_on_unless_the_server_cuts_it(monkeypatch, erp):
    monkeypatch.delenv(estoque_proprio.ENV, raising=False)
    assert estoque_proprio.cut() is False
    with erp.connection() as db:
        assert bling_mirror.stock_stopped(db) is False
        assert consulta.state(db)["stock_bridge"] is True
    monkeypatch.setenv(estoque_proprio.ENV, "1")
    assert estoque_proprio.cut() is False
    monkeypatch.setenv(estoque_proprio.ENV, "0")
    assert estoque_proprio.cut() is True
    with erp.connection() as db:
        assert bling_mirror.stock_stopped(db) is True
        # No store was switched: the orders' side still follows Bling.
        assert bling_mirror.switched(db) is False
        state = consulta.state(db)
    assert state["stock_bridge"] is False
    assert set(estoque_proprio.ROUTES) <= set(state["writes"])
    assert {"product.rename", "stock.own.post"} <= set(state["commands"])
    # Regra sem tag (10/12/2026): os comandos desligados não são anunciados.
    assert not set(estoque_proprio.COMMANDS_OFF) & set(state["commands"])


# ---- the worker


def test_cut_the_mirror_reads_only_the_orders_situations(cut, erp):
    asked = []

    def reader(sql):
        asked.append(sql)
        return []

    report = bling_mirror.run(erp, reader)
    assert asked == [bling_mirror.ORDERS_SQL]
    assert report["estoque"] == {"state": "cut"}
    assert set(report) == {"estoque", "situacoes"}


def test_with_the_bridge_the_mirror_reads_the_balance_as_before(monkeypatch, erp):
    monkeypatch.delenv(estoque_proprio.ENV, raising=False)
    asked = []

    def reader(sql):
        asked.append(sql)
        return {"lido_em": None, "linhas": []} if sql == bling_mirror.STOCK_SQL else []

    bling_mirror.run(erp, reader)
    assert bling_mirror.STOCK_SQL in asked and len(asked) > 2


def test_cut_no_balance_and_no_register_is_copied(cut, erp):
    before = balance(erp, "demo.aparelho")
    assert (
        bling_mirror.apply_stock(erp, [{"id": "1", "available": "3", "reserved": "0"}])["state"]
        == "stopped"
    )

    def no_read(_sql):
        raise AssertionError("o saldo do Bling não é mais lido")

    assert bling_mirror.stock_round(erp, no_read, {}) == {"state": "stopped"}
    with pytest.raises(ERPError) as refused:
        erp.command(
            "m1", "stock.mirror", {"sku": "demo.aparelho", "physical": "3", "reserved": "0"}
        )
    assert refused.value.code == "mirror_stopped"
    assert balance(erp, "demo.aparelho") == before
    rows = [{"id": 9, "sku": "novo.do.bling", "name": "Novo", "active": True, "format": "S"}]
    for follow in (
        lambda: catalog_follow.follow_renames(erp, rows),
        lambda: catalog_follow.follow(erp, rows, []),
        lambda: catalog_follow.follow_status(erp, rows),
        lambda: catalog_follow.follow_names(erp, rows),
        lambda: catalog_follow.follow_structures(erp, rows, []),
    ):
        assert follow().get("state") == "stopped"
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM products WHERE sku='novo.do.bling'").fetchone()

    def no_copies():
        raise AssertionError("as cópias feitas no Bling não são mais lidas")

    assert service_loop.copy_follow(erp, {}, reader=no_copies) == {"state": "stopped"}
    assert service_loop.estoque_bridge() is False


def test_cut_the_shadow_asks_bling_nothing_about_products(cut, erp, monkeypatch):
    asked = []

    def reader(request):
        asked.extend(call["path"] for call in request["calls"])
        return {"state": "unavailable", "results": []}

    monkeypatch.setattr(compat_shadow, "_valid", lambda read, count: True)
    compat_shadow.run(erp, reader)
    assert asked and all(
        not path.startswith(("/produtos", "/estoques", "/categorias")) for path in asked
    )
    assert "/depositos" in asked


# ---- Entrada and Saída, here only


def test_entry_and_exit_move_only_the_erp_balance_with_who_and_number(cut, erp):
    entry = erp.command(
        "k1",
        "stock.own.post",
        {"sku": "demo.aparelho", "type": "E", "quantity": 4, "note": "chegou"},
        actor="harry potter",
    )
    assert (entry["estado"], entry["numero"], entry["external_writes"]) == ("ok", "E1", False)
    assert balance(erp, "demo.aparelho") == (12, 0)
    out = erp.command(
        "k2",
        "stock.own.post",
        {"sku": "DEMO.APARELHO", "type": "S", "quantity": 5, "note": None},
        actor="harry potter",
    )
    assert (out["numero"], out["sku"]) == ("S1", "demo.aparelho")
    assert balance(erp, "demo.aparelho") == (7, 0)
    made = links(erp, "demo.aparelho")
    assert [(m["number"], m["source"], m["quantity"], m["who"], m["note"]) for m in made] == [
        ("E1", "entrada", "4", "harry potter", "chegou"),
        ("S1", "saida", "5", "harry potter", ""),
    ]
    assert [m["reason"] for m in made] == ["Entrada manual", "Saída manual"]
    # The same send again (the window's key) is the first answer, nothing twice.
    again = erp.command(
        "k2",
        "stock.own.post",
        {"sku": "DEMO.APARELHO", "type": "S", "quantity": 5, "note": None},
        actor="harry potter",
    )
    assert again["replayed"] is True and balance(erp, "demo.aparelho") == (7, 0)


def test_the_number_goes_on_from_the_ones_copied_before(cut, erp):
    with erp.connection() as db:
        db.execute(estoque_proprio.LINKS)
        db.execute(
            "INSERT INTO movement_orders(movement_id,number,quantity,source) "
            "VALUES (1,'S3','5','saida')"
        )
    out = erp.command(
        "k1", "stock.own.post", {"sku": "demo.fone", "type": "S", "quantity": 1, "note": None}
    )
    assert out["numero"] == "S4"


def test_an_exit_never_passes_what_is_free_and_a_kit_has_no_stock(cut, erp):
    for quantity, code in (
        (9, "saldo"),
        (0, "quantidade"),
        (1.5, "quantidade"),
        (True, "quantidade"),
    ):
        with pytest.raises(ERPError) as refused:
            erp.command(
                str(uuid4()),
                "stock.own.post",
                {"sku": "demo.aparelho", "type": "S", "quantity": quantity, "note": None},
            )
        assert refused.value.code == code
    with pytest.raises(ERPError) as refused:
        erp.command(
            "k9",
            "stock.own.post",
            {"sku": "demo.aparelho", "type": "S", "quantity": 9, "note": None},
        )
    assert refused.value.message == "Só há 8 disponíveis."
    with pytest.raises(ERPError) as refused:
        erp.command(
            "k10", "stock.own.post", {"sku": "demo.kit", "type": "E", "quantity": 1, "note": None}
        )
    assert refused.value.code == "kit"
    with pytest.raises(ERPError) as refused:
        erp.command(
            "k11", "stock.own.post", {"sku": "nao.existe", "type": "E", "quantity": 1, "note": None}
        )
    assert refused.value.status == 404
    assert balance(erp, "demo.aparelho") == (8, 0)
    assert estoque_proprio.available(erp, "demo.aparelho") | {"lido_em": ""} == {
        "sku": "demo.aparelho",
        "fisico": 8,
        "reservado": 0,
        "disponivel": 8,
        "lido_em": "",
    }


# ---- Transferir between lots


def test_a_transfer_between_lots_takes_from_one_and_gives_the_other(cut, erp):
    product(erp, "a001.cd", units=10)
    product(erp, "a001.sp")
    product(erp, "b002.sp")
    body = {
        "linhas": [{"origem": "a001.cd", "quantidade": 3, "tag_destino": "sp"}],
        "tags": TAGS,
    }
    assert estoque_proprio.transfer_check(erp, body) == {
        "linhas": [{"origem": "a001.cd", "destino": "a001.sp", "quantidade": 3, "erros": []}]
    }
    done = erp.command(
        "t1",
        "stock.own.transfer",
        {"linhas": body["linhas"], "observacao": "ajuste", "tags": TAGS},
        actor="joana dark",
    )
    assert (done["estado"], done["numero"], done["observacao"]) == ("ok", 1, "cd --> sp · ajuste")
    assert done["linhas"][0] | {"quantidade": 3} == {
        "origem": "a001.cd",
        "destino": "a001.sp",
        "quantidade": 3,
        "estado": "ok",
        "texto": "",
        "saida_status": "ok",
        "entrada_status": "ok",
    }
    assert balance(erp, "a001.cd") == (7, 0) and balance(erp, "a001.sp") == (3, 0)
    for sku in ("a001.cd", "a001.sp"):
        last = links(erp, sku)[-1]
        assert (last["number"], last["source"], last["note"], last["who"]) == (
            "T1",
            "transferencia",
            "cd --> sp · ajuste",
            "joana dark",
        )


def test_a_transfer_is_refused_with_the_reason_of_each_line(cut, erp):
    product(erp, "a001.cd", units=2)
    product(erp, "a001.sp")
    product(erp, "b002.sp")

    def errors(line):
        return estoque_proprio.transfer_check(erp, {"linhas": [line], "tags": TAGS})["linhas"][0][
            "erros"
        ]

    assert errors({"origem": "a001.cd", "quantidade": 3, "tag_destino": ".sp"}) == [
        "Só há 2 disponíveis em a001.cd."
    ]
    assert errors({"origem": "a001.cd", "quantidade": 1, "tag_destino": ".us"}) == [
        "a001.us não existe."
    ]
    assert errors({"origem": "a001.cd", "destino": "b002.sp", "quantidade": 1}) == [
        "Só dá para transferir entre lotes do mesmo produto."
    ]
    assert errors({"origem": "a001.cd", "destino": "a001.cd", "quantidade": 1}) == [
        "Origem e destino são o mesmo produto."
    ]
    with pytest.raises(ERPError) as refused:
        erp.command(
            "t2",
            "stock.own.transfer",
            {
                "linhas": [{"origem": "a001.cd", "quantidade": 3, "tag_destino": ".sp"}],
                "observacao": None,
                "tags": TAGS,
            },
        )
    assert refused.value.status == 409 and balance(erp, "a001.cd") == (2, 0)


def test_a_code_without_tag_is_a_lot_and_its_sale_takes_its_own_balance(cut, erp):
    # M-463: z0218 (Tag de envio .dv no cadastro) é o mesmo número de z0218.sp. A tela manda o
    # destino sem a tag e a observação pronta: aqui só se lê a tag do fim do código.
    product(erp, "z0218", units=5)
    product(erp, "z0218.sp")
    for key, origin, target, extra, note in (
        ("t1", "z0218", "z0218.sp", {"tag_destino": ".sp"}, "dv --> sp"),
        ("t2", "z0218.sp", "z0218", {}, "sp --> dv · volta"),
    ):
        line = {"origem": origin, "destino": target, "quantidade": 2, **extra}
        done = erp.command(
            key,
            "stock.own.transfer",
            {"linhas": [line], "observacao": note, "tags": [*TAGS, ".dv"]},
        )
        assert (done["estado"], done["observacao"]) == ("ok", note)
    assert balance(erp, "z0218") == (5, 0) and balance(erp, "z0218.sp") == (0, 0)
    order = erp.command(
        "v1",
        "order.import",
        {
            "channel": "local",
            "store": "demo",
            "external_id": "1",
            "depot": "geral",
            "items": [{"sku": "z0218", "quantity": "1", "unit_price": "10.00"}],
        },
    )
    assert balance(erp, "z0218") == (5, 1)
    erp.command("v2", "order.ship", {"id": order["id"]})
    assert balance(erp, "z0218") == (4, 0) and balance(erp, "z0218.sp") == (0, 0)


# ---- Trocar a tag


def test_the_tag_changes_the_code_here_and_tells_nobody(cut, erp):
    product(erp, "b2827", units=1)
    product(erp, "b9.us")
    product(erp, "b9")
    product(erp, "z0218", units=5)
    body = {
        "skus": ["b2827", "demo.fone", "demo.kit", "nada", "b2827", "b9", "z0218"],
        "tag": "us",
        "tags": TAGS,
    }
    preview = estoque_proprio.retag_preview(erp, body)
    assert (preview["alterar"], preview["pular"]) == (1, 6)
    assert [(i["sku"], i["novo"], i["acao"]) for i in preview["itens"]][0] == (
        "b2827",
        "b2827.us",
        "alterar",
    )
    reasons = {i["sku"]: i["motivo"] for i in preview["itens"][1:]}
    assert reasons["demo.fone"] == "peça do kit demo.kit: o código do kit não muda junto"
    assert reasons["demo.kit"].startswith("kit")
    assert reasons["nada"] == "não encontrado"
    assert reasons["b2827"] == "repetido na lista"
    assert reasons["b9"] == "já existe: use Transferir no estoque"
    assert reasons["z0218"] == "sem tag no código: mude a Tag de envio no cadastro"
    with erp.connection() as db:
        assert db.execute("SELECT 1 FROM products WHERE sku='b2827'").fetchone()
    done = erp.command("g1", "product.retag", body)
    assert (done["ok"], done["pulado"], done["falhou"]) == (1, 6, 0)
    assert done["itens"][0] | {"motivo": None} == {
        "sku": "b2827",
        "novo": "b2827.us",
        "motivo": None,
        "estado": "ok",
        "situacao": "ok",
    }
    assert balance(erp, "b2827.us") == (1, 0) and balance(erp, "b2827") is None
    assert balance(erp, "z0218") == (5, 0)
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM products WHERE sku='b2827'").fetchone()
        # DaVinci is not told (it would rename its own row while Bling keeps the old code).
        assert (
            db.execute(
                "SELECT count(*) FROM compat_outbox WHERE event='produto.alteracao'"
            ).fetchone()[0]
            == 0
        )
    again = estoque_proprio.retag_preview(erp, {"skus": ["b2827.us"], "tag": ".us", "tags": TAGS})
    assert again["itens"][0]["motivo"] == "já tem a tag"
    back = estoque_proprio.retag_preview(erp, {"skus": ["b2827.us"], "tag": ".cd", "tags": TAGS})
    assert back["itens"][0]["novo"] == "b2827.cd"


def test_the_tag_list_comes_from_the_screen_and_is_required(cut, erp):
    for tags in (None, [], ["  "]):
        with pytest.raises(ERPError) as refused:
            estoque_proprio.retag_preview(erp, {"skus": ["demo.fone"], "tag": ".us", "tags": tags})
        assert refused.value.code == "tags"
    with pytest.raises(ERPError) as refused:
        estoque_proprio.retag_preview(erp, {"skus": ["demo.fone"], "tag": ".xx", "tags": TAGS})
    assert refused.value.code == "tag"
    assert estoque_proprio.with_tag("dg050.ra", ".sp", TAGS) == "dg050.sp"
    assert estoque_proprio.with_tag("Z2819", ".us", TAGS) == "Z2819.us"
    assert estoque_proprio.with_tag("dg019.ra+a001.ra", ".sp", TAGS) == "dg019.sp+a001.sp"
    assert estoque_proprio.tag_of(".sp", TAGS) == ""


def test_the_code_itself_can_be_changed_here_once_the_bridge_is_cut(monkeypatch, erp):
    monkeypatch.delenv(estoque_proprio.ENV, raising=False)
    with pytest.raises(ERPError) as refused:
        erp.command("r1", "product.rename", {"from": "demo.fone", "to": "demo.fone2"})
    assert refused.value.code == "product_rename_bling"
    monkeypatch.setenv(estoque_proprio.ENV, "0")
    erp.command("r2", "product.rename", {"from": "demo.fone", "to": "demo.fone2"})
    assert balance(erp, "demo.fone2") == (5, 0)


# ---- Copiar produto


def test_copiar_produto_saiu_e_so_responde_o_410(cut, erp):
    """M-741 (10/12/2026): o produto nasce pelo Incluir › Novo produto e o armazém abre na Entrada
    ou no Transferir; a prévia e o comando do Copiar só respondem a frase."""
    product(erp, "a001.cd", name="Aparelho A", units=6)
    for run in (
        lambda: estoque_proprio.copy_gone(),
        lambda: erp.command(
            "p1", "product.tag_copy", {"sku": "a001.cd", "tag": ".sp", "tags": TAGS}
        ),
    ):
        with pytest.raises(ERPError) as refused:
            run()
        assert (refused.value.status, refused.value.message) == (410, estoque_proprio.COPIAR_SAIU)
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM products WHERE sku='a001.sp'").fetchone()


# ---- the routes the screen calls


def client(tmp_path):
    return TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765")


def seed(c):
    reply = c.post(
        "/api/erp-local/commands",
        json={"operation_key": str(uuid4()), "kind": "demo.seed", "payload": {}},
        headers=LOCAL,
    )
    assert reply.status_code == 200


def test_with_the_bridge_on_consulta_refuses_the_own_routes(tmp_path, monkeypatch):
    monkeypatch.delenv(estoque_proprio.ENV, raising=False)
    monkeypatch.delenv(consulta.ENV, raising=False)
    with client(tmp_path) as c:
        seed(c)
        monkeypatch.setenv(consulta.ENV, "1")
        for route in estoque_proprio.ROUTES:
            reply = c.post(route, json={"sku": "demo.aparelho", "quantidade": 1}, headers=LOCAL)
            assert (reply.status_code, reply.json()["code"]) == (409, "consulta"), route
        state = c.get("/api/erp-local/state").json()["consulta"]
        assert state["stock_bridge"] is True
        assert not set(estoque_proprio.ROUTES) & set(state["writes"])
        assert c.app.state.erp.balance
        with c.app.state.erp.connection() as db:
            assert tuple(
                db.execute("SELECT physical FROM balances WHERE sku='demo.aparelho'").fetchone()
            ) == ("8",)


def test_cut_the_routes_answer_as_davinci_did_and_write_here(tmp_path, monkeypatch):
    monkeypatch.delenv(consulta.ENV, raising=False)
    monkeypatch.setenv(estoque_proprio.ENV, "0")
    with client(tmp_path) as c:
        seed(c)
        monkeypatch.setenv(consulta.ENV, "1")  # as on the server: Bling still owns the orders
        erp = c.app.state.erp
        key = {**LOCAL, "Idempotency-Key": "janela-1"}
        body = {"sku": "demo.aparelho", "quantidade": 3, "observacao": "avaria", "tags": TAGS}
        reply = c.post("/api/erp-local/estoque/saidas", json=body, headers=key)
        assert reply.status_code == 200, reply.text
        out = reply.json()
        assert (out["estado"], out["numero"], out["quantidade"], out["replayed"]) == (
            "ok",
            "S1",
            3,
            False,
        )
        assert out["lancada_em"]
        assert balance(erp, "demo.aparelho") == (5, 0)
        # The same window sending the same thing again: the first answer, nothing twice.
        again = c.post("/api/erp-local/estoque/saidas", json=body, headers=key).json()
        assert (again["numero"], again["replayed"]) == ("S1", True)
        assert balance(erp, "demo.aparelho") == (5, 0)
        refused = c.post(
            "/api/erp-local/estoque/saidas",
            json={"sku": "demo.aparelho", "quantidade": 99, "observacao": None},
            headers={**LOCAL, "Idempotency-Key": "janela-2"},
        )
        assert (refused.status_code, refused.json()["message"]) == (409, "Só há 5 disponíveis.")
        entry = c.post(
            "/api/erp-local/estoque/entradas",
            json={"sku": "demo.fone", "quantidade": 2, "observacao": None},
            headers=LOCAL,
        ).json()
        assert (entry["numero"], entry["texto"]) == ("E1", "Entrada lançada.")
        live = c.get("/api/erp-local/estoque/disponivel", params={"sku": "demo.fone"}).json()
        assert (live["fisico"], live["disponivel"]) == (7, 7)
        preview = c.post(
            "/api/erp-local/estoque/trocar-tag/previa",
            json={"skus": ["demo.aparelho"], "tag": ".us", "tags": TAGS},
            headers=LOCAL,
        )
        # Regra sem tag de armazém (10/12/2026): a Troca de tag em massa responde 410 e não grava.
        assert preview.status_code == 410
        # M-741: o Copiar produto saiu (410 nas duas rotas, com a frase da tela).
        for path in ("/api/erp-local/estoque/copiar/previa", "/api/erp-local/estoque/copiar"):
            gone = c.post(
                path, json={"sku": "demo.fone", "tag": ".sp", "tags": TAGS}, headers=LOCAL
            )
            assert (gone.status_code, gone.json()["message"]) == (
                410,
                estoque_proprio.COPIAR_SAIU,
            )
        made = c.post(
            "/api/erp-local/commands",
            json={
                "operation_key": str(uuid4()),
                "kind": "product.create",
                "payload": {"sku": "demo.fone.sp", "name": "Fone no .sp"},
            },
            headers=LOCAL,
        )
        assert made.status_code == 200
        check = c.post(
            "/api/erp-local/estoque/transferencias/conferir",
            json={
                "linhas": [
                    {
                        "origem": "demo.fone.sp",
                        "destino": "demo.fone",
                        "quantidade": 1,
                        "tag_destino": None,
                    }
                ],
                "mesma_numeracao": True,
                "tags": TAGS,
            },
            headers=LOCAL,
        ).json()
        assert check["linhas"][0]["erros"] == ["Só há 0 disponíveis em demo.fone.sp."]
        moved = c.post(
            "/api/erp-local/estoque/transferencias",
            json={
                "linhas": [
                    {
                        "origem": "demo.fone",
                        "destino": "demo.fone.sp",
                        "quantidade": 4,
                        "tag_destino": ".sp",
                    }
                ],
                "observacao": None,
                "mesma_numeracao": True,
                "tags": TAGS,
            },
            headers=LOCAL,
        )
        assert moved.status_code == 200, moved.text
        assert (moved.json()["numero"], moved.json()["linhas"][0]["entrada_status"]) == (1, "ok")
        assert balance(erp, "demo.fone") == (3, 0) and balance(erp, "demo.fone.sp") == (4, 0)
        # The panel shows the ERP's numbers: the balance copied from Bling is not the product's.
        with erp.connection() as db:
            db.executescript(bling_mirror.SCHEMA)
            db.execute("INSERT INTO bling_mirror_stock VALUES ('demo.fone','5','0','2026-12-02')")
        history = c.get("/api/erp-local/stock-movements", params={"sku": "demo.fone"}).json()
        assert history["bling"] is None and history["reserving"] == []
        by_hand = [m for item in history["items"] for m in item["manuais"]]
        assert [(m["tipo"], m["numero"]) for m in by_hand] == [("entrada", "E1")]
        assert [t["numero"] for item in history["items"] for t in item["transferencias"]] == ["T1"]
        # Orders, depots and the rest of the base stay refused: only the Estoque was released.
        blocked = c.post(
            "/api/erp-local/commands",
            json={
                "operation_key": str(uuid4()),
                "kind": "depot.create",
                "payload": {"id": "d1", "name": "Depósito"},
            },
            headers=LOCAL,
        )
        assert (blocked.status_code, blocked.json()["code"]) == (409, "consulta")
        direct = c.post(
            "/api/erp-local/commands",
            json={
                "operation_key": str(uuid4()),
                "kind": "stock.post",
                "payload": {
                    "sku": "demo.fone",
                    "depot": "geral",
                    "type": "E",
                    "quantity": "1",
                    "reason": "x",
                },
            },
            headers=LOCAL,
        )
        assert direct.status_code == 409


# ---- Regra sem tag de armazém (10/12/2026): Copiar produto e Trocar a tag desligados

# M-741 (main 71093123): o Copiar saiu. As rotas e a porta geral (/commands, também o Clonar)
# respondem o 410 do main ({"code","message"}).
OFF_COPY = estoque_proprio.COPIAR_SAIU
COPY_GONE = {"code": "copiar_saiu", "message": OFF_COPY}
OFF_RETAG = "Troca de tag em massa foi desligada pela regra sem tag de armazém (10/12/2026)."


def _products(erp):
    with erp.connection() as db:
        return [tuple(r) for r in db.execute("SELECT sku,kind FROM products ORDER BY sku")]


def _balances(erp):
    with erp.connection() as db:
        return [
            tuple(r)
            for r in db.execute("SELECT sku,depot,physical,reserved FROM balances ORDER BY sku")
        ]


@pytest.mark.parametrize(
    ("bridge", "reading_only"),
    [("0", "1"), ("0", "0"), (None, "0")],
    ids=["as-on-the-server", "cut-without-consulta", "bridge-on-without-consulta"],
)
def test_cut_copy_and_retag_answer_410_and_write_nothing(
    tmp_path, monkeypatch, bridge, reading_only
):
    monkeypatch.delenv(consulta.ENV, raising=False)
    if bridge is None:
        monkeypatch.delenv(estoque_proprio.ENV, raising=False)
    else:
        monkeypatch.setenv(estoque_proprio.ENV, bridge)
    with client(tmp_path) as c:
        seed(c)
        monkeypatch.setenv(consulta.ENV, reading_only)
        erp = c.app.state.erp
        product(erp, "a001.cd", units=4)
        product(erp, "p1.cd")
        erp.command(
            "kit-off",
            "product.create",
            {
                "sku": "p1.cd+a001.cd",
                "name": "Kit de teste",
                "kind": "kit",
                "components": [
                    {"sku": "p1.cd", "quantity": "1"},
                    {"sku": "a001.cd", "quantity": "1"},
                ],
                "price": "30",
                "cost_price": "0",
            },
        )
        products, balances = _products(erp), _balances(erp)
        sent = (
            ("/copiar/previa", {"sku": "a001.cd", "tags": TAGS}, COPY_GONE),
            ("/copiar/previa", {"sku": "a001.cd", "tag": ".sp", "tags": TAGS}, COPY_GONE),
            ("/copiar", {"sku": "a001.cd", "tag": ".sp", "tags": TAGS}, COPY_GONE),
            ("/copiar", {"sku": "p1.cd+a001.cd", "tag": ".sp", "tags": TAGS}, COPY_GONE),
            ("/copiar", {}, COPY_GONE),
            (
                "/trocar-tag/previa",
                {"skus": ["a001.cd"], "tag": ".us", "tags": TAGS},
                {"detail": OFF_RETAG},
            ),
            (
                "/trocar-tag",
                {"skus": ["a001.cd", "demo.fone"], "tag": ".us"},
                {"detail": OFF_RETAG},
            ),
            ("/trocar-tag", {}, {"detail": OFF_RETAG}),
        )
        for route, body, answer in sent:
            reply = c.post(
                estoque_proprio.PREFIX + route,
                json=body,
                headers={**LOCAL, "Idempotency-Key": str(uuid4())},
            )
            assert (reply.status_code, reply.json()) == (410, answer), route
        # Nor through the general door, whatever the profile.
        for kind, payload, answer in (
            ("product.tag_copy", {"sku": "a001.cd", "tag": ".sp", "tags": TAGS}, COPY_GONE),
            (
                "product.retag",
                {"skus": ["a001.cd"], "tag": ".us", "tags": TAGS},
                {"detail": OFF_RETAG},
            ),
            # O Clonar é o motor do Copiar: pela API criava qualquer código com tag.
            ("product.clone", {"sku": "a001.cd", "new_sku": "a001.us", "name": "Fone"}, COPY_GONE),
            (
                "product.clone",
                {"sku": "p1.cd+a001.cd", "new_sku": "p1.sp+a001.sp", "name": "Kit"},
                COPY_GONE,
            ),
        ):
            reply = c.post(
                "/api/erp-local/commands",
                json={"operation_key": str(uuid4()), "kind": kind, "payload": payload},
                headers=LOCAL,
            )
            assert (reply.status_code, reply.json()) == (410, answer), kind
        after = _products(erp)
        assert after == products and _balances(erp) == balances
        made = {"a001.sp", "p1.sp", "p1.sp+a001.sp", "a001.us", "demo.fone.us"}
        assert not made & {sku for sku, _kind in after}


def test_cut_the_refusal_says_only_the_orders_are_still_blings(tmp_path, monkeypatch):
    monkeypatch.delenv(consulta.ENV, raising=False)
    monkeypatch.setenv(estoque_proprio.ENV, "0")
    with client(tmp_path) as c:
        seed(c)
        monkeypatch.setenv(consulta.ENV, "1")
        reply = c.post(
            "/api/erp-local/commands",
            json={
                "operation_key": str(uuid4()),
                "kind": "depot.create",
                "payload": {"id": "d1", "name": "Depósito"},
            },
            headers=LOCAL,
        ).json()
        assert reply["message"] == consulta.MESSAGE_ORDERS
        assert "estoque" not in reply["message"]
        assert (
            c.get("/api/erp-local/state").json()["consulta"]["message"] == consulta.MESSAGE_ORDERS
        )
        monkeypatch.delenv(estoque_proprio.ENV)
        assert c.get("/api/erp-local/state").json()["consulta"]["message"] == consulta.MESSAGE
