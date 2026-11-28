"""M-130 (28/11/2026): o ERP do Produtos 2 recusa SKU repetido também quando só muda maiúscula/
minúscula ou espaço nas pontas — no criar (e no clonar, que passa por ele), na troca de código e
na importação do Bling. O código gravado não muda; o idêntico continua com a mensagem de hoje.

Os testes (a)–(e) do pedido, mais o clonar, a API compatível com o Bling e a troca de código que
vem do Bling."""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.erp_local import catalog_follow
from app.erp_local.core import ERPError, sku_key, sku_taken


def products(erp):
    with erp.connection() as db:
        return sorted(r[0] for r in db.execute("SELECT sku FROM products"))


def create(erp, key, sku, name="Produto"):
    return erp.command(key, "product.create", {"sku": sku, "name": name})


def switch_a_store(erp):
    with erp.connection() as db:
        db.execute(
            "INSERT INTO ingest_accounts(channel,store,enabled,authority,failures,updated_at) "
            "VALUES ('ml','loja-trocada',1,'own',0,?)",
            (erp.now(),),
        )


def link(erp, sku, source):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
            (sku, json.dumps({"bling_product_id": source, "catalog_state": "ready"})),
        )


def row(source, sku, name=None, situacao="A"):
    return {
        "id": "m" + source,
        "bling_product_id": source,
        "sku": sku,
        "name": name or "Produto " + sku,
        "formato": "S",
        "situacao": situacao,
        "price": "10.00",
        "cost_price": "4.00",
        "bling_cost_price": None,
        "updated_at": "2026-11-28T08:00:00+00:00",
    }


@pytest.fixture
def dg115(erp):
    """O exemplo do pedido: existe "dg115.ci"."""
    create(erp, "c-dg115", "dg115.ci", "Uranyx A17 Pro Max 12.128 - Vermelho")
    return erp


def test_comparacao_sem_maiusculas_nem_espacos_nas_pontas(dg115):
    assert sku_key(" DG115.CI ") == sku_key("dg115.ci") == "dg115.ci"
    with dg115.connection() as db:
        assert sku_taken(db, "DG115.CI") == "dg115.ci"
        assert sku_taken(db, "dg115.ci") == "dg115.ci"
        assert sku_taken(db, "dg115.ci", exclude="dg115.ci") is None
        assert sku_taken(db, "dg115.sp") is None


@pytest.mark.parametrize("typed", ["DG115.CI", " dg115.ci ", "Dg115.Ci", "  DG115.ci"])
def test_a_criar_com_o_mesmo_sku_em_outra_grafia_e_recusado(dg115, typed):
    before = products(dg115)
    with pytest.raises(ERPError) as refused:
        create(dg115, "c-" + typed, typed)
    assert (refused.value.code, refused.value.status) == ("duplicate_sku", 409)
    assert refused.value.message == "SKU já cadastrado: dg115.ci."
    assert products(dg115) == before


def test_e_sku_identico_continua_com_a_mensagem_de_hoje(dg115):
    with pytest.raises(ERPError) as refused:
        create(dg115, "c-igual", "dg115.ci")
    assert (refused.value.code, refused.value.status) == ("duplicate_sku", 409)
    assert refused.value.message == "SKU já cadastrado."


def test_o_codigo_gravado_nao_muda(erp):
    """Sem conversão para minúsculas: zABS-07 continua zABS-07; um código novo grava como veio
    (sem os espaços das pontas, como sempre)."""
    create(erp, "c1", "zABS-07")
    create(erp, "c2", "  NOVO.Sp  ")
    assert {"zABS-07", "NOVO.Sp"} <= set(products(erp))
    with pytest.raises(ERPError) as refused:
        create(erp, "c3", "zabs-07")
    assert refused.value.message == "SKU já cadastrado: zABS-07."


