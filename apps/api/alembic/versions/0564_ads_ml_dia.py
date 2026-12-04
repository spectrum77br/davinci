"""Ads do Mercado Livre por dia: venda, unidades e a divisão entre os centros (M-426)

Falta no Resumo da Conferência (modos diário, quinzenal e mensal): Vendas Ads, Conversão Ads e o Ads
do Mercado Livre separado em Celular e Eletro. O total do dia já mora em `marketing_gasto_dia`
(M-433: nunca em `conferencia_dia`); o que falta entra do lado dele.

ESTRUTURA: seis colunas que aceitam nulo (nulo = não lido):
  • `vendas_ads`, `impressoes`, `cliques`, `unidades`: gravadas pela coleta do Marketing;
  • `por_centro`: o total do dia em cada centro de custo da conta, e `separado_em`, quando foi feito
    (services/conferencia_shopee/ads_ml.py).

Nenhuma linha é mudada: `gasto_ads` (o Investimento do Faturamento) fica como está. O código de
antes roda igual com as colunas novas.

`SET LOCAL lock_timeout`: a tabela é lida pelo Faturamento e gravada pela coleta. Se estourar, nada
mudou: é só rodar de novo.

DOWNGRADE: apaga as seis colunas (o Mercado Livre devolve os 90 dias de novo).

Revision ID: 0564_ads_ml_dia
Revises: 0561_conferencia_dia
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0564_ads_ml_dia"
down_revision: str | None = "0561_conferencia_dia"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "marketing_gasto_dia"
COLUNAS = {
    "vendas_ads": sa.Numeric(12, 2),
    "impressoes": sa.Integer(),
    "cliques": sa.Integer(),
    "unidades": sa.Integer(),
    "por_centro": postgresql.JSONB(),
    "separado_em": sa.DateTime(timezone=True),
}


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for nome, tipo in COLUNAS.items():
        op.add_column(TABELA, sa.Column(nome, tipo, nullable=True), schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    for nome in COLUNAS:
        op.drop_column(TABELA, nome, schema=SCHEMA)
