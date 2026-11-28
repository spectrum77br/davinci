"""Caixinha "Tabela de Preços" do Centro de custo (M-153, etapa 1)

Pedido M-153 do Harry (28/11/2026, aprovado na prévia): "Cada vez que cadastrar um centro de custo
novo e tiver a flag tabela de produtos, esse item aparece na tabela de produtos para ser
configurado." Com "Ok com os sete", o dono aprovou duas etapas; esta é a 1.

ESTRUTURA (só aditiva): a coluna `centros_custo.tabela_precos` (boolean, NOT NULL, falsa por
padrão), verdadeira nos centros que já têm raiz em Segmentos — hoje só os fixos Celular, Eletro e
Mala (nenhum centro novo tem raiz: nascem sem). Daqui em diante, centro novo marcado ⇔ tem raiz: o
PATCH /api/centros-custo/{id}/tabela-precos cria a raiz ao marcar e a apaga (vazia) ao desmarcar,
numa transação só. O Histórico já cobre `centros_custo`: a coluna entra nele sozinha, com o nome
"Tabela de Preços" (historico/nomes.CAMPOS).

DOWNGRADE: tira a coluna. Um centro novo que tenha sido marcado continua com a raiz e o
`segment_id` (nada é apagado): o código de antes o trata como os fixos (mostra "Contas X" e aceita
categoria de venda).

`SET LOCAL lock_timeout` como na 0508/0518/0521…0527: a regra da casa vale para toda migration.

Revision ID: 0528_centros_custo_tabela_precos
Revises: 0527_marcas_classes_inpi
Create Date: 2026-11-28
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0528_centros_custo_tabela_precos"
down_revision: str | None = "0527_marcas_classes_inpi"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "centros_custo"
COLUNA = "tabela_precos"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, sa.Boolean(), nullable=False, server_default=sa.text("false")),
        schema=SCHEMA,
    )
    # Os que já têm raiz (os fixos Celular, Eletro e Mala) já estão na Tabela de Preços.
    op.execute(
        f'UPDATE "{SCHEMA}".{TABELA} SET {COLUNA} = true WHERE fixo OR segment_id IS NOT NULL'
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
