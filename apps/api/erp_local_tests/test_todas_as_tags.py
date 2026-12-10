"""M-355 (03/12/2026): o que se salva no cadastro do produto vale para todas as tags dele.

product.update com `todas_as_tags` (os campos mexidos) grava o código aberto como sempre e, na mesma
transação, só esses campos nos outros códigos do número (dg054.ci → dg054.sp); a Categoria
(bulk-category) com `todas_as_tags: true`, também. Sem eles, tudo como antes. As tags são as que o
robô do ERP leu do DaVinci (tags_envio.py), nunca uma lista mandada na chamada."""

import json
from decimal import Decimal

import pytest
from test_anuncios import load, product
from test_bulk_catalog import CATEGORY, add_category, category_of
from test_consulta import LOCAL, app_client
from test_core import run

from app.erp_local import (
    catalog_follow,
    categories,
    listings,
    price_table,
    product_details,
    tags_envio,
)
from app.erp_local.core import ERPError, LocalERP, dumps

TAGS = [".cd", ".ci", ".pi", ".ra", ".SP "]
CODES = ("dg054.ci", "dg054.sp", "dg054.ra", "DG054.PI", "dg055.ci", "dg054.us", "b025.12", "b025")


def produto(erp, sku, **data):
    run(erp, "product.create", {"sku": sku, "name": "Produto " + sku, "price": "10"})
    if data:
        salvar(erp, sku, data)


def versao(erp, sku):
    with erp.connection() as db:
        return product_details.details(db, sku)["version"]


def salvar(erp, sku, data, campos=None, **extra):
    payload = {"sku": sku, "version": versao(erp, sku), "data": data, **extra}
    if campos is not None:
        payload["todas_as_tags"] = campos
    return run(erp, "product.update", payload)


def retrato(erp):
    """Tudo o que um salvamento pode mudar, de todos os produtos, e o rastro dele."""
    tables = (
        "products",
        "product_pricing",
        "product_details",
        "product_details_history",
        "product_price_history",
        "own_product_categories",
        "events",
        "stock_intents",
    )
    with erp.connection() as db:
        db.execute(price_table.SCHEMA)
        db.execute(catalog_follow.OWN_FIELDS)
        return {
            t: [tuple(r) for r in db.execute(f"SELECT * FROM {t} ORDER BY rowid")]  # noqa: S608
            for t in (*tables, "cost_changes", "catalog_own_fields")
        }


def campos(erp, sku):
    p = next(p for p in erp.snapshot()["products"] if p["sku"] == sku)
    return {"name": p["name"], "cost_price": p["cost_price"], **p["details"]}


@pytest.fixture
def base(tmp_path):
    erp = LocalERP(tmp_path / "tags.sqlite3")
    run(erp, "depot.create", {"id": "geral", "name": "Geral"})
    for sku in CODES:
        produto(erp, sku)
    tags_envio.atualizar(erp, lambda _sql: TAGS)
    return erp


def test_sem_a_lista_ou_com_ela_vazia_e_igual_a_hoje(base):
    with base.connection() as db:
        db.execute("DROP TABLE envio_tags")  # nem as tags são lidas
    for extra in ({}, {"todas_as_tags": []}):
        antes = {s: versao(base, s) for s in CODES}
        payload = {"sku": "dg054.ci", "version": antes["dg054.ci"], "data": {"name": "Só ele"}}
        assert run(base, "product.update", {**payload, **extra}) == {
            "sku": "dg054.ci",
            "version": antes["dg054.ci"] + 1,
            "external_writes": False,
            "replayed": False,
        }
        assert {s: versao(base, s) for s in CODES} == {
            **antes,
            "dg054.ci": antes["dg054.ci"] + 1,
        }
    assert campos(base, "dg054.sp")["name"] == "Produto dg054.sp"


