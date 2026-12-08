"""M-645 após M-646: comando de venda → XML verdadeiro → rota de DANFE, tudo offline.

Cadastro, cliente, certificado e emissor são sintéticos; bancos SQLite temporários. Não chama
SEFAZ (nem MockTransport de SEFAZ), não autoriza notas e não usa credenciais externas.
"""

import json
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pymupdf
import pytest
from fastapi.testclient import TestClient
from test_core import run
from test_nfe import certificate, invoice_row
from test_nfe import invoicing as invoicing

from app.erp_local import migrar_descricoes_m646 as migration
from app.erp_local import nfe_xml, product_title_metadata
from app.erp_local.api import create_app
from app.erp_local.core import ERPError
from app.erp_local.danfe_draw import ler_nota
from app.services.nf_xml import parse_nfe

NS = {"n": nfe_xml.NFE_NS}
LONG_DESCRIPTION = "Produto técnico " + "detalhe " * 12 + "fim"


def meta(color=None, model=None, center="Celular"):
    return {"cor": color, "modelo": model, "condicoes": ["Novo"], "china": None, "centro": center}


def invoice(erp, order, company):
    prepared = run(erp, "fiscal.invoice.prepare", {"order_id": order, "company_id": company})
    assert prepared["status"] == "draft" and prepared["external_writes"] is False
    return invoice_row(erp, prepared["id"])


def product_name(xml):
    return ET.fromstring(xml).findtext(".//n:det/n:prod/n:xProd", namespaces=NS)  # noqa: S314


def state(erp):
    with erp.connection() as db:
        return {
            "documents": [tuple(r) for r in db.execute("SELECT * FROM documents ORDER BY id")],
            "events": [tuple(r) for r in db.execute("SELECT * FROM events ORDER BY operation_key")],
            "movements": [tuple(r) for r in db.execute("SELECT * FROM movements ORDER BY id")],
            "balances": [tuple(r) for r in db.execute("SELECT * FROM balances ORDER BY sku,depot")],
        }


