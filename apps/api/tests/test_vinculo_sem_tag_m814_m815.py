"""M-814 (vínculo pelo código sem a tag, chave DESLIGADA) e M-815 (menu novo do Atualizar).

O que estes testes garantem:
- a chave ANUNCIOS_VINCULO_SEM_TAG nasce DESLIGADA e, desligada, cada leitor (Shopee, ML, TikTok,
  Amazon) e o "Só vincular" fazem exatamente o de hoje: só o código EXATO, sem nem ler a lista de
  tags (o índice novo não é montado);
- ligada: anúncio ATIVO sem vínculo cujo código sem a tag é o código exato de um produto ATIVO e
  SEM tag vincula (dg1010.pi → dg1010; kit dg110.pi+a001.pi → dg110+a001 que existe). Nunca com
  produto com tag, inativo, excluído no ERP ou de código repetido; nunca anúncio pausado/inativo
  (Amazon "Inactive" também); desfeito à mão continua desfeito; vínculo que já existe não muda;
- "Só vincular" (modo so_vincular) usa os anúncios já lidos, sem chamar a loja;
- "Anúncios novos" (modo novos): Shopee e TikTok leem só o que mudou desde a última leitura que
  foi até o fim e a leitura fecha SEMPRE incompleta (nada vira "sumiu"); sem marco, lê inteira;
- a hora da última leitura passa a existir também para TikTok/Temu/Carrefour/Magalu;
- "Um anúncio" lê só aquele número em cada conta, grava as variações, vincula, e não grava a lista
  do robô do Flex nem envia estoque;
- "ao abrir a aba": nada com a chave desligada; ligada, só quem edita Produtos, uma vez a cada
  10 min, e só com a trava de massa livre.

Nenhuma loja é chamada: leitores falsos nas classes dos clientes.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    Integration,
    IntegrationPlatform,
    Listing,
    Product,
    ProductLink,
    User,
    UserRole,
    UserStatus,
)
from app.models.product import VinculoDesfeito
from app.models.produto_cadastro import CHAVE_TAG_ENVIO, ProdutoCadastro, ProdutoCadastroTipo
from app.security.cipher import encrypt_json
from app.services import anuncios_variacoes as av
from app.services import atualizar_contas as ac
from app.services import auto_link as al
from app.services import produtos_botoes as pb
from app.services import sku_tag_envio
from app.services import vinculo_sem_tag as vst
from app.services.marketplaces import amazon as amazon_mod
from app.services.marketplaces import ml as ml_mod
from app.services.marketplaces import shopee as shopee_mod
from app.services.marketplaces import tiktok as tt_mod

P = IntegrationPlatform
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")

_CREDS = {
    P.ML: {"access_token": "x", "user_id": 1, "expires_at": 9999999999},
    P.SHOPEE: {"access_token": "x", "shop_id": 1, "expires_at": 9999999999},
    P.TIKTOK: {"app_key": "k", "app_secret": "s", "access_token": "t", "shop_cipher": "c"},
    P.AMAZON: {"refresh_token": "r", "lwa_client_id": "c", "lwa_client_secret": "s"},
}


# ───────────────────────────── montagem ──────────────────────────────────────


@pytest.fixture
def chave(monkeypatch):
    """Liga/desliga a chave nesta rodada de teste (volta sozinha no fim)."""

    def _set(valor: bool) -> None:
        monkeypatch.setattr(get_settings(), "anuncios_vinculo_sem_tag", valor)

    _set(False)
    return _set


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


async def _conta(db: AsyncSession, dono: User, plataforma: P, nome: str) -> Integration:
    creds = dict(_CREDS[plataforma])
    creds["marca"] = nome
    integ = Integration(
        user_id=dono.id, platform=plataforma, name=nome, credentials=encrypt_json(creds)
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


async def _tags(db: AsyncSession) -> None:
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    await db.commit()


async def _produtos(db: AsyncSession, dono: User) -> dict[str, Product]:
    """O catálogo do caso do Harry, com as pegadinhas da REGRA SEM TAG."""
    dados = [
        ("sku-ok", "A"),  # casa pelo código exato (hoje)
        ("dg1010", "A"),  # o exemplo do pedido
        ("dg110+a001", "A"),  # o kit sem tag que já existe
        ("dg3030.pi", "A"),  # só existe COM tag → nunca
        ("dg4040", "I"),  # inativo → nunca
        ("dg5050", "A"),  # dois com o mesmo código → ambíguo
        ("DG5050", "A"),
        ("dg7070", "A"),  # o anúncio dele está pausado
        ("dg8080", "A"),  # o anúncio dele foi desfeito à mão
        ("dg9090", None),  # situação desconhecida → não é "ativo"
    ]
    out = {}
    for sku, sit in dados:
        p = Product(user_id=dono.id, sku=sku, name=sku, stock=4, situacao=sit)
        db.add(p)
        out[sku] = p
    await db.commit()
    return out


def _item(ext: str, sku: str, *, var: str | None = None, status: str = "active") -> dict:
    return {
        "external_id": ext,
        "variation_id": var,
        "sku": sku,
        "title": f"anúncio {ext}",
        "price": 1000,
        "stock": 3,
        "status": status,
        "listing_type": "gold_special",
        "raw": {"id": ext},
    }


def _anuncios_do_caso() -> list[dict]:
    return [
        _item("1", "SKU-OK", var="1"),
        _item("2", "dg1010.pi", var="2"),
        _item("3", "dg110.pi + a001.pi", var="3"),
        _item("4", "dg3030.sp", var="4"),
        _item("5", "dg4040.pi", var="5"),
        _item("6", "dg5050.pi", var="6"),
        _item("7", "dg7070.pi", var="7", status="paused"),
        _item("8", "dg8080.pi", var="8"),
        _item("9", "dg9090.pi", var="9"),
        _item("10", "dg1010.xx", var="10"),  # ".xx" não é tag da lista → nada
    ]


@pytest.fixture
def lojas(monkeypatch):
    """Leitores falsos (só leitura) por conta (`creds['marca']`). Guarda os parâmetros com que
    cada leitura foi chamada (para o "Anúncios novos")."""
    dados: dict[str, dict[str, list]] = {"ml": {}, "shopee": {}, "tiktok": {}, "amazon": {}}
    chamadas: list[tuple[str, str, dict]] = []

    def _marca(cli) -> str:
        return str(cli.creds.get("marca") or "")

    async def _ml(self, **kw):
        chamadas.append(("ml", _marca(self), kw))
        self.listagem_completa = False
        for it in dados["ml"].get(_marca(self), []):
            yield it
        self.listagem_completa = True

    async def _shopee(self, **kw):
        chamadas.append(("shopee", _marca(self), kw))
        self.leitura_inteira = False
        self.revisao_lida = kw.get("ao_ler_em_revisao") is not None
        self.itens_sem_modelos = []
        for it in dados["shopee"].get(_marca(self), []):
            yield it
        self.paginas_ate_o_fim = True
        self.leitura_inteira = kw.get("update_time_from") is None

    async def _tiktok(self, page_size: int = 20, page_token=None, update_time_ge=None):
        chamadas.append(("tiktok", _marca(self), {"update_time_ge": update_time_ge}))
        return list(dados["tiktok"].get(_marca(self), [])), None

    async def _amz(self, **kw):
        chamadas.append(("amazon", _marca(self), kw))
        self.leitura_inteira = False
        for it in dados["amazon"].get(_marca(self), []):
            yield it
        self.leitura_inteira = True

    monkeypatch.setattr(ml_mod.MercadoLivreClient, "list_listings", _ml)
    monkeypatch.setattr(shopee_mod.ShopeeClient, "list_listings", _shopee)
    monkeypatch.setattr(tt_mod.TikTokClient, "search_products", _tiktok)
    monkeypatch.setattr(amazon_mod.AmazonClient, "list_listings", _amz)
    monkeypatch.setattr(al, "AUTOLINK_BACKOFF_SECONDS", [0.0, 0.0])
    monkeypatch.setattr(pb, "FLEX_ESPERA_MAX_S", 0.3)
    monkeypatch.setattr(pb, "FLEX_ESPERA_INTERVALO_S", 0.05)

    enviou: list[str] = []

    async def _nao_envia(self, *a, **kw):
        enviou.append(type(self).__name__)
        raise AssertionError("nada desta rodada envia estoque")

    for cls in (
        ml_mod.MercadoLivreClient,
        shopee_mod.ShopeeClient,
        tt_mod.TikTokClient,
        amazon_mod.AmazonClient,
    ):
        monkeypatch.setattr(cls, "update_stock", _nao_envia)

    async def _sem_bling(*a, **kw):
        raise AssertionError("não lê o Bling")

    from app.services import bling_produtos_novos

    monkeypatch.setattr(bling_produtos_novos, "importar_produtos_novos_com_trava", _sem_bling)
    return {"dados": dados, "chamadas": chamadas, "enviou": enviou}


@pytest.fixture
def tags_contadas(monkeypatch):
    """Conta quantas vezes a lista de tags foi lida (a chave desligada nem lê)."""
    vezes = {"n": 0}
    original = sku_tag_envio.tags_de_envio

    async def _conta(session):
        vezes["n"] += 1
        return await original(session)

    monkeypatch.setattr(sku_tag_envio, "tags_de_envio", _conta)
    return vezes


async def _job(
    db: AsyncSession, dono: User, contas: list[Integration], modo: str | None = None
) -> BackgroundJob:
    payload: dict[str, Any] = {
        "trigger": ac.TRIGGER,
        "integration_ids": [str(c.id) for c in contas],
    }
    if modo:
        payload["modo"] = modo
    job = BackgroundJob(
        type=BackgroundJobType.IMPORT_LISTINGS,
        status=BackgroundJobStatus.PENDING,
        created_by=dono.id,
        total=len(contas),
        payload=payload,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job


async def _vinculos(db: AsyncSession, integ: Integration) -> dict[str, str]:
    rows = (
        await db.execute(
            select(ProductLink.external_id, Product.sku)
            .join(Product, Product.id == ProductLink.product_id)
            .where(ProductLink.integration_id == integ.id)
        )
    ).all()
    return {str(ext): str(sku) for ext, sku in rows}


async def _leituras(db: AsyncSession, integ_id) -> list[dict]:
    rows = (
        (
            await db.execute(
                text(
                    "SELECT origem, resultado, motivo, lidas, iniciou_em FROM listing_leituras"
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


# ───────────────────────────── a régua (sem banco) ───────────────────────────


def test_chave_nasce_desligada():
    assert Settings.model_fields["anuncios_vinculo_sem_tag"].default is False


def test_codigo_sem_tag_peca_a_peca():
    assert vst.codigo_sem_tag("DG1010.PI", TAGS) == "dg1010"
    assert vst.codigo_sem_tag(" dg110.pi + a001.pi ", TAGS) == "dg110+a001"
    assert vst.codigo_sem_tag("dg110.pi+a001", TAGS) == "dg110+a001"
    assert vst.codigo_sem_tag("a003", TAGS) == "a003"
    assert vst.codigo_sem_tag("dg1010.xx", TAGS) == "dg1010.xx"
    assert vst.produto_sem_tag("dg1010", TAGS) is True
    assert vst.produto_sem_tag("dg1010.pi", TAGS) is False
    assert vst.produto_sem_tag("dg110+a001.ci", TAGS) is False


def test_indice_so_produto_ativo_sem_tag_e_unico():
    class _P:
        def __init__(self, sku, situacao="A"):
            self.sku, self.situacao = sku, situacao

    ok, kit, com_tag = _P("dg1010"), _P("dg110+a001"), _P("dg3030.pi")
    idx = vst.IndiceSemTag(
        [ok, kit, com_tag, _P("dg4040", "I"), _P("dg5050"), _P("DG5050"), _P("z9"), _P("x1", None)],
        fora=["z9"],
        tags=TAGS,
    )
    assert idx.resolve("dg1010.pi") == (ok, "match")
    assert idx.resolve("DG110.PI+A001.PI") == (kit, "match")
    assert idx.resolve("dg3030.sp") == (None, "not_found")  # produto só com tag
    assert idx.resolve("dg3030.pi")[0] is None  # nem com a mesma tag: a regra é só sem tag
    assert idx.resolve("dg4040.pi") == (None, "not_found")  # inativo
    assert idx.resolve("dg5050.pi") == (None, "ambiguo")
    assert idx.resolve("z9.pi") == (None, "not_found")  # excluído no cadastro do ERP
    assert idx.resolve("x1.pi") == (None, "not_found")  # situação desconhecida
    assert idx.resolve("dg110.pi+") == (None, "sem_codigo")
    assert idx.resolve("") == (None, "sem_codigo")


def test_status_do_anuncio():
    assert vst.anuncio_ativo("active") and vst.anuncio_ativo(" Active ")
    for s in ("paused", "inactive", "under_review", "closed", None, ""):
        assert not vst.anuncio_ativo(s)
    assert vst.anuncio_desativado("paused") and vst.anuncio_desativado("inactive")
    assert not vst.anuncio_desativado("closed")


# ───────────────────────────── leitores: desligada = hoje ────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("plataforma", [P.SHOPEE, P.ML])
async def test_desligada_leitura_igual_a_hoje(
    db: AsyncSession, lojas, chave, tags_contadas, plataforma
):
    """Chave desligada: só o código exato vincula e a lista de tags nem é lida; o resumo da
    leitura não ganha campo novo."""
    dono = await _dono(db)
    await _tags(db)
    prod = await _produtos(db, dono)
    integ = await _conta(db, dono, plataforma, "loja")
    lojas["dados"][plataforma.value] = {"loja": _anuncios_do_caso()}
    job = await _job(db, dono, [integ])

    await ac.run_atualizar_contas(job.id, [integ.id])

    await db.refresh(job)
    assert job.status == BackgroundJobStatus.SUCCEEDED, job.error
    assert await _vinculos(db, integ) == {"1": "sku-ok"}
    assert tags_contadas["n"] == 0
    assert "criados_sem_tag" not in job.result["vincular"]
    assert job.result["vinculos_criados"] == 1
    assert prod["dg1010"].id  # o produto existe e mesmo assim não vinculou
    assert lojas["enviou"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("plataforma", [P.SHOPEE, P.ML])
async def test_ligada_vincula_sem_tag_so_o_que_pode(db: AsyncSession, lojas, chave, plataforma):
    chave(True)
    dono = await _dono(db)
    await _tags(db)
    await _produtos(db, dono)
    integ = await _conta(db, dono, plataforma, "loja")
    db.add(
        VinculoDesfeito(
            integration_id=integ.id,
            platform=plataforma,
            external_id="8",
            variation_id="8",
        )
    )
    await db.commit()
    lojas["dados"][plataforma.value] = {"loja": _anuncios_do_caso()}
    job = await _job(db, dono, [integ])

    await ac.run_atualizar_contas(job.id, [integ.id])

    await db.refresh(job)
    assert job.status == BackgroundJobStatus.SUCCEEDED, job.error
    assert await _vinculos(db, integ) == {
        "1": "sku-ok",
        "2": "dg1010",
        "3": "dg110+a001",
    }
    assert job.result["vincular"]["criados_sem_tag"] == 2
    regras = {m["anuncio"]: m.get("regra") for m in job.result["vincular"]["mudancas"]}
    assert regras == {"1": None, "2": "sem_tag", "3": "sem_tag"}
    # nenhum produto foi criado
    assert (await db.execute(select(func.count(Product.id)))).scalar() == 10
    assert lojas["enviou"] == []


@pytest.mark.asyncio
async def test_ligada_nao_mexe_em_vinculo_que_ja_existe(db: AsyncSession, lojas, chave):
    """O anúncio que já tem vínculo (a outro produto) não é movido pela regra nova."""
    chave(True)
    dono = await _dono(db)
    await _tags(db)
    prod = await _produtos(db, dono)
    integ = await _conta(db, dono, P.ML, "loja")
    db.add(
        ProductLink(
            user_id=dono.id,
            product_id=prod["dg7070"].id,
            integration_id=integ.id,
            platform=P.ML,
            external_id="2",
            variation_id="2",
            external_sku="dg1010.pi",
        )
    )
    await db.commit()
    lojas["dados"]["ml"] = {"loja": [_item("2", "dg1010.pi", var="2")]}
    job = await _job(db, dono, [integ])

    await ac.run_atualizar_contas(job.id, [integ.id])

    assert await _vinculos(db, integ) == {"2": "dg7070"}


@pytest.mark.asyncio
@pytest.mark.parametrize("ligada", [False, True])
async def test_tiktok_e_amazon(db: AsyncSession, lojas, chave, tags_contadas, ligada):
    """TikTok e Amazon: desligada = só o exato; ligada = o sem tag no ATIVO. A Amazon "Inactive"
    (inactive) fica de fora."""
    chave(ligada)
    dono = await _dono(db)
    await _tags(db)
    await _produtos(db, dono)
    tt = await _conta(db, dono, P.TIKTOK, "tt")
    amz = await _conta(db, dono, P.AMAZON, "kia")
    lojas["dados"]["tiktok"] = {
        "tt": [
            {
                "product_id": "T1",
                "title": "t",
                "status": "ACTIVATE",
                "skus": [
                    {"id": "S1", "seller_sku": "sku-ok", "stock": 1},
                    {"id": "S2", "seller_sku": "dg1010.pi", "stock": 1},
                ],
            },
            {
                "product_id": "T2",
                "title": "t",
                "status": "SELLER_DEACTIVATED",
                "skus": [{"id": "S3", "seller_sku": "dg110.pi+a001.pi", "stock": 1}],
            },
        ]
    }

    def _amz(sku: str, asin: str, status: str = "active") -> dict:
        return {
            "external_id": sku,
            "variation_id": asin,
            "sku": sku,
            "external_sku": sku,
            "title": f"amazon {sku}",
            "stock": 5,
            "status": status,
            "status_loja": "Active" if status == "active" else "Inactive",
            "asin": asin,
            "raw": {},
        }

    lojas["dados"]["amazon"] = {
        "kia": [_amz("dg1010.pi", "B0A"), _amz("dg110.pi+a001.pi", "B0B", "inactive")]
    }
    job = await _job(db, dono, [tt, amz])

    await ac.run_atualizar_contas(job.id, [tt.id, amz.id])

    await db.refresh(job)
    assert job.status == BackgroundJobStatus.SUCCEEDED, job.error
    if ligada:
        tt_links = {
            (e, v)
            for e, v in (
                await db.execute(
                    select(ProductLink.external_id, ProductLink.variation_id).where(
                        ProductLink.integration_id == tt.id
                    )
                )
            ).all()
        }
        assert tt_links == {("T1", "S1"), ("T1", "S2")}
        assert await _vinculos(db, amz) == {"dg1010.pi": "dg1010"}
    else:
        tt_links = (
            (
                await db.execute(
                    select(ProductLink.variation_id).where(ProductLink.integration_id == tt.id)
                )
            )
            .scalars()
            .all()
        )
        assert tt_links == ["S1"]
        assert await _vinculos(db, amz) == {}
        assert tags_contadas["n"] == 0
    # TikTok ganhou a hora da leitura (M-815), sem variação guardada
    [leitura] = await _leituras(db, tt.id)
    assert leitura["resultado"] == "lida_inteira" and leitura["lidas"] == 0
    assert lojas["enviou"] == []


# ───────────────────────────── "Só vincular" ─────────────────────────────────


@pytest.mark.asyncio
async def test_so_vincular_usa_o_que_ja_foi_lido_sem_chamar_a_loja(db: AsyncSession, lojas, chave):
    """Lê a conta com a chave desligada (fica só o exato); depois, com a chave ligada, o "Só
    vincular" vincula o resto pelo que já foi lido — sem nova chamada à loja."""
    dono = await _dono(db)
    await _tags(db)
    await _produtos(db, dono)
    integ = await _conta(db, dono, P.SHOPEE, "loja")
    lojas["dados"]["shopee"] = {"loja": _anuncios_do_caso()}
    job = await _job(db, dono, [integ])
    await ac.run_atualizar_contas(job.id, [integ.id])
    assert await _vinculos(db, integ) == {"1": "sku-ok"}
    chamadas_antes = len(lojas["chamadas"])

    # Desligada: o "Só vincular" não acha mais nada (igual a hoje).
    job2 = await _job(db, dono, [integ], modo="so_vincular")
    await ac.run_atualizar_contas(job2.id, [integ.id])
    await db.refresh(job2)
    assert job2.status == BackgroundJobStatus.SUCCEEDED, job2.error
    assert await _vinculos(db, integ) == {"1": "sku-ok"}
    assert job2.result["modo"] == "so_vincular"

    chave(True)
    job3 = await _job(db, dono, [integ], modo="so_vincular")
    await ac.run_atualizar_contas(job3.id, [integ.id])
    await db.refresh(job3)
    assert job3.status == BackgroundJobStatus.SUCCEEDED, job3.error
    # (aqui o 8 não foi desfeito à mão: vincula também)
    assert await _vinculos(db, integ) == {
        "1": "sku-ok",
        "2": "dg1010",
        "3": "dg110+a001",
        "8": "dg8080",
    }
    assert job3.result["vinculos_criados"] == 3
    assert len(lojas["chamadas"]) == chamadas_antes  # a loja não foi chamada
    assert job3.result["sem_vinculo"] == 6  # os 10 lidos menos os 4 vinculados
    assert lojas["enviou"] == []


