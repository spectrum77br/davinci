"""Guarda a fotografia do Estoque usado em Pedidos na conferência do dia."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0592_conferencia_catalogo"
down_revision = "0591_zap_bloqueio_pausa"
branch_labels = None
depends_on = None
SCHEMA = "davinci"


def upgrade() -> None:
    op.add_column(
        "stock_checks", sa.Column("estoque_catalogo", JSONB(), nullable=True), schema=SCHEMA
    )


def downgrade() -> None:
    op.drop_column("stock_checks", "estoque_catalogo", schema=SCHEMA)
