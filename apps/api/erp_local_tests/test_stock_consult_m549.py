"""M-549 (06/12/2026): GET /api/erp-local/estoque-consulta?situacao=todas, the bulk read of
DaVinci's stock clearance rule. The inactive products come too (with their situacao), never the
deleted nor the services; the available is the one of the Produtos list (unknown = null, no
balance row = 0, a reservation above the physical goes below zero). Without the parameter, the
answer is the one of before (the actives, no situacao): the Consulta tab does not change."""

import json

import pytest
from fastapi.testclient import TestClient
from test_core import run

from app.erp_local import estoque_proprio, stock_consult
from app.erp_local.api import create_app


def _product(erp, sku, kind="simple", components=None):
    payload = {"sku": sku, "name": f"Produto {sku}", "kind": kind}
    if components is not None:
        payload["components"] = components
    run(erp, "product.create", payload)


def _status(erp, sku, status):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO product_details VALUES (?,1,?,'x')",
            (sku, json.dumps({"status": status})),
        )
        db.commit()


def _balance(erp, sku, physical, reserved=0):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO balances(sku,depot,physical,reserved) VALUES (?,?,?,?)",
            (sku, "geral", str(physical), str(reserved)),
        )
        db.commit()


def _read(erp, todas):
    with erp.connection() as db:
        db.execute("BEGIN")
        return stock_consult.products(erp, db, todas=todas)


def test_todas_brings_the_inactive_with_the_situacao_and_never_the_deleted(erp):
    for sku in ("z9001", "z9002", "z9003", "z9004", "z9005.mala"):
        _product(erp, sku)
    run(erp, "product.create", {"sku": "frete.ci", "name": "Frete", "kind": "service"})
    _balance(erp, "z9001", 2)
    _balance(erp, "z9002", 1)
    _status(erp, "z9002", "inactive")
    _balance(erp, "z9003", 5)
    _status(erp, "z9003", "deleted")
    # M-540: the reservation above the physical goes below zero, as it is.
    _balance(erp, "z9004", 1, 2)
    # z9005.mala: no balance row at all = 0 (known), as the panel shows.
    todas = {p["sku"]: p for p in _read(erp, True)["produtos"]}
    assert {s: (p["situacao"], p["disponivel"]) for s, p in todas.items() if "z9" in s} == {
        "z9001": ("active", "2"),
        "z9002": ("inactive", "1"),
        "z9004": ("active", "-1"),
        "z9005.mala": ("active", "0"),
    }
    assert "frete.ci" not in todas
    assert _read(erp, True)["situacoes"] == stock_consult.TODAS
    # The seeded kit: the available of the kit (the part with the least), no situacao of its own.
    assert todas["demo.kit"]["kit"] is True and todas["demo.kit"]["situacao"] == "active"


def test_without_the_parameter_the_answer_is_the_one_of_before(erp):
    _product(erp, "z9002")
    _status(erp, "z9002", "inactive")
    out = _read(erp, False)
    assert set(out) == {"produtos"}
    assert "z9002" not in {p["sku"] for p in out["produtos"]}
    assert all(set(p) == {"sku", "nome", "kit", "categoria", "disponivel"} for p in out["produtos"])


def test_an_unknown_stock_is_null(erp):
    _product(erp, "z9006")
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
            ("z9006", json.dumps({"stock_state": "unknown", "sellable": True})),
        )
        db.commit()
    [p] = [p for p in _read(erp, True)["produtos"] if p["sku"] == "z9006"]
    assert p["disponivel"] is None


def test_saldos_excluem_deposito_fora_do_total_e_outro_lote(erp):
    for sku in ("P1.SP", "P1.CI"):
        _product(erp, sku)
    _balance(erp, "P1.SP", 6, 2)
    _balance(erp, "P1.CI", 800)
    with erp.connection() as db:
        db.execute("INSERT INTO own_depot_settings VALUES ('retornos',1,'active',1,'stock',0,'x')")
        db.execute("INSERT INTO balances VALUES ('P1.SP','retornos','999','50')")
        codigos = [" p1.sp ", "P1", "inexistente"]
        produtos = stock_consult.products(erp, db, skus=codigos, saldos=True)["produtos"]
        itens = stock_consult.por_codigo(produtos, codigos)
    assert set(itens) == {" p1.sp "}
    assert [(p["sku"], p["fisico"], p["reserva"], p["disponivel"]) for p in produtos] == [
        ("P1.SP", "6", "2", "4")
    ]
    # Em dados antigos ambíguos vale somente o código exato.
    assert stock_consult.por_codigo([{"sku": "A"}, {"sku": "a"}], ["a", " a "]) == {
        "a": {"sku": "a"}
    }


