"""Cadastros › Venda › Equipe: a tabela (M-916, Prévia 165 E1)

Até aqui a equipe de vendas era um número solto: 101/102/103 em `store_info.sales_team`,
`users.sales_teams`, `atendimento_modelos(_desativados).equipe` e `alerts.equipe`, e 1/2/3 em
`commercial_team` (contas e usuários), com os nomes fixos no código.

ESTRUTURA (só aditiva: uma tabela nova, sem FK nas tabelas de hoje, que é a Prévia 165 E2):
- `equipes`: id (101, 102, 103… = numero + 100, sem sequência: nunca muda), numero (1, 2, 3…,
  único, da sequência `equipes_numero_seq`, que nunca reaproveita), nome (até 120, único sem
  diferenciar maiúscula), criado_em, atualizado_em e criado_por;
- as 3 de hoje, com os nomes do dono (15/12/2026): 101/1 "Equipe 1", 102/2 "Equipe 2" e 103/3
  "Equipe 3". A próxima é a 104/4;
- o gatilho do Histórico, já aqui (como a 0617_plataformas).

ANTES de criar, confere os códigos gravados hoje. PARA inteira, e nada muda, se houver:
- conta ou resposta pronta de equipe fora de 101/102/103 (vazio vale);
- usuário com código fora de 101/102/103/201/10001 (201 e 10001 são códigos soltos de acesso do
  cairo: não são equipe e não viram uma).
Só mostra na saída: a equipe dos avisos (`alerts.equipe`, retrato do dia do aviso), as contas em
que `commercial_team` e `sales_team` não batem e as contas de cada equipe.

DOWNGRADE: com equipe além das 3 de hoje, recusa e nada muda; senão apaga a tabela e a sequência.

Revision ID: 0658_equipes
Revises: 0657_reembolso_novo_na_margem
Create Date: 2026-12-15
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration, sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0658_equipes"
down_revision: str | None = "0657_reembolso_novo_na_margem"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "equipes"
SEQUENCIA = "equipes_numero_seq"
EQUIPES = ((101, 1, "Equipe 1"), (102, 2, "Equipe 2"), (103, 3, "Equipe 3"))
# Códigos soltos de acesso que existem em `users.sales_teams` e não são equipe.
SOLTOS = (201, 10001)


def _linhas(sql: str) -> list:
    return list(op.get_bind().execute(sa.text(sql)).all())


def _conferir() -> None:
    """Para (nada muda) se algum código gravado não for de uma das 3 equipes."""
    equipes = ", ".join(str(e[0]) for e in EQUIPES)
    soltos = ", ".join(f"'{c}'" for c in (*(e[0] for e in EQUIPES), *SOLTOS))
    achados: list[str] = []
    for tabela, coluna in (
        ("store_info", "sales_team"),
        ("atendimento_modelos", "equipe"),
        ("atendimento_modelos_desativados", "equipe"),
    ):
        achados += [
            f"{tabela}.{coluna} = {codigo}: {n} linha(s)"
            for codigo, n in _linhas(
                f'SELECT {coluna}, count(*) FROM "{SCHEMA}".{tabela} '
                f"WHERE {coluna} IS NOT NULL AND {coluna} NOT IN ({equipes}) GROUP BY 1 ORDER BY 1"
            )
        ]
    achados += [
        f"users.sales_teams com {codigo}: {n} usuário(s)"
        for codigo, n in _linhas(
            "SELECT i.codigo, count(DISTINCT u.id) "
            f'FROM (SELECT id, sales_teams FROM "{SCHEMA}".users '
            "WHERE jsonb_typeof(sales_teams) = 'array') u "
            "CROSS JOIN LATERAL jsonb_array_elements_text(u.sales_teams) AS i(codigo) "
            f"WHERE i.codigo IS NULL OR i.codigo NOT IN ({soltos}) GROUP BY 1 ORDER BY 1"
        )
    ]
    if achados:
        raise RuntimeError(
            "0658_equipes: há código de equipe fora das três de hoje. Nada feito. "
            + "; ".join(achados)
        )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _conferir()
    for codigo, n in _linhas(
        f'SELECT equipe, count(*) FROM "{SCHEMA}".alerts WHERE equipe IS NOT NULL '
        "GROUP BY 1 ORDER BY 1"
    ):
        print(f"0658: avisos guardados da equipe {codigo}: {n}")
    for comercial, venda, n in _linhas(
        f'SELECT commercial_team, sales_team, count(*) FROM "{SCHEMA}".store_info '
        "WHERE commercial_team IS DISTINCT FROM sales_team - 100 GROUP BY 1, 2 ORDER BY 1, 2"
    ):
        print(f"0658: ATENÇÃO, {n} conta(s) com commercial_team {comercial} e sales_team {venda}")

    op.execute(f'CREATE SEQUENCE "{SCHEMA}".{SEQUENCIA} AS integer START WITH 4')
    op.create_table(
        TABELA,
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column(
            "numero",
            sa.Integer(),
            server_default=sa.text(f"nextval('\"{SCHEMA}\".{SEQUENCIA}'::regclass)"),
            nullable=False,
        ),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("criado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint("id = numero + 100", name=op.f("ck_equipes_id_do_numero")),
        sa.CheckConstraint("length(btrim(nome)) > 0", name=op.f("ck_equipes_nome_preenchido")),
        sa.CheckConstraint("length(nome) <= 120", name=op.f("ck_equipes_nome_tamanho")),
        sa.ForeignKeyConstraint(
            ["criado_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_equipes_criado_por_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_equipes")),
        sa.UniqueConstraint("numero", name=op.f("uq_equipes_numero")),
        schema=SCHEMA,
    )
    op.execute(f'ALTER SEQUENCE "{SCHEMA}".{SEQUENCIA} OWNED BY "{SCHEMA}".{TABELA}.numero')
    op.create_index("uq_equipes_nome", TABELA, [sa.text("lower(nome)")], unique=True, schema=SCHEMA)
    op.execute(
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{TABELA}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )
    valores = ", ".join(f"({i}, {numero}, '{nome}')" for i, numero, nome in EQUIPES)
    op.execute(f'INSERT INTO "{SCHEMA}".{TABELA} (id, numero, nome) VALUES {valores}')
    for nome, n in _linhas(
        f'SELECT e.nome, count(s.id) FROM "{SCHEMA}".{TABELA} e '
        f'LEFT JOIN "{SCHEMA}".store_info s ON s.sales_team = e.id GROUP BY e.id, e.nome '
        "ORDER BY e.id"
    ):
        print(f"0658: {nome}: {n} conta(s)")


def downgrade() -> None:
    # Não apaga cadastro: com equipe além das 3 de hoje, recusa e nada muda.
    de_hoje = ", ".join(str(e[0]) for e in EQUIPES)
    a_mais = _linhas(f'SELECT id FROM "{SCHEMA}".{TABELA} WHERE id NOT IN ({de_hoje}) ORDER BY id')
    if a_mais:
        raise RuntimeError(
            f"{SCHEMA}.{TABELA} tem {len(a_mais)} equipe(s) além das três de hoje "
            f"({', '.join(str(r[0]) for r in a_mais)}): o downgrade apagaria dado. Nada feito."
        )
    op.drop_table(TABELA, schema=SCHEMA)  # a sequência é dela (OWNED BY) e sai junto
