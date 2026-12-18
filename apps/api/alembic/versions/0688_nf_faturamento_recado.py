"""Recado da nota gravado no DaVinci: nf_faturamento.recado e recado_em (M-1009, Prévia 177)

17/12/2026. Prévia 177, Fase 1, item 5. O dono: o recado da nota ("Sem estoque", "restrição")
fica gravado no DaVinci, e não só nas Observações do pedido no Bling.

ESTRUTURA (só aditiva), em `nf_faturamento` (models/nf.NfFaturamento):
- `recado` (Text, NULL): o último recado escrito no pedido (o mesmo texto das Observações).
- `recado_em` (timestamptz, NULL): quando foi escrito.
Todas as linhas de hoje ficam NULL nas duas. O recado é gravado sem mexer no `updated_at` nem nos
status (services/nf_auto_enfileirar.gravar_recado): o recuperador, a "nota em emissão" e a marca
velha do Atendimento seguem lendo a mesma hora.

ORDEM: roda ANTES da API nova, logo depois da 0687 (Pedidos › Manutenção, M-1015), que já está
no banco da produção desde 17/12/2026 à tarde; por isso esta, que nasceu como 0686 em cima da 0682,
virou a 0688 (uma cabeça só). Em 18/12/2026 a fila M-1033..M-1092 publicou 0687 → 0698 → 0693 → …
→ 0697; esta passa a vir no fim da cadeia da Prévia 177: 0697 → 0683 → 0684 → 0685 → 0688. O model lê as colunas em todo select(NfFaturamento): API nova sem a
0688 = 500 no Faturamento NF e no sweep da nota. O código de antes não usa as colunas e fica no ar
com elas criadas. Pelo publicar_frente.sh, COM_MIGRACAO=1.

`SET LOCAL lock_timeout`: só acrescenta colunas sem valor padrão (não reescreve a tabela); desiste
em 5 s se algo estiver preso em `nf_faturamento` (o sweep e o robô gravam nela o dia todo).

DOWNGRADE: apaga as duas colunas (os recados gravados se perdem; as Observações no Bling ficam).

Revision ID: 0688_nf_faturamento_recado
Revises: 0685_pedido_nota_linha
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0688_nf_faturamento_recado"
down_revision: str | None = "0685_pedido_nota_linha"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "nf_faturamento"
COLUNAS = (
    ("recado", sa.Text()),
    ("recado_em", sa.DateTime(timezone=True)),
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for nome, tipo in COLUNAS:
        op.add_column(TABELA, sa.Column(nome, tipo, nullable=True), schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for nome, _ in reversed(COLUNAS):
        op.drop_column(TABELA, nome, schema=SCHEMA)
