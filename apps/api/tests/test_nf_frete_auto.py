"""Endpoint POST /api/nf-cadastro/faturamento/conferir-frete/auto.

Prefill do confere-frete a partir do pedido: CEP destino de bling_orders,
dimensões do produto (Bling, monkeypatch) e frete projetado da Tabela de Preços.
Best-effort — frete None + aviso quando não resolve.

M-1010 (17/12/2026): com a troca ligada (BLING_API_BASE) a caixa vem do cadastro de produtos do
DaVinci (o ERP: o de verdade, erp_local.api.create_app numa base SQLite temporária ligada por
httpx.ASGITransport, ou um transporte de mentira), sem get_product. Hoje (desligada) a resposta
segue a do Bling e o cadastro só é comparado depois dela (registro "nf_frete_medidas_divergem").
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import get_settings
from app.erp_local.api import create_app
from app.models import (
    BlingOrder,
    PricingAccount,
    PricingPlatform,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    Segment,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import nf_frete_auto
from app.services.pricing import colunas_cadastro

_ROTA = "/api/nf-cadastro/faturamento/conferir-frete/auto"
ERP_LIGADO = "http://erp:8765/api/erp-local/bling/v3"
# A caixa que o Bling dá ao sku-1 nos testes de hoje, como o modal recebe.
CAIXA_SKU1 = {"width": "20", "height": "10", "length": "15", "weight": "1.2"}


async def esperar_segundo_plano() -> None:
    """Espera a comparação com o cadastro (M-1010) que a rota deixou rodando."""
    pendentes = list(nf_frete_auto._EM_SEGUNDO_PLANO)
    if pendentes:
        await asyncio.gather(*pendentes, return_exceptions=True)


@pytest_asyncio.fixture(autouse=True)
async def _cadastro_sem_erp_m1010(monkeypatch):
    """M-1010: nos testes não há ERP; a lista do cadastro responde 503 (como fora do ar), a
    lembrança da lista começa vazia e a comparação em segundo plano termina antes do teste."""
    monkeypatch.setattr(
        colunas_cadastro, "_TRANSPORTE_ERP", httpx.MockTransport(lambda r: httpx.Response(503))
    )
    monkeypatch.setattr(nf_frete_auto, "_cadastro_comparar", {"lido_em": None, "indice": None})
    yield
    await esperar_segundo_plano()


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def pedido_setup(db: AsyncSession, admin: User) -> dict:
    """Loja com conta na Tabela de Preços (root celular slot 2 = shipping2) +
    um pedido com CEP destino e um item mapeado nesse slot."""
    root = Segment(slug="celular", name="Celular", parent_id=None, sort_order=0)
    db.add(root)
    await db.flush()
    leaf = Segment(
        slug="celular-normal",
        name="Normal",
        parent_id=root.id,
        sort_order=1,  # product_type = sort_order + 1 = 2 → shipping2
    )
    db.add(leaf)
    await db.flush()

    store = StoreInfo(
        user_id=admin.id,
        platform="amazon",
        account_name="conta-amz",
        bling_store_id="loja77",
    )
    db.add(store)
    await db.flush()

    acc = PricingAccount(
        user_id=admin.id,
        name="conta-amz",
        platform=PricingPlatform.AMAZON,
        segment_id=root.id,
        store_info_id=store.id,
        shipping2=Decimal("30.00"),
    )
    db.add(acc)
    db.add(
        PricingProduct(
            user_id=admin.id,
            sku="sku-1",
            name="Produto 1",
            segment_id=leaf.id,
        )
    )
    db.add(
        BlingOrder(
            numero="990001",
            loja="loja77",
            item_index=0,
            item_produto_id=555,
            item_codigo="sku-1",
            item_descricao="Produto 1",
            item_quantidade=2,
            cep_destino="01310100",
            nome_destinatario="Fulano",
        )
    )
    await db.commit()
    return {"store_id": store.id}


@pytest.mark.asyncio
async def test_auto_resolve_cep_dims_e_frete(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    pedido_setup: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    auth_as(admin)
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "nf_origem_cep", "13400853", raising=False)

    async def _fake_client(session):
        class _C:
            async def get_product(self, pid):
                return {
                    "dimensoes": {"largura": "20", "altura": "10", "profundidade": "15"},
                    "pesoBruto": "1.2",
                }

        return _C()

    monkeypatch.setattr(nf_frete_auto.nf_emissao_gerar, "_bling_client_opt", _fake_client)

    r = await client.post(_ROTA, json={"pedido_bling": "990001"})
    assert r.status_code == 200
    data = r.json()
    assert data["from_cep"] == "13400853"
    assert data["to_cep"] == "01310100"
    assert data["frete_projetado"] == "30.00"
    assert data["plataforma"] == "Amazon"
    assert data["conta"] == "conta-amz"
    assert len(data["produtos"]) == 1
    p = data["produtos"][0]
    assert p["width"] == "20" and p["height"] == "10" and p["length"] == "15"
    assert p["weight"] == "1.2" and p["quantity"] == 2
    assert data["avisos"] == []


@pytest.mark.asyncio
async def test_auto_sem_dimensao_usa_fallback_e_avisa(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    pedido_setup: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    auth_as(admin)
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "nf_origem_cep", "13400853", raising=False)

    async def _fake_client(session):
        class _C:
            async def get_product(self, pid):
                return {}  # sem dimensoes

        return _C()

    monkeypatch.setattr(nf_frete_auto.nf_emissao_gerar, "_bling_client_opt", _fake_client)

    r = await client.post(_ROTA, json={"pedido_bling": "990001"})
    assert r.status_code == 200
    data = r.json()
    p = data["produtos"][0]
    # caixa fallback
    assert p["width"] == "20" and p["height"] == "15" and p["length"] == "10"
    assert any("dimens" in a.lower() for a in data["avisos"])
    # frete ainda resolve (não depende das dims)
    assert data["frete_projetado"] == "30.00"


@pytest.mark.asyncio
async def test_auto_sem_origem_cep_400(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    pedido_setup: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    auth_as(admin)
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "nf_origem_cep", "", raising=False)
    r = await client.post(_ROTA, json={"pedido_bling": "990001"})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "nf_origem_cep_missing"


@pytest.mark.asyncio
async def test_auto_pedido_inexistente_404(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    monkeypatch: pytest.MonkeyPatch,
):
    auth_as(admin)
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "nf_origem_cep", "13400853", raising=False)
    r = await client.post(_ROTA, json={"pedido_bling": "nao-existe"})
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "nf_pedido_nao_encontrado"


@pytest.mark.asyncio
async def test_auto_sem_pricing_frete_none_com_aviso(
    db: AsyncSession,
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    monkeypatch: pytest.MonkeyPatch,
):
    """Pedido de loja sem conta na Tabela de Preços → frete None + aviso, nunca
    chuta o projetado."""
    store = StoreInfo(
        user_id=admin.id,
        platform="amazon",
        account_name="conta-sem-preco",
        bling_store_id="loja88",
    )
    db.add(store)
    db.add(
        BlingOrder(
            numero="990002",
            loja="loja88",
            item_index=0,
            item_produto_id=999,
            item_codigo="sku-x",
            item_descricao="Produto X",
            item_quantidade=1,
            cep_destino="20040002",
            nome_destinatario="Beltrano",
        )
    )
    await db.commit()

    auth_as(admin)
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "nf_origem_cep", "13400853", raising=False)

    async def _fake_client(session):
        return None  # sem integração Bling

    monkeypatch.setattr(nf_frete_auto.nf_emissao_gerar, "_bling_client_opt", _fake_client)

    r = await client.post(_ROTA, json={"pedido_bling": "990002"})
    assert r.status_code == 200
    data = r.json()
    assert data["frete_projetado"] is None
    assert any("projetado" in a.lower() for a in data["avisos"])
    # sem integração Bling → a caixa do cadastro do DaVinci (M-1010); sem ERP aqui → caixa padrão
    assert any("padrão" in a.lower() for a in data["avisos"])


@pytest.mark.asyncio
async def test_auto_exige_auth(client: AsyncClient):
    r = await client.post(_ROTA, json={"pedido_bling": "990001"})
    assert r.status_code in (401, 403)


# ── M-1072 (17/12/2026): Puxar do pedido pelo nº da plataforma ─────────────────


def _sem_bling(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "nf_origem_cep", "13400853", raising=False)

    async def _fake_client(session):
        return None

    monkeypatch.setattr(nf_frete_auto.nf_emissao_gerar, "_bling_client_opt", _fake_client)


def _item(numero: str, idx: int, *, numeroloja: str | None, loja: str = "loja77", **kw):
    from datetime import UTC, datetime

    return BlingOrder(
        numero=numero,
        numeroloja=numeroloja,
        loja=loja,
        item_index=idx,
        item_produto_id=555,
        item_codigo=kw.pop("sku", "sku-1"),
        item_descricao="Produto",
        item_quantidade=kw.pop("quantidade", 1),
        cep_destino=kw.pop("cep", "01310100"),
        nome_destinatario="Fulano",
        data=kw.pop("data", datetime(2026, 12, 16, tzinfo=UTC)),
        **kw,
    )


@pytest.mark.asyncio
async def test_m1072_acha_pelo_numero_da_plataforma_com_todos_os_itens(
    db: AsyncSession,
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    pedido_setup: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    db.add_all(
        [
            _item("314711", 0, numeroloja="2612162AWPSD54", quantidade=2),
            _item("314711", 1, numeroloja="2612162AWPSD54", sku="sku-2"),
            _item("314711", 2, numeroloja="2612162AWPSD54", sku="sku-3"),
        ]
    )
    await db.commit()
    auth_as(admin)
    _sem_bling(monkeypatch)

    pela_plataforma = await client.post(_ROTA, json={"pedido_bling": "2612162AWPSD54"})
    assert pela_plataforma.status_code == 200, pela_plataforma.text
    dados = pela_plataforma.json()
    assert [p["id"] for p in dados["produtos"]] == ["0", "1", "2"]
    assert [p["quantity"] for p in dados["produtos"]] == [2, 1, 1]
    assert dados["to_cep"] == "01310100" and dados["plataforma"] == "Amazon"
    assert not any("Há " in a for a in dados["avisos"])
    assert not any("bling" in a.lower() for a in dados["avisos"])

    # O nº de hoje continua achando o mesmo pedido.
    pelo_antigo = await client.post(_ROTA, json={"pedido_bling": "314711"})
    assert pelo_antigo.status_code == 200
    assert pelo_antigo.json()["produtos"] == dados["produtos"]

    # Nenhum dos dois: 404 como hoje.
    r = await client.post(_ROTA, json={"pedido_bling": "2612162XXXXXXX"})
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "nf_pedido_nao_encontrado"


@pytest.mark.asyncio
async def test_m1072_mesmo_numero_da_plataforma_em_dois_pedidos_usa_o_mais_novo(
    db: AsyncSession,
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    pedido_setup: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    from datetime import UTC, datetime

    db.add_all(
        [
            _item("314700", 0, numeroloja="2612162AWPSD54", cep="11111111",
                  data=datetime(2026, 12, 10, tzinfo=UTC)),
            _item("314711", 0, numeroloja="2612162AWPSD54", cep="22222222",
                  data=datetime(2026, 12, 16, tzinfo=UTC)),
            _item("314711", 1, numeroloja="2612162AWPSD54", cep="22222222", sku="sku-2",
                  data=datetime(2026, 12, 16, tzinfo=UTC)),
            # excluído não conta
            _item("314799", 0, numeroloja="2612162AWPSD54", cep="33333333",
                  data=datetime(2026, 12, 17, tzinfo=UTC), situacao="excluido"),
            # loja sem cadastro também não (não daria para ler os itens): não vira 404
            _item("314798", 0, numeroloja="2612162AWPSD54", cep="44444444",
                  data=datetime(2026, 12, 17, tzinfo=UTC), loja="loja-sem-cadastro"),
        ]
    )
    await db.commit()
    auth_as(admin)
    _sem_bling(monkeypatch)

    r = await client.post(_ROTA, json={"pedido_bling": "2612162AWPSD54"})
    assert r.status_code == 200, r.text
    dados = r.json()
    assert dados["to_cep"] == "22222222"
    assert len(dados["produtos"]) == 2
    assert "Há 2 pedidos com esse número; usado o mais recente." in dados["avisos"]


@pytest.mark.asyncio
async def test_m1072_avisos_sem_bling(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    pedido_setup: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Sem integração, a caixa vem do cadastro do DaVinci (M-1010): aqui o ERP responde 503
    (fixture `_cadastro_sem_erp_m1010`) e depois uma lista sem o sku-1. Nenhum aviso cita o
    Bling (M-1072)."""
    auth_as(admin)
    _sem_bling(monkeypatch)
    r = await client.post(_ROTA, json={"pedido_bling": "990001"})
    assert r.status_code == 200
    avisos = r.json()["avisos"]
    assert "Cadastro de produtos sem resposta. Usando caixa padrão para todos os itens." in avisos
    assert not any("bling" in a.lower() for a in avisos)

    _erp_de_mentira(monkeypatch, [])
    r = await client.post(_ROTA, json={"pedido_bling": "990001"})
    assert r.status_code == 200
    avisos = r.json()["avisos"]
    assert any(a.startswith("Sem medidas no cadastro (caixa padrão): ") for a in avisos)
    assert not any("bling" in a.lower() for a in avisos)


