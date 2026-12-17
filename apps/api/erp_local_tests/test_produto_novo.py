"""Estoque › Incluir › Novo produto e o armazém que abre no lançamento (M-741, 10/12/2026):
app/erp_local/produto_novo.py e o que mudou na Entrada e no Transferir (estoque_proprio.py).

A cena é a de test_sem_armazem_base.py já na base nova: dg9 em .ra (3) e .sp (8); a7 em .ra (10) e
.sp (1); o kit dg9+a7 nos dois; a mala z1, sem armazém (5).
"""

import json
from decimal import Decimal
from uuid import uuid4

import pytest
from test_sem_armazem_base import cena, lido, manda, nova, saldo, uma  # noqa: F401 — fixtures

from app.erp_local import armazem
from app.erp_local import estoque_proprio as ep
from app.erp_local import produto_novo as pn
from app.erp_local.core import ERPError

KITS = [
    {"nome": "Kit 1", "estrutura": "+a7", "texto": "+ Fone"},
    {"nome": "Kit 7", "estrutura": "+a20", "texto": "+ Óculos"},
]


def categoria(erp, nome, *skus):
    cid = nome.lower().replace(" ", "-")
    with erp.connection() as db:
        db.execute(
            "INSERT OR IGNORE INTO own_categories VALUES (?,NULL,?,'active',1,'{}','x')",
            (cid, nome),
        )
        for sku in skus:
            db.execute(
                "INSERT OR REPLACE INTO own_product_categories VALUES (?,?,1,'x')", (sku, cid)
            )


def incluir(erp, chave=None, **campos):
    corpo = {"kind": "simple", "name": "Produto " + campos["sku"], "cost_price": "10", **campos}
    return erp.command(chave or str(uuid4()), pn.COMMAND, corpo)


def recusa(feito, *args, **kwargs):
    with pytest.raises(ERPError) as erro:
        feito(*args, **kwargs)
    return erro.value.message


def entrada(erp, sku, quantidade, tipo="E"):
    return erp.command(
        str(uuid4()),
        "stock.own.post",
        {"sku": sku, "type": tipo, "quantity": quantidade, "note": None},
    )


def armazens_de(erp, sku):
    with erp.connection() as db:
        return {d: i["status"] for d, i in armazem.do_produto(db, sku).items()}


@pytest.fixture
def base(erp, nova, monkeypatch):  # noqa: F811
    monkeypatch.setenv(ep.ENV, "0")
    for nome in ("Celular", "Celular Kit", "Acessórios", "Mala", "Mala Kit"):
        categoria(erp, nome)
    categoria(erp, "Celular", "dg9")
    categoria(erp, "Acessórios", "a7")
    categoria(erp, "Mala", "z1", "bp1")
    return nova


# ----------------------------------------------------------------------- a prévia: código e Formato


def test_a_previa_le_so_o_codigo_e_o_formato(erp, base):
    assert pn.previa(erp, {"sku": " DG200 "}) == {
        "sku": "dg200",
        "kind": "simple",
        "pecas": [],
        "custo": None,
        "volta": False,
    }
    frases = {
        "dg200.ci": "Sem o armazém no fim: escreva dg200.",
        "dg200.ci+a7.ci": "Sem o armazém no fim: escreva dg200+a7.",
        "dg200.us": "O fim .us não é armazém: tire do código.",
        "dg200+a7": "A peça dg200 não existe.",
        "dg9+a99": "A peça a99 não existe.",
        "dg9": "Já existe o dg9.",
        "dg 200": "Código inválido: use letras, números, ponto, traço e +.",
    }
    for codigo, frase in frases.items():
        assert recusa(pn.previa, erp, {"sku": codigo}) == frase, codigo
    assert recusa(pn.previa, erp, {"sku": "dg200+a7", "kind": "simple"}) == pn.SO_COMPOSTO
    assert recusa(pn.previa, erp, {"sku": "b200.12.24", "kind": "simple"}) == pn.SO_COMPOSTO
    assert recusa(pn.previa, erp, {"sku": "dg200", "kind": "kit"}) == pn.SEM_PECAS
    # a peça precisa estar ativa em algum armazém
    for codigo in ("a7.ra", "a7.sp"):
        v = lido(erp, codigo)["details"]["version"]
        manda(erp, "product.update", {"sku": codigo, "version": v, "data": {"status": "inactive"}})
    assert recusa(pn.previa, erp, {"sku": "z1+a7"}) == "A peça a7 não está ativa."
    assert recusa(pn.previa, erp, {"sku": "a7"}) == "O a7 já existe, inativo: ative no cadastro."
    assert uma(erp, "SELECT 1 FROM products WHERE sku LIKE 'dg200%'") == []  # nada gravado


