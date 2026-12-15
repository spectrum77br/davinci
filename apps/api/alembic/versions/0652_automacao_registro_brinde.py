"""A promessa do brinde na oferta do pedido não pago (M-881)

Harry, 14/12/2026 (Atendimento › Cupom): o brinde do não pago passa a ser pela faixa do valor
do pedido e pelo centro de custo da conta. O valor e os centros podem mudar entre a mensagem e
o pagamento: o que foi prometido fica guardado na linha da oferta e é ele que entra no pedido.

ESTRUTURA: `atendimento_automacao_registros.brinde`, JSONB anulável, sem default e sem índice
(nada é reescrito: a tabela tem ~1.500 linhas novas por dia e o motor roda de minuto em
minuto). As ofertas já enviadas ficam NULL e seguem a regra de antes (o brinde pelo item).
Nada do comprador: centro, total, faixa, código e nome do brinde e o fim da frase.

`SET LOCAL lock_timeout`: a trava da tabela é curta; com ela presa, a migration desiste em 5 s
em vez de parar o motor.

A API e os workers novos leem a coluna: a migration sobe ANTES deles. O código de antes não a
usa.

DOWNGRADE: tira a coluna. As promessas se perdem: a oferta enviada e ainda não paga volta a
ganhar o brinde pelo item (AirTag ou chaveiro).

Revision ID: 0652_automacao_registro_brinde
Revises: 0651_chamado_propostas
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0652_automacao_registro_brinde"
down_revision: str | None = "0651_chamado_propostas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "atendimento_automacao_registros"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column("brinde", postgresql.JSONB(none_as_null=True), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column(TABELA, "brinde", schema=SCHEMA)
