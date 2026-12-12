"""M-756 (Prévia 144, 11/12/2026): o cadastro de Plataforma (Cadastros › Contas › Plataforma).

Só cria e relaxa; nenhum dado gravado muda:
- tabela davinci.plataformas (codigo, nome, ordem e, para a M-783, o símbolo), com os 11 códigos de
  hoje, nesta ordem e com estes nomes: ml=ML, shopee=Shopee, amazon=Amazon, aliexpress=AliExpress,
  temu=Temu, tiktok=TikTok, shein=Shein, magalu=Magalu, carrefour=Carrefour, netshoes=Netshoes,
  site=Site. Nome único sem olhar maiúsculas. Gatilho do Histórico como os outros cadastros;
- o enum pricing_platform passa a aceitar 'site' (o único código do cadastro que faltava nele; o ml
  lá é 'mercadolivre'). O enum marketplace já tem os 11.
Plataforma incluída depois entra nos dois enums pela própria inclusão
(services/plataformas.aceitar_codigo_nos_enums, ALTER TYPE … ADD VALUE IF NOT EXISTS).
companies.enabled_marketplaces já é text[] sem trava: nada muda nela.

Revision ID: 0617_plataformas
Revises: 0625_pricing_tarefas_valuation_compras
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0617_plataformas"
down_revision: str | None = "0625_pricing_tarefas_valuation_compras"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "davinci"
TABELA = "plataformas"
PLATAFORMAS = (
    ("ml", "ML"),
    ("shopee", "Shopee"),
    ("amazon", "Amazon"),
    ("aliexpress", "AliExpress"),
    ("temu", "Temu"),
    ("tiktok", "TikTok"),
    ("shein", "Shein"),
    ("magalu", "Magalu"),
    ("carrefour", "Carrefour"),
    ("netshoes", "Netshoes"),
    ("site", "Site"),
)


def upgrade() -> None:
    op.create_table(
        TABELA,
        sa.Column("codigo", sa.String(40), nullable=False),
        sa.Column("nome", sa.String(40), nullable=False),
        sa.Column("ordem", sa.Integer(), nullable=False),
        sa.Column("simbolo", sa.LargeBinary(), nullable=True),
        sa.Column("simbolo_mime", sa.Text(), nullable=True),
        sa.Column("simbolo_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("codigo", name="pk_plataformas"),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_plataformas_nome", TABELA, [sa.text("lower(nome)")], unique=True, schema=SCHEMA
    )
    valores = ", ".join(
        f"('{codigo}', '{nome}', {ordem})" for ordem, (codigo, nome) in enumerate(PLATAFORMAS, 1)
    )
    op.execute(f'INSERT INTO "{SCHEMA}".{TABELA} (codigo, nome, ordem) VALUES {valores}')  # noqa: S608
    op.execute(
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{TABELA}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )
    # PG12+ aceita ADD VALUE em transação; o valor novo não é usado antes do commit.
    op.execute(f'ALTER TYPE "{SCHEMA}".pricing_platform ADD VALUE IF NOT EXISTS \'site\'')


def downgrade() -> None:
    # O 'site' fica no pricing_platform (o PostgreSQL não tira valor de enum sem recriar o tipo).
    op.drop_table(TABELA, schema=SCHEMA)
