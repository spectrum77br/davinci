"""A Trava de vídeo sai de todos (M-949, item 5)

`users.video_trava_tags` dizia por quais tags um vídeo pedido trancava a aba Pedidos da pessoa. O
código novo não lê nem grava mais; aqui a coluna fica NULL para todos. Ela continua no banco.

O que cada um tinha fica em `users_trava_de_video_antes_0668` (só o id e as tags), para o downgrade
devolver igual.

Revision ID: 0668_fim_da_trava_de_video
Revises: 0667_nome_para_entrar
Create Date: 2026-12-16
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0668_fim_da_trava_de_video"
down_revision: str | None = "0667_nome_para_entrar"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
ANTES = "users_trava_de_video_antes_0668"


def _travar() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f'LOCK TABLE "{SCHEMA}".users IN SHARE ROW EXCLUSIVE MODE')


def upgrade() -> None:
    _travar()
    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".{ANTES} AS
        SELECT id, video_trava_tags FROM "{SCHEMA}".users WHERE video_trava_tags IS NOT NULL
        """
    )
    op.execute(f'ALTER TABLE "{SCHEMA}".{ANTES} ADD PRIMARY KEY (id)')
    op.execute(
        f'COMMENT ON TABLE "{SCHEMA}".{ANTES} IS'
        " 'A Trava de vídeo de cada pessoa antes da 0668 (M-949), para o downgrade.'"
    )
    op.execute(
        f'UPDATE "{SCHEMA}".users SET video_trava_tags = NULL WHERE video_trava_tags IS NOT NULL'
    )


def downgrade() -> None:
    _travar()
    op.execute(
        f'UPDATE "{SCHEMA}".users u SET video_trava_tags = a.video_trava_tags'
        f' FROM "{SCHEMA}".{ANTES} a WHERE a.id = u.id'
    )
    op.execute(f'DROP TABLE "{SCHEMA}".{ANTES}')
