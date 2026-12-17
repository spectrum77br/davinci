"""M-1023 (17/12/2026): mala, eletro e código z abrem outro armazém pelo Transferir, e o geral
continua sendo o código sem tag (app/erp_local/produto_novo.py, armazem.py, core.py,
product_details.py, estoque_proprio.py).

O dono: "O produto pode ser transferido para qualquer estoque, independente de sua condição,
centro de custo." Exemplo aprovado: z2845 com 4 no .cd → Transferir 4 para o .sp: z2845 4 → 0 e
z2845.sp 0 → 4 (abre ao transferir), Total 4; voltar do z2845.sp escolhendo .cd devolve ao z2845.

A cena é a de test_produto_novo.py (base nova): a mala z1 com 5 no geral.
"""

from uuid import uuid4

import pytest
from test_produto_novo import armazens_de, categoria, entrada, incluir, recusa
from test_reserva_pedidos import pecas, rodar
from test_sem_armazem_base import cena, lido, manda, nova, saldo, uma  # noqa: F401 — fixtures

from app.erp_local import anuncios_flex, armazem
from app.erp_local import estoque_proprio as ep
from app.erp_local import produto_novo as pn
from app.erp_local import reserva_pedidos as rp


@pytest.fixture
def mala(erp, nova, monkeypatch):  # noqa: F811
    """A base de test_produto_novo.py: a mala z1 (5 no geral), dg9 e a7 nos armazéns."""
    monkeypatch.setenv(ep.ENV, "0")
    for nome in ("Celular", "Celular Kit", "Acessórios", "Mala", "Mala Kit"):
        categoria(erp, nome)
    categoria(erp, "Celular", "dg9")
    categoria(erp, "Acessórios", "a7")
    categoria(erp, "Mala", "z1", "bp1")
    return nova


def transferir(erp, origem, quantidade, *, tag=None, destino=None, observacao=""):
    linha = {"origem": origem, "destino": destino, "quantidade": quantidade, "tag_destino": tag}
    return erp.command(
        str(uuid4()),
        "stock.own.transfer",
        {"linhas": [linha], "observacao": observacao, "tags": [".xx"]},
    )


def conferir(erp, origem, quantidade, *, tag=None, destino=None):
    linha = {"origem": origem, "destino": destino, "quantidade": quantidade, "tag_destino": tag}
    return ep.transfer_check(erp, {"linhas": [linha]})["linhas"][0]


def codigos(erp, skus=None):
    return sorted(p["sku"] for p in erp.snapshot(skus=skus)["products"] if p["sku"][:2] == "z1")


def tag_do_cadastro(erp, **tags):
    lida = {"contas": {}, "anuncios": {}, "tags_produto": tags}
    anuncios_flex.atualizar(erp, reader=lambda: lida)


def test_a_mala_vai_para_o_sp_e_volta_para_o_geral(erp, mala):
    conferido = conferir(erp, "z1", 4, tag=".sp")
    assert (conferido["erros"], conferido["destino"], conferido["abre"]) == ([], "z1.sp", True)
    feito = transferir(erp, "z1", 4, tag=".sp")
    assert feito["abertos"] == ["z1.sp"] and feito["observacao"] == "cd --> sp"
    assert saldo(erp, "z1", "geral") == (1, 0) and saldo(erp, "z1", ".sp") == (4, 0)
    assert armazens_de(erp, "z1") == {".sp": "active"}
    # Nunca vira linha do .cd: o geral é o próprio código sem tag.
    assert uma(erp, "SELECT depot FROM produto_armazens WHERE sku='z1'") == [(".sp",)]
    # Volta: a tela manda o destino z1, sem a tag (nunca z1.cd).
    conferido = conferir(erp, "z1.sp", 4, destino="z1")
    assert (conferido["erros"], conferido["destino"]) == ([], "z1")
    feito = transferir(erp, "z1.sp", 4, destino="z1")
    assert not feito.get("abertos") and feito["observacao"] == "sp --> cd"
    assert saldo(erp, "z1", "geral") == (5, 0) and saldo(erp, "z1", ".sp") == (0, 0)
    # A tag do geral, escrita, não é um armazém.
    assert conferir(erp, "z1.sp", 1, tag=".cd")["erros"] == [
        "Mala e eletro não levam o armazém: lance no z1."
    ]
    assert armazens_de(erp, "z1") == {".sp": "active"}


def test_o_total_nao_muda_e_a_observacao_continua_a_da_pessoa(erp, mala):
    feito = transferir(erp, "z1", 2, tag=".pi", observacao="caixa 3")
    assert feito["observacao"] == "cd --> pi · caixa 3"
    total = sum(saldo(erp, "z1", d)[0] for d in ("geral", ".pi"))
    assert total == 5 and saldo(erp, "z1", ".pi") == (2, 0)


