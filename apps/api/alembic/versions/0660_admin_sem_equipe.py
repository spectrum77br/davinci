"""administrador sai da equipe (users.commercial_team e users.sales_teams) — só dado

Eduardo, 15/12/2026 (M-945, Prévia 165 U2): "Equipe 1 é do Londres. haisemberg é ADM Ele já
visualiza todas as contas." O administrador vê tudo com ou sem equipe; a equipe dele só servia
para a Cobrança por equipe das Tarefas ir também para ele. A API passa a recusar equipe em
administrador (routers/users.py, `admin_sem_equipe`) e quem vira administrador sai dela.

O QUE FAZ: nos administradores com equipe (`commercial_team`) ou com contas de equipe
(`sales_teams` com algum item), os dois campos ficam NULL. Esperado em 15/12: só o heisenberg
(Equipe 1, [101]). Quem não é administrador não muda. Grupos, permissões, tags de estoque,
equipes de marketing e lojas do atendimento não mudam. Imprime cada um com o de antes e quem fica
em cada equipe (ativos, não administradores): a 1 deve ser o londres.

O CASE do `sales_teams` é de propósito: a tela grava JSON null ao esvaziar a lista, e
`jsonb_array_length` nele dá erro.

DOWNGRADE: não volta (o de antes fica no log da subida); só imprime.

Revision ID: 0660_admin_sem_equipe
Revises: 0659_equipes_chaves
Create Date: 2026-12-15
"""

# ruff: noqa: S608 — SQL montado só com o nome fixo do schema, sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0660_admin_sem_equipe"
down_revision: str | None = "0659_equipes_chaves"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

# O nome de quem vai no log: sem nome, o começo do id (nunca o e-mail).
_NOME = "coalesce(nullif(btrim(name), ''), 'sem nome ' || left(id::text, 8))"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '30s'")
    conn = op.get_bind()
    admins = conn.execute(
        sa.text(
            f"SELECT id, {_NOME} AS nome, commercial_team, sales_teams"
            f' FROM "{SCHEMA}".users'
            " WHERE role::text = 'admin' AND (commercial_team IS NOT NULL"
            " OR CASE WHEN jsonb_typeof(sales_teams) = 'array'"
            " THEN jsonb_array_length(sales_teams) > 0 ELSE false END)"
            " ORDER BY id FOR UPDATE"
        )
    ).all()
    for a in admins:
        conn.execute(
            sa.text(
                f'UPDATE "{SCHEMA}".users SET commercial_team = NULL, sales_teams = NULL'
                " WHERE id = :id AND role::text = 'admin'"
            ),
            {"id": a.id},
        )
        print(
            f"[0660] {a.nome} (administrador) saiu da equipe: tinha Equipe"
            f" {a.commercial_team if a.commercial_team is not None else '—'}"
            f" e contas das equipes {a.sales_teams or '—'}"
        )
    if not admins:
        print("[0660] nenhum administrador estava em equipe")

    ficam: dict[int, list[str]] = {1: [], 2: [], 3: []}
    for numero, nome in conn.execute(
        sa.text(
            f'SELECT commercial_team, {_NOME} FROM "{SCHEMA}".users'
            " WHERE commercial_team IS NOT NULL AND role::text <> 'admin'"
            " AND status::text = 'active' AND disabled_at IS NULL ORDER BY 1, 2"
        )
    ):
        ficam.setdefault(numero, []).append(nome)
    for numero, nomes in sorted(ficam.items()):
        print(f"[0660] Equipe {numero}: {', '.join(nomes) or 'ninguém'}")


def downgrade() -> None:
    print("[0660] volta: a equipe dos administradores não volta (o de antes está no log da subida)")
