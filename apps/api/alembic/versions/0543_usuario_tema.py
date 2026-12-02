"""Tema de cada usuário: a cor (6) e o tema do menu (Dia/Noite), gravados na conta dele

Pedido M-235 do dono (02/12/2026, "deixe as sugestoes como escolha"; "Pode enviar"): cada
usuário escolhe a sua cor e o "Tema do menu" pela engrenagem da barra de cima (M-236), e a
escolha vai junto para qualquer computador. Todos começam em Azul e Dia.

ESTRUTURA (só aditiva), em `user_settings` (uma linha por usuário; quem não tem linha lê o
padrão na rota):
- `tema_cor` text NOT NULL DEFAULT 'azul', CHECK nos 6 ids: amarelo, azul, azul-marinho,
  rosa, roxo, verde (os de `[data-tema="id"]` no globals.css).
- `tema_menu` text NOT NULL DEFAULT 'dia', CHECK em dia / noite.
NOT NULL com default constante: o Postgres 11+ só grava o default no catálogo, não reescreve a
tabela; as linhas que já existem ficam em Azul e Dia. Sem índice (lida pela chave, user_id).

DOWNGRADE: tira as duas CHECK e as duas colunas (a escolha de cada um se perde; volta tudo a
Azul e Dia quando subir de novo). Reverter só o CÓDIGO, sem rodar o downgrade, não quebra: o
código de antes não lê as colunas, e a linha que ele cria pega o default.

`SET LOCAL lock_timeout` como na 0541/0542: o ALTER trava `user_settings` por um instante — se
algo segurar, desiste em 5 s e é só rodar de novo.

Revision ID: 0543_usuario_tema
Revises: 0542_precos_tarefas_resumo
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0543_usuario_tema"
down_revision: str | None = "0542_precos_tarefas_resumo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "user_settings"
# FIXOS (não importam as constantes vivas de models/user_settings).
CORES = ("amarelo", "azul", "azul-marinho", "rosa", "roxo", "verde")
MENUS = ("dia", "noite")
COLUNAS = (("tema_cor", "azul", CORES), ("tema_menu", "dia", MENUS))


def _in(coluna: str, valores: tuple[str, ...]) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for coluna, padrao, valores in COLUNAS:
        op.add_column(
            TABELA,
            sa.Column(coluna, sa.Text(), server_default=sa.text(f"'{padrao}'"), nullable=False),
            schema=SCHEMA,
        )
        # Nome final (`op.f`), o mesmo que a convenção ck_<tabela>_<nome> dá ao modelo.
        op.create_check_constraint(
            op.f(f"ck_{TABELA}_{coluna}"), TABELA, _in(coluna, valores), schema=SCHEMA
        )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    for coluna, _padrao, _valores in reversed(COLUNAS):
        op.drop_constraint(op.f(f"ck_{TABELA}_{coluna}"), TABELA, type_="check", schema=SCHEMA)
        op.drop_column(TABELA, coluna, schema=SCHEMA)
