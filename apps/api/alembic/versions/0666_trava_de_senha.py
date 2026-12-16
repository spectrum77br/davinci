"""Senha de 4 números: a trava das tentativas, por pessoa (M-948)

Prévia 167 (15/12/2026). Com 4 números são só 10 mil combinações: 5 erros seguidos bloqueiam a
pessoa por 15 minutos e 10 erros em 24 horas travam até um administrador pôr senha nova. A contagem
fica no banco para valer depois de reiniciar.

ESTRUTURA (só aditiva): a tabela `senha_travas`, uma linha por pessoa, criada vazia:
  - `erros_seguidos`: desde o último acerto (ou o último bloqueio);
  - `erros_em`: a hora de cada erro das últimas 24 horas;
  - `bloqueado_ate`: o fim dos 15 minutos;
  - `travado_em`: preenchido = só volta com senha nova.
Nada retroativo: ninguém nasce travado, as senhas de hoje não mudam e as sessões abertas não caem.

`SET LOCAL lock_timeout`: a chave pede uma trava curta em `users`; com ela presa, a migration
desiste em 5 s em vez de parar a API.

A API nova lê a tabela a cada login: a migration sobe ANTES dela. O código de antes não a usa.

DOWNGRADE: apaga a tabela (quem estava travado volta a poder tentar).

Revision ID: 0666_trava_de_senha
Revises: 0657_reembolso_novo_na_margem
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0666_trava_de_senha"
# na junção: 0665_quem_fez_com_nome
down_revision: str | None = "0657_reembolso_novo_na_margem"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "senha_travas"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("erros_seguidos", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "erros_em",
            postgresql.ARRAY(sa.DateTime(timezone=True)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("bloqueado_ate", sa.DateTime(timezone=True), nullable=True),
        sa.Column("travado_em", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_senha_travas_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_senha_travas")),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_table(TABELA, schema=SCHEMA)
