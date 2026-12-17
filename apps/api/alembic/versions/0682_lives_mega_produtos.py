"""Lives: link do MEGA, números à mão e produtos do Estoque (M-997, Prévia 177)

17/12/2026. O dono: "o sistema grava a live pelo obs studio e arquiva a live no mega… esse
processo é automático" e "digita e escolhe o produto, descrição igual a tabela de estoque -->
produtos, pode colocar diversos produtos".

ESTRUTURA (só aditiva), em `marketing_lives` (models/marketing_live.MarketingLive):
- `link_mega` (Text, NULL): o vídeo da live no MEGA. O gravador do Mac mini manda pela rota do
  robô; a tela só grava enquanto o gravador não mandou.
- `metricas_manual` (JSONB, NULL): o que a pessoa preencheu à mão (números, Início, Fim e o link
  colado), para o robô não apagar e para saber o que "veio da plataforma".
- `produtos_codigos` (JSONB, NULL): os códigos SEM a tag dos produtos Simples escolhidos.
- `produtos_descricoes` (JSONB, NULL): a Descrição de cada código no dia em que foi escolhido.
Todas as lives de hoje ficam NULL nas quatro: nada muda nelas (o texto `produtos` fica).

ORDEM: roda ANTES da API nova, logo depois da 0681. O model lê as colunas em todo
select(MarketingLive): API nova sem a 0682 = 500 na aba Lives e na rota do gravador. O código de
antes não usa as colunas e fica no ar com elas criadas. Pelo publicar_frente.sh, COM_MIGRACAO=1.

`SET LOCAL lock_timeout`: só acrescenta colunas sem valor padrão (não reescreve a tabela);
desiste em 5 s se algo estiver preso em `marketing_lives`.

DOWNGRADE: apaga as quatro colunas novas (o link do MEGA, os números à mão e os produtos
escolhidos se perdem; o resto da live fica).

Revision ID: 0682_lives_mega_produtos
Revises: 0681_cotacao_lista
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0682_lives_mega_produtos"
down_revision: str | None = "0681_cotacao_lista"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "marketing_lives"
COLUNAS = (
    ("link_mega", sa.Text()),
    ("metricas_manual", postgresql.JSONB(astext_type=sa.Text())),
    ("produtos_codigos", postgresql.JSONB(astext_type=sa.Text())),
    ("produtos_descricoes", postgresql.JSONB(astext_type=sa.Text())),
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for nome, tipo in COLUNAS:
        op.add_column(TABELA, sa.Column(nome, tipo, nullable=True), schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for nome, _ in reversed(COLUNAS):
        op.drop_column(TABELA, nome, schema=SCHEMA)
