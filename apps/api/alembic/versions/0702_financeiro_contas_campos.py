"""Financeiro › Contas: Empresa, Categoria, Nº do documento, Mês de referência, Conta financeira
prevista e o id da origem na conta a pagar/receber (M-1101)

Pedido do dono (Financeiro passo 3, 18/12/2026, prévias 189/190 aprovadas). A conta a pagar/receber
(`financeiro_contas`) ganha seis colunas, TODAS opcionais (a conta de antes fica sem; nada é
preenchido aqui):
- `company_id` → companies(id), ON DELETE RESTRICT, com índice (Empresa);
- `categoria_id` → financeiro_categorias(id), ON DELETE RESTRICT, com índice (Categoria);
- `banco_id` → bancos(id), ON DELETE RESTRICT, com índice (Conta financeira prevista);
- `numero_documento` text, até 60 (CHECK `numero_documento_tamanho`);
- `competencia` date, sempre o dia 1 do mês (CHECK `competencia_dia_1`) — o Mês de referência;
- `origem_id` uuid, sem FK (par com `origem`: cada origem é de uma tabela).

DADOS: nenhum (só aditiva). O gatilho do Histórico da tabela continua e passa a levar as colunas
novas (os nomes estão em app/historico/nomes.py).

TRAVA: `SET LOCAL lock_timeout = '5s'` (ALTER TABLE na conta e a chave nova em companies, bancos e
financeiro_categorias). Se estourar, nada mudou; é só rodar de novo.

DOWNGRADE: recusa (e nada muda) se alguma conta já tem uma das seis preenchida (apagaria o que a
tela ou as junções gravaram); sem nada, tira as colunas.

Revision ID: 0702_financeiro_contas_campos
Revises: 0701_financeiro_parceiro_modelos
Create Date: 2026-12-18
"""

# ruff: noqa: S608 — SQL montado só com o schema e nomes fixos deste arquivo
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0702_financeiro_contas_campos"
down_revision: str | None = "0701_financeiro_parceiro_modelos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "financeiro_contas"
NUMERO_DOCUMENTO_MAX = 60
# (coluna, tabela da chave): as três chaves novas, RESTRICT e com índice.
CHAVES: tuple[tuple[str, str], ...] = (
    ("company_id", "companies"),
    ("categoria_id", "financeiro_categorias"),
    ("banco_id", "bancos"),
)
COLUNAS = ("company_id", "categoria_id", "numero_documento", "competencia", "banco_id", "origem_id")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for coluna, _alvo in CHAVES:
        op.add_column(
            TABELA, sa.Column(coluna, postgresql.UUID(as_uuid=True), nullable=True), schema=SCHEMA
        )
    op.add_column(TABELA, sa.Column("numero_documento", sa.Text(), nullable=True), schema=SCHEMA)
    op.add_column(TABELA, sa.Column("competencia", sa.Date(), nullable=True), schema=SCHEMA)
    op.add_column(
        TABELA, sa.Column("origem_id", postgresql.UUID(as_uuid=True), nullable=True), schema=SCHEMA
    )
    for coluna, alvo in CHAVES:
        op.create_foreign_key(
            op.f(f"fk_{TABELA}_{coluna}_{alvo}"),
            TABELA,
            alvo,
            [coluna],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
            ondelete="RESTRICT",
        )
        op.create_index(f"ix_{TABELA}_{coluna}", TABELA, [coluna], schema=SCHEMA)
    op.create_check_constraint(
        op.f(f"ck_{TABELA}_competencia_dia_1"),
        TABELA,
        "competencia IS NULL OR extract(day FROM competencia) = 1",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        op.f(f"ck_{TABELA}_numero_documento_tamanho"),
        TABELA,
        f"numero_documento IS NULL OR length(numero_documento) <= {NUMERO_DOCUMENTO_MAX}",
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()
    preenchidas = conn.execute(
        sa.text(
            f'SELECT count(*) FROM "{SCHEMA}".{TABELA} WHERE '
            + " OR ".join(f"{c} IS NOT NULL" for c in COLUNAS)
        )
    ).scalar_one()
    if preenchidas:
        raise RuntimeError(
            f"[0702] não desce: {preenchidas} conta(s) com Empresa, Categoria, Nº do documento, Mês"
            " de referência, Conta financeira prevista ou id da origem preenchidos. Nada feito."
        )
    for nome in ("numero_documento_tamanho", "competencia_dia_1"):
        op.drop_constraint(op.f(f"ck_{TABELA}_{nome}"), TABELA, type_="check", schema=SCHEMA)
    for coluna, alvo in CHAVES:
        op.drop_index(f"ix_{TABELA}_{coluna}", table_name=TABELA, schema=SCHEMA)
        op.drop_constraint(
            op.f(f"fk_{TABELA}_{coluna}_{alvo}"), TABELA, type_="foreignkey", schema=SCHEMA
        )
    for coluna in reversed(COLUNAS):
        op.drop_column(TABELA, coluna, schema=SCHEMA)
