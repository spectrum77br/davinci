"""Estoque › Anúncios (servidor), M-709 (10/12/2026): com `estoque_de_venda` (a tela da M-710),
Estoque produto é o Estoque de venda (a soma de todos os armazéns da M-705), na coluna e no filtro;
sem ele, a conta de antes (a soma M-359 que a tela de hoje mostra e filtra). Cada linha ganha o
Flex da conta dela: armazem_flex, estoque_flex, flex e flex_loja, com filtros, ordem e o que o
Excel usa. Só mostra: nada vai à loja.

A cópia do DaVinci e o Flex lido (anuncios_flex) são montados aqui; nada é lido do DaVinci."""

import json
import time

import pytest
from fastapi.testclient import TestClient
from test_anuncios import EVERY, integration, link, load, product, variation
from test_core import run
from test_estoque_venda import guardar_tags, kit, produto

from app.erp_local import anuncios_flex, listings
from app.erp_local.api import create_app

ATLAS, KFA_ML, KFA_AMZ, FIORE = "i-atlas-ml", "i-kfa-ml", "i-kfa", "i-fiore-ml"


def chave(iid, platform, external, variation=""):
    return f"{iid}|{platform}|{external}|{variation}"


EX1 = chave(ATLAS, "ml", "MLB8082121846")
EX2 = chave(ATLAS, "ml", "MLB5637295469")
EX3 = chave(KFA_ML, "ml", "MLB5613631241")
EX4 = chave(KFA_AMZ, "amazon", "dg054.ci", "B0AMZ")
KIT = chave(ATLAS, "ml", "MLB10")
INATIVO = chave(ATLAS, "ml", "MLB11")
EXCLUIDO_NA_SP = chave(ATLAS, "ml", "MLB12")
SEM_REGISTRO = chave(ATLAS, "ml", "MLB13")
KIT_SEM_TAG = chave(KFA_ML, "ml", "MLB14")
CONTA_TRACO = chave(FIORE, "ml", "MLB15")
VAR1, VAR2 = chave(ATLAS, "ml", "MLB16", "1"), chave(ATLAS, "ml", "MLB16", "2")
SOMA_CD_DV = chave(KFA_ML, "ml", "MLB17")
SEM_VINCULO = chave(ATLAS, "ml", "MLB18")
EXCLUIDO = chave(ATLAS, "ml", "MLB19")

LEITURA = {
    "contas": {ATLAS: ".sp", KFA_ML: ".cd"},
    "anuncios": {ATLAS: {"ligado": ["MLB8082121846", "MLB16"], "desligado": ["MLB5637295469"]}},
    "tags_produto": {"b061.20": ".cd", "b070.20": ".cd"},
}


def excluir(erp, sku):
    """O código excluído no Estoque (product.delete grava o status)."""
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO product_details VALUES (?,?,?,?)",
            (sku, 1, json.dumps({"status": "deleted"}), erp.now()),
        )


def estoque(erp):
    """O ERP: Disponível de cada código (Físico − Reservado)."""
    guardar_tags(erp)
    produto(erp, "dg054.ci", 116)
    produto(erp, "dg054.sp", 132)
    produto(erp, "dg056.ci", 0, 1)  # −1, e nada no .sp
    produto(erp, "b061.20", 48)  # sem tag no código: .cd pelo cadastro
    produto(erp, "b070.20", 30)
    kit(erp, "b002.12.18", "b061.20", "b070.20")  # kit sem tag: o armazém das peças (.cd)
    produto(erp, "dg053.ci", 3)
    produto(erp, "dg053.sp", 5)
    produto(erp, "a001.ci", 1)
    produto(erp, "a001.sp", 2)
    produto(erp, "a001.cd", 3)
    produto(erp, "a001.dv", 4)
    kit(erp, "dg053.ci+a001.ci", "dg053.ci", "a001.ci")  # 1
    kit(erp, "dg053.sp+a001.sp", "dg053.sp", "a001.sp")  # 2
    produto(erp, "dg055.ci", 4, ativo=False)  # código do anúncio inativo
    produto(erp, "dg055.sp", 5)
    produto(erp, "dg057.ci", 9)
    produto(erp, "dg057.sp", 7)
    excluir(erp, "dg057.sp")  # excluído no armazém do Flex
    produto(erp, "dg058.ci", 6)
    excluir(erp, "dg058.ci")  # código do anúncio excluído


