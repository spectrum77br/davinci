"""Pedidos: a nota do pedido no DaVinci, tabela pedido_nota_linha (M-1012, Prévia 177, item 8)

17/12/2026. O dono aprovou ("Sim, pode seguir"): uma "nota do pedido" no DaVinci, no lugar das
Observações do Bling, na ficha da Pedidos e no Atendimento. Nesta fase ninguém grava.

ESTRUTURA (só aditiva), tabela NOVA `pedido_nota_linha` (models/pedido_nota):
- `id` (bigint identity, PK): a ordem das linhas (a mais nova em cima).
- `numeroloja` (texto, 1 a 64): o número da PLATAFORMA (a chave do pedido aqui; nenhum número de
  pedido novo). Índice (numeroloja, id).
- `integration_id` (uuid, ANULÁVEL, sem FK): a conta, quando a loja é uma conta ligada ao DaVinci.
- `data` (date): o dia do "dd/mm". `texto` (1 a 2000). `origem`: troca, nf, margem, devolucao ou
  equipe (CHECK).
- `criado_por` (uuid, FK users SET NULL, índice parcial; nulo = robô). `criado_em` (padrão now()).
Uma linha por registro; nada é apagado nem reescrito. Nasce VAZIA: `pedido_nota.adicionar` existe
e ninguém chama; o Atendimento e a ficha da Pedidos mostram o mesmo de hoje.

ORDEM: roda ANTES da API nova. O painel do Atendimento lê a nota num bloco protegido (falha = a
resposta de hoje) e a rota GET /api/pedidos-venda/{numero}/nota daria 500 sem a tabela: a ficha
da Pedidos não mostra nada nesse caso (erro = nada). O código de antes não conhece a tabela e fica
no ar com ela criada. Pelo publicar_frente.sh, COM_MIGRACAO=1.

`SET LOCAL lock_timeout`: só cria a tabela nova e os índices dela; a FK pede uma trava curta em
`users` (desiste em 5 s se algo estiver preso lá).

DOWNGRADE: apaga a tabela (as linhas, se houver, se perdem; as Observações do Bling continuam lá,
como reserva).

Revision ID: 0685_pedido_nota_linha
Revises: 0684_pedido_situacao_local
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0685_pedido_nota_linha"
down_revision: str | None = "0684_pedido_situacao_local"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "pedido_nota_linha"
# Os mesmos do model (models/pedido_nota); cópia fixa: a migração não muda com o model.
ORIGENS = ("troca", "nf", "margem", "devolucao", "equipe")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("numeroloja", sa.Text(), nullable=False),
        sa.Column("integration_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("data", sa.Date(), nullable=False),
        sa.Column("texto", sa.Text(), nullable=False),
        sa.Column("origem", sa.Text(), nullable=False),
        sa.Column("criado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "origem IN ('" + "', '".join(ORIGENS) + "')",
            name=op.f("ck_pedido_nota_linha_origem"),
        ),
        sa.CheckConstraint(
            "length(btrim(numeroloja)) > 0 AND length(numeroloja) <= 64",
            name=op.f("ck_pedido_nota_linha_numeroloja"),
        ),
        sa.CheckConstraint(
            "length(btrim(texto)) > 0 AND length(texto) <= 2000",
            name=op.f("ck_pedido_nota_linha_texto"),
        ),
        sa.ForeignKeyConstraint(
            ["criado_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_pedido_nota_linha_criado_por_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pedido_nota_linha")),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_pedido_nota_linha_numeroloja_id",
        TABELA,
        ["numeroloja", "id"],
        unique=False,
        schema=SCHEMA,
    )
    op.create_index(
        "ix_pedido_nota_linha_criado_por",
        TABELA,
        ["criado_por"],
        unique=False,
        schema=SCHEMA,
        postgresql_where=sa.text("criado_por IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index("ix_pedido_nota_linha_criado_por", table_name=TABELA, schema=SCHEMA)
    op.drop_index("ix_pedido_nota_linha_numeroloja_id", table_name=TABELA, schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
