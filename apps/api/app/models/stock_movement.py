"""StockMovement — append-only journal of Bling estoque webhook events.

One row per webhook. `operacao` ("E" entrada / "S" saida) and `quantidade`
come straight from the payload, so we don't have to compute a stock-diff
on the fly. A observação do Controle de Estoque sem entrada no dia vira um
movimento de quantidade 0 com a obs (POST /api/estoque/sku-obs).
"""
from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, Integer, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class StockMovement(Base, TimestampMixin):
    __tablename__ = "stock_movements"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    bling_product_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    sku: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 'E' (entrada) or 'S' (saida) — stored as 1-char text since Bling
    # only emits these two; an enum would buy nothing.
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