def test_o_composto_vem_com_as_pecas_do_codigo_e_o_custo_somado(erp, base):
    incluir(erp, sku="b200.12", cost_price="10", category="Mala")
    incluir(erp, sku="b200.24", cost_price="15.5", category="Mala")
    previa = pn.previa(erp, {"sku": "b200.12.24"})
    assert (previa["kind"], previa["custo"]) == ("kit", "25.5")
    assert [(p["sku"], p["quantidade"], p["custo"]) for p in previa["pecas"]] == [
        ("b200.12", 1, "10"),
        ("b200.24", 1, "15.5"),
    ]
    feito = incluir(erp, sku="b200.12.24", kind="kit", cost_price="1", category="Mala Kit")
    assert feito["kits"] == [] and feito["sku_abrir"] == "b200.12.24"
    kind, pecas = uma(erp, "SELECT kind,components FROM products WHERE sku='b200.12.24'")[0]
    assert kind == "kit"
    assert sorted(p["sku"] for p in json.loads(pecas)) == ["b200.12", "b200.24"]
    # o Custo do Composto é a soma, não o que veio
    assert Decimal(lido(erp, "b200.12.24")["cost_price"]) == Decimal("25.5")
    assert recusa(incluir, erp, sku="b200.12.24+a7", kind="kit", kits=KITS) == (
        "Composto não ganha kits."
    )


# ----------------------------------------------------------------------- o produto e os kits


def test_o_celular_nasce_numa_linha_sem_armazem_com_os_kits(erp, base):
    incluir(erp, sku="a20", name="Óculos", cost_price="7", category="Acessórios")
    v = lido(erp, "a7.sp")["details"]["version"]
    manda(erp, "product.update", {"sku": "a7.sp", "version": v, "data": {"cost_price": "3"}})
    corpo = {
        "sku": "DG200",
        "name": "Celular X",
        "cost_price": "100",
        "category": "Celular",
        "details": {"gtin": "", "unit": "UN"},
        "kits": KITS,
        "categoria_kit": "Celular Kit",
    }
    # a conferência inteira, sem gravar: o que a rota do DaVinci chama antes
    previa = pn.previa(erp, {**corpo, "kind": "simple", "completo": True})
    assert previa["kits"] == [
        {"nome": "Kit 1", "sku": "dg200+a7"},
        {"nome": "Kit 7", "sku": "dg200+a20"},
    ]
    assert uma(erp, "SELECT 1 FROM products WHERE sku LIKE 'dg200%'") == []
    feito = incluir(erp, "chave-1", **corpo)
    assert feito["sku"] == feito["sku_abrir"] == "dg200" and not feito["voltou"]
    assert feito["kits"] == [
        {"nome": "Kit 1", "sku": "dg200+a7"},
        {"nome": "Kit 7", "sku": "dg200+a20"},
    ]
    linhas = dict(uma(erp, "SELECT sku,kind FROM products WHERE sku LIKE 'dg200%'"))
    assert linhas == {"dg200": "simple", "dg200+a7": "kit", "dg200+a20": "kit"}
    for sku in linhas:  # nenhum armazém, nenhum saldo
        assert armazens_de(erp, sku) == {}
        assert uma(erp, "SELECT 1 FROM balances WHERE sku=? AND physical<>'0'", sku) == []
    kit7 = lido(erp, "dg200+a20")
    assert kit7["name"] == "Celular X + Óculos"
    assert Decimal(kit7["cost_price"]) == Decimal(107)  # dg200 + a20
    assert Decimal(lido(erp, "dg200+a7")["cost_price"]) == Decimal(103)
    assert sorted(p["sku"] for p in kit7["components"]) == ["a20", "dg200"]
    assert lido(erp, "dg200")["details"]["status"] == "active"
    with erp.connection() as db:
        assert pn.categoria(db, "dg200") == "Celular"
        assert pn.categoria(db, "dg200+a20") == pn.categoria(db, "dg200+a7") == "Celular Kit"
    # a mesma chave repetida: a mesma resposta, nada de novo
    de_novo = incluir(erp, "chave-1", **corpo)
    assert de_novo["replayed"] and de_novo["kits"] == feito["kits"]
    assert len(uma(erp, "SELECT 1 FROM products WHERE sku LIKE 'dg200%'")) == 3
    assert recusa(incluir, erp, **corpo) == "Já existe o dg200."


