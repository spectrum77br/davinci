"""Vínculo manual por variação (M-158)

Pedido M-158 do Harry (28/11/2026, aprovado na Prévia 58): "quando o sistema não encontrar o SKU do
produto anunciado, vai poder vincular manualmente". O vínculo escolhido à mão fica marcado "manual"
e o automático (Vincular, varredura das 10h, Atualizar, envio do ML, Recarregar) não o move nem o
apaga; desfeito à mão, a chave fica marcada e o automático não a refaz.

ESTRUTURA (só aditiva):

- `product_links` ganha `origem` ('automatico' | 'manual', NOT NULL DEFAULT 'automatico' — só
  metadado, a tabela não é reescrita), `origem_por` (quem), `origem_em` (quando) e
  `auto_anterior_product_id` (o produto do vínculo AUTOMÁTICO de antes; NULL = nenhum). FKs para
  users/products com ON DELETE SET NULL, entram NOT VALID e são validadas logo depois.
- `vinculo_desfeito`: a chave (conta, plataforma, anúncio, variação) desfeita à mão, com o
  automático de antes. O vínculo em si é apagado (product_id é NOT NULL e toda linha de
  `product_links` recebe estoque). Sai quando alguém escolhe um produto para a chave.

DADO (o pedido manda, item 1): os mapeamentos da Magalu de SKU diferente — `external_id`
codificado diferente do SKU do produto pela régua de `auto_link._magalu_sku_key` (ex.: a006-2 →
a006) — viram "manual"; o resto fica "automático". Nenhum vínculo muda de produto, de chave, de
estoque ou de envio; só ganha a marca. Reversível: os ids marcados ficam em
`vinculo_manual_0530_bak` (sufixo `_bak`: o Histórico ignora). O `updated_at` dos marcados não muda
(o gatilho `trg_product_links_updated_at` fica desligado SÓ em volta desse UPDATE, na mesma
transação). A migration imprime quantos marcou (28/11 o pedido fala em 192 na produção).

DOWNGRADE: apaga `vinculo_desfeito`, `vinculo_manual_0530_bak` e as 4 colunas. Os vínculos ficam
onde estão (nenhum muda de produto); só perdem a marca — depois disso o automático volta a poder
movê-los, e as chaves desfeitas à mão podem ser refeitas por ele.

`SET LOCAL lock_timeout` como na 0508/0518/0521…0529: `product_links` é tabela quente (envio de
estoque a cada minuto); se um robô a segurar por mais de 5 s a migration desiste em vez de
enfileirar todo mundo atrás dela.

Revision ID: 0530_vinculo_manual
Revises: 0529_anuncios_variacoes
Create Date: 2026-11-29
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0530_vinculo_manual"
down_revision: str | None = "0529_anuncios_variacoes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

ORIGENS = ("automatico", "manual")  # FIXO: models/product.ORIGENS_VINCULO
BAK = "vinculo_manual_0530_bak"

_GATILHO = (
    "DO $$ BEGIN"
    " IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
    "            WHERE n.nspname = '{schema}' AND p.proname = 'historico_captura')"
    " AND NOT EXISTS (SELECT 1 FROM pg_trigger t"
    "                 WHERE t.tgrelid = '\"{schema}\".{tabela}'::regclass"
    "                 AND t.tgname = 'historico_captura') THEN"
    '  CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{schema}".{tabela}'
    "  FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
    '  EXECUTE FUNCTION "{schema}".historico_captura();'
    " END IF; END $$"
)

# Liga/desliga o gatilho do updated_at só se ele existir (existe desde a 0004).
_UPDATED_AT = (
    "DO $$ BEGIN"
    " IF EXISTS (SELECT 1 FROM pg_trigger t"
    "            WHERE t.tgrelid = '\"{schema}\".product_links'::regclass"
    "            AND t.tgname = 'trg_product_links_updated_at') THEN"
    '  ALTER TABLE "{schema}".product_links {acao} TRIGGER trg_product_links_updated_at;'
    " END IF; END $$"
)


def chave_magalu(expr: str) -> str:
    """`auto_link._magalu_sku_key` em SQL: espaços juntados, minúsculas, '.' e '+' viram '-'."""
    return (
        f"replace(replace(lower(btrim(regexp_replace(coalesce({expr}, ''), '\\s+', ' ', 'g'))),"
        " '.', '-'), '+', '-')"
    )


def upgrade() -> None:
    s = SCHEMA
    op.execute("SET LOCAL lock_timeout = '5s'")
    origens = ", ".join(f"'{o}'" for o in ORIGENS)

    # --- product_links: as 4 colunas (DEFAULT constante = só metadado) -------------------------
    op.execute(
        f"""
        ALTER TABLE "{s}".product_links
            ADD COLUMN origem text NOT NULL DEFAULT 'automatico',
            ADD COLUMN origem_por uuid NULL,
            ADD COLUMN origem_em timestamptz NULL,
            ADD COLUMN auto_anterior_product_id uuid NULL
        """
    )
    op.execute(
        f'ALTER TABLE "{s}".product_links ADD CONSTRAINT ck_product_links_origem'
        f" CHECK (origem IN ({origens})) NOT VALID"
    )
    op.execute(
        f'ALTER TABLE "{s}".product_links ADD CONSTRAINT fk_product_links_origem_por_users'
        f' FOREIGN KEY (origem_por) REFERENCES "{s}".users(id) ON DELETE SET NULL NOT VALID'
    )
    op.execute(
        f'ALTER TABLE "{s}".product_links'
        " ADD CONSTRAINT fk_product_links_auto_anterior_product_id_products"
        f' FOREIGN KEY (auto_anterior_product_id) REFERENCES "{s}".products(id)'
        " ON DELETE SET NULL NOT VALID"
    )
    for nome in (
        "ck_product_links_origem",
        "fk_product_links_origem_por_users",
        "fk_product_links_auto_anterior_product_id_products",
    ):
        op.execute(f'ALTER TABLE "{s}".product_links VALIDATE CONSTRAINT {nome}')
    # Índices parciais (quase vazios): apagar produto/usuário não varre os vínculos inteiros.
    op.execute(
        f"CREATE INDEX ix_product_links_auto_anterior_product_id"
        f' ON "{s}".product_links (auto_anterior_product_id)'
        " WHERE auto_anterior_product_id IS NOT NULL"
    )
    op.execute(
        f'CREATE INDEX ix_product_links_origem_por ON "{s}".product_links (origem_por)'
        " WHERE origem_por IS NOT NULL"
    )

    # --- vinculo_desfeito ------------------------------------------------------------------
    op.execute(
        f"""
        CREATE TABLE "{s}".vinculo_desfeito (
            id                       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            integration_id           uuid NOT NULL
                REFERENCES "{s}".integrations(id) ON DELETE CASCADE,
            platform                 "{s}".integration_platform NOT NULL,
            external_id              text NOT NULL,
            variation_id             text NULL,
            auto_anterior_product_id uuid NULL
                REFERENCES "{s}".products(id) ON DELETE SET NULL,
            ultimo_product_id        uuid NULL
                REFERENCES "{s}".products(id) ON DELETE SET NULL,
            desfeito_por             uuid NULL
                REFERENCES "{s}".users(id) ON DELETE SET NULL,
            desfeito_em              timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_vinculo_desfeito_external_id CHECK (length(btrim(external_id)) > 0),
            CONSTRAINT ck_vinculo_desfeito_platform CHECK (platform <> 'bling')
        )
        """
    )
    # A chave do vínculo (a mesma do uq_product_links_identity, sem o user_id).
    op.execute(
        f'CREATE UNIQUE INDEX uq_vinculo_desfeito_chave ON "{s}".vinculo_desfeito'
        " (integration_id, platform, external_id, (COALESCE(variation_id, '')))"
    )
    op.execute(_GATILHO.format(schema=s, tabela="vinculo_desfeito"))

    # --- dado: Magalu de SKU diferente → manual (reversível pelo _bak) ----------------------
    op.execute(
        f"""
        CREATE TABLE "{s}".{BAK} (
            link_id    uuid PRIMARY KEY,
            marcado_em timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        f"""
        INSERT INTO "{s}".{BAK} (link_id)
        SELECT pl.id
          FROM "{s}".product_links pl
          JOIN "{s}".products p ON p.id = pl.product_id
         WHERE pl.platform = 'magalu'
           AND {chave_magalu("pl.external_id")} <> {chave_magalu("p.sku")}
        """
    )
    op.execute(_UPDATED_AT.format(schema=s, acao="DISABLE"))
    op.execute(
        f"""
        UPDATE "{s}".product_links pl
           SET origem = 'manual', origem_em = now()
          FROM "{s}".{BAK} b
         WHERE b.link_id = pl.id
        """
    )
    op.execute(_UPDATED_AT.format(schema=s, acao="ENABLE"))
    marcados = op.get_bind().execute(sa.text(f'SELECT count(*) FROM "{s}".{BAK}')).scalar()
    print(f"0530: {marcados} vínculos da Magalu marcados manual (SKU diferente)")  # noqa: T201


def downgrade() -> None:
    s = SCHEMA
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.execute(f'DROP TABLE IF EXISTS "{s}".vinculo_desfeito')
    op.execute(f'DROP TABLE IF EXISTS "{s}".{BAK}')
    op.execute(
        f"""
        ALTER TABLE "{s}".product_links
            DROP COLUMN IF EXISTS auto_anterior_product_id,
            DROP COLUMN IF EXISTS origem_em,
            DROP COLUMN IF EXISTS origem_por,
            DROP COLUMN IF EXISTS origem
        """
    )