def test_exemplo_do_pedido_o_nome_vai_e_o_custo_de_cada_um_fica(base):
    salvar(base, "dg054.ci", {"cost_price": "100"})
    salvar(base, "dg054.sp", {"cost_price": "120"})
    feito = salvar(
        base, "dg054.ci", {"name": "Celular X", "cost_price": "100", "status": "active"}, ["name"]
    )
    assert feito["codigos"] == ["DG054.PI", "dg054.ci", "dg054.ra", "dg054.sp"]
    assert feito["sku"] == "dg054.ci" and feito["external_writes"] is False
    for sku in feito["codigos"]:
        assert campos(base, sku)["name"] == "Celular X"
    assert campos(base, "dg054.ci")["cost_price"] == "100.0000"
    assert campos(base, "dg054.sp")["cost_price"] == "120.0000"
    assert campos(base, "dg054.ra")["cost_price"] == "0.0000"
    for sku in ("dg055.ci", "dg054.us", "b025.12", "b025"):  # outro número, ou fim fora da lista
        assert campos(base, sku)["name"] == "Produto " + sku


@pytest.mark.parametrize(
    "campo,valor,gravado",
    [
        ("name", "Nome novo", "Nome novo"),
        ("status", "inactive", "inactive"),
        ("cost_price", "9.9", "9.9000"),
        ("length_cm", "17", "17.000"),
        ("width_cm", "9.5", "9.500"),
        ("height_cm", "5", "5.000"),
        ("gross_weight_kg", "0.6", "0.600"),
        ("short_description_html", "<p>Curta</p>", "<p>Curta</p>"),
    ],
)
def test_cada_campo_vai_sozinho(base, campo, valor, gravado):
    antes = campos(base, "dg054.sp")
    todos = {
        "name": "Outro",
        "status": "active",
        "cost_price": "1",
        "length_cm": "1",
        "width_cm": "1",
        "height_cm": "1",
        "gross_weight_kg": "1",
        "short_description_html": "<p>Outra</p>",
        "unit": "CX",
        campo: valor,
    }
    salvar(base, "dg054.ci", todos, [campo])
    assert campos(base, "dg054.ci")["unit"] == "CX"
    assert campos(base, "dg054.sp") == {**antes, campo: gravado, "version": antes["version"] + 1}
    assert set(todos) - {"unit"} == product_details.TODAS_AS_TAGS


def test_campo_apagado_apaga_em_todas_e_campo_que_nao_veio_nao_muda_ninguem(base):
    for sku in ("dg054.ci", "dg054.sp"):
        salvar(base, sku, {"length_cm": "17", "cost_price": "50"})
    salvar(base, "dg054.ci", {"length_cm": None}, ["length_cm", "cost_price"])
    assert campos(base, "dg054.sp")["length_cm"] is None
    assert campos(base, "dg054.sp")["cost_price"] == "50.0000"


@pytest.mark.parametrize(
    "lista",
    [["brand"], ["name", "structure"], ["Nome"], ["price"], [1], [["name"]], "name", {"name": 1}],
)
def test_outro_nome_de_campo_recusa_e_nada_e_gravado(base, lista):
    antes = retrato(base)
    with pytest.raises(ERPError, match="Campos do produto não reconhecidos"):
        salvar(base, "dg054.ci", {"name": "X", "brand": "Y"}, lista)
    assert retrato(base) == antes


def test_so_muda_quem_muda_com_versao_e_historico_de_cada_codigo(base):
    salvar(base, "dg054.ra", {"name": "Igual"})
    feito = salvar(base, "dg054.ci", {"name": "Igual", "cost_price": "7"}, ["name"])
    assert "dg054.ra" not in feito["codigos"]  # já tinha o nome: nem versão nova
    assert versao(base, "dg054.ra") == 1
    with base.connection() as db:
        historia = product_details.history(db, "dg054.sp")
        chave = db.execute("SELECT max(seq),operation_key FROM events").fetchone()[1]
        linhas = db.execute(
            "SELECT sku,version FROM product_details_history WHERE operation_key=? ORDER BY sku",
            (chave,),
        ).fetchall()
        assert [r["version"] for r in historia] == [1]
        assert [tuple(r) for r in linhas] == [("DG054.PI", 1), ("dg054.ci", 1), ("dg054.sp", 1)]
        # O que a pessoa mudou aqui deixa de seguir a origem, em cada código.
        assert catalog_follow.kept(db, "dg054.sp", "name")
        assert not catalog_follow.kept(db, "dg054.sp", "cost")


