"""M-359 (03/12/2026): Estoque › Anúncios por número (o código sem a tag de envio).

Com `por_numero=1` e as tags de Cadastros › Tag de envio (`tags_envio`), GET /api/erp-local/anuncios
e /anuncios/codigos (listings.anuncios / listings.codigos):
- cada linha ganha `produto_numero` (vazio sem produto); `produto_sku` segue com o código inteiro;
- Estoque produto = a soma do Estoque de todos os códigos não excluídos do número (ativos e
  inativos, todas as tags); kit soma só kits; um saldo desconhecido deixa a soma vazia;
- "SKU diferente" compara os números ("manual" nunca);
- os filtros Estoque produto e Código do produto e a lista de códigos vão pelo número.
Sem `por_numero`, ou sem as tags, a resposta é a de antes.
M-709 (10/12/2026): só com `estoque_de_venda=1` (a tela da M-710) o Estoque produto — a coluna e
o filtro — é o Estoque de venda (estoque_venda.calcular, M-705), com ou sem `por_numero`: a soma
dos códigos ATIVOS do número, sem o .cd e o .dv; kit pela soma dos armazéns; um saldo desconhecido
deixa a soma vazia. Sem ele, a conta de antes, a que a tela de hoje mostra (anuNumberStock) e
filtra.
A função `numero` é a mesma regra do cadastro do produto (services/produto_regras.sku_base). Só
dados FALSOS: a cópia do DaVinci e o Estoque do ERP montados aqui, sem banco do ERP e sem rede.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.erp_local import estoque_venda, listings
from app.erp_local.numero import numero, tags_da_lista
from app.services.produto_regras import sku_base

TAGS = ".ci,.pi,.ra,.sa,.sp,.cd"
TODAS = ",".join(listings.SITUATIONS)
KFA, ATLAS = "i-kfa", "i-atlas"


def _produto(pid, sku, situacao="A"):
    return {"id": pid, "sku": sku, "name": "Nome " + sku, "situacao": situacao}


def _vinculo(lid, pid, iid, plataforma, externo, variacao=None, sku=None, origem="automatico"):
    return {
        "id": lid,
        "product_id": pid,
        "integration_id": iid,
        "platform": plataforma,
        "external_id": externo,
        "variation_id": variacao,
        "external_sku": sku,
        "listing_title": "Anúncio " + lid,
        "stock": 4,
        "last_sync_status": "ok",
        "origem": origem,
        "estoque_virtual_ligado": False,
    }


# (código, situação na cópia do DaVinci, tipo no ERP, situação no ERP, Estoque do ERP)
PRODUTOS = [
    ("p1", "dg054.ci", "A", "simple", "active", 118),
    ("p2", "dg054.sp", "A", "simple", "active", 100),
    ("p3", "dg054.ra", "I", "simple", "inactive", 52),
    ("p4", "dg054.pi", "A", "simple", "deleted", 1000),  # excluído no ERP: fora
    ("p5", "dg054.sa", "E", "simple", "inactive", 500),  # excluído só na cópia: conta
    ("p6", "dg054.sp+a001.sp", "A", "kit", "active", 4),
    ("p7", "dg054.ci+a001.ra", "A", "kit", "active", 3),  # kit de tags diferentes
    ("p8", "b025.12", "A", "simple", "active", 9),
    ("p9", "z2827.us", "A", "simple", "active", 5),
    ("p10", "z2827", "A", "simple", "active", 2),
    ("p11", "x100.ci", "A", "simple", "active", None),  # saldo desconhecido
    ("p12", "x100.sp", "A", "simple", "active", 3),
    ("p13", "DG070.CI", "A", "simple", "active", 6),  # maiúscula
    ("p14", "dg070.sp", "A", "simple", "active", 4),
    ("p15", "a001.sp", "A", "simple", "active", 50),
]


def _copia():
    return {
        "products": [_produto(pid, sku, sit) for pid, sku, sit, *_ in PRODUTOS],
        "teams": [],
        "integrations": [
            {"id": KFA, "platform": "amazon", "name": "kfa", "archived_at": None},
            {"id": ATLAS, "platform": "ml", "name": "atlas", "archived_at": None},
        ],
        "links": [
            _vinculo("l1", "p1", KFA, "amazon", "dg054.sp", variacao="B0GXCF869N"),
            _vinculo("l2", "p6", ATLAS, "ml", "MLB7991021066", sku="dg054.sp+a001.sp"),
            _vinculo("l3", "p8", ATLAS, "ml", "MLB3", sku="b025.13"),
            _vinculo("l4", "p14", ATLAS, "ml", "MLB4", sku="zz9", origem="manual"),
            _vinculo("l5", "p11", ATLAS, "ml", "MLB5", sku="x100.ci"),
            _vinculo("l6", "p9", ATLAS, "ml", "MLB6", sku="z2827"),
            _vinculo("l7", "p13", ATLAS, "ml", "MLB7", sku="dg070.sp"),
            # Preso a um produto excluído: "Sem vínculo", sem número e sem soma.
            _vinculo("l8", "p5", ATLAS, "ml", "MLB9", sku="dg054.sa"),
        ],
        "variacoes": [
            {
                "id": "v1",
                "integration_id": ATLAS,
                "platform": "ml",
                "external_id": "MLB8",
                "variation_id": None,
                "sku_loja": "dg054.ci",
                "titulo": "Sem vínculo",
                "estoque_loja": 7,
                "status": "active",
                "status_loja": "active",
            }
        ],
        "desfeitos": [],
        "sem_vinculo_lista": [],
    }


@pytest.fixture
def aba(monkeypatch):
    """O que `listings.view` guarda: as linhas da cópia, o Estoque, o catálogo e o Estoque de venda
    do ERP (M-709) e a leitura do Flex (vazia: nenhuma conta com Flex)."""
    copia = _copia()
    built = listings.build(copia)
    disponivel = {sku: None if est is None else Decimal(est) for _, sku, *_, est in PRODUTOS}
    tipos = {sku: kind for _, sku, _, kind, _, _ in PRODUTOS}
    ativo = {sku: status == "active" for _, sku, _, _, status, _ in PRODUTOS}
    tags = tags_da_lista(TAGS)
    codigos = estoque_venda.calcular(None, tags, lidos=(disponivel, tipos), ativo=ativo)
    cached = {
        "built": built,
        "meta": None,
        "copy_products": copia["products"],
        "codigos": listings._code_index(built["rows"]),
        "stock": {sku.casefold(): est for _, sku, _, _, _, est in PRODUTOS},
        "catalog": [
            {"sku": sku, "name": "Nome " + sku, "kind": kind, "status": status, "category": ""}
            for _, sku, _, kind, status, _ in PRODUTOS
        ],
        "venda": {
            "codigos": codigos,
            "partes": {},
            "tags": tags,
            "numeros": estoque_venda.por_numero(codigos),
            "existem": {c.numero for c in codigos.values()},
        },
        "flex": {"contas": {}, "anuncios": {}, "tags_produto": {}, "lida_em": None},
    }
    monkeypatch.setattr(listings, "view", lambda erp: cached)
    return cached


def _linhas(resposta):
    return {r["anuncio"]: r for r in resposta["rows"]}


def test_numero_e_o_mesmo_do_cadastro_do_produto():
    tags = tags_da_lista(TAGS)
    assert numero("dg054.sp", tags) == "dg054"
    assert numero("DG054.CI+a003.ci", tags) == "dg054+a003"
    assert numero("dg054.ci+a003.sp", tags) == "dg054+a003"
    assert numero("b025.12", tags) == "b025.12"
    assert numero("z2827.us", tags) == "z2827.us"
    assert numero(".ci", tags) == ".ci"  # só a tag: sem numeração, fica inteiro
    for sku in ("dg054.sp", "DG054.CI+a003.ci", "b025.12", "z2827.us", "z2827", " dg1.ra ", ".ci"):
        assert numero(sku, tags) == sku_base(sku, list(tags))
    assert tags_da_lista(" .CI , .sp\n,, a+b ") == (".ci", ".sp")
    assert tags_da_lista("") == ()


def test_sem_por_numero_ou_sem_tags_a_resposta_e_a_de_antes(aba):
    antes = listings.anuncios(None, situacao=TODAS)
    assert listings.anuncios(None, situacao=TODAS, por_numero=True, tags_envio="") == antes
    assert listings.anuncios(None, situacao=TODAS, tags_envio=TAGS) == antes
    linhas = _linhas(antes)
    kfa = linhas["B0GXCF869N"]
    assert "produto_numero" not in kfa
    assert kfa["estoque_produto"] == 118
    assert kfa["sku_diferente"] is True
    assert linhas["MLB7991021066"]["estoque_produto"] == 4
    assert "por_numero" not in aba  # sem tags, nada foi lido nem guardado


def test_por_numero_soma_o_estoque_e_compara_os_numeros(aba):
    linhas = _linhas(listings.anuncios(None, situacao=TODAS, por_numero=True, tags_envio=TAGS))
    kfa = linhas["B0GXCF869N"]
    # dg054.ci + dg054.sp + dg054.ra + dg054.sa (inativos); fora só o excluído no ERP.
    assert (kfa["produto_numero"], kfa["produto_sku"], kfa["estoque_produto"]) == (
        "dg054",
        "dg054.ci",
        770,
    )
    assert kfa["sku_diferente"] is False  # dg054.sp × dg054.ci: só a tag muda
    assert kfa["estoque_anuncio"] == 4  # Estoque anúncio não muda
    kit = linhas["MLB7991021066"]
    assert (kit["produto_numero"], kit["estoque_produto"]) == ("dg054+a001", 7)  # só kits
    assert (linhas["MLB3"]["produto_numero"], linhas["MLB3"]["estoque_produto"]) == ("b025.12", 9)
    assert linhas["MLB3"]["sku_diferente"] is True  # b025.13 × b025.12: outro número
    assert linhas["MLB4"]["sku_diferente"] is False  # manual, como antes
    assert linhas["MLB4"]["estoque_produto"] == 10
    assert linhas["MLB5"]["produto_numero"] == "x100"
    assert linhas["MLB5"]["estoque_produto"] is None  # um saldo desconhecido
    assert (linhas["MLB6"]["produto_numero"], linhas["MLB6"]["estoque_produto"]) == ("z2827.us", 5)
    assert linhas["MLB6"]["sku_diferente"] is True
    assert linhas["MLB7"]["produto_numero"] == "dg070"  # DG070.CI, maiúscula
    assert (linhas["MLB7"]["estoque_produto"], linhas["MLB7"]["sku_diferente"]) == (10, False)
    preso = linhas["MLB9"]
    assert (preso["situacao"], preso["produto_numero"], preso["estoque_produto"]) == (
        "Sem vínculo",
        "",
        None,
    )
    solto = linhas["MLB8"]
    assert (solto["produto_numero"], solto["produto_sku"], solto["estoque_produto"]) == (
        "",
        None,
        None,
    )


def test_filtros_pelo_numero(aba):
    def anuncios(**filtros):
        r = listings.anuncios(None, situacao=TODAS, **filtros)
        return {row["anuncio"] for row in r["rows"]}

    por = {"por_numero": True, "tags_envio": TAGS}
    assert anuncios(estoque_produto="zerado", **por) == {"MLB5", "MLB8", "MLB9"}
    assert anuncios(estoque_produto="positivo", **por) == {
        "B0GXCF869N",
        "MLB7991021066",
        "MLB3",
        "MLB4",
        "MLB6",
        "MLB7",
    }
    assert anuncios(codigo_produto_modo="so", codigo_produto="DG054\ndg070", **por) == {
        "B0GXCF869N",
        "MLB4",
        "MLB7",
    }
    assert anuncios(codigo_produto_modo="so", codigo_produto="dg054") == set()  # sem número
    assert "B0GXCF869N" not in anuncios(codigo_produto_modo="menos", codigo_produto="dg054", **por)
    em_branco = anuncios(codigo_produto_modo="so", codigo_produto="__branco__", **por)
    assert em_branco == {"MLB8", "MLB9"}
    # A busca continua como antes (pelo código inteiro).
    assert anuncios(q="dg054.ci", **por) == {"B0GXCF869N", "MLB8"}


def test_lista_de_codigos_do_produto_pelo_numero(aba):
    por = {"coluna": "produto", "por_numero": True, "tags_envio": TAGS}
    lista = listings.codigos(None, **por)
    assert lista["itens"] == ["b025.12", "dg054", "dg054+a001", "dg070", "x100", "z2827.us"]
    assert (lista["total"], lista["em_branco"]) == (6, 2)
    assert listings.codigos(None, q="dg054", **por)["itens"] == ["dg054", "dg054+a001"]
    antes = listings.codigos(None, coluna="produto")
    assert "dg054.ci" in antes["itens"] and "dg054" not in antes["itens"]
    assert listings.codigos(None, coluna="produto", tags_envio=TAGS) == antes
    assert listings.codigos(None, coluna="anuncio", por_numero=True, tags_envio=TAGS) == (
        listings.codigos(None, coluna="anuncio")
    )


def test_uma_leitura_guardada_por_lista_de_tags(aba):
    listings.anuncios(None, por_numero=True, tags_envio=TAGS)
    guardada = aba["por_numero"][tags_da_lista(TAGS)]
    listings.anuncios(None, por_numero=True, tags_envio=".SP, .ci,.pi,.ra,.sa,.cd")
    listings.codigos(None, coluna="produto", por_numero=True, tags_envio=TAGS)
    assert list(aba["por_numero"]) == [tags_da_lista(TAGS)]  # a mesma lista, outra grafia
    assert aba["por_numero"][tags_da_lista(TAGS)] is guardada
    listings.anuncios(None, por_numero=True, tags_envio=".ci")
    assert len(aba["por_numero"]) == 2


@pytest.mark.parametrize("por", [{}, {"por_numero": True, "tags_envio": TAGS}])
def test_estoque_de_venda_e_a_coluna_e_o_filtro(aba, por):
    """M-709: com `estoque_de_venda`, o Estoque produto é o Estoque de venda (só os ativos do
    número: dg054.ci 118 + dg054.sp 100; o kit pela soma do kit de cada armazém — Marco, 11/12:
    só o .sp monta, 4, e o dg054.ci+a001.ra, de armazéns diferentes, não conta), com ou sem
    `por_numero`, e o filtro vai pelo mesmo número que a linha mostra."""
    venda = {**por, "estoque_de_venda": True}
    linhas = _linhas(listings.anuncios(None, situacao=TODAS, **venda))
    assert linhas["B0GXCF869N"]["estoque_produto"] == 218
    assert linhas["MLB7991021066"]["estoque_produto"] == 4
    for modo in (por, venda):
        todas = listings.anuncios(None, situacao=TODAS, **modo)["rows"]
        for sinal in ("negativo", "positivo", "zerado"):
            filtradas = listings.anuncios(None, situacao=TODAS, estoque_produto=sinal, **modo)
            assert {r["anuncio"] for r in filtradas["rows"]} == {
                r["anuncio"] for r in todas if listings._sign(r["estoque_produto"]) == sinal
            }, (modo, sinal)
