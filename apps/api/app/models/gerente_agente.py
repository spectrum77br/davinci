"""A senha de cada gerente do OpenBot na porta de leitura do DaVinci.

Eduardo, 14/12/2026: porta de leitura dos gerentes do OpenBot. Cada gerente (um agente do OpenBot,
no computador dele) lê as ocorrências dos robôs, os trabalhos que falharam, os alertas e o Gerente
(Tarefas e Resumo) das áreas DELE, e só lê.

Tabela própria de propósito: a senha de cérebro (`chamados_cerebros`) também é aceita em rotas de
chamado que escrevem, e o token antigo do faturador abre mais ainda. Esta senha abre
`/api/gerente-agente/*` (routers/gerente_agente.py), e nenhuma outra senha abre essa porta.

15/12/2026, Eduardo: "pode liberar ela toda". Com `api_toda`, a senha entra também nas rotas de
pessoa, como o usuário `user_id`, com aviso antes de cada gravação (services/gerente_api.py).
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class GerenteAgente(Base, TimestampMixin):
    """Uma senha da porta. Revogada não volta: cadastra-se outra, e o nome pode ser o mesmo."""

    __tablename__ = "gerente_agentes"
    # Um nome por gerente ativo, sem olhar maiúsculas. O revogado solta o nome: trocar a senha não
    # obriga a mudar o nome do gerente.
    __table_args__ = (
        Index(
            "uq_gerente_agentes_nome",
            text("lower(nome)"),
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # O nome do agente no OpenBot (aparece na lista do administrador e no /eu do agente).
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    # As áreas que ele lê (`services/gerente_porta.AREAS_DA_PORTA`): a lista é conferida na rota.
    areas: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    # A digital (sha256) da senha. A senha nasce no computador do agente e nunca passa por aqui.
    # Única na tabela inteira: a senha revogada não volta.
    token_hash: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    # A API inteira (o Gerentão), em vez de só ler as áreas.
    api_toda: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # O usuário com que ele aparece no DaVinci; só o de `api_toda` tem. Apagado o usuário, a senha
    # para de abrir a API.
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Carimbado no máximo 1x por minuto (não escreve a cada leitura do agente).
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
