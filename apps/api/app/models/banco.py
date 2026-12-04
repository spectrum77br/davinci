"""Cadastros › Banco: banco, agência e conta de uma empresa cadastrada (M-438, migration 0562).

As contas (`store_info.banco_id`) e as cotas do Consórcio (`financeiro_consorcio.banco_id`) apontam
para cá. Sem relationship() de propósito: com ela, apagar pelo ORM limparia as ligações em vez de o
RESTRICT recusar.
"""

from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Banco(Base, TimestampMixin):
    __tablename__ = "bancos"
    __table_args__ = (
        Index(
            "uq_bancos_empresa_banco_agencia_conta",
            "company_id",
            text("lower(btrim(banco))"),
            text("lower(btrim(agencia))"),
            text("lower(btrim(conta))"),
            unique=True,
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    company_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    banco: Mapped[str] = mapped_column(Text, nullable=False)
    agencia: Mapped[str] = mapped_column(Text, nullable=False)
    conta: Mapped[str] = mapped_column(Text, nullable=False)
