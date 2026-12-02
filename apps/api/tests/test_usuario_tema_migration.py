"""A migration do tema põe o tema do usuário em `user_settings` igual ao model (M-235,
02/12/2026).

O número dela (hoje 0543) muda na hora de publicar se outra migration sair antes: o teste acha o
arquivo pelo nome (`*_usuario_tema.py`) e confere que ela pendura numa revisão que existe.

O conftest monta o schema de teste pelo `create_all` do model, nunca pela migration. Aqui a
migration roda de verdade num schema rascunho com a `user_settings` de antes (só o que importa:
a chave e uma linha que já existia) e as duas colunas e as duas CHECK têm de sair iguais às do
model. A linha antiga fica em Azul e Dia; o downgrade tira tudo e o upgrade de novo funciona.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
import uuid
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Base
from app.models.user_settings import TEMA_CORES, TEMA_MENUS

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"
_REVISAO = re.compile(r'^revision\b[^=\n]*=\s*["\']([^"\']+)["\']', re.MULTILINE)


def _carregar(caminho: Path):
    spec = importlib.util.spec_from_file_location(f"migration_{caminho.stem}", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _migration_do_tema():
    # Pelo nome, não pelo número: quem publica renumera (ex.: 0544) e o teste segue valendo.
    achadas = sorted(_VERSOES.glob("*_usuario_tema.py"))
    assert len(achadas) == 1, achadas
    return _carregar(achadas[0])


async def _catalogo(db: AsyncSession, schema: str) -> tuple[list[tuple], list[tuple]]:
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns WHERE table_schema = :s "
                "AND table_name = 'user_settings' AND column_name LIKE 'tema%' "
                "ORDER BY column_name"
            ),
            {"s": schema},
        )
    ).all()
    checks = (
        await db.execute(
            text(
                "SELECT co.conname, pg_get_constraintdef(co.oid) "
                "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = 'user_settings' AND co.contype = 'c' "
                "ORDER BY co.conname"
            ),
            {"s": schema},
        )
    ).all()
    return [tuple(c) for c in colunas], [tuple(c) for c in checks]


@pytest.mark.asyncio
async def test_migration_do_tema_cria_igual_ao_model_e_desce(db: AsyncSession) -> None:
    mod = _migration_do_tema()
    assert mod.revision.endswith("_usuario_tema")
    # pendura numa revisão que existe e que não é ela mesma (vale com qualquer número)
    assert isinstance(mod.down_revision, str) and mod.down_revision != mod.revision
    # lê o `revision = "..."` do texto (sem executar as ~550 migrations)
    revisoes = {
        achado.group(1)
        for arq in _VERSOES.glob("*.py")
        if (achado := _REVISAO.search(arq.read_text(encoding="utf-8")))
    }
    assert mod.down_revision in revisoes
    # a cópia FIXA da migration é a lista viva do model
    assert mod.CORES == TEMA_CORES and mod.MENUS == TEMA_MENUS

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_mtema"
    antiga = uuid.uuid4()
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # a tabela como era antes da migration do tema (só o que importa) e uma linha que já existia
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".user_settings ('
            "user_id uuid CONSTRAINT pk_user_settings PRIMARY KEY, "
            "daily_sync_enabled boolean NOT NULL DEFAULT FALSE)"
        )
    )
    await db.execute(
        text(f'INSERT INTO "{rascunho}".user_settings (user_id) VALUES (:u)'), {"u": antiga}
    )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    async def _passo(passo: str) -> None:
        conn = await db.connection()
        await conn.run_sync(_rodar, passo)
        await db.commit()

    mod.SCHEMA = rascunho
    try:
        await _passo("upgrade")
        colunas, checks = await _catalogo(db, rascunho)
        assert colunas == [
            ("tema_cor", "text", "NO", "'azul'::text"),
            ("tema_menu", "text", "NO", "'dia'::text"),
        ]
        assert [c[0] for c in checks] == ["ck_user_settings_tema_cor", "ck_user_settings_tema_menu"]
        assert (colunas, checks) == await _catalogo(db, modelo)

        # a linha que já existia fica em Azul e Dia
        tema = (
            await db.execute(text(f'SELECT tema_cor, tema_menu FROM "{rascunho}".user_settings'))
        ).one()
        assert tuple(tema) == ("azul", "dia")
        # as 6 cores e os 2 menus passam; fora da lista o banco recusa
        for cor in TEMA_CORES:
            await db.execute(
                text(f'UPDATE "{rascunho}".user_settings SET tema_cor = :c'), {"c": cor}
            )
        for menu in TEMA_MENUS:
            await db.execute(
                text(f'UPDATE "{rascunho}".user_settings SET tema_menu = :m'), {"m": menu}
            )
        await db.commit()
        for sql in ("SET tema_cor = 'preto'", "SET tema_menu = 'escuro'", "SET tema_cor = NULL"):
            with pytest.raises(IntegrityError):
                await db.execute(text(f'UPDATE "{rascunho}".user_settings {sql}'))
            await db.rollback()

        await _passo("downgrade")
        assert await _catalogo(db, rascunho) == ([], [])
        # a linha continua lá (só as colunas do tema saem)
        assert (
            await db.execute(text(f'SELECT user_id FROM "{rascunho}".user_settings'))
        ).scalar_one() == antiga

        await _passo("upgrade")
        assert await _catalogo(db, rascunho) == await _catalogo(db, modelo)
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
