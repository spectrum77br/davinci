"""Reembolsos (Prévia 142, 11/12/2026): o sistema novo que troca a tela PÓS-VENDA › Reembolso.

M-746 (Parte A): `reembolso_tipos` é o cadastro de Cadastros › Pedidos › Reembolso — os 5 tipos do
dono (Cliente, Extraviado, Logística, Manutenção, Sucata), a fonte do campo "Tipo do reembolso" e
do filtro Tipo de reembolso da subaba Pedidos › Reembolsos.
"""

from uuid import UUID, uuid4

from sqlalchemy import Index, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

# Os 5 do dono, em A–Z (a carga da migration 0614).
TIPOS_INICIAIS = ("Cliente", "Extraviado", "Logística", "Manutenção", "Sucata")


class ReembolsoTipo(Base, TimestampMixin):
    __tablename__ = "reembolso_tipos"
    __table_args__ = (Index("uq_reembolso_tipos_nome", text("lower(nome)"), unique=True),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    nome: Mapped[str] = mapped_column(Text)
