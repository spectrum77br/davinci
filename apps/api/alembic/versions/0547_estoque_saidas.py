"""Estoque (antigo Produtos 2) › painel de estoque › "Saída" (M-252): a tabela das saídas manuais

Pedido M-252 do dono (02/12/2026, aprovado na Prévia 72): saída manual de estoque, só
administrador e até o disponível, guardando sempre quem lançou, com data e hora. Só uma tabela
nova, com as colunas e os índices da `estoque_entradas` (0510):

- `estoque_saidas`: uma saída por chave da tela (`idem_key` única: a mesma chave nunca lança duas
  vezes), `numero` curto por sequência PRÓPRIA (a observação do extrato diz "Saída DaVinci #N"),
  quem lançou (`criado_por` SET NULL e `criado_por_nome`, NOT NULL: gravado sempre, do login),
  quando (`created_at`; `lancada_at` ao sair), produto (`sku`, `bling_product_id`), `quantidade`
  (CHECK 1..100000), `observacao`, `custo` (sempre vazio: a saída não leva custo), o `status`
  (CHECK: pendente / enviando / ok / falhou / sem_confirmacao), `erro` (o texto que a tela mostra),
  `tentativa_at`, `mov_ref` (como na entrada; a saída nunca é confirmada pelo extrato) e
  `bling_lancamento_id`. Índices: `lower(sku)` (lista por produto), parcial do andamento
  (pendente/enviando: o robô de 2 min) e `bling_product_id`.

Fica COM o gatilho do Histórico (o diário do worker instala, como na 0510/0545): quem deu saída
de estoque é o que o Histórico serve para mostrar.

Só aditiva: sem ALTER em tabela existente. `SET LOCAL lock_timeout` como na 0510/0545: a FK nova
aponta para `users`; se algo segurar o catálogo, desiste em 5 s e é só rodar de novo.

DOWNGRADE: apaga a tabela (nada de fora aponta para ela) e a sequência. Os lançamentos já feitos
ficam no estoque (para desfazer uma saída, lança-se uma entrada).

Revision ID: 0547_estoque_saidas
Revises: 0546_produto_modelo_fabricante
Create Date: 2026-12-02
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0547_estoque_saidas"
down_revision: str | None = "0546_produto_modelo_fabricante"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

SAIDAS = "estoque_saidas"
SEQ = "estoque_saidas_numero_seq"
ESTADOS = "'pendente','enviando','ok','falhou','sem_confirmacao'"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(sa.schema.CreateSequence(sa.Sequence(SEQ, schema=SCHEMA)))
    op.create_table(
        SAIDAS,
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "numero",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text(f"nextval('{SCHEMA}.{SEQ}'::regclass)"),
        ),
        sa.Column("idem_key", sa.Text(), nullable=False),
        sa.Column("sku", sa.Text(), nullable=False),
        sa.Column("bling_product_id", sa.BigInteger(), nullable=False),
        sa.Column("quantidade", sa.Integer(), nullable=False),
        sa.Column("custo", sa.Numeric(14, 4), nullable=True),
        sa.Column("observacao", sa.Text(), nullable=True),
        sa.Column(
            "criado_por",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.users.id",
                ondelete="SET NULL",
                name=op.f(f"fk_{SAIDAS}_criado_por_users"),
            ),
            nullable=True,
        ),
        sa.Column("criado_por_nome", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'pendente'")),
        sa.Column("erro", sa.Text(), nullable=True),
        sa.Column("tentativa_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lancada_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mov_ref", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("bling_lancamento_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{SAIDAS}")),
        sa.UniqueConstraint("numero", name=op.f(f"uq_{SAIDAS}_numero")),
        sa.UniqueConstraint("idem_key", name=op.f(f"uq_{SAIDAS}_idem_key")),
        sa.CheckConstraint("quantidade BETWEEN 1 AND 100000", name=op.f(f"ck_{SAIDAS}_quantidade")),
        sa.CheckConstraint(f"status IN ({ESTADOS})", name=op.f(f"ck_{SAIDAS}_status")),
        schema=SCHEMA,
    )
    op.execute(f"ALTER SEQUENCE {SCHEMA}.{SEQ} OWNED BY {SCHEMA}.{SAIDAS}.numero")
    op.create_index("ix_estoque_saidas_sku", SAIDAS, [sa.text("lower(sku)")], schema=SCHEMA)
    # O robô só olha as saídas em andamento: índice parcial pequeno.
    op.create_index(
        "ix_estoque_saidas_andamento",
        SAIDAS,
        ["status"],
        schema=SCHEMA,
        postgresql_where=sa.text("status IN ('pendente','enviando')"),
    )
    op.create_index(
        "ix_estoque_saidas_bling_product_id", SAIDAS, ["bling_product_id"], schema=SCHEMA
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_table(SAIDAS, schema=SCHEMA)  # a sequência sai junto (OWNED BY)
    op.execute(f"DROP SEQUENCE IF EXISTS {SCHEMA}.{SEQ}")
