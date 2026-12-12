import time
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_active_user, require_admin, require_permission
from app.deps.team_scope import resolve_team_scope
from app.historico.contexto import identificar_por_id
from app.models import (
    Integration,
    IntegrationPlatform,
    OAuthState,
    Store,
    User,
)
from app.schemas.integrations import (
    BlingStoreOut,
    BlingStoresOut,
    IntegrationCreate,
    IntegrationOut,
    IntegrationPatch,
    OAuthStartOut,
    TemuWritesIn,
    TestConnectionOut,
)
from app.security.cipher import decrypt_json, encrypt_json
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.marketplaces import client_for
from app.services.marketplaces.bling import BlingClient
from app.services.marketplaces.magalu import MagaluClient
from app.services.marketplaces.ml import MercadoLivreClient
from app.services.marketplaces.shopee import ShopeeClient
from app.services.marketplaces.temu import (
    CAMPOS_CREDENCIAL as TEMU_CAMPOS_CREDENCIAL,
)
from app.services.marketplaces.temu import (
    MALL_ID_FIXADO as TEMU_MALL_ID_FIXADO,
)
from app.services.marketplaces.temu import (
    REGIOES_VALIDAS as TEMU_REGIOES,
)
from app.services.marketplaces.temu import (
    STOCK_WRITE_FLAG as TEMU_STOCK_WRITE_FLAG,
)
from app.services.marketplaces.temu import (
    ULTIMO_TESTE as TEMU_ULTIMO_TESTE,
)
from app.services.marketplaces.tiktok import TikTokClient
from app.services.plataformas import nome_da_plataforma, plataformas_do_cadastro

logger = structlog.get_logger()
router = APIRouter(prefix="/api/integrations", tags=["integrations"])


def _to_platform(v: str) -> IntegrationPlatform:
    try:
        return IntegrationPlatform(v)
    except ValueError as e:
        raise HTTPException(400, detail={"code": "platform_invalid", "value": v}) from e


def _validated_carrefour_credentials(credentials: dict, *, existing: dict | None = None) -> dict:
    """Validate operator input without accepting cached authorization or URLs."""
    if set(credentials) - {"api_key", "shop_id"}:
        raise HTTPException(400, detail={"code": "carrefour_credentials_invalid"})
    merged = {**(existing or {}), **credentials}
    api_key = merged.get("api_key")
    if not isinstance(api_key, str) or not api_key.strip():
        raise HTTPException(400, detail={"code": "carrefour_api_key_required"})
    api_key = api_key.strip()
    if (
        len(api_key) > 4096 or not api_key.isascii()
        or any(ord(char) < 33 or ord(char) == 127 for char in api_key)
    ):
        raise HTTPException(400, detail={"code": "carrefour_api_key_invalid"})
    shop_id = merged.get("shop_id")
    shop_text = (
        str(shop_id).strip()
        if isinstance(shop_id, (str, int)) and not isinstance(shop_id, bool) else ""
    )
    if (
        not shop_text.isascii() or not shop_text.isdecimal()
        or len(shop_text) > 19 or not 0 < int(shop_text) <= 9223372036854775807
    ):
        raise HTTPException(400, detail={"code": "carrefour_shop_id_invalid"})
    shop_text = str(int(shop_text))
    if existing and str(existing.get("shop_id")) != shop_text:
        # Existing offers are scoped to this shop. Changing it in place would
        # let one account overwrite the other account's local offer records.
        raise HTTPException(400, detail={"code": "carrefour_shop_id_immutable"})
    merged.update(api_key=api_key, shop_id=shop_text)
    if not existing or existing.get("api_key") != api_key:
        merged.pop("_carrefour_account_check", None)
    return merged


def _validated_temu_credentials(credentials: dict, *, existing: dict | None = None) -> dict:
    """Só os campos do formulário (app_key, app_secret, access_token, region).
    A trava `_temu_stock_write_enabled` é do servidor: o formulário não a
    grava. Editar sem trocar credencial mantém a trava; TROCAR app_key,
    app_secret, access_token ou região a DESLIGA e apaga o último teste — o
    token novo pode ser de outra loja, e só o administrador religa, depois de
    um Testar OK da mesma loja (PUT /temu-writes)."""
    if not isinstance(credentials, dict) or set(credentials) - TEMU_CAMPOS_CREDENCIAL:
        raise HTTPException(400, detail={"code": "temu_credentials_invalid"})
    limpos: dict[str, str] = {}
    for chave, valor in credentials.items():
        if not isinstance(valor, str):
            raise HTTPException(400, detail={"code": "temu_credentials_invalid"})
        limpos[chave] = valor.strip()
    if "region" in limpos:
        limpos["region"] = limpos["region"].lower() or "global"
        if limpos["region"] not in TEMU_REGIOES:
            raise HTTPException(400, detail={"code": "temu_region_invalid"})
    antes = existing or {}
    merged = {**antes, **limpos}
    if existing is not None and _temu_credencial_mudou(antes, merged):
        merged[TEMU_STOCK_WRITE_FLAG] = False
        merged.pop(TEMU_ULTIMO_TESTE, None)
    return merged


def _temu_regiao(creds: dict) -> str:
    return str(creds.get("region") or "global").strip().lower() or "global"


def _temu_credencial_mudou(antes: dict, depois: dict) -> bool:
    return any(
        str(antes.get(k) or "").strip() != str(depois.get(k) or "").strip()
        for k in ("app_key", "app_secret", "access_token")
    ) or _temu_regiao(antes) != _temu_regiao(depois)


def _validate_carrefour_store(platform: IntegrationPlatform, store: Store | None) -> None:
    if platform != IntegrationPlatform.CARREFOUR:
        return
    if store is None:
        raise HTTPException(400, detail={"code": "carrefour_store_required"})
    if store.marketplace.value != "carrefour":
        raise HTTPException(400, detail={"code": "integration_store_platform_mismatch"})


