# ruff: noqa: S608 — SQL só com nomes fixos deste teste, no schema de teste (conftest)
"""M-499 (05/12/2026): a Condição Especial do segmento deixa de existir.

Este é o código, que vai ao ar ANTES da migration 0572: sem o modelo, as rotas POST/DELETE
/api/segments/{id}/special-dates, o campo special_dates, o robô condicao_especial_gc e o ramo do
segmento na Margem. Com o banco de HOJE (a tabela segment_special_dates ainda lá, montada pelas
migrations de verdade, com condição que antes aprovava tudo), nada a lê: margem baixa e selo
"especial" dependem só da Condição de venda do produto (produto_condicoes_especiais), que não muda.

Cobre os TESTES do pedido que não dependem da produção: (c) Condição de venda vigente sem piso
libera; com piso 10%, margem 10% e 12% liberam e 8% segue a mínima; (d) sem Condição de venda, ou
com ela vencida, margem abaixo da mínima é margem baixa; (f) tela, Excel e robô que segura sem erro;
(g) GET /api/segments e /tree 200 sem special_dates; (h) criar e excluir uma categoria pela lixeira
da Categoria de venda e por DELETE /api/segments/{id}, com e sem a tabela no banco.
"""

from __future__ import annotations

import importlib.util
import inspect
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import models, worker
from app.main import app as fastapi_app
from app.models import Base, CentroCusto, ProdutoCondicaoEspecial, Segment, UserRole
from app.routers import margens
from app.schemas.segments import SegmentOut, SegmentTreeNode
from app.services import margem_auto_hold
from tests.conftest import TEST_SCHEMA
from tests.test_margem_auto_hold import FakeBling, _seed_pedido

TABELA = "segment_special_dates"
_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"
# As 3 migrations que montaram a tabela como ela está na produção.
_DE_HOJE = (
    "0233_segment_special_dates",
    "0256_segment_condicao_especial",
    "0257_segment_sku_contem",
)


