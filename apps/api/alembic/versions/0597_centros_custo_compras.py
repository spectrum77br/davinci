"""Caixinha "Compras" do Centro de custo (M-674)

Pedido M-674 do Harry (09/12/2026; o dono viu a foto e aprovou): "crie uma coluna com a flag
"compras" em cadastro --> centro de custo" — quais centros têm aba na Compras (/importacao). Este é
o 1º de 2 pedidos; o 2º faz a Compras ler a chave.

ESTRUTURA (só aditiva): a coluna `centros_custo.compras` (boolean, NOT NULL, falsa por padrão),
verdadeira nos fixos Celular, Eletro e Mala (o servidor recusa desmarcar). Os outros começam
desligados, Insumos inclusive: um administrador liga pela tela (pedido do dono; não ligar por
código). O Histórico já cobre `centros_custo`: a coluna entra nele sozinha, com o nome "Compras"
(historico/nomes.CAMPOS_TABELA).

DOWNGRADE: tira a coluna (o que foi marcado nos centros novos se perde; nada mais muda).

`SET LOCAL lock_timeout` como na 0528: a regra da casa vale para toda migration.

Revision ID: 0597_centros_custo_compras
Revises: 0596_financeiro_estoque_flex
Create Date: 2026-12-09
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0597_centros_custo_compras"
down_revision: str | None = "0596_financeiro_estoque_flex"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "centros_custo"
COLUNA = "compras"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, sa.Boolean(), nullable=False, server_default=sa.text("false")),
        schema=SCHEMA,
    )
    # Celular, Eletro e Mala já são departamentos da Compras.
    op.execute(f'UPDATE "{SCHEMA}".{TABELA} SET {COLUNA} = true WHERE fixo')


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