def _connection_test_time(platform: IntegrationPlatform, info: dict | None) -> datetime:
    now = datetime.now(UTC)
    if platform == IntegrationPlatform.CARREFOUR and isinstance(info, dict):
        checked_at = info.get("checked_at")
        if (
            isinstance(checked_at, int) and not isinstance(checked_at, bool)
            and 0 < checked_at <= now.timestamp()
        ):
            return datetime.fromtimestamp(checked_at, tz=UTC)
    return now


async def _locked_carrefour_integration(
    session: AsyncSession, integration_id: UUID,
) -> Integration:
    return await _locked_integration(session, integration_id, IntegrationPlatform.CARREFOUR)


async def _locked_integration(
    session: AsyncSession, integration_id: UUID, platform: IntegrationPlatform,
) -> Integration:
    integration = await session.scalar(
        select(Integration).where(
            Integration.id == integration_id,
            Integration.platform == platform,
        ).with_for_update(key_share=True).execution_options(populate_existing=True)
    )
    if integration is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    return integration


async def _resolve_store(session: AsyncSession, i: Integration) -> Store | None:
    """Resolve the linked store for an integration.

    Source of truth is `stores.integration_id` (set by every write path including
    the company-page "attach integration" patch). `integrations.store_id` may
    lag — e.g. cutover-migrated rows have it NULL — so we always reverse-lookup
    and fall back to the forward FK only if no reverse match exists.
    """
    s = (
        await session.execute(select(Store).where(Store.integration_id == i.id))
    ).scalar_one_or_none()
    if s is None and i.store_id is not None:
        s = (
            await session.execute(select(Store).where(Store.id == i.store_id))
        ).scalar_one_or_none()
    return s


async def _company_id_for(session: AsyncSession, store_id: UUID | None) -> UUID | None:
    if store_id is None:
        return None
    s = (await session.execute(select(Store).where(Store.id == store_id))).scalar_one_or_none()
    return s.company_id if s else None


def _to_out(i: Integration, company_id: UUID | None, store_id: UUID | None = None) -> IntegrationOut:
    write_flags = _carrefour_write_flags(i)
    return IntegrationOut(
        id=i.id,
        user_id=i.user_id,
        store_id=store_id if store_id is not None else i.store_id,
        company_id=company_id,
        platform=i.platform.value,
        name=i.name,
        status=i.status,
        token_expires_at=i.token_expires_at,
        last_test_at=i.last_test_at,
        last_test_ok=i.last_test_ok,
        last_error=i.last_error,
        vacation_mode=i.vacation_mode,
        **write_flags,
        temu_stock_write_enabled=_temu_stock_write_enabled(i),
        temu_loja=_temu_loja(i),
        created_at=i.created_at,
        updated_at=i.updated_at,
    )


def _carrefour_write_flags(i: Integration) -> dict[str, bool]:
    """Expose only the explicit, per-account switches, never credentials."""
    credentials = (
        decrypt_json(i.credentials)
        if i.platform == IntegrationPlatform.CARREFOUR and i.credentials else {}
    )
    return {
        "carrefour_stock_write_enabled": credentials.get("_carrefour_stock_write_enabled") is True,
        "carrefour_price_write_enabled": credentials.get("_carrefour_price_write_enabled") is True,
    }


def _temu_stock_write_enabled(i: Integration) -> bool:
    if i.platform != IntegrationPlatform.TEMU or not i.credentials:
        return False
    return decrypt_json(i.credentials).get(TEMU_STOCK_WRITE_FLAG) is True


def _temu_loja(i: Integration) -> str | None:
    """A loja (mallId) desta conta Temu: a fixada ao ligar a trava, ou a lida
    no último Testar. Nunca devolve credencial."""
    if i.platform != IntegrationPlatform.TEMU or not i.credentials:
        return None
    creds = decrypt_json(i.credentials)
    teste = creds.get(TEMU_ULTIMO_TESTE)
    lida = teste.get("mall_id") if isinstance(teste, dict) else None
    return str(creds.get(TEMU_MALL_ID_FIXADO) or lida or "") or None


def _apply_carrefour_write_flags(i: Integration, data: dict) -> None:
    flags = {
        name: data[name]
        for name in ("carrefour_stock_write_enabled", "carrefour_price_write_enabled")
        if name in data and data[name] is not None
    }
    if not flags:
        return
    if i.platform != IntegrationPlatform.CARREFOUR:
        raise HTTPException(400, detail={"code": "carrefour_only_setting"})
    credentials = decrypt_json(i.credentials)
    for name, enabled in flags.items():
        # Separate PATCH fields are controlled by integracoes/edit. Arbitrary
        # credentials cannot inject these server-owned switches or A01 cache.
        credentials[f"_{name}"] = enabled is True
    i.credentials = encrypt_json(credentials)


@router.get("/{integration_id}/carrefour-writes")
async def carrefour_write_status(
    integration_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("integracoes", "view"))],
) -> dict:
    from app.models import ProductLink
    from app.models.carrefour_offer_write import CarrefourOfferBatch, CarrefourOfferWrite

    scope = await resolve_team_scope(session, user)
    if not scope.unrestricted and integration_id not in scope.integration_ids:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    integration = await session.get(Integration, integration_id)
    if integration is None or integration.platform != IntegrationPlatform.CARREFOUR:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    counts = dict((await session.execute(
        select(CarrefourOfferWrite.status, func.count())
        .where(CarrefourOfferWrite.integration_id == integration_id)
        .group_by(CarrefourOfferWrite.status)
    )).all())
    last = await session.scalar(
        select(CarrefourOfferBatch).where(CarrefourOfferBatch.integration_id == integration_id)
        .order_by(CarrefourOfferBatch.created_at.desc()).limit(1)
    )
    linked = await session.scalar(
        select(func.count()).select_from(ProductLink)
        .where(ProductLink.integration_id == integration_id)
    )
    return {
        "linked": linked or 0,
        "pending": counts.get("queued", 0) + counts.get("submitted", 0),
        "review": counts.get("review", 0),
        "confirmed": counts.get("complete", 0),
        "blocked": last is not None and last.state == "uncertain",
        "last_error": last.last_error if last else None,
    }


