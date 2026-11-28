"""Modelo digitável e Certificado escolhido no cadastro do produto (M-142)

Pedido M-142 do Harry (28/11/2026, aprovado): no cadastro do produto (Produtos 2), o Modelo passa
a ser digitado (só vem do certificado, e trava, quando o certificado tem número e modelo) e o
Certificado passa a ser escolhido num menu de caixinhas com as certificações de Importação ›
Certificações. A escolha grava na MESMA coluna SKU da Certificações
(`financeiro_suprimento_skus`, uma linha por código sem a tag) — nada novo para isso.

ESTRUTURA (só aditiva; nada existente é lido, copiado ou reescrito):

* `produto_regras.modelo` (varchar 120, vazia): o Modelo digitado, pela chave da Cor (`sku_base`,
  o código sem a tag de envio). O Histórico já cobre `produto_regras` (gatilho da 0516): a coluna
  entra nele sozinha, com o nome "Modelo".
* `produto_sem_certificado` (vazia): o código (a família, como a coluna SKU guarda: "z2813",
  "dg019", "uaf001m1") que alguém DESMARCOU no menu — fica sem certificado mesmo que a linha da
  Tabela de Preços tenha um gravado. Sai quando o código ganha um certificado. Gatilho do
  Histórico na tabela nova (se a função existir; o worker também põe ao subir).

NO DIA EM QUE FOR AO AR nada muda para ninguém: nenhum modelo digitado, nenhum código
desmarcado; os 74 códigos já ligados na coluna SKU continuam e abrem marcados.

DOWNGRADE: tira a tabela e a coluna (os modelos digitados e os "nenhum" se perdem: esses códigos
voltam a mostrar o certificado da linha da Tabela de Preços, se ela tiver; as escolhas de
certificado já gravadas na coluna SKU continuam, porque são da Certificações).

`SET LOCAL lock_timeout` como na 0508/0518/0521…0524: a regra da casa vale para toda migration.

Revision ID: 0525_produto_modelo_certificado
Revises: 0524_produto_midias
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0525_produto_modelo_certificado"
down_revision: str | None = "0524_produto_midias"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

REGRAS = "produto_regras"
COLUNA = "modelo"
MODELO_MAX = 120  # FIXO: models/produto_regras.MODELO_MAX

TABELA = "produto_sem_certificado"
# FIXOS (não importam o modelo vivo): o CHECK (models/produto_regras.CHECK_FAMILIA) e os nomes
# finais (`op.f`) da PK, do CHECK e da FK, os mesmos que a convenção do modelo dá
# (models/base.NAMING_CONVENTION).
CHECK_FAMILIA = (
    "sku <> '' AND sku = lower(btrim(sku)) AND strpos(sku, '.') = 0 AND strpos(sku, '+') = 0"
)
PK = "pk_produto_sem_certificado"
CK = "ck_produto_sem_certificado_sku"
FK_QUEM = "fk_produto_sem_certificado_atualizado_por_users"

_GATILHO = (
    "DO $$ BEGIN"
    " IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
    "            WHERE n.nspname = '{schema}' AND p.proname = 'historico_captura')"
    " AND NOT EXISTS (SELECT 1 FROM pg_trigger t"
    "                 WHERE t.tgrelid = '\"{schema}\".{tabela}'::regclass"
    "                 AND t.tgname = 'historico_captura') THEN"
    '  CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{schema}".{tabela}'
    "  FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
    '  EXECUTE FUNCTION "{schema}".historico_captura();'
    " END IF; END $$"
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        REGRAS,
        sa.Column(COLUNA, sa.String(MODELO_MAX), nullable=True),
        schema=SCHEMA,
    )
    op.create_table(
        TABELA,
        sa.Column("sku", sa.Text(), nullable=False),
        sa.Column("atualizado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("sku", name=op.f(PK)),
        sa.CheckConstraint(CHECK_FAMILIA, name=op.f(CK)),
        sa.ForeignKeyConstraint(
            ["atualizado_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f(FK_QUEM),
            ondelete="SET NULL",
        ),
        schema=SCHEMA,
    )
    op.execute(_GATILHO.format(schema=SCHEMA, tabela=TABELA))


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_table(TABELA, schema=SCHEMA)
    op.drop_column(REGRAS, COLUNA, schema=SCHEMA)
