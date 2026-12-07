# ruff: noqa: S608 — SQL só com nomes fixos deste teste, num schema rascunho do schema de teste
"""M-537 (06/12/2026): migration 0582 — cópia, view do pedido sem a Margem Mín do segmento e DROP.

Num schema RASCUNHO, com a view REAL (o texto da 0516, que é o da produção em 06/12/2026, criado
pelo próprio módulo da 0516) e quem herda dela como na produção (uma view que lê min_margin e
margin_floor_diff pelo nome, como a vw_conciliacao_margens_marketplace; uma função SQL que lê a view
pelo nome, como a conciliacao_margens_for_bling_id; e a cópia `verificar_margem` com o SELECT v.*):
- (a) a cópia tem TODAS as linhas de segments, com id, parent_id, name e min_margin iguais;
- (b) a view fica com as MESMAS colunas, tipos e ordem; só min_margin e margin_floor_diff mudam,
  sem a categoria e sem a Queima (o valor do produto e o 9% ficam); nada mais lê a coluna;
- (c) a cópia verificar_margem atualiza sem erro (pela view e pela função);
- DROP sem CASCADE: com outra coisa dependendo da coluna, o banco recusa e nada muda;
- a cópia nunca é sobrescrita;
- (h) o downgrade devolve a coluna com os valores e a view com o MESMO texto de antes.
"""

from __future__ import annotations

import importlib.util
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Base
from tests.conftest import TEST_SCHEMA
from tests.test_produto_regras import TAGS_0508, _item

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"
RASCUNHO = f"{TEST_SCHEMA}_m0582"
CAMINHO = f'SET LOCAL search_path TO "{RASCUNHO}", "{TEST_SCHEMA}", public'


def _carregar(nome: str):
    spec = importlib.util.spec_from_file_location(f"migration_{nome[:4]}", _VERSOES / nome)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cabecalho_e_textos():
    mod = _carregar("0582_segments_sem_min_margin.py")
    assert (mod.revision, mod.down_revision) == (
        "0582_segments_sem_min_margin",
        "0586_produto_regras_vendas_queima",
    )
    assert mod.COPIA == "segments_backup_m537_20261206"
    # Texto que não é o esperado: para, nada muda.
    for ruim in ("SELECT 1 AS min_margin", "COALESCE(pr.margem_min, leaf.min_margin, 0.09)"):
        with pytest.raises(RuntimeError):
            mod._sem_a_minima_do_segmento(ruim)
    with pytest.raises(RuntimeError):
        mod._com_a_minima_do_segmento("SELECT 1")


# Segmentos do rascunho, como a produção (raízes sem margem; folhas com e sem): nome, pai, margem.
_SEGMENTOS = [
    ("Celular", None, None),
    ("Regular", "Celular", Decimal("0.18")),
    ("Acessórios", "Celular", Decimal("0.18")),
    ("Eletro", None, None),
    ("airfryer", "Eletro", Decimal("0.25")),
    ("Mala", None, None),
    ("Queima de estoque", "Mala", Decimal("-0.15")),
    ("mala bordo", "Mala", None),
]


