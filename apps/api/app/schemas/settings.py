from datetime import time

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.user_settings import TEMA_COR_PADRAO, TEMA_MENU_PADRAO, TemaCor, TemaMenu


# M-20 (23/11/2026): saíram `notify_telegram` e `telegram_chat_id` (o Telegram
# saiu do DaVinci). O PATCH de uma tela antiga com esses campos é ignorado.
class SettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    daily_sync_enabled: bool
    daily_sync_time: time | None = None
    sync_interval_minutes: int | None = None
    low_stock_threshold: int | None = None
    notify_email: bool
    notify_daily_sync: bool
    # M-235 (02/12/2026): o tema da pessoa (todos começam em Azul e Dia).
    tema_cor: TemaCor = TEMA_COR_PADRAO
    tema_menu: TemaMenu = TEMA_MENU_PADRAO


class SettingsPatchIn(BaseModel):
    daily_sync_enabled: bool | None = None
    daily_sync_time: time | None = None
    sync_interval_minutes: int | None = Field(default=None, ge=5, le=1440)
    low_stock_threshold: int | None = Field(default=None, ge=0)
    notify_email: bool | None = None
    notify_daily_sync: bool | None = None
    # M-235: só um dos ids da lista. Ausente = não mexe; fora da lista OU `null` = 422
    # (o `None` daqui é só "não veio": o validador recusa o null enviado).
    tema_cor: TemaCor | None = None
    tema_menu: TemaMenu | None = None

    @field_validator("tema_cor", "tema_menu", mode="before")
    @classmethod
    def _tema_sem_nulo(cls, v: object) -> object:
        if v is None:
            raise ValueError("escolha uma das opções da lista")
        return v
