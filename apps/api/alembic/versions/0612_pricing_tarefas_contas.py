"""Gerente da Contas (M-728, 10/12/2026): a tarefa com Centro de custo (do cadastro) e Agente

Pedido do dono: a Financeiro › Contas ganha a aba "Gerente" (Tarefas e Resumo) no formato da
Vendas, com as colunas Centro de custo, Agente, Tarefa, Frequência e Observação. O centro de custo
é o do CADASTRO de centros (Celular, Eletro, Insumos, Mala…; vários, opcional), não o `segments` da
Vendas; o Agente é o tipo ("Todos (fornecedores e clientes)", "Só fornecedores", "Só clientes") e,
se marcados, só alguns nomes de Cadastros › Financeiro › Fornecedor / Cliente. A Observação é só
Cobrança Nenhuma/Usuário e Informativo Nenhum/Usuário. O Resumo da Contas nasce vazio (como o da
Marketing, M-722): nada muda em `pricing_tarefas_resumo`.

ESTRUTURA (só aditiva, nas tarefas):
- `pricing_tarefas.centro_custo_ids` uuid[] NOT NULL DEFAULT '{}': os ids de `centros_custo` (sem
  FK, como o `conta_ids`; o cadastro de centros não deixa excluir o centro marcado numa tarefa).
- `pricing_tarefas.agente_tipo` text NOT NULL DEFAULT 'todos', CHECK em 'todos', 'fornecedor' e
  'cliente'.
- `pricing_tarefas.agente_ids` uuid[] NOT NULL DEFAULT '{}': os ids de `financeiro_agentes` (sem
  FK; o cadastro não deixa excluir o agente marcado: excluir o único marcado nunca vira "Todos").
- CHECK `so_na_contas`: centro, agentes marcados e tipo diferente de 'todos' só na área 'contas'.
- CHECK `contas_observacao` (defesa): na 'contas', cobrança só 'nenhuma'/'usuario' e informativo
  só 'nenhum'/'usuario' (a cobrança da Contas nunca chega à equipe de vendas).
Os CHECKs entram NOT VALID e depois VALIDATE (como a 0608 e a 0609), com lock_timeout.

DADOS: nenhum. As tarefas de hoje ficam sem centro do cadastro, 'todos' e sem agente.

DOWNGRADE: tira os CHECKs e as 3 colunas. As tarefas da Contas ficam (sem centro e sem agente); o
número delas é impresso.

ENCADEAMENTO: linear, depois da 0611_garantia_sac_custo (a ponta do main em 10/12/2026, depois do
deploy das 21:30). Uma ponta só.

Revision ID: 0612_pricing_tarefas_contas
Revises: 0611_garantia_sac_custo
Create Date: 2026-12-10
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0612_pricing_tarefas_contas"
down_revision: str | None = "0611_garantia_sac_custo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

# FIXOS (não importam as constantes vivas de models/pricing_tarefa; o texto é o do model).
TIPOS_AGENTE = ("todos", "fornecedor", "cliente")
CK_AGENTE_TIPO = "ck_pricing_tarefas_agente_tipo"
CK_SO_NA_CONTAS = "ck_pricing_tarefas_so_na_contas"
CK_CONTAS_OBSERVACAO = "ck_pricing_tarefas_contas_observacao"
CHECKS: tuple[tuple[str, str], ...] = (
    (CK_AGENTE_TIPO, "agente_tipo IN ('todos', 'fornecedor', 'cliente')"),
    (
        CK_SO_NA_CONTAS,
        "area = 'contas' OR (centro_custo_ids = '{}' AND agente_ids = '{}'"
        " AND agente_tipo = 'todos')",
    ),
    (
        CK_CONTAS_OBSERVACAO,
        "area <> 'contas' OR (cobranca_tipo IN ('nenhuma', 'usuario')"
        " AND informativo_tipo IN ('nenhum', 'usuario'))",
    ),
)


def _tabela() -> str:
    return f'"{SCHEMA}".pricing_tarefas'


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    checks = "".join(f", ADD CONSTRAINT {nome} CHECK ({expr}) NOT VALID" for nome, expr in CHECKS)
    op.execute(
        f"ALTER TABLE {_tabela()}"
        " ADD COLUMN centro_custo_ids uuid[] NOT NULL DEFAULT '{}'::uuid[],"
        " ADD COLUMN agente_tipo text NOT NULL DEFAULT 'todos',"
        " ADD COLUMN agente_ids uuid[] NOT NULL DEFAULT '{}'::uuid[]"
        f"{checks}"
    )
    for nome, _expr in CHECKS:
        op.execute(f"ALTER TABLE {_tabela()} VALIDATE CONSTRAINT {nome}")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    tarefas = bind.execute(
        sa.text(f"SELECT count(*) FROM {_tabela()} WHERE area = 'contas'")
    ).scalar_one()
    tirar = ", ".join(f"DROP CONSTRAINT {nome}" for nome, _expr in CHECKS)
    op.execute(
        f"ALTER TABLE {_tabela()} {tirar},"
        " DROP COLUMN centro_custo_ids, DROP COLUMN agente_tipo, DROP COLUMN agente_ids"
    )
    print(  # noqa: T201
        f"[0612] {tarefas} tarefa(s) da Contas ficam, sem centro de custo e sem agente"
    )
