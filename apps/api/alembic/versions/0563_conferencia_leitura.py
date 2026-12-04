"""Conferência: a leitura diária do robô do Mac fica na fila das coletas, sem rodada

Base comum dos pedidos M-435 (TikTok), M-436 (Ads da Amazon) e M-437 (afiliados do Mercado Livre),
04/12/2026. Nenhuma linha é criada, mudada ou apagada, e o código de hoje roda igual.

ESTRUTURA, em `conferencia_shopee_coleta`:
  • `execucao_id` passa a aceitar vazio (leitura sem rodada);
  • `leitura` ('diaria' ou 'carga'), `de` e `ate`: os dias que a leitura cobre;
  • a linha ou tem rodada, ou tem os três campos.

Sobe antes do código novo. `SET LOCAL lock_timeout`: a tabela é lida pela tela e pelos robôs. Se
estourar, nada mudou: é só rodar de novo.

DOWNGRADE: para e avisa se houver leitura gravada.

Revision ID: 0563_conferencia_leitura
Revises: 0564_ads_ml_dia
Create Date: 2026-12-04
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0563_conferencia_leitura"
down_revision: str | None = "0564_ads_ml_dia"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

COLETA = "conferencia_shopee_coleta"
# FIXOS (não importam o modelo vivo).
CHECKS = {
    "leitura": "leitura IN ('diaria', 'carga')",
    # num_nonnulls: numa comparação comum o vazio passa no CHECK.
    "rodada_ou_leitura": (
        "num_nonnulls(leitura, de, ate) = CASE WHEN execucao_id IS NULL THEN 3 ELSE 0 END"
    ),
}


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.alter_column(COLETA, "execucao_id", nullable=True, schema=SCHEMA)
    op.add_column(COLETA, sa.Column("leitura", sa.Text(), nullable=True), schema=SCHEMA)
    op.add_column(COLETA, sa.Column("de", sa.Date(), nullable=True), schema=SCHEMA)
    op.add_column(COLETA, sa.Column("ate", sa.Date(), nullable=True), schema=SCHEMA)
    for nome, condicao in CHECKS.items():
        op.create_check_constraint(op.f(f"ck_{COLETA}_{nome}"), COLETA, condicao, schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    leituras = (
        op.get_bind()
        .execute(sa.text(f"SELECT count(*) FROM {SCHEMA}.{COLETA} WHERE execucao_id IS NULL"))
        .scalar_one()
    )
    if leituras:
        raise RuntimeError(
            f"A 0563 não desce: há {leituras} leitura(s) sem rodada, que a versão de antes não "
            "aceita. Nada foi mudado. Confira com o dono o que fazer com elas antes de voltar."
        )
    for nome in CHECKS:
        op.drop_constraint(op.f(f"ck_{COLETA}_{nome}"), COLETA, schema=SCHEMA)
    for coluna in ("ate", "de", "leitura"):
        op.drop_column(COLETA, coluna, schema=SCHEMA)
    op.alter_column(COLETA, "execucao_id", nullable=False, schema=SCHEMA)