def copia():
    produtos = [
        product("p1", "dg054.ci"),
        product("p2", "dg056.ci"),
        product("p3", "b061.20"),
        product("p4", "dg053.ci+a001.ci"),
        product("p5", "dg055.ci"),
        product("p6", "dg057.ci"),
        product("p7", "zz1.ci"),  # não existe no Estoque
        product("p8", "b002.12.18"),
        product("p9", "a001.ci"),
        product("p10", "dg058.ci"),
    ]
    vinculos = [
        link("l1", "p1", ATLAS, "ml", "MLB8082121846", None),
        link("l2", "p2", ATLAS, "ml", "MLB5637295469", None),
        link("l3", "p3", KFA_ML, "ml", "MLB5613631241", None),
        link("l4", "p1", KFA_AMZ, "amazon", "dg054.ci", "B0AMZ", external_sku="dg054.ci"),
        link("l5", "p4", ATLAS, "ml", "MLB10", None),
        link("l6", "p5", ATLAS, "ml", "MLB11", None),
        link("l7", "p6", ATLAS, "ml", "MLB12", None),
        link("l8", "p7", ATLAS, "ml", "MLB13", None),
        link("l9", "p8", KFA_ML, "ml", "MLB14", None),
        link("l10", "p1", FIORE, "ml", "MLB15", None),
        link("l11", "p1", ATLAS, "ml", "MLB16", "1"),
        link("l12", "p2", ATLAS, "ml", "MLB16", "2"),
        link("l13", "p9", KFA_ML, "ml", "MLB17", None),
        link("l14", "p10", ATLAS, "ml", "MLB19", None),
    ]
    return {
        "integrations": [
            integration(ATLAS, "ml", "atlas"),
            integration(KFA_ML, "ml", "kfa"),
            integration(KFA_AMZ, "amazon", "kfa"),
            integration(FIORE, "ml", "fiore"),
        ],
        "products": produtos,
        "links": vinculos,
        # Sem vínculo, numa conta com Flex.
        "variacoes": [variation("v1", ATLAS, "ml", "MLB18", None, sku_loja="dg054.ci")],
    }


@pytest.fixture
def aba(erp):
    estoque(erp)
    load(erp, **copia())
    assert anuncios_flex.atualizar(erp, reader=lambda: LEITURA) == {"contas": 2, "anuncios": 3}
    return erp


def linhas(erp, **params):
    params.setdefault("situacao", EVERY)
    params.setdefault("estoque_de_venda", True)
    return {r["chave_id"]: r for r in listings.anuncios(erp, todas=True, **params)["rows"]}


CAMPOS = ("estoque_produto", "armazem_flex", "estoque_flex", "flex", "flex_loja")


def campos(row):
    return tuple(row[c] for c in CAMPOS)


def test_o_exemplo_do_pedido(aba):
    r = linhas(aba)
    assert campos(r[EX1]) == (248, ".sp", 132, "Ativado", "Ativado")
    assert campos(r[EX2]) == (-1, ".sp", 0, "Desativado", "Desativado")
    assert campos(r[EX3]) == (48, ".cd", 48, "Ativado", None)  # hoje na loja: sem leitura
    assert campos(r[EX4]) == (248, None, None, None, None)  # Amazon: conta sem Flex
    # O que não muda: Situação, Estoque anúncio, estoque virtual.
    assert (r[EX1]["situacao"], r[EX1]["estoque_anuncio"], r[EX1]["virtual_ligado"]) == (
        "Vinculado",
        4,
        False,
    )