# ───────────────────────────── "Anúncios novos" ──────────────────────────────


@pytest.mark.asyncio
async def test_novos_le_so_o_que_mudou_e_fecha_incompleta(db: AsyncSession, lojas, chave):
    dono = await _dono(db)
    await _tags(db)
    await _produtos(db, dono)
    sh = await _conta(db, dono, P.SHOPEE, "sh")
    tt = await _conta(db, dono, P.TIKTOK, "tt")
    ml = await _conta(db, dono, P.ML, "ml")
    lojas["dados"]["shopee"] = {"sh": [_item("1", "sku-ok", var="1"), _item("2", "zz", var="2")]}
    lojas["dados"]["ml"] = {"ml": [_item("M1", "sku-ok")]}

    # Sem marco (nunca lida): "novos" lê a conta inteira — e mesmo assim fecha "incompleta" com o
    # motivo da leitura parcial (o "Anúncios novos" nunca é leitura inteira; serve de marco).
    job = await _job(db, dono, [sh, tt, ml], modo="novos")
    await ac.run_atualizar_contas(job.id, [sh.id, tt.id, ml.id])
    await db.refresh(job)
    assert job.status == BackgroundJobStatus.SUCCEEDED, job.error
    sh_kw = [kw for p, _m, kw in lojas["chamadas"] if p == "shopee"]
    assert sh_kw[-1].get("update_time_from") is None
    tt_kw = [kw for p, _m, kw in lojas["chamadas"] if p == "tiktok"]
    assert tt_kw[-1]["update_time_ge"] is None
    for conta in (sh, tt, ml):
        primeira = (await _leituras(db, conta.id))[-1]
        assert primeira["resultado"] == "incompleta", conta.name
        assert primeira["motivo"] == av.MOTIVO_PARCIAL, conta.name
    # A leitura parcial de propósito não é "conta com problema" no aviso do fim.
    assert job.result["contas_com_problema"] == []

    # Com marco: Shopee e TikTok leem só os mudados; fecha incompleta; nada vira "sumiu".
    lojas["dados"]["shopee"] = {"sh": [_item("1", "sku-ok", var="1")]}
    marco = (await _leituras(db, sh.id))[-1]["iniciou_em"]
    job2 = await _job(db, dono, [sh, tt, ml], modo="novos")
    await ac.run_atualizar_contas(job2.id, [sh.id, tt.id, ml.id])
    await db.refresh(job2)
    assert job2.status == BackgroundJobStatus.SUCCEEDED, job2.error
    desde = [kw for p, _m, kw in lojas["chamadas"] if p == "shopee"][-1]["update_time_from"]
    assert desde == int(marco.timestamp() - ac.FOLGA_NOVOS_S)
    assert [kw for p, _m, kw in lojas["chamadas"] if p == "tiktok"][-1]["update_time_ge"] == desde
    ultima = (await _leituras(db, sh.id))[-1]
    assert ultima["resultado"] == "incompleta" and ultima["motivo"] == av.MOTIVO_PARCIAL
    assert (await _leituras(db, tt.id))[-1]["motivo"] == av.MOTIVO_PARCIAL
    sumiu = (
        await db.execute(
            text(
                "SELECT count(*) FROM listing_variations WHERE integration_id = :i"
                " AND sumiu_em IS NOT NULL"
            ),
            {"i": sh.id},
        )
    ).scalar()
    assert sumiu == 0
    # O ML não tem leitura só dos novos: lê a conta inteira, mas fecha incompleta (nada de
    # "sumiu" nem de leitura inteira vinda do "Anúncios novos").
    ml_kw = [kw for p, _m, kw in lojas["chamadas"] if p == "ml"][-1]
    assert not {"update_time_from", "update_time_ge", "desde"} & set(ml_kw)
    ml_ultima = (await _leituras(db, ml.id))[-1]
    assert ml_ultima["resultado"] == "incompleta" and ml_ultima["motivo"] == av.MOTIVO_PARCIAL
    assert job2.result["modo"] == "novos"
    assert lojas["enviou"] == []

    # Marco de mais de 14 dias: a conta é lida inteira (sem janela de datas).
    await db.execute(text("UPDATE listing_leituras SET iniciou_em = now() - interval '20 days'"))
    await db.commit()
    job3 = await _job(db, dono, [sh], modo="novos")
    await ac.run_atualizar_contas(job3.id, [sh.id])
    assert [kw for p, _m, kw in lojas["chamadas"] if p == "shopee"][-1].get(
        "update_time_from"
    ) is None


