"""Celulares de prontidão (0597, 09/12/2026): o celular da empresa que fica na
casa do titular, aberto pelo DaVinci (Admin › Celulares). Ver app/celulares.

O `id` decide as portas do túnel (15900+id para a tela, 16900+id para o
controle), por isso fica entre 1 e 999 e nunca é reaproveitado: celular que
sai é desativado, não apagado.
"""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Identity,
    Integer,
    LargeBinary,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Celular(Base):
    __tablename__ = "celulares"
    __table_args__ = (CheckConstraint("id BETWEEN 1 AND 999", name="id_faixa"),)

    id: Mapped[int] = mapped_column(Integer, Identity(start=1), primary_key=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    titular: Mapped[str] = mapped_column(Text, nullable=False)
    lojas: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "ssh-ed25519 AAAA…" sem comentário (a api normaliza). Vazia = celular
    # ainda não preparado: fica fora do authorized_keys.
    chave_publica: Mapped[str | None] = mapped_column(Text, nullable=True, unique=True)
    # Cifrada (security/cipher.encrypt_bytes). O Histórico mascara os *_enc. A chave de
    # acesso do droidVNC-NG fica só no celular (o DaVinci não a usa).
    senha_vnc_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # Última vez que o controle do celular respondeu (a lista grava, no máximo 1×/min).
    ultimo_sinal_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Avisos da vigia do túnel ("chave usada em dois lugares") até esta hora já foram conferidos.
    alerta_liberado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
