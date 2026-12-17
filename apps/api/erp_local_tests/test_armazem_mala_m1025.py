"""M-1025 (17/12/2026): mala, eletro e código z seguem a mesma regra de armazém dos outros nos
pedidos (maior Disponível, kit no mesmo armazém, Flex pela tag da conta), contando o geral na tag
dele (.cd, ou a do campo Tag de envio): app/erp_local/reserva_pedidos.py e baixa_pedidos.py.

O dono: "o produto deve sair do estoque que tenha a maior quantidade, respeitando sempre que, se
sair um produto composto, todos devem sair do mesmo tag de envio" e "na conta fala qual a tag de
envio habilitada para o Flex. Se tiver estoque do código naquela tag de envio, o Flex é ligado".

O que já estava reservado ou baixado não muda de lugar: a reserva viva fica onde nasceu e a baixa
sai do armazém da reserva (também da reserva de antes, no geral, que não tem `saida`); nada baixa
duas vezes e o Físico somado não muda.

A cena é a de test_armazem_mala_m1023.py: a mala z1 com 5 no geral; dg9 em .ra (3) e .sp (8).
"""

import json
from datetime import timedelta
from decimal import Decimal

import test_baixa_pedidos as tb
from test_armazem_mala_m1023 import mala, tag_do_cadastro, transferir  # noqa: F401 — fixture
from test_pedido_sem_armazem import item
from test_produto_novo import categoria, entrada, incluir
from test_reserva_pedidos import livro, pecas, rodar
from test_sem_armazem_base import cena, lido, manda, nova, saldo  # noqa: F401 — fixtures

from app.erp_local import baixa_pedidos as bp
from app.erp_local import reserva_pedidos as rp


def fisico_total(erp, sku, *depositos):
    return sum(saldo(erp, sku, d)[0] for d in depositos)


def invariante(erp):
    with erp.connection() as db:
        return rp.invariante(db)


def test_pedido_comum_sai_do_armazem_de_maior_disponivel(erp, mala):  # noqa: F811
    dv = mala
    transferir(erp, "z1", 4, tag=".sp")  # geral 1, .sp 4
    dv.pedido(3001, "6", itens=(("z1", 1),))
    rodar(erp, dv)
    assert saldo(erp, "z1", "geral") == (1, 0) and saldo(erp, "z1", ".sp") == (4, 1)
    assert pecas(erp, 3001) == {"z1@.sp": "1"}
    assert item(erp, 3001, "z1")["saida"] == {
        "armazem": ".sp",
        "codigo": "z1.sp",
        "regra": "maior",
        "pedido": "",
    }
    versao = livro(erp, 3001)["versao"]
    rodar(erp, dv)  # a rodada seguinte não mexe
    assert livro(erp, 3001)["versao"] == versao and saldo(erp, "z1", ".sp") == (4, 1)
    # O DaVinci (separação, etiqueta, cerca) lê o armazém escolhido.
    with erp.connection() as db:
        lidos = {p["bling_id"]: p["itens"] for p in rp.saidas_para_o_davinci(db)["pedidos"]}
    assert lidos[3001] == [{"codigo": "z1", "armazem": ".sp"}]
    assert invariante(erp) == []


def test_o_sp_zerado_deixa_o_pedido_no_geral_contado_como_cd(erp, mala):  # noqa: F811
    dv = mala
    transferir(erp, "z1", 1, tag=".sp")
    transferir(erp, "z1.sp", 1, destino="z1")  # o .sp fica aberto, com 0
    dv.pedido(3001, "6", itens=(("z1", 1),))
    rodar(erp, dv)
    assert saldo(erp, "z1", "geral") == (5, 1) and saldo(erp, "z1", ".sp") == (0, 0)
    assert pecas(erp, 3001) == {"z1": "1"}
    assert item(erp, 3001, "z1")["saida"] == {
        "armazem": ".cd",
        "codigo": "z1",
        "regra": "maior",
        "pedido": "",
    }
    assert invariante(erp) == []


