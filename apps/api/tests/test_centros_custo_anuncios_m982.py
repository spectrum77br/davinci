"""M-982 (16/12/2026): o menu Vincular e o Filtrar do Estoque › Anúncios com a cerca dos centros
de custo — a busca inteira, e só DEPOIS do corte por centro os 50 e o total.

O defeito (achado da revisão da M-982): o ERP já devolvia a lista cortada nos 50 (o `limit=50` do
produtos_para_vincular e o CODES_SHOWN dos codigos) e só depois o DaVinci tirava os de outros
centros. A pessoa só da Mala abria o Vincular e via "Mostrando 0 de N" (os 50 primeiros de A a Z
eram de outro centro, as malas que casam com a busca nunca chegavam) e o N contava os produtos de
outros centros. Agora, para quem tem cerca, o DaVinci pede ao ERP a busca inteira (`todos=1`),
corta por centro e só então mostra os 50 (no Filtrar, o `limite` da tela), com o total só dos dela.
O administrador e quem não tem centro marcado (NULL): a mesma chamada e a mesma resposta de hoje.
O ERP de antes (que não conhece o `todos`): a resposta de hoje, nada quebra.

Só dados de teste; nenhuma rede (o ERP é uma resposta de mentira ou o de verdade em memória).
"""

from __future__ import annotations

import httpx
import pytest
import pytest_asyncio

from app.erp_local.reference import FIELDS, ReferenceStore
from app.models import CentroCusto, PricingProduct, Segment, UserRole
from app.services import estoque_anuncios
from tests.test_estoque_movimentacao import erp  # noqa: F401 (fixture: o ERP de verdade)

pytestmark = pytest.mark.asyncio

VER = {"produtos": {"view": True}}
PRODUTOS = estoque_anuncios.LEITURAS["produtos"]
CODIGOS = estoque_anuncios.LEITURAS["codigos"]
# De A a Z, as 55 malas vêm antes dos 3 celulares: os 50 primeiros do ERP são todos da Mala.
MALAS = [f"b005.m{n:02d}" for n in range(1, 56)]
CELULARES = ["dg900.c01", "dg900.c02", "dg900.c03"]
# Código do anúncio que não é de produto nenhum (o desconhecido fica, como a linha sem vínculo).
SOLTOS = ["zz-anuncio-1", "zz-anuncio-2"]


@pytest_asyncio.fixture
async def centros(db, make_user):
    """As raízes Celular, Mala e Eletro com os centros ligados a elas e uma linha da Vendas em
    cada uma das duas primeiras: dg900 (Celular) e b005 (Mala)."""
    admin = await make_user(role=UserRole.ADMIN)
    raiz = {
        s: Segment(name=n, slug=s, sort_order=i)
        for i, (n, s) in enumerate((("Celular", "celular"), ("Mala", "mala"), ("Eletro", "eletro")))
    }
    db.add_all(raiz.values())
    await db.flush()
    folha = {
        s: Segment(name=f"Tipo {s}", slug=f"{s}-tipo", sort_order=0, parent_id=r.id)
        for s, r in raiz.items()
    }
    db.add_all(folha.values())
    centro = {s: CentroCusto(nome=r.name, segment_id=r.id, fixo=True) for s, r in raiz.items()}
    db.add_all(centro.values())
    await db.flush()
    db.add_all(
        PricingProduct(user_id=admin.id, sku=sku, name=f"Linha {s}", segment_id=folha[s].id)
        for s, sku in (("celular", "dg900"), ("mala", "b005"))
    )
    await db.commit()
    return {"admin": admin, **{s: c.id for s, c in centro.items()}}


async def _pessoa(db, make_user, *centros_ids):
    """Quem não é administrador, com a permissão do Estoque › Anúncios; sem centro = NULL."""
    u = await make_user(role=UserRole.USER, permissions=VER)
    u.centros_custo = [str(c) for c in centros_ids] if centros_ids else None
    await db.commit()
    return u


def _item(sku: str) -> dict:
    return {"id": f"id-{sku}", "sku": sku, "nome": f"Produto {sku}"}


