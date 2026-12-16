"""A senha de cada gerente do OpenBot na porta de leitura

Eduardo, 14/12/2026: porta de leitura dos gerentes do OpenBot. Cada gerente lê, com senha própria,
o que é das áreas dele: ocorrências dos robôs, trabalhos que falharam, alertas, Tarefas e Resumo.

ESTRUTURA (só uma tabela nova, vazia): `gerente_agentes`, uma linha por senha (o nome, único entre
os gerentes ativos, as áreas que ela lê e a digital sha256 da senha, única em tudo). `api_toda` =
a senha entra na API inteira, como o usuário `user_id` (Eduardo, 15/12/2026). `created_by` =
o administrador que cadastrou (ON DELETE SET NULL: a pessoa apagada não derruba o gerente). Nada do
que existe lê esta tabela e o código de antes não a usa.

`SET LOCAL lock_timeout`: a chave pede uma trava curta em `users`.

DOWNGRADE: apaga a tabela (as senhas deixam de valer; nada do negócio depende delas).

Revision ID: 0658_gerente_agentes
Revises: 0657_reembolso_novo_na_margem
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0658_gerente_agentes"
down_revision: str | None = "0657_reembolso_novo_na_margem"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "gerente_agentes"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    agora = sa.text("now()")
    op.create_table(
        TABELA,
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("areas", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("api_toda", sa.Boolean(), nullable=False, server_default=sa.text("false")),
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
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.users.id",
                ondelete="SET NULL",
                name=op.f(f"fk_{TABELA}_created_by_users"),
            ),
            nullable=True,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=agora),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=agora),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABELA}")),
        sa.UniqueConstraint("token_hash", name=op.f(f"uq_{TABELA}_token_hash")),
        schema=SCHEMA,
    )
    op.create_index(
        op.f(f"uq_{TABELA}_nome"),
        TABELA,
        [sa.text("lower(nome)")],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_table(TABELA, schema=SCHEMA)