def test_um_problema_e_nada_e_criado(erp, base):
    sem_custo = {"sku": "dg201", "cost_price": "0", "category": "Celular"}
    assert recusa(incluir, erp, **sem_custo) == pn.CUSTO
    # a peça do Kit 7 (a20) não existe: nem o celular nasce
    corpo = {"sku": "dg201", "category": "Celular", "kits": KITS, "categoria_kit": "Celular Kit"}
    assert recusa(incluir, erp, **corpo) == "A peça a20 não existe."
    assert recusa(incluir, erp, sku="dg201", category="Não tem").startswith(
        "Categoria não encontrada"
    )
    inteiro = {**corpo, "name": "x", "kind": "simple", "cost_price": "9", "completo": True}
    assert recusa(pn.previa, erp, inteiro) == "A peça a20 não existe."
    assert uma(erp, "SELECT 1 FROM products WHERE sku LIKE 'dg201%'") == []
    # acessório e insumo: sem kits
    assert incluir(erp, sku="a21", category="Acessórios")["kits"] == []


# ------------------------------------------------------------- o armazém abre no lançamento


def test_a_entrada_abre_o_armazem_e_os_kits_com_as_pecas_la(erp, base):
    incluir(erp, sku="a20", category="Acessórios")
    incluir(erp, sku="dg200", category="Celular", kits=KITS, categoria_kit="Celular Kit")
    assert recusa(entrada, erp, "dg200", 1) == pn.ESCOLHA_O_ARMAZEM  # o número não diz o armazém
    feito = entrada(erp, "dg200.ci", 5)
    assert feito["abertos"] == ["dg200.ci"] and feito["texto"] == "Entrada lançada."
    assert saldo(erp, "dg200", ".ci") == (5, 0) and armazens_de(erp, "dg200") == {".ci": "active"}
    assert armazens_de(erp, "dg200+a20") == armazens_de(erp, "dg200+a7") == {}  # peças fora do .ci
    # o óculos chega ao .ci: abre junto só o kit com todas as peças lá
    assert entrada(erp, "a20.ci", 2)["abertos"] == ["a20.ci", "dg200.ci+a20.ci"]
    assert armazens_de(erp, "dg200+a20") == {".ci": "active"} and armazens_de(erp, "dg200+a7") == {}
    assert "abertos" not in entrada(erp, "dg200.ci", 1)  # já aberto: só lança
    assert saldo(erp, "dg200", ".ci") == (6, 0)
    # o produto antigo também: dg9 no .ci (o kit dg9+a7 não: o a7 não está lá)
    assert entrada(erp, "dg9.ci", 4)["abertos"] == ["dg9.ci"]
    assert saldo(erp, "dg9", ".ci") == (4, 0) and saldo(erp, "dg9", ".sp") == (8, 0)
    assert armazens_de(erp, "dg9+a7") == {".ra": "active", ".sp": "active"}
    assert {"dg9.ci", "dg200.ci", "dg200.ci+a20.ci"} <= {
        p["sku"] for p in erp.snapshot()["products"]
    }
    # o celular abre também no .cd e no .dv
    assert entrada(erp, "dg200.dv", 1)["abertos"] == ["dg200.dv"]


def test_o_que_nao_abre(erp, base):
    incluir(erp, sku="dg200", category="Celular")
    # a Saída nunca abre
    with pytest.raises(ERPError) as erro:
        entrada(erp, "dg200.sp", 1, tipo="S")
    assert erro.value.status == 404 and armazens_de(erp, "dg200") == {}
    # kit, mala e eletro
    assert recusa(entrada, erp, "dg9.ci+a7.ci", 1) == pn.KIT_SEM_ESTOQUE
    # pela Entrada a mala segue só no geral; o Transferir abre os outros armazéns (M-1023)
    assert recusa(entrada, erp, "z1.ci", 1) == pn.SO_NO_CD
    assert recusa(entrada, erp, "z1.cd", 1) == "Mala e eletro não levam o armazém: lance no z1."
    assert entrada(erp, "z1", 1)["sku"] == "z1" and saldo(erp, "z1", "geral") == (6, 0)
    assert armazens_de(erp, "z1") == {}
    # inativo em todos os armazéns: ative no cadastro
    for codigo in ("a7.ra", "a7.sp"):
        v = lido(erp, codigo)["details"]["version"]
        manda(erp, "product.update", {"sku": codigo, "version": v, "data": {"status": "inactive"}})
    assert recusa(entrada, erp, "a7.ci", 1) == "O a7 está inativo: ative no cadastro."
    assert armazens_de(erp, "a7") == {".ra": "inactive", ".sp": "inactive"}
    # o código que não existe segue "não encontrado"
    with pytest.raises(ERPError) as erro:
        entrada(erp, "nada.ci", 1)
    assert erro.value.status == 404


