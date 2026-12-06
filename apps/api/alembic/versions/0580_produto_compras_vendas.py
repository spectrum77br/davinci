"""Produtos 2: os interruptores Compras e Vendas e a Garantia do produto (M-518, M-525, M-530)

Pedidos do dono (05/12/2026 e 06/12/2026):
- M-518: "coloque uma flag com o nome de compras [...] Essa flag serve apenas para produtos de
  composição simples." — `produto_regras.compras`, padrão FALSO (produto novo nasce Não).
- M-525: "coloque uma flag com o nome de vendas [...] vai ter que aparecer os produtos com
  composição" e a Garantia digitada no produto — `produto_regras.vendas` e
  `produto_regras.garantia_meses` (0 a 120, vazia pode).
- M-530 (corrige a M-525, que ainda não estava no ar): "Produto novo já nasce na tabela de vendas."
  — o padrão de `vendas` é VERDADEIRO. Como as duas sobem juntas, não há migration de troca de
  padrão: a coluna já nasce com ele.

ESTRUTURA (só aditiva):
- `produto_regras.compras` BOOLEAN NOT NULL DEFAULT false;
- `produto_regras.vendas` BOOLEAN NOT NULL DEFAULT true;
- `produto_regras.garantia_meses` SMALLINT, vazia pode, CHECK de 0 a 120
  (`ck_produto_regras_garantia_meses`, NOT VALID e validado logo depois, como a 0574);
- `produto_regras_cargas`: uma linha por carga GRAVADA (nome, a tabela de cópia e quando). É por
  ela que o sistema sabe que a carga da M-525 está gravada
  (services/produto_compras_vendas.carga_vendas_gravada): a linha entra na MESMA transação que grava
  a carga e sai na mesma que a desfaz, então "carga gravada" e "dado gravado" andam sempre juntos.
  Antes da carga (ou depois de desfeita), a Garantia e a Categoria de venda continuam lidas da linha
  da Tabela de Preços, como hoje.

DADOS: nenhum. As linhas que já existem em `produto_regras` (2.075 na produção em 06/12/2026) ficam
com Compras = Não e Vendas = Sim (o padrão das colunas, só metadado no PG 11+, sem reescrever a
tabela) e a Garantia vazia. O produto sem linha nenhuma é lido igual (Compras Não, Vendas Sim). As
cargas são roteiros à parte: scripts/produto_compras_carga_m518.py e
scripts/produto_vendas_carga_m525.py.

A equipe aplica esta migration ANTES de publicar o código novo (o modelo passa a pedir as colunas
em todo SELECT de `produto_regras`). O código de hoje roda igual com elas.

`SET LOCAL lock_timeout = '5s'` como na 0567: a tabela é muito lida; se não pegar a vez em 5 s, é só
rodar de novo (o ALTER em produto_regras já travou um deploy: rodar o alembic em laço).

DOWNGRADE: para e avisa se alguma carga estiver gravada ou se houver Compras ligada, Vendas
desligada ou Garantia preenchida (se perderia). Desfaça antes as cargas (`--desfazer`) e confira com
o dono o que foi mudado à mão. Sem nada disso, tira a tabela, o CHECK e as três colunas.

ENCADEAMENTO: vem depois da 0574 (a ponta do main em 06/12/2026). Se outra migration entrar antes,
quem publicar por último troca o `down_revision` (só essa linha e o "Revises" abaixo).

Revision ID: 0580_produto_compras_vendas
Revises: 0574_pricing_tarefa_informativo
Create Date: 2026-12-06
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0580_produto_compras_vendas"
down_revision: str | None = "0574_pricing_tarefa_informativo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
CARGAS = "produto_regras_cargas"
# FIXOS (não importam as constantes vivas de models/produto_regras; o teste confere que batem).
GARANTIA_MAX = 120
CHECK_GARANTIA = "garantia_meses BETWEEN 0 AND 120"
CK_GARANTIA = "ck_produto_regras_garantia_meses"
CK_CARGA_NOME = "ck_produto_regras_cargas_nome"
CHECK_CARGA_NOME = "nome <> ''"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column("compras", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        schema=SCHEMA,
    )
    op.add_column(
        TABELA,
        sa.Column("vendas", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        schema=SCHEMA,
    )
    op.add_column(
        TABELA,
        sa.Column("garantia_meses", sa.SmallInteger(), nullable=True),
        schema=SCHEMA,
    )
    op.execute(
        f"ALTER TABLE {SCHEMA}.{TABELA} ADD CONSTRAINT {CK_GARANTIA} CHECK ({CHECK_GARANTIA})"
        " NOT VALID"
    )
    op.execute(f"ALTER TABLE {SCHEMA}.{TABELA} VALIDATE CONSTRAINT {CK_GARANTIA}")
    op.create_table(
        CARGAS,
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("copia", sa.Text(), nullable=False),
        sa.Column(
            "gravada_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("nome", name=op.f(f"pk_{CARGAS}")),
        sa.CheckConstraint(CHECK_CARGA_NOME, name=op.f(CK_CARGA_NOME)),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    # Ninguém liga um interruptor entre a contagem e a volta.
    op.execute(f"LOCK TABLE {SCHEMA}.{TABELA} IN ACCESS EXCLUSIVE MODE")
    bind = op.get_bind()
    cargas = bind.execute(sa.text(f"SELECT count(*) FROM {SCHEMA}.{CARGAS}")).scalar_one()
    mexidos = bind.execute(
        sa.text(
            f"SELECT count(*) FROM {SCHEMA}.{TABELA}"
            " WHERE compras OR NOT vendas OR garantia_meses IS NOT NULL"
        )
    ).scalar_one()
    if cargas or mexidos:
        raise RuntimeError(
            f"A 0580 não desce: há {cargas} carga(s) gravada(s) e {mexidos} produto(s) com Compras "
            "ligada, Vendas desligada ou Garantia preenchida, que se perderiam. Nada foi mudado. "
            "Desfaça as cargas (--desfazer) e confira com o dono o resto antes de voltar."
        )
    op.drop_table(CARGAS, schema=SCHEMA)
    op.drop_constraint(CK_GARANTIA, TABELA, type_="check", schema=SCHEMA)
    op.drop_column(TABELA, "garantia_meses", schema=SCHEMA)
    op.drop_column(TABELA, "vendas", schema=SCHEMA)
    op.drop_column(TABELA, "compras", schema=SCHEMA)
