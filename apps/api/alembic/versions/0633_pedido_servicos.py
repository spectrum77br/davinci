"""Cadastros › Pedidos › Serviços: a tabela (M-832, parte A de 8 de "Devolução vai para Pedidos")

Pedido do dono (prévia aprovada em 13/12/2026): o cadastro dos serviços de manutenção, com Nome e
Valor máximo. "Só serviços daqui podem ser escolhidos na Manutenção e no chamado; o valor lançado
não passa do máximo."

ESTRUTURA (só aditiva: uma tabela nova; nada que existe muda):
- `pedido_servicos`: id, nome (obrigatório, até 120, único sem diferenciar maiúscula),
  valor_maximo (Numeric(14,2), obrigatório, > 0 e até 99.999.999,99), timestamps.
- Começa VAZIA (os serviços da foto eram exemplo): nenhuma carga.
- O gatilho do Histórico, já aqui (como a 0620_marketing_tipos_insumos).

NÃO MUDA: reembolso_tipos (a aba Reembolso sai da tela, a tabela e o GET /api/reembolso-tipos
ficam: reembolsos.tipo_id aponta para ela), devolutions (o serviço já lançado é texto).

DOWNGRADE: recusa (e nada muda) se houver serviço cadastrado; vazia, apaga a tabela.

ENCADEAMENTO: o `down_revision` é a cabeça do origin/main na hora de publicar (uma só).

Revision ID: 0633_pedido_servicos
Revises: 0639_atendimento_dados_novos
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0633_pedido_servicos"
down_revision: str | None = "0639_atendimento_dados_novos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "pedido_servicos"


def upgrade() -> None:
    op.create_table(
        TABELA,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("valor_maximo", sa.Numeric(14, 2), nullable=False),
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
            "length(btrim(nome)) > 0", name=op.f("ck_pedido_servicos_nome_preenchido")
        ),
        sa.CheckConstraint("length(nome) <= 120", name=op.f("ck_pedido_servicos_nome_tamanho")),
        sa.CheckConstraint(
            "valor_maximo > 0 AND valor_maximo <= 99999999.99",
            name=op.f("ck_pedido_servicos_valor_maximo_faixa"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pedido_servicos")),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_pedido_servicos_nome", TABELA, [sa.text("lower(nome)")], unique=True, schema=SCHEMA
    )
    op.execute(
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{TABELA}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def downgrade() -> None:
    # Não apaga dado: com serviço cadastrado, o downgrade recusa e nada muda.
    n = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {SCHEMA}.{TABELA}")).scalar()  # noqa: S608 — nomes fixos
    if n:
        raise RuntimeError(
            f"{SCHEMA}.{TABELA} tem {n} serviço(s): o downgrade apagaria dado. Nada feito."
        )
    op.drop_table(TABELA, schema=SCHEMA)
