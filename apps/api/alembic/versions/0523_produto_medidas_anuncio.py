"""Medidas do ANÚNCIO do produto (M-124): a caixa "Anúncio" ao lado da "Real" em DIMENSÕES

Pedido M-124 do Harry (28/11/2026, aprovado): no cadastro do produto (Produtos 2), cada medida do
grupo DIMENSÕES (Comprimento, Largura, Altura e Peso) ganha duas caixas, "Real" e "Anúncio". O dono
confirmou em 28/11/2026: o valor de hoje é o "Real" e o "Anúncio" é opcional.

ESTRUTURA (só aditiva): quatro colunas novas em `produto_regras`, a mesma tabela (e a mesma chave,
`sku_base`: o código sem a tag de envio) da Margem mín, DUIMP padrão, Centro de custo e Cor:
`comprimento_anuncio_cm`, `largura_anuncio_cm`, `altura_anuncio_cm` e `peso_anuncio_kg`, numeric
(10,3) — até 3 casas e o teto das medidas do ERP (9.999.999) —, vazias, com CHECK de maior ou igual
a zero.

O "Real" NÃO é tocado: continua sendo length_cm, width_cm, height_cm e gross_weight_kg do ERP
(vindos do Bling), que a nota, a API compatível, o confere-frete da Amazon e o Excel leem. Nada é
copiado nem convertido do Real para o Anúncio: no dia em que for ao ar todas as caixas "Anúncio"
estão vazias, e por enquanto nada lê estas colunas.

O Histórico já cobre `produto_regras` (gatilho da 0516, que grava a linha inteira): as colunas
novas entram nele sozinhas, com os nomes de historico/nomes.py ("Comprimento anúncio (cm)"…).

DOWNGRADE: tira os CHECKs e as colunas (as medidas de anúncio digitadas se perdem; o Real não
muda).

`SET LOCAL lock_timeout` como na 0508/0518/0521/0522: `produto_regras` é pequena, mas a regra da
casa vale para toda migration.

Revision ID: 0523_produto_medidas_anuncio
Revises: 0522_produto_condicao
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0523_produto_medidas_anuncio"
down_revision: str | None = "0522_produto_condicao"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
# FIXOS (não importam o modelo vivo): as colunas, o CHECK de cada uma (o texto de
# models/produto_regras.check_medida_anuncio) e o nome final (`op.f`), o mesmo que a convenção do
# modelo dá (models/base.NAMING_CONVENTION: ck_<tabela>_<coluna>).
COLUNAS = (
    "comprimento_anuncio_cm",
    "largura_anuncio_cm",
    "altura_anuncio_cm",
    "peso_anuncio_kg",
)


def _ck(coluna: str) -> str:
    return f"ck_{TABELA}_{coluna}"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for coluna in COLUNAS:
        op.add_column(
            TABELA,
            sa.Column(coluna, sa.Numeric(10, 3), nullable=True),
            schema=SCHEMA,
        )
        op.create_check_constraint(op.f(_ck(coluna)), TABELA, f"{coluna} >= 0", schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    for coluna in reversed(COLUNAS):
        op.drop_constraint(op.f(_ck(coluna)), TABELA, type_="check", schema=SCHEMA)
        op.drop_column(TABELA, coluna, schema=SCHEMA)
