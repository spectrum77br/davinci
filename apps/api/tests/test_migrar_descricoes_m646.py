"""M-646 em SQLite temporário: JS real, cópia auditável, comandos e volta sem efeitos extras.

Executar com --noconftest; nenhuma conexão de rede/banco externo é permitida.
"""

import copy
import json
import socket
from uuid import uuid4

import pytest

from app.erp_local import catalog_follow, product_details, product_title_metadata
from app.erp_local import migrar_descricoes_m646 as m
from app.erp_local.core import LocalERP, dumps


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*_a, **_kw):
        raise AssertionError("O ensaio da migração não usa rede")

    monkeypatch.setattr(socket.socket, "connect", blocked)


def run(erp, kind, body):
    return erp.command(str(uuid4()), kind, body)


def meta(cor=None, **extra):
    return {
        "cor": cor,
        "produto_modelo": None,
        "produto_modelo_fabricante": "",
        "condicoes": ["Novo"],
        "china": None,
        "centro": "Celular",
        **extra,
    }


@pytest.fixture
def prepared(tmp_path):
    erp = LocalERP(tmp_path / "erp.sqlite3")
    run(erp, "demo.seed", {})
    with erp.connection() as db:
        for sku, name in {
            "demo.aparelho": "Uranyx C2 4+256 Preto AVULSO",
            "demo.fone": "Fone - Branco",
            "demo.kit": "Kit - Preto",
        }.items():
            db.execute("UPDATE products SET name=? WHERE sku=?", (name, sku))
        catalog_follow.keep(erp, db, "demo.fone", "name")
    cadastro = {
        "demo.aparelho": meta("Preto"),
        "demo.fone": meta("Branco"),
        "demo.kit": meta("Preto"),
    }
    source = m.snapshot(erp.database)
    plan = m.plan_snapshot(source, cadastro)
    product_title_metadata.guardar(erp, {s: m.metadata(c) for s, c in cadastro.items()})
    return erp, plan, cadastro


def state(erp):
    with erp.connection() as db:
        return {
            "products": [tuple(r) for r in db.execute("SELECT * FROM products ORDER BY sku")],
            "details": [tuple(r) for r in db.execute("SELECT * FROM product_details ORDER BY sku")],
            "own": [
                tuple(r) for r in db.execute("SELECT * FROM catalog_own_fields ORDER BY sku,field")
            ],
            "events": db.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "history": db.execute("SELECT COUNT(*) FROM product_details_history").fetchone()[0],
            "stock": m.stock_state(db),
        }


def test_real_js_simulation_python_parity_second_pass_and_no_write(prepared):
    erp, plan, cadastro = prepared
    before = state(erp)
    rows = {r["sku"]: r for r in plan["rows"]}
    assert rows["demo.aparelho"]["name_after"] == "Uranyx C2 4+256"
    assert rows["demo.fone"]["name_after"] == "Fone"
    assert plan["counts"]["active"] == {"total": 3, "muda": 3}
    assert all(not row["errors"] for row in rows.values())
    migrated_source = {"products": [{**r, "name": r["name_after"]} for r in rows.values()]}
    again = m.plan_snapshot(migrated_source, cadastro)
    assert again["counts"]["active"] == {"total": 3, "fica": 3}
    assert state(erp) == before
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (m.TABLE,)).fetchone()


def test_write_is_idempotent_and_undo_restores_names_and_only_original_ownership(prepared):
    erp, plan, _cadastro = prepared
    before = state(erp)
    result = m.apply_plan(erp, plan)
    assert len(result["written"]) == 3
    assert result["stock_before"] == result["stock_after"] == before["stock"]
    with erp.connection() as db:
        assert all(catalog_follow.kept(db, r["sku"], "name") for r in plan["rows"])
        assert db.execute("SELECT COUNT(*) FROM product_names_backup_m646").fetchone()[0] == 3
    once = state(erp)
    again = m.apply_plan(erp, plan)
    assert not again["written"] and len(again["skipped"]) == 3
    assert state(erp) == once
    undo = m.apply_plan(erp, plan, undo=True)
    assert len(undo["written"]) == 3
    after = state(erp)
    assert after["products"] == before["products"]
    assert after["stock"] == before["stock"]
    assert after["own"] == before["own"]
    assert after["events"] == before["events"] + 6
    assert not m.apply_plan(erp, plan, undo=True)["written"]
    assert state(erp) == after


def test_conflict_skips_edited_product_without_overwriting_it(prepared):
    erp, plan, _cadastro = prepared
    run(erp, "product.update", {"sku": "demo.aparelho", "version": 0, "data": {"unit": "CX"}})
    result = m.apply_plan(erp, plan)
    assert {"sku": "demo.aparelho", "reason": "editado_depois"} in result["skipped"]
    with erp.connection() as db:
        assert erp.product(db, "demo.aparelho")["name"] == plan["rows"][0]["name"]
        assert product_details.details(db, "demo.aparelho")["unit"] == "CX"


