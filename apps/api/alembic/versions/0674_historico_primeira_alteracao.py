"""O índice da primeira alteração de cada evento do Histórico (M-966)

A subaba Histórico filtra pela Ação no período inteiro (até 366 dias). O evento sem frase se chama
pela PRIMEIRA alteração dele ("alterou preço da célula"), e achar essa alteração evento a evento
abria linha por linha da tabela. O índice novo traz a operação e a tabela dentro dele (umas 4 vezes
mais rápido no teste, com 115 mil eventos e 230 mil alterações) e faz tudo o que o de antes fazia,
que sai: o gatilho continua com o mesmo número de índices para escrever.

Só o índice: nenhuma linha muda. Na produção são 213 mil alterações (16/12/2026); criar leva menos
de 1 s no teste e, nesse tempo, quem grava espera. `SET LOCAL lock_timeout`: com a tabela presa, a
migration desiste em 5 s.

O código de antes funciona com ele e o novo funciona sem ele, só mais devagar: a ordem não importa.

Revision ID: 0674_historico_primeira_alteracao
Revises: 0673_atendimento_por_equipe
Create Date: 2026-12-16
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0674_historico_primeira_alteracao"
down_revision: str | None = "0673_atendimento_por_equipe"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "historico_alteracao"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # O drop vem antes: ele já pega a trava total. Na ordem contrária, quem gravava no meio (o gatilho lê a
    # tabela e depois insere) e a migração ficavam um esperando o outro, e o Postgres derrubava a migração.
    op.drop_index("ix_historico_alteracao_req", table_name=TABELA, schema=SCHEMA)
    op.create_index(
        "ix_historico_alteracao_primeira",
        TABELA,
        ["req_id", "id"],
        schema=SCHEMA,
        postgresql_include=["operacao", "tabela"],
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index("ix_historico_alteracao_primeira", table_name=TABELA, schema=SCHEMA)
    op.create_index("ix_historico_alteracao_req", TABELA, ["req_id"], schema=SCHEMA)