async def _montar(db: AsyncSession, m0516) -> dict[str, uuid.UUID]:
    """O rascunho: segments (com min_margin), a lista de tags, produto_regras, as variantes, a
    view da 0516 e quem herda dela. As tabelas de pedido/loja ficam no schema de teste."""
    r = RASCUNHO
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{r}".segments (id uuid PRIMARY KEY, parent_id uuid'
            f' REFERENCES "{r}".segments (id) ON DELETE CASCADE, name varchar(128) NOT NULL,'
            " slug varchar(128) NOT NULL, sort_order int NOT NULL DEFAULT 0,"
            " active boolean NOT NULL DEFAULT true, min_margin numeric(6, 4),"
            " obedece_margem_minima boolean NOT NULL DEFAULT true, duimp_padrao text)"
        )
    )
    ids: dict[str, uuid.UUID] = {}
    for nome, pai, margem in _SEGMENTOS:
        ids[nome] = uuid.uuid4()
        await db.execute(
            text(
                f'INSERT INTO "{r}".segments (id, parent_id, name, slug, min_margin)'
                " VALUES (:id, :pai, :nome, :slug, :m)"
            ),
            {
                "id": ids[nome],
                "pai": ids[pai] if pai else None,
                "nome": nome,
                "slug": nome.lower().replace(" ", "-"),
                "m": margem,
            },
        )
    await db.execute(
        text(
            f'CREATE TABLE "{r}".pricing_product_variant (pricing_product_id uuid NOT NULL,'
            " segment_id uuid, variant_norm text NOT NULL, vlen int NOT NULL)"
        )
    )
    for variante, folha in (("dg019", "Regular"), ("a020", "Acessórios"), ("uaf001", "airfryer")):
        await db.execute(
            text(
                f'INSERT INTO "{r}".pricing_product_variant VALUES'
                " (gen_random_uuid(), :seg, :v, length(:v))"
            ),
            {"seg": ids[folha], "v": variante},
        )
    await db.execute(
        text(
            f'CREATE VIEW "{r}".vw_bling_item_mp_weight AS SELECT bo.id AS'
            " bling_order_item_id, bo.numero, NULL::numeric AS eff_weight"
            f' FROM "{TEST_SCHEMA}".bling_orders bo'
        )
    )
    await db.execute(
        text(f'CREATE TABLE "{r}".produto_cadastro_tipos (id uuid PRIMARY KEY, chave text)')
    )
    await db.execute(
        text(f'CREATE TABLE "{r}".produto_cadastros (tipo_id uuid NOT NULL, nome text)')
    )
    tipo = uuid.uuid4()
    await db.execute(
        text(f"INSERT INTO \"{r}\".produto_cadastro_tipos VALUES (:id, 'tag_envio')"), {"id": tipo}
    )
    for tag in TAGS_0508:
        await db.execute(
            text(f'INSERT INTO "{r}".produto_cadastros VALUES (:t, :n)'), {"t": tipo, "n": tag}
        )
    await db.execute(
        text(
            f'CREATE TABLE "{r}".produto_regras (sku_base text PRIMARY KEY,'
            " margem_min numeric(5, 4))"
        )
    )
    await db.execute(text(f"INSERT INTO \"{r}\".produto_regras VALUES ('dg020', 0.12)"))
    await db.commit()

    # A view de hoje (0516) e quem herda dela, como na produção.
    m0516.SCHEMA = r
    await db.execute(text(CAMINHO))
    await db.execute(text(m0516.view_nova()))
    await db.execute(
        text(
            f'CREATE VIEW "{r}".vw_conciliacao_margens_marketplace AS'
            " SELECT bp.id AS bling_order_item_id, bp.numero AS pedido_bling, bp.bling_id,"
            " bp.item_codigo AS sku, bp.min_margin AS margem_minima,"
            " bp.margin_floor_diff AS bling_margem_vs_minima, bp.margem,"
            " bp.margem - bp.min_margin AS marketplace_margem_vs_minima"
            f' FROM "{r}".vw_bling_pedidos bp'
        )
    )
    # Função SQL que lê a view pelo nome (como a conciliacao_margens_for_bling_id).
    await db.execute(
        text(
            f'CREATE FUNCTION "{r}".conciliacao_margens_for_bling_id(b bigint)'
            f' RETURNS SETOF "{r}".vw_conciliacao_margens_marketplace LANGUAGE sql STABLE AS $f$'
            " SELECT bp.id, bp.numero, bp.bling_id, bp.item_codigo, bp.min_margin,"
            " bp.margin_floor_diff, bp.margem, bp.margem - bp.min_margin"
            f' FROM "{r}".vw_bling_pedidos bp WHERE bp.bling_id = b $f$'
        )
    )
    await db.execute(
        text(
            f'CREATE TABLE "{r}".verificar_margem AS'
            f' SELECT * FROM "{r}".vw_conciliacao_margens_marketplace WITH NO DATA'
        )
    )
    await db.commit()
    return ids


async def _colunas(db: AsyncSession, rel: str) -> list[tuple]:
    rows = await db.execute(
        text(
            "SELECT a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_attribute a"
            " WHERE a.attrelid = CAST(:v AS regclass) AND a.attnum > 0 AND NOT a.attisdropped"
            " ORDER BY a.attnum"
        ),
        {"v": f'"{RASCUNHO}".{rel}'},
    )
    return [tuple(x) for x in rows]


async def _linhas(db: AsyncSession) -> dict[str, dict]:
    rows = await db.execute(text(f'SELECT * FROM "{RASCUNHO}".vw_bling_pedidos ORDER BY id'))
    return {str(r["id"]): dict(r) for r in rows.mappings()}


