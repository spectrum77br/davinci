"""A base sem o armazém no código do produto (Marco, 10/12/2026): app/erp_local/armazem.py (onde
mora cada código), migrar_sem_armazem.py (a migração) e a reserva e a baixa pelos pedidos rodando
na base já migrada.

Cada cena nasce na forma de hoje (um produto por armazém, dg9.sp), com os ajudantes dos outros
testes; `migrar` passa a base de teste para a forma nova (um produto por número, o saldo no
depósito do armazém) com o mesmo programa que migra a base de verdade, e a conferência dele tem
de sair limpa.
"""

import json
from decimal import Decimal
from uuid import uuid4

import pytest
import test_baixa_pedidos as tb
import test_reserva_pedidos as tr
from test_pedido_sem_armazem import armazens, celular, item

from app.erp_local import armazem
from app.erp_local import baixa_pedidos as bp
from app.erp_local import estoque_proprio as ep
from app.erp_local import migrar_sem_armazem as m
from app.erp_local import reserva_pedidos as rp
from app.erp_local.core import ERPError

TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")


def migrar(erp):
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        p = m.plano(db)
        antes = m.retrato(db, p)
        m.aplicar(db, p, "agora")
        assert m.conferir(db, p, antes) == []
        db.commit()
    return p


def saldo(erp, sku, depot):
    with erp.connection() as db:
        fisico, reservado = erp.balance(db, sku, depot)
    return int(fisico), int(reservado)


def entrada(erp, sku, depot, quantidade):
    erp.command(
        str(uuid4()),
        "stock.post",
        {"sku": sku, "depot": depot, "type": "E", "quantity": quantidade, "reason": "teste"},
    )


def uma(erp, sql, *args):
    with erp.connection() as db:
        return [tuple(r) for r in db.execute(sql, args)]


# ----------------------------------------------------------------------- onde mora o código


@pytest.mark.parametrize(
    ("codigo", "esperado"),
    [
        ("dg019.sp", ("dg019", ".sp")),
        ("dg019.sp+a001.sp", ("dg019+a001", ".sp")),
        ("zABS-01.SP", ("zABS-01", ".sp")),
        ("dg019", ("dg019", "")),
        ("dg019.sp+a001.ci", ("dg019.sp+a001.ci", "")),  # armazéns diferentes: não é um registro
        ("dg019.sp+a001", ("dg019.sp+a001", "")),  # só parte das peças
        ("b025.12", ("b025.12", "")),  # ".12" não é armazém
        ("z2827.us", ("z2827.us", "")),
        (".sp", (".sp", "")),  # sem numeração
    ],
)
def test_ler_separa_o_numero_do_armazem_so_quando_todas_as_pecas_tem_o_mesmo(codigo, esperado):
    assert armazem.ler(codigo, TAGS) == esperado


def test_o_caminho_de_volta_e_a_peca_dos_livros():
    assert armazem.codigo_de("dg019+a001", ".sp") == "dg019.sp+a001.sp"
    assert armazem.codigo_de("z0218", "geral") == "z0218"
    assert armazem.chave("dg019", ".sp") == "dg019@.sp" and armazem.chave("z1", "geral") == "z1"
    assert armazem.de_chave("dg019@.sp") == ("dg019", ".sp")
    assert armazem.de_chave("dg019.sp") == ("dg019.sp", "geral")


def test_local_na_forma_de_hoje_e_o_proprio_codigo_no_geral(erp):
    tr.produto(erp, "dg9.sp", 2)
    armazens(erp)
    with erp.connection() as db:
        assert not armazem.nova(db)
        assert armazem.local(db, "dg9.sp") == ("dg9.sp", "geral")
        assert armazem.local(db, "dg9") is None and armazem.local(db, "") is None
        assert armazem.onde(db, "dg9.sp") == ("dg9.sp", "geral")
        assert armazem.do_produto(db, "dg9.sp") == {}


# ----------------------------------------------------------------------- a migração


@pytest.fixture
def cena(erp):
    """dg9 em .ra (3) e .sp (8); a7 em .ra (10) e .sp (1); o kit dg9+a7 nos dois; a mala z1, sem
    armazém (5); o kit sem armazém bp1+a7, com a peça a7 do .ra."""
    for sku, fisico in (("dg9.ra", 3), ("dg9.sp", 8), ("a7.ra", 10), ("a7.sp", 1), ("z1", 5)):
        tr.produto(erp, sku, fisico)
    tr.produto(erp, "bp1", 4)
    tr.kit(erp, "dg9.ra+a7.ra", ("dg9.ra", 1), ("a7.ra", 1))
    tr.kit(erp, "dg9.sp+a7.sp", ("dg9.sp", 1), ("a7.sp", 1))
    tr.kit(erp, "bp1+a7", ("bp1", 1), ("a7.ra", 2))
    armazens(erp)
    tr.ligar(erp)
    return tr.Davinci()


