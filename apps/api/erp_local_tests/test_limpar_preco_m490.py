"""M-490 (05/12/2026) — a limpeza do dado gravado (limpar_preco_m490): simula por padrão; com
--gravar guarda a cópia (código e preço de TODOS os produtos) e grava o preço vazio em todos, sem
mexer no custo; rodar de novo não estraga nada; --desfazer devolve o preço. Preço de item de
pedido e a cópia do produto que a venda guarda não mudam. Só SQLite temporário, sem rede."""

import pytest
from test_core import run
from test_sales import body, doc

from app.erp_local import limpar_preco_m490 as limpeza
from app.erp_local.core import dumps

# código → (situação, preço, custo); None = sem a linha em product_pricing
CENA = {
    "a.ativo": ("active", "120.00", "80.0000"),
    "b.inativo": ("inactive", "1.00", "0.5000"),
    "c.excluido": ("deleted", "0.50", None),
    "d.sem.preco": ("active", None, "10.0000"),
    "e.sem.linha": ("active", None, None),
    "f.vazio": ("inactive", "", "5.0000"),
}
# Os 3 produtos do demo.seed (demo.aparelho, demo.fone, demo.kit): ativos, sem linha de preço.
DEMO = {"demo.aparelho": (None, None), "demo.fone": (None, None), "demo.kit": (None, None)}
LIMPOS = {"a.ativo", "b.inativo", "c.excluido", "f.vazio"}


@pytest.fixture
def cena(erp):
    for sku in CENA:
        run(erp, "product.create", {"sku": sku, "name": "Produto " + sku})
    with erp.connection() as db:
        for sku, (situacao, price, cost) in CENA.items():
            db.execute(
                "INSERT OR REPLACE INTO product_details VALUES (?,?,?,?)",
                (sku, 1, dumps({"status": situacao}), "2026-11-05T00:00:00Z"),
            )
            db.execute("DELETE FROM product_pricing WHERE sku=?", (sku,))
            if sku != "e.sem.linha":
                db.execute("INSERT INTO product_pricing VALUES (?,?,?)", (sku, price, cost))
    return erp


def gravado(erp):
    with erp.connection() as db:
        return {
            r["sku"]: (r["price"], r["cost_price"])
            for r in db.execute("SELECT sku,price,cost_price FROM product_pricing")
        }


def tabelas(erp):
    with erp.connection() as db:
        return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def copia(erp):
    with erp.connection() as db:
        return {
            r["sku"]: (r["price"], r["copied_at"])
            for r in db.execute(f"SELECT * FROM {limpeza.COPIA}")  # noqa: S608
        }


def contas(saida):
    """Linha da tabela → [ativos, inativos, excluídos, total]."""
    linhas = {}
    for line in saida.splitlines():
        partes = line.split()
        if len(partes) > 4 and all(p.isdigit() for p in partes[-4:]):
            linhas[" ".join(partes[:-4])] = [int(p) for p in partes[-4:]]
    return linhas


def test_simular_so_le_e_mostra_as_contas(cena, capsys):
    antes = gravado(cena)
    assert limpeza.main(["--database", str(cena.database)]) == 0
    saida = capsys.readouterr().out
    assert gravado(cena) == antes and limpeza.COPIA not in tabelas(cena)
    linhas = contas(saida)
    assert linhas["price com preço"] == [1, 1, 1, 3]
    assert linhas["dos quais R$ 1,00 ou menos"] == [0, 1, 1, 2]
    assert linhas["price sem preço"] == [5, 1, 0, 6]  # os 3 do demo.seed são ativos sem preço
    assert "Cópia (código e preço) de todos os 9 produtos antes de limpar." in saida
    assert "Seriam limpos: 4 produtos (1 ativos, 2 inativos, 1 excluídos). O custo não muda." in (
        saida
    )
    assert "SIMULAÇÃO: nada foi gravado." in saida


def test_gravar_copia_todos_apaga_o_preco_e_nao_muda_o_custo(cena, capsys):
    antes = gravado(cena)
    # Uma venda com o preço digitado no item, antes da limpeza: nada dela muda.
    order = run(
        cena,
        "order.save",
        body(items=[{"sku": "a.ativo", "quantity": "1", "unit_price": "99.90"}]),
    )["id"]
    venda = doc(cena, order)
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 0
    saida = capsys.readouterr().out
    assert "GRAVADO: 4 produtos ficaram sem preço próprio; o custo de todos ficou igual." in saida
    assert limpeza.COPIA in saida
    depois = gravado(cena)
    assert {sku: price for sku, (price, _) in depois.items()} == dict.fromkeys(depois)
    assert {sku: cost for sku, (_, cost) in depois.items()} == {
        sku: cost for sku, (_, cost) in antes.items()
    }
    assert set(depois) == set(antes)  # nenhuma linha nova, nenhuma apagada
    # A cópia de antes: código e preço de TODOS os produtos, com preço ou sem.
    guardado = copia(cena)
    assert {sku: price for sku, (price, _) in guardado.items()} == {
        **{sku: price for sku, (_, price, _) in CENA.items()},
        **{sku: price for sku, (price, _) in DEMO.items()},
    }
    assert doc(cena, order) == venda