def test_custo_e_situacao_com_os_efeitos_de_hoje_em_cada_codigo(base):
    for sku in ("dg054.ci", "dg054.sp"):
        salvar(base, sku, {"cost_price": "100"})
        run(
            base,
            "stock.post",
            {"sku": sku, "depot": "geral", "type": "E", "quantity": "3", "reason": "x"},
        )
    salvar(base, "dg054.ci", {"cost_price": "110"}, ["cost_price"])
    with base.connection() as db:
        mudancas = price_table.cost_changes(db)
        # Situação: cada código refaz a prévia do estoque dos anúncios dele.
        db.execute(
            "INSERT INTO stock_routes VALUES ('r1','dg054.sp','ml','loja','Loja','1',NULL,"
            "'geral',1,'x')"
        )
    assert sorted((m["sku"], m["result"]) for m in mudancas if m["quantity"] != "0") == [
        ("dg054.ci", "30.00"),
        ("dg054.sp", "30.00"),
    ]
    salvar(base, "dg054.ci", {"status": "inactive"}, ["status"])
    assert campos(base, "dg054.sp")["status"] == "inactive"
    with base.connection() as db:
        intents = db.execute("SELECT route_id,quantity FROM stock_intents").fetchall()
        assert [tuple(r) for r in intents] == [("r1", "0")]


def test_inativo_entra_e_excluido_nao(base):
    salvar(base, "dg054.sp", {"status": "inactive"})
    run(base, "product.delete", {"items": [{"sku": "dg054.ra", "version": 0}]})
    antes = campos(base, "dg054.ra")
    feito = salvar(base, "dg054.ci", {"name": "Novo nome"}, ["name"])
    assert feito["codigos"] == ["DG054.PI", "dg054.ci", "dg054.sp"]
    assert campos(base, "dg054.sp")["status"] == "inactive"
    assert campos(base, "dg054.ra") == antes
    # Ativar vale para todas. M-686 itens 2 e 6 (10/12/2026): ativar um inativo completa os
    # armazéns do número, e o excluído com o mesmo nome (sem saldo) volta.
    feito = salvar(base, "dg054.ci", {"status": "active"}, ["status"])
    assert campos(base, "dg054.sp")["status"] == "active"
    assert campos(base, "dg054.ra")["status"] == "active"
    assert feito["armazens"]["reaproveitados"] == ["dg054.ra"]


def excluir_na_origem(erp, sku, antes="A"):
    """O produto veio da origem e lá foi excluído: aqui fica "Inativo" (catalog.follow.status)."""
    origem = {"sellable": antes == "A", "source_status": antes, "stock_state": "known"}
    with erp.connection() as db:
        db.execute("INSERT INTO catalog_origin VALUES (?,?)", (sku, dumps(origem)))
    if antes == "A":
        pedido = {"sku": sku, "status": "inactive", "source_status": "E"}
        run(erp, "catalog.follow.status", pedido)


def sem_novo(codigos):
    """Sem o .cd que o ativar criou (M-686 item 2: ativar completa os armazéns do número)."""
    return [c for c in codigos if c.lower() != "dg054.cd"]


@pytest.mark.parametrize("com_copia", [False, True])
def test_excluido_na_origem_fica_fora_mesmo_aparecendo_como_inativo(base, com_copia):
    excluir_na_origem(base, "dg054.ra")
    if com_copia:  # já era inativo quando foi excluído: só a cópia do DaVinci sabe
        excluir_na_origem(base, "DG054.PI", antes="I")
        copia = [("dg054.ci", "A"), ("dg054.sp", "I"), ("dg054.ra", "E"), ("dg054.pi", "E")]
        load(base, products=[product(sku, sku, letra) for sku, letra in copia])
    fora = ["DG054.PI", "dg054.ra"] if com_copia else ["dg054.ra"]
    antes = {s: campos(base, s) for s in fora}
    assert {c["status"] for c in antes.values()} == {"inactive"}
    for campo, valor in (("status", "inactive"), ("status", "active"), ("name", "Novo")):
        feito = salvar(base, "dg054.ci", {campo: valor}, [campo])
        assert sem_novo(feito["codigos"]) == [
            s for s in ("DG054.PI", "dg054.ci", "dg054.ra", "dg054.sp") if s not in fora
        ]
    assert {s: campos(base, s) for s in fora} == antes
    add_category(base, "Celular")
    pedido = {"skus": ["dg054.ci"], "category": "Celular", "todas_as_tags": True}
    assert categories.bulk_assign(base, pedido)["codigos"] == feito["codigos"]
    if com_copia:  # a soma (M-359) conta o que a lista mostra: o inativo entra
        with base.connection() as db:
            visto = {
                "stock": dict.fromkeys((s.casefold() for s in (*CODES, "dg054.cd")), 1),
                "copy_products": listings._copy(db)["products"],
                "catalog": listings._catalog(db),
                "built": {"rows": []},
            }
            soma = listings._number_view(visto, tags_envio.lidas(db))["estoque"]["dg054"]
        assert soma == len(feito["codigos"]) + len(fora)


