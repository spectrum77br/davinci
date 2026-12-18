"""Financeiro fase 2: o cadastro Categoria financeira (M-1093)

Pedido do dono (17/12/2026, prévia 188 aprovada: "Pode enviar"). Cadastros › Financeiro ›
Categoria: a categoria financeira (o plano de contas). Ainda NÃO ligada à conta a pagar/receber
(isso é a fase 3).

ESTRUTURA (só aditiva):
- `financeiro_categorias` (nova): id, nome (obrigatório, até 100; único dentro do mesmo grupo sem
  diferenciar maiúscula), parent_id (o grupo = outra categoria sem grupo, um nível só, conferido
  na rota; FK RESTRICT: o grupo com categorias dentro não sai; nunca ela mesma), tipo ('despesa' |
  'receita' | 'fora_resultado', obrigatório), ativa (padrão sim), bling_id (texto, opcional,
  único), timestamps. O gatilho do Histórico já aqui (como a 0675).

DADOS: nenhum. A tabela nasce VAZIA; as 64 categorias do Bling e "Vendas em marketplace" entram
pela carga única com simulação (`scripts/financeiro_categorias_carga.py`, `--gravar` para gravar),
que espera o sim do dono.

Nenhuma tabela de hoje é tocada (nenhuma trava em tabela usada). `SET LOCAL lock_timeout` por
garantia: se estourar, nada mudou; é só rodar de novo.

DOWNGRADE: recusa (e nada muda) se houver categoria cadastrada (apagaria o que a carga ou o dono
gravou); vazia, apaga a tabela.

Revision ID: 0699_financeiro_categorias
Revises: 0688_nf_faturamento_recado
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0699_financeiro_categorias"
down_revision: str | None = "0688_nf_faturamento_recado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "financeiro_categorias"
# A "falta de grupo" no índice único do nome (o mesmo de models/financeiro_contas.SEM_GRUPO).
SEM_GRUPO = "00000000-0000-0000-0000-000000000000"


def _gatilho(tabela: str) -> str:
    return (
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{tabela}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column("ativa", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("bling_id", sa.Text(), nullable=True),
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
            "tipo IN ('despesa', 'receita', 'fora_resultado')",
            name=op.f("ck_financeiro_categorias_tipo_valido"),
        ),
        sa.CheckConstraint(
            "length(btrim(nome)) > 0", name=op.f("ck_financeiro_categorias_nome_preenchido")
        ),
        sa.CheckConstraint(
            "length(nome) <= 100", name=op.f("ck_financeiro_categorias_nome_tamanho")
        ),
        sa.CheckConstraint(
            "parent_id IS NULL OR parent_id <> id",
            name=op.f("ck_financeiro_categorias_grupo_outra"),
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            [f"{SCHEMA}.{TABELA}.id"],
            name=op.f("fk_financeiro_categorias_parent_id_financeiro_categorias"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financeiro_categorias")),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_financeiro_categorias_grupo_nome",
        TABELA,
        [sa.text(f"coalesce(parent_id, '{SEM_GRUPO}'::uuid)"), sa.text("lower(nome)")],
        unique=True,
        schema=SCHEMA,
    )
    op.create_index(
        "uq_financeiro_categorias_bling_id",
        TABELA,
        ["bling_id"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("bling_id IS NOT NULL"),
    )
    op.create_index("ix_financeiro_categorias_parent_id", TABELA, ["parent_id"], schema=SCHEMA)
    op.execute(_gatilho(TABELA))


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # Não apaga o que a carga ou o dono gravou: com categoria cadastrada, recusa e nada muda.
    n = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {SCHEMA}.{TABELA}")).scalar()  # noqa: S608 — nomes fixos
    if n:
        raise RuntimeError(
            f"{SCHEMA}.{TABELA} tem {n} categoria(s): o downgrade apagaria dado. Nada feito."
        )
    op.drop_table(TABELA, schema=SCHEMA)