# ── M-1010: a caixa pelo cadastro do DaVinci ─────────────────────────────────────────────────


def _med(comp: str, larg: str, alt: str, peso: str) -> dict[str, str]:
    """Como o ERP guarda (texto com 3 casas)."""
    return {"length_cm": comp, "width_cm": larg, "height_cm": alt, "gross_weight_kg": peso}


A17 = _med("20.000", "15.000", "8.000", "0.500")
ERP_PRODUTOS = (
    # O sku-1 com a mesma caixa que o Bling dá (20 x 10 x 15, 1,2 kg).
    ("sku-1", "simple", _med("15.000", "20.000", "10.000", "1.200")),
    # dg052 só com tags no cadastro: o dg052.sp do pedido vale pela chave (A17 aparece 2 vezes).
    ("dg052.ci", "simple", A17),
    ("dg052.pi", "simple", A17),
    ("dg052.ra", "simple", _med("99.000", "99.000", "99.000", "9.000")),
    # O kit tem as medidas dele, não as das peças.
    ("b113.20.sp+a075.sp+bp012.sp", "kit", _med("30.000", "42.000", "60.000", "3.400")),
    ("b113.20.sp", "simple", _med("28.000", "40.000", "58.000", "2.530")),
    # Medida zero, sem medida e serviço (fora da lista do ERP): caixa padrão.
    ("zr001", "simple", _med("10.000", "10.000", "0.000", "1.000")),
    ("zr002", "simple", {}),
    ("sv001", "service", _med("1.000", "1.000", "1.000", "1.000")),
)
TAGS = (".ci", ".pi", ".ra", ".sp")


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O cadastro do ERP de verdade, atrás do portão como na produção, contando as chamadas."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname)
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    with app.state.erp.connection() as conn:
        for sku, tipo, detalhes in ERP_PRODUTOS:
            produto = (sku, f"Produto {sku}", tipo, "[]")
            conn.execute("INSERT INTO products VALUES (?,?,?,?)", produto)
            dados = json.dumps({"status": "active", **detalhes})
            conn.execute("INSERT INTO product_details VALUES (?,1,?,'x')", (sku, dados))
        conn.commit()
    transporte = httpx.ASGITransport(app=app)
    chamadas: list[httpx.Request] = []

    class Contando(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            chamadas.append(request)
            return await transporte.handle_async_request(request)

    monkeypatch.setattr(colunas_cadastro, "_TRANSPORTE_ERP", Contando())
    return SimpleNamespace(chamadas=chamadas)


def _erp_de_mentira(monkeypatch, produtos: list[dict], *, espera: float = 0.0) -> list:
    """Uma lista do cadastro fixa (o ERP de mentira); devolve as chamadas."""
    chamadas: list[httpx.Request] = []

    async def _responder(request: httpx.Request) -> httpx.Response:
        chamadas.append(request)
        if espera:
            await asyncio.sleep(espera)
        return httpx.Response(200, json={"produtos": produtos})

    monkeypatch.setattr(colunas_cadastro, "_TRANSPORTE_ERP", httpx.MockTransport(_responder))
    return chamadas


async def _com_tags(db: AsyncSession) -> None:
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    await db.commit()


async def _pedido(db: AsyncSession, numero: str, codigos: list[str]) -> None:
    """Um pedido da loja do pedido_setup (loja77), um item por código."""
    for i, codigo in enumerate(codigos):
        db.add(
            BlingOrder(
                numero=numero,
                loja="loja77",
                item_index=i,
                item_produto_id=7000 + i,
                item_codigo=codigo,
                item_descricao=f"Produto {codigo}",
                item_quantidade=1,
                cep_destino="01310100",
            )
        )
    await db.commit()


def _bling_nunca(monkeypatch) -> None:
    async def _nao(session):
        raise AssertionError("com a troca ligada o Bling não é chamado")

    monkeypatch.setattr(nf_frete_auto.nf_emissao_gerar, "_bling_client_opt", _nao)


def _bling_com_caixa(monkeypatch, chamadas: list | None = None) -> None:
    """O Bling de hoje: o sku-1 com 20 x 10 x 15 e 1,2 kg."""

    async def _fake_client(session):
        class _C:
            async def get_product(self, pid):
                if chamadas is not None:
                    chamadas.append(pid)
                return {
                    "dimensoes": {"largura": "20", "altura": "10", "profundidade": "15"},
                    "pesoBruto": "1.2",
                }

        return _C()

    monkeypatch.setattr(nf_frete_auto.nf_emissao_gerar, "_bling_client_opt", _fake_client)


def _caixa(p: dict) -> dict:
    return {k: p[k] for k in ("width", "height", "length", "weight")}


@pytest.fixture
def com_origem(monkeypatch):
    monkeypatch.setattr(get_settings(), "nf_origem_cep", "13400853", raising=False)


@pytest.mark.asyncio
async def test_m1010_troca_ligada_a_caixa_vem_do_cadastro_sem_bling(
    client, admin, auth_as, pedido_setup, com_origem, erp, monkeypatch
):
    """A mesma resposta de hoje (a mesma caixa do sku-1), lida do cadastro do ERP de verdade numa
    chamada só; o Bling nem é procurado."""
    auth_as(admin)
    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_LIGADO)
    _bling_nunca(monkeypatch)

    r = await client.post(_ROTA, json={"pedido_bling": "990001"})
    assert r.status_code == 200
    data = r.json()
    assert _caixa(data["produtos"][0]) == CAIXA_SKU1
    assert data["produtos"][0]["quantity"] == 2
    assert data["frete_projetado"] == "30.00" and data["to_cep"] == "01310100"
    assert data["avisos"] == []
    assert [c.url.path for c in erp.chamadas] == ["/api/erp-local/vendas-cadastro"]
    await esperar_segundo_plano()
    assert len(erp.chamadas) == 1  # com a troca ligada não há comparação em segundo plano


