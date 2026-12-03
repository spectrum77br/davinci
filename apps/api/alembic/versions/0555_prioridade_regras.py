"""Regras de prioridade por produto e o registro do que elas mudariam (M-356)

Pedido M-356 do dono (03/12/2026): "Em prioridade, precisamos criar regras. Uma regra geral que
define a prioridade por tag de envio ou regras específicas que definam horários e dias." O campo
prioridade de hoje (`produto_regras.prioridade_estoque`) fica como está e é o 1º da regra geral.

ESTRUTURA (só tabelas novas; nada muda em `produto_regras` nem em outra tabela):
  • `produto_prioridade_regras`: a regra geral (uma por número: as tags do 2º em diante, em ordem)
    e as específicas (dias, 0 = segunda; hora de início e de fim, São Paulo; uma tag). Os CHECKs
    seguram a forma de cada uma; as tags são as do CHECK da 0551.
  • `prioridade_regras_registro`: o que as regras mudariam em cada pedido, uma linha por pedido e
    produto. Só o robô da prioridade escreve (pedido à parte) e fica fora do Histórico.

As duas nascem vazias e nada as lê além das rotas novas: com elas no banco e o código de antes no
ar, nada muda. A equipe aplica esta migration antes do código novo.

`SET LOCAL lock_timeout` como na 0554: a chave para `users` pede uma trava curta nela.

DOWNGRADE: apaga as duas tabelas (as regras gravadas se perdem; a Prioridade de hoje não é tocada).

Revision ID: 0555_prioridade_regras
Revises: 0554_precos_tarefas_semanal
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0555_prioridade_regras"
down_revision: str | None = "0554_precos_tarefas_semanal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

REGRAS = "produto_prioridade_regras"
REGISTRO = "prioridade_regras_registro"

# FIXOS (não importam o modelo vivo; os mesmos textos de models/produto_regras.py).
CHECKS_REGRAS: dict[str, str] = {
    "sku_base": "sku_base <> '' AND sku_base = lower(sku_base)",
    "tipo": "tipo IN ('geral', 'especifica')",
    "tags": "cardinality(tags) >= 1 AND tags <@ ARRAY['ci', 'pi', 'ra', 'sa', 'sp']::text[]",
    "forma": (
        "(tipo = 'geral' AND dias IS NULL AND hora_inicio IS NULL AND hora_fim IS NULL) OR "
        "(tipo = 'especifica' AND dias IS NOT NULL AND hora_inicio IS NOT NULL "
        "AND hora_fim IS NOT NULL AND cardinality(tags) = 1)"
    ),
    "dias": "cardinality(dias) >= 1 AND dias <@ ARRAY[0, 1, 2, 3, 4, 5, 6]::smallint[]",
    "horario": "hora_fim >= hora_inicio",
}


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        REGRAS,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("sku_base", sa.Text(), nullable=False),
        sa.Column("sku", sa.Text(), sa.Computed("sku_base", persisted=True), nullable=True),
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column("dias", postgresql.ARRAY(sa.SmallInteger()), nullable=True),
        sa.Column("hora_inicio", sa.Time(), nullable=True),
        sa.Column("hora_fim", sa.Time(), nullable=True),
        sa.Column("tags", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column(
            "atualizado_por",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.users.id",
                ondelete="SET NULL",
                name=op.f(f"fk_{REGRAS}_atualizado_por_users"),
            ),
            nullable=True,
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{REGRAS}")),
        *(
            sa.CheckConstraint(texto, name=op.f(f"ck_{REGRAS}_{nome}"))
            for nome, texto in CHECKS_REGRAS.items()
        ),
        schema=SCHEMA,
    )
    op.create_index(f"ix_{REGRAS}_sku_base", REGRAS, ["sku_base"], schema=SCHEMA)
    op.create_index(
        f"uq_{REGRAS}_geral",
        REGRAS,
        ["sku_base"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("tipo = 'geral'"),
    )
    op.create_table(
        REGISTRO,
        sa.Column("bling_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("sku_base", sa.Text(), nullable=False),
        sa.Column("numero", sa.Text(), nullable=True),
        sa.Column("sku", sa.Text(), nullable=False),
        sa.Column("quantidade", sa.Integer(), nullable=False),
        sa.Column("entrada_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tag_hoje", sa.Text(), nullable=True),
        sa.Column("tag_regras", sa.Text(), nullable=True),
        sa.Column("regra", sa.Text(), nullable=True),
        sa.Column(
            "visto_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("bling_id", "sku_base", name=op.f(f"pk_{REGISTRO}")),
        schema=SCHEMA,
    )
    op.create_index(f"ix_{REGISTRO}_entrada_em", REGISTRO, ["entrada_em"], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_table(REGISTRO, schema=SCHEMA)
    op.drop_table(REGRAS, schema=SCHEMA)
