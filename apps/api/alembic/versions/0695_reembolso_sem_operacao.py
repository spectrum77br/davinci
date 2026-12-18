"""A "Operação" do Reembolso antigo sai do banco (M-1039)

17/12/2026, aprovado pelo dono: "A equipe não passa mais mensagem nenhuma. Tudo é feito por um
processo novo; o fornecedor é cadastrado e o Pix fica no cadastro. Pode excluir." Sai
`refunds.operacao` (o texto "Operação" da tela Reembolso antiga, que saiu na M-1036; nasceu na
0065). A tabela `refunds` e as outras colunas ficam.

Muda só na exclusão da Devolução (services/devolucao_exclusao.py): o refund antigo que tinha texto
APENAS na Operação deixa de ser protegido e, entre refunds do mesmo custo, conta como "ninguém
mexeu". A observação, o chamado, o conferido e o resto da trava continuam.

Nenhuma VIEW nem função SQL lê a coluna (conferido na produção em 17/12/2026). A "operacao" de
outras tabelas (historico, nfse, companies, prioridade_estoque_movimentos) NÃO muda.

Na produção (17/12/2026): 139 de 1.493 refunds com a Operação preenchida. O texto some de vez
(a coordenadora guarda uma cópia antes; consulta no relatório da frente).

ORDEM: o código NOVO primeiro, em TODOS os containers que usam os models (api, worker, worker_ui,
worker_marketplace, worker_financials, worker_sync, worker_marketing_agent), e só depois esta
migration (`exec api alembic upgrade head`). O código novo não lê a coluna e funciona com ou sem
ela; o de antes lê a coluna em todo `select(Refund)` e quebra sem ela.

`SET LOCAL lock_timeout`: com a tabela de reembolsos presa, a migration desiste em 5 s.

DOWNGRADE: a coluna volta, VAZIA (Text, aceita nulo).

Revision ID: 0695_reembolso_sem_operacao
Revises: 0694_produtos_sem_observacao
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0695_reembolso_sem_operacao"
down_revision: str | None = "0694_produtos_sem_observacao"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column("refunds", "operacao", schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("refunds", sa.Column("operacao", sa.Text(), nullable=True), schema=SCHEMA)
