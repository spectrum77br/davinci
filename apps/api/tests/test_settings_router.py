"""GET/PATCH /api/settings tests (Fase 7).

M-20 (23/11/2026): o Telegram saiu — `notify_telegram` e `telegram_chat_id`
não aparecem na API e o PATCH de uma tela antiga com eles é ignorado (as
colunas ficam sem uso).

M-235 (02/12/2026): o tema de cada usuário (`tema_cor`, 6 cores, e `tema_menu`,
Dia/Noite; todos começam em Azul e Dia). Cada um lê e grava só o seu; fora da
lista ou nulo = 422; a linha criada pela cor não liga sincronização nem aviso.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Alert,
    BackgroundJob,
    BackgroundJobType,
    User,
    UserRole,
    UserSettings,
    UserStatus,
)
from app.models.user_settings import TEMA_CORES, TEMA_MENUS
from app.routers.settings import _defaults_for

# Os ids aprovados na M-235 (ordem A–Z do menu da engrenagem). Escritos à mão: se a
# lista do model mudar sem querer, este teste avisa.
CORES = ["amarelo", "azul", "azul-marinho", "rosa", "roxo", "verde"]
MENUS = ["dia", "noite"]
SEM_TEMA = {
    "daily_sync_enabled": False,
    "daily_sync_time": None,
    "sync_interval_minutes": None,
    "low_stock_threshold": None,
    "notify_email": True,
    "notify_daily_sync": True,
}


@pytest_asyncio.fixture
async def user(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:u-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"u-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions={},
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.mark.asyncio
async def test_get_settings_returns_defaults_when_missing(
    client: AsyncClient, auth_as: Callable[[User | None], None], user: User
) -> None:
    auth_as(user)
    r = await client.get("/api/settings")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["daily_sync_enabled"] is False
    assert body["daily_sync_time"] is None
    assert body["notify_email"] is True
    assert body["notify_daily_sync"] is True
    assert "notify_telegram" not in body and "telegram_chat_id" not in body
    assert body["low_stock_threshold"] is None
    assert body["tema_cor"] == "azul"
    assert body["tema_menu"] == "dia"


@pytest.mark.asyncio
async def test_patch_creates_row_and_updates(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    user: User,
    db: AsyncSession,
) -> None:
    auth_as(user)
    r = await client.patch(
        "/api/settings",
        json={
            "daily_sync_enabled": True,
            "daily_sync_time": "08:30:00",
            "low_stock_threshold": 5,
            # Tela antiga (antes da M-20): os campos do Telegram são ignorados.
            "notify_telegram": True,
            "telegram_chat_id": "-100111",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["daily_sync_enabled"] is True
    assert body["daily_sync_time"] == "08:30:00"
    assert body["low_stock_threshold"] == 5
    assert "notify_telegram" not in body and "telegram_chat_id" not in body

    us = await db.get(UserSettings, user.id)
    assert us is not None
    assert us.daily_sync_enabled is True
    assert us.low_stock_threshold == 5
    assert us.notify_telegram is False and us.telegram_chat_id is None


@pytest.mark.asyncio
async def test_patch_partial_keeps_other_fields(
    client: AsyncClient, auth_as: Callable[[User | None], None], user: User
) -> None:
    auth_as(user)
    await client.patch("/api/settings", json={"notify_email": False})
    r = await client.patch("/api/settings", json={"notify_daily_sync": False})
    assert r.status_code == 200
    body = r.json()
    assert body["notify_email"] is False
    assert body["notify_daily_sync"] is False


@pytest.mark.asyncio
async def test_patch_validates_sync_interval_bounds(
    client: AsyncClient, auth_as: Callable[[User | None], None], user: User
) -> None:
    auth_as(user)
    r = await client.patch("/api/settings", json={"sync_interval_minutes": 1})
    assert r.status_code == 422
    r = await client.patch("/api/settings", json={"sync_interval_minutes": 99999})
    assert r.status_code == 422
    r = await client.patch("/api/settings", json={"sync_interval_minutes": 60})
    assert r.status_code == 200
    assert r.json()["sync_interval_minutes"] == 60


@pytest.mark.asyncio
async def test_patch_requires_auth(client: AsyncClient) -> None:
    r = await client.patch("/api/settings", json={"notify_email": False})
    assert r.status_code in (401, 403)


# --- M-235: tema do usuário ---------------------------------------------------------------


async def _linha(db: AsyncSession, user_id: uuid.UUID) -> UserSettings | None:
    return (
        await db.execute(
            select(UserSettings)
            .where(UserSettings.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


def test_listas_do_tema() -> None:
    assert list(TEMA_CORES) == CORES == sorted(CORES)
    assert list(TEMA_MENUS) == MENUS


@pytest.mark.asyncio
async def test_get_sem_linha_tem_o_shape_completo(
    client: AsyncClient, auth_as: Callable[[User | None], None], user: User
) -> None:
    auth_as(user)
    r = await client.get("/api/settings")
    assert r.status_code == 200, r.text
    assert r.json() == {**SEM_TEMA, "tema_cor": "azul", "tema_menu": "dia"}


@pytest.mark.asyncio
async def test_patch_da_cor_cria_a_linha_igual_ao_padrao(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    user: User,
    db: AsyncSession,
) -> None:
    """Criar a linha pela cor não liga nada: tudo o mais fica como quem não tem linha."""
    auth_as(user)
    assert await _linha(db, user.id) is None
    r = await client.patch("/api/settings", json={"tema_cor": "roxo"})
    assert r.status_code == 200, r.text
    assert r.json() == {**SEM_TEMA, "tema_cor": "roxo", "tema_menu": "dia"}

    us = await _linha(db, user.id)
    assert us is not None
    assert (us.tema_cor, us.tema_menu) == ("roxo", "dia")
    assert us.daily_sync_enabled is False and us.daily_sync_time is None
    assert us.sync_interval_minutes is None and us.low_stock_threshold is None
    assert us.notify_email is True and us.notify_daily_sync is True
    assert us.notify_telegram is False and us.telegram_chat_id is None
    # a linha nasce igual à que o GET mostra a quem não tem linha
    padrao = _defaults_for(user)
    for campo in SEM_TEMA:
        assert getattr(us, campo) == getattr(padrao, campo), campo

    r = await client.get("/api/settings")
    assert r.json() == {**SEM_TEMA, "tema_cor": "roxo", "tema_menu": "dia"}


@pytest.mark.asyncio
async def test_patch_da_cor_nao_liga_sincronizacao_nem_aviso(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    user: User,
    db: AsyncSession,
) -> None:
    """Mesmo com o horário dela caindo AGORA na janela da noturna, quem só escolheu a cor
    (sincronização desligada) não ganha job de sync nem aviso."""
    from app.worker import SP_TZ, daily_sync_scheduler

    auth_as(user)
    r = await client.patch("/api/settings", json={"tema_cor": "verde", "tema_menu": "noite"})
    assert r.status_code == 200, r.text
    us = await _linha(db, user.id)
    assert us is not None and us.daily_sync_enabled is False
    us.daily_sync_time = datetime.now(SP_TZ).replace(second=0, microsecond=0).time()
    # sem a noturna de hoje de outro teste, o agendador chega a escolher quem roda
    await db.execute(
        delete(BackgroundJob).where(
            BackgroundJob.type == BackgroundJobType.SYNC_ALL,
            BackgroundJob.payload["trigger"].astext == "daily_sync",
        )
    )
    await db.commit()

    pool = AsyncMock()
    pool.enqueue_job = AsyncMock(return_value=type("J", (), {"job_id": "x"}))
    with (
        patch("app.worker.get_arq_sync_pool", AsyncMock(return_value=pool)),
        patch("app.worker.get_arq_pool", AsyncMock(return_value=pool)),
    ):
        await daily_sync_scheduler({})

    for chamada in pool.enqueue_job.await_args_list:
        assert str(user.id) not in chamada.args
    jobs = (
        (await db.execute(select(BackgroundJob).where(BackgroundJob.created_by == user.id)))
        .scalars()
        .all()
    )
    assert jobs == []
    alertas = (await db.execute(select(Alert).where(Alert.user_id == user.id))).scalars().all()
    assert alertas == []


@pytest.mark.asyncio
async def test_patch_so_do_campo_mantem_o_resto(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    user: User,
) -> None:
    auth_as(user)
    r = await client.patch(
        "/api/settings", json={"daily_sync_enabled": True, "low_stock_threshold": 3}
    )
    assert r.status_code == 200, r.text
    r = await client.patch("/api/settings", json={"tema_menu": "noite"})
    assert r.status_code == 200, r.text
    r = await client.patch("/api/settings", json={"tema_cor": "amarelo"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["tema_cor"], body["tema_menu"]) == ("amarelo", "noite")
    assert body["daily_sync_enabled"] is True and body["low_stock_threshold"] == 3
    # e a tela de Configurações, que manda os campos dela, não mexe no tema
    r = await client.patch("/api/settings", json={"notify_email": False})
    body = r.json()
    assert (body["tema_cor"], body["tema_menu"]) == ("amarelo", "noite")
    assert body["notify_email"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("cor", CORES)
async def test_patch_aceita_cada_cor(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    user: User,
    db: AsyncSession,
    cor: str,
) -> None:
    auth_as(user)
    r = await client.patch("/api/settings", json={"tema_cor": cor})
    assert r.status_code == 200, r.text
    assert r.json()["tema_cor"] == cor
    us = await _linha(db, user.id)
    assert us is not None and us.tema_cor == cor


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "corpo",
    [
        {"tema_cor": None},
        {"tema_cor": "Roxo"},
        {"tema_cor": "preto"},
        {"tema_cor": ""},
        {"tema_cor": " azul"},
        {"tema_cor": "azul_marinho"},
        {"tema_cor": 1},
        {"tema_menu": None},
        {"tema_menu": "Noite"},
        {"tema_menu": "escuro"},
        {"tema_menu": "dark"},
        {"tema_menu": True},
        # o inválido derruba o pedido inteiro: o campo bom junto não grava
        {"tema_cor": "roxo", "tema_menu": "tarde"},
    ],
)
async def test_patch_fora_da_lista_ou_nulo_da_422(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    user: User,
    db: AsyncSession,
    corpo: dict,
) -> None:
    auth_as(user)
    r = await client.patch("/api/settings", json=corpo)
    assert r.status_code == 422, r.text
    campos = {tuple(e["loc"]) for e in r.json()["detail"]}
    assert campos <= {("body", "tema_cor"), ("body", "tema_menu")}, campos
    assert await _linha(db, user.id) is None  # nada gravado, nem a linha
    r = await client.get("/api/settings")
    assert (r.json()["tema_cor"], r.json()["tema_menu"]) == ("azul", "dia")


@pytest.mark.asyncio
async def test_cada_um_le_e_grava_so_o_seu(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    make_user,
    db: AsyncSession,
) -> None:
    ana = await make_user()
    bia = await make_user()

    auth_as(ana)
    r = await client.patch("/api/settings", json={"tema_cor": "rosa", "tema_menu": "noite"})
    assert r.status_code == 200, r.text

    auth_as(bia)
    r = await client.get("/api/settings")
    assert (r.json()["tema_cor"], r.json()["tema_menu"]) == ("azul", "dia")
    # dizer de quem é no corpo não adianta: grava na de quem está logado
    r = await client.patch(
        "/api/settings",
        json={"tema_cor": "verde", "user_id": str(ana.id)},
        params={"user_id": str(ana.id)},
    )
    assert r.status_code == 200, r.text
    assert r.json()["tema_cor"] == "verde"

    a = await _linha(db, ana.id)
    b = await _linha(db, bia.id)
    assert a is not None and (a.tema_cor, a.tema_menu) == ("rosa", "noite")
    assert b is not None and (b.tema_cor, b.tema_menu) == ("verde", "dia")

    auth_as(ana)
    r = await client.get("/api/settings")
    assert (r.json()["tema_cor"], r.json()["tema_menu"]) == ("rosa", "noite")


@pytest.mark.asyncio
async def test_dois_cliques_juntos_na_primeira_gravacao(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    user: User,
    db: AsyncSession,
) -> None:
    """Sem linha ainda, cor e Noite chegam juntas: as duas gravam (antes a segunda batia na
    chave da linha recém-criada pela primeira e dava 500)."""
    auth_as(user)
    r1, r2 = await asyncio.gather(
        client.patch("/api/settings", json={"tema_cor": "azul-marinho"}),
        client.patch("/api/settings", json={"tema_menu": "noite"}),
    )
    assert (r1.status_code, r2.status_code) == (200, 200), (r1.text, r2.text)
    us = await _linha(db, user.id)
    assert us is not None and (us.tema_cor, us.tema_menu) == ("azul-marinho", "noite")
    r = await client.get("/api/settings")
    assert (r.json()["tema_cor"], r.json()["tema_menu"]) == ("azul-marinho", "noite")


@pytest.mark.asyncio
async def test_banco_recusa_tema_fora_da_lista(user: User, db: AsyncSession) -> None:
    """A CHECK do banco segura quem gravar por fora da rota."""
    from sqlalchemy.exc import IntegrityError

    uid = user.id  # o rollback expira o `user`
    db.add(UserSettings(user_id=uid, tema_cor="preto"))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    db.add(UserSettings(user_id=uid, tema_menu="escuro"))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
