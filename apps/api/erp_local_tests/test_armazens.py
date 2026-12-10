"""M-686 (servidor) e M-688/M-689 (carga), 10/12/2026: todo produto e todo kit em todos os
armazéns de Cadastros › Tag de envio (saldo 0, nunca o principal); a carga simula, grava e
desfaz."""

import json
from decimal import Decimal

import pytest
from test_bulk_catalog import add_category
from test_core import run

from app.erp_local import armazens, armazens_carga, categories, product_details, tags_envio
from app.erp_local.core import ERPError, LocalERP

TAGS = [".cd", ".ci", ".dv", ".pi", ".ra", ".sp"]


def leitor(tags, campos=None):
    def ler(sql):
        return dict(campos or {}) if sql == armazens.CAMPOS_SQL else list(tags)

    return ler


def ficha(erp, sku):
    with erp.connection() as db:
        return product_details.details(db, sku)


def versao(erp, sku):
    return ficha(erp, sku)["version"]


def vivos(erp):
    with erp.connection() as db:
        skus = [r[0] for r in db.execute("SELECT sku FROM products")]
        return {s for s in skus if product_details.details(db, s)["status"] != "deleted"}


def categoria(erp, sku, cat_id):
    with erp.connection() as db:
        v = categories.document_snapshot(db, sku)["version"]
    return run(
        erp, "category.assign", {"items": [{"sku": sku, "version": v, "category_id": cat_id}]}
    )


def produto(erp, sku, cat=None, **extra):
    run(erp, "product.create", {"sku": sku, "name": "Produto " + sku, **extra})
    if cat:
        categoria(erp, sku, cat)


def kit(erp, sku, pecas, cat=None):
    comps = [{"sku": p, "quantity": "1"} for p in pecas]
    produto(erp, sku, cat, kind="kit", components=comps)


def situacao(erp, sku, status):
    return run(
        erp,
        "product.update",
        {"sku": sku, "version": versao(erp, sku), "data": {"status": status}},
    )


def saldo(erp, sku):
    with erp.connection() as db:
        return [
            tuple(r)
            for r in db.execute(
                "SELECT depot,physical,reserved FROM balances WHERE sku=? ORDER BY depot", (sku,)
            )
        ]


def lista(erp, tags=TAGS, campos=None):
    tags_envio.atualizar(erp, leitor(tags, campos))
    tags_envio.retomar(erp, esperar=True)


@pytest.fixture
def erp(tmp_path):
    e = LocalERP(tmp_path / "armazens.sqlite3")
    run(e, "depot.create", {"id": "geral", "name": "Geral"})
    return e


@pytest.fixture
def cats(erp):
    return {
        n: add_category(erp, n) for n in ("Celular", "Celular Kit", "Mala", "Eletro", "Acessórios")
    }


# --------------------------------------------------------------- a leitura (gêmea da tela)


def test_ler_e_o_numero_ler_da_tela():
    casos = json.load(open(__file__.rsplit("/", 1)[0] + "/tag_envio_casos.json"))
    for c in casos["casos"]:
        lido = armazens.ler(c["codigo"], c["categoria"], casos["tags"], c["gravadas"])
        assert (lido.tag or None, lido.escrita) == (c["tag"], c["escrita"]), c


def test_nome_no_armazem_peca_por_peca():
    assert armazens.nome_no_armazem("dg117.sp+a020.sp", ".cd", TAGS) == "dg117.cd+a020.cd"
    assert armazens.nome_no_armazem("bp003+a019+a020", ".ci", TAGS) == "bp003.ci+a019.ci+a020.ci"
    assert armazens.nome_no_armazem("a009.kit10.cd", ".ci", TAGS) == "a009.kit10.ci"
    assert armazens.escrito("zABS-01.sp", TAGS) + ".ci" == "zABS-01.ci"
    assert armazens.escrito("z2817.mala.ci", TAGS) == "z2817.mala"


# --------------------------------------------------------------- M-686


def test_sem_a_lista_nada_muda(erp):
    produto(erp, "dg200.sp")
    assert vivos(erp) == {"dg200.sp"}


def test_produto_novo_nasce_em_todos_os_armazens_com_saldo_0_e_abaixo(erp, cats):
    produto(erp, "dg100.sp", cats["Celular"])
    lista(erp)
    r = run(erp, "product.create", {"sku": "dg200.sp", "name": "Celular 200", "cost_price": "50"})
    assert sorted(r["armazens"]["criados"]) == [f"dg200{t}" for t in TAGS if t != ".sp"]
    assert {f"dg200{t}" for t in TAGS} <= vivos(erp)
    assert saldo(erp, "dg200.ci") == [("geral", "0", "0")]
    with erp.connection() as db:
        rowids = dict(db.execute("SELECT sku,rowid FROM products"))
        cat = armazens.Catalogo(db)
        assert cat.grupo_simples("dg200").principal().sku == "dg200.sp"
        assert db.execute("SELECT count(*) FROM movements").fetchone()[0] == 0
        custo = db.execute("SELECT cost_price FROM product_pricing WHERE sku='dg200.pi'").fetchone()
    assert all(rowids[f"dg200{t}"] < rowids["dg100.sp"] for t in TAGS if t != ".sp")
    assert Decimal(custo[0]) == Decimal("50")
    assert ficha(erp, "dg200.ra")["status"] == "active"


