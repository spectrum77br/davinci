"""Flex pelo Estoque: a varredura de 1 hora e o "Não autorizado" (M-1111)

18/12/2026. ESTRUTURA (só aditiva), em `flex_anuncio_estado` (models/flex.FlexAnuncioEstado):
- `recusas` (integer, NOT NULL, padrão 0): recusas seguidas que não são passageiras ao LIGAR;
- `recusa_desde` (timestamptz, NULL): a 1ª delas;
- `nao_autorizado_em` (timestamptz, NULL): quando o anúncio virou Não autorizado;
- `desligado_fora_em` (timestamptz, NULL): lido desligado na conta com a regra querendo ligado.
Todas as linhas de hoje ficam com 0 / NULL: nenhum dado é mudado aqui. Os 10 anúncios do ML que
hoje recebem 409 ao ligar viram Não autorizado na 1ª rodada do robô, pelos dados que ele já guarda
(`flex_motor._recusas_guardadas`), não por esta migration.

ORDEM: roda ANTES da API e dos workers novos (o model lê as colunas em todo select de
`flex_anuncio_estado`: código novo sem a 0710 = a rodada do Flex falha). O código de antes não
usa as colunas e fica no ar com elas criadas. `recusas` com padrão constante não reescreve a tabela.

`SET LOCAL lock_timeout`: desiste em 5 s se a rodada do Flex estiver presa na tabela.

DOWNGRADE: apaga as quatro colunas (a contagem das recusas se perde; o robô volta à regra de antes).

Revision ID: 0710_flex_varredura_tags
Revises: 0688_nf_faturamento_recado
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0710_flex_varredura_tags"
down_revision: str | None = "0688_nf_faturamento_recado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

ESTADO = "flex_anuncio_estado"
COLUNAS_ESTADO = (
    ("recusas", sa.Integer(), False, sa.text("0")),
    ("recusa_desde", sa.DateTime(timezone=True), True, None),
    ("nao_autorizado_em", sa.DateTime(timezone=True), True, None),
    ("desligado_fora_em", sa.DateTime(timezone=True), True, None),
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for nome, tipo, nulo, padrao in COLUNAS_ESTADO:
        op.add_column(
            ESTADO,
            sa.Column(nome, tipo, nullable=nulo, server_default=padrao),
            schema=SCHEMA,
        )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for nome, *_ in reversed(COLUNAS_ESTADO):
        op.drop_column(ESTADO, nome, schema=SCHEMA)
