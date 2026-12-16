"""A Equipe única e o Duoke saem do usuário (M-977)

16/12/2026, Prévia 172 (5 de 6), decisão do dono: "Apagar de vez". Saem do banco:

- `users.commercial_team` (a Equipe única da janela da pessoa) e a chave dela para
  `equipes.numero` (`fk_users_commercial_team_equipes`, da 0659). As Equipes do bloco Contas
  (`users.sales_teams`) ficam e fazem o papel dela, também na Cobrança das Tarefas;
- `users.duoke` (ninguém lia).

A Equipe da CONTA (`store_info.commercial_team`) NÃO muda.

Na produção (16/12/2026): Equipe preenchida em 4 usuários e Duoke em 10. O valor some de vez.

ORDEM: o código NOVO primeiro, em TODOS os containers que usam o model (api, worker, worker_ui,
worker_marketplace, worker_financials, worker_sync, worker_marketing_agent), e só depois esta
migration (`exec api alembic upgrade head`). O código novo não lê as duas colunas e funciona com ou
sem elas; o de antes lê as duas em todo `select(User)` (até no login) e quebra sem elas.

`SET LOCAL lock_timeout`: com a tabela de usuários presa, a migration desiste em 5 s.

DOWNGRADE: as duas colunas e a chave voltam, VAZIAS (o que havia não volta).

Revision ID: 0676_usuario_sem_equipe_unica_e_duoke
Revises: 0675_financeiro_agente_modelos (reencadeada na junção de M-971 a M-978)
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0676_usuario_sem_equipe_unica_e_duoke"
down_revision: str | None = "0675_financeiro_agente_modelos"  # 16/12/2026: reencadeada na junção
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
FK = "fk_users_commercial_team_equipes"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f'ALTER TABLE "{SCHEMA}".users DROP CONSTRAINT IF EXISTS {FK}')
    op.drop_column("users", "commercial_team", schema=SCHEMA)
    op.drop_column("users", "duoke", schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("users", sa.Column("duoke", sa.String(255), nullable=True), schema=SCHEMA)
    op.add_column("users", sa.Column("commercial_team", sa.Integer(), nullable=True), schema=SCHEMA)
    op.create_foreign_key(
        FK,
        "users",
        "equipes",
        ["commercial_team"],
        ["numero"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="RESTRICT",
    )
