"""Consórcio — coluna banco, texto livre (M-396, 03/12/2026)

"consórcio. [...] Acrescentar coluna banco antes de crédito": o Banco é digitado
à mão na célula, sem lista e sem ligação com outro cadastro. Nenhuma linha é
preenchida: as de hoje nascem sem banco (NULL).

DOWNGRADE: apaga a coluna e o que foi digitado nela.

DEPLOY: a API nova lê a coluna — rodar a migration ANTES do `up -d` (a API de
antes não liga para a coluna a mais).

Revision ID: 0559_consorcio_banco
Revises: 0558_flex_tag_conta
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0559_consorcio_banco"
down_revision: str | None = "0558_flex_tag_conta"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "davinci"


def upgrade() -> None:
    # Tabela pequena, mas o ADD COLUMN tranca tudo: não esperar atrás de leitura longa.
    op.execute("SET LOCAL lock_timeout = '30s'")
    op.add_column(
        "financeiro_consorcio",
        sa.Column("banco", sa.Text(), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_column("financeiro_consorcio", "banco", schema=SCHEMA)
