"""M-548 (dono, 06/12/2026): a coluna Estoque da tela Vendas com o Disponível do Estoque › Produtos.

  * GET /api/pricing/estoque-vendas: uma leitura de /api/erp-local/estoque-consulta para a aba
    inteira; cada peça da linha soma o código e as tags de envio dele (Cadastros › Tag de envio,
    a regra do número de erp_local/numero.py); tamanho, voltagem e kit depois do ponto não são
    tag; o kit fica com o Disponível dele e fora do grupo do simples.
  * Saldo que o ERP não sabe: a linha fica sem número (null); ERP fora: 503, nunca número velho.
  * O /stock-map continua lendo products.stock (outras telas e robôs).
Os números são os da leitura de 06/12 20h46 que o pedido traz.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    PricingProduct,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    Segment,
    User,
    UserRole,
    UserStatus,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import estoque_movimentacao as mov
from app.services.pricing.estoque_vendas import ROTA_ERP, estoque_da_linha, montar_indice

VER_PRECOS = {"tabela_precos": {"view": True, "edit": False, "delete": False}}
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")


def _p(sku: str, disponivel: int | str | None, *, kit: bool = False) -> dict:
    """Um produto como a rota do ERP devolve (o Disponível em texto)."""
    return {
        "sku": sku,
        "kit": kit,
        "disponivel": None if disponivel is None else str(disponivel),
    }


ESTOQUE = [
    _p("a001.cd", 200),
    _p("a001.ci", 414),  # já com os 7 reservados descontados
    _p("a001.pi", 479),
    _p("a001.ra", 492),
    _p("a001.sa", 0),
    _p("a001.sp", 197),
    _p("a001.ci+a002.ci", 5, kit=True),  # kit: fora do a001 simples
    _p("z0217", 9),
    _p("z2815", 0),
    _p("z2821", 2),
    _p("z2825", 1),
    _p("z2827.us", 1),
    _p("z2829", 1),
    _p("z2832", 1),
    _p("z2830.ci", -2),  # reserva da M-540: negativo entra como está
    _p("z2830.sp", 1),
    # Mala: o Kit 6 Malas é kit no Estoque; tamanhos e conjuntos não são tag do b001.
    _p("b001", 480, kit=True),
    _p("b002", 510, kit=True),
    _p("b001.12", 9000),
    _p("b001.12.18", 7000, kit=True),
    _p("b001.8.12.20.24", 8000, kit=True),
    _p("b005.20", 10),
    _p("b005.20.ci", 3),  # a tag do b005.20
    _p("uaf001m1.110", 4),
    _p("uaf001m1.220", 6),
    _p("z0300", None),  # o ERP não sabe o saldo
]


def _total(indice, sku_linha: str):
    return estoque_da_linha(indice, sku_linha)["total"]


# ── Regras puras ─────────────────────────────────────────────────────


def test_codigo_soma_ele_e_as_tags_dele():
    indice = montar_indice(ESTOQUE, TAGS)
    assert estoque_da_linha(indice, "a001") == {
        "total": 1782,
        "partes": [
            {"sku": "a001.cd", "estoque": 200, "peca": "a001"},
            {"sku": "a001.ci", "estoque": 414, "peca": "a001"},
            {"sku": "a001.pi", "estoque": 479, "peca": "a001"},
            {"sku": "a001.ra", "estoque": 492, "peca": "a001"},
            {"sku": "a001.sa", "estoque": 0, "peca": "a001"},
            {"sku": "a001.sp", "estoque": 197, "peca": "a001"},
        ],
        "conjunto": False,
    }
    # As diferenças de 06/12 (Vendas × Estoque › Produtos): agora batem com o Estoque.
    esperado = {
        "z2832": 1,
        "z2821": 2,
        "z0217": 9,
        "z2825": 1,
        "z2827.us": 1,
        "z2829": 1,
        "z2815": 0,
    }
    assert {sku: _total(indice, sku) for sku in esperado} == esperado
    assert _total(indice, "z2830") == -1
    # A linha com a tag no código soma o número inteiro, como o painel do produto.
    assert _total(indice, "a001.ci") == 1782
    # Peça repetida conta uma vez; maiúsculas não importam.
    assert _total(indice, "a001, A001 ,a001") == 1782
    assert estoque_da_linha(indice, "zz999") == {"total": 0, "partes": [], "conjunto": False}


def test_tamanho_voltagem_e_kit_nao_sao_tag():
    indice = montar_indice(ESTOQUE, TAGS)
    # Kit 6 Malas: o Disponível de cada kit (≈ 990), NUNCA os tamanhos (~24 mil).
    assert estoque_da_linha(indice, "b001, b002") == {
        "total": 990,
        "partes": [
            {"sku": "b001", "estoque": 480, "peca": "b001"},
            {"sku": "b002", "estoque": 510, "peca": "b002"},
        ],
        "conjunto": True,
    }
    assert _total(indice, "b001.12") == 9000  # sem o b001.12.18
    assert _total(indice, "b001.12.18") == 7000
    assert _total(indice, "b005.20") == 13  # b005.20 + b005.20.ci
    assert estoque_da_linha(indice, "b005.20")["conjunto"] is False
    # Eletro: cada voltagem com o seu número.
    assert _total(indice, "uaf001m1.110") == 4
    assert _total(indice, "uaf001m1.220") == 6
    assert estoque_da_linha(indice, "uaf001m1.110, uaf001m1.220")["partes"] == [
        {"sku": "uaf001m1.110", "estoque": 4, "peca": "uaf001m1.110"},
        {"sku": "uaf001m1.220", "estoque": 6, "peca": "uaf001m1.220"},
    ]
    # Kit com "+": o Disponível do kit, fora do grupo do simples.
    assert estoque_da_linha(indice, "a001.ci+a002.ci") == {
        "total": 5,
        "partes": [{"sku": "a001.ci+a002.ci", "estoque": 5, "peca": "a001.ci+a002.ci"}],
        "conjunto": True,
    }


def test_outras_tags_cadastradas_tambem_somam():
    """As tags vêm de Cadastros › Tag de envio: cadastrada, soma (.us, .mala…)."""
    indice = montar_indice(
        [*ESTOQUE, _p("z2827", 2), _p("z0217.mala", 3)], (*TAGS, ".US ", ".mala")
    )
    assert _total(indice, "z2827") == 3
    assert _total(indice, "z0217") == 12
    # Sem a tag na lista, o .us fica no código (a regra de hoje do sku_base).
    sem = montar_indice([*ESTOQUE, _p("z2827", 2)], TAGS)
    assert (_total(sem, "z2827"), _total(sem, "z2827.us")) == (2, 1)


def test_saldo_desconhecido_deixa_a_linha_sem_numero():
    indice = montar_indice(ESTOQUE, TAGS)
    assert estoque_da_linha(indice, "z0300, z0217") == {
        "total": None,
        "partes": [
            {"sku": "z0300", "estoque": None, "peca": "z0300"},
            {"sku": "z0217", "estoque": 9, "peca": "z0217"},
        ],
        "conjunto": False,
    }


def test_disponivel_que_nao_e_numero_e_erp_fora():
    with pytest.raises(mov.ErpForaError):
        montar_indice([_p("a001.ci", "abc")], TAGS)


# ── GET /api/pricing/estoque-vendas ──────────────────────────────────


async def _cena(db: AsyncSession):
    vendedor = User(
        open_id=f"email:m548-{uuid.uuid4().hex[:8]}@davinci-test.com",
        email=f"m548-{uuid.uuid4().hex[:8]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions=VER_PRECOS,
    )
    db.add(vendedor)
    folhas: dict[str, uuid.UUID] = {}
    for ordem, slug in enumerate(("celular", "mala")):
        raiz = Segment(name=slug.title(), slug=slug, sort_order=ordem)
        db.add(raiz)
        await db.flush()
        folha = Segment(name=f"{slug} 1", slug=f"{slug}-1", parent_id=raiz.id, sort_order=0)
        db.add(folha)
        await db.flush()
        folhas[slug] = folha.id
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    await db.flush()

    def linha(folha: str, sku: str) -> PricingProduct:
        return PricingProduct(user_id=vendedor.id, sku=sku, name=sku, segment_id=folhas[folha])

    linhas = {
        "uranyx": linha("celular", "z2832"),
        "fone": linha("celular", "a001"),
        "kit6": linha("mala", "b001,b002"),
    }
    db.add_all(linhas.values())
    # A cópia parada do Postgres: o /stock-map continua mostrando 0.
    db.add(
        Product(
            user_id=vendedor.id, sku="z2832", name="z2832", stock=0, situacao="A", formato="S"
        )
    )
    await db.commit()
    return vendedor, linhas


@pytest.mark.asyncio
async def test_rota_le_o_estoque_uma_vez_por_aba_e_nao_muda_o_stock_map(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    monkeypatch: pytest.MonkeyPatch,
):
    vendedor, linhas = await _cena(db)
    chamadas: list[str] = []

    async def ler(rota, params):
        chamadas.append(rota)
        return {"produtos": ESTOQUE}

    monkeypatch.setattr(mov, "ler_erp", ler)
    auth_as(vendedor)

    r = await client.get("/api/pricing/estoque-vendas?department=celular")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert set(corpo) == {str(linhas["uranyx"].id), str(linhas["fone"].id)}
    assert corpo[str(linhas["uranyx"].id)] == {
        "total": 1,
        "partes": [{"sku": "z2832", "estoque": 1, "peca": "z2832"}],
        "conjunto": False,
    }
    assert corpo[str(linhas["fone"].id)]["total"] == 1782
    assert chamadas == [ROTA_ERP]  # uma leitura para a aba inteira

    r = await client.get("/api/pricing/estoque-vendas?department=mala")
    assert r.json()[str(linhas["kit6"].id)]["total"] == 990
    assert r.json()[str(linhas["kit6"].id)]["conjunto"] is True

    # Quem ainda usa o /stock-map recebe o mesmo de antes (products.stock).
    r = await client.get("/api/pricing/stock-map?department=celular")
    assert r.status_code == 200, r.text
    assert r.json()[str(linhas["uranyx"].id)] == 0

    r = await client.get("/api/pricing/estoque-vendas?department=nao-existe")
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_erp_fora_503_e_nunca_numero_velho(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    monkeypatch: pytest.MonkeyPatch,
):
    vendedor, _ = await _cena(db)

    async def fora(rota, params):
        raise mov.ErpForaError

    monkeypatch.setattr(mov, "ler_erp", fora)
    auth_as(vendedor)
    r = await client.get("/api/pricing/estoque-vendas?department=celular")
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "estoque_indisponivel")


@pytest.mark.asyncio
async def test_exige_ver_a_tela_vendas(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None]
):
    sem = User(
        open_id=f"email:m548-{uuid.uuid4().hex[:8]}@davinci-test.com",
        email=f"m548-{uuid.uuid4().hex[:8]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions={},
    )
    db.add(sem)
    await db.commit()
    auth_as(sem)
    r = await client.get("/api/pricing/estoque-vendas")
    assert r.status_code == 403
