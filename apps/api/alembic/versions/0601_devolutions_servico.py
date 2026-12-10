"""Serviço do lançamento Manutenção da Devolução (M-694)

Pedido M-694 do Harry (Prévia 130, Parte B, aprovada pelo dono em 09/12/2026): a subaba
Manutenção do Pedidos lista os lançamentos Manutenção da Devolução com Técnico, Serviço e Valor,
gravados no MESMO lançamento ("Criar o campo servico no lançamento"). O Técnico já existe
(`devolutions.tecnico`) e o Valor é o `custo_manutencao`; falta o Serviço. A condição de volta e
quem finalizou são da M-695.

ESTRUTURA (só aditiva): a coluna `devolutions.servico` (text, NULL por padrão). Os lançamentos
que existem ficam com NULL (o "—" da tela): nada retroativo. O nome vem do cadastro de Serviço
(Cadastros › Pedidos, P-683), ainda não feito.

DOWNGRADE: tira a coluna.

Revision ID: 0601_devolutions_servico
Revises: 0600_celulares
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0601_devolutions_servico"
down_revision: str | None = "0600_celulares"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "devolutions"
COLUNA = "servico"


def upgrade() -> None:
    # A devolutions é lida e gravada o dia todo: sem esperar mais que 5 s pela trava da tabela.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABELA, sa.Column(COLUNA, sa.Text(), nullable=True), schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