def test_mala_sem_tag_e_o_cd_e_nunca_cria_bp003_cd(erp, cats):
    lista(erp)
    produto(erp, "bp003")  # sem Categoria: nada a completar ainda
    assert vivos(erp) == {"bp003"}
    categoria(erp, "bp003", cats["Mala"])  # a Categoria nova completa o número
    assert vivos(erp) == {"bp003", *(f"bp003{t}" for t in TAGS if t != ".cd")}
    with pytest.raises(ERPError) as e:
        run(erp, "product.create", {"sku": "bp003.cd", "name": "x"})
    assert e.value.message == "O armazém .cd do bp003 já existe."
    with pytest.raises(ERPError) as e:
        run(erp, "product.create", {"sku": "BP003.CI", "name": "x"})
    assert e.value.code == "duplicate_sku"  # M-686 item 5: nunca dois com o mesmo código


def test_campo_tag_de_envio_vale_como_armazem(erp, cats):
    produto(erp, "b061.20", cats["Mala"])
    lista(erp, campos={"b061.20": ".dv"})
    r = run(erp, "product.armazens", {"sku": "b061.20"})
    assert sorted(r["criados"]) == [f"b061.20{t}" for t in TAGS if t != ".dv"]


def test_eletro_reativado_completa_sem_cd(erp, cats):
    produto(erp, "e001", cats["Eletro"])
    situacao(erp, "e001", "inactive")
    lista(erp)
    assert vivos(erp) == {"e001"}
    r = situacao(erp, "e001", "active")
    assert sorted(r["armazens"]["criados"]) == [f"e001{t}" for t in TAGS if t != ".cd"]
    assert "e001.cd" not in vivos(erp)


def test_excluido_com_o_mesmo_nome_volta_e_com_saldo_nao(erp, cats):
    for t in (".cd", ".ci", ".pi"):
        produto(erp, "a017" + t, cats["Acessórios"])
    run(erp, "product.delete", {"items": [{"sku": "a017.ci", "version": versao(erp, "a017.ci")}]})
    run(erp, "product.delete", {"items": [{"sku": "a017.pi", "version": versao(erp, "a017.pi")}]})
    with erp.connection() as db:
        db.execute("INSERT INTO balances VALUES ('a017.pi','geral','2','0')")
    lista(erp)
    r = run(erp, "product.armazens", {"sku": "a017.cd"})
    assert r["reaproveitados"] == ["a017.ci"]
    assert sorted(r["criados"]) == ["a017.dv", "a017.ra", "a017.sp"]
    assert r["pulados"] == [
        {
            "registro": "a017.pi",
            "motivo": "a017.pi excluído com saldo (Físico 2, Reservado 0): não volta",
        }
    ]
    assert ficha(erp, "a017.ci")["status"] == "active"
    assert ficha(erp, "a017.pi")["status"] == "deleted"
    with erp.connection() as db:  # o histórico ficou
        n = db.execute(
            "SELECT count(*) FROM product_details_history WHERE sku='a017.ci'"
        ).fetchone()
    assert n[0] >= 2


def test_kit_com_peca_que_falta_ou_inativa_nao_cria(erp, cats):
    produto(erp, "dg117.sp", cats["Celular"])
    produto(erp, "a020.sp", cats["Acessórios"])
    produto(erp, "a020.ci", cats["Acessórios"])
    situacao(erp, "a020.ci", "inactive")
    kit(erp, "dg117.sp+a020.sp", ["dg117.sp", "a020.sp"], cats["Celular Kit"])
    lista(erp)
    r = run(erp, "product.armazens", {"sku": "dg117.sp"})
    motivos = {p["registro"]: p["motivo"] for p in r["pulados"]}
    assert motivos["dg117.ci+a020.ci"] == "peça a020.ci inativa"
    assert motivos["dg117.cd+a020.cd"] == "peça a020 não existe no .cd"
    assert not [s for s in vivos(erp) if "+" in s and s != "dg117.sp+a020.sp"]
    # Com a peça no armazém, o kit vem com as peças do mesmo armazém e o custo é a soma.
    run(erp, "product.armazens", {"sku": "a020.sp"})
    assert "dg117.cd+a020.cd" in vivos(erp)
    with erp.connection() as db:
        comps = json.loads(
            db.execute(
                "SELECT data FROM product_structures WHERE sku='dg117.cd+a020.cd'"
            ).fetchone()[0]
        )["components"]
        assert sorted(c["sku"] for c in comps) == ["a020.cd", "dg117.cd"]
        g = armazens.Catalogo(db).grupo_de("dg117.cd+a020.cd")
        assert g.principal().sku == "dg117.sp+a020.sp"  # nunca o principal
    assert "dg117.ci+a020.ci" not in vivos(erp)


