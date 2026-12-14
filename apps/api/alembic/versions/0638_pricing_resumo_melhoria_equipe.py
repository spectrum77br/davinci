"""Prévia 151 (M-828 e M-830, 13/12/2026): a Melhoria da equipe no Resumo e a área 'chamados'

Pedido do dono (13/12/2026, Prévia 151):
- M-828: a coluna Melhoria do Resumo de todos os Gerentes fica em branco, digitada pela equipe para
  orientar o gerente, num campo NOVO da linha. O campo `melhoria` de hoje (o texto que o robô
  escreveu) fica como está: não apaga, não esvazia, não migra; só some da tela.
- M-830: a Pós-venda › Chamados ganha a aba Gerente (Tarefas | Resumo), só do administrador, com
  a lista própria de tarefas (área 'chamados'), como os outros Gerentes de tela com centro (a
  Pedidos, o Atendimento).

ESTRUTURA (só cria/relaxa; nada some):
- `pricing_tarefas_resumo` ganha 4 colunas vazias: `melhoria_equipe` (o texto),
  `melhoria_equipe_por` (FK users SET NULL), `melhoria_equipe_por_nome` e `melhoria_equipe_em`.
  Nenhuma linha é regravada.
- `ck_pricing_tarefas_area` e `ck_pricing_tarefas_resumo_area`: as 10 de antes e 'chamados'. Cada
  CHECK sai e volta NOT VALID na mesma transação e depois VALIDATE (como a 0625 e a 0632), com
  lock_timeout. O `ck_pricing_tarefas_centro` não muda (a Chamados tem centro, como a Pedidos).

DADOS: nenhum.

DOWNGRADE: tira as tarefas e as linhas do Resumo da Chamados (o número é impresso), volta os 2
CHECKs com as listas de antes (as da 0632) e tira as 4 colunas (o que a equipe escreveu nelas se
perde; o número de linhas com orientação é impresso antes).

ENCADEAMENTO: linear, depois da ponta do main na hora de publicar. Uma ponta só.

Revision ID: 0638_pricing_resumo_melhoria_equipe
Revises: 0639_atendimento_dados_novos (a ponta do main em 14/12; antes, a 0632)
Create Date: 2026-12-13
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0638_pricing_resumo_melhoria_equipe"
down_revision: str | None = "0639_atendimento_dados_novos"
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
    "juridico",
)
NOVAS = ("chamados",)
AREAS = (*AREAS_ANTES, *NOVAS)
FK = "fk_pricing_tarefas_resumo_melhoria_equipe_por_users"
COLUNAS = (
    "melhoria_equipe",
    "melhoria_equipe_por",
    "melhoria_equipe_por_nome",
    "melhoria_equipe_em",
)


def _in(coluna: str, valores: tuple) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


def _tabela(nome: str) -> str:
    return f'"{SCHEMA}".{nome}'


def _checks(areas: tuple) -> tuple[tuple[str, str, str], ...]:
    """(tabela, CHECK, expressão) dos 2 CHECKs de área, com a lista dada."""
    return (
        ("pricing_tarefas", "ck_pricing_tarefas_area", _in("area", areas)),
        ("pricing_tarefas_resumo", "ck_pricing_tarefas_resumo_area", _in("area", areas)),
    )


CHECKS = _checks(AREAS)
CHECKS_ANTES = _checks(AREAS_ANTES)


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
    resumo = _tabela("pricing_tarefas_resumo")
    op.execute(
        f"ALTER TABLE {resumo}"
        " ADD COLUMN melhoria_equipe text,"
        " ADD COLUMN melhoria_equipe_por uuid,"
        " ADD COLUMN melhoria_equipe_por_nome text,"
        " ADD COLUMN melhoria_equipe_em timestamp with time zone,"
        # O nome da convenção do modelo (fk_<tabela>_<coluna>_<alvo>, como a 0542).
        f" ADD CONSTRAINT {FK} FOREIGN KEY (melhoria_equipe_por)"
        f' REFERENCES "{SCHEMA}".users(id) ON DELETE SET NULL'
    )
    _trocar(CHECKS)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    resumo = _tabela("pricing_tarefas_resumo")
    novas = ", ".join(repr(a) for a in NOVAS)
    com_orientacao = bind.execute(
        sa.text(f"SELECT count(*) FROM {resumo} WHERE melhoria_equipe IS NOT NULL")
    ).scalar()
    linhas = bind.execute(sa.text(f"DELETE FROM {resumo} WHERE area IN ({novas})")).rowcount
    tarefas = bind.execute(
        sa.text(f"DELETE FROM {_tabela('pricing_tarefas')} WHERE area IN ({novas})")
    ).rowcount
    _trocar(CHECKS_ANTES)
    op.execute(f"ALTER TABLE {resumo} " + ", ".join(f"DROP COLUMN {c}" for c in COLUNAS))
    print(  # noqa: T201
        f"[0638] saíram {tarefas} tarefa(s) e {linhas} linha(s) do Resumo da Chamados;"
        f" {com_orientacao} linha(s) perderam a Melhoria da equipe"
    )