async def _def(db: AsyncSession) -> str:
    await db.execute(text(CAMINHO))
    d = (
        await db.execute(
            text(f"SELECT pg_get_viewdef('\"{RASCUNHO}\".vw_bling_pedidos'::regclass, true)")
        )
    ).scalar_one()
    return d


async def _segmentos(db: AsyncSession, tabela: str = "segments") -> set[tuple]:
    rows = await db.execute(
        text(f'SELECT id, parent_id, name, min_margin FROM "{RASCUNHO}".{tabela}')
    )
    return {tuple(x) for x in rows}


async def _tem_coluna(db: AsyncSession) -> bool:
    return bool(
        (
            await db.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'segments' AND column_name = 'min_margin'"
                ),
                {"s": RASCUNHO},
            )
        ).scalar_one()
    )


async def _rodar(db: AsyncSession, mod, passo: str) -> None:
    def _passo(conn) -> None:
        ctx = MigrationContext.configure(conn, opts={"target_metadata": Base.metadata})
        with Operations.context(ctx):
            getattr(mod, passo)()

    await db.execute(text(CAMINHO))
    conn = await db.connection()
    await conn.run_sync(_passo)
    await db.commit()


async def _atualizar_copia(db: AsyncSession, bling_ids: list[int]) -> int:
    """Como services/verificar_margem: rebuild pela view (SELECT v.*) e refresh pela função."""
    r = RASCUNHO
    await db.execute(text(f'DELETE FROM "{r}".verificar_margem'))
    n = (
        await db.execute(
            text(
                f'INSERT INTO "{r}".verificar_margem'
                f' SELECT v.* FROM "{r}".vw_conciliacao_margens_marketplace v'
            )
        )
    ).rowcount
    for b in bling_ids:
        await db.execute(text(f'DELETE FROM "{r}".verificar_margem WHERE bling_id = :b'), {"b": b})
        await db.execute(
            text(
                f'INSERT INTO "{r}".verificar_margem'
                f' SELECT * FROM "{r}".conciliacao_margens_for_bling_id(:b)'
            ),
            {"b": b},
        )
    await db.commit()
    return n


