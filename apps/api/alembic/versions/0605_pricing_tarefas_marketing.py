"""Gerente da Marketing (M-722, 10/12/2026): a tarefa sem centro, com Marcas e Redes sociais

Pedido do dono (Prévia 134): "fazer gerente semelhante a tabela de vendas, colunas marcas, redes
sociais, tarefas, frequência, observação (informativo)". A tarefa da Marketing não tem centro de
custo, plataforma nem conta: tem as marcas (Cadastros › Marcas) e as redes sociais.

ESTRUTURA (só aditiva, nas tarefas; o Resumo não muda):
- `pricing_tarefas.segment_id` passa a aceitar NULL, com o CHECK `centro`: sem centro só nas áreas
  'marketing' e 'contas' (a do Financeiro, M-728, também sem centro). As de hoje têm centro.
- `pricing_tarefas.marca_ids` uuid[] NOT NULL DEFAULT '{}': os ids de `marcas` (sem FK, como o
  `conta_ids`: marca apagada some da tela e do disparo).
- `pricing_tarefas.redes` text[] NOT NULL DEFAULT '{}': os códigos das redes (os de
  `redes_sociais.plataforma`: instagram, facebook, twitter, tiktok, youtube, shopee), nunca o nome.

DADOS: nenhum. As tarefas de hoje continuam com o centro, sem marca e sem rede.

DOWNGRADE: apaga as tarefas sem centro (as linhas do Resumo delas ficam, com a tarefa vazia, pela FK
SET NULL), tira o CHECK e as duas colunas e volta o NOT NULL.

ENCADEAMENTO: depois da 0604; a 0605b (cadastro das redes, M-720) vem depois desta.

Revision ID: 0605_pricing_tarefas_marketing
Revises: 0604_pricing_tarefas_area
Create Date: 2026-12-10
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0605_pricing_tarefas_marketing"
down_revision: str | None = "0604_pricing_tarefas_area"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

# FIXOS (não importam as constantes vivas de models/pricing_tarefa).
AREAS_SEM_CENTRO = ("marketing", "contas")
CK_CENTRO = "ck_pricing_tarefas_centro"


def _tabela() -> str:
    return f'"{SCHEMA}".pricing_tarefas'


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    areas = ", ".join(repr(a) for a in AREAS_SEM_CENTRO)
    op.execute(
        f"ALTER TABLE {_tabela()}"
        " ADD COLUMN marca_ids uuid[] NOT NULL DEFAULT '{}'::uuid[],"
        " ADD COLUMN redes text[] NOT NULL DEFAULT '{}'::text[],"
        " ALTER COLUMN segment_id DROP NOT NULL,"
        f" ADD CONSTRAINT {CK_CENTRO} CHECK (segment_id IS NOT NULL OR area IN ({areas})) NOT VALID"
    )
    op.execute(f"ALTER TABLE {_tabela()} VALIDATE CONSTRAINT {CK_CENTRO}")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    tarefas = bind.execute(sa.text(f"DELETE FROM {_tabela()} WHERE segment_id IS NULL")).rowcount
    op.execute(
        f"ALTER TABLE {_tabela()} DROP CONSTRAINT {CK_CENTRO},"
        " DROP COLUMN marca_ids, DROP COLUMN redes,"
        " ALTER COLUMN segment_id SET NOT NULL"
    )
    print(f"[0605] saíram {tarefas} tarefa(s) sem centro de custo (Marketing)")  # noqa: T201
