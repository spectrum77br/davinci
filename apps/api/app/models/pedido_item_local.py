"""O item que o DaVinci pôs no pedido e que a conta de origem não conhece (migration 0613).

Pedido do Marco (11/12/2026): "alterar tem que alterar no DaVinci e mostrar que alterou, não tem
mais Bling". O espelho do pedido (`bling_orders`) é reescrito a cada leitura da conta de origem;
o item que só existe aqui ficaria de fora na leitura seguinte. Esta tabela guarda o item, e
`bling_orders.upsert_order` o põe no fim do pedido toda vez que grava o espelho
(services/pedido_itens_locais). O Estoque reserva e dá baixa pelo espelho, a planilha da NF e a
separação leem dele: é pelo espelho que o item vale.

Primeiro uso: o brinde do pedido não pago (services/atendimento/brinde).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PedidoItemLocal(Base):
    __tablename__ = "pedido_item_local"
    __table_args__ = (
        # Um código por origem em cada pedido, entre os que valem.
        Index(
            "uq_pedido_item_local_vivo",
            "bling_id",
            "origem",
            "item_codigo",
            unique=True,
            postgresql_where=text("removido_em IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # O pedido no espelho (`bling_orders.bling_id`) e o número dele, para quem lê a tabela.
    bling_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    numero: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O código como vai ao espelho, em minúsculas: só o número (a019), sem o armazém, que a
    # reserva do Estoque escolhe. O brinde de antes de 11/12/2026 foi escrito com ele (a019.ci).
    item_codigo: Mapped[str] = mapped_column(Text, nullable=False)
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    unidade: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # O id do produto no cadastro (products.bling_product_id), quando houver: a categoria da linha.
    produto_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Quem pôs: "atendimento_brinde".
    origem: Mapped[str] = mapped_column(Text, nullable=False)
    # A decisão da Margem com que a linha nasce no espelho ("Aprovado" no brinde): a linha que o
    # espelho recriar volta com ela.
    pino: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Quem assina essa decisão (`bling_orders.aprovado_por`); vazio = o sistema.
    pino_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Preenchido = o item saiu do pedido: o espelho deixa de levá-lo na gravação seguinte.
    removido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