@pytest.mark.asyncio
async def test_m1010_troca_ligada_tag_kit_e_sem_medida(
    db, client, admin, auth_as, pedido_setup, com_origem, erp, monkeypatch
):
    """dg052.sp pela chave (o valor que mais aparece), o kit com as medidas dele, e a caixa
    padrão em cada item sem as 4 medidas maiores que zero; o aviso não fala de Bling."""
    await _com_tags(db)
    codigos = ["dg052.sp", "b113.20.sp+a075.sp+bp012.sp", "zr001", "zr002", "sv001", "nao-tem"]
    await _pedido(db, "990020", codigos)
    auth_as(admin)
    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_LIGADO)
    _bling_nunca(monkeypatch)

    r = await client.post(_ROTA, json={"pedido_bling": "990020"})
    assert r.status_code == 200
    data = r.json()
    caixas = [_caixa(p) for p in data["produtos"]]
    padrao = {"width": "20", "height": "15", "length": "10", "weight": "0.3"}
    assert caixas == [
        {"width": "15", "height": "8", "length": "20", "weight": "0.5"},
        {"width": "42", "height": "60", "length": "30", "weight": "3.4"},
        padrao,
        padrao,
        padrao,
        padrao,
    ]
    assert "Sem medidas no cadastro (caixa padrão): zr001, zr002, sv001, nao-tem" in data["avisos"]
    assert not any("bling" in a.lower() for a in data["avisos"])
    assert len(erp.chamadas) == 1


