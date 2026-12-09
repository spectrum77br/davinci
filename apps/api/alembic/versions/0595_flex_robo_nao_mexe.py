"""Flex: anúncios em que o robô não mexe (09/12/2026)

Pedido do dono (09/12/2026): a airfryer uaf002m1 da ATV (Shopee 58270939416) e da mini (Shopee
23595368876) não tem lote de venda (.sp/.ci/...), então o robô desligava a Entrega Direta que a
equipe ligava à mão — 5 vezes só na manhã de 09/12. "Para essas duas faça o robô não desativar por
enquanto, depois eu peço para desativar."

ESTRUTURA (só aditiva, uma tabela nova):
- `flex_robo_nao_mexe`: um anúncio (conta + id na plataforma) em que o robô do Flex não liga nem
  desliga — nem na rodada, nem no passe rápido da Shopee, nem pela venda Flex sem peça. Continua
  lendo (a tela mostra o estado). Uma PESSOA ainda desliga pela tela ("Desligar selecionados",
  emergência). Tirar a linha = o robô volta a seguir a regra na rodada seguinte.
- Sem FK para `integrations` de propósito: a FK trava a tabela de contas (escrita o tempo todo) na
  publicação; a linha de uma conta apagada não faz nada (o motor só olha as contas do Flex).

DADOS: nada muda. A tabela nasce vazia; as linhas entram à mão, com o OK do dono, anúncio a anúncio.
O Histórico põe o gatilho nela (é decisão de pessoa, não escrita da máquina).

O código de antes roda igual com a tabela (não a lê).

DOWNGRADE: apaga a tabela (o robô volta a mexer em todos).

ENCADEAMENTO: vem depois da 0594 (a ponta do main em 09/12/2026). Se outra migration entrar antes,
quem publicar por último troca o `down_revision` (só essa linha e o "Revises" abaixo).

Revision ID: 0595_flex_robo_nao_mexe
Revises: 0594_adspower_servidor_auto
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0595_flex_robo_nao_mexe"
down_revision: str | None = "0594_adspower_servidor_auto"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "flex_robo_nao_mexe"


def upgrade() -> None:
    op.create_table(
        TABELA,
        sa.Column("integration_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("motivo", sa.Text(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint(
            "integration_id", "external_id", name=op.f("pk_flex_robo_nao_mexe")
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table(TABELA, schema=SCHEMA)
