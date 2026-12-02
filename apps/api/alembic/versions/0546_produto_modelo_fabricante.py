"""Produto modelo fabricante de cada produto do Produtos 2 (M-250)

Pedido M-250 do dono (02/12/2026, aprovado com "Pode enviar" na Prévia 73): "colocar um campo
'produto modelo fabricante'" no cadastro do produto, entre Produto modelo e Cor.

ESTRUTURA (só aditiva, molde da 0539): uma coluna em `produto_regras` (a chave é o `sku_base`, o
código sem a tag de envio: vale para todas as tags; o kit tem o seu):
- `produto_modelo_fabricante` (varchar(60), pode ficar vazia): o texto que o administrador digita
  (sem os espaços das pontas; vazio = NULL). Texto livre, sem FK nem índice: pode repetir entre
  produtos e nada procura por ele.

NO DIA EM QUE FOR AO AR a coluna está vazia em todos (sem carga): o modelo da China da Importação
(`china.modelo` do GET, 900 produtos em 02/12) NÃO é copiado; a tela só o mostra em cinza como
sugestão. O Histórico já cobre `produto_regras` (gatilho da 0516, a linha inteira): a coluna nova
entra nele sozinha, com o nome "Produto modelo fabricante" (historico/nomes.py).

A equipe aplica esta migration ANTES de publicar o código novo: o GET /api/produto-regras/{sku}
passa a ler a coluna.

DOWNGRADE: tira a coluna (o que foi digitado se perde).

`SET LOCAL lock_timeout` como na 0539: `produto_regras` é pequena, mas a regra da casa vale para
toda migration.

Revision ID: 0546_produto_modelo_fabricante
Revises: 0545_produto_copias
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0546_produto_modelo_fabricante"
down_revision: str | None = "0545_produto_copias"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
COLUNA = "produto_modelo_fabricante"
# FIXO: o mesmo de models/produto_regras.PRODUTO_MODELO_FABRICANTE_MAX.
TAMANHO = 60


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, sa.String(TAMANHO), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