def test_kit_pela_soma_dos_armazens(aba):
    # dg053+a001: o kit .ci monta 1 (a001.ci) e o .sp 2 (a001.sp): a soma, 3 (Marco, 11/12: o kit
    # mantém a regra de hoje das lojas; o "melhor armazém" de 10/12 daria 2); no Flex .sp, o kit .sp.
    assert campos(linhas(aba)[KIT]) == (3, ".sp", 2, "Ativado", None)
    # Kit sem tag no código (b002.12.18): o armazém das peças, pelo cadastro (.cd), só para o
    # Flex; no número ele entra como hoje (o código não tem a tag). A menor peça.
    assert campos(linhas(aba)[KIT_SEM_TAG]) == (30, ".cd", 30, "Ativado", None)


def test_negativo_sem_piso(aba):
    assert linhas(aba)[EX2]["estoque_produto"] == -1
    assert (
        listings.anuncios(aba, situacao=EVERY, estoque_produto="negativo", estoque_de_venda=True)[
            "total"
        ]
        == 2
    )  # EX2 e VAR2


def test_cd_e_dv_nao_entram_no_numero(aba):
    # a001: .ci 1 + .sp 2 (o .cd 3 e o .dv 4 ficam fora, decisão do dono, 10/12 13:40); o Flex
    # .cd da kfa continua o do .cd (é a conta do armazém do Flex, não a do número).
    assert campos(linhas(aba)[SOMA_CD_DV]) == (3, ".cd", 3, "Ativado", None)


def test_codigo_inativo_ou_excluido(aba):
    r = linhas(aba)
    # Regra nova (10/12): o código do anúncio com tag inativo (dg055.ci) não zera o Estoque
    # produto — é a soma do número (dg055.sp 5); o armazém do Flex é o do produto (dg055.sp).
    assert campos(r[INATIVO]) == (5, ".sp", 5, "Ativado", None)
    # Excluído no armazém do Flex: não conta (0) e não soma (dg057.ci 9 sozinho).
    assert campos(r[EXCLUIDO_NA_SP]) == (9, ".sp", 0, "Desativado", None)
    # O número todo excluído (dg058.ci, o único registro): 0.
    assert r[EXCLUIDO]["estoque_produto"] == 0 and not r[EXCLUIDO]["sem_registro_estoque"]


def test_codigo_sem_registro_no_estoque(aba):
    row = linhas(aba)[SEM_REGISTRO]
    assert (row["situacao"], row["produto_sku"]) == ("Vinculado", "zz1.ci")
    assert row["sem_registro_estoque"] is True
    assert campos(row) == (None, ".sp", 0, "Desativado", None)
    assert all(not r["sem_registro_estoque"] for k, r in linhas(aba).items() if k != SEM_REGISTRO)


def test_conta_com_traco_e_sem_vinculo(aba):
    r = linhas(aba)
    assert campos(r[CONTA_TRACO]) == (248, None, None, None, None)
    solto = r[SEM_VINCULO]
    assert (solto["situacao"], solto["produto_sku"]) == ("Sem vínculo", None)
    assert campos(solto) == (None, ".sp", 0, "Desativado", None)
    assert solto["sem_registro_estoque"] is False


def test_variacoes_linha_a_linha(aba):
    r = linhas(aba)
    # As duas do mesmo anúncio: cada uma com o seu produto; a leitura da loja é do anúncio.
    assert campos(r[VAR1]) == (248, ".sp", 132, "Ativado", "Ativado")
    assert campos(r[VAR2]) == (-1, ".sp", 0, "Desativado", "Ativado")


