"""Cadastros › Venda › Equipe: o Fornecedor da equipe (M-946, Prévia 165 F)

Eduardo, 15/12/2026: "Na tabela Cadastro, Venda, Equipe, acrescente uma coluna Fornecedor."

ESTRUTURA (só aditiva): `equipes.fornecedor_id`, o cadastro de Cadastros › Financeiro › Fornecedor
(`financeiro_agentes`, papel fornecedor), opcional. RESTRICT, como nas contas do Financeiro: o
fornecedor usado em equipe não sai do cadastro (a tela diz em quantas ele está). Sem carga: as
equipes nascem sem fornecedor.

`lock_timeout` curto: se algo segurar a tabela, desiste em 5 s e é só rodar de novo.

DOWNGRADE: tira a coluna, a chave e o índice (o fornecedor de cada equipe se perde).

Revision ID: 0661_equipes_fornecedor
Revises: 0660_admin_sem_equipe
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0661_equipes_fornecedor"
down_revision: str | None = "0660_admin_sem_equipe"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "equipes"
COLUNA = "fornecedor_id"
FK = "fk_equipes_fornecedor_id_financeiro_agentes"
IX = "ix_equipes_fornecedor_id"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA, sa.Column(COLUNA, postgresql.UUID(as_uuid=True), nullable=True), schema=SCHEMA
    )
    op.create_foreign_key(
        op.f(FK),
        TABELA,
        "financeiro_agentes",
        [COLUNA],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="RESTRICT",
    )
    op.create_index(op.f(IX), TABELA, [COLUNA], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index(op.f(IX), table_name=TABELA, schema=SCHEMA)
    op.drop_constraint(op.f(FK), TABELA, schema=SCHEMA, type_="foreignkey")
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