def test_o_armazem_excluido_conta_como_nao_aberto(erp, base):
    incluir(erp, sku="dg200", category="Celular")
    entrada(erp, "dg200.ci", 1)
    entrada(erp, "dg200.pi", 1)
    entrada(erp, "dg200.ci", 1, tipo="S")
    v = lido(erp, "dg200.ci")["details"]["version"]
    manda(erp, "product.delete", {"items": [{"sku": "dg200.ci", "version": v}]})
    assert armazens_de(erp, "dg200") == {".ci": "deleted", ".pi": "active"}
    assert entrada(erp, "dg200.ci", 3)["abertos"] == ["dg200.ci"]
    assert armazens_de(erp, "dg200")[".ci"] == "active" and saldo(erp, "dg200", ".ci") == (3, 0)


def test_o_transferir_abre_o_destino(erp, base):
    linha = {"origem": "dg9.ra", "destino": None, "quantidade": 2, "tag_destino": ".pi"}
    conferido = ep.transfer_check(erp, {"linhas": [linha]})["linhas"][0]  # sem a lista da tela
    assert (conferido["erros"], conferido["destino"], conferido["abre"]) == ([], "dg9.pi", True)
    assert ".pi" not in armazens_de(erp, "dg9")  # a conferência não abre
    feito = erp.command(
        "t1", "stock.own.transfer", {"linhas": [linha], "observacao": "", "tags": [".xx"]}
    )
    assert feito["abertos"] == ["dg9.pi"] and feito["observacao"] == "ra --> pi"
    assert saldo(erp, "dg9", ".pi") == (2, 0) and saldo(erp, "dg9", ".ra") == (1, 0)
    # a mala abre armazém (M-1023), menos na tag do geral; outro produto não é destino
    mala = {"origem": "z1", "destino": None, "quantidade": 1, "tag_destino": ".ci"}
    conferido = ep.transfer_check(erp, {"linhas": [mala]})["linhas"][0]
    assert (conferido["erros"], conferido["destino"], conferido["abre"]) == ([], "z1.ci", True)
    mala = {"origem": "z1", "destino": None, "quantidade": 1, "tag_destino": ".cd"}
    assert ep.transfer_check(erp, {"linhas": [mala]})["linhas"][0]["erros"] == [
        "Mala e eletro não levam o armazém: lance no z1."
    ]
    outro = {"origem": "dg9.ra", "destino": "a7.pi", "quantidade": 1, "tag_destino": None}
    assert ep.transfer_check(erp, {"linhas": [outro]})["linhas"][0]["erros"] == [
        "Só dá para transferir entre lotes do mesmo produto."
    ]
    sem = {"origem": "dg9.ra", "destino": "nada.pi", "quantidade": 1, "tag_destino": None}
    assert ep.transfer_check(erp, {"linhas": [sem]})["linhas"][0]["erros"] == [
        "nada.pi não existe."
    ]


# ----------------------------------------------------------------------- o excluído volta


def test_o_excluido_volta_ativo_sem_armazem_com_o_cadastro_novo(erp, base):
    incluir(erp, sku="dg300", name="Antigo", category="Celular")
    entrada(erp, "dg300.ci", 1)
    # com saldo, nem excluído ele volta
    with erp.connection() as db:
        db.execute(f"UPDATE {armazem.TABELA} SET status='deleted' WHERE sku='dg300'")  # noqa: S608
    assert recusa(incluir, erp, sku="dg300") == "O dg300 excluído ainda tem saldo."
    with erp.connection() as db:
        db.execute(f"UPDATE {armazem.TABELA} SET status='active' WHERE sku='dg300'")  # noqa: S608
    entrada(erp, "dg300.ci", 1, tipo="S")
    v = lido(erp, "dg300.ci")["details"]["version"]
    manda(erp, "product.delete", {"items": [{"sku": "dg300.ci", "version": v}]})
    assert pn.previa(erp, {"sku": "dg300"})["volta"]
    feito = incluir(erp, sku="dg300", name="Novo cadastro", cost_price="55", category="Celular")
    assert feito["voltou"] and feito["armazens_antigos"] == [{"armazem": ".ci", "origem": None}]
    assert armazens_de(erp, "dg300") == {}
    volta = lido(erp, "dg300")
    assert (volta["name"], volta["details"]["status"]) == ("Novo cadastro", "active")
    assert Decimal(volta["cost_price"]) == Decimal(55)
    assert len(uma(erp, "SELECT 1 FROM products WHERE sku='dg300'")) == 1
    # e o armazém abre de novo na Entrada
    assert entrada(erp, "dg300.ci", 2)["abertos"] == ["dg300.ci"]
