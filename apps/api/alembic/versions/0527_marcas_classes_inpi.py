"""Classes do INPI da marca, escolhidas por caixinhas (M-152)

Pedido M-152 do Harry (28/11/2026, aprovado na prévia): "As classes deverão ser escolhidas via
checkbox. As classes da IMP variam do número 1 ao número 45 [...] Pode escolher até 6 classes por
conta." Com "Ok com os sete", o dono aprovou que as classes comecem VAZIAS e cada marca seja marcada
à mão (os textos de hoje, "vendas", "malas"…, não viram número).

ESTRUTURA (só aditiva): a coluna `marcas.classes_inpi` (smallint[], NOT NULL, vazia por padrão).
Quem confere 1 a 45, sem repetir e até 6 é o servidor (schemas/marcas._classes_inpi), que recusa o
que passar disso sem gravar. A coluna `marcas.classe` (o texto livre de antes) fica como está: nada
é apagado nem convertido; só sai da tela (a busca continua achando por ela). O Histórico já cobre
`marcas`: a coluna entra nele sozinha, com o nome "Classes do INPI" (historico/nomes.CAMPOS).

DOWNGRADE: tira a coluna (as classes marcadas se perdem; o texto de `classe` continua lá).

`SET LOCAL lock_timeout` como na 0508/0518/0521…0526: a regra da casa vale para toda migration.

Revision ID: 0527_marcas_classes_inpi
Revises: 0526_produto_categoria_venda
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0527_marcas_classes_inpi"
down_revision: str | None = "0526_produto_categoria_venda"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "marcas"
COLUNA = "classes_inpi"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(
            COLUNA,
            postgresql.ARRAY(sa.SmallInteger()),
            nullable=False,
            server_default=sa.text("'{}'::smallint[]"),
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