async def _temu_writes_status(session: AsyncSession, integration: Integration) -> dict:
    from app.models import ProductLink

    linked = await session.scalar(
        select(func.count()).select_from(ProductLink)
        .where(ProductLink.integration_id == integration.id)
    )
    return {
        "stock_write_enabled": _temu_stock_write_enabled(integration),
        "loja": _temu_loja(integration),
        "price_write_enabled": False,
        "price_motivo": "preço da Temu ainda não liberado (falta a whitelist da Temu)",
        "vacation_mode": integration.vacation_mode,
        "linked": linked or 0,
    }


@router.get("/{integration_id}/temu-writes")
async def temu_write_status(
    integration_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_admin)],
) -> dict:
    integration = await session.get(Integration, integration_id)
    if integration is None or integration.platform != IntegrationPlatform.TEMU:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    return await _temu_writes_status(session, integration)


@router.put("/{integration_id}/temu-writes")
async def temu_write_update(
    integration_id: UUID,
    body: TemuWritesIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_admin)],
) -> dict:
    """Liga/desliga o envio de ESTOQUE do DaVinci para esta conta Temu. Só
    administrador. Desligado (padrão), o DaVinci lê e vincula, mas não envia."""
    integration = await session.scalar(
        select(Integration).where(
            Integration.id == integration_id,
            Integration.platform == IntegrationPlatform.TEMU,
        ).with_for_update(key_share=True).execution_options(populate_existing=True)
    )
    if integration is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    credentials = decrypt_json(integration.credentials) if integration.credentials else {}
    ligar = body.stock_write_enabled is True
    if ligar:
        _temu_conferir_antes_de_ligar(integration, credentials)
        # Fixa a loja desta integração: token de outra loja reprova no Testar.
        credentials[TEMU_MALL_ID_FIXADO] = str(credentials[TEMU_ULTIMO_TESTE]["mall_id"])
    credentials[TEMU_STOCK_WRITE_FLAG] = ligar
    integration.credentials = encrypt_json(credentials)
    await session.commit()
    await session.refresh(integration)
    logger.info(
        "temu_envio_estoque_alterado",
        integration_id=str(integration.id),
        ligado=body.stock_write_enabled,
        por=str(_u.id),
    )
    return await _temu_writes_status(session, integration)


def _temu_conferir_antes_de_ligar(integration: Integration, credentials: dict) -> None:
    """Ligar o envio exige um Testar OK do token ATUAL (trocar a credencial
    apaga o registro): loja informada, LOCAL (100), do Brasil (29), com as
    permissões de ler SKUs e de gravar estoque, token não vencido e, se a
    loja já foi fixada antes, a MESMA loja."""
    teste = credentials.get(TEMU_ULTIMO_TESTE)
    if integration.last_test_ok is not True or not isinstance(teste, dict):
        raise HTTPException(409, detail={"code": "temu_teste_necessario"})
    if not teste.get("pronto_para_estoque") or not teste.get("mall_id"):
        raise HTTPException(409, detail={"code": "temu_loja_nao_pronta"})
    fixada = str(credentials.get(TEMU_MALL_ID_FIXADO) or "")
    if fixada and fixada != str(teste["mall_id"]):
        raise HTTPException(409, detail={"code": "temu_loja_diferente"})
    vence = integration.token_expires_at
    if vence is not None and vence <= datetime.now(UTC):
        raise HTTPException(409, detail={"code": "temu_token_vencido"})


def _make_token_save_callback(session: AsyncSession, integ: Integration):
    async def cb(creds: dict) -> None:
        integ.credentials = encrypt_json(creds)
        exp = creds.get("expires_at")
        if exp:
            integ.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
        await session.commit()
    return cb


@router.get("", response_model=list[IntegrationOut])
async def list_integrations(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> list[IntegrationOut]:
    # Integrações arquivadas (loja suspensa tirada de circulação em Lojas) somem
    # do filtro de contas e de Produtos. archived_at NULL = ativa.
    stmt = (
        select(Integration)
        .where(Integration.archived_at.is_(None))
        .order_by(Integration.created_at.desc())
    )
    # Escopo por equipe: usuário não-admin com equipe(s) só vê as integrações
    # das lojas da sua equipe (admin / sem-equipe = irrestrito).
    scope = await resolve_team_scope(session, user)
    if not scope.unrestricted:
        stmt = stmt.where(Integration.id.in_(scope.integration_ids))
    rows = (await session.execute(stmt)).scalars().all()
    out: list[IntegrationOut] = []
    for i in rows:
        s = await _resolve_store(session, i)
        out.append(_to_out(i, s.company_id if s else None, s.id if s else None))
    return out


@router.get("/{integration_id}", response_model=IntegrationOut)
async def get_integration(
    integration_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_active_user)],
) -> IntegrationOut:
    i = (await session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
    if i is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    s = await _resolve_store(session, i)
    return _to_out(i, s.company_id if s else None, s.id if s else None)


@router.post("", response_model=IntegrationOut, status_code=status.HTTP_201_CREATED)
async def create_integration(
    body: IntegrationCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("integracoes", "edit"))],
) -> IntegrationOut:
    # Loja é opcional. Quando informada, validamos e vinculamos; quando
    # ausente, criamos a integração "solta" (store_id=None).
    platform = _to_platform(body.platform)
    store = None
    if body.store_id is not None:
        store = (
            await session.execute(select(Store).where(Store.id == body.store_id))
        ).scalar_one_or_none()
        if store is None:
            raise HTTPException(404, detail={"code": "store_not_found"})
        if store.integration_id is not None:
            raise HTTPException(409, detail={"code": "store_already_linked"})

    _validate_carrefour_store(platform, store)
    credentials = body.credentials or {}
    if platform == IntegrationPlatform.CARREFOUR:
        credentials = _validated_carrefour_credentials(credentials)
    elif platform == IntegrationPlatform.TEMU:
        credentials = _validated_temu_credentials(credentials)

    integ = Integration(
        user_id=user.id,
        store_id=store.id if store else None,
        platform=platform,
        name=body.name,
        credentials=encrypt_json(credentials),
    )
    session.add(integ)
    try:
        await session.flush()
    except IntegrityError as e:
        await session.rollback()
        if "uq_integrations_store_id" in str(e.orig):
            raise HTTPException(409, detail={"code": "store_already_linked"}) from e
        raise

    if store is not None:
        store.integration_id = integ.id
    await session.commit()
    await session.refresh(integ)
    return _to_out(integ, store.company_id if store else None)