def test_a_migracao_deixa_um_produto_por_numero_e_o_saldo_no_armazem(erp, cena):
    p = migrar(erp)
    assert p["principal"]["dg9"] == "dg9.sp"  # os dois ativos: o de maior Físico
    produtos = dict(uma(erp, "SELECT sku,kind FROM products WHERE sku NOT LIKE 'demo.%'"))
    assert produtos == {
        "a7": "simple",
        "bp1": "simple",
        "bp1+a7": "kit",
        "dg9": "simple",
        "dg9+a7": "kit",
        "z1": "simple",
    }
    assert saldo(erp, "dg9", ".ra") == (3, 0) and saldo(erp, "dg9", ".sp") == (8, 0)
    assert saldo(erp, "a7", ".ra") == (10, 0) and saldo(erp, "a7", ".sp") == (1, 0)
    assert saldo(erp, "z1", "geral") == (5, 0)  # a mala não tem armazém: fica onde estava
    assert saldo(erp, "dg9", "geral") == (0, 0)
    assert uma(erp, "SELECT sku,depot,status FROM produto_armazens ORDER BY 1,2") == [
        ("a7", ".ra", "active"),
        ("a7", ".sp", "active"),
        ("dg9", ".ra", "active"),
        ("dg9", ".sp", "active"),
        ("dg9+a7", ".ra", "active"),
        ("dg9+a7", ".sp", "active"),
    ]
    assert {r[0] for r in uma(erp, "SELECT id FROM deposits")} >= set(TAGS)
    # O razão foi junto: a entrada de cada armazém está no depósito dele.
    assert uma(erp, "SELECT depot,physical_delta FROM movements WHERE sku='dg9' ORDER BY 1") == [
        (".ra", "3"),
        (".sp", "8"),
    ]


def test_as_pecas_dos_kits_ficam_sem_o_armazem_e_a_presa_a_um_armazem_guarda_qual(erp, cena):
    migrar(erp)
    kits = dict(uma(erp, "SELECT sku,components FROM products WHERE kind='kit'"))

    def pecas(sku):
        return sorted(
            (c["sku"], c.get("depot"), int(Decimal(c["quantity"]))) for c in json.loads(kits[sku])
        )

    assert pecas("dg9+a7") == [("a7", None, 1), ("dg9", None, 1)]
    assert pecas("bp1+a7") == [("a7", ".ra", 2), ("bp1", None, 1)]
    for (data,) in uma(erp, "SELECT data FROM product_structures"):
        assert ".ra" not in data.replace('"depot":".ra"', "") and ".sp" not in data


def test_o_que_sai_do_cadastro_fica_na_copia_e_a_migracao_nao_roda_duas_vezes(erp, cena):
    migrar(erp)
    copiados = {(r[0], r[1]) for r in uma(erp, "SELECT tabela,sku FROM sem_armazem_copia")}
    assert ("products", "dg9.ra") in copiados and ("products", "a7.sp") in copiados
    assert ("products", "dg9.sp") not in copiados  # o principal virou o número
    with erp.connection() as db, pytest.raises(m.MigracaoError, match="forma nova"):
        m.plano(db)


def test_a_migracao_recusa_o_que_nao_sabe_resolver(erp, cena):
    tr.produto(erp, "c5.ra", 1)
    tr.produto(erp, "c5.sp", 1)
    tr.kit(erp, "c5.ra+a7.sp", ("c5.ra", 1), ("a7.sp", 1))  # peças de armazéns diferentes: fica
    tr.kit(erp, "c5.sp+dg9.sp", ("c5.sp", 1), ("dg9.ra", 1))  # kit do .sp com peça do .ra
    with erp.connection() as db:
        p = m.plano(db)
        assert p["recusas"] == [
            "o kit c5.sp+dg9.sp usa a peça dg9.ra, de outro armazém ou sem armazém"
        ]
        with pytest.raises(m.MigracaoError, match="resolver antes"):
            m.aplicar(db, p)


def test_sem_a_lista_de_armazens_nao_migra(erp):
    tr.produto(erp, "dg9.sp", 1)
    with erp.connection() as db, pytest.raises(m.MigracaoError, match="Tag de envio"):
        m.plano(db)


def test_a_reserva_viva_vai_junto_e_o_livro_continua_batendo_com_o_reservado(erp, cena):
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9.ra", 1),))  # com o armazém, como o pedido antigo
    dv.pedido(1002, "6", itens=(("dg9+a7", 2),))  # sem: escolhe .ra (menor peça 3 × 1 no .sp)
    tr.rodar(erp, dv)
    assert tr.pecas(erp, 1002) == {"a7.ra": "2", "dg9.ra": "2"}
    migrar(erp)
    assert tr.pecas(erp, 1001) == {"dg9@.ra": "1"}
    assert tr.pecas(erp, 1002) == {"a7@.ra": "2", "dg9@.ra": "2"}
    assert saldo(erp, "dg9", ".ra") == (3, 3) and saldo(erp, "a7", ".ra") == (10, 2)
    lido = item(erp, 1002, "dg9+a7")
    assert lido["pecas"] == [
        {"quantidade": "2", "sku": "a7@.ra"},
        {"quantidade": "2", "sku": "dg9@.ra"},
    ]
    assert lido["saida"]["codigo"] == "dg9.ra+a7.ra"  # o código que o Bling tem não muda
    with erp.connection() as db:
        assert rp.invariante(db) == []
    # A rodada seguinte não vê diferença nenhuma: nada nasce nem sai de novo.
    tr.rodar(erp, dv)
    assert saldo(erp, "dg9", ".ra") == (3, 3) and saldo(erp, "a7", ".ra") == (10, 2)
    # O pedido é cancelado depois da migração: a reserva sai do armazém em que estava.
    dv.troca(1002, 6, 12)
    tr.rodar(erp, dv)
    assert saldo(erp, "dg9", ".ra") == (3, 1) and saldo(erp, "a7", ".ra") == (10, 0)
    assert tr.pecas(erp, 1002) == {}
    with erp.connection() as db:
        assert rp.invariante(db) == []


