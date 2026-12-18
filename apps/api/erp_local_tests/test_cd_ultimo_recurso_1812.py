"""18/12/2026 — o .cd só como último recurso (app/erp_local/reserva_pedidos._sem_armazem,
_no_principal; a baixa sem reserva herda, baixa_pedidos._pecas).

O dono (Eduardo, no chat), à pergunta "Acessório só sai do CD quando nenhum outro armazém tiver a
peça?": "Sim, faça a mudança". O gatilho foi o pedido 314459: o fone a003 sozinho, reservado no
.cd pelo "maior" (3.949 no .cd contra 404 no .ra), embora o .cd fique fora do número dos anúncios
desde 10/12.

A regra: o produto que não é celular, no pedido sem o armazém no código, só sai do .cd quando
nenhum outro armazém ativo dele tem Disponível que cubra a quantidade; entre os outros vale o de
maior Disponível, como antes. Quando nem o .cd cobre, o .cd sai se outro armazém tem a peça; só
ele com a peça, o .cd; ninguém com a peça, a escolha de antes. O .cd escolhido assim fica no
livro com a regra "cd_ultimo_recurso".
Ficam como estavam: o celular (nunca .cd nem .dv), quem mora no geral (mala, eletro e z, M-1023 a
M-1025), o Flex (o armazém da conta), o .dv (o dono só aprovou o CD) e a reserva já feita.
"""

import json
from decimal import Decimal

import pytest
from test_armazem_mala_m1023 import mala, transferir  # noqa: F401 — fixture
from test_pedido_sem_armazem import armazens, celular, entrada, item
from test_produto_novo import categoria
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
from test_sem_armazem_base import cena, migrar, nova, saldo  # noqa: F401 — fixtures

from app.erp_local import baixa_pedidos as bp
from app.erp_local import estoque_proprio as ep
from app.erp_local import reserva_pedidos as rp

TODOS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")


def montar(erp, saldos, celulares=()):
    for sku, fisico in saldos.items():
        produto(erp, sku, fisico)
    if celulares:
        celular(erp, *celulares)
    armazens(erp)
    ligar(erp)
    return Davinci()


def a003(erp, **por_tag):
    """O fone a003 com registro nos seis armazéns: 0 onde não se diz."""
    return montar(erp, {f"a003{t}": por_tag.get(t[1:], 0) for t in TODOS})


def saida(erp, bid, codigo):
    s = item(erp, bid, codigo)["saida"]
    return s["armazem"], s["regra"]


# ----------------------------------------------------------------- o item sozinho


def test_o_fone_sozinho_sai_do_outro_armazem_e_nao_do_cd(erp):
    # O 314459: .cd 3.949 e .ra 404; a regra de antes reservava no .cd.
    dv = a003(erp, cd=3949, ra=404)
    dv.pedido(1001, "6", itens=(("a003", 1),), numero="314459")
    rodar(erp, dv)
    assert item(erp, 1001, "a003")["saida"] == {
        "armazem": ".ra",
        "codigo": "a003.ra",
        "regra": "maior",
        "pedido": "",
    }
    assert pecas(erp, 1001) == {"a003.ra": "1"}
    assert (reservado(erp, "a003.ra"), reservado(erp, "a003.cd")) == (1, 0)
    # O DaVinci (coluna Tag de envio, cerca, separação) lê o .ra.
    with erp.connection() as db:
        lido = rp.saidas_para_o_davinci(db)["pedidos"]
    assert lido == [{"bling_id": 1001, "itens": [{"codigo": "a003", "armazem": ".ra"}]}]


def test_entre_os_outros_vale_o_de_maior_disponivel(erp):
    dv = a003(erp, cd=3949, ra=404, pi=340, sp=12)
    dv.pedido(1001, "6", itens=(("a003", 2),))
    rodar(erp, dv)
    assert saida(erp, 1001, "a003") == (".ra", "maior")


def test_so_o_cd_tem_a_peca_entao_sai_do_cd_como_ultimo_recurso(erp):
    dv = a003(erp, cd=3949)
    dv.pedido(1001, "6", itens=(("a003", 1),))
    rodar(erp, dv)
    assert item(erp, 1001, "a003")["saida"] == {
        "armazem": ".cd",
        "codigo": "a003.cd",
        "regra": "cd_ultimo_recurso",
        "pedido": "",
    }
    assert pecas(erp, 1001) == {"a003.cd": "1"} and reservado(erp, "a003.cd") == 1