@pytest.mark.parametrize(
    "resposta",
    [
        lambda r: httpx.Response(503),
        lambda r: httpx.Response(200, text="não é json"),
        lambda r: httpx.Response(200, json={"outra": []}),
    ],
    ids=["503", "lixo", "sem_lista"],
)
@pytest.mark.asyncio
async def test_m1010_troca_ligada_erp_fora_caixa_padrao_em_todos(
    client, admin, auth_as, pedido_setup, com_origem, monkeypatch, resposta
):
    auth_as(admin)
    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_LIGADO)
    _bling_nunca(monkeypatch)
    monkeypatch.setattr(colunas_cadastro, "_TRANSPORTE_ERP", httpx.MockTransport(resposta))

    r = await client.post(_ROTA, json={"pedido_bling": "990001"})
    assert r.status_code == 200
    data = r.json()
    assert _caixa(data["produtos"][0]) == {
        "width": "20", "height": "15", "length": "10", "weight": "0.3"
    }
    assert "Cadastro de produtos sem resposta. Usando caixa padrão para todos os itens." in (
        data["avisos"]
    )
    assert not any("bling" in a.lower() for a in data["avisos"])
    assert data["frete_projetado"] == "30.00"


@pytest.mark.asyncio
async def test_m1010_troca_ligada_erp_caido_na_rede(
    client, admin, auth_as, pedido_setup, com_origem, monkeypatch
):
    auth_as(admin)
    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_LIGADO)
    _bling_nunca(monkeypatch)

    def _caiu(request):
        raise httpx.ConnectError("sem rota", request=request)

    monkeypatch.setattr(colunas_cadastro, "_TRANSPORTE_ERP", httpx.MockTransport(_caiu))
    r = await client.post(_ROTA, json={"pedido_bling": "990001"})
    assert r.status_code == 200
    assert any("Cadastro de produtos sem resposta" in a for a in r.json()["avisos"])


