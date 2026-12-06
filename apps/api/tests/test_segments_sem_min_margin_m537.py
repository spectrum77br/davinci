# ruff: noqa: S608 — SQL só com nomes fixos deste teste, no schema de teste (conftest)
"""M-537 (06/12/2026): a Margem Mín do segmento (`segments.min_margin`) sai do código.

Este é o código, que vai ao ar ANTES da migration 0582 (que copia a coluna, recria a
vw_bling_pedidos sem ela e a apaga):
- o modelo Segment e os schemas não têm mais o campo; GET /api/segments e /tree deixam de
  devolvê-lo; POST e PATCH que ainda o mandem respondem sem erro e não gravam nada. Com o banco de
  HOJE (a coluna ainda lá, com valor), o que já está gravado não muda;
- Produtos 2 (GET/PUT /api/produto-regras/{sku} e POST /lista): a margem herdada vem vazia — sem
  o número da categoria de venda, sem o da Queima de estoque e sem o 9% —, com as mesmas chaves.
  Teste (g) do pedido: a ficha de um Celular regular sem margem mín própria abre, com a margem
  herdada vazia (nem 18%, nem 9%), também com a coluna ainda no banco com 18%;
- a trava (item 1 do pedido): ninguém no código da api lê a mínima antiga da view/cópia
  (min_margin, margin_floor_diff, margem_minima, bling_margem_vs_minima,
  marketplace_margem_vs_minima) nem segments.min_margin.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Product, Segment, UserRole
from app.routers import margens
from app.services import margem_auto_hold, vigia_margem
from tests.conftest import TEST_SCHEMA
from tests.test_produto_regras import (
    _DUIMP_REGULAR,
    _arvore,
    _com_min_margin_antigo,
    _sem_min_margin_antigo,
    _semear_tags,
)

_API = Path(__file__).resolve().parent.parent
_APP = _API / "app"


def _perms() -> dict:
    return {"segmentos": {"view": True, "edit": True, "delete": False}}


def _nos(arvore: list[dict]) -> list[dict]:
    out: list[dict] = []
    for n in arvore:
        out.append(n)
        out.extend(_nos(n.get("children") or []))
    return out


async def _semear(db: AsyncSession) -> tuple[Segment, Segment]:
    raiz = Segment(name="Celular", slug=f"celular-{uuid.uuid4().hex[:6]}")
    db.add(raiz)
    await db.flush()
    filho = Segment(name="regular", slug=f"regular-{uuid.uuid4().hex[:6]}", parent_id=raiz.id)
    db.add(filho)
    await db.commit()
    return raiz, filho


# ============================================================ modelo e schemas


def test_modelo_e_schemas_sem_min_margin():
    from app.schemas.segments import SegmentCreate, SegmentOut, SegmentPatch, SegmentTreeNode

    assert "min_margin" not in Segment.__table__.c.keys()
    for schema in (SegmentCreate, SegmentPatch, SegmentOut, SegmentTreeNode):
        assert "min_margin" not in schema.model_fields, schema.__name__
    # O que fica na tabela (item 4 do pedido: o resto de segments não muda).
    assert {"obedece_margem_minima", "duimp_padrao", "active", "sort_order"} <= set(
        Segment.__table__.c.keys()
    )


async def test_get_e_tree_sem_min_margin(client, db, make_user, auth_as):
    auth_as(await make_user(permissions=_perms()))
    raiz, filho = await _semear(db)
    for rota in ("/api/segments", "/api/segments/tree"):
        r = await client.get(rota)
        assert r.status_code == 200, r.text
        nos = _nos(r.json())
        assert {str(raiz.id), str(filho.id)} <= {n["id"] for n in nos}
        for n in nos:
            assert "min_margin" not in n, n
            assert "obedece_margem_minima" in n  # a caixinha da Categoria de venda fica


async def test_com_o_banco_de_hoje_post_e_patch_nao_gravam_min_margin(
    client, db, make_user, auth_as
):
    """A coluna ainda no banco (o código vai ao ar antes da migration): o que está gravado não
    muda, e o corpo com min_margin é aceito sem gravar."""
    auth_as(await make_user(permissions=_perms()))
    await db.execute(text("ALTER TABLE segments ADD COLUMN min_margin NUMERIC(6, 4)"))
    await db.commit()
    try:
        raiz, filho = await _semear(db)
        await db.execute(
            text("UPDATE segments SET min_margin = 0.18 WHERE id = :id"), {"id": filho.id}
        )
        await db.commit()

        async def gravada(sid) -> Decimal | None:
            sql = text("SELECT min_margin FROM segments WHERE id = :id")
            return (await db.execute(sql, {"id": sid})).scalar_one()

        # GET com a coluna no banco: 200 e sem o campo.
        for rota in ("/api/segments", "/api/segments/tree"):
            r = await client.get(rota)
            assert r.status_code == 200, r.text
            assert all("min_margin" not in n for n in _nos(r.json()))

        # PATCH só com min_margin: 200, nada muda.
        r = await client.patch(f"/api/segments/{filho.id}", json={"min_margin": 0.5})
        assert r.status_code == 200, r.text
        assert "min_margin" not in r.json()
        # PATCH com min_margin e o nome: o nome muda, a margem não.
        r = await client.patch(
            f"/api/segments/{filho.id}", json={"min_margin": "0.3", "name": "regular novo"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "regular novo" and "min_margin" not in r.json()
        assert await gravada(filho.id) == Decimal("0.1800")
        # Valor que antes seria recusado (texto) também é descartado em silêncio.
        r = await client.patch(f"/api/segments/{filho.id}", json={"min_margin": "abc"})
        assert r.status_code == 200, r.text
        assert await gravada(filho.id) == Decimal("0.1800")

        # POST com min_margin: 201, sem o campo, e a linha nova fica vazia.
        r = await client.post(
            "/api/segments", json={"name": f"Nova {uuid.uuid4().hex[:6]}", "min_margin": 0.25}
        )
        assert r.status_code == 201, r.text
        assert "min_margin" not in r.json()
        assert await gravada(uuid.UUID(r.json()["id"])) is None
        # A raiz (sem margem) continua sem.
        assert await gravada(raiz.id) is None
    finally:
        await db.rollback()
        await db.execute(text("ALTER TABLE segments DROP COLUMN IF EXISTS min_margin"))
        await db.commit()


# ============================================================ Produtos 2: margem herdada vazia


async def test_produtos2_ficha_do_celular_regular_com_a_herdada_vazia(
    client, db: AsyncSession, make_user, auth_as
):
    """Teste (g): Celular regular (dg019, categoria de venda Regular com 18% na coluna antiga do
    banco), sem margem mín própria: a ficha abre (200), com `margem_min_herdada` e
    `margem_min_origem` vazios — nem 18%, nem 9%. O mesmo no código "z" (sem a Queima de estoque)
    e no código sem categoria (sem o 9%). As chaves do GET, do PUT e da lista não mudam."""
    admin = await make_user(role=UserRole.ADMIN)
    await _semear_tags(db)
    seg = await _arvore(db)
    db.add(Product(user_id=admin.id, sku="dg019.ra", name="Uranyx F105", segment_id=seg.regular.id))
    await db.commit()
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.execute(
        text(
            f'INSERT INTO "{TEST_SCHEMA}".pricing_product_variant VALUES'
            " (gen_random_uuid(), :seg, 'dg019', 5)"
        ),
        {"seg": str(seg.regular.id)},
    )
    await db.commit()
    # O banco de hoje: a coluna ainda lá, com 18% na Regular e -15% na Queima de estoque.
    await _com_min_margin_antigo(db, seg)
    auth_as(admin)
    try:
        r = await client.get("/api/produto-regras/dg019.ra")
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["margem_min"] is None
        assert (b["margem_min_herdada"], b["margem_min_origem"]) == (None, None)
        # O resto da ficha continua: a DUIMP herdada da categoria de venda vem.
        assert b["duimp_herdada"] == _DUIMP_REGULAR
        for sku in ("z2821", "x999"):
            o = (await client.get(f"/api/produto-regras/{sku}")).json()
            assert (o["margem_min_herdada"], o["margem_min_origem"]) == (None, None), sku

        # PUT: mesmas chaves; a margem própria grava e a herdada continua vazia.
        r = await client.put("/api/produto-regras/dg019.ra", json={"margem_min": 0.12})
        assert r.status_code == 200, r.text
        assert set(r.json()) == set(b)
        assert (r.json()["margem_min"], r.json()["margem_min_herdada"]) == (0.12, None)

        # A lista do Produtos 2: a mesma chave, vazia.
        r = await client.post(
            "/api/produto-regras/lista",
            json={"produtos": [{"sku": "dg019.ra"}, {"sku": "z2821"}, {"sku": "x999"}]},
        )
        assert r.status_code == 200, r.text
        p = r.json()["produtos"]
        assert {k: v["margem_min_herdada"] for k, v in p.items()} == dict.fromkeys(
            ("dg019.ra", "z2821", "x999")
        )
        assert p["dg019.ra"]["margem_min"] == 0.12
    finally:
        await db.rollback()
        await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
        await db.commit()
        await _sem_min_margin_antigo(db)


# ============================================================ trava (item 1)

# As colunas da mínima ANTIGA: a da view vw_bling_pedidos (min_margin, margin_floor_diff) e as que
# a vw_conciliacao_margens_marketplace e a cópia verificar_margem tiram dela (margem_minima,
# bling_margem_vs_minima, marketplace_margem_vs_minima).
# Com o alias de SQL da view, da cópia ou da tabela na frente (v.margem_minima, bp.min_margin,
# leaf.min_margin, segments.min_margin…). `margin_row.margem_minima` (Python) é a coluna CALCULADA
# pela conta (_MARGEM_MINIMA_SQL AS margem_minima), não a da cópia.
_ANTIGAS = re.compile(
    r"\b(?:v|vm|bp|j|s|s2|leaf|root|qz|seg|segments|verificar_margem|vw_bling_pedidos"
    r"|vw_conciliacao_margens_marketplace(?:_all)?)\."
    r"(?:min_margin|margin_floor_diff|margem_minima|bling_margem_vs_minima"
    r"|marketplace_margem_vs_minima)\b"
)


def _sem_comentarios(fonte: str) -> str:
    """Sem o comentário (#) e sem o que está entre crases (nome citado em texto)."""
    return "\n".join(re.sub(r"`[^`]*`", "", linha.split("#", 1)[0]) for linha in fonte.splitlines())


def test_trava_nenhum_codigo_le_a_minima_antiga():
    """Nenhum arquivo da api (routers, services, scripts, erp_local) lê, com alias de tabela, a
    mínima antiga da view/cópia (v.margem_minima, bp.min_margin…) nem segments.min_margin. A
    mínima da tela Margem, do robô, do Informar, do Vigia e do Atendimento é a calculada na
    leitura (routers/margens._MARGEM_MINIMA_SQL, M-497/M-506)."""
    achados = []
    for pasta in (_APP, _API / "scripts"):
        for arq in pasta.rglob("*.py"):
            for n, linha in enumerate(_sem_comentarios(arq.read_text()).splitlines(), 1):
                if _ANTIGAS.search(linha):
                    achados.append(f"{arq.relative_to(_API)}:{n}: {linha.strip()}")
    for arq in (_APP / "erp_local" / "static").rglob("*.js"):
        for n, linha in enumerate(arq.read_text().splitlines(), 1):
            if re.search(r"\bmin_margin\b|\bmargem_min_herdada\b", linha.split("//", 1)[0]):
                achados.append(f"{arq.relative_to(_API)}:{n}: {linha.strip()[:120]}")
    assert achados == []


def test_trava_sql_da_margem_nao_le_a_coluna_da_copia():
    """A SQL que DECIDE e MOSTRA (lista/Excel/painel do Atendimento, margem baixa, Pendente, robô
    que segura, Vigia) monta a mínima pela conta e nunca pede a coluna da cópia. (O Informar
    monta a dele dentro da rota, com as mesmas peças; o teste acima lê o arquivo.)"""
    sqls = {
        "tela": margens._build_marketplace_items_sql("verificar_margem", "TRUE", paginate=False),
        "margem_baixa": margens._ATTENTION_MARGEM_SQL,
        "pendente": margens.NEEDS_ATTENTION_SQL,
        "minima": margens._MARGEM_MINIMA_SQL,
        "robo": margem_auto_hold._candidatos_sql(),
        "vigia": vigia_margem._segurados_sql(),
    }
    for nome, sql in sqls.items():
        assert not _ANTIGAS.search(sql), nome
        assert "min_margin" not in sql, nome
    assert "margem_minima_pct" in margens._MARGEM_MINIMA_SQL
