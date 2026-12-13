"""Lixeira dos anúncios excluídos na aba Estoque › Anúncios do ERP (M-813)

Pedido M-813 (Harry, 12/12/2026): caixinhas e excluir em massa na aba Anúncios; o anúncio sai SÓ
do DaVinci (a loja não muda), vai para a lixeira e pode ser restaurado. Enquanto estiver na
lixeira, nenhuma leitura da loja nem robô o traz de volta.

ESTRUTURA (só aditiva): `anuncios_lixeira`, uma linha por anúncio excluído (a chave da linha da
aba: conta + anúncio + variação; '' = sem variação). `dados` é a cópia das linhas apagadas
(variação, vínculo e, quando não sobrou nada do anúncio, a linha da `listings`), para restaurar
como estava. A restaurada fica, com `restaurado_em`: o índice único vale só para as que estão na
lixeira. Nasce vazia: nada é apagado aqui.

DOWNGRADE: para e avisa se houver anúncio na lixeira (a cópia se perderia).

`SET LOCAL lock_timeout`: as chaves estrangeiras pegam um lock curto em `integrations` e `users`.

Revision ID: 0630_anuncios_lixeira
Revises: 0631_atendimento_reclamacoes_chamado
Create Date: 2026-12-13
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0630_anuncios_lixeira"
down_revision: str | None = "0631_atendimento_reclamacoes_chamado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "anuncios_lixeira"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".{TABELA} (
            id              uuid NOT NULL DEFAULT gen_random_uuid(),
            integration_id  uuid NOT NULL,
            platform        "{SCHEMA}".integration_platform NOT NULL,
            external_id     text NOT NULL,
            variation_id    text NOT NULL DEFAULT '',
            sku             text,
            titulo          text,
            anuncio_inteiro boolean NOT NULL DEFAULT false,
            excluido_em     timestamptz NOT NULL DEFAULT now(),
            excluido_por    uuid,
            restaurado_em   timestamptz,
            restaurado_por  uuid,
            dados           jsonb NOT NULL DEFAULT '[]'::jsonb,
            CONSTRAINT pk_{TABELA} PRIMARY KEY (id),
            CONSTRAINT fk_{TABELA}_integration_id_integrations FOREIGN KEY (integration_id)
                REFERENCES "{SCHEMA}".integrations (id) ON DELETE CASCADE,
            CONSTRAINT fk_{TABELA}_excluido_por_users FOREIGN KEY (excluido_por)
                REFERENCES "{SCHEMA}".users (id) ON DELETE SET NULL,
            CONSTRAINT fk_{TABELA}_restaurado_por_users FOREIGN KEY (restaurado_por)
                REFERENCES "{SCHEMA}".users (id) ON DELETE SET NULL
        )
        """
    )
    op.execute(
        f'CREATE UNIQUE INDEX uq_{TABELA}_chave ON "{SCHEMA}".{TABELA}'
        " (integration_id, external_id, variation_id) WHERE restaurado_em IS NULL"
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    na_lixeira = (
        op.get_bind()
        .execute(sa.text(f'SELECT count(*) FROM "{SCHEMA}".{TABELA} WHERE restaurado_em IS NULL'))
        .scalar_one()
    )
    if na_lixeira:
        raise RuntimeError(
            f"A 0630 não desce: há {na_lixeira} anúncio(s) na lixeira, e a cópia se perderia. "
            "Nada foi mudado. Restaure-os ou confira com o dono antes de voltar."
        )
    op.drop_table(TABELA, schema=SCHEMA)
