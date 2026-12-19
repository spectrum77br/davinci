"""Cadastros › Banco: a tabela `bancos` e as ligações das Contas e do Consórcio (M-438, 0562)."""

# ruff: noqa: S608 — o schema rascunho da migration é o do teste (conftest), não do usuário.
from __future__ import annotations

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import sql as historico_sql
from app.models import Banco, Base, Company, FinanceiroConsorcio, StoreInfo
from tests.cadastro_conta_financeira import ligacoes
from tests.test_conferencia_shopee_migration import _VERSOES, _carregar

CNPJ_A, CNPJ_B = "12345678000195", "98765432000198"


async def _empresas(db: AsyncSession) -> tuple[Company, Company]:
    a = Company(razao_social="Empresa A", apelido="A", cnpj=CNPJ_A)
    b = Company(razao_social="Empresa B", apelido="B", cnpj=CNPJ_B)
    db.add_all([a, b])
    await db.commit()
    return a, b


async def _recusa(db: AsyncSession, trava: str) -> None:
    with pytest.raises(IntegrityError, match=trava):
        await db.commit()
    await db.rollback()


async def test_repetido_so_na_mesma_empresa(db):
    a, b = await _empresas(db)
    a_id, b_id = a.id, b.id
    cadastro = await ligacoes(db, "Itaú")  # M-1118

    def banco(empresa, nome="Itaú", agencia="0001", conta="12345-x") -> Banco:
        return Banco(
            company_id=empresa, banco=nome, agencia=agencia, conta=conta, nome=nome, **cadastro
        )

    db.add(banco(a_id))
    await db.commit()
    for repetido in (
        banco(a_id),
        banco(a_id, nome=" itaú "),
        banco(a_id, nome="ITAÚ", agencia=" 0001", conta="12345-X "),
    ):
        db.add(repetido)
        await _recusa(db, "uq_bancos_empresa_banco_agencia_conta")
    db.add_all(
        [
            banco(b_id),
            banco(a_id, nome="Bradesco"),
            banco(a_id, agencia="0002"),
            banco(a_id, conta="9"),
        ]
    )
    await db.commit()


async def test_em_uso_nao_apaga_nem_pelo_orm(db, make_user):
    a, b = await _empresas(db)
    dono = await make_user()
    da_conta = Banco(
        company_id=a.id,
        banco="Itaú",
        agencia="0001",
        conta="1",
        nome="a · itaú",
        **await ligacoes(db, "Itaú"),
    )
    da_cota = Banco(
        company_id=b.id,
        banco="Caixa",
        agencia="0002",
        conta="2",
        nome="b · caixa",
        **await ligacoes(db, "Caixa"),
    )
    db.add_all([da_conta, da_cota])
    await db.flush()  # sem relationship(), o ORM não ordena os INSERTs sozinho
    conta = StoreInfo(user_id=dono.id, platform="ml", banco_id=da_conta.id)
    cota = FinanceiroConsorcio(emp="Kia", banco="texto antigo", banco_id=da_cota.id)
    db.add_all([conta, cota])
    await db.commit()
    ligadas = (da_conta.id, da_cota.id)
    empresa_id, conta_id = a.id, conta.id

    for classe, chave, trava in (
        (Banco, ligadas[0], "fk_store_info_banco_id_bancos"),
        (Banco, ligadas[1], "fk_financeiro_consorcio_banco_id_bancos"),
        (Company, empresa_id, "fk_bancos_company_id_companies"),
    ):
        await db.delete(await db.get(classe, chave))
        await _recusa(db, trava)
        assert (
            (await db.execute(select(StoreInfo.banco_id))).scalar_one(),
            (await db.execute(select(FinanceiroConsorcio.banco_id))).scalar_one(),
        ) == ligadas
        assert len((await db.execute(select(Banco.company_id))).all()) == 2

    # Sem uso, apaga: a conta sai, depois o banco dela, depois a empresa.
    for classe, chave in ((StoreInfo, conta_id), (Banco, ligadas[0]), (Company, empresa_id)):
        await db.delete(await db.get(classe, chave))
        await db.commit()


async def _estrutura(db: AsyncSession, schema: str) -> dict[str, list[tuple]]:
    """A tabela `bancos` e o `banco_id` das outras duas, sem o nome do schema. M-1118: só as três
    (a conta a pagar/receber também tem `banco_id` desde a M-1101 e não entra no rascunho)."""
    tres = "('bancos', 'store_info', 'financeiro_consorcio')"
    consultas = {
        "colunas": "SELECT table_name, column_name, udt_name, is_nullable, column_default"
        " FROM information_schema.columns WHERE table_schema = :s"
        f" AND table_name IN {tres}"
        " AND (table_name = 'bancos' OR column_name = 'banco_id') ORDER BY 1, 2",
        "restricoes": "SELECT cl.relname, co.conname, pg_get_constraintdef(co.oid)"
        " FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid"
        " JOIN pg_namespace n ON n.oid = cl.relnamespace WHERE n.nspname = :s"
        f" AND cl.relname IN {tres}"
        " AND (cl.relname = 'bancos' OR co.conname LIKE '%banco\\_id%') ORDER BY 1, 2",
        "indices": "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = :s"
        f" AND tablename IN {tres}"
        " AND (tablename = 'bancos' OR indexdef LIKE '%banco\\_id%') ORDER BY 1, 2",
    }
    return {
        nome: [
            tuple(v.replace(f"{schema}.", "") if isinstance(v, str) else v for v in linha)
            for linha in (await db.execute(text(sql), {"s": schema})).all()
        ]
        for nome, sql in consultas.items()
    }


