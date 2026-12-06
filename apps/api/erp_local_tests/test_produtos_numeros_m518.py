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
