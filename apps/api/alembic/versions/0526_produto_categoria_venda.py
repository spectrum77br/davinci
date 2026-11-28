"""Categoria de venda guardada no produto sem linha na Tabela de Preços (M-143)

Pedido M-143 do Harry (28/11/2026, aprovado): no cadastro do produto (Produtos 2), a Categoria de
venda passa a ser escolhida num menu de caixinhas com as categorias da tabela de contas do Centro
de custo que vale no produto. Produto COM linha na Tabela de Preços continua como hoje: a
categoria é a da linha (`pricing_products.segment_id`), trocada pelo PATCH da linha, com
confirmação. Produto SEM linha (que hoje fica travado) passa a guardar a escolha nele.

ESTRUTURA (só aditiva): a coluna `produto_regras.categoria_venda_id` (uuid, vazia), pela chave da
Cor (`sku_base`, o código sem a tag de envio), com FK para `segments(id)` ON DELETE SET NULL (a
categoria excluída por fora da lixeira deixa o produto sem categoria; a lixeira de Cadastros ›
Produtos a leva para o destino escolhido) e índice (a FK e a exclusão procuram por ela).

NADA de preço, aba Contas, Margem mín herdada, DUIMP, nota ou envio de preços lê esta coluna: só
o cadastro e a lista do Produtos 2. No dia em que for ao ar ela está vazia em todos e nada muda.
O Histórico já cobre `produto_regras` (gatilho da 0516): a coluna entra nele sozinha, com o nome
"Categoria de venda" (a FK faz o Histórico mostrar o nome do segmento).

DOWNGRADE: tira o índice, a FK e a coluna (a categoria guardada nos produtos sem linha se perde;
eles voltam a mostrar "—").

`SET LOCAL lock_timeout` como na 0508/0518/0521…0525: a regra da casa vale para toda migration.

Revision ID: 0526_produto_categoria_venda
Revises: 0525_produto_modelo_certificado
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0526_produto_categoria_venda"
down_revision: str | None = "0525_produto_modelo_certificado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
COLUNA = "categoria_venda_id"
# Nomes finais (`op.f`), os mesmos que a convenção do modelo dá (models/base.NAMING_CONVENTION).
FK = "fk_produto_regras_categoria_venda_id_segments"
INDICE = "ix_produto_regras_categoria_venda_id"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, postgresql.UUID(as_uuid=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_foreign_key(
        op.f(FK),
        TABELA,
        "segments",
        [COLUNA],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="SET NULL",
    )
    op.create_index(op.f(INDICE), TABELA, [COLUNA], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_index(op.f(INDICE), table_name=TABELA, schema=SCHEMA)
    op.drop_constraint(op.f(FK), TABELA, type_="foreignkey", schema=SCHEMA)
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
