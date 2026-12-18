"""Pedidos: a situação dona no DaVinci, tabela pedido_situacao_local (M-1011, Prévia 177, item 7)

17/12/2026. O dono aprovou ("Sim, pode seguir"): a situação mudada no DaVinci não pode ser desfeita
pelo Bling. Nesta fase só a base no servidor; ninguém grava.

ESTRUTURA (só aditiva), tabela NOVA `pedido_situacao_local` (models/pedido_situacao):
- `bling_id` (bigint, PK): o pedido que já existe no espelho `bling_orders`. Nenhum número de
  pedido novo nasce aqui.
- `situacao` (bigint): a situação que o DaVinci deu (id de `situacao_bling`, sem FK, como o
  histórico: a marca nunca pode falhar por uma situação que a sincronização ainda não trouxe).
- `usuario_id` (uuid, FK users SET NULL, índice parcial), `usuario_nome` (texto não vazio),
  `quando` (timestamptz, padrão now()), `observacao` (texto).
Nasce VAZIA: `services/situacao_local.mudar` é a única que grava, e ninguém a chama ainda. Com a
tabela vazia, a releitura do pedido, a varredura diária e a rede de segurança fazem o de hoje.

ORDEM: roda ANTES da API nova. O `upsert_order` novo lê a marca na mesma consulta que já lia a
situação de antes do pedido: API nova sem a 0684 = a releitura de todo pedido já gravado falha.
O código de antes não conhece a tabela e fica no ar com ela criada. Pelo publicar_frente.sh,
COM_MIGRACAO=1.

`SET LOCAL lock_timeout`: só cria a tabela nova e o índice dela; a FK pede uma trava curta em
`users` (desiste em 5 s se algo estiver preso lá).

DOWNGRADE: apaga a tabela (as marcas, se houver, se perdem; o pedido volta a seguir o Bling na
próxima releitura, o que já é o comportamento de hoje).

Revision ID: 0684_pedido_situacao_local
Revises: 0683_store_info_codigo_vinculo
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0684_pedido_situacao_local"
down_revision: str | None = "0683_store_info_codigo_vinculo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "pedido_situacao_local"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column("bling_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("situacao", sa.BigInteger(), nullable=False),
        sa.Column("usuario_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("usuario_nome", sa.Text(), nullable=False),
        sa.Column(
            "quando",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("observacao", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "length(btrim(usuario_nome)) > 0",
            name=op.f("ck_pedido_situacao_local_usuario_nome"),
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_pedido_situacao_local_usuario_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("bling_id", name=op.f("pk_pedido_situacao_local")),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_pedido_situacao_local_usuario_id",
        TABELA,
        ["usuario_id"],
        unique=False,
        schema=SCHEMA,
        postgresql_where=sa.text("usuario_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index("ix_pedido_situacao_local_usuario_id", table_name=TABELA, schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
