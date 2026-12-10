"""O armazém de onde sai o item do pedido que chegou sem o armazém no código (migration 0602).

A reserva do Estoque (ERP) escolhe; o worker copia a escolha para cá a cada minuto
(services/pedido_armazem). Só o DaVinci lê: separação, etiqueta e cerca por equipe.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, SmallInteger, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PedidoItemArmazem(Base):
    __tablename__ = "pedido_item_armazem"

    bling_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    # O código do item como veio no pedido, sem espaços em volta e em minúsculas (dg019+a001).
    item_codigo: Mapped[str] = mapped_column(Text, primary_key=True)
    # O armazém da lista de Cadastros › Tag de envio, com o ponto (".sp").
    armazem: Mapped[str] = mapped_column(Text, nullable=False)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PedidoItemArmazemLeitura(Base):
    """Uma linha: até onde o livro da reserva já foi lido (o `ate` que o ERP devolve)."""

    __tablename__ = "pedido_item_armazem_leitura"
    __table_args__ = (CheckConstraint("id = 1", name="uma_linha"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    ate: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=text("''"))
    lida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