def test_celular_z_da_devolucao_fica_fora_e_mala_z_entra(erp, cats):
    produto(erp, "z2829", cats["Celular"])
    produto(erp, "z2817.mala.ci", cats["Mala"])
    lista(erp, campos={"z2829": ".dv"})
    with erp.connection() as db:
        itens, _ = armazens_carga.simular(db)
    z = [i for i in itens if i.numero == "z2829"]
    assert [(i.resultado, i.motivo) for i in z] == [
        ("pular", "celular z da Devolução (avulso ou salvado)")
    ]
    mala = sorted(i.registro for i in itens if i.numero == "z2817.mala" and i.resultado == "criar")
    assert mala == [f"z2817.mala{t}" for t in TAGS if t != ".ci"]


def test_armazem_novo_em_cadastros_cria_em_todos(erp, cats):
    produto(erp, "bp003", cats["Mala"])
    produto(erp, "dg117.sp", cats["Celular"])
    produto(erp, "a020.sp", cats["Acessórios"])
    kit(erp, "dg117.sp+a020.sp", ["dg117.sp", "a020.sp"], cats["Celular Kit"])
    tags_envio.atualizar(erp, leitor([".cd", ".sp"]))
    tags_envio.retomar(erp, esperar=True)
    antes = vivos(erp)
    lista(erp, [".cd", ".sp", ".rj"])
    novos = vivos(erp) - antes
    assert novos == {"bp003.rj", "dg117.rj", "a020.rj", "dg117.rj+a020.rj"}
    with erp.connection() as db:
        h = armazens.historico(db)
        assert tags_envio.pendentes(db) == []
    assert (h[0]["armazens"], h[0]["criados"]) == ('[".rj"]', 4)


def test_rota_do_armazem_devolve_o_codigo_e_nunca_cria_cd(erp, cats):
    produto(erp, "bp003", cats["Mala"])
    lista(erp)
    r = run(erp, "product.armazens", {"sku": "bp003", "tag": ".cd"})
    assert r["codigo"] == "bp003"
    r = run(erp, "product.armazens", {"sku": "bp003", "tag": "ci"})
    assert r["codigo"] == "bp003.ci"
    assert "bp003.cd" not in vivos(erp)


def test_numero_tira_dv_e_ra_e_aceita_mala_z():
    # O número da carga (o nome do registro novo) é a regra do sku_base do DaVinci.
    from app.erp_local.numero import numero, tags_da_lista

    tags = tags_da_lista(",".join(TAGS))
    assert numero("bp003.dv", tags) == numero("bp003", tags) == "bp003"
    assert numero("dg117.ra", tags) == "dg117"
    assert numero("z2817.mala.ci", tags) == "z2817.mala"


# --------------------------------------------------------------- a carga


def test_carga_simula_grava_roda_de_novo_e_desfaz(erp, cats):
    produto(erp, "bp003", cats["Mala"])
    produto(erp, "a019", cats["Mala"])
    produto(erp, "a020", cats["Mala"])
    kit(erp, "bp003+a019+a020", ["bp003", "a019", "a020"], cats["Mala"])
    produto(erp, "dg117.sp", cats["Celular"])
    produto(erp, "dg096.ra", cats["Celular"])
    run(erp, "product.delete", {"items": [{"sku": "dg096.ra", "version": versao(erp, "dg096.ra")}]})
    produto(erp, "dg096.sp", cats["Celular"])
    lista(erp)
    with erp.connection() as db:
        itens, cont = armazens_carga.simular(db)
        itens2, _ = armazens_carga.simular(db)
    assert [i.linha() for i in itens] == [i.linha() for i in itens2]
    assert cont["simples"]["criar"] == 5 * 4 + 4  # bp003, a019, a020, dg117 + dg096
    assert cont["simples"]["reaproveitar"] == 1  # dg096.ra
    kits = [i.registro for i in itens if i.tipo == "kit"]
    assert kits == [f"bp003{t}+a019{t}+a020{t}" for t in TAGS if t != ".cd"]
    antes = vivos(erp)
    r = armazens_carga.gravar(erp)
    assert len(r["criados"]) == 24 + 5 and r["reaproveitados"] == ["dg096.ra"]
    assert len(vivos(erp)) == len(antes) + 30
    assert armazens_carga.gravar(erp)["criados"] == []  # rodar de novo não cria nada
    # Um criado com lançamento fica; o resto sai; o reaproveitado volta a excluído.
    run(
        erp,
        "stock.post",
        {"sku": "dg117.ci", "depot": "geral", "type": "E", "quantity": "1", "reason": "teste"},
    )
    d = armazens_carga.desfazer(erp)
    assert d["ficaram"] == [{"sku": "dg117.ci", "motivo": "tem lançamento"}]
    assert d["excluidos_de_novo"] == ["dg096.ra"]
    assert vivos(erp) == antes | {"dg117.ci"}
    assert ficha(erp, "dg096.ra")["status"] == "deleted"