@pytest.mark.asyncio
async def test_m1010_sem_integracao_bling_usa_o_cadastro(
    client, admin, auth_as, pedido_setup, com_origem, erp, monkeypatch
):
    """Desligada, mas sem cliente do Bling (hoje não acontece): a caixa do cadastro."""
    auth_as(admin)

    async def _sem(session):
        return None

    monkeypatch.setattr(nf_frete_auto.nf_emissao_gerar, "_bling_client_opt", _sem)
    r = await client.post(_ROTA, json={"pedido_bling": "990001"})
    assert r.status_code == 200
    assert _caixa(r.json()["produtos"][0]) == CAIXA_SKU1
    assert r.json()["avisos"] == []


@pytest.mark.asyncio
async def test_m1010_hoje_a_resposta_e_a_do_bling_e_a_diferenca_vai_so_ao_registro(
    client, admin, auth_as, pedido_setup, com_origem, monkeypatch
):
    auth_as(admin)
    assert not get_settings().bling_api_base
    get_product: list = []
    _bling_com_caixa(monkeypatch, get_product)
    chamadas = _erp_de_mentira(
        monkeypatch, [{"sku": "SKU-1", **_med("15.000", "21.000", "10.000", "1.200")}]
    )

    with capture_logs() as logs:
        r = await client.post(_ROTA, json={"pedido_bling": "990001"})
        await esperar_segundo_plano()
    assert r.status_code == 200
    data = r.json()
    assert _caixa(data["produtos"][0]) == CAIXA_SKU1  # a do Bling, como hoje
    assert data["avisos"] == []
    assert get_product == [555]
    assert len(chamadas) == 1
    divergem = [e for e in logs if e["event"] == "nf_frete_medidas_divergem"]
    assert divergem == [
        {
            "event": "nf_frete_medidas_divergem",
            "log_level": "info",
            "itens": [
                {"codigo": "sku-1", "bling": "20x10x15 cm 1.2 kg", "davinci": "21x10x15 cm 1.2 kg"}
            ],
        }
    ]


