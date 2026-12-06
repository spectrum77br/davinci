# ruff: noqa: S608 — o schema é o do teste (conftest), não do usuário.
"""M-529 (06/12/2026), parte E: o que o servidor manda ao ERP local para o Produtos 2.

- Item 8 (Mala): a lista "product_models" de reference.sql, lida no banco de teste — um registro por
  número sem a tag (o `sku_base` do produto), com o NOME do Produto modelo (tipo "Modelo" de
  Cadastros › Produtos); só os preenchidos; um cadastro de outro tipo não entra; as chaves são as
  da projeção do ERP (reference.FIELDS) e o ERP mostra esse modelo na Mala, não o da linha.
- Item 5 (filtro Fotos do Layout, "Sem pasta"): POST /api/produto-regras/lista manda `fotos_pasta`
  — a linha tem o caminho OU o link da pasta no MEGA (a mesma regra da sub-aba e do cadastro); sem
  linha ou com a pasta desligada, False.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import price_table
from app.erp_local import reference as erp_reference
from app.erp_local.core import LocalERP
from app.erp_local.reference import ReferenceStore
from app.models import (
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_COR, CHAVE_MODELO
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

REGRAS = "/api/produto-regras"


def _consulta_product_models() -> str:
    """A lista "product_models" de reference.sql, no schema do teste."""
    sql = Path(erp_reference.__file__).with_name("reference.sql").read_text()
    m = re.search(r"'product_models',(\(SELECT .*?\) t\)),\n 'situations'", sql, re.S)
    assert m, "a lista product_models sumiu de reference.sql"
    return "SELECT " + m.group(1).replace("davinci.", f'"{TEST_SCHEMA}".')


async def test_a_copia_traz_o_produto_modelo_pelo_numero_sem_a_tag(db: AsyncSession, tmp_path):
    modelo = ProdutoCadastroTipo(nome="Modelo", chave=CHAVE_MODELO)
    cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    db.add_all([modelo, cor])
    await db.flush()
    m2 = ProdutoCadastro(tipo_id=modelo.id, nome="M2 Lisa")
    p7 = ProdutoCadastro(tipo_id=modelo.id, nome="P7 Onda")
    azul = ProdutoCadastro(tipo_id=cor.id, nome="Azul")
    db.add_all([m2, p7, azul])
    await db.flush()
    db.add_all(
        [
            ProdutoRegra(sku_base="b001.12", produto_modelo_id=m2.id),
            ProdutoRegra(sku_base="b001.20+a075+bp003+a076", produto_modelo_id=m2.id),
            ProdutoRegra(sku_base="b109.16.20", produto_modelo_id=p7.id),
            ProdutoRegra(sku_base="b002.12"),  # sem Produto modelo: fora
            # Um cadastro de outro tipo no lugar do modelo (não acontece pela tela): fora.
            ProdutoRegra(sku_base="b003.12", produto_modelo_id=azul.id),
        ]
    )
    await db.commit()
    valor = (await db.execute(text(_consulta_product_models()))).scalar_one()
    linhas = json.loads(valor) if isinstance(valor, str) else valor
    assert linhas == [
        {"id": "b001.12", "sku": "b001.12", "model": "M2 Lisa"},
        {"id": "b001.20+a075+bp003+a076", "sku": "b001.20+a075+bp003+a076", "model": "M2 Lisa"},
        {"id": "b109.16.20", "sku": "b109.16.20", "model": "P7 Onda"},
    ]
    assert all(set(r) == erp_reference.FIELDS["product_models"] for r in linhas)

    # O ERP guarda a lista e a Mala acha o Produto modelo pelo seu código (no lugar do Modelo da
    # linha, "ABS", que não vale mais).
    erp = LocalERP(tmp_path / "m529.sqlite3")
    ReferenceStore(erp)
    with erp.connection() as banco:
        banco.execute(
            "CREATE TABLE IF NOT EXISTS envio_tags (id INTEGER PRIMARY KEY CHECK(id=1),"
            " nomes TEXT NOT NULL, lida_em TEXT NOT NULL)"
        )
        banco.execute("INSERT INTO envio_tags VALUES (1,?,?)", ('[".ci",".sp"]', "agora"))
        linha = {
            **dict.fromkeys(erp_reference.FIELDS["pricing"]),
            "id": "l1",
            "sku": "b001.12,b001.20+a075+bp003+a076",
            "department": "mala",
            "model": "ABS",
            "is_active": True,
        }
        rows = [("pricing", linha)] + [("product_models", r) for r in linhas]
        banco.executemany(
            "INSERT INTO reference_rows VALUES (?,?,?,?)",
            [(k, r["id"], json.dumps(r), json.dumps(r).lower()) for k, r in rows],
        )
        banco.commit()
        linhas_erp = price_table.index(banco)
    assert price_table.for_sku(linhas_erp, "b001.12")["model"] == "M2 Lisa"
    assert price_table.for_sku(linhas_erp, "B001.20+a075+bp003+a076")["model"] == "M2 Lisa"


async def test_lista_manda_se_a_linha_tem_pasta_de_fotos(
    client: AsyncClient, auth_as, make_user, db: AsyncSession
):
    """`fotos_pasta`: o caminho ou o link da pasta no MEGA; sem os dois (pasta desligada) ou sem
    linha, False — o "Sem pasta" do filtro Fotos do Layout."""
    admin = await make_user(role=UserRole.ADMIN)
    raiz = Segment(name="Mala", slug="mala", sort_order=1)
    db.add(raiz)
    await db.flush()
    caminho = PricingProduct(
        user_id=admin.id,
        sku="b001.12",
        name="M2 Lisa 12",
        segment_id=raiz.id,
        fotos_path="/Malas/M2",
        fotos_count=0,
    )
    link = PricingProduct(
        user_id=admin.id,
        sku="b002.12",
        name="M2 Lisa 12 azul",
        segment_id=raiz.id,
        fotos_url="https://mega.nz/folder/abc#def",
    )
    # Pasta desligada: as contagens ficam vazias e o caminho/link também.
    desligada = PricingProduct(
        user_id=admin.id, sku="b003.12", name="M2 Lisa 12 rosa", segment_id=raiz.id, fotos_path="  "
    )
    db.add_all([caminho, link, desligada])
    await db.commit()
    auth_as(admin)
    itens = [
        {"sku": "b001.12.ci", "linha": str(caminho.id), "categoria": "Mala"},
        {"sku": "b002.12.ci", "linha": str(link.id), "categoria": "Mala"},
        {"sku": "b003.12.ci", "linha": str(desligada.id), "categoria": "Mala"},
        {"sku": "b004.12.ci", "linha": None, "categoria": "Mala"},
    ]
    r = await client.post(f"{REGRAS}/lista", json={"produtos": itens})
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert p["b001.12.ci"]["fotos_pasta"] is True  # caminho, ainda sem foto contada
    assert p["b001.12.ci"]["foto"] is False
    assert p["b002.12.ci"]["fotos_pasta"] is True  # só o link
    assert p["b003.12.ci"]["fotos_pasta"] is False  # caminho em branco
    assert p["b004.12.ci"]["fotos_pasta"] is False  # sem linha
