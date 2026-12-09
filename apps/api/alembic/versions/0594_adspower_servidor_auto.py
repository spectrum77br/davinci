"""Perfil novo do AdsPower vira servidor sozinho (09/12/2026)

Pedido do dono (09/12/2026): os perfis criados no AdsPower não apareciam em "selecione um servidor
disponível" (a lista sai de Cadastros › Contas servidor, e ninguém cadastrava). "Mas tem que deixar
automático também, para quando cair aparecer lá."

ESTRUTURA (só aditiva, uma tabela nova):
- `adspower_servidor_auto`: um perfil do AdsPower (user_id k1...) que o robô já viu como novo, com o
  cadastro que ele criou (`cadastro_id`, NULL quando o cadastro já existia ou foi apagado). Serve
  para o robô não recolocar um servidor que uma pessoa apagou de propósito.

DADOS: nada muda. A tabela nasce vazia; o cadastro em si fica em `cadastros`, como o feito à mão.

O código de antes roda igual com a tabela (não a lê). O Histórico não põe gatilho nela
(historico/sql.EXCLUIDAS: escrita só pela máquina).

DOWNGRADE: apaga a tabela. Os cadastros que o robô criou ficam (são servidores normais).

ENCADEAMENTO: vem depois da 0593 (a ponta do main em 09/12/2026). Se outra migration entrar antes,
quem publicar por último troca o `down_revision` (só essa linha e o "Revises" abaixo).

Revision ID: 0594_adspower_servidor_auto
Revises: 0593_acesso_grupos_colunas
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0594_adspower_servidor_auto"
down_revision: str | None = "0593_acesso_grupos_colunas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "adspower_servidor_auto"


def upgrade() -> None:
    op.create_table(
        TABELA,
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("profile_no", sa.Text(), nullable=False),
        sa.Column("nome", sa.Text(), nullable=True),
        sa.Column("cadastro_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "visto_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["cadastro_id"],
            [f"{SCHEMA}.cadastros.id"],
            name=op.f("fk_adspower_servidor_auto_cadastro_id_cadastros"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_adspower_servidor_auto")),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table(TABELA, schema=SCHEMA)
