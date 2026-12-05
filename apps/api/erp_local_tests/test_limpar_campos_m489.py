"""M-489 (05/12/2026) — os 12 campos fiscais sem uso (CEST, tributo aproximado e os outros 10) e a
limpeza do dado gravado (limpar_campos_m489): simula por padrão; com --gravar guarda a cópia
(código, chave, valor), tira as 12 chaves de todos (ativos, inativos e excluídos) numa versão nova
com a linha no histórico; rodar de novo não estraga nada; --desfazer devolve os valores. Testes do
pedido: (a) gravação fiscal de produto antigo aceita antes e depois da limpeza, (b) Clonar sem
levar as 12 chaves, (e) nenhum produto com as 12 chaves, (f) NCM e origem iguais a antes. Só
SQLite temporário, sem rede."""

import json

import pytest
from test_core import run

from app.erp_local import limpar_campos_m489 as limpeza
from app.erp_local import product_details, product_tax, release
from app.erp_local.core import dumps

VAZIOS = {
    "item_type": "",
    "additional_info": "",
    "cofins_fixed_value": None,
    "pis_fixed_value": None,
    "icms_st_retention_base": None,
    "icms_st_retention_value": None,
    "icms_substitute_value": None,
    "tipi_exception": "",
    "service_code": "",
    "product_group": "",
    "cest": "",
    "approximate_tax_percent": None,
}
COM_VALOR = {
    **VAZIOS,
    "item_type": "00",
    "additional_info": "Informação fiscal",
    "cofins_fixed_value": "0.5000",
    "pis_fixed_value": "0.0000",
    "icms_st_retention_value": "1.2000",
    "tipi_exception": "001",
    "product_group": "Grupo",
    "cest": "2106400",
    "approximate_tax_percent": "12.5000",
}
# código → (situação, versão do fiscal, fiscal gravado antes da M-489); None = sem cadastro fiscal
CENA = {
    "a.ativo": ("active", 3, {"origin": "0", "ncm": "42021210", **COM_VALOR}),
    "b.inativo": ("inactive", 1, {"origin": None, "ncm": "", **VAZIOS, "cest": "2106400"}),
    "c.excluido": (
        "deleted",
        2,
        {"origin": "1", "ncm": "85171300", **VAZIOS, "approximate_tax_percent": "5.0000"},
    ),
    "d.vazio": ("active", 1, {"origin": "2", "ncm": "85183000", **VAZIOS}),
    "e.ja.limpo": ("active", 4, {"origin": "0", "ncm": "11111111"}),
    "f.sem.fiscal": ("active", None, None),
}
LIMPOS = {"a.ativo", "b.inativo", "c.excluido", "d.vazio"}
VALORES = {
    **{("a.ativo", k): v for k, v in COM_VALOR.items() if v not in (None, "")},
    ("b.inativo", "cest"): "2106400",
    ("c.excluido", "approximate_tax_percent"): "5.0000",
}


@pytest.fixture
def cena(erp):
    for sku in CENA:
        run(erp, "product.create", {"sku": sku, "name": "Produto " + sku})
    with erp.connection() as db:
        for sku, (situacao, version, data) in CENA.items():
            db.execute(
                "INSERT OR REPLACE INTO product_details VALUES (?,?,?,?)",
                (sku, 1, dumps({**product_details.empty(situacao)}), "2026-11-05T00:00:00Z"),
            )
            if data is None:
                continue
            db.execute(
                "INSERT INTO product_tax VALUES (?,?,?,?)",
                (sku, version, dumps(data), "2026-11-05T00:00:00Z"),
            )
            db.execute(
                "INSERT INTO product_tax_history VALUES (?,?,?,?,?,?)",
                (sku, version, dumps(data), "carga antiga", None, "2026-11-05T00:00:00Z"),
            )
    return erp


def gravado(erp):
    with erp.connection() as db:
        return {
            r["sku"]: (r["version"], json.loads(r["data"]))
            for r in db.execute("SELECT * FROM product_tax")
        }


def historico(erp):
    with erp.connection() as db:
        return [
            (r["sku"], r["version"], json.loads(r["data"]), r["reason"])
            for r in db.execute("SELECT * FROM product_tax_history ORDER BY sku,version")
        ]


def tabelas(erp):
    with erp.connection() as db:
        return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def copia(erp):
    with erp.connection() as db:
        return {
            (r["sku"], r["chave"]): (json.loads(r["valor"]), r["version"])
            for r in db.execute(f"SELECT * FROM {limpeza.COPIA}")  # noqa: S608
        }


def ncm_e_origem(erp):
    return {sku: (d.get("ncm"), d.get("origin")) for sku, (_, d) in gravado(erp).items()}


