"""M-1037 (17/12/2026): saem as telas Produtos e Anúncios, o Organizar e as colunas vazias.

- a migration 0693 apaga `organizar_ocultos`, `organizar_previas` e `products.observation2/3` e
  `last_imported_at`; o downgrade traz tudo de volta, vazio;
- as rotas que só a tela usava saem (e o Gerentão e o Histórico não citam mais nenhuma);
- o que fica: GET /api/products e /{id}, o CRUD do produto, os vínculos, o /api/listing-requests.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi.routing import APIRoute
from sqlalchemy import text

from app.historico import nomes
from app.main import app
from app.models import Base, Product
from app.services import gerente_rotas

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0693_produtos_organizar_colunas_vazias.py"

SAIRAM = {
    ("GET", "/api/products/departamentos"),
    ("POST", "/api/products/bulk-segment"),
    ("POST", "/api/product-links/remover-mortos"),
    ("GET", "/api/products/preview/bling"),
    ("POST", "/api/products/import/bling"),
    ("POST", "/api/products/import/csv"),
    ("GET", "/api/listings"),
    ("GET", "/api/listings/{listing_id}"),
    ("PATCH", "/api/listings/{listing_id}"),
    ("DELETE", "/api/listings/{listing_id}"),
    ("POST", "/api/listings/import"),
    ("GET", "/api/sync/active"),
    ("POST", "/api/sync/product/{product_id}"),
    ("GET", "/api/anuncio/lookup"),
    ("POST", "/api/anuncio/sync"),
    ("POST", "/api/sync/product/{product_id}/reload-links"),
    ("POST", "/api/produtos/atualizar"),
    ("GET", "/api/produtos/organizar/previa"),
    ("GET", "/api/produtos/organizar/itens"),
    ("POST", "/api/produtos/organizar/aplicar"),
    ("POST", "/api/produtos/organizar/reexibir"),
}
FICAM = {
    ("GET", "/api/products"),
    ("GET", "/api/products/{product_id}"),
    ("POST", "/api/products"),
    ("PATCH", "/api/products/{product_id}"),
    ("DELETE", "/api/products/{product_id}"),
    ("POST", "/api/products/bulk-delete"),
    ("GET", "/api/product-links"),
    ("DELETE", "/api/product-links/{link_id}"),
    ("POST", "/api/product-links/bulk-delete"),
    ("GET", "/api/listing-requests"),
    ("POST", "/api/jobs/sync-all"),
    ("POST", "/api/sync/reset-lock"),
    ("GET", "/api/sync-logs"),
}


def _rotas() -> set[tuple[str, str]]:
    """Todas as rotas montadas (o FastAPI novo guarda o roteador incluído em `original_router`)."""

    def _todas(rotas):
        for r in rotas:
            if isinstance(r, APIRoute):
                yield r
            elif hasattr(r, "original_router"):
                yield from _todas(r.original_router.routes)

    return {(m, r.path) for r in _todas(app.routes) for m in r.methods}


def _carregar(schema: str):
    spec = importlib.util.spec_from_file_location("migration_0693", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = schema
    return mod


async def _rodar(db, passo: str) -> None:
    mod = _carregar(Base.metadata.schema)

    def _executar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    conn = await db.connection()
    await conn.run_sync(_executar)
    await db.commit()


async def _colunas(db) -> set[str]:
    r = await db.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = :s AND table_name = 'products'"
        ),
        {"s": Base.metadata.schema},
    )
    return set(r.scalars().all())


async def _tabelas(db) -> set[str]:
    r = await db.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = :s AND table_name LIKE 'organizar%'"
        ),
        {"s": Base.metadata.schema},
    )
    return set(r.scalars().all())


def test_uma_head_so_e_a_0693_na_corrente():
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1
    rev = roteiro.get_revision("0693_produtos_organizar_colunas_vazias")
    assert rev.down_revision == "0687_pedidos_manutencao"


def test_o_model_nao_tem_mais_o_que_saiu():
    import app.models as modelos

    colunas = set(Product.__table__.columns.keys())
    assert not colunas & {"observation2", "observation3", "last_imported_at"}
    assert "organizar_ocultos" not in Base.metadata.tables
    assert "organizar_previas" not in Base.metadata.tables
    assert not hasattr(modelos, "OrganizarOculto")
    # A Tabela de Preços continua com as dela.
    assert {"observation2", "observation3"} <= set(
        Base.metadata.tables[f"{Base.metadata.schema}.pricing_accounts"].columns.keys()
    )


@pytest.mark.asyncio
async def test_migration_apaga_e_o_downgrade_traz_vazio(db):
    antes = await _colunas(db)
    assert not antes & {"observation2", "observation3", "last_imported_at"}
    assert await _tabelas(db) == set()
    await db.rollback()
    await _rodar(db, "downgrade")
    try:
        assert {"observation2", "observation3", "last_imported_at"} <= await _colunas(db)
        assert await _tabelas(db) == {"organizar_ocultos", "organizar_previas"}
        n = (
            await db.execute(
                text(f'SELECT count(*) FROM "{Base.metadata.schema}".organizar_ocultos')  # noqa: S608
            )
        ).scalar_one()
        assert n == 0
    finally:
        await db.rollback()
        await _rodar(db, "upgrade")
    assert await _colunas(db) == antes
    assert await _tabelas(db) == set()


def test_as_rotas_da_tela_sairam_e_as_outras_ficam():
    rotas = _rotas()
    assert not SAIRAM & rotas, sorted(SAIRAM & rotas)
    assert FICAM <= rotas, sorted(FICAM - rotas)


def test_gerentao_e_historico_nao_citam_rota_que_saiu():
    citadas = {
        tuple(k.split(" ", 1))
        for lista in (
            gerente_rotas.BLOQUEADAS,
            gerente_rotas.CUIDADOS,
            gerente_rotas.LEITURAS_QUE_GRAVAM,
            gerente_rotas.CONFERIDAS,
            gerente_rotas.SO_CONSULTA,
        )
        for k in lista
    }
    assert not SAIRAM & citadas
    assert not SAIRAM & set(nomes.ACOES)


@pytest.mark.asyncio
async def test_criar_produto_com_os_campos_antigos_no_corpo(client, make_user, auth_as):
    """Um corpo antigo com observation2/3 continua aceito: os campos são ignorados."""
    u = await make_user(permissions={"produtos": {"view": True, "edit": True}})
    auth_as(u)
    r = await client.post(
        "/api/products",
        json={"sku": "m1037.sp", "name": "Teste", "observation2": "x", "observation3": "y"},
    )
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["sku"] == "m1037.sp"
    assert not {"observation2", "observation3", "last_imported_at"} & set(corpo)