def test_filtros_guardam_o_marcado(aba):
    def chaves(**f):
        return set(linhas(aba, **f))

    todas = chaves()
    sem_flex = {EX4, CONTA_TRACO}
    ativado = {EX1, EX3, KIT, KIT_SEM_TAG, SOMA_CD_DV, INATIVO, VAR1}
    desativado = todas - sem_flex - ativado
    assert desativado == {EX2, EXCLUIDO_NA_SP, SEM_REGISTRO, VAR2, SEM_VINCULO, EXCLUIDO}
    assert chaves(flex="ativado") == ativado
    assert chaves(flex="desativado") == desativado
    assert chaves(flex="sem_flex") == sem_flex
    assert chaves(flex="ativado,sem_flex") == ativado | sem_flex
    assert chaves(flex="ativado,desativado,sem_flex") == todas
    assert chaves(estoque_flex="com_estoque") == ativado
    assert chaves(estoque_flex="zerado") == desativado
    assert chaves(estoque_flex="sem_flex") == sem_flex
    assert chaves(estoque_flex="zerado", flex="desativado") == desativado
    assert chaves(estoque_flex="com_estoque", flex="desativado") == set()
    assert chaves(flex="outra") == set()
    # Com os outros filtros de hoje.
    assert chaves(flex="ativado", plataforma="ml", conta="kfa") == {EX3, KIT_SEM_TAG, SOMA_CD_DV}
    page = listings.anuncios(aba, situacao=EVERY, flex="desativado", limit=2)
    assert (page["total"], len(page["rows"])) == (len(desativado), 2)


def test_ordem_pelas_duas_colunas(aba):
    def ordem(o):
        return [
            r["chave_id"]
            for r in listings.anuncios(aba, situacao=EVERY, todas=True, ordem=o)["rows"]
        ]

    r = linhas(aba)
    subindo = [r[k]["estoque_flex"] for k in ordem("estoque_flex")]
    descendo = [r[k]["estoque_flex"] for k in ordem("-estoque_flex")]
    com = sorted(v for v in subindo if v is not None)
    assert subindo == com + [None, None]  # sem Flex no fim, nos dois sentidos
    assert descendo == com[::-1] + [None, None]
    flex = [r[k]["flex"] for k in ordem("flex")]
    assert flex == ["Ativado"] * 7 + ["Desativado"] * 6 + [None, None]
    assert [r[k]["flex"] for k in ordem("-flex")] == ["Desativado"] * 6 + ["Ativado"] * 7 + [
        None
    ] * 2
    # Empate: a ordem de sempre da aba; ordem desconhecida = a de sempre.
    de_sempre = list(linhas(aba))
    assert [k for k in ordem("flex") if r[k]["flex"] == "Ativado"] == [
        k for k in de_sempre if r[k]["flex"] == "Ativado"
    ]
    assert ordem("preco") == de_sempre


def test_o_excel_recebe_tudo(aba):
    # O Excel pede todas=1: cada linha com as duas colunas e a marca do "Sem registro no Estoque".
    todas = listings.anuncios(aba, situacao=EVERY, todas=True)["rows"]
    assert all({*CAMPOS, "sem_registro_estoque"} <= set(r) for r in todas)
    assert not any(
        "bling" in json.dumps(r[c], ensure_ascii=False).lower() for r in todas for c in CAMPOS
    )


def test_sem_leitura_do_flex_nenhuma_conta_tem_flex(erp):
    estoque(erp)
    load(erp, **copia())
    r = linhas(erp)
    assert all(campos(x)[1:] == (None, None, None, None) for x in r.values())
    assert r[EX1]["estoque_produto"] == 248
    assert set(linhas(erp, flex="sem_flex")) == set(r)


