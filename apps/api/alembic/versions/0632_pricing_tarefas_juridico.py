"""Gerente do Jurídico (M-825, 13/12/2026): a área 'juridico' nas tarefas e no Resumo

Pedido do dono (12/12/2026): a Ouvidoria › Jurídico ganha a aba Gerente (Tarefas | Resumo |
Chamados), só do administrador. Esta é a base: a área nova nas tarefas e no Resumo, sem centro de
custo, como a Valuation e a Compras (M-801, 0625): Tarefa, Frequência e Observação, cobrança
Nenhuma ou um usuário, nada no Resumo. O centro do cadastro e o Agente seguem só da Contas (o
CHECK `so_na_contas` não muda).

ESTRUTURA (só relaxa: os 3 CHECKs passam a aceitar a área nova; nada some):
- `ck_pricing_tarefas_area` e `ck_pricing_tarefas_resumo_area`: as 9 de antes e 'juridico'.
- `ck_pricing_tarefas_centro`: sem centro também no 'juridico'.
Cada CHECK sai e volta NOT VALID na mesma transação e depois VALIDATE (como a 0625), com
lock_timeout. As migrations de antes não mudam (têm as listas delas, fixas).

DADOS: nenhum. Nenhuma tarefa nem linha do Resumo muda.

DOWNGRADE: tira as tarefas e as linhas do Resumo do Jurídico (o número é impresso) e volta os 3
CHECKs com as listas de antes (as da 0625).

ENCADEAMENTO: linear, depois da ponta do main na hora de publicar. Uma ponta só.

Revision ID: 0632_pricing_tarefas_juridico
Revises: 0631_atendimento_reclamacoes_chamado
Create Date: 2026-12-13
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0632_pricing_tarefas_juridico"
down_revision: str | None = "0631_atendimento_reclamacoes_chamado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

# FIXOS (não importam as constantes vivas de models/pricing_tarefa; o texto é o do model).
AREAS_ANTES = (
    "vendas",
    "estoque",
    "marketing",
    "conciliacao",
    "pedidos",
    "contas",
    "atendimento",
    "valuation",
    "compras",
)
NOVAS = ("juridico",)
AREAS = (*AREAS_ANTES, *NOVAS)
SEM_CENTRO_ANTES = ("marketing", "contas", "valuation", "compras")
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
        f"[0632] saíram {tarefas} tarefa(s) e {linhas} linha(s) do Resumo do Jurídico"
    )
