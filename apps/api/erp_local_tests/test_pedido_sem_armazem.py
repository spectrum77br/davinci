"""Pedido sem o armazém no código (10/12/2026, Marco): "o pedido chega sem e escolhe o armazém com
maior qt pra dar baixa"; continuam valendo "pedido Flex sai do armazém Flex da conta" e "celular
não sai de .cd nem .dv" (app/erp_local/reserva_pedidos._sem_armazem e baixa_pedidos._pecas).

O item que chega com o armazém, e a mala e o eletro (o código sem armazém É o registro), seguem
como eram: os testes de test_reserva_pedidos.py e test_baixa_pedidos.py não mudaram.

Cada teste diz quais registros existem em cada armazém; a lista de armazéns (Cadastros › Tag de
envio, que o robô do ERP lê e guarda) entra depois deles.
"""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from test_reserva_pedidos import (
    Davinci,
    kit,
    ligar,
    livro,
    pecas,
    produto,
    reservado,
    rodar,
)

from app.erp_local import baixa_pedidos as bp
from app.erp_local import reserva_pedidos as rp
from app.erp_local import store_sales_filtros as filtros

ARMAZENS = [".cd", ".ci", ".dv", ".pi", ".ra", ".sp"]


def armazens(erp, nomes=ARMAZENS):
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS envio_tags (id INTEGER PRIMARY KEY CHECK(id=1),"
            " nomes TEXT NOT NULL, lida_em TEXT NOT NULL)"
        )
        db.execute("INSERT OR REPLACE INTO envio_tags VALUES (1,?,'agora')", (json.dumps(nomes),))


def celular(erp, *skus):
    with erp.connection() as db:
        db.execute(
            "INSERT OR IGNORE INTO own_categories VALUES ('cel',NULL,'Celular Kit','active',1,'{}',"
            "'x')"
        )
        for sku in skus:
            db.execute("INSERT INTO own_product_categories VALUES (?, 'cel', 1, 'x')", (sku,))


def entrada(erp, sku, quantidade):
    erp.command(
        "entrada-" + sku,
        "stock.own.post",
        {"sku": sku, "type": "E", "quantity": quantidade, "note": None},
    )


def item(erp, bid, codigo="dg9"):
    return next(i for i in livro(erp, bid)["itens"] if i["codigo"] == codigo)


@pytest.fixture
def cena(erp):
    produto(erp, "dg9.ra", 3)
    produto(erp, "dg9.sp", 8)
    armazens(erp)
    ligar(erp)
    return Davinci()


def test_item_sem_armazem_reserva_no_de_maior_disponivel_e_guarda_qual(erp, cena):
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9", 1),), numero="313692")
    rodar(erp, dv)
    assert (reservado(erp, "dg9.sp"), reservado(erp, "dg9.ra")) == (1, 0)
    lido = item(erp, 1001)
    assert lido["resultado"] == "pecas" and lido["codigo"] == "dg9"
    assert lido["saida"] == {"armazem": ".sp", "codigo": "dg9.sp", "regra": "maior", "pedido": ""}
    assert pecas(erp, 1001) == {"dg9.sp": "1"}


def test_a_reserva_fica_no_armazem_em_que_nasceu_mesmo_se_outro_passar_a_ter_mais(erp, cena):
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9", 1),))
    rodar(erp, dv)
    entrada(erp, "dg9.ra", 50)
    rodar(erp, dv)
    assert (reservado(erp, "dg9.sp"), reservado(erp, "dg9.ra")) == (1, 0)


def test_o_disponivel_conta_o_reservado_o_segundo_pedido_vai_para_o_outro(erp, cena):
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9", 6),))
    rodar(erp, dv)  # .sp 8 − 6 = 2 disponíveis; .ra 3
    dv.pedido(1002, "6", itens=(("dg9", 1),))
    rodar(erp, dv)
    assert (reservado(erp, "dg9.sp"), reservado(erp, "dg9.ra")) == (6, 1)


def test_empate_fica_no_primeiro_em_ordem_alfabetica(erp):
    produto(erp, "dg9.sp", 4)
    produto(erp, "dg9.pi", 4)
    armazens(erp)
    ligar(erp)
    dv = Davinci()
    dv.pedido(1001, "6", itens=(("dg9", 1),))
    rodar(erp, dv)
    assert item(erp, 1001)["saida"]["armazem"] == ".pi"