def _erp_de_mentira(monkeypatch, *, conhece_todos: bool = True) -> list[tuple[str, list]]:
    """O ERP como ele responde (erp_local/listings.produtos_para_vincular e codigos): a busca de
    A a Z cortada nos 50 (no Filtrar, no `limite`), o `total` contando todos os que casam; com
    `todos=1`, a busca inteira. `conhece_todos=False`: o ERP de antes, que ignora o `todos`."""
    pedidos: list[tuple[str, list]] = []
    produtos = sorted(MALAS + CELULARES)
    por_coluna = {"produto": produtos, "anuncio": sorted(produtos + SOLTOS)}

    async def responder(metodo, rota, params=None):
        params = list(params or [])
        pedidos.append((rota, params))
        p = dict(params)
        inteira = conhece_todos and p.get("todos") == "1"
        q = (p.get("q") or "").strip().casefold()
        if rota == PRODUTOS and p.get("exato") == "1":
            achados = [s for s in produtos if s.casefold() == q]
            corpo = {
                "itens": [_item(s) for s in achados],
                "mostrando": len(achados),
                "total": len(achados),
                "sugestao": None,
                "busca_inicial": "",
                "motivo": None if achados else "nao_cadastrado",
            }
        elif rota == PRODUTOS:
            achados = [s for s in produtos if q in s.casefold()]
            mostra = achados if inteira else achados[:50]
            corpo = {
                "itens": [_item(s) for s in mostra],
                "mostrando": len(mostra),
                "total": len(achados),
                "sugestao": None,
                "busca_inicial": "",
            }
        else:
            assert rota == CODIGOS, rota
            achados = [c for c in por_coluna[p["coluna"]] if q in c.casefold()]
            limite = int(p.get("limite") or 50)
            corpo = {
                "itens": achados if inteira else achados[:limite],
                "total": len(achados),
                "em_branco": 0,
            }
        return httpx.Response(200, json=corpo, request=httpx.Request(metodo, "http://erp" + rota))

    monkeypatch.setattr(estoque_anuncios, "_erp", responder)
    return pedidos


def _skus(r: httpx.Response) -> list[str]:
    return [i["sku"] for i in r.json()["itens"]]


async def test_vincular_busca_inteira_e_os_50_depois_da_cerca(
    db, client, make_user, auth_as, monkeypatch, centros
):
    pedidos = _erp_de_mentira(monkeypatch)
    # Só Celular: os 50 primeiros do ERP eram malas; antes, o menu saía vazio e o total 8.
    auth_as(await _pessoa(db, make_user, centros["celular"]))
    r = await client.get("/api/estoque-anuncios/produtos", params={"chave_id": "k", "q": ""})
    assert r.status_code == 200, r.text
    assert pedidos[-1] == (PRODUTOS, [("chave_id", "k"), ("q", ""), ("todos", "1")])
    assert _skus(r) == CELULARES
    assert (r.json()["mostrando"], r.json()["total"]) == (3, 3)
    # O texto digitado vai como veio (só a busca vem inteira).
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": "c02"})
    assert _skus(r) == ["dg900.c02"] and r.json()["total"] == 1
    # Só Mala: 55 casam; a tela mostra os 50 primeiros dela e o total é o dela.
    auth_as(await _pessoa(db, make_user, centros["mala"]))
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": ""})
    assert _skus(r) == MALAS[:50]
    assert (r.json()["mostrando"], r.json()["total"]) == (50, 55)
    # Celular e Mala (não todos: o Eletro fica de fora): a cerca vale, os 50 de A a Z dos dois.
    auth_as(await _pessoa(db, make_user, centros["celular"], centros["mala"]))
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": ""})
    assert _skus(r) == MALAS[:50] and r.json()["total"] == 58


async def test_vincular_exato_vai_como_veio(db, client, make_user, auth_as, monkeypatch, centros):
    pedidos = _erp_de_mentira(monkeypatch)
    auth_as(await _pessoa(db, make_user, centros["celular"]))
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": "dg900.c01", "exato": 1})
    assert pedidos[-1] == (PRODUTOS, [("q", "dg900.c01"), ("exato", "1")])  # sem o `todos`
    assert _skus(r) == ["dg900.c01"] and r.json()["motivo"] is None
    # O produto de outro centro responde como não cadastrado (como antes).
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": "b005.m01", "exato": 1})
    assert r.json()["itens"] == [] and r.json()["motivo"] == "nao_cadastrado"


async def test_filtrar_busca_inteira_e_o_limite_depois_da_cerca(
    db, client, make_user, auth_as, monkeypatch, centros
):
    pedidos = _erp_de_mentira(monkeypatch)
    auth_as(await _pessoa(db, make_user, centros["celular"]))
    pedido = {"coluna": "produto", "q": "", "limite": "50"}
    r = await client.get("/api/estoque-anuncios/codigos", params=pedido)
    assert r.status_code == 200, r.text
    assert pedidos[-1] == (CODIGOS, [*pedido.items(), ("todos", "1")])
    assert (r.json()["itens"], r.json()["total"]) == (CELULARES, 3)
    # O `limite` da tela vale depois do corte.
    r = await client.get("/api/estoque-anuncios/codigos", params={**pedido, "limite": "2"})
    assert (r.json()["itens"], r.json()["total"]) == (CELULARES[:2], 3)
    # Código do anúncio: sai o que é com certeza de outro centro; o desconhecido fica.
    r = await client.get("/api/estoque-anuncios/codigos", params={**pedido, "coluna": "anuncio"})
    assert (r.json()["itens"], r.json()["total"]) == (CELULARES + SOLTOS, 5)
    # Só Mala: os 50 primeiros e o total só dela (os celulares não contam).
    auth_as(await _pessoa(db, make_user, centros["mala"]))
    r = await client.get("/api/estoque-anuncios/codigos", params=pedido)
    assert (r.json()["itens"], r.json()["total"]) == (MALAS[:50], 55)
    # O centro é lido em lotes (a busca inteira pode ter milhares de códigos): a mesma resposta.
    monkeypatch.setattr(estoque_anuncios, "LOTE_CODIGOS", 7)
    r = await client.get("/api/estoque-anuncios/codigos", params={**pedido, "coluna": "anuncio"})
    assert (r.json()["itens"], r.json()["total"]) == (MALAS[:50], 57)
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": ""})
    assert _skus(r) == MALAS[:50] and r.json()["total"] == 55


