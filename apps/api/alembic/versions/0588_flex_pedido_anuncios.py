"""Pedido Flex: os anúncios que venderam o pedido

Revisão de 07/12/2026 (pedido Flex sem peça no local, Shopee 26120798GXWGPP): o desligar na
hora (services/flex_venda) achava o anúncio só pelo SKU do pedido e pelo vínculo VIVO. O anúncio
novo sem vínculo, a variação com vínculo morto e o pedido com SKU trocado à mão ficavam ligados
até a rodada. O shipment check já lê o pedido na plataforma: guarda os ids dos anúncios.

ESTRUTURA (só `flex_pedido`):
  • entra `anuncios` (text[]), vazia: ML `order_items[].item.id`, Shopee
    `item_list[].item_id`. Vazia = não lida (o pedido de antes desta migration).

Sobe antes do código novo, com o de hoje atendendo: ele não lê nem grava a coluna.

`SET LOCAL lock_timeout` como na 0560: o shipment check e o robô de prioridade usam
`flex_pedido` o tempo todo. Se estourar, nada mudou: é só rodar de novo.

DOWNGRADE: apaga a coluna (o desligar volta a achar o anúncio só pelo SKU).

Revision ID: 0588_flex_pedido_anuncios
Revises: 0584_segmento_sem_condicao_especial
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0588_flex_pedido_anuncios"
down_revision: str | None = "0584_segmento_sem_condicao_especial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        "flex_pedido",
        sa.Column("anuncios", postgresql.ARRAY(sa.Text()), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column("flex_pedido", "anuncios", schema=SCHEMA)
