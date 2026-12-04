"""As migrations 0561 (M-433: TikTok, grupo sem lista fixa e o histórico por dia da Conferência) e
0563 (M-436: a leitura do robô do Mac, uma coleta sem rodada).

O conftest monta o schema de teste pelo `create_all` do model, nunca pela migration. Aqui a 0377, a
0382, a 0561 e a 0563 rodam de verdade num schema rascunho: as tabelas `conferencia_*` têm de sair
iguais às do model, sem mudar conta, rodada nem relatório. A volta para e avisa se houver linha que
a versão de antes não aceita; sem elas, volta exatamente ao que era.
"""

# ruff: noqa: S608
from __future__ import annotations

import uuid

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import sql as hsql
from app.models import Base
from tests.test_conferencia_shopee_migration import _VERSOES, _carregar, _preparar_rascunho

_NA_ORDEM = (
    "0377_conferencia_shopee",
    "0382_conferencia_plataformas",
    "0561_conferencia_dia",
    "0563_conferencia_leitura",
)


async def _catalogo(db: AsyncSession, schema: str) -> dict[str, list[tuple]]:
    """Colunas, restrições e índices das tabelas `conferencia_*`, sem o nome do schema."""
    consultas = {
        "colunas": "SELECT table_name, column_name, udt_name, is_nullable, column_default,"
        " numeric_precision, numeric_scale FROM information_schema.columns"
        " WHERE table_schema = :s AND table_name LIKE 'conferencia\\_%' ORDER BY 1, 2",
        "restricoes": "SELECT cl.relname, co.conname, pg_get_constraintdef(co.oid)"
        " FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid"
        " JOIN pg_namespace n ON n.oid = cl.relnamespace"
        " WHERE n.nspname = :s AND cl.relname LIKE 'conferencia\\_%' ORDER BY 1, 2",
        "indices": "SELECT tablename, indexname, indexdef FROM pg_indexes"
        " WHERE schemaname = :s AND tablename LIKE 'conferencia\\_%' ORDER BY 1, 2",
    }
    return {
        nome: [
            tuple(v.replace(f"{schema}.", "") if isinstance(v, str) else v for v in linha)
            for linha in (await db.execute(text(sql), {"s": schema})).all()
        ]
        for nome, sql in consultas.items()
    }