def test_kit_sem_armazem_vale_a_menor_peca_e_reserva_as_pecas_do_mesmo_armazem(erp):
    for sku, fisico in (("dg9.ra", 3), ("dg9.sp", 8), ("a7.ra", 10), ("a7.sp", 1)):
        produto(erp, sku, fisico)
    kit(erp, "dg9.ra+a7.ra", ("dg9.ra", 1), ("a7.ra", 1))
    kit(erp, "dg9.sp+a7.sp", ("dg9.sp", 1), ("a7.sp", 1))
    armazens(erp)
    ligar(erp)
    dv = Davinci()
    dv.pedido(1001, "6", itens=(("dg9+a7", 2),))
    rodar(erp, dv)  # .ra: menor peça 3; .sp: menor peça 1
    lido = item(erp, 1001, "dg9+a7")
    assert lido["saida"]["codigo"] == "dg9.ra+a7.ra" and lido["tipo"] == "kit"
    assert pecas(erp, 1001) == {"a7.ra": "2", "dg9.ra": "2"}


def test_celular_nao_sai_do_cd_nem_do_dv_e_o_resto_sai(erp):
    saldos = {"dg9.cd": 100, "dg9.dv": 90, "dg9.ci": 2, "a8.cd": 100, "a8.ci": 2}
    for sku, fisico in saldos.items():
        produto(erp, sku, fisico)
    celular(erp, "dg9.cd", "dg9.dv", "dg9.ci")
    armazens(erp)
    ligar(erp)
    dv = Davinci()
    dv.pedido(1001, "6", itens=(("dg9", 1),))
    dv.pedido(1002, "6", itens=(("a8", 1),))
    dv.pedido(1003, "6", itens=(("a8", 5),))
    rodar(erp, dv)
    assert item(erp, 1001)["saida"]["armazem"] == ".ci"
    # 18/12/2026 (o dono): fora do celular, o .cd é o último recurso. O a8 sai do .ci, que cobre;
    # o pedido que nenhum outro armazém cobre (5, com 1 no .ci) sai do .cd.
    assert item(erp, 1002, "a8")["saida"]["armazem"] == ".ci"
    assert item(erp, 1003, "a8")["saida"]["armazem"] == ".cd"


# ------------------------------------------------- o item segue o produto principal (11/12/2026)


def cena_principal(erp, a8_ci=5):
    """Celular dg9 com mais no .ci; fone a8 com mais no .sp (a regra geral o mandaria para lá)."""
    saldos = {"dg9.ci": 9, "dg9.sp": 2, "dg9.cd": 100, "a8.ci": a8_ci, "a8.sp": 80, "a8.cd": 300}
    for sku, fisico in saldos.items():
        produto(erp, sku, fisico)
    celular(erp, "dg9.ci", "dg9.sp", "dg9.cd")
    armazens(erp)
    ligar(erp)
    return Davinci()


def test_fone_segue_o_armazem_do_celular_e_o_pedido_marca_um_armazem_so(erp):
    # Marco (11/12): "celular + fone segue o maior do celular e bota o mesmo do fone".
    dv = cena_principal(erp)
    dv.pedido(1001, "6", itens=(("dg9", 1), ("a8", 1)), numero="313734")
    rodar(erp, dv)
    assert item(erp, 1001)["saida"] == {
        "armazem": ".ci",
        "codigo": "dg9.ci",
        "regra": "maior",
        "pedido": "",
    }
    assert item(erp, 1001, "a8")["saida"] == {
        "armazem": ".ci",
        "codigo": "a8.ci",
        "regra": "principal",
        "pedido": "",
        "principal": ".ci",
    }
    assert pecas(erp, 1001) == {"a8.ci": "1", "dg9.ci": "1"}
    assert (reservado(erp, "a8.ci"), reservado(erp, "a8.sp"), reservado(erp, "a8.cd")) == (1, 0, 0)


def test_fone_segue_o_celular_tambem_quando_vem_antes_dele_no_pedido(erp):
    dv = cena_principal(erp)
    dv.pedido(1001, "6", itens=(("a8", 2), ("dg9", 1)))
    rodar(erp, dv)
    assert item(erp, 1001, "a8")["saida"]["armazem"] == ".ci"
    assert pecas(erp, 1001) == {"a8.ci": "2", "dg9.ci": "1"}


