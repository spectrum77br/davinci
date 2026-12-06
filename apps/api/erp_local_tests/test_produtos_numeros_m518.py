"""M-518/M-525 (06/12/2026): a lista de produtos que as cargas de Compras e Vendas do DaVinci leem
do Produtos 2 (app/erp_local/produtos_numeros_m518.py). Só lê: uma linha por produto, separada por
tabulação, com código, tipo, situação (a da ficha), categoria (a última da hierarquia) e nome."""

from test_categories import save
from test_core import run

from app.erp_local import product_details, produtos_numeros_m518


def version_of(erp, sku):
    with erp.connection() as db:
        return product_details.details(db, sku)["version"]


def test_lista_um_produto_por_linha_com_tipo_situacao_categoria_e_nome(erp, capsys):
    pai = save(erp, "Celular")
    filha = save(erp, "Regular", parent_id=pai)
    run(
        erp,
        "category.assign",
        {"items": [{"sku": "demo.aparelho", "category_id": filha, "version": 0}]},
    )
    run(
        erp,
        "product.update",
        {
            "sku": "demo.fone",
            "version": version_of(erp, "demo.fone"),
            "data": {"name": "Fone   de\tdemonstração", "status": "inactive"},
        },
    )
    antes = erp.snapshot()
    assert produtos_numeros_m518.main(["--database", str(erp.database)]) == 0
    saida = capsys.readouterr()
    assert saida.err == ""
    assert [linha.split("\t") for linha in saida.out.splitlines()] == [
        ["demo.aparelho", "simple", "active", "Regular", "Aparelho de demonstração"],
        ["demo.fone", "simple", "inactive", "", "Fone de demonstração"],
        ["demo.kit", "kit", "active", "", "Kit aparelho + fone"],
    ]
    # Só leu: nada mudou no banco.
    assert erp.snapshot() == antes


def test_banco_que_nao_existe_para_com_aviso(tmp_path, capsys):
    falta = tmp_path / "nao_existe.sqlite3"
    assert produtos_numeros_m518.main(["--database", str(falta)]) == 1
    saida = capsys.readouterr()
    assert saida.out == "" and saida.err.startswith("Parei: ")
    assert not falta.exists()


def test_tipos_de_cada_codigo_sem_mais_para_a_trava_de_compras_do_davinci(erp):
    """Revisão M-518 (06/12/2026): o kit de malas que só existe no Produtos 2 (b026.12.24, sem "+")
    chega ao DaVinci como kit; o código com "+" fica de fora (é kit pelo nome); o excluído vem
    marcado. Só lê."""
    from test_product_details import batch_items

    run(erp, "product.create", {"sku": "b026.12", "name": "Mala 12"})
    run(erp, "product.create", {"sku": "b026.24", "name": "Mala 24"})
    pecas = [{"sku": "b026.12", "quantity": "1"}, {"sku": "b026.24", "quantity": "1"}]
    run(
        erp,
        "product.create",
        {"sku": "b026.12.24", "name": "Kit Malas 12.24", "kind": "kit", "components": pecas},
    )
    run(
        erp,
        "product.create",
        {"sku": "b026.12.20", "name": "Kit Malas 12.20", "kind": "kit", "components": pecas},
    )
    run(erp, "product.delete", {"items": batch_items(erp, "b026.12.20")})
    run(
        erp,
        "product.create",
        {"sku": "b026.12+b026.24", "name": "Kit +", "kind": "kit", "components": pecas},
    )
    antes = erp.snapshot()
    with erp.connection() as db:
        tipos = produtos_numeros_m518.tipos(db)
    assert tipos == [
        {"sku": "b026.12", "kit": False, "excluido": False},
        {"sku": "b026.12.20", "kit": True, "excluido": True},
        {"sku": "b026.12.24", "kit": True, "excluido": False},
        {"sku": "b026.24", "kit": False, "excluido": False},
        {"sku": "demo.aparelho", "kit": False, "excluido": False},
        {"sku": "demo.fone", "kit": False, "excluido": False},
        {"sku": "demo.kit", "kit": True, "excluido": False},
    ]
    assert erp.snapshot() == antes


def test_rota_dos_tipos_responde_ao_davinci_pela_porta_so_leitura(tmp_path, monkeypatch):
    """O DaVinci pergunta como pessoa comum (papel "user"), como na rota do uso (M-29); sem os
    cabeçalhos, nada."""
    from fastapi.testclient import TestClient

    from app.erp_local.api import create_app

    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", "erp")
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://erp:8765") as c:
        run(c.app.state.erp, "demo.seed", {})
        assert c.get("/api/erp-local/catalog/tipos").status_code == 403
        who = {"x-erp-actor": "davinci-api/compras-kit", "x-erp-role": "user"}
        reply = c.get("/api/erp-local/catalog/tipos", headers=who)
        assert reply.status_code == 200, reply.text
        assert reply.json() == {
            "produtos": [
                {"sku": "demo.aparelho", "kit": False, "excluido": False},
                {"sku": "demo.fone", "kit": False, "excluido": False},
                {"sku": "demo.kit", "kit": True, "excluido": False},
            ]
        }
