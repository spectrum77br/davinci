"""10/12/2026, Marco: o item chega sem o armazém no código e a reserva escolhe de onde ele sai.
A tela Pedidos mostra o armazém escolhido na Tag de envio e a equipe dele enxerga o pedido.
"""

# ruff: noqa: F811 - fixtures imported from the shared sales suite

import json

from test_store_sales_excel import sheet_of
from test_store_sales_lista import VORTAN, base, cold, lista, mirror, numbers, sale  # noqa: F401

from app.erp_local import reserva_pedidos, store_sales_excel

LOJA = "261210SEMARMAZEM"


def pedido(erp, itens=(("dg090+a001", 1),)):
    sale(erp, "shopee", VORTAN, LOJA, "READY_TO_SHIP", list(itens))
    mirror(erp, LOJA, "313692", "6", [(c, str(q)) for c, q in itens])


def reservar(erp, registro="dg090.pi+a001.pi", armazem=".pi", codigo="dg090+a001"):
    saida = {"armazem": armazem, "codigo": registro, "regra": "maior", "pedido": ""}
    item = {"codigo": codigo, "quantidade": "1", "resultado": "pecas", "saida": saida}
    with erp.connection() as db:
        db.executescript(reserva_pedidos.SCHEMA)
        db.execute(
            "INSERT OR REPLACE INTO reserva_pedidos"
            "(bling_id,numero,estado,versao,itens,atualizado_em) VALUES (1,'313692','viva',1,?,?)",
            (json.dumps([item]), "2026-12-10T13:00:00+00:00"),
        )


def a_linha(erp, body=None):
    return next(s for s in lista(erp, body)["items"] if s["number"] == LOJA)


def test_sem_reserva_o_item_sem_armazem_fica_sem_tag_e_fora_da_cerca(base):
    pedido(base)
    item = a_linha(base)["itens"][0]
    assert (item["sku"], item["tag"], item["kit"]) == ("dg090+a001", "", False)
    assert LOJA not in numbers(lista(base, {"cerca": {"tags": ["pi"]}}))


def test_com_a_reserva_a_tag_de_envio_e_o_armazem_escolhido(base):
    pedido(base)
    assert a_linha(base)["itens"][0]["tag"] == ""  # a lista já montada, antes da reserva
    reservar(base)
    item = a_linha(base)["itens"][0]
    assert (item["sku"], item["tag"], item["kit"]) == ("dg090+a001", ".pi", True)
    assert item["registro"] == "dg090.pi+a001.pi"
    assert sorted(p["sku"] for p in item["componentes"]) == ["a001.pi", "dg090.pi"]
    # os filtros: a tag e a busca pelo código como veio e pelo registro
    assert LOJA in numbers(lista(base, {"tags": [".pi"]}))
    assert LOJA not in numbers(lista(base, {"tags": ["sem"]}))
    assert LOJA in numbers(lista(base, {"q": "dg090+a001"}))
    assert LOJA in numbers(lista(base, {"q": "dg090.pi+a001.pi"}))


def test_a_equipe_do_armazem_escolhido_enxerga_o_pedido_e_as_outras_nao(base):
    pedido(base)
    reservar(base)
    assert LOJA in numbers(lista(base, {"cerca": {"tags": ["pi"]}}))
    assert LOJA not in numbers(lista(base, {"cerca": {"tags": ["sp"]}}))
    assert a_linha(base, {"cerca": {"tags": ["pi"]}})["itens"][0]["tag"] == ".pi"


def test_a_reserva_que_muda_de_armazem_muda_a_linha(base):
    pedido(base)
    reservar(base)
    assert a_linha(base)["itens"][0]["tag"] == ".pi"
    reservar(base, "dg090.sp+a001.sp", ".sp")
    assert a_linha(base)["itens"][0]["tag"] == ".sp"
    assert LOJA in numbers(lista(base, {"cerca": {"tags": ["sp"]}}))
    assert LOJA not in numbers(lista(base, {"cerca": {"tags": ["pi"]}}))


def test_saldo_por_pedido_na_grade_e_no_excel_preserva_o_codigo_vendido(base):
    pedido(base, (("dg090", 1),))
    sem_reserva = "261210SEGUNDO"
    sale(base, "shopee", VORTAN, sem_reserva, "READY_TO_SHIP", [("dg090", 1)])
    mirror(base, sem_reserva, "313693", "6", [("dg090", "1")])
    with base.connection() as db:
        db.execute("INSERT INTO products VALUES ('dg090','Cadastro original','simple','[]')")
        db.execute("INSERT INTO balances VALUES ('dg090','geral','90','10')")
        db.execute("INSERT INTO balances VALUES ('dg090.pi','geral','11','3')")
    reservar(base, "dg090.pi", ".pi", "dg090")

    def conferir(saldo_escolhido):
        esperados = {LOJA: saldo_escolhido, sem_reserva: 80}
        pedidos = {p["number"]: p["itens"] for p in lista(base)["items"]}
        with base.connection() as db:
            arquivo, _ = store_sales_excel.workbook(db, {"colunas": ["sku", "estoque"]})
        linhas = {numero: (sku, saldo) for numero, sku, saldo in sheet_of(arquivo)[1:]}
        for numero, saldo in esperados.items():
            [item] = pedidos[numero]
            assert item["sku"] == "dg090"
            assert item["estoque"] == (None if saldo is None else str(saldo))
            assert linhas[numero] == ("dg090", "—" if saldo is None else saldo)

    conferir(8)
    with base.connection() as db:
        db.execute("UPDATE balances SET physical='3' WHERE sku='dg090.pi'")
    conferir(0)
    reservar(base, "dg090.sp", ".sp", "dg090")
    conferir(None)  # o saldo de outro registro não substitui o do armazém escolhido.


def test_o_item_que_chega_com_o_armazem_fica_como_sempre(base):
    linha = next(s for s in lista(base)["items"] if s["number"] == "261130KQCTTCRB")
    item = linha["itens"][0]
    assert (item["sku"], item["tag"]) == ("dg090.pi+a001.pi", ".pi")
    assert "registro" not in item
    assert linha["registros"] == []
