"""Atualizar por conta (M-160, 29/11/2026): ler os anúncios só das contas
escolhidas — uma leitura por loja — e vincular pelo SKU só nelas, numa tarefa
com andamento e uma rodada por vez.

O que estes testes garantem (pedido M-160, itens 1–5, e as regras da leva):
- a rota recusa lista vazia, monta as contas pela régua do botão (o corpo só
  estreita), dá 409 com a frase em português e devolve o id na hora;
- UMA leitura por conta (o adaptador do Vincular, com o coletor das variações),
  só nas contas escolhidas; Carrefour vincula pela lista SÓ na conta; sem leitor
  = pulada; não lê o Bling, não grava a `listings` do ML/Shopee, não envia
  estoque, não move o vínculo manual;
- a trava do Flex só no ML/Shopee e solta assim que eles terminam; Flex ou a
  rodada da Shopee ocupados = contas puladas;
- prazo por conta e teto da tarefa: cortada = incompleta (não marca "sumiu"),
  sem tempo = não lida; interrompida = FAILED com um detalhe por conta;
- o andamento em GET /api/jobs/{id} (total/processed em contas, em leitura,
  anúncios lidos, vínculos criados e movidos) e o detalhe por conta.

Nenhum marketplace é chamado: leitores falsos nas classes dos clientes.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    Integration,
    IntegrationPlatform,
    Listing,
    ListingStatus,
    Product,
    ProductLink,
    User,
    UserRole,
    UserStatus,
)
from app.security.cipher import encrypt_json
from app.services import anuncios_variacoes as av
from app.services import atualizar_contas as ac
from app.services import auto_link as al
from app.services import produtos_botoes as pb
from app.services.advisory_lock import SYNC_NAMESPACE, frase_da_massa
from app.services.job_details import load_job_details
from app.services.marketplaces import amazon as amazon_mod
from app.services.marketplaces import carrefour as carrefour_mod
from app.services.marketplaces import ml as ml_mod
from app.services.marketplaces import shopee as shopee_mod
from app.services.marketplaces import tiktok as tt_mod

P = IntegrationPlatform

# ───────────────────────────── montagem ──────────────────────────────────────

_CREDS = {
    P.ML: {"access_token": "x", "user_id": 1, "expires_at": 9999999999},
    P.SHOPEE: {"access_token": "x", "shop_id": 1, "expires_at": 9999999999},
    P.TIKTOK: {"app_key": "k", "app_secret": "s", "access_token": "t", "shop_cipher": "c"},
    P.AMAZON: {"refresh_token": "r", "lwa_client_id": "c", "lwa_client_secret": "s"},
    P.CARREFOUR: {"api_key": "k"},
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
    creds = dict(_CREDS.get(plataforma, {"access_token": "x", "expires_at": 9999999999}))
    creds["marca"] = marca or nome  # o leitor falso escolhe o que devolve por aqui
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


async def _job(db: AsyncSession, dono: User, contas: list[Integration]) -> BackgroundJob:
    job = BackgroundJob(
        type=BackgroundJobType.IMPORT_LISTINGS,
        status=BackgroundJobStatus.PENDING,
        created_by=dono.id,
        total=len(contas),
        payload={"trigger": ac.TRIGGER, "integration_ids": [str(c.id) for c in contas]},
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job


def _item(ext: str, sku: str, *, var: str | None = None, stock: int = 3) -> dict[str, Any]:
    return {
        "external_id": ext,
        "variation_id": var,
        "sku": sku,
        "title": f"anúncio {ext}",
        "price": 1000,
        "stock": stock,
        "status": "active",
        "listing_type": "gold_special",
        "raw": {"id": ext},
    }


def _amazon(sku: str, asin: str, stock: int = 5) -> dict[str, Any]:
    return {
        "external_id": sku,
        "variation_id": asin,
        "sku": sku,
        "external_sku": sku,
        "title": f"amazon {sku}",
        "stock": stock,
        "status": "active",
        "status_loja": "Active",
        "asin": asin,
        "raw": {},
    }


@pytest.fixture
def lojas(monkeypatch):
    """Leitores falsos (só leitura), por conta (`creds['marca']`). Cada item
    pode ser um dict, 'ERRO' (levanta) ou uma corrotina (roda no meio da
    leitura). Todos dizem que leram até o fim, como os de verdade."""
    dados: dict[str, dict[str, list]] = {
        "ml": {},
        "shopee": {},
        "tiktok": {},
        "amazon": {},
        "carrefour": {},
    }
    chamadas: list[tuple[str, str]] = []

    def _marca(cli) -> str:
        return str(cli.creds.get("marca") or "")

    async def _itens(plat: str, cli):
        chamadas.append((plat, _marca(cli)))
        for it in dados[plat].get(_marca(cli), []):
            if it == "ERRO":
                raise RuntimeError(f"{plat}_list_failed status=401 body=invalid_token")
            if callable(it):
                await it()
                continue
            yield it

    async def _ml(self, **kw):
        self.listagem_completa = False
        async for it in _itens("ml", self):
            yield it
        self.listagem_completa = True

    async def _shopee(self, **kw):
        self.leitura_inteira = False
        self.revisao_lida = kw.get("ao_ler_em_revisao") is not None
        self.itens_sem_modelos = []
        async for it in _itens("shopee", self):
            yield it
        self.leitura_inteira = True

    async def _tiktok(self, page_size: int = 20, page_token: str | None = None):
        chamadas.append(("tiktok", _marca(self)))
        return list(dados["tiktok"].get(_marca(self), [])), None

    async def _amz(self, **kw):
        self.leitura_inteira = False
        async for it in _itens("amazon", self):
            yield it
        self.leitura_inteira = True

    async def _cf(self, **kw):
        self.leitura_inteira = False
        async for it in _itens("carrefour", self):
            yield it
        self.leitura_inteira = True

    monkeypatch.setattr(ml_mod.MercadoLivreClient, "list_listings", _ml)
    monkeypatch.setattr(shopee_mod.ShopeeClient, "list_listings", _shopee)
    monkeypatch.setattr(tt_mod.TikTokClient, "search_products", _tiktok)
    monkeypatch.setattr(amazon_mod.AmazonClient, "list_listings", _amz)
    monkeypatch.setattr(carrefour_mod.CarrefourClient, "list_listings", _cf)
    monkeypatch.setattr(al, "AUTOLINK_BACKOFF_SECONDS", [0.0, 0.0])
    monkeypatch.setattr(pb, "FLEX_ESPERA_MAX_S", 0.3)
    monkeypatch.setattr(pb, "FLEX_ESPERA_INTERVALO_S", 0.05)

    # Nada de enviar estoque nem de ler o Bling nesta tarefa.
    enviou: list[str] = []

    async def _nao_envia(self, *a, **kw):
        enviou.append(type(self).__name__)
        raise AssertionError("o Atualizar por conta não envia estoque")

    for cls in (
        ml_mod.MercadoLivreClient,
        shopee_mod.ShopeeClient,
        tt_mod.TikTokClient,
        amazon_mod.AmazonClient,
        carrefour_mod.CarrefourClient,
    ):
        monkeypatch.setattr(cls, "update_stock", _nao_envia)

    async def _sem_bling(*a, **kw):
        raise AssertionError("o Atualizar por conta não lê o Bling")

    from app.services import bling_produtos_novos

    monkeypatch.setattr(bling_produtos_novos, "importar_produtos_novos_com_trava", _sem_bling)
    return {"dados": dados, "chamadas": chamadas, "enviou": enviou}


async def _detalhes(db: AsyncSession, job_id) -> dict[str, dict]:
    itens, _ = await load_job_details(db, job_id)
    return {d["conta"]: d for d in itens if d.get("etapa") == "conta"}


async def _trava_presa(chave: int) -> bool:
    """Alguém segura a trava (olha o pg_locks, sem tentar pegá-la)."""
    async with session_scope() as s:
        return bool(
            (
                await s.execute(
                    text(
                        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' "
                        "AND granted AND database = (SELECT oid FROM pg_database "
                        "WHERE datname = current_database()) "
                        "AND classid::bigint = :ns AND objid::bigint = :k AND objsubid = 2"
                    ),
                    {"ns": SYNC_NAMESPACE, "k": chave},
                )
            ).scalar()
        )


async def _variacoes(db: AsyncSession, integ_id) -> dict[tuple[str, str], dict]:
    rows = (
        (
            await db.execute(
                text(
                    "SELECT external_id, COALESCE(variation_id, '') AS v, sumiu_em, visto_em"
                    " FROM listing_variations WHERE integration_id = :i"
                ),
                {"i": integ_id},
            )
        )
        .mappings()
        .all()
    )
    return {(r["external_id"], r["v"]): dict(r) for r in rows}


async def _leituras(db: AsyncSession, integ_id) -> list[dict]:
    rows = (
        (
            await db.execute(
                text(
                    "SELECT origem, resultado, motivo, lidas, job_id FROM listing_leituras"
                    " WHERE integration_id = :i ORDER BY iniciou_em"
                ),
                {"i": integ_id},
            )
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


def _pool_falso() -> AsyncMock:
    pool = AsyncMock()
    pool.enqueue_job = AsyncMock(return_value=type("J", (), {"job_id": "arq-1"}))
    return pool


# ───────────────────────────── a rota ────────────────────────────────────────


@pytest.mark.asyncio
async def test_lista_vazia_e_recusada(client: AsyncClient, db: AsyncSession, auth_as: Callable):
    auth_as(await _dono(db))
    pool = _pool_falso()
    with patch("app.routers.anuncios.get_arq_sync_pool", return_value=pool):
        r = await client.post("/api/anuncios/atualizar-contas", json={"integration_ids": []})
    assert r.status_code == 400
    d = r.json()["detail"]
    assert d["code"] == "sem_contas" and "Marque ao menos uma conta" in d["message"]
    pool.enqueue_job.assert_not_awaited()
    assert (await db.execute(select(func.count(BackgroundJob.id)))).scalar() == 0


@pytest.mark.asyncio
async def test_sem_produtos_editar_da_403(
    client: AsyncClient, make_user: Callable, auth_as: Callable
):
    u = await make_user(role=UserRole.USER, permissions={"produtos": {"view": True}})
    auth_as(u)
    r = await client.post(
        "/api/anuncios/atualizar-contas", json={"integration_ids": [str(uuid.uuid4())]}
    )
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_regua_do_servidor_so_estreita(
    client: AsyncClient, db: AsyncSession, auth_as: Callable
):
    """O corpo só estreita: arquivada, Bling e id que não existe ficam de fora
    (contados em `ignoradas`); a tarefa sai com as que passaram e o id volta
    na hora."""
    dono = await _dono(db)
    auth_as(dono)
    kia = await _conta(db, dono, P.AMAZON, "kia")
    ml = await _conta(db, dono, P.ML, "atlas")
    arquivada = await _conta(db, dono, P.ML, "counhago", arquivada=True)
    bling = await _conta(db, dono, P.BLING, "bling")
    pool = _pool_falso()
    corpo = {
        "integration_ids": [
            str(kia.id),
            str(arquivada.id),
            str(bling.id),
            str(uuid.uuid4()),
            str(kia.id),
            str(ml.id),
        ],
        "modo": "por_conta",
    }
    with patch("app.routers.anuncios.get_arq_sync_pool", return_value=pool):
        r = await client.post("/api/anuncios/atualizar-contas", json=corpo)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["contas"] == 2 and out["com_leitor"] == 2 and out["ignoradas"] == 3
    nome, job_id, ids = pool.enqueue_job.await_args.args
    assert nome == "atualizar_contas_run" and job_id == out["job_id"]
    assert ids == [str(kia.id), str(ml.id)]
    job = await db.get(BackgroundJob, uuid.UUID(out["job_id"]))
    assert job.type == BackgroundJobType.IMPORT_LISTINGS
    assert job.status == BackgroundJobStatus.PENDING and job.total == 2
    assert job.payload["trigger"] == "atualizar_por_conta"
    assert job.payload["integration_ids"] == ids and job.payload["modo"] == "por_conta"
    assert len(job.payload["ignoradas"]) == 3
    assert job.arq_job_id == "arq-1"


@pytest.mark.asyncio
async def test_vendedor_de_equipe_so_atualiza_as_contas_da_equipe(
    client: AsyncClient, db: AsyncSession, make_user: Callable, auth_as: Callable
):
    from app.models.pricing import StoreInfo

    dono = await _dono(db)
    londres = await _conta(db, dono, P.ML, "ml-londres")
    israel = await _conta(db, dono, P.ML, "ml-israel")
    for integ, equipe in ((londres, 101), (israel, 102)):
        db.add(
            StoreInfo(
                user_id=dono.id,
                platform="ml",
                account_name=integ.name,
                integration_id=integ.id,
                sales_team=equipe,
            )
        )
    await db.commit()
    vendedor = await make_user(
        role=UserRole.USER, permissions={"produtos": {"view": True, "edit": True}}
    )
    vendedor.sales_teams = [101]
    await db.commit()
    auth_as(vendedor)

    pool = _pool_falso()
    with patch("app.routers.anuncios.get_arq_sync_pool", return_value=pool):
        r = await client.post(
            "/api/anuncios/atualizar-contas",
            json={"integration_ids": [str(londres.id), str(israel.id)]},
        )
    assert r.status_code == 201, r.text
    assert pool.enqueue_job.await_args.args[2] == [str(londres.id)]
    assert r.json()["ignoradas"] == 1

    # Só a conta de outra equipe → nada passa na régua.
    await db.execute(BackgroundJob.__table__.delete())
    await db.commit()
    with patch("app.routers.anuncios.get_arq_sync_pool", return_value=_pool_falso()):
        r = await client.post(
            "/api/anuncios/atualizar-contas", json={"integration_ids": [str(israel.id)]}
        )
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "sem_contas"
    assert "fora da sua equipe" in r.json()["detail"]["message"]


@pytest.mark.asyncio
async def test_so_contas_sem_leitor_da_400(
    client: AsyncClient, db: AsyncSession, auth_as: Callable
):
    dono = await _dono(db)
    auth_as(dono)
    shein = await _conta(db, dono, P.SHEIN, "shein-a")
    with patch("app.routers.anuncios.get_arq_sync_pool", return_value=_pool_falso()):
        r = await client.post(
            "/api/anuncios/atualizar-contas", json={"integration_ids": [str(shein.id)]}
        )
    assert r.status_code == 400
    d = r.json()["detail"]
    assert d["code"] == "sem_leitor" and "Shein" in d["message"]


@pytest.mark.asyncio
async def test_409_diz_em_portugues_o_que_esta_rodando(
    client: AsyncClient, db: AsyncSession, make_user: Callable, auth_as: Callable
):
    """Item 4: com outra rodada de massa (de QUALQUER pessoa), 409 como hoje,
    com a frase dizendo qual, de quem e desde quando."""
    dono = await _dono(db)
    kia = await _conta(db, dono, P.AMAZON, "kia")
    inicio = datetime.now(UTC) - timedelta(minutes=3)
    vincular = BackgroundJob(
        type=BackgroundJobType.AUTO_LINK,
        status=BackgroundJobStatus.RUNNING,
        created_by=dono.id,
        payload={"trigger": "botao_vincular"},
        started_at=inicio,
    )
    db.add(vincular)
    await db.commit()
    outro = await make_user(
        role=UserRole.USER, permissions={"produtos": {"view": True, "edit": True}}
    )
    auth_as(outro)
    pool = _pool_falso()
    with patch("app.routers.anuncios.get_arq_sync_pool", return_value=pool):
        r = await client.post(
            "/api/anuncios/atualizar-contas", json={"integration_ids": [str(kia.id)]}
        )
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "sync_already_running" and d["job_id"] == str(vincular.id)
    sp = ZoneInfo("America/Sao_Paulo")
    quando = inicio.astimezone(sp)
    hora = quando.strftime(
        "%H:%M" if quando.date() == datetime.now(UTC).astimezone(sp).date() else "%d/%m %H:%M"
    )
    assert d["message"] == (
        f"Já tem o Vincular rodando, de Eduardo, desde {hora}. Tente quando terminar."
    )
    pool.enqueue_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_atualizar_por_conta_rodando_trava_os_outros_botoes(
    client: AsyncClient, db: AsyncSession, auth_as: Callable
):
    """É massa como as outras: o Sincronizar todos recebe 409 dizendo
    'o Atualizar por conta'. (M-1037, 17/12/2026: o Atualizar da tela Produtos,
    que era o exemplo daqui, saiu.)"""
    dono = await _dono(db)
    auth_as(dono)
    await _conta(db, dono, P.ML, "atlas")
    db.add(
        BackgroundJob(
            type=BackgroundJobType.IMPORT_LISTINGS,
            status=BackgroundJobStatus.RUNNING,
            created_by=dono.id,
            payload={"trigger": ac.TRIGGER},
            started_at=datetime.now(UTC),
        )
    )
    await db.commit()
    with patch("app.routers.sync.get_arq_sync_pool", return_value=_pool_falso()):
        r = await client.post("/api/jobs/sync-all", json={})
    assert r.status_code == 409
    assert r.json()["detail"]["rotulo"] == "o Atualizar por conta"


def test_frase_da_massa():
    agora = datetime.now(UTC)
    sp = ZoneInfo("America/Sao_Paulo")
    f = frase_da_massa({"rotulo": "o Atualizar", "quem": "harry", "desde": agora.isoformat()})
    assert (
        f == f"Já tem o Atualizar rodando, de harry, desde {agora.astimezone(sp):%H:%M}."
        " Tente quando terminar."
    )
    ontem = agora - timedelta(days=2)
    assert f"desde {ontem.astimezone(sp):%d/%m %H:%M}" in frase_da_massa(
        {"rotulo": "o Sincronizar", "desde": ontem.isoformat()}
    )
    assert (
        frase_da_massa({"rotulo": "o Vincular"})
        == "Já tem o Vincular rodando. Tente quando terminar."
    )
    assert frase_da_massa({"rotulo": "outro disparo em andamento"}).startswith("Outra pessoa")


@pytest.mark.asyncio
async def test_contas_para_marcar(client: AsyncClient, db: AsyncSession, auth_as: Callable):
    """O menu "Por conta": A–Z, "conta · plataforma", a equipe, se tem leitor
    e a última leitura; sem arquivada nem Bling."""
    from app.models.pricing import StoreInfo

    dono = await _dono(db)
    auth_as(dono)
    kia = await _conta(db, dono, P.AMAZON, "kia")
    atlas = await _conta(db, dono, P.ML, "Atlas")
    shein = await _conta(db, dono, P.SHEIN, "b-shein")
    cf = await _conta(db, dono, P.CARREFOUR, "VR")
    await _conta(db, dono, P.ML, "arquivada", arquivada=True)
    await _conta(db, dono, P.BLING, "bling")
    db.add(
        StoreInfo(
            user_id=dono.id,
            platform="ml",
            account_name="Atlas",
            integration_id=atlas.id,
            sales_team=102,
        )
    )
    await db.commit()
    async with av.coletor_de_leitura(kia.id, P.AMAZON, origem=ac.ORIGEM) as col:
        col.terminar(completa=True)

    r = await client.get("/api/anuncios/atualizar-contas/contas")
    assert r.status_code == 200, r.text
    out = r.json()
    assert [c["rotulo"] for c in out["contas"]] == [
        # M-776: o nome do cadastro de Plataforma ("ML" hoje).
        "Atlas · ML",
        "b-shein · Shein",
        "kia · Amazon",
        "VR · Carrefour",
    ]
    por_id = {c["integration_id"]: c for c in out["contas"]}
    assert por_id[str(atlas.id)]["equipe"] == "2"
    assert por_id[str(atlas.id)]["leitor"] == "vincular"
    assert por_id[str(atlas.id)]["guarda_variacoes"] is True
    assert por_id[str(shein.id)]["tem_leitor"] is False
    assert por_id[str(cf.id)]["leitor"] == "lista"
    assert por_id[str(kia.id)]["ultima_leitura"]["origem"] == "atualizar_por_conta"
    assert por_id[str(kia.id)]["ultima_leitura"]["resultado"] == "lida_inteira"
    assert out["total"] == 4 and out["com_leitor"] == 3
    assert out["pode_atualizar"] is True and out["em_andamento"] is None


# ───────────────────────────── a tarefa ──────────────────────────────────────


@pytest.mark.asyncio
async def test_exemplo_amazon_kia_le_uma_vez_grava_e_vincula_so_nela(db: AsyncSession, lojas):
    """O exemplo do pedido: marcar só a kia da Amazon. Lê a kia UMA vez, grava
    os anúncios (variações) e vincula pelo SKU só nela; a nexus nem é lida.
    Não grava a `listings`, não envia estoque, não lê o Bling."""
    dono = await _dono(db)
    kia = await _conta(db, dono, P.AMAZON, "kia")
    nexus = await _conta(db, dono, P.AMAZON, "nexus")
    p = Product(user_id=dono.id, sku="a015", name="Fone", stock=9, situacao="A")
    db.add(p)
    await db.commit()
    lojas["dados"]["amazon"] = {
        "kia": [_amazon("a015", "B0FW5VDY42", 1641), _amazon("zz9", "B0FW5VDY43", 0)],
        "nexus": [_amazon("a015", "B0NEXUS001")],
    }
    job = await _job(db, dono, [kia])

    await ac.run_atualizar_contas(job.id, [kia.id])

    await db.refresh(job)
    assert job.status == BackgroundJobStatus.SUCCEEDED and job.error is None
    assert lojas["chamadas"] == [("amazon", "kia")]
    links = (await db.execute(select(ProductLink))).scalars().all()
    assert [
        (x.integration_id, x.external_id, x.variation_id, x.product_id, x.stock) for x in links
    ] == [(kia.id, "a015", "B0FW5VDY42", p.id, 1641)]
    assert set(await _variacoes(db, kia.id)) == {("a015", "B0FW5VDY42"), ("zz9", "B0FW5VDY43")}
    assert await _variacoes(db, nexus.id) == {}
    [leitura] = await _leituras(db, kia.id)
    assert leitura["origem"] == "atualizar_por_conta" and leitura["job_id"] == job.id
    assert leitura["resultado"] == "lida_inteira"
    assert (await db.execute(select(func.count(Listing.id)))).scalar() == 0
    assert lojas["enviou"] == []

    assert (job.total, job.processed) == (1, 1)
    r = job.result
    assert (r["contas"], r["feitas"], r["faltam"], r["em_leitura"]) == (1, 1, 0, [])
    assert r["anuncios_lidos"] == 2
    assert (r["vinculos_criados"], r["vinculos_movidos"]) == (1, 0)
    assert r["por_resultado"]["lida_inteira"] == 1 and r["fase"] == "terminou"
    assert r["vincular"]["created"] == 1 and r["vincular"]["mudancas"][0]["para"] == "a015"
    d = (await _detalhes(db, job.id))["kia"]
    assert d["resultado"] == "lida_inteira" and d["motivo"] is None
    assert d["plataforma"] == "amazon" and d["plataforma_nome"] == "Amazon"
    assert d["variacoes_guardadas"] is True and d["lidas"] == 2 and d["novas"] == 2
    assert (d["criados"], d["movidos"], d["sem_produto"]) == (1, 0, 1)


@pytest.mark.asyncio
async def test_uma_leitura_por_conta_em_cada_plataforma(db: AsyncSession, lojas):
    """ML, Shopee, TikTok e Amazon: cada conta é lida UMA vez (o Vincular é a
    leitura); o ML e a Shopee não ganham linha na `listings`."""
    dono = await _dono(db)
    contas = [
        await _conta(db, dono, P.ML, "atlas"),
        await _conta(db, dono, P.SHOPEE, "barbosa"),
        await _conta(db, dono, P.TIKTOK, "tt-a"),
        await _conta(db, dono, P.AMAZON, "kia"),
    ]
    db.add(Product(user_id=dono.id, sku="dg088.ci", name="Celular", stock=5, situacao="A"))
    await db.commit()
    lojas["dados"]["ml"] = {"atlas": [_item("MLB1", "dg088.ci", var="v1")]}
    lojas["dados"]["shopee"] = {"barbosa": [_item("22499563693", "dg088.ci", var="219623382064")]}
    lojas["dados"]["tiktok"] = {
        "tt-a": [
            {
                "product_id": "P1",
                "title": "t",
                "status": "ACTIVATE",
                "skus": [{"id": "S1", "seller_sku": "dg088.ci", "stock": 1}],
            }
        ]
    }
    lojas["dados"]["amazon"] = {"kia": [_amazon("dg088.ci", "B0X")]}
    job = await _job(db, dono, contas)

    await ac.run_atualizar_contas(job.id, [c.id for c in contas])

    await db.refresh(job)
    assert job.status == BackgroundJobStatus.SUCCEEDED, job.error
    assert sorted(lojas["chamadas"]) == sorted(
        [("ml", "atlas"), ("shopee", "barbosa"), ("tiktok", "tt-a"), ("amazon", "kia")]
    )
    assert (await db.execute(select(func.count(ProductLink.id)))).scalar() == 4
    assert (await db.execute(select(func.count(Listing.id)))).scalar() == 0
    det = await _detalhes(db, job.id)
    assert {k: v["resultado"] for k, v in det.items()} == dict.fromkeys(
        ("atlas", "barbosa", "tt-a", "kia"), "lida_inteira"
    )
    # TikTok ainda não guarda as variações (liberação por etapa): a leitura foi
    # inteira, o vínculo saiu, e o detalhe avisa.
    assert det["tt-a"]["variacoes_guardadas"] is False
    assert det["tt-a"]["aviso"] == ac.MSG_NAO_GUARDA and det["tt-a"]["lidas"] == 1
    assert det["barbosa"]["variacoes_guardadas"] is True
    assert job.result["vinculos_criados"] == 4 and job.processed == 4


@pytest.mark.asyncio
async def test_trava_do_flex_so_no_ml_e_solta_quando_ele_termina(db: AsyncSession, lojas):
    """Item 4: o ML lê com a trava do Flex; a Amazon (que o Flex não lê) segue
    lendo depois que a trava soltou, assim que o ML terminou."""
    from app.services.flex_motor import _MOTOR_LOCK_KEY

    dono = await _dono(db)
    ml = await _conta(db, dono, P.ML, "atlas")
    amz = await _conta(db, dono, P.AMAZON, "kia")
    vistos: list[tuple[str, bool]] = []

    async def _confere_ml():
        vistos.append(("ml", await _trava_presa(_MOTOR_LOCK_KEY)))

    async def _amazon_lenta():
        await asyncio.sleep(0.8)  # o ML (rápido) termina antes
        vistos.append(("amazon", await _trava_presa(_MOTOR_LOCK_KEY)))

    lojas["dados"]["ml"] = {"atlas": [_confere_ml, _item("MLB1", "x1")]}
    lojas["dados"]["amazon"] = {"kia": [_amazon_lenta, _amazon("x1", "B0X")]}
    job = await _job(db, dono, [amz, ml])

    await ac.run_atualizar_contas(job.id, [amz.id, ml.id])

    assert vistos == [("ml", True), ("amazon", False)]
    await db.refresh(job)
    assert job.result["flex"]["conseguiu"] is True and job.result["flex"]["soltou_em"]
    assert not await _trava_presa(_MOTOR_LOCK_KEY)


@pytest.mark.asyncio
async def test_flex_ocupado_pula_ml_e_shopee_e_le_o_resto(db: AsyncSession, lojas):
    from app.services.flex_motor import _MOTOR_LOCK_KEY

    dono = await _dono(db)
    ml = await _conta(db, dono, P.ML, "atlas")
    sh = await _conta(db, dono, P.SHOPEE, "barbosa")
    tt = await _conta(db, dono, P.TIKTOK, "tt-a")
    lojas["dados"]["tiktok"] = {"tt-a": []}
    job = await _job(db, dono, [ml, sh, tt])

    async with session_scope() as rodada_flex:
        await rodada_flex.execute(
            text("SELECT pg_advisory_xact_lock(:ns, :k)"),
            {"ns": SYNC_NAMESPACE, "k": _MOTOR_LOCK_KEY},
        )
        await ac.run_atualizar_contas(job.id, [ml.id, sh.id, tt.id])

    await db.refresh(job)
    det = await _detalhes(db, job.id)
    for nome in ("atlas", "barbosa"):
        assert det[nome]["resultado"] == "pulada" and det[nome]["motivo"] == pb.MSG_FLEX_OCUPADO
    assert det["tt-a"]["resultado"] == "lida_inteira"
    assert {p for p, _ in lojas["chamadas"]} == {"tiktok"}
    assert job.result["flex"]["conseguiu"] is False
    assert job.status == BackgroundJobStatus.SUCCEEDED
    assert job.error == "Atualizar por conta incompleto: 2 puladas"


@pytest.mark.asyncio
async def test_rodada_da_shopee_ocupada_pula_a_shopee(db: AsyncSession, lojas):
    from app.services.listings_import import _SHOPEE_SWEEP_LOCK_KEY

    dono = await _dono(db)
    ml = await _conta(db, dono, P.ML, "atlas")
    sh = await _conta(db, dono, P.SHOPEE, "barbosa")
    job = await _job(db, dono, [ml, sh])
    async with session_scope() as rodada:
        await rodada.execute(
            text("SELECT pg_advisory_xact_lock(:ns, :k)"),
            {"ns": SYNC_NAMESPACE, "k": _SHOPEE_SWEEP_LOCK_KEY},
        )
        await ac.run_atualizar_contas(job.id, [ml.id, sh.id])
    det = await _detalhes(db, job.id)
    assert det["barbosa"]["resultado"] == "pulada"
    assert det["barbosa"]["motivo"] == pb.MSG_SHOPEE_OCUPADA
    assert det["atlas"]["resultado"] == "lida_inteira"
    assert ("shopee", "barbosa") not in lojas["chamadas"]


@pytest.mark.asyncio
async def test_conta_que_passa_do_prazo_fica_incompleta_e_nao_marca_sumiu(
    db: AsyncSession, lojas, monkeypatch
):
    """Item 5: cortada pelo prazo da conta = incompleta, com o que já foi
    gravado; o que não veio NÃO fica "sumiu da loja". As outras contas seguem."""
    dono = await _dono(db)
    sh = await _conta(db, dono, P.SHOPEE, "barbosa")
    amz = await _conta(db, dono, P.AMAZON, "kia")
    # 1ª tarefa: a Shopee lida inteira (3 anúncios).
    lojas["dados"]["shopee"] = {"barbosa": [_item(str(n), f"s{n}") for n in (1, 2, 3)]}
    lojas["dados"]["amazon"] = {"kia": []}
    job1 = await _job(db, dono, [sh])
    await ac.run_atualizar_contas(job1.id, [sh.id])
    assert len(await _variacoes(db, sh.id)) == 3

    # 2ª: lê 1 e trava — o prazo da Shopee corta.
    monkeypatch.setattr(ac, "PRAZO_POR_PLATAFORMA", {P.SHOPEE: 0.6})
    monkeypatch.setattr(av, "LOTE", 1)

    async def _trava():
        await asyncio.sleep(30)

    lojas["dados"]["shopee"] = {"barbosa": [_item("1", "s1"), _trava]}
    job2 = await _job(db, dono, [sh, amz])
    await asyncio.wait_for(ac.run_atualizar_contas(job2.id, [sh.id, amz.id]), timeout=20)

    await db.refresh(job2)
    det = await _detalhes(db, job2.id)
    assert det["barbosa"]["resultado"] == "incompleta"
    assert det["barbosa"]["motivo"] == "cortada no limite de 0 min da conta"
    assert det["barbosa"]["contagem_parcial"] is True and det["barbosa"]["lidas"] == 1
    assert det["kia"]["resultado"] == "lida_inteira"
    assert all(v["sumiu_em"] is None for v in (await _variacoes(db, sh.id)).values())
    assert (await _leituras(db, sh.id))[-1]["resultado"] == "incompleta"
    assert job2.status == BackgroundJobStatus.SUCCEEDED
    assert job2.error == "Atualizar por conta incompleto: 1 incompleta"


@pytest.mark.asyncio
async def test_teto_da_tarefa_corta_e_deixa_nao_lida(db: AsyncSession, lojas, monkeypatch):
    """Teto da tarefa: a conta que começou perto dele leva o que sobra (e,
    cortada, fica incompleta); a que não pode mais começar fica não lida."""
    monkeypatch.setattr(ac, "CONCORRENCIA", 1)
    monkeypatch.setattr(ac, "TETO_TAREFA_S", 1.0)
    monkeypatch.setattr(ac, "MINIMO_PARA_COMECAR_S", 0.3)
    dono = await _dono(db)
    a = await _conta(db, dono, P.AMAZON, "a-kia")
    b = await _conta(db, dono, P.AMAZON, "b-nexus")

    async def _trava():
        await asyncio.sleep(30)

    lojas["dados"]["amazon"] = {"a-kia": [_trava], "b-nexus": [_amazon("x", "B0X")]}
    job = await _job(db, dono, [a, b])
    await asyncio.wait_for(ac.run_atualizar_contas(job.id, [a.id, b.id]), timeout=20)

    await db.refresh(job)
    det = await _detalhes(db, job.id)
    assert det["a-kia"]["resultado"] == "incompleta" and "teto" in det["a-kia"]["motivo"]
    assert det["b-nexus"]["resultado"] == "nao_lida"
    assert det["b-nexus"]["motivo"].startswith("não coube no tempo desta tarefa")
    assert ("amazon", "b-nexus") not in lojas["chamadas"]
    assert job.processed == job.total == 2


@pytest.mark.asyncio
async def test_carrefour_vincula_pela_lista_so_na_conta(db: AsyncSession, lojas):
    """Item 2: o Carrefour (sem leitor no Vincular) lê a lista e vincula pela
    lista SÓ na conta escolhida — a outra conta, com anúncio do mesmo SKU sem
    produto, fica como estava."""
    dono = await _dono(db)
    vr = await _conta(db, dono, P.CARREFOUR, "VR")
    outra = await _conta(db, dono, P.CARREFOUR, "outra")
    p = Product(user_id=dono.id, sku="x1", name="X", stock=4, situacao="A")
    db.add(p)
    db.add(
        Listing(
            user_id=dono.id,
            integration_id=outra.id,
            platform=P.CARREFOUR,
            external_id="OF9",
            sku="x1",
            title="t",
            status=ListingStatus.ACTIVE,
            imported_at=datetime.now(UTC),
            raw_data={"active": True},
        )
    )
    await db.commit()
    lojas["dados"]["carrefour"] = {
        "VR": [
            {
                "external_id": "OF1",
                "sku": "x1",
                "title": "oferta",
                "stock": 2,
                "status": "active",
                "raw": {"active": True},
            }
        ]
    }
    job = await _job(db, dono, [vr])
    await ac.run_atualizar_contas(job.id, [vr.id])

    links = (await db.execute(select(ProductLink))).scalars().all()
    assert [(x.integration_id, x.external_id, x.variation_id, x.product_id) for x in links] == [
        (vr.id, "OF1", None, p.id)
    ]
    da_outra = (
        await db.execute(select(Listing).where(Listing.integration_id == outra.id))
    ).scalar_one()
    await db.refresh(da_outra)
    assert da_outra.product_id is None
    assert lojas["chamadas"] == [("carrefour", "VR")]
    det = (await _detalhes(db, job.id))["VR"]
    assert det["resultado"] == "lida_inteira" and det["criados"] == 1 and det["lidas"] == 1
    await db.refresh(job)
    assert job.result["vinculos_criados"] == 1


@pytest.mark.asyncio
async def test_sem_leitor_e_arquivada_depois_do_clique_saem_puladas(db: AsyncSession, lojas):
    dono = await _dono(db)
    shein = await _conta(db, dono, P.SHEIN, "shein-a")
    ml = await _conta(db, dono, P.ML, "counhago")
    tt = await _conta(db, dono, P.TIKTOK, "tt-a")
    lojas["dados"]["tiktok"] = {"tt-a": []}
    job = await _job(db, dono, [shein, ml, tt])
    ml.archived_at = datetime.now(UTC)
    await db.commit()

    await ac.run_atualizar_contas(job.id, [shein.id, ml.id, tt.id])

    det = await _detalhes(db, job.id)
    assert det["shein-a"]["resultado"] == "pulada" and det["shein-a"]["motivo"] == ac.MSG_SEM_LEITOR
    assert (
        det["counhago"]["resultado"] == "pulada" and det["counhago"]["motivo"] == ac.MSG_ARQUIVADA
    )
    assert det["tt-a"]["resultado"] == "lida_inteira"
    assert ("ml", "counhago") not in lojas["chamadas"]


@pytest.mark.asyncio
async def test_vinculo_manual_nao_e_movido(db: AsyncSession, lojas):
    """A regra do vínculo é a do Vincular (M-158): o manual fica onde está,
    mesmo com o SKU da loja sendo de outro produto."""
    from app.models.product import ORIGEM_MANUAL

    dono = await _dono(db)
    ml = await _conta(db, dono, P.ML, "atlas")
    a = Product(user_id=dono.id, sku="a1", name="A", stock=1, situacao="A")
    b = Product(user_id=dono.id, sku="b1", name="B", stock=1, situacao="A")
    db.add_all([a, b])
    await db.commit()
    link = ProductLink(
        user_id=dono.id,
        product_id=a.id,
        integration_id=ml.id,
        platform=P.ML,
        external_id="MLB1",
        variation_id="v1",
        external_sku="b1",
        stock=7,
        origem=ORIGEM_MANUAL,
    )
    db.add(link)
    await db.commit()
    lojas["dados"]["ml"] = {"atlas": [_item("MLB1", "b1", var="v1")]}
    job = await _job(db, dono, [ml])
    await ac.run_atualizar_contas(job.id, [ml.id])

    await db.refresh(link)
    assert (link.product_id, link.stock) == (a.id, 7)
    d = (await _detalhes(db, job.id))["atlas"]
    assert d["manual_mantido"] == 1 and d["movidos"] == 0


@pytest.mark.asyncio
async def test_conta_com_erro_nao_derruba_as_outras(db: AsyncSession, lojas):
    dono = await _dono(db)
    boa = await _conta(db, dono, P.AMAZON, "kia")
    ruim = await _conta(db, dono, P.AMAZON, "vr")
    lojas["dados"]["amazon"] = {"kia": [_amazon("x", "B0X")], "vr": ["ERRO"]}
    job = await _job(db, dono, [boa, ruim])
    await ac.run_atualizar_contas(job.id, [boa.id, ruim.id])

    await db.refresh(job)
    det = await _detalhes(db, job.id)
    assert det["kia"]["resultado"] == "lida_inteira"
    assert det["vr"]["resultado"] == "erro" and "invalid_token" in det["vr"]["motivo"]
    assert det["vr"]["dica"] == "reconectar a conta em Integrações"
    # O Vincular tenta 3 vezes (cada uma é uma leitura), como sempre.
    assert lojas["chamadas"].count(("amazon", "vr")) == al.AUTOLINK_MAX_TRIES
    assert job.status == BackgroundJobStatus.SUCCEEDED
    assert job.result["vincular"]["pending_integrations"] == 1


@pytest.mark.asyncio
async def test_nenhuma_conta_lida_vira_failed(db: AsyncSession, lojas):
    dono = await _dono(db)
    ruim = await _conta(db, dono, P.AMAZON, "vr")
    lojas["dados"]["amazon"] = {"vr": ["ERRO"]}
    job = await _job(db, dono, [ruim])
    await ac.run_atualizar_contas(job.id, [ruim.id])
    await db.refresh(job)
    assert job.status == BackgroundJobStatus.FAILED
    assert job.error == "nenhuma conta lida: 1 com erro"
    assert job.finished_at is not None


@pytest.mark.asyncio
async def test_andamento_durante_a_leitura(db: AsyncSession, lojas, monkeypatch):
    """Item 3: durante a leitura, GET /api/jobs/{id} mostra a conta em leitura,
    quantas faltam e os anúncios já lidos (ao vivo)."""
    monkeypatch.setattr(ac, "ANDAMENTO_INTERVALO_S", 0.05)
    monkeypatch.setattr(av, "LOTE", 1)
    dono = await _dono(db)
    sh = await _conta(db, dono, P.SHOPEE, "barbosa")
    tt = await _conta(db, dono, P.TIKTOK, "tt-a")
    lojas["dados"]["tiktok"] = {"tt-a": []}
    monkeypatch.setattr(ac, "CONCORRENCIA", 1)
    visto: dict[str, Any] = {}

    async def _olha():
        await asyncio.sleep(0.3)
        async with session_scope() as s:
            j = await s.get(BackgroundJob, job.id)
            visto.update(result=dict(j.result), processed=j.processed, total=j.total)

    lojas["dados"]["shopee"] = {"barbosa": [_item("1", "s1"), _item("2", "s2"), _olha]}
    job = await _job(db, dono, [sh, tt])
    await ac.run_atualizar_contas(job.id, [sh.id, tt.id])

    r = visto["result"]
    assert (visto["total"], visto["processed"]) == (2, 0)
    assert r["fase"] == "lendo" and r["faltam"] == 2 and r["conta_atual"] == "barbosa"
    assert [x["conta"] for x in r["em_leitura"]] == ["barbosa"]
    assert r["anuncios_lidos"] == 2
    await db.refresh(job)
    assert job.processed == 2 and job.result["anuncios_lidos"] == 2


@pytest.mark.asyncio
async def test_interrompida_vira_failed_com_detalhe_de_todas_e_solta_o_flex(
    db: AsyncSession, lojas, monkeypatch
):
    from app.services.flex_motor import _MOTOR_LOCK_KEY

    monkeypatch.setattr(ac, "CONCORRENCIA", 1)
    dono = await _dono(db)
    ml = await _conta(db, dono, P.ML, "atlas")
    amz = await _conta(db, dono, P.AMAZON, "kia")
    entrou = asyncio.Event()

    async def _trava():
        entrou.set()
        await asyncio.sleep(30)

    lojas["dados"]["ml"] = {"atlas": [_trava]}
    job = await _job(db, dono, [ml, amz])
    tarefa = asyncio.create_task(ac.run_atualizar_contas(job.id, [ml.id, amz.id]))
    await asyncio.wait_for(entrou.wait(), timeout=10)
    assert await _trava_presa(_MOTOR_LOCK_KEY)
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarefa

    await db.refresh(job)
    assert job.status == BackgroundJobStatus.FAILED
    assert job.error == "interrompido (timeout/reinício)"
    det = await _detalhes(db, job.id)
    assert (
        det["atlas"]["resultado"] == "incompleta" and det["atlas"]["motivo"] == ac.MSG_PAROU_NO_MEIO
    )
    assert det["kia"]["resultado"] == "nao_lida" and det["kia"]["motivo"] == ac.MSG_INTERROMPIDA
    assert job.processed == 2 and job.result["fase"] == "interrompida"
    assert not await _trava_presa(_MOTOR_LOCK_KEY)


@pytest.mark.asyncio
async def test_rodada_repetida_com_job_terminado_nao_faz_nada(db: AsyncSession, lojas):
    dono = await _dono(db)
    kia = await _conta(db, dono, P.AMAZON, "kia")
    lojas["dados"]["amazon"] = {"kia": []}
    job = await _job(db, dono, [kia])
    await ac.run_atualizar_contas(job.id, [kia.id])
    await db.refresh(job)
    fim = job.finished_at
    lojas["chamadas"].clear()
    await ac.run_atualizar_contas(job.id, [kia.id])  # o arq rodando de novo
    await db.refresh(job)
    assert job.finished_at == fim and lojas["chamadas"] == []
    assert len(await _detalhes(db, job.id)) == 1


@pytest.mark.asyncio
async def test_worker_sem_contas_vira_failed(db: AsyncSession):
    from app.worker import atualizar_contas_run

    dono = await _dono(db)
    job = await _job(db, dono, [])
    await atualizar_contas_run({}, str(job.id), [])
    await db.refresh(job)
    assert job.status == BackgroundJobStatus.FAILED and job.error == "sem_contas"


@pytest.mark.asyncio
async def test_vinculo_pela_lista_restrito_nao_mexe_no_global(db: AsyncSession):
    """Os parâmetros novos de `_link_by_sku` e `_create_product_links_for_matched`
    só estreitam: lista vazia não faz nada; sem o parâmetro, todas as contas
    (a rotina das 02h/14h), como antes."""
    from app.services.listings_import import _create_product_links_for_matched, _link_by_sku

    dono = await _dono(db)
    a = await _conta(db, dono, P.CARREFOUR, "a")
    b = await _conta(db, dono, P.CARREFOUR, "b")
    db.add(Product(user_id=dono.id, sku="x1", name="X", stock=4, situacao="A"))
    for integ in (a, b):
        db.add(
            Listing(
                user_id=dono.id,
                integration_id=integ.id,
                platform=P.CARREFOUR,
                external_id=f"OF-{integ.name}",
                sku="x1",
                title="t",
                status=ListingStatus.ACTIVE,
                imported_at=datetime.now(UTC),
            )
        )
    await db.commit()
    assert await _link_by_sku(db, integration_ids=[]) == 0
    assert await _create_product_links_for_matched(db, integration_ids=[]) == 0
    assert await _link_by_sku(db, integration_ids=[a.id]) == 1
    assert await _create_product_links_for_matched(db, integration_ids=[a.id]) == 1
    assert await _link_by_sku(db) == 1  # a b, que faltava
    assert await _create_product_links_for_matched(db) == 1
    await db.commit()
    assert (await db.execute(select(func.count(ProductLink.id)))).scalar() == 2
