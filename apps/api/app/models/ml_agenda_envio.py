"""Agenda de envio das contas do Mercado Livre e o prazo que sai dela — migration 0536.

Dono, 30/11/2026: no Controle de estoque › Pedidos o "envio dd/mm hh:mm" dos pedidos ML de
agência (`xd_drop_off`) mostrava 23:59 — o `/shipments/{id}/sla` guardado uma vez só (quando
ainda estava "buffered", o ML diz só o DIA) e +1 dia de folga. A equipe seguia esse horário e
postava atrasada. O horário certo é a AGENDA DA CONTA no ML ("13:00h — Envie o que tiver
vendido até as 08:00h"): `GET /users/{seller_id}/shipping/schedule/{logistic_type}`.

Duas tabelas, as duas escritas pela MÁQUINA (fora do Histórico, `historico/sql.EXCLUIDAS`):

  • `ml_agenda_envio` — a última agenda BOA de cada conta, por tipo de logística e dia da
    semana: trabalha?, vendido até (`cutoff`), envie até (`from`), quando foi lida pela última
    vez e quando mudou. Lida a cada 15 min por um cron próprio (o robô de envio só lê o
    banco). Falha ao ler não apaga nada: vale a última boa.
  • `ml_prazo_agenda` — o prazo que o robô de envio calculou pela agenda, por pedido: o momento
    que contou (e de qual campo do ML veio), o SLA cru do ML, o prazo e o "vendido até / envie
    até" do dia do prazo. A tela usa para a dica do "envio dd/mm hh:mm"; serve também de trilha
    (SLA do ML × prazo pela agenda).

Valores fechados em TEXT com CHECK — nada de enum do Postgres.
"""

from datetime import datetime, time
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    Text,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# FIXOS na migration 0536 (o teste da migration compara o catálogo com o model).
CHECK_DIA = "dia_semana BETWEEN 0 AND 6"
CHECK_HORARIOS = "NOT trabalha OR (vendido_ate IS NOT NULL AND envie_ate IS NOT NULL)"
CHECK_CAMPO = (
    "referencia_campo IN ('liberacao_etiqueta', 'pronto_para_envio', 'pagamento', 'venda')"
)


class MlAgendaEnvio(Base):
    """Um dia da agenda de envio de UMA conta ML para UM tipo de logística."""

    __tablename__ = "ml_agenda_envio"
    __table_args__ = (
        UniqueConstraint("integration_id", "logistic_type", "dia_semana"),
        CheckConstraint(CHECK_DIA, name="dia_semana"),
        CheckConstraint(CHECK_HORARIOS, name="horarios"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Como o ML escreve: `xd_drop_off` (agência do ML), `drop_off` (Correios).
    logistic_type: Mapped[str] = mapped_column(Text, nullable=False)
    # 0 = segunda … 6 = domingo (o `date.weekday()` do Python).
    dia_semana: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    trabalha: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # `cutoff` do ML: o que foi vendido até esta hora sai no mesmo dia.
    vendido_ate: Mapped[time | None] = mapped_column(Time, nullable=True)
    # `from` do ML: a hora máxima de postar na agência ("envie até").
    envie_ate: Mapped[time | None] = mapped_column(Time, nullable=True)
    # A última leitura do ML que confirmou esta linha (igual ou nova).
    lida_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Quando os valores desta linha mudaram (ou nasceram).
    mudou_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MlPrazoAgenda(Base):
    """O prazo de UM pedido ML de agência calculado pela agenda da conta."""

    __tablename__ = "ml_prazo_agenda"
    __table_args__ = (
        CheckConstraint(CHECK_CAMPO, name="referencia_campo"),
        Index("ix_ml_prazo_agenda_integration_id", "integration_id"),
    )

    # O pedido do Bling (sem FK: `bling_orders` tem uma linha por item).
    bling_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="SET NULL"),
        nullable=True,
    )
    logistic_type: Mapped[str] = mapped_column(Text, nullable=False)
    # O momento que contou para o corte e de onde veio (ver services/ml_agenda_envio).
    referencia: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    referencia_campo: Mapped[str] = mapped_column(Text, nullable=False)
    # `/shipments/{id}/sla expected_date` como o ML deu (o dia dele é o piso do prazo).
    prazo_sla: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # O prazo pela agenda (= o `bling_orders.marketplace_ship_deadline` gravado junto).
    prazo: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # O "vendido até" e o "envie até" do dia do prazo (a dica da tela).
    vendido_ate: Mapped[time] = mapped_column(Time, nullable=False)
    envie_ate: Mapped[time] = mapped_column(Time, nullable=False)
    calculado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
