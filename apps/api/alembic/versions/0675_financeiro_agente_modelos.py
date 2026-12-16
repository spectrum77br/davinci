"""Cadastros › Financeiro › Cliente modelo e Fornecedor modelo (M-971, Prévia 171, 16/12/2026)

Pedido do dono: Cadastros › Financeiro ganha dois cadastros novos, "Cliente modelo" e "Fornecedor
modelo", e cada Cliente e cada Fornecedor ganha o seu modelo.

ESTRUTURA (só aditiva):
- `financeiro_agente_modelos` (nova): id, papel ('cliente' | 'fornecedor'), nome (obrigatório, até
  60, único no papel sem diferenciar maiúscula), timestamps. Nasce VAZIA: o dono cadastra os nomes.
  O gatilho do Histórico já aqui (como a 0620).
- `financeiro_agentes.modelo_id` (nova, uuid, vazia): FK para a tabela nova, ON DELETE RESTRICT (o
  modelo em uso não sai), com índice (a contagem de quem usa e a própria FK no apagar). Todos os
  cadastros de hoje ficam sem modelo ("—" na tela). O gatilho do Histórico de `financeiro_agentes`
  (0606) continua o mesmo e passa a gravar a coluna nova quando ela mudar.

NÃO MUDA nenhum dado: nenhum UPDATE, nenhum DELETE, nenhuma linha nova.

TRAVA: o ADD COLUMN sem valor padrão e a FK pegam a trava de `financeiro_agentes` por um instante
(a tabela tem poucas centenas de linhas). `SET LOCAL lock_timeout`: com a tabela presa por alguém, a
migração desiste em 5 s em vez de deixar a tela esperando.

DOWNGRADE: recusa (e nada muda) se houver modelo cadastrado (apagaria o que o dono digitou); vazia,
tira a coluna (com a FK e o índice) e apaga a tabela.

Revision ID: 0675_financeiro_agente_modelos
Revises: 0674_historico_primeira_alteracao
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0675_financeiro_agente_modelos"
down_revision: str | None = "0674_historico_primeira_alteracao"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
MODELOS = "financeiro_agente_modelos"
AGENTES = "financeiro_agentes"


def _gatilho(tabela: str) -> str:
    return (
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{tabela}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        MODELOS,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("papel", sa.Text(), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "papel IN ('fornecedor', 'cliente')",
            name=op.f("ck_financeiro_agente_modelos_papel_valido"),
        ),
        sa.CheckConstraint(
            "length(btrim(nome)) > 0", name=op.f("ck_financeiro_agente_modelos_nome_preenchido")
        ),
        sa.CheckConstraint(
            "length(nome) <= 60", name=op.f("ck_financeiro_agente_modelos_nome_tamanho")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financeiro_agente_modelos")),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_financeiro_agente_modelos_papel_nome",
        MODELOS,
        ["papel", sa.text("lower(nome)")],
        unique=True,
        schema=SCHEMA,
    )
    op.execute(_gatilho(MODELOS))

    op.add_column(
        AGENTES,
        sa.Column("modelo_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_foreign_key(
        op.f("fk_financeiro_agentes_modelo_id_financeiro_agente_modelos"),
        AGENTES,
        MODELOS,
        ["modelo_id"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="RESTRICT",
    )
    op.create_index("ix_financeiro_agentes_modelo_id", AGENTES, ["modelo_id"], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # Não apaga o que o dono digitou: com modelo cadastrado, recusa e nada muda.
    n = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {SCHEMA}.{MODELOS}")).scalar()  # noqa: S608 — nomes fixos
    if n:
        raise RuntimeError(
            f"{SCHEMA}.{MODELOS} tem {n} modelo(s): o downgrade apagaria dado. Nada feito."
        )
    # A coluna sai com a FK e o índice dela.
    op.drop_column(AGENTES, "modelo_id", schema=SCHEMA)
    op.drop_table(MODELOS, schema=SCHEMA)