def test_leitura_nova_estoque_novo_e_tags_novas_refazem_a_conta(aba, monkeypatch):
    vezes = []
    original = listings._venda_da_linha
    linhas(aba)  # a primeira conta, uma vez por linha
    monkeypatch.setattr(listings, "_venda_da_linha", lambda *a: vezes.append(1) or original(*a))
    linhas(aba)
    linhas(aba, flex="ativado")
    listings.anuncios(aba, ordem="estoque_flex")
    assert vezes == []  # guardada entre os pedidos
    # O robô leu de novo: a kfa sem Flex agora.
    time.sleep(0.001)
    anuncios_flex.atualizar(aba, reader=lambda: {**LEITURA, "contas": {ATLAS: ".sp"}})
    assert campos(linhas(aba)[EX3]) == (48, None, None, None, None)
    assert len(vezes) > 0
    # Uma Entrada no Estoque: a soma e o Estoque Flex seguem.
    run(
        aba,
        "stock.post",
        {"sku": "dg054.sp", "depot": "geral", "type": "E", "quantity": "2", "reason": "t"},
    )
    assert campos(linhas(aba)[EX1])[:3] == (250, ".sp", 134)
    # Outra lista de Tag de envio (sem o .sp): dg054.sp deixa de ser do número dg054.
    guardar_tags(aba, (".cd", ".ci", ".dv", ".pi", ".ra"))
    assert linhas(aba)[EX1]["estoque_produto"] == 116


def test_leitura_estranha_ou_falha_fica_a_anterior(aba):
    def falha():
        raise RuntimeError("sem banco")

    def lida():
        with aba.connection() as db:
            return anuncios_flex.lida(db)

    antes = lida()
    assert anuncios_flex.atualizar(aba, reader=falha) is None
    for estranha in (
        None,
        [],
        {"contas": {ATLAS: "sp"}, "anuncios": {}, "tags_produto": {}},  # sem ponto
        {"contas": {ATLAS: ".sp"}, "anuncios": {ATLAS: {"talvez": []}}, "tags_produto": {}},
        {"contas": {}, "anuncios": {}},
    ):
        assert anuncios_flex.atualizar(aba, reader=lambda e=estranha: e) is None
    assert lida() == antes
    assert antes["contas"] == {ATLAS: ".sp", KFA_ML: ".cd"}
    assert antes["anuncios"][(ATLAS, "MLB5637295469")] == "Desativado"


def test_sem_tabela_a_leitura_e_vazia(erp):
    with erp.connection() as db:
        assert anuncios_flex.lida(db) == {
            "contas": {},
            "anuncios": {},
            "tags_produto": {},
            "lida_em": None,
        }
        assert anuncios_flex.lida_em(db) is None


def test_a_rota_e_o_vincular_na_hora(aba):
    with TestClient(create_app(aba.database), base_url="http://127.0.0.1:8765") as c:
        r = c.get(
            "/api/erp-local/anuncios",
            params={
                "situacao": EVERY,
                "flex": "ativado",
                "estoque_flex": "com_estoque",
                "ordem": "-estoque_flex",
            },
        )
        assert r.status_code == 200
        rows = r.json()["rows"]
        assert rows[0]["chave_id"] in {EX1, VAR1} and rows[0]["estoque_flex"] == 132
        assert {x["flex"] for x in rows} == {"Ativado"}
        # A linha vinculada agora na tela: os números dela antes de a cópia trazer o vínculo.
        venda = c.get(
            "/api/erp-local/anuncios/venda",
            params={"produto_sku": "dg054.ci", "integration_id": ATLAS},
        ).json()
        assert venda == {
            "estoque_produto": 248,
            "sem_registro_estoque": False,
            "armazem_flex": ".sp",
            "estoque_flex": 132,
            "flex": "Ativado",
        }
        assert c.get(
            "/api/erp-local/anuncios/venda",
            params={"produto_sku": "zz9.ci", "integration_id": KFA_AMZ},
        ).json() == {
            "estoque_produto": None,
            "sem_registro_estoque": True,
            "armazem_flex": None,
            "estoque_flex": None,
            "flex": None,
        }
        assert (
            c.get(
                "/api/erp-local/anuncios/venda", params={"produto_sku": "", "integration_id": ATLAS}
            ).json()["estoque_flex"]
            == 0
        )