def test_nenhum_outro_cobre_a_quantidade_entao_sai_do_cd(erp):
    dv = a003(erp, cd=3949, ra=404, pi=340)
    dv.pedido(1001, "6", itens=(("a003", 500),))
    rodar(erp, dv)
    assert saida(erp, 1001, "a003") == (".cd", "cd_ultimo_recurso")
    assert pecas(erp, 1001) == {"a003.cd": "500"}


def test_nem_o_cd_cobre_e_outro_tem_a_peca_o_cd_fica_de_fora(erp):
    # "Só sai do CD quando nenhum outro armazém tiver a peça": o .ra tem (sem cobrir os 500).
    dv = a003(erp, cd=450, ra=404, pi=340)
    dv.pedido(1001, "6", itens=(("a003", 500),))
    rodar(erp, dv)
    assert saida(erp, 1001, "a003") == (".ra", "maior")


def test_nem_o_cd_cobre_e_so_ele_tem_a_peca_sai_do_cd(erp):
    dv = a003(erp, cd=450)
    dv.pedido(1001, "6", itens=(("a003", 500),))
    rodar(erp, dv)
    assert saida(erp, 1001, "a003") == (".cd", "cd_ultimo_recurso")


def test_ninguem_tem_a_peca_vale_o_maior_de_antes(erp):
    # Nenhum armazém tem a peça (nem o .cd): a escolha de antes (empate: o primeiro, o .cd).
    dv = a003(erp)
    dv.pedido(1001, "6", itens=(("a003", 1),))
    rodar(erp, dv)
    assert saida(erp, 1001, "a003") == (".cd", "cd_ultimo_recurso")


def test_o_reservado_conta_o_outro_que_ja_nao_cobre_deixa_o_cd(erp):
    dv = a003(erp, cd=3949, ra=3)
    dv.pedido(1001, "6", itens=(("a003", 2),))
    rodar(erp, dv)  # .ra 3 cobre 2: sai do .ra, sobra 1
    dv.pedido(1002, "6", itens=(("a003", 2),))
    rodar(erp, dv)  # .ra 1 não cobre 2: o .cd
    assert saida(erp, 1001, "a003") == (".ra", "maior")
    assert saida(erp, 1002, "a003") == (".cd", "cd_ultimo_recurso")
    assert (reservado(erp, "a003.ra"), reservado(erp, "a003.cd")) == (2, 2)


def test_empate_do_cd_com_outro_armazem_fica_no_outro(erp):
    # Antes o .cd ganhava o empate (o primeiro em ordem alfabética).
    dv = a003(erp, cd=7, ci=7)
    dv.pedido(1001, "6", itens=(("a003", 1),))
    rodar(erp, dv)
    assert saida(erp, 1001, "a003") == (".ci", "maior")


def test_produto_que_so_existe_no_cd_sai_do_cd(erp):
    dv = montar(erp, {"a018.cd": 6289})
    dv.pedido(1001, "6", itens=(("a018", 1),))
    rodar(erp, dv)
    assert saida(erp, 1001, "a018") == (".cd", "cd_ultimo_recurso")
    assert pecas(erp, 1001) == {"a018.cd": "1"}


def test_o_dv_nao_mudou_e_segue_na_escolha_do_maior(erp):
    # O dono só aprovou o CD: o .dv continua concorrendo pelo maior Disponível.
    dv = a003(erp, cd=3949, dv=500, ra=404)
    dv.pedido(1001, "6", itens=(("a003", 1),))
    rodar(erp, dv)
    assert saida(erp, 1001, "a003") == (".dv", "maior")


def test_flex_continua_saindo_do_armazem_da_conta_mesmo_o_cd(erp):
    dv = a003(erp, cd=3949, ra=404)
    dv.pedido(1001, "6", itens=(("a003", 1),))
    dv.pedidos[1001]["itens"][0]["armazem"] = ".cd"
    rodar(erp, dv)
    assert item(erp, 1001, "a003")["saida"] == {
        "armazem": ".cd",
        "codigo": "a003.cd",
        "regra": "pedido",
        "pedido": ".cd",
    }