def test_tag_nova_ou_reativada_aqui_entra_mesmo_com_um_excluido_de_mesmo_codigo(base):
    """Copiar produto cria aqui um código que existiu e foi excluído na origem; ele é do produto,
    ativo ou depois de inativado. O mesmo vale para o excluído que uma pessoa reativou aqui."""
    excluir_na_origem(base, "dg054.ra")
    load(base, products=[product(sku, sku, "E") for sku in ("dg054.sp", "dg054.ra")])
    salvar(base, "dg054.ra", {"status": "active"})
    todos = ["DG054.PI", "dg054.ci", "dg054.ra", "dg054.sp"]
    for situacao in ("inactive", "active"):
        feito = salvar(base, "dg054.ci", {"status": situacao}, ["status"])
        assert {campos(base, s)["status"] for s in todos} == {situacao}
        assert sem_novo(feito["codigos"]) == todos


def test_kit_o_campo_vai_e_as_pecas_ficam_so_no_aberto(base):
    for tag in ("ci", "sp"):
        run(
            base,
            "product.create",
            {
                "kind": "kit",
                "sku": f"dg054.{tag}+dg055.ci",
                "name": "Kit",
                "components": [{"sku": f"dg054.{tag}", "quantity": "1"}],
            },
        )
    salvar(
        base,
        "dg054.ci+dg055.ci",
        {"name": "Kit novo"},
        ["name"],
        structure={
            "version": 1,
            "components": [{"sku": "dg054.ci", "quantity": "2"}],
            "reason": "teste",
        },
    )
    kits = {p["sku"]: p for p in base.snapshot()["products"] if p["kind"] == "kit"}
    assert kits["dg054.ci+dg055.ci"]["name"] == kits["dg054.sp+dg055.ci"]["name"] == "Kit novo"
    assert [c["quantity"] for c in kits["dg054.ci+dg055.ci"]["components"]] == ["2.000"]
    assert kits["dg054.sp+dg055.ci"]["components"] == [{"sku": "dg054.sp", "quantity": "1.000"}]
    assert campos(base, "dg054.ci")["name"] == "Produto dg054.ci"  # o simples é outro número


def test_codigo_sem_tag_da_lista_grava_so_ele(base):
    for sku in ("b025.12", "dg054.us"):
        assert salvar(base, sku, {"name": "Novo " + sku}, ["name"])["codigos"] == [sku]
    assert campos(base, "b025")["name"] == "Produto b025"


def test_a_recusa_do_aberto_e_a_de_hoje_e_nada_e_gravado(base):
    salvar(base, "dg054.ci", {"name": "V1"})
    antes = retrato(base)
    payload = {"sku": "dg054.ci", "version": 0, "data": {"name": "V2"}, "todas_as_tags": ["name"]}
    with pytest.raises(ERPError) as velha:
        run(base, "product.update", payload)
    assert velha.value.code == "product_conflict" and velha.value.status == 409
    assert velha.value.message == "O produto mudou. Atualize antes de salvar."
    with pytest.raises(ERPError) as vazio:
        salvar(base, "dg054.ci", {"name": " "}, ["name"])
    assert vazio.value.message == "Preencha nome (até 120 caracteres)."
    assert retrato(base) == antes


def test_outro_codigo_recusado_diz_qual_e_desfaz_tudo_ate_o_custo_mudado(base):
    """O custo do primeiro código já gravado não pode ficar: antes, guardar a mudança de custo
    fechava a transação no meio (executescript)."""
    for sku in ("dg054.ci", "dg054.ra"):
        salvar(base, sku, {"cost_price": "100"})
    with base.connection() as db:
        ruim = {**product_details.empty(), "gtin": "123"}
        db.execute(
            "INSERT INTO product_details VALUES ('dg054.sp',1,?,?)", (dumps(ruim), base.now())
        )
    antes = retrato(base)
    with pytest.raises(ERPError) as recusa:
        salvar(base, "dg054.ci", {"name": "X", "cost_price": "110"}, ["name", "cost_price"])
    assert recusa.value.code == "product_gtin"
    assert recusa.value.message.startswith("dg054.sp: GTIN inválido.")
    assert retrato(base) == antes


