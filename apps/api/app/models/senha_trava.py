"""A trava das tentativas de senha, uma linha por pessoa (M-948, 15/12/2026).

No banco, e não no Redis, para valer depois de reiniciar. Quem lê e escreve é só
`services/senha_trava.py`, sempre com a linha presa (FOR UPDATE): dois erros ao mesmo tempo contam
dois. Fica fora do Histórico (historico/sql.EXCLUIDAS): é escrita pela máquina a cada tentativa, e a
senha nova posta pelo administrador já aparece lá pela própria pessoa (`users`).
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SenhaTrava(Base):
    __tablename__ = "senha_travas"

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Erros desde o último acerto ou desde o último bloqueio de 15 minutos.
    erros_seguidos: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # A hora de cada erro das últimas 24 horas (os mais velhos saem a cada tentativa).
    erros_em: Mapped[list[datetime]] = mapped_column(
        ARRAY(DateTime(timezone=True)), nullable=False, default=list, server_default=text("'{}'")
    )
    bloqueado_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Preenchido = não entra com senha até um administrador pôr uma nova.
    travado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