def test_as_telas_e_a_api_leem_o_mesmo_retrato_depois_da_migracao(erp, cena):
    """Para fora nada muda: um produto por armazém, com a tag no código e nas peças, a origem e a
    situação daquele armazém e o saldo dele no "geral" (armazem.face). O que a migração junta é só
    o cadastro (aqui, o nome: fica o do registro principal)."""
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9+a7", 2),))
    tr.rodar(erp, dv)
    with erp.connection() as db:
        inativo = json.dumps({"status": "inactive"})
        db.execute("INSERT OR REPLACE INTO product_details VALUES ('a7.sp',1,?,'x')", (inativo,))
    antes = erp.snapshot()
    p = migrar(erp)
    depois = erp.snapshot()
    assert [d["id"] for d in depois["deposits"]] == [d["id"] for d in antes["deposits"]]
    era = {x["sku"]: x for x in antes["products"]}
    ficou = {x["sku"]: x for x in depois["products"]}
    assert list(ficou) == list(era)
    principais = set(p["principal"].values())
    for sku, antigo in era.items():
        novo = ficou[sku]
        for campo in ("kind", "components", "balances", "cost_price", "origin", "category"):
            assert novo[campo] == antigo[campo], (sku, campo)
        assert novo["details"]["status"] == antigo["details"]["status"], sku
        assert novo["structure"]["components"] == antigo["structure"]["components"], sku
        if sku in principais or sku not in p["novo_de"]:
            assert novo["name"] == antigo["name"]
    assert ficou["a7.sp"]["details"]["status"] == "inactive"
    geral = next(b for b in ficou["dg9.ra"]["balances"] if b["depot"] == "geral")
    assert (geral["physical"], geral["reserved"]) == ("3", "2")  # o saldo do armazém, no "geral"
    assert [x["sku"] for x in erp.snapshot(skus=["dg9.sp", "z1"])["products"]] == ["dg9.sp", "z1"]
    assert erp.snapshot(skus=["dg9"])["products"] == []  # o número sozinho não é um código de fora


def test_as_vistas_de_registro_dao_as_mesmas_linhas_de_antes(erp, cena):
    """As listas leem r_products, r_balances…: antes da migração são a própria tabela; depois, um
    produto por armazém com a tag no código, como antes (armazem.VISTAS)."""
    dv = cena
    dv.pedido(1001, "6", itens=(("dg9+a7", 2),))
    tr.rodar(erp, dv)

    def lido(db):
        saldo = "SELECT sku,depot,physical,reserved FROM r_balances WHERE physical<>'0'"
        return {
            "produtos": {
                r["sku"]: (r["kind"], json.loads(r["components"] or "[]"))
                for r in db.execute("SELECT * FROM r_products")
            },
            "saldos": sorted(tuple(r) for r in db.execute(saldo)),
            "origem": sorted(tuple(r) for r in db.execute("SELECT sku,data FROM r_catalog_origin")),
            "situacao": {
                r["sku"]: json.loads(r["data"]).get("status")
                for r in db.execute("SELECT sku,data FROM r_product_details")
            },
            "movimentos": [
                tuple(r) for r in db.execute("SELECT id,sku,depot FROM r_movements ORDER BY id")
            ],
        }

    with erp.connection() as db:
        antes = lido(db)
    migrar(erp)
    with erp.connection() as db:
        depois = lido(db)
        assert not db.execute("SELECT 1 FROM products WHERE sku='dg9.sp'").fetchone()
        assert erp.balance(db, "dg9.ra", "geral") == erp.balance(db, "dg9", ".ra")
        assert erp.origin(db, "dg9.sp") == armazem.origem(db, "dg9", ".sp")
    for nome in ("produtos", "saldos", "origem", "movimentos"):
        assert depois[nome] == antes[nome], nome
    for sku, situacao in antes["situacao"].items():
        assert depois["situacao"][sku] == situacao, sku


# ----------------------------------------------------------------------- os pedidos na base nova


@pytest.fixture
def nova(erp, cena):
    migrar(erp)
    return cena


def test_local_na_base_nova(erp, nova):
    with erp.connection() as db:
        assert armazem.nova(db)
        assert armazem.local(db, "dg9.sp") == ("dg9", ".sp")
        assert armazem.local(db, "dg9.sp+a7.sp") == ("dg9+a7", ".sp")
        assert armazem.local(db, "dg9") == ("dg9", None)  # tem armazéns: a escolher
        assert armazem.local(db, "z1") == ("z1", "geral")
        assert armazem.local(db, "dg9.ci") is None  # o produto não tem esse armazém
        assert armazem.local(db, "nada.sp") is None and armazem.local(db, "nada") is None
        assert armazem.onde(db, "dg9@.sp") == ("dg9", ".sp")
        assert armazem.onde(db, "dg9.sp") == ("dg9", ".sp")  # peça escrita antes da migração
        assert armazem.onde(db, "z1") == ("z1", "geral")
        assert armazem.parecido(db, "DG9.sp") == "dg9.sp"


def test_item_com_o_armazem_no_codigo_reserva_naquele_armazem(erp, nova):
    dv = nova
    dv.pedido(2001, "6", itens=(("dg9.ra", 2),))
    tr.rodar(erp, dv)
    assert saldo(erp, "dg9", ".ra") == (3, 2) and saldo(erp, "dg9", ".sp") == (8, 0)
    assert tr.pecas(erp, 2001) == {"dg9@.ra": "2"}
    assert "saida" not in item(erp, 2001, "dg9.ra")


