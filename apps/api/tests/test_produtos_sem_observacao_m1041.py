"""M-1041 (17/12/2026): sai a coluna products.observation (vazia em 2.801 de 2.801 produtos).

- a migration 0694 (filha da 0693) apaga a coluna; o downgrade traz de volta, vazia;
- ninguém mais grava nela: criar produto, a leitura do Bling, o robô de sincronização, a criação
  automática pelo Bling e o Copiar linha;
- um corpo antigo com "observation" continua aceito (o campo é ignorado);
- a "observation" das Contas e da Tabela de Preços fica.
"""

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text

from app.models import Base, Product
from app.schemas.products import ProductCreate, ProductOut, ProductPatch

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0694_produtos_sem_observacao.py"


def _carregar(schema: str):
    spec = importlib.util.spec_from_file_location("migration_0694", _MIGRATION)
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


async def _colunas(db, tabela: str = "products") -> set[str]:
    r = await db.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = :s AND table_name = :t"
        ),
        {"s": Base.metadata.schema, "t": tabela},
    )
    return set(r.scalars().all())


def test_uma_head_so_e_a_0694_filha_da_0693():
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1
    rev = roteiro.get_revision("0694_produtos_sem_observacao")
    assert rev.down_revision == "0693_produtos_organizar_colunas_vazias"


def test_o_model_e_os_schemas_nao_tem_mais_a_observacao():
    assert "observation" not in Product.__table__.columns.keys()
    for schema in (ProductOut, ProductCreate, ProductPatch):
        assert "observation" not in schema.model_fields, schema.__name__
    # As das outras tabelas ficam: Tabela de Preços e Contas.
    precos = Base.metadata.tables[f"{Base.metadata.schema}.pricing_accounts"].columns.keys()
    assert {"observation", "observation2", "observation3"} <= set(precos)
    contas = Base.metadata.tables[f"{Base.metadata.schema}.store_info"].columns.keys()
    assert "observation" in contas


@pytest.mark.asyncio
async def test_migration_apaga_e_o_downgrade_traz_vazia(db, make_user):
    u = await make_user()
    db.add(Product(user_id=u.id, sku="m1041.mig", name="Teste", stock=0, min_stock=0))
    await db.commit()
    antes = await _colunas(db)
    assert "observation" not in antes
    await db.rollback()
    await _rodar(db, "downgrade")
    try:
        assert "observation" in await _colunas(db)
        cheias = (
            await db.execute(
                text(
                    f'SELECT count(*) FROM "{Base.metadata.schema}".products '  # noqa: S608
                    "WHERE observation IS NOT NULL"
                )
            )
        ).scalar_one()
        assert cheias == 0
    finally:
        await db.rollback()
        await _rodar(db, "upgrade")
    assert await _colunas(db) == antes
    # As "observation" das outras tabelas não foram tocadas.
    assert "observation" in await _colunas(db, "store_info")
    assert {"observation", "observation2", "observation3"} <= await _colunas(db, "pricing_accounts")


@pytest.mark.asyncio
async def test_criar_produto_com_observacao_no_corpo_e_ignorado(client, db, make_user, auth_as):
    u = await make_user(permissions={"produtos": {"view": True, "edit": True}})
    auth_as(u)
    r = await client.post(
        "/api/products",
        json={"sku": "m1041.obs", "name": "Teste", "observation": "texto antigo"},
    )
    assert r.status_code == 201, r.text
    assert "observation" not in r.json()
    p = (await db.execute(select(Product).where(Product.sku == "m1041.obs"))).scalar_one()
    # PATCH com a chave antiga também passa (ignorada).
    r = await client.patch(f"/api/products/{p.id}", json={"observation": "x", "name": "Novo"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Novo"
    assert "observation" not in r.json()


def test_leitura_do_bling_nao_devolve_mais_a_observacao():
    from app.services.marketplaces.bling import parse_bling_product

    p = parse_bling_product(
        {"id": 123, "codigo": "m1041.b", "nome": "Teste", "observacoes": "nota do Bling"}
    )
    assert "observation" not in p
    assert p["sku"] == "m1041.b"
    assert "nota do Bling" not in {str(v) for v in p.values()}


def test_sincronizacao_criacao_e_copiar_nao_gravam_a_observacao():
    from app.services import bling_product_create, produto_copiar_linha
    from app.services.sync_orchestrator import SyncOrchestrator

    assert "observation" not in inspect.getsource(SyncOrchestrator)
    assert "observation" not in inspect.getsource(bling_product_create)
    assert "observation" not in inspect.getsource(produto_copiar_linha.foto)
    assert "observation" not in inspect.getsource(produto_copiar_linha.reaproveitar)
