"""Tag de envio do produto sem tag no código (M-463)

Pedido M-463 do dono (04/12/2026): "Os produtos que estiverem como avulso estiverem a numeração
inicial como Z e no centro de custo como celular, pertencem ao estoque .dv."

ESTRUTURA (só aditiva, molde da 0539): `produto_regras.tag_envio_id` (uuid, pode ficar vazia), com
FK para `produto_cadastros(id)` ON DELETE RESTRICT (a tag escolhida num produto não sai de
Cadastros) e índice. Vazia em todos: a carga é o roteiro scripts/produto_tag_envio_carga_m463.py. O
Histórico já cobre a tabela (gatilho da 0516).

A equipe aplica esta migration ANTES de publicar o código novo, que lê a coluna. O código de hoje
roda igual com ela.

DOWNGRADE: para e avisa se houver tag gravada.

Vem DEPOIS da 0568 (M-465), publicada antes dela.

`SET LOCAL lock_timeout` como na 0546: a tabela é muito lida; se não pegar a vez em 5 s, é só rodar
de novo.

Revision ID: 0567_produto_tag_envio
Revises: 0568_anuncios_excluidos
Create Date: 2026-12-04
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0567_produto_tag_envio"
down_revision: str | None = "0568_anuncios_excluidos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
CADASTROS = "produto_cadastros"
COLUNA = "tag_envio_id"
FK = f"fk_{TABELA}_{COLUNA}_{CADASTROS}"
INDICE = f"ix_{TABELA}_{COLUNA}"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, postgresql.UUID(as_uuid=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_foreign_key(
        op.f(FK),
        TABELA,
        CADASTROS,
        [COLUNA],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="RESTRICT",
    )
    op.create_index(op.f(INDICE), TABELA, [COLUNA], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    # Ninguém grava tag entre a contagem e a volta.
    op.execute(f"LOCK TABLE {SCHEMA}.{TABELA} IN ACCESS EXCLUSIVE MODE")
    tags = (
        op.get_bind()
        .execute(sa.text(f"SELECT count(*) FROM {SCHEMA}.{TABELA} WHERE {COLUNA} IS NOT NULL"))
        .scalar_one()
    )
    if tags:
        raise RuntimeError(
            f"A 0567 não desce: há {tags} produto(s) com Tag de envio, que se perderia. Nada foi "
            "mudado. Confira com o dono o que fazer com eles antes de voltar."
        )
    op.drop_index(op.f(INDICE), table_name=TABELA, schema=SCHEMA)
    op.drop_constraint(op.f(FK), TABELA, type_="foreignkey", schema=SCHEMA)
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