def test_nome_comprido_de_outro_codigo_nao_impede_o_campo_mexido(base):
    """A origem traz nomes de até 300 letras e o comando aceita 120; aqui o Nome não foi mexido."""
    with base.connection() as db:
        db.execute("UPDATE products SET name=? WHERE sku='dg054.sp'", ("N" * 200 + " ",))
    salvar(base, "dg054.ci", {"cost_price": "5"}, ["cost_price"])
    assert campos(base, "dg054.sp")["cost_price"] == "5.0000"
    assert campos(base, "dg054.sp")["name"] == "N" * 200 + " "


@pytest.mark.parametrize(
    "nomes", [None, [], ["", " "], ["sp", "4"], [f".t{n}" for n in range(201)]]
)
def test_tags_nao_lidas_recusam_so_com_a_lista(base, nomes):
    with base.connection() as db:
        db.execute("DELETE FROM envio_tags")
    if nomes is not None:
        tags_envio.atualizar(base, lambda _sql: nomes)
    antes = retrato(base)
    with pytest.raises(ERPError) as recusa:
        salvar(base, "dg054.ci", {"name": "X"}, ["name"])
    assert recusa.value.message == "Não deu para ler as tags de envio."
    assert recusa.value.status == 409 and retrato(base) == antes
    assert salvar(base, "dg054.ci", {"name": "X"})["version"] == 1


def test_a_lista_vem_so_do_robo_e_uma_tag_inventada_nao_junta_produtos(base):
    with pytest.raises(ERPError, match="Informe produto, versão e dados"):
        salvar(base, "dg054.ci", {"name": "X"}, ["name"], tags_envio=".ci,4.ci")
    # Um nome sem ponto cadastrado por engano não tira o fim da numeração.
    tags_envio.atualizar(base, lambda _sql: [*TAGS, "4.ci", "5.ci"])
    feito = salvar(base, "dg054.ci", {"name": "X"}, ["name"])
    assert "dg055.ci" not in feito["codigos"]


def test_o_robo_guarda_a_ultima_lista_lida_e_nunca_para(base):
    with base.connection() as db:
        assert tags_envio.lidas(db) == (".cd", ".ci", ".pi", ".ra", ".sp")
        lida_em = db.execute("SELECT lida_em FROM envio_tags").fetchone()[0]

    def fora(_sql):
        raise OSError("postgres")

    tags_envio.atualizar(base, fora)
    tags_envio.atualizar(base, lambda _sql: None)
    tags_envio.atualizar(base, lambda _sql: TAGS)  # igual: não regrava
    with base.connection() as db:
        assert db.execute("SELECT lida_em FROM envio_tags").fetchone()[0] == lida_em
    tags_envio.atualizar(base, lambda _sql: [".sa"])
    with base.connection() as db:
        assert tags_envio.lidas(db) == (".sa",)


def test_o_mesmo_envio_repetido_responde_igual_sem_gravar_de_novo(base):
    payload = {"sku": "dg054.ci", "version": 0, "data": {"name": "Y"}, "todas_as_tags": ["name"]}
    primeiro = run(base, "product.update", payload, "chave")
    antes = retrato(base)
    segundo = run(base, "product.update", payload, "chave")
    assert segundo == {**primeiro, "replayed": True} and retrato(base) == antes


# ---- Categoria (grava sozinha e é do código): bulk-category


def test_categoria_sem_o_pedido_e_igual_a_hoje(base):
    add_category(base, "Celular")
    for extra in ({}, {"todas_as_tags": False}):
        base.command("limpa" + str(len(extra)), "category.save", {"data": {"name": f"C{extra}"}})
        feito = categories.bulk_assign(
            base, {"skus": ["dg054.ci"], "category": f"C{extra}", **extra}
        )
        assert feito == {
            "changed": 1,
            "skipped": [],
            "message": "Categoria alterada em 1 produto",
        }
    assert category_of(base, "dg054.sp") is None
    for ruim in (None, 1, "true", ["name"]):
        with pytest.raises(ERPError, match="Informe os produtos e a categoria"):
            categories.bulk_assign(
                base, {"skus": ["dg054.ci"], "category": "Celular", "todas_as_tags": ruim}
            )


