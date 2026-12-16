"""A telinha da senha nova: quem tem a senha de antes dos 4 números

16/12/2026 (Eduardo: "vai aparecer uma telinha para todos os nossos usuarios para trocar a senha
quando atualizarmos"). `users.pedir_senha_nova` = o site pede a senha nova quando a pessoa abre.

DADO: marca quem já tem senha, menos o usuário do Gerentão e os de sistema, que não entram pela
tela. Nenhuma senha muda e nenhuma sessão cai.

O código de antes não lê a coluna, e o valor padrão serve a quem ele incluir: a migration sobe ANTES
da API nova. DOWNGRADE: tira a coluna (a telinha some; quem já trocou fica com a senha nova).

Revision ID: 0671_pedir_senha_nova
Revises: 0670_apagar_usuarios_suspensos
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0671_pedir_senha_nova"
down_revision: str | None = "0670_apagar_usuarios_suspensos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        "users",
        sa.Column("pedir_senha_nova", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        schema=SCHEMA,
    )
    op.execute(
        f"""
        UPDATE "{SCHEMA}".users SET pedir_senha_nova = true
         WHERE password_hash IS NOT NULL
           AND open_id NOT LIKE 'gerente:%' AND open_id NOT LIKE 'system:%'
        """
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column("users", "pedir_senha_nova", schema=SCHEMA)
