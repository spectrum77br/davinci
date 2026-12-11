"""Garantia no Atendimento: o Custo do caso do SAC e a venda achada pelo CPF (M-737/M-738)

Pedido do dono (Prévia 140, 10/12/2026, aprovado com "Sim, pode enviar"): a aba Garantia do
Atendimento tem o Custo digitado na linha de cada formulário do SAC, e "esse custo vai alimentar a
planilha reembolso" (a linha Manutenção do pedido, Motivo "Garantia US-26-000X"). A venda passa a
ser achada pela NF do PRODUTO e, se não achar, pelo CPF do formulário (uma venda só).

ESTRUTURA (só aditiva):
  - `garantia_sac.custo` numeric(12,2) NULL, nunca negativo (vazio = sem custo);
  - o vínculo `cpf` (a venda achada só pelo CPF) entra na checagem `vinculo_valido`, ao lado de
    pedido, nf, cpf_produto e manual (os casos que existem não mudam).
Nada retroativo: os 4 casos de hoje ficam sem custo.

DOWNGRADE: tira a coluna e volta a checagem de antes (falha se algum caso já foi ligado pelo
`cpf`: desfaça o vínculo antes).

Revision ID: 0611_garantia_sac_custo
Revises: 0610_redes_sociais_cadastro
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0611_garantia_sac_custo"
down_revision: str | None = "0610_redes_sociais_cadastro"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "garantia_sac"
CK_CUSTO = "ck_garantia_sac_custo_nao_negativo"
CK_VINCULO = "ck_garantia_sac_vinculo_valido"
VINCULOS_ANTES = ("pedido", "nf", "cpf_produto", "manual")
VINCULOS_DEPOIS = ("pedido", "nf", "cpf_produto", "cpf", "manual")


def _lista(valores: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABELA, sa.Column("custo", sa.Numeric(12, 2), nullable=True), schema=SCHEMA)
    op.execute(
        f'ALTER TABLE "{SCHEMA}".{TABELA} ADD CONSTRAINT {CK_CUSTO} '
        "CHECK (custo IS NULL OR custo >= 0)"
    )
    op.execute(f'ALTER TABLE "{SCHEMA}".{TABELA} DROP CONSTRAINT IF EXISTS {CK_VINCULO}')
    op.execute(
        f'ALTER TABLE "{SCHEMA}".{TABELA} ADD CONSTRAINT {CK_VINCULO} '
        f"CHECK (vinculo IS NULL OR vinculo IN ({_lista(VINCULOS_DEPOIS)}))"
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f'ALTER TABLE "{SCHEMA}".{TABELA} DROP CONSTRAINT IF EXISTS {CK_VINCULO}')
    op.execute(
        f'ALTER TABLE "{SCHEMA}".{TABELA} ADD CONSTRAINT {CK_VINCULO} '
        f"CHECK (vinculo IS NULL OR vinculo IN ({_lista(VINCULOS_ANTES)}))"
    )
    op.execute(f'ALTER TABLE "{SCHEMA}".{TABELA} DROP CONSTRAINT IF EXISTS {CK_CUSTO}')
    op.drop_column(TABELA, "custo", schema=SCHEMA)