async def test_filtrar_codigo_do_anuncio_le_o_de_outro_centro_em_lotes(
    db, client, make_user, auth_as, monkeypatch, centros
):
    """No Código do anúncio, o que não é dos centros da pessoa passa por mais uma leitura do
    centro (`_com_centro`: sai só o que é com certeza de outro centro). Ela também vai em lotes de
    LOTE_CODIGOS: TODOS os lotes contam (não só o primeiro, nem só o último), nenhum código fica
    fora de um lote e nenhuma leitura passa do lote. Achado da verificação da M-982: o teste de
    cima só levava a vários lotes a leitura dos permitidos (os de fora da Mala eram 5, um lote)."""
    from app.services import centro_custo_acesso as cca

    _erp_de_mentira(monkeypatch)
    lidos: list[list[str]] = []
    ler_centros = cca.centros_dos_codigos

    async def anotar(session, skus):
        lidos.append(list(skus))
        return await ler_centros(session, lidos[-1])

    monkeypatch.setattr(cca, "centros_dos_codigos", anotar)
    pedido = {"coluna": "anuncio", "q": "", "limite": "50"}

    # Só Celular, 10 por lote: os 57 de fora dele (as 55 malas e os 2 soltos) vão em 6 lotes, e o
    # último (b005.m51 a m55 e os soltos) também tem malas. As malas saem todas; o solto fica.
    monkeypatch.setattr(estoque_anuncios, "LOTE_CODIGOS", 10)
    auth_as(await _pessoa(db, make_user, centros["celular"]))
    r = await client.get("/api/estoque-anuncios/codigos", params=pedido)
    assert r.status_code == 200, r.text
    assert (r.json()["itens"], r.json()["total"]) == (CELULARES + SOLTOS, 5)
    de_fora = sorted(MALAS + SOLTOS)
    assert lidos[-6:] == [de_fora[i : i + 10] for i in range(0, len(de_fora), 10)]
    assert max(map(len, lidos)) == 10

    # Só Mala, 2 por lote: os 5 de fora dela vão em 3 lotes, e o lote corta os celulares no meio
    # ([c01, c02], [c03, zz-anuncio-1], [zz-anuncio-2]). A tela mostra os 50 primeiros (malas);
    # o total é o que mostra se algum celular escapou: 55 malas + os 2 soltos.
    monkeypatch.setattr(estoque_anuncios, "LOTE_CODIGOS", 2)
    lidos.clear()
    auth_as(await _pessoa(db, make_user, centros["mala"]))
    r = await client.get("/api/estoque-anuncios/codigos", params=pedido)
    assert r.status_code == 200, r.text
    assert (r.json()["itens"], r.json()["total"]) == (MALAS[:50], 57)
    assert lidos[-3:] == [CELULARES[:2], [CELULARES[2], SOLTOS[0]], [SOLTOS[1]]]
    assert max(map(len, lidos)) == 2


async def test_administrador_e_sem_centro_a_mesma_chamada_e_a_mesma_resposta(
    db, client, make_user, auth_as, monkeypatch, centros
):
    pedidos = _erp_de_mentira(monkeypatch)
    for quem in (centros["admin"], await _pessoa(db, make_user)):
        auth_as(quem)
        r = await client.get("/api/estoque-anuncios/produtos", params={"q": ""})
        assert pedidos[-1] == (PRODUTOS, [("q", "")])
        assert _skus(r) == MALAS[:50]
        assert (r.json()["mostrando"], r.json()["total"]) == (50, 58)
        pedido = {"coluna": "produto", "q": "", "limite": "50"}
        r = await client.get("/api/estoque-anuncios/codigos", params=pedido)
        assert pedidos[-1] == (CODIGOS, list(pedido.items()))
        assert (r.json()["itens"], r.json()["total"]) == (MALAS[:50], 58)
    # Quem tem todos os centros marcados também é sem cerca.
    auth_as(await _pessoa(db, make_user, centros["celular"], centros["mala"], centros["eletro"]))
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": ""})
    assert pedidos[-1] == (PRODUTOS, [("q", "")]) and r.json()["total"] == 58


