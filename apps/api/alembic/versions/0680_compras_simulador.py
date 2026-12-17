"""O Simulador de importação de Compras, com o câmbio do dia (M-987, Prévia 157, Parte A)

16/12/2026. O dono: um Simulador só, o MESMO para Celular, Eletro e Mala, com o câmbio do dia
(PTAX de venda do Banco Central). A conta é a que já existe (services/simulacao_pdf.calcular).

ESTRUTURA (só aditiva): a tabela `compras_simulador`, com UMA linha (id = 1, CHECK), criada aqui
com os valores da planilha de cotação 67why AF2 do dono:
- Frete + Seguro por container US$ 6.500,00; Frete nacional R$ 6.500,00; Inspeção pré-embarque
  US$ 200,00;
- II 18%, IPI 6,5%, PIS 2,1%, COFINS 9,65%, AFRMM 8%;
- taxas por container (R$): Armazenagem 5.000,00, Corretagem câmbio 400,00, Despachante
  honorários 1.688,00, Despachante S.D.A 500,00, Taxa BL 6.600,00, Taxa SISCOMEX 154,23;
- sobre o subtotal: ICMS 4%, Impostos federais saída NF 3,5%, Taxas gerais de importação 3%;
- sobre o CIF: Intermediação 16%.
O câmbio começa vazio: a primeira leitura (ou o robô do dia) busca o PTAX.

NÃO MEXE em import_cotacao_params, nos lotes (taxa, frete_pct, adicional) nem na Simulação do
Financeiro (financeiro_simulacao): o câmbio do Simulador nunca se mistura com o de Compras.

ORDEM: depois da 0679 (centros de custo da pessoa). O código novo lê a tabela; o de antes não a usa.
`SET LOCAL lock_timeout`: só cria uma tabela nova (nada existente é travado além de `users`, pela
chave estrangeira).

DOWNGRADE: apaga a tabela (os valores mudados na tela se perdem; nada mais depende dela).

Revision ID: 0680_compras_simulador
Revises: 0679_usuario_centros_custo
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0680_compras_simulador"
down_revision: str | None = "0679_usuario_centros_custo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "compras_simulador"

# (coluna, precisão, escala, valor de fábrica)
VALORES: tuple[tuple[str, int, int, str], ...] = (
    ("frete_seguro_usd", 12, 2, "6500.00"),
    ("frete_nacional_brl", 12, 2, "6500.00"),
    ("inspecao_usd", 12, 2, "200.00"),
    ("aliquota_ii", 8, 6, "0.18"),
    ("aliquota_ipi", 8, 6, "0.065"),
    ("aliquota_pis", 8, 6, "0.021"),
    ("aliquota_cofins", 8, 6, "0.0965"),
    ("aliquota_afrmm", 8, 6, "0.08"),
    ("armazenagem_brl", 12, 2, "5000.00"),
    ("corretagem_cambio_brl", 12, 2, "400.00"),
    ("despachante_honorarios_brl", 12, 2, "1688.00"),
    ("despachante_sda_brl", 12, 2, "500.00"),
    ("taxa_bl_brl", 12, 2, "6600.00"),
    ("taxa_siscomex_brl", 12, 2, "154.23"),
    ("aliquota_icms", 8, 6, "0.04"),
    ("aliquota_impostos_fed", 8, 6, "0.035"),
    ("aliquota_taxas_gerais", 8, 6, "0.03"),
    ("aliquota_intermediacao", 8, 6, "0.16"),
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column("id", sa.Integer(), nullable=False),
        *(sa.Column(c, sa.Numeric(p, e), nullable=False) for c, p, e, _ in VALORES),
        sa.Column("cambio_dia", sa.Numeric(10, 4), nullable=True),
        sa.Column("data_cambio", sa.Date(), nullable=True),
        sa.Column("cambio_buscado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("atualizado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("id = 1", name=op.f("ck_compras_simulador_uma_linha")),
        sa.ForeignKeyConstraint(
            ["atualizado_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_compras_simulador_atualizado_por_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compras_simulador")),
        schema=SCHEMA,
    )
    colunas = ", ".join(c for c, *_ in VALORES)
    valores = ", ".join(v for *_, v in VALORES)
    op.execute(f'INSERT INTO "{SCHEMA}".{TABELA} (id, {colunas}) VALUES (1, {valores})')  # noqa: S608


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_table(TABELA, schema=SCHEMA)
