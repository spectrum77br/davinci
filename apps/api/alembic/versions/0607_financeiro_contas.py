"""M-727: Financeiro › Contas (abas Pagar e Receber) — a tabela `financeiro_contas`.

Só a tabela, vazia. As 24 faturas da Contas a pagar e as contas da Contas a receber NÃO são
copiadas aqui: é o roteiro scripts/financeiro_carga.py, que simula por padrão e só grava com
--gravar, depois do OK do Eduardo (o mesmo da carga dos cadastros da M-726). As tabelas antigas
(`faturas` e `financeiro_contas_a_receber`) ficam como estão: nada é apagado.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "0607_financeiro_contas"
down_revision = "0606_financeiro_agentes"
branch_labels = None
depends_on = None

SCHEMA = "davinci"
TABELA = "financeiro_contas"


def upgrade() -> None:
    op.create_table(
        TABELA,
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column(
            "centro_custo_id",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.centros_custo.id", ondelete="RESTRICT"),
        ),
        sa.Column(
            "agente_id",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.financeiro_agentes.id", ondelete="RESTRICT"),
        ),
        sa.Column("observacao", sa.Text()),
        sa.Column("emissao", sa.Date()),
        sa.Column("vencimento", sa.Date(), nullable=False),
        sa.Column("valor", sa.Numeric(14, 2)),
        sa.Column("parcela_tipo", sa.Text(), nullable=False, server_default="so_conta"),
        sa.Column("parcela_numero", sa.Integer()),
        sa.Column("parcela_total", sa.Integer()),
        sa.Column("frequencia", sa.Text()),
        sa.Column("grupo_id", UUID(as_uuid=True)),
        sa.Column(
            "created_by",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="SET NULL"),
        ),
        sa.Column("origem", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        # Nomes curtos: a convenção do Base (env.py) põe o "ck_financeiro_contas_" na frente.
        sa.CheckConstraint("tipo IN ('pagar', 'receber')", name="tipo_valido"),
        sa.CheckConstraint(
            "(parcela_tipo = 'so_conta' AND parcela_numero IS NULL AND parcela_total IS NULL"
            " AND frequencia IS NULL)"
            " OR (parcela_tipo = 'parcelamento' AND frequencia IS NULL"
            " AND parcela_numero IS NOT NULL AND parcela_total IS NOT NULL"
            " AND parcela_numero BETWEEN 1 AND parcela_total)"
            " OR (parcela_tipo = 'frequencia' AND frequencia IS NOT NULL"
            " AND frequencia IN ('semanal', 'quinzenal', 'mensal', 'semestral', 'anual')"
            " AND parcela_numero IS NOT NULL AND parcela_total IS NOT NULL"
            " AND parcela_numero BETWEEN 1 AND parcela_total)",
            name="parcela_coerente",
        ),
        schema=SCHEMA,
    )
    for coluna in ("centro_custo_id", "agente_id", "vencimento", "grupo_id"):
        op.create_index(f"ix_{TABELA}_{coluna}", TABELA, [coluna], schema=SCHEMA)
    op.execute(
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{TABELA}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def downgrade() -> None:
    op.drop_table(TABELA, schema=SCHEMA)
