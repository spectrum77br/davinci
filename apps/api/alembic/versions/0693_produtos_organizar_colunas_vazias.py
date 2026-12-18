"""Saem o Organizar e três colunas do produto que ninguém usa (M-1037)

17/12/2026, aprovado pelo dono (prévia mandada): as telas Produtos e Anúncios saíram (/produtos e
/anuncios levam ao Estoque) e, com elas, o botão Organizar. Saem do banco:

- `organizar_ocultos` (as marcas do Organizar: o que ele escondeu da tela Produtos) e
  `organizar_previas` (os ids que a prévia mostrou, por 30 min). Nenhum robô lê as duas. O
  gatilho do Histórico (`historico_captura`) que a produção tem nelas sai junto com a tabela;
- `products.observation2`, `products.observation3` e `products.last_imported_at` (o "último
  import" da tela antiga). A `pricing_accounts.observation2/3` (Tabela de Preços) NÃO muda.

Na produção (17/12/2026): 9.512 marcas do Organizar (3.416 ativas), 2 prévias; observation2 e
observation3 vazias nos 2.801 produtos; last_imported_at preenchido em 48. O que havia some de vez.

ORDEM: o código NOVO primeiro, em TODOS os containers que usam os models (api, worker, worker_ui,
worker_marketplace, worker_financials, worker_sync, worker_marketing_agent), e só depois esta
migration (`exec api alembic upgrade head`). O código novo não lê nada disso e funciona com ou sem
as tabelas e as colunas; o de antes lê as três colunas em todo `select(Product)` e quebra sem elas.

`SET LOCAL lock_timeout`: com a tabela de produtos presa, a migration desiste em 5 s.

DOWNGRADE: as tabelas e as colunas voltam, VAZIAS (o que havia não volta). As tabelas voltam como a
0500 as criou (sem o gatilho do Histórico, que a produção ganhou depois).

Revision ID: 0693_produtos_organizar_colunas_vazias
Revises: 0698_contas_financeiras
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0693_produtos_organizar_colunas_vazias"
down_revision: str | None = "0698_contas_financeiras"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELAS = ("products", "product_links", "listings")
CHAVES = (
    "vinculo_morto",
    "produto_excluido_sem_anuncio",
    "produto_excluido_com_anuncio",
    "produto_inativo",
    "anuncio_loja_arquivada",
    "anuncio_encerrado",
    "anuncio_produto_excluido",
)


def _in(coluna: str, valores: tuple[str, ...]) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f'DROP TABLE IF EXISTS "{SCHEMA}".organizar_previas')
    op.execute(f'DROP TABLE IF EXISTS "{SCHEMA}".organizar_ocultos')
    op.drop_column("products", "observation2", schema=SCHEMA)
    op.drop_column("products", "observation3", schema=SCHEMA)
    op.drop_column("products", "last_imported_at", schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        "products",
        sa.Column("last_imported_at", sa.DateTime(timezone=True), nullable=True),
        schema=SCHEMA,
    )
    op.add_column("products", sa.Column("observation3", sa.Text(), nullable=True), schema=SCHEMA)
    op.add_column("products", sa.Column("observation2", sa.Text(), nullable=True), schema=SCHEMA)
    # As duas tabelas do Organizar, como a 0500 criou (vazias).
    op.create_table(
        "organizar_ocultos",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tabela", sa.String(20), nullable=False),
        sa.Column("registro_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("motivo", sa.String(40), nullable=False),
        sa.Column("lote_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("oculto_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "oculto_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("reexibido_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reexibido_em", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizar_ocultos")),
        sa.ForeignKeyConstraint(
            ["oculto_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_organizar_ocultos_oculto_por_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["reexibido_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_organizar_ocultos_reexibido_por_users"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(_in("tabela", TABELAS), name=op.f("ck_organizar_ocultos_tabela")),
        sa.CheckConstraint(_in("motivo", CHAVES), name=op.f("ck_organizar_ocultos_motivo")),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_organizar_ocultos_ativo",
        "organizar_ocultos",
        ["tabela", "registro_id"],
        unique=True,
        postgresql_where=sa.text("reexibido_em IS NULL"),
        schema=SCHEMA,
    )
    op.create_index("ix_organizar_ocultos_lote", "organizar_ocultos", ["lote_id"], schema=SCHEMA)
    op.create_table(
        "organizar_previas",
        sa.Column(
            "token",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("criado_por", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("token", name=op.f("pk_organizar_previas")),
        sa.ForeignKeyConstraint(
            ["criado_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_organizar_previas_criado_por_users"),
            ondelete="CASCADE",
        ),
        schema=SCHEMA,
    )
