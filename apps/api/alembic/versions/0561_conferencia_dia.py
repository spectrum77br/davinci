"""Conferência: TikTok no banco, grupo da conta sem lista fixa e o histórico por dia

Pedido M-433 (04/12/2026). Nenhuma linha é criada, mudada ou apagada: contas, rodadas e relatórios
ficam como estão, e o código de hoje roda igual.

ESTRUTURA:
  • `plataforma` da conta e da execução passa a aceitar 'tiktok' (a coleta e o saldo não têm a
    coluna, e `marketing_accounts.platform` nunca teve restrição);
  • `grupo` da conta passa a aceitar, além de 'mala' e 'celular', o id de um centro de custo. Qual
    id vale, o código confere (services/conferencia_shopee/centros.py): centro novo não pede
    migration;
  • `conferencia_dia`, vazia: uma linha por plataforma × conta × dia × centro × canal. A chave são
    as cinco, nenhuma NULL. Centro = id da raiz em Segmentos, '0' (número só da conta) ou '-1'
    (venda fora dos centros).

Sobe antes do código novo. `SET LOCAL lock_timeout`: a conta e a execução são lidas pela tela e
pelos robôs. Se estourar, nada mudou: é só rodar de novo.

DOWNGRADE: para e avisa se houver linha do TikTok ou de centro novo. Sem elas, apaga o histórico
por dia e volta as restrições.

Revision ID: 0561_conferencia_dia
Revises: 0560_flex_pedido_tag
Create Date: 2026-12-04
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0561_conferencia_dia"
down_revision: str | None = "0560_flex_pedido_tag"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

CONTA = "conferencia_shopee_conta"
EXECUCAO = "conferencia_shopee_execucao"
DIA = "conferencia_dia"
# FIXOS (não importam o modelo vivo).
PLATAFORMAS = "plataforma IN ('shopee', 'ml', 'amazon', 'tiktok')"
PLATAFORMAS_ANTES = "plataforma IN ('shopee', 'ml', 'amazon')"
GRUPOS_ANTES = "grupo IN ('mala', 'celular')"
E_ID = "~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'"
CENTROS = f"centro IN ('0', '-1') OR centro {E_ID}"
CANAIS = "canal IN ('afiliados', 'ads', 'periodo')"


def _trocar_check(tabela: str, nome: str, condicao: str) -> None:
    op.drop_constraint(op.f(f"ck_{tabela}_{nome}"), tabela, schema=SCHEMA)
    op.create_check_constraint(op.f(f"ck_{tabela}_{nome}"), tabela, condicao, schema=SCHEMA)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _trocar_check(CONTA, "plataforma", PLATAFORMAS)
    _trocar_check(EXECUCAO, "plataforma", PLATAFORMAS)
    _trocar_check(CONTA, "grupo", f"{GRUPOS_ANTES} OR grupo {E_ID}")
    op.create_table(
        DIA,
        sa.Column("plataforma", sa.Text(), nullable=False),
        sa.Column("conta_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("dia", sa.Date(), nullable=False),
        sa.Column("centro", sa.Text(), nullable=False),
        sa.Column("canal", sa.Text(), nullable=False),
        sa.Column("vendas", sa.Numeric(14, 2), nullable=True),
        sa.Column("impressoes", sa.BigInteger(), nullable=True),
        sa.Column("cliques", sa.BigInteger(), nullable=True),
        sa.Column("pedidos", sa.BigInteger(), nullable=True),
        sa.Column("unidades", sa.BigInteger(), nullable=True),
        sa.Column("investimento", sa.Numeric(14, 2), nullable=True),
        sa.Column("lido_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fonte", sa.Text(), nullable=False),
        # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
        sa.PrimaryKeyConstraint(
            "plataforma", "conta_id", "dia", "centro", "canal", name=op.f(f"pk_{DIA}")
        ),
        sa.ForeignKeyConstraint(
            ["conta_id"],
            [f"{SCHEMA}.{CONTA}.id"],
            name="fk_conferencia_dia_conta",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(PLATAFORMAS, name=op.f(f"ck_{DIA}_plataforma")),
        sa.CheckConstraint(CENTROS, name=op.f(f"ck_{DIA}_centro")),
        sa.CheckConstraint(CANAIS, name=op.f(f"ck_{DIA}_canal")),
        schema=SCHEMA,
    )
    op.create_index(op.f(f"ix_{DIA}_plataforma_dia"), DIA, ["plataforma", "dia"], schema=SCHEMA)


def _impede_a_volta(bind) -> list[str]:
    """O que a volta perderia: as linhas do TikTok e as de centro novo (nem mala|celular na conta,
    nem um dos três centros fixos no histórico)."""
    s = SCHEMA
    consultas = {
        "conta do TikTok": f"SELECT count(*) FROM {s}.{CONTA} WHERE plataforma = 'tiktok'",
        "rodada do TikTok": f"SELECT count(*) FROM {s}.{EXECUCAO} WHERE plataforma = 'tiktok'",
        "conta de Ads do TikTok": (
            f"SELECT count(*) FROM {s}.marketing_accounts WHERE platform = 'tiktok'"
        ),
        "dia do TikTok no histórico": f"SELECT count(*) FROM {s}.{DIA} WHERE plataforma = 'tiktok'",
        "conta com centro de custo novo": (
            f"SELECT count(*) FROM {s}.{CONTA} WHERE NOT ({GRUPOS_ANTES})"
        ),
        "dia de centro de custo novo no histórico": (
            f"SELECT count(*) FROM {s}.{DIA} WHERE centro NOT IN ('0', '-1') AND NOT EXISTS ("
            f"SELECT 1 FROM {s}.centros_custo c WHERE c.fixo AND c.segment_id::text = centro)"
        ),
    }
    achados = {nome: bind.execute(sa.text(sql)).scalar_one() for nome, sql in consultas.items()}
    return [f"{nome}: {n}" for nome, n in achados.items() if n]


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    if achados := _impede_a_volta(op.get_bind()):
        raise RuntimeError(
            "A 0561 não desce: há linhas que a versão de antes não aceita ("
            + "; ".join(achados)
            + "). Nada foi mudado. Confira com o dono o que fazer com elas antes de voltar."
        )
    op.drop_table(DIA, schema=SCHEMA)
    _trocar_check(CONTA, "grupo", GRUPOS_ANTES)
    _trocar_check(EXECUCAO, "plataforma", PLATAFORMAS_ANTES)
    _trocar_check(CONTA, "plataforma", PLATAFORMAS_ANTES)
