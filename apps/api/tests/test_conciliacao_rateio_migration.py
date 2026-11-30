"""A 0534 cria o rateio de despesa da Conciliação igual ao model (tarefa 14, 19/11/2026).

O conftest monta o schema de teste pelo `create_all` do model, nunca pela migration.
Aqui a migration roda de verdade num schema rascunho (com `integrations`,
`conciliacao_movimentos` e `conciliacao_pedidos` mínimos, os alvos das FKs) e o
catálogo das três tabelas novas — colunas, constraints e índices, inclusive os
PARCIAIS — tem de sair igual ao do model. Depois, com dados: os CHECKs, o índice único
da linha ativa, as FKs (SET NULL na linha e no pedido, CASCADE no rateio e na loja) e o
downgrade COM dados (as linhas "rateado" voltam como estavam — o dia fechado da que
volta sem dono reabre —, a parte volta ao Sobrou e à margem do pedido, e as tabelas e a
coluna saem); sobe de novo e desce de novo.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import Base
from app.models.conciliacao import CRITERIOS_RATEIO

_MIGRATION = (
    Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0534_conciliacao_rateio.py"
)
TABELAS = ("conciliacao_rateios", "conciliacao_rateio_origens", "conciliacao_rateio_partes")


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0534", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db, schema: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT table_name, column_name, udt_name, character_maximum_length, "
                "numeric_precision, numeric_scale, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = ANY(:t) "
                "ORDER BY table_name, column_name"
            ),
            {"s": schema, "t": list(TABELAS)},
        )
    ).all()
    constraints = (
        await db.execute(
            text(
                "SELECT cl.relname, co.conname, co.contype::text, pg_get_constraintdef(co.oid) "
                "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = ANY(:t) ORDER BY cl.relname, co.conname"
            ),
            {"s": schema, "t": list(TABELAS)},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT tablename, indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = ANY(:t) ORDER BY tablename, indexname"
            ),
            {"s": schema, "t": list(TABELAS)},
        )
    ).all()
    return {
        "colunas": [tuple(r[:7]) + (limpo(r[7]),) for r in colunas],
        "constraints": [(r[0], r[1], r[2], limpo(r[3])) for r in constraints],
        "indices": [(r[0], r[1], limpo(r[2])) for r in indices],
    }


async def _coluna_rateio(db, schema: str) -> tuple | None:
    return (
        await db.execute(
            text(
                "SELECT udt_name, numeric_precision, numeric_scale, is_nullable "
                "FROM information_schema.columns WHERE table_schema = :s "
                "AND table_name = 'conciliacao_pedidos' AND column_name = 'rateio'"
            ),
            {"s": schema},
        )
    ).first()


@pytest.mark.asyncio
async def test_0534_cria_igual_ao_model_e_desce_com_dados(db):
    mod = _carregar()
    assert mod.revision == "0534_conciliacao_rateio"
    assert mod.down_revision == "0533_produto_ean"
    assert mod.CRITERIOS == CRITERIOS_RATEIO
    assert mod.TABELAS == TABELAS

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0534"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".integrations (id uuid PRIMARY KEY)'))
    # o que o downgrade lê e devolve nas linhas e nos dias (o resto da tabela não importa)
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".conciliacao_movimentos (id uuid PRIMARY KEY,'
            " integration_id uuid, origem varchar(20), tipo varchar(40), data timestamptz,"
            " pedido_bling varchar(20), classificacao varchar(40), vinculado_por varchar(120),"
            " vinculado_em timestamptz)"
        )
    )
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".conciliacao_dias (integration_id uuid, dia date,'
            " fechado_em timestamptz, fechado_por varchar(120), fechado_motivo text,"
            " reaberto_em timestamptz, reaberto_por varchar(120), reaberto_motivo text)"
        )
    )
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".conciliacao_pedidos (id uuid PRIMARY KEY,'
            " situacao varchar(30) NOT NULL DEFAULT 'aguardando', custo numeric(14,2),"
            " sobrou numeric(14,2), margem numeric(10,4))"
        )
    )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        da_migration = await _catalogo(db, rascunho)
        do_model = await _catalogo(db, modelo)
        assert da_migration["colunas"], "a migration não criou as tabelas"
        assert da_migration == do_model
        assert await _coluna_rateio(db, rascunho) == ("numeric", 14, 2, "YES")
        assert await _coluna_rateio(db, rascunho) == await _coluna_rateio(db, modelo)
        indices = {nome: definicao for _t, nome, definicao in da_migration["indices"]}
        unico = indices["uq_conciliacao_rateio_origens_movimento_ativa"]
        assert "UNIQUE" in unico and "WHERE (ativa AND (movimento_id IS NOT NULL))" in unico
        assert "WHERE ativa" in indices["ix_conciliacao_rateio_partes_pedido_ativa"]

        # com dados: loja, linha, pedido, um rateio com a origem e a parte
        loja = "00000000-0000-0000-0000-0000000000a1"
        linha = "00000000-0000-0000-0000-0000000000b1"
        pedido = "00000000-0000-0000-0000-0000000000c1"
        rateio = "00000000-0000-0000-0000-0000000000d1"
        s = f'"{rascunho}"'
        await db.execute(text(f"INSERT INTO {s}.integrations (id) VALUES (:i)"), {"i": loja})
        await db.execute(
            text(f"INSERT INTO {s}.conciliacao_movimentos (id) VALUES (:i)"), {"i": linha}
        )
        await db.execute(
            text(f"INSERT INTO {s}.conciliacao_pedidos (id, sobrou) VALUES (:i, 70)"),
            {"i": pedido},
        )
        await db.execute(
            text(f"UPDATE {s}.conciliacao_pedidos SET rateio = 33.34 WHERE id = :i"),
            {"i": pedido},
        )
        inserir_rateio = text(
            f"INSERT INTO {s}.conciliacao_rateios (id, integration_id, valor_total, criterio,"
            " criado_por) VALUES (:id, :loja, :valor, :criterio, 'cairo sa')"
        )
        await db.execute(
            inserir_rateio,
            {"id": rateio, "loja": loja, "valor": 100, "criterio": "proporcional"},
        )
        inserir_origem = text(
            f"INSERT INTO {s}.conciliacao_rateio_origens (rateio_id, integration_id,"
            " movimento_id, origem, id_externo, valor, ativa)"
            " VALUES (:r, :loja, :m, 'ml_fatura', 'x1', 100, :ativa)"
        )
        await db.execute(inserir_origem, {"r": rateio, "loja": loja, "m": linha, "ativa": True})
        inserir_parte = text(
            f"INSERT INTO {s}.conciliacao_rateio_partes (rateio_id, integration_id,"
            " pedido_bling, pedido_id, base, valor) VALUES (:r, :loja, '301001', :p, 200, :v)"
        )
        await db.execute(inserir_parte, {"r": rateio, "loja": loja, "p": pedido, "v": 33.34})
        await db.commit()
        criado = (
            await db.execute(text(f"SELECT criado_em IS NOT NULL FROM {s}.conciliacao_rateios"))
        ).scalar_one()
        assert criado is True  # criado_em = now() por padrão

        # CHECKs: valor > 0, critério da lista, parte > 0
        for params, nome in (
            ({"valor": 0, "criterio": "iguais"}, "ck_conciliacao_rateios_valor_total_positivo"),
            ({"valor": 10, "criterio": "metade"}, "ck_conciliacao_rateios_criterio"),
        ):
            with pytest.raises(IntegrityError, match=nome):
                await db.execute(
                    inserir_rateio,
                    {"id": "00000000-0000-0000-0000-0000000000d9", "loja": loja, **params},
                )
            await db.rollback()
        with pytest.raises(IntegrityError, match="ck_conciliacao_rateio_partes_valor_positivo"):
            await db.execute(inserir_parte, {"r": rateio, "loja": loja, "p": pedido, "v": 0})
        await db.rollback()
        # uma linha num rateio ativo só; a origem desligada libera
        with pytest.raises(IntegrityError, match="uq_conciliacao_rateio_origens_movimento_ativa"):
            await db.execute(inserir_origem, {"r": rateio, "loja": loja, "m": linha, "ativa": True})
        await db.rollback()
        await db.execute(inserir_origem, {"r": rateio, "loja": loja, "m": linha, "ativa": False})
        await db.commit()

        # FK SET NULL: o robô apaga a linha / o pedido some — o rateio fica (órfão)
        await db.execute(text(f"DELETE FROM {s}.conciliacao_movimentos"))
        await db.execute(text(f"DELETE FROM {s}.conciliacao_pedidos"))
        await db.commit()
        origens = (
            (await db.execute(text(f"SELECT movimento_id FROM {s}.conciliacao_rateio_origens")))
            .scalars()
            .all()
        )
        assert origens == [None, None]
        partes = (
            await db.execute(
                text(f"SELECT pedido_id, pedido_bling FROM {s}.conciliacao_rateio_partes")
            )
        ).all()
        assert [tuple(p) for p in partes] == [(None, "301001")]

        # linhas rateadas na hora do downgrade (o "Desfazer" de todas):
        #  ads   — Product Ads da fatura, era "publicidade" sem dono → volta "publicidade"
        #  sem   — débito do extrato sem dono num dia FECHADO → volta sem dono, o dia reabre
        #  pub   — do extrato, era "publicidade" de uma pessoa, dia fechado → o dia fica
        #  so_f  — "rateado" sem origem ativa, Product Ads → "publicidade"
        #  so_x  — "rateado" sem origem ativa, outro tipo → sem dono
        ids = {
            k: f"00000000-0000-0000-0000-0000000000e{i}"
            for i, k in enumerate(("ads", "sem", "pub", "so_f", "so_x"), start=1)
        }
        antes = datetime(2026, 10, 20, 12, tzinfo=UTC)
        for chave, origem, tipo, dia in (
            ("ads", "ml_fatura", "fatura_publicidade", 6),
            ("sem", "mp_extrato", "outro", 13),
            ("pub", "mp_extrato", "publicidade", 12),
            ("so_f", "ml_fatura", "fatura_publicidade", 7),
            ("so_x", "mp_extrato", "outro", 14),
        ):
            await db.execute(
                text(
                    f"INSERT INTO {s}.conciliacao_movimentos (id, integration_id, origem, tipo,"
                    " data, classificacao, vinculado_por, vinculado_em) VALUES (:i, :loja, :o,"
                    " :t, :d, 'rateado', 'thorfinn', now())"
                ),
                # 12h UTC = 9h em São Paulo: o dia da linha é o mesmo nos dois fusos
                {
                    "i": ids[chave],
                    "loja": loja,
                    "o": origem,
                    "t": tipo,
                    "d": datetime(2026, 10, dia, 12, tzinfo=UTC),
                },
            )
        for chave, anterior, por, em in (
            ("ads", "publicidade", None, None),
            ("sem", None, None, None),
            ("pub", "publicidade", "cairo sa", antes),
        ):
            await db.execute(
                text(
                    f"INSERT INTO {s}.conciliacao_rateio_origens (rateio_id, integration_id,"
                    " movimento_id, valor, classificacao_anterior, vinculado_por_anterior,"
                    " vinculado_em_anterior) VALUES (:r, :loja, :m, 10, :ant, :por, :em)"
                ),
                {"r": rateio, "loja": loja, "m": ids[chave], "ant": anterior, "por": por, "em": em},
            )
        # origem DESFEITA não devolve nada (a linha "so_x" segue a regra do resto)
        await db.execute(
            text(
                f"INSERT INTO {s}.conciliacao_rateio_origens (rateio_id, integration_id,"
                " movimento_id, valor, classificacao_anterior, ativa)"
                " VALUES (:r, :loja, :m, 10, 'ajuste', false)"
            ),
            {"r": rateio, "loja": loja, "m": ids["so_x"]},
        )
        for dia in (date(2026, 10, 12), date(2026, 10, 13)):
            await db.execute(
                text(
                    f"INSERT INTO {s}.conciliacao_dias (integration_id, dia, fechado_em,"
                    " fechado_por) VALUES (:loja, :dia, now(), 'robô')"
                ),
                {"loja": loja, "dia": dia},
            )
        # pedidos com parte na hora do downgrade (revisão de 19/11): a parte volta ao
        # Sobrou e à margem — o que saiu da loja a rodada antiga nunca mais recalcula
        #  fora — saiu da loja: 20 + 50 = 70, margem 70/100
        #  canc — cancelado (custo 0): −50 + 50 = 0, margem nula
        #  agu  — aguardando (Sobrou vazio): continua vazio
        #  teto — custo de centavo: 10.000/0,01 passa do Numeric(10,4) → margem nula, sem
        #         derrubar o downgrade
        #  sem  — sem parte: nada muda
        peds = {
            k: f"00000000-0000-0000-0000-0000000000f{i}"
            for i, k in enumerate(("fora", "canc", "agu", "teto", "sem"), start=1)
        }
        for chave, situacao, custo, sobrou, margem, parte in (
            ("fora", "fora_da_loja", 100, 20, 0.2, 50),
            ("canc", "cancelado", 0, -50, None, 50),
            ("agu", "aguardando", 200, None, None, 50),
            ("teto", "bateu", 0.01, 9950, None, 50),
            ("sem", "bateu", 100, 70, 0.7, None),
        ):
            await db.execute(
                text(
                    f"INSERT INTO {s}.conciliacao_pedidos (id, situacao, custo, sobrou, margem,"
                    " rateio) VALUES (:i, :sit, :custo, :sobrou, :margem, :rateio)"
                ),
                {
                    "i": peds[chave],
                    "sit": situacao,
                    "custo": custo,
                    "sobrou": sobrou,
                    "margem": margem,
                    "rateio": parte,
                },
            )
        await db.commit()

        # downgrade COM dados: as linhas voltam, depois as três tabelas e a coluna saem
        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert (await _catalogo(db, rascunho))["colunas"] == []
        assert await _coluna_rateio(db, rascunho) is None
        pedidos = {
            str(r[0]): (r[1], r[2])
            for r in await db.execute(
                text(f"SELECT id, sobrou, margem FROM {s}.conciliacao_pedidos")
            )
        }
        assert pedidos == {
            peds["fora"]: (Decimal("70.00"), Decimal("0.7000")),
            peds["canc"]: (Decimal("0.00"), None),
            peds["agu"]: (None, None),
            peds["teto"]: (Decimal("10000.00"), None),
            peds["sem"]: (Decimal("70.00"), Decimal("0.7000")),
        }
        linhas = {
            str(r[0]): (r[1], r[2], r[3] is not None)
            for r in await db.execute(
                text(
                    f"SELECT id, classificacao, vinculado_por, vinculado_em"
                    f" FROM {s}.conciliacao_movimentos"
                )
            )
        }
        assert linhas == {
            ids["ads"]: ("publicidade", None, False),
            ids["sem"]: (None, None, False),
            ids["pub"]: ("publicidade", "cairo sa", True),
            ids["so_f"]: ("publicidade", "thorfinn", True),
            ids["so_x"]: (None, "thorfinn", True),
        }
        dias = {
            str(r[0]): (r[1], r[2], r[3])
            for r in await db.execute(
                text(
                    f"SELECT dia, fechado_em IS NOT NULL, reaberto_por, reaberto_motivo"
                    f" FROM {s}.conciliacao_dias"
                )
            )
        }
        assert dias["2026-10-12"] == (True, None, None)
        assert dias["2026-10-13"][:2] == (False, "robô")
        assert "downgrade da 0534" in dias["2026-10-13"][2]

        # sobe de novo; CASCADE: apagar a loja leva o rateio, as origens e as partes
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _catalogo(db, rascunho) == do_model
        await db.execute(
            inserir_rateio, {"id": rateio, "loja": loja, "valor": 5, "criterio": "iguais"}
        )
        await db.execute(inserir_origem, {"r": rateio, "loja": loja, "m": None, "ativa": True})
        await db.execute(inserir_parte, {"r": rateio, "loja": loja, "p": None, "v": 5})
        await db.commit()
        await db.execute(text(f"DELETE FROM {s}.integrations"))
        await db.commit()
        for tabela in TABELAS:
            n = (await db.execute(text(f"SELECT count(*) FROM {s}.{tabela}"))).scalar_one()
            assert n == 0, tabela
        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert (await _catalogo(db, rascunho))["colunas"] == []
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
