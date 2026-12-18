"""A observação do produto sai do banco (M-1041)

17/12/2026, aprovado pelo dono: "Não existe campo observação em produto. Não estamos colocando
nada em observação do produto." Sai `products.observation` (nasceu na 0004). Ninguém mais grava
nela: a criação do produto, a leitura do Bling (`parse_bling_product` não devolve mais as
`observacoes`), o robô de sincronização, a criação automática pelo Bling e o Copiar linha.

A "observation" de OUTRAS tabelas NÃO muda: Tabela de Preços (`pricing_accounts.observation`,
`observation2`, `observation3`) e Cadastros › Contas (`store_info.observation`).

Na produção (17/12/2026): 0 de 2.801 produtos com a observação preenchida. Nada se perde.

ORDEM: o código NOVO primeiro, em TODOS os containers que usam os models (api, worker, worker_ui,
worker_marketplace, worker_financials, worker_sync, worker_marketing_agent), e só depois esta
migration (`exec api alembic upgrade head`). O código novo não lê a coluna e funciona com ou sem
ela; o de antes lê a coluna em todo `select(Product)` e quebra sem ela.

`SET LOCAL lock_timeout`: com a tabela de produtos presa, a migration desiste em 5 s.

DOWNGRADE: a coluna volta, VAZIA (Text, aceita nulo).

Revision ID: 0694_produtos_sem_observacao
Revises: 0693_produtos_organizar_colunas_vazias
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0694_produtos_sem_observacao"
down_revision: str | None = "0693_produtos_organizar_colunas_vazias"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column("products", "observation", schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("products", sa.Column("observation", sa.Text(), nullable=True), schema=SCHEMA)