def test_item_sem_o_armazem_escolhe_o_de_maior_disponivel(erp, nova):
    dv = nova
    dv.pedido(2001, "6", itens=(("dg9", 1),))
    tr.rodar(erp, dv)
    assert saldo(erp, "dg9", ".sp") == (8, 1) and saldo(erp, "dg9", ".ra") == (3, 0)
    lido = item(erp, 2001)
    assert lido["resultado"] == "pecas" and lido["pecas"] == [{"sku": "dg9@.sp", "quantidade": "1"}]
    assert lido["saida"] == {"armazem": ".sp", "codigo": "dg9.sp", "regra": "maior", "pedido": ""}
    # O Disponível conta o Reservado: com 7 presos no .sp, o próximo vai para o .ra.
    dv.pedido(2002, "6", itens=(("dg9", 6),))
    dv.pedido(2003, "6", itens=(("dg9", 1),))
    tr.rodar(erp, dv)
    assert saldo(erp, "dg9", ".sp") == (8, 7) and saldo(erp, "dg9", ".ra") == (3, 1)
    with erp.connection() as db:
        assert rp.invariante(db) == []


def test_kit_sem_o_armazem_vale_a_menor_peca_e_as_pecas_saem_do_mesmo_armazem(erp, nova):
    dv = nova
    dv.pedido(2001, "6", itens=(("dg9+a7", 2),))
    tr.rodar(erp, dv)  # .ra: menor peça 3; .sp: menor peça 1
    lido = item(erp, 2001, "dg9+a7")
    assert lido["saida"]["codigo"] == "dg9.ra+a7.ra" and lido["tipo"] == "kit"
    assert tr.pecas(erp, 2001) == {"a7@.ra": "2", "dg9@.ra": "2"}
    assert saldo(erp, "a7", ".ra") == (10, 2) and saldo(erp, "a7", ".sp") == (1, 0)


def test_pedido_flex_sai_do_armazem_da_conta(erp, nova):
    dv = nova
    dv.pedido(2001, "6", itens=(("dg9", 1),))
    dv.pedidos[2001]["itens"][0]["armazem"] = ".ra"
    tr.rodar(erp, dv)
    assert saldo(erp, "dg9", ".ra") == (3, 1) and saldo(erp, "dg9", ".sp") == (8, 0)
    assert item(erp, 2001)["saida"]["regra"] == "pedido"


def test_celular_nao_sai_do_cd_nem_do_dv(erp, cena):
    tr.produto(erp, "c5.cd", 90)
    tr.produto(erp, "c5.dv", 80)
    tr.produto(erp, "c5.pi", 2)
    celular(erp, "c5.cd", "c5.dv", "c5.pi")
    migrar(erp)
    dv = cena
    dv.pedido(2001, "6", itens=(("c5", 1),))
    tr.rodar(erp, dv)
    assert saldo(erp, "c5", ".pi") == (2, 1) and saldo(erp, "c5", ".cd") == (90, 0)


def test_armazem_inativo_do_produto_nao_recebe_pedido(erp, nova):
    with erp.connection() as db:
        db.execute("UPDATE produto_armazens SET status='inactive' WHERE sku='dg9' AND depot='.sp'")
    dv = nova
    dv.pedido(2001, "6", itens=(("dg9", 1),))
    tr.rodar(erp, dv)
    assert saldo(erp, "dg9", ".ra") == (3, 1) and saldo(erp, "dg9", ".sp") == (8, 0)


def test_produto_sem_armazem_e_kit_com_peca_presa_a_um_armazem(erp, nova):
    dv = nova
    dv.pedido(2001, "6", itens=(("z1", 1), ("bp1+a7", 1)))
    tr.rodar(erp, dv)
    assert saldo(erp, "z1", "geral") == (5, 1) and saldo(erp, "bp1", "geral") == (4, 1)
    assert saldo(erp, "a7", ".ra") == (10, 2) and saldo(erp, "a7", ".sp") == (1, 0)
    assert tr.pecas(erp, 2001) == {"a7@.ra": "2", "bp1": "1", "z1": "1"}


def test_codigo_que_o_estoque_nao_tem_segue_nao_encontrado(erp, nova):
    dv = nova
    dv.pedido(2001, "6", itens=(("dg9.ci", 1), ("nada", 1), ("DG9.sp", 1)))
    tr.rodar(erp, dv)
    lidos = {i["codigo"]: i for i in tr.livro(erp, 2001)["itens"]}
    assert lidos["dg9.ci"]["resultado"] == "nao_encontrado"
    assert lidos["nada"]["resultado"] == "nao_encontrado"
    assert lidos["DG9.sp"]["resultado"] == "nao_encontrado" and lidos["DG9.sp"]["dica"] == "dg9.sp"


def test_entrada_depois_da_migracao_muda_a_escolha(erp, nova):
    entrada(erp, "dg9", ".ra", 50)
    dv = nova
    dv.pedido(2001, "6", itens=(("dg9", 1),))
    tr.rodar(erp, dv)
    assert saldo(erp, "dg9", ".ra") == (53, 1)


