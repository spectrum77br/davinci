"""Tabela de Preços › Tarefas: tarefa 1x por semana no dia escolhido (M-345)

Pedido M-345 do dono (03/12/2026): "fazer filtro de 1x por semana, tirar opçao de 12x e 24x ao
dia". Aqui só o banco: a coluna do dia da semana. Tirar o 12x e o 24x é do código (só o que se
grava de novo; a tarefa 12x/24x gravada segue disparando), sem mexer na CHECK de vezes da 0542.

ESTRUTURA (só aditiva): `pricing_tarefas.dia_da_semana` SMALLINT NULL, sem padrão, com a CHECK
`dia_da_semana BETWEEN 0 AND 6` (0 = segunda … 6 = domingo, o `date.weekday()` do Python).
Vazia = diária, como hoje. Nenhuma linha muda (as 4 tarefas da produção ficam diárias). O ADD
COLUMN sem padrão é só metadado; a CHECK lê a tabela (poucas linhas, todas NULL).

A equipe aplica esta migration ANTES de publicar o código novo: o modelo PricingTarefa passa a
pedir a coluna em todo SELECT da tarefa (a sub-aba Tarefas e o disparo do worker, a cada 5 min).
Com a coluna e o código de antes, nada muda (o código de antes não lê a coluna).

`SET LOCAL lock_timeout = '5s'` como na 0552: o ALTER espera o disparo do worker (FOR UPDATE nas
tarefas a cada 5 min); se algo segurar a tabela por mais de 5 s, a migration desiste e é só rodar
de novo.

DOWNGRADE: apaga a coluna (a CHECK vai junto). Atenção ao voltar só o CÓDIGO com uma semanal
gravada: o código de antes não conhece o dia e ela passaria a sair todo dia às 09:00 (sem a
coluna, isso não acontece: o downgrade a transforma em diária 1x, com o fim de semana dela).

Revision ID: 0554_precos_tarefas_semanal
Revises: 0553_conciliacao_lojas_novas
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0554_precos_tarefas_semanal"
down_revision: str | None = "0553_conciliacao_lojas_novas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "pricing_tarefas"
COLUNA = "dia_da_semana"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABELA, sa.Column(COLUNA, sa.SmallInteger(), nullable=True), schema=SCHEMA)
    op.create_check_constraint(
        op.f(f"ck_{TABELA}_{COLUNA}"),
        TABELA,
        f"{COLUNA} BETWEEN 0 AND 6",
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
