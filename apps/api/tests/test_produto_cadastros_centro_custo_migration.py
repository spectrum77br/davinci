"""M-203 item 1 (01/12/2026): a migration 0537 num schema de teste.

- só aditiva: a coluna `produto_cadastros.centro_custo_id` (uuid, vazia) e a FK RESTRICT para
  `centros_custo`, iguais às do modelo (mesmos nomes; sem índice, como o modelo);
- a carga das 8 por nome, só no tipo Categoria, só onde está vazia, sem criar categoria nem centro
  (Acessórios, Celular, Celular Kit = Celular; Eletro, Eletro Kit = Eletro; Insumos = Insumos;
  Mala, Mala Kit = Mala);
- RESTRICT: centro com categoria ligada não sai; centro que não existe não entra;
- desce (tira a FK e a coluna sem mexer no resto) e sobe de novo com a mesma carga.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Base

pytestmark = pytest.mark.asyncio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0537_produto_cadastros_centro_custo.py"

# A carga do pedido (o texto do M-203, item 1).
CARGA = {
    "Acessórios": "Celular",
    "Celular": "Celular",
    "Celular Kit": "Celular",
    "Eletro": "Eletro",
    "Eletro Kit": "Eletro",
    "Insumos": "Insumos",
    "Mala": "Mala",
    "Mala Kit": "Mala",
}


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0537", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db: AsyncSession, schema: str) -> dict:
    """A coluna, a FK e os índices de `centro_custo_id` em `produto_cadastros`."""

    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    p = {"s": schema, "t": "produto_cadastros"}
    coluna = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns WHERE table_schema = :s AND table_name = :t "
                "AND column_name = 'centro_custo_id'"
            ),
            p,
        )
    ).all()
    fks = (
        await db.execute(
            text(
                "SELECT co.conname, pg_get_constraintdef(co.oid) FROM pg_constraint co "
                "JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = :t AND co.contype = 'f' "
                "AND co.conname LIKE '%centro_custo%'"
            ),
            p,
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s "
                "AND tablename = :t"
            ),
            p,
        )
    ).all()
    return {
        "coluna": [tuple(r) for r in coluna],
        "fks": [(r[0], limpo(r[1])) for r in fks],
        # Filtrado depois de tirar o schema (o nome do schema de teste pode ter "centro_custo").
        "indices": [(r[0], limpo(r[1])) for r in indices if "centro_custo" in limpo(r[1])],
    }


async def test_0537_vem_depois_da_0536_e_e_a_ponta_unica():
    mod = _carregar()
    assert mod.revision == "0537_produto_cadastros_centro_custo"
    assert mod.down_revision == "0536_ml_agenda_envio"
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    # Ponta única (a 0537 ou uma que venha depois dela).
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()
    assert roteiro.get_revision("0537_produto_cadastros_centro_custo").down_revision == (
        "0536_ml_agenda_envio"
    )
    # Os nomes da carga são os do pedido, na grafia exata (o "ó" de Acessórios é um caractere só).
    assert dict(mod.CARGA) == CARGA
    assert all(len(n.encode()) == len(n) + n.count("ó") for n in CARGA)


async def test_migration_0537_igual_ao_modelo_carga_das_8_restrict_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0537"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # O que a 0537 encontra na produção: produto_cadastros como a 0508 deixou (a do modelo, sem a
    # coluna nova), os tipos e os centros de custo.
    for t in ("produto_cadastro_tipos", "produto_cadastros", "centros_custo"):
        await db.execute(text(f'CREATE TABLE "{rascunho}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)'))
    await db.execute(
        text(f'ALTER TABLE "{rascunho}".produto_cadastros DROP COLUMN centro_custo_id')
    )
    tipo = {"categoria": uuid.uuid4(), "cor": uuid.uuid4(), "tag_envio": uuid.uuid4()}
    nomes_tipo = {"categoria": "Categoria", "cor": "Cor", "tag_envio": "Tag de envio"}
    for chave, tid in tipo.items():
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".produto_cadastro_tipos (id, nome, chave) '
                "VALUES (:id, :nome, :chave)"
            ),
            {"id": tid, "nome": nomes_tipo[chave], "chave": chave},
        )
    centro = {n: uuid.uuid4() for n in ("Celular", "Eletro", "Insumos", "Mala", "Brinquedos")}
    for nome, cid in centro.items():
        await db.execute(
            text(f'INSERT INTO "{rascunho}".centros_custo (id, nome) VALUES (:id, :nome)'),
            {"id": cid, "nome": nome},
        )
    # As 8 do pedido, uma Categoria fora da carga, uma Cor e uma Tag com nome de categoria/centro
    # (outro tipo: ficam vazias).
    linhas = [("categoria", n) for n in CARGA] + [
        ("categoria", "Papelaria"),
        ("cor", "Mala"),
        ("cor", "Celular"),
        ("tag_envio", ".sp"),
    ]
    ids: dict[tuple[str, str], uuid.UUID] = {}
    for chave, nome in linhas:
        ids[(chave, nome)] = uuid.uuid4()
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".produto_cadastros (id, tipo_id, nome) '
                "VALUES (:id, :tipo, :nome)"
            ),
            {"id": ids[(chave, nome)], "tipo": tipo[chave], "nome": nome},
        )
    await db.commit()

    def _rodar(conn, passo: str):
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            return getattr(mod, passo)()

    async def _centros() -> dict[tuple[str, str], str | None]:
        r = await db.execute(
            text(
                "SELECT t.chave, c.nome, cc.nome FROM "
                f'"{rascunho}".produto_cadastros c '
                f'JOIN "{rascunho}".produto_cadastro_tipos t ON t.id = c.tipo_id '
                f'LEFT JOIN "{rascunho}".centros_custo cc ON cc.id = c.centro_custo_id'
            )
        )
        return {(chave, nome): cc for chave, nome, cc in r.all()}

    async def _resto():
        """O que a migration não pode mexer: ids, tipos, nomes e as datas de cada cadastro."""
        return (
            await db.execute(
                text(
                    "SELECT id, tipo_id, nome, created_at, updated_at FROM "
                    f'"{rascunho}".produto_cadastros ORDER BY id'
                )
            )
        ).all()

    esperado = {
        **{("categoria", n): c for n, c in CARGA.items()},
        ("categoria", "Papelaria"): None,
        ("cor", "Mala"): None,
        ("cor", "Celular"): None,
        ("tag_envio", ".sp"): None,
    }
    mod.SCHEMA = rascunho
    try:
        antes = await _resto()
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        feito = await _catalogo(db, rascunho)
        assert feito["coluna"] == [("centro_custo_id", "uuid", "YES", None)]
        assert feito["fks"] == [
            (
                "fk_produto_cadastros_centro_custo_id_centros_custo",
                "FOREIGN KEY (centro_custo_id) REFERENCES centros_custo(id) ON DELETE RESTRICT",
            )
        ]
        assert feito["indices"] == []
        # Igual ao modelo (o que o robô pôs em models/produto_cadastro.py). Os índices ficam de
        # fora: desde a M-208 (0538) o índice do nome do modelo leva o centro
        # (uq_produto_cadastros_tipo_centro_nome), que não é desta migration.
        do_modelo = await _catalogo(db, modelo)
        assert {k: v for k, v in feito.items() if k != "indices"} == {
            k: v for k, v in do_modelo.items() if k != "indices"
        }
        # A carga: as 8 com o centro do pedido; o resto vazio; nada criado nem apagado.
        assert await _centros() == esperado
        assert await _resto() == antes
        n_centros = (
            await db.execute(text(f'SELECT count(*) FROM "{rascunho}".centros_custo'))
        ).scalar_one()
        assert n_centros == 5

        # Só onde está vazia: quem já tem centro não muda ao rodar a carga de novo.
        await db.execute(
            text(f'UPDATE "{rascunho}".produto_cadastros SET centro_custo_id = :b WHERE id = :id'),
            {"b": centro["Brinquedos"], "id": ids[("categoria", "Acessórios")]},
        )
        await db.commit()
        conn = await db.connection()
        assert await conn.run_sync(_rodar, "carga") == 0
        await db.commit()
        assert (await _centros())[("categoria", "Acessórios")] == "Brinquedos"
        # Vazia de novo: a carga devolve o centro do pedido (só ela).
        await db.execute(
            text(
                f'UPDATE "{rascunho}".produto_cadastros SET centro_custo_id = NULL WHERE id = :id'
            ),
            {"id": ids[("categoria", "Acessórios")]},
        )
        await db.commit()
        conn = await db.connection()
        assert await conn.run_sync(_rodar, "carga") == 1
        await db.commit()
        assert await _centros() == esperado

        # RESTRICT: centro com categoria ligada não sai.
        with pytest.raises(Exception, match="fk_produto_cadastros_centro_custo_id_centros_custo"):
            await db.execute(
                text(f"DELETE FROM \"{rascunho}\".centros_custo WHERE nome = 'Insumos'")
            )
        await db.rollback()
        # Centro que não existe não entra.
        with pytest.raises(Exception, match="fk_produto_cadastros_centro_custo_id_centros_custo"):
            await db.execute(
                text(
                    f'UPDATE "{rascunho}".produto_cadastros SET centro_custo_id = :x WHERE id = :id'
                ),
                {"x": uuid.uuid4(), "id": ids[("categoria", "Papelaria")]},
            )
        await db.rollback()
        # O centro sem categoria ligada sai normalmente.
        await db.execute(
            text(f"DELETE FROM \"{rascunho}\".centros_custo WHERE nome = 'Brinquedos'")
        )
        await db.commit()

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert (await _catalogo(db, rascunho)) == {"coluna": [], "fks": [], "indices": []}
        assert await _resto() == antes
        # Sem a coluna, o centro pode sair (ninguém aponta) — e sobe de novo com a mesma carga.
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _centros() == esperado
        assert await _resto() == antes
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
