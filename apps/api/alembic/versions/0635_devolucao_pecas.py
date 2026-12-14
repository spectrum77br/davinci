"""Devolução por peça no DaVinci (M-834, parte B de 8 da "Devolução vai para Pedidos", 13/12/2026)

Cada peça do kit (uma linha de `devolutions`, por unidade) passa a guardar a situação dela, se foi
defeito de fábrica, os serviços, o armazém, o produto que veio no lugar, o custo lido no Estoque
na hora de salvar, o valor que o chamado cobra, o responsável e se o pacote chegou. Quem grava é a
janela "Devolução do pedido N" do Pedidos (services/devolucao_pecas.py), sem Bling.

ESTRUTURA (só cria): 15 colunas novas em `devolutions`, todas NULL. `peca_situacao_id` NULL = a
linha antiga, que segue pela condição e pelo robô antigo como hoje. Um índice parcial pelo pedido
nas linhas novas (a lista da Manutenção e o sync leem por ele).

DADOS: nenhum. Nenhuma linha muda.

DOWNGRADE: recusa se houver peça lançada (peca_situacao_id); vazio, tira o índice e as 15 colunas.

ENCADEAMENTO: linear, depois da ponta do main na hora de publicar. Uma ponta só.

Revision ID: 0635_devolucao_pecas
Revises: 0638_pricing_resumo_melhoria_equipe
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0635_devolucao_pecas"
down_revision: str | None = "0638_pricing_resumo_melhoria_equipe"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "davinci"
TABELA = "devolutions"
INDICE = "ix_devolutions_peca_pedido"

COLUNAS: tuple[tuple[str, sa.types.TypeEngine], ...] = (
    ("peca_situacao_id", sa.Integer()),
    ("peca_chegou", sa.Boolean()),
    ("peca_fabrica", sa.Boolean()),
    ("peca_servicos", postgresql.JSONB()),
    ("peca_armazem", sa.Text()),
    ("peca_entrada_sku", sa.Text()),
    ("peca_entrada_em", sa.DateTime(timezone=True)),
    ("peca_produto_veio", sa.Text()),
    ("peca_custo", sa.Numeric(14, 2)),
    ("peca_valor_cobrar", sa.Numeric(14, 2)),
    ("peca_responsavel_id", postgresql.UUID(as_uuid=True)),
    ("peca_salva_em", sa.DateTime(timezone=True)),
    ("peca_salva_por", postgresql.UUID(as_uuid=True)),
    ("peca_chave", sa.Text()),
    ("peca_bling_id", sa.BigInteger()),
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")
    for nome, tipo in COLUNAS:
        fk = (
            [sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="SET NULL")]
            if nome in ("peca_responsavel_id", "peca_salva_por")
            else []
        )
        op.add_column(TABELA, sa.Column(nome, tipo, *fk, nullable=True), schema=SCHEMA)
    op.create_index(
        INDICE,
        TABELA,
        [sa.text("btrim(pedido_bling)")],
        schema=SCHEMA,
        postgresql_where=sa.text("peca_situacao_id IS NOT NULL"),
    )


def downgrade() -> None:
    # Descer apagaria as peças lançadas pela janela do Pedidos: recusa se houver alguma.
    n = (
        op.get_bind()
        .execute(
            sa.text("SELECT count(*) FROM davinci.devolutions WHERE peca_situacao_id IS NOT NULL")
        )
        .scalar()
    )
    if n:
        raise RuntimeError(
            f"0635: {n} peça(s) lançada(s) pela janela do Pedidos; descer apagaria. Nada foi feito."
        )
    op.drop_index(INDICE, table_name=TABELA, schema=SCHEMA)
    for nome, _tipo in reversed(COLUNAS):
        op.drop_column(TABELA, nome, schema=SCHEMA)
