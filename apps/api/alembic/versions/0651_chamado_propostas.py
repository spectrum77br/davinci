"""O que o Gerente de Chamados responderia em cada chamado

Marco, 14/12/2026: o gerente de chamados novo (OpenBot) lê os mesmos casos que a IA de Chamado e
"já marca ali o que responderia e bota no DaVinci", enquanto não responde por conta própria.

ESTRUTURA (só uma tabela nova, vazia): `chamado_propostas`, uma linha por chamado (única por
`chamado_id`; a proposta nova troca a anterior). Some junto com o chamado (ON DELETE CASCADE) e
guarda qual cérebro escreveu (ON DELETE SET NULL). Nada do que existe lê esta tabela: não é
mensagem, não é análise, não entra em contador e não reacorda caso. O código de antes não a usa.

`SET LOCAL lock_timeout`: as chaves pedem uma trava curta em `chamados` e em `chamados_cerebros`.

DOWNGRADE: apaga a tabela (as propostas são rascunho do gerente; nada enviado depende delas).

Revision ID: 0651_chamado_propostas
Revises: 0650_devolucao_pedido_financeiro
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0651_chamado_propostas"
down_revision: str | None = "0650_devolucao_pedido_financeiro"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "chamado_propostas"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    agora = sa.text("now()")
    op.create_table(
        TABELA,
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "chamado_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.chamados.id",
                ondelete="CASCADE",
                name=op.f(f"fk_{TABELA}_chamado_id_chamados"),
            ),
            nullable=False,
        ),
        sa.Column(
            "cerebro_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.chamados_cerebros.id",
                ondelete="SET NULL",
                name=op.f(f"fk_{TABELA}_cerebro_id_chamados_cerebros"),
            ),
            nullable=True,
        ),
        sa.Column("cerebro_nome", sa.Text(), nullable=True),
        sa.Column("ficha", sa.Text(), nullable=True),
        sa.Column("trava", sa.Text(), nullable=True),
        sa.Column("faria", sa.Text(), nullable=False),
        sa.Column("texto", sa.Text(), nullable=True),
        sa.Column("prova", sa.Text(), nullable=True),
        sa.Column("por_onde", sa.Text(), nullable=True),
        sa.Column("diferente", sa.Text(), nullable=True),
        sa.Column("se_nao", sa.Text(), nullable=True),
        sa.Column("proxima_olhada", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=agora),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=agora),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABELA}")),
        sa.UniqueConstraint("chamado_id", name=op.f(f"uq_{TABELA}_chamado_id")),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_table(TABELA, schema=SCHEMA)