@pytest.mark.asyncio
async def test_novos_ignora_leitura_cortada_como_marco(db: AsyncSession, lojas, chave):
    dono = await _dono(db)
    sh = await _conta(db, dono, P.SHOPEE, "sh")
    agora = datetime.now(UTC)
    for quando, resultado, motivo in (
        (agora - timedelta(days=2), "lida_inteira", None),
        (agora - timedelta(hours=1), "incompleta", "cortada no limite de tempo"),
    ):
        await db.execute(
            text(
                "INSERT INTO listing_leituras (integration_id, platform, origem, iniciou_em,"
                " terminou_em, resultado, motivo) VALUES (:i, 'shopee', 'atualizar_por_conta',"
                " :q, :q, :r, :m)"
            ),
            {"i": sh.id, "q": quando, "r": resultado, "m": motivo},
        )
    await db.commit()
    lojas["dados"]["shopee"] = {"sh": []}
    job = await _job(db, dono, [sh], modo="novos")
    await ac.run_atualizar_contas(job.id, [sh.id])
    desde = [kw for p, _m, kw in lojas["chamadas"] if p == "shopee"][-1]["update_time_from"]
    assert desde == int((agora - timedelta(days=2)).timestamp() - ac.FOLGA_NOVOS_S)


# ───────────────────────────── as rotas ──────────────────────────────────────