# ----------------------------------------------------------------- celular (como estava)


def test_celular_continua_nunca_no_cd_nem_no_dv(erp):
    dv = montar(
        erp,
        {"dg9.cd": 100, "dg9.dv": 90, "dg9.ci": 2, "dg7.cd": 100, "dg7.dv": 9},
        celulares=("dg9.cd", "dg9.dv", "dg9.ci", "dg7.cd", "dg7.dv"),
    )
    dv.pedido(1001, "6", itens=(("dg9", 1),))
    dv.pedido(1002, "6", itens=(("dg9", 5),))  # o .ci não cobre: mesmo assim nunca o .cd
    dv.pedido(1003, "6", itens=(("dg7", 1),))
    rodar(erp, dv)
    assert saida(erp, 1001, "dg9") == (".ci", "maior")
    assert saida(erp, 1002, "dg9") == (".ci", "maior")
    lido = item(erp, 1003, "dg7")
    assert lido["resultado"] == "nao_encontrado" and ".cd" in lido["motivo"]
    assert [reservado(erp, s) for s in ("dg9.cd", "dg9.dv", "dg7.cd", "dg7.dv")] == [0, 0, 0, 0]


# ----------------------------------------------------------------- kits e pedidos com vários itens


def test_kit_sem_celular_segue_a_mesma_regra_pela_menor_peca(erp):
    saldos = {"a7.cd": 100, "a8.cd": 100, "a7.ra": 5, "a8.ra": 3}
    dv = montar(erp, saldos)
    kit(erp, "a7.cd+a8.cd", ("a7.cd", 1), ("a8.cd", 1))
    kit(erp, "a7.ra+a8.ra", ("a7.ra", 1), ("a8.ra", 1))
    dv.pedido(1001, "6", itens=(("a7+a8", 2),))  # .ra monta 3: cobre
    dv.pedido(1002, "6", itens=(("a7+a8", 4),))  # .ra monta 1 (2 já reservados): o .cd
    rodar(erp, dv)
    assert saida(erp, 1001, "a7+a8") == (".ra", "maior")
    assert pecas(erp, 1001) == {"a7.ra": "2", "a8.ra": "2"}
    assert saida(erp, 1002, "a7+a8") == (".cd", "cd_ultimo_recurso")
    assert pecas(erp, 1002) == {"a7.cd": "4", "a8.cd": "4"}


def test_pedido_sem_celular_nao_leva_o_item_para_o_cd_do_primeiro(erp):
    # O primeiro item (o principal sem celular) só existe no .cd; o segundo tem o .ra que cobre:
    # não vai para o .cd por causa do principal.
    dv = montar(erp, {"a018.cd": 6289, "a003.cd": 3949, "a003.ra": 404})
    dv.pedido(1001, "6", itens=(("a018", 1), ("a003", 1)))
    rodar(erp, dv)
    assert saida(erp, 1001, "a018") == (".cd", "cd_ultimo_recurso")
    lido = item(erp, 1001, "a003")["saida"]
    assert (lido["armazem"], lido["regra"], lido["principal"]) == (".ra", "maior", ".cd")
    assert pecas(erp, 1001) == {"a003.ra": "1", "a018.cd": "1"}
    versao = livro(erp, 1001)["versao"]
    rodar(erp, dv)
    assert livro(erp, 1001)["versao"] == versao


def test_pedido_sem_celular_os_outros_seguem_o_primeiro_fora_do_cd(erp):
    dv = montar(erp, {"a7.pi": 9, "a7.sp": 2, "a7.cd": 90, "a8.pi": 3, "a8.sp": 80, "a8.cd": 90})
    dv.pedido(1001, "6", itens=(("a7", 1), ("a8", 1)))
    rodar(erp, dv)
    assert pecas(erp, 1001) == {"a7.pi": "1", "a8.pi": "1"}
    assert saida(erp, 1001, "a8") == (".pi", "principal")


