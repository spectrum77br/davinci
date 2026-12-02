"""Conta com mais de um tipo de Impressão + o tipo Flex

Pedido do dono (02/12/2026): "daria pra adicionar mais de 1 tipo de envio, tem lugar que faz
agência, correios e flex" / "bote em cadastro nas contas e impressão". Até aqui a conta guardava
UM tipo (`store_info.nf_impressao_id`) e o cadastro da Impressão tinha três (agencia, correios,
proprio).

ESTRUTURA (só aditiva):
  • `store_info_impressao` (conta × impressão): os tipos ADICIONAIS da conta. O PRINCIPAL segue em
    `store_info.nf_impressao_id` e é o único que o robô da NF e a coluna Envio leem; nada na
    operação consulta a tabela nova. Tabela à parte, e não coluna em `store_info`, para quem lê a
    conta não depender desta migration.
  • a linha `flex` em `nf_impressao`, se ainda não existir, sem etiqueta/declaração/nota marcadas:
    o que o Flex imprime é decisão do dono, na tela.

PREENCHIMENTO (uma vez, aqui), só nas contas ATIVAS e sempre menos o tipo principal da conta. O
dono: "tem que ver o que cada loja faz pra ter certeza". Duas leituras, as duas da plataforma:
  1. o que a conta DESPACHOU nos últimos 90 dias, pelos casos da Logística (o que a plataforma
     disse de cada pedido). A leitura é a de `services/envio_modo.modo_da_plataforma`, repetida em
     SQL (o teste confere uma contra a outra): ML `self_service`=flex, `xd_drop_off`=agencia,
     `drop_off`=correios; Shopee `envio_flex`=flex, "correios" no tipo=correios, outro
     tipo=agencia; Amazon `dba`=agencia, `proprio`=proprio. Coleta, Full e pedido sem tipo não
     viram nada. O pedido chega à conta por `bling_orders.loja = store_info.bling_store_id`, como
     na coluna Envio.
  2. o que a conta PODE fazer: Flex onde a plataforma respondeu que a conta tem (`flex_conta`
     com `flex_ativo`: assinatura do Flex no ML, canal Entrega Direta ligado na Shopee), mesmo
     sem pedido Flex no período. A conta acha a integração pelo vínculo ou, nas antigas, por
     nome e plataforma (o mesmo pareamento do selo "Integração" da tela).
Conferido em produção em 02/12/2026 contra os serviços de logística que o Bling registrou nos
pedidos (cópia do ERP): as duas leituras batem com ele.

DOWNGRADE: tira a tabela (os adicionais somem; o principal nunca foi tocado). A linha `flex` fica:
alguém pode tê-la editado ou escolhido numa conta.

`SET LOCAL lock_timeout` como na 0518: a regra da casa vale para toda migration.

Revision ID: 0544_store_info_impressao
Revises: 0543_usuario_tema
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0544_store_info_impressao"
down_revision: str | None = "0543_usuario_tema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constantes de módulo: o teste troca o schema pelo de teste.
SCHEMA = "davinci"
TABELA = "store_info_impressao"
DIAS = 90
FLEX_OBSERVACAO = (
    "Pedido Flex (Mercado Livre e Shopee Entrega Direta). O Flex é lido de cada pedido; "
    "aqui ele só marca as contas que também despacham assim."
)


def sql_flex() -> str:
    return f"""
        INSERT INTO "{SCHEMA}".nf_impressao
            (id, tipo, observacao, usa_etiqueta, usa_declaracao, usa_nota, sort_order)
        SELECT gen_random_uuid(), 'flex', :obs, false, false, false,
               coalesce((SELECT max(sort_order) FROM "{SCHEMA}".nf_impressao), 0) + 1
        WHERE NOT EXISTS (
            SELECT 1 FROM "{SCHEMA}".nf_impressao WHERE lower(btrim(tipo)) = 'flex'
        )
    """  # noqa: S608 — o schema é do código; os valores vão por parâmetro


def sql_preenchimento() -> str:
    return f"""
        WITH lido AS (
            SELECT DISTINCT s.id AS store_info_id, s.nf_impressao_id AS principal,
                lower(btrim(coalesce(l.plataforma, ''))) AS p,
                lower(btrim(coalesce(l.envio_tipo, ''))) AS tipo,
                l.envio_flex IS TRUE AS flex,
                lower(btrim(coalesce(l.amazon_canal, ''))) AS canal
            FROM "{SCHEMA}".logistica l
            JOIN "{SCHEMA}".bling_orders bo ON bo.numero = l.pedido_bling
            JOIN "{SCHEMA}".store_info s
              ON s.bling_store_id = bo.loja AND s.archived_at IS NULL
            WHERE l.created_at >= now() - make_interval(days => :dias)
        ), modos AS (
            SELECT DISTINCT store_info_id, principal,
                CASE
                    WHEN flex THEN 'flex'
                    WHEN p IN ('mercado livre', 'mercadolivre', 'ml') THEN
                        CASE tipo WHEN 'self_service' THEN 'flex'
                                  WHEN 'xd_drop_off' THEN 'agencia'
                                  WHEN 'drop_off' THEN 'correios' END
                    WHEN p = 'shopee' THEN
                        CASE WHEN tipo = '' THEN NULL
                             WHEN tipo LIKE '%correios%' THEN 'correios'
                             ELSE 'agencia' END
                    WHEN p = 'amazon' THEN
                        CASE canal WHEN 'dba' THEN 'agencia' WHEN 'proprio' THEN 'proprio' END
                END AS modo
            FROM lido
        )
        INSERT INTO "{SCHEMA}".{TABELA} (store_info_id, nf_impressao_id)
        SELECT DISTINCT m.store_info_id, i.id
        FROM modos m
        JOIN LATERAL (
            SELECT id FROM "{SCHEMA}".nf_impressao
            WHERE lower(btrim(tipo)) = m.modo ORDER BY sort_order, id LIMIT 1
        ) i ON true
        WHERE m.modo IS NOT NULL AND m.principal IS DISTINCT FROM i.id
        ON CONFLICT DO NOTHING
    """  # noqa: S608 — o schema é do código; os valores vão por parâmetro


def sql_flex_liberado() -> str:
    return f"""
        INSERT INTO "{SCHEMA}".{TABELA} (store_info_id, nf_impressao_id)
        SELECT DISTINCT s.id, f.id
        FROM "{SCHEMA}".store_info s
        JOIN "{SCHEMA}".integrations i
          ON i.id = s.integration_id
          OR (s.integration_id IS NULL
              AND lower(btrim(i.name)) = lower(btrim(s.account_name))
              AND lower(i.platform::text) = lower(btrim(s.platform)))
        JOIN "{SCHEMA}".flex_conta fc ON fc.integration_id = i.id AND fc.flex_ativo IS TRUE
        JOIN LATERAL (
            SELECT id FROM "{SCHEMA}".nf_impressao
            WHERE lower(btrim(tipo)) = 'flex' ORDER BY sort_order, id LIMIT 1
        ) f ON true
        WHERE s.archived_at IS NULL AND s.nf_impressao_id IS DISTINCT FROM f.id
        ON CONFLICT DO NOTHING
    """  # noqa: S608 — o schema é do código; os valores vão por parâmetro


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column(
            "store_info_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.store_info.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "nf_impressao_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.nf_impressao.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        schema=SCHEMA,
    )
    conn = op.get_bind()
    conn.execute(sa.text(sql_flex()), {"obs": FLEX_OBSERVACAO})
    conn.execute(sa.text(sql_preenchimento()), {"dias": DIAS})
    conn.execute(sa.text(sql_flex_liberado()))


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_table(TABELA, schema=SCHEMA)
