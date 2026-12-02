"""Tabela de Preços › Tarefas e Resumo: as tarefas, o registro de cada execução por conta,
o aviso "Escreva a melhoria" e a permissão nova

Pedidos M-218 e M-221 do dono (prévias 66 e 67, aprovadas em 01/12/2026): sub-aba "Tarefas"
na Tabela de Preços (plataformas, contas, tarefa, vezes por dia, fim de semana e cobrança) e,
ao lado, o "Resumo" (uma linha por conta em cada execução, com resumo, erro e melhoria).

ESTRUTURA (só aditiva):
- `pricing_tarefas`: uma linha por tarefa. `segment_id` (o departamento, RESTRICT como a
  conta), `plataformas` (text[] de PricingPlatform), `conta_ids` (uuid[] de pricing_accounts,
  sem FK: conta arquivada ou excluída depois fica de fora do que a rota e o disparo leem),
  `tarefa` (texto não vazio), `vezes_por_dia` (CHECK nos 8 valores: 1, 2, 3, 4, 6, 8, 12, 24),
  `fim_de_semana`, `cobranca_tipo` (CHECK: plataforma / equipe / usuario),
  `cobranca_usuario_id` (FK users SET NULL; só no tipo "usuario"), `ativo` (nasce ativa),
  `criado_por` (SET NULL), `criado_em`, `atualizado_em`, `ultimo_disparo_em`. Nasce vazia.
- `pricing_tarefas_resumo`: uma linha por tarefa × conta × disparo. `lote_id` (o mesmo para
  as contas do mesmo disparo); `tarefa_id`, `conta_id`, `segment_id` e `melhoria_por` com FK
  SET NULL (a linha fica); a FOTO da hora do disparo: `plataforma`, `conta` (nome), `tarefa`
  (texto) e `equipes` (integer[]: 1/2/3, as duas numa conta com duas equipes; vazia = sem
  equipe); `executada_em`, `modo`, `resumo`, `erro`, `erro_detalhe`, `melhoria`,
  `melhoria_por`, `melhoria_por_nome`, `melhoria_em`. Índices: `executada_em DESC`,
  (departamento, `executada_em DESC`), o parcial "erro sem melhoria" (molde
  ix_threema_envio_registro_falhas) e os das duas FKs que apagam (tarefa, conta).
- `alert_type` ganha 'tabela_precos_melhoria' (o aviso no sino pedindo a melhoria). PG12+
  aceita ADD VALUE dentro da transação (0077); o valor não é usado nesta migration.

PERMISSÃO: `tabela_precos_tarefas` (só o view vale: vê a sub-aba Tarefas). "A equipe dá a
essas pessoas" (M-218 item 4): todo usuário NÃO admin que já tem `tabela_precos.view` ganha
`tabela_precos_tarefas.view` — só acrescenta, nunca tira (molde da 0398/0508). Admin vê tudo
e não precisa. Depois a tela Permissões ajusta quem quiser. Imprime quem ganhou.

DOWNGRADE: tira a chave `tabela_precos_tarefas` de todos os usuários (o código de antes recusa
chave que não conhece no JSON de permissões), apaga os alertas 'tabela_precos_melhoria' (o
AlertType antigo não carrega a linha: /api/alerts quebraria; as leituras vão junto, CASCADE) e
as duas tabelas. O valor do enum fica (o Postgres não remove valor de enum), como na 0077.
Reverter só o CÓDIGO, sem rodar este downgrade, exige o mesmo antes de subir o código antigo:
    UPDATE davinci.users SET permissions = permissions - 'tabela_precos_tarefas';
    DELETE FROM davinci.alerts WHERE type = 'tabela_precos_melhoria';

`SET LOCAL lock_timeout` como na 0508/0541: as FKs novas travam por um instante users,
segments e pricing_accounts — se algo segurar, desiste em 5 s e é só rodar de novo.

Revision ID: 0542_precos_tarefas_resumo
Revises: 0541_etiqueta_rastreio_impresso
Create Date: 2026-12-01
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0542_precos_tarefas_resumo"
down_revision: str | None = "0541_etiqueta_rastreio_impresso"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TAREFAS = "pricing_tarefas"
RESUMO = "pricing_tarefas_resumo"
ALERTA = "tabela_precos_melhoria"
PERMISSAO = "tabela_precos_tarefas"
# FIXOS (não importam as constantes vivas de models/pricing_tarefa).
VEZES_POR_DIA = (1, 2, 3, 4, 6, 8, 12, 24)
TIPOS_COBRANCA = ("plataforma", "equipe", "usuario")


def _in(coluna: str, valores: tuple) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


def _id() -> sa.Column:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )


def _fk(tabela: str, coluna: str, alvo: str, ondelete: str) -> sa.ForeignKeyConstraint:
    # Nome final (`op.f`), o mesmo que a convenção fk_<tabela>_<coluna>_<alvo> dá ao modelo.
    return sa.ForeignKeyConstraint(
        [coluna],
        [f"{SCHEMA}.{alvo}.id"],
        name=op.f(f"fk_{tabela}_{coluna}_{alvo}"),
        ondelete=ondelete,
    )


def liberar_aba(bind) -> list[str]:
    """`tabela_precos_tarefas.view` para quem já vê a Tabela de Preços (ver o topo)."""
    return [
        r.name or r.email
        for r in bind.execute(
            sa.text(
                f"""
                UPDATE {SCHEMA}.users
                   SET permissions = jsonb_set(
                           coalesce(permissions, '{{}}'::jsonb),
                           '{{{PERMISSAO}}}',
                           '{{"view": true, "edit": false, "delete": false}}'::jsonb,
                           true
                       )
                 WHERE role::text <> 'admin'
                   AND coalesce(permissions -> 'tabela_precos' ->> 'view', 'false') = 'true'
                   AND coalesce(permissions -> '{PERMISSAO}' ->> 'view', 'false') <> 'true'
                RETURNING name, email
                """
            )
        ).fetchall()
    ]


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"ALTER TYPE \"{SCHEMA}\".alert_type ADD VALUE IF NOT EXISTS '{ALERTA}'")
    op.create_table(
        TAREFAS,
        _id(),
        sa.Column("segment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "plataformas",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "conta_ids",
            postgresql.ARRAY(postgresql.UUID(as_uuid=True)),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
        sa.Column("tarefa", sa.Text(), nullable=False),
        sa.Column("vezes_por_dia", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("fim_de_semana", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("cobranca_tipo", sa.Text(), nullable=False),
        sa.Column("cobranca_usuario_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("criado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ultimo_disparo_em", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TAREFAS}")),
        _fk(TAREFAS, "segment_id", "segments", "RESTRICT"),
        _fk(TAREFAS, "cobranca_usuario_id", "users", "SET NULL"),
        _fk(TAREFAS, "criado_por", "users", "SET NULL"),
        sa.CheckConstraint(
            _in("vezes_por_dia", VEZES_POR_DIA), name=op.f(f"ck_{TAREFAS}_vezes_por_dia")
        ),
        sa.CheckConstraint(
            _in("cobranca_tipo", TIPOS_COBRANCA), name=op.f(f"ck_{TAREFAS}_cobranca_tipo")
        ),
        sa.CheckConstraint(
            "cobranca_tipo = 'usuario' OR cobranca_usuario_id IS NULL",
            name=op.f(f"ck_{TAREFAS}_cobranca_usuario_so_no_tipo_usuario"),
        ),
        sa.CheckConstraint("btrim(tarefa) <> ''", name=op.f(f"ck_{TAREFAS}_tarefa_preenchida")),
        schema=SCHEMA,
    )
    op.create_index("ix_pricing_tarefas_segment_id", TAREFAS, ["segment_id"], schema=SCHEMA)

    op.create_table(
        RESUMO,
        _id(),
        sa.Column("lote_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tarefa_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("conta_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("segment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("plataforma", sa.Text(), nullable=False),
        sa.Column("conta", sa.Text(), nullable=False),
        sa.Column("tarefa", sa.Text(), nullable=False),
        sa.Column(
            "equipes",
            postgresql.ARRAY(sa.Integer()),
            server_default=sa.text("'{}'::integer[]"),
            nullable=False,
        ),
        sa.Column(
            "executada_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("modo", sa.Text(), nullable=False),
        sa.Column("resumo", sa.Text(), nullable=True),
        sa.Column("erro", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("erro_detalhe", sa.Text(), nullable=True),
        sa.Column("melhoria", sa.Text(), nullable=True),
        sa.Column("melhoria_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("melhoria_por_nome", sa.Text(), nullable=True),
        sa.Column("melhoria_em", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{RESUMO}")),
        _fk(RESUMO, "tarefa_id", TAREFAS, "SET NULL"),
        _fk(RESUMO, "conta_id", "pricing_accounts", "SET NULL"),
        _fk(RESUMO, "segment_id", "segments", "SET NULL"),
        _fk(RESUMO, "melhoria_por", "users", "SET NULL"),
        sa.CheckConstraint(_in("modo", TIPOS_COBRANCA), name=op.f(f"ck_{RESUMO}_modo")),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_pricing_tarefas_resumo_executada",
        RESUMO,
        [sa.text("executada_em DESC")],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_pricing_tarefas_resumo_segmento_executada",
        RESUMO,
        ["segment_id", sa.text("executada_em DESC")],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_pricing_tarefas_resumo_sem_melhoria",
        RESUMO,
        [sa.text("executada_em DESC")],
        schema=SCHEMA,
        postgresql_where=sa.text("erro AND melhoria IS NULL"),
    )
    op.create_index("ix_pricing_tarefas_resumo_tarefa_id", RESUMO, ["tarefa_id"], schema=SCHEMA)
    op.create_index("ix_pricing_tarefas_resumo_conta_id", RESUMO, ["conta_id"], schema=SCHEMA)

    quem = liberar_aba(op.get_bind()) or "ninguém (só admins veem a Tabela de Preços)"
    print(f"[0542] Tabela de Preços › Tarefas liberada (só ver) para: {quem}")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.execute(
        f"UPDATE {SCHEMA}.users SET permissions = permissions - '{PERMISSAO}' "
        f"WHERE permissions ? '{PERMISSAO}'"
    )
    # Antes das tabelas (ver o topo): o código de antes não lê alerta deste tipo.
    op.execute(f"DELETE FROM {SCHEMA}.alerts WHERE type::text = '{ALERTA}'")
    op.drop_table(RESUMO, schema=SCHEMA)
    op.drop_table(TAREFAS, schema=SCHEMA)