def _migration(nome: str):
    spec = importlib.util.spec_from_file_location(f"migration_{nome}", _VERSOES / f"{nome}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def criar_tabela_de_hoje(db: AsyncSession, schema: str) -> None:
    """segment_special_dates como na produção hoje: as migrations 0233, 0256 e 0257 rodadas de
    verdade no `schema` (que já tem `segments`), com a naming convention do alembic/env.py (os
    mesmos nomes de chave, FK, índice e CHECKs). A 0256 troca o search_path: volta no fim."""
    conn = await db.connection()
    caminho = (await conn.execute(text("SELECT current_setting('search_path')"))).scalar_one()

    def _rodar(sync_conn) -> None:
        ctx = MigrationContext.configure(sync_conn, opts={"target_metadata": Base.metadata})
        with Operations.context(ctx):
            for nome in _DE_HOJE:
                mod = _migration(nome)
                mod.SCHEMA = schema
                mod.upgrade()

    await conn.run_sync(_rodar)
    await conn.execute(text("SELECT set_config('search_path', :c, false)"), {"c": caminho})
    await db.commit()


async def _apagar_tabela(db: AsyncSession) -> None:
    await db.rollback()
    await db.execute(text(f'DROP TABLE IF EXISTS "{TEST_SCHEMA}".{TABELA}'))
    await db.commit()


async def _condicao_do_segmento(db: AsyncSession, segment_id, **campos) -> None:
    """Uma Condição Especial do segmento gravada como a aba Segmentos gravava."""
    cols = {"segment_id": segment_id, **campos}
    await db.execute(
        text(
            f'INSERT INTO "{TEST_SCHEMA}".{TABELA} ({", ".join(cols)})'
            f" VALUES ({', '.join(':' + c for c in cols)})"
        ),
        cols,
    )
    await db.commit()


async def _linhas_da_tabela(db: AsyncSession, segment_id) -> int:
    r = await db.execute(
        text(f'SELECT count(*) FROM "{TEST_SCHEMA}".{TABELA} WHERE segment_id = :s'),
        {"s": segment_id},
    )
    return r.scalar_one()


# ============================================================ o que saiu (sem banco)


def test_sem_modelo_campo_rotas_robo_e_ramo_do_segmento():
    assert not hasattr(models, "SegmentSpecialDate")
    assert "SegmentSpecialDate" not in models.__all__
    assert all(t.name != TABELA for t in Base.metadata.tables.values())
    assert "special_dates" not in Segment.__mapper__.relationships
    assert "special_dates" not in SegmentOut.model_fields
    assert "special_dates" not in SegmentTreeNode.model_fields
    assert not [r.path for r in fastapi_app.routes if "special-dates" in getattr(r, "path", "")]
    # O robô de limpeza e o agendamento dele.
    assert importlib.util.find_spec("app.services.condicao_especial") is None
    assert not hasattr(worker, "condicao_especial_gc")
    assert "condicao_especial_gc" not in worker.__all__
    assert "condicao_especial" not in inspect.getsource(worker)
    # A Margem não lê mais a tabela: o selo e a margem baixa são só a Condição de venda.
    for sql in (margens._MARGEM_DATA_ESPECIAL_SQL, margens._ATTENTION_MARGEM_SQL):
        assert TABELA not in sql
        assert "produto_condicoes_especiais" in sql
    assert not hasattr(margens, "_SEGMENTO_DATA_ESPECIAL_SQL")


# ============================================================ GET /api/segments (g)


def _nos(arvore: list[dict]) -> list[dict]:
    out: list[dict] = []
    for n in arvore:
        out.append(n)
        out.extend(_nos(n.get("children") or []))
    return out


@pytest.mark.parametrize("com_tabela", [True, False], ids=["banco_de_hoje", "sem_a_tabela"])
async def test_segmentos_sem_special_dates_e_sem_as_rotas(
    client, db: AsyncSession, make_user, auth_as, com_tabela
):
    auth_as(await make_user(role=UserRole.ADMIN))
    raiz = Segment(name="Mala", slug=f"mala-{uuid.uuid4().hex[:6]}")
    db.add(raiz)
    await db.flush()
    filho = Segment(name="mala bordo", slug=f"bordo-{uuid.uuid4().hex[:6]}", parent_id=raiz.id)
    db.add(filho)
    await db.commit()
    if com_tabela:
        await criar_tabela_de_hoje(db, TEST_SCHEMA)
    try:
        if com_tabela:
            # As 7 categorias de hoje têm condição; esta, uma de cada jeito.
            await _condicao_do_segmento(
                db, filho.id, date_start=date(2026, 11, 1), date_end=date(2026, 11, 10)
            )
            await _condicao_do_segmento(db, filho.id, nome_contem="M3", min_margin=Decimal("-0.15"))
        for rota in ("/api/segments", "/api/segments/tree"):
            r = await client.get(rota)
            assert r.status_code == 200, r.text
            nos = _nos(r.json())
            assert {str(raiz.id), str(filho.id)} <= {n["id"] for n in nos}
            assert all("special_dates" not in n for n in nos)
        # As rotas da Condição Especial saíram: a tela antiga que ainda chamar recebe 404.
        r = await client.post(f"/api/segments/{filho.id}/special-dates", json={"nome_contem": "M3"})
        assert r.status_code in (404, 405), r.text
        r = await client.delete(f"/api/segments/{filho.id}/special-dates/{uuid.uuid4()}")
        assert r.status_code in (404, 405), r.text
        if com_tabela:
            assert await _linhas_da_tabela(db, filho.id) == 2  # nada foi gravado nem apagado
    finally:
        await _apagar_tabela(db)


# ============================================================ Categoria de venda (h)


@pytest.mark.parametrize("com_tabela", [True, False], ids=["banco_de_hoje", "sem_a_tabela"])
async def test_criar_e_excluir_categoria_pelas_duas_lixeiras(
    client, db: AsyncSession, make_user, auth_as, com_tabela
):
    """Antes da migration (tabela no banco, com condição na categoria) e depois dela (sem a
    tabela): criar e excluir pela lixeira de Categoria de venda e por DELETE /api/segments/{id}
    não dá erro. Com a tabela, a FK do banco (ON DELETE CASCADE) leva a condição junto, como
    antes."""
    auth_as(await make_user(role=UserRole.ADMIN))
    raiz = Segment(name="Eletro", slug="eletro", sort_order=2)
    db.add(raiz)
    await db.flush()
    cc = CentroCusto(nome="Eletro", segment_id=raiz.id, fixo=True)
    db.add(cc)
    for i, nome in enumerate(["1", "2", "3"]):
        db.add(Segment(parent_id=raiz.id, name=nome, slug=f"eletro-{i}", sort_order=i))
    await db.commit()
    if com_tabela:
        await criar_tabela_de_hoje(db, TEST_SCHEMA)
    try:
        # Pela lixeira de Cadastros › Cadastros › Categoria de venda.
        r = await client.post(
            "/api/produto-cadastros/categorias-venda",
            json={"centro_custo_id": str(cc.id), "nome": "M499 lixeira"},
        )
        assert r.status_code == 201, r.text
        nova = uuid.UUID(r.json()["id"])
        if com_tabela:
            await _condicao_do_segmento(
                db, nova, date_start=date(2026, 11, 1), date_end=date(2026, 11, 10)
            )
        r = await client.delete(f"/api/produto-cadastros/categorias-venda/{nova}")
        assert r.status_code == 204, r.text

        # Por DELETE /api/segments/{id} (a última do centro).
        r = await client.post(
            "/api/segments", json={"name": "M499 segmento", "parent_id": str(raiz.id)}
        )
        assert r.status_code == 201, r.text
        assert "special_dates" not in r.json()
        outra = uuid.UUID(r.json()["id"])
        if com_tabela:
            await _condicao_do_segmento(db, outra, sku_contem="a001")
        r = await client.delete(f"/api/segments/{outra}")
        assert r.status_code == 204, r.text

        vivos = await db.execute(
            text("SELECT id FROM segments WHERE id IN (:a, :b)"), {"a": nova, "b": outra}
        )
        assert vivos.all() == []
        if com_tabela:
            assert await _linhas_da_tabela(db, nova) == 0
            assert await _linhas_da_tabela(db, outra) == 0
    finally:
        await _apagar_tabela(db)


# ============================================================ Margem (c), (d), (f)


def _margem_permissions() -> dict:
    return {"margem": {"view": True, "edit": True, "delete": False}}


# pedido → margem oficial; todos em 05/09/2026 (Em aberto, Amazon), categoria com mínima 15%. A
# Condição de venda é a do produto vendido (sku-<pedido>, como o _seed_pedido do robô grava).
# M-506 (05/12/2026): a mínima de 15% é a da conta (categoria marcada + conta com Margem mínima
# 15,00, ajudante `categoria_de_venda` do conftest); a categoria sem conta não tem mínima e o item
# ficaria preso por isso (sem_conta), inclusive o 749007.
_PEDIDOS = {
    "749001": -0.20,  # Condição de venda SEM piso, vigente → libera
    "749002": 0.10,  # piso 10%, margem 10% → libera
    "749003": 0.12,  # piso 10%, margem 12% → libera
    "749004": 0.08,  # piso 10%, margem 8% → segue a mínima (15%): margem baixa
    "749005": 0.08,  # sem Condição de venda → margem baixa
    "749006": 0.08,  # Condição de venda vencida (01–03/09) → margem baixa
    "749007": 0.20,  # sem condição, acima da mínima → aprovado, sem selo
}
_LIBERADOS = {"749001", "749002", "749003"}
_MARGEM_BAIXA = {"749004", "749005", "749006"}


@pytest.mark.parametrize("com_tabela", [True, False], ids=["banco_de_hoje", "sem_a_tabela"])
async def test_so_a_condicao_de_venda_do_produto_decide(
    client, db: AsyncSession, make_user, auth_as, categoria_de_venda, com_tabela
):
    """Com a tabela no banco e condições do segmento que antes aprovavam TODOS estes pedidos
    (período na raiz, SKU na categoria), o resultado é o mesmo de sem a tabela: só a Condição de
    venda do produto decide — na tela, no filtro, no Excel e no robô que segura."""
    auth_as(await make_user(role=UserRole.ADMIN, permissions=_margem_permissions()))
    cat = await categoria_de_venda(minima_pct="15.00", centro="Celular", categoria="Regular")
    setembro = {"pedido_de": date(2026, 9, 1), "pedido_ate": date(2026, 9, 10)}
    db.add_all(
        [
            ProdutoCondicaoEspecial(sku_base="sku-749001", **setembro),
            *(
                ProdutoCondicaoEspecial(sku_base=f"sku-{p}", piso=Decimal("0.10"), **setembro)
                for p in ("749002", "749003", "749004")
            ),
            ProdutoCondicaoEspecial(
                sku_base="sku-749006", pedido_de=date(2026, 9, 1), pedido_ate=date(2026, 9, 3)
            ),
        ]
    )
    await db.commit()
    bling_ids = {}
    for i, (pedido, margem) in enumerate(_PEDIDOS.items()):
        bling_ids[pedido] = 7490010 + i
        await _seed_pedido(
            db,
            pedido=pedido,
            bling_id=bling_ids[pedido],
            margem=margem,
            minima=0.15,
            data=datetime(2026, 9, 5, 15, tzinfo=UTC),
            categoria=cat,
        )
    if com_tabela:
        await criar_tabela_de_hoje(db, TEST_SCHEMA)
    try:
        if com_tabela:
            await _condicao_do_segmento(
                db, cat.centro_id, date_start=date(2026, 9, 1), date_end=date(2026, 9, 30)
            )
            await _condicao_do_segmento(
                db, cat.categoria_id, sku_contem="sku-", min_margin=Decimal("-1")
            )

        r = await client.get("/api/margens/marketplace?situacao=all&limit=500")
        assert r.status_code == 200, r.text
        linhas = {
            it["pedido_bling"]: it for it in r.json()["items"] if it["pedido_bling"] in _PEDIDOS
        }
        assert set(linhas) == set(_PEDIDOS)
        assert {p for p, it in linhas.items() if it["attention_margem"]} == _MARGEM_BAIXA
        assert {p for p, it in linhas.items() if it["data_especial"]} == _LIBERADOS
        assert {p for p, it in linhas.items() if it["status"] == "Pendente"} == _MARGEM_BAIXA

        # Filtro "margem baixa" da tela e o Excel.
        r = await client.get(
            "/api/margens/marketplace?situacao=all&attention_type=margem&status=Pendente"
        )
        assert r.status_code == 200, r.text
        assert {it["pedido_bling"] for it in r.json()["items"]} == _MARGEM_BAIXA
        r = await client.get("/api/margens/marketplace/export.xlsx?situacao=all")
        assert r.status_code == 200, r.text
        assert r.content[:2] == b"PK"

        # Robô que segura: só os de margem baixa.
        fake = FakeBling()
        res = await margem_auto_hold.run(db, client=fake, hoje=date(2026, 9, 5))
        assert (res["held"], res["failed"]) == (3, 0)
        assert sorted(fake.situacao_calls) == sorted((bling_ids[p], 83955) for p in _MARGEM_BAIXA)
    finally:
        await _apagar_tabela(db)


# ============================================================ Sistema › Histórico


async def test_historico_continua_com_o_nome_da_categoria(db: AsyncSession):
    """Sem o modelo SegmentSpecialDate, o Histórico de segment_special_dates continua com o nome
    da categoria, e não o id: no campo Segmento de todos os registros (montado na hora de mostrar)
    e no Item dos gravados entre este código e a migration 0572 (exclusão de categoria)."""
    from types import SimpleNamespace

    from app.historico import leitura

    seg = Segment(name="Celular", slug=f"celular-{uuid.uuid4().hex[:6]}")
    db.add(seg)
    await db.commit()
    s = str(seg.id)
    rid = str(uuid.uuid4())
    linha = {"id": rid, "segment_id": s, "date_start": "2026-11-01", "date_end": "2026-11-10"}
    ident = {"id": rid, "segment_id": s}
    alt = SimpleNamespace(
        tabela=TABELA,
        operacao="D",
        ident=ident,
        rotulo=None,
        registro_id=rid,
        antes=linha,
        depois=None,
    )
    assert leitura.ITEM_FKS[TABELA] == ("segment_id",)
    assert leitura.fks(TABELA)["segment_id"].name == "segments"
    fk_nomes = await leitura.nomes_de_fk(db, [alt])
    assert fk_nomes[("segments", s)] == "Celular"
    assert leitura.item(alt, fk_nomes) == "Celular"
    campo = next(c for c in leitura.campos(alt, fk_nomes) if c["campo"] == "segment_id")
    assert (campo["nome"], campo["antes"], campo["depois"]) == ("Segmento", "Celular", None)
