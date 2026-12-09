"""Cadastro manual de contas a receber, independente dos saldos do Valuation."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "0592_contas_a_receber"
down_revision = "0591_zap_bloqueio_pausa"
branch_labels = None
depends_on = None

SCHEMA = "davinci"
TABELA = "financeiro_contas_a_receber"


def upgrade() -> None:
    op.create_table(
        TABELA,
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("descricao", sa.Text(), nullable=False),
        sa.Column("pagador", sa.Text()),
        sa.Column("valor", sa.Numeric(14, 2), nullable=False),
        sa.Column("vencimento", sa.Date(), nullable=False),
        sa.Column("data_recebimento", sa.Date()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("valor > 0", name="valor_positivo"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_financeiro_contas_a_receber_vencimento", TABELA, ["vencimento"], schema=SCHEMA
    )
    op.execute(
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{TABELA}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def downgrade() -> None:
    op.drop_table(TABELA, schema=SCHEMA)