@pytest.mark.asyncio
async def test_contas_trazem_ultima_lida_e_a_chave(
    client: AsyncClient, db: AsyncSession, auth_as: Callable, chave
):
    dono = await _dono(db)
    auth_as(dono)
    tt = await _conta(db, dono, P.TIKTOK, "tt")
    async with av.coletor_de_leitura(tt.id, P.TIKTOK, origem=ac.ORIGEM) as col:
        col.terminar(completa=True)
    async with av.coletor_de_leitura(tt.id, P.TIKTOK, origem=ac.ORIGEM) as col:
        col.terminar(completa=False, erro="401 token")
    r = await client.get("/api/anuncios/atualizar-contas/contas")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["vinculo_sem_tag"] is False
    [c] = out["contas"]
    assert c["ultima_leitura"]["resultado"] == "erro"
    assert c["ultima_lida"]["resultado"] == "lida_inteira"
    chave(True)
    r = await client.get("/api/anuncios/atualizar-contas/contas")
    assert r.json()["vinculo_sem_tag"] is True


@pytest.mark.asyncio
async def test_vincular_ao_abrir(
    client: AsyncClient, db: AsyncSession, auth_as: Callable, make_user: Callable, chave
):
    dono = await _dono(db)
    ml = await _conta(db, dono, P.ML, "ml")
    sh = await _conta(db, dono, P.SHOPEE, "sh")
    await _conta(db, dono, P.TIKTOK, "tt")  # não guarda os lidos: fica fora
    pool = _pool_falso()

    async def _post():
        with patch("app.routers.anuncios.get_arq_sync_pool", return_value=pool):
            return await client.post("/api/anuncios/vincular-ao-abrir")

    # Desligada: nada (nem para o dono).
    auth_as(dono)
    r = await _post()
    assert r.status_code == 200 and r.json() == {
        "iniciado": False,
        "motivo": "desligado",
        "job_id": None,
    }
    chave(True)
    # Quem só vê: nada é gravado pelo clique dele.
    so_ve = await make_user(role=UserRole.USER, permissions={"produtos": {"view": True}})
    auth_as(so_ve)
    assert (await _post()).json()["motivo"] == "sem_permissao"
    # Sem Produtos: 403.
    auth_as(await make_user(role=UserRole.USER, permissions={}))
    assert (await _post()).status_code == 403
    assert (await db.execute(select(func.count(BackgroundJob.id)))).scalar() == 0
    pool.enqueue_job.assert_not_awaited()

    # Quem edita: o servidor roda o "Só vincular" nas contas que guardam os lidos.
    edita = await make_user(
        role=UserRole.USER, permissions={"produtos": {"view": True, "edit": True}}
    )
    auth_as(edita)
    r = await _post()
    out = r.json()
    assert out["iniciado"] is True, out
    job = await db.get(BackgroundJob, uuid.UUID(out["job_id"]))
    assert job.payload["modo"] == "so_vincular"
    assert job.payload["trigger"] == "vincular_ao_abrir"
    assert set(job.payload["integration_ids"]) == {str(ml.id), str(sh.id)}
    nome, job_id, ids = pool.enqueue_job.await_args.args
    assert nome == "atualizar_contas_run" and job_id == out["job_id"]

    # Logo depois: não repete (uma vez a cada 10 min).
    assert (await _post()).json()["motivo"] == "recente"


