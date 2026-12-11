"""M-748 a M-751 (Prévia 142, Partes C a F): a tabela nova de reembolsos

Pedido do dono (11/12/2026): "crie uma subaba reembolsos dentro de pedidos" com "Centro de custo,
pedido, tipo do reembolso, valor, contas, observações"; "valor positivo gera contas a receber,
negativo gera contas a pagar"; "o prejuizo é um valor negativo".

ESTRUTURA (só aditiva; a tabela antiga `refunds` não muda):
  * `reembolsos`: uma linha por reembolso, com o Valor com sinal, o tipo (0614), o centro de custo,
    a origem (tela, migrado, manutencao, garantia, automatico) e a conta gerada em Financeiro ›
    Contas (`conta_id`, SET NULL: conta excluída lá = volta para "Gerar conta").
  * `reembolso_virada`: uma linha só, gravada pela migração dos antigos (o script
    scripts/reembolsos_migrar, que roda à parte, com prévia). Vazia = nada mudou ainda.
  * `financeiro_contas.reembolso_id`: o reembolso que gerou a conta (um por conta).

DADOS: nenhum. Os 1.480 da tela antiga entram pelo script, não por aqui.

DOWNGRADE: apaga as duas tabelas e a coluna (as contas geradas por reembolso ficam em Contas).

Revision ID: 0615_reembolsos
Revises: 0614_reembolso_tipos_pagamento_fornecedor
Create Date: 2026-12-11
"""

# ruff: noqa: S608
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0615_reembolsos"
down_revision: str | None = "0614_reembolso_tipos_pagamento_fornecedor"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

ORIGENS = ("tela", "migrado", "manutencao", "garantia", "automatico")


def _gatilho(tabela: str) -> None:
    op.execute(
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{tabela}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def _uuid() -> postgresql.UUID:
    return postgresql.UUID(as_uuid=True)


def _quando(nome: str) -> sa.Column:
    return sa.Column(nome, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    lista = ", ".join(f"'{o}'" for o in ORIGENS)
    op.create_table(
        "reembolsos",
        sa.Column("id", _uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("pedido", sa.Text()),
        sa.Column("pedido_interno", sa.Text()),
        sa.Column("conta", sa.Text()),
        sa.Column("plataforma", sa.Text()),
        sa.Column(
            "tipo_id",
            _uuid(),
            sa.ForeignKey(f"{SCHEMA}.reembolso_tipos.id", ondelete="RESTRICT"),
        ),
        sa.Column(
            "centro_custo_id",
            _uuid(),
            sa.ForeignKey(f"{SCHEMA}.centros_custo.id", ondelete="RESTRICT"),
        ),
        sa.Column("valor", sa.Numeric(14, 2)),
        sa.Column("observacoes", sa.Text()),
        sa.Column("chamado", sa.Text()),
        _quando("data"),
        sa.Column("origem", sa.Text(), nullable=False, server_default="tela"),
        sa.Column("origem_ref", sa.Text()),
        sa.Column("finalizado", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "conta_id",
            _uuid(),
            sa.ForeignKey(f"{SCHEMA}.financeiro_contas.id", ondelete="SET NULL"),
        ),
        sa.Column("created_by", _uuid(), sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="SET NULL")),
        sa.Column("lancamento_id", _uuid()),
        sa.Column("excluido_em", sa.DateTime(timezone=True)),
        _quando("created_at"),
        _quando("updated_at"),
        schema=SCHEMA,
    )
    tabela = f'"{SCHEMA}".reembolsos'
    op.execute(
        f"ALTER TABLE {tabela} ADD CONSTRAINT ck_reembolsos_origem_valida"
        f" CHECK (origem IN ({lista}))"
    )
    op.execute(
        f"CREATE UNIQUE INDEX uq_reembolsos_origem_ref ON {tabela} (origem_ref)"
        " WHERE origem_ref IS NOT NULL"
    )
    op.execute(
        f"CREATE UNIQUE INDEX uq_reembolsos_conta_id ON {tabela} (conta_id)"
        " WHERE conta_id IS NOT NULL"
    )
    op.execute(
        f"CREATE UNIQUE INDEX uq_reembolsos_lancamento_id ON {tabela} (lancamento_id)"
        " WHERE lancamento_id IS NOT NULL"
    )
    for coluna in ("pedido", "pedido_interno", "data"):
        op.execute(f"CREATE INDEX ix_reembolsos_{coluna} ON {tabela} ({coluna})")
    _gatilho("reembolsos")

    op.create_table(
        "reembolso_virada",
        sa.Column("id", sa.SmallInteger(), primary_key=True, server_default=sa.text("1")),
        _quando("migrado_em"),
        sa.Column("por", sa.Text()),
        sa.Column("espelhado_em", sa.DateTime(timezone=True)),
        schema=SCHEMA,
    )
    op.execute(
        f'ALTER TABLE "{SCHEMA}".reembolso_virada ADD CONSTRAINT ck_reembolso_virada_uma_linha'
        " CHECK (id = 1)"
    )
    _gatilho("reembolso_virada")

    op.add_column("financeiro_contas", sa.Column("reembolso_id", _uuid()), schema=SCHEMA)
    op.execute(
        f'CREATE UNIQUE INDEX uq_financeiro_contas_reembolso_id ON "{SCHEMA}".financeiro_contas'
        " (reembolso_id) WHERE reembolso_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute(f'DROP INDEX IF EXISTS "{SCHEMA}".uq_financeiro_contas_reembolso_id')
    op.drop_column("financeiro_contas", "reembolso_id", schema=SCHEMA)
    op.drop_table("reembolso_virada", schema=SCHEMA)
    op.drop_table("reembolsos", schema=SCHEMA)