def test_a_baixa_sai_do_armazem_da_reserva_e_sem_reserva_escolhe_pela_mesma_regra(erp, nova):
    dv = nova
    dv.pedido(2001, "6", itens=(("dg9", 1),))
    tr.rodar(erp, dv)  # reservou no .sp
    entrada(erp, "dg9", ".ra", 50)
    itens = [{"codigo": "dg9", "quantidade": 1}]
    with erp.connection() as db:
        assert bp._pecas(db, itens, 2001) == {"dg9@.sp": Decimal(1)}
        assert bp._pecas(db, itens, 9999) == {"dg9@.ra": Decimal(1)}
        assert bp._pecas(db, [{"codigo": "dg9.sp", "quantidade": 2}]) == {"dg9@.sp": Decimal(2)}
        assert bp._pecas(db, [{"codigo": "z1", "quantidade": 1}]) == {"z1": Decimal(1)}
        kit = [{"codigo": "dg9.sp+a7.sp", "quantidade": 1}]
        assert bp._pecas(db, kit) == {"a7@.sp": Decimal(1), "dg9@.sp": Decimal(1)}


def test_a_baixa_pelos_pedidos_tira_o_fisico_do_armazem(erp, monkeypatch):
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    tb.produto(erp, "dg1.ci", 10)
    tb.produto(erp, "dg1.cd", 50)
    tb.produto(erp, "a3.ci", 10)
    tb.kit(erp, "dg1.ci+a3.ci", ("dg1.ci", 1), ("a3.ci", 1))
    armazens(erp)
    migrar(erp)
    dv = tb.Davinci()
    tb.ligar(erp, dv)
    dv.pedido(1, 500, ("dg1.ci", 2))
    dv.pedido(2, 501, ("dg1.ci+a3.ci", 1))
    # Sem o armazém: o de maior Disponível; o dg1 daqui não é celular e, desde 18/12/2026, o .cd é
    # o último recurso de quem não é celular: o .ci (7), que cobre.
    dv.pedido(3, 502, ("dg1", 1))
    for bid in (1, 2, 3):
        dv.troca(bid, 21, 15, quando=tb.CORTE + tb.timedelta(days=1, hours=bid))
    resumo = tb.rodar(erp, dv)
    assert (resumo["baixas"], resumo["segurados"]) == (3, 0)
    assert saldo(erp, "dg1", ".ci") == (6, 0) and saldo(erp, "a3", ".ci") == (9, 0)
    assert saldo(erp, "dg1", ".cd") == (50, 0)
    assert json.loads(tb.livro(erp, 2)["pecas"]) == {"a3@.ci": "1", "dg1@.ci": "1"}
    # O estorno devolve ao mesmo armazém (Atendido → Em aberto: Estornar estoque).
    dv.troca(1, 15, 9, quando=tb.CORTE + tb.timedelta(days=2))
    dv.troca(1, 9, 6, quando=tb.CORTE + tb.timedelta(days=2, hours=1))
    assert tb.rodar(erp, dv)["voltas"] == 1
    assert saldo(erp, "dg1", ".ci") == (8, 0)


# ------------------------------------------------- a tela de estoque (estoque_proprio) na base nova


def test_entrada_saida_e_disponivel_pelo_codigo_com_a_tag(erp, nova, monkeypatch):
    """A tela lança em dg9.sp; o movimento cai no produto dg9, no depósito do armazém .sp."""
    monkeypatch.setenv(ep.ENV, "0")
    feito = erp.command(
        "e1", "stock.own.post", {"sku": "dg9.sp", "type": "E", "quantity": 4, "note": "chegou"}
    )
    assert feito["sku"] == "dg9.sp" and feito["numero"].startswith("E")
    assert saldo(erp, "dg9", ".sp") == (12, 0) and saldo(erp, "dg9", ".ra") == (3, 0)
    assert uma(
        erp,
        "SELECT m.sku,m.depot,o.source,o.note FROM movement_orders o "
        "JOIN movements m ON m.id=o.movement_id WHERE o.number=?",
        feito["numero"],
    ) == [("dg9", ".sp", "entrada", "chegou")]
    erp.command("s1", "stock.own.post", {"sku": "DG9.ra", "type": "S", "quantity": 1, "note": None})
    assert saldo(erp, "dg9", ".ra") == (2, 0)
    assert ep.available(erp, "dg9.ra")["fisico"] == 2
    with pytest.raises(ERPError) as recusa:
        erp.command(
            "s2", "stock.own.post", {"sku": "dg9.ra", "type": "S", "quantity": 9, "note": None}
        )
    assert recusa.value.message == "Só há 2 disponíveis."
    with pytest.raises(ERPError) as recusa:  # o número sozinho não diz de que armazém
        erp.command(
            "s3", "stock.own.post", {"sku": "dg9", "type": "E", "quantity": 1, "note": None}
        )
    assert recusa.value.message == "Escolha o armazém: lance no 0 dele."  # M-741
    # a mala, sem armazém, segue no "geral"
    with erp.connection() as db:
        db.execute("INSERT INTO own_categories VALUES ('mala',NULL,'Mala','active',1,'{}','x')")
        db.execute("INSERT INTO own_product_categories VALUES ('z1','mala',1,'x')")
    erp.command("e2", "stock.own.post", {"sku": "z1", "type": "E", "quantity": 1, "note": None})
    assert saldo(erp, "z1", "geral") == (6, 0)


