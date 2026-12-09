"""Cadastros › Usuários grupos (08/12/2026, migration 0592): as permissões por GRUPO.

Pedido do Marco (08/12/2026): as permissões saem das caixinhas por pessoa (Configurações ›
Usuários) e passam a ser de grupos ("Vendas", "Estoque"…): a pessoa entra em um ou mais grupos
e abre o que a soma deles libera. O administrador segue com acesso total, sem grupo.

- `acesso_grupos`: o grupo, com o nome (único, sem diferenciar maiúsculas) e as telas que ele
  libera em `permissoes` (o mesmo formato de `users.permissions`: {tela: {view, edit, delete}},
  só as telas ligadas).
- `acesso_grupo_membros`: quem está em cada grupo.

- `acesso_grupos.colunas` (09/12/2026, migration 0593): as colunas das tabelas que o grupo
  desliga e as tabelas em que ele tira o Layout; o resultado por pessoa fica em
  `users.colunas_grupo` (services/acesso_colunas).

O que cada rota confere continua sendo `users.permissions`: ela vira o RESULTADO da soma dos
grupos da pessoa, regravada quando o grupo ou os grupos da pessoa mudam
(services/acesso_grupos). Quem não entrou em nenhum grupo fica com o que já tinha.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

# FIXOS: a migration 0592 escreve os mesmos (o teste confere).
NOME_MAX = 60
DESCRICAO_MAX = 200


class AcessoGrupo(Base, TimestampMixin):
    __tablename__ = "acesso_grupos"
    __table_args__ = (Index("uq_acesso_grupos_nome", text("lower(nome)"), unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nome: Mapped[str] = mapped_column(String(NOME_MAX), nullable=False)
    descricao: Mapped[str] = mapped_column(
        String(DESCRICAO_MAX), nullable=False, default="", server_default=""
    )
    permissoes: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # As colunas das tabelas (09/12/2026, migration 0593): só o que foge do padrão, por tabela —
    # {"contas": {"ocultas": ["password"], "sem_layout": true}} (services/acesso_colunas).
    colunas: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


class AcessoGrupoMembro(Base):
    __tablename__ = "acesso_grupo_membros"

    grupo_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("acesso_grupos.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