def test_fone_segue_o_celular_que_ja_chega_com_o_armazem_no_codigo(erp):
    dv = cena_principal(erp)
    dv.pedido(1001, "6", itens=(("dg9.sp", 1), ("a8", 1)))
    rodar(erp, dv)
    assert "saida" not in item(erp, 1001, "dg9.sp")
    assert item(erp, 1001, "a8")["saida"]["armazem"] == ".sp"
    assert pecas(erp, 1001) == {"a8.sp": "1", "dg9.sp": "1"}


def test_fone_que_nao_cabe_no_armazem_do_celular_fica_no_de_maior_e_nao_muda_depois(erp):
    dv = cena_principal(erp, a8_ci=1)
    dv.pedido(1001, "6", itens=(("dg9", 1), ("a8", 2)))
    # a8.ci tem 1 e o pedido leva 2: fica no de maior Disponível, fora do celular e, desde
    # 18/12/2026, fora do .cd (o último recurso, e o .sp cobre): o .sp.
    rodar(erp, dv)
    lido = item(erp, 1001, "a8")
    assert (lido["saida"]["armazem"], lido["saida"]["regra"]) == (".sp", "maior")
    assert lido["saida"]["principal"] == ".ci"  # conferido com o principal: não confere de novo
    versao = livro(erp, 1001)["versao"]
    entrada(erp, "a8.ci", 50)  # a reserva fica onde nasceu
    rodar(erp, dv)
    rodar(erp, dv)
    assert (reservado(erp, "a8.sp"), reservado(erp, "a8.ci"), reservado(erp, "a8.cd")) == (2, 0, 0)
    assert livro(erp, 1001)["versao"] == versao


def test_sem_celular_no_pedido_o_principal_e_o_primeiro_item(erp):
    for sku, fisico in {"a7.pi": 9, "a7.sp": 2, "a8.pi": 3, "a8.sp": 80}.items():
        produto(erp, sku, fisico)
    armazens(erp)
    ligar(erp)
    dv = Davinci()
    dv.pedido(1001, "6", itens=(("a7", 1), ("a8", 1)))
    rodar(erp, dv)
    assert pecas(erp, 1001) == {"a7.pi": "1", "a8.pi": "1"}


def test_pedido_flex_nao_muda_o_armazem_e_o_da_conta_para_todos_os_itens(erp):
    dv = cena_principal(erp)
    dv.pedido(1001, "6", itens=(("dg9", 1), ("a8", 1)))
    for i in dv.pedidos[1001]["itens"]:
        i["armazem"] = ".sp"
    rodar(erp, dv)
    assert pecas(erp, 1001) == {"a8.sp": "1", "dg9.sp": "1"}
    assert item(erp, 1001, "a8")["saida"]["regra"] == "pedido"


def test_celular_que_segue_outro_nao_vai_para_o_cd(erp):
    # O principal veio com o .cd no código; o segundo celular, sem armazém, não o segue para lá.
    for sku, fisico in {"dg9.cd": 9, "dg7.cd": 50, "dg7.ci": 2}.items():
        produto(erp, sku, fisico)
    celular(erp, "dg9.cd", "dg7.cd", "dg7.ci")
    armazens(erp)
    ligar(erp)
    dv = Davinci()
    dv.pedido(1001, "6", itens=(("dg9.cd", 1), ("dg7", 1)))
    rodar(erp, dv)
    assert item(erp, 1001, "dg7")["saida"]["armazem"] == ".ci"


def test_reserva_viva_de_antes_da_regra_passa_para_o_armazem_do_celular_uma_vez(erp):
    # "já atualiza nos pedidos que decidiu isso": o livro de antes da regra tem o fone no .sp.
    dv = cena_principal(erp)
    dv.pedido(1001, "6", itens=(("dg9", 1), ("a8", 1)), numero="313805")
    rodar(erp, dv)
    with erp.connection() as db:  # desfaz o que a regra nova fez: o livro como era em 10/12
        linha = rp._livro(db, 1001)
        for i in linha["itens"]:
            if i["codigo"] == "a8":
                i["pecas"] = [{"sku": "a8.sp", "quantidade": "1"}]
                i["saida"] = {"armazem": ".sp", "codigo": "a8.sp", "regra": "maior", "pedido": ""}
        db.execute(
            "UPDATE reserva_pedidos SET itens=? WHERE bling_id=1001", (json.dumps(linha["itens"]),)
        )
        db.execute(
            "UPDATE reserva_pedidos_pecas SET sku='a8.sp' WHERE bling_id=1001 AND sku='a8.ci'"
        )
        db.execute("UPDATE balances SET reserved='0' WHERE sku='a8.ci'")
        db.execute("UPDATE balances SET reserved='1' WHERE sku='a8.sp'")
    assert (reservado(erp, "a8.sp"), reservado(erp, "a8.ci")) == (1, 0)

    r = rodar(erp, dv)

    assert r["itens"] == 1
    assert (reservado(erp, "a8.sp"), reservado(erp, "a8.ci"), reservado(erp, "dg9.ci")) == (0, 1, 1)
    assert pecas(erp, 1001) == {"a8.ci": "1", "dg9.ci": "1"}
    assert item(erp, 1001, "a8")["saida"]["regra"] == "principal"
    with erp.connection() as db:
        motivos = [
            r[0]
            for r in db.execute(
                "SELECT reason FROM movements WHERE sku IN ('a8.sp','a8.ci') ORDER BY id DESC"
                " LIMIT 2"
            )
        ]
    assert any("segue o armazém do produto principal (a8 .sp → .ci)" in m for m in motivos)
    versao = livro(erp, 1001)["versao"]
    assert rodar(erp, dv)["itens"] == 0 and livro(erp, 1001)["versao"] == versao