def salvar(erp, sku, version, data):
    return run(
        erp,
        "product.tax.save",
        {"sku": sku, "version": version, "data": data, "reason": "ficha antiga"},
    )


def test_simular_so_le_e_mostra_as_contas_e_os_valores(cena, capsys):
    antes, hist = gravado(cena), historico(cena)
    assert limpeza.main(["--database", str(cena.database)]) == 0
    saida = capsys.readouterr().out
    assert gravado(cena) == antes and historico(cena) == hist
    assert limpeza.COPIA not in tabelas(cena)
    linhas = {line.split()[0]: line.split()[1:] for line in saida.splitlines() if line.strip()}
    # chave: com valor em ativos | inativos | excluídos | com a chave (mesmo vazia)
    assert linhas["cest"] == ["1", "1", "0", "4"]
    assert linhas["approximate_tax_percent"] == ["1", "0", "1", "4"]
    assert linhas["service_code"] == ["0", "0", "0", "4"]
    assert linhas["pis_fixed_value"] == ["1", "0", "0", "4"]  # zero informado é valor
    assert linhas["product_group"] == ["1", "0", "0", "4"]
    assert "Valores que vão para a cópia (código, chave, valor): 11 de 3 produtos" in saida
    assert "a.ativo (ativo): cest=2106400" in saida
    assert "b.inativo (inativo): cest=2106400" in saida
    assert "c.excluido (excluído): approximate_tax_percent=5.0000" in saida
    assert "Seriam limpos: 4 produtos (2 ativos, 1 inativos, 1 excluídos)." in saida
    assert "SIMULAÇÃO: nada foi gravado." in saida
    assert "e.ja.limpo" not in saida and "f.sem.fiscal" not in saida


def test_gravar_guarda_a_copia_e_limpa_as_12_chaves_de_todos(cena, capsys):
    """(e) Nenhum produto com as 12 chaves; (f) NCM e origem iguais a antes."""
    antes, hist, ncm_antes = gravado(cena), historico(cena), ncm_e_origem(cena)
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 0
    saida = capsys.readouterr().out
    assert "GRAVADO: 4 produtos limpos" in saida and limpeza.COPIA in saida
    depois = gravado(cena)
    assert all(not set(data) & product_tax.REMOVED_FIELDS for _, data in depois.values())
    assert ncm_e_origem(cena) == ncm_antes
    for sku in LIMPOS:
        assert depois[sku] == (antes[sku][0] + 1, product_tax.without_removed(antes[sku][1]))
    assert depois["e.ja.limpo"] == antes["e.ja.limpo"] and "f.sem.fiscal" not in depois
    # A cópia (código, chave, valor) só do que tinha valor, com a versão de antes.
    assert copia(cena) == {chave: (valor, antes[chave[0]][0]) for chave, valor in VALORES.items()}
    # O histórico: as versões antigas como eram (com as chaves) e uma linha nova da limpeza.
    novo = historico(cena)
    assert [linha for linha in novo if linha[3] != limpeza.MOTIVO] == hist
    assert {(s, v) for s, v, _, motivo in novo if motivo == limpeza.MOTIVO} == {
        (sku, antes[sku][0] + 1) for sku in LIMPOS
    }
    # A verificação do banco (e a cópia de segurança) continua boa; o ERP lê como sempre.
    assert release.inspect_database(cena.database)["ledger_ok"]
    with cena.connection() as db:
        assert product_tax.details(db, "a.ativo") == {
            "version": 4,
            "data": {"origin": "0", "ncm": "42021210"},
        }


def test_rodar_de_novo_nao_estraga_nada(cena, capsys):
    limpeza.main(["--database", str(cena.database), "--gravar"])
    primeira, guardado, hist = gravado(cena), copia(cena), historico(cena)
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 0
    assert "GRAVADO: 0 produtos limpos" in capsys.readouterr().out
    assert gravado(cena) == primeira and copia(cena) == guardado and historico(cena) == hist
    limpeza.main(["--database", str(cena.database)])
    assert "Seriam limpos: 0 produtos" in capsys.readouterr().out


