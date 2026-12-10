"""M-739 (10/12/2026): as duas leituras que o Fechar lote da Compras faz no Estoque —
estoque_proprio.entries_noted (as Entradas com a observação do lote) e entries_check (se a
Entrada de cada produto + armazém entra, e com que código). Nenhuma das duas grava.

A cena é a de test_sem_armazem_base.py: dg9 em .ra (3) e .sp (8); a7 em .ra (10) e .sp (1); o kit
dg9+a7 nos dois; a mala z1, sem armazém (5).
"""

from uuid import uuid4

import pytest
from test_produto_novo import base, categoria, incluir  # noqa: F401 — fixtures
from test_sem_armazem_base import cena, nova, saldo  # noqa: F401 — fixtures

from app.erp_local import estoque_proprio as ep
from app.erp_local.core import ERPError


def entrada(erp, sku, quantidade, observacao, chave=None):
    return erp.command(
        chave or f"estoque:{uuid4()}",
        "stock.own.post",
        {"sku": sku, "type": "E", "quantity": quantidade, "note": observacao},
    )


def lidas(erp, observacao):
    return [
        (e["numero"], e["sku"], e["armazem"], e["codigo"], e["quantidade"], e["observacao"])
        for e in ep.entries_noted(erp, observacao)["entradas"]
    ]


def test_as_entradas_com_a_observacao_do_lote(erp, base):  # noqa: F811
    assert ep.entries_noted(erp, "Lote AG001") == {"entradas": []}  # nenhuma Entrada ainda
    a = entrada(erp, "dg9.sp", 60, "Lote AG001")["numero"]
    b = entrada(erp, "dg9.ra", 80, "Lote AG001 conferido")["numero"]
    c = entrada(erp, "z1", 4, "Lote AG001", chave="estoque:lote-x-y-.cd")["numero"]
    entrada(erp, "dg9.sp", 1, "Lote AG0011")  # outro lote
    entrada(erp, "dg9.sp", 1, "lote AG001")  # outra escrita
    entrada(erp, "dg9.sp", 1, None)
    erp.command(
        f"estoque:{uuid4()}",
        "stock.own.post",
        {"sku": "dg9.sp", "type": "S", "quantity": 2, "note": "Lote AG001"},
    )  # a Saída não conta
    assert lidas(erp, " Lote AG001 ") == [
        (a, "dg9", ".sp", "dg9.sp", 60, "Lote AG001"),
        (b, "dg9", ".ra", "dg9.ra", 80, "Lote AG001 conferido"),
        (c, "z1", "", "z1", 4, "Lote AG001"),
    ]
    chaves = [e["chave"] for e in ep.entries_noted(erp, "Lote AG001")["entradas"]]
    assert chaves[2] == "estoque:lote-x-y-.cd" and chaves[0].startswith("estoque:")
    for vazio in ("", "   ", None, "x" * 201):
        with pytest.raises(ERPError):
            ep.entries_noted(erp, vazio)


def test_a_entrada_de_antes_da_base_nova_tambem_e_lida(erp, cena, monkeypatch):  # noqa: F811
    """Base ainda com o armazém no código: a Entrada fica como dg9.sp."""
    monkeypatch.setenv(ep.ENV, "0")
    numero = entrada(erp, "dg9.sp", 60, "Lote AG001")["numero"]
    assert lidas(erp, "Lote AG001") == [(numero, "dg9.sp", "", "dg9.sp", 60, "Lote AG001")]


def test_a_conferencia_diz_se_entra_com_que_codigo_e_nao_grava(erp, base):  # noqa: F811
    incluir(erp, sku="dg200", category="Celular")
    antes = (saldo(erp, "dg9", ".sp"), saldo(erp, "z1", "geral"))
    pedido = ["dg9.sp", "dg9.ci", "dg200.sp", "z1.cd", "z1.sp", "z1", "dg9.sp+a7.sp", "nada.sp"]
    linhas = {x["codigo"]: x for x in ep.entries_check(erp, {"codigos": pedido})["linhas"]}
    assert [x["codigo"] for x in ep.entries_check(erp, {"codigos": pedido})["linhas"]] == pedido
    ok = {k: (v["lancar"], v["abre"]) for k, v in linhas.items() if not v["erro"]}
    assert ok == {
        "dg9.sp": ("dg9.sp", False),  # já tem o armazém
        "dg9.ci": ("dg9.ci", True),  # abre ao lançar
        "dg200.sp": ("dg200.sp", True),  # produto novo, ainda sem armazém
        "z1.cd": ("z1", False),  # a mala no .cd entra no número, sem armazém
        "z1": ("z1", False),
    }
    erros = {k: v["erro"] for k, v in linhas.items() if v["erro"]}
    assert erros == {
        "z1.sp": "Mala e eletro ficam no .cd.",
        "dg9.sp+a7.sp": "dg9.sp+a7.sp não tem estoque próprio: lance nas peças.",
        "nada.sp": "Produto não encontrado: nada.sp.",
    }
    # nada foi gravado nem aberto
    assert (saldo(erp, "dg9", ".sp"), saldo(erp, "z1", "geral")) == antes
    with erp.connection() as db:
        abertos = db.execute("SELECT depot FROM produto_armazens WHERE sku='dg200'").fetchall()
    assert abertos == []
    for ruim in (None, {}, {"codigos": "dg9.sp"}, {"codigos": ["x"] * 5001}):
        with pytest.raises(ERPError):
            ep.entries_check(erp, ruim)