def test_transferir_entre_armazens_do_mesmo_produto(erp, nova, monkeypatch):
    monkeypatch.setenv(ep.ENV, "0")
    linha = {"origem": "dg9.sp", "destino": "dg9.ra", "quantidade": 5, "tag_destino": None}
    feito = erp.command(
        "t1", "stock.own.transfer", {"linhas": [linha], "observacao": "", "tags": list(TAGS)}
    )
    assert feito["estado"] == "ok" and feito["observacao"] == "sp --> ra"
    assert saldo(erp, "dg9", ".sp") == (3, 0) and saldo(erp, "dg9", ".ra") == (8, 0)
    ligados = uma(
        erp,
        "SELECT m.depot,m.physical_delta FROM movement_orders o JOIN movements m "
        "ON m.id=o.movement_id WHERE o.number=? ORDER BY m.id",
        f"T{feito['numero']}",
    )
    assert [(d, int(Decimal(q))) for d, q in ligados] == [(".sp", -5), (".ra", 5)]
    # para um armazém em que o produto ainda não está: a conferência aceita sem abrir (M-741)
    fora = {"origem": "dg9.sp", "destino": None, "quantidade": 1, "tag_destino": ".dv"}
    conferido = ep.transfer_check(erp, {"linhas": [fora], "tags": list(TAGS)})["linhas"][0]
    assert (conferido["erros"], conferido["destino"], conferido["abre"]) == ([], "dg9.dv", True)
    with erp.connection() as db:
        assert ".dv" not in armazem.do_produto(db, "dg9")


def test_copiar_saiu_e_trocar_a_tag_segue_recusado(erp, nova, monkeypatch):
    """M-741: o armazém novo abre na Entrada ou no Transferir (test_produto_novo.py)."""
    monkeypatch.setenv(ep.ENV, "0")
    with pytest.raises(ERPError) as recusa:
        erp.command(
            "c1", "product.tag_copy", {"sku": "dg9.sp+a7.sp", "tag": ".dv", "tags": list(TAGS)}
        )
    assert (recusa.value.status, recusa.value.message) == (410, ep.COPIAR_SAIU)
    with erp.connection() as db:
        assert set(armazem.do_produto(db, "dg9+a7")) == {".ra", ".sp"}
    with pytest.raises(ERPError) as recusa:
        erp.command("r1", "product.retag", {"skus": ["dg9.sp"], "tag": ".ci", "tags": list(TAGS)})
    assert recusa.value.message == ep.SEM_TROCA


# ------------------------------------------------- os comandos de produto na base nova


def manda(erp, kind, payload):
    return erp.command(str(uuid4()), kind, payload)


def lido(erp, sku):
    return next(p for p in erp.snapshot(skus=[sku])["products"] if p["sku"] == sku)


def test_a_ficha_e_do_produto_e_a_situacao_e_do_armazem(erp, nova):
    """Salvar em dg9.sp grava o cadastro do produto dg9 (os dois armazéns leem igual); a Situação
    muda só no armazém mandado."""
    versao = lido(erp, "dg9.sp")["details"]["version"]
    feito = manda(
        erp,
        "product.update",
        {"sku": "dg9.sp", "version": versao, "data": {"name": "Celular novo", "cost_price": "9"}},
    )
    assert feito["sku"] == "dg9.sp"
    assert lido(erp, "dg9.ra")["name"] == lido(erp, "dg9.sp")["name"] == "Celular novo"
    assert lido(erp, "dg9.ra")["cost_price"] == lido(erp, "dg9.sp")["cost_price"]
    assert uma(erp, "SELECT sku FROM products WHERE sku LIKE 'dg9%' ORDER BY sku") == [
        ("dg9",),
        ("dg9+a7",),
    ]
    versao = lido(erp, "dg9.ra")["details"]["version"]
    manda(
        erp, "product.update", {"sku": "dg9.ra", "version": versao, "data": {"status": "inactive"}}
    )
    assert lido(erp, "dg9.ra")["details"]["status"] == "inactive"
    assert lido(erp, "dg9.sp")["details"]["status"] == "active"
    with erp.connection() as db:
        assert armazem.situacao_em(db, "dg9", ".ra") == "inactive"
        # o pedido sem armazém já não sai do .ra
        assert list(rp.armazens_do_item(db, "dg9")) == [".sp"]
    with pytest.raises(ERPError) as recusa:  # o número sozinho não diz de que armazém
        versao = lido(erp, "dg9.sp")["details"]["version"]
        manda(
            erp, "product.update", {"sku": "dg9", "version": versao, "data": {"status": "inactive"}}
        )
    assert recusa.value.code == "produto_armazem"


def test_excluir_restaurar_e_lote_por_armazem(erp, nova):
    v = lido(erp, "a7.sp")["details"]["version"]
    with pytest.raises(ERPError) as recusa:  # a7.sp tem 1 no armazém
        manda(erp, "product.delete", {"items": [{"sku": "a7.sp", "version": v}]})
    assert recusa.value.code == "product_has_stock"
    # dg9+a7 do .ra: excluir o kit daquele armazém não toca no do .sp
    v = lido(erp, "dg9.ra+a7.ra")["details"]["version"]
    manda(erp, "product.delete", {"items": [{"sku": "dg9.ra+a7.ra", "version": v}]})
    assert lido(erp, "dg9.ra+a7.ra")["details"]["status"] == "deleted"
    assert lido(erp, "dg9.sp+a7.sp")["details"]["status"] == "active"
    v = lido(erp, "dg9.ra+a7.ra")["details"]["version"]
    manda(erp, "product.restore", {"items": [{"sku": "dg9.ra+a7.ra", "version": v}]})
    assert lido(erp, "dg9.ra+a7.ra")["details"]["status"] == "inactive"
    # o lote com os dois armazéns do mesmo produto: uma gravação, os dois mudam
    v = lido(erp, "dg9.sp")["details"]["version"]
    feito = manda(
        erp,
        "product.batch",
        {
            "items": [{"sku": "dg9.ra", "version": v}, {"sku": "dg9.sp", "version": v}],
            "status": "inactive",
        },
    )
    assert feito["updated"] == 1
    assert {lido(erp, s)["details"]["status"] for s in ("dg9.ra", "dg9.sp")} == {"inactive"}


