"""Tag do lote da Compras (M-679)

Pedido M-679 do Harry (09/12/2026; fotos aprovadas pelo dono): "Coloque dentro do lote para qual
estoque (tag) será direcionado os produtos". Fechar o lote lança a Entrada no Estoque do DaVinci na
Tag do lote, em todo departamento; nada vai ao Bling.

ESTRUTURA (só aditiva): a coluna `import_lotes.tag` (text, NULL por padrão). Os lotes que existem
ficam com NULL (não preenche nada: nada retroativo — só lança lote com tag).

DOWNGRADE: tira a coluna.

10/12/2026: a M-679 e a tela dela (M-680) saíram do ar a pedido da equipe. A coluna fica no banco,
vazia e sem uso (nenhum lote chegou a ganhar Tag): este arquivo continua aqui porque já rodou em
produção e a 0600_celulares está encadeada nele.

Revision ID: 0599_import_lotes_tag
Revises: 0598_store_info_restricao_centros
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0599_import_lotes_tag"
down_revision: str | None = "0598_store_info_restricao_centros"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "import_lotes"
COLUNA = "tag"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABELA, sa.Column(COLUNA, sa.Text(), nullable=True), schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
