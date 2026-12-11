"""O que o Alterar e a lixeira do painel do pedido mudaram num item VENDIDO, guardado só no DaVinci
(migration 0616).

Pedido do Marco (11/12/2026): "alterar tem que alterar no DaVinci e mostrar que alterou, não tem
mais Bling". O espelho do pedido (`bling_orders`) é reescrito a cada leitura da conta de origem, e
a conta continua com o item como foi vendido: sem guardar a mudança, a leitura seguinte a
desfaria. Cada linha daqui é uma mudança, e `bling_orders.upsert_order` as refaz, na ordem em que
foram feitas, sobre o pedido lido toda vez que grava o espelho (services/pedido_ajustes_locais).

  * `trocar`: o item `codigo` passa a ser o `codigo_novo` (o número do produto, sem o armazém);
  * `tirar`: o item `codigo` sai e o valor dele vai para o `codigo_recebe`, que fica.

O item que o próprio DaVinci pôs no pedido (`pedido_item_local`) não passa por aqui.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Index, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PedidoAjusteLocal(Base):
    __tablename__ = "pedido_ajuste_local"
    __table_args__ = (Index("ix_pedido_ajuste_local_bling_id", "bling_id"),)

    # A ordem das mudanças do pedido é a do id.
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # O pedido no espelho (`bling_orders.bling_id`) e o número dele, para quem lê a tabela.
    bling_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    numero: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "trocar" | "tirar".
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    # O código do item como estava no pedido quando a mudança foi feita, em minúsculas.
    codigo: Mapped[str] = mapped_column(Text, nullable=False)
    # trocar: o código novo (só o número, sem o armazém) e a descrição do cadastro.
    codigo_novo: Mapped[str | None] = mapped_column(Text, nullable=True)
    descricao_nova: Mapped[str | None] = mapped_column(Text, nullable=True)
    # tirar: o código do item que fica com o valor.
    codigo_recebe: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Preenchido = a mudança deixou de valer: o espelho não a refaz mais.
    desfeito_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