@router.patch("/{integration_id}", response_model=IntegrationOut)
async def patch_integration(
    integration_id: UUID,
    body: IntegrationPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("integracoes", "edit"))],
) -> IntegrationOut:
    i = (await session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
    if i is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    data = body.model_dump(exclude_unset=True)
    if {"carrefour_stock_write_enabled", "carrefour_price_write_enabled"} & data.keys():
        scope = await resolve_team_scope(session, _u)
        if not scope.unrestricted and i.id not in scope.integration_ids:
            raise HTTPException(404, detail={"code": "integration_not_found"})
    if i.platform == IntegrationPlatform.CARREFOUR:
        i = await _locked_carrefour_integration(session, i.id)
        _validate_carrefour_store(i.platform, await _resolve_store(session, i))
    if i.platform == IntegrationPlatform.TEMU:
        # Conta Temu é da equipe da loja: quem é de outra equipe não a edita.
        scope = await resolve_team_scope(session, _u)
        if not scope.unrestricted and i.id not in scope.integration_ids:
            raise HTTPException(404, detail={"code": "integration_not_found"})
        # Lê as credenciais travadas: sem isto, um PATCH concorrente com o
        # PUT /temu-writes (desligar) regravava a trava como estava (ligada).
        i = await _locked_integration(session, i.id, IntegrationPlatform.TEMU)
    if "name" in data and data["name"] is not None:
        i.name = data["name"]
    if "status" in data and data["status"] is not None:
        i.status = data["status"]
    if "vacation_mode" in data and data["vacation_mode"] is not None:
        i.vacation_mode = data["vacation_mode"]
    if "credentials" in data and data["credentials"] is not None:
        # Merge with existing — never blow away refresh_token by accident.
        existing = decrypt_json(i.credentials) if i.credentials else {}
        if i.platform == IntegrationPlatform.CARREFOUR:
            updated = _validated_carrefour_credentials(data["credentials"], existing=existing)
            if updated.get("api_key") != existing.get("api_key"):
                i.last_test_at = None
                i.last_test_ok = None
                i.last_error = None
        elif i.platform == IntegrationPlatform.TEMU:
            updated = _validated_temu_credentials(data["credentials"], existing=existing)
            if _temu_credencial_mudou(existing, updated):
                # O teste anterior era de outra chave/token (e a trava já foi
                # desligada pelo _validated_temu_credentials).
                i.last_test_at = None
                i.last_test_ok = None
                i.last_error = None
                i.token_expires_at = None
        else:
            updated = {**existing, **data["credentials"]}
        i.credentials = encrypt_json(updated)
    _apply_carrefour_write_flags(i, data)
    await session.commit()
    await session.refresh(i)
    s = await _resolve_store(session, i)
    return _to_out(i, s.company_id if s else None, s.id if s else None)


async def _excluir_integracao(session: AsyncSession, integration_id: UUID) -> None:
    """A exclusão de UMA integração: a lixeira de hoje (DELETE) e cada item do excluir várias da
    M-570. O commit é o último passo (a integração sai inteira ou não sai)."""
    i = (await session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
    if i is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    # Unlink store first (FK on stores.integration_id is SET NULL on integration delete,
    # but we want symmetric explicit cleanup).
    if i.store_id is not None:
        s = (await session.execute(select(Store).where(Store.id == i.store_id))).scalar_one_or_none()
        if s is not None:
            s.integration_id = None
    await session.delete(i)
    await session.commit()


@router.delete("/{integration_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_integration(
    integration_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("integracoes", "delete"))],
) -> None:
    await _excluir_integracao(session, integration_id)
    return None


# ---------------------------------------------------------------- M-570: excluir várias
# Cadastros › Integrações (07/12/2026, pedido do dono; regra 18): a lixeira da barra exclui as
# integrações marcadas de uma vez (a peça comum da M-550, services/excluir_varios). A MESMA
# permissão do DELETE de hoje (integracoes/delete; administrador passa) e, em cada id, a MESMA
# exclusão (`_excluir_integracao`: a loja desligada, a integração apagada com o que o banco apaga
# junto). Não é tudo ou nada: cada uma sai inteira ou não sai, e as recusadas voltam com o motivo.
# O Histórico fica como o do DELETE: o gatilho da tabela `integrations` marca cada uma que saiu.
# Sem detalhe por item (a lixeira de hoje não mostra nenhum): o "só conferir" só confere se cada
# uma ainda existe e nunca apaga.

# O nome de cada integração na recusa, como no cartão: "Shopee · Barbosa".
# M-778 (11/12/2026): o nome da plataforma é o Nome do cadastro de Plataforma (Cadastros › Contas):
# "ML · Barbosa"; saiu o dicionário fixo. O Bling (ERP) não é marketplace e fica fixo; código fora
# do cadastro aparece cru.
NOME_BLING = "Bling (ERP)"
MOTIVO_INTEGRACAO_SUMIU = "Integração não encontrada."


def _sumiu() -> HTTPException:
    return HTTPException(
        404, detail={"code": "integration_not_found", "mensagem": MOTIVO_INTEGRACAO_SUMIU}
    )


