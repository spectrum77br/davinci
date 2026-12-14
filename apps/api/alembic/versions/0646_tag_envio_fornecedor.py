"""O Fornecedor de cada Tag de envio (M-869)

Pedido M-869 do dono (14/12/2026, Prévia 155): Cadastros › Estoque › Tag de envio ganha a coluna
Fornecedor ("o fornecedor vai estar cadastrado no armazém"; armazém = tag de envio). O botão
Financeiro da Conferência (M-870) lê daqui o fornecedor de cada armazém.

ESTRUTURA (só uma tabela nova, vazia): `produto_tag_fornecedores`, uma linha por tag com
fornecedor, no molde da Cidade (0556): ligada pelo id da tag (apagar a tag apaga a linha) e pelo id
do fornecedor em `financeiro_agentes` (ON DELETE SET NULL: o fornecedor excluído deixa a tag sem
fornecedor, sem erro). O código novo funciona sem ela e o de antes não a lê.

`SET LOCAL lock_timeout` como na 0556: as chaves pedem uma trava curta nas duas tabelas.

DOWNGRADE: apaga a tabela (os fornecedores escolhidos se perdem; tags e fornecedores ficam).

Revision ID: 0646_tag_envio_fornecedor
Revises: 0645_melhor_envio_envios
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0646_tag_envio_fornecedor"
down_revision: str | None = "0645_melhor_envio_envios"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "produto_tag_fornecedores"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column(
            "produto_cadastro_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.produto_cadastros.id",
                ondelete="CASCADE",
                name=op.f(f"fk_{TABELA}_produto_cadastro_id_produto_cadastros"),
            ),
            nullable=False,
        ),
        sa.Column(
            "fornecedor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.financeiro_agentes.id",
                ondelete="SET NULL",
                name=op.f(f"fk_{TABELA}_fornecedor_id_financeiro_agentes"),
            ),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("produto_cadastro_id", name=op.f(f"pk_{TABELA}")),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_table(TABELA, schema=SCHEMA)