@pytest.mark.parametrize(
    "name,data,description,expected",
    [
        (
            "Uranyx S7 32.256 - Cinza + Relógio + Tag",
            meta("Cinza"),
            "Uranyx S7 32.256 + Relógio + Tag",
            "Uranyx S7 32.256 + Relógio + Tag - Cinza",
        ),
        (
            "Mala Chanfrada M3 tamanho 24 - Bordo",
            meta("Burgundy", "M3 Chanfrada", "Mala"),
            "Mala tamanho 24",
            "Mala tamanho 24 - Burgundy",
        ),
        ("Cabo Branco Tipo C", meta("Branco"), "Cabo Branco Tipo C", "Cabo Branco Tipo C"),
        ("Produto sem cor AVULSO", meta(), "Produto sem cor", "Produto sem cor"),
        (
            LONG_DESCRIPTION,
            meta("Cinza Escuro"),
            LONG_DESCRIPTION,
            LONG_DESCRIPTION[:105].rstrip() + " - Cinza Escuro",
        ),
    ],
    ids=["celular", "mala", "cor_embutida", "sem_cor", "limite_120"],
)
def test_m645_after_real_m646_generates_signed_xml_and_pdf_without_rewriting_old_order(
    erp, invoicing, monkeypatch, tmp_path, name, data, description, expected
):
    # O fixture criou um pedido ANTES da cópia M645. Ele precisa continuar faturável depois.
    with erp.connection() as db:
        _row, old = erp.document(db, invoicing["order"], "order")
    old_name = old["product_snapshots"]["demo.aparelho"]["name"]
    run(erp, "product.update", {"sku": "demo.aparelho", "version": 1, "data": {"name": name}})
    source = migration.snapshot(erp.database)
    rows = {p["sku"]: data if p["sku"] == "demo.aparelho" else meta() for p in source["products"]}
    product_title_metadata.guardar(erp, rows)
    monkeypatch.setenv("ERP_DOCUMENT_TITLES", "1")
    plan = migration.plan_snapshot(source, rows)
    assert all(not p["errors"] for p in plan["rows"])
    result = migration.apply_plan(erp, plan)
    assert result["stock_before"] == result["stock_after"]
    with erp.connection() as db:
        assert erp.product(db, "demo.aparelho")["name"] == description
        # Outra conexão vê a cópia persistida antes de criar o documento.
        assert product_title_metadata.copia(db, "demo.aparelho") == data
    body = {
        "channel": "Teste",
        "store": "A",
        "external_id": "M645-apos-M646",
        "depot": "geral",
        "customer_name": old["customer_name"],
        "contact_id": old["contact"]["id"],
        "status": "reserved",
        "items": old["items"],
    }
    created = run(erp, "order.save", body)["id"]
    with erp.connection() as db:
        _row, new = erp.document(db, created, "order")
        snapshot = new["product_snapshots"]["demo.aparelho"]
        assert snapshot["name"] == description + snapshot["document_title"]["suffix"]
        stale = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        db.execute("UPDATE product_title_metadata SET captured_at=?", (stale,))
    # O worker não respondeu: venda nova inteira recusada, sem evento/reserva parcial.
    before_refusal = state(erp)
    with pytest.raises(ERPError, match="Descrição e a Cor"):
        run(erp, "order.save", {**body, "external_id": "SEM-COPIA-RECENTE"})
    assert state(erp) == before_refusal

    # Nota usa o snapshot guardado: cópia vencida não altera nem bloqueia pedidos existentes.
    before_notes = state(erp)
    new_invoice = invoice(erp, created, invoicing["company"])
    old_invoice = invoice(erp, invoicing["order"], invoicing["company"])
    assert product_name(new_invoice["xml"]) == expected
    assert len(product_name(new_invoice["xml"])) <= 120
    assert product_name(old_invoice["xml"]) == old_name
    assert new_invoice["authorized_xml"] is None and new_invoice["signed_xml"] is None
    assert state(erp)["movements"] == before_notes["movements"]
    assert state(erp)["balances"] == before_notes["balances"]
    assert state(erp)["documents"] == before_notes["documents"]

    # XML bem formado, chave e valores coerentes, assinado com certificado sintético verificável.
    xml = new_invoice["xml"]
    parsed, drawing = parse_nfe(xml.encode()), ler_nota(xml.encode())
    assert parsed.chave == drawing.chave == new_invoice["access_key"]
    assert parsed.valor == sum(
        Decimal(i["quantity"]) * Decimal(i["unit_price"]) for i in new["items"]
    )
    assert drawing.itens[0].descricao == expected and drawing.tp_amb == "2"
    cert, password = certificate()
    signed = nfe_xml.sign(xml, cert, password)
    assert nfe_xml.verify(signed)
    assert product_name(signed) == expected

    # Percorre as rotas reais de download. GET de impressão não registra autorização nem venda.
    with TestClient(create_app(erp.database), base_url="http://127.0.0.1:8765") as client:
        before_print = state(erp)
        fetched_xml = client.get(f"/api/erp-local/fiscal/invoices/{new_invoice['id']}/xml")
        pdf = client.get(f"/api/erp-local/fiscal/invoices/{new_invoice['id']}/danfe")
        assert fetched_xml.status_code == pdf.status_code == 200
        assert product_name(fetched_xml.content) == expected
        assert pdf.headers["content-type"] == "application/pdf"
        assert pdf.content.startswith(b"%PDF")
        assert state(erp) == before_print
    with pymupdf.open(stream=pdf.content, filetype="pdf") as document:
        text = " ".join(" ".join(page.get_text().split()) for page in document)
        assert document.page_count == 1
        assert expected in text
        assert "SEM VALOR FISCAL" in text and "DANFE" in text
    assert invoice_row(erp, new_invoice["id"]) == new_invoice
    (tmp_path / "danfe-m645-apos-m646.pdf").write_bytes(pdf.content)
    (tmp_path / "nfe-m645-apos-m646-assinada.xml").write_text(signed)
    (tmp_path / "verification.json").write_text(
        json.dumps(
            {
                "name_before": name,
                "migrated_name": description,
                "xProd": expected,
                "signature_verified": True,
                "environment": "homologation",
                "authorized": False,
                "stock_unchanged_by_invoice_and_print": True,
                "old_name_preserved": old_name,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