@pytest.mark.asyncio
async def test_vincular_ao_abrir_respeita_a_trava_de_massa(
    client: AsyncClient, db: AsyncSession, auth_as: Callable, chave
):
    chave(True)
    dono = await _dono(db)
    await _conta(db, dono, P.ML, "ml")
    db.add(
        BackgroundJob(
            type=BackgroundJobType.SYNC_ALL,
            status=BackgroundJobStatus.RUNNING,
            created_by=dono.id,
            payload={},
        )
    )
    await db.commit()
    auth_as(dono)
    pool = _pool_falso()
    with patch("app.routers.anuncios.get_arq_sync_pool", return_value=pool):
        r = await client.post("/api/anuncios/vincular-ao-abrir")
    assert r.json()["motivo"] == "ocupado"
    pool.enqueue_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_um_anuncio(
    client: AsyncClient,
    db: AsyncSession,
    auth_as: Callable,
    make_user: Callable,
    chave,
    monkeypatch,
):
    from app.services import atualizar_um as au

    dono = await _dono(db)
    await _tags(db)
    await _produtos(db, dono)
    a = await _conta(db, dono, P.ML, "atlas")
    b = await _conta(db, dono, P.ML, "dream")
    vistos: list[tuple[str, str]] = []

    async def _busca(session, integ, numero):
        vistos.append((integ.name, numero))
        if integ.name != "atlas" or numero != "MLB12345":
            return []
        return [
            {
                "external_id": numero,
                "variation_id": "V1",
                "sku": "sku-ok",
                "title": "Fone",
                "stock": 2,
                "status": "active",
            },
            {
                "external_id": numero,
                "variation_id": "V2",
                "sku": "dg1010.pi",
                "title": "Fone",
                "stock": 2,
                "status": "active",
            },
        ]

    monkeypatch.setattr(au, "_busca_no_marketplace", _busca)

    so_ve = await make_user(role=UserRole.USER, permissions={"produtos": {"view": True}})
    auth_as(so_ve)
    r = await client.post("/api/anuncios/atualizar-um", json={"numero": "MLB12345"})
    assert r.status_code == 403

    auth_as(dono)
    r = await client.post("/api/anuncios/atualizar-um", json={"numero": "??"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "numero_invalido"

    r = await client.post("/api/anuncios/atualizar-um", json={"numero": " mlb12345 "})
    assert r.status_code == 200, r.text
    out = r.json()
    assert sorted(vistos) == [("atlas", "MLB12345"), ("dream", "MLB12345")]
    assert out["encontrado"] is True and out["contas_procuradas"] == 2
    assert (out["lidos"], out["vinculados"], out["sem_vinculo"]) == (2, 1, 1)
    assert await _vinculos(db, a) == {"MLB12345": "sku-ok"}
    assert await _vinculos(db, b) == {}
    lv = (
        await db.execute(
            text(
                "SELECT variation_id, leitura_id FROM listing_variations"
                " WHERE integration_id = :i ORDER BY variation_id"
            ),
            {"i": a.id},
        )
    ).all()
    assert [(v, lid) for v, lid in lv] == [("V1", None), ("V2", None)]
    assert await _leituras(db, a.id) == []  # a hora da leitura da conta não muda
    assert (await db.execute(select(func.count(Listing.id)))).scalar() == 0

    # Com a chave ligada, a mesma releitura pega o sem tag.
    chave(True)
    r = await client.post("/api/anuncios/atualizar-um", json={"numero": "MLB12345"})
    out = r.json()
    assert (out["vinculados"], out["criados_sem_tag"], out["ja_vinculados"]) == (1, 1, 1)
    links = (
        await db.execute(
            select(ProductLink.variation_id, Product.sku)
            .join(Product, Product.id == ProductLink.product_id)
            .where(ProductLink.integration_id == a.id)
        )
    ).all()
    assert sorted(links) == [("V1", "sku-ok"), ("V2", "dg1010")]

    # Não achou em nenhuma conta.
    r = await client.post("/api/anuncios/atualizar-um", json={"numero": "MLB99999"})
    out = r.json()
    assert out["encontrado"] is False
    assert out["message"] == "Anúncio não encontrado em nenhuma conta."


# ───────────────────────────── o roteiro das marcas (só mostra) ─────────────────


@pytest.mark.asyncio
async def test_roteiro_dos_desfeitos_so_mostra(db: AsyncSession, capsys):
    """M-814 item 4: o roteiro mostra as marcas "desfeito à mão" de chave sem vínculo e NÃO apaga
    nenhuma (não tem opção para apagar)."""
    from scripts import m814_desfeitos_mostrar as roteiro

    dono = await _dono(db)
    integ = await _conta(db, dono, P.ML, "atlas")
    p = Product(user_id=dono.id, sku="dg1", name="x", stock=1, situacao="A")
    db.add(p)
    await db.flush()
    db.add_all(
        [
            VinculoDesfeito(integration_id=integ.id, platform=P.ML, external_id="MLB1"),
            VinculoDesfeito(integration_id=integ.id, platform=P.ML, external_id="MLB2"),
            ProductLink(
                user_id=dono.id,
                product_id=p.id,
                integration_id=integ.id,
                platform=P.ML,
                external_id="MLB2",
            ),
        ]
    )
    await db.commit()

    linhas = await roteiro.mostrar(None, None, True, True)

    assert [r["external_id"] for r in linhas] == ["MLB1"]  # o MLB2 já tem vínculo
    saida = capsys.readouterr().out
    assert "SEM vínculo hoje: 1" in saida and "nada foi apagado" in saida
    assert (await db.execute(select(func.count(VinculoDesfeito.id)))).scalar() == 2
    assert "--commit" not in (roteiro.__doc__ or "")
    assert not any(a in roteiro.main.__code__.co_consts for a in ("--commit", "--apagar"))


# ───────────────────────────── achados da revisão (13/12) ───────────────────


@pytest.mark.asyncio
async def test_vincular_linhas_pula_morto_em_revisao_e_faltou(db: AsyncSession, chave):
    """Chave DESLIGADA (só o exato): o TikTok chega já normalizado ("closed" = congelado,
    desativado ou excluído) e não ganha vínculo; em revisão na loja também não; a linha que faltou
    na última leitura (`faltou_em`) fica fora do "Só vincular"; o vínculo do ML leva o status."""
    from app.services import vincular_lidos as vl

    dono = await _dono(db)
    await _produtos(db, dono)
    tt = await _conta(db, dono, P.TIKTOK, "tt")
    sh = await _conta(db, dono, P.SHOPEE, "sh")
    ml = await _conta(db, dono, P.ML, "ml")
    regra = await vl.montar_regra(db)
    assert regra.sem_tag is None

    r = await vl.vincular_linhas(
        db,
        tt,
        regra,
        [{"external_id": "172999", "variation_id": "1", "sku": "sku-ok", "status": "closed"}],
    )
    assert r["created"] == 0 and r["mortos_nao_criados"] == 1
    r = await vl.vincular_linhas(
        db,
        sh,
        regra,
        [{"external_id": "55", "variation_id": "5", "sku": "sku-ok", "status": "under_review"}],
    )
    assert r["created"] == 0 and r["mortos_nao_criados"] == 1

    linha = {
        "external_id": "MLB1",
        "variation_id": None,
        "sku_loja": "sku-ok",
        "titulo": "t",
        "variacao_nome": "Azul",
        "estoque_loja": 3,
        "status": "active",
        "status_loja": "active",
        "status_detalhe": "x",
        "listing_type": "gold_special",
        "asin": None,
        "asin_pai": None,
        "variacoes_nao_lidas": False,
    }
    falta = dict(linha, external_id="MLB2")
    assert await av.gravar_linhas_avulsas(ml.id, P.ML, [linha, falta]) == 2
    # A leitura de um anúncio só não apaga o nome da variação já guardado.
    assert await av.gravar_linhas_avulsas(ml.id, P.ML, [dict(linha, variacao_nome=None)]) == 1
    nome = (
        await db.execute(
            text("SELECT variacao_nome FROM listing_variations WHERE external_id = 'MLB1'")
        )
    ).scalar()
    assert nome == "Azul"
    await db.execute(
        text("UPDATE listing_variations SET faltou_em = now() WHERE external_id = 'MLB2'")
    )
    await db.commit()
    r = await vl.vincular_conta(db, ml, regra)
    assert r["created"] == 1 and r["vistos"] == 1
    link = (
        await db.execute(select(ProductLink).where(ProductLink.integration_id == ml.id))
    ).scalar_one()
    assert link.external_id == "MLB1" and link.anuncio_status == "active"


@pytest.mark.asyncio
async def test_regra_sem_tag_nao_desempata_e_sem_lista_de_tags_desliga(db: AsyncSession, chave):
    from app.services import vincular_lidos as vl

    class _Idx:
        def __init__(self, produto, motivo):
            self.r = (produto, motivo)

        def resolve(self, _sku):
            return self.r

    prod = object()
    # Código de dois produtos (ambíguo pelo exato): a regra nova NÃO escolhe um.
    regra = vl.Regra(exato=_Idx(None, "ambiguo"), sem_tag=_Idx(prod, "match"))
    assert regra.decidir("dg1010.pi", "active", livre=True) == (None, "ambiguo")
    regra = vl.Regra(exato=_Idx(None, "not_found"), sem_tag=_Idx(prod, "match"))
    assert regra.decidir("dg1010.pi", "active", livre=True) == (prod, "sem_tag")
    # Ligada, mas sem a lista "Tag de envio": não dá para saber o que é sem tag → regra de hoje.
    chave(True)
    assert await vst.indice_sem_tag(db, [], []) is None


def test_ao_abrir_nao_vai_para_o_historico_e_nao_achou_mostra_erro():
    from app.historico import nomes
    from app.services import atualizar_um as au

    assert ("POST", "/api/anuncios/vincular-ao-abrir") in nomes.ROTAS_DE_ROBO
    assert au._nao_achou([]) == au.MSG_NAO_ACHOU
    texto = au._nao_achou([{"conta": "kia", "motivo": "HTTPError: 401"}])
    assert texto.startswith(au.MSG_NAO_ACHOU) and "kia (HTTPError: 401)" in texto
