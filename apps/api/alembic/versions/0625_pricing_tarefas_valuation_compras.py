"""Gerente da Valuation e da Compras (M-801, 11/12/2026): as áreas 'valuation' e 'compras'

Pedido do dono: Gerente (Tarefas e Resumo) também na Financeiro › Valuation e na Compras. Esta é a
base: as duas áreas novas nas tarefas e no Resumo, sem centro de custo (como a Contas, M-728, mas
sem o centro do cadastro e sem o Agente, que seguem só da Contas: o CHECK `so_na_contas` não muda).

ESTRUTURA (só relaxa: os 3 CHECKs passam a aceitar as áreas novas; nada some):
- `ck_pricing_tarefas_area` e `ck_pricing_tarefas_resumo_area` (da 0608): as 7 de antes e
  'valuation' e 'compras'.
- `ck_pricing_tarefas_centro` (da 0609): sem centro também na 'valuation' e na 'compras'.
Cada CHECK sai e volta NOT VALID na mesma transação e depois VALIDATE (como a 0608, a 0609 e a
0612), com lock_timeout. A 0608 e a 0609 não mudam (têm as listas delas, fixas).

DADOS: nenhum. Nenhuma tarefa nem linha do Resumo muda.

DOWNGRADE: tira as tarefas e as linhas do Resumo das duas áreas (o número é impresso) e volta os 3
CHECKs com as listas de antes.

ENCADEAMENTO: linear, depois da 0620_marketing_tipos_insumos (a ponta do main em 11/12/2026, que
vem depois da 0623 da Compras). Uma ponta só.

Revision ID: 0625_pricing_tarefas_valuation_compras
Revises: 0620_marketing_tipos_insumos
Create Date: 2026-12-11
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0625_pricing_tarefas_valuation_compras"
down_revision: str | None = "0620_marketing_tipos_insumos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

# FIXOS (não importam as constantes vivas de models/pricing_tarefa; o texto é o do model).
AREAS_ANTES = ("vendas", "estoque", "marketing", "conciliacao", "pedidos", "contas", "atendimento")
NOVAS = ("valuation", "compras")
AREAS = (*AREAS_ANTES, *NOVAS)
SEM_CENTRO_ANTES = ("marketing", "contas")
SEM_CENTRO = (*SEM_CENTRO_ANTES, *NOVAS)
CK_CENTRO = "ck_pricing_tarefas_centro"


def _in(coluna: str, valores: tuple) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


def _tabela(nome: str) -> str:
    return f'"{SCHEMA}".{nome}'


def _checks(areas: tuple, sem_centro: tuple) -> tuple[tuple[str, str, str], ...]:
    """(tabela, CHECK, expressão) dos 3 CHECKs, com as listas dadas."""
    return (
        ("pricing_tarefas", "ck_pricing_tarefas_area", _in("area", areas)),
        ("pricing_tarefas_resumo", "ck_pricing_tarefas_resumo_area", _in("area", areas)),
        (
            "pricing_tarefas",
            CK_CENTRO,
            f"segment_id IS NOT NULL OR {_in('area', sem_centro)}",
        ),
    )


CHECKS = _checks(AREAS, SEM_CENTRO)
CHECKS_ANTES = _checks(AREAS_ANTES, SEM_CENTRO_ANTES)


def _trocar(checks: tuple[tuple[str, str, str], ...]) -> None:
    for tabela, nome, expr in checks:
        op.execute(
            f"ALTER TABLE {_tabela(tabela)} DROP CONSTRAINT {nome},"
            f" ADD CONSTRAINT {nome} CHECK ({expr}) NOT VALID"
        )
    for tabela, nome, _expr in checks:
        op.execute(f"ALTER TABLE {_tabela(tabela)} VALIDATE CONSTRAINT {nome}")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _trocar(CHECKS)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    novas = ", ".join(repr(a) for a in NOVAS)
    linhas = bind.execute(
        sa.text(f"DELETE FROM {_tabela('pricing_tarefas_resumo')} WHERE area IN ({novas})")
    ).rowcount
    tarefas = bind.execute(
        sa.text(f"DELETE FROM {_tabela('pricing_tarefas')} WHERE area IN ({novas})")
    ).rowcount
    _trocar(CHECKS_ANTES)
    print(  # noqa: T201
        f"[0625] saíram {tarefas} tarefa(s) e {linhas} linha(s) do Resumo da Valuation e da Compras"
    )