def test_undo_skips_later_edits_and_does_not_need_current_js_rule(prepared, monkeypatch, tmp_path):
    erp, plan, _cadastro = prepared
    m.apply_plan(erp, plan)
    run(
        erp,
        "product.update",
        {"sku": "demo.aparelho", "version": 1, "data": {"name": "Nome escolhido depois"}},
    )
    fake_rule = tmp_path / "changed.js"
    fake_rule.write_text("// uma versão futura da regra")
    monkeypatch.setattr(m, "RULE", fake_rule)
    result = m.apply_plan(erp, plan, undo=True)
    assert {"sku": "demo.aparelho", "reason": "editado_depois"} in result["skipped"]
    assert len(result["written"]) == 2
    with erp.connection() as db:
        assert erp.product(db, "demo.aparelho")["name"] == "Nome escolhido depois"
        assert catalog_follow.kept(db, "demo.aparelho", "name")


def test_tampered_plan_and_changed_metadata_are_refused_with_atomic_rollback(prepared):
    erp, plan, cadastro = prepared
    broken = copy.deepcopy(plan)
    broken["rows"][0]["name_after"] = "Alterado fora da simulação"
    with pytest.raises(m.MigrationError, match="Plano mudou"):
        m.apply_plan(erp, broken)
    cadastro = copy.deepcopy(cadastro)
    cadastro["demo.kit"]["cor"] = "Cinza"
    product_title_metadata.guardar(erp, {s: m.metadata(c) for s, c in cadastro.items()})
    before = state(erp)
    with pytest.raises(m.MigrationError, match="Metadados mudaram"):
        m.apply_plan(erp, plan)
    assert state(erp) == before


def test_python_divergence_is_listed_and_not_written(prepared, monkeypatch):
    erp, _plan, cadastro = prepared
    original = m.title

    def changed(name, data, kind):
        result = original(name, data, kind)
        return result + " divergente" if "Uranyx" in name else result

    monkeypatch.setattr(m, "title", changed)
    plan = m.plan_snapshot(m.snapshot(erp.database), cadastro)
    affected = next(r for r in plan["rows"] if r["sku"] == "demo.aparelho")
    assert "python_diferente" in affected["errors"]
    assert "segunda_passada" in affected["errors"]


def test_backup_also_keeps_deleted_and_inactive_products(prepared):
    erp, _plan, cadastro = prepared
    for sku, status in [("inactive", "inactive"), ("deleted", "deleted")]:
        run(erp, "product.create", {"sku": sku, "name": "Outro - Preto"})
        with erp.connection() as db:
            db.execute(
                "INSERT OR REPLACE INTO product_details VALUES (?,?,?,?)",
                (sku, 1, dumps(product_details.empty(status)), erp.now()),
            )
        cadastro[sku] = meta("Preto")
    plan = m.plan_snapshot(m.snapshot(erp.database), cadastro)
    product_title_metadata.guardar(erp, {s: m.metadata(c) for s, c in cadastro.items()})
    result = m.apply_plan(erp, plan)
    assert "inactive" in result["written"] and "deleted" not in result["written"]
    with erp.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM product_names_backup_m646").fetchone()[0] == 5
        deleted = json.loads(
            db.execute("SELECT data FROM product_names_backup_m646 WHERE sku='deleted'").fetchone()[
                0
            ]
        )
        assert deleted["status"] == "deleted"
        assert "excluido_comando_recusa" in deleted["errors"]


def test_stock_side_effect_rolls_back_commands_versions_backup_and_balances(prepared, monkeypatch):
    erp, plan, _cadastro = prepared
    original = erp.execute_in

    def bad(db, key, kind, payload, **kwargs):
        result = original(db, key, kind, payload, **kwargs)
        db.execute("UPDATE balances SET physical='999' WHERE sku='demo.aparelho'")
        return result

    monkeypatch.setattr(erp, "execute_in", bad)
    before = state(erp)
    with pytest.raises(m.MigrationError, match="alteração de estoque"):
        m.apply_plan(erp, plan)
    assert state(erp) == before
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (m.TABLE,)).fetchone()


def test_kit_measure_recalculation_aborts_without_changing_any_product(prepared, monkeypatch):
    erp, plan, _cadastro = prepared
    monkeypatch.setattr(
        product_details,
        "medidas_do_kit",
        lambda *_: {
            "height_cm": "10.000",
            "width_cm": "20.000",
            "length_cm": "30.000",
            "gross_weight_kg": "1.000",
        },
    )
    before = state(erp)
    with pytest.raises(m.MigrationError, match="Outro campo do produto mudou"):
        m.apply_plan(erp, plan)
    assert state(erp) == before


def test_csv_backup_contains_identity_metadata_and_exceptions(prepared, tmp_path):
    _erp, plan, _cadastro = prepared
    output = tmp_path / "plan.json"
    m.save_report(plan, output)
    assert json.loads(output.read_text()) == plan
    csv = output.with_suffix(".csv").read_text(encoding="utf-8-sig")
    assert "produto_modelo_fabricante" in csv and "own_name" in csv and "lost_words" in csv
    assert "avulso" in csv
