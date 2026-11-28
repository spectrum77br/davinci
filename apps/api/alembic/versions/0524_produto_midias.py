"""Quadros "Fotos medidas" e "Fotos salvado" POR PRODUTO (M-126)

Pedido M-126 do Harry (28/11/2026, aprovado): no cadastro do produto (Produtos 2), dois quadros
novos de fotos — "Fotos medidas" (as fotos que comprovam as dimensões, na linha do título
DIMENSÕES) e "Fotos salvado" (depois de Embalagem). Diferente de Fotos e Embalagem, que são da
LINHA da Tabela de Preços (pricing_products.fotos_*/embalagens_*), os dois são POR PRODUTO, pelo
código sem a tag de envio (`sku_base`, a mesma chave da Cor e da Margem mín: dg115.ci e dg115.sp
dividem as mesmas fotos), e funcionam também em produto sem linha.

ESTRUTURA (só aditiva; nenhum dado existente é lido, copiado ou reescrito): a tabela
`produto_midias`, uma linha por produto × quadro (PK sku_base + quadro; quadro 'medidas' ou
'salvado'), com a pasta do quadro no MEGA (`pasta_mega`), o link público dela (`link_mega`), a
contagem (`fotos_count`, `videos_count`; NULL = nunca contado), quando foi contada
(`midias_contadas_em`, que o Histórico ignora) e quem mexeu por último. `sku` é a cópia gerada do
sku_base, para o Histórico mostrar o produto. O gatilho do Histórico vai na tabela nova, se a função
do Histórico existir (o worker também põe ao subir; aqui é para valer já no primeiro minuto).

NO DIA EM QUE FOR AO AR a tabela está vazia (todo produto mostra "+ Adicionar" nos dois quadros).
A pasta no MEGA só nasce no primeiro envio (services/produto_midias.pasta_padrao:
"/Produtos 2/Fotos por produto/<sku_base>/Fotos medidas" e ".../Fotos salvado"). Nada no MEGA é
movido, renomeado ou apagado, e os quadros Fotos e Embalagem não mudam.

DOWNGRADE: tira a tabela (o DaVinci esquece onde estão as fotos dos dois quadros; os ARQUIVOS
continuam no MEGA, nas mesmas pastas, e um upgrade de novo volta a achá-los no próximo envio, que
usa a mesma pasta padrão).

`SET LOCAL lock_timeout` como na 0508/0518/0521/0522: a regra da casa vale para toda migration.

Revision ID: 0524_produto_midias
Revises: 0523_produto_medidas_anuncio
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0524_produto_midias"
down_revision: str | None = "0523_produto_medidas_anuncio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_midias"
# FIXOS (não importam o modelo vivo): os CHECKs (os textos de models/produto_regras.CHECK_SKU_BASE e
# CHECK_QUADRO) e os nomes finais (`op.f`) da PK, dos CHECKs e da FK, os mesmos que a convenção do
# modelo dá (models/base.NAMING_CONVENTION).
CHECK_SKU_BASE = "sku_base <> '' AND sku_base = lower(sku_base)"
CHECK_QUADRO = "quadro IN ('medidas', 'salvado')"
PK = "pk_produto_midias"
CK_SKU_BASE = "ck_produto_midias_sku_base"
CK_QUADRO = "ck_produto_midias_quadro"
FK_QUEM = "fk_produto_midias_atualizado_por_users"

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
    op.create_table(
        TABELA,
        sa.Column("sku_base", sa.Text(), nullable=False),
        sa.Column("quadro", sa.Text(), nullable=False),
        sa.Column("sku", sa.Text(), sa.Computed("sku_base", persisted=True)),
        sa.Column("pasta_mega", sa.Text(), nullable=True),
        sa.Column("link_mega", sa.Text(), nullable=True),
        sa.Column("fotos_count", sa.Integer(), nullable=True),
        sa.Column("videos_count", sa.Integer(), nullable=True),
        sa.Column("midias_contadas_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("atualizado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("sku_base", "quadro", name=op.f(PK)),
        sa.CheckConstraint(CHECK_SKU_BASE, name=op.f(CK_SKU_BASE)),
        sa.CheckConstraint(CHECK_QUADRO, name=op.f(CK_QUADRO)),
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
