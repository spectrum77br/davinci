"""Settings endpoints (Fase 5 webhook-url + Fase 7 user preferences)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Select, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_active_user, require_permission
from app.models import User, UserSettings
from app.models.user_settings import TEMA_COR_PADRAO, TEMA_MENU_PADRAO
from app.schemas.settings import SettingsOut, SettingsPatchIn

router = APIRouter(prefix="/api/settings", tags=["settings"])

BLING_EVENTS: list[str] = [
    "produto.alterado",
    "produto.estoque.alterado",
    "produto.criado",
]


class WebhookUrlOut(BaseModel):
    url: str
    secret_hint: str
    events: list[str]


def _hint(secret: str) -> str:
    if len(secret) >= 8:
        return f"{secret[:4]}…{secret[-4:]}"
    return "(não configurado)"


# Quem ainda não tem linha em `user_settings`. A linha criada pelo PATCH nasce IGUAL (M-235:
# a primeira gravação de quase todos vai ser a cor do tema, e criar a linha por ela não pode
# ligar a sincronização diária nem os avisos: `daily_sync_enabled` fica desligado, e o aviso
# do sync diário só sai para quem tem a sincronização ligada — worker.daily_sync_scheduler).
_PADRAO: dict[str, object] = {
    "daily_sync_enabled": False,
    "daily_sync_time": None,
    "sync_interval_minutes": None,
    "low_stock_threshold": None,
    "notify_email": True,
    "notify_daily_sync": True,
    "tema_cor": TEMA_COR_PADRAO,
    "tema_menu": TEMA_MENU_PADRAO,
}


def _defaults_for(user: User) -> UserSettings:
    return UserSettings(user_id=user.id, **_PADRAO)


def _linha_travada(user_id: UUID) -> Select[tuple[UserSettings]]:
    return select(UserSettings).where(UserSettings.user_id == user_id).with_for_update()


@router.get("/webhook-url", response_model=WebhookUrlOut)
async def webhook_url(
    _user: Annotated[User, Depends(require_permission("sincronizacoes", "view"))],
) -> WebhookUrlOut:
    s = get_settings()
    return WebhookUrlOut(
        url=f"{s.api_url.rstrip('/')}/api/webhooks/bling",
        secret_hint=_hint(s.bling_webhook_secret or ""),
        events=BLING_EVENTS,
    )


@router.get("", response_model=SettingsOut)
async def get_user_settings(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> SettingsOut:
    us = await session.get(UserSettings, user.id)
    if us is None:
        us = _defaults_for(user)
    return SettingsOut.model_validate(us, from_attributes=True)


@router.patch("", response_model=SettingsOut)
async def patch_user_settings(
    body: SettingsPatchIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> SettingsOut:
    # Só a linha de quem está logado (`user.id`); a rota não recebe de quem é.
    us = await session.scalar(_linha_travada(user.id))
    if us is None:
        # Primeira gravação da pessoa. Dois cliques seguidos na engrenagem (cor e Noite)
        # chegam juntos: com o INSERT simples o segundo batia na chave e dava 500, e a tela
        # voltava a marcação (M-235). O ON CONFLICT espera o outro e não faz nada; a linha
        # é lida travada, então as duas gravações saem uma depois da outra.
        await session.execute(
            pg_insert(UserSettings)
            .values(user_id=user.id, **_PADRAO)
            .on_conflict_do_nothing(index_elements=[UserSettings.user_id])
        )
        us = (await session.execute(_linha_travada(user.id))).scalar_one()

    fields = body.model_dump(exclude_unset=True)
    for k, v in fields.items():
        setattr(us, k, v)

    await session.commit()
    return SettingsOut.model_validate(us, from_attributes=True)
