"""Cadastros › Usuários grupos: as permissões por grupo (08/12/2026)

Pedido do Marco (08/12/2026): as permissões saem das caixinhas por pessoa (Configurações ›
Usuários) e passam a ser de GRUPOS ("Vendas", "Estoque"…) em Cadastros › Usuários; a pessoa
entra em um ou mais grupos e abre o que a soma deles libera. Administrador segue com tudo.

ESTRUTURA (só aditiva, duas tabelas novas, com o gatilho do Histórico):
- `acesso_grupos`: id, nome (até 60 letras, único sem diferenciar maiúsculas:
  `uq_acesso_grupos_nome` em lower(nome)), descricao (até 200) e `permissoes` JSONB, no mesmo
  formato de `users.permissions` ({tela: {view, edit, delete}}).
- `acesso_grupo_membros`: (grupo_id, user_id), os dois com ON DELETE CASCADE, e o índice por
  pessoa.

DADOS: nada muda. Nenhum grupo é criado e `users.permissions` de ninguém é tocada: quem não
entrou em grupo continua abrindo o que abria. As permissões de uma pessoa só são regravadas
quando um administrador a põe em grupos (ou muda um grupo em que ela está) na tela nova.

O código de antes roda igual com estas tabelas (não as lê).

DOWNGRADE: para e avisa se já existir algum grupo (as permissões das pessoas que estão em grupos
continuariam como a soma deles, mas os grupos se perderiam). Sem grupo nenhum, tira as tabelas.

ENCADEAMENTO: vem depois da 0591 (a ponta do main em 08/12/2026). Se outra migration entrar
antes, quem publicar por último troca o `down_revision` (só essa linha e o "Revises" abaixo).

Revision ID: 0592_acesso_grupos
Revises: 0591_zap_bloqueio_pausa
Create Date: 2026-12-08
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0592_acesso_grupos"
down_revision: str | None = "0591_zap_bloqueio_pausa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

GRUPOS = "acesso_grupos"
MEMBROS = "acesso_grupo_membros"
# FIXOS (não importam o modelo vivo; o teste confere que batem com models/acesso_grupo).
NOME_MAX = 60
DESCRICAO_MAX = 200
UQ_NOME = "uq_acesso_grupos_nome"

# O gatilho do Histórico nas tabelas novas (o mesmo texto da 0581; o worker põe nas que faltarem).
_GATILHO = (
    "DO $$ BEGIN"
    " IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
    "            WHERE n.nspname = '{schema}' AND p.proname = 'historico_captura')"
    " AND NOT EXISTS (SELECT 1 FROM pg_trigger t"
    "                 WHERE t.tgrelid = '\"{schema}\".{tabela}'::regclass"
    "                 AND t.tgname = 'historico_captura') THEN"
    '  CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{schema}".{tabela}'
    "  FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
    '  EXECUTE FUNCTION "{schema}".historico_captura();'
    " END IF; END $$"
)


def upgrade() -> None:
    op.create_table(
        GRUPOS,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("nome", sa.String(NOME_MAX), nullable=False),
        sa.Column("descricao", sa.String(DESCRICAO_MAX), server_default="", nullable=False),
        sa.Column(
            "permissoes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_acesso_grupos")),
        schema=SCHEMA,
    )
    op.create_index(UQ_NOME, GRUPOS, [sa.text("lower(nome)")], unique=True, schema=SCHEMA)
    op.create_table(
        MEMBROS,
        sa.Column("grupo_id", sa.Integer(), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["grupo_id"],
            [f"{SCHEMA}.{GRUPOS}.id"],
            name=op.f("fk_acesso_grupo_membros_grupo_id_acesso_grupos"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_acesso_grupo_membros_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("grupo_id", "user_id", name=op.f("pk_acesso_grupo_membros")),
        schema=SCHEMA,
    )
    op.create_index(op.f("ix_acesso_grupo_membros_user_id"), MEMBROS, ["user_id"], schema=SCHEMA)
    op.execute(_GATILHO.format(schema=SCHEMA, tabela=GRUPOS))
    op.execute(_GATILHO.format(schema=SCHEMA, tabela=MEMBROS))


def downgrade() -> None:
    conta = sa.text(f'SELECT count(*) FROM "{SCHEMA}".{GRUPOS}')
    grupos = op.get_bind().execute(conta).scalar_one()
    if grupos:
        raise RuntimeError(
            f"A 0592 não desce: há {grupos} grupo(s) de usuários cadastrado(s) e eles se"
            " perderiam. Nada foi mudado. Confira com o dono antes de voltar."
        )
    op.drop_index(op.f("ix_acesso_grupo_membros_user_id"), table_name=MEMBROS, schema=SCHEMA)
    op.drop_table(MEMBROS, schema=SCHEMA)
    op.drop_index(UQ_NOME, table_name=GRUPOS, schema=SCHEMA)
    op.drop_table(GRUPOS, schema=SCHEMA)
