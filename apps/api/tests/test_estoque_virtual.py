"""M-159 — estoque virtual por vínculo (o anúncio recebe o menor entre o que receberia e o número).

Tudo com dublês: os envios passam pelo `SyncOrchestrator` de verdade, mas o `client_for` dele
devolve lojas falsas que só anotam o que receberiam. Nenhum marketplace é chamado (a rede fica
bloqueada nestes testes).

O que estes testes provam (item 6 do pedido):
  - os exemplos do dono (100 e 1 → 1; 0 e 1 → 0), virtual 0 e o caso real da Shopee barbosa;
  - SEM virtual escolhido, o número E o payload do SyncLog são exatamente os de hoje em cada
    caminho (envio normal pelas entradas de sempre, SKU trocado, Carrefour, conferências ML e
    Shopee, vigia);
  - nenhum caminho novo calcula o número do anúncio fora do ponto único (teste de arquitetura).
"""

# ruff: noqa: S608 — o SQL do teste da migration só monta o nome do schema isolado do próprio teste
from __future__ import annotations

import importlib.util
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as app_db
from app.models import (
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    ProductLink,
    StoreInfo,
    SyncLog,
    User,
)
from app.security.cipher import encrypt_json
from app.services import (
    estoque_familia,
    estoque_virtual,
    ml_discrepancy_check,
    shopee_discrepancy_check,
    vigia_estoque_familia,
)
from app.services.carrefour_stock_source import refresh_carrefour_stock_target
from app.services.marketplaces.base import SyncResult, SyncStatus
from app.services.marketplaces.bling import BlingClient
from app.services.marketplaces.ml import MercadoLivreClient
from app.services.marketplaces.shopee import ShopeeClient
from app.services.sync_orchestrator import SyncOrchestrator

PERM = {"produtos": {"view": True, "edit": True}}


# --------------------------------------------------------------------------- dublês


class _SemRede:
    def __init__(self, *a, **k):  # noqa: ANN002, ANN003
        raise AssertionError("teste do estoque virtual não pode chamar marketplace nem Bling")


@pytest.fixture(autouse=True)
def _sem_rede(monkeypatch):
    """Nenhum cliente de loja (nem o Bling) sai para a rede nestes testes: se algum caminho passar
    dos dublês, o teste quebra em vez de chamar a API de verdade. (O cliente HTTP dos testes da
    rota é o do conftest, que já tem o seu `AsyncClient` com o app em memória.)"""
    monkeypatch.setattr(httpx, "AsyncClient", _SemRede)
    monkeypatch.setattr(httpx, "Client", _SemRede)


class _BlingSemSaldo(BlingClient):
    """Bling falso: nenhum produto destes testes tem saldo lido do Bling."""

    def __init__(self):
        super().__init__({"access_token": "t", "refresh_token": "r", "expires_at": 9999999999})

    async def get_product_stock_smart(self, bling_product_id, sku=None):  # noqa: ANN001
        raise AssertionError("o Bling não deveria ser lido neste teste")


class _Loja:
    """Loja falsa: anota cada envio e responde OK com o número pedido. Com `sku_na_loja`, faz como
    o ML quando o anúncio trocou de SKU lá dentro (devolve `sku_trocado`)."""

    def __init__(self, sku_na_loja: str | None = None) -> None:
        self.envios: list[dict] = []
        self.sku_na_loja = sku_na_loja

    async def update_stock(self, link, qty, *, bling_store_id=None, force=False, **kw):
        esperado = kw.get("sku_esperado")
        self.envios.append(
            {"external_id": link.external_id, "variation_id": link.variation_id, "qty": qty,
             "force": force, **kw}
        )
        if self.sku_na_loja and esperado is not None and esperado != self.sku_na_loja:
            return SyncResult(
                status=SyncStatus.REQUIRES_REVIEW,
                qty_before=link.stock,
                error_code="sku_trocado",
                payload={"sku_atual": self.sku_na_loja},
            )
        return SyncResult(status=SyncStatus.OK, qty_before=link.stock, qty_after=qty)


@pytest.fixture
def loja(monkeypatch):
    """O `client_for` do orquestrador devolve a loja falsa (o Bling falso não tem saldo)."""
    falsa = _Loja()
    bling = _BlingSemSaldo()

    def _client_for(platform, creds, on_token_refresh=None, integration_id=None):  # noqa: ANN001
        return bling if platform == IntegrationPlatform.BLING else falsa

    monkeypatch.setattr("app.services.sync_orchestrator.client_for", _client_for)
    return falsa


class _Soma:
    """A soma por família como na produção desde 10/11 (todas as linhas, piso 5)."""

    estoque_familia_ativo = True
    estoque_familia_prefixos = ""
    estoque_familia_minimo = 5


@pytest.fixture
def soma_ligada(monkeypatch):
    monkeypatch.setattr(estoque_familia, "get_settings", lambda: _Soma())


@pytest_asyncio.fixture
async def pessoa(make_user, auth_as) -> User:
    u = await make_user(permissions=PERM)
    u.name = "Harry"
    auth_as(u)
    return u


# --------------------------------------------------------------------------- semente


