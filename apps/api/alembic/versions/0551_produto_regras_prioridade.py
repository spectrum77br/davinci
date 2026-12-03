"""Prioridade de estoque de cada produto do Estoque (antigo Produtos 2) (M-292)

Pedido M-292 do dono (02/12/2026, aprovado com fotos na Prévia 78): "acrescentar campo
prioridade" no produto, só quando ele é simples e tem o mesmo número em outra tag de venda, e só
para uma tag que exista diferente da dele (dg050.ci só pode ir para .sp: não existe dg050.ra).
Aqui, só a coluna; quem confere e grava é a rota (routers/produto_regras, services/
produto_prioridade).

ESTRUTURA (só aditiva, molde da 0546): uma coluna em `produto_regras` (a chave é o `sku_base`, o
código sem a tag de envio: .sp gravada no a019.ci vale também no a019.pi e no a019.ra; o kit tem a
sua chave, que a rota nunca deixa gravar):
- `prioridade_estoque` (varchar(2), pode ficar vazia): a tag de venda SEM o ponto ("sp"); vazio =
  NULL = sem prioridade. O banco só aceita ci, pi, ra, sa ou sp (CHECK
  `ck_produto_regras_prioridade_estoque`, os LOTES_DE_VENDA de services/estoque_familia).

O CHECK entra NOT VALID (só metadado, nada é lido) e é validado logo depois, num comando à parte
(`VALIDATE CONSTRAINT`, molde da 0531). Observação honesta (02/12/2026): isso NÃO solta a trava.
O alembic daqui roda a rodada inteira numa transação só (alembic/env.py: um
`context.begin_transaction()`, sem `transaction_per_migration`), então a trava forte (ACCESS
EXCLUSIVE) que o ADD COLUMN e o ADD CONSTRAINT pegam fica presa durante o VALIDATE e até o commit
de todas as migrations da rodada. O que mantém o tempo curto é a tabela pequena (uma linha por
produto com algum valor), a coluna nova vazia (o VALIDATE só confirma NULLs: milissegundos) e o
`lock_timeout` abaixo. Não usamos `autocommit_block` para separar de verdade: ele commitaria no
meio da rodada (as migrations anteriores e o ADD COLUMN, com o alembic_version ainda atrás) e o
`SET LOCAL` se perderia.

NO DIA EM QUE FOR AO AR a coluna está vazia em todos (sem carga): nada muda. Sozinha ela NÃO troca
item de pedido — até o "Robô da prioridade (servidor)" entrar, vale a da linha da Tabela de Preços
(`pricing_products.prioridade_estoque`, services/prioridade_estoque), que esta migration não toca.
O Histórico já cobre `produto_regras` (gatilho da 0516, a linha inteira): a coluna nova entra nele
sozinha, com o nome "Prioridade de estoque" (historico/nomes.py, que já existia).

A equipe aplica esta migration ANTES de publicar o código novo: o GET /api/produto-regras/{sku} e
a lista passam a ler a coluna.

DOWNGRADE: tira o CHECK e a coluna (as prioridades escolhidas se perdem; a da Tabela de Preços
continua como está).

`SET LOCAL lock_timeout = '5s'` (a regra da casa, como na 0546): `produto_regras` é tabela QUENTE
(o ALTER da 0546 nela deu lock_timeout no deploy de 02/12). O limite vale para ESPERAR a trava: se
algo segurar a tabela por mais de 5 s, a migration desiste em vez de enfileirar a API inteira
atrás dela, e a rodada toda volta (nada fica pela metade). Aí é rodar de novo, num momento calmo.

CUIDADO NO DEPLOY (02/12/2026): o modelo ProdutoRegra passa a pedir a coluna em todo SELECT da
linha inteira de `produto_regras` (cadastro e lista do Estoque, Pedidos 2, Movimentação de
estoque, Centros de custo, Condição do produto…). Subir o código novo sem a coluna dá 500 nisso
tudo, e já houve `alembic` falhando calado no deploy. ANTES do `up`, conferir no banco:
    SELECT version_num FROM davinci.alembic_version;  -- a 0551 (ou uma depois dela)
    SELECT 1 FROM information_schema.columns WHERE table_schema = 'davinci'
      AND table_name = 'produto_regras' AND column_name = 'prioridade_estoque';  -- 1 linha

IRMÃ DA 0550 (M-273, NCM): as duas saem da 0547 e mexem em `produto_regras`. A que for ao ar por
último é reencadeada na outra (senão o `alembic upgrade head` recusa: duas pontas). O teste desta
(tests/test_produto_prioridade_m292.py) só exige a 0547 abaixo dela e uma ponta só, então segue
valendo nos dois sentidos.

Revision ID: 0551_produto_regras_prioridade
Revises: 0550_produto_regras_ncm
Create Date: 2026-12-02
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0551_produto_regras_prioridade"
down_revision: str | None = "0550_produto_regras_ncm"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
COLUNA = "prioridade_estoque"
# FIXOS (não importam o modelo vivo): o tamanho (models/produto_regras.PRIORIDADE_ESTOQUE_MAX), o
# CHECK (models/produto_regras.CHECK_PRIORIDADE_ESTOQUE) e o nome final, o mesmo que a convenção do
# modelo dá (models/base.NAMING_CONVENTION: ck_<tabela>_<nome>).
TAMANHO = 2
CHECK_PRIORIDADE_ESTOQUE = "prioridade_estoque IN ('ci', 'pi', 'ra', 'sa', 'sp')"
CK = "ck_produto_regras_prioridade_estoque"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, sa.String(TAMANHO), nullable=True),
        schema=SCHEMA,
    )
    op.execute(
        f'ALTER TABLE "{SCHEMA}".{TABELA} ADD CONSTRAINT {CK}'
        f" CHECK ({CHECK_PRIORIDADE_ESTOQUE}) NOT VALID"
    )
    # Comando à parte, mas na MESMA transação (alembic/env.py): roda debaixo da trava do ADD COLUMN.
    # É rápido porque a coluna acabou de nascer toda vazia (ver o topo).
    op.execute(f'ALTER TABLE "{SCHEMA}".{TABELA} VALIDATE CONSTRAINT {CK}')


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.execute(f'ALTER TABLE "{SCHEMA}".{TABELA} DROP CONSTRAINT IF EXISTS {CK}')
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