async def _nomes_integracoes(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    validos: dict[UUID, str] = {}
    for id_ in ids:
        try:
            validos[UUID(id_)] = id_
        except (ValueError, TypeError):
            continue
    if not validos:
        return {}
    cadastro = await plataformas_do_cadastro(session)  # M-778: lido uma vez por chamada
    linhas = await session.execute(
        select(Integration.id, Integration.platform, Integration.name).where(
            Integration.id.in_(list(validos))
        )
    )
    nomes: dict[str, str] = {}
    for iid, plataforma, nome in linhas.tuples():
        chave = getattr(plataforma, "value", plataforma)
        rotulo = NOME_BLING if chave == "bling" else nome_da_plataforma(chave, cadastro)
        nomes[validos[iid]] = f"{rotulo} · {nome}"
    return nomes


@router.post("/excluir-varios")
async def excluir_varias_integracoes(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("integracoes", "delete"))],
) -> dict:
    """M-570: exclui as integrações marcadas (até 1.000), cada uma pela exclusão do DELETE de uma
    só; com `so_conferir`, só confere que cada uma existe (nada sai)."""

    async def conferir_um(id_: str) -> str:
        uid = id_uuid(id_)
        if await session.scalar(select(Integration.id).where(Integration.id == uid)) is None:
            raise _sumiu()
        return ""  # sem detalhe por item

    async def fazer_um(id_: str) -> None:
        try:
            await _excluir_integracao(session, id_uuid(id_))
        except HTTPException as e:
            if e.status_code == 404 and isinstance(e.detail, dict):
                raise _sumiu() from e
            raise

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: _nomes_integracoes(session, ids),
    )


@router.post("/{integration_id}/test", response_model=TestConnectionOut)
async def test_integration(
    integration_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_active_user)],
) -> TestConnectionOut:
    i = (await session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
    if i is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})

    # Bling: NÃO dispara HTTP durante cooldown CF (o teste falharia e
    # re-armaria o cooldown) nem com reauth pendente. Retorna resposta
    # amigável pra UI mostrar contagem regressiva / pedir reconexão.
    if i.platform == IntegrationPlatform.BLING:
        if i.status == "reauth_needed":
            return TestConnectionOut(
                ok=False,
                code="bling_reauth_needed",
                detail="Reconectar Bling — refresh_token expirou",
            )
        from app.redis_client import redis as _redis
        blocked = await _redis.get("bling:cf_cooldown_until")
        if blocked is not None:
            try:
                ttl = int(blocked) - int(time.time())
            except (TypeError, ValueError):
                ttl = 0
            if ttl > 0:
                return TestConnectionOut(
                    ok=False,
                    code="bling_cf_cooldown_active",
                    ttl_seconds=ttl,
                    retry_after_epoch=int(blocked),
                    detail=f"Bling em cooldown CF, aguarde {ttl // 60}min{ttl % 60}s",
                )

    creds = decrypt_json(i.credentials)
    client = client_for(i.platform, creds, on_token_refresh=_make_token_save_callback(session, i), integration_id=i.id)
    result = await client.test_connection()
    if i.platform == IntegrationPlatform.TEMU:
        i = await _locked_integration(session, i.id, IntegrationPlatform.TEMU)
        current = decrypt_json(i.credentials) if i.credentials else {}
        if _temu_credencial_mudou(client.creds, current):
            # Salvaram outro token enquanto a Temu respondia: o resultado é do
            # token antigo e não pode valer para o novo.
            await session.rollback()
            return TestConnectionOut(
                ok=False,
                code="temu_credentials_changed",
                detail="As credenciais da Temu mudaram durante o teste. Teste novamente.",
            )
        info = result.info if isinstance(result.info, dict) else {}
        if result.ok and info:
            current[TEMU_ULTIMO_TESTE] = {
                "mall_id": info.get("mall_id"),
                "mall_type": info.get("mall_type"),
                "region_id": info.get("region_id"),
                "escopos_faltando": list(info.get("escopos_faltando") or []),
                "pronto_para_estoque": info.get("pronto_para_estoque") is True,
                "em": datetime.now(UTC).isoformat(),
            }
        else:
            current.pop(TEMU_ULTIMO_TESTE, None)
        i.credentials = encrypt_json(current)
    if i.platform == IntegrationPlatform.CARREFOUR:
        i = await _locked_carrefour_integration(session, i.id)
        current = decrypt_json(i.credentials)
        if any(current.get(key) != client.creds.get(key) for key in ("api_key", "shop_id")):
            # A key rotation may commit after the client's check transaction.
            # Do not apply the previous key's result to the newly saved key.
            await session.rollback()
            return TestConnectionOut(
                ok=False,
                code="carrefour_credentials_changed",
                detail="A chave do Carrefour mudou durante a verificação. Teste novamente.",
            )
    i.last_test_at = _connection_test_time(i.platform, result.info)
    if i.platform == IntegrationPlatform.TEMU and isinstance(result.info, dict):
        # A Temu não renova token: a validade lida aqui aparece no cartão.
        epoch = result.info.get("expira_em_epoch")
        if isinstance(epoch, int) and not isinstance(epoch, bool) and epoch > 0:
            i.token_expires_at = datetime.fromtimestamp(epoch, tz=UTC)
    i.last_test_ok = result.ok
    i.last_error = None if result.ok else (result.detail or "")[:1000]
    await session.commit()
    return TestConnectionOut(ok=result.ok, detail=result.detail, info=result.info)


# =============================================================================
# TikTok Shop OAuth — integration-bound (each integration carries its own
# app_key/app_secret/service_id; no global env credentials).
# =============================================================================

TIKTOK_STATE_TTL_MIN = 10


@router.get("/tiktok/start", response_model=OAuthStartOut)
async def tiktok_oauth_start(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("integracoes", "edit"))],
    integration_id: Annotated[UUID, Query(alias="integrationId")],
    origin: Annotated[str | None, Query()] = None,
) -> OAuthStartOut:
    del origin  # accepted for FE compatibility; final redirect uses settings.app_url
    integ = (
        await session.execute(select(Integration).where(Integration.id == integration_id))
    ).scalar_one_or_none()
    if integ is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    if integ.platform != IntegrationPlatform.TIKTOK:
        raise HTTPException(400, detail={"code": "not_tiktok"})
    creds = decrypt_json(integ.credentials) if integ.credentials else {}
    service_id = str(creds.get("service_id") or "").strip()
    if not service_id:
        raise HTTPException(400, detail={"code": "missing_service_id"})

    state = token_urlsafe(32)
    session.add(
        OAuthState(
            state=state,
            platform=IntegrationPlatform.TIKTOK,
            store_id=integ.store_id,
            user_id=user.id,
            code_verifier=str(integ.id),  # threads integration_id to callback
            expires_at=datetime.now(UTC) + timedelta(minutes=TIKTOK_STATE_TTL_MIN),
        )
    )
    await session.commit()
    return OAuthStartOut(url=TikTokClient.authorize_url(service_id, state), state=state)