def test_the_route_takes_situacao_todas(tmp_path):
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        reply = c.post(
            "/api/erp-local/commands",
            json={"operation_key": "s1", "kind": "demo.seed", "payload": {}},
            headers={"X-ERP-Local": "1"},
        )
        assert reply.status_code == 200
        todas = c.get("/api/erp-local/estoque-consulta", params={"situacao": "todas"}).json()
        ativos = c.get("/api/erp-local/estoque-consulta").json()
        filtrado = c.get(
            "/api/erp-local/estoque-consulta",
            params={"saldos": "1", "sku": ["DEMO.KIT", "demo.aparelho", "inexistente"]},
        ).json()["produtos"]
        assert [(p["sku"], p["fisico"], p["reserva"], p["disponivel"]) for p in filtrado] == [
            ("demo.aparelho", "8", "0", "8"),
            ("demo.kit", "5", None, "5"),
        ]
    assert todas["situacoes"] == "todas" and "situacoes" not in ativos
    assert [p["sku"] for p in todas["produtos"]] == [p["sku"] for p in ativos["produtos"]]
    assert all(p["situacao"] == "active" for p in todas["produtos"])


# ---- Item 4 of M-549: a tag change (Transferir between lots) is one ERP transaction.


def _sum_of_the_number(erp, prefix):
    return sum(
        int(p["disponivel"]) for p in _read(erp, True)["produtos"] if p["sku"].startswith(prefix)
    )


def test_a_transfer_between_tags_of_a_number_keeps_its_sum(monkeypatch, erp):
    monkeypatch.setenv(estoque_proprio.ENV, "0")
    _product(erp, "z9101.cd")
    _product(erp, "z9101.sp")
    erp.command(
        "e1", "stock.own.post", {"sku": "z9101.cd", "type": "E", "quantity": 4, "note": None}
    )
    assert _sum_of_the_number(erp, "z9101") == 4
    erp.command(
        "t1",
        "stock.own.transfer",
        {
            "linhas": [{"origem": "z9101.cd", "quantidade": 3, "tag_destino": "sp"}],
            "observacao": None,
            "tags": [".cd", ".sp"],
        },
    )
    todas = {p["sku"]: p["disponivel"] for p in _read(erp, True)["produtos"]}
    assert (todas["z9101.cd"], todas["z9101.sp"]) == ("1", "3")
    assert _sum_of_the_number(erp, "z9101") == 4


def test_a_transfer_that_breaks_in_the_middle_changes_nothing(monkeypatch, erp):
    """The exit and the entry are in the same SQLite transaction: no reader ever sees the exit
    without the entry (the number at 0 for a moment)."""
    monkeypatch.setenv(estoque_proprio.ENV, "0")
    _product(erp, "z9102.cd")
    _product(erp, "z9102.sp")
    erp.command(
        "e1", "stock.own.post", {"sku": "z9102.cd", "type": "E", "quantity": 2, "note": None}
    )
    original, calls = erp.move, []

    def _breaks_at_the_entry(db, key, sku, *args, **kwargs):
        calls.append(sku)
        if len(calls) == 2:
            raise RuntimeError("the entry broke")
        return original(db, key, sku, *args, **kwargs)

    monkeypatch.setattr(erp, "move", _breaks_at_the_entry)
    with pytest.raises(RuntimeError):
        erp.command(
            "t1",
            "stock.own.transfer",
            {
                "linhas": [{"origem": "z9102.cd", "quantidade": 2, "tag_destino": "sp"}],
                "observacao": None,
                "tags": [".cd", ".sp"],
            },
        )
    assert calls == ["z9102.cd", "z9102.sp"]
    todas = {p["sku"]: p["disponivel"] for p in _read(erp, True)["produtos"]}
    assert (todas["z9102.cd"], todas["z9102.sp"]) == ("2", "0")
