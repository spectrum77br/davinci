"""pedido_cep_loja — o CEP da entrega que a loja (ML/Shopee) diz, por pedido

Dono, 30/11/2026 (pedido 311099, Shopee 261129H3YNSY25): o cliente mudou o endereço na loja
depois da compra; o Bling ficou com o CEP antigo (02730-020) e a etiqueta saiu com o novo
(02849-020). A NF sairia com o endereço velho e o Tracken (que busca pelo CEP) dizia "ainda não
está na transportadora". O shipment check passa a ler o CEP do destinatário na MESMA leitura em
que já descobre o Flex e o prazo (services/cep_loja) e guarda SÓ o CEP e quando foi lido.

ESTRUTURA (só aditiva: uma tabela nova, nenhuma existente é tocada; nada a migrar — a tabela
nasce vazia e o shipment check a preenche no primeiro minuto):

- `pedido_cep_loja`: `bling_id` (PK, o pedido do Bling — sem FK: `bling_orders` tem uma linha
  por item), `numero` (o número do pedido no Bling, para a NF automática e a aba Flex; índice),
  `cep` (NOT NULL, CHECK só 8 dígitos) e `lido_em` (default now()). Nada de nome, rua, telefone
  ou documento. FORA do Histórico (`historico/sql.EXCLUIDAS`): é da máquina.

DOWNGRADE: apaga a tabela (o código antigo não a conhece; os CEPs lidos se perdem e voltam na
leitura seguinte quando a migration subir de novo).

`SET LOCAL lock_timeout` como na 0532…0534: a tabela é nova, mas a regra da casa vale para toda
migration.

Revision ID: 0535_pedido_cep_loja
Revises: 0534_conciliacao_rateio
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0535_pedido_cep_loja"
down_revision: str | None = "0534_conciliacao_rateio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "pedido_cep_loja"
# FIXO (não importa o model vivo): models/pedido_cep_loja.CHECK_CEP
CHECK_CEP = "cep ~ '^[0-9]{8}$'"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column("bling_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("numero", sa.Text(), nullable=True),
        sa.Column("cep", sa.Text(), nullable=False),
        sa.Column(
            "lido_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.PrimaryKeyConstraint("bling_id", name=op.f(f"pk_{TABELA}")),
        sa.CheckConstraint(CHECK_CEP, name=op.f(f"ck_{TABELA}_cep")),
        schema=SCHEMA,
    )
    op.create_index(op.f(f"ix_{TABELA}_numero"), TABELA, ["numero"], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.execute(f'DROP TABLE IF EXISTS "{SCHEMA}".{TABELA}')