@router.get("/tiktok/callback")
async def tiktok_oauth_callback(
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Query(...)],
    state: Annotated[str, Query(...)],
):
    settings = get_settings()
    row = (
        await session.execute(select(OAuthState).where(OAuthState.state == state))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(400, detail={"code": "state_not_found"})
    if row.consumed_at is not None:
        raise HTTPException(400, detail={"code": "state_consumed"})
    if row.expires_at < datetime.now(UTC):
        raise HTTPException(400, detail={"code": "state_expired"})
    if row.platform != IntegrationPlatform.TIKTOK:
        raise HTTPException(400, detail={"code": "state_platform_mismatch"})
    # Histórico: reconectar conta de marketplace fica no nome de quem pediu.
    await identificar_por_id(session, row.user_id)

    integ: Integration | None = None
    if row.code_verifier:
        try:
            integ_id = UUID(row.code_verifier)
        except ValueError:
            integ_id = None
        if integ_id is not None:
            integ = (
                await session.execute(select(Integration).where(Integration.id == integ_id))
            ).scalar_one_or_none()
    if integ is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})

    creds = decrypt_json(integ.credentials) if integ.credentials else {}
    app_key = str(creds.get("app_key") or "").strip()
    app_secret = str(creds.get("app_secret") or "").strip()
    if not app_key or not app_secret:
        raise HTTPException(400, detail={"code": "missing_app_credentials"})

    try:
        tokens = await TikTokClient.exchange_code(code, app_key, app_secret)
    except Exception as e:  # noqa: BLE001
        logger.warning("tiktok_exchange_failed", err=str(e), integration_id=str(integ.id))
        raise HTTPException(400, detail={"code": "exchange_failed", "err": str(e)[:200]}) from e

    access_token = str(tokens.get("access_token") or "").strip()
    try:
        shop = await TikTokClient.fetch_shop_info(access_token, app_key, app_secret)
    except Exception as e:  # noqa: BLE001
        logger.warning("tiktok_shop_fetch_failed", err=str(e), integration_id=str(integ.id))
        shop = {}

    creds.update(
        {
            "access_token": access_token,
            "refresh_token": tokens.get("refresh_token"),
            "token_expires_at": tokens.get("token_expires_at"),
            "refresh_token_expires_at": tokens.get("refresh_token_expires_at"),
            "open_id": tokens.get("open_id"),
            "seller_name": tokens.get("seller_name"),
            "seller_base_region": tokens.get("seller_base_region"),
            "shop_cipher": shop.get("cipher") or shop.get("shop_cipher"),
            "shop_name": shop.get("name") or shop.get("shop_name"),
        }
    )
    integ.credentials = encrypt_json(creds)
    integ.token_expires_at = (
        datetime.fromtimestamp(int(tokens["token_expires_at"]), tz=UTC)
        if tokens.get("token_expires_at")
        else None
    )
    integ.status = "active"
    integ.last_error = None
    row.consumed_at = datetime.now(UTC)
    await session.commit()

    company_id = await _company_id_for(session, integ.store_id)
    suffix = f"/companies/{company_id}" if company_id else "/integrations"
    return RedirectResponse(
        f"{settings.app_url}{suffix}?oauth=ok&platform=tiktok",
        status_code=302,
    )


# =============================================================================
# Mercado Livre OAuth — integration-bound (each integration carries its own
# client_id/client_secret; the seller logs into their own ML app). Mirrors the
# TikTok flow above; no global env credentials required.
# =============================================================================

ML_STATE_TTL_MIN = 10


@router.get("/ml/start", response_model=OAuthStartOut)
async def ml_oauth_start(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("integracoes", "edit"))],
    integration_id: Annotated[UUID, Query(alias="integrationId")],
    origin: Annotated[str | None, Query()] = None,
) -> OAuthStartOut:
    del origin  # accepted for FE compatibility; final redirect uses settings.app_url
    integ = (
        await session.execute(select(Integration).where(Integration.id == integration_id))
    ).scalar_one_or_none()
    if integ is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    if integ.platform != IntegrationPlatform.ML:
        raise HTTPException(400, detail={"code": "not_ml"})
    creds = decrypt_json(integ.credentials) if integ.credentials else {}
    client_id = str(creds.get("client_id") or "").strip()
    if not client_id:
        raise HTTPException(400, detail={"code": "missing_client_id"})

    settings = get_settings()
    state = token_urlsafe(32)
    session.add(
        OAuthState(
            state=state,
            platform=IntegrationPlatform.ML,
            store_id=integ.store_id,
            user_id=user.id,
            code_verifier=str(integ.id),  # threads integration_id to callback
            expires_at=datetime.now(UTC) + timedelta(minutes=ML_STATE_TTL_MIN),
        )
    )
    await session.commit()
    url = MercadoLivreClient.authorize_url(
        state, client_id=client_id, redirect_uri=settings.ml_redirect_uri
    )
    return OAuthStartOut(url=url, state=state)


