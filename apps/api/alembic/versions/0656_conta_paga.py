"""Financeiro › Contas › Pagar: a baixa da conta (o botão Pago)

Pedido do Eduardo (15/12/2026): depois de fazer o PIX não havia como dar baixa. A única saída era
excluir a conta, e a excluída devolve o reembolso para "Gerar conta" (daria para pagar de novo).

ESTRUTURA (só aditiva, em `financeiro_contas`, tudo NULL e sem default):
  - `pago_em`: o dia do pagamento; vazio = em aberto;
  - `pago_por`: quem deu a baixa (a pessoa apagada não leva a conta embora: ON DELETE SET NULL);
  - checagem: só a conta a PAGAR tem baixa.
Nada retroativo: as contas de hoje continuam em aberto.

`SET LOCAL lock_timeout`: a chave pede uma trava curta em `users`; com ela presa, a migration
desiste em 5 s em vez de parar a API.

A API e os workers novos leem as colunas: a migration sobe ANTES deles. O código de antes não as
usa.

DOWNGRADE: tira a checagem, a chave e as 2 colunas (perde as baixas).

Revision ID: 0656_conta_paga
Revises: 0655_amazon_agente_automatico
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0656_conta_paga"
down_revision: str | None = "0655_amazon_agente_automatico"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "financeiro_contas"
CK_SO_PAGAR = "ck_financeiro_contas_pago_so_a_pagar"
FK_PAGO_POR = "fk_financeiro_contas_pago_por_users"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABELA, sa.Column("pago_em", sa.Date(), nullable=True), schema=SCHEMA)
    op.add_column(
        TABELA, sa.Column("pago_por", postgresql.UUID(as_uuid=True), nullable=True), schema=SCHEMA
    )
    op.execute(
        f'ALTER TABLE "{SCHEMA}".{TABELA} ADD CONSTRAINT {CK_SO_PAGAR} '
        "CHECK (pago_em IS NULL OR tipo = 'pagar')"
    )
    op.create_foreign_key(
        op.f(FK_PAGO_POR),
        TABELA,
        "users",
        ["pago_por"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_constraint(op.f(FK_PAGO_POR), TABELA, schema=SCHEMA, type_="foreignkey")
    op.execute(f'ALTER TABLE "{SCHEMA}".{TABELA} DROP CONSTRAINT IF EXISTS {CK_SO_PAGAR}')
    op.drop_column(TABELA, "pago_por", schema=SCHEMA)
    op.drop_column(TABELA, "pago_em", schema=SCHEMA)
