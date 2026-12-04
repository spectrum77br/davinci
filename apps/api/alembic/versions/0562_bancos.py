"""Cadastros › Banco: a tabela de bancos e a ligação vazia nas Contas e no Consórcio

Pedido M-438 (04/12/2026). Nada é copiado nem apagado: `bancos` nasce vazia, `banco_id` nasce nulo
em todas as contas e cotas, e o texto `financeiro_consorcio.banco` (0559) fica como está. O código
de hoje roda igual.

ESTRUTURA:
  • `bancos`: banco, agência e conta de uma empresa cadastrada. Único por empresa + banco +
    agência + conta, sem diferença de maiúsculas e de espaços nas pontas;
  • `store_info.banco_id` e `financeiro_consorcio.banco_id`, nulos.
As três ligações são RESTRICT: empresa com banco e banco em uso não podem ser apagados.

Sobe antes do código novo. `SET LOCAL lock_timeout`: contas e empresas são lidas a toda hora
(`store_info` por último, para ficar travada o mínimo). Se estourar, nada mudou: é só rodar de novo.

DOWNGRADE: para e avisa se houver banco cadastrado, ou conta ou cota com banco.

Revision ID: 0562_bancos
Revises: 0561_conferencia_dia
Create Date: 2026-12-04
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0562_bancos"
down_revision: str | None = "0561_conferencia_dia"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "bancos"
LIGADAS = ("financeiro_consorcio", "store_info")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("banco", sa.Text(), nullable=False),
        sa.Column("agencia", sa.Text(), nullable=False),
        sa.Column("conta", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABELA}")),
        sa.ForeignKeyConstraint(
            ["company_id"],
            [f"{SCHEMA}.companies.id"],
            name=op.f(f"fk_{TABELA}_company_id_companies"),
            ondelete="RESTRICT",
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_bancos_empresa_banco_agencia_conta",
        TABELA,
        [
            "company_id",
            sa.text("lower(btrim(banco))"),
            sa.text("lower(btrim(agencia))"),
            sa.text("lower(btrim(conta))"),
        ],
        unique=True,
        schema=SCHEMA,
    )
    for tabela in LIGADAS:
        op.add_column(
            tabela,
            sa.Column("banco_id", postgresql.UUID(as_uuid=True), nullable=True),
            schema=SCHEMA,
        )
        op.create_foreign_key(
            op.f(f"fk_{tabela}_banco_id_{TABELA}"),
            tabela,
            TABELA,
            ["banco_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
            ondelete="RESTRICT",
        )
        op.create_index(op.f(f"ix_{tabela}_banco_id"), tabela, ["banco_id"], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    # Ninguém cadastra nem liga banco entre a contagem e a volta.
    op.execute(f"LOCK TABLE {SCHEMA}.{TABELA} IN EXCLUSIVE MODE")
    bind = op.get_bind()
    achados = []
    for nome, conta, tabela in (
        ("bancos cadastrados", "id", TABELA),
        ("contas com banco", "banco_id", "store_info"),
        ("cotas do Consórcio com banco", "banco_id", "financeiro_consorcio"),
    ):
        if n := bind.execute(sa.text(f"SELECT count({conta}) FROM {SCHEMA}.{tabela}")).scalar_one():
            achados.append(f"{nome}: {n}")
    if achados:
        raise RuntimeError(
            "A 0562 não desce: a volta apagaria o que foi cadastrado na aba Banco ("
            + "; ".join(achados)
            + "). Nada foi mudado. Confira com o dono o que fazer antes de voltar."
        )
    for tabela in LIGADAS:
        op.drop_column(tabela, "banco_id", schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