def test_categoria_em_todas_as_tags(base):
    add_category(base, "Celular")
    run(base, "product.delete", {"items": [{"sku": "dg054.ra", "version": 0}]})
    pedido = {"skus": ["dg054.ci"], "category": "Celular", "todas_as_tags": True}
    feito = categories.bulk_assign(base, pedido, "dono@x.com")
    assert feito == {
        "changed": 3,
        "skipped": [],
        "message": "Categoria alterada em 3 produtos",
        "codigos": ["DG054.PI", "dg054.ci", "dg054.sp"],
    }
    assert category_of(base, "dg054.sp") == category_of(base, "DG054.PI") == "Celular"
    assert category_of(base, "dg054.ra") is None and category_of(base, "dg055.ci") is None
    with base.connection() as db:
        quem = db.execute("SELECT sku,actor FROM own_product_category_history ORDER BY sku")
        assert [tuple(r) for r in quem] == [(s, "dono@x.com") for s in feito["codigos"]]
    # O aberto já estava nela: a recusa é a de hoje e os outros acompanham.
    categories.bulk_assign(base, {"skus": ["dg054.sp"], "category": add_outra(base)})
    feito = categories.bulk_assign(base, pedido)
    assert feito["skipped"] == [{"sku": "dg054.ci", "reason": "Já está nesta categoria."}]
    assert feito["codigos"] == ["dg054.sp"] and category_of(base, "dg054.sp") == "Celular"
    # Excluído ou inexistente: a resposta de hoje, e nada mais é gravado.
    for sku in ("dg054.ra", "nao.existe"):
        assert categories.bulk_assign(base, {**pedido, "skus": [sku]})["codigos"] == []


def add_outra(erp):
    add_category(erp, "Outra")
    return "Outra"


def test_categoria_recusada_em_outro_codigo_ou_sem_tags_nao_grava_nada(base):
    identifier = add_category(base, "Antiga")
    categories.bulk_assign(base, {"skus": ["dg054.ci"], "category": "Antiga"})
    inativa = {"name": "Antiga", "status": "inactive"}
    run(base, "category.save", {"id": identifier, "version": 1, "data": inativa})
    pedido = {"skus": ["dg054.ci"], "category": "Antiga", "todas_as_tags": True}
    antes = retrato(base)
    with pytest.raises(ERPError) as recusa:
        categories.bulk_assign(base, pedido)
    assert recusa.value.message == (
        "DG054.PI, dg054.ra, dg054.sp: Categoria ou categoria superior inativa."
    )
    with base.connection() as db:
        db.execute("DELETE FROM envio_tags")
    with pytest.raises(ERPError, match="Não deu para ler as tags de envio"):
        categories.bulk_assign(base, pedido)
    assert retrato(base) == antes


def test_pelas_rotas_da_tela(tmp_path):
    with app_client(tmp_path) as c:
        erp = c.app.state.erp
        for sku in ("dg054.ci", "dg054.sp"):
            produto(erp, sku)
        add_category(erp, "Celular")
        tags_envio.atualizar(erp, lambda _sql: json.loads(dumps(TAGS)))
        resposta = c.post(
            "/api/erp-local/commands",
            headers=LOCAL,
            json={
                "operation_key": "k1",
                "kind": "product.update",
                "payload": {
                    "sku": "dg054.ci",
                    "version": 0,
                    "data": {"name": "Pela rota", "gross_weight_kg": "0.5"},
                    "todas_as_tags": ["name", "gross_weight_kg"],
                },
            },
        )
        assert resposta.status_code == 200, resposta.text
        assert resposta.json()["codigos"] == ["dg054.ci", "dg054.sp"]
        assert Decimal(campos(erp, "dg054.sp")["gross_weight_kg"]) == Decimal("0.5")
        resposta = c.post(
            CATEGORY,
            headers=LOCAL,
            json={"skus": ["dg054.sp"], "category": "celular", "todas_as_tags": True},
        )
        assert resposta.json()["codigos"] == ["dg054.ci", "dg054.sp"], resposta.text
