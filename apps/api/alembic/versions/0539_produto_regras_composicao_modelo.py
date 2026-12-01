"""Composição e Produto modelo de cada produto do Produtos 2 (M-210 item 1)

Pedido M-210 do dono (Prévia 65, aprovada em 01/12/2026): "Na foto 1, deve-se criar 2 campos:
composição, produto, modelo. De acordo com o centro de custo, o produto deixa colocar o modelo do
produto disponível para aquele centro de custo e deixa colocar a composição disponível para aquele
centro de custo."

ESTRUTURA (só aditiva, molde do `cor_id` da 0521): duas colunas em `produto_regras` (a chave é o
`sku_base`, o código sem a tag de envio: vale para todas as tags):
- `composicao_id` (uuid, pode ficar vazia): a Composição ESCOLHIDA (um nome do tipo de chave
  'composicao' de Cadastros › Produtos composição, migration 0538). Vazia = sem escolha: vale a
  reconhecida pelo código (regra viva, services/produto_composicao), que NÃO é gravada;
- `produto_modelo_id` (uuid, pode ficar vazia): o Produto modelo (um nome do tipo de chave
  'modelo' de Cadastros › Produtos modelo).
Cada uma com FK para `produto_cadastros(id)` ON DELETE RESTRICT (diferente do SET NULL da Cor, como
o pedido manda: composição ou modelo em uso não sai; a aba Cadastros recusa antes, dizendo quantos
usam, e o RESTRICT segura a corrida) e índice (a contagem de uso da lixeira). Nomes finais (`op.f`)
iguais aos que a convenção do modelo dá (models/base.NAMING_CONVENTION).

NO DIA EM QUE FOR AO AR as duas colunas estão vazias em todos: a carga das malas (item 6: o
modelo digitado dos 16 nomes vira o Produto modelo) é o roteiro
scripts/produto_modelo_carga_m210.py, que simula por padrão e o coordenador roda com --gravar
depois do deploy. O Histórico já cobre
`produto_regras` (gatilho da 0516, a linha inteira): as colunas novas entram nele sozinhas, com os
nomes "Composição" e "Produto modelo" (historico/nomes.py) e o nome do cadastro pela FK.

DOWNGRADE: tira os índices, as FKs e as colunas (a escolha de cada produto se perde; a carga das
malas tem a cópia dela na tabela de backup do roteiro). Depois da carga das malas (gravada em
01/12/2026), ANTES de descer rode o UPDATE de desfazer de scripts/produto_modelo_carga_m210.py
(volta o Modelo digitado das malas pela cópia produto_regras_backup_m210_20261201): descendo
primeiro, a tela de antes mostra as malas sem modelo (ver "VOLTA DO CÓDIGO" no roteiro).

`SET LOCAL lock_timeout` como na 0521: `produto_regras` é pequena (2.027 linhas em 01/12), mas a
regra da casa vale para toda migration.

Revision ID: 0539_produto_regras_composicao_modelo
Revises: 0538_produto_composicao_modelo
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0539_produto_regras_composicao_modelo"
down_revision: str | None = "0538_produto_composicao_modelo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
CADASTROS = "produto_cadastros"
COLUNAS: tuple[str, ...] = ("composicao_id", "produto_modelo_id")


def _fk(coluna: str) -> str:
    return f"fk_{TABELA}_{coluna}_{CADASTROS}"


def _indice(coluna: str) -> str:
    return f"ix_{TABELA}_{coluna}"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for coluna in COLUNAS:
        op.add_column(
            TABELA,
            sa.Column(coluna, postgresql.UUID(as_uuid=True), nullable=True),
            schema=SCHEMA,
        )
        op.create_foreign_key(
            op.f(_fk(coluna)),
            TABELA,
            CADASTROS,
            [coluna],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
            ondelete="RESTRICT",
        )
        op.create_index(op.f(_indice(coluna)), TABELA, [coluna], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    for coluna in reversed(COLUNAS):
        op.drop_index(op.f(_indice(coluna)), table_name=TABELA, schema=SCHEMA)
        op.drop_constraint(op.f(_fk(coluna)), TABELA, type_="foreignkey", schema=SCHEMA)
        op.drop_column(TABELA, coluna, schema=SCHEMA)
