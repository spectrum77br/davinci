"""Cadastros › Contas, M-676 (Harry 09/12/2026) — a Restrição por centro de custo.

Cobre (a regra do faturamento fica em test_nf_auto_enfileirar.py, `*_m676`):
- o PATCH da conta grava `restricao_centros` (minúsculo, sem repetir, na ordem Celular, Eletro,
  Mala; vazio = null) e recusa centro fora da lista; o GET da tela devolve o campo;
- a coluna Exceções saiu da lista de colunas por grupo (as exceções vivem na janela da Restrição);
- a 0598 sobe igual ao modelo e marca, nas contas com UF, os centros da própria conta (a coluna
  Tipo: conta de preço "kit" pela FK ou pelo nome; "site" pelos tipos manuais), só Celular, Eletro
  e Mala; conta sem UF fica null; desce e sobe de novo.
Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.models import Base, StoreInfo, UserRole
from app.services import acesso_colunas

pytestmark = pytest.mark.asyncio

URL = "/api/pricing/store-info"


async def test_patch_grava_os_centros_normalizados(client, db, make_user, auth_as):
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    conta = StoreInfo(user_id=admin.id, platform="ml", account_name="atlas", uf_restrictions=["RS"])
    db.add(conta)
    await db.commit()
    r = await client.patch(
        f"{URL}/{conta.id}", json={"restricao_centros": ["Eletro", "celular", "eletro"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["restricao_centros"] == ["celular", "eletro"]
    assert r.json()["uf_restrictions"] == ["RS"], "a UF não muda"
    r = await client.patch(f"{URL}/{conta.id}", json={"restricao_centros": []})
    assert r.status_code == 200, r.text
    assert r.json()["restricao_centros"] is None
    r = await client.patch(f"{URL}/{conta.id}", json={"restricao_centros": ["insumos"]})
    assert r.status_code == 422, r.text
    r = await client.patch(f"{URL}/{conta.id}", json={"restricao_centros": ["mala", "celular"]})
    assert r.json()["restricao_centros"] == ["celular", "mala"]
    lista = (await client.get(URL)).json()
    linhas = lista if isinstance(lista, list) else lista.get("items", lista.get("rows", []))
    assert [c["restricao_centros"] for c in linhas if c["id"] == str(conta.id)] == [
        ["celular", "mala"]
    ]


def test_coluna_excecoes_saiu_da_lista_de_colunas():
    chaves = [
        c.chave
        for t in acesso_colunas.__dict__.values()
        if isinstance(t, acesso_colunas.Tabela)
        for c in t.colunas
    ]
    assert "excecoes" not in chaves
    assert "uf_restrictions" in chaves


# ================================================================ migration 0598

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0598", _VERSOES / "0598_store_info_restricao_centros.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _coluna(db, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, udt_name, is_nullable, column_default"
                    " FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'store_info' AND column_name = 'restricao_centros'"
                ),
                {"s": schema},
            )
        ).all()
    ]


async def _passo(db, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0598_sobe_com_a_carga_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0598_store_info_restricao_centros",
        "0597_centros_custo_compras",
    )
    modelo = Base.metadata.schema
    r = f"{modelo}_m0598"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    for ddl in (
        f'CREATE TABLE "{r}".segments (id int PRIMARY KEY, parent_id int, slug text)',
        f'CREATE TABLE "{r}".store_info (id int PRIMARY KEY, platform varchar(64) NOT NULL, '
        "account_name text, uf_restrictions text[], manual_departments text[])",
        f'CREATE TABLE "{r}".pricing_accounts (id int PRIMARY KEY, name text, platform text, '
        "store_info_id int, segment_id int, canal text)",
        f"INSERT INTO \"{r}\".segments VALUES (1, NULL, 'celular'), (2, NULL, 'eletro'), "
        "(3, NULL, 'mala'), (4, NULL, 'catalogo'), (5, 1, 'filho')",
        # atlas: pelo nome (com sufixo); injox: pela FK; site: tipos manuais; nexus: sem UF
        f"INSERT INTO \"{r}\".store_info VALUES (10, 'ml', 'atlas', '{{RS}}', NULL), "
        "(11, 'shopee', 'injox', '{RJ}', NULL), (12, 'site', 'loja', '{SP}', '{mala,outro}'), "
        "(13, 'amazon', 'nexus', NULL, NULL), (14, 'ml', 'sem conta', '{RS}', NULL), "
        "(15, 'ml', 'atl', '{RS}', NULL)",
        f'INSERT INTO "{r}".pricing_accounts VALUES '
        "(1, 'atlas', 'mercadolivre', NULL, 1, 'kit'), "
        "(2, 'Atlas classico', 'mercadolivre', NULL, 2, 'kit'), "
        "(3, 'atlas', 'mercadolivre', NULL, 4, 'kit'), "
        "(4, 'atlas', 'mercadolivre', NULL, 3, 'catalogo'), "
        "(5, 'qualquer', 'shopee', 11, 2, 'kit'), (6, 'nexus', 'amazon', NULL, 1, 'kit'), "
        "(7, 'atlas', 'mercadolivre', NULL, 5, 'kit')",
    ):
        await db.execute(text(ddl))
    await db.commit()
    mod.SCHEMA = r

    async def linhas():
        return (
            await db.execute(
                text(f'SELECT id, restricao_centros FROM "{r}".store_info ORDER BY id')
            )
        ).all()

    esperado = [
        (
            10,
            ["celular", "eletro"],
        ),  # nome igual e "atlas classico"; catalogo, canal catalogo e filho fora
        (11, ["eletro"]),  # pela FK
        (12, ["mala"]),  # site: os tipos manuais, só os três centros
        (13, None),  # sem UF: fica null
        (14, None),  # UF sem conta de preço: nenhum centro
        (15, None),  # "atl" não casa com "atlas" (só nome igual ou seguido de espaço)
    ]
    try:
        await _passo(db, mod, "upgrade")
        feito = await _coluna(db, r)
        assert len(feito) == 1
        assert feito == await _coluna(db, modelo)
        assert await linhas() == esperado
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, r) == []
        await _passo(db, mod, "upgrade")
        assert await linhas() == esperado
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