def test_celular_com_fone_o_fone_segue_o_celular(erp):
    saldos = {"dg9.ci": 9, "dg9.sp": 2, "dg9.cd": 100, "a8.ci": 5, "a8.sp": 80, "a8.cd": 300}
    dv = montar(erp, saldos, celulares=("dg9.ci", "dg9.sp", "dg9.cd"))
    dv.pedido(1001, "6", itens=(("dg9", 1), ("a8", 1)))
    rodar(erp, dv)
    assert saida(erp, 1001, "dg9") == (".ci", "maior")
    assert saida(erp, 1001, "a8") == (".ci", "principal")
    assert pecas(erp, 1001) == {"a8.ci": "1", "dg9.ci": "1"}


def test_fone_que_nao_cabe_no_celular_fica_no_outro_e_nao_no_cd(erp):
    saldos = {"dg9.ci": 9, "a8.ci": 1, "a8.sp": 80, "a8.cd": 300}
    dv = montar(erp, saldos, celulares=("dg9.ci",))
    dv.pedido(1001, "6", itens=(("dg9", 1), ("a8", 2)))
    rodar(erp, dv)
    lido = item(erp, 1001, "a8")["saida"]
    assert (lido["armazem"], lido["regra"], lido["principal"]) == (".sp", "maior", ".ci")


def test_fone_so_no_cd_fica_no_cd_ao_lado_do_celular(erp):
    saldos = {"dg9.ci": 9, "a8.ci": 0, "a8.cd": 300}
    dv = montar(erp, saldos, celulares=("dg9.ci",))
    dv.pedido(1001, "6", itens=(("dg9", 1), ("a8", 1)))
    rodar(erp, dv)
    lido = item(erp, 1001, "a8")["saida"]
    assert (lido["armazem"], lido["regra"], lido["principal"]) == (
        ".cd",
        "cd_ultimo_recurso",
        ".ci",
    )
    # A peça chega depois ao .ci: a reserva fica onde nasceu (conferida uma vez com o principal).
    entrada(erp, "a8.ci", 50)
    rodar(erp, dv)
    assert (reservado(erp, "a8.cd"), reservado(erp, "a8.ci")) == (1, 0)


def test_o_fone_segue_o_celular_que_chega_com_o_cd_no_codigo(erp):
    # Como antes: o item que segue o celular vai para onde o celular foi, mesmo o .cd (anúncio
    # antigo com o .cd no código); a regra do .cd por último é só do pedido sem celular.
    saldos = {"dg9.cd": 9, "a8.cd": 100, "a8.ci": 50}
    dv = montar(erp, saldos, celulares=("dg9.cd",))
    dv.pedido(1001, "6", itens=(("dg9.cd", 1), ("a8", 1)))
    rodar(erp, dv)
    assert saida(erp, 1001, "a8") == (".cd", "principal")
    assert pecas(erp, 1001) == {"a8.cd": "1", "dg9.cd": "1"}


def test_kit_com_celular_segue_o_celular_e_nunca_o_cd(erp):
    saldos = {"dg9.ci": 4, "dg9.cd": 100, "a8.ci": 50, "a8.cd": 100}
    dv = montar(erp, saldos)
    kit(erp, "dg9.ci+a8.ci", ("dg9.ci", 1), ("a8.ci", 1))
    kit(erp, "dg9.cd+a8.cd", ("dg9.cd", 1), ("a8.cd", 1))
    celular(erp, "dg9.ci+a8.ci", "dg9.cd+a8.cd")
    dv.pedido(1001, "6", itens=(("dg9+a8", 6),))  # o .ci monta 4: mesmo assim nunca o .cd
    dv.pedido(1002, "6", itens=(("dg9+a8", 1), ("a19", 1)))
    produto(erp, "a19.ci", 9)
    produto(erp, "a19.cd", 2598)
    rodar(erp, dv)
    assert saida(erp, 1001, "dg9+a8") == (".ci", "maior")
    assert saida(erp, 1002, "dg9+a8") == (".ci", "maior")
    assert saida(erp, 1002, "a19") == (".ci", "maior")
    assert pecas(erp, 1002) == {"a19.ci": "1", "a8.ci": "1", "dg9.ci": "1"}


# ----------------------------------------------------------------- a baixa e o que já existia


