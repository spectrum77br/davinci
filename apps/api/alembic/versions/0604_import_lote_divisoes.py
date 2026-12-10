"""A divisão do lote fechado da Compras entre os armazéns (M-739)

Pedido M-739 (10/12/2026): fechar o lote lança a Entrada só no Estoque do DaVinci, dividida entre
os armazéns escolhidos para cada produto.

ESTRUTURA (só uma tabela nova, aditiva): `import_lote_divisoes`, uma linha por item do lote e
armazém — a quantidade que entra ali, a situação da Entrada ('pendente', 'lancada', 'erro'), o
motivo do erro e o número da Entrada. Some com o lote ou com o item (CASCADE). Nenhuma tabela de
antes é tocada; os lotes fechados antes ficam sem divisão.

`SET LOCAL lock_timeout`: as chaves para `import_lotes` e `import_lote_items` pedem uma trava curta
nelas.

DOWNGRADE: apaga a tabela (a divisão gravada se perde; lotes e Entradas não são tocados).

Revision ID: 0604_import_lote_divisoes
Revises: 0603_composicao_texto_descricao
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0604_import_lote_divisoes"
down_revision: str | None = "0603_composicao_texto_descricao"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "import_lote_divisoes"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "lote_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.import_lotes.id",
                ondelete="CASCADE",
                name=op.f(f"fk_{TABELA}_lote_id_import_lotes"),
            ),
            nullable=False,
        ),
        sa.Column(
            "item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.import_lote_items.id",
                ondelete="CASCADE",
                name=op.f(f"fk_{TABELA}_item_id_import_lote_items"),
            ),
            nullable=False,
        ),
        sa.Column("armazem", sa.String(20), nullable=False),
        sa.Column("quantidade", sa.Integer(), nullable=False),
        sa.Column("situacao", sa.String(12), nullable=False, server_default=sa.text("'pendente'")),
        sa.Column("erro", sa.Text(), nullable=True),
        sa.Column("entrada", sa.String(40), nullable=True),
        sa.Column("lancado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABELA}")),
        sa.UniqueConstraint("item_id", "armazem", name="uq_import_lote_divisoes_item_armazem"),
        schema=SCHEMA,
    )
    op.create_index(op.f(f"ix_{TABELA}_lote_id"), TABELA, ["lote_id"], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index(op.f(f"ix_{TABELA}_lote_id"), table_name=TABELA, schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