def test_o_geral_continua_aparecendo_e_onde_cada_codigo_mora(erp, mala):
    transferir(erp, "z1", 4, tag=".sp")
    v = lido(erp, "z1")["details"]["version"]  # a ficha do z1 passa a existir
    manda(erp, "product.update", {"sku": "z1", "version": v, "data": {"name": "Mala z1"}})
    with erp.connection() as db:
        assert armazem.local(db, "z1") == ("z1", "geral")
        assert armazem.local(db, "z1.sp") == ("z1", ".sp")
        assert armazem.local(db, "dg9") == ("dg9", None)  # o celular segue a escolher
        vistas = {
            r[0]: r[1:]
            for r in db.execute("SELECT sku,depot,physical FROM r_balances WHERE sku LIKE 'z1%'")
        }
        assert vistas == {"z1": ("geral", "1"), "z1.sp": ("geral", "4")}
        assert {r[0] for r in db.execute("SELECT sku FROM r_products WHERE sku LIKE 'z1%'")} == {
            "z1",
            "z1.sp",
        }
        fichas = (
            "SELECT sku,json_extract(data,'$.status') FROM r_product_details WHERE sku LIKE 'z1%'"
        )
        assert dict(db.execute(fichas).fetchall()) == {"z1": "active", "z1.sp": "active"}
    # O retrato das telas: o geral antes do armazém; pedido por código, só o pedido.
    assert codigos(erp) == ["z1", "z1.sp"]
    assert codigos(erp, ["z1"]) == ["z1"]
    assert codigos(erp, ["z1.sp"]) == ["z1.sp"]
    retrato = {p["sku"]: p for p in erp.snapshot(skus=["z1", "z1.sp"])["products"]}
    geral = next(b for b in retrato["z1"]["balances"] if b["depot"] == "geral")
    no_sp = next(b for b in retrato["z1.sp"]["balances"] if b["depot"] == "geral")
    assert (geral["physical"], no_sp["physical"]) == ("1", "4")


def test_a_entrada_sem_tag_continua_no_geral_depois_de_abrir_o_sp(erp, mala):
    """Devolução, Manutenção e Compras lançam no código sem tag; a Entrada não abre armazém."""
    assert recusa(entrada, erp, "z1.sp", 1) == pn.SO_NO_CD and armazens_de(erp, "z1") == {}
    with erp.connection() as db:
        with pytest.raises(pn.ERPError):
            ep._entry_code(db, "z1.sp")
    transferir(erp, "z1", 4, tag=".sp")
    assert entrada(erp, "z1", 2)["sku"] == "z1"
    assert saldo(erp, "z1", "geral") == (3, 0)
    entrada(erp, "z1.sp", 1)
    assert saldo(erp, "z1", ".sp") == (5, 0)
    assert recusa(entrada, erp, "z1.cd", 1) == "Mala e eletro não levam o armazém: lance no z1."
    with erp.connection() as db:
        assert ep._entry_code(db, "z1.cd") == ("z1", False)  # a Entrada do lote da Compras


def test_a_situacao_do_geral_e_a_da_ficha_e_a_do_armazem_e_dele(erp, mala):
    transferir(erp, "z1", 4, tag=".sp")
    assert lido(erp, "z1")["details"]["status"] == "active"
    v = lido(erp, "z1.sp")["details"]["version"]
    manda(erp, "product.update", {"sku": "z1.sp", "version": v, "data": {"status": "inactive"}})
    assert armazens_de(erp, "z1") == {".sp": "inactive"}
    assert lido(erp, "z1")["details"]["status"] == "active"  # a ficha não mudou
    assert lido(erp, "z1.sp")["details"]["status"] == "inactive"
    # No geral, sem dizer o armazém (não pede "Diga de qual armazém").
    v = lido(erp, "z1")["details"]["version"]
    manda(erp, "product.update", {"sku": "z1", "version": v, "data": {"status": "inactive"}})
    assert lido(erp, "z1")["details"]["status"] == "inactive"
    assert armazens_de(erp, "z1") == {".sp": "inactive"}
    v = lido(erp, "z1.sp")["details"]["version"]
    manda(erp, "product.update", {"sku": "z1.sp", "version": v, "data": {"status": "active"}})
    assert armazens_de(erp, "z1") == {".sp": "active"}
    assert lido(erp, "z1")["details"]["status"] == "inactive"
    with erp.connection() as db:
        assert pn.situacao(db, "z1") == "inactive"


def test_salvar_em_todas_as_tags_nao_deixa_a_situacao_vazia(erp, mala):
    transferir(erp, "z1", 4, tag=".sp")
    v = lido(erp, "z1")["details"]["version"]
    feito = manda(
        erp,
        "product.update",
        {
            "sku": "z1",
            "version": v,
            "data": {"status": "inactive", "name": "Mala nova"},
            "todas_as_tags": ["status", "name"],
        },
    )
    assert "z1.sp" in feito["codigos"]
    assert lido(erp, "z1")["details"]["status"] == "inactive"
    assert armazens_de(erp, "z1") == {".sp": "inactive"}  # a Situação foi junto, como no celular
    assert uma(erp, "SELECT count(*) FROM produto_armazens WHERE status IS NULL") == [(0,)]


