"""M-726: Cadastros › Financeiro › Fornecedor e Cliente (tabela `financeiro_agentes`).

Só a tabela. A carga inicial dos nomes (Fornecedor pela coluna Serviço da Contas a pagar, Cliente
pela Contas a receber) NÃO está aqui: é o roteiro scripts/financeiro_carga.py, que simula por
padrão e só grava com --gravar, depois do OK do Eduardo.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "0606_financeiro_agentes"
down_revision = "0603_devolutions_manutencao_finalizada"
branch_labels = None
depends_on = None

SCHEMA = "davinci"
TABELA = "financeiro_agentes"


def upgrade() -> None:
    op.create_table(
        TABELA,
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("papel", sa.Text(), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("tipo_pessoa", sa.Text()),
        sa.Column("documento", sa.Text()),
        sa.Column("inscricao_estadual", sa.Text()),
        sa.Column("endereco", sa.Text()),
        sa.Column("email", sa.Text()),
        sa.Column("telefone", sa.Text()),
        sa.Column("contato", sa.Text()),
        sa.Column("origem", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("papel IN ('fornecedor', 'cliente')", name="papel_valido"),
        sa.CheckConstraint(
            "tipo_pessoa IS NULL OR tipo_pessoa IN ('PJ', 'PF')",
            name="tipo_pessoa_valido",
        ),
        sa.CheckConstraint(
            "inscricao_estadual IS NULL OR tipo_pessoa = 'PJ'",
            name="ie_so_pj",
        ),
        schema=SCHEMA,
    )
    op.execute(
        f'CREATE UNIQUE INDEX uq_financeiro_agentes_papel_nome ON "{SCHEMA}".{TABELA}'
        " (papel, lower(nome))"
    )
    op.execute(
        f'CREATE UNIQUE INDEX uq_financeiro_agentes_papel_documento ON "{SCHEMA}".{TABELA}'
        " (papel, documento) WHERE documento IS NOT NULL"
    )
    op.execute(
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{TABELA}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def downgrade() -> None:
    op.drop_table(TABELA, schema=SCHEMA)
