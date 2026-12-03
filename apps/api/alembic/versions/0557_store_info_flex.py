"""Tag de envio do Flex de cada conta (M-357)

Pedido M-357 do dono (03/12/2026): "Colocar em contas uma coluna após endereço de devolução. Com o
nome Flex. Nessa coluna deverá aparecer a opção de indicar qual tag de envio cada conta deve optar
para fazer o Flex."

ESTRUTURA (só uma tabela nova; nada muda em `store_info` nem em outra tabela):
  • `store_info_flex`, uma linha por conta: a tag ESCOLHIDA em Cadastros › Contas (a linha da Tag
    de envio em `produto_cadastros`: renomear a tag acompanha; RESTRICT, a tag escolhida não sai)
    e, para o robô do Flex usar depois, a tag e a cidade EM USO e desde quando (vazias: a tela não
    mexe nelas). Apagar a conta apaga a linha. Tabela à parte, e não coluna em `store_info`, para
    quem lê a conta não depender desta migration.

Nasce vazia e nenhum robô a lê: só cadastro. As escolhas de 03/12 entram por um comando à parte
(scripts/store_info_flex_carga_m357.py). A equipe aplica esta migration antes do código novo.

`SET LOCAL lock_timeout` como na 0555: as chaves pedem uma trava curta nas duas tabelas.

DOWNGRADE: apaga a tabela (as escolhas se perdem; as contas e as tags não são tocadas).

Revision ID: 0557_store_info_flex
Revises: 0556_tag_envio_cidade
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0557_store_info_flex"
down_revision: str | None = "0556_tag_envio_cidade"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "store_info_flex"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column(
            "store_info_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.store_info.id",
                ondelete="CASCADE",
                name=op.f(f"fk_{TABELA}_store_info_id_store_info"),
            ),
            nullable=False,
        ),
        sa.Column(
            "flex_tag_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.produto_cadastros.id",
                ondelete="RESTRICT",
                name=op.f(f"fk_{TABELA}_flex_tag_id_produto_cadastros"),
            ),
            nullable=True,
        ),
        sa.Column("tag_em_uso", sa.Text(), nullable=True),
        sa.Column("cidade_em_uso", sa.Text(), nullable=True),
        sa.Column("em_uso_desde", sa.DateTime(timezone=True), nullable=True),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("store_info_id", name=op.f(f"pk_{TABELA}")),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_table(TABELA, schema=SCHEMA)
