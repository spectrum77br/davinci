"""Quando a reclamação do Atendimento virou chamado (M-822)

Pedido M-822 do Harry (12/12/2026): toda reclamação, mediação, disputa ou devolução do cliente
que o DaVinci já lê (ML, Shopee, TikTok) vira chamado em Robô na tela Chamados — com a chave
CHAMADOS_ATENDIMENTO_ATIVA (nasce desligada). "Uma vez só": a linha guarda quando o chamado
foi aberto, e o chamado excluído não volta.

ESTRUTURA (só aditiva):
  - `atendimento_reclamacoes.chamado_aberto_em` timestamptz NULL.
As linhas que existem ficam com NULL: nada retroativo (com a chave desligada nada é gravado).

DOWNGRADE: tira a coluna.

Revision ID: 0631_atendimento_reclamacoes_chamado
Revises: 0617_plataformas
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0631_atendimento_reclamacoes_chamado"
down_revision: str | None = "0617_plataformas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "atendimento_reclamacoes"
COLUNA = "chamado_aberto_em"


def upgrade() -> None:
    # A leitura das reclamações grava a tabela de 10 em 10 min: sem esperar mais que 5 s.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA, sa.Column(COLUNA, sa.DateTime(timezone=True), nullable=True), schema=SCHEMA
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
