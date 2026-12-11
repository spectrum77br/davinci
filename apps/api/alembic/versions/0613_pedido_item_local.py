"""Item que o DaVinci põe no pedido sem passar pela conta de origem (o brinde)

Pedido do Marco (11/12/2026): "o estoque também é em Estoque no DaVinci, o pedido é em Pedidos no
DaVinci; alterar tem que alterar no DaVinci e mostrar que alterou, não tem mais Bling". O brinde do
pedido não pago era posto por um PUT no pedido do Bling; desde 10/12 o código do item chega sem o
armazém (dg057+a001), o Bling não tem esse produto e recusou o PUT ("Não é possível integrar o
estoque…"): o brinde não entrou em lugar nenhum.

ESTRUTURA (só aditiva, nada muda no que existe):
  * `pedido_item_local`: o item que só o DaVinci conhece (pedido, código já com o armazém de onde
    sai, quantidade, valor, origem, a decisão da Margem com que a linha nasce). O espelho do pedido
    (`bling_orders`) é reescrito a cada leitura da conta de origem; `upsert_order` passa a pôr
    estes itens no fim do pedido toda vez (services/pedido_itens_locais). Tabela à parte, e não
    coluna em `bling_orders`: lá cada linha é um item que veio da conta.

DOWNGRADE: apaga a tabela (as linhas do espelho saem na leitura seguinte de cada pedido).

Revision ID: 0613_pedido_item_local
Revises: 0612_pricing_tarefas_contas
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0613_pedido_item_local"
down_revision: str | None = "0612_pricing_tarefas_contas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.create_table(
        "pedido_item_local",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("bling_id", sa.BigInteger(), nullable=False),
        sa.Column("numero", sa.Text(), nullable=True),
        sa.Column("item_codigo", sa.Text(), nullable=False),
        sa.Column("descricao", sa.Text(), nullable=True),
        sa.Column("unidade", sa.Text(), nullable=True),
        sa.Column("quantidade", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("valor", sa.Numeric(12, 2), nullable=False),
        sa.Column("produto_id", sa.BigInteger(), nullable=True),
        sa.Column("origem", sa.Text(), nullable=False),
        sa.Column("pino", sa.Text(), nullable=True),
        sa.Column("pino_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("criado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("removido_em", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["pino_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_pedido_item_local_pino_por_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["criado_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_pedido_item_local_criado_por_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pedido_item_local")),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_pedido_item_local_vivo",
        "pedido_item_local",
        ["bling_id", "origem", "item_codigo"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("removido_em IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_pedido_item_local_vivo", table_name="pedido_item_local", schema=SCHEMA)
    op.drop_table("pedido_item_local", schema=SCHEMA)