@router.get("/ml/callback")
async def ml_oauth_callback(
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Query(...)],
    state: Annotated[str, Query(...)],
):
    settings = get_settings()
    row = (
        await session.execute(select(OAuthState).where(OAuthState.state == state))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(400, detail={"code": "state_not_found"})
    if row.consumed_at is not None:
        raise HTTPException(400, detail={"code": "state_consumed"})
    if row.expires_at < datetime.now(UTC):
        raise HTTPException(400, detail={"code": "state_expired"})
    if row.platform != IntegrationPlatform.ML:
        raise HTTPException(400, detail={"code": "state_platform_mismatch"})
    # Histórico: reconectar conta de marketplace fica no nome de quem pediu.
    await identificar_por_id(session, row.user_id)

    integ: Integration | None = None
    if row.code_verifier:
        try:
            integ_id = UUID(row.code_verifier)
        except ValueError:
            integ_id = None
        if integ_id is not None:
            integ = (
                await session.execute(select(Integration).where(Integration.id == integ_id))
            ).scalar_one_or_none()
    if integ is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})

    creds = decrypt_json(integ.credentials) if integ.credentials else {}
    client_id = str(creds.get("client_id") or "").strip()
    client_secret = str(creds.get("client_secret") or "").strip()
    if not client_id or not client_secret:
        raise HTTPException(400, detail={"code": "missing_app_credentials"})

    try:
        new_creds = await MercadoLivreClient.exchange_code(
            code,
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=settings.ml_redirect_uri,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("ml_exchange_failed", err=str(e), integration_id=str(integ.id))
        raise HTTPException(400, detail={"code": "exchange_failed", "err": str(e)[:200]}) from e

    # Merge the exchanged tokens over the existing creds (keeps client_id/secret
    # and any manually-entered fields the operator may have set).
    creds.update(new_creds)
    integ.credentials = encrypt_json(creds)
    exp = creds.get("expires_at")
    integ.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC) if exp else None
    integ.status = "active"
    integ.last_error = None
    row.consumed_at = datetime.now(UTC)
    await session.commit()

    company_id = await _company_id_for(session, integ.store_id)
    suffix = f"/companies/{company_id}" if company_id else "/integrations"
    return RedirectResponse(
        f"{settings.app_url}{suffix}?oauth=ok&platform=ml",
        status_code=302,
    )


# =============================================================================
# Magalu OAuth (ID Magalu) — app ÚNICO/compartilhado. Diferente do ML, todas as
# integrações usam o MESMO client_id/secret/redirect (nível env, settings.magalu_*),
# e cada seller escolhe o próprio tenant no login (choose_tenants=true). Por isso
# o /magalu/start NÃO exige client_id nas creds da integração.
# =============================================================================

MAGALU_STATE_TTL_MIN = 10


@router.get("/magalu/start", response_model=OAuthStartOut)
async def magalu_oauth_start(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("integracoes", "edit"))],
    integration_id: Annotated[UUID, Query(alias="integrationId")],
    origin: Annotated[str | None, Query()] = None,
) -> OAuthStartOut:
    del origin  # accepted for FE compatibility; final redirect uses settings.app_url
    integ = (
        await session.execute(select(Integration).where(Integration.id == integration_id))
    ).scalar_one_or_none()
    if integ is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    if integ.platform != IntegrationPlatform.MAGALU:
        raise HTTPException(400, detail={"code": "not_magalu"})

    settings = get_settings()
    if not settings.magalu_client_id:
        raise HTTPException(400, detail={"code": "missing_magalu_app"})

    state = token_urlsafe(32)
    session.add(
        OAuthState(
            state=state,
            platform=IntegrationPlatform.MAGALU,
            store_id=integ.store_id,
            user_id=user.id,
            code_verifier=str(integ.id),  # threads integration_id to callback
            expires_at=datetime.now(UTC) + timedelta(minutes=MAGALU_STATE_TTL_MIN),
        )
    )
    await session.commit()
    url = MagaluClient.authorize_url(
        state,
        client_id=settings.magalu_client_id,
        redirect_uri=settings.magalu_redirect_uri,
    )
    return OAuthStartOut(url=url, state=state)


@router.get("/magalu/callback")
async def magalu_oauth_callback(
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Query(...)],
    state: Annotated[str, Query(...)],
):
    settings = get_settings()
    row = (
        await session.execute(select(OAuthState).where(OAuthState.state == state))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(400, detail={"code": "state_not_found"})
    if row.consumed_at is not None:
        raise HTTPException(400, detail={"code": "state_consumed"})
    if row.expires_at < datetime.now(UTC):
        raise HTTPException(400, detail={"code": "state_expired"})
    if row.platform != IntegrationPlatform.MAGALU:
        raise HTTPException(400, detail={"code": "state_platform_mismatch"})
    # Histórico: reconectar conta de marketplace fica no nome de quem pediu.
    await identificar_por_id(session, row.user_id)

    integ: Integration | None = None
    if row.code_verifier:
        try:
            integ_id = UUID(row.code_verifier)
        except ValueError:
            integ_id = None
        if integ_id is not None:
            integ = (
                await session.execute(select(Integration).where(Integration.id == integ_id))
            ).scalar_one_or_none()
    if integ is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})

    if not settings.magalu_client_id or not settings.magalu_client_secret:
        raise HTTPException(400, detail={"code": "missing_magalu_app"})

    try:
        new_creds = await MagaluClient.exchange_code(
            code,
            client_id=settings.magalu_client_id,
            client_secret=settings.magalu_client_secret,
            redirect_uri=settings.magalu_redirect_uri,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("magalu_exchange_failed", err=str(e), integration_id=str(integ.id))
        raise HTTPException(400, detail={"code": "exchange_failed", "err": str(e)[:200]}) from e

    # Merge the exchanged tokens over the existing creds (keeps any manually-set
    # fields; the app client_id/secret stay at env-level, never in creds).
    creds = decrypt_json(integ.credentials) if integ.credentials else {}
    creds.update(new_creds)
    integ.credentials = encrypt_json(creds)
    exp = creds.get("expires_at")
    integ.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC) if exp else None
    integ.status = "active"
    integ.last_error = None
    row.consumed_at = datetime.now(UTC)
    await session.commit()

    company_id = await _company_id_for(session, integ.store_id)
    suffix = f"/companies/{company_id}" if company_id else "/integrations"
    return RedirectResponse(
        f"{settings.app_url}{suffix}?oauth=ok&platform=magalu",
        status_code=302,
    )


# =============================================================================
# Shopee OAuth — integration-bound "auth_partner" login (each integration
# carries its own partner_id/partner_key; the seller authorizes their shop).
# Mirrors the TikTok/ML flow above, with two Shopee-specific twists:
#   * the CSRF `state` rides in the callback PATH, not a query param — Shopee
#     appends `?code=&shop_id=` to the redirect and won't reliably preserve a
#     pre-existing query string;
#   * the redirect returns `shop_id`, stored alongside the tokens.
# =============================================================================

