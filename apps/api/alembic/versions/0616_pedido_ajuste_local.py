"""O Alterar e a lixeira do painel do pedido guardados só no DaVinci

Pedido do Marco (11/12/2026): "alterar tem que alterar no DaVinci e mostrar que alterou, não tem
mais Bling". O Alterar e a lixeira dos produtos vendidos gravavam o pedido inteiro na conta de
origem; desde 10/12 o código do item chega sem o armazém (dg1031+a001), a conta não tem esse
produto e recusa a gravação. O Incluir já entra só pelo DaVinci (0613, `pedido_item_local`).

ESTRUTURA (só aditiva, nada muda no que existe):
  * `pedido_ajuste_local`: cada mudança feita num item vendido (trocar o código, ou tirar o item
    passando o valor a outro). O espelho do pedido (`bling_orders`) é reescrito a cada leitura da
    conta de origem; `upsert_order` refaz estas mudanças, na ordem do id, sobre o pedido lido
    (services/pedido_ajustes_locais).

DOWNGRADE: apaga a tabela (o espelho volta ao que a conta devolve na leitura seguinte de cada
pedido).

Revision ID: 0616_pedido_ajuste_local
Revises: 0615_reembolsos
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0616_pedido_ajuste_local"
down_revision: str | None = "0615_reembolsos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.create_table(
        "pedido_ajuste_local",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("bling_id", sa.BigInteger(), nullable=False),
        sa.Column("numero", sa.Text(), nullable=True),
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column("codigo", sa.Text(), nullable=False),
        sa.Column("codigo_novo", sa.Text(), nullable=True),
        sa.Column("descricao_nova", sa.Text(), nullable=True),
        sa.Column("codigo_recebe", sa.Text(), nullable=True),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("criado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("desfeito_em", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["criado_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_pedido_ajuste_local_criado_por_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pedido_ajuste_local")),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_pedido_ajuste_local_bling_id", "pedido_ajuste_local", ["bling_id"], schema=SCHEMA
    )


def downgrade() -> None:
    op.drop_index(
        "ix_pedido_ajuste_local_bling_id", table_name="pedido_ajuste_local", schema=SCHEMA
    )
    op.drop_table("pedido_ajuste_local", schema=SCHEMA)
