from datetime import time
from typing import Literal, get_args
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, Text, Time, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

# Tema de cada usuário (M-235, 02/12/2026): a cor (6, em ordem alfabética, como o menu da
# engrenagem) e o "Tema do menu" (Dia/Noite: Noite escurece só o menu lateral e a barra de
# cima — M-236). Todos começam em Azul e Dia. Os ids são os de `[data-tema="id"]` no
# globals.css e do cookie `davinci_tema`; a migration do tema
# (alembic/versions/*_usuario_tema.py) tem a sua cópia FIXA desta lista.
TemaCor = Literal["amarelo", "azul", "azul-marinho", "rosa", "roxo", "verde"]
TemaMenu = Literal["dia", "noite"]
TEMA_CORES: tuple[str, ...] = get_args(TemaCor)
TEMA_MENUS: tuple[str, ...] = get_args(TemaMenu)
TEMA_COR_PADRAO: TemaCor = "azul"
TEMA_MENU_PADRAO: TemaMenu = "dia"


def _in(coluna: str, valores: tuple[str, ...]) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


class UserSettings(Base, TimestampMixin):
    __tablename__ = "user_settings"
    __table_args__ = (
        CheckConstraint(_in("tema_cor", TEMA_CORES), name="tema_cor"),
        CheckConstraint(_in("tema_menu", TEMA_MENUS), name="tema_menu"),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    daily_sync_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    daily_sync_time: Mapped[time | None] = mapped_column(Time(), nullable=True)
    sync_interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    low_stock_threshold: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notify_email: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("TRUE")
    )
    # M-20 (23/11/2026): SEM USO — o Telegram saiu do DaVinci. A coluna fica
    # (apagar é migration e o downgrade não teria como voltar o valor); a tela
    # e a API não a mostram nem gravam.
    notify_telegram: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    notify_daily_sync: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("TRUE")
    )
    # M-20 (23/11/2026): SEM USO, como `notify_telegram`.
    telegram_chat_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-235: a cor e o tema do menu (ver TEMA_CORES/TEMA_MENUS no topo). NOT NULL com
    # padrão: quem nunca escolheu fica em Azul e Dia, e uma linha criada por outro motivo
    # (ou pelo código de antes desta mudança) também.
    tema_cor: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text(f"'{TEMA_COR_PADRAO}'")
    )
    tema_menu: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text(f"'{TEMA_MENU_PADRAO}'")
    )