SHOPEE_STATE_TTL_MIN = 10


def _shopee_redirect_base() -> str:
    """Public callback base URL (no trailing slash). An explicit setting is
    required — in dev the API and web run on different ports, so it can't be
    derived from app_url the way the final success redirect can."""
    return get_settings().shopee_redirect_uri.rstrip("/")


@router.get("/shopee/start", response_model=OAuthStartOut)
async def shopee_oauth_start(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("integracoes", "edit"))],
    integration_id: Annotated[UUID, Query(alias="integrationId")],
    origin: Annotated[str | None, Query()] = None,
) -> OAuthStartOut:
    del origin  # accepted for FE compatibility; redirect uses shopee_redirect_uri
    integ = (
        await session.execute(select(Integration).where(Integration.id == integration_id))
    ).scalar_one_or_none()
    if integ is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    if integ.platform != IntegrationPlatform.SHOPEE:
        raise HTTPException(400, detail={"code": "not_shopee"})

    settings = get_settings()
    creds = decrypt_json(integ.credentials) if integ.credentials else {}
    partner_id = str(creds.get("partner_id") or settings.shopee_partner_id or "").strip()
    partner_key = str(creds.get("partner_key") or settings.shopee_partner_key or "").strip()
    if not partner_id or not partner_key:
        raise HTTPException(400, detail={"code": "missing_partner_credentials"})
    redirect_base = _shopee_redirect_base()
    if not redirect_base:
        raise HTTPException(400, detail={"code": "missing_shopee_redirect_uri"})

    state = token_urlsafe(32)
    session.add(
        OAuthState(
            state=state,
            platform=IntegrationPlatform.SHOPEE,
            store_id=integ.store_id,
            user_id=user.id,
            code_verifier=str(integ.id),  # threads integration_id to callback
            expires_at=datetime.now(UTC) + timedelta(minutes=SHOPEE_STATE_TTL_MIN),
        )
    )
    await session.commit()
    url = ShopeeClient.authorize_url(
        partner_id=partner_id,
        partner_key=partner_key,
        redirect=f"{redirect_base}/{state}",
        use_sandbox=settings.shopee_use_sandbox,
    )
    return OAuthStartOut(url=url, state=state)


@router.get("/shopee/callback/{state}")
async def shopee_oauth_callback(
    session: Annotated[AsyncSession, Depends(get_session)],
    state: str,
    code: Annotated[str, Query(...)],
    shop_id: Annotated[str | None, Query()] = None,
):
    settings = get_settings()
    row = (
        await session.execute(select(OAuthState).where(OAuthState.state == state))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(400, detail={"code": "state_not_found"})
    if row.consumed_at is not None:
        raise HTTPException(400, detail={"code": "state_consumed"})
    if row.expires_at < datetime.now(UTC):
        raise HTTPException(400, detail={"code": "state_expired"})
    if row.platform != IntegrationPlatform.SHOPEE:
        raise HTTPException(400, detail={"code": "state_platform_mismatch"})
    # Histórico: reconectar conta de marketplace fica no nome de quem pediu.
    await identificar_por_id(session, row.user_id)
    if not shop_id:
        raise HTTPException(400, detail={"code": "missing_shop_id"})

    integ: Integration | None = None
    if row.code_verifier:
        try:
            integ_id = UUID(row.code_verifier)
        except ValueError:
            integ_id = None
        if integ_id is not None:
            integ = (
                await session.execute(select(Integration).where(Integration.id == integ_id))
            ).scalar_one_or_none()
    if integ is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})

    creds = decrypt_json(integ.credentials) if integ.credentials else {}
    partner_id = str(creds.get("partner_id") or settings.shopee_partner_id or "").strip()
    partner_key = str(creds.get("partner_key") or settings.shopee_partner_key or "").strip()
    if not partner_id or not partner_key:
        raise HTTPException(400, detail={"code": "missing_partner_credentials"})

    try:
        new_creds = await ShopeeClient.exchange_code(
            code,
            shop_id,
            partner_id=partner_id,
            partner_key=partner_key,
            use_sandbox=settings.shopee_use_sandbox,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("shopee_exchange_failed", err=str(e), integration_id=str(integ.id))
        raise HTTPException(400, detail={"code": "exchange_failed", "err": str(e)[:200]}) from e

    # Merge exchanged tokens over the existing creds (keeps partner_id/key and
    # any manually-entered fields), then stamp expiry so both the refresh cron
    # and on-demand refresh pick it up.
    creds.update(new_creds)
    integ.credentials = encrypt_json(creds)
    exp = creds.get("expires_at")
    integ.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC) if exp else None
    integ.status = "active"
    integ.last_error = None
    row.consumed_at = datetime.now(UTC)
    await session.commit()

    company_id = await _company_id_for(session, integ.store_id)
    suffix = f"/companies/{company_id}" if company_id else "/integrations"
    return RedirectResponse(
        f"{settings.app_url}{suffix}?oauth=ok&platform=shopee",
        status_code=302,
    )


@router.get("/{integration_id}/bling-stores", response_model=BlingStoresOut)
async def list_bling_stores(
    integration_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("integracoes", "view"))],
) -> BlingStoresOut:
    i = (await session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
    if i is None:
        raise HTTPException(404, detail={"code": "integration_not_found"})
    if i.platform != IntegrationPlatform.BLING:
        raise HTTPException(400, detail={"code": "not_bling"})
    creds = decrypt_json(i.credentials)
    client = BlingClient(creds, on_token_refresh=_make_token_save_callback(session, i), integration_id=i.id)
    lojas = await client.list_lojas()
    items = [
        BlingStoreOut(
            id=int(loja.get("id")),
            nome=loja.get("nome") or loja.get("descricao"),
            descricao=loja.get("descricao"),
        )
        for loja in lojas
        if loja.get("id") is not None
    ]
    return BlingStoresOut(items=items)
