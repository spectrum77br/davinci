"""Produtos › botão ATUALIZAR (17/11/2026, services/produtos_botoes).

M-1037 (17/12/2026): a tela Produtos, o POST /api/produtos/atualizar e o job dele
(`run_atualizar`) saíram. Ficam aqui as partes que o Atualizar por conta
(services/atualizar_contas) e o Vincular continuam usando: a leitura das listas,
os prazos e a trava do Flex. Só lê dos marketplaces (clientes falsos aqui).
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BackgroundJobStatus,
    Integration,
    IntegrationPlatform,
    Listing,
    ListingStatus,
    User,
    UserRole,
    UserStatus,
)
from app.security.cipher import encrypt_json
from app.services import auto_link as al
from app.services import produtos_botoes as pb
from app.services.marketplaces import amazon as amazon_mod
from app.services.marketplaces import ml as ml_mod
from app.services.marketplaces import shopee as shopee_mod
from app.services.marketplaces import tiktok as tt_mod

# ───────────────────────────── montagem ──────────────────────────────────────

_CREDS = {
    IntegrationPlatform.ML: {"access_token": "x", "user_id": 1, "expires_at": 9999999999},
    IntegrationPlatform.SHOPEE: {"access_token": "x", "shop_id": 1, "expires_at": 9999999999},
    IntegrationPlatform.TIKTOK: {
        "app_key": "k", "app_secret": "s", "access_token": "t", "shop_cipher": "c",
    },
}


async def _dono(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:dono-{uuid.uuid4().hex[:6]}@x",
        email=f"dono-{uuid.uuid4().hex[:6]}@x",
        name="Eduardo",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _conta(
    db: AsyncSession,
    dono: User,
    plataforma: IntegrationPlatform,
    nome: str,
    *,
    arquivada: bool = False,
    marca: str | None = None,
) -> Integration:
    from datetime import UTC, datetime

    creds = dict(_CREDS.get(plataforma, {"access_token": "x", "expires_at": 9999999999}))
    if marca:
        creds["marca"] = marca  # o cliente falso escolhe o que devolve por aqui
    integ = Integration(
        user_id=dono.id,
        platform=plataforma,
        name=nome,
        credentials=encrypt_json(creds),
        archived_at=datetime.now(UTC) if arquivada else None,
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


def _item_ml(ext: str, sku: str, *, status: str = "active", var: str | None = None,
             tipo: str | None = "gold_special") -> dict[str, Any]:
    return {
        "external_id": ext, "variation_id": var, "sku": sku, "title": f"anúncio {ext}",
        "price": 1000, "stock": 3, "status": status, "listing_type": tipo,
        "raw": {"id": ext, "variations": [{"id": var}] if var else []},
    }


@pytest.fixture
def lojas(monkeypatch):
    """Clientes falsos (só leitura). `lojas['ml'][marca]` = itens do ML daquela
    conta (o mesmo falso serve a lista E o Vincular, como na vida real);
    item 'ERRO' levanta. Idem shopee/tiktok/amazon."""
    dados: dict[str, dict[str, Any]] = {"ml": {}, "shopee": {}, "tiktok": {}, "amazon": {}}
    chamadas: list[tuple[str, str]] = []

    def _marca(cli) -> str:
        return str(cli.creds.get("marca") or "")

    async def _ml(self, **kw):
        chamadas.append(("ml", _marca(self)))
        for it in dados["ml"].get(_marca(self), []):
            if it == "ERRO":
                raise RuntimeError("ml_search_failed status=401 body=invalid_token")
            if callable(it):
                await it()
                continue
            yield it

    async def _shopee(self, **kw):
        chamadas.append(("shopee", _marca(self)))
        for it in dados["shopee"].get(_marca(self), []):
            yield it

    async def _tiktok(self, page_size: int = 20, page_token: str | None = None):
        chamadas.append(("tiktok", _marca(self)))
        return list(dados["tiktok"].get(_marca(self), [])), None

    async def _amazon(self, **kw):
        chamadas.append(("amazon", _marca(self)))
        for it in dados["amazon"].get(_marca(self), []):
            yield it

    monkeypatch.setattr(ml_mod.MercadoLivreClient, "list_listings", _ml)
    monkeypatch.setattr(shopee_mod.ShopeeClient, "list_listings", _shopee)
    monkeypatch.setattr(tt_mod.TikTokClient, "search_products", _tiktok)
    monkeypatch.setattr(amazon_mod.AmazonClient, "list_listings", _amazon)
    monkeypatch.setattr(al, "AUTOLINK_BACKOFF_SECONDS", [0.0, 0.0])
    monkeypatch.setattr(pb, "FLEX_ESPERA_MAX_S", 0.3)
    monkeypatch.setattr(pb, "FLEX_ESPERA_INTERVALO_S", 0.05)
    return {"dados": dados, "chamadas": chamadas}


# ───────────────────────────── a Margem ─────────────────────────────────────


@pytest.mark.asyncio
async def test_margem_continua_escolhendo_a_mesma_linha_do_sku(db: AsyncSession):
    """Achado da revisão (decisão 2): a view da Margem escolhe a linha do SKU
    por updated_at DESC. O Atualizar não pode trocar a escolhida (a leitura do
    ML não tem ordem) nem pôr na frente a linha nova de tipo NULL."""
    from app.config import get_settings
    from app.services.listings_import import _upsert_listing

    dono = await _dono(db)
    ml = await _conta(db, dono, IntegrationPlatform.ML, "ml-a")

    async def _escolhida() -> str | None:
        sc = get_settings().database_schema
        r = await db.execute(
            text(
                f'SELECT listing_type FROM "{sc}".listings WHERE integration_id = :i '  # noqa: S608
                "AND sku = 'rev9.sp' AND platform::text = 'ml' "
                "ORDER BY updated_at DESC NULLS LAST LIMIT 1"
            ),
            {"i": ml.id},
        )
        return r.scalar()

    def n(ext: str, tipo: str) -> dict:
        return {"external_id": ext, "sku": "rev9.sp", "title": "t", "status": "active",
                "listing_type": tipo, "raw": {"id": ext}}

    # importação antiga: o clássico gravado por último é o que a Margem usa
    await _upsert_listing(db, user_id=dono.id, integ=ml, norm=n("MLB1", "gold_pro"))
    await db.commit()
    await asyncio.sleep(0.05)
    await _upsert_listing(db, user_id=dono.id, integ=ml, norm=n("MLB2", "gold_special"))
    await db.commit()
    antes = await _escolhida()
    assert antes == "gold_special"
    # o Atualizar lê na ordem inversa e acha um anúncio NOVO do mesmo SKU
    for ext, tipo in (("MLB2", "gold_special"), ("MLB1", "gold_pro"), ("MLB3", "gold_pro")):
        await asyncio.sleep(0.05)
        r = await _upsert_listing(
            db, user_id=dono.id, integ=ml, norm=n(ext, tipo),
            criar_encerrado=False, manter_tipo_ml=True,
        )
        await db.commit()
    assert r == "created"
    assert await _escolhida() == antes
    novo = (await db.execute(select(Listing).where(Listing.external_id == "MLB3"))).scalar_one()
    assert novo.listing_type is None


# ───────────────────── prazos e textos ─────────────────────────────────────


@pytest.mark.asyncio
async def test_tiktok_pagina_lenta_vira_erro_e_teto_de_paginas(monkeypatch):
    tt = tt_mod.TikTokClient(dict(_CREDS[IntegrationPlatform.TIKTOK]))

    async def _lenta(page_size: int = 20, page_token: str | None = None):
        await asyncio.sleep(5)
        return [], None

    monkeypatch.setattr(tt, "search_products", _lenta)
    with pytest.raises(TimeoutError, match="passou de"):
        async for _ in tt.list_listings(page_timeout=0.1):
            pass

    async def _sem_fim(page_size: int = 20, page_token: str | None = None):
        return [{"product_id": "P", "title": "t", "status": "ACTIVATE",
                 "skus": [{"id": "S", "seller_sku": "x", "stock": 1}]}], "mais"

    monkeypatch.setattr(tt, "search_products", _sem_fim)
    lidos = [x async for x in tt.list_listings(max_pages=3)]
    assert len(lidos) == 3 and tt.listagem_completa is False


@pytest.mark.asyncio
async def test_bling_pulado_vira_texto_no_erro():
    st, erro = pb._status_final(
        {"anuncios": {"ok": 0}, "bling": {"pulado": "rodada_automatica_em_andamento"}}
    )
    assert st == BackgroundJobStatus.FAILED
    assert "rodada_automatica" not in erro and "rodada automática" in erro


# ───────────────────── listas: encerrado, TikTok ────────────────────────────


@pytest.mark.asyncio
async def test_encerrado_desconhecido_nao_e_criado_e_conhecido_e_atualizado(
    db: AsyncSession, lojas
):
    from app.services.listings_import import importar_anuncios_conta

    dono = await _dono(db)
    ml = await _conta(db, dono, IntegrationPlatform.ML, "ml-a", marca="a")
    db.add(
        Listing(
            user_id=dono.id, integration_id=ml.id, platform=IntegrationPlatform.ML,
            external_id="MLB-VELHO", sku="x1", title="t", status=ListingStatus.ACTIVE,
        )
    )
    await db.commit()
    lojas["dados"]["ml"] = {
        "a": [
            _item_ml("MLB-VELHO", "x1", status="closed"),
            _item_ml("MLB-MORTO", "x2", status="closed", var="v1"),
            _item_ml("MLB-MORTO", "x3", status="closed", var="v2"),
            _item_ml("MLB-NOVO", "x4", var="v1"),
            _item_ml("MLB-NOVO", "x5", var="v2"),
        ]
    }
    r = await importar_anuncios_conta(db, ml)

    # Cada anúncio conta uma vez (o leitor manda uma linha por variação).
    assert (r["created"], r["updated"], r["skipped"]) == (1, 1, 1)
    rows = {x.external_id: x for x in (await db.execute(select(Listing))).scalars()}
    assert set(rows) == {"MLB-VELHO", "MLB-NOVO"}
    await db.refresh(rows["MLB-VELHO"])
    assert rows["MLB-VELHO"].status == ListingStatus.CLOSED


def test_tiktok_status_e_pagina_de_100():
    import inspect

    from app.services.marketplaces.tiktok import _tiktok_status_to_listing

    assert _tiktok_status_to_listing("ACTIVATE") == "active"
    # congelado e desativado pelo TikTok: mortos para o Vincular → encerrado
    assert _tiktok_status_to_listing("FREEZE") == "closed"
    assert _tiktok_status_to_listing("DELETED") == "closed"
    assert _tiktok_status_to_listing("PLATFORM_DEACTIVATED") == "closed"
    assert _tiktok_status_to_listing("SELLER_DEACTIVATED") == "paused"
    assert _tiktok_status_to_listing("LIVE") == "active"
    assert _tiktok_status_to_listing("PENDING") == "under_review"
    padrao = inspect.signature(tt_mod.TikTokClient.list_listings).parameters["page_size"]
    assert padrao.default == 100


@pytest.mark.asyncio
async def test_lista_do_tiktok_entra(db: AsyncSession, lojas):
    from app.services.listings_import import _client_for_listings, importar_anuncios_conta

    dono = await _dono(db)
    tt = await _conta(db, dono, IntegrationPlatform.TIKTOK, "tt-a", marca="a")
    assert isinstance(_client_for_listings(db, tt), tt_mod.TikTokClient)
    lojas["dados"]["tiktok"] = {
        "a": [
            {"product_id": "P1", "title": "t", "status": "ACTIVATE",
             "skus": [{"id": "S1", "seller_sku": "x1", "stock": 2}]},
            {"product_id": "P2", "title": "t", "status": "FREEZE",
             "skus": [{"id": "S2", "seller_sku": "x2", "stock": 0}]},
            {"product_id": "P3", "title": "t", "status": "DELETED",
             "skus": [{"id": "S3", "seller_sku": "x3", "stock": 0}]},
        ]
    }
    db.add(
        Listing(
            user_id=dono.id, integration_id=tt.id, platform=IntegrationPlatform.TIKTOK,
            external_id="P4", sku="x4", title="t", status=ListingStatus.ACTIVE,
        )
    )
    await db.commit()
    lojas["dados"]["tiktok"]["a"].append(
        {"product_id": "P4", "title": "t", "status": "PLATFORM_DEACTIVATED",
         "skus": [{"id": "S4", "seller_sku": "x4", "stock": 0}]}
    )
    r = await importar_anuncios_conta(db, tt)
    # congelado/excluído/desativado que o DaVinci não conhecia não vira linha;
    # o que já existia é atualizado (encerrado)
    assert (r["created"], r["updated"], r["skipped"]) == (1, 1, 2)
    rows = {x.external_id: x for x in (await db.execute(select(Listing))).scalars()}
    for x in rows.values():
        await db.refresh(x)
    assert {k: v.status for k, v in rows.items()} == {
        "P1": ListingStatus.ACTIVE,
        "P4": ListingStatus.CLOSED,
    }


@pytest.mark.asyncio
async def test_jobs_do_flex_que_esperam_a_trava_saem_sem_erro_na_ultima_tentativa(
    db: AsyncSession, monkeypatch
):
    """Enquanto o Atualizar segura a trava, o gancho do pedido Flex e a
    aprovação tentam de novo a cada 1 min; na ÚLTIMA tentativa saem sem erro
    (antes: 'max retries exceeded' no arq) e deixam para a varredura — a
    aprovação continua valendo e o desligar sai na rodada seguinte do cron."""
    from arq import Retry

    from app import worker
    from app.services import flex_motor

    async def _ocupado(**kw):
        return {"ocupado": True, "rodou": False}

    async def _aprovado_ocupado(iid, ext, *, por=None, modo=None):
        return {"ocupado": True, "aplicado": False}

    monkeypatch.setattr(flex_motor, "rodar_motor", _ocupado)
    monkeypatch.setattr(flex_motor, "aplicar_aprovado", _aprovado_ocupado)

    with pytest.raises(Retry):
        await worker.flex_reavaliar_run({"job_try": 1})
    r = await worker.flex_reavaliar_run({"job_try": worker._FLEX_REAVALIAR_TENTATIVAS})
    assert r["fica_para_a_varredura"] is True

    iid = str(uuid.uuid4())
    with pytest.raises(Retry):
        await worker.flex_aprovado_run({"job_try": 9}, iid, "MLB1")
    r = await worker.flex_aprovado_run(
        {"job_try": worker._FLEX_APROVADO_TENTATIVAS}, iid, "MLB1"
    )
    assert r["fica_para_a_varredura"] is True
    aprovado = next(
        f for f in worker.WorkerSettings.functions
        if getattr(f, "name", None) == "flex_aprovado_run"
    )
    assert aprovado.max_tries == worker._FLEX_APROVADO_TENTATIVAS
    assert worker.WorkerSettings.max_tries == worker._FLEX_REAVALIAR_TENTATIVAS

    # O botão "Sincronizar" da tela Flex (achado da revisão): ocupado não sai
    # mais calado — tenta de novo em 1 min, até a última, que sai sem erro.
    chamou: list[dict] = []

    async def _ocupado_manual(**kw):
        chamou.append(kw)
        return {"ocupado": True, "rodou": False}

    monkeypatch.setattr(flex_motor, "rodar_motor", _ocupado_manual)
    with pytest.raises(Retry):
        await worker.flex_motor_run({"job_try": 1}, None)
    r = await worker.flex_motor_run({"job_try": worker._FLEX_MOTOR_RUN_TENTATIVAS}, None)
    assert r["fica_para_a_varredura"] is True
    assert chamou[0]["reler_contas"] is True and chamou[0]["origem"] == "manual"
    botao = next(
        f for f in worker.WorkerSettings.functions
        if getattr(f, "name", None) == "flex_motor_run"
    )
    assert botao.max_tries == worker._FLEX_MOTOR_RUN_TENTATIVAS
