"""ml_agenda_envio + ml_prazo_agenda — a agenda de envio das contas ML e o prazo que sai dela

Dono, 30/11/2026: no Controle de estoque › Pedidos o "envio dd/mm hh:mm" dos pedidos ML de
agência (`xd_drop_off`) mostrava 23:59 — o `/shipments/{id}/sla` lido uma vez só (quando o
envio ainda estava "buffered" e o ML dava só o DIA) e +1 dia. A equipe seguia e postava
atrasada. O horário certo é a agenda da conta no ML (`GET /users/{id}/shipping/schedule/
{logistic_type}`: `cutoff` = vendido até, `from` = envie até). Ver services/ml_agenda_envio.

ESTRUTURA (só aditiva: duas tabelas novas, nenhuma existente é tocada; nada a migrar — as duas
nascem vazias e o robô de envio as preenche no primeiro minuto):

- `ml_agenda_envio`: um dia da agenda de UMA conta para UM tipo de logística — `id` (uuid),
  `integration_id` (FK integrations, CASCADE), `logistic_type`, `dia_semana` (0 = segunda …
  6 = domingo, CHECK), `trabalha`, `vendido_ate`/`envie_ate` (time; CHECK: dia de trabalho tem
  os dois), `lida_em` (a última leitura que confirmou a linha), `mudou_em` (default now()).
  UNIQUE (integration_id, logistic_type, dia_semana).
- `ml_prazo_agenda`: o prazo de UM pedido de agência calculado pela agenda — `bling_id` (PK, sem
  FK: `bling_orders` tem uma linha por item), `integration_id` (FK, SET NULL; índice),
  `logistic_type`, `referencia` + `referencia_campo` (o momento que contou e de qual campo do
  ML veio; CHECK), `prazo_sla` (o SLA cru do ML), `prazo`, `vendido_ate`/`envie_ate` do dia do
  prazo e `calculado_em` (default now()).

As duas FORA do Histórico (`historico/sql.EXCLUIDAS`): escritas pela máquina.

DOWNGRADE: apaga as duas tabelas (o código antigo não as conhece: o prazo volta a ser o SLA; a
agenda e os prazos calculados se perdem e voltam na leitura seguinte quando subir de novo).

`SET LOCAL lock_timeout` como na 0532…0535: as tabelas são novas, mas a FK trava `integrations`
por um instante.

Revision ID: 0536_ml_agenda_envio
Revises: 0535_pedido_cep_loja
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0536_ml_agenda_envio"
down_revision: str | None = "0535_pedido_cep_loja"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
AGENDA = "ml_agenda_envio"
PRAZO = "ml_prazo_agenda"
# FIXOS (não importa o model vivo): models/ml_agenda_envio.CHECK_*
CHECK_DIA = "dia_semana BETWEEN 0 AND 6"
CHECK_HORARIOS = "NOT trabalha OR (vendido_ate IS NOT NULL AND envie_ate IS NOT NULL)"
CHECK_CAMPO = (
    "referencia_campo IN ('liberacao_etiqueta', 'pronto_para_envio', 'pagamento', 'venda')"
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        AGENDA,
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("integration_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("logistic_type", sa.Text(), nullable=False),
        sa.Column("dia_semana", sa.SmallInteger(), nullable=False),
        sa.Column("trabalha", sa.Boolean(), nullable=False),
        sa.Column("vendido_ate", sa.Time(), nullable=True),
        sa.Column("envie_ate", sa.Time(), nullable=True),
        sa.Column("lida_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "mudou_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{AGENDA}")),
        sa.ForeignKeyConstraint(
            ["integration_id"],
            [f"{SCHEMA}.integrations.id"],
            name=op.f(f"fk_{AGENDA}_integration_id_integrations"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "integration_id",
            "logistic_type",
            "dia_semana",
            name=op.f(f"uq_{AGENDA}_integration_id_logistic_type_dia_semana"),
        ),
        sa.CheckConstraint(CHECK_DIA, name=op.f(f"ck_{AGENDA}_dia_semana")),
        sa.CheckConstraint(CHECK_HORARIOS, name=op.f(f"ck_{AGENDA}_horarios")),
        schema=SCHEMA,
    )
    op.create_table(
        PRAZO,
        sa.Column("bling_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("integration_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("logistic_type", sa.Text(), nullable=False),
        sa.Column("referencia", sa.DateTime(timezone=True), nullable=False),
        sa.Column("referencia_campo", sa.Text(), nullable=False),
        sa.Column("prazo_sla", sa.DateTime(timezone=True), nullable=True),
        sa.Column("prazo", sa.DateTime(timezone=True), nullable=False),
        sa.Column("vendido_ate", sa.Time(), nullable=False),
        sa.Column("envie_ate", sa.Time(), nullable=False),
        sa.Column(
            "calculado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("bling_id", name=op.f(f"pk_{PRAZO}")),
        sa.ForeignKeyConstraint(
            ["integration_id"],
            [f"{SCHEMA}.integrations.id"],
            name=op.f(f"fk_{PRAZO}_integration_id_integrations"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(CHECK_CAMPO, name=op.f(f"ck_{PRAZO}_referencia_campo")),
        schema=SCHEMA,
    )
    op.create_index(
        op.f(f"ix_{PRAZO}_integration_id"), PRAZO, ["integration_id"], schema=SCHEMA
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.execute(f'DROP TABLE IF EXISTS "{SCHEMA}".{PRAZO}')
    op.execute(f'DROP TABLE IF EXISTS "{SCHEMA}".{AGENDA}')
