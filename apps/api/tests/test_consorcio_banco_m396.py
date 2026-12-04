# ruff: noqa: S608 — o schema rascunho da migration é o do teste (conftest), não do usuário.
"""Consórcio: campo Banco, texto livre (M-396, migration 0559)."""

import importlib.util
from pathlib import Path

import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text

from app.models import Base, FinanceiroConsorcio, UserRole

BASE = "/api/financeiro/consorcio"
_MIGRATION = Path(__file__).resolve().parent.parent / "alembic/versions/0559_consorcio_banco.py"


@pytest_asyncio.fixture(autouse=True)
async def _limpar_consorcio(db):
    await db.execute(delete(FinanceiroConsorcio))
    await db.commit()
    yield
    await db.execute(delete(FinanceiroConsorcio))
    await db.commit()


async def _gravado(db, row_id):
    return (
        await db.execute(
            select(FinanceiroConsorcio.banco).where(FinanceiroConsorcio.id == row_id)
        )
    ).scalar_one()


async def test_post_sem_banco_nasce_vazio_e_a_lista_traz_o_campo(client, make_user, auth_as, db):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.post(BASE, json={"emp": "Kia"})
    assert r.status_code == 201, r.text
    assert r.json()["banco"] is None
    r = await client.post(BASE, json={"emp": "Vita", "banco": "  Bradesco "})
    assert r.json()["banco"] == "Bradesco"
    lista = (await client.get(BASE)).json()
    assert [(x["emp"], x["banco"]) for x in lista] == [("Kia", None), ("Vita", "Bradesco")]


async def test_patch_grava_mantem_e_apaga(client, make_user, auth_as, db):
    auth_as(await make_user(role=UserRole.ADMIN))
    row_id = (await client.post(BASE, json={"emp": "Kia"})).json()["id"]

    r = await client.patch(f"{BASE}/{row_id}", json={"banco": " Itaú Unibanco "})
    assert r.status_code == 200, r.text
    assert r.json()["banco"] == "Itaú Unibanco"
    assert await _gravado(db, row_id) == "Itaú Unibanco"

    # PATCH sem banco não apaga o gravado.
    r = await client.patch(f"{BASE}/{row_id}", json={"nf": "NF 100"})
    assert (r.json()["nf"], r.json()["banco"]) == ("NF 100", "Itaú Unibanco")

    # Vazio, só espaços e null voltam a "sem banco".
    for vazio in ("", "   ", None):
        await client.patch(f"{BASE}/{row_id}", json={"banco": "Caixa"})
        r = await client.patch(f"{BASE}/{row_id}", json={"banco": vazio})
        assert r.status_code == 200, (vazio, r.text)
        assert r.json()["banco"] is None, vazio
        assert await _gravado(db, row_id) is None, vazio


async def test_os_outros_textos_continuam_como_vinham(client, make_user, auth_as, db):
    """nf e obs não passaram a ser aparados: só o banco."""
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.post(BASE, json={"nf": " 12 ", "obs": ""})
    assert (r.json()["nf"], r.json()["obs"]) == (" 12 ", "")


async def test_sem_permissao_de_editar_recusa(client, make_user, auth_as, db):
    auth_as(await make_user(role=UserRole.ADMIN))
    row_id = (await client.post(BASE, json={"banco": "Caixa"})).json()["id"]
    auth_as(await make_user(permissions={"financeiro_consorcio": {"view": True, "edit": False}}))
    assert (await client.get(BASE)).status_code == 200
    r = await client.patch(f"{BASE}/{row_id}", json={"banco": "Itaú"})
    assert r.status_code == 403, r.text
    assert await _gravado(db, row_id) == "Caixa"


async def test_migration_0559_vai_e_volta_sem_preencher_nada(db):
    spec = importlib.util.spec_from_file_location("migration_0559", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    modelo = Base.metadata.schema
    mod.SCHEMA = rascunho = f"{modelo}_m0559"
    tabela = f'"{rascunho}".financeiro_consorcio'

    async def rodar(nome: str) -> None:
        def _f(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(_f)
        await db.commit()

    async def coluna() -> list[tuple]:
        return [
            tuple(r)
            for r in await db.execute(
                text(
                    "SELECT data_type, is_nullable, column_default FROM information_schema.columns "
                    "WHERE table_schema = :s AND column_name = 'banco'"
                ),
                {"s": rascunho},
            )
        ]

    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(f'CREATE TABLE {tabela} (LIKE "{modelo}".financeiro_consorcio INCLUDING DEFAULTS)')
    )
    await db.execute(text(f"ALTER TABLE {tabela} DROP COLUMN banco"))
    await db.execute(
        text(
            f"INSERT INTO {tabela} (id, emp) "
            "SELECT gen_random_uuid(), 'x' FROM generate_series(1, 62)"
        )
    )
    await db.commit()
    try:
        await rodar("upgrade")
        assert await coluna() == [("text", "YES", None)]
        contagem = await db.execute(text(f"SELECT count(*), count(banco) FROM {tabela}"))
        assert contagem.one() == (62, 0)
        await rodar("downgrade")
        assert await coluna() == []
        assert (await db.execute(text(f"SELECT count(*) FROM {tabela}"))).scalar_one() == 62
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
