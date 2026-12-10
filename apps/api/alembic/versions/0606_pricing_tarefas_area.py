"""A área das tarefas e do Resumo (M-718, Gerentes)

Pedido M-718 do Harry (Prévia 132, aprovada pelo dono em 10/12/2026): o Estoque ganha a aba
"Gerente" (Tarefas e Resumo) igual à da Vendas, com lista PRÓPRIA — "guardar na tarefa a
tela/área (ex.: area = 'vendas' | 'estoque', padrão 'vendas' para as existentes) e filtrar lista,
resumo, Excel e contagem por área". Os Gerentes da Marketing (M-722), da Conciliação (M-723), da
Pedidos (M-724), da Contas (M-728) e do Atendimento (M-730) usam o MESMO campo; os sete valores já
entram no CHECK aqui (a API só aceita as áreas que já têm tela).

ESTRUTURA (só aditiva):
  - `pricing_tarefas.area` text NOT NULL DEFAULT 'vendas', CHECK nos 7 valores;
  - `pricing_tarefas_resumo.area` text NOT NULL DEFAULT 'vendas', CHECK nos 7 valores (o disparo
    grava a área da tarefa; a linha guarda a foto, como o resto do Resumo);
  - índice (area, executada_em DESC) no Resumo, para a leitura de cada Gerente.
As tarefas e as linhas do Resumo que existem ficam 'vendas' (o DEFAULT): continuam só na Vendas.

DOWNGRADE: apaga as tarefas e as linhas do Resumo que não são da Vendas (sem a coluna elas
apareceriam na Vendas) e tira as colunas, os CHECKs e o índice.

Revision ID: 0606_pricing_tarefas_area
Revises: 0605_devolutions_manutencao_finalizada
Create Date: 2026-12-10
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0606_pricing_tarefas_area"
down_revision: str | None = "0605_devolutions_manutencao_finalizada"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

# FIXOS (não importam as constantes vivas de models/pricing_tarefa).
AREAS = ("vendas", "estoque", "marketing", "conciliacao", "pedidos", "contas", "atendimento")
TABELAS = ("pricing_tarefas", "pricing_tarefas_resumo")
INDICE = "ix_pricing_tarefas_resumo_area_executada"


def _in(coluna: str, valores: tuple) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


def _tabela(nome: str) -> str:
    return f'"{SCHEMA}".{nome}'


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for t in TABELAS:
        ck = f"ck_{t}_area"
        op.execute(
            f"ALTER TABLE {_tabela(t)} ADD COLUMN area text NOT NULL DEFAULT 'vendas',"
            f" ADD CONSTRAINT {ck} CHECK ({_in('area', AREAS)}) NOT VALID"
        )
        op.execute(f"ALTER TABLE {_tabela(t)} VALIDATE CONSTRAINT {ck}")
    op.execute(
        f"CREATE INDEX {INDICE} ON {_tabela('pricing_tarefas_resumo')} (area, executada_em DESC)"
    )
    bind = op.get_bind()
    tarefas = bind.execute(
        sa.text(f"SELECT count(*) FROM {_tabela('pricing_tarefas')}")
    ).scalar_one()
    print(f"[0606] {tarefas} tarefa(s) com a área 'vendas' (continuam só na Vendas)")  # noqa: T201


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    linhas = bind.execute(
        sa.text(f"DELETE FROM {_tabela('pricing_tarefas_resumo')} WHERE area <> 'vendas'")
    ).rowcount
    tarefas = bind.execute(
        sa.text(f"DELETE FROM {_tabela('pricing_tarefas')} WHERE area <> 'vendas'")
    ).rowcount
    op.execute(f'DROP INDEX IF EXISTS "{SCHEMA}".{INDICE}')
    for t in TABELAS:
        op.execute(f"ALTER TABLE {_tabela(t)} DROP CONSTRAINT ck_{t}_area, DROP COLUMN area")
    print(  # noqa: T201
        f"[0606] saíram {tarefas} tarefa(s) e {linhas} linha(s) do Resumo de fora da Vendas"
    )
