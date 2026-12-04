"""Anúncios inativos apagados da base: a lista do que não volta na leitura (M-465)

Pedido M-465 do dono (04/12/2026): "Anúncios inativos pode excluir da base do sistema."

ESTRUTURA (só aditiva): `anuncios_excluidos`, uma linha por anúncio apagado (conta + anúncio). As
leituras pulam o anúncio enquanto a loja disser que ele está inativo ou encerrado; voltando a ficar
vivo lá, a linha ganha `voltou_em` e ele volta normalmente. `dados` é a cópia das linhas apagadas
(anúncio, variações e vínculos), para dar para desfazer. Nasce vazia: nada é apagado aqui.

DOWNGRADE: para e avisa se houver anúncio excluído (a cópia se perderia).

`SET LOCAL lock_timeout`: a chave estrangeira pega um lock curto em `integrations`.

Revision ID: 0568_anuncios_excluidos
Revises: 0566_condicao_sem_avulso
Create Date: 2026-12-04
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0568_anuncios_excluidos"
down_revision: str | None = "0566_condicao_sem_avulso"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "anuncios_excluidos"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".{TABELA} (
            integration_id uuid NOT NULL,
            external_id    text NOT NULL,
            platform       "{SCHEMA}".integration_platform NOT NULL,
            sku            text,
            titulo         text,
            excluido_em    timestamptz NOT NULL DEFAULT now(),
            voltou_em      timestamptz,
            dados          jsonb NOT NULL DEFAULT '[]'::jsonb,
            CONSTRAINT pk_{TABELA} PRIMARY KEY (integration_id, external_id),
            CONSTRAINT fk_{TABELA}_integration_id_integrations FOREIGN KEY (integration_id)
                REFERENCES "{SCHEMA}".integrations (id) ON DELETE CASCADE
        )
        """
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    excluidos = (
        op.get_bind().execute(sa.text(f'SELECT count(*) FROM "{SCHEMA}".{TABELA}')).scalar_one()
    )
    if excluidos:
        raise RuntimeError(
            f"A 0568 não desce: há {excluidos} anúncio(s) excluído(s), e a cópia se perderia. "
            "Nada foi mudado. Confira com o dono o que fazer com eles antes de voltar."
        )
    op.drop_table(TABELA, schema=SCHEMA)
