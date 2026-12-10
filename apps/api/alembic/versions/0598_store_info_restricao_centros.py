"""Restrição da conta por centro de custo (M-676)

Pedido M-676 do Harry (09/12/2026): Cadastros › Contas, a Restrição passa a barrar só pedido com
produto de um centro de custo marcado (Celular, Eletro, Mala), com as Exceções na mesma janela.

ESTRUTURA (só aditiva): a coluna `store_info.restricao_centros` (text[], NULL por padrão) com os
centros que a Restrição barra ("celular", "eletro", "mala").

CARGA INICIAL (pedido: "para nada mudar sozinho"): em cada conta que hoje tem UF marcada, os
centros da própria conta — a coluna Tipo da tela (services/store_departments.
resolve_store_departments: as contas de preço "kit" ligadas à loja pela FK ou, sem FK, pela mesma
plataforma e o nome igual ou seguido de espaço; no "site", os tipos manuais), só Celular, Eletro e
Mala. Conferido na produção em 09/12: as contas com UF dão todas Celular + Eletro. UFs e exceções
ficam como estão.

DOWNGRADE: tira a coluna (o código de antes barra pela UF, sem olhar o centro).

Revision ID: 0598_store_info_restricao_centros
Revises: 0597_centros_custo_compras
Create Date: 2026-12-09
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0598_store_info_restricao_centros"
down_revision: str | None = "0597_centros_custo_compras"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "store_info"
COLUNA = "restricao_centros"


def _carga() -> str:
    s = SCHEMA
    return f"""
        WITH contas AS (
            SELECT s.id AS store_id, seg.slug
            FROM "{s}".store_info s
            JOIN "{s}".pricing_accounts pa ON (
                pa.store_info_id = s.id
                OR (
                    pa.store_info_id IS NULL
                    AND lower(pa.platform::text) = CASE lower(trim(s.platform))
                        WHEN 'ml' THEN 'mercadolivre' ELSE lower(trim(s.platform)) END
                    AND trim(coalesce(s.account_name, '')) <> ''
                    AND (
                        lower(trim(pa.name)) = lower(trim(s.account_name))
                        OR left(lower(trim(pa.name)), length(lower(trim(s.account_name))) + 1)
                           = lower(trim(s.account_name)) || ' '
                    )
                )
            )
            JOIN "{s}".segments seg ON seg.id = pa.segment_id AND seg.parent_id IS NULL
            WHERE pa.canal = 'kit'
            UNION
            SELECT s.id, unnest(s.manual_departments)
            FROM "{s}".store_info s
            WHERE lower(trim(s.platform)) = 'site'
        )
        UPDATE "{s}".{TABELA} s SET {COLUNA} = (
            SELECT array_agg(DISTINCT c.slug ORDER BY c.slug)
            FROM contas c
            WHERE c.store_id = s.id AND c.slug IN ('celular', 'eletro', 'mala')
        )
        WHERE cardinality(coalesce(s.uf_restrictions, '{{}}'::text[])) > 0
    """


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, postgresql.ARRAY(sa.Text()), nullable=True),
        schema=SCHEMA,
    )
    op.execute(_carga())


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
