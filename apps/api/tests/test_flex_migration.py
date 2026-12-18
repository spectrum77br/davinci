"""A migration 0364 (Flex) cria EXATAMENTE o que o model declara — e o downgrade desfaz.

O conftest monta o schema de teste pelo `create_all` do model, nunca pela
migration. Aqui a 0364 roda de verdade num schema descartável e o catálogo
do Postgres dos dois lados é comparado: as cinco tabelas `flex_*` (colunas,
CHECK, FK com ON DELETE, PK, índices) e as duas colunas novas da
`logistica` com o índice parcial da aba Flex.

E o Histórico: as cinco tabelas são da máquina (fora do gatilho); a
`logistica` continua coberta.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import sql as hsql
from app.models import Base

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"
_MIGRATION = _VERSOES / "0367_flex.py"
# 0385 (08/10/2026): a origem da assinatura do Flex, o local de saída e o lote do pedido.
_MIGRATION_ORIGEM = _VERSOES / "0385_flex_origem.py"
# 0474 (11/11/2026): o modo, a escrita da Shopee e o pedido no .sp na tela.
_MIGRATION_AJUSTE = _VERSOES / "0474_flex_ajuste.py"
# 0475 (12/11/2026): "Kits entram" na tela (flex_ajuste.kits).
_MIGRATION_KITS = _VERSOES / "0475_flex_ajuste_kits.py"
# 0477 (12/11/2026): as contas do Flex na tela (flex_ajuste.contas).
_MIGRATION_CONTAS = _VERSOES / "0477_flex_ajuste_contas.py"
# 0481 (13/11/2026): "Aprovar sozinho" e o "desligado à mão".
_MIGRATION_APROVAR = _VERSOES / "0481_flex_aprovar_sozinho.py"
# 0491 (16/11/2026): a lista inteira de variações da Shopee no estado.
_MIGRATION_MODELOS = _VERSOES / "0491_flex_modelos_shopee.py"
# 0558 (03/12/2026, M-365): o que a rodada de observar a tag por conta guarda.
_MIGRATION_TAG_CONTA = _VERSOES / "0558_flex_tag_conta.py"
# 0560 (03/12/2026, M-373): o pedido Flex sem a lista fixa de tags.
_MIGRATION_PEDIDO_TAG = _VERSOES / "0560_flex_pedido_tag.py"
# 0588 (07/12/2026): os anúncios que venderam o pedido Flex.
_MIGRATION_PEDIDO_ANUNCIOS = _VERSOES / "0588_flex_pedido_anuncios.py"
# 0595 (09/12/2026): os anúncios em que o robô não mexe (pedido do dono).
_MIGRATION_NAO_MEXE = _VERSOES / "0595_flex_robo_nao_mexe.py"
# 0710 (18/12/2026, M-1111 a M-1114): o Não autorizado, a religada e o botão Flex por tag.
_MIGRATION_VARREDURA = _VERSOES / "0710_flex_varredura_tags.py"
TABELAS = [
    "flex_ajuste",  # 0474: os ajustes da tela (editados por pessoas)
    "flex_anuncio_estado",
    "flex_conta",
    "flex_emergencia",
    "flex_local",  # 0385: o local de saída do Flex (editado por pessoas)
    "flex_log",
    "flex_pedido",
    "flex_robo_nao_mexe",  # 0595: decisão do dono, anúncio a anúncio
    "flex_tag_conta",
    "flex_tag_desligada",  # 0710 (M-1112): o botão Flex por tag (editado por um administrador)
    "flex_tag_desligou",
    "flex_tag_leitura",
]


def _carregar(caminho: Path = _MIGRATION):
    spec = importlib.util.spec_from_file_location(f"migration_{caminho.stem}", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db: AsyncSession, schema: str) -> dict[str, list]:
    """Colunas, constraints e índices das tabelas flex_* e do que a 0364 põe
    na `logistica`."""

    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    filtro_col = (
        "(table_name LIKE 'flex\\_%' OR (table_name = 'logistica'"
        " AND column_name IN ('envio_tipo', 'envio_flex')))"
    )
    colunas = (
        await db.execute(
            text(
                "SELECT table_name, column_name, udt_name, is_nullable, column_default,"
                " is_identity FROM information_schema.columns"
                f" WHERE table_schema = :schema AND {filtro_col}"
                " ORDER BY table_name, column_name"
            ),
            {"schema": schema},
        )
    ).all()
    constraints = (
        await db.execute(
            text(
                """
                SELECT cl.relname, co.conname, co.contype::text, pg_get_constraintdef(co.oid)
                  FROM pg_constraint co
                  JOIN pg_class cl ON cl.oid = co.conrelid
                  JOIN pg_namespace n ON n.oid = cl.relnamespace
                 WHERE n.nspname = :schema AND cl.relname LIKE 'flex\\_%'
                 ORDER BY cl.relname, co.conname
                """
            ),
            {"schema": schema},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                """
                SELECT tablename, indexname, indexdef
                  FROM pg_indexes
                 WHERE schemaname = :schema
                   AND (tablename LIKE 'flex\\_%' OR indexname = 'ix_logistica_envio_flex')
                 ORDER BY tablename, indexname
                """
            ),
            {"schema": schema},
        )
    ).all()
    return {
        "tabelas": sorted({r[0] for r in colunas if r[0] != "logistica"}),
        "colunas": [tuple(r[:4]) + (limpo(r[4]), r[5]) for r in colunas],
        "constraints": [(r[0], r[1], r[2], limpo(r[3])) for r in constraints],
        "indices": [(r[0], r[1], limpo(r[2])) for r in indices],
    }


@pytest.mark.asyncio
async def test_migration_bate_com_o_model_e_o_downgrade_desfaz(db: AsyncSession):
    schema_model = Base.metadata.schema
    rascunho = f"{schema_model}_mig0364"
    mod = _carregar()
    assert mod.revision == "0367_flex"
    assert mod.down_revision == "0366_atendimento_automacoes"
    origem = _carregar(_MIGRATION_ORIGEM)
    assert origem.revision == "0385_flex_origem"
    assert origem.down_revision == "0384_redes_sociais_loja_shopee"
    ajuste = _carregar(_MIGRATION_AJUSTE)
    assert ajuste.revision == "0474_flex_ajuste"
    kits = _carregar(_MIGRATION_KITS)
    assert (kits.revision, kits.down_revision) == ("0475_flex_ajuste_kits", "0474_flex_ajuste")
    contas = _carregar(_MIGRATION_CONTAS)
    assert (contas.revision, contas.down_revision) == (
        "0477_flex_ajuste_contas",
        "0476_mail_usuarios_pastas",
    )
    aprovar = _carregar(_MIGRATION_APROVAR)
    assert (aprovar.revision, aprovar.down_revision) == (
        "0481_flex_aprovar_sozinho",
        "0480_atendimento_julgamentos",
    )
    modelos = _carregar(_MIGRATION_MODELOS)
    assert (modelos.revision, modelos.down_revision) == (
        "0491_flex_modelos_shopee",
        "0490_devolucao_prazo_tiktok_reconsulta",
    )
    tag_conta = _carregar(_MIGRATION_TAG_CONTA)
    assert (tag_conta.revision, tag_conta.down_revision) == (
        "0558_flex_tag_conta",
        "0557_store_info_flex",
    )
    pedido_tag = _carregar(_MIGRATION_PEDIDO_TAG)
    assert (pedido_tag.revision, pedido_tag.down_revision) == (
        "0560_flex_pedido_tag",
        "0559_consorcio_banco",
    )
    pedido_anuncios = _carregar(_MIGRATION_PEDIDO_ANUNCIOS)
    assert pedido_anuncios.revision == "0588_flex_pedido_anuncios"
    nao_mexe = _carregar(_MIGRATION_NAO_MEXE)
    assert nao_mexe.revision == "0595_flex_robo_nao_mexe"
    varredura = _carregar(_MIGRATION_VARREDURA)
    assert (varredura.revision, varredura.down_revision) == (
        "0710_flex_varredura_tags",
        "0704_financeiro_contas_origem_id",
    )

    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # Só o que a 0364 toca/referencia.
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY)'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".integrations (id uuid PRIMARY KEY)'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".logistica (id uuid PRIMARY KEY)'))
    # 0710 (M-1112): a tag de Cadastros › Tag de envio e o gatilho do Histórico.
    await db.execute(text(f'CREATE TABLE "{rascunho}".produto_cadastros (id uuid PRIMARY KEY)'))
    await db.execute(
        text(
            f'CREATE FUNCTION "{rascunho}".historico_captura() RETURNS trigger'
            " LANGUAGE plpgsql AS $$ BEGIN RETURN NULL; END $$"
        )
    )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn, opts={"target_metadata": Base.metadata})
        with Operations.context(ctx):
            # A 0367 cria; a 0385 completa a flex_conta (o model é o das duas);
            # a 0474 cria a flex_ajuste, a 0475 põe nela os kits, a 0477
            # as contas, a 0481 o "Aprovar sozinho" e o "desligado à mão" e
            # a 0491 a lista inteira de variações da Shopee; a 0558 cria as duas
            # da tag por conta; a 0560 tira a lista fixa do pedido; a 0588 guarda
            # os anúncios que venderam o pedido.
            ordem = [
                mod,
                origem,
                ajuste,
                kits,
                contas,
                aprovar,
                modelos,
                tag_conta,
                pedido_tag,
                pedido_anuncios,
                nao_mexe,
                varredura,
            ]
            for m in ordem if passo == "upgrade" else list(reversed(ordem)):
                getattr(m, passo)()

    mod.SCHEMA = rascunho
    origem.SCHEMA = rascunho
    ajuste.SCHEMA = rascunho
    kits.SCHEMA = rascunho
    contas.SCHEMA = rascunho
    aprovar.SCHEMA = rascunho
    modelos.SCHEMA = rascunho
    tag_conta.SCHEMA = rascunho
    pedido_tag.SCHEMA = rascunho
    pedido_anuncios.SCHEMA = rascunho
    nao_mexe.SCHEMA = rascunho
    varredura.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()

        da_migration = await _catalogo(db, rascunho)
        do_model = await _catalogo(db, schema_model)
        assert da_migration["tabelas"] == TABELAS
        # Comparação que não compara nada passaria calada: o catálogo tem corpo.
        assert len(da_migration["colunas"]) > 30
        nomes = {c[1] for c in da_migration["constraints"]}
        assert {
            "pk_flex_pedido",
            "pk_flex_anuncio_estado",
            "pk_flex_log",
            "ck_flex_pedido_plataforma",
            "ck_flex_anuncio_estado_desejado",
            "ck_flex_anuncio_estado_observado",
            "ck_flex_log_acao",
            "ck_flex_log_modo",
            "ck_flex_log_resultado",
            "fk_flex_pedido_integration_id_integrations",
            "fk_flex_anuncio_estado_integration_id_integrations",
            "fk_flex_anuncio_estado_aprovado_por_users",
            "ck_flex_anuncio_estado_status_anuncio",
            "pk_flex_conta",
            "fk_flex_conta_integration_id_integrations",
            "pk_flex_emergencia",
            "ck_flex_emergencia_status",
        } <= nomes
        assert da_migration["colunas"] == do_model["colunas"]
        assert da_migration["constraints"] == do_model["constraints"]
        assert da_migration["indices"] == do_model["indices"]

        defs = {nome: d for _, nome, d in da_migration["indices"]}
        assert "WHERE (envio_flex IS TRUE)" in defs["ix_logistica_envio_flex"]
        assert "WHERE aguardando_aprovacao" in defs["ix_flex_anuncio_estado_aguardando"]
        assert "(integration_id, external_id, criado_em)" in defs["ix_flex_log_anuncio"]
        fks = {nome: d for _, nome, tipo, d in da_migration["constraints"] if tipo == "f"}
        assert "ON DELETE SET NULL" in fks["fk_flex_pedido_integration_id_integrations"]
        assert "ON DELETE CASCADE" in fks["fk_flex_anuncio_estado_integration_id_integrations"]
        assert "ON DELETE SET NULL" in fks["fk_flex_anuncio_estado_aprovado_por_users"]
        assert "ON DELETE SET NULL" in fks["fk_flex_anuncio_estado_desligado_mao_por_users"]
        # 0710 (M-1112): a tag apagada leva a linha do botão; quem desligou, apagado, fica vazio.
        assert "ON DELETE CASCADE" in fks["fk_flex_tag_desligada_tag_id_produto_cadastros"]
        assert "ON DELETE SET NULL" in fks["fk_flex_tag_desligada_desligada_por_users"]
        assert "ON DELETE SET NULL" in fks["fk_flex_emergencia_tag_id_produto_cadastros"]
        gatilhos = (
            await db.execute(
                text(
                    "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid"
                    " JOIN pg_namespace n ON n.oid = c.relnamespace"
                    " WHERE n.nspname = :s AND t.tgname = 'historico_captura'"
                ),
                {"s": rascunho},
            )
        ).scalars().all()
        assert gatilhos == ["flex_tag_desligada"]
        checks = {nome: d for _, nome, tipo, d in da_migration["constraints"] if tipo == "c"}
        assert "'tag_flex'" in checks["ck_flex_log_acao"]
        assert "'acertar_estoque'" in checks["ck_flex_log_acao"]
        assert cols_0710(da_migration) == {
            ("flex_anuncio_estado", "recusas"): ("NO", "0"),
            ("flex_anuncio_estado", "recusa_desde"): ("YES", None),
            ("flex_anuncio_estado", "nao_autorizado_em"): ("YES", None),
            ("flex_anuncio_estado", "desligado_fora_em"): ("YES", None),
            ("flex_emergencia", "acao"): ("NO", "'desligar'::text"),
            ("flex_emergencia", "tag_id"): ("YES", None),
        }

        # As colunas da Logística nascem vazias e sem default (não reescreve).
        cols = {(c[0], c[1]): c for c in da_migration["colunas"]}
        assert cols[("logistica", "envio_flex")][3:5] == ("YES", None)
        assert cols[("logistica", "envio_tipo")][3:5] == ("YES", None)
        assert cols[("flex_pedido", "no_sp")][3:5] == ("NO", "false")
        # 0588: os anúncios do pedido nascem vazios (o pedido antigo não foi lido).
        assert cols[("flex_pedido", "anuncios")][2:5] == ("_text", "YES", None)
        assert cols[("flex_log", "id")][5] == "YES"  # identity
        # 0385: a origem nasce vazia e sem default (o motor pergunta de novo).
        assert cols[("flex_conta", "origem_cep")][2:5] == ("text", "YES", None)
        assert cols[("flex_conta", "origem_cidade")][2:5] == ("text", "YES", None)
        # 0385: o local de saída nasce com São Bernardo do Campo / .sp (o que
        # o código fazia fixo) e aceita uma linha só.
        local = (
            await db.execute(text(f'SELECT id, cidade, lote FROM "{rascunho}".flex_local'))
        ).all()
        assert [tuple(r) for r in local] == [(1, "São Bernardo do Campo", "sp")]
        await db.commit()
        with pytest.raises(Exception, match="ck_flex_local_uma_linha"):
            await db.execute(
                text(
                    f"INSERT INTO \"{rascunho}\".flex_local (id, cidade, lote) VALUES (2, 'x', 'sp')"
                )
            )
        await db.rollback()
        with pytest.raises(Exception, match="ck_flex_local_lote"):
            await db.execute(text(f"UPDATE \"{rascunho}\".flex_local SET lote = 'xx'"))
        await db.rollback()

        # 0474: nasce VAZIA (nada muda no deploy: vale o .env) e o modo só
        # aceita os quatro valores, numa linha só.
        assert (
            await db.execute(text(f'SELECT count(*) FROM "{rascunho}".flex_ajuste'))
        ).scalar() == 0
        with pytest.raises(Exception, match="ck_flex_ajuste_modo"):
            await db.execute(
                text(f"INSERT INTO \"{rascunho}\".flex_ajuste (id, modo) VALUES (1, 'turbo')")
            )
        await db.rollback()
        with pytest.raises(Exception, match="ck_flex_ajuste_uma_linha"):
            await db.execute(text(f'INSERT INTO "{rascunho}".flex_ajuste (id) VALUES (2)'))
        await db.rollback()

        # O CHECK segura valor fora da lista (TEXT, não enum).
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".flex_log (acao, modo, resultado)'
                " VALUES ('desligar', 'observar', 'simulado')"
            )
        )
        await db.commit()
        with pytest.raises(Exception, match="ck_flex_log_modo"):
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".flex_log (acao, modo, resultado)'
                    " VALUES ('desligar', 'turbo', 'simulado')"
                )
            )
        await db.rollback()

        # O downgrade tira tudo o que a 0364 pôs.
        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        depois = await _catalogo(db, rascunho)
        assert depois == {"tabelas": [], "colunas": [], "constraints": [], "indices": []}
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


def cols_0710(catalogo: dict) -> dict:
    novas = {
        ("flex_anuncio_estado", "recusas"),
        ("flex_anuncio_estado", "recusa_desde"),
        ("flex_anuncio_estado", "nao_autorizado_em"),
        ("flex_anuncio_estado", "desligado_fora_em"),
        ("flex_emergencia", "acao"),
        ("flex_emergencia", "tag_id"),
    }
    return {(c[0], c[1]): (c[3], c[4]) for c in catalogo["colunas"] if (c[0], c[1]) in novas}


def test_historico_fica_fora_das_tabelas_do_flex():
    # As da máquina ficam fora; o local de saída e os ajustes (trocados por
    # uma pessoa na aba Flex) ficam COM o gatilho — o Histórico mostra quem trocou.
    nomes = [*TABELAS, "logistica"]
    assert hsql.a_cobrir(nomes) == [
        "flex_ajuste",
        "flex_local",
        "flex_robo_nao_mexe",
        "flex_tag_desligada",  # M-1112: quem desligou a tag no botão Flex, e quando
        "logistica",
    ]


def test_alembic_tem_uma_ponta_so():
    """`alembic upgrade head` (scripts/migrate.sh) para com "Multiple head
    revisions" se duas migrations apontam para o mesmo pai — o git junta os
    arquivos sem conflito (nomes diferentes) e ninguém percebe até o deploy.
    A 0364 nasceu 0361 em cima da 0360 enquanto o main ganhava a 0361/0362/
    0363; aqui a árvore inteira tem de terminar numa ponta só."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    raiz = Path(__file__).resolve().parent.parent
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    pontas = ScriptDirectory.from_config(cfg).get_heads()
    # Uma ponta só (não necessariamente a 0364: o main vai ganhar outras).
    assert len(pontas) == 1, pontas
