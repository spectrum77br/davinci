"""A Cidade de cada Tag de envio (M-361)

Pedido M-361 do dono (03/12/2026): Cadastros › Tag de envio ganha a Cidade de onde cada tag sai,
para o Flex do Mercado Livre. Só cadastro: nenhum robô lê.

ESTRUTURA (só uma tabela nova): `produto_tag_cidades`, uma linha por tag com cidade, ligada pelo id
da tag (renomear acompanha; apagar a tag apaga a cidade). Nasce vazia; as cidades aprovadas entram
pela carga `scripts/tag_cidade_carga_m361.py`. O código novo funciona sem ela e o de antes não a lê.

`SET LOCAL lock_timeout` como na 0555: a chave para `produto_cadastros` pede uma trava curta nela.

DOWNGRADE: apaga a tabela (as cidades gravadas se perdem; as tags não são tocadas).

Revision ID: 0556_tag_envio_cidade
Revises: 0555_prioridade_regras
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0556_tag_envio_cidade"
down_revision: str | None = "0555_prioridade_regras"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "produto_tag_cidades"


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
        sa.Column("cidade", sa.String(60), nullable=False),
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
