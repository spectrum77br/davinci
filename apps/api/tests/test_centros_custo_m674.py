"""Cadastros › Centro de custo, M-674 (Harry 09/12/2026) — a caixinha "Compras".

Cobre:
- a lista manda `compras`: Celular, Eletro e Mala sempre marcados (mesmo com a coluna falsa), os
  outros com o que está gravado (Insumos começa desligado);
- marcar e desmarcar (só administrador; o servidor recusa os outros) grava só a marca e devolve o
  centro inteiro — não cria raiz nem mexe na caixinha Vendas;
- os fixos não desmarcam (409 `centro_fixo_compras`, a frase da tela);
- a 0597 sobe igual ao modelo (verdadeira nos fixos), desce e sobe de novo.
Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from app.models import Base, CentroCusto, Segment, UserRole

pytestmark = pytest.mark.asyncio

ROTA = "/api/centros-custo"
MSG_FIXO = "Celular, Eletro e Mala ficam sempre na tela Compras."


@pytest.fixture
async def base(db):
    """Celular, Mala e Eletro (fixos, com raiz) e Insumos (novo, sem raiz), como na produção."""
    raizes = {
        nome: Segment(name=nome, slug=nome.lower(), sort_order=i)
        for i, nome in enumerate(("Celular", "Mala", "Eletro"))
    }
    db.add_all(raizes.values())
    await db.flush()
    ccs = {
        n: CentroCusto(nome=n, segment_id=raizes[n].id, fixo=True, tabela_precos=True, compras=True)
        for n in ("Celular", "Eletro", "Mala")
    }
    ccs["Insumos"] = CentroCusto(nome="Insumos")
    db.add_all(ccs.values())
    await db.commit()
    return {"raiz": raizes, "cc": ccs}


async def _centro(db, centro_id) -> CentroCusto:
    return (
        await db.execute(
            select(CentroCusto)
            .where(CentroCusto.id == centro_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _compras(client, centro_id, valor: bool = True):
    return await client.patch(f"{ROTA}/{centro_id}/compras", json={"compras": valor})


async def test_lista_manda_compras_e_os_fixos_vem_marcados(client, db, make_user, auth_as, base):
    # Fixo com a coluna falsa (antes da 0597): continua marcado.
    base["cc"]["Mala"].compras = False
    await db.commit()
    auth_as(await make_user(permissions={"cadastro_produtos": {"view": True}}))
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert [(c["nome"], c["compras"], c["tabela_precos"]) for c in r.json()] == [
        ("Celular", True, True),
        ("Eletro", True, True),
        ("Mala", True, True),
        ("Insumos", False, False),
    ]


async def test_admin_marca_e_desmarca_so_a_marca(client, db, make_user, auth_as, base):
    auth_as(await make_user(role=UserRole.ADMIN))
    insumos = base["cc"]["Insumos"]
    r = await _compras(client, insumos.id, True)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["nome"], out["compras"], out["tabela_precos"], out["segment_id"]) == (
        "Insumos",
        True,
        False,
        None,
    ), "devolve o centro inteiro; não cria raiz nem marca Vendas"
    assert (await _centro(db, insumos.id)).compras is True
    raizes = (await db.execute(select(Segment).where(Segment.parent_id.is_(None)))).scalars()
    assert sorted(s.name for s in raizes) == ["Celular", "Eletro", "Mala"]
    # Marcar de novo não muda nada; desmarcar volta.
    assert (await _compras(client, insumos.id, True)).json()["compras"] is True
    r = await _compras(client, insumos.id, False)
    assert r.status_code == 200, r.text
    assert r.json()["compras"] is False
    assert (await _centro(db, insumos.id)).compras is False
    # A lista mostra o que ficou gravado.
    lista = {c["nome"]: c["compras"] for c in (await client.get(ROTA)).json()}
    assert lista == {"Celular": True, "Eletro": True, "Mala": True, "Insumos": False}


async def test_so_administrador_marca_ou_desmarca(client, db, make_user, auth_as, base):
    insumos = base["cc"]["Insumos"]
    auth_as(await make_user(permissions={"cadastro_produtos": {"view": True, "edit": True}}))
    for valor in (True, False):
        r = await _compras(client, insumos.id, valor)
        assert r.status_code == 403, r.text
    assert (await _centro(db, insumos.id)).compras is False


async def test_fixos_ficam_marcados(client, db, make_user, auth_as, base):
    auth_as(await make_user(role=UserRole.ADMIN))
    for nome in ("Celular", "Eletro", "Mala"):
        cc = base["cc"][nome]
        r = await _compras(client, cc.id, False)
        assert r.status_code == 409, nome
        assert r.json()["detail"] == {"code": "centro_fixo_compras", "mensagem": MSG_FIXO}
        assert (await _centro(db, cc.id)).compras is True
        r = await _compras(client, cc.id, True)
        assert r.status_code == 200
        assert r.json()["compras"] is True


async def test_centro_que_nao_existe(client, make_user, auth_as, base):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await _compras(client, "00000000-0000-0000-0000-000000000000", True)
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "centro_nao_encontrado"


# ================================================================ migration 0597

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0597", _VERSOES / "0597_centros_custo_compras.py"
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
                    " AND table_name = 'centros_custo' AND column_name = 'compras'"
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


async def test_migration_0597_sobe_igual_ao_modelo_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0597_centros_custo_compras",
        "0596_financeiro_estoque_flex",
    )
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0597"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".centros_custo (id uuid PRIMARY KEY, nome varchar(60) '
            "NOT NULL, segment_id uuid, fixo boolean NOT NULL DEFAULT false)"
        )
    )
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".centros_custo (id, nome, segment_id, fixo) VALUES '
            "(gen_random_uuid(), 'Celular', gen_random_uuid(), true), "
            "(gen_random_uuid(), 'Mala', gen_random_uuid(), true), "
            "(gen_random_uuid(), 'Insumos', NULL, false)"
        )
    )
    await db.commit()
    mod.SCHEMA = rascunho

    async def linhas():
        return (
            await db.execute(
                text(f'SELECT nome, compras FROM "{rascunho}".centros_custo ORDER BY nome')
            )
        ).all()

    try:
        await _passo(db, mod, "upgrade")
        feito = await _coluna(db, rascunho)
        assert len(feito) == 1
        assert feito == await _coluna(db, modelo)
        assert await linhas() == [("Celular", True), ("Insumos", False), ("Mala", True)]
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, rascunho) == []
        await _passo(db, mod, "upgrade")
        assert await _coluna(db, rascunho) == feito
        assert await linhas() == [("Celular", True), ("Insumos", False), ("Mala", True)]
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
