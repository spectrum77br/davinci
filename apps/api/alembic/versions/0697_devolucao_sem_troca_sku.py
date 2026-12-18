"""A troca de SKU na devolução acaba: sai `devolutions.troca_sku` (M-1040)

17/12/2026, aprovado pelo dono: o SKU não pode mais ser trocado na devolução (o envio agora tem
vídeos). A condição "Trocado" não se lança mais (a API recusa com 422) e o SKU da troca sai do
banco. Na produção (17/12/2026): 86 linhas Trocado de 4.322 (82 com estoque ok, 4 sem status;
última 12/12).

Fica: `devolutions.troca_condicao` (as linhas antigas Trocado: Conciliação, painel da
Devoluções) e a condição "Trocado" nas linhas antigas. As já lançadas estornam pelo
`estoque_mov_sku`/`estoque_mov_bling_id`; as não lançadas param no robô com o aviso
"Linha antiga Trocado" (sem Bling).

ORDEM: o código NOVO primeiro, em TODOS os containers que usam o model (api, worker, worker_ui,
worker_marketplace, worker_financials, worker_sync, worker_marketing_agent), e só depois esta
migration (`exec api alembic upgrade head`). O código novo não lê a coluna e funciona com ou sem
ela; o de antes lê a coluna em todo `select(Devolution)` e quebra sem ela.

ANTES de subir, guardar uma cópia do que sai (ver o relatório da frente devolucoes-avisos):
    SELECT id, pedido_bling, sku, troca_sku, troca_condicao, condicao_produto, created_at
      FROM davinci.devolutions WHERE troca_sku IS NOT NULL;

`SET LOCAL lock_timeout`: com a tabela presa, a migration desiste em 5 s.

DOWNGRADE: a coluna volta VAZIA (Text, nullable). O que havia não volta.

Revision ID: 0697_devolucao_sem_troca_sku
Revises: 0696_estoque_sem_dia_finalizado
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0697_devolucao_sem_troca_sku"
down_revision: str | None = "0696_estoque_sem_dia_finalizado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f'ALTER TABLE "{SCHEMA}".devolutions DROP COLUMN IF EXISTS troca_sku')


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("devolutions", sa.Column("troca_sku", sa.Text(), nullable=True), schema=SCHEMA)