async def _conta(db, user, platform, name="conta", **kw) -> Integration:
    integ = Integration(
        user_id=user.id,
        platform=platform,
        name=f"{name}-{uuid.uuid4().hex[:6]}",
        credentials=encrypt_json(
            {"access_token": "x", "shop_id": 1, "user_id": 1, "expires_at": 9999999999}
        ),
        status="active",
        **kw,
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


async def _produto(db, user, sku, *, stock=0, situacao="A") -> Product:
    p = Product(user_id=user.id, sku=sku, name=f"nome {sku}", situacao=situacao, stock=stock)
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return p


async def _vinculo(db, user, integ, product, ext, var=None, *, sku=None, stock=3, **kw):
    link = ProductLink(
        user_id=user.id,
        product_id=product.id,
        integration_id=integ.id,
        platform=integ.platform,
        external_id=ext,
        variation_id=var,
        external_sku=sku if sku is not None else product.sku,
        stock=stock,
        last_sync_status=LinkSyncStatus.OK,
        **kw,
    )
    db.add(link)
    await db.commit()
    await db.refresh(link)
    return link


async def _barbosa(db, user, **virtual):
    """O caso real de 28/11/2026: Shopee barbosa, anúncio 22499563693, variação 219623382064,
    SKU dg088.ci — dg088.ci 1.182 + dg088.sp 40 = 1.222 com a soma ligada."""
    integ = await _conta(db, user, IntegrationPlatform.SHOPEE, name="barbosa")
    ci = await _produto(db, user, "dg088.ci", stock=1182)
    await _produto(db, user, "dg088.sp", stock=40)
    link = await _vinculo(db, user, integ, ci, "22499563693", "219623382064", stock=1222, **virtual)
    return integ, ci, link


async def _recarregar(db, link) -> ProductLink:
    return (
        await db.execute(
            select(ProductLink)
            .where(ProductLink.id == link.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _logs(db, link) -> list[SyncLog]:
    return list(
        (
            await db.execute(
                select(SyncLog)
                .where(SyncLog.product_link_id == link.id)
                .order_by(SyncLog.created_at)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


# --------------------------------------------------------------------------- ponto único


class _L:
    def __init__(self, ligado, numero):
        self.estoque_virtual_ligado = ligado
        self.estoque_virtual = numero


def test_limitar_exemplos_do_dono_virtual_zero_e_desligado_intacto():
    # Ex1: 100 no produto, virtual 1 → 1. Ex2: 0 no produto, virtual 1 → 0.
    assert estoque_virtual.limitar(100, _L(True, 1)) == 1
    assert estoque_virtual.limitar(0, _L(True, 1)) == 0
    assert estoque_virtual.limitar(1222, _L(True, 0)) == 0
    assert estoque_virtual.limitar(3, _L(True, 50)) == 3
    assert estoque_virtual.limitar(-4, _L(True, 2)) == 0  # ligado nunca manda negativo
    # Desligado (ou número guardado sem ligar, ou vínculo sem os campos): o MESMO valor de hoje.
    grande = 10**12
    for desligado in (_L(False, 1), _L(False, None), _L(None, None), object(), None):
        assert estoque_virtual.limitar(grande, desligado) is grande
        assert estoque_virtual.limitar(-4, desligado) == -4
        assert estoque_virtual.limitar(None, desligado) is None
        assert estoque_virtual.marca_no_payload(desligado, 5) == {}
    assert estoque_virtual.marca_no_payload(_L(True, 1), 1222) == {
        "estoque_virtual": 1, "sem_virtual": 1222,
    }
    # Vínculo ainda não gravado (atributos None) = desligado.
    assert estoque_virtual.ligado(ProductLink()) is False


def test_nenhum_caminho_calcula_o_numero_do_anuncio_fora_do_ponto_unico():
    """`saldo_publicavel(` só no `estoque_familia` (a definição) e no `estoque_virtual` (o ponto
    único). Quem precisar do número de um anúncio usa `estoque_virtual.numero_para_o_anuncio` (ou
    `limitar` sobre a base dele) — senão o virtual não chega lá."""
    raiz = Path(__file__).parents[1] / "app"
    permitidos = {"services/estoque_familia.py", "services/estoque_virtual.py"}
    chamada = re.compile(r"\bsaldo_publicavel\s*\(")
    por_nome = re.compile(r"\bimport\b[^\n]*\bsaldo_publicavel\b")
    achados = []
    for arquivo in raiz.rglob("*.py"):
        rel = arquivo.relative_to(raiz).as_posix()
        if rel in permitidos:
            continue
        for n, linha in enumerate(arquivo.read_text(encoding="utf-8").splitlines(), 1):
            if chamada.search(linha) or por_nome.search(linha):
                achados.append(f"{rel}:{n}: {linha.strip()}")
    assert achados == []


# --------------------------------------------------------------------------- E1 — envio normal


async def _rodar(caminho: str, db, user, product) -> None:
    """As entradas que caem no envio normal (`_process_link`): aviso do Bling, pedido, refresh do
    Bling e sincronizar individual (run com force); noturna sem a confirmação (run sem force);
    noturna / Sincronizar Todos (run_with_retry → run_parallel, uma sessão por produto)."""
    if caminho == "run_force":
        await SyncOrchestrator(db, user_id=user.id, force=True).run([product])
    elif caminho == "run_sem_force":
        await SyncOrchestrator(db, user_id=user.id).run([product])
    else:
        await SyncOrchestrator(db, user_id=user.id).run_with_retry([product.id], max_rounds=0)


@pytest.mark.asyncio
@pytest.mark.parametrize("caminho", ["run_force", "run_sem_force", "run_with_retry"])
async def test_sem_virtual_o_envio_normal_manda_o_numero_e_o_payload_de_hoje(
    db: AsyncSession, make_user, loja, soma_ligada, caminho
):
    """Sem virtual escolhido (desligado, mesmo com número guardado): o anúncio recebe o
    `saldo_publicavel` de sempre e o SyncLog grava exatamente `{"requested_stock": N}`."""
    user = await make_user()
    integ, ci, link = await _barbosa(db, user)
    guardado = await _vinculo(
        db, user, integ, ci, "22499563693", "219623382065", estoque_virtual=1
    )  # número guardado, desligado: não vale
    hoje = await estoque_familia.saldo_publicavel(db, ci)
    assert hoje == 1222

    await _rodar(caminho, db, user, ci)

    assert sorted(e["qty"] for e in loja.envios) == [1222, 1222]
    for vinc in (link, guardado):
        [log] = await _logs(db, vinc)
        assert log.payload == {"requested_stock": 1222}
        assert log.qty_after == 1222
        assert (await _recarregar(db, vinc)).stock == 1222


@pytest.mark.asyncio
@pytest.mark.parametrize("caminho", ["run_force", "run_sem_force", "run_with_retry"])
async def test_exemplo_real_shopee_barbosa_com_virtual_1_recebe_1(
    db: AsyncSession, make_user, loja, soma_ligada, caminho
):
    """O caso real: com virtual 1 o anúncio recebe 1 (não 1.222) em todas as entradas; o
    `product_links.stock` guarda o enviado (1) e o SyncLog diz o virtual e o número sem ele."""
    user = await make_user()
    _integ, ci, link = await _barbosa(db, user, estoque_virtual_ligado=True, estoque_virtual=1)

    await _rodar(caminho, db, user, ci)

    assert [e["qty"] for e in loja.envios] == [1]
    [log] = await _logs(db, link)
    assert log.payload == {"requested_stock": 1, "estoque_virtual": 1, "sem_virtual": 1222}
    salvo = await _recarregar(db, link)
    assert salvo.stock == 1
    assert (salvo.estoque_virtual_ligado, salvo.estoque_virtual) == (True, 1)


@pytest.mark.asyncio
async def test_exemplos_do_dono_e_virtual_zero_no_envio(db: AsyncSession, make_user, loja):
    """Soma desligada: 100 e virtual 1 → 1; 0 e virtual 1 → 0; virtual 0 → 0 (o Flex lê o
    `product_links.stock` 0 = variação parada); virtual maior que o saldo → o saldo."""
    user = await make_user()
    integ = await _conta(db, user, IntegrationPlatform.SHOPEE)
    cem = await _produto(db, user, "x100", stock=100)
    zero = await _produto(db, user, "x000", stock=0)
    l1 = await _vinculo(db, user, integ, cem, "1", "1", estoque_virtual_ligado=True,
                        estoque_virtual=1)
    l2 = await _vinculo(db, user, integ, zero, "2", "2", estoque_virtual_ligado=True,
                        estoque_virtual=1)
    l3 = await _vinculo(db, user, integ, cem, "3", "3", estoque_virtual_ligado=True,
                        estoque_virtual=0)
    l4 = await _vinculo(db, user, integ, cem, "4", "4", estoque_virtual_ligado=True,
                        estoque_virtual=500)
    await SyncOrchestrator(db, user_id=user.id, force=True).run([cem, zero])
    enviados = {e["external_id"]: e["qty"] for e in loja.envios}
    assert enviados == {"1": 1, "2": 0, "3": 0, "4": 100}
    assert [(await _recarregar(db, v)).stock for v in (l1, l2, l3, l4)] == [1, 0, 0, 100]


# --------------------------------------------------------------------------- E2 — SKU trocado


@pytest.mark.asyncio
@pytest.mark.parametrize("virtual", [None, 3])
async def test_sku_trocado_move_e_o_virtual_vai_junto(db: AsyncSession, make_user, monkeypatch,
                                                      virtual):
    """O ML devolve `sku_trocado`: o vínculo muda para o produto do SKU novo (mesmo id) e o
    anúncio recebe o número dele — limitado pelo virtual da LINHA (que fica). Sem virtual: o
    número e o payload de hoje."""
    loja = _Loja(sku_na_loja="y.loja")
    monkeypatch.setattr(
        "app.services.sync_orchestrator.client_for", lambda *a, **k: loja
    )
    user = await make_user()
    ml = await _conta(db, user, IntegrationPlatform.ML)
    x = await _produto(db, user, "x.velho", stock=4)
    y = await _produto(db, user, "y.loja", stock=8)
    extra = {"estoque_virtual_ligado": True, "estoque_virtual": virtual} if virtual else {}
    link = await _vinculo(db, user, ml, x, "MLB1", sku="x.velho", **extra)

    await SyncOrchestrator(db, user_id=user.id, force=True).run([x])

    salvo = await _recarregar(db, link)
    assert salvo.product_id == y.id
    [log] = await _logs(db, link)
    if virtual is None:
        assert [e["qty"] for e in loja.envios] == [4, 8]
        assert log.payload == {"sku_novo": "y.loja", "sku_antigo": "x.velho",
                               "requested_stock": 8}
        assert salvo.stock == 8
    else:
        assert [e["qty"] for e in loja.envios] == [3, 3]
        assert log.payload == {"sku_novo": "y.loja", "sku_antigo": "x.velho",
                               "requested_stock": 3, "estoque_virtual": 3, "sem_virtual": 8}
        assert (salvo.stock, salvo.estoque_virtual_ligado, salvo.estoque_virtual) == (3, True, 3)


@pytest.mark.asyncio
async def test_sku_trocado_sem_destino_reenvia_o_limitado(db: AsyncSession, make_user,
                                                          monkeypatch):
    """SKU novo que não existe no DaVinci: fica onde está e reenvia o número de E1 (o limitado)."""
    loja = _Loja(sku_na_loja="nao.existe")
    monkeypatch.setattr("app.services.sync_orchestrator.client_for", lambda *a, **k: loja)
    user = await make_user()
    ml = await _conta(db, user, IntegrationPlatform.ML)
    x = await _produto(db, user, "x.velho", stock=40)
    link = await _vinculo(db, user, ml, x, "MLB1", sku="x.velho", estoque_virtual_ligado=True,
                          estoque_virtual=2)
    await SyncOrchestrator(db, user_id=user.id, force=True).run([x])
    assert [e["qty"] for e in loja.envios] == [2, 2]
    [log] = await _logs(db, link)
    assert log.payload["requested_stock"] == 2
    assert (log.payload["estoque_virtual"], log.payload["sem_virtual"]) == (2, 40)
    assert log.error_code == "sku_divergente"


# --------------------------------------------------------------------------- E3 — Carrefour


@pytest.mark.asyncio
@pytest.mark.parametrize("virtual,esperado", [(None, 14), (5, 5), (50, 14), (0, 0)])
async def test_carrefour_o_recalculo_do_cron_limita(db, make_user, monkeypatch, virtual,
                                                   esperado):
    """O cron do Carrefour RECALCULA o número antes de mandar o lote (sem passar pelo
    `update_stock`): sem o limite ali o lote mandaria o número cheio."""
    user = await make_user()
    bling = await _conta(db, user, IntegrationPlatform.BLING, name="Bling")
    carrefour = await _conta(db, user, IntegrationPlatform.CARREFOUR, name="Poofy")
    product = await _produto(db, user, "exact-1", stock=999)
    db.add(ProductLink(user_id=user.id, product_id=product.id, integration_id=bling.id,
                       platform=IntegrationPlatform.BLING, external_id="10",
                       external_sku="exact-1"))
    extra = (
        {"estoque_virtual_ligado": True, "estoque_virtual": virtual} if virtual is not None else {}
    )
    target = ProductLink(user_id=user.id, product_id=product.id, integration_id=carrefour.id,
                         platform=IntegrationPlatform.CARREFOUR, external_id="123",
                         external_sku="exact-1", **extra)
    db.add(target)
    await db.commit()

    async def fake_get(self, ident):  # noqa: ANN001
        return {"id": 10, "codigo": "exact-1", "situacao": "A",
                "estoque": {"saldoVirtualTotal": 14}}

    async def fake_client(self, integration):  # noqa: ANN001
        return BlingClient({})

    monkeypatch.setattr(BlingClient, "get_product", fake_get)
    monkeypatch.setattr(SyncOrchestrator, "_client", fake_client)
    assert await refresh_carrefour_stock_target(target.id) == esperado


# --------------------------------------------------------------------------- E4/E5 — conferências


class _Config:
    discrepancy_check_commit = True


class _ShopeeFalso(ShopeeClient):
    def __init__(self, na_loja: int):
        super().__init__({"access_token": "t", "shop_id": 1})
        self.na_loja = na_loja
        self.envios: list[int] = []

    async def get_model_stock(self, item_id, model_id):  # noqa: ANN001
        return self.na_loja

    async def update_stock(self, link, qty, **kw):  # noqa: ANN001
        self.envios.append(qty)
        return SyncResult(status=SyncStatus.OK, qty_before=link.stock, qty_after=qty)


class _MLFalso(MercadoLivreClient):
    def __init__(self):
        super().__init__({"access_token": "t", "expires_at": 9999999999})
        self.envios: list[int] = []

    async def update_stock(self, link, qty, **kw):  # noqa: ANN001
        self.envios.append(qty)
        return SyncResult(status=SyncStatus.OK, qty_before=link.stock, qty_after=qty)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "virtual,na_loja,corrige_para",
    [
        (None, 1, [1182]),  # hoje: compara com product.stock e corrige para ele
        (None, 1182, []),
        (1, 1, []),  # o caso real: com virtual 1 a conferência NÃO devolve 1.182
        (1, 1182, [1]),  # e a correção nunca manda mais que o virtual
    ],
)
async def test_conferencia_shopee_compara_com_o_limitado(
    db, make_user, monkeypatch, virtual, na_loja, corrige_para
):
    user = await make_user()
    extra = {"estoque_virtual_ligado": True, "estoque_virtual": virtual} if virtual else {}
    integ, _ci, link = await _barbosa(db, user, **extra)
    falso = _ShopeeFalso(na_loja)
    monkeypatch.setattr(shopee_discrepancy_check, "client_for", lambda *a, **k: falso)
    monkeypatch.setattr(shopee_discrepancy_check, "API_DELAY_SECONDS", 0)
    monkeypatch.setattr(shopee_discrepancy_check, "get_settings", lambda: _Config())

    stats = await shopee_discrepancy_check._check_integration(db, integ)

    assert falso.envios == corrige_para
    assert stats["fixed"] == len(corrige_para)
    if corrige_para:
        assert (await _recarregar(db, link)).stock == corrige_para[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "virtual,na_loja,corrige_para", [(None, 0, [30]), (None, 30, []), (4, 4, []), (4, 30, [4])]
)
async def test_conferencia_ml_compara_com_o_limitado(
    db, make_user, monkeypatch, virtual, na_loja, corrige_para
):
    user = await make_user()
    ml = await _conta(db, user, IntegrationPlatform.ML)
    p = await _produto(db, user, "m1", stock=30)
    extra = {"estoque_virtual_ligado": True, "estoque_virtual": virtual} if virtual else {}
    await _vinculo(db, user, ml, p, "MLB9", **extra)
    falso = _MLFalso()

    async def _lido(client, item_id, variation_id):  # noqa: ANN001
        return na_loja

    monkeypatch.setattr(ml_discrepancy_check, "client_for", lambda *a, **k: falso)
    monkeypatch.setattr(ml_discrepancy_check, "_get_ml_stock", _lido)
    monkeypatch.setattr(ml_discrepancy_check, "API_DELAY_SECONDS", 0)
    monkeypatch.setattr(ml_discrepancy_check, "get_settings", lambda: _Config())

    await ml_discrepancy_check._check_integration(db, ml)
    assert falso.envios == corrige_para


@pytest.mark.asyncio
async def test_conferencia_so_relatorio_conta_pelo_limitado(db, make_user, monkeypatch):
    """No modo de hoje (só relatório), o virtual também não vira divergência falsa."""
    user = await make_user()
    integ, _ci, _link = await _barbosa(db, user, estoque_virtual_ligado=True, estoque_virtual=1)

    class _SoRelatorio:
        discrepancy_check_commit = False

    falso = _ShopeeFalso(1)
    monkeypatch.setattr(shopee_discrepancy_check, "client_for", lambda *a, **k: falso)
    monkeypatch.setattr(shopee_discrepancy_check, "API_DELAY_SECONDS", 0)
    monkeypatch.setattr(shopee_discrepancy_check, "get_settings", lambda: _SoRelatorio())
    stats = await shopee_discrepancy_check._check_integration(db, integ)
    assert (stats["would_fix"], falso.envios) == (0, [])


# --------------------------------------------------------------------------- L1 — vigia


@pytest.mark.asyncio
async def test_vigia_nao_acusa_atraso_no_virtual(db: AsyncSession, make_user, soma_ligada):
    """O vigia compara o publicado com o que o envio manda: com virtual 1 e o anúncio em 1, está
    certo; o mesmo 1 sem virtual (há horas) continua sendo atraso, como hoje."""
    user = await make_user()
    velho = datetime.now(UTC) - timedelta(hours=12)
    integ, ci, link = await _barbosa(db, user, estoque_virtual_ligado=True, estoque_virtual=1)
    link.stock = 1
    link.last_sync_at = velho
    sem = await _vinculo(db, user, integ, ci, "22499563693", "219623382065", stock=1,
                         last_sync_at=velho)
    await db.commit()

    medida = await vigia_estoque_familia._medir(db)

    assert medida["total"] == 2
    assert medida["certos"] == 1
    assert [(a["publicado"], a["esperado"]) for a in medida["atrasados"]] == [(1, 1222)]
    assert sem.id != link.id


# --------------------------------------------------------------------------- L3 — trava de zero


@pytest.mark.asyncio
async def test_trava_de_zero_do_ml_com_virtual_0_sem_force():
    """§6.5: o limitado 0 vai ao `update_stock` como qualquer zero. Sem `force` e com o anúncio em
    5, a trava B1 segura (antes de qualquer chamada ao ML) e o 0 sai no próximo envio com force
    (rota do virtual, aviso do Bling, pedido, sincronizações manuais) ou na noturna com o Bling
    confirmado."""
    link = ProductLink(platform=IntegrationPlatform.ML, external_id="MLB1", stock=5,
                       estoque_virtual_ligado=True, estoque_virtual=0)
    qty = estoque_virtual.limitar(30, link)
    r = await MercadoLivreClient({"access_token": "t"}).update_stock(link, qty)
    assert (qty, r.status, r.error_code) == (0, SyncStatus.SKIPPED, "b1_guard_zero_block")


# --------------------------------------------------------------------------- rota (item 4)


def _url(link) -> str:
    return f"/api/product-links/{link.id}/estoque-virtual"


@pytest.mark.asyncio
async def test_rota_recusa_com_o_motivo_e_nao_muda_nada(db: AsyncSession, client, pessoa, loja):
    integ, _ci, link = await _barbosa(db, pessoa)
    casos = [
        ({"ligado": True, "numero": -1}, "negativo"),
        ({"ligado": True, "numero": "-3"}, "negativo"),
        ({"ligado": True, "numero": 1.5}, "1,5 não vale"),
        ({"ligado": True, "numero": "1,5"}, "1,5 não vale"),
        ({"ligado": True, "numero": "1.000"}, "inteiro"),
        ({"ligado": True, "numero": "abc"}, "número inteiro"),
        ({"ligado": True, "numero": True}, "número inteiro"),
        ({"ligado": True, "numero": None}, "Para ligar o estoque virtual, informe o número"),
        ({"ligado": True}, "Para ligar o estoque virtual, informe o número"),
        ({"ligado": "sim", "numero": 1}, "ligado ou desligado"),
        ({"numero": 1}, "ligado ou desligado"),
        ({"ligado": False, "numero": -2}, "negativo"),
    ]
    for corpo, motivo in casos:
        r = await client.post(_url(link), json=corpo)
        assert r.status_code == 422, (corpo, r.text)
        assert r.json()["detail"]["code"] == "estoque_virtual_invalido"
        assert motivo in r.json()["detail"]["message"], (corpo, r.json())
    salvo = await _recarregar(db, link)
    assert (salvo.estoque_virtual_ligado, salvo.estoque_virtual, salvo.estoque_virtual_por) == (
        False, None, None)
    assert loja.envios == []
    assert integ.id == salvo.integration_id


@pytest.mark.asyncio
async def test_rota_liga_envia_na_hora_devolve_x_e_y_e_desliga(
    db: AsyncSession, client, pessoa, loja, soma_ligada
):
    """O caso real pela rota: ligar 1 envia 1 na hora (force, como o sincronizar individual) e
    devolve o vínculo, X = 1.222 (sem o virtual) e Y = 1 (com ele); o GET mostra o X sem enviar;
    PATCH desligado (sem número) volta a mandar 1.222 e guarda o 1."""
    _integ, _ci, link = await _barbosa(db, pessoa)

    r = await client.post(_url(link), json={"ligado": True, "numero": 1})
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["ligado"], d["numero"], d["sem_virtual"], d["com_virtual"]) == (True, 1, 1222, 1)
    assert loja.envios[-1]["qty"] == 1 and loja.envios[-1]["force"] is True
    assert (d["envio"]["status"], d["envio"]["enviado"]) == ("ok", 1)
    v = d["vinculo"]
    assert v["id"] == str(link.id)
    assert (v["estoque_virtual_ligado"], v["estoque_virtual"]) == (True, 1)
    assert (v["estoque_virtual_por"], v["estoque_virtual_por_nome"]) == (str(pessoa.id), "Harry")
    assert v["estoque_virtual_em"] is not None
    assert (v["stock"], v["last_sync_status"]) == (1, "ok")
    assert v["last_sync_at"] is not None
    assert d["aviso"] is None
    [log] = await _logs(db, link)
    assert log.payload == {"requested_stock": 1, "estoque_virtual": 1, "sem_virtual": 1222}

    envios = len(loja.envios)
    r = await client.get(_url(link))
    assert r.status_code == 200, r.text
    g = r.json()
    assert (g["ligado"], g["numero"], g["sem_virtual"], g["com_virtual"]) == (True, 1, 1222, 1)
    assert g["envio"] is None
    assert len(loja.envios) == envios  # o GET não envia

    # A listagem de vínculos mostra os campos (só leitura).
    r = await client.get("/api/product-links", params={"product_id": str(link.product_id)})
    [lo] = [x for x in r.json() if x["id"] == str(link.id)]
    assert (lo["estoque_virtual_ligado"], lo["estoque_virtual"]) == (True, 1)

    r = await client.patch(_url(link), json={"ligado": False})
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["ligado"], d["numero"], d["sem_virtual"], d["com_virtual"]) == (False, 1, 1222, 1222)
    assert loja.envios[-1]["qty"] == 1222
    assert d["vinculo"]["stock"] == 1222
    salvo = await _recarregar(db, link)
    assert (salvo.estoque_virtual_ligado, salvo.estoque_virtual) == (False, 1)

    # Mudar o número já ligado, com o número em texto.
    r = await client.post(_url(link), json={"ligado": True, "numero": "7"})
    assert (r.status_code, r.json()["com_virtual"], loja.envios[-1]["qty"]) == (200, 7, 7)


@pytest.mark.asyncio
async def test_rota_ex2_virtual_zero_e_modo_ferias(db: AsyncSession, client, pessoa, loja):
    """Ex2 do dono (0 e virtual 1 → 0) e virtual 0 (passa a trava de zero pelo force e o Flex vê a
    variação parada). Modo férias: grava, o envio fica congelado e vale ao sair."""
    integ = await _conta(db, pessoa, IntegrationPlatform.ML)
    zero = await _produto(db, pessoa, "z0", stock=0)
    cem = await _produto(db, pessoa, "c100", stock=100)
    l0 = await _vinculo(db, pessoa, integ, zero, "MLB1", stock=0)
    l1 = await _vinculo(db, pessoa, integ, cem, "MLB2", stock=100)

    r = await client.post(_url(l0), json={"ligado": True, "numero": 1})
    assert (r.json()["sem_virtual"], r.json()["com_virtual"], loja.envios[-1]["qty"]) == (0, 0, 0)

    r = await client.post(_url(l1), json={"ligado": True, "numero": 0})
    d = r.json()
    assert (d["sem_virtual"], d["com_virtual"], loja.envios[-1]) == (
        100, 0, {"external_id": "MLB2", "variation_id": None, "qty": 0, "force": True,
                 "sku_esperado": "c100"})
    assert d["vinculo"]["stock"] == 0
    assert "Flex" in d["aviso"]

    integ.vacation_mode = True
    await db.commit()
    envios = len(loja.envios)
    r = await client.post(_url(l1), json={"ligado": True, "numero": 3})
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["ligado"], d["numero"], d["com_virtual"]) == (True, 3, 3)
    assert (d["envio"]["status"], d["envio"]["error_code"]) == ("skipped", "vacation_mode")
    assert "modo férias" in d["aviso"]
    assert len(loja.envios) == envios
    assert (await _recarregar(db, l1)).stock == 0  # o anúncio fica com o último enviado


@pytest.mark.asyncio
async def test_rota_cerca_bling_e_permissao(db: AsyncSession, client, make_user, auth_as, loja):
    dono = await make_user(permissions=PERM)
    auth_as(dono)
    integ = await _conta(db, dono, IntegrationPlatform.ML)
    p = await _produto(db, dono, "p1", stock=5)
    link = await _vinculo(db, dono, integ, p, "MLB1")
    bling = await _conta(db, dono, IntegrationPlatform.BLING)
    lb = await _vinculo(db, dono, bling, await _produto(db, dono, "p2"), "77")

    r = await client.post(_url(lb), json={"ligado": True, "numero": 1})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "vinculo_bling")
    r = await client.post(f"/api/product-links/{uuid.uuid4()}/estoque-virtual",
                          json={"ligado": True, "numero": 1})
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "vinculo_nao_encontrado")

    integ.archived_at = datetime.now(UTC)
    await db.commit()
    r = await client.post(_url(link), json={"ligado": True, "numero": 1})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "conta_arquivada")
    r = await client.post(_url(link), json={"ligado": False})  # desligar sempre pode
    assert r.status_code == 200, r.text
    assert (r.json()["envio"]["error_code"], r.json()["aviso"]) == (
        "archived", "A conta está arquivada: o DaVinci não envia estoque para ela.")
    integ.archived_at = None
    await db.commit()

    # Fora da cerca da equipe: 404, como se o vínculo não existisse.
    db.add(StoreInfo(user_id=dono.id, platform="mercadolivre", account_name="outra",
                     sales_team=101, integration_id=None))
    await db.commit()
    vendedor = await make_user(permissions=PERM)
    vendedor.sales_teams = [101]
    await db.commit()
    auth_as(vendedor)
    for chamada in (client.get(_url(link)),
                    client.post(_url(link), json={"ligado": True, "numero": 1})):
        r = await chamada
        assert (r.status_code, r.json()["detail"]["code"]) == (404, "vinculo_nao_encontrado")

    so_ver = await make_user(permissions={"produtos": {"view": True}})
    auth_as(so_ver)
    assert (await client.get(_url(link))).status_code == 200
    assert (await client.post(_url(link), json={"ligado": True, "numero": 1})).status_code == 403
    assert (await client.patch(_url(link), json={"ligado": True, "numero": 1})).status_code == 403

    salvo = await _recarregar(db, link)
    assert salvo.estoque_virtual_ligado is False
    assert loja.envios == []  # conta arquivada não recebe envio; o resto foi recusado


