"""Vídeos medidas de cada produto do Estoque: o link de um vídeo (M-452)

Pedido M-452 do dono (04/12/2026, aprovado com "Pode enviar" na Prévia 92): "crie um campo Videos
medidas ao lado de fotos medidas [...] nesse campo vamos colocar o link do video".

ESTRUTURA (só aditiva, molde da 0546): `produto_regras.videos_medidas_url` (varchar(500), pode ficar
vazia), pela chave `sku_base` (o código sem a tag de envio). Vazia em todos: sem carga. O Histórico
já cobre a tabela (gatilho da 0516).

A equipe aplica esta migration ANTES de publicar o código novo: o GET /api/produto-regras/{sku}
passa a ler a coluna. O código de hoje roda igual com ela.

DOWNGRADE: para e avisa se houver link gravado.

`SET LOCAL lock_timeout` como na 0546.

Revision ID: 0565_produto_videos_medidas
Revises: 0563_conferencia_leitura
Create Date: 2026-12-04
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0565_produto_videos_medidas"
down_revision: str | None = "0563_conferencia_leitura"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
COLUNA = "videos_medidas_url"
# FIXO: o mesmo de models/produto_regras.VIDEOS_MEDIDAS_URL_MAX.
TAMANHO = 500


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, sa.String(TAMANHO), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    # Ninguém grava link entre a contagem e a volta.
    op.execute(f"LOCK TABLE {SCHEMA}.{TABELA} IN ACCESS EXCLUSIVE MODE")
    links = (
        op.get_bind()
        .execute(sa.text(f"SELECT count(*) FROM {SCHEMA}.{TABELA} WHERE {COLUNA} IS NOT NULL"))
        .scalar_one()
    )
    if links:
        raise RuntimeError(
            f"A 0565 não desce: há {links} produto(s) com link em Vídeos medidas, que se perderia. "
            "Nada foi mudado. Confira com o dono o que fazer com eles antes de voltar."
        )
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