def cena_brinde(erp, a19_ci=97):
    """O brinde do pedido não pago (Atendimento, 11/12/2026): o pedido nasce com o kit do celular
    (dg9+a8) e o AirTag (a19) entra DEPOIS, só com o número, no pedido já reservado. O a19 tem
    muito mais no .cd e no .sp: a regra geral o mandaria para longe do celular (para o .sp: desde
    18/12/2026 o .cd é o último recurso de quem não é celular)."""
    saldos = {"dg9.ci": 9, "dg9.sp": 2, "a8.ci": 50, "a8.sp": 80}
    saldos |= {"a19.ci": a19_ci, "a19.sp": 197, "a19.cd": 2598}
    for sku, fisico in saldos.items():
        produto(erp, sku, fisico)
    kit(erp, "dg9.ci+a8.ci", ("dg9.ci", 1), ("a8.ci", 1))
    kit(erp, "dg9.sp+a8.sp", ("dg9.sp", 1), ("a8.sp", 1))
    celular(erp, "dg9.ci", "dg9.sp")
    armazens(erp)
    ligar(erp)
    dv = Davinci()
    dv.pedido(1001, "6", itens=(("dg9+a8", 1),), numero="313862")
    rodar(erp, dv)
    assert item(erp, 1001, "dg9+a8")["saida"]["armazem"] == ".ci"
    return dv


def test_brinde_posto_depois_no_pedido_segue_o_armazem_do_kit_do_celular(erp):
    # Marco (11/12): "era só pra escrever a019… o brinde vai vir do mesmo armazém do pedido".
    dv = cena_brinde(erp)
    dv.itens(1001, ("dg9+a8", 1), ("a19", 1))  # o Atendimento põe o brinde, sem armazém
    r = rodar(erp, dv)
    assert r["itens"] == 1
    assert item(erp, 1001, "a19")["saida"] == {
        "armazem": ".ci",
        "codigo": "a19.ci",
        "regra": "principal",
        "pedido": "",
        "principal": ".ci",
    }
    assert pecas(erp, 1001) == {"a19.ci": "1", "a8.ci": "1", "dg9.ci": "1"}
    assert [reservado(erp, s) for s in ("a19.ci", "a19.sp", "a19.cd")] == [1, 0, 0]
    # o kit do celular não se mexe: as peças do nascer, uma reserva só
    assert (reservado(erp, "dg9.ci"), reservado(erp, "a8.ci")) == (1, 1)
    # e o DaVinci lê de onde o brinde sai (separação, etiqueta, cerca por equipe)
    with erp.connection() as db:
        lido = rp.saidas_para_o_davinci(db)
    assert lido["pedidos"] == [
        {
            "bling_id": 1001,
            "itens": [{"codigo": "a19", "armazem": ".ci"}, {"codigo": "dg9+a8", "armazem": ".ci"}],
        }
    ]
    versao = livro(erp, 1001)["versao"]
    assert rodar(erp, dv)["itens"] == 0 and livro(erp, 1001)["versao"] == versao


def test_brinde_sem_saldo_no_armazem_do_celular_fica_no_de_maior(erp):
    dv = cena_brinde(erp, a19_ci=0)
    dv.itens(1001, ("dg9+a8", 1), ("a19", 1))
    rodar(erp, dv)
    saida = item(erp, 1001, "a19")["saida"]
    assert (saida["armazem"], saida["regra"], saida["principal"]) == (".sp", "maior", ".ci")
    assert pecas(erp, 1001) == {"a19.sp": "1", "a8.ci": "1", "dg9.ci": "1"}


