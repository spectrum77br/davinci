"""Categoria de venda: "Obedece a margem mínima" (M-322)

Pedido M-322 do dono (03/12/2026, aprovado com as fotos da Prévia 81): "coloque uma flag em cada
categoria para dizer se ela obedece a margem minima, ao criar a categoria exige que obedece a
margem minimo"; "quando a flag estiver desticada, a categoria de venda nao obedece a margem
minimo, no caso avulso e salvado".

ESTRUTURA (só aditiva, molde da 0519): a coluna `segments.obedece_margem_minima` BOOLEAN NOT NULL
DEFAULT true. Toda linha (raiz, categoria de venda, segmento de outro nível) nasce verdadeira; só
a categoria de venda (filha de uma raiz) usa: desmarcada, fica fora do Custo total calculado pela
Margem mínima da conta (services/pricing/custo_total). O ADD COLUMN com DEFAULT constante é só
metadado no Postgres (nada é reescrito).

CARGA: falsa nas filhas DIRETAS das raízes Celular, Eletro e Mala de nome exato "avulso" ou
"salvado", sem diferenciar maiúscula nem espaço nas pontas (`lower(btrim(name))`, nos dois
lados). Ativas ou não. As outras ficam verdadeiras (outra raiz, como o Catálogo, também).
Esperado na produção (03/12/2026): 6 linhas falsas, 2 por centro (as outras 12 filhas dos três
centros e as 5 do Catálogo ficam verdadeiras). Outro número: avisar o dono antes de publicar o
código. Conferir no banco depois do upgrade:
    SELECT r.name AS centro, f.name, f.active, f.obedece_margem_minima
      FROM davinci.segments f JOIN davinci.segments r ON r.id = f.parent_id
     WHERE r.parent_id IS NULL ORDER BY r.name, f.sort_order;

Nada é recalculado aqui. Com a coluna e o código de antes, nada muda (o código de antes não lê a
coluna). O Custo total das contas muda só com o código novo e o recálculo do item 8
(scripts/m322_recalcular_centros.py). O Histórico já cobre `segments` (o gatilho grava a linha
inteira, só quando há uma pessoa: a carga daqui não aparece): a coluna nova entra nele com o nome
"Obedece a margem mínima" (historico/nomes.py).

A equipe aplica esta migration ANTES de publicar o código novo: o modelo Segment passa a pedir a
coluna em todo SELECT da linha inteira de `segments` (aba Segmentos, Tabela de Preços, Cadastros,
Produtos 2, NF…). Código novo sem a coluna dá 500 nisso tudo.

`SET LOCAL lock_timeout = '5s'` como na 0519: ALTER em `segments`, lida a toda hora; se algo
segurar a tabela por mais de 5 s, a migration desiste e é só rodar de novo.

DOWNGRADE: apaga a coluna (as marcações se perdem). O Custo total gravado fica como está até o
próximo recálculo.

Revision ID: 0552_segments_obedece_margem_minima
Revises: 0551_produto_regras_prioridade
Create Date: 2026-12-03
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0552_segments_obedece_margem_minima"
down_revision: str | None = "0551_produto_regras_prioridade"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "segments"
COLUNA = "obedece_margem_minima"
# Só na carga (o cálculo não procura nome nenhum): os centros e as categorias que nascem
# desmarcadas, em minúsculas.
CENTROS = ("celular", "eletro", "mala")
DESMARCADAS = ("avulso", "salvado")


def _lista(nomes: Sequence[str]) -> str:
    return ", ".join(f"'{n}'" for n in nomes)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, sa.Boolean(), nullable=False, server_default=sa.text("true")),
        schema=SCHEMA,
    )
    op.execute(
        f'UPDATE "{SCHEMA}".{TABELA} AS f SET {COLUNA} = false'
        f' FROM "{SCHEMA}".{TABELA} AS r'
        " WHERE f.parent_id = r.id AND r.parent_id IS NULL"
        f" AND lower(btrim(r.name)) IN ({_lista(CENTROS)})"
        f" AND lower(btrim(f.name)) IN ({_lista(DESMARCADAS)})"
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