def test_produto_sem_tag_acha_o_numero_tirando_a_tag(aba):
    # Regra nova (10/12): o vínculo com dg054 (sem tag, sem código igual no Estoque) é o número
    # dg054 (.ci 116 + .sp 132); o Estoque Flex continua pelo (número, armazém).
    assert listings.venda_da_linha(aba, produto_sku="dg054", integration_id=ATLAS) == {
        "estoque_produto": 248,
        "sem_registro_estoque": False,
        "armazem_flex": ".sp",
        "estoque_flex": 132,
        "flex": "Ativado",
    }
    # O kit sem tag no código (dg053+a001) = a soma do kit de cada armazém: .ci 1 + .sp 2 = 3.
    kit_sem_tag = listings.venda_da_linha(aba, produto_sku="dg053+a001", integration_id=FIORE)
    assert (kit_sem_tag["estoque_produto"], kit_sem_tag["sem_registro_estoque"]) == (3, False)


def test_mala_sem_tag_e_o_proprio_numero(erp):
    estoque(erp)
    produto(erp, "b030.18", 4)
    load(erp, **copia())
    anuncios_flex.atualizar(erp, reader=lambda: LEITURA)
    feito = listings.venda_da_linha(erp, produto_sku="b030.18", integration_id=FIORE)
    assert (feito["estoque_produto"], feito["sem_registro_estoque"]) == (4, False)


def test_lista_de_tags_vazia_nao_quebra_a_aba(erp):
    estoque(erp)
    with erp.connection() as db:
        db.execute("DELETE FROM envio_tags")
    load(erp, **copia())
    anuncios_flex.atualizar(erp, reader=lambda: LEITURA)
    r = linhas(erp)
    # Sem lista, cada código é o seu número: dg054.ci sozinho (116); nenhum armazém de Flex.
    assert (r[EX1]["estoque_produto"], r[EX1]["armazem_flex"], r[EX1]["estoque_flex"]) == (
        116,
        ".sp",
        0,
    )


def menos_dois(erp, sku):
    """O código com Disponível −2 (Físico 0, Reservado 2)."""
    with erp.connection() as db:
        db.execute("UPDATE balances SET physical='0', reserved='2' WHERE sku=?", (sku,))


TAGS_TELA = ".cd,.ci,.dv,.pi,.ra,.sp"
MODOS = {
    "codigo": {},
    "m359": {"por_numero": True, "tags_envio": TAGS_TELA},
    "venda": {"estoque_de_venda": True},
    "venda_por_numero": {"estoque_de_venda": True, "por_numero": True, "tags_envio": TAGS_TELA},
}


def test_estoque_produto_de_cada_conta(aba):
    # dg055.ci inativo com 4 e dg055.sp −2: a soma M-359 (a da tela de hoje, conta o inativo) dá
    # 2; o Estoque de venda (só o ativo) dá −2; sem número, o código do anúncio (dg055.ci) dá 4.
    menos_dois(aba, "dg055.sp")
    valor = {
        modo: linhas(aba, **{"estoque_de_venda": False, **params})[INATIVO]["estoque_produto"]
        for modo, params in MODOS.items()
    }
    assert valor == {"codigo": 4, "m359": 2, "venda": -2, "venda_por_numero": -2}


@pytest.mark.parametrize("modo", MODOS)
def test_a_coluna_e_o_filtro_do_estoque_produto_sao_a_mesma_conta(aba, modo):
    """O filtro Negativo/Positivo/Zerado traz exatamente as linhas cujo Estoque produto mostrado
    tem esse sinal, em toda conta (antes da correção, com `por_numero` a tela mostrava a soma
    M-359 e o filtro ia pelo Estoque de venda: dg055 aparecia 2 e caía no Negativo)."""
    menos_dois(aba, "dg055.sp")
    params = {"situacao": EVERY, "todas": True, **MODOS[modo]}
    todas = listings.anuncios(aba, **params)["rows"]
    for sinal in ("negativo", "positivo", "zerado"):
        filtradas = listings.anuncios(aba, estoque_produto=sinal, **params)["rows"]
        assert {r["chave_id"] for r in filtradas} == {
            r["chave_id"] for r in todas if listings._sign(r["estoque_produto"]) == sinal
        }, sinal
