"""Produtos 2 › Incluir › Copiar produto (M-230): o registro de cada cópia

Pedido M-230 do dono (02/12/2026, aprovado na Prévia 71): copiar um produto (simples ou kit) com
outra tag de envio, criando no cadastro o novo e as peças que faltam, só administrador e sem
nunca criar duas vezes. Só uma tabela nova:

- `produto_copias`: uma linha por chave da tela (`idem_key` única: a mesma chave devolve o mesmo
  resultado ou continua de onde parou). Quem (`criado_por` SET NULL, `criado_por_nome`), quando
  (`created_at`), a origem (`origem_sku`, `origem_bling_id`), a `tag`, o `codigo` novo, o `estado`
  (CHECK: rodando / pronta / parada), os passos (`codigos`, cada código a criar com o estado
  pendente/enviando/ok/falhou, gravado ANTES de mandar), as peças do kit novo (`pecas`), os custos
  das peças guardados antes do kit (`custos`), as `falhas`, os `avisos`, a `mensagem` de quando
  parou e `concluido_em` (com índice: o ERP procura as cópias prontas das últimas horas para trazer
  o produto novo ao Produtos 2 sem esperar a leitura de 1 hora).

M-244 (02/12/2026, junto, antes de publicar): `linhas_antigas` (uuid[], vazia de fábrica) = as
linhas de `products` que a cópia reaproveita (código que só existia excluído no cadastro) e ainda
não limpou — kit, Transferir e entrada de estoque não as usam até lá. O resto da M-244 mora nos
passos (`codigos`, JSONB): como a linha estava, os números que o código já tinha e o estoque
virtual de antes dos anúncios dela.

Fica COM o gatilho do Histórico (o diário do worker instala, como na 0510): quem copiou um produto
é o que o Histórico serve para mostrar.

Sem ALTER em tabela existente. `SET LOCAL lock_timeout` como na 0510: a FK nova aponta para
`users`; se algo segurar o catálogo, desiste em 5 s e é só rodar de novo.

DOWNGRADE: apaga a tabela (nada de fora aponta para ela). Os produtos criados pelas cópias ficam.

Revision ID: 0545_produto_copias
Revises: 0544_store_info_impressao
Create Date: 2026-12-02
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0545_produto_copias"
down_revision: str | None = "0544_store_info_impressao"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

COPIAS = "produto_copias"
ESTADOS = "'rodando','pronta','parada'"


def _lista(nome: str) -> sa.Column:
    return sa.Column(
        nome,
        postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
        server_default=sa.text("'[]'::jsonb"),
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        COPIAS,
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idem_key", sa.Text(), nullable=False),
        sa.Column("origem_sku", sa.Text(), nullable=False),
        sa.Column("origem_bling_id", sa.BigInteger(), nullable=True),
        sa.Column("tag", sa.Text(), nullable=False),
        sa.Column("codigo", sa.Text(), nullable=False),
        sa.Column("estado", sa.Text(), nullable=False, server_default=sa.text("'rodando'")),
        _lista("codigos"),
        _lista("pecas"),
        _lista("custos"),
        _lista("falhas"),
        _lista("avisos"),
        sa.Column("mensagem", sa.Text(), nullable=True),
        sa.Column(
            "criado_por",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{SCHEMA}.users.id",
                ondelete="SET NULL",
                name=op.f(f"fk_{COPIAS}_criado_por_users"),
            ),
            nullable=True,
        ),
        sa.Column("criado_por_nome", sa.Text(), nullable=True),
        sa.Column("concluido_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "linhas_antigas",
            postgresql.ARRAY(postgresql.UUID(as_uuid=True)),
            nullable=False,
            server_default=sa.text("'{}'::uuid[]"),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{COPIAS}")),
        sa.UniqueConstraint("idem_key", name=op.f(f"uq_{COPIAS}_idem_key")),
        sa.CheckConstraint(f"estado IN ({ESTADOS})", name=op.f(f"ck_{COPIAS}_estado")),
        schema=SCHEMA,
    )
    op.create_index(op.f(f"ix_{COPIAS}_concluido_em"), COPIAS, ["concluido_em"], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_table(COPIAS, schema=SCHEMA)
