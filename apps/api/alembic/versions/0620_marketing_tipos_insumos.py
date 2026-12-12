"""Cadastros › Marketing › Tipos e Insumos: as duas tabelas (M-788, Prévia 145, 11/12/2026)

Pedido do dono: "crie subabas insumos e tipo dentro de marketing"; "crie um cadastro de tipos:
domínio, servidor, ia"; "crie um cadastro de insumos com as colunas: tipo, nome, vencimento,
valor, obs". Insumos avisa o vencimento como a Contas › Pagar.

ESTRUTURA (só aditiva: duas tabelas novas; nada que existe muda):
- `marketing_tipos`: id, nome (obrigatório, até 60, único sem diferenciar maiúscula), timestamps.
  Nasce com Domínio, IA e Servidor.
- `marketing_insumos`: id, tipo_id (obrigatório; RESTRICT: o tipo em uso não sai), nome
  (obrigatório, pode repetir), vencimento (opcional), valor (Numeric(14,2), opcional; zero e
  negativo valem, como a Pagar), obs (até 2000), timestamps.
- O gatilho do Histórico nas duas, já aqui (como a 0607_financeiro_contas): grava o que uma
  pessoa (ou o Sistema, marcado) muda. Os 3 tipos daqui entram sem marca: não vão ao Histórico.

NÃO MUDA: Contas (Pagar/Receber/Gerente), o enum CadastroTipo, o centro de custo "Insumos", a tag
insumos do estoque, as tabelas de /api/marketing de hoje. As contas da Pagar NÃO são copiadas aqui
(M-790: roteiro à parte, que simula por padrão).

DOWNGRADE: recusa (e nada muda) se houver insumo cadastrado; vazio, apaga as duas tabelas (com os
Tipos).

ENCADEAMENTO: o `down_revision` é a cabeça do origin/main na hora de publicar (uma só).

Revision ID: 0620_marketing_tipos_insumos
Revises: 0623_import_lote_fornecedor_pagamento
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0620_marketing_tipos_insumos"
down_revision: str | None = "0623_import_lote_fornecedor_pagamento"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TIPOS = "marketing_tipos"
INSUMOS = "marketing_insumos"
# Os 3 tipos com que o cadastro nasce (o pedido do dono), em A–Z.
TIPOS_INICIAIS: tuple[str, ...] = ("Domínio", "IA", "Servidor")


def _timestamps() -> list[sa.Column]:
    return [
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
    ]


def _gatilho(tabela: str) -> str:
    return (
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{tabela}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def upgrade() -> None:
    tipos = op.create_table(
        TIPOS,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("nome", sa.Text(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "length(btrim(nome)) > 0", name=op.f("ck_marketing_tipos_nome_preenchido")
        ),
        sa.CheckConstraint("length(nome) <= 60", name=op.f("ck_marketing_tipos_nome_tamanho")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_marketing_tipos")),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_marketing_tipos_nome", TIPOS, [sa.text("lower(nome)")], unique=True, schema=SCHEMA
    )
    op.create_table(
        INSUMOS,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tipo_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("vencimento", sa.Date(), nullable=True),
        sa.Column("valor", sa.Numeric(14, 2), nullable=True),
        sa.Column("obs", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "length(btrim(nome)) > 0", name=op.f("ck_marketing_insumos_nome_preenchido")
        ),
        sa.CheckConstraint(
            "obs IS NULL OR length(obs) <= 2000", name=op.f("ck_marketing_insumos_obs_tamanho")
        ),
        sa.ForeignKeyConstraint(
            ["tipo_id"],
            [f"{SCHEMA}.{TIPOS}.id"],
            name=op.f("fk_marketing_insumos_tipo_id_marketing_tipos"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_marketing_insumos")),
        schema=SCHEMA,
    )
    op.create_index("ix_marketing_insumos_tipo_id", INSUMOS, ["tipo_id"], schema=SCHEMA)
    op.create_index("ix_marketing_insumos_vencimento", INSUMOS, ["vencimento"], schema=SCHEMA)
    op.bulk_insert(tipos, [{"nome": nome} for nome in TIPOS_INICIAIS])
    for tabela in (TIPOS, INSUMOS):
        op.execute(_gatilho(tabela))


def downgrade() -> None:
    # Não apaga dado: com insumo cadastrado (ex.: depois da M-790, que tirou as contas da Pagar),
    # o downgrade recusa e nada muda.
    n = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {SCHEMA}.{INSUMOS}")).scalar()  # noqa: S608 — nomes fixos
    if n:
        raise RuntimeError(
            f"{SCHEMA}.{INSUMOS} tem {n} insumo(s): o downgrade apagaria dado. Nada feito."
        )
    op.drop_table(INSUMOS, schema=SCHEMA)
    op.drop_table(TIPOS, schema=SCHEMA)