async def test_erp_de_antes_sem_o_todos_responde_como_hoje(
    db, client, make_user, auth_as, monkeypatch, centros
):
    """Publicado o DaVinci antes do ERP: o ERP ignora o `todos` e manda os 50; a resposta é a de
    hoje (o total tira só os de fora da página), nunca um erro."""
    _erp_de_mentira(monkeypatch, conhece_todos=False)
    auth_as(await _pessoa(db, make_user, centros["mala"]))
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": ""})
    assert r.status_code == 200 and _skus(r) == MALAS[:50]
    assert (r.json()["mostrando"], r.json()["total"]) == (50, 58)
    auth_as(await _pessoa(db, make_user, centros["celular"]))
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": ""})
    assert r.status_code == 200 and r.json()["itens"] == [] and r.json()["total"] == 8


# ─────────────────────────────────────────────── com o ERP de verdade


STAMP = "2026-12-16T10:00:00+00:00"


def _linha(tipo: str, **valores) -> dict:
    linha = dict.fromkeys(FIELDS[tipo])
    linha.update(valores)
    return linha


def _copia_do_davinci(base, skus: list[str]) -> None:
    """A cópia do DaVinci no ERP: os produtos ativos (o menu Vincular só oferece o que está nela)
    e um anúncio do Mercado Livre vinculado a cada um (os códigos do Filtrar vêm das linhas)."""
    produtos = [
        _linha(
            "products",
            id=f"p{n}",
            bling_product_id=f"p{n}",
            sku=sku,
            name=f"Nome {sku}",
            formato="S",
            situacao="A",
            stock=1,
            reserved_stock=0,
            saldo_fisico=1,
            saldo_virtual_total=1,
            updated_at=STAMP,
        )
        for n, sku in enumerate(skus)
    ]
    conta = _linha(
        "integrations",
        id="i-ml",
        platform="ml",
        name="Conta ML",
        status="active",
        vacation_mode=False,
        credentials_present=True,
        updated_at=STAMP,
    )
    links = [
        _linha(
            "links",
            id=f"l{n}",
            product_id=f"p{n}",
            integration_id="i-ml",
            platform="ml",
            external_id=f"MLB{n}",
            external_sku=sku,
            listing_title=f"Anúncio {sku}",
            stock=1,
            price="10",
            last_sync_status="ok",
            last_sync_at=STAMP,
            updated_at=STAMP,
            origem="automatico",
            estoque_virtual_ligado=False,
        )
        for n, sku in enumerate(skus)
    ]
    dados = {
        "version": 1,
        "source": "davinci_mirror",
        "read_only": "on",
        "captured_at": STAMP,
        **{tipo: [] for tipo in FIELDS},
        "products": produtos,
        "integrations": [conta],
        "links": links,
    }
    dados["coverage"] = {
        "products_total": len(produtos),
        "orders_total": 0,
        "orders_eligible": 0,
        "orders_window_days": 30,
        "orders_limit": 10000,
        "links_total": len(links),
        "links_limit": 400000,
        "variacoes_total": 0,
        "variacoes_limit": 400000,
    }
    ReferenceStore(base).replace(dados)


async def test_com_o_erp_de_verdade(db, client, make_user, auth_as, erp, centros):  # noqa: F811
    skus = MALAS + CELULARES
    for sku in skus:
        erp.command("criar-" + sku, "product.create", {"sku": sku, "name": sku, "kind": "simple"})
    _copia_do_davinci(erp, skus)
    # Administrador: o ERP como sempre, os 50 primeiros de A a Z (malas) e o total de tudo.
    auth_as(centros["admin"])
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": "."})
    assert r.status_code == 200, r.text
    assert _skus(r) == MALAS[:50] and r.json()["total"] == 58
    # Só Celular: o ERP manda a busca inteira e os celulares além dos 50 aparecem.
    auth_as(await _pessoa(db, make_user, centros["celular"]))
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": "."})
    assert r.status_code == 200, r.text
    assert _skus(r) == CELULARES
    assert (r.json()["mostrando"], r.json()["total"]) == (3, 3)
    pedido = {"coluna": "produto", "q": "", "limite": "50"}
    r = await client.get("/api/estoque-anuncios/codigos", params=pedido)
    assert r.status_code == 200, r.text
    assert (r.json()["itens"], r.json()["total"]) == (CELULARES, 3)
    r = await client.get("/api/estoque-anuncios/codigos", params={**pedido, "coluna": "anuncio"})
    assert (r.json()["itens"], r.json()["total"]) == (CELULARES, 3)
