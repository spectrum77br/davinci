"""Restrição da conta por centro de custo (M-676)

Pedido M-676 do Harry (09/12/2026): Cadastros › Contas, a Restrição passa a barrar só pedido com
produto de um centro de custo marcado (Celular, Eletro, Mala), com as Exceções na mesma janela.

ESTRUTURA (só aditiva): a coluna `store_info.restricao_centros` (text[], NULL por padrão) com os
centros que a Restrição barra ("celular", "eletro", "mala").

CARGA INICIAL (pedido: "para nada mudar sozinho"): em cada conta que hoje tem UF marcada, os três
centros da janela (Celular, Eletro e Mala), para que nada que hoje é barrado deixe de ser — a regra
do Eduardo de 22/10: nada pelos Correios para o RS, nem mala nem celular. (O pedido falava nos
centros da própria conta, a coluna Tipo; conferido na produção em 09/12, as 37 contas com UF dariam
Celular + Eletro, e a mala para o RS deixaria de ser barrada.) UFs e exceções ficam como estão;
quem decide depois o que desmarcar é o usuário, na janela.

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
    return f"""
        UPDATE "{SCHEMA}".{TABELA}
        SET {COLUNA} = ARRAY['celular', 'eletro', 'mala']::text[]
        WHERE cardinality(coalesce(uf_restrictions, '{{}}'::text[])) > 0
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
