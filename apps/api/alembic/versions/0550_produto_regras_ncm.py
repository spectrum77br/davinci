"""NCM no cadastro do produto (M-273)

Pedido M-273 do dono (02/12/2026, aprovado com as Prévias 74 e 75): "Todas as informações
referentes a [DUIMP] e NCM transfira para os campos dentro da tabela de produto" e "o NCM vai ser
digitado dentro do produto no estoque".

ESTRUTURA (só aditiva, no molde da `duimp_padrao`/`ean`; nada existente é lido, copiado ou
reescrito):

* `produto_regras.ncm` (varchar(8), pode ficar vazia): o NCM do produto, só os 8 algarismos (a rota
  tira pontos, espaços e hífens: "8517.13.00" grava 85171300). A chave é o `sku_base` (o código
  sem a tag de envio): vale para todas as tags; o kit tem o seu e não herda das peças.
* CHECK `ck_produto_regras_ncm`: 8 algarismos e não todos zero (vazio passa). O Histórico já
  cobre `produto_regras` (gatilho da 0516, a linha inteira): a coluna entra nele sozinha, com o nome
  "NCM" (historico/nomes.py).

NO DIA EM QUE FOR AO AR a coluna está vazia em todos e nada lê o valor (nem a nota, nem a
etiqueta, nem a lista do Estoque). A carga da Importação (services/produto_ncm_carga) é um passo
à parte, da equipe, depois do deploy e com o OK do dono.

A equipe aplica esta migration ANTES de publicar o código novo: o GET /api/produto-regras/{sku}
passa a ler a coluna.

TABELA QUENTE (`produto_regras` é lida pelos robôs: Margem, nota, lista do Estoque). Para o deploy
não travar ninguém:
1. `SET LOCAL lock_timeout = '5s'` (a regra da casa, 0530/0531): se um robô segurar a tabela por
   mais de 5 s, a migration desiste em vez de enfileirar todo mundo atrás dela — é só rodar de novo;
2. `ADD COLUMN ... NULL` sem DEFAULT: só metadado, a tabela não é reescrita;
3. o CHECK entra `NOT VALID` (só metadado, nada é lido) e é validado logo depois, num comando à
   parte (`VALIDATE CONSTRAINT`), como a 0530/0531 fazem em `product_links`. A coluna acabou de
   nascer vazia, então a validação só confirma NULLs (no máximo uma linha por produto: leva
   milissegundos). Observação honesta: o alembic daqui roda a migration numa transação só
   (alembic/env.py), então a trava forte do ADD COLUMN fica até o commit e o VALIDATE roda debaixo
   dela; o que mantém o tempo curto é a tabela pequena, a coluna nova vazia e o lock_timeout.

DOWNGRADE: tira o CHECK e a coluna (o NCM gravado se perde: o digitado à mão e o da carga; a
Importação fica como está e a carga pode ser rodada de novo).

Revision ID: 0550_produto_regras_ncm
Revises: 0547_estoque_saidas
Create Date: 2026-12-02
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0550_produto_regras_ncm"
down_revision: str | None = "0547_estoque_saidas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
COLUNA = "ncm"
# FIXOS (não importam o modelo vivo): o tamanho (models/produto_regras.NCM_TAMANHO), o CHECK
# (models/produto_regras.CHECK_NCM) e o nome final, o mesmo que a convenção do modelo dá
# (models/base.NAMING_CONVENTION: ck_<tabela>_<nome>).
TAMANHO = 8
CHECK_NCM = "ncm ~ '^[0-9]{8}$' AND ncm <> '00000000'"
CK = "ck_produto_regras_ncm"


def upgrade() -> None:
    s = SCHEMA
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, sa.String(TAMANHO), nullable=True),
        schema=SCHEMA,
    )
    op.execute(f'ALTER TABLE "{s}".{TABELA} ADD CONSTRAINT {CK} CHECK ({CHECK_NCM}) NOT VALID')
    op.execute(f'ALTER TABLE "{s}".{TABELA} VALIDATE CONSTRAINT {CK}')


def downgrade() -> None:
    s = SCHEMA
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.execute(f'ALTER TABLE "{s}".{TABELA} DROP CONSTRAINT IF EXISTS {CK}')
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