@pytest.mark.asyncio
async def test_sobe_igual_ao_model_e_desce(db: AsyncSession) -> None:
    modelo = Base.metadata.schema
    r = f"{modelo}_mig0561"
    migrations = {nome: _carregar(_VERSOES / f"{nome}.py") for nome in _NA_ORDEM}
    nova, leitura = migrations["0561_conferencia_dia"], migrations["0563_conferencia_leitura"]
    assert (nova.revision, nova.down_revision) == ("0561_conferencia_dia", "0560_flex_pedido_tag")

    def _rodar(conn, mod, passo: str) -> None:
        ctx = MigrationContext.configure(conn, opts={"target_metadata": Base.metadata})
        with Operations.context(ctx):
            getattr(mod, passo)()

    async def rodar(mod, passo: str) -> None:
        conn = await db.connection()
        await conn.run_sync(_rodar, mod, passo)
        await db.commit()

    async def sql(comando: str, **valores) -> None:
        await db.execute(text(comando), valores)
        await db.commit()

    async def dados() -> list[list[tuple]]:
        return [
            [tuple(x) for x in (await db.execute(text(f'SELECT * FROM "{r}".{t} ORDER BY id')))]
            for t in ("conferencia_shopee_conta", "conferencia_shopee_execucao")
        ]

    await _preparar_rascunho(db, r)
    # O que a volta consulta além das tabelas da Conferência.
    for tabela in ("marketing_accounts", "centros_custo"):
        await sql(f'CREATE TABLE "{r}".{tabela} (LIKE "{modelo}".{tabela} INCLUDING DEFAULTS)')
    try:
        for mod in migrations.values():
            mod.SCHEMA = r
        await rodar(migrations["0377_conferencia_shopee"], "upgrade")
        await rodar(migrations["0382_conferencia_plataformas"], "upgrade")
        await sql(
            f'INSERT INTO "{r}".conferencia_shopee_execucao (plataforma, tipo, origem, semanas,'
            " afiliados_ate, esperar_afiliados_ate, corte, prazo, status, relatorio) VALUES"
            " ('shopee', 'semanal', 'agenda', '[]', '2026-11-28', now(), now(), now(), 'pronto',"
            " '{\"versao\": 1}')"
        )
        antes, contas_e_rodadas = await _catalogo(db, r), await dados()
        assert len(contas_e_rodadas[0]) > 20

        await rodar(nova, "upgrade")
        com_a_0561 = await _catalogo(db, r)
        assert await dados() == contas_e_rodadas

        # ── a 0563, com uma coleta de antes dela ─────────────────────────────
        coleta = f'INSERT INTO "{r}".conferencia_shopee_coleta'
        await sql(
            f"{coleta} (execucao_id, nome, grupo)"
            f" SELECT id, 'Ana', 'mala' FROM \"{r}\".conferencia_shopee_execucao"
        )
        await rodar(leitura, "upgrade")
        assert await _catalogo(db, r) == await _catalogo(db, modelo)
        for campos, valores in (
            ("nome, grupo", "'X', 'mala'"),
            ("nome, grupo, leitura, de", "'X', 'mala', 'diaria', '2026-12-01'"),
            ("nome, grupo, leitura, de, ate", "'X', 'mala', 'x', '2026-12-01', '2026-12-02'"),
        ):
            with pytest.raises(IntegrityError, match="rodada_ou_leitura|coleta_leitura"):
                await sql(f"{coleta} ({campos}) VALUES ({valores})")
            await db.rollback()
        with pytest.raises(IntegrityError, match="rodada_ou_leitura"):
            await sql(f"UPDATE \"{r}\".conferencia_shopee_coleta SET leitura = 'diaria'")
        await db.rollback()
        await sql(
            f"{coleta} (nome, grupo, leitura, de, ate)"
            " VALUES ('X', 'mala', 'diaria', '2026-12-01', '2026-12-02')"
        )
        with pytest.raises(RuntimeError, match=r"não desce: há 1 leitura\(s\)"):
            await rodar(leitura, "downgrade")
        await db.rollback()
        await sql(f'DELETE FROM "{r}".conferencia_shopee_coleta WHERE execucao_id IS NULL')
        await rodar(leitura, "downgrade")
        assert await _catalogo(db, r) == com_a_0561

        # ── a volta para e avisa, uma linha de cada vez ──────────────────────
        conta = contas_e_rodadas[0][0][0]
        raiz_mala, raiz_nova = uuid.uuid4(), uuid.uuid4()
        await sql(
            f'INSERT INTO "{r}".centros_custo (nome, segment_id, fixo) VALUES'
            " ('Mala', :m, true), ('Brinquedos', :n, false)",
            m=raiz_mala, n=raiz_nova,
        )
        dia = (
            f'INSERT INTO "{r}".conferencia_dia'
            " (plataforma, conta_id, dia, centro, canal, lido_em, fonte)"
            " VALUES (:p, :c, '2026-12-02', :centro, 'ads', now(), 'teste')"
        )
        conta_nova = (
            f'INSERT INTO "{r}".conferencia_shopee_conta (plataforma, nome, grupo)'
            " VALUES (:p, 'X', :g)"
        )
        casos = [
            ("conta do TikTok", conta_nova, {"p": "tiktok", "g": "celular"}),
            ("conta com centro de custo novo", conta_nova, {"p": "ml", "g": str(raiz_nova)}),
            (
                "rodada do TikTok",
                f'INSERT INTO "{r}".conferencia_shopee_execucao (plataforma, tipo, origem, semanas,'
                " afiliados_ate, esperar_afiliados_ate, corte, prazo) VALUES"
                " ('tiktok', 'semanal', 'manual', '[]', '2026-11-28', now(), now(), now())",
                {},
            ),
            (
                "conta de Ads do TikTok",
                f'INSERT INTO "{r}".marketing_accounts (id, name, platform, department)'
                " VALUES (gen_random_uuid(), 'X', 'tiktok', 'mala')",
                {},
            ),
            ("dia do TikTok", dia, {"p": "tiktok", "c": conta, "centro": "0"}),
            (
                "dia de centro de custo novo",
                dia,
                {"p": "shopee", "c": conta, "centro": str(raiz_nova)},
            ),
        ]
        for aviso, comando, valores in casos:
            await sql(comando, **valores)
            with pytest.raises(RuntimeError, match=f"não desce.*{aviso}[^;]*: 1\\)"):
                await rodar(nova, "downgrade")
            await db.rollback()
            assert await _catalogo(db, r) == com_a_0561
            for tabela, filtro in (
                ("conferencia_dia", "true"),
                ("conferencia_shopee_conta", "nome = 'X'"),
                ("conferencia_shopee_execucao", "plataforma = 'tiktok'"),
                ("marketing_accounts", "true"),
            ):
                await sql(f'DELETE FROM "{r}".{tabela} WHERE {filtro}')

        # ── sem elas desce (com histórico dos centros de sempre) e sobe de novo ──
        for centro in ("0", "-1", str(raiz_mala)):
            await sql(dia, p="shopee", c=conta, centro=centro)
        await rodar(nova, "downgrade")
        assert await _catalogo(db, r) == antes
        assert await dados() == contas_e_rodadas
        await rodar(nova, "upgrade")
        assert await _catalogo(db, r) == com_a_0561
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


def test_fica_fora_do_historico_de_alteracoes():
    assert hsql.a_cobrir(["conferencia_dia"]) == []
    # Se um worker com o código de antes pôs o gatilho, o novo tira.
    assert hsql.a_descobrir(["conferencia_dia"]) == ["conferencia_dia"]