async def test_migration_0562_sobe_igual_ao_model_e_desce_so_vazia(db):
    modelo = Base.metadata.schema
    r = f"{modelo}_m0562"
    mod = _carregar(_VERSOES / "0562_bancos.py")
    assert mod.down_revision == "0561_conferencia_dia"
    mod.SCHEMA = r
    # M-1067: a 0698 muda a tabela; o model de hoje é a 0562 com a 0698 por cima. M-1118: e a 0712
    # (os cadastros Categoria e Banco da conta financeira, com o gatilho do Histórico).
    mod_0698 = _carregar(_VERSOES / "0698_contas_financeiras.py")
    mod_0698.SCHEMA = r
    mod_0712 = _carregar(_VERSOES / "0712_financeiro_conta_categorias_bancos.py")
    mod_0712.SCHEMA = r
    tabelas = ("companies", "store_info", "financeiro_consorcio")

    async def rodar(passo: str, migracao=mod) -> None:
        def _f(conn) -> None:
            ctx = MigrationContext.configure(conn, opts={"target_metadata": Base.metadata})
            with Operations.context(ctx):
                getattr(migracao, passo)()

        await (await db.connection()).run_sync(_f)
        await db.commit()

    async def sql(comando: str, **valores) -> None:
        await db.execute(text(comando), valores)
        await db.commit()

    async def dados() -> list[list]:
        """As linhas das três tabelas, coluna por coluna, menos o `banco_id` novo."""
        return [
            (
                await db.execute(
                    text(f"SELECT to_jsonb(t) - 'banco_id' FROM \"{r}\".{t} t ORDER BY id")
                )
            )
            .scalars()
            .all()
            for t in tabelas
        ]

    async def com_banco(tabela: str) -> tuple:
        consulta = text(f'SELECT count(*), count(banco_id) FROM "{r}".{tabela}')
        return tuple((await db.execute(consulta)).one())

    await sql(f'DROP SCHEMA IF EXISTS "{r}" CASCADE')
    await sql(f'CREATE SCHEMA "{r}"')
    for comando in historico_sql.funcoes(r):
        await sql(comando)
    try:
        for t in tabelas:
            await sql(f'CREATE TABLE "{r}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)')
        for t in tabelas[1:]:
            await sql(f'ALTER TABLE "{r}".{t} DROP COLUMN banco_id')
        await sql(
            f'INSERT INTO "{r}".companies (id, razao_social, apelido, cnpj)'
            " VALUES (gen_random_uuid(), 'Empresa A', 'A', :cnpj)",
            cnpj=CNPJ_A,
        )
        await sql(  # metade arquivada
            f'INSERT INTO "{r}".store_info (id, user_id, platform, cnpj, archived_at)'
            " SELECT gen_random_uuid(), gen_random_uuid(), 'ml', '12.345.678/0001-95',"
            " CASE WHEN g % 2 = 0 THEN now() END FROM generate_series(1, 10) g"
        )
        await sql(  # o texto da M-396 em algumas
            f'INSERT INTO "{r}".financeiro_consorcio (id, banco) SELECT gen_random_uuid(),'
            " CASE WHEN g % 3 = 0 THEN ' Itaú ' || g END FROM generate_series(1, 62) g"
        )
        estrutura, linhas = await _estrutura(db, r), await dados()

        await rodar("upgrade")
        com_a_0562 = await _estrutura(db, r)
        await rodar("upgrade", mod_0698)
        com_a_0698 = await _estrutura(db, r)
        await rodar("upgrade", mod_0712)
        assert await _estrutura(db, r) == await _estrutura(db, modelo)
        await rodar("downgrade", mod_0712)
        assert await _estrutura(db, r) == com_a_0698
        await rodar("downgrade", mod_0698)
        assert await _estrutura(db, r) == com_a_0562
        assert await dados() == linhas
        assert (await db.execute(text(f'SELECT count(*) FROM "{r}".bancos'))).scalar_one() == 0
        assert await com_banco("store_info") == (10, 0)
        assert await com_banco("financeiro_consorcio") == (62, 0)

        # ── a volta para e avisa ─────────────────────────────────────────────
        await sql(
            f'INSERT INTO "{r}".bancos (company_id, banco, agencia, conta)'
            f" SELECT id, 'Itaú', '0001', '1' FROM \"{r}\".companies"
        )
        avisos = ["bancos cadastrados: 1"]
        for tabela, aviso in (
            (None, None),
            ("store_info", "contas com banco: 10"),
            ("financeiro_consorcio", "cotas do Consórcio com banco: 62"),
        ):
            if tabela:
                await sql(f'UPDATE "{r}".{tabela} SET banco_id = (SELECT id FROM "{r}".bancos)')
                avisos.append(aviso)
            with pytest.raises(RuntimeError, match=f"não desce.*\\({'; '.join(avisos)}\\)"):
                await rodar("downgrade")
            await db.rollback()
            assert await _estrutura(db, r) == com_a_0562

        # ── vazia, desce e sobe de novo ──────────────────────────────────────
        for t in tabelas[1:]:
            await sql(f'UPDATE "{r}".{t} SET banco_id = NULL')
        await sql(f'DELETE FROM "{r}".bancos')
        await rodar("downgrade")
        assert await _estrutura(db, r) == estrutura
        assert await dados() == linhas
        await rodar("upgrade")
        assert await _estrutura(db, r) == com_a_0562
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
