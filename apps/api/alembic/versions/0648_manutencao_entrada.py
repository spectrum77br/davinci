"""Pedidos › Manutenção: a data e a hora em que a peça entrou em Manutenção (M-862, 14/12/2026)

Pedido do Harry (14/12/2026): "pode colocar uma coluna data, seguindo a data e hora do produto
quando é inserido, que o status da situação é manutenção".

ESTRUTURA (só aditiva):
- `devolutions.manutencao_entrou_em` timestamptz NULL. O programa grava uma vez só, quando a peça
  passa a Manutenção (o evento em `app/models/devolution.py`), e não muda depois.

CARGA, uma vez: as linhas da lista da Manutenção (o mesmo filtro da tela: a condição "Manutenção",
a peça em 84677 ou a peça já finalizada por lá) que estão sem a data ficam com o `created_at`.
Rodar de novo não muda nada (só onde está NULL). Nenhuma outra coluna muda. O log mostra quantas.
Sem `davinci.ator`, o gatilho do Histórico não grava: a carga não enche o Histórico.

DOWNGRADE: tira a coluna (a data se perde; a carga refaz pelo `created_at`).

`SET LOCAL lock_timeout`: a devolutions é lida e gravada o dia todo: não espera mais que 5 s pela
trava da tabela.

Revision ID: 0648_manutencao_entrada
Revises: 0647_conferencia_pagamentos
Create Date: 2026-12-14
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0648_manutencao_entrada"
down_revision: str | None = "0647_conferencia_pagamentos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "devolutions"
COLUNA = "manutencao_entrou_em"


def carregar(conn) -> int:
    """A carga das linhas que já existem; devolve quantas mudaram (rodar de novo = 0)."""
    mudadas = conn.execute(
        sa.text(
            f"""
            UPDATE "{SCHEMA}".{TABELA}
            SET {COLUNA} = created_at
            WHERE {COLUNA} IS NULL
              AND (
                btrim(condicao_produto) = 'Manutenção'
                OR peca_situacao_id = 84677
                OR (peca_situacao_id IS NOT NULL AND manutencao_finalizada_em IS NOT NULL)
              )
            """
        )
    ).rowcount
    print(f"[0648 manutencao] {mudadas} linhas com a data de entrada = created_at", flush=True)
    return int(mudadas)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA, sa.Column(COLUNA, sa.DateTime(timezone=True), nullable=True), schema=SCHEMA
    )
    carregar(op.get_bind())


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