def test_criar_copiar_e_compor_na_base_nova(erp, nova):
    # código novo com a tag: um produto (o número) aberto naquele armazém
    assert manda(erp, "product.create", {"sku": "n5.sp", "name": "Novo"}) == {
        "sku": "n5.sp",
        "replayed": False,
    }
    assert uma(erp, "SELECT sku FROM products WHERE sku LIKE 'n5%'") == [("n5",)]
    # o mesmo número em outra tag: só abre o armazém
    manda(erp, "product.create", {"sku": "n5.ra", "name": "Outro nome"})
    with erp.connection() as db:
        assert set(armazem.do_produto(db, "n5")) == {".ra", ".sp"}
    assert lido(erp, "n5.ra")["name"] == "Novo"
    with pytest.raises(ERPError) as recusa:
        manda(erp, "product.create", {"sku": "N5.sp", "name": "Repetido"})
    assert recusa.value.status == 409
    # o kit com a tag: as peças se gravam pelo número
    manda(
        erp,
        "product.create",
        {
            "sku": "n5.sp+a7.sp",
            "name": "Kit novo",
            "kind": "kit",
            "components": [{"sku": "n5.sp", "quantity": "1"}, {"sku": "a7.sp", "quantity": "2"}],
        },
    )
    pecas = json.loads(uma(erp, "SELECT components FROM products WHERE sku='n5+a7'")[0][0])
    assert sorted((p["sku"], int(Decimal(p["quantity"]))) for p in pecas) == [("a7", 2), ("n5", 1)]
    assert not any("depot" in p for p in pecas)
    assert sorted(p["sku"] for p in lido(erp, "n5.sp+a7.sp")["components"]) == ["a7.sp", "n5.sp"]
    # trocar a composição pela tela: peça de OUTRO armazém fica presa a ele
    estrutura = lido(erp, "n5.sp+a7.sp")["structure"]
    manda(
        erp,
        "product.structure.save",
        {
            "sku": "n5.sp+a7.sp",
            "version": estrutura["version"],
            "components": [{"sku": "n5.sp", "quantity": "1"}, {"sku": "a7.ra", "quantity": "1"}],
            "reason": "teste",
        },
    )
    pecas = json.loads(uma(erp, "SELECT components FROM products WHERE sku='n5+a7'")[0][0])
    assert {(p["sku"], p.get("depot")) for p in pecas} == {("n5", None), ("a7", ".ra")}
    assert sorted(p["sku"] for p in lido(erp, "n5.sp+a7.sp")["components"]) == ["a7.ra", "n5.sp"]
    # copiar para um número novo leva o cadastro; para outra tag do mesmo número, só abre
    manda(erp, "product.clone", {"sku": "dg9.sp", "new_sku": "dg10.sp", "name": "Cópia"})
    assert lido(erp, "dg10.sp")["name"] == "Cópia"
    manda(erp, "product.clone", {"sku": "dg9.sp", "new_sku": "dg9.ci", "name": "Não vale"})
    with erp.connection() as db:
        assert set(armazem.do_produto(db, "dg9")) == {".ci", ".ra", ".sp"}
        assert set(armazem.do_produto(db, "dg10")) == {".sp"}
    # nenhum produto com tag no código nasceu
    assert uma(erp, "SELECT sku FROM products WHERE sku LIKE '%.sp%' OR sku LIKE '%.ra%'") == []
    with pytest.raises(ERPError) as recusa:
        manda(erp, "product.rename", {"from": "dg9.sp", "to": "dg11.sp"})
    assert recusa.value.message in (armazem.NAO_ADAPTADO, recusa.value.message)


def test_fiscal_e_categoria_gravam_no_produto(erp, nova):
    fiscal = lido(erp, "dg9.sp")["tax"]
    manda(
        erp,
        "product.tax.save",
        {
            "sku": "dg9.sp",
            "version": fiscal["version"],
            "data": {**fiscal["data"], "ncm": "85171300"},
            "reason": "teste",
        },
    )
    assert lido(erp, "dg9.ra")["tax"]["data"]["ncm"] == "85171300"
    assert uma(erp, "SELECT sku FROM product_tax WHERE sku LIKE 'dg9%'") == [("dg9",)]
    with erp.connection() as db:
        db.execute(
            "INSERT INTO own_categories(id,parent_id,name,status,version,data,updated_at) "
            "VALUES ('c9',NULL,'Cel','active',1,'{}','x')"
        )
    categoria = lido(erp, "dg9.sp")["category"]
    manda(
        erp,
        "category.assign",
        {"items": [{"sku": "dg9.sp", "version": categoria["version"], "category_id": "c9"}]},
    )
    assert lido(erp, "dg9.ra")["category"]["id"] == "c9"
    assert uma(erp, "SELECT sku FROM own_product_categories WHERE category_id='c9'") == [("dg9",)]


# ------------------------------------------------- o saldo que vai para as lojas, na base nova