def test_flex_sai_da_tag_da_conta_o_sp_ou_o_geral_no_cd(erp, mala):  # noqa: F811
    dv = mala
    transferir(erp, "z1", 1, tag=".sp")  # geral 4, .sp 1
    dv.pedido(3001, "6", itens=(("z1", 1),))
    dv.pedidos[3001]["itens"][0]["armazem"] = ".sp"  # conta com Flex .sp
    rodar(erp, dv)
    assert pecas(erp, 3001) == {"z1@.sp": "1"}
    assert item(erp, 3001, "z1")["saida"]["regra"] == "pedido"
    transferir(erp, "z1", 3, tag=".sp")  # geral 1, .sp 4 (1 reservado)
    dv.pedido(3002, "6", itens=(("z1", 1),))
    dv.pedidos[3002]["itens"][0]["armazem"] = ".cd"  # conta com Flex .cd: o geral
    rodar(erp, dv)
    assert pecas(erp, 3002) == {"z1": "1"}
    assert item(erp, 3002, "z1")["saida"] == {
        "armazem": ".cd",
        "codigo": "z1",
        "regra": "pedido",
        "pedido": ".cd",
    }
    assert saldo(erp, "z1", "geral") == (1, 1) and saldo(erp, "z1", ".sp") == (4, 1)
    assert invariante(erp) == []


