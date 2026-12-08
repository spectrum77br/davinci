"""M-645: testes independentes, SQLite temporário, sem banco real nem emissão de NF.

Executar com --noconftest para não carregar o conftest PostgreSQL do restante da API.
"""

import json
import shutil
import socket
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app.erp_local import bling_compat, fiscal_invoices, nfe_xml, pos, product_details, proposals
from app.erp_local import product_title as title
from app.erp_local import product_title_metadata as metadata
from app.erp_local.core import ERPError, LocalERP

API = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Nenhuma rede permitida nos testes de documentos")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.delenv("ERP_DOCUMENT_TITLES", raising=False)


@pytest.fixture
def erp(tmp_path):
    local = LocalERP(tmp_path / "erp.sqlite3")
    run(local, "demo.seed", {})
    return local


def run(erp, kind, payload):
    return erp.command(str(uuid4()), kind, payload)


def meta(cor=None, modelo=None, centro=None, condicoes=None, china=None):
    return {
        "cor": cor,
        "modelo": modelo,
        "centro": centro,
        "condicoes": condicoes or [],
        "china": china,
    }


def sale(**changes):
    return {
        "channel": "local",
        "store": "manual",
        "external_id": "M645",
        "depot": "geral",
        "customer_name": "Teste",
        "status": "draft",
        "items": [{"sku": "demo.aparelho", "quantity": "1", "unit_price": "10"}],
        **changes,
    }


def stored(erp, identifier):
    with erp.connection() as db:
        return erp.document(db, identifier, "order")[1]


def named(erp, name, version=0):
    return run(
        erp,
        "product.update",
        {"sku": "demo.aparelho", "version": version, "data": {"name": name, "unit": "UN"}},
    )


@pytest.mark.parametrize(
    "long_name,short_name,data,expected",
    [
        (
            "Uranyx S7 32.256 - Cinza + Relógio + Tag",
            "Uranyx S7 32.256 + Relógio + Tag",
            meta("Cinza"),
            "Uranyx S7 32.256 + Relógio + Tag - Cinza",
        ),
        (
            "Mala Lisa M2 tamanho 20 - Branca + Acessórios",
            "Mala tamanho 20 + Acessórios",
            meta("Branco", "M2 Lisa", "Mala"),
            "Mala tamanho 20 + Acessórios - Branco",
        ),
        (
            "Uranyx C2 4+256 - Roxo AVULSO",
            "Uranyx C2 4+256",
            meta("Roxo", condicoes=["Novo"]),
            "Uranyx C2 4+256 - Roxo",
        ),
        (
            "Mala Sinal P8 tamanho 24 - Preto "
            "(OM - PPB012 - Black - Premium - Extensiva / Roda Removivel)",
            "Mala tamanho 24 (Premium)",
            meta("Preto", "P8 Sinal", "Mala"),
            "Mala tamanho 24 (Premium) - Preto",
        ),
        (
            "Mala Chanfrada M3 tamanho 24 - Bordo",
            "Mala tamanho 24",
            meta("Burgundy", "M3 Chanfrada", "Mala"),
            "Mala tamanho 24 - Burgundy",
        ),
    ],
)
def test_long_and_migrated_names_give_identical_documents(long_name, short_name, data, expected):
    for name in [long_name, short_name]:
        assert title.document_title(name, data, composed=True)["name"] == expected


@pytest.mark.parametrize(
    "name,color,expected",
    [
        ("Produto sem cor", None, "Produto sem cor"),
        ("Mochila + Oculos + Tag - Bege", "Bege", "Mochila + Oculos + Tag - Bege"),
        ("Cabo Branco Tipo C", "Branco", "Cabo Branco Tipo C"),
        ("Cabo BRÁNCO Tipo C", "branco", "Cabo BRÁNCO Tipo C"),
        ("Estojo Rosado", "Rosa", "Estojo Rosado - Rosa"),
        ("Capa Azul-Escuro", "Azul", "Capa Azul-Escuro"),
    ],
)
def test_empty_embedded_and_whole_word_colors(name, color, expected):
    assert title.document_title(name, meta(color))["name"] == expected


def test_python_and_javascript_match_every_mala_case():
    cases = json.loads((API / "erp_local_tests/titulo_mala_casos.json").read_text())
    js = (API / "app/erp_local/static/product-title.js").read_text()
    script = (
        js
        + "\nconst cases=JSON.parse(require('fs').readFileSync(0,'utf8'));"
        + (
            "console.log(JSON.stringify(cases.map(c=>tituloLimpo(c.nome,c.cor,c.condicoes,"
            "c.china,c.produto).texto)));"
        )
    )
    result = subprocess.run(  # noqa: S603 - local checked-in JS and fixture only
        [shutil.which("node"), "-e", script],
        input=json.dumps(cases),
        text=True,
        capture_output=True,
        check=True,
    )
    js_names = json.loads(result.stdout)
    for case, actual in zip(cases, js_names, strict=True):
        py = title.titulo_limpo(
            case["nome"], case["cor"], case["condicoes"], case["china"], case["produto"]
        )
        assert py == actual == case["esperado"], case["codigo"]


