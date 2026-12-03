"""Pricing push + idempotency (Fase 9b).

M-333 (03/12/2026): a fixture `ml_setup` ganhou o segmento (Celular raiz + tipo 1: o banco exige
`segment_id` na conta e na linha desde antes), o produto e o vínculo MLB1 (o resolvedor lê
product_links, não listings) e o GET /items/MLB1 que o ML faz antes do PUT. Quatro conferências
de antes da M-333 estavam velhas e foram acertadas ao que o envio faz hoje: o preço vai inteiro
(138,89 → 139), sem vínculo é "no_link" e a plataforma sem envio de preço é a Shein (a Shopee já
envia). Os testes da M-333 (envio por variação) estão no fim do arquivo.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
import pytest_asyncio
import respx
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Company,
    Integration,
    IntegrationPlatform,
    Listing,
    ListingStatus,
    Marketplace,
    PricingAccount,
    PricingOverride,
    PricingPlatform,
    PricingProduct,
    PricingPushIdempotency,
    Product,
    ProductLink,
    Segment,
    Store,
    StoreStatus,
    User,
    UserRole,
    UserStatus,
)
from app.security.cipher import encrypt_json
from app.services.marketplaces.ml import ML_API_BASE

PERM_FULL = {
    "tabela_precos": {"view": True, "edit": True, "delete": True},
    "tabela_precos_contas": {"view": True, "edit": True, "delete": True},
    "tabela_precos_produtos": {"view": True, "edit": True, "delete": True},
}


def _ml_creds() -> dict[str, Any]:
    return {
        "client_id": "x",
        "client_secret": "y",
        "access_token": "tok",
        "refresh_token": "ref",
        "user_id": 1234,
        "expires_at": int(time.time()) + 3600,
    }


# O item vivo que o ML lê antes do PUT (ml.update_price).
_ITEM_MLB1 = {"id": "MLB1", "price": 100, "status": "active", "variations": []}


@pytest_asyncio.fixture
async def user_full(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:push-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"push-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions=PERM_FULL,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def ml_setup(db: AsyncSession, user_full: User) -> dict[str, Any]:
    """Build a complete ML push scenario: company/store/integration + listing
    + pricing_account/product wired so a push has all dependencies satisfied.
    """
    # M-333: a conta e a linha precisam de segmento (Celular, tipo 1).
    raiz = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(raiz)
    await db.flush()
    folha = Segment(name="celular-1", slug="celular-1", sort_order=0, parent_id=raiz.id)
    db.add(folha)
    await db.flush()
    company = Company(razao_social="ACME", apelido="acme")
    db.add(company)
    await db.flush()
    store = Store(
        company_id=company.id,
        marketplace=Marketplace.ML,
        status=StoreStatus.ACTIVE,
    )
    db.add(store)
    await db.flush()
    integ = Integration(
        user_id=user_full.id,
        store_id=store.id,
        platform=IntegrationPlatform.ML,
        name="acme-ml",
        credentials=encrypt_json(_ml_creds()),
    )
    db.add(integ)
    await db.flush()

    listing = Listing(
        user_id=user_full.id,
        integration_id=integ.id,
        platform=IntegrationPlatform.ML,
        external_id="MLB1",
        sku="SKU-A",
        title="iPhone 15",
        status=ListingStatus.ACTIVE,
        price=10000,
        stock=5,
    )
    db.add(listing)

    account = PricingAccount(
        user_id=user_full.id,
        name="ml-acct",
        platform=PricingPlatform.ML,
        kit_number=1,
        commission=Decimal("0.10"),
        margin1=Decimal("0.20"),
        shipping1=Decimal("5.00"),
        integration_id=integ.id,
        segment_id=raiz.id,
    )
    product = PricingProduct(
        user_id=user_full.id,
        sku="SKU-A",
        name="iPhone 15",
        cost_kit1=Decimal("100.00"),
        segment_id=folha.id,
    )
    db.add(account)
    db.add(product)
    # M-333: o vínculo que o resolvedor lê (product_links).
    produto = Product(user_id=user_full.id, sku="SKU-A", name="iPhone 15")
    db.add(produto)
    await db.flush()
    db.add(
        ProductLink(
            user_id=user_full.id,
            product_id=produto.id,
            integration_id=integ.id,
            platform=IntegrationPlatform.ML,
            external_id="MLB1",
        )
    )
    await db.commit()
    await db.refresh(account)
    await db.refresh(product)
    return {"account": account, "product": product, "integration": integ, "listing": listing}


@pytest.mark.asyncio
async def test_push_single_cell_success(
    db: AsyncSession,
    client: AsyncClient,
    user_full: User,
    ml_setup: dict[str, Any],
    auth_as: Callable[[User | None], None],
):
    auth_as(user_full)
    with respx.mock(base_url=ML_API_BASE) as router:
        router.get("/items/MLB1").mock(return_value=Response(200, json=_ITEM_MLB1))
        put_route = router.put("/items/MLB1").mock(
            return_value=Response(200, json={"id": "MLB1", "price": 139})
        )
        r = await client.post(
            "/api/pricing/push",
            headers={"Idempotency-Key": "test-key-1"},
            json={
                "items": [
                    {
                        "pricing_account_id": str(ml_setup["account"].id),
                        "pricing_product_id": str(ml_setup["product"].id),
                    }
                ]
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["results"]) == 1
        item = body["results"][0]
        assert item["ok"] is True
        assert item["code"] == "ok"
        assert item["item_id"] == "MLB1"
        # O preço vai inteiro (138,89 → 139), como o envio faz hoje.
        assert Decimal(item["price"]) == Decimal("139")
        assert item["cached"] is False
        assert put_route.called
        # Verify body sent
        sent = put_route.calls[-1].request
        assert b'"price":139' in sent.content


@pytest.mark.asyncio
async def test_push_idempotent_replay_returns_cached(
    db: AsyncSession,
    client: AsyncClient,
    user_full: User,
    ml_setup: dict[str, Any],
    auth_as: Callable[[User | None], None],
):
    """B13 — duplicate POST with same Idempotency-Key returns cached
    response without re-hitting the marketplace.
    """
    auth_as(user_full)
    payload = {
        "items": [
            {
                "pricing_account_id": str(ml_setup["account"].id),
                "pricing_product_id": str(ml_setup["product"].id),
            }
        ]
    }
    with respx.mock(base_url=ML_API_BASE) as router:
        router.get("/items/MLB1").mock(return_value=Response(200, json=_ITEM_MLB1))
        put_route = router.put("/items/MLB1").mock(
            return_value=Response(200, json={"id": "MLB1"})
        )
        h = {"Idempotency-Key": "replay-1"}
        r1 = await client.post("/api/pricing/push", headers=h, json=payload)
        r2 = await client.post("/api/pricing/push", headers=h, json=payload)
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert put_route.call_count == 1
        first = r1.json()["results"][0]
        second = r2.json()["results"][0]
        assert first["cached"] is False
        assert second["cached"] is True
        assert second["price"] == first["price"]
        assert second["code"] == first["code"]

    # Verify a row in the idempotency table exists
    rows = (
        await db.execute(select(PricingPushIdempotency))
    ).scalars().all()
    assert any(r.key == "replay-1" for r in rows)


@pytest.mark.asyncio
async def test_push_listing_not_found(
    db: AsyncSession,
    client: AsyncClient,
    user_full: User,
    ml_setup: dict[str, Any],
    auth_as: Callable[[User | None], None],
):
    auth_as(user_full)
    # Mutate product SKU so no listing matches
    ml_setup["product"].sku = "MISSING-SKU"
    await db.commit()
    r = await client.post(
        "/api/pricing/push",
        json={
            "items": [
                {
                    "pricing_account_id": str(ml_setup["account"].id),
                    "pricing_product_id": str(ml_setup["product"].id),
                }
            ]
        },
    )
    assert r.status_code == 200
    item = r.json()["results"][0]
    assert item["ok"] is False
    # Sem vínculo que case: "no_link" (o código de hoje).
    assert item["code"] == "no_link"


@pytest.mark.asyncio
async def test_push_locked_cell_skipped(
    db: AsyncSession,
    client: AsyncClient,
    user_full: User,
    ml_setup: dict[str, Any],
    auth_as: Callable[[User | None], None],
):
    auth_as(user_full)
    db.add(
        PricingOverride(
            user_id=user_full.id,
            pricing_product_id=ml_setup["product"].id,
            pricing_account_id=ml_setup["account"].id,
            cell_status="locked",
            price_override=None,
        )
    )
    await db.commit()
    r = await client.post(
        "/api/pricing/push",
        json={
            "items": [
                {
                    "pricing_account_id": str(ml_setup["account"].id),
                    "pricing_product_id": str(ml_setup["product"].id),
                }
            ]
        },
    )
    item = r.json()["results"][0]
    assert item["ok"] is False
    assert item["code"] == "cell_locked"


@pytest.mark.asyncio
async def test_push_account_without_integration_returns_account_not_linked(
    db: AsyncSession,
    client: AsyncClient,
    user_full: User,
    ml_setup: dict[str, Any],
    auth_as: Callable[[User | None], None],
):
    auth_as(user_full)
    ml_setup["account"].integration_id = None
    await db.commit()
    r = await client.post(
        "/api/pricing/push",
        json={
            "items": [
                {
                    "pricing_account_id": str(ml_setup["account"].id),
                    "pricing_product_id": str(ml_setup["product"].id),
                }
            ]
        },
    )
    item = r.json()["results"][0]
    assert item["ok"] is False
    assert item["code"] == "account_not_linked"


@pytest.mark.asyncio
async def test_push_non_ml_platform_not_implemented(
    db: AsyncSession,
    client: AsyncClient,
    user_full: User,
    ml_setup: dict[str, Any],
    auth_as: Callable[[User | None], None],
):
    auth_as(user_full)
    # Re-platform integration to Shein (sem envio de preço; a Shopee já envia) → push must
    # refuse cleanly
    ml_setup["integration"].platform = IntegrationPlatform.SHEIN
    await db.commit()
    r = await client.post(
        "/api/pricing/push",
        json={
            "items": [
                {
                    "pricing_account_id": str(ml_setup["account"].id),
                    "pricing_product_id": str(ml_setup["product"].id),
                }
            ]
        },
    )
    item = r.json()["results"][0]
    assert item["ok"] is False
    assert item["code"] == "platform_not_implemented"


@pytest.mark.asyncio
async def test_grid_returns_computed_cells(
    db: AsyncSession,
    client: AsyncClient,
    user_full: User,
    ml_setup: dict[str, Any],
    auth_as: Callable[[User | None], None],
):
    auth_as(user_full)
    r = await client.get("/api/pricing/grid")
    assert r.status_code == 200
    body = r.json()
    assert len(body["accounts"]) == 1
    assert len(body["products"]) == 1
    assert len(body["cells"]) == 1
    cell = body["cells"][0]
    assert cell["source"] == "computed"
    assert Decimal(cell["price"]) == Decimal("139")


# =========================================================== M-333 / M-334: envio por variação
#
# Pedido do dono (03/12/2026, Prévia 82): "quando envia o valor ele atualiza os 2 valores [...] faça
# uma projeçao de valor do anuncio que nao tem o valor previsto e envie o valor". Na Shopee e no
# TikTok, linha do Celular, conta de kit 1 a 8, o envio pergunta ao módulo da leitura (M-331) o
# preço de cada variação e obedece; antes de gravar lê na loja o SKU/nome de cada variação (e, no
# TikTok, o nível da promoção). M-334: SKU repetido é a regra normal; "Preto + Acessorios" ligada
# a SKU sem "+" é dúvida. Só dados FALSOS: a loja é um cliente falso (nenhuma rede).

from datetime import UTC, datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from app.models import (  # noqa: E402
    AuditFinding,
    AuditFindingStatus,
    AuditRun,
    AuditUpload,
    CellStatus,
    CentroCusto,
    ListingVariation,
    ProdutoCadastro,
    ProdutoCadastroTipo,
)
from app.models.produto_cadastro import CHAVE_COMPOSICAO, CHAVE_TAG_ENVIO  # noqa: E402
from app.services.marketplaces.base import SyncResult, SyncStatus  # noqa: E402
from app.services.marketplaces.tiktok import MOTIVO_PROMOCAO_ANUNCIO_INTEIRO  # noqa: E402
from app.services.pricing import conferencia_shopee  # noqa: E402
from app.services.pricing import preco_variacao as pv  # noqa: E402
from app.services.pricing import push as push_mod  # noqa: E402
from app.services.pricing.calc import calculate  # noqa: E402
from app.services.pricing.push import push_one  # noqa: E402

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
SH = IntegrationPlatform.SHOPEE
TT = IntegrationPlatform.TIKTOK
KIT8 = "dg101.pi+a003.pi+a019.pi+a020.pi"
F112_KIT8 = "dg085.ra+a003.ra+a019.ra+a020.ra"
DUVIDA = "Vínculo em dúvida: não enviado"
NAO_CALCULADO = "Preço não calculado: não enviado"
TIKTOK_INTEIRO = f"{MOTIVO_PROMOCAO_ANUNCIO_INTEIRO}: não enviado"


class _Loja:
    """A loja falsa das duas plataformas: o SKU e o nome de cada variação AGORA
    ({(anúncio, variação): (sku, nome)}), o que foi lido e o que foi gravado."""

    def __init__(self) -> None:
        self.variacoes: dict[tuple[str, str], tuple[str | None, str | None]] = {}
        self.sem_leitura: set[str] = set()
        self.niveis: dict[str, str | None] = {}  # TikTok: produto → porquê (None = por SKU)
        self.recusar: set[tuple[str, str]] = set()
        self.limite: dict[tuple[str, str], int] = {}  # quantas recusas por limite antes de aceitar
        self.gravados: list[tuple[str, str | None, float, bool]] = []
        self.lidos: list[tuple[str, str]] = []

    def _do_anuncio(self, ext: str) -> list[tuple[str, str | None, str | None]]:
        return [(v, s, n) for (e, v), (s, n) in self.variacoes.items() if e == ext]

    def _gravar(self, ext: str, var: str | None, price: float, por_variacao: bool) -> SyncResult:
        self.gravados.append((ext, var, price, por_variacao))
        chave = (ext, var or "")
        if self.limite.get(chave):
            self.limite[chave] -= 1
            return SyncResult(status=SyncStatus.RETRYABLE, error_code="http_429")
        if chave in self.recusar:
            return SyncResult(
                status=SyncStatus.FATAL, error_code="recusado", error_detail="recusado"
            )
        return SyncResult(status=SyncStatus.OK, payload={"price": price})


class _ShopeeFalsa:
    def __init__(self, loja: _Loja) -> None:
        self.loja = loja

    async def get_model_list(self, item_id: int) -> dict:
        self.loja.lidos.append(("get_model_list", str(item_id)))
        if str(item_id) in self.loja.sem_leitura:
            raise RuntimeError("error_server: falhou")
        return {
            "model": [
                {"model_id": int(v), "model_sku": s, "model_name": n}
                for v, s, n in self.loja._do_anuncio(str(item_id))
            ]
        }

    async def update_price(self, item_id, price, *, variation_id=None, recusa_por_variacao=False):
        return self.loja._gravar(item_id, variation_id, price, recusa_por_variacao)


class _TikTokFalso:
    def __init__(self, loja: _Loja) -> None:
        self.loja = loja

    async def promocao_por_sku(self, product_ids):
        ids = list(product_ids)
        self.loja.lidos.append(("promocao_por_sku", ",".join(ids)))
        return {pid: self.loja.niveis.get(pid) for pid in ids}

    async def get_product(self, product_id: str) -> dict | None:
        self.loja.lidos.append(("get_product", product_id))
        if product_id in self.loja.sem_leitura:
            return None
        return {
            "skus": [
                {
                    "id": v,
                    "seller_sku": s,
                    "sales_attributes": [{"name": "Cor", "value_name": n}] if n else [],
                }
                for v, s, n in self.loja._do_anuncio(product_id)
            ]
        }

    async def update_discount_price(self, product_id, sku_id, price, *, exigir_sku=False):
        return self.loja._gravar(product_id, sku_id, price, exigir_sku)


@pytest.fixture
def loja(monkeypatch) -> _Loja:
    """A loja falsa no lugar do cliente de verdade e nenhuma espera de verdade."""
    falsa = _Loja()
    clientes = {SH: _ShopeeFalsa(falsa), TT: _TikTokFalso(falsa)}

    def _cliente(platform, creds, **_kw):
        assert creds == {"access_token": "tok-teste"}  # decifrou as credenciais
        return clientes[platform]

    async def _nada(_s):
        return None

    monkeypatch.setattr(push_mod, "client_for", _cliente)
    monkeypatch.setattr(conferencia_shopee, "_esperar", _nada)
    monkeypatch.setattr(push_mod.asyncio, "sleep", _nada)
    return falsa


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user) -> SimpleNamespace:
    """Celular (tipo 1) e Mala; as tags de envio e as composições Kit 1 a 8 do Celular. Contas
    kit 8 com comissão 14%, margem 35,7% e frete 35 (a "lucas mei"): Shopee, TikTok, ML e Shopee
    da Mala. Linhas: T8 (dg101: kit 1 720, kit 2 800, kit 8 1102 → 1780; kit 1 1177), F112 pro
    (dg085: kit 1 1150, kit 8 1532 → 2458; kit 1 1855), dg102 (kit 1 500, kit 8 880)."""
    admin = await make_user(role=UserRole.ADMIN)
    raizes = {
        slug: Segment(name=slug.title(), slug=slug, sort_order=i)
        for i, slug in enumerate(("celular", "mala"))
    }
    db.add_all(raizes.values())
    await db.flush()
    folhas = {
        slug: Segment(name=f"{slug} 1", slug=f"{slug}-1", sort_order=0, parent_id=r.id)
        for slug, r in raizes.items()
    }
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    composicao = ProdutoCadastroTipo(nome="Composição", chave=CHAVE_COMPOSICAO)
    centro = CentroCusto(nome="Celular", segment_id=raizes["celular"].id, fixo=True)
    db.add_all([*folhas.values(), tag, composicao, centro])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    estruturas = {
        "Kit 1": "+a001",
        "Kit 2": "+a003",
        "Kit 8": "+a003+a019+a020",
    }
    db.add_all(
        ProdutoCadastro(tipo_id=composicao.id, nome=n, centro_custo_id=centro.id, estrutura=e)
        for n, e in estruturas.items()
    )
    integ = {
        nome: Integration(
            user_id=admin.id,
            platform=plataforma,
            name=nome,
            credentials=encrypt_json({"access_token": "tok-teste"}),
        )
        for nome, plataforma in (
            ("sh", SH),
            ("tt", TT),
            ("ml", IntegrationPlatform.ML),
            ("sh_mala", SH),
        )
    }
    db.add_all(integ.values())
    await db.flush()

    def conta(nome, plataforma, raiz="celular", **campos) -> PricingAccount:
        padrao = {
            "kit_number": 8,
            "commission": Decimal("0.14"),
            "margin1": Decimal("0.357"),
            "shipping1": Decimal("35"),
        }
        return PricingAccount(
            user_id=admin.id,
            name=nome,
            platform=plataforma,
            segment_id=raizes[raiz].id,
            integration_id=integ[nome].id,
            **{**padrao, **campos},
        )

    contas = SimpleNamespace(
        sh=conta("sh", PricingPlatform.SHOPEE),
        tt=conta("tt", PricingPlatform.TIKTOK),
        ml=conta("ml", PricingPlatform.ML, listing_type="ml classico"),
        mala=conta("sh_mala", PricingPlatform.SHOPEE, raiz="mala"),
    )
    db.add_all(vars(contas).values())

    def linha(sku: str, raiz: str = "celular", **custos) -> PricingProduct:
        return PricingProduct(
            user_id=admin.id, sku=sku, name=f"Linha {sku}", segment_id=folhas[raiz].id, **custos
        )

    linhas = SimpleNamespace(
        t8=linha(
            "dg101",
            cost_kit1=Decimal("720"),
            cost_kit2=Decimal("800"),
            cost_kit8=Decimal("1102"),
        ),
        f112=linha("dg085", cost_kit1=Decimal("1150"), cost_kit8=Decimal("1532")),
        dg102=linha("dg102", cost_kit1=Decimal("500"), cost_kit8=Decimal("880")),
        mala=linha("dg101", raiz="mala", cost_kit1=Decimal("720"), cost_kit8=Decimal("1102")),
    )
    db.add_all(vars(linhas).values())
    await db.commit()
    return SimpleNamespace(admin=admin, integ=integ, contas=contas, linhas=linhas, produtos={})


async def _anuncio(
    db: AsyncSession,
    c: SimpleNamespace,
    loja: _Loja | None,
    integ: str,
    ext: str,
    variacoes: list[tuple[str, str, str | None]],
    *,
    na_listing: bool = True,
    **campos,
) -> list[ProductLink]:
    """Os vínculos (variação → SKU do produto) do anúncio; a linha de listing_variations com o
    mesmo SKU e o nome; e a loja falsa com o mesmo SKU e o mesmo nome (o teste muda depois)."""
    integracao = c.integ[integ]
    links = []
    for var, sku, nome in variacoes:
        produto = c.produtos.get(sku)
        if produto is None:
            produto = c.produtos[sku] = Product(user_id=c.admin.id, sku=sku, name=sku)
            db.add(produto)
            await db.flush()
        links.append(
            ProductLink(
                user_id=c.admin.id,
                product_id=produto.id,
                integration_id=integracao.id,
                platform=integracao.platform,
                external_id=ext,
                variation_id=var,
                **campos,
            )
        )
        if na_listing:
            db.add(
                ListingVariation(
                    integration_id=integracao.id,
                    platform=integracao.platform,
                    external_id=ext,
                    variation_id=var,
                    sku_loja=sku,
                    variacao_nome=nome,
                )
            )
        if loja is not None:
            loja.variacoes[(ext, var)] = (sku, nome)
    db.add_all(links)
    await db.commit()
    return links


async def _enviar(db: AsyncSession, c, conta, linha, key: str | None = None):
    return await push_one(
        db, user=c.admin, account_id=conta.id, product_id=linha.id, idempotency_key=key
    )


def _por_variacao(res) -> dict[tuple[str, str], tuple]:
    """(anúncio, variação) → (mensagem, preco_esperado, preco_enviado) de cada vínculo."""
    return {
        (lk["externalId"], lk["variationId"]): (
            lk["message"],
            lk.get("preco_esperado", "—"),
            lk.get("preco_enviado", "—"),
        )
        for lk in res.payload["links"]
    }


def _gravados(loja: _Loja) -> dict[tuple[str, str], float]:
    return {(e, v): p for e, v, p, _ in loja.gravados}


async def _t8_real(db, c, loja) -> None:
    """O T8 da lucas mei (03/12): 58270127108 com o kit 1 e o kit 8; 58270127117 só o kit 1."""
    await _anuncio(
        db,
        c,
        loja,
        "sh",
        "58270127108",
        [("228816745976", "dg101.pi", "Só o aparelho"), ("239451860101", KIT8, "Kit 8")],
    )
    await _anuncio(db, c, loja, "sh", "58270127117", [("300", "dg101.pi", "Preto")])


async def test_m333_exemplo_t8_lucas_mei(db: AsyncSession, cena, loja: _Loja):
    """T8, Shopee lucas mei (kit 8), célula 1780: no 58270127108 o kit 8 recebe 1780 e o
    dg101.pi 1177 (antes, 1780); o 58270127117 (comum), 1780."""
    c = cena
    await _t8_real(db, c, loja)
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8)
    assert (res.ok, res.code, res.price) == (True, "ok", Decimal("1780"))
    assert _gravados(loja) == {
        ("58270127108", "228816745976"): 1177.0,
        ("58270127108", "239451860101"): 1780.0,
        ("58270127117", "300"): 1780.0,
    }
    # Só as variações do anúncio misto vão "por variação" (recusa dentro do 200 conta).
    assert {(e, v): pv_ for e, v, _p, pv_ in loja.gravados} == {
        ("58270127108", "228816745976"): True,
        ("58270127108", "239451860101"): True,
        ("58270127117", "300"): False,
    }
    assert _por_variacao(res) == {
        ("58270127108", "228816745976"): ("R$1177", 1177, 1177),
        ("58270127108", "239451860101"): ("R$1780", None, 1780),
        # O comum: como hoje, sem as chaves novas.
        ("58270127117", "300"): ("R$1780", "—", "—"),
    }
    # A loja foi lida antes (só o anúncio misto).
    assert loja.lidos == [("get_model_list", "58270127108")]
    # Nada de kit no payload; a conta segue kit 8 no banco.
    for lk in res.payload["links"]:
        assert "kit" not in lk
    await db.refresh(c.contas.sh)
    assert c.contas.sh.kit_number == 8


async def test_m333_cada_motivo_nao_vai_e_o_resto_vai_partial(
    db: AsyncSession, cena, loja: _Loja
):
    """Misto (kit 8 + kit 1) com: acessório fora do mapa, kit 2 sem custo (Sem preço
    projetado... o T8 tem custo do kit 2: a projeção existe), variação vazia (dúvida) e o SKU da
    loja de outra linha (dúvida). Texto exato, zero chamadas para quem não vai; partial."""
    c = cena
    await _anuncio(
        db,
        c,
        loja,
        "sh",
        "777",
        [
            ("1", KIT8, "Kit 8"),
            ("2", "dg101.pi", "Preto"),
            ("3", "dg101.pi+a999.pi", "Estranho"),
            ("4", "dg101.pi+a004.pi", "Kit 3"),  # kit 3 sem cost_kit3: Sem preço projetado
            ("5", "dg101.pi+a003.pi", "Kit 2"),
        ],
    )
    # A variação 5 tem, NA LISTING, SKU de outra linha (dúvida já na leitura).
    await db.execute(
        ListingVariation.__table__.update()
        .where(ListingVariation.variation_id == "5")
        .values(sku_loja="dg102.pi")
    )
    await db.commit()
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="motivos-1")
    assert (res.ok, res.code) == (True, "partial")
    assert _gravados(loja) == {("777", "1"): 1780.0, ("777", "2"): 1177.0}
    assert _por_variacao(res) == {
        ("777", "1"): ("R$1780", None, 1780),
        ("777", "2"): ("R$1177", 1177, 1177),
        ("777", "3"): ("Acessórios não reconhecidos: não enviado", None, None),
        ("777", "4"): ("Sem preço projetado: não enviado", None, None),
        ("777", "5"): (DUVIDA, None, None),
    }
    assert res.detail == "2/5 variations ok; 3 pulado(s)"
    # Partial com misto não fica guardado (reenviar manda o que ficou).
    assert (
        await db.execute(
            select(PricingPushIdempotency).where(PricingPushIdempotency.key == "motivos-1")
        )
    ).scalar_one_or_none() is None


async def test_m333_travas_8_null_1_null_null_null(db: AsyncSession, cena, loja: _Loja):
    c = cena
    await _anuncio(
        db, c, loja, "sh", "806", [("1", KIT8, None), ("2", "dg101.pi+a999.pi", None)]
    )
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8)
    # 8+null: o kit da conta como hoje; a outra, o motivo dela.
    assert (res.code, _gravados(loja)) == ("partial", {("806", "1"): 1780.0})
    assert _por_variacao(res)[("806", "2")] == (
        "Acessórios não reconhecidos: não enviado",
        None,
        None,
    )

    # 1+null e null+null (outra linha, para não misturar com o anúncio de cima).
    await _anuncio(
        db, c, loja, "sh", "807", [("1", "dg085.ra", None), ("2", "dg085.ra+a999.ra", None)]
    )
    await _anuncio(
        db,
        c,
        loja,
        "sh",
        "808",
        [("1", "dg085.ra+a998.ra", None), ("2", "dg085.ra+a999.ra", None)],
    )
    loja.gravados.clear()
    res = await _enviar(db, c, c.contas.sh, c.linhas.f112)
    assert (res.ok, res.code, loja.gravados) == (False, "all_skipped", [])
    assert _por_variacao(res) == {
        ("807", "1"): ("Sem preço projetado: não enviado", None, None),
        ("807", "2"): ("Acessórios não reconhecidos: não enviado", None, None),
        ("808", "1"): ("Acessórios não reconhecidos: não enviado", None, None),
        ("808", "2"): ("Acessórios não reconhecidos: não enviado", None, None),
    }


async def test_m333_8_morto_e_1_vivo(db: AsyncSession, cena, loja: _Loja):
    c = cena
    await _anuncio(
        db, c, loja, "sh", "805", [("1", KIT8, None)], morto_desde=datetime.now(UTC)
    )
    await _anuncio(db, c, loja, "sh", "805", [("2", "dg101.pi", None)])
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8)
    assert res.code == "ok"
    assert _gravados(loja) == {("805", "1"): 1780.0, ("805", "2"): 1177.0}


async def test_m333_sku_da_loja_trocado_xx1_vazio_e_nao_lido(
    db: AsyncSession, cena, loja: _Loja
):
    """listing_variations ainda diz o SKU certo, mas a loja AGORA tem outro: dúvida."""
    c = cena
    await _anuncio(
        db,
        c,
        loja,
        "sh",
        "900",
        [
            ("1", KIT8, None),
            ("2", "dg101.pi", None),
            ("3", "dg101.sp", None),
            ("4", "dg101.cd", None),
            ("5", "dg101.ra", None),
            ("6", "dg101.ci", None),
        ],
    )
    loja.variacoes[("900", "2")] = ("dg101.pi+a003.pi", None)  # outro kit
    loja.variacoes[("900", "3")] = ("xx1", None)  # o curinga
    loja.variacoes[("900", "4")] = ("", None)  # vazio
    loja.variacoes[("900", "5")] = ("dg102.ra", None)  # outra linha
    del loja.variacoes[("900", "6")]  # sumiu da leitura
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8)
    assert (res.code, _gravados(loja)) == ("partial", {("900", "1"): 1780.0})
    assert {k: v[0] for k, v in _por_variacao(res).items() if k != ("900", "1")} == {
        ("900", str(i)): DUVIDA for i in range(2, 7)
    }
    # O anúncio inteiro não lido (erro na leitura): nenhuma variação vai.
    loja.gravados.clear()
    loja.sem_leitura.add("900")
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8)
    assert (res.code, loja.gravados) == ("all_skipped", [])
    assert {v[0] for v in _por_variacao(res).values()} == {DUVIDA}


async def test_m334_sku_repetido_5_mais_5_todas_enviadas(db: AsyncSession, cena, loja: _Loja):
    """F112 pro (lucas mei, kit 8, célula 2458), 58270127244: 5 variações com dg085.ra+a003+a019
    +a020 e 5 com dg085.ra — as 10 vão, sem motivo: 2458 e 1855."""
    c = cena
    await _anuncio(
        db,
        c,
        loja,
        "sh",
        "58270127244",
        [(str(10 + i), F112_KIT8, f"Cor {i} + Acessórios") for i in range(5)]
        + [(str(20 + i), "dg085.ra", f"Cor {i}") for i in range(5)],
    )
    res = await _enviar(db, c, c.contas.sh, c.linhas.f112)
    assert (res.ok, res.code, res.price) == (True, "ok", Decimal("2458"))
    assert _gravados(loja) == {
        **{("58270127244", str(10 + i)): 2458.0 for i in range(5)},
        **{("58270127244", str(20 + i)): 1855.0 for i in range(5)},
    }
    assert all(lk["success"] for lk in res.payload["links"])


async def test_m334_nome_com_acessorio_em_sku_sem_mais(db: AsyncSession, cena, loja: _Loja):
    """Duas variações dg101.pi, "Preto" e "Preto + Acessorios" (num anúncio misto: com o kit 8):
    só a segunda fica "Vínculo em dúvida" e não é enviada."""
    c = cena
    await _anuncio(
        db,
        c,
        loja,
        "sh",
        "950",
        [("1", "dg101.pi", "Preto"), ("2", "dg101.pi", "Preto + Acessorios"), ("3", KIT8, "Kit")],
    )
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8)
    assert _gravados(loja) == {("950", "1"): 1177.0, ("950", "3"): 1780.0}
    assert _por_variacao(res)[("950", "2")] == (DUVIDA, None, None)


async def test_m334_nome_so_na_loja_e_sem_nome_nos_dois(db: AsyncSession, cena, loja: _Loja):
    """listing_variations sem nome: vale o nome lido na loja ("ACESSÓRIOS" sem caixa); sem nome
    nos dois, vale o SKU (sem "+": vai)."""
    c = cena
    await _anuncio(
        db,
        c,
        loja,
        "sh",
        "960",
        [("1", "dg101.pi", None), ("2", "dg101.pi", None), ("3", KIT8, None)],
    )
    loja.variacoes[("960", "1")] = ("dg101.pi", "Azul com ACESSÓRIOS")
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8)
    assert _gravados(loja) == {("960", "2"): 1177.0, ("960", "3"): 1780.0}
    assert _por_variacao(res)[("960", "1")][0] == DUVIDA
    # O nome de listing_variations vale antes do da loja: com ele "Azul", o da loja não conta.
    await db.execute(
        ListingVariation.__table__.update()
        .where(ListingVariation.external_id == "960", ListingVariation.variation_id == "1")
        .values(variacao_nome="Azul")
    )
    await db.commit()
    loja.gravados.clear()
    await _enviar(db, c, c.contas.sh, c.linhas.t8)
    assert ("960", "1") in _gravados(loja)


async def test_m333_tudo_travado_nao_muda_o_status_e_nao_guarda(
    db: AsyncSession, cena, loja: _Loja
):
    c = cena
    await _anuncio(
        db, c, loja, "sh", "970", [("1", "dg101.pi", None), ("2", "dg101.pi+a003.pi", None)]
    )
    # Os dois kits sem preço possível: sem cost_kit2 (Sem preço projetado) e kit 1 em dúvida.
    loja.variacoes[("970", "1")] = ("xx1", None)
    c.linhas.t8.cost_kit2 = None
    db.add(
        PricingOverride(
            user_id=c.admin.id,
            pricing_product_id=c.linhas.t8.id,
            pricing_account_id=c.contas.sh.id,
            cell_status=CellStatus.ERROR,
        )
    )
    await db.commit()
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="travado-1")
    assert (res.ok, res.code, loja.gravados) == (False, "all_skipped", [])
    assert res.detail == (
        "2 anúncio(s) pulado(s): 970 (Vínculo em dúvida), 970 (Sem preço projetado)"
    )
    ajuste = (
        await db.execute(
            select(PricingOverride).execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert ajuste.cell_status == CellStatus.ERROR  # não virou AUTO
    assert (await db.execute(select(PricingPushIdempotency))).scalars().all() == []


async def test_m333_preco_nao_calculado_erro_e_tags_vazias(
    db: AsyncSession, cena, loja: _Loja, monkeypatch
):
    c = cena
    await _t8_real(db, c, loja)

    async def _quebra(_session):
        raise RuntimeError("tags indisponíveis")

    monkeypatch.setattr(pv, "tags_de_envio", _quebra)
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="erro-1")
    assert (res.ok, res.code) == (False, "all_skipped")
    # Nada vai — nem o anúncio comum (nunca o preço da célula): zero chamadas à loja.
    assert (loja.gravados, loja.lidos) == ([], [])
    assert {v[0] for v in _por_variacao(res).values()} == {NAO_CALCULADO}
    monkeypatch.undo()
    # Lista de tags vazia: o mesmo.
    await db.execute(
        ProdutoCadastro.__table__.delete().where(
            ProdutoCadastro.tipo_id.in_(
                select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == CHAVE_TAG_ENVIO)
            )
        )
    )
    await db.commit()
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="erro-2")
    assert (res.code, loja.gravados, loja.lidos) == ("all_skipped", [], [])
    assert {v[0] for v in _por_variacao(res).values()} == {NAO_CALCULADO}
    assert (await db.execute(select(PricingPushIdempotency))).scalars().all() == []


async def test_m333_so_o_projetado_mudou_e_outra_chave(db: AsyncSession, cena, loja: _Loja):
    """A célula continua 1780, mas o custo do kit 1 mudou (o projetado do dg101.pi também): a
    mesma chave não devolve a resposta velha."""
    c = cena
    await _t8_real(db, c, loja)
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="proj-1")
    assert res.code == "ok"
    de_novo = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="proj-1")
    assert (de_novo.cached, len(loja.gravados)) == (True, 3)  # nada mudou: a guardada
    c.linhas.t8.cost_kit1 = Decimal("700")
    await db.commit()
    assert calculate(c.contas.sh, c.linhas.t8, None, 1).price == Decimal("1780")
    mudou = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="proj-1")
    assert (mudou.code, mudou.cached) == ("idempotency_conflict", False)
    assert len(loja.gravados) == 3
    # Com outra chave, vai o projetado novo (o custo do kit 1 de 720 virou 700).
    outra = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="proj-2")
    assert outra.code == "ok"
    assert _gravados(loja)[("58270127108", "228816745976")] == float(
        pv.preco_do_kit(c.contas.sh, c.linhas.t8, None, 1, 1).preco
    )
    assert pv.preco_do_kit(c.contas.sh, c.linhas.t8, None, 1, 1).preco != 1177
    # A chave leva os alvos: o hash de hoje (sem eles) é outro.
    um, outro = uuid.uuid4(), uuid.uuid4()
    hoje = push_mod._hash_request(um, outro, Decimal("1780"))
    assert push_mod._hash_request(um, outro, Decimal("1780"), alvos=None) == hoje
    com = push_mod._hash_request(um, outro, Decimal("1780"), alvos={um: 1177, outro: None})
    assert com != hoje
    assert com == push_mod._hash_request(
        um, outro, Decimal("1780"), alvos={outro: None, um: 1177}
    )
    assert com != push_mod._hash_request(um, outro, Decimal("1780"), alvos={um: 1150, outro: None})


async def test_m333_reenviar_depois_do_partial(db: AsyncSession, cena, loja: _Loja):
    c = cena
    await _t8_real(db, c, loja)
    loja.recusar.add(("58270127108", "228816745976"))
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="parcial-1")
    assert res.code == "partial"
    loja.recusar.clear()
    loja.gravados.clear()
    de_novo = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="parcial-1")
    assert (de_novo.code, de_novo.cached) == ("ok", False)
    assert ("58270127108", "228816745976") in _gravados(loja)


async def test_m333_fora_do_item_1_como_hoje(
    db: AsyncSession, cena, loja: _Loja, monkeypatch
):
    """ML, Mala e Shopee de kit 0: o módulo nem é chamado e a chave é a de hoje (consultada
    antes de ler a integração, como sempre; a Mala COM chave, no teste seguinte)."""
    c = cena

    async def _nao_chama(*_a, **_k):
        raise AssertionError("o módulo não devia ser chamado")

    monkeypatch.setattr(pv, "plano_do_envio", _nao_chama)
    await _anuncio(
        db, c, loja, "sh_mala", "M1", [("1", "dg101", None), ("2", "dg101+a003+a019+a020", None)]
    )
    res = await _enviar(db, c, c.contas.mala, c.linhas.mala)
    assert res.code == "ok"
    assert _gravados(loja) == {("M1", "1"): 1780.0, ("M1", "2"): 1780.0}
    assert loja.lidos == []
    # Shopee do Celular com kit fora de 1 a 8: o preço da célula em tudo.
    await _t8_real(db, c, loja)
    c.contas.sh.kit_number = 0
    await db.commit()
    loja.gravados.clear()
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="fora-1")
    assert set(_gravados(loja).values()) == {float(res.price)}
    assert "preco_esperado" not in res.payload["links"][0]
    guardada = (
        await db.execute(
            select(PricingPushIdempotency).where(PricingPushIdempotency.key == "fora-1")
        )
    ).scalar_one()
    assert guardada.request_hash == push_mod._hash_request(
        c.contas.sh.id, c.linhas.t8.id, res.price
    )
    # A conta que não é candidata consulta a chave antes da integração (como sempre): com a
    # integração arquivada, a mesma chave ainda devolve a resposta guardada.
    c.integ["sh"].archived_at = datetime.now(UTC)
    await db.commit()
    de_novo = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="fora-1")
    assert (de_novo.cached, de_novo.code) == (True, "ok")


async def _status_da_celula(db: AsyncSession, conta, linha):
    ajuste = (
        await db.execute(
            select(PricingOverride)
            .where(
                PricingOverride.pricing_account_id == conta.id,
                PricingOverride.pricing_product_id == linha.id,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    return None if ajuste is None else ajuste.cell_status


async def test_m333_mala_shopee_de_kit_chave_no_lugar_de_sempre(
    db: AsyncSession, cena, loja: _Loja, monkeypatch
):
    """Revisão M-333: a Shopee da Mala com kit 1 a 8 (o kit 1 é o padrão da conta) não é o
    item 1 — a chave é consultada logo depois do cálculo, ANTES de ler a integração, como
    sempre. Repetir a chave com a integração arquivada, ou depois de os vínculos sumirem,
    devolve a resposta guardada (sem gravar NO_LINK na célula); o mesmo pedido com outro preço
    é `idempotency_conflict`, também sem gravar nada."""
    c = cena

    async def _nao_chama(*_a, **_k):
        raise AssertionError("o módulo não devia ser chamado")

    monkeypatch.setattr(pv, "plano_do_envio", _nao_chama)
    for kit in (8, 1):
        await _anuncio(
            db,
            c,
            loja,
            "sh_mala",
            f"M{kit}",
            [("1", "dg101", None), ("2", "dg101+a003+a019+a020", None)],
        )
        c.contas.mala.kit_number = kit
        c.integ["sh_mala"].archived_at = None
        await db.commit()
        chave = f"mala-{kit}"
        res = await _enviar(db, c, c.contas.mala, c.linhas.mala, key=chave)
        assert (res.code, res.cached) == ("ok", False)
        assert loja.lidos == []
        status = await _status_da_celula(db, c.contas.mala, c.linhas.mala)

        # Integração arquivada: a mesma chave devolve a resposta guardada.
        c.integ["sh_mala"].archived_at = datetime.now(UTC)
        await db.commit()
        de_novo = await _enviar(db, c, c.contas.mala, c.linhas.mala, key=chave)
        assert (de_novo.cached, de_novo.code, de_novo.price) == (True, "ok", res.price)

        # Integração de volta, vínculos apagados: a resposta guardada, nada de NO_LINK.
        c.integ["sh_mala"].archived_at = None
        for lk in (
            await db.execute(
                select(ProductLink).where(
                    ProductLink.integration_id == c.integ["sh_mala"].id
                )
            )
        ).scalars():
            await db.delete(lk)
        await db.commit()
        loja.gravados.clear()
        de_novo = await _enviar(db, c, c.contas.mala, c.linhas.mala, key=chave)
        assert (de_novo.cached, de_novo.code) == (True, "ok")
        assert loja.gravados == []
        assert await _status_da_celula(db, c.contas.mala, c.linhas.mala) == status

        # Outro preço com a mesma chave (sem vínculo): o conflito, antes de tudo.
        c.linhas.mala.cost_kit1 += Decimal("10")
        c.linhas.mala.cost_kit8 += Decimal("10")
        await db.commit()
        conflito = await _enviar(db, c, c.contas.mala, c.linhas.mala, key=chave)
        assert conflito.code == "idempotency_conflict"
        assert await _status_da_celula(db, c.contas.mala, c.linhas.mala) == status


async def test_m333_comum_no_celular_e_como_hoje(db: AsyncSession, cena, loja: _Loja):
    """Celular, Shopee kit 8, mas só anúncio comum: o preço da célula, sem leitura da loja, sem
    as chaves novas, e a chave de idempotência é a de hoje."""
    c = cena
    await _anuncio(db, c, loja, "sh", "C1", [("1", "dg101.pi", None), ("2", "dg101.sp", None)])
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8, key="comum-1")
    assert (res.code, _gravados(loja)) == ("ok", {("C1", "1"): 1780.0, ("C1", "2"): 1780.0})
    assert loja.lidos == []
    assert all("preco_esperado" not in lk for lk in res.payload["links"])
    guardada = (
        await db.execute(
            select(PricingPushIdempotency).where(PricingPushIdempotency.key == "comum-1")
        )
    ).scalar_one()
    assert guardada.request_hash == push_mod._hash_request(
        c.contas.sh.id, c.linhas.t8.id, Decimal("1780")
    )


async def test_m333_tiktok_variation_product_e_duas_linhas(
    db: AsyncSession, cena, loja: _Loja
):
    """TikTok (kit 8): promoção VARIATION → cada SKU com o seu preço (exigir_sku ligado);
    PRODUCT (ou nível não lido) → nada no anúncio, nem pela célula de OUTRA linha (a dg102, que
    vê o anúncio como comum)."""
    c = cena
    await _anuncio(
        db,
        c,
        loja,
        "tt",
        "P1",
        [("s1", "dg101.pi", "Preto"), ("s8", KIT8, "Preto Kit 8"), ("s9", "dg102.pi", "Azul")],
        na_listing=False,  # no TikTok o nome vem da loja
    )
    res = await _enviar(db, c, c.contas.tt, c.linhas.t8)
    assert res.code == "ok"
    assert [(e, v, p, sku) for e, v, p, sku in loja.gravados] == [
        ("P1", "s1", 1177.0, True),
        ("P1", "s8", 1780.0, True),
    ]
    assert ("promocao_por_sku", "P1") in loja.lidos and ("get_product", "P1") in loja.lidos
    # A dg102 (comum para ela) também confere o nível: misto para o T8.
    loja.gravados.clear()
    res = await _enviar(db, c, c.contas.tt, c.linhas.dg102)
    assert (res.code, loja.gravados) == ("ok", [("P1", "s9", 1429.0, True)])

    # PRODUCT: nada vai, nem pela dg102.
    loja.niveis["P1"] = "promoção FIXED_PRICE de nível PRODUCT"
    loja.gravados.clear()
    res = await _enviar(db, c, c.contas.tt, c.linhas.t8)
    assert (res.code, loja.gravados) == ("all_skipped", [])
    assert {v[0] for v in _por_variacao(res).values()} == {TIKTOK_INTEIRO}
    res = await _enviar(db, c, c.contas.tt, c.linhas.dg102)
    assert (res.code, loja.gravados) == ("all_skipped", [])
    assert _por_variacao(res) == {("P1", "s9"): (TIKTOK_INTEIRO, "—", "—")}


async def test_m333_tiktok_sem_sku_e_nome_da_loja(db: AsyncSession, cena, loja: _Loja):
    c = cena
    await _anuncio(
        db,
        c,
        loja,
        "tt",
        "P2",
        [("s1", "dg101.pi", None), ("", "dg101.pi", None), ("s8", KIT8, None)],
        na_listing=False,
    )
    loja.variacoes[("P2", "s1")] = ("dg101.pi", "Preto + Acessorios")
    res = await _enviar(db, c, c.contas.tt, c.linhas.t8)
    assert [(e, v) for e, v, _p, _s in loja.gravados] == [("P2", "s8")]
    assert _por_variacao(res)[("P2", "s1")][0] == DUVIDA
    assert _por_variacao(res)[("P2", "")][0] == DUVIDA


async def test_m333_limite_de_taxa_cada_um_com_o_seu_preco(db: AsyncSession, cena, loja: _Loja):
    """O 429 volta para a fila e a nova rodada manda o preço DAQUELE vínculo, nunca o da
    célula."""
    c = cena
    await _t8_real(db, c, loja)
    loja.limite[("58270127108", "228816745976")] = 2
    res = await _enviar(db, c, c.contas.sh, c.linhas.t8)
    assert res.code == "ok"
    tentativas = [p for e, v, p, _ in loja.gravados if (e, v) == ("58270127108", "228816745976")]
    assert tentativas == [1177.0, 1177.0, 1177.0]


async def test_m333_fora_do_mapa_nao_vai_nem_na_repeticao(monkeypatch):
    """`enviar_preco_para_links` com o mapa: fora dele, None ou 0 → pulado com o motivo, sem
    chamar a loja, em toda rodada; quem está nele vai com o seu preço (o comum, com o da
    célula); sem o mapa, igual a antes."""
    chamadas: list[tuple[str, float, bool]] = []
    tentativas: dict[str, int] = {}

    def _link(nome):
        return SimpleNamespace(
            id=uuid.uuid4(), external_id=nome, variation_id="1", product_id=uuid.uuid4()
        )

    async def fake(client, platform, link, preco, *, product_sku=None, por_variacao=False):
        chamadas.append((link.external_id, preco, por_variacao))
        n = tentativas[link.external_id] = tentativas.get(link.external_id, 0) + 1
        if link.external_id == "proj" and n < 3:
            return SyncResult(status=SyncStatus.RETRYABLE, error_code="http_429")
        return SyncResult(status=SyncStatus.OK)

    async def _nada(_s):
        return None

    monkeypatch.setattr(push_mod, "_dispatch_price_update_link", fake)
    monkeypatch.setattr(push_mod.asyncio, "sleep", _nada)
    proj, comum, fora, nulo, zero, sem_motivo = (
        _link(n) for n in ("proj", "comum", "fora", "nulo", "zero", "sem_motivo")
    )
    mapa = {
        proj.id: 1177,
        comum.id: Decimal("1780"),
        nulo.id: None,
        zero.id: 0,
        sem_motivo.id: None,
    }
    motivos = {fora.id: "Vínculo em dúvida", nulo.id: "Sem preço projetado", zero.id: "X"}
    r = await push_mod.enviar_preco_para_links(
        None,
        SH,
        [proj, comum, fora, nulo, zero, sem_motivo],
        1780.0,
        sku_by_product={},
        precos_por_link=mapa,
        motivos_por_link=motivos,
        por_sku={proj.id},
    )
    assert chamadas == [
        ("proj", 1177.0, True),
        ("comum", 1780.0, False),
        ("proj", 1177.0, True),
        ("proj", 1177.0, True),
    ]
    assert r[proj.id].status == r[comum.id].status == SyncStatus.OK
    assert {
        lk.external_id: (r[lk.id].status, r[lk.id].error_code, r[lk.id].error_detail)
        for lk in (fora, nulo, zero, sem_motivo)
    } == {
        "fora": (SyncStatus.SKIPPED, "Vínculo em dúvida", "Vínculo em dúvida: não enviado"),
        "nulo": (SyncStatus.SKIPPED, "Sem preço projetado", "Sem preço projetado: não enviado"),
        "zero": (SyncStatus.SKIPPED, "X", "X: não enviado"),
        "sem_motivo": (SyncStatus.SKIPPED, "Preço não calculado", NAO_CALCULADO),
    }
    # Sem o mapa: o preço da célula para todos, sem o `por_variacao` (a chamada de sempre).
    chamadas.clear()
    tentativas.clear()

    async def fake_antigo(client, platform, link, preco, *, product_sku=None):
        chamadas.append((link.external_id, preco, False))
        return SyncResult(status=SyncStatus.OK)

    monkeypatch.setattr(push_mod, "_dispatch_price_update_link", fake_antigo)
    await push_mod.enviar_preco_para_links(None, SH, [fora, nulo], 1780.0, sku_by_product={})
    assert chamadas == [("fora", 1780.0, False), ("nulo", 1780.0, False)]


async def test_m333_pela_rota_lote_e_equipe(
    db: AsyncSession, client: AsyncClient, cena, loja: _Loja, auth_as, make_user
):
    """POST /push e o Enviar em lote: o mesmo envio por variação; quem não é administrador
    recebe preco_esperado/preco_enviado, sem kit nem cálculo."""
    from app.models import BackgroundJob, BackgroundJobStatus, BackgroundJobType
    from app.services.pricing.batch import run_push_prices_batch

    c = cena
    await _t8_real(db, c, loja)
    item = {"pricing_account_id": str(c.contas.sh.id), "pricing_product_id": str(c.linhas.t8.id)}
    auth_as(c.admin)
    r = await client.post("/api/pricing/push", json={"items": [item]})
    assert r.status_code == 200, r.text
    (res,) = r.json()["results"]
    assert (res["code"], res["price"]) == ("ok", "1780")
    assert "calc" in res["payload"]
    assert {
        (lk["variationId"], lk.get("preco_esperado"), lk.get("preco_enviado"))
        for lk in res["payload"]["links"]
    } == {("228816745976", 1177, 1177), ("239451860101", None, 1780), ("300", None, None)}

    vendedor = await make_user(
        role=UserRole.USER,
        permissions={"tabela_precos": {"view": True, "edit": True, "delete": False}},
    )
    auth_as(vendedor)
    loja.gravados.clear()
    r = await client.post("/api/pricing/push", json={"items": [item]})
    (res,) = r.json()["results"]
    assert "calc" not in res["payload"]
    assert all("kit" not in lk for lk in res["payload"]["links"])
    assert _gravados(loja)[("58270127108", "228816745976")] == 1177.0

    job = BackgroundJob(
        type=BackgroundJobType.PUSH_PRICES_BATCH,
        status=BackgroundJobStatus.PENDING,
        created_by=vendedor.id,
        payload={"count": 1},
        total=1,
    )
    db.add(job)
    await db.commit()
    loja.gravados.clear()
    await run_push_prices_batch(db, job_id=job.id, user_id=vendedor.id, items=[item])
    await db.refresh(job)
    assert job.result["summary"]["ok"] == 1
    (detalhe,) = job.result["details"]
    assert "calc" not in detalhe["payload"]
    assert {
        lk["variationId"]: lk.get("preco_enviado") for lk in detalhe["payload"]["links"]
    } == {"228816745976": 1177, "239451860101": 1780, "300": None}
    assert _gravados(loja)[("58270127108", "228816745976")] == 1177.0


async def test_m333_fix_price_so_marca_corrigido_se_algo_foi(
    db: AsyncSession, client: AsyncClient, cena, loja: _Loja, auth_as
):
    c = cena
    await _anuncio(db, c, loja, "sh", "1001", [("1", "dg101.pi", None), ("2", KIT8, None)])
    await _anuncio(
        db, c, loja, "sh", "1002", [("1", "dg085.ra", None), ("2", "dg085.ra+a999.ra", None)]
    )
    loja.variacoes[("1002", "1")] = ("xx1", None)  # tudo travado na F112
    upload = AuditUpload(user_id=c.admin.id, filename="a.xlsx", file_path="uploads/a.xlsx")
    db.add(upload)
    await db.flush()
    run = AuditRun(user_id=c.admin.id, upload_id=upload.id, sheet_name="Celular")
    db.add(run)
    await db.flush()
    achados = {
        nome: AuditFinding(
            run_id=run.id,
            user_id=c.admin.id,
            pricing_account_id=c.contas.sh.id,
            pricing_product_id=linha.id,
            sku=linha.sku,
            status=AuditFindingStatus.PRICE_MISMATCH,
        )
        for nome, linha in (("t8", c.linhas.t8), ("f112", c.linhas.f112))
    }
    db.add_all(achados.values())
    await db.commit()
    auth_as(c.admin)
    for nome, esperado in (("t8", True), ("f112", False)):
        r = await client.post(f"/api/audit/findings/{achados[nome].id}/fix-price")
        assert r.status_code == 200, r.text
        assert r.json()["fixed"] == int(esperado), (nome, r.json())
        await db.refresh(achados[nome])
        assert achados[nome].fixed is esperado
    assert _gravados(loja) == {("1001", "1"): 1177.0, ("1001", "2"): 1780.0}