def test_kit_de_mala_so_sai_de_onde_estao_todas_as_pecas(erp, mala):  # noqa: F811
    dv = mala
    incluir(erp, sku="b200.12", category="Mala")
    incluir(erp, sku="b200.24", category="Mala")
    incluir(erp, sku="b200.12.24", kind="kit", cost_price="1", category="Mala Kit")
    entrada(erp, "b200.12", 5)
    entrada(erp, "b200.24", 5)
    feito = transferir(erp, "b200.12", 3, tag=".sp")  # a outra peça não está no .sp: o kit não abre
    assert feito["abertos"] == ["b200.12.sp"]
    dv.pedido(3001, "6", itens=(("b200.12.24", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3001) == {"b200.12": "1", "b200.24": "1"}
    assert "saida" not in item(erp, 3001, "b200.12.24")
    # Com as duas peças no .sp, o kit abre lá e o pedido novo sai de onde monta mais kits.
    feito = transferir(erp, "b200.24", 4, tag=".sp")
    assert feito["abertos"] == ["b200.24.sp", "b200.12.24.sp"]
    dv.pedido(3002, "6", itens=(("b200.12.24", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3002) == {"b200.12@.sp": "1", "b200.24@.sp": "1"}
    assert item(erp, 3002, "b200.12.24")["saida"]["codigo"] == "b200.12.24.sp"
    assert pecas(erp, 3001) == {"b200.12": "1", "b200.24": "1"}  # o de antes ficou no geral
    assert invariante(erp) == []


def test_a_reserva_de_antes_fica_no_geral_e_a_baixa_sai_dela(erp, mala):  # noqa: F811
    dv = mala
    dv.pedido(3001, "6", itens=(("z1", 2),))
    rodar(erp, dv)
    antes = livro(erp, 3001)
    assert pecas(erp, 3001) == {"z1": "2"} and "saida" not in item(erp, 3001, "z1")
    transferir(erp, "z1", 3, tag=".sp")  # geral 2 (2 reservados), .sp 3
    for _ in range(3):
        rodar(erp, dv)
    depois = livro(erp, 3001)
    assert (depois["versao"], depois["itens"]) == (antes["versao"], antes["itens"])
    assert saldo(erp, "z1", "geral") == (2, 2) and saldo(erp, "z1", ".sp") == (3, 0)
    itens = [{"codigo": "z1", "quantidade": 2}]
    with erp.connection() as db:
        assert rp.saidas_do_livro(db, 3001) == {("z1", "2"): [".cd"]}
        assert bp._pecas(db, itens, 3001) == {"z1": Decimal(2)}  # a baixa repete o geral
        assert bp._pecas(db, itens, 9999) == {"z1@.sp": Decimal(2)}  # sem reserva: a regra
    assert invariante(erp) == []


def test_a_baixa_sai_do_armazem_da_reserva_uma_vez_so_e_o_total_fecha(erp, mala):  # noqa: F811
    dv = mala
    transferir(erp, "z1", 4, tag=".sp")  # geral 1, .sp 4
    dv.pedido(3001, "6", itens=(("z1", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3001) == {"z1@.sp": "1"}
    entrada(erp, "z1", 10)  # o geral passa a ter mais: a baixa continua no .sp da reserva
    assert fisico_total(erp, "z1", "geral", ".sp") == 15
    davinci = tb.Davinci()
    tb.ligar(erp, davinci)
    davinci.pedido(3001, 700, ("z1", 1))
    davinci.troca(3001, 21, 15, quando=tb.CORTE + timedelta(days=1))
    assert tb.rodar(erp, davinci)["baixas"] == 1
    assert saldo(erp, "z1", ".sp")[0] == 3 and saldo(erp, "z1", "geral")[0] == 11
    assert json.loads(tb.livro(erp, 3001)["pecas"]) == {"z1@.sp": "1"}
    for _ in range(2):  # rodar de novo não baixa outra vez
        assert tb.rodar(erp, davinci)["baixas"] == 0
    assert fisico_total(erp, "z1", "geral", ".sp") == 14
    # O estorno devolve ao mesmo armazém.
    davinci.troca(3001, 15, 9, quando=tb.CORTE + timedelta(days=2))
    davinci.troca(3001, 9, 6, quando=tb.CORTE + timedelta(days=2, hours=1))
    assert tb.rodar(erp, davinci)["voltas"] == 1
    assert saldo(erp, "z1", ".sp")[0] == 4 and fisico_total(erp, "z1", "geral", ".sp") == 15


def test_o_z_celular_vende_do_geral_e_nao_do_armazem_cd(erp, mala):  # noqa: F811
    """O z celular (z2845, .dv no campo): o geral (na .dv) sempre vendeu e continua; o armazém .cd
    aberto pelo Transferir fica fora do pedido de celular, como no dg9."""
    dv = mala
    incluir(erp, sku="z2845", category="Celular")
    entrada(erp, "z2845", 6)
    tag_do_cadastro(erp, z2845=".dv")
    transferir(erp, "z2845", 1, tag=".sp")  # geral 5, .sp 1
    dv.pedido(3001, "6", itens=(("z2845", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3001) == {"z2845": "1"}
    assert item(erp, 3001, "z2845")["saida"]["armazem"] == ".dv"
    transferir(erp, "z2845", 4, tag=".cd")  # geral 1 (1 reservado), .cd 4, .sp 1
    dv.pedido(3002, "6", itens=(("z2845", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3002) == {"z2845@.sp": "1"}  # o .cd tem mais, mas é celular
    assert invariante(erp) == []


def test_a_mala_segue_o_armazem_do_celular_do_pedido(erp, mala):  # noqa: F811
    dv = mala
    transferir(erp, "z1", 1, tag=".sp")  # z1: geral 4, .sp 1; o celular dg9: .sp 8, .ra 3
    dv.pedido(3001, "6", itens=(("dg9", 1), ("z1", 1)))
    rodar(erp, dv)
    assert pecas(erp, 3001) == {"dg9@.sp": "1", "z1@.sp": "1"}
    assert item(erp, 3001, "z1")["saida"]["regra"] == "principal"
    assert invariante(erp) == []


def test_sem_armazem_a_mala_segue_como_sempre(erp, mala):  # noqa: F811
    dv = mala
    dv.pedido(3001, "6", itens=(("z1", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3001) == {"z1": "1"} and "saida" not in item(erp, 3001, "z1")
    with erp.connection() as db:
        assert rp.saidas_do_livro(db, 3001) == {}
        assert rp.armazens_do_item(db, "z1") == {}


def test_o_kit_de_mala_com_peca_presa_reservado_antes_baixa_do_geral(erp, mala):  # noqa: F811
    """bp1+a7 (Mala Kit, a a7 presa no .ra pela estrutura) reservou antes no geral: bp1 + a7@.ra.
    Depois do Transferir do bp1 para o .ra, a baixa sai das mesmas chaves da reserva."""
    dv = mala
    categoria(erp, "Mala Kit", "bp1+a7")
    dv.pedido(3001, "6", itens=(("bp1+a7", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3001) == {"a7@.ra": "2", "bp1": "1"} and not item(erp, 3001, "bp1+a7").get(
        "saida"
    )
    transferir(erp, "bp1", 3, tag=".ra")
    rodar(erp, dv)
    assert pecas(erp, 3001) == {"a7@.ra": "2", "bp1": "1"}
    itens = [{"codigo": "bp1+a7", "quantidade": 1}]
    with erp.connection() as db:
        assert rp.saidas_do_livro(db, 3001) == {("bp1+a7", "1"): [".cd"]}
        assert bp._pecas(db, itens, 3001) == {"a7@.ra": Decimal(2), "bp1": Decimal(1)}


def test_o_geral_inativo_sai_da_escolha_quando_ha_outro_armazem(erp, mala):  # noqa: F811
    transferir(erp, "z1", 1, tag=".sp")  # geral 4, .sp 1
    v = lido(erp, "z1")["details"]["version"]
    manda(erp, "product.update", {"sku": "z1", "version": v, "data": {"status": "inactive"}})
    dv = mala
    dv.pedido(3001, "6", itens=(("z1", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3001) == {"z1@.sp": "1"}
    # Sem armazém ativo, o geral inativo segue reservando, como sempre.
    v = lido(erp, "z1.sp")["details"]["version"]
    manda(erp, "product.update", {"sku": "z1.sp", "version": v, "data": {"status": "inactive"}})
    dv.pedido(3002, "6", itens=(("z1", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3002) == {"z1": "1"}
