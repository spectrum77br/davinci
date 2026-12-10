"""O "Texto na descrição" de cada Composição (M-741)

Pedido M-741 (10/12/2026): o Incluir › Novo produto cria sozinho os Kits 1 a 8 do celular, e a
Descrição de cada kit é a do celular + o texto da composição ("<celular> + Óculos" no Kit 7).

ESTRUTURA (só uma tabela nova): `produto_composicao_textos`, uma linha por Composição com texto,
ligada pelo id (renomear acompanha; apagar a composição apaga o texto). Só no banco: nenhuma tela
mostra. Tabela à parte, como a da Cidade (0556), para o código de antes não depender dela.

CARGA: os 8 textos aprovados, pela ESTRUTURA das composições do centro Celular (não pelo nome).
Composição que não existir fica sem texto (o kit dela nasce só com a Descrição do celular).

`SET LOCAL lock_timeout` como na 0556: a chave para `produto_cadastros` pede uma trava curta nela.

DOWNGRADE: apaga a tabela (os textos se perdem; as composições não são tocadas).

Revision ID: 0603_composicao_texto_descricao
Revises: 0602_pedido_item_armazem
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0603_composicao_texto_descricao"
down_revision: str | None = "0602_pedido_item_armazem"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "produto_composicao_textos"
CENTRO = "celular"
# estrutura da composição (Cadastros › Estoque composição) → texto no fim da Descrição do kit.
TEXTOS = (
    ("+a001", "+ Fone"),
    ("+a003", "+ Fone U9"),
    ("+a004", "+ Relógio"),
    ("+a003+a004", "+ Fone U9 + Relógio"),
    ("+a004+a019", "+ Relógio + Tag"),
    ("+a003+a019", "+ Fone + Tag"),
    ("+a020", "+ Óculos"),
    ("+a003+a019+a020", "+ Óculos + Fone + Tag"),
)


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
        sa.Column("texto", sa.String(60), nullable=False),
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
        sa.PrimaryKeyConstraint("produto_cadastro_id", name=op.f(f"pk_{TABELA}")),
        schema=SCHEMA,
    )
    carga = sa.text(
        f"INSERT INTO {SCHEMA}.{TABELA} (produto_cadastro_id, texto) "  # noqa: S608
        f"SELECT c.id, :texto FROM {SCHEMA}.produto_cadastros c "
        f"JOIN {SCHEMA}.produto_cadastro_tipos t ON t.id = c.tipo_id "
        f"JOIN {SCHEMA}.centros_custo cc ON cc.id = c.centro_custo_id "
        "WHERE t.chave = 'composicao' AND lower(btrim(cc.nome)) = :centro "
        "AND replace(lower(coalesce(c.estrutura, '')), ' ', '') = :estrutura "
        "ON CONFLICT (produto_cadastro_id) DO NOTHING"
    )
    conexao = op.get_bind()
    for estrutura, texto in TEXTOS:
        conexao.execute(carga, {"texto": texto, "centro": CENTRO, "estrutura": estrutura})


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_table(TABELA, schema=SCHEMA)
