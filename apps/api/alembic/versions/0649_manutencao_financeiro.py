"""Financeiro da Manutenção: a peça guarda a conta a pagar em que entrou (M-865)

Prévia 153, parte D, aprovada pelo dono em 14/12/2026: na Pedidos › Manutenção, marcar as peças
finalizadas e lançar UMA conta em Financeiro › Contas › Pagar com o total. Uma peça entra em uma
conta só.

ESTRUTURA (só aditiva, tudo vazio):
  - `devolutions.financeiro_conta_id` uuid NULL, FK financeiro_contas ON DELETE SET NULL, com índice
    (excluir a conta solta as peças);
  - `devolutions.financeiro_lancado_em` timestamptz NULL (a data da coluna Financeiro);
  - `financeiro_contas.lancar_chave` (única) e `lancar_assinatura`: o envio da tela que criou a
    conta (o 2º clique devolve a mesma conta). Vale também para a conta da Devolução (M-867).
Nada retroativo: nenhuma peça nasce lançada.

DOWNGRADE: para e avisa se alguma peça já está numa conta (sem a ligação, ela poderia ser lançada
de novo); senão tira as quatro colunas.

Revision ID: 0649_manutencao_financeiro
Revises: 0648_manutencao_entrada
Create Date: 2026-12-14
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision: str = "0649_manutencao_financeiro"
down_revision: str | None = "0648_manutencao_entrada"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

PECAS, CONTAS = "devolutions", "financeiro_contas"
CONTA_ID, LANCADO_EM = "financeiro_conta_id", "financeiro_lancado_em"
CHAVE, ASSINATURA = "lancar_chave", "lancar_assinatura"
# Os nomes que o modelo dá (naming_convention).
FK = "fk_devolutions_financeiro_conta_id_financeiro_contas"
IX = "ix_devolutions_financeiro_conta_id"
UQ = "uq_financeiro_contas_lancar_chave"


def upgrade() -> None:
    # As duas tabelas são usadas o dia todo: sem esperar mais que 5 s pela trava delas.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(PECAS, sa.Column(CONTA_ID, UUID(as_uuid=True), nullable=True), schema=SCHEMA)
    op.add_column(
        PECAS, sa.Column(LANCADO_EM, sa.DateTime(timezone=True), nullable=True), schema=SCHEMA
    )
    op.create_foreign_key(
        FK,
        PECAS,
        CONTAS,
        [CONTA_ID],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="SET NULL",
    )
    op.create_index(IX, PECAS, [CONTA_ID], schema=SCHEMA)
    op.add_column(CONTAS, sa.Column(CHAVE, sa.Text(), nullable=True), schema=SCHEMA)
    op.add_column(CONTAS, sa.Column(ASSINATURA, sa.Text(), nullable=True), schema=SCHEMA)
    op.create_index(
        UQ,
        CONTAS,
        [CHAVE],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text(f"{CHAVE} IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    # Antes de contar: nenhuma peça é lançada entre a conta e o desfazer.
    op.execute(f'LOCK TABLE "{SCHEMA}".{PECAS}, "{SCHEMA}".{CONTAS} IN ACCESS EXCLUSIVE MODE')
    n = op.get_bind().execute(
        sa.text(f'SELECT count(*) FROM "{SCHEMA}".{PECAS} WHERE {CONTA_ID} IS NOT NULL')
    ).scalar_one()
    if n:
        raise RuntimeError(
            f"0649: {n} peça(s) da Manutenção já estão numa conta a pagar; o downgrade apagaria a "
            "ligação e elas poderiam ser lançadas de novo. Nada foi mudado."
        )
    op.drop_index(UQ, CONTAS, schema=SCHEMA)
    op.drop_column(CONTAS, ASSINATURA, schema=SCHEMA)
    op.drop_column(CONTAS, CHAVE, schema=SCHEMA)
    op.drop_index(IX, PECAS, schema=SCHEMA)
    op.drop_constraint(FK, PECAS, schema=SCHEMA, type_="foreignkey")
    op.drop_column(PECAS, LANCADO_EM, schema=SCHEMA)
    op.drop_column(PECAS, CONTA_ID, schema=SCHEMA)
