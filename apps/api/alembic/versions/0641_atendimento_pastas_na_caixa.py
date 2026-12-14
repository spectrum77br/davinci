"""Pastas marcadas do e-mail debaixo da conta na Caixa (M-859 "E", Harry 13/12/2026, Prévia 152)

O dono (13/12): "Toda vez que uma pasta estiver ticada, ela aparece debaixo da conta."

ESTRUTURA (só cria; nada some):
- mail_folders.na_caixa (boolean, false): a pasta MARCADA aparece debaixo de cada conta na Caixa
  (no lugar dos 4 grupos fixos Problemas · Envios · Devolução · Informativo).
- mail_folders_na_caixa_bkp_1412 (NOVA): as pastas que a carga marcou e o valor de antes.

DADOS (a carga do texto, liberada pelo "publique" do Eduardo de 13/12 21:40):
services/mail_atendimento/carga_na_caixa_1412.executar — na "Principal — Tuta" as pastas
ativas *problemas, devoluçoes, envio e informativo (nome exato); nas outras caixas as dos nomes
que os grupos de antes procuravam. netshoes não. Rodar de novo não muda nada; o log imprime
antes -> depois.

DOWNGRADE: tira a coluna (a bkp fica).

ENCADEAMENTO: linear, depois da 0638 (gerentes, a ponta do main na publicação de 14/12). Uma ponta só.

Revision ID: 0641_atendimento_pastas_na_caixa
Revises: 0638_pricing_resumo_melhoria_equipe
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0641_atendimento_pastas_na_caixa"
down_revision: str | None = "0638_pricing_resumo_melhoria_equipe"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    s = SCHEMA
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.add_column(
        "mail_folders",
        sa.Column("na_caixa", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        schema=s,
    )
    from app.services.mail_atendimento import carga_na_caixa_1412

    resultado = carga_na_caixa_1412.executar(op.get_bind(), s)
    carga_na_caixa_1412.imprimir(resultado)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.drop_column("mail_folders", "na_caixa", schema=SCHEMA)