def test_a_baixa_sem_reserva_herda_a_regra_e_com_reserva_repete_a_reserva(erp):
    dv = a003(erp, cd=3949)
    dv.pedido(1001, "6", itens=(("a003", 1),))
    rodar(erp, dv)  # só o .cd tinha: reservou no .cd
    entrada(erp, "a003.ra", 404)
    itens = [{"codigo": "a003", "quantidade": 1}]
    with erp.connection() as db:
        assert bp._pecas(db, itens, 1001) == {"a003.cd": Decimal(1)}  # a da reserva
        assert bp._pecas(db, itens, 9999) == {"a003.ra": Decimal(1)}  # sem reserva: a regra
        assert bp._pecas(db, itens) == {"a003.ra": Decimal(1)}
        muitos = [{"codigo": "a003", "quantidade": 500}]
        assert bp._pecas(db, muitos) == {"a003.cd": Decimal(500)}


def test_a_reserva_que_ja_estava_no_cd_pelo_maior_nao_muda(erp):
    # O 314459 como está no ar: o livro com o a003 no .cd pela regra de antes ("maior").
    dv = a003(erp, cd=3949)
    dv.pedido(1001, "6", itens=(("a003", 1),), numero="314459")
    rodar(erp, dv)
    with erp.connection() as db:
        linha = rp._livro(db, 1001)
        linha["itens"][0]["saida"]["regra"] = "maior"
        db.execute(
            "UPDATE reserva_pedidos SET itens=? WHERE bling_id=1001", (json.dumps(linha["itens"]),)
        )
    entrada(erp, "a003.ra", 404)
    versao = livro(erp, 1001)["versao"]
    for _ in range(3):
        rodar(erp, dv)
    assert livro(erp, 1001)["versao"] == versao
    assert saida(erp, 1001, "a003") == (".cd", "maior")
    assert (reservado(erp, "a003.cd"), reservado(erp, "a003.ra")) == (1, 0)
    with erp.connection() as db:
        assert rp.saidas_do_livro(db, 1001) == {("a003", "1"): [".cd"]}
        itens = [{"codigo": "a003", "quantidade": 1}]
        assert bp._pecas(db, itens, 1001) == {"a003.cd": Decimal(1)}
    # O pedido novo do mesmo fone já sai do .ra.
    dv.pedido(1002, "6", itens=(("a003", 1),))
    rodar(erp, dv)
    assert saida(erp, 1002, "a003") == (".ra", "maior")


def test_a_reserva_viva_de_dois_itens_nao_vai_para_o_cd_do_principal(erp):
    # Livro de antes com o a003 no .ra pelo "maior" e o principal (a018) no .cd, sem a marca do
    # principal: a conferência com o principal não leva o a003 para o .cd.
    dv = montar(erp, {"a018.cd": 6289, "a003.cd": 3949, "a003.ra": 404})
    dv.pedido(1001, "6", itens=(("a018", 1), ("a003", 1)))
    rodar(erp, dv)
    with erp.connection() as db:
        linha = rp._livro(db, 1001)
        for i in linha["itens"]:
            i["saida"].pop("principal", None)
        db.execute(
            "UPDATE reserva_pedidos SET itens=? WHERE bling_id=1001", (json.dumps(linha["itens"]),)
        )
    rodar(erp, dv)
    assert saida(erp, 1001, "a003") == (".ra", "maior")
    assert (reservado(erp, "a003.ra"), reservado(erp, "a003.cd")) == (1, 0)


# ----------------------------------------------------------------- base sem o armazém no código


@pytest.fixture
def base_nova(erp):
    """A base de produção: um produto por número e o saldo no depósito do armazém."""
    for sku, fisico in {"a003.cd": 3949, "a003.ra": 404, "a003.pi": 340, "a018.cd": 6289}.items():
        produto(erp, sku, fisico)
    armazens(erp)
    ligar(erp)
    migrar(erp)
    return Davinci()