def test_gravacao_fiscal_de_produto_antigo_antes_e_depois_da_limpeza(cena):
    """(a) Antes da limpeza: aceita (as 12 chaves que vierem são ignoradas) e o que estava gravado
    nelas fica como estava. Depois: aceita do mesmo jeito e nada das 12 volta."""
    antes = gravado(cena)
    salvar(cena, "a.ativo", 3, {**COM_VALOR, "ncm": "8517.13.00", "cest": "9999999"})
    version, data = gravado(cena)["a.ativo"]
    assert version == 4 and data == {**antes["a.ativo"][1], "ncm": "85171300"}
    assert release.inspect_database(cena.database)["ledger_ok"]
    limpeza.main(["--database", str(cena.database), "--gravar"])
    assert copia(cena)[("a.ativo", "cest")] == ("2106400", 4)
    salvar(cena, "a.ativo", 5, {**COM_VALOR, "origin": "1"})
    assert gravado(cena)["a.ativo"] == (6, {"origin": "1", "ncm": "85171300"})
    salvar(cena, "b.inativo", 2, {"ncm": "42021210", "cest": "2106400"})
    assert gravado(cena)["b.inativo"] == (3, {"origin": None, "ncm": "42021210"})
    assert release.inspect_database(cena.database)["ledger_ok"]


def test_clonar_nao_leva_as_12_chaves(cena):
    """(b) Clonar um produto ainda não limpo: sem erro, a cópia leva NCM e origem e nenhuma das
    12 chaves; o produto de origem continua com o que tinha até a limpeza."""
    antes = gravado(cena)
    run(cena, "product.clone", {"sku": "a.ativo", "new_sku": "a.clone", "name": "Clone"})
    version, data = gravado(cena)["a.clone"]
    assert version == 1 and data == {"origin": "0", "ncm": "42021210"}
    assert gravado(cena)["a.ativo"] == antes["a.ativo"]
    clone = next(p for p in cena.snapshot()["products"] if p["sku"] == "a.clone")
    assert clone["tax"]["data"] == {"origin": "0", "ncm": "42021210"}


def test_salvar_depois_e_desfazer_devolve_so_os_valores(cena, capsys):
    antes = gravado(cena)
    limpeza.main(["--database", str(cena.database), "--gravar"])
    # Depois da limpeza alguém troca o NCM do a.ativo.
    salvar(cena, "a.ativo", 4, {"ncm": "85171300"})
    assert limpeza.main(["--database", str(cena.database), "--desfazer"]) == 0
    assert "Desfeito: 3 produtos" in capsys.readouterr().out
    depois = gravado(cena)
    com_valor = {k: v for k, v in COM_VALOR.items() if v not in (None, "")}
    assert depois["a.ativo"] == (6, {"origin": "0", "ncm": "85171300", **com_valor})
    assert depois["b.inativo"][1] == {"origin": None, "ncm": "", "cest": "2106400"}
    assert depois["c.excluido"][1] == {
        "origin": "1",
        "ncm": "85171300",
        "approximate_tax_percent": "5.0000",
    }
    # Sem valor guardado, nada volta (vazio e sem a chave são lidos igual).
    assert depois["d.vazio"][1] == product_tax.without_removed(antes["d.vazio"][1])
    assert release.inspect_database(cena.database)["ledger_ok"]
    # Desfazer duas vezes = uma.
    limpeza.main(["--database", str(cena.database), "--desfazer"])
    assert gravado(cena) == depois


def test_erro_no_meio_nada_fica_gravado(cena, monkeypatch, capsys):
    antes, hist = gravado(cena), historico(cena)

    def falha(db, p):
        raise limpeza.LimpezaError("conferência falhou")

    monkeypatch.setattr(limpeza, "_conferir", falha)
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 1
    assert "Parei: conferência falhou" in capsys.readouterr().err
    assert gravado(cena) == antes and historico(cena) == hist
    assert limpeza.COPIA not in tabelas(cena)


def test_banco_que_nao_existe_nao_e_criado(tmp_path, capsys):
    falta = tmp_path / "nao-existe.sqlite3"
    assert limpeza.main(["--database", str(falta)]) == 1
    assert limpeza.main(["--database", str(falta), "--gravar"]) == 1
    assert limpeza.main(["--database", str(falta), "--desfazer"]) == 1
    assert not falta.exists()
    assert "Parei:" in capsys.readouterr().err


def test_troca_de_codigo_leva_a_copia_e_o_desfazer_devolve_no_codigo_novo(cena):
    """A troca de código (catalog_follow.move_code, do product.rename e do robô do Bling) leva as
    linhas da cópia junto: o --desfazer devolve os valores ao produto já com o código novo."""
    from app.erp_local import catalog_follow

    limpeza.main(["--database", str(cena.database), "--gravar"])
    with cena.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        moved = catalog_follow.move_code(db, "a.ativo", "a.novo")
        db.commit()
    assert moved["tables"][limpeza.COPIA] == 9
    assert {sku for sku, _ in copia(cena)} == {"a.novo", "b.inativo", "c.excluido"}
    assert limpeza.main(["--database", str(cena.database), "--desfazer"]) == 0
    assert gravado(cena)["a.novo"][1]["cest"] == "2106400"
