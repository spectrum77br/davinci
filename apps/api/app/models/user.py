from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.enums import UserRole, UserStatus

# O login de mentira do usuário de um gerente do OpenBot (services/gerente_api.py, 15/12/2026).
LOGIN_DE_GERENTE = "gerente:"


class User(Base, TimestampMixin):
    __tablename__ = "users"
    # A pessoa entra pelo nome (M-950): sem repetir, sem diferenciar maiúscula nem o espaço das
    # pontas. Quem está sem nome não conta.
    __table_args__ = (
        Index(
            "uq_users_nome",
            text("lower(btrim(name))"),
            unique=True,
            postgresql_where=text("btrim(name) <> ''"),
        ),
    )

    @property
    def e_gerente_openbot(self) -> bool:
        """É a IA do Gerentão, e não uma pessoa: administrador, menos no que é só do Eduardo."""
        return (self.open_id or "").startswith(LOGIN_DE_GERENTE)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    open_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    # A identidade de quem entra por código e das listas de liberação. NULL (nunca '') = pessoa
    # incluída só com o nome: o open_id dela é "usuario:<uuid>" (M-950).
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    role: Mapped[UserRole] = mapped_column(
        Enum(
            UserRole,
            name="user_role",
            schema=None,
            create_type=False,
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=UserRole.USER,
        server_default=text("'user'"),
    )
    status: Mapped[UserStatus] = mapped_column(
        Enum(
            UserStatus,
            name="user_status",
            schema=None,
            create_type=False,
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=UserStatus.PENDING,
        server_default=text("'pending'"),
    )

    # bcrypt hash da senha (SHA-256 pre-hash). Null = sem senha definida;
    # o usuário entra pelo OTP até um admin definir uma senha. Nunca
    # guarda a senha em claro. Ver app/security/password.py.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 16/12/2026 (Eduardo: "vai aparecer uma telinha para todos os nossos usuarios para trocar a
    # senha"): a senha é a de antes da regra dos 4 números, e o site pede a nova ao abrir. A 0671
    # marcou quem já tinha senha; a senha nova, da pessoa ou do administrador, desmarca.
    pedir_senha_nova: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    tuta: Mapped[str | None] = mapped_column(String(255), nullable=True)
    upseller: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bling_login: Mapped[str | None] = mapped_column(String(255), nullable=True)
    adspower: Mapped[str | None] = mapped_column(String(255), nullable=True)
    duoke: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Threema ID (8 caracteres) da pessoa, usado para enviar mensagens.
    threema: Mapped[str | None] = mapped_column(String(255), nullable=True)

    permissions: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # As colunas das tabelas fechadas pelos grupos da pessoa (09/12/2026, migration 0593): o
    # RESULTADO, regravado junto com `permissions` (services/acesso_grupos). NULL = nada fechado.
    colunas_grupo: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # As tags de ENVIO da pessoa (multi; M-949, 15/12/2026): as do cadastro
    # Tag de envio, sem o ponto (cd, ci, dv, pi, ra, sp). When non-empty AND
    # role != admin, this user is locked to /controle-estoque and sees the
    # union of the codes those tags open: services/sku_tags.tags_da_pessoa.
    stock_tags: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    # A antiga Trava de vídeo (migration 0294). Saiu em 16/12/2026 (M-949, 0669):
    # ninguém lê nem grava; a coluna ficou, vazia.
    video_trava_tags: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    # Códigos internos de acesso às lojas (multi). Preservam o escopo
    # individual existente; o vínculo vive em StoreInfo.sales_team.
    sales_teams: Mapped[list[int] | None] = mapped_column(JSONB, nullable=True)

    # Organização comercial, independente dos códigos de acesso acima: o
    # `numero` do cadastro de equipes (0659, M-921). `use_alter`: equipes
    # também aponta para cá (criado_por), e a ordem das tabelas precisa disto.
    commercial_team: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("equipes.numero", ondelete="RESTRICT", use_alter=True),
        nullable=True,
    )

    # Equipes de Marketing (multi). Lista de NOMES livres de equipe —
    # espelha sales_teams trocando ints por strings. Usuário não-admin
    # com ≥1 equipe só enxerga linhas de Criativos da(s) equipe(s) dele.
    marketing_teams: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
