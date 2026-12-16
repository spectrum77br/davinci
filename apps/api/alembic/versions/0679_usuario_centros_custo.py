"""Os centros de custo que a pessoa enxerga (M-982, Prévia 173, Parte C1)

16/12/2026. O dono: "coloque dentro do usuario um campo para selecionar qual centro de custo ele
pode enxergar, ele so conseguira ver os produtos do centro de custo que ele tiver acesso" (ex.: a
marrocos só com Mala).

ESTRUTURA (só aditiva): a coluna `users.centros_custo` (JSONB, NULL), a lista dos id de
Cadastros › Centro de custo que a pessoa vê. NULL = todos os centros, também os criados depois.
Todos os usuários de hoje ficam NULL: ninguém perde nada; o dono marca depois, na janela do
usuário. Administrador sempre vê todos (a API recusa gravar nele). Sem chave estrangeira (é uma
lista): o PATCH /api/users/{id} confere cada id no cadastro; um id que deixou de existir não abre
nada (services/centro_custo_acesso).

ORDEM: pode rodar logo depois da 0678, antes ou depois do código novo. Até ela rodar o código novo
não sobe sem ela (o model lê a coluna); o código de antes não usa a coluna.

`SET LOCAL lock_timeout`: só acrescenta uma coluna sem valor padrão (não reescreve a tabela);
desiste em 5 s se algo estiver preso em `users`.

DOWNGRADE: apaga a coluna (todo mundo volta a ver todos os centros).

Revision ID: 0679_usuario_centros_custo
Revises: 0678_usuarios_excluidos
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0679_usuario_centros_custo"
down_revision: str | None = "0678_usuarios_excluidos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "users"
COLUNA = "centros_custo"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
