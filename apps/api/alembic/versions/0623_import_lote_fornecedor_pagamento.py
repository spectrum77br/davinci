"""M-753 (Prévia 143): Fornecedor no lote e o pagamento escolhido ao fechar o lote

Pedido do dono (11/12/2026, Prévia 143 aprovada com fotos): o lote da Compras ganha o Fornecedor (o
cadastro de Cadastros › Financeiro › Fornecedor, M-726) e, ao fechar, o pagamento vai para a
Planilha de frete (aba Frete, como hoje) ou para a Contas › Pagar (à vista ou parcelado).

ESTRUTURA (só aditiva, nada muda no que existe):
  * `import_lotes.fornecedor_id`: o Fornecedor do lote (FK `financeiro_agentes`, opcional).
    Excluir o cadastro do Fornecedor só tira o nome do lote (SET NULL); a conta a pagar lançada
    pelo lote segura o cadastro (RESTRICT, como toda conta).
  * `import_lotes.pagamento_destino`: 'frete' ou 'contas', gravado ao fechar o lote. Vazio nos lotes
    de hoje (abertos e fechados): continuam na aba Frete como estão. 'antes' = lote fechado antes
    desta mudança e reaberto (gravado ao reabrir): fecha de novo sem pedir o pagamento.

DOWNGRADE: tira as duas colunas (as contas a pagar já lançadas ficam na Contas › Pagar).

Revision ID: 0623_import_lote_fornecedor_pagamento
Revises: 0616_pedido_ajuste_local
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0623_import_lote_fornecedor_pagamento"
down_revision: str | None = "0616_pedido_ajuste_local"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

FK = "fk_import_lotes_fornecedor_id_financeiro_agentes"
IX = "ix_import_lotes_fornecedor_id"
CK = "ck_import_lotes_pagamento_destino_valido"


def upgrade() -> None:
    op.add_column(
        "import_lotes",
        sa.Column("fornecedor_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "import_lotes", sa.Column("pagamento_destino", sa.Text(), nullable=True), schema=SCHEMA
    )
    op.create_foreign_key(
        FK,
        "import_lotes",
        "financeiro_agentes",
        ["fornecedor_id"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="SET NULL",
    )
    op.create_index(IX, "import_lotes", ["fornecedor_id"], schema=SCHEMA)
    # O nome inteiro, como o model gera (ck_<tabela>_<nome>): igual com e sem a convenção do env.
    op.execute(
        f'ALTER TABLE "{SCHEMA}".import_lotes ADD CONSTRAINT {CK}'
        " CHECK (pagamento_destino IS NULL OR pagamento_destino IN ('frete', 'contas', 'antes'))"
    )


def downgrade() -> None:
    op.execute(f'ALTER TABLE "{SCHEMA}".import_lotes DROP CONSTRAINT IF EXISTS {CK}')
    op.drop_index(IX, table_name="import_lotes", schema=SCHEMA)
    op.drop_constraint(FK, "import_lotes", type_="foreignkey", schema=SCHEMA)
    op.drop_column("import_lotes", "pagamento_destino", schema=SCHEMA)
    op.drop_column("import_lotes", "fornecedor_id", schema=SCHEMA)