def test_a_baixa_sem_reserva_tambem_segue_o_armazem_do_celular(erp):
    cena_principal(erp)
    itens = [{"codigo": "dg9", "quantidade": 1}, {"codigo": "a8", "quantidade": 1}]
    with erp.connection() as db:
        assert bp._pecas(db, itens) == {"a8.ci": Decimal(1), "dg9.ci": Decimal(1)}


def test_celular_so_com_registro_no_cd_nao_reserva_e_diz_por_que(erp):
    produto(erp, "dg9.cd", 100)
    celular(erp, "dg9.cd")
    armazens(erp)
    ligar(erp)
    dv = Davinci()
    dv.pedido(1001, "6", itens=(("dg9", 1),))
    rodar(erp, dv)
    lido = item(erp, 1001)
    assert lido["resultado"] == "nao_encontrado" and ".cd" in lido["motivo"]
    assert reservado(erp, "dg9.cd") == 0


def test_pedido_flex_sai_do_armazem_da_conta_mesmo_com_mais_em_outro(erp, cena):
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9", 1),))
    dv.pedidos[1001]["itens"][0]["armazem"] = ".ra"
    rodar(erp, dv)
    assert (reservado(erp, "dg9.ra"), reservado(erp, "dg9.sp")) == (1, 0)
    assert item(erp, 1001)["saida"] == {
        "armazem": ".ra",
        "codigo": "dg9.ra",
        "regra": "pedido",
        "pedido": ".ra",
    }


def test_flex_lido_depois_de_a_reserva_nascer_leva_a_reserva_para_o_armazem_da_conta(erp, cena):
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9", 1),))
    rodar(erp, dv)
    assert reservado(erp, "dg9.sp") == 1
    dv.pedidos[1001]["itens"][0]["armazem"] = ".ra"
    rodar(erp, dv)
    assert (reservado(erp, "dg9.ra"), reservado(erp, "dg9.sp")) == (1, 0)
    rodar(erp, dv)  # e fica: a rodada seguinte não refaz de novo
    assert (reservado(erp, "dg9.ra"), reservado(erp, "dg9.sp")) == (1, 0)
    assert item(erp, 1001)["saida"]["regra"] == "pedido"


def test_flex_num_armazem_sem_registro_cai_na_regra_geral_e_nao_refaz_a_cada_rodada(erp, cena):
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9", 1),))
    dv.pedidos[1001]["itens"][0]["armazem"] = ".pi"
    rodar(erp, dv)
    versao = livro(erp, 1001)["versao"]
    rodar(erp, dv)
    assert item(erp, 1001)["saida"]["armazem"] == ".sp"
    assert livro(erp, 1001)["versao"] == versao and reservado(erp, "dg9.sp") == 1


def test_o_que_nao_e_numero_de_produto_com_armazem_segue_nao_encontrado(erp):
    for sku, fisico in (("dg9.ra", 3), ("dg9.sp", 8), ("b11", 5)):  # b11: mala, sem armazém
        produto(erp, sku, fisico)
    armazens(erp)
    ligar(erp)
    dv = Davinci()
    dv.pedido(1001, "6", itens=(("zz9", 1), ("dg9.pi", 1), ("dg9.us", 1), ("b11", 1)))
    rodar(erp, dv)
    por_codigo = {i["codigo"]: i for i in livro(erp, 1001)["itens"]}
    assert [por_codigo[c]["resultado"] for c in ("zz9", "dg9.pi", "dg9.us")] == [
        "nao_encontrado"
    ] * 3
    assert "saida" not in por_codigo["b11"] and reservado(erp, "b11") == 1


def test_sem_a_lista_de_armazens_nada_muda(erp):
    produto(erp, "dg9.sp", 8)
    ligar(erp)
    dv = Davinci()
    dv.pedido(1001, "6", itens=(("dg9", 1),))
    rodar(erp, dv)
    assert item(erp, 1001)["resultado"] == "nao_encontrado" and reservado(erp, "dg9.sp") == 0