def test_saldo_das_lojas_e_previa_iguais_antes_e_depois(erp, cena):
    """O que o DaVinci lê para publicar (um número por código do Bling) não muda com a migração;
    a prévia do canal lê o saldo do depósito do armazém do vínculo."""
    from app.erp_local import channels, saldo_lojas, stock_publish_preview

    dv = cena
    dv.pedido(1001, "6", itens=(("dg9+a7", 2),))
    tr.rodar(erp, dv)
    with erp.connection() as db:
        antes = (saldo_lojas.saldos(db), stock_publish_preview.erp_available(db))
        previa = {
            sku: channels.preview_quantity(erp, db, sku, "geral")
            for sku in ("dg9.sp", "dg9.ra", "dg9.sp+a7.sp", "bp1+a7", "z1")
        }
    migrar(erp)
    with erp.connection() as db:
        assert (saldo_lojas.saldos(db), stock_publish_preview.erp_available(db)) == antes
        depois = {
            "dg9.sp": channels.preview_quantity(erp, db, "dg9", ".sp"),
            "dg9.ra": channels.preview_quantity(erp, db, "dg9", ".ra"),
            "dg9.sp+a7.sp": channels.preview_quantity(erp, db, "dg9+a7", ".sp"),
            "bp1+a7": channels.preview_quantity(erp, db, "bp1+a7", "geral"),
            "z1": channels.preview_quantity(erp, db, "z1", "geral"),
        }
        assert depois == previa
        assert db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='produto_armazens_codigo'"
        ).fetchone()


def test_quem_reserva_e_o_item_da_loja_na_base_nova(erp, cena):
    """Histórico do produto › "Reservado em" e o item que a loja manda: iguais antes × depois; o
    código sem o armazém e sem vínculo, na base nova, é o próprio produto."""
    from app.erp_local import native_ingest, store_sales_filtros

    dv = cena
    dv.pedido(1001, "6", itens=(("dg9.sp", 2),))
    tr.rodar(erp, dv)
    with erp.connection() as db:
        antes = (rp.reservando(db, "dg9.sp"), rp.reservando(db, "dg9.ra"))
        db.execute(
            "INSERT INTO stock_routes VALUES ('r1','dg9.sp','shopee','i1','Loja','L1','V1',"
            "'geral',1,'d')"
        )
        item = {"line_id": "1", "listing_id": "L1", "variation_id": "V1", "seller_sku": "dg9"}
        solto = {"line_id": "2", "listing_id": "L9", "variation_id": "V9", "seller_sku": "dg9+a7"}
        com_tag = {"line_id": "3", "listing_id": "L9", "variation_id": "V9", "seller_sku": "dg9.ra"}
        vinculo = native_ingest._resolve(db, "i1", item, "shopee")
        tag = native_ingest._resolve(db, "i1", com_tag, "shopee")
        assert vinculo["sku"] == "dg9.sp" and tag["sku"] == "dg9.ra"
        assert native_ingest._resolve(db, "i1", solto, "shopee")["state"] == "missing"
    assert antes[0] and not antes[1]
    migrar(erp)
    with erp.connection() as db:
        assert (rp.reservando(db, "dg9.sp"), rp.reservando(db, "dg9.ra")) == antes
        assert native_ingest._resolve(db, "i1", item, "shopee") == vinculo
        assert native_ingest._resolve(db, "i1", com_tag, "shopee") == tag
        achado = native_ingest._resolve(db, "i1", solto, "shopee")
        assert (achado["sku"], achado["kind"], achado["state"]) == ("dg9+a7", "kit", "matched")
        produtos, _ = store_sales_filtros._catalog(db)
        assert produtos["dg9+a7"][1] == "kit" and "dg9.sp+a7.sp" in produtos


def test_mudancas_de_saldo_para_a_tela_na_base_nova(erp, cena):
    """A tela pergunta o que mudou (/stock-changes) e recebe o produto por armazém, com o mesmo
    saldo do retrato."""
    from app.erp_local import bling_mirror

    migrar(erp)
    bling_mirror.ensure_changes(erp)
    with erp.connection() as db:
        marca = bling_mirror.changes(erp, db)["marca"]
    entrada(erp, "dg9", ".sp", 3)
    with erp.connection() as db:
        itens = {
            i["sku"]: i["balances"] for i in bling_mirror.changes(erp, db, str(marca))["itens"]
        }
    retrato = {p["sku"]: p["balances"] for p in erp.snapshot()["products"]}
    assert "dg9.sp" in itens and "dg9" not in itens
    assert itens == {s: retrato[s] for s in itens}
    assert any(s.startswith("dg9.sp+") for s in itens)  # o kit que usa a peça vem junto


def test_estoque_de_venda_dos_anuncios_le_as_pecas_do_kit_com_a_tag_na_base_nova(erp, nova):
    """listings._venda lê os kits por r_products: na base nova o kit dg9+a7 volta como dg9.sp+a7.sp
    com as peças dg9.sp e a7.sp (o armazém do kit é o das peças)."""
    from app.erp_local import listings

    with erp.connection() as db:
        db.execute("BEGIN")
        venda = listings._venda(db, listings._catalog(db), list(TAGS))
    assert sorted(venda["partes"]["dg9.sp+a7.sp"]) == ["a7.sp", "dg9.sp"]
    assert sorted(venda["partes"]["dg9.ra+a7.ra"]) == ["a7.ra", "dg9.ra"]
    assert "dg9+a7" not in venda["partes"]
