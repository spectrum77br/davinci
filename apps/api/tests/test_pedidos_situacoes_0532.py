"""A 0532 (M-172/M-173/M-180) cria as três tabelas igual ao model, com a carga do pedido, e desce.

O conftest monta o schema de teste pelo `create_all` do model, nunca pela migration. Aqui a
migration roda de verdade num schema rascunho e o catálogo — colunas, constraints e índices — tem
de sair igual ao do model. Confere as 38 transições do pedido M-172 linha a linha (a cópia fixa da
migration = `models/pedido_situacao.TRANSICOES_INICIAIS`), as recusas do banco (origem = destino,
par repetido, situação que não existe), a carga pulada numa cópia sem situações e recusada com
situação faltando, o downgrade (só as três saem) e o upgrade de novo. E o resto que tabela nova
exige: quem fica fora do Histórico, os nomes na tela do Histórico e a régua de quem vê o Pedidos 2.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.historico import leitura as hleitura
from app.historico import nomes as hnomes
from app.historico import sql as hsql
from app.models import Base, UserRole
from app.models import pedido_situacao as modelo

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0532_pedidos_situacoes.py"
# M-543 (06/12/2026): a 0585 põe três caixinhas no quadro; o model tem as duas juntas.
_MIGRATION_0585 = _RAIZ / "alembic" / "versions" / "0585_pedido_transicoes_reserva.py"
TABELAS = ("pedido_transicoes", "pedido_situacao_historico", "pedido_alteracoes")


def _carregar(arquivo: Path = _MIGRATION):
    spec = importlib.util.spec_from_file_location(f"migration_{arquivo.stem[:4]}", arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db, schema: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT table_name, column_name, udt_name, is_nullable, column_default, "
                "is_identity, identity_generation FROM information_schema.columns "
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
        "colunas": [(r[0], r[1], r[2], r[3], limpo(r[4]), r[5], r[6]) for r in colunas],
        "constraints": [(r[0], r[1], r[2], limpo(r[3])) for r in constraints],
        "indices": [(r[0], r[1], limpo(r[2])) for r in indices],
    }


async def _rascunho(db, nome: str, situacoes: dict[int, str]) -> str:
    """Schema rascunho só com o que a 0532 referencia: users(id) e situacao_bling(id, nome)."""
    rascunho = f"{Base.metadata.schema}_{nome}"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY)'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".situacao_bling (id bigint PRIMARY KEY, nome text NOT NULL,'
            " ativo boolean NOT NULL DEFAULT true)"
        )
    )
    for sid, sit in situacoes.items():
        await db.execute(
            text(f'INSERT INTO "{rascunho}".situacao_bling (id, nome) VALUES (:i, :n)'),
            {"i": sid, "n": sit},
        )
    await db.commit()
    return rascunho


def _rodar(mod, passo: str):
    def rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    return rodar


async def _apagar(db, rascunho: str) -> None:
    await db.rollback()
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.commit()


def test_0532_e_a_ponta_unica_depois_da_0531_e_a_carga_e_a_do_pedido():
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == ("0532_pedidos_situacoes", "0531_estoque_virtual")
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    # Uma ponta só: com duas, o `alembic upgrade head` do deploy recusa.
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1

    # A cópia fixa da migration é a do model (as frentes usam a do model nos testes).
    assert mod.CARGA == modelo.TRANSICOES_INICIAIS
    assert mod.ORIGENS == modelo.ORIGENS_HISTORICO
    assert (mod.CHECK_TIPO, mod.CHECK_NUMERO) == (modelo.CHECK_TIPO, modelo.CHECK_NUMERO)

    carga = mod.CARGA
    # M-172: 38 linhas; 36 Ativas (6 → 9 e 15 → 21 Inativas); 23 sem ação; sem par repetido nem
    # origem = destino; as 13 situações do texto.
    assert len(carga) == 38
    assert len({(o, d) for o, d, *_ in carga}) == 38
    assert all(o != d for o, d, *_ in carga)
    assert sorted((o, d) for o, d, *_r, ativa in carga if not ativa) == [(6, 9), (15, 21)]
    assert sum(1 for _o, _d, ec, ee, le, _a in carga if not (ec or ee or le)) == 23
    assert {i for o, d, *_ in carga for i in (o, d)} == set(modelo.SITUACOES_DA_CARGA)

    # Linha a linha, contra o texto do pedido ("origem: destinos", siglas LE/EE/EC, "Inativa").
    texto = (
        "6: 9 (LE, Inativa), 12 (EE), 15 (LE), 21, 83953 (LE), 83955 (EE), 83962 | 9: 6 (EE) | "
        "12: 9 | 15: 21 (EE, Inativa), 83953, 83957, 83960 | 21: 6 (EE), 12 (EC, EE), 15 (LE), "
        "83953, 83955 (EE) | 83953: 83957, 83960 | 83955: 6 (a nova), 9 (LE), 12 (EE) | "
        "83956: 83957, 83960 | 83957: 83953, 83956, 83960, 84677, 545902 | 83960: 9 (LE), 83953, "
        "83956, 83957, 545902 | 83962: 12 (EE) | 84677: 545902 | 545902: 83957"
    )
    import re

    esperado = []
    for bloco in texto.split(" | "):
        origem, destinos = bloco.split(": ", 1)
        for destino, siglas in re.findall(r"(\d+)(?: \(([^)]*)\))?", destinos):
            marcas = {s.strip() for s in siglas.split(",")} if siglas else set()
            esperado.append(
                (
                    int(origem),
                    int(destino),
                    "EC" in marcas,
                    "EE" in marcas,
                    "LE" in marcas,
                    "Inativa" not in marcas,
                )
            )
    assert list(carga) == esperado


@pytest.mark.asyncio
async def test_0532_cria_igual_ao_model_com_a_carga_recusa_o_errado_e_desce(db):
    mod = _carregar()
    m0585 = _carregar(_MIGRATION_0585)
    rascunho = await _rascunho(db, "m0532", modelo.SITUACOES_DA_CARGA)
    mod.SCHEMA = rascunho
    m0585.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar(mod, "upgrade"))
        await conn.run_sync(_rodar(m0585, "upgrade"))  # as caixinhas da M-543
        await db.commit()
        da_migration = await _catalogo(db, rascunho)
        do_model = await _catalogo(db, Base.metadata.schema)
        assert da_migration["colunas"], "a migration não criou as tabelas"
        assert da_migration == do_model

        linhas = (
            await db.execute(
                text(
                    "SELECT origem_situacao_id, destino_situacao_id, estornar_contas, "
                    "estornar_estoque, lancar_estoque, ativa "
                    f'FROM "{rascunho}".pedido_transicoes'
                )
            )
        ).all()
        assert sorted(tuple(r) for r in linhas) == sorted(modelo.TRANSICOES_INICIAIS)
        # A carga não tem autor (nenhuma pessoa mexeu) e o histórico e as alterações nascem vazios.
        assert (
            await db.execute(
                text(
                    f'SELECT count(*) FROM "{rascunho}".pedido_transicoes '
                    "WHERE criado_por IS NULL AND atualizado_por IS NULL"
                )
            )
        ).scalar_one() == 38
        for tabela in ("pedido_situacao_historico", "pedido_alteracoes"):
            assert (
                await db.execute(text(f'SELECT count(*) FROM "{rascunho}".{tabela}'))
            ).scalar_one() == 0

        recusas = [
            (
                "INSERT INTO {s}.pedido_transicoes (origem_situacao_id, destino_situacao_id)"
                " VALUES (6, 6)",
                "ck_pedido_transicoes_origem_destino",
            ),
            (
                "INSERT INTO {s}.pedido_transicoes (origem_situacao_id, destino_situacao_id)"
                " VALUES (83955, 6)",
                "uq_pedido_transicoes_origem_situacao_id_destino_situacao_id",
            ),
            (
                "INSERT INTO {s}.pedido_transicoes (origem_situacao_id, destino_situacao_id)"
                " VALUES (6, 999999)",
                "fk_pedido_transicoes_destino_situacao_id_situacao_bling",
            ),
            (
                "DELETE FROM {s}.situacao_bling WHERE id = 83955",
                "fk_pedido_transicoes_origem_situacao_id_situacao_bling",
            ),
            (
                "INSERT INTO {s}.pedido_situacao_historico (bling_id, para_id, usuario_nome,"
                " origem) VALUES (1, 6, 'DaVinci', 'bling')",
                "ck_pedido_situacao_historico_origem",
            ),
            (
                "INSERT INTO {s}.pedido_situacao_historico (bling_id, para_id, usuario_nome,"
                " origem) VALUES (1, 6, '  ', 'davinci')",
                "ck_pedido_situacao_historico_usuario_nome",
            ),
            (
                "INSERT INTO {s}.pedido_alteracoes (numero, usuario_nome, tipo, texto)"
                " VALUES ('310854', 'harry potter', 'Produto Trocado', 'x')",
                "ck_pedido_alteracoes_tipo",
            ),
            (
                "INSERT INTO {s}.pedido_alteracoes (numero, usuario_nome, tipo, texto)"
                " VALUES ('PO-1', 'harry potter', 'produto_trocado', 'x')",
                "ck_pedido_alteracoes_numero",
            ),
        ]
        for sql, constraint in recusas:
            with pytest.raises(IntegrityError, match=constraint):
                await db.execute(text(sql.format(s=f'"{rascunho}"')))
            await db.rollback()

        # O que vale: troca sem situação antes (de nulo), troca de fora, alteração de outro tipo.
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".pedido_situacao_historico (bling_id, numero, de_id,'
                " para_id, usuario_nome, origem, fora_da_tabela, acoes_previstas) VALUES"
                " (27548676666, '311214', NULL, 6, 'DaVinci', 'davinci', true, NULL),"
                " (27548676666, '311214', 6, 83955, 'Fora do DaVinci', 'fora', false,"
                ' \'{"estado": "nao_executada"}\'::jsonb)'
            )
        )
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".pedido_alteracoes (numero, usuario_nome, tipo, texto,'
                " dados, idem_key) VALUES ('310854', 'harry potter', 'quantidade_trocada', 'x',"
                " '{\"quantidade\": 2}'::jsonb, 'chave-da-tela-1'),"
                " ('310854', 'DaVinci', 'produto_trocado', 'y', NULL, NULL),"
                " ('310526', 'DaVinci', 'produto_trocado', 'z', NULL, NULL)"
            )
        )
        await db.commit()
        # A mesma chave da tela não grava duas alterações (sem chave, quantas forem).
        with pytest.raises(IntegrityError, match="uq_pedido_alteracoes_idem_key"):
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".pedido_alteracoes (numero, usuario_nome, tipo,'
                    " texto, idem_key) VALUES ('310526', 'harry potter', 'produto_trocado', 'w',"
                    " 'chave-da-tela-1')"
                )
            )
        await db.rollback()

        conn = await db.connection()
        await conn.run_sync(_rodar(m0585, "downgrade"))
        await conn.run_sync(_rodar(mod, "downgrade"))
        await db.commit()
        assert (await _catalogo(db, rascunho))["colunas"] == []
        # Só as três saem: as situações (e os usuários) ficam.
        assert (
            await db.execute(text(f'SELECT count(*) FROM "{rascunho}".situacao_bling'))
        ).scalar_one() == 13

        conn = await db.connection()
        await conn.run_sync(_rodar(mod, "upgrade"))
        await conn.run_sync(_rodar(m0585, "upgrade"))
        await db.commit()
        assert await _catalogo(db, rascunho) == do_model
        assert (
            await db.execute(text(f'SELECT count(*) FROM "{rascunho}".pedido_transicoes'))
        ).scalar_one() == 38
    finally:
        await _apagar(db, rascunho)


@pytest.mark.asyncio
async def test_0532_sem_situacoes_pula_a_carga_e_com_uma_faltando_recusa(db):
    """previaint e os bancos de teste feitos dela têm `situacao_bling` vazia: a carga é pulada para
    o `upgrade head` não travar. Com o catálogo preenchido e uma das 13 faltando, recusa (o quadro
    ficaria pela metade) e diz qual falta."""
    mod = _carregar()
    vazio = await _rascunho(db, "m0532v", {})
    mod.SCHEMA = vazio
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        assert (
            await db.execute(text(f'SELECT count(*) FROM "{vazio}".pedido_transicoes'))
        ).scalar_one() == 0
    finally:
        await _apagar(db, vazio)

    sem_resolvido = {k: v for k, v in modelo.SITUACOES_DA_CARGA.items() if k != 545902}
    faltando = await _rascunho(db, "m0532f", sem_resolvido)
    mod.SCHEMA = faltando
    try:
        conn = await db.connection()
        with pytest.raises(RuntimeError, match="545902"):
            await conn.run_sync(_rodar(mod, "upgrade"))
    finally:
        await _apagar(db, faltando)


@pytest.mark.asyncio
async def test_so_o_quadro_entra_no_historico(db):
    """O quadro (cadastro de pessoa, só administrador) tem o gatilho do Histórico; o histórico de
    situação e as alterações do pedido são a própria trilha e ficam de fora."""
    from tests.conftest import TEST_SCHEMA

    assert not hsql.EXCLUIDAS.search("pedido_transicoes")
    assert hsql.EXCLUIDAS.search("pedido_situacao_historico")
    assert hsql.EXCLUIDAS.search("pedido_alteracoes")
    com = {
        r[0]
        for r in await db.execute(
            text(
                "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid"
                " JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE n.nspname = :schema AND t.tgname = :g"
            ),
            {"schema": TEST_SCHEMA, "g": hsql.NOME_GATILHO},
        )
    }
    assert "pedido_transicoes" in com
    assert "pedido_situacao_historico" not in com
    assert "pedido_alteracoes" not in com


def test_nomes_no_historico():
    # M-692 (10/12/2026): Pedidos transições virou Pedidos › Transições (o nome de antes fica em
    # TELAS_RENOMEADAS).
    assert hnomes.tela_da_pagina("/cadastros/pedidos-transicoes") == (
        "Cadastros › Pedidos › Transições"
    )
    assert hnomes.tela_da_api("/api/pedido-transicoes/abc") == "Cadastros › Pedidos › Transições"
    assert hnomes.tela_de_hoje("Cadastros › Pedidos transições") == (
        "Cadastros › Pedidos › Transições"
    )
    assert hnomes.tela_da_api("/api/pedidos-venda/311214/situacoes") == "Pedidos"
    assert hnomes.nome_tabela("pedido_transicoes") == (
        "Transição de situação (Cadastros › Pedidos › Transições)"
    )
    assert [
        hnomes.nome_campo(c)
        for c in (
            "origem_situacao_id",
            "destino_situacao_id",
            "estornar_contas",
            "estornar_estoque",
            "lancar_estoque",
            "ativa",
        )
    ] == [
        "Situação de origem",
        "Situação de destino",
        "Estornar contas",
        "Estornar estoque",
        "Lançar estoque",
        "Ativa",
    ]
    # O nome da linha = as duas situações (as FKs do model levam a situacao_bling.nome).
    assert hleitura.ITEM_FKS["pedido_transicoes"] == ("origem_situacao_id", "destino_situacao_id")
    alvo = hleitura.fks("pedido_transicoes")
    assert {c: t.name for c, t in alvo.items() if c.endswith("situacao_id")} == {
        "origem_situacao_id": "situacao_bling",
        "destino_situacao_id": "situacao_bling",
    }


@pytest.mark.asyncio
async def test_quem_ve_o_pedidos_2_e_quem_entra_no_erp(monkeypatch):
    """`deps/erp.require_erp_pedidos` = `services/erp_acesso.liberado` (o portão do ERP)."""
    from app.deps.erp import require_erp_pedidos
    from app.services import erp_acesso

    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({"liberado@x.com"}))
    admin_liberado = SimpleNamespace(id="1", role=UserRole.ADMIN, email="Liberado@x.com")
    assert await require_erp_pedidos(admin_liberado) is admin_liberado
    for fora in (
        SimpleNamespace(id="2", role=UserRole.ADMIN, email="outro@x.com"),
        SimpleNamespace(id="3", role=UserRole.USER, email="liberado@x.com"),
    ):
        with pytest.raises(HTTPException) as e:
            await require_erp_pedidos(fora)
        assert e.value.status_code == 403
        assert e.value.detail == {"code": "erp_sem_acesso"}