def test_a_baixa_sai_do_armazem_da_reserva_e_sem_reserva_escolhe_pela_mesma_regra(erp, cena):
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9", 1),))
    rodar(erp, dv)  # reserva no .sp (8 contra 3)
    entrada(erp, "dg9.ra", 50)
    itens = [{"codigo": "dg9", "quantidade": 1}]
    with erp.connection() as db:
        assert bp._pecas(db, itens, 1001) == {"dg9.sp": Decimal(1)}
        assert bp._pecas(db, itens, 9999) == {"dg9.ra": Decimal(1)}
        assert bp._pecas(db, itens) == {"dg9.ra": Decimal(1)}
        flex = [{"codigo": "dg9", "quantidade": 1, "armazem": ".sp"}]
        assert bp._pecas(db, flex, 9999) == {"dg9.sp": Decimal(1)}


def test_as_leituras_trazem_o_armazem_do_pedido_flex_e_so_dele(erp):
    for sql in (
        rp.sql_rodada("davinci"),
        rp.sql_correcao("davinci"),
        bp.sql_rodada("davinci", 0, 0, "2026-12-03T13:26:23+00:00"),
    ):
        assert 'bling_orders o LEFT JOIN "davinci".flex_pedido f ON f.bling_id=o.bling_id' in sql
        assert "json_strip_nulls(json_build_object('codigo',o.item_codigo" in sql


def test_o_davinci_le_o_armazem_escolhido_a_carga_inteira_e_o_que_mudou(erp, cena):
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9", 1),), numero="313692")
    dv.pedido(1002, "6", itens=(("dg9.ra", 1),), numero="313693")
    rodar(erp, dv)
    with erp.connection() as db:
        tudo = rp.saidas_para_o_davinci(db)
        mudou = rp.saidas_para_o_davinci(db, "2000-01-01")
        nada = rp.saidas_para_o_davinci(db, "9999")
    # a carga inteira traz só o pedido com item sem armazém; o que mudou traz os dois (o do item
    # com armazém vem com a lista vazia: o DaVinci tira o armazém que tivesse guardado)
    assert tudo["pedidos"] == [{"bling_id": 1001, "itens": [{"codigo": "dg9", "armazem": ".sp"}]}]
    assert tudo["ate"] and tudo["ate"] <= mudou["ate"]
    assert {p["bling_id"]: p["itens"] for p in mudou["pedidos"]} == {
        1001: [{"codigo": "dg9", "armazem": ".sp"}],
        1002: [],
    }
    assert nada == {"ate": "9999", "pedidos": []}


def test_a_rota_do_armazem_escolhido_so_le_e_responde_vazia_sem_a_reserva(tmp_path):
    from fastapi.testclient import TestClient

    from app.erp_local.api import create_app

    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        r = c.get(
            "/api/erp-local/estoque/reserva-pedidos/saidas",
            headers={"X-ERP-Local": "1", "X-ERP-Actor": "davinci", "X-ERP-Role": "user"},
        )
        assert (r.status_code, r.json()) == (200, {"ate": "", "pedidos": []})
        r = c.post("/api/erp-local/estoque/reserva-pedidos/saidas", headers={"X-ERP-Local": "1"})
        assert r.status_code == 405


