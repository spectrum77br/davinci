"""Produto marcado nos Shorts do YouTube (01/12/2026).

O robô do Mac marca no Studio o anúncio que esta porta escolhe. O que estes
testes travam:

- a escolha do anúncio: Mercado Livre da loja preferida (catálogo antes), e
  outra loja ML só com anúncio de CATÁLOGO; nunca anúncio pausado, sem
  estoque ou morto;
- a fila: só YouTube publicado das contas configuradas, do mais novo pro mais
  antigo, sem entregar duas vezes o mesmo vídeo enquanto o robô trabalha;
- o resultado: marcado/ja_tinha saem da fila; falhou volta até 3 vezes.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as app_db
from app.config import get_settings
from app.models import (
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Marca,
    MarketingCreative,
    MarketingCreativeFile,
    MarketingPostagem,
    Product,
    ProductLink,
    RedeSocial,
    User,
)
from app.security.cipher import encrypt_json
from app.services.marketing import youtube_produtos as svc

LEASE = "/api/marketing/youtube-produtos/lease"
TOKEN = "token-do-robo-yt-0123456789"  # noqa: S105 — token de teste
H = {"X-Agent-Token": TOKEN}


@pytest.fixture(autouse=True)
def _config(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "marketing_agent_token", TOKEN)
    monkeypatch.setattr(s, "youtube_produtos_contas", "CharlotsMalas")
    monkeypatch.setattr(s, "youtube_produtos_loja_preferida", "Poofy")


async def _loja_ml(db: AsyncSession, user: User, nome: str) -> Integration:
    integ = Integration(
        user_id=user.id,
        platform=IntegrationPlatform.ML,
        name=nome,
        credentials=encrypt_json({"access_token": "x"}),
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


async def _anuncio(
    db: AsyncSession,
    user: User,
    integ: Integration,
    *,
    item: str,
    sku: str,
    estoque: int = 10,
    catalogo: bool = False,
    status: str = "active",
    tipo: str = "gold_special",
    morto: bool = False,
) -> ProductLink:
    p = Product(user_id=user.id, sku=f"{sku}-{uuid.uuid4().hex[:6]}", name=f"Mala {sku}")
    db.add(p)
    await db.flush()
    link = ProductLink(
        user_id=user.id,
        product_id=p.id,
        integration_id=integ.id,
        platform=IntegrationPlatform.ML,
        external_id=item,
        external_sku=sku,
        listing_title=f"Mala {item}",
        listing_type=tipo,
        stock=estoque,
        catalog_listing=catalogo,
        anuncio_status=status,
        last_sync_status=LinkSyncStatus.OK,
        morto_desde=datetime.now(UTC) if morto else None,
    )
    db.add(link)
    await db.commit()
    return link


async def _canal(db: AsyncSession, conta: str = "CharlotsMalas") -> tuple[Marca, RedeSocial]:
    marca = Marca(nome=f"Poofy {conta}", slug=f"poofy-{conta.lower()}")
    db.add(marca)
    await db.flush()
    rede = RedeSocial(marca_id=marca.id, plataforma="youtube", conta=conta, ativo=True)
    db.add(rede)
    await db.commit()
    return marca, rede


async def _post(
    db: AsyncSession,
    marca: Marca,
    rede: RedeSocial,
    *,
    sku: str | None,
    video: str,
    status: str = "publicado",
    plataforma: str = "youtube",
    quando: datetime | None = None,
) -> MarketingPostagem:
    c = MarketingCreative(
        modelo=f"Balão {video}", marca=marca.slug, marca_id=marca.id, aprovado=True, sku=sku
    )
    db.add(c)
    await db.flush()
    f = MarketingCreativeFile(
        creative_id=c.id,
        file_name="v.mp4",
        file_mime="video/mp4",
        file_rel=f"creatives/{c.id}/v.mp4",
    )
    db.add(f)
    await db.flush()
    p = MarketingPostagem(
        creative_id=c.id,
        file_id=f.id,
        rede_social_id=rede.id,
        plataforma=plataforma,
        conta=rede.conta,
        status=status,
        post_external_id=video if status == "publicado" else None,
        post_url=f"https://youtu.be/{video}" if status == "publicado" else None,
        publicado_em=quando or datetime.now(UTC),
    )
    db.add(p)
    await db.commit()
    return p


# ═══════════════════════════════════════════════════ a escolha do anúncio


def test_url_do_ml():
    assert svc.url_ml("MLB7896675910") == "https://produto.mercadolivre.com.br/MLB-7896675910"
    assert svc.url_ml("mlb-123") == "https://produto.mercadolivre.com.br/MLB-123"


async def test_loja_preferida_ganha_mesmo_sem_catalogo_e_com_menos_estoque(db, make_user):
    user = await make_user()
    poofy = await _loja_ml(db, user, "Poofy")
    kfa = await _loja_ml(db, user, "kfa")
    await _anuncio(db, user, kfa, item="MLB2", sku="b098.20", estoque=900, catalogo=True)
    await _anuncio(db, user, poofy, item="MLB1", sku="b098.20", estoque=5, catalogo=False)
    a = await svc.anuncio_para_sku(db, "b098.20", loja_preferida="Poofy")
    assert a is not None and a.external_id == "MLB1" and a.loja == "Poofy"


async def test_na_preferida_o_catalogo_vem_antes_e_o_premium_desempata(db, make_user):
    user = await make_user()
    poofy = await _loja_ml(db, user, " Poofy ")  # o nome em produção às vezes vem com espaço
    await _anuncio(db, user, poofy, item="MLB10", sku="b017.20", estoque=99, catalogo=False)
    await _anuncio(db, user, poofy, item="MLB11", sku="b017.20", estoque=5, catalogo=True)
    await _anuncio(
        db, user, poofy, item="MLB12", sku="b017.20", estoque=5, catalogo=True, tipo="gold_pro"
    )
    a = await svc.anuncio_para_sku(db, "B017.20", loja_preferida="poofy")
    assert a is not None and a.external_id == "MLB12" and a.catalogo


async def test_outra_loja_so_entra_com_catalogo(db, make_user):
    user = await make_user()
    kfa = await _loja_ml(db, user, "kfa")
    forpaper = await _loja_ml(db, user, "forpaper")
    await _anuncio(db, user, kfa, item="MLB20", sku="b086.24", estoque=500, catalogo=False)
    assert await svc.anuncio_para_sku(db, "b086.24", loja_preferida="Poofy") is None
    await _anuncio(db, user, forpaper, item="MLB21", sku="b086.24", estoque=3, catalogo=True)
    a = await svc.anuncio_para_sku(db, "b086.24", loja_preferida="Poofy")
    assert a is not None and a.external_id == "MLB21"


@pytest.mark.parametrize(
    ("kwargs"),
    [
        {"status": "paused"},
        {"estoque": 0},
        {"morto": True},
    ],
)
async def test_nunca_anuncio_pausado_sem_estoque_ou_morto(db, make_user, kwargs):
    user = await make_user()
    poofy = await _loja_ml(db, user, "Poofy")
    await _anuncio(db, user, poofy, item="MLB30", sku="b055.24", catalogo=True, **kwargs)
    assert await svc.anuncio_para_sku(db, "b055.24", loja_preferida="Poofy") is None


async def test_shopee_nao_entra(db, make_user):
    user = await make_user()
    loja = Integration(
        user_id=user.id,
        platform=IntegrationPlatform.SHOPEE,
        name="Poofy",
        credentials=encrypt_json({}),
    )
    db.add(loja)
    await db.commit()
    p = Product(user_id=user.id, sku="b098.20-x", name="Mala")
    db.add(p)
    await db.flush()
    db.add(
        ProductLink(
            user_id=user.id,
            product_id=p.id,
            integration_id=loja.id,
            platform=IntegrationPlatform.SHOPEE,
            external_id="58203357733",
            external_sku="b098.20",
            stock=10,
            catalog_listing=True,
            anuncio_status="active",
            last_sync_status=LinkSyncStatus.OK,
        )
    )
    await db.commit()
    assert await svc.anuncio_para_sku(db, "b098.20", loja_preferida="Poofy") is None


# ═══════════════════════════════════════════════════════════ a fila


async def test_sem_token_a_porta_fica_fechada(client: AsyncClient):
    assert (await client.post(LEASE, json={})).status_code == 401
    assert (
        await client.post(LEASE, json={}, headers={"X-Agent-Token": "chute"})
    ).status_code == 401


async def test_lease_entrega_o_mais_novo_com_os_anuncios_e_nao_repete(client, db, make_user):
    user = await make_user()
    poofy = await _loja_ml(db, user, "Poofy")
    await _anuncio(db, user, poofy, item="MLB1", sku="b098.20", catalogo=True)
    await _anuncio(db, user, poofy, item="MLB2", sku="b017.20", catalogo=True)
    marca, rede = await _canal(db)
    agora = datetime.now(UTC)
    velho = await _post(
        db, marca, rede, sku="b017.20", video="velho", quando=agora - timedelta(days=3)
    )
    novo = await _post(db, marca, rede, sku="b098.20, b017.20", video="novo", quando=agora)

    r = await client.post(LEASE, json={"limite": 1}, headers=H)
    assert r.status_code == 200
    (item,) = r.json()["itens"]
    assert item["postagem_id"] == str(novo.id)
    assert item["video_id"] == "novo"
    assert [a["external_id"] for a in item["anuncios"]] == ["MLB1", "MLB2"]
    assert item["anuncios"][0]["url"] == "https://produto.mercadolivre.com.br/MLB-1"

    # O mesmo vídeo não volta enquanto o robô trabalha; vem o próximo.
    r = await client.post(LEASE, json={"limite": 5}, headers=H)
    assert [i["postagem_id"] for i in r.json()["itens"]] == [str(velho.id)]
    r = await client.post(LEASE, json={"limite": 5}, headers=H)
    assert r.json()["itens"] == []


async def test_lease_so_youtube_publicado_das_contas_configuradas(client, db, make_user):
    user = await make_user()
    poofy = await _loja_ml(db, user, "Poofy")
    await _anuncio(db, user, poofy, item="MLB1", sku="b098.20", catalogo=True)
    marca, rede = await _canal(db)
    _m2, outra = await _canal(db, conta="uranyx_br")
    await _post(db, marca, rede, sku="b098.20", video="agendado", status="agendado")
    await _post(db, marca, rede, sku="b098.20", video="ig", plataforma="instagram")
    await _post(db, _m2, outra, sku="b098.20", video="uranyx")
    ok = await _post(db, marca, rede, sku="b098.20", video="certo")
    r = await client.post(LEASE, json={"limite": 10}, headers=H)
    assert [i["postagem_id"] for i in r.json()["itens"]] == [str(ok.id)]


async def test_sem_anuncio_sai_marcado_e_volta_depois_de_7_dias(client, db, make_user):
    user = await make_user()
    await _loja_ml(db, user, "Poofy")
    marca, rede = await _canal(db)
    p = await _post(db, marca, rede, sku="b055.24", video="sorriso")
    r = await client.post(LEASE, json={"limite": 5}, headers=H)
    assert r.json()["itens"] == []
    await db.refresh(p)
    estado = p.opcoes[svc.CHAVE]
    assert estado["status"] == "sem_anuncio" and estado["skus"] == ["b055.24"]
    agora = datetime.now(UTC)
    assert not svc.precisa(p, agora + timedelta(days=6))
    assert svc.precisa(p, agora + timedelta(days=7, minutes=1))


async def test_pego_volta_a_fila_depois_do_prazo(db, make_user):
    user = await make_user()
    poofy = await _loja_ml(db, user, "Poofy")
    await _anuncio(db, user, poofy, item="MLB1", sku="b098.20", catalogo=True)
    marca, rede = await _canal(db)
    p = await _post(db, marca, rede, sku="b098.20", video="v")
    agora = datetime.now(UTC)
    assert (
        len(
            await svc.lease(
                db, contas=["CharlotsMalas"], loja_preferida="Poofy", limite=5, agora=agora
            )
        )
        == 1
    )
    assert (
        await svc.lease(db, contas=["CharlotsMalas"], loja_preferida="Poofy", limite=5, agora=agora)
        == []
    )
    depois = agora + timedelta(minutes=31)
    assert (
        len(
            await svc.lease(
                db, contas=["CharlotsMalas"], loja_preferida="Poofy", limite=5, agora=depois
            )
        )
        == 1
    )
    await db.refresh(p)
    assert p.opcoes[svc.CHAVE]["status"] == "pego"


# ═══════════════════════════════════════════════════════════ o resultado


async def test_marcado_sai_da_fila_e_falhou_tenta_3_vezes(client, db, make_user):
    user = await make_user()
    poofy = await _loja_ml(db, user, "Poofy")
    await _anuncio(db, user, poofy, item="MLB1", sku="b098.20", catalogo=True)
    marca, rede = await _canal(db)
    p = await _post(db, marca, rede, sku="b098.20", video="v")

    for n in range(1, 4):
        (item,) = (await client.post(LEASE, json={}, headers=H)).json()["itens"]
        r = await client.post(
            f"/api/marketing/youtube-produtos/{item['postagem_id']}/resultado",
            json={"status": "falhou", "erro": "não achei o botão"},
            headers=H,
        )
        assert r.status_code == 200 and r.json()["estado"]["tentativas"] == n
    # Na 3ª falha para de tentar sozinho.
    assert (await client.post(LEASE, json={}, headers=H)).json()["itens"] == []

    r = await client.post(
        f"/api/marketing/youtube-produtos/{p.id}/resultado",
        json={"status": "marcado", "itens": ["MLB1"]},
        headers=H,
    )
    assert r.json()["estado"]["status"] == "marcado"
    await db.refresh(p)
    assert not svc.precisa(p, datetime.now(UTC) + timedelta(days=30))


async def test_resultado_de_postagem_que_nao_existe_404(client):
    r = await client.post(
        f"/api/marketing/youtube-produtos/{uuid.uuid4()}/resultado",
        json={"status": "marcado"},
        headers=H,
    )
    assert r.status_code == 404


async def test_coleta_de_metricas_aberta_nao_trava_o_robo(client, db, make_user):
    """A coleta noturna de métricas segura FOR KEY SHARE (FK) em cada postagem
    por ~7 min; o lease não pode pular o post nem o resultado esperar."""
    user = await make_user()
    poofy = await _loja_ml(db, user, "Poofy")
    await _anuncio(db, user, poofy, item="MLB1", sku="b098.20", catalogo=True)
    marca, rede = await _canal(db)
    p = await _post(db, marca, rede, sku="b098.20", video="v")

    async with app_db.engine.connect() as outra:
        await outra.begin()
        await outra.execute(
            text("select 1 from marketing_postagens where id = :i for key share"), {"i": p.id}
        )
        (item,) = (await client.post(LEASE, json={}, headers=H)).json()["itens"]
        r = await asyncio.wait_for(
            client.post(
                f"/api/marketing/youtube-produtos/{item['postagem_id']}/resultado",
                json={"status": "marcado", "itens": ["MLB1"]},
                headers=H,
            ),
            timeout=10,
        )
        assert r.json()["estado"]["status"] == "marcado"
        await outra.rollback()