async def test_migration_0582_copia_view_drop_e_downgrade(db: AsyncSession):
    m0516 = _carregar("0516_produto_regras_margem_duimp.py")
    mod = _carregar("0582_segments_sem_min_margin.py")
    db.add_all(
        [
            _item("720001", 0, "dg019.ra"),  # Regular (18%) → 9%
            _item("720002", 1, "dg019.sp"),  # pedido com 2 itens
            _item("720002", 2, "a020.sp", 40),  # Acessórios (18%) → 9%
            _item("720003", 0, "z2821"),  # "z": Queima (-15%) → 9%
            _item("720004", 0, "x999"),  # nada: 9% → 9%
            _item("720005", 0, "dg020.sp"),  # produto com 12% (Produtos 2): fica 12%
            _item("720006", 0, "uaf001.110"),  # airfryer (25%) → 9%
        ]
    )
    await db.commit()
    try:
        ids = await _montar(db, m0516)
        mod.SCHEMA = RASCUNHO
        segs_antes = await _segmentos(db)
        assert len(segs_antes) == 8 and sum(1 for s in segs_antes if s[3] is not None) == 4
        colunas_antes = await _colunas(db, "vw_bling_pedidos")
        herdeira_antes = await _colunas(db, "vw_conciliacao_margens_marketplace")
        copia_antes = await _colunas(db, "verificar_margem")
        def_antes = await _def(db)
        antes = await _linhas(db)
        assert len(antes) == 7
        por_sku = {v["item_codigo"]: v for v in antes.values()}
        assert por_sku["dg019.ra"]["min_margin"] == Decimal("0.1800")
        assert por_sku["z2821"]["min_margin"] == Decimal("-0.1500")
        assert por_sku["uaf001.110"]["min_margin"] == Decimal("0.2500")
        assert por_sku["dg020.sp"]["min_margin"] == Decimal("0.1200")
        assert await _atualizar_copia(db, [720001, 720002]) == 7

        # ---------------------------------------------------------------- upgrade
        await _rodar(db, mod, "upgrade")

        # (a) a cópia: todas as linhas, com os valores.
        assert await _segmentos(db, mod.COPIA) == segs_antes
        assert await _colunas(db, mod.COPIA) == [
            ("id", "uuid"),
            ("parent_id", "uuid"),
            ("name", "character varying(128)"),
            ("min_margin", "numeric(6,4)"),
        ]
        # (c) a coluna saiu; o resto de segments ficou.
        assert not await _tem_coluna(db)
        assert (
            await db.execute(text(f'SELECT count(*) FROM "{RASCUNHO}".segments'))
        ).scalar_one() == 8
        # (b) mesmas colunas, tipos e ordem — na view e em quem herda dela.
        assert await _colunas(db, "vw_bling_pedidos") == colunas_antes
        assert await _colunas(db, "vw_conciliacao_margens_marketplace") == herdeira_antes
        def_depois = await _def(db)
        assert "qz" not in def_depois and "leaf.min_margin" not in def_depois
        assert "queima de estoque" not in def_depois.lower()
        assert def_depois.count("COALESCE(pr.margem_min, 0.09)") == 2
        # Linha a linha: só min_margin e margin_floor_diff mudam; o produto (12%) e o 9% ficam.
        depois = await _linhas(db)
        assert set(depois) == set(antes)
        for k, linha in depois.items():
            velha = antes[k]
            for col in linha:
                if col not in ("min_margin", "margin_floor_diff"):
                    assert linha[col] == velha[col], (linha["item_codigo"], col)
            produto = linha["item_codigo"] == "dg020.sp"
            esperado = Decimal("0.1200") if produto else Decimal("0.0900")
            assert linha["min_margin"] == esperado, linha["item_codigo"]
            if linha["margem"] is not None:
                assert linha["margin_floor_diff"] == linha["margem"] - esperado
        # (c) a cópia verificar_margem atualiza sem erro, com as mesmas colunas.
        assert await _atualizar_copia(db, [720001, 720002, 720003]) == 7
        assert await _colunas(db, "verificar_margem") == copia_antes
        minimas = dict(
            (
                await db.execute(
                    text(f'SELECT sku, margem_minima FROM "{RASCUNHO}".verificar_margem')
                )
            ).all()
        )
        assert minimas["dg019.ra"] == Decimal("0.0900") and minimas["dg020.sp"] == Decimal("0.1200")

        # A cópia nunca é sobrescrita: rodar de novo para (e nada muda).
        await db.execute(
            text(f'ALTER TABLE "{RASCUNHO}".segments ADD COLUMN min_margin numeric(6, 4)')
        )
        await db.commit()
        with pytest.raises(DBAPIError, match="já existe"):
            await _rodar(db, mod, "upgrade")
        await db.rollback()
        assert await _tem_coluna(db)
        assert await _def(db) == def_depois
        await db.execute(text(f'ALTER TABLE "{RASCUNHO}".segments DROP COLUMN min_margin'))
        await db.commit()

        # -------------------------------------------------------------- downgrade (h)
        await _rodar(db, mod, "downgrade")
        assert await _tem_coluna(db)
        assert await _segmentos(db) == segs_antes
        assert await _def(db) == def_antes
        assert await _colunas(db, "vw_bling_pedidos") == colunas_antes
        assert await _linhas(db) == antes
        assert await _atualizar_copia(db, [720001]) == 7
        # A cópia fica no banco (e, com ela, subir de novo para até alguém conferir e apagar).
        assert await _segmentos(db, mod.COPIA) == segs_antes
        assert ids["Regular"] in {s[0] for s in segs_antes}
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{RASCUNHO}" CASCADE'))
        await db.commit()


async def test_migration_0582_sem_cascade_recusa_e_nada_muda(db: AsyncSession):
    """Outra coisa no banco ainda lê segments.min_margin: o DROP (sem CASCADE) é recusado e a
    transação inteira volta — sem cópia, a view com o texto de antes, a coluna lá."""
    m0516 = _carregar("0516_produto_regras_margem_duimp.py")
    mod = _carregar("0582_segments_sem_min_margin.py")
    try:
        await _montar(db, m0516)
        mod.SCHEMA = RASCUNHO
        await db.execute(
            text(
                f'CREATE VIEW "{RASCUNHO}".outra_que_le AS'
                f' SELECT id, min_margin FROM "{RASCUNHO}".segments'
            )
        )
        await db.commit()
        def_antes = await _def(db)
        with pytest.raises(DBAPIError):
            await _rodar(db, mod, "upgrade")
        await db.rollback()
        assert await _tem_coluna(db)
        assert await _def(db) == def_antes
        assert (
            await db.execute(text("SELECT to_regclass(:c)"), {"c": f'"{RASCUNHO}".{mod.COPIA}'})
        ).scalar() is None
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{RASCUNHO}" CASCADE'))
        await db.commit()
