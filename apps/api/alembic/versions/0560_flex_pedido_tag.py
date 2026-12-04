"""Pedido Flex pela tag da conta: a tag sem lista fixa (M-373)

Pedido M-373 do dono (03/12/2026): o pedido Flex passa a usar a tag de envio da conta dele, .cd e
.dv também. Só vale com a tag por conta em "ativo", que continua desligada.

ESTRUTURA (só `flex_pedido`; `flex_local`, o "alterar local", segue com a lista dela):
  • sai a restrição `ck_flex_pedido_lote` (ci, pi, ra, sa, sp). A coluna já é TEXT, sem tamanho, e o
    padrão 'sp' fica; quem confere a tag, no cadastro, é o código;
  • entra `tag_da_conta`, vazia: de onde veio a tag gravada. Vazia = do local de saída, como até
    aqui; verdadeira = da conta; falsa = a conta não sai da cidade da tag dela, e o pedido segue
    como um normal.

Sobe antes do código novo, com o de hoje atendendo: ele grava só os 5 lotes e não lê a coluna. Sem
ela, o código novo trata "ativo" como "observar".

`SET LOCAL lock_timeout` como na 0557: o robô da prioridade lê `flex_pedido` a rodada toda. Se
estourar, nada mudou: é só rodar de novo.

DOWNGRADE: apaga a coluna, e o pedido gravado com outra tag volta ao padrão, 'sp'.

Revision ID: 0560_flex_pedido_tag
Revises: 0559_consorcio_banco
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0560_flex_pedido_tag"
down_revision: str | None = "0559_consorcio_banco"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
LOTES = "lote IN ('ci', 'pi', 'ra', 'sa', 'sp')"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_constraint(op.f("ck_flex_pedido_lote"), "flex_pedido", schema=SCHEMA)
    op.add_column(
        "flex_pedido", sa.Column("tag_da_conta", sa.Boolean(), nullable=True), schema=SCHEMA
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.execute(f"UPDATE {SCHEMA}.flex_pedido SET lote = 'sp' WHERE NOT ({LOTES})")  # noqa: S608
    op.create_check_constraint(op.f("ck_flex_pedido_lote"), "flex_pedido", LOTES, schema=SCHEMA)
    op.drop_column("flex_pedido", "tag_da_conta", schema=SCHEMA)
