"""M-982 (revisão de 16/12/2026): a cerca dos centros de custo na Vendas › Conferência, e as
Fotos do Estoque › Produtos sem a cerca das linhas da Vendas.

O dono: "coloque dentro do usuario um campo para selecionar qual centro de custo ele pode enxergar,
ele so conseguira ver os produtos do centro de custo que ele tiver acesso". A revisão achou a
Conferência aberta pela API (pessoa só com Mala: GET /api/pricing/conferencia?department=celular →
200, com a margem dos produtos do Celular), enquanto o /grid dá 403.

Agora o GET, o POST e a margem com `department` de fora dos centros da pessoa, e a célula de uma
linha de fora, dão 403 centro_nao_permitido (a mesma régua do /grid,
`centro_custo_acesso.exigir_departamento`). Administrador e NULL: como antes.
As Fotos do Estoque › Produtos (`estoque_consulta._fotos`) leem as linhas sem a cerca da Vendas
(`user_scope(..., centros_de_custo=False)`): o Estoque cerca pelo centro do PRODUTO (o escolhido
vem antes da linha), e o produto de centro escolhido Mala com a linha no Celular ficava com 0 fotos.
A janela de fotos que o selo "3 fotos" do Estoque abre (as 4 leituras de /api/pricing/mega com
`_VER_MIDIAS`) acha a linha também pelo centro do PRODUTO (`pricing_mega._produto_para_ver`): o
produto de centro escolhido Mala com a linha no Celular abre para quem só tem Mala; para quem é de
outro centro, 404; enviar, recontar e trocar a pasta continuam só com a cerca da linha.
Só dados de teste; nenhuma rede (fora do servidor a conferência para em 409 so_no_servidor, depois
das cercas; o sidecar do MEGA é um falso).
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, text

from app.models import (
    BackgroundJob,
    CentroCusto,
    PricingAccount,
    PricingConferencia,
    PricingConferenciaMargemProduto,
    PricingPlatform,
    PricingProduct,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.services import centro_custo_acesso as cca
from app.services import estoque_consulta
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

FORA = {"detail": {"code": cca.CODE_FORA, "message": cca.MSG_FORA}}
VENDAS = {"tabela_precos": {"view": True, "edit": True, "delete": True}}
URL = "/api/pricing/conferencia"
# Quem abre a janela de fotos pelo Estoque e, para a gravação chegar à cerca (e não parar na
# permissão), também edita as fotos da Tabela de Preços.
FOTOS = {
    "estoque_produtos": {"view": True},
    "tabela_precos_produtos": {"view": True, "edit": True},
}
MEGA = "/api/pricing/mega/products"
NAO_ACHOU = {"detail": {"code": "not_found"}}


@pytest_asyncio.fixture(autouse=True)
async def _tipo_do_job_no_schema_de_teste(db):
    """O conftest cria `background_job_type` sem 'conferir_precos' (a 0442 acrescenta)."""
    await db.execute(
        text(
            f'ALTER TYPE "{TEST_SCHEMA}".background_job_type '
            "ADD VALUE IF NOT EXISTS 'conferir_precos'"
        )
    )
    await db.commit()


@pytest_asyncio.fixture
async def cena(db, make_user):
    """Celular, Mala e Eletro (com centro) e Catálogo (sem centro); uma linha e uma conta no
    Celular e na Mala, cada linha com a margem própria e uma célula conferida."""
    admin = await make_user(role=UserRole.ADMIN)
    raiz = {
        s: Segment(name=s.title(), slug=s, sort_order=i)
        for i, s in enumerate(("celular", "mala", "eletro", "catalogo"))
    }
    db.add_all(raiz.values())
    await db.flush()
    folha = {
        s: Segment(name=f"Tipo {s}", slug=f"{s}-tipo", sort_order=0, parent_id=r.id)
        for s, r in raiz.items()
    }
    db.add_all(folha.values())
    centro = {
        s: CentroCusto(nome=s.title(), segment_id=raiz[s].id, fixo=True)
        for s in ("celular", "mala", "eletro")
    }
    db.add_all(centro.values())
    await db.flush()
    linha = {
        s: PricingProduct(user_id=admin.id, sku=sku, name=f"Linha {s}", segment_id=folha[s].id)
        for s, sku in (("celular", "dg900"), ("mala", "b005"))
    }
    conta = {
        s: PricingAccount(
            user_id=admin.id,
            name=f"conta-{s}",
            platform=PricingPlatform.SHOPEE,
            segment_id=raiz[s].id,
            commission=Decimal("0.14"),
        )
        for s in ("celular", "mala")
    }
    db.add_all([*linha.values(), *conta.values()])
    await db.flush()
    for s in ("celular", "mala"):
        db.add(PricingConferenciaMargemProduto(pricing_product_id=linha[s].id, margem_pct=7))
        db.add(
            PricingConferencia(
                pricing_account_id=conta[s].id,
                pricing_product_id=linha[s].id,
                department=s,
                preco_tabela=Decimal("59"),
                situacao="conferida",
                anuncios=[],
            )
        )
    await db.commit()
    return SimpleNamespace(admin=admin, centro=centro, linha=linha, conta=conta)


async def _pessoa(db, make_user, centros, permissions=VENDAS):
    u = await make_user(role=UserRole.USER, permissions=permissions)
    u.centros_custo = None if centros is None else [str(c.id) for c in centros]
    await db.commit()
    return u


async def _jobs(db) -> int:
    return int(await db.scalar(select(func.count()).select_from(BackgroundJob)) or 0)


async def test_conferencia_cortada_para_quem_so_tem_mala(db, client, make_user, auth_as, cena):
    auth_as(await _pessoa(db, make_user, [cena.centro["mala"]]))
    # A leitura (também a leve, sem células, que traz a margem por produto) e o clique.
    for dept in ("celular", "eletro", "catalogo"):
        for celulas in ("true", "false"):
            r = await client.get(URL, params={"department": dept, "celulas": celulas})
            assert (r.status_code, r.json()) == (403, FORA), (dept, celulas)
        r = await client.post(URL, json={"department": dept})
        assert (r.status_code, r.json()) == (403, FORA), dept
    assert await _jobs(db) == 0
    # Departamento que não existe continua 400.
    assert (await client.get(URL, params={"department": "nada"})).status_code == 400
    assert (await client.post(URL, json={"department": "nada"})).status_code == 400
    # O da Mala: só a linha dela; o clique passa das cercas (fora do servidor, 409).
    r = await client.get(URL, params={"department": "mala"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert [c["pricing_product_id"] for c in corpo["celulas"]] == [str(cena.linha["mala"].id)]
    assert list(corpo["margem"]["produtos"]) == [str(cena.linha["mala"].id)]
    r = await client.post(URL, json={"department": "mala"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "so_no_servidor")
    # A célula de uma linha do Celular (em qualquer conta) e a dela.
    for conta in ("celular", "mala"):
        alvo = {
            "pricing_account_id": str(cena.conta[conta].id),
            "pricing_product_id": str(cena.linha["celular"].id),
        }
        r = await client.post(f"{URL}/celula", json=alvo)
        assert (r.status_code, r.json()) == (403, FORA), conta
    alvo = {
        "pricing_account_id": str(cena.conta["mala"].id),
        "pricing_product_id": str(cena.linha["mala"].id),
    }
    r = await client.post(f"{URL}/celula", json=alvo)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "so_no_servidor")
    # Mudar a margem continua só do administrador.
    r = await client.put(f"{URL}/margem", json={"department": "mala", "margem_pct": 9})
    assert r.status_code == 403


@pytest.mark.parametrize("quem", ["admin", "null"])
async def test_conferencia_do_administrador_e_null_como_antes(
    db, client, make_user, auth_as, cena, quem
):
    auth_as(cena.admin if quem == "admin" else await _pessoa(db, make_user, None))
    celular = str(cena.linha["celular"].id)
    r = await client.get(URL, params={"department": "celular"})
    assert r.status_code == 200, r.text
    assert [c["pricing_product_id"] for c in r.json()["celulas"]] == [celular]
    assert r.json()["margem"]["produtos"] == {celular: 7.0}
    r = await client.post(URL, json={"department": "celular"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "so_no_servidor")
    alvo = {"pricing_account_id": str(cena.conta["celular"].id), "pricing_product_id": celular}
    r = await client.post(f"{URL}/celula", json=alvo)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "so_no_servidor")
    if quem == "admin":
        r = await client.put(f"{URL}/margem", json={"department": "celular", "margem_pct": 9})
        assert r.status_code == 200 and r.json()["margem_pct"] == 9.0, r.text


async def test_fotos_do_estoque_sem_a_cerca_das_linhas_da_vendas(db, make_user, cena):
    """O dicionário das fotos só serve para achar a linha dos produtos que a lista do Estoque já
    cercou pelo centro do produto: quem só tem Mala recebe as contagens de todas as linhas, como
    o administrador e o NULL (antes da correção, só a da Mala)."""
    for linha in cena.linha.values():
        linha.fotos_count = 3
    await db.commit()
    todas = {str(p.id): (3, 0) for p in cena.linha.values()}
    for u in (
        cena.admin,
        await _pessoa(db, make_user, None),
        await _pessoa(db, make_user, [cena.centro["mala"]]),
    ):
        assert await estoque_consulta._fotos(db, u) == todas


class _MegaFalso:
    """O sidecar do MEGA sem rede: a pasta de qualquer linha tem uma foto e um vídeo."""

    def __init__(self) -> None:
        self.chamadas: list[tuple[str, str]] = []

    async def request(self, method: str, path: str, **kw):
        self.chamadas.append((path, (kw.get("params") or {}).get("path", "")))
        return {"rc": 0, "arquivos": [{"nome": "frente.jpg"}, {"nome": "giro.mp4"}]}

    async def stream(self, path: str, *, params: dict, timeout: float = 0):
        self.chamadas.append((path, params["path"]))

        async def pedacos():
            yield b"JPG"

        async def fechar() -> None:
            return None

        return pedacos(), fechar

    async def repasse(self, path: str, *, params: dict, headers=None, timeout: float = 0):
        self.chamadas.append((path, params["path"]))

        async def pedacos():
            yield b"MP4"

        async def fechar() -> None:
            return None

        return 200, {"content-length": "3"}, pedacos(), fechar


@pytest.fixture
def mega(monkeypatch) -> _MegaFalso:
    m = _MegaFalso()
    monkeypatch.setattr("app.routers.pricing_mega.sidecar_request", m.request)
    monkeypatch.setattr("app.routers.pricing_mega.sidecar_stream", m.stream)
    monkeypatch.setattr("app.routers.pricing_mega.sidecar_stream_repasse", m.repasse)
    return m


async def _leituras(client, linha) -> list[tuple[int, object]]:
    """As 4 leituras da janela de fotos de `linha`: (status, corpo ou bytes)."""
    base = f"{MEGA}/{linha.id}"
    out = []
    for url, params in (
        (base, None),
        (f"{base}/midias", {"tipo": "fotos"}),
        (f"{base}/midias/arquivo", {"nome": "frente.jpg"}),
        (f"{base}/midias/video", {"nome": "giro.mp4"}),
    ):
        r = await client.get(url, params=params)
        ok = r.status_code == 200 and "json" not in r.headers.get("content-type", "")
        out.append((r.status_code, r.content if ok else r.json()))
    return out


async def test_janela_de_fotos_do_estoque_pelo_centro_do_produto(
    db, client, make_user, auth_as, cena, mega
):
    """O selo "3 fotos" do Estoque (o caso do `_fotos`: o dg900 de centro escolhido Mala com a
    linha no Celular) abre a janela para quem só tem Mala — antes, 404 e o aviso enganoso. Quem
    é só de Eletro: 404. A gravação continua com a cerca da linha (404 para quem só tem Mala) e
    `pode_editar` é False nessa linha (True na linha da Mala, dela pela cerca)."""
    db.add(ProdutoRegra(sku_base="dg900", centro_custo_id=cena.centro["mala"].id))
    for s, linha in cena.linha.items():
        linha.fotos_count = 3
        linha.fotos_path = f"/Fotos/{s}"
    await db.commit()
    celular, mala = cena.linha["celular"], cena.linha["mala"]
    so_mala = await _pessoa(db, make_user, [cena.centro["mala"]], FOTOS)
    # O selo da lista do Estoque mostra as 3 fotos da linha do Celular para ela.
    assert (await estoque_consulta._fotos(db, so_mala))[str(celular.id)] == (3, 0)
    auth_as(so_mala)
    leituras = await _leituras(client, celular)
    assert [st for st, _ in leituras] == [200] * 4, leituras
    produto, midias, arquivo, video = (corpo for _, corpo in leituras)
    assert (produto["sku"], produto["fotos_count"], produto["pode_editar"]) == ("dg900", 3, False)
    assert midias == {
        "pasta": "/Fotos/celular",
        "url": None,
        "arquivos": [{"nome": "frente.jpg", "ext": "jpg", "imagem": True}],
    }
    assert (arquivo, video) == (b"JPG", b"MP4")
    assert mega.chamadas == [
        ("/files", "/Fotos/celular"),
        ("/file", "/Fotos/celular/frente.jpg"),
        ("/video", "/Fotos/celular/giro.mp4"),
    ]
    # A linha dela pela cerca da linha: pode editar, como antes.
    r = await client.get(f"{MEGA}/{mala.id}")
    assert (r.status_code, r.json()["pode_editar"]) == (200, True), r.text
    # A gravação na linha do Celular continua recusada (a cerca da linha), sem tocar no MEGA.
    mega.chamadas.clear()
    r = await client.post(f"{MEGA}/{celular.id}/recontar")
    assert (r.status_code, r.json()) == (404, NAO_ACHOU)
    r = await client.post(
        f"{MEGA}/{celular.id}/fotos/upload", files=[("files", ("a.jpg", b"x", "image/jpeg"))]
    )
    assert (r.status_code, r.json()) == (404, NAO_ACHOU)
    r = await client.delete(f"{MEGA}/{celular.id}/pasta")
    assert (r.status_code, r.json()) == (404, NAO_ACHOU)
    assert mega.chamadas == []
    await db.refresh(celular)
    assert (celular.fotos_path, celular.fotos_count) == ("/Fotos/celular", 3)

    # Quem é só de Eletro: nem a linha do Celular nem a da Mala.
    so_eletro = await _pessoa(db, make_user, [cena.centro["eletro"]], FOTOS)
    auth_as(so_eletro)
    for linha in (celular, mala):
        assert await _leituras(client, linha) == [(404, NAO_ACHOU)] * 4
    assert mega.chamadas == []

    # Uma variação de centro escolhido Eletro na linha do Celular (dg900.12 → linha dg900) abre a
    # janela para ela; ainda sem editar.
    db.add(ProdutoRegra(sku_base="dg900.12", centro_custo_id=cena.centro["eletro"].id))
    await db.commit()
    r = await client.get(f"{MEGA}/{celular.id}")
    assert (r.status_code, r.json()["pode_editar"]) == (200, False), r.text
    assert (await client.get(f"{MEGA}/{mala.id}")).status_code == 404

    # Sem o centro escolhido, a régua cai na própria linha (Celular): 404 para quem só tem Mala.
    await db.execute(delete(ProdutoRegra).where(ProdutoRegra.sku_base == "dg900"))
    await db.commit()
    auth_as(so_mala)
    assert (await client.get(f"{MEGA}/{celular.id}")).status_code == 404

    # Administrador e NULL: como antes (a cerca da linha deixa tudo; pode editar).
    for u in (cena.admin, await _pessoa(db, make_user, None, FOTOS)):
        auth_as(u)
        r = await client.get(f"{MEGA}/{celular.id}")
        assert (r.status_code, r.json()["pode_editar"]) == (200, True), r.text