@pytest.mark.asyncio
async def test_m1010_hoje_sem_medida_no_bling_ou_no_cadastro_tambem_registra(
    db, client, admin, auth_as, pedido_setup, com_origem, monkeypatch
):
    """Bling sem medida (caixa padrão na resposta, como hoje) × cadastro com medida, e o
    contrário."""
    await _pedido(db, "990030", ["sku-1", "sku-2"])
    auth_as(admin)

    async def _fake_client(session):
        class _C:
            async def get_product(self, pid):
                if pid == 7000:  # sku-1: sem medida no Bling
                    return {}
                return {
                    "dimensoes": {"largura": "20", "altura": "10", "profundidade": "15"},
                    "pesoBruto": "1.2",
                }

        return _C()

    monkeypatch.setattr(nf_frete_auto.nf_emissao_gerar, "_bling_client_opt", _fake_client)
    _erp_de_mentira(monkeypatch, [{"sku": "sku-1", **_med("15.000", "20.000", "10.000", "1.200")}])

    with capture_logs() as logs:
        r = await client.post(_ROTA, json={"pedido_bling": "990030"})
        await esperar_segundo_plano()
    data = r.json()
    assert [_caixa(p) for p in data["produtos"]] == [
        {"width": "20", "height": "15", "length": "10", "weight": "0.3"},
        CAIXA_SKU1,
    ]
    assert "Sem dimensões no produto (caixa padrão): sku-1" in data["avisos"]  # como hoje (M-1072)
    (divergem,) = [e for e in logs if e["event"] == "nf_frete_medidas_divergem"]
    assert divergem["itens"] == [
        {"codigo": "sku-1", "bling": None, "davinci": "20x10x15 cm 1.2 kg"},
        {"codigo": "sku-2", "bling": "20x10x15 cm 1.2 kg", "davinci": None},
    ]


