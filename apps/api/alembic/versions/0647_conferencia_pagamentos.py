"""O que a Conferência do Estoque já pagou (M-870)

Pedido M-870 do dono (14/12/2026, Prévia 155): o botão Financeiro da Estoque › Conferência gera uma
conta a pagar por armazém (pedidos conferidos × valor de envio do armazém) e guarda o que foi pago.

ESTRUTURA (só uma tabela nova, vazia): `conferencia_pagamentos`, uma linha por armazém × pedido
pago (única por pedido + armazém), com o dia em que o pedido contava, a conta gerada (ON DELETE SET
NULL: excluir a conta em Financeiro › Contas libera os pedidos) e quando e quem lançou. O código
novo funciona sem ela (nada pago, sem a coluna Financeiro) e o de antes não a lê.

`SET LOCAL lock_timeout`: as chaves pedem uma trava curta em `financeiro_contas` e em `users`.

DOWNGRADE: para e avisa se houver pagamento gravado (perderia o que já foi pago).

Revision ID: 0647_conferencia_pagamentos
Revises: 0646_tag_envio_fornecedor
Create Date: 2026-12-14
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0647_conferencia_pagamentos"
down_revision: str | None = "0646_tag_envio_fornecedor"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "conferencia_pagamentos"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tag", sa.Text(), nullable=False),
        sa.Column("pedido_numero", sa.Text(), nullable=False),
        sa.Column("dia", sa.Date(), nullable=False),
        sa.Column(
            "financeiro_conta_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.financeiro_contas.id",
                ondelete="SET NULL",
                name=op.f(f"fk_{TABELA}_financeiro_conta_id_financeiro_contas"),
            ),
            nullable=True,
        ),
        sa.Column(
            "lancado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.users.id",
                ondelete="SET NULL",
                name=op.f(f"fk_{TABELA}_user_id_users"),
            ),
            nullable=True,
        ),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABELA}")),
        sa.UniqueConstraint("pedido_numero", "tag", name=op.f(f"uq_{TABELA}_pedido_numero_tag")),
        schema=SCHEMA,
    )
    op.create_index(
        op.f(f"ix_{TABELA}_financeiro_conta_id"), TABELA, ["financeiro_conta_id"], schema=SCHEMA
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    bind = op.get_bind()
    n = bind.execute(sa.text(f'SELECT count(*) FROM "{SCHEMA}".{TABELA}')).scalar_one()
    if n:
        raise RuntimeError(
            f"{TABELA} tem {n} pagamento(s) gravado(s): o downgrade perderia o que a Conferência"
            " já pagou. Apague as linhas à mão se for isso mesmo."
        )
    op.drop_index(op.f(f"ix_{TABELA}_financeiro_conta_id"), table_name=TABELA, schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
