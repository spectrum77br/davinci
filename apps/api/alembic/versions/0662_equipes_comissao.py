"""Cadastros › Venda › Equipe: a Comissão (%) da equipe (M-947, Prévia 165 C)

Eduardo, 15/12/2026: "Sim, em %. A equipe 1 e 2 recebem 0,4% de comissão. A equipe 3 recebe 1% de
comissão. pode cadastrar esses valores no cadastro de equipe."

ESTRUTURA (só aditiva): `equipes.comissao_pct` NUMERIC(5,2), de 0 a 100, opcional, em porcentagem
(0.40 = 0,40%), como a Margem mínima da conta (0519).

CARGA: pelo `numero`, nunca pelo nome, e só onde está vazia: 1 e 2 = 0,40; 3 = 1,00. Equipe que não
existe não é criada. Imprime o que gravou e o que faltou. A carga não aparece no Histórico (a
migration não marca a transação, como a carga das 3 equipes na 0658): fica neste log.

Só cadastro: aqui nada é calculado com ela.

DOWNGRADE: tira a coluna (e o CHECK com ela).

Revision ID: 0662_equipes_comissao
Revises: 0661_equipes_fornecedor
Create Date: 2026-12-15
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration, sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0662_equipes_comissao"
down_revision: str | None = "0661_equipes_fornecedor"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "equipes"
COLUNA = "comissao_pct"
# Nome final (`op.f`), o mesmo que a convenção do model dá (models/base.NAMING_CONVENTION).
CHECK = f"ck_{TABELA}_{COLUNA}"
# (numero da equipe, comissão em %), do dono, em 15/12/2026.
CARGA: tuple[tuple[int, str], ...] = ((1, "0.40"), (2, "0.40"), (3, "1.00"))


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABELA, sa.Column(COLUNA, sa.Numeric(5, 2), nullable=True), schema=SCHEMA)
    op.create_check_constraint(op.f(CHECK), TABELA, f"{COLUNA} BETWEEN 0 AND 100", schema=SCHEMA)
    conn = op.get_bind()
    for numero, pct in CARGA:
        nome = conn.execute(
            sa.text(
                f'UPDATE "{SCHEMA}".{TABELA} SET {COLUNA} = CAST(:pct AS numeric(5, 2)),'
                f" atualizado_em = now() WHERE numero = :numero AND {COLUNA} IS NULL"
                " RETURNING nome"
            ),
            {"pct": pct, "numero": numero},
        ).scalar_one_or_none()
        if nome is None:
            print(f"[0662] a equipe de número {numero} não existe: comissão não gravada")
        else:
            print(f"[0662] {nome} (número {numero}): comissão {pct.replace('.', ',')}%")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # Apagar a coluna apaga o CHECK dela.
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