def test_o_z_com_a_tag_do_campo_tem_o_geral_nela(erp, mala):
    """M-463: z2845 com .dv no campo Tag de envio: o geral é o .dv; o .cd é um armazém."""
    incluir(erp, sku="z2845", category="Celular")
    entrada(erp, "z2845", 4)
    tag_do_cadastro(erp, z2845=".dv")
    with erp.connection() as db:
        assert pn.fica_no_geral(db, "z2845") and pn.tag_do_geral(db, "z2845") == ".dv"
        assert pn.tag_do_geral(db, "z1") == ".cd"
    assert conferir(erp, "z2845", 1, tag=".dv")["erros"] == [
        "Mala e eletro não levam o armazém: lance no z2845."
    ]
    feito = transferir(erp, "z2845", 3, tag=".cd")
    assert feito["abertos"] == ["z2845.cd"] and feito["observacao"] == "dv --> cd"
    assert saldo(erp, "z2845", "geral") == (1, 0) and saldo(erp, "z2845", ".cd") == (3, 0)


def test_o_celular_continua_como_era(erp, mala):
    """Quem não mora no geral segue sem o código sem tag (a escolher) e com "Escolha o armazém"."""
    with erp.connection() as db:
        assert armazem.situacao(db, "dg9") == "active"
        assert pn.fica_no_geral(db, "dg9") is False
    assert recusa(entrada, erp, "dg9", 1) == pn.ESCOLHA_O_ARMAZEM
    assert "dg9" not in {p["sku"] for p in erp.snapshot()["products"]}


def test_pedido_sem_tag_reserva_no_geral(erp, mala):
    dv = mala
    transferir(erp, "z1", 1, tag=".sp")  # geral 4, .sp 1
    dv.pedido(3001, "6", itens=(("z1", 1),))
    rodar(erp, dv)
    assert saldo(erp, "z1", "geral") == (4, 1) and saldo(erp, "z1", ".sp") == (1, 0)
    assert pecas(erp, 3001) == {"z1": "1"}
    with erp.connection() as db:
        assert rp.invariante(db) == []


@pytest.mark.parametrize("categoria_", ["Mala", "Eletro portátil", " mala de bordo"])
def test_a_vista_acha_quem_mora_no_geral_pela_categoria_e_pelo_z(erp, mala, categoria_):
    incluir(erp, sku="bx9", category="Celular")
    categoria(erp, categoria_, "bx9")
    entrada(erp, "bx9", 2)
    transferir(erp, "bx9", 1, tag=".ra")
    assert codigos_de(erp, "bx9") == ["bx9", "bx9.ra"]


def codigos_de(erp, numero):
    with erp.connection() as db:
        return sorted(
            r[0] for r in db.execute("SELECT sku FROM r_products WHERE sku LIKE ?", (numero + "%",))
        )


def test_o_kit_com_peca_de_mala_fora_da_categoria_mala_nao_abre_e_segue_no_geral(erp, mala):
    """bp1+a7 sem categoria (não mora no geral), com a mala bp1: o Transferir do bp1 para o .ra não
    abre o kit lá; ele segue sem armazém, na lista, lendo a peça no geral."""
    feito = transferir(erp, "bp1", 1, tag=".ra")
    assert feito.get("abertos", ["bp1.ra"]) == ["bp1.ra"]
    assert armazens_de(erp, "bp1+a7") == {}
    with erp.connection() as db:
        vistos = {r[0] for r in db.execute("SELECT sku FROM r_products WHERE sku LIKE 'bp1%'")}
        assert vistos == {"bp1", "bp1.ra", "bp1+a7"}
        assert rp.armazens_do_item(db, "bp1+a7") == {}
    # Na categoria Mala Kit o kit abre junto (test_armazem_mala_m1025.py, kit de mala).


def test_selecao_em_massa_nao_mistura_o_geral_com_os_armazens(erp, mala):
    transferir(erp, "z1", 1, tag=".sp")
    transferir(erp, "z1", 1, tag=".pi")

    def lote(*skus):
        itens = [{"sku": s, "version": lido(erp, s)["details"]["version"]} for s in skus]
        return erp.command(str(uuid4()), "product.batch", {"items": itens, "status": "inactive"})

    for skus in (("z1", "z1.sp"), ("z1.sp", "z1.pi", "z1")):
        with pytest.raises(pn.ERPError) as erro:
            lote(*skus)
        assert erro.value.message == "Selecione o z1 e os armazéns dele em vezes separadas."
    assert armazens_de(erp, "z1") == {".pi": "active", ".sp": "active"}
    lote("z1.sp", "z1.pi")  # os armazéns juntos, como os outros produtos
    assert armazens_de(erp, "z1") == {".pi": "inactive", ".sp": "inactive"}
    assert lido(erp, "z1")["details"]["status"] == "active"
    lote("z1")  # o geral sozinho: a ficha
    assert lido(erp, "z1")["details"]["status"] == "inactive"
