"""O nome de quem foi excluído do cadastro (M-976, revisão da junção)

16/12/2026. A lixeira de Cadastros › Usuários APAGA a pessoa (M-976). O ERP (a cópia `usuarios`) e o
DaVinci (services/quem_fez) mostram o nome de quem lançou pela chave guardada (e-mail, open_id ou
id); sem a pessoa, virava "—" no Estoque, Pedidos e Caixa do ERP e na ficha do pedido. Desabilitar
mantinha o nome.

ESTRUTURA (só aditiva): a tabela `usuarios_excluidos` (id, open_id, email, nome, excluido_em),
criada vazia, sem chave estrangeira. O services/apagar_usuario grava uma linha junto com o DELETE.
Fica fora do gatilho do Histórico (historico/sql.EXCLUIDAS): a linha 'D' de `users` já diz quem
saiu.

ORDEM: pode rodar logo depois da 0677, com o código novo já no ar. Até ela rodar, o código novo não
quebra: a lixeira recusa com "falta rodar a atualização do banco", o nome de quem lançou continua
vindo de `users` e a cópia do ERP segue sem os excluídos. O código de antes não usa a tabela.

`SET LOCAL lock_timeout`: só cria uma tabela; desiste em 5 s se algo estiver preso.

DOWNGRADE: apaga a tabela (quem foi excluído volta a aparecer como "—").

Revision ID: 0678_usuarios_excluidos
Revises: 0677_senha_letras_e_numeros
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0678_usuarios_excluidos"
down_revision: str | None = "0677_senha_letras_e_numeros"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "usuarios_excluidos"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("open_id", sa.Text(), nullable=True),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("nome", sa.Text(), nullable=True),
        sa.Column(
            "excluido_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usuarios_excluidos")),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_table(TABELA, schema=SCHEMA)