def test_na_base_nova_o_fone_sai_do_ra_e_o_cd_fica_por_ultimo(erp, base_nova):
    dv = base_nova
    dv.pedido(1001, "6", itens=(("a003", 1),), numero="314459")
    dv.pedido(1002, "6", itens=(("a003", 500),))
    dv.pedido(1003, "6", itens=(("a018", 1),))
    rodar(erp, dv)
    assert pecas(erp, 1001) == {"a003@.ra": "1"}
    assert saida(erp, 1001, "a003") == (".ra", "maior")
    assert pecas(erp, 1002) == {"a003@.cd": "500"}
    assert saida(erp, 1002, "a003") == (".cd", "cd_ultimo_recurso")
    assert pecas(erp, 1003) == {"a018@.cd": "1"}
    assert saldo(erp, "a003", ".ra") == (404, 1) and saldo(erp, "a003", ".cd") == (3949, 500)
    with erp.connection() as db:
        assert bp._pecas(db, [{"codigo": "a003", "quantidade": 1}]) == {"a003@.ra": Decimal(1)}


# ----------------------------------------------------------------- mala, eletro e z (como estava)


def test_a_mala_no_geral_segue_como_antes(erp, mala):  # noqa: F811
    # O geral da mala é a tag .cd: continua concorrendo pelo maior, como na M-1025.
    dv = mala
    transferir(erp, "z1", 1, tag=".sp")  # geral 4, .sp 1
    dv.pedido(3001, "6", itens=(("z1", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3001) == {"z1": "1"}
    assert item(erp, 3001, "z1")["saida"] == {
        "armazem": ".cd",
        "codigo": "z1",
        "regra": "maior",
        "pedido": "",
    }
    transferir(erp, "z1", 3, tag=".sp")  # geral 0 (1 reservado), .sp 4
    dv.pedido(3002, "6", itens=(("z1", 1),))
    rodar(erp, dv)
    assert pecas(erp, 3002) == {"z1@.sp": "1"}


@pytest.fixture
def mala_e_fone(erp, cena, monkeypatch):  # noqa: F811
    """A cena da mala (test_armazem_mala_m1023: z1 com 5 no geral, base nova) com o fone a003 no
    .cd (3.949) e no .ra (404) e o a018 só no .cd."""
    monkeypatch.setenv(ep.ENV, "0")
    for sku, fisico in {"a003.cd": 3949, "a003.ra": 404, "a018.cd": 6289}.items():
        produto(erp, sku, fisico)
    migrar(erp)
    for nome in ("Celular", "Acessórios", "Mala"):
        categoria(erp, nome)
    categoria(erp, "Celular", "dg9")
    categoria(erp, "Acessórios", "a7", "a003", "a018")
    categoria(erp, "Mala", "z1", "bp1")
    return cena


def test_a_mala_no_geral_como_principal_nao_leva_o_fone_ao_cd(erp, mala_e_fone):
    # Pedido sem celular: a mala z1 (o principal, no geral, que a tela mostra como .cd) e o fone
    # a003. O fone fica no .ra, que cobre: não vai ao .cd por causa da mala (antes ia).
    dv = mala_e_fone
    transferir(erp, "z1", 1, tag=".sp")  # geral 4, .sp 1: a mala escolhe o geral
    dv.pedido(3001, "6", itens=(("z1", 1), ("a003", 1)))
    rodar(erp, dv)
    assert saida(erp, 3001, "z1") == (".cd", "maior")
    lido = item(erp, 3001, "a003")["saida"]
    assert (lido["armazem"], lido["regra"], lido["principal"]) == (".ra", "maior", ".cd")
    assert pecas(erp, 3001) == {"a003@.ra": "1", "z1": "1"}


def test_a_mala_segue_o_principal_para_o_geral_do_cd_como_antes(erp, mala_e_fone):
    # O principal é o a018 (só no .cd, o último recurso). A mala, que mora no geral (a tag .cd),
    # segue o principal para o geral como antes da regra nova (M-1025).
    dv = mala_e_fone
    transferir(erp, "z1", 4, tag=".sp")  # geral 1, .sp 4: a mala sozinha escolheria o .sp
    dv.pedido(3001, "6", itens=(("a018", 1), ("z1", 1)))
    rodar(erp, dv)
    assert saida(erp, 3001, "a018") == (".cd", "cd_ultimo_recurso")
    assert item(erp, 3001, "z1")["saida"] == {
        "armazem": ".cd",
        "codigo": "z1",
        "regra": "principal",
        "pedido": "",
        "principal": ".cd",
    }
    assert pecas(erp, 3001) == {"a018@.cd": "1", "z1": "1"}
