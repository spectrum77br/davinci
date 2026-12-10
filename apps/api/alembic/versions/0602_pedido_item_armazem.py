"""Armazém do item do pedido que chega sem o armazém no código

Pedido do Marco (10/12/2026): o armazém não faz parte do código do produto. O anúncio leva o
número (dg019+a001) e a reserva do Estoque escolhe de qual armazém o item sai (o de maior
quantidade; o pedido Flex, o Flex da conta). A separação, a etiqueta e a cerca por equipe do
DaVinci liam o armazém no fim do código do item: sem ele, o pedido ficava fora da lista de toda
equipe.

ESTRUTURA (só aditiva, nada muda no que existe):
  * `pedido_item_armazem` (bling_id, item_codigo → armazem): a escolha da reserva, copiada do
    Estoque a cada minuto pelo worker (services/pedido_armazem). Tabela à parte, e não coluna em
    `bling_orders`: qualquer UPDATE lá mexe no `updated_at` e no histórico do pedido.
  * `pedido_item_armazem_leitura` (uma linha): até onde o livro da reserva já foi lido.

DOWNGRADE: apaga as duas tabelas (a cópia se refaz inteira na leitura seguinte).

Revision ID: 0602_pedido_item_armazem
Revises: 0601_devolutions_servico
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0602_pedido_item_armazem"
down_revision: str | None = "0601_devolutions_servico"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.create_table(
        "pedido_item_armazem",
        sa.Column("bling_id", sa.BigInteger(), nullable=False),
        sa.Column("item_codigo", sa.Text(), nullable=False),
        sa.Column("armazem", sa.Text(), nullable=False),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("bling_id", "item_codigo", name=op.f("pk_pedido_item_armazem")),
        schema=SCHEMA,
    )
    op.create_table(
        "pedido_item_armazem_leitura",
        sa.Column("id", sa.SmallInteger(), nullable=False, autoincrement=False),
        sa.Column("ate", sa.Text(), nullable=False, server_default=""),
        sa.Column("lida_em", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pedido_item_armazem_leitura")),
        sa.CheckConstraint("id = 1", name=op.f("ck_pedido_item_armazem_leitura_uma_linha")),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("pedido_item_armazem_leitura", schema=SCHEMA)
    op.drop_table("pedido_item_armazem", schema=SCHEMA)
