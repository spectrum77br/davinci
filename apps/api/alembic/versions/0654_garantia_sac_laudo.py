"""Garantia no Atendimento: as colunas do laudo técnico no caso do SAC (M-896)

Prévia 162 (15/12/2026): a ficha da Garantia ganha a subaba Laudo. A pessoa escreve o que
encontrou no aparelho (o diagnóstico), o Agente do Atendimento redige o laudo como rascunho e a
pessoa confere, muda e salva. Aqui só entram as colunas; as rotas, a IA e a tela são as próximas.

ESTRUTURA (só aditiva, em `garantia_sac`, tudo NULL e sem default):
  - `laudo_diagnostico`: o que a pessoa encontrou no aparelho;
  - `laudo_tecnico`: o texto do laudo;
  - `laudo_status`: 'rascunho' ou 'salvo' (NULL = sem laudo), com checagem;
  - `laudo_gerado_em`, `laudo_gerado_por`, `laudo_modelo_ia` e `laudo_fonte`: quando, a pedido de
    quem, com que modelo e a partir de quê (hash) a IA redigiu;
  - `laudo_salvo_em` e `laudo_salvo_por`.
Nada retroativo: os casos de hoje ficam sem laudo. Pessoa apagada não leva o laudo embora (ON
DELETE SET NULL).

`SET LOCAL lock_timeout`: as chaves pedem uma trava curta em `users`; com ela presa, a migration
desiste em 5 s em vez de parar a API.

A API e os workers novos leem as colunas: a migration sobe ANTES deles. O código de antes não as
usa.

DOWNGRADE: tira a checagem, as 2 chaves e as 9 colunas (perde os laudos escritos).

Revision ID: 0654_garantia_sac_laudo
Revises: 0653_chamado_login_usos
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0654_garantia_sac_laudo"
down_revision: str | None = "0653_chamado_login_usos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "garantia_sac"
CK_STATUS = "ck_garantia_sac_laudo_status_valido"
FK_GERADO_POR = "fk_garantia_sac_laudo_gerado_por_users"
FK_SALVO_POR = "fk_garantia_sac_laudo_salvo_por_users"
COLUNAS = (
    ("laudo_diagnostico", sa.Text()),
    ("laudo_tecnico", sa.Text()),
    ("laudo_status", sa.Text()),
    ("laudo_gerado_em", sa.DateTime(timezone=True)),
    ("laudo_gerado_por", postgresql.UUID(as_uuid=True)),
    ("laudo_modelo_ia", sa.Text()),
    ("laudo_fonte", sa.Text()),
    ("laudo_salvo_em", sa.DateTime(timezone=True)),
    ("laudo_salvo_por", postgresql.UUID(as_uuid=True)),
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for nome, tipo in COLUNAS:
        op.add_column(TABELA, sa.Column(nome, tipo, nullable=True), schema=SCHEMA)
    op.execute(
        f'ALTER TABLE "{SCHEMA}".{TABELA} ADD CONSTRAINT {CK_STATUS} '
        "CHECK (laudo_status IS NULL OR laudo_status IN ('rascunho', 'salvo'))"
    )
    # Nomes finais (`op.f`), os mesmos que a convenção do model dá.
    for nome, coluna in ((FK_GERADO_POR, "laudo_gerado_por"), (FK_SALVO_POR, "laudo_salvo_por")):
        op.create_foreign_key(
            op.f(nome),
            TABELA,
            "users",
            [coluna],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
            ondelete="SET NULL",
        )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for nome in (FK_SALVO_POR, FK_GERADO_POR):
        op.drop_constraint(op.f(nome), TABELA, schema=SCHEMA, type_="foreignkey")
    op.execute(f'ALTER TABLE "{SCHEMA}".{TABELA} DROP CONSTRAINT IF EXISTS {CK_STATUS}')
    for nome, _tipo in reversed(COLUNAS):
        op.drop_column(TABELA, nome, schema=SCHEMA)
