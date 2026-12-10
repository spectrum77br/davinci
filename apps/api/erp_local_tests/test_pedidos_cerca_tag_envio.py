"""10/12/2026 (Eduardo: o pessoal do Controle de Estoque passa a trabalhar na tela Pedidos, "eles so
vao ver os processos deles"): a cerca da lista é a coluna Tag de envio que a pessoa vê.

- com a Tag de envio no item, valem os armazéns dela (quem tem mala ou eletro vê também o ".cd");
- sem ela (z salvado sem tag, código que a reserva ainda não pôs num armazém), a tag do código
  de hoje;
- o pedido dividido entre armazéns aparece para os dois lados (a etiqueta continua exigindo todos).
"""

# ruff: noqa: F811 - fixtures imported from the shared sales suite

import json

from test_store_sales_lista import VORTAN, base, cold, lista, mirror, numbers, sale  # noqa: F401

from app.erp_local import reserva_pedidos, store_sales_filtros

LOJA = "261210CERCATAG"
NUMERO = "313700"


def pedido(erp, itens):
    sale(erp, "shopee", VORTAN, LOJA, "READY_TO_SHIP", list(itens))
    mirror(erp, LOJA, NUMERO, "6", [(c, str(q)) for c, q in itens])


def reservar(erp, escolhas):
    """escolhas = [(código do item, registro escolhido, armazém)]."""
    itens = [
        {
            "codigo": codigo,
            "quantidade": "1",
            "resultado": "pecas",
            "saida": {"armazem": armazem, "codigo": registro, "regra": "maior", "pedido": ""},
        }
        for codigo, registro, armazem in escolhas
    ]
    with erp.connection() as db:
        db.executescript(reserva_pedidos.SCHEMA)
        db.execute(
            "INSERT OR REPLACE INTO reserva_pedidos"
            "(bling_id,numero,estado,versao,itens,atualizado_em) VALUES (7,?,'viva',1,?,?)",
            (NUMERO, json.dumps(itens), "2026-12-10T18:00:00+00:00"),
        )


def ve(erp, *tags):
    return LOJA in numbers(lista(erp, {"cerca": {"tags": list(tags)}}))


def tags_da_coluna(erp):
    linha = next(s for s in lista(erp)["items"] if s["number"] == LOJA)
    return [i["tag"] for i in linha["itens"]]


def test_pedido_dividido_aparece_para_os_dois_armazens_e_so_para_eles(base):
    pedido(base, (("dg090", 1), ("dg091", 1)))
    reservar(base, [("dg090", "dg090.pi", ".pi"), ("dg091", "dg091.sp", ".sp")])
    assert tags_da_coluna(base) == [".pi", ".sp"]
    assert ve(base, "pi") and ve(base, "sp")
    assert not ve(base, "ci") and not ve(base, "us") and not ve(base, "mala")


def test_a_coluna_vence_a_tag_do_codigo(base):
    # a006 é da mala pela lista de exceções do código; a reserva mandou sair do .sp: é do .sp.
    pedido(base, (("a006", 1),))
    reservar(base, [("a006", "a006.sp", ".sp")])
    assert tags_da_coluna(base) == [".sp"]
    assert ve(base, "sp")
    assert not ve(base, "mala", "eletro")


def test_o_cd_e_de_quem_tem_o_cd_a_mala_so_ve_a_mala_dele(base):
    # Revisão de 10/12: a película no .cd é do .cd; quem é só da mala ou só do eletro não a vê.
    pedido(base, (("a003", 1),))
    reservar(base, [("a003", "a003.cd", ".cd")])
    assert tags_da_coluna(base) == [".cd"]
    assert ve(base, "cd")
    assert not ve(base, "mala") and not ve(base, "eletro")
    assert not ve(base, "sp") and not ve(base, "us")


def test_a_mala_no_cd_e_da_mala_e_do_cd(base):
    # b045 (mala sem tag) que a reserva pôs no .cd: a mala vê (é da família dela) e o .cd também.
    pedido(base, (("b045", 1),))
    reservar(base, [("b045", "b045.cd", ".cd")])
    assert tags_da_coluna(base) == [".cd"]
    assert ve(base, "mala") and ve(base, "cd")
    assert not ve(base, "eletro") and not ve(base, "sp")