def test_snapshot_is_shared_by_receipt_quote_invoice_and_compatibility(erp):
    named(erp, "Uranyx S7 32.256 - Cinza + Relógio + Tag")
    metadata.guardar(erp, {"demo.aparelho": meta("Cinza")})
    expected = "Uranyx S7 32.256 + Relógio + Tag - Cinza"
    oid = run(erp, "order.save", sale())["id"]
    data = stored(erp, oid)
    assert data["product_snapshots"]["demo.aparelho"]["name"] == expected
    qid = run(
        erp,
        "proposal.save",
        {
            "number": "M645",
            "channel": "local",
            "store": "manual",
            "customer_name": "Teste",
            "items": sale()["items"],
        },
    )["id"]
    with erp.connection() as db:
        assert expected in proposals.print_html(db, qid)
        # Apenas preparar os dados sintéticos do leitor de recibo, sem finalizar caixa real.
        data["pos"] = {"stage": "finalized", "tenders": [], "cash_received": "10", "change": "0"}
        erp.update_document(db, oid, "draft", data)
        assert expected in pos.print_html(erp, db, oid)
        doc = {"id": oid, "data": data, "status": "draft"}
        assert bling_compat._order_detail(erp, db, doc)["itens"][0]["descricao"] == expected
    from app.services.nf_etiqueta_declaracao import separar_descricao

    assert separar_descricao(expected) == ("Uranyx S7 32.256 + Relógio + Tag", "Cinza")


def test_only_new_fiscal_names_are_truncated_and_color_survives_xml():
    frozen = title.document_title("Produto " + "á" * 140, meta("Cinza Escuro"))
    snapshot = {
        "sku": "a",
        "name": frozen["name"],
        "document_title": frozen,
        "unit": "UN",
        "tax": {"data": {"ncm": "42021210", "origin": "0"}},
    }
    expected = title.fiscal_name(snapshot)
    assert len(expected) == 120 and expected.endswith(" - Cinza Escuro")
    assert snapshot["name"] == frozen["name"] and len(snapshot["name"]) > 120
    old = {"name": frozen["name"]}
    assert title.fiscal_name(old) == frozen["name"]
    order = {
        "items": [{"sku": "a", "quantity": "1", "unit_price": "10"}],
        "product_snapshots": {"a": snapshot},
    }
    reasons = []
    lines, _weight = fiscal_invoices._lines(
        {"crt": "4", "address": {"uf": "SP"}}, order, None, reasons
    )
    assert not reasons
    assert lines[0]["name"] == expected
    assert f"<xProd>{expected}</xProd>" in nfe_xml._item(1, lines[0])


def test_old_order_and_quote_names_survive_catalog_migration_and_edit(erp):
    old_name = "Uranyx S7 - Cinza + Relógio"
    named(erp, old_name)
    oid = run(erp, "order.save", sale())["id"]
    qbody = {
        "number": "OLD",
        "channel": "local",
        "store": "manual",
        "customer_name": "Teste",
        "items": sale()["items"],
    }
    qid = run(erp, "proposal.save", qbody)["id"]
    named(erp, "Uranyx S7 + Relógio", version=1)
    metadata.guardar(erp, {"demo.aparelho": meta("Cinza")})
    run(erp, "order.save", sale(id=oid, version=1))
    run(erp, "proposal.save", {**qbody, "id": qid, "version": 1})
    assert stored(erp, oid)["product_snapshots"]["demo.aparelho"]["name"] == old_name
    with erp.connection() as db:
        assert old_name in proposals.print_html(db, qid)
    new = run(erp, "order.save", sale(external_id="NEW"))["id"]
    assert stored(erp, new)["product_snapshots"]["demo.aparelho"]["name"] == (
        "Uranyx S7 + Relógio - Cinza"
    )


def test_imported_order_never_uses_new_titles_or_requires_metadata(erp, monkeypatch):
    named(erp, "Nome original - Cinza")
    monkeypatch.setenv("ERP_DOCUMENT_TITLES", "1")
    incoming = {k: v for k, v in sale().items() if k not in {"status", "customer_name"}}
    oid = run(erp, "order.import", incoming)["id"]
    snapshot = stored(erp, oid)["product_snapshots"]["demo.aparelho"]
    assert snapshot["name"] == "Nome original - Cinza"
    assert "document_title" not in snapshot
    with pytest.raises(ERPError, match="Descrição e a Cor"):
        run(erp, "order.save", sale(external_id="NEW"))


def test_missing_stale_incomplete_or_failed_copy_does_not_silently_change_document(
    erp, monkeypatch
):
    monkeypatch.setenv("ERP_DOCUMENT_TITLES", "1")
    with erp.connection() as db, pytest.raises(ERPError):
        product_details.document_snapshot(erp, db, "demo.aparelho")
    good = {"demo.aparelho": meta("Cinza")}
    metadata.guardar(erp, good)
    with erp.connection() as db:
        first = db.execute("SELECT data FROM product_title_metadata").fetchall()
        assert metadata.copia(db, "demo.aparelho")["cor"] == "Cinza"
        with pytest.raises(ERPError):
            metadata.copia(db, "demo.fone")
        with pytest.raises(ERPError):
            metadata.copia(db, "demo.aparelho", now=datetime.now(UTC) + timedelta(hours=1))
    assert not metadata.atualizar(erp, lambda _: good)["ok"]  # catálogo incompleto
    with erp.connection() as db:
        assert db.execute("SELECT data FROM product_title_metadata").fetchall() == first
    all_rows = {p["sku"]: meta("Cinza") for p in erp.snapshot()["products"]}
    before = erp.snapshot()["movements"]
    assert metadata.atualizar(erp, lambda _: all_rows)["ok"]
    assert metadata.atualizar(erp, lambda _: all_rows)["ok"]
    assert erp.snapshot()["movements"] == before
