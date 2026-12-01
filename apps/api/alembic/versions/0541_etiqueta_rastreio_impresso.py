"""Código de rastreio impresso na etiqueta (Anjun da Temu, Shein) guardado com ela

Pedido do dono (01/12/2026, "deixar o sistema de câmeras mais profissional"): a câmera da
bancada abre o pedido pela etiqueta em ~98% dos pedidos a embalar; faltavam a Temu sem API
(Eron/JLAS/ATV, etiqueta da Anjun, `AJ` + 15 dígitos) e a Shein (`GC` + 16), porque o DaVinci
não guardava esses códigos — `nf_etiqueta_lote.ler_etiqueta_temu` só logava o AJ.

ESTRUTURA (só aditiva): a coluna `nf_etiqueta_arquivo.rastreio_impresso` (text, pode ficar
vazia), na MESMA linha da etiqueta do pedido (`pedido_bling`). Sem default e sem índice (a
câmera lê pela linha do pedido): o ADD COLUMN não reescreve a tabela.

QUEM PREENCHE: a subida da etiqueta (`/agent/etiqueta`, `/agent/etiqueta-lote`) lê o código no
PDF cru (services/nf_etiqueta_codigo). As etiquetas que JÁ estão no banco ficam vazias até o
`scripts/etiqueta_rastreio_backfill.py --gravar` (seco por padrão; não roda aqui: lê os PDFs).

DOWNGRADE: tira a coluna (o código continua no PDF; o backfill refaz).

`SET LOCAL lock_timeout` como na 0518: a regra da casa vale para toda migration.

Revision ID: 0541_etiqueta_rastreio_impresso
Revises: 0540_produto_cadastros_nome_por_tipo
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0541_etiqueta_rastreio_impresso"
down_revision: str | None = "0540_produto_cadastros_nome_por_tipo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "nf_etiqueta_arquivo"
COLUNA = "rastreio_impresso"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABELA, sa.Column(COLUNA, sa.Text(), nullable=True), schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