@pytest.mark.asyncio
async def test_m1010_hoje_iguais_nao_registram_e_a_lista_e_lida_a_cada_10_min(
    client, admin, auth_as, pedido_setup, com_origem, monkeypatch
):
    auth_as(admin)
    _bling_com_caixa(monkeypatch)
    chamadas = _erp_de_mentira(
        monkeypatch, [{"sku": "sku-1", **_med("15.000", "20.000", "10.000", "1.200")}]
    )
    leituras_tags: list[int] = []
    tags_de_verdade = nf_frete_auto.tags_de_envio

    async def _tags(session):
        leituras_tags.append(1)
        return await tags_de_verdade(session)

    monkeypatch.setattr(nf_frete_auto, "tags_de_envio", _tags)
    indices: list[int] = []
    indexar_de_verdade = nf_frete_auto._indexar

    def _indexar(produtos, tags):
        indices.append(1)
        return indexar_de_verdade(produtos, tags)

    monkeypatch.setattr(nf_frete_auto, "_indexar", _indexar)

    with capture_logs() as logs:
        for _ in range(3):
            r = await client.post(_ROTA, json={"pedido_bling": "990001"})
            assert r.status_code == 200 and _caixa(r.json()["produtos"][0]) == CAIXA_SKU1
            await esperar_segundo_plano()
        # A lista, as tags e o índice: uma vez só nos 3 cliques.
        assert (len(chamadas), len(leituras_tags), len(indices)) == (1, 1, 1)
        # Passados 10 min, a lista é lida de novo.
        nf_frete_auto._cadastro_comparar["lido_em"] -= 601
        await client.post(_ROTA, json={"pedido_bling": "990001"})
        await esperar_segundo_plano()
    assert (len(chamadas), len(leituras_tags), len(indices)) == (2, 2, 2)
    assert not [e for e in logs if e["event"] == "nf_frete_medidas_divergem"]
    assert not [e for e in logs if e["event"] == "nf_frete_medidas_comparacao_falhou"]


@pytest.mark.asyncio
async def test_m1010_hoje_erp_lento_nao_atrasa_a_resposta(
    client, admin, auth_as, pedido_setup, com_origem, monkeypatch
):
    """O ERP leva 5 s: a resposta sai na hora, igual; a comparação desiste em 3 s, só no log, e
    não insiste no ERP pelos próximos 10 min."""
    auth_as(admin)
    _bling_com_caixa(monkeypatch)
    chamadas = _erp_de_mentira(
        monkeypatch, [{"sku": "sku-1", **_med("1.000", "1.000", "1.000", "1.000")}], espera=5.0
    )

    with capture_logs() as logs:
        inicio = time.monotonic()
        r = await client.post(_ROTA, json={"pedido_bling": "990001"})
        demorou = time.monotonic() - inicio
        await esperar_segundo_plano()
        esperou = time.monotonic() - inicio
        r2 = await client.post(_ROTA, json={"pedido_bling": "990001"})
        await esperar_segundo_plano()
    assert demorou < 1.5
    assert 2.5 < esperou < 4.5
    assert r.json() == r2.json()
    assert _caixa(r.json()["produtos"][0]) == CAIXA_SKU1 and r.json()["avisos"] == []
    assert len(chamadas) == 1
    falhou = [e for e in logs if e["event"] == "nf_frete_medidas_comparacao_falhou"]
    assert [e["erro"] for e in falhou] == ["TimeoutError"]
    assert not [e for e in logs if e["event"] == "nf_frete_medidas_divergem"]


