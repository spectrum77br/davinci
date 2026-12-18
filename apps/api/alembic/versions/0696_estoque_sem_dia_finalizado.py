"""Controle de Estoque: sai a tabela do fechamento do dia e 4 colunas das movimentações (M-1038)

17/12/2026, aprovado pelo dono (prévia mandada). Saem do banco:

- a tabela `estoque_dia_finalizado` (da 0134). A trava "Total" da aba Envios passa a vir do
  próprio ✓ do envio: dia com `stock_checks` section='envio' e conferido=true é "total". Tirar o
  ✓ faz o dia voltar a ser contado pelos produtos (antes a linha ficava aqui para sempre);
- as colunas `stock_movements.origem`, `saldo_fisico`, `saldo_virtual` e `product_name` (da 0078).
  Nenhuma tela usava: em 17/12/2026, 0 de 58.518 saídas tinham origem (só 1 obs manual tinha).

`stock_checks`, o resto de `stock_movements` e `products.saldo_fisico`/`saldo_virtual_total` NÃO
mudam. Em 17/12/2026 a tabela e o ✓ do envio batiam: 69 dias nos dois, 0 de diferença.

ORDEM: o código NOVO primeiro, em TODOS os containers que usam os models (api, worker,
worker_ui, worker_marketplace, worker_financials, worker_sync, worker_marketing_agent), e só
depois esta migration (`exec api alembic upgrade head`). O código novo não lê nem grava a tabela
e as 4 colunas; o de antes grava as colunas a cada webhook de estoque e a tabela a cada ✓ do
envio, e quebra sem elas.

`SET LOCAL lock_timeout`: com `stock_movements` (o webhook grava nela) presa, a migration desiste
em 5 s.

DOWNGRADE: a tabela e as 4 colunas voltam, VAZIAS (o que havia não volta).

Revision ID: 0696_estoque_sem_dia_finalizado
Revises: 0695_reembolso_sem_operacao
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0696_estoque_sem_dia_finalizado"
down_revision: str | None = "0695_reembolso_sem_operacao"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
COLUNAS = ("origem", "saldo_fisico", "saldo_virtual", "product_name")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f'DROP TABLE IF EXISTS "{SCHEMA}".estoque_dia_finalizado')
    for coluna in COLUNAS:
        op.drop_column("stock_movements", coluna, schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for coluna, tipo in (
        ("product_name", sa.Text()),
        ("origem", sa.Text()),
        ("saldo_fisico", sa.Numeric(14, 2)),
        ("saldo_virtual", sa.Numeric(14, 2)),
    ):
        op.add_column("stock_movements", sa.Column(coluna, tipo, nullable=True), schema=SCHEMA)
    op.create_table(
        "estoque_dia_finalizado",
        sa.Column("data", sa.Date(), primary_key=True),
        sa.Column(
            "finalizado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema=SCHEMA,
    )