# --------------------------------------------------------------------------- linha do vínculo


@pytest.mark.asyncio
async def test_virtual_e_da_linha_trocar_mantem_desfazer_apaga(
    db: AsyncSession, client, pessoa, loja
):
    """Item 5: trocar o produto (vínculo manual MOVE o mesmo registro) mantém o virtual; desfazer
    voltando ao automático de produto excluído o apaga; desfazer que apaga o vínculo o leva
    junto."""
    from app.models import ListingVariation

    integ = await _conta(db, pessoa, IntegrationPlatform.ML)
    velho = await _produto(db, pessoa, "dg053.sp", situacao="E")
    novo = await _produto(db, pessoa, "dg053.ci", stock=9)
    outro = await _produto(db, pessoa, "dg054.ci", stock=6)
    link = await _vinculo(db, pessoa, integ, velho, "MLB7", "V1", sku="dg053.sp", stock=4,
                          estoque_virtual_ligado=True, estoque_virtual=2)
    db.add(ListingVariation(integration_id=integ.id, platform=integ.platform, external_id="MLB7",
                            variation_id="V1", sku_loja="dg053.sp"))
    await db.commit()

    chave = {"integration_id": str(integ.id), "external_id": "MLB7", "variation_id": "V1"}
    r = await client.post("/api/vinculos/manual", json={**chave, "product_id": str(novo.id)})
    assert r.status_code == 200, r.text
    v = r.json()["vinculo"]
    assert (v["id"], v["estoque_virtual_ligado"], v["estoque_virtual"]) == (str(link.id), True, 2)
    assert r.json()["envio"]["enviado"] == 2  # 9 limitado a 2

    r = await client.post("/api/vinculos/manual", json={**chave, "product_id": str(outro.id)})
    assert r.json()["vinculo"]["estoque_virtual"] == 2 and r.json()["envio"]["enviado"] == 2

    r = await client.post("/api/vinculos/manual/desfazer", json=chave)
    d = r.json()
    assert d["acao"] == "voltou_ao_excluido"
    assert (d["vinculo"]["estoque_virtual_ligado"], d["vinculo"]["estoque_virtual"]) == (False,
                                                                                         None)
    assert d["envio"]["enviado"] == 0

    # Desfazer que apaga: a linha (e o virtual) somem.
    l2 = await _vinculo(db, pessoa, integ, novo, "MLB8", estoque_virtual_ligado=True,
                        estoque_virtual=1, origem="manual")
    r = await client.post("/api/vinculos/manual/desfazer",
                          json={"integration_id": str(integ.id), "external_id": "MLB8"})
    assert r.json()["acao"] == "apagado"
    assert (
        await db.execute(select(ProductLink.id).where(ProductLink.id == l2.id))
    ).first() is None