@pytest.mark.asyncio
async def test_m1010_hoje_erro_na_comparacao_vai_so_ao_log(
    client, admin, auth_as, pedido_setup, com_origem, monkeypatch
):
    auth_as(admin)
    _bling_com_caixa(monkeypatch)
    _erp_de_mentira(monkeypatch, [{"sku": "sku-1", **_med("1.000", "1.000", "1.000", "1.000")}])

    def _quebra(*a, **k):
        raise RuntimeError("quebrou")

    monkeypatch.setattr(nf_frete_auto, "_medidas_do_davinci", _quebra)
    with capture_logs() as logs:
        r = await client.post(_ROTA, json={"pedido_bling": "990001"})
        await esperar_segundo_plano()
    assert r.status_code == 200 and _caixa(r.json()["produtos"][0]) == CAIXA_SKU1
    falhou = [e for e in logs if e["event"] == "nf_frete_medidas_comparacao_falhou"]
    assert [e["erro"] for e in falhou] == ["RuntimeError"]


@pytest.mark.asyncio
async def test_m1010_hoje_tags_que_falham_nao_derrubam_o_modal(
    db, client, admin, auth_as, pedido_setup, com_origem, monkeypatch
):
    """A leitura das tags (num savepoint, antes da resposta) quebra: a resposta é a de sempre, só
    o log fica, e a session segue boa para o que a rota ainda lê depois."""
    auth_as(admin)
    _bling_com_caixa(monkeypatch)

    async def _quebra(session):
        from sqlalchemy import text

        await session.execute(text("SELECT 1/0"))

    monkeypatch.setattr(nf_frete_auto, "tags_de_envio", _quebra)
    with capture_logs() as logs:
        r = await client.post(_ROTA, json={"pedido_bling": "990001"})
        await esperar_segundo_plano()
    assert r.status_code == 200
    data = r.json()
    assert _caixa(data["produtos"][0]) == CAIXA_SKU1 and data["frete_projetado"] == "30.00"
    assert data["avisos"] == []
    falhou = [e for e in logs if e["event"] == "nf_frete_medidas_comparacao_falhou"]
    assert [e["erro"] for e in falhou] == ["DBAPIError"]
    assert not nf_frete_auto._EM_SEGUNDO_PLANO
    # A mesma coisa direto numa session: o savepoint desfaz o erro e a session segue lendo.
    from sqlalchemy import text

    await db.execute(text("SELECT 1"))
    await nf_frete_auto._comparar_em_segundo_plano(db, [("sku-1", None)])
    assert await db.scalar(text("SELECT 2")) == 2


@pytest.mark.asyncio
async def test_m1010_troca_ligada_tags_que_falham_valem_so_pelo_codigo(
    db, client, admin, auth_as, pedido_setup, com_origem, erp, monkeypatch
):
    """Com a troca, as tags quebram: o modal não cai (só log), o código exato vale e o código
    com tag (sem as tags não acha a chave) fica com a caixa padrão."""
    await _pedido(db, "990040", ["sku-1", "dg052.sp"])
    auth_as(admin)
    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_LIGADO)
    _bling_nunca(monkeypatch)

    async def _quebra(session):
        from sqlalchemy import text

        await session.execute(text("SELECT 1/0"))

    monkeypatch.setattr(nf_frete_auto, "tags_de_envio", _quebra)
    with capture_logs() as logs:
        r = await client.post(_ROTA, json={"pedido_bling": "990040"})
    assert r.status_code == 200
    data = r.json()
    assert [_caixa(p) for p in data["produtos"]] == [
        CAIXA_SKU1,
        {"width": "20", "height": "15", "length": "10", "weight": "0.3"},
    ]
    assert "Sem medidas no cadastro (caixa padrão): dg052.sp" in data["avisos"]
    assert [e["erro"] for e in logs if e["event"] == "nf_frete_tags_falharam"] == ["DBAPIError"]
