"""M-870 (14/12/2026, Prévia 155): o que o botão Financeiro da Estoque › Conferência já pagou.

Uma linha por ARMAZÉM (tag de envio) × PEDIDO conferido que entrou numa conta a pagar gerada pela
Conferência. Guardado por armazém × pedido, e não por dia, porque o dia de cada pedido na tabela da
Conferência muda com o período escolhido (o pedido conta no 1º dia do período em que valeu).

- `dia`: o dia em que o pedido contava no período pago (só para ler depois).
- `financeiro_conta_id`: a conta de Financeiro › Contas (uma por armazém em cada lançamento).
  Excluir a conta LIBERA os pedidos (resposta do dono): ON DELETE SET NULL, e a linha sem conta
  conta como NÃO paga (o lançamento seguinte a aproveita).
- `lancado_em`: quando a Conferência gerou o pagamento (a data das colunas Financeiro da
  Conferência e da Movimentação, M-871 e M-872).
"""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import Date, DateTime, ForeignKey, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ConferenciaPagamento(Base):
    __tablename__ = "conferencia_pagamentos"
    # O pedido primeiro: as leituras procuram pelos números de pedido do período.
    __table_args__ = (UniqueConstraint("pedido_numero", "tag"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    tag: Mapped[str] = mapped_column(Text, nullable=False)
    pedido_numero: Mapped[str] = mapped_column(Text, nullable=False)
    dia: Mapped[date] = mapped_column(Date, nullable=False)
    financeiro_conta_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_contas.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    lancado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
