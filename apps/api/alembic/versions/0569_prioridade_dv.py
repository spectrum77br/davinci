"""Prioridade de estoque e regras de prioridade aceitam a tag .dv (M-463, parte C)

Pedido M-463 do dono (04/12/2026): o .dv como destino da prioridade, só quando a pessoa o escolhe no
produto. Aqui, só os dois CHECKs que listam as tags (0551 e 0555) passam a aceitar 'dv'. Nenhum dado
muda: com esta migration e o código de antes no ar, nada muda.

A troca é feita como na 0551: o CHECK novo entra NOT VALID e é validado logo depois.

A equipe aplica esta migration ANTES de publicar o código novo: sem ela, escolher .dv daria erro.

DOWNGRADE: para e avisa se houver .dv escolhido em algum produto.

`SET LOCAL lock_timeout` como na 0546: `produto_regras` é muito lida (por isso vem por último); se
não pegar a vez em 5 s, nada muda e é só rodar de novo.

Revision ID: 0569_prioridade_dv
Revises: 0567_produto_tag_envio
Create Date: 2026-12-04
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0569_prioridade_dv"
down_revision: str | None = "0567_produto_tag_envio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

# FIXOS (não importam o modelo vivo): tabela, CHECK, a regra nova e a de antes.
CHECKS: tuple[tuple[str, str, str, str], ...] = (
    (
        "produto_prioridade_regras",
        "ck_produto_prioridade_regras_tags",
        "cardinality(tags) >= 1 AND tags <@ ARRAY['ci', 'dv', 'pi', 'ra', 'sa', 'sp']::text[]",
        "cardinality(tags) >= 1 AND tags <@ ARRAY['ci', 'pi', 'ra', 'sa', 'sp']::text[]",
    ),
    (
        "produto_regras",
        "ck_produto_regras_prioridade_estoque",
        "prioridade_estoque IN ('ci', 'dv', 'pi', 'ra', 'sa', 'sp')",
        "prioridade_estoque IN ('ci', 'pi', 'ra', 'sa', 'sp')",
    ),
)


def _trocar(tabela: str, check: str, regra: str) -> None:
    op.execute(
        f'ALTER TABLE "{SCHEMA}".{tabela} DROP CONSTRAINT {check},'
        f" ADD CONSTRAINT {check} CHECK ({regra}) NOT VALID"
    )
    op.execute(f'ALTER TABLE "{SCHEMA}".{tabela} VALIDATE CONSTRAINT {check}')


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for tabela, check, nova, _antes in CHECKS:
        _trocar(tabela, check, nova)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    # Ninguém grava .dv entre a contagem e a volta.
    op.execute(
        f"LOCK TABLE {SCHEMA}.produto_prioridade_regras, {SCHEMA}.produto_regras"
        " IN ACCESS EXCLUSIVE MODE"
    )
    com_dv = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT count(*) FROM ("
                f"SELECT sku_base FROM {SCHEMA}.produto_regras WHERE prioridade_estoque = 'dv'"
                f" UNION SELECT sku_base FROM {SCHEMA}.produto_prioridade_regras"
                " WHERE 'dv' = ANY(tags)) x"
            )
        )
        .scalar_one()
    )
    if com_dv:
        raise RuntimeError(
            f"A 0569 não desce: há {com_dv} produto(s) com a prioridade .dv. Nada foi mudado. "
            "Confira com o dono o que fazer com eles antes de voltar."
        )
    for tabela, check, _nova, antes in CHECKS:
        _trocar(tabela, check, antes)