# 10/12/2026, Marco ("mas tá .cd esse"): a Tag de envio do item que a reserva não pôs num armazém
# segue a aba Produtos — mala e eletro sem tag no código ficam no ".cd".
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")
CASOS_DA_TELA = json.loads(
    (Path(__file__).parent / "tag_envio_casos.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize(
    "caso",
    [c for c in CASOS_DA_TELA["casos"] if not c["gravadas"]],
    ids=lambda c: c["codigo"],
)
def test_tag_do_item_sem_armazem_nos_casos_da_aba_produtos(caso):
    lida = filtros.tag_do_cadastro(caso["codigo"], caso["categoria"], CASOS_DA_TELA["tags"])
    assert lida == (caso["tag"] or "")


@pytest.mark.parametrize(
    ("codigo", "categoria", "tag"),
    [
        ("usl001m1.220", "Eletro", ".cd"),
        ("b071.14.20.24", "Mala", ".cd"),
        ("b015.18+a076", "Mala", ".cd"),
        ("a076", "Acessórios", ""),
        ("dg9", "Celular", ""),
        ("z2827.us", "Mala", ""),
        ("dg9.sp+a7.sp", "Celular", ".sp"),
        ("dg9.sp+a7.ci", "Celular", ""),
    ],
)
def test_mala_e_eletro_sem_tag_ficam_no_cd(codigo, categoria, tag):
    assert filtros.tag_do_cadastro(codigo, categoria, TAGS) == tag
    assert filtros.tag_do_cadastro(codigo, categoria, (".sp",)) == (tag if tag == ".sp" else "")


def test_tag_do_item_e_so_a_de_cadastros_tag_de_envio():
    # Marco (11/12): "as tags não são essas, tem .us, os .dv não tão" — a lista fixa de antes
    # tinha .sa e .us (que não são Tag de envio) e não tinha a .dv.
    assert filtros._tag("dg9.dv", TAGS) == ".dv"
    assert filtros._tag("dg9.us", TAGS) == "" and filtros._tag("dg9.sa", TAGS) == ""
    assert filtros._tag("dg9.ci+a7.ci", TAGS) == ".ci"
    assert filtros._tag("dg9.ci+a7.sp", TAGS) == ".ci .sp"
    assert filtros._tag("dg9+a7", TAGS) == ""
    assert filtros._tag("dg9.us") == ".us"  # sem a lista lida: os lotes de sempre
    src = {
        "items": {},
        "products": {"dg9.us": ("usado", "simple", []), "dg9.dv": ("devolvido", "simple", [])},
        "categories": {"dg9.us": "Celular", "dg9.dv": "Celular"},
        "tags_envio": TAGS,
    }
    assert filtros._item(src, "dg9.us", "", Decimal(1))[0]["tag"] == ""
    assert filtros._item(src, "dg9.dv", "", Decimal(1))[0]["tag"] == ".dv"


def test_filtro_tag_de_envio_lista_todas_as_tags_do_cadastro():
    # Também a que nenhum pedido tem agora (.dv); a que não é do cadastro (.us) não aparece.
    assert filtros._options([], {}, TAGS)["tags"] == [".cd", ".ci", ".dv", ".pi", ".ra", ".sp"]
    # Sem a lista (não lida ainda, ou pessoa com cerca): as tags dos pedidos que ela vê.
    linha = {
        "channel": "ml",
        "plataforma": "Mercado Livre",
        "store_id": "1",
        "store": "Loja",
        "conta": "Loja",
        "_conta": ("loja", "1"),
        "equipe": "",
        "bling_situation": None,
        "_cats": set(),
        "_tags": {".pi", ""},
    }
    assert filtros._options([linha], {})["tags"] == [".pi"]
    assert filtros._options([linha], {}, TAGS)["tags"] == [".cd", ".ci", ".dv", ".pi", ".ra", ".sp"]


def test_coluna_tag_de_envio_do_pedido_mostra_o_cd_da_mala_e_do_eletro():
    src = {
        "items": {},
        "products": {"usl001m1.220": ("sluchie", "simple", []), "a076": ("capa", "simple", [])},
        "categories": {"usl001m1.220": "Eletro", "a076": "Acessórios"},
        "tags_envio": TAGS,
    }
    assert filtros._item(src, "usl001m1.220", "", Decimal(1))[0]["tag"] == ".cd"
    assert filtros._item(src, "a076", "", Decimal(1))[0]["tag"] == ""
    escolhido = filtros._item(src, "dg9", "", Decimal(1), ("dg9.sp", ".sp"))[0]
    assert escolhido["tag"] == ".sp"


# 11/12/2026, Marco (com a tela: 509 pedidos Em andamento em "Sem tag", todos mostrando .cd): "tem
# vários pedidos sem tag… eles não vêm com tag, ela é botada aqui… esse filtro não devia nem
# existir e ele não tem em cadastro, retire ele e arrume esses pedidos pq eles têm tag calculada
# sim". A peça do kit de mala (b007.12) não tinha a regra do item e punha o pedido em "Sem tag";
# o celular z (z2831, .dv no campo Tag de envio do cadastro, M-463) ficava sem tag.
@pytest.mark.parametrize(
    "caso",
    [c for c in CASOS_DA_TELA["casos"] if c["gravadas"]],
    ids=lambda c: c["codigo"],
)
def test_tag_do_codigo_segue_o_campo_tag_de_envio_do_cadastro_como_a_aba_produtos(caso):
    src = {"tags_envio": CASOS_DA_TELA["tags"], "tags_produto": caso["gravadas"]}
    assert filtros.tag_do_codigo(src, caso["codigo"], caso["categoria"]) == (caso["tag"] or "")


def test_campo_do_cadastro_so_vale_se_a_tag_esta_em_cadastros_e_depois_do_fim_do_codigo():
    src = {"tags_envio": TAGS, "tags_produto": {"z1": ".dv", "z2": ".us", "z3.sp": ".dv"}}
    assert filtros.tag_do_codigo(src, "z1", "Celular") == ".dv"
    assert filtros.tag_do_codigo(src, "z2", "Celular") == ""  # .us não é Tag de envio
    assert filtros.tag_do_codigo(src, "z3.sp", "Celular") == ".sp"  # o fim do código vence
    assert filtros.tag_do_codigo(src, "z9", "Celular") == ""  # sem campo e sem ser mala/eletro
    assert filtros.tag_do_codigo(src, "b9.20", "Mala") == ".cd"
    # Sem a lista de Cadastros lida: como antes (os lotes de sempre, sem o campo).
    assert filtros.tag_do_codigo({"tags_produto": {"z1": ".dv"}}, "z1", "Celular") == ""


def test_peca_do_kit_de_mala_e_cd_e_o_pedido_nao_cai_em_sem_tag():
    src = {
        "items": {},
        "products": {
            "b007.8.12": ("kit", "kit", [{"sku": "b007.8", "quantity": "1"}, {"sku": "b007.12"}]),
            "b007.8": ("mala 8", "simple", []),
            "b007.12": ("mala 12", "simple", []),
        },
        "categories": {"b007.8.12": "Mala Kit", "b007.8": "Mala", "b007.12": "Mala"},
        "tags_envio": TAGS,
    }
    feito, (_skus, _cats, tags, _palavras) = filtros._item(src, "b007.8.12", "", Decimal(1))
    assert feito["tag"] == ".cd"
    assert [p["tag"] for p in feito["componentes"]] == [".cd", ".cd"]
    assert tags == {".cd"}  # era {".cd", ""}: o pedido passava no filtro "Sem tag"


def test_peca_sem_tag_propria_sai_do_armazem_do_kit():
    # A reserva pôs o kit no .sp; a peça que o cadastro mostra sem armazém sai dali também.
    src = {
        "items": {},
        "products": {
            "dg9.sp+a7.sp": ("kit", "kit", [{"sku": "dg9", "quantity": "1"}, {"sku": "a7.ci"}]),
        },
        "categories": {"dg9.sp+a7.sp": "Celular Kit", "dg9": "Celular"},
        "tags_envio": TAGS,
    }
    feito, facetas = filtros._item(src, "dg9+a7", "", Decimal(1), ("dg9.sp+a7.sp", ".sp"))
    assert feito["tag"] == ".sp"
    assert [p["tag"] for p in feito["componentes"]] == [".sp", ".ci"]  # a tag própria vale
    assert facetas[2] == {".sp", ".ci"}


def test_celular_z_mostra_a_tag_do_cadastro_e_o_sem_nada_segue_sem_tag():
    src = {
        "items": {},
        "products": {"z2831": ("usado", "simple", []), "z2814": ("usado", "simple", [])},
        "categories": {"z2831": "Celular", "z2814": "Celular"},
        "tags_envio": TAGS,
        "tags_produto": {"z2831": ".dv"},
    }
    feito, facetas = filtros._item(src, "Z2831", "", Decimal(1))
    assert feito["tag"] == ".dv" and facetas[2] == {".dv"}
    feito, facetas = filtros._item(src, "z2814", "", Decimal(1))
    assert feito["tag"] == "" and facetas[2] == {""}


def test_a_lista_le_a_tag_do_cadastro_que_o_robo_guardou_e_refaz_quando_ela_muda(erp):
    from app.erp_local import anuncios_flex

    with erp.connection() as db:
        assert filtros._tags_produto(db) == {}  # o robô ainda não leu
        antes = filtros._signature(db, filtros.CONTENT_SQL)
    lida = {"contas": {}, "anuncios": {}, "tags_produto": {"Z2831": ".DV", "b061.20": ".cd"}}
    assert anuncios_flex.atualizar(erp, reader=lambda: lida) == {"contas": 0, "anuncios": 0}
    with erp.connection() as db:
        assert filtros._tags_produto(db) == {"z2831": ".dv", "b061.20": ".cd"}
        depois = filtros._signature(db, filtros.CONTENT_SQL)
        assert filtros._sources(db)["tags_produto"] == {"z2831": ".dv", "b061.20": ".cd"}
    assert antes != depois
    # A mesma leitura de novo (o robô lê a cada rodada) não refaz a lista.
    anuncios_flex.atualizar(erp, reader=lambda: lida)
    with erp.connection() as db:
        assert filtros._signature(db, filtros.CONTENT_SQL) == depois
