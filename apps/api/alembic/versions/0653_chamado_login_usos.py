"""Registro de cada login de loja entregue ao Gerente de Chamados

Marco, 15/12/2026: "daria pra ele logar nas contas pegando os dados da loja no davinci" / "Sim,
faz". Quando a sessão da loja cai no perfil do AdsPower, o gerente de chamados (OpenBot) pede o
usuário e a senha que já estão na tela Lojas (`store_info`) e preenche a página de login.

ESTRUTURA (só uma tabela nova, vazia): `chamado_login_usos`, uma linha por entrega: qual cérebro
pediu, qual loja, plataforma, número do perfil do AdsPower e, depois, o que a ferramenta contou em
`resultado`. A senha NUNCA é gravada aqui. A rota usa a tabela também como freio (uma entrega por
loja por dia). Cérebro ou loja apagados não levam o registro embora (ON DELETE SET NULL). Nada do
que existe lê esta tabela.

`SET LOCAL lock_timeout`: as chaves pedem uma trava curta em `chamados_cerebros` e em
`store_info`.

DOWNGRADE: apaga a tabela (perde só o registro dos usos; nenhuma loja muda).

Revision ID: 0653_chamado_login_usos
Revises: 0652_automacao_registro_brinde
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0653_chamado_login_usos"
down_revision: str | None = "0652_automacao_registro_brinde"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "chamado_login_usos"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    agora = sa.text("now()")
    op.create_table(
        TABELA,
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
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
        sa.Column(
            "store_info_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.store_info.id",
                ondelete="SET NULL",
                name=op.f(f"fk_{TABELA}_store_info_id_store_info"),
            ),
            nullable=True,
        ),
        sa.Column("plataforma", sa.Text(), nullable=False),
        sa.Column("perfil", sa.Text(), nullable=False),
        sa.Column("conta", sa.Text(), nullable=True),
        sa.Column("resultado", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=agora),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=agora),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABELA}")),
        schema=SCHEMA,
    )
    op.create_index(
        op.f(f"ix_{TABELA}_store_info_id_created_at"),
        TABELA,
        ["store_info_id", "created_at"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index(op.f(f"ix_{TABELA}_store_info_id_created_at"), table_name=TABELA, schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
