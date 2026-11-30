"""EAN digitado no cadastro do produto (M-186)

Pedido M-186 do dono (30/11/2026, aprovado na Prévia 60): "campo ean liberado para preencher". No
cadastro do produto (Produtos 2) o EAN passa a ser digitado pelo administrador, como o Modelo da
M-142, e fica guardado no DaVinci pelo código sem a tag de envio (`sku_base`: dg054.sp → dg054;
z2813.mala → z2813.mala): vale em todas as tags; o kit tem o seu. Em branco, o cadastro mostra o
EAN da linha da Tabela de Preços, como hoje.

ESTRUTURA (só aditiva; nada existente é lido, copiado ou reescrito):

* `produto_regras.ean` (varchar 14, vazia), com CHECK de formato (só algarismos: 8, 12, 13 ou 14 —
  GTIN-8/12/13/14). O dígito verificador GS1 é conferido pela rota (services/produto_ean), que
  grava só os algarismos. O Histórico já cobre `produto_regras` (gatilho da 0516): a coluna entra
  nele sozinha, com o nome "EAN" (historico/nomes.py).

NÃO MEXE: o GTIN do ERP (o da nota), a coluna EAN da Tabela de Preços (`pricing_products.ean`) e os
anúncios. NO DIA EM QUE FOR AO AR a coluna está vazia em todos e nada muda para ninguém.

DOWNGRADE: tira o CHECK e a coluna (os EANs digitados se perdem; o cadastro volta a mostrar o da
linha da Tabela de Preços).

`SET LOCAL lock_timeout` como na 0508/0518/0521…0532: `produto_regras` é pequena, mas a regra da
casa vale para toda migration.

Revision ID: 0533_produto_ean
Revises: 0532_pedidos_situacoes
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0533_produto_ean"
down_revision: str | None = "0532_pedidos_situacoes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
COLUNA = "ean"
# FIXOS (não importam o modelo vivo): o tamanho (models/produto_regras.EAN_MAX), o CHECK
# (models/produto_regras.CHECK_EAN) e o nome final (`op.f`), o mesmo que a convenção do modelo dá
# (models/base.NAMING_CONVENTION: ck_<tabela>_<nome>).
EAN_MAX = 14
CHECK_EAN = "ean ~ '^([0-9]{8}|[0-9]{12,14})$'"
CK = "ck_produto_regras_ean"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, sa.String(EAN_MAX), nullable=True),
        schema=SCHEMA,
    )
    op.create_check_constraint(op.f(CK), TABELA, CHECK_EAN, schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_constraint(op.f(CK), TABELA, type_="check", schema=SCHEMA)
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