def test_rodar_de_novo_nao_estraga_nada(cena, capsys):
    limpeza.main(["--database", str(cena.database), "--gravar"])
    primeira, guardado = gravado(cena), copia(cena)
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 0
    assert "GRAVADO: 0 produtos ficaram sem preço próprio" in capsys.readouterr().out
    assert gravado(cena) == primeira and copia(cena) == guardado  # a cópia continua a primeira
    limpeza.main(["--database", str(cena.database)])
    saida = capsys.readouterr().out
    assert "Seriam limpos: 0 produtos" in saida
    assert contas(saida)["price com preço"] == [0, 0, 0, 0]


def test_salvar_depois_e_desfazer_devolve_so_o_preco(cena, capsys):
    antes = gravado(cena)
    limpeza.main(["--database", str(cena.database), "--gravar"])
    # Depois da limpeza alguém salva o a.ativo pela ficha com custo novo (e um preço, ignorado).
    run(
        cena,
        "product.update",
        {"sku": "a.ativo", "version": 1, "data": {"price": "300", "cost_price": "90"}},
    )
    assert gravado(cena)["a.ativo"] == (None, "90.0000")
    assert limpeza.main(["--database", str(cena.database), "--desfazer"]) == 0
    assert "Desfeito: 4 produtos voltaram a ter o preço guardado na cópia." in (
        capsys.readouterr().out
    )
    depois = gravado(cena)
    assert depois == {**antes, "a.ativo": ("120.00", "90.0000")}
    # Desfazer duas vezes = uma.
    limpeza.main(["--database", str(cena.database), "--desfazer"])
    assert gravado(cena) == depois


def test_desfazer_sem_copia_para(cena, capsys):
    antes = gravado(cena)
    assert limpeza.main(["--database", str(cena.database), "--desfazer"]) == 1
    assert "Parei: Não há cópia guardada da M-490" in capsys.readouterr().err
    assert gravado(cena) == antes


def test_erro_no_meio_nada_fica_gravado(cena, monkeypatch, capsys):
    antes = gravado(cena)

    def falha(db, p):
        raise limpeza.LimpezaError("conferência falhou")

    monkeypatch.setattr(limpeza, "_conferir", falha)
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 1
    assert "Parei: conferência falhou" in capsys.readouterr().err
    assert gravado(cena) == antes and limpeza.COPIA not in tabelas(cena)


def test_banco_que_nao_existe_nao_e_criado(tmp_path, capsys):
    falta = tmp_path / "nao-existe.sqlite3"
    assert limpeza.main(["--database", str(falta)]) == 1
    assert limpeza.main(["--database", str(falta), "--gravar"]) == 1
    assert not falta.exists()
    assert "Parei:" in capsys.readouterr().err


def test_salvar_antes_da_limpeza_nao_tira_o_preco(cena, capsys):
    """Entre publicar e rodar o --gravar, salvar na ficha (com preço ou sem) não tira nem muda o
    preço gravado: só a limpeza o apaga, e a cópia guarda o preço de antes."""
    run(cena, "product.update", {"sku": "a.ativo", "version": 1, "data": {"name": "Outro"}})
    run(cena, "product.update", {"sku": "b.inativo", "version": 1, "data": {"price": "7"}})
    assert gravado(cena)["a.ativo"] == ("120.00", "80.0000")
    assert gravado(cena)["b.inativo"] == ("1.00", "0.5000")
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 0
    guardado = copia(cena)
    assert guardado["a.ativo"][0] == "120.00" and guardado["b.inativo"][0] == "1.00"


def test_troca_de_codigo_leva_a_copia_e_o_desfazer_devolve_no_codigo_novo(cena):
    """A troca de código (catalog_follow.move_code, do product.rename e do robô do Bling) leva a
    linha da cópia junto: o --desfazer devolve o preço ao produto já com o código novo."""
    from app.erp_local import catalog_follow

    limpeza.main(["--database", str(cena.database), "--gravar"])
    with cena.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        moved = catalog_follow.move_code(db, "a.ativo", "a.novo")
        db.commit()
    assert moved["tables"][limpeza.COPIA] == 1
    assert "a.novo" in copia(cena) and "a.ativo" not in copia(cena)
    assert limpeza.main(["--database", str(cena.database), "--desfazer"]) == 0
    assert gravado(cena)["a.novo"] == ("120.00", "80.0000")
