"""Quem e quando finalizou a manutenção (M-695)

Pedido M-695 do Harry (Prévia 130, Parte C, aprovada pelo dono em 09/12/2026): a janela
"Finalizar manutenção" da subaba Manutenção do Pedidos devolve a peça ao estoque (Novo no armazém
de origem ou Salvado num z) e resolve o MESMO lançamento da Devolução. "Guardar no lançamento
(devolutions), sem tabela nova": a condição de volta é a `manutencao_destino` que já existe
("Novo"/"Usado"; a tela chama o Usado de "Salvado"); faltam quando e quem finalizou.

ESTRUTURA (só aditiva):
  - `devolutions.manutencao_finalizada_em` timestamptz NULL;
  - `devolutions.manutencao_finalizada_por` uuid NULL, FK users ON DELETE SET NULL (apagar a
    pessoa não apaga o lançamento).
Os lançamentos que existem ficam com NULL: nada retroativo (os finalizados pela Devolução seguem
como estão).

DOWNGRADE: tira a FK e as duas colunas.

Revision ID: 0604_devolutions_manutencao_finalizada
Revises: 0603_composicao_texto_descricao
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision: str = "0604_devolutions_manutencao_finalizada"
down_revision: str | None = "0603_composicao_texto_descricao"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "devolutions"
EM = "manutencao_finalizada_em"
POR = "manutencao_finalizada_por"
# O nome que a naming_convention do modelo dá (fk_<tabela>_<coluna>_<tabela referida>).
FK = "fk_devolutions_manutencao_finalizada_por_users"


def upgrade() -> None:
    # A devolutions é lida e gravada o dia todo: sem esperar mais que 5 s pela trava da tabela.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABELA, sa.Column(EM, sa.DateTime(timezone=True), nullable=True), schema=SCHEMA)
    op.add_column(TABELA, sa.Column(POR, UUID(as_uuid=True), nullable=True), schema=SCHEMA)
    op.create_foreign_key(
        FK,
        TABELA,
        "users",
        [POR],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_constraint(FK, TABELA, schema=SCHEMA, type_="foreignkey")
    op.drop_column(TABELA, POR, schema=SCHEMA)
    op.drop_column(TABELA, EM, schema=SCHEMA)