def test_codigo_com_tag_da_lista_de_excecao_segue_a_lista(base):
    # dg001.us sai pelo .sa (lista de exceção do sku_tags), como no Controle de Estoque.
    pedido(base, (("dg001.us", 1),))
    assert ve(base, "sa")
    assert not ve(base, "us")


def test_anuncio_com_codigo_errado_quem_decide_e_a_copia_do_sistema(base):
    # Revisão de 10/12: a venda diz dg020.sp, a cópia do Bling tem dg019.ci (anúncio com o código
    # errado): quem despacha é o .ci, como antes.
    sale(base, "shopee", VORTAN, LOJA, "READY_TO_SHIP", [("dg020.sp", 1)])
    mirror(base, LOJA, NUMERO, "6", [("dg019.ci", "1")])
    assert ve(base, "ci")
    assert not ve(base, "sp")


def test_sem_tag_na_coluna_vale_a_tag_do_codigo(base):
    # O z salvado sem tag não tem armazém na coluna: vai para os usados, como no Controle.
    pedido(base, (("z2837", 1),))
    assert tags_da_coluna(base) == [""]
    assert ve(base, "us")
    assert not ve(base, "sp") and not ve(base, "cd")


def test_sem_escolha_da_reserva_o_codigo_comum_fica_fora(base):
    pedido(base, (("dg090", 1),))
    assert tags_da_coluna(base) == [""]
    assert not any(ve(base, t) for t in ("ci", "pi", "ra", "sa", "sp", "us", "cd", "mala"))
    # o administrador (sem cerca) vê
    assert LOJA in numbers(lista(base))


def test_a_cerca_vale_na_busca_na_contagem_e_no_excel(base):
    pedido(base, (("dg090", 1), ("dg091", 1)))
    reservar(base, [("dg090", "dg090.pi", ".pi"), ("dg091", "dg091.sp", ".sp")])
    for tags, dentro in ((["pi"], 1), (["sp"], 1), (["ci"], 0)):
        resposta = lista(base, {"q": NUMERO, "cerca": {"tags": tags}})
        assert resposta["total"] == dentro
        with base.connection() as db:
            vistos = store_sales_filtros.filtered(db, {"cerca": {"tags": tags}})
        assert (LOJA in {r["number"] for r in vistos}) == bool(dentro)


def test_correcao_que_o_sistema_tem_conta_e_a_que_so_a_tela_tem_nao(base):
    """Simulação de 10/12 na produção (261209D225CKD9): o acessório trocado para outro armazém na
    cópia do Bling (a003.ra → a003.ci) é item do pedido no sistema; quem é do .ci continua vendo,
    como no Controle de Estoque. Item que só a tela tem não alarga (test_store_sales_lista)."""
    sale(base, "shopee", VORTAN, LOJA, "READY_TO_SHIP", [("dg102.ra+a003.ra", 1)])
    mirror(base, LOJA, NUMERO, "6", [("dg102.ra", "1"), ("a003.ci", "1")])
    corrigido = [
        {"sku": "dg102.ra", "name": "Capa", "quantity": "1"},
        {"sku": "a003.ci", "name": "Película", "quantity": "1"},
    ]
    with base.connection() as db:
        db.execute(
            "INSERT INTO bling_mirror_order_display VALUES (?,?)", (LOJA, json.dumps(corrigido))
        )
    assert ve(base, "ra") and ve(base, "ci")
    assert not ve(base, "sp") and not ve(base, "pi")
    # Só na tela (a cópia não tem o a003.ci): o .ci não entra.
    mirror(base, LOJA, NUMERO, "6", [("dg102.ra", "1"), ("a003.ra", "1")])
    assert ve(base, "ra") and not ve(base, "ci")


def test_armazens_da_pessoa():
    assert store_sales_filtros._armazens_da_pessoa({"sp"}) == {"sp"}
    assert store_sales_filtros._armazens_da_pessoa({"mala", "eletro", "cd"}) == {"cd"}
    assert store_sales_filtros._armazens_da_pessoa({"eletro"}) == set()
    assert store_sales_filtros._armazens_da_pessoa({"fake", "insumos"}) == set()
    assert store_sales_filtros._lots_do_item({"tag": ".ci .sp"}) == {"ci", "sp"}
    assert store_sales_filtros._lots_do_item({"tag": ""}) == set()
