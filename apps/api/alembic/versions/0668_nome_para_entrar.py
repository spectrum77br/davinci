"""Entrar com o nome: nome sem repetir e e-mail opcional em `users` (M-950)

Prévia 167 (15/12/2026): "Usuários vão começar a entrar com nome e senha."

ESTRUTURA:
  - `users.email` passa a aceitar NULL: a pessoa incluída só com o nome. Vazio vira NULL, nunca ''
    (o índice único aceita vários NULL, mas só um '');
  - índice único `uq_users_nome` em lower(btrim(name)), só para nome preenchido.
Nenhum e-mail muda: ele continua sendo a identidade e a chave das listas de liberação.

DADO, só onde precisa: o nome gravado com espaço a mais ou acento solto fica como a tela Entrar o
procura (nome_usuario.arrumar); e o usuário de um gerente do OpenBot revogado, com o mesmo nome do
que entrou no lugar dele, ganha "(revogado …)".

Conferido na produção em 15/12/2026 (só leitura): 22 pessoas, nenhum nome repetido, 2 sem nome (os
suspensos, que ficam fora do índice) e nenhuma sem e-mail. Se aparecer um repetido até lá, a
migration para com a contagem, sem mudar nada.

`SET LOCAL lock_timeout`: `users` é lida a cada pedido; com ela presa, a migration desiste em 5 s.

O código de antes continua funcionando com ela, enquanto ninguém estiver sem e-mail: a migration
sobe ANTES da API nova. PARA VOLTAR, nesta ordem: pôr e-mail em quem está sem (a API de antes dá
erro na lista de Usuários); descer até a 0666 ainda com a imagem nova; e logo depois subir o código
de antes.

DOWNGRADE: recusa se já existir pessoa sem e-mail (inventar um e-mail mexeria em quem entra).

Revision ID: 0668_nome_para_entrar
Revises: 0667_trava_de_senha
Create Date: 2026-12-15
"""

# ruff: noqa: S608  (o schema é constante do módulo)
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0668_nome_para_entrar"
down_revision: str | None = "0667_trava_de_senha"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

INDICE = "uq_users_nome"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        f"""
        UPDATE "{SCHEMA}".users
           SET name = regexp_replace(btrim(normalize(name, NFC)), '\\s+', ' ', 'g')
         WHERE name <> regexp_replace(btrim(normalize(name, NFC)), '\\s+', ' ', 'g')
        """
    )
    op.execute(
        f"""
        UPDATE "{SCHEMA}".users u SET name = u.name || ' (revogado ' || left(u.id::text, 8) || ')'
         WHERE u.open_id LIKE 'gerente:%' AND u.disabled_at IS NOT NULL
           AND EXISTS (SELECT 1 FROM "{SCHEMA}".users o
                        WHERE o.id <> u.id AND lower(btrim(o.name)) = lower(btrim(u.name)))
        """
    )
    repetidos = (
        op.get_bind()
        .execute(
            sa.text(
                f"""
                SELECT count(*) FROM (
                    SELECT 1 FROM "{SCHEMA}".users WHERE btrim(name) <> ''
                    GROUP BY lower(btrim(name)) HAVING count(*) > 1
                ) r
                """
            )
        )
        .scalar_one()
    )
    if repetidos:
        raise RuntimeError(f"{repetidos} nome(s) repetido(s) em users: acerte antes de subir.")
    op.alter_column("users", "email", existing_type=sa.String(255), nullable=True, schema=SCHEMA)
    op.create_index(
        INDICE,
        "users",
        [sa.text("lower(btrim(name))")],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("btrim(name) <> ''"),
    )
    op.execute(f"""UPDATE "{SCHEMA}".users SET email = NULL WHERE btrim(email) = ''""")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    sem_email = (
        op.get_bind()
        .execute(sa.text(f'SELECT count(*) FROM "{SCHEMA}".users WHERE email IS NULL'))
        .scalar_one()
    )
    if sem_email:
        raise RuntimeError(f"{sem_email} pessoa(s) sem e-mail: ponha um antes de voltar.")
    op.drop_index(INDICE, table_name="users", schema=SCHEMA)
    op.alter_column("users", "email", existing_type=sa.String(255), nullable=False, schema=SCHEMA)
