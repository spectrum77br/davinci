# ruff: noqa: S608 — o schema é o do teste (conftest), não do usuário.
"""M-1005 (17/12/2026, Prévia 177, Fase 1, item 1): o código de vínculo próprio de cada conta.

A migração 0683 dá um número único (800000000000001 em diante, numa sequência que nunca volta) a
TODAS as contas de Cadastros › Contas, sem mexer em `bling_store_id` nem no `updated_at`; a conta
nova ganha o número ao nascer; nenhuma rota devolve a coluna e o PATCH não a grava. Só dados falsos.
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import StoreInfo, UserRole
from app.models.base import Base
from app.models.pricing import CODIGO_VINCULO_PRIMEIRO, CODIGO_VINCULO_ULTIMO

pytestmark = pytest.mark.asyncio

ARQUIVO_0683 = Path(__file__).parents[1] / "alembic/versions/0683_store_info_codigo_vinculo.py"
ANTES = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _carregar(arquivo: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _rodar(db: AsyncSession, mod, passo: str) -> None:
    def rodar(conexao):
        with Operations.context(MigrationContext.configure(conexao)):
            getattr(mod, passo)()

    await (await db.connection()).run_sync(rodar)
    await db.commit()


def _tabela() -> str:
    return f'"{Base.metadata.schema}".store_info'


async def _coluna(db: AsyncSession) -> list[tuple]:
    return (
        await db.execute(
            text(
                "SELECT data_type, is_nullable, column_default FROM information_schema.columns"
                " WHERE table_schema = :s AND table_name = 'store_info'"
                " AND column_name = 'codigo_vinculo'"
            ),
            {"s": Base.metadata.schema},
        )
    ).all()


async def _unica(db: AsyncSession) -> list[str]:
    return list(
        (
            await db.execute(
                text(
                    "SELECT conname FROM pg_constraint WHERE conrelid = CAST(:t AS regclass)"
                    " AND contype = 'u' AND conname = 'uq_store_info_codigo_vinculo'"
                ),
                {"t": _tabela()},
            )
        ).scalars()
    )


async def _contas(db: AsyncSession) -> dict[str, tuple]:
    rows = await db.execute(
        text(
            f"SELECT account_name, codigo_vinculo, bling_store_id, updated_at FROM {_tabela()}"
            " ORDER BY account_name"
        )
    )
    return {r[0]: tuple(r[1:]) for r in rows}


async def test_migration_0683_da_numero_a_todas_as_contas_sobe_desce_e_sobe(db, make_user):
    mod = _carregar(ARQUIVO_0683, "m0683")
    assert (mod.revision, mod.down_revision) == (
        "0683_store_info_codigo_vinculo",
        "0697_devolucao_sem_troca_sku",
    )
    assert (mod.PRIMEIRO, mod.ULTIMO) == (CODIGO_VINCULO_PRIMEIRO, CODIGO_VINCULO_ULTIMO)
    mod.SCHEMA = Base.metadata.schema
    do_model = await _coluna(db)
    assert len(do_model) == 1 and do_model[0][:2] == ("bigint", "NO")
    assert "store_info_codigo_vinculo_seq" in do_model[0][2]
    dono = await make_user()

    # O gatilho do updated_at da produção (0012): uma UPDATE na tabela trocaria o updated_at.
    await db.execute(
        text(
            f'CREATE FUNCTION "{Base.metadata.schema}".m1005_updated_at() RETURNS trigger'
            " LANGUAGE plpgsql AS $$ BEGIN NEW.updated_at := now(); RETURN NEW; END $$"
        )
    )
    await db.execute(
        text(
            f"CREATE TRIGGER m1005_updated_at BEFORE UPDATE ON {_tabela()}"
            f' FOR EACH ROW EXECUTE FUNCTION "{Base.metadata.schema}".m1005_updated_at()'
        )
    )
    await db.commit()

    # Antes da 0683: contas com e sem código, uma arquivada; o updated_at de dias atrás.
    await _rodar(db, mod, "downgrade")
    try:
        assert await _coluna(db) == [] and await _unica(db) == []
        for nome, codigo, arquivada in (
            ("poofy", "206354372", None),
            ("atlas", None, None),
            ("antiga", None, ANTES),
        ):
            await db.execute(
                text(
                    f"INSERT INTO {_tabela()} (id, user_id, platform, account_name,"
                    " bling_store_id, archived_at, created_at, updated_at)"
                    " VALUES (gen_random_uuid(), :u, 'ml', :n, :c, :a, :t, :t)"
                ),
                {"u": dono.id, "n": nome, "c": codigo, "a": arquivada, "t": ANTES},
            )
        await db.commit()
    finally:
        await _rodar(db, mod, "upgrade")

    # Sobe: o mesmo do model; toda conta tem número único na faixa; nada mais mudou.
    assert await _coluna(db) == do_model and await _unica(db) == ["uq_store_info_codigo_vinculo"]
    contas = await _contas(db)
    numeros = [c[0] for c in contas.values()]
    assert len(set(numeros)) == 3
    assert all(CODIGO_VINCULO_PRIMEIRO <= n <= CODIGO_VINCULO_ULTIMO for n in numeros)
    assert {nome: c[1:] for nome, c in contas.items()} == {
        "antiga": (None, ANTES),
        "atlas": (None, ANTES),
        "poofy": ("206354372", ANTES),
    }, "bling_store_id e updated_at como estavam"

    # Desce e sobe de novo: os números de antes nunca voltam (a sequência fica).
    await _rodar(db, mod, "downgrade")
    try:
        assert await _coluna(db) == []
        assert await db.scalar(
            text("SELECT to_regclass(:s) IS NOT NULL"),
            {"s": f'"{Base.metadata.schema}".store_info_codigo_vinculo_seq'},
        ), "a sequência fica no downgrade"
    finally:
        await _rodar(db, mod, "upgrade")
    assert await _coluna(db) == do_model
    de_novo = await _contas(db)
    assert len({c[0] for c in de_novo.values()}) == 3
    assert min(c[0] for c in de_novo.values()) > max(numeros), "nenhum número dado de novo"
    assert {nome: c[1:] for nome, c in de_novo.items()} == {
        nome: c[1:] for nome, c in contas.items()
    }

    await db.execute(text(f"DROP TRIGGER m1005_updated_at ON {_tabela()}"))
    await db.execute(text(f'DROP FUNCTION "{Base.metadata.schema}".m1005_updated_at()'))
    await db.commit()

    # A conta nova (pela ORM, como a rota) ganha o seu, maior que todos.
    nova = StoreInfo(user_id=dono.id, platform="shopee", account_name="nova")
    db.add(nova)
    await db.commit()
    assert nova.codigo_vinculo > max(c[0] for c in de_novo.values())
    # O banco recusa número repetido.
    with pytest.raises(Exception, match="uq_store_info_codigo_vinculo"):
        await db.execute(
            text(
                f"INSERT INTO {_tabela()} (id, user_id, platform, account_name, codigo_vinculo)"
                " VALUES (gen_random_uuid(), :u, 'ml', 'dupla', :c)"
            ),
            {"u": dono.id, "c": nova.codigo_vinculo},
        )
    await db.rollback()


async def test_a_conta_nova_ganha_numero_e_nenhuma_rota_mostra_ou_grava(
    db: AsyncSession, make_user, auth_as, client
):
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    r = await client.post(
        "/api/pricing/store-info",
        json={"platform": "mercadolivre", "account_name": "teste", "bling_store_id": None},
    )
    assert r.status_code == 201, r.text
    criada = r.json()
    assert "codigo_vinculo" not in criada
    numero = await db.scalar(
        select(StoreInfo.codigo_vinculo).where(StoreInfo.account_name == "teste")
    )
    assert CODIGO_VINCULO_PRIMEIRO <= numero <= CODIGO_VINCULO_ULTIMO
    r = await client.get("/api/pricing/store-info")
    assert r.status_code == 200
    assert [c for c in r.json() if "codigo_vinculo" in c] == []
    assert str(numero) not in r.text
    # O PATCH ignora o campo (não é dele) e o bling_store_id fica sem o número.
    r = await client.patch(
        f"/api/pricing/store-info/{criada['id']}",
        json={"codigo_vinculo": 1, "observation": "x"},
    )
    assert r.status_code == 200, r.text
    assert "codigo_vinculo" not in r.json() and r.json()["bling_store_id"] is None
    db.expire_all()
    linha = (
        await db.execute(
            select(StoreInfo.codigo_vinculo, StoreInfo.bling_store_id).where(
                StoreInfo.account_name == "teste"
            )
        )
    ).one()
    assert tuple(linha) == (numero, None)


async def test_o_numero_nao_entra_no_historico_ao_criar_nem_ao_apagar(
    db: AsyncSession, make_user, client
):
    """O Sistema › Histórico grava a linha inteira da conta criada e da apagada: sem o número."""
    from app.config import get_settings
    from app.models import HistoricoAlteracao
    from app.security.jwt import issue_session_token

    admin = await make_user(role=UserRole.ADMIN)
    token, _, _ = issue_session_token(sub=admin.open_id, role=admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    r = await client.post(
        "/api/pricing/store-info",
        json={"platform": "mercadolivre", "account_name": "historico-m1005"},
    )
    assert r.status_code == 201, r.text
    numero = await db.scalar(
        select(StoreInfo.codigo_vinculo).where(StoreInfo.account_name == "historico-m1005")
    )
    r = await client.delete(f"/api/pricing/store-info/{r.json()['id']}")
    assert r.status_code == 204, r.text
    linhas = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "store_info")
                .order_by(HistoricoAlteracao.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    assert [x.operacao for x in linhas] == ["I", "D"]
    assert linhas[0].depois["account_name"] == "historico-m1005", "a criação entrou"
    for x in linhas:
        assert "codigo_vinculo" not in (x.antes or {}) and "codigo_vinculo" not in (x.depois or {})
        assert str(numero) not in repr((x.antes, x.depois))
