"""Cadastros › Usuários grupos: as colunas das tabelas por grupo (09/12/2026)

Pedido do Marco (08 e 09/12/2026): além das telas, o grupo diz quais colunas de cada tabela as
pessoas dele veem, e se elas ficam sem o Layout nessa tabela. Administrador segue vendo tudo.

ESTRUTURA (só aditiva, duas colunas novas):
- `acesso_grupos.colunas` JSONB NOT NULL DEFAULT '{}': só o que foge do padrão, por tabela —
  {"contas": {"ocultas": ["password"], "sem_layout": true}}.
- `users.colunas_grupo` JSONB NULL: o resultado por pessoa (o mais aberto entre os grupos dela
  que abrem a tela), regravado junto com `users.permissions` (services/acesso_grupos).

DADOS: nada muda. Os grupos nascem com `colunas` vazio e as pessoas com `colunas_grupo` NULL:
todo mundo continua vendo todas as colunas, com o Layout de sempre, até um administrador desligar
alguma na janela do grupo.

O código de antes roda igual com estas colunas (não as lê).

DOWNGRADE: para e avisa se algum grupo já tiver coluna desligada (a escolha se perderia e as
pessoas voltariam a ver tudo). Sem nenhuma, tira as duas colunas.

ENCADEAMENTO: vem depois da 0592 (a ponta do main em 09/12/2026). Se outra migration entrar
antes, quem publicar por último troca o `down_revision` (só essa linha e o "Revises" abaixo).

Revision ID: 0593_acesso_grupos_colunas
Revises: 0592_acesso_grupos
Create Date: 2026-12-09
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0593_acesso_grupos_colunas"
down_revision: str | None = "0592_acesso_grupos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

GRUPOS = "acesso_grupos"
USUARIOS = "users"
COLUNAS = "colunas"
COLUNAS_DA_PESSOA = "colunas_grupo"


def upgrade() -> None:
    op.add_column(
        GRUPOS,
        sa.Column(
            COLUNAS,
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        schema=SCHEMA,
    )
    op.add_column(
        USUARIOS,
        sa.Column(COLUNAS_DA_PESSOA, postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    conta = sa.text(
        f'SELECT count(*) FROM "{SCHEMA}".{GRUPOS} WHERE {COLUNAS} <> \'{{}}\'::jsonb'
    )
    grupos = op.get_bind().execute(conta).scalar_one()
    if grupos:
        raise RuntimeError(
            f"A 0593 não desce: {grupos} grupo(s) de usuários têm colunas desligadas e a escolha"
            " se perderia. Nada foi mudado. Confira com o dono antes de voltar."
        )
    op.drop_column(USUARIOS, COLUNAS_DA_PESSOA, schema=SCHEMA)
    op.drop_column(GRUPOS, COLUNAS, schema=SCHEMA)