@pytest.mark.parametrize(
    ("typed", "message"),
    [
        ("DG115.CI", "SKU já cadastrado: dg115.ci."),
        (" dg115.ci ", "SKU já cadastrado: dg115.ci."),
        ("dg115.ci", "SKU já cadastrado."),
    ],
)
def test_clonar_passa_pela_mesma_trava(dg115, typed, message):
    before = products(dg115)
    with pytest.raises(ERPError) as refused:
        dg115.command(
            "clone-" + typed,
            "product.clone",
            {"sku": "demo.aparelho", "new_sku": typed, "name": "Cópia"},
        )
    assert (refused.value.code, refused.value.message) == ("duplicate_sku", message)
    assert products(dg115) == before


def test_clonar_com_espacos_nas_pontas_grava_sem_eles(erp):
    erp.command(
        "clone-ok",
        "product.clone",
        {"sku": "demo.aparelho", "new_sku": " demo.copia ", "name": "C"},
    )
    assert "demo.copia" in products(erp)


@pytest.mark.parametrize("typed", [" dg115.ci ", "DG115.CI"])
def test_b_trocar_o_codigo_de_outro_produto_para_o_mesmo_sku_e_recusado(dg115, typed):
    switch_a_store(dg115)
    before = products(dg115)
    with pytest.raises(ERPError) as refused:
        dg115.command("r-" + typed, "product.rename", {"from": "demo.aparelho", "to": typed})
    assert (refused.value.code, refused.value.status) == ("duplicate_sku", 409)
    assert refused.value.message == "SKU já cadastrado: dg115.ci."
    assert products(dg115) == before


def test_e_trocar_para_um_sku_identico_continua_com_a_mensagem_de_hoje(dg115):
    switch_a_store(dg115)
    with pytest.raises(ERPError) as refused:
        dg115.command("r-igual", "product.rename", {"from": "demo.aparelho", "to": "dg115.ci"})
    assert (refused.value.code, refused.value.message) == ("duplicate_sku", "SKU já cadastrado.")


def test_c_trocar_so_as_maiusculas_do_proprio_codigo_pode(dg115):
    switch_a_store(dg115)
    result = dg115.command("r-proprio", "product.rename", {"from": "dg115.ci", "to": "DG115.CI"})
    assert (result["from"], result["to"]) == ("dg115.ci", "DG115.CI")
    assert "DG115.CI" in products(dg115) and "dg115.ci" not in products(dg115)


def test_d_importacao_com_codigo_que_so_muda_maiuscula_nao_cria_nao_altera_e_nao_para(
    dg115, caplog
):
    link(dg115, "dg115.ci", "100")
    with dg115.connection() as db:
        name_before = db.execute("SELECT name FROM products WHERE sku='dg115.ci'").fetchone()[0]
        cost_before = db.execute(
            "SELECT cost_price FROM product_pricing WHERE sku='dg115.ci'"
        ).fetchone()[0]
    before = products(dg115)
    bling = [
        row("100", "dg115.ci", "Uranyx A17 Pro Max 12.128 - Vermelho"),
        # Outro produto do Bling (outro id) com o mesmo código em outra grafia.
        {**row("950", "DG115.CI", "Outro nome do Bling"), "bling_cost_price": "999.00"},
        row("951", " Dg115.Ci "),
        # O resto da importação segue.
        row("952", "novo.sp"),
    ]
    with caplog.at_level(logging.WARNING, logger="erp.service"):
        report = catalog_follow.follow(dg115, bling, [])
    assert report["created"] == 1
    assert report["refused"] == {
        "DG115.CI": "SKU já cadastrado: dg115.ci.",
        " Dg115.Ci ": "SKU já cadastrado: dg115.ci.",
    }
    assert products(dg115) == sorted([*before, "novo.sp"])
    avisos = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("DG115.CI" in a and "dg115.ci" in a and "950" in a for a in avisos), avisos
    # Nenhuma etapa da importação leva os dados do outro para o produto daqui.
    assert catalog_follow.follow_names(dg115, bling)["refused"] == {}
    catalog_follow.follow_status(dg115, [*bling, row("950", "DG115.CI", situacao="I")])
    catalog_follow.follow_renames(dg115, bling)
    with dg115.connection() as db:
        assert db.execute("SELECT name FROM products WHERE sku='dg115.ci'").fetchone()[0] == (
            name_before
        )
        assert (
            db.execute("SELECT cost_price FROM product_pricing WHERE sku='dg115.ci'").fetchone()[0]
            == cost_before
        )
        origins = {
            json.loads(r[0]).get("bling_product_id")
            for r in db.execute("SELECT data FROM catalog_origin")
        }
    assert "950" not in origins and "951" not in origins
    # A próxima rodada faz o mesmo (não cria, não para).
    again = catalog_follow.follow(dg115, bling, [])
    assert again["refused"] == report["refused"] and again["created"] == 0


