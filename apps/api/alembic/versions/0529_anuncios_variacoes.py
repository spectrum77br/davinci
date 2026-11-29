"""Anúncios por variação: todas as variações de todas as contas, com e sem vínculo (M-157)

Pedido M-157 do Harry (28/11/2026, aprovado na Prévia 58): "uma linha por variação que existe na
loja", com SKU da loja, nome do anúncio e da variação, estoque lido, status na loja e "visto em";
numa leitura completa da conta, o que não veio fica "sumiu da loja" com a data (nada é apagado; se
voltar, a marca sai).

ESTRUTURA (só aditiva — nenhuma tabela existente muda):

- `listing_leituras`: uma linha por leitura de UMA conta, em qualquer caminho que lê a lista
  (Atualizar, Vincular, varredura das 10h, rodada da Shopee de 1h30, importar, Atualizar por conta):
  origem, tarefa, início/fim, resultado (em_andamento / lida_inteira / incompleta / erro), motivo e
  as contagens (lidas, novas, voltaram, sumiram).
- `listing_variations`: uma linha por variação vista na loja, com a MESMA chave do `product_links`
  (conta, plataforma, anúncio, variação; variação vazia quando não há, "0" na Shopee sem modelo)
  para casar com o vínculo. `sumiu_em` é a marca "sumiu da loja": não é o `morto_desde`, não mexe
  em vínculo nem em envio. `faltou_em`: faltou numa leitura inteira em que o sumiço foi grande
  demais para marcar de uma vez (válvula do coletor); a leitura inteira seguinte confirma — o que
  segue sem vir ganha o `sumiu_em` (com esta data) — e qualquer leitura em que a linha aparece o
  apaga. A válvula segura uma leitura, nunca a conta para sempre.

A tabela nasce VAZIA (sem carga da `listings`: a foto de maio traria anúncio velho como "existe")
e se enche nas leituras que já rodam — a varredura das 10h lê todo dia as contas com leitor de
vínculo.
Quem grava é só o coletor (services/anuncios_variacoes.py), numa sessão própria: falha dele nunca
muda a leitura, o vínculo, a `listings`, preço ou estoque.

DOWNGRADE: apaga as duas tabelas. Nada fora delas muda.

`SET LOCAL lock_timeout` como na 0508/0518/0521…0528: a regra da casa vale para toda migration
(tabelas novas não travam ninguém; as FKs pegam um lock curto em `integrations`/`background_jobs`).

Revision ID: 0529_anuncios_variacoes
Revises: 0528_centros_custo_tabela_precos
Create Date: 2026-11-29
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

from alembic import op

revision: str = "0529_anuncios_variacoes"
down_revision: str | None = "0528_centros_custo_tabela_precos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

RESULTADOS = ("em_andamento", "lida_inteira", "incompleta", "erro")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    resultados = ", ".join(f"'{r}'" for r in RESULTADOS)
    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".listing_leituras (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            integration_id uuid NOT NULL
                REFERENCES "{SCHEMA}".integrations(id) ON DELETE CASCADE,
            platform       "{SCHEMA}".integration_platform NOT NULL,
            origem         text NOT NULL,
            job_id         uuid NULL
                REFERENCES "{SCHEMA}".background_jobs(id) ON DELETE SET NULL,
            iniciou_em     timestamptz NOT NULL DEFAULT now(),
            terminou_em    timestamptz NULL,
            resultado      text NOT NULL DEFAULT 'em_andamento',
            motivo         text NULL,
            lidas          integer NOT NULL DEFAULT 0,
            novas          integer NOT NULL DEFAULT 0,
            voltaram       integer NOT NULL DEFAULT 0,
            sumiram        integer NOT NULL DEFAULT 0,
            CONSTRAINT ck_listing_leituras_resultado CHECK (resultado IN ({resultados}))
        )
        """
    )
    op.execute(
        f'CREATE INDEX ix_listing_leituras_integration_iniciou ON "{SCHEMA}".listing_leituras'
        " (integration_id, iniciou_em DESC)"
    )
    # O ERP pergunta "quando terminou o último Atualizar por conta" (M-161 item 6).
    op.execute(
        f'CREATE INDEX ix_listing_leituras_atualizar_por_conta ON "{SCHEMA}".listing_leituras'
        " (terminou_em) WHERE origem = 'atualizar_por_conta'"
    )
    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".listing_variations (
            id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            integration_id      uuid NOT NULL
                REFERENCES "{SCHEMA}".integrations(id) ON DELETE CASCADE,
            platform            "{SCHEMA}".integration_platform NOT NULL,
            external_id         text NOT NULL,
            variation_id        text NULL,
            sku_loja            text NULL,
            titulo              text NULL,
            variacao_nome       text NULL,
            estoque_loja        integer NULL,
            status              text NULL,
            status_loja         text NULL,
            status_detalhe      text NULL,
            listing_type        text NULL,
            asin                text NULL,
            asin_pai            text NULL,
            variacoes_nao_lidas boolean NOT NULL DEFAULT false,
            primeira_vez_em     timestamptz NOT NULL DEFAULT now(),
            visto_em            timestamptz NOT NULL DEFAULT now(),
            sumiu_em            timestamptz NULL,
            faltou_em           timestamptz NULL,
            leitura_id          uuid NULL
                REFERENCES "{SCHEMA}".listing_leituras(id) ON DELETE SET NULL,
            updated_at          timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_listing_variations_external_id CHECK (length(btrim(external_id)) > 0)
        )
        """
    )
    # A chave do vínculo (a mesma do uq_product_links_identity, sem o user_id): alvo do ON CONFLICT.
    op.execute(
        f'CREATE UNIQUE INDEX uq_listing_variations_chave ON "{SCHEMA}".listing_variations'
        " (integration_id, platform, external_id, (COALESCE(variation_id, '')))"
    )
    op.execute(
        f'CREATE INDEX ix_listing_variations_integration_visto ON "{SCHEMA}".listing_variations'
        " (integration_id, visto_em)"
    )
    op.execute(
        f'CREATE INDEX ix_listing_variations_leitura ON "{SCHEMA}".listing_variations (leitura_id)'
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.execute(f'DROP TABLE IF EXISTS "{SCHEMA}".listing_variations')
    op.execute(f'DROP TABLE IF EXISTS "{SCHEMA}".listing_leituras')
