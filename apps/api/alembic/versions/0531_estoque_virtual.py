"""Estoque virtual por vínculo (M-159)

Pedido M-159 do Harry (28/11/2026, aprovado na Prévia 58), nota da coluna Estoque Anúncio: "colocar
a opção de estoque virtual, quando a opção estiver acionada o sistema mostra o estoque virtual.
Ex1: se tem 100 itens no estoque do produto e o estoque virtual marcar 1, o sistema envia pro
anúncio o número 1. Ex2: se tem 0 itens no estoque do produto e o estoque virtual marcar 1, o
sistema envia pro anúncio o número 0."

ESTRUTURA (só aditiva; nenhuma linha muda de produto, é apagada ou desligada):

- `product_links` ganha `estoque_virtual_ligado` (boolean NOT NULL DEFAULT false — só metadado, a
  tabela não é reescrita; TODOS nascem desligados, então o número enviado a todo anúncio segue o de
  hoje), `estoque_virtual` (inteiro, 0 ou mais, NULL = nunca escolhido), `estoque_virtual_por`
  (quem mudou; FK users ON DELETE SET NULL) e `estoque_virtual_em` (quando).
- CHECKs: número `>= 0`; ligado só com número. Entram NOT VALID e são validados logo depois (o
  VALIDATE não bloqueia escrita). Índices parciais quase vazios: `(integration_id) WHERE ligado`
  (quantos virtuais por conta) e `(estoque_virtual_por) WHERE NOT NULL` (apagar usuário não varre).

O número que o anúncio recebe com o virtual ligado é decidido num ponto só
(`app/services/estoque_virtual.py`), em todo caminho de envio; esta migration só cria os campos.

DOWNGRADE: RECUSA enquanto houver virtual ligado — derrubar as colunas faria esses anúncios
voltarem a receber o número cheio sem ninguém escolher ("desligue os estoques virtuais antes").
Sem nenhum ligado, tira índices, CHECKs, FK e as 4 colunas; os vínculos ficam como estão.

`SET LOCAL lock_timeout` como na 0508/0518/0521…0530: `product_links` é tabela quente (envio de
estoque a cada minuto); se um robô a segurar por mais de 5 s a migration desiste em vez de
enfileirar todo mundo atrás dela.

Revision ID: 0531_estoque_virtual
Revises: 0530_vinculo_manual
Create Date: 2026-11-29
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0531_estoque_virtual"
down_revision: str | None = "0530_vinculo_manual"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

_CHECKS = (
    ("ck_product_links_estoque_virtual", "estoque_virtual IS NULL OR estoque_virtual >= 0"),
    (
        "ck_product_links_estoque_virtual_ligado",
        "NOT estoque_virtual_ligado OR estoque_virtual IS NOT NULL",
    ),
)
_FK = "fk_product_links_estoque_virtual_por_users"


def upgrade() -> None:
    s = SCHEMA
    op.execute("SET LOCAL lock_timeout = '5s'")

    # --- as 4 colunas (DEFAULT constante = só metadado) ------------------------------------
    op.execute(
        f"""
        ALTER TABLE "{s}".product_links
            ADD COLUMN estoque_virtual_ligado boolean NOT NULL DEFAULT false,
            ADD COLUMN estoque_virtual integer NULL,
            ADD COLUMN estoque_virtual_por uuid NULL,
            ADD COLUMN estoque_virtual_em timestamptz NULL
        """
    )
    for nome, regra in _CHECKS:
        op.execute(
            f'ALTER TABLE "{s}".product_links ADD CONSTRAINT {nome} CHECK ({regra}) NOT VALID'
        )
    op.execute(
        f'ALTER TABLE "{s}".product_links ADD CONSTRAINT {_FK}'
        f' FOREIGN KEY (estoque_virtual_por) REFERENCES "{s}".users(id) ON DELETE SET NULL'
        " NOT VALID"
    )
    for nome in (*(n for n, _ in _CHECKS), _FK):
        op.execute(f'ALTER TABLE "{s}".product_links VALIDATE CONSTRAINT {nome}')

    # --- índices parciais (nascem vazios) ---------------------------------------------------
    op.execute(
        "CREATE INDEX ix_product_links_estoque_virtual_ligado"
        f' ON "{s}".product_links (integration_id) WHERE estoque_virtual_ligado'
    )
    op.execute(
        "CREATE INDEX ix_product_links_estoque_virtual_por"
        f' ON "{s}".product_links (estoque_virtual_por) WHERE estoque_virtual_por IS NOT NULL'
    )


def downgrade() -> None:
    s = SCHEMA
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    ligados = (
        op.get_bind()
        .execute(sa.text(f'SELECT count(*) FROM "{s}".product_links WHERE estoque_virtual_ligado'))
        .scalar()
    )
    if ligados:
        raise RuntimeError(
            f"0531: {ligados} vínculos com estoque virtual ligado — desligue os estoques virtuais "
            "antes (derrubar as colunas faria esses anúncios voltarem a receber o número cheio "
            "sem ninguém escolher)."
        )
    op.execute(f'DROP INDEX IF EXISTS "{s}".ix_product_links_estoque_virtual_por')
    op.execute(f'DROP INDEX IF EXISTS "{s}".ix_product_links_estoque_virtual_ligado')
    op.execute(
        f"""
        ALTER TABLE "{s}".product_links
            DROP CONSTRAINT IF EXISTS {_FK},
            DROP CONSTRAINT IF EXISTS ck_product_links_estoque_virtual_ligado,
            DROP CONSTRAINT IF EXISTS ck_product_links_estoque_virtual,
            DROP COLUMN IF EXISTS estoque_virtual_em,
            DROP COLUMN IF EXISTS estoque_virtual_por,
            DROP COLUMN IF EXISTS estoque_virtual,
            DROP COLUMN IF EXISTS estoque_virtual_ligado
        """
    )