def test_d_dois_novos_do_bling_que_so_mudam_maiuscula_entra_so_o_primeiro(erp):
    report = catalog_follow.follow(erp, [row("960", "kit.novo"), row("961", "KIT.NOVO")], [])
    assert report["created"] == 1
    assert report["refused"] == {"KIT.NOVO": "SKU já cadastrado: kit.novo."}
    assert "kit.novo" in products(erp) and "KIT.NOVO" not in products(erp)


def test_e_importacao_com_codigo_identico_continua_como_hoje(dg115):
    """Outro id do Bling com o MESMO código: o comando de hoje responde "já existe" sem mexer em
    nada (nem nome, nem custo, nem um produto novo)."""
    link(dg115, "dg115.ci", "100")
    before = products(dg115)
    report = catalog_follow.follow(dg115, [row("100", "dg115.ci"), row("970", "dg115.ci")], [])
    assert report["refused"] == {}
    assert products(dg115) == before


def test_o_comando_da_importacao_tambem_recusa(dg115):
    """A trava fica também no próprio comando (se alguém o chamar fora da rodada)."""
    with pytest.raises(ERPError) as refused:
        dg115.command(
            "catalog-follow-v1:add:999",
            "catalog.follow.add",
            {
                "sku": "DG115.CI",
                "name": "Outro",
                "kit": False,
                "components": [],
                "price": "1",
                "cost_price": "1",
                "origin": {"bling_product_id": "999"},
            },
            actor="cadastro do Bling",
        )
    assert (refused.value.code, refused.value.message) == (
        "duplicate_sku",
        "SKU já cadastrado: dg115.ci.",
    )
    assert "DG115.CI" not in products(dg115)


def test_troca_de_codigo_vinda_do_bling_para_um_codigo_parecido_nao_e_seguida(dg115, caplog):
    link(dg115, "dg115.ci", "100")
    link(dg115, "demo.fone", "300")
    with caplog.at_level(logging.WARNING, logger="erp.service"):
        report = catalog_follow.follow_renames(
            dg115, [row("100", "dg115.ci"), row("300", "DG115.CI")]
        )
    assert report == {"renamed": {}, "refused": {"demo.fone": "SKU já cadastrado: dg115.ci."}}
    assert {"demo.fone", "dg115.ci"} <= set(products(dg115))
    avisos = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("demo.fone" in a and "DG115.CI" in a and "dg115.ci" in a for a in avisos), avisos


def test_api_compativel_com_o_bling_cria_pela_mesma_trava(dg115, monkeypatch):
    """POST /produtos da API compatível passa pelo product.create: a mesma recusa."""
    from app.erp_local.api import create_app
    from app.erp_local.bling_compat import TOKEN_ENV

    monkeypatch.setenv(TOKEN_ENV, "token-sintetico")
    http = TestClient(
        create_app(dg115.database), base_url="http://127.0.0.1:8765", raise_server_exceptions=False
    )
    r = http.post(
        "/api/erp-local/bling/v3/produtos",
        headers={"Authorization": "Bearer token-sintetico"},
        json={"codigo": "DG115.CI", "nome": "Outro", "tipo": "P", "formato": "S"},
    )
    assert 400 <= r.status_code < 500, r.text
    assert "dg115.ci" in r.text, r.text
    assert "DG115.CI" not in products(dg115)
