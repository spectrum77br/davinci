"""Flex pela tag de cada conta: as tabelas da rodada de observar (M-365)

Pedido M-365 do dono (03/12/2026): "Se a conta estiver com a opção Flex para São Paulo, o sistema
faz a verificação se existe estoque naquela tag e ativa o Flex daquela conta." Por ora só registra,
e só com a chave `flex_tag_por_conta` em "observar" (nasce desligada).

ESTRUTURA (só duas tabelas novas, vazias; nenhuma outra muda):
  • `flex_tag_conta`: por conta, quantos anúncios o robô ligaria e desligaria pela tag dela, e a
    hora. A foto da última rodada.
  • `flex_tag_leitura`: se o anúncio está com Flex na plataforma, só das contas que o robô não move
    hoje. À parte de `flex_anuncio_estado`, que a tela e o vigia leem.
Sem chave estrangeira, de propósito: a migration não trava `store_info` nem `integrations`.

Sobe antes do código novo; sem ela, a chave vale "desligado". DOWNGRADE: apaga as duas.

Revision ID: 0558_flex_tag_conta
Revises: 0557_store_info_flex
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0558_flex_tag_conta"
down_revision: str | None = "0557_store_info_flex"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.create_table(
        "flex_tag_conta",
        sa.Column("store_info_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tag", sa.Text(), nullable=True),
        sa.Column("motivo", sa.Text(), nullable=True),
        sa.Column("ligaria", sa.Integer(), nullable=False),
        sa.Column("desligaria", sa.Integer(), nullable=False),
        sa.Column("sem_leitura", sa.Integer(), nullable=False),
        sa.Column("calculado_em", sa.DateTime(timezone=True), nullable=False),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("store_info_id", name=op.f("pk_flex_tag_conta")),
        schema=SCHEMA,
    )
    op.create_table(
        "flex_tag_leitura",
        sa.Column("integration_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("observado", sa.Text(), nullable=True),
        sa.Column("reler_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("integration_id", "external_id", name=op.f("pk_flex_tag_leitura")),
        sa.CheckConstraint(
            "observado IN ('ligado', 'desligado')", name=op.f("ck_flex_tag_leitura_observado")
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("flex_tag_leitura", schema=SCHEMA)
    op.drop_table("flex_tag_conta", schema=SCHEMA)