# --------------------------------------------------------------------------- migration 0531


def _carregar_0531():
    path = Path(__file__).parents[1] / "alembic/versions/0531_estoque_virtual.py"
    spec = importlib.util.spec_from_file_location("migracao_0531_estoque_virtual", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.asyncio
async def test_migracao_nasce_desligada_e_o_downgrade_recusa_com_virtual_ligado(monkeypatch):
    """0531: todos os vínculos nascem desligados e nenhum muda (produto, chave, estoque,
    updated_at); os CHECKs recusam número negativo e ligar sem número; o downgrade recusa
    enquanto houver virtual ligado e, sem nenhum, tira as colunas e deixa as linhas."""
    mod = _carregar_0531()
    schema = f"m0531_{uuid.uuid4().hex[:10]}"
    velho = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    ids = [uuid.uuid4() for _ in range(3)]

    async with app_db.engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))

        def rodar(sync):
            s = schema
            sync.execute(text(f'CREATE TABLE "{s}".users (id uuid PRIMARY KEY)'))
            sync.execute(text(
                f'CREATE TABLE "{s}".product_links (id uuid PRIMARY KEY, product_id uuid NOT NULL,'
                " integration_id uuid NOT NULL, external_id text NOT NULL, stock int,"
                " updated_at timestamptz NOT NULL DEFAULT now())"
            ))
            for n, lid in enumerate(ids):
                sync.execute(
                    text(f'INSERT INTO "{s}".product_links VALUES (:id, :p, :i, :e, :st, :u)'),
                    {"id": lid, "p": uuid.uuid4(), "i": uuid.uuid4(), "e": f"MLB{n}", "st": n,
                     "u": velho},
                )
            antes = sync.execute(
                text(f'SELECT * FROM "{s}".product_links ORDER BY id')
            ).all()

            ops = Operations(MigrationContext.configure(sync))
            monkeypatch.setattr(mod, "op", ops)
            monkeypatch.setattr(mod, "SCHEMA", s)
            mod.upgrade()

            depois = sync.execute(text(
                "SELECT id, product_id, integration_id, external_id, stock, updated_at"
                f' FROM "{s}".product_links ORDER BY id'
            )).all()
            assert depois == antes
            virtuais = sync.execute(text(
                "SELECT DISTINCT estoque_virtual_ligado, estoque_virtual, estoque_virtual_por,"
                f' estoque_virtual_em FROM "{s}".product_links'
            )).all()
            assert virtuais == [(False, None, None, None)]
            for ruim in (
                "SET estoque_virtual = -1",
                "SET estoque_virtual_ligado = true",
                "SET estoque_virtual_por = gen_random_uuid()",  # FK users
            ):
                nested = sync.begin_nested()
                with pytest.raises(Exception):  # noqa: B017 — CHECK / FK
                    sync.execute(text(f'UPDATE "{s}".product_links {ruim}'))
                nested.rollback()
            sync.execute(
                text(f'UPDATE "{s}".product_links SET estoque_virtual_ligado = true,'
                     " estoque_virtual = 0 WHERE id = :i"),
                {"i": ids[0]},
            )
            nested = sync.begin_nested()
            with pytest.raises(RuntimeError, match="desligue os estoques virtuais antes"):
                mod.downgrade()
            nested.rollback()
            sync.execute(text(f'UPDATE "{s}".product_links SET estoque_virtual_ligado = false'))

            mod.downgrade()
            colunas = {
                r[0]
                for r in sync.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns"
                        " WHERE table_schema = :s AND table_name = 'product_links'"
                    ),
                    {"s": s},
                ).all()
            }
            assert not {c for c in colunas if c.startswith("estoque_virtual")}
            assert sync.execute(text(f'SELECT count(*) FROM "{s}".product_links')).scalar() == 3

        try:
            await conn.run_sync(rodar)
        finally:
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
