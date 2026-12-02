"""Conta com mais de um tipo de Impressão (migration 0544, 02/12/2026).

Pedido do dono: "tem lugar que faz agência, correios e flex". A conta ganha tipos ADICIONAIS
(`store_info_impressao`); o PRINCIPAL (`store_info.nf_impressao_id`) segue sendo o único que o
robô da NF e a coluna Envio leem. Aqui: a rota de Contas grava e devolve os adicionais sem tocar
no principal, e a migration cria o tipo Flex e preenche cada conta ativa pelos pedidos reais, com
a mesma leitura de `envio_modo.modo_da_plataforma`.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NfImpressao, StoreInfo, StoreInfoImpressao, User, UserRole, UserStatus
from app.models.base import Base
from app.services import envio_modo

PERM = {"lojas_info": {"view": True, "edit": True, "delete": True}}


@pytest_asyncio.fixture
async def dono(db: AsyncSession) -> User:
    email = f"imp-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
        permissions=PERM,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def cadastro(db: AsyncSession, dono: User) -> dict[str, uuid.UUID]:
    tipos = {
        nome: NfImpressao(tipo=nome, sort_order=ordem)
        for ordem, nome in enumerate(("agencia", "correios", "proprio", "flex"), start=1)
    }
    db.add_all(tipos.values())
    await db.flush()
    conta = StoreInfo(
        user_id=dono.id,
        platform="ml",
        account_name="atlas",
        nf_impressao_id=tipos["agencia"].id,
    )
    db.add(conta)
    await db.commit()
    return {"conta": conta.id, **{nome: t.id for nome, t in tipos.items()}}


async def _conta_na_lista(client: AsyncClient, conta: uuid.UUID) -> dict:
    r = await client.get("/api/pricing/store-info")
    assert r.status_code == 200, r.text
    return next(x for x in r.json() if x["id"] == str(conta))


@pytest.mark.asyncio
async def test_a_conta_guarda_tipos_adicionais_e_o_principal_nao_muda(
    client: AsyncClient,
    db: AsyncSession,
    dono: User,
    cadastro: dict[str, uuid.UUID],
    auth_as: Callable[[User | None], None],
):
    auth_as(dono)
    c = cadastro
    url = f"/api/pricing/store-info/{c['conta']}"

    # sem nada marcado, a lista vem vazia
    assert (await _conta_na_lista(client, c["conta"]))["nf_impressao_extra_ids"] == []

    # marca Flex e Correios (fora de ordem, repetido e com o próprio principal no meio)
    r = await client.patch(
        url,
        json={
            "nf_impressao_extra_ids": [
                str(c["flex"]),
                str(c["agencia"]),
                str(c["correios"]),
                str(c["flex"]),
            ]
        },
    )
    assert r.status_code == 200, r.text
    # na ordem do cadastro, sem o principal e sem repetir
    assert r.json()["nf_impressao_extra_ids"] == [str(c["correios"]), str(c["flex"])]
    assert r.json()["nf_impressao_id"] == str(c["agencia"])
    na_lista = await _conta_na_lista(client, c["conta"])
    assert na_lista["nf_impressao_extra_ids"] == [str(c["correios"]), str(c["flex"])]
    assert na_lista["nf_impressao_id"] == str(c["agencia"])

    # mexer em outro campo não apaga os adicionais
    r = await client.patch(url, json={"observation": "teste"})
    assert r.status_code == 200, r.text
    assert r.json()["nf_impressao_extra_ids"] == [str(c["correios"]), str(c["flex"])]

    # o tipo que vira principal deixa de ser adicional
    r = await client.patch(url, json={"nf_impressao_id": str(c["correios"])})
    assert r.status_code == 200, r.text
    assert r.json()["nf_impressao_id"] == str(c["correios"])
    assert r.json()["nf_impressao_extra_ids"] == [str(c["flex"])]

    # tipo que não existe: recusa e nada muda
    r = await client.patch(
        url, json={"nf_impressao_extra_ids": [str(c["proprio"]), str(uuid.uuid4())]}
    )
    assert r.status_code == 404, r.text
    assert r.json()["detail"]["code"] == "nf_impressao_not_found"
    assert (await _conta_na_lista(client, c["conta"]))["nf_impressao_extra_ids"] == [str(c["flex"])]

    # lista vazia limpa
    r = await client.patch(url, json={"nf_impressao_extra_ids": []})
    assert r.status_code == 200, r.text
    assert r.json()["nf_impressao_extra_ids"] == []
    assert r.json()["nf_impressao_id"] == str(c["correios"])
    sobrou = (
        await db.execute(
            select(StoreInfoImpressao).where(StoreInfoImpressao.store_info_id == c["conta"])
        )
    ).all()
    assert sobrou == []


@pytest.mark.asyncio
async def test_apagar_o_tipo_no_cadastro_tira_ele_das_contas(
    client: AsyncClient,
    dono: User,
    cadastro: dict[str, uuid.UUID],
    auth_as: Callable[[User | None], None],
):
    auth_as(dono)
    c = cadastro
    r = await client.patch(
        f"/api/pricing/store-info/{c['conta']}",
        json={"nf_impressao_extra_ids": [str(c["flex"]), str(c["proprio"])]},
    )
    assert r.status_code == 200, r.text
    r = await client.delete(f"/api/nf-cadastro/impressoes/{c['flex']}")
    assert r.status_code == 204, r.text
    na_lista = await _conta_na_lista(client, c["conta"])
    assert na_lista["nf_impressao_extra_ids"] == [str(c["proprio"])]
    assert na_lista["nf_impressao_id"] == str(c["agencia"])


# --- migration 0544 ------------------------------------------------------------------------

_MIGRATION = (
    Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0544_store_info_impressao.py"
)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0544", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (conta, plataforma, envio_tipo, envio_flex, amazon_canal, dias atrás)
_CASOS = [
    ("ml", "Mercado Livre", "self_service", None, None, 3),
    ("ml", "Mercado Livre", "xd_drop_off", None, None, 3),
    ("ml", "Mercado Livre", "drop_off", None, None, 40),
    ("ml", "Mercado Livre", "cross_docking", None, None, 3),
    ("ml", "Mercado Livre", None, None, None, 3),
    ("shopee", "Shopee", "90022 · Entrega Direta", True, None, 5),
    ("shopee", "Shopee", "90006 · Correios", False, None, 5),
    ("shopee", "Shopee", "91003 · Shopee Xpress", False, None, 5),
    ("shopee", "Shopee", "", None, None, 5),
    ("amazon", "Amazon", None, None, "proprio", 10),
    ("amazon", "Amazon", None, None, "dba", 10),
    ("tiktok", "TikTok", None, None, None, 2),
    ("sem_principal", "Mercado Livre", "xd_drop_off", None, None, 2),
    ("arquivada", "Mercado Livre", "self_service", None, None, 2),
    ("antiga", "Mercado Livre", "self_service", None, None, 120),
]
_SEM_PRINCIPAL = {"sem_principal"}
_FORA = {"arquivada", "antiga"}  # conta arquivada; caso de mais de 90 dias
# Contas a que a PLATAFORMA respondeu que têm Flex (`flex_conta`), com ou sem pedido Flex:
# pelo vínculo da integração, e uma antiga só pelo nome e pela plataforma.
_FLEX_LIBERADO = {"tiktok": "vinculo", "antiga": "nome", "arquivada": "vinculo"}
_FLEX_NEGADO = {"amazon": "vinculo"}


def _esperado() -> set[tuple[str, str]]:
    """O que a leitura do Python (`modo_da_plataforma`) dá para os mesmos casos."""
    pares: set[tuple[str, str]] = set()
    for conta, plataforma, tipo, flex, canal, _dias in _CASOS:
        if conta in _FORA:
            continue
        modo, _ = envio_modo.modo_da_plataforma(
            plataforma, envio_tipo=tipo, envio_flex=flex, amazon_canal=canal
        )
        principal = None if conta in _SEM_PRINCIPAL else envio_modo.AGENCIA
        if modo in {*envio_modo.DO_CADASTRO, envio_modo.FLEX} and modo != principal:
            pares.add((conta, modo))
    return pares


@pytest.mark.asyncio
async def test_0544_cria_o_flex_e_preenche_as_contas_pelos_pedidos(db: AsyncSession):
    mod = _carregar()
    assert mod.revision == "0544_store_info_impressao"
    assert mod.down_revision == "0543_usuario_tema"

    modelo = Base.metadata.schema
    r = f"{modelo}_m0544"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    # as tabelas como eram antes da 0544 (só o que a migration lê)
    for ddl in (
        f'CREATE TABLE "{r}".nf_impressao (id uuid PRIMARY KEY, tipo text NOT NULL, '
        "observacao text, usa_etiqueta boolean NOT NULL DEFAULT false, "
        "usa_declaracao boolean NOT NULL DEFAULT false, usa_nota boolean NOT NULL DEFAULT false, "
        "sort_order integer NOT NULL DEFAULT 0)",
        f'CREATE TABLE "{r}".integrations (id uuid PRIMARY KEY, name text, platform text)',
        f'CREATE TABLE "{r}".flex_conta (integration_id uuid PRIMARY KEY, flex_ativo boolean)',
        f'CREATE TABLE "{r}".store_info (id uuid PRIMARY KEY, nome text, account_name text, '
        "platform text, integration_id uuid, bling_store_id text, "
        f'archived_at timestamptz, nf_impressao_id uuid REFERENCES "{r}".nf_impressao(id))',
        f'CREATE TABLE "{r}".bling_orders (numero text, loja text)',
        f'CREATE TABLE "{r}".logistica (pedido_bling text, plataforma text, envio_tipo text, '
        "envio_flex boolean, amazon_canal text, created_at timestamptz NOT NULL)",
    ):
        await db.execute(text(ddl))
    for ordem, tipo in enumerate(("agencia", "correios", "proprio"), start=1):
        await db.execute(
            text(
                f'INSERT INTO "{r}".nf_impressao (id, tipo, sort_order) '
                "VALUES (gen_random_uuid(), :t, :o)"
            ),
            {"t": tipo, "o": ordem},
        )
    contas = sorted({c[0] for c in _CASOS})
    for i, conta in enumerate(contas):
        await db.execute(
            text(
                f'INSERT INTO "{r}".store_info (id, nome, bling_store_id, archived_at, '
                "nf_impressao_id) VALUES (gen_random_uuid(), :n, :loja, "
                "CASE WHEN :arq THEN now() END, "
                f'CASE WHEN :semp THEN NULL ELSE (SELECT id FROM "{r}".nf_impressao '
                "WHERE tipo = 'agencia') END)"
            ),
            {
                "n": conta,
                "loja": str(900 + i),
                "arq": conta == "arquivada",
                "semp": conta in _SEM_PRINCIPAL,
            },
        )
    for conta, como in {**_FLEX_LIBERADO, **_FLEX_NEGADO}.items():
        integ = uuid.uuid4()
        # a integração de nome: escrita diferente da conta (caixa e espaço), como em produção
        await db.execute(
            text(f'INSERT INTO "{r}".integrations (id, name, platform) VALUES (:i, :n, :p)'),
            {"i": integ, "n": f" {conta.upper()}", "p": "ML"},
        )
        await db.execute(
            text(f'INSERT INTO "{r}".flex_conta (integration_id, flex_ativo) VALUES (:i, :f)'),
            {"i": integ, "f": conta in _FLEX_LIBERADO},
        )
        await db.execute(
            text(
                f"UPDATE \"{r}\".store_info SET account_name = :n, platform = 'ml', "
                "integration_id = :i WHERE nome = :n"
            ),
            {"n": conta, "i": integ if como == "vinculo" else None},
        )
    for n, (conta, plataforma, tipo, flex, canal, dias) in enumerate(_CASOS):
        numero = str(500000 + n)
        # duas linhas por pedido (uma por item), como em bling_orders
        for _ in range(2):
            await db.execute(
                text(f'INSERT INTO "{r}".bling_orders (numero, loja) VALUES (:n, :l)'),
                {"n": numero, "l": str(900 + contas.index(conta))},
            )
        await db.execute(
            text(
                f'INSERT INTO "{r}".logistica (pedido_bling, plataforma, envio_tipo, '
                "envio_flex, amazon_canal, created_at) VALUES (:n, :p, :t, :f, :c, "
                "now() - make_interval(days => :d))"
            ),
            {"n": numero, "p": plataforma, "t": tipo, "f": flex, "c": canal, "d": dias},
        )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    async def _pares() -> set[tuple[str, str]]:
        linhas = await db.execute(
            text(
                f'SELECT s.nome, i.tipo FROM "{r}".store_info_impressao x '
                f'JOIN "{r}".store_info s ON s.id = x.store_info_id '
                f'JOIN "{r}".nf_impressao i ON i.id = x.nf_impressao_id'
            )
        )
        return {tuple(linha) for linha in linhas.all()}

    mod.SCHEMA = r
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()

        # o tipo Flex entrou uma vez, sem nada marcado, depois dos três
        flex = (
            await db.execute(
                text(
                    "SELECT usa_etiqueta, usa_declaracao, usa_nota, sort_order, observacao "
                    f"FROM \"{r}\".nf_impressao WHERE tipo = 'flex'"
                )
            )
        ).all()
        assert [tuple(f)[:4] for f in flex] == [(False, False, False, 4)]
        assert flex[0][4] == mod.FLEX_OBSERVACAO

        # cada conta ativa ficou com os modos dos pedidos dela, menos o principal
        dos_pedidos = _esperado()
        assert dos_pedidos == {
            ("ml", "flex"),
            ("ml", "correios"),
            ("shopee", "flex"),
            ("shopee", "correios"),
            ("amazon", "proprio"),
            ("sem_principal", "agencia"),
        }
        # e com o Flex onde a plataforma disse que a conta tem, mesmo sem pedido Flex (a conta
        # do caso antigo entra por aqui; a arquivada e a que a plataforma negou, não)
        do_flex = {("tiktok", "flex"), ("antiga", "flex")}
        assert await _pares() == dos_pedidos | do_flex
        # o principal de ninguém mudou
        principais = (
            await db.execute(
                text(
                    f'SELECT s.nome, i.tipo FROM "{r}".store_info s '
                    f'LEFT JOIN "{r}".nf_impressao i ON i.id = s.nf_impressao_id'
                )
            )
        ).all()
        assert {tuple(p) for p in principais} == {
            (c, None if c in _SEM_PRINCIPAL else "agencia") for c in contas
        }

        # rodar o Flex de novo não cria outro
        await db.execute(text(mod.sql_flex()), {"obs": mod.FLEX_OBSERVACAO})
        await db.commit()
        quantos = await db.execute(
            text(f"SELECT count(*) FROM \"{r}\".nf_impressao WHERE tipo = 'flex'")
        )
        assert quantos.scalar_one() == 1

        # a tabela é igual à do model
        async def _colunas(schema: str) -> list[tuple]:
            linhas = await db.execute(
                text(
                    "SELECT column_name, udt_name, is_nullable FROM information_schema.columns "
                    "WHERE table_schema = :s AND table_name = 'store_info_impressao' "
                    "ORDER BY column_name"
                ),
                {"s": schema},
            )
            return [tuple(linha) for linha in linhas.all()]

        assert await _colunas(r) == await _colunas(modelo)
        assert len(await _colunas(r)) == 3

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert await _colunas(r) == []
        # o downgrade deixa a linha do Flex
        quantos = await db.execute(
            text(f"SELECT count(*) FROM \"{r}\".nf_impressao WHERE tipo = 'flex'")
        )
        assert quantos.scalar_one() == 1
    finally:
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
