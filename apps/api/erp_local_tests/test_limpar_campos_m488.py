"""M-488 (05/12/2026) — a limpeza do dado gravado (limpar_campos_m488): simula por padrão; com
--gravar guarda a cópia, tira só as 23 chaves e pula as exceções (i) unidade das medidas diferente
de cm e (ii) peso bruto vazio ou zero com peso líquido; rodar de novo não estraga nada; --desfazer
devolve as chaves. Teste (f) do pedido: nenhum produto limpo tem as chaves e as medidas Real ficam
iguais. Só SQLite temporário, sem rede."""

import json

import pytest
from test_core import run

from app.erp_local import limpar_campos_m488 as limpeza
from app.erp_local import product_details
from app.erp_local.core import dumps

REAL = {
    "unit": "UN",
    "gtin": "",
    "gtin_tax": "",
    "status": "active",
    "height_cm": "5.000",
    "width_cm": "9.500",
    "length_cm": "17.000",
    "gross_weight_kg": "0.450",
    "short_description_html": "<p>Curta</p>",
}
ANTIGOS = {
    "description": "",
    "complementary_html": "",
    "brand": "",
    "location": "",
    "notes": "",
    "free_shipping": None,
    "expiry_date": "",
    "department": "",
    "crossdocking": None,
    "external_link": "",
    "video_url": "",
    "dun": [],
    "tags": [],
    "weight_kg": None,
    "voltage": "",
    "condition": "new",
    "production": "own",
    "volumes": 1,
    "items_per_box": "1.000",
    "dimension_unit": "cm",
    "net_weight_kg": "0.400",
    "stock_min": "30.000",
    "stock_max": None,
}
# código → (versão, dado gravado antes da M-488)
CENA = {
    "a.ativo": (3, {**REAL, **ANTIGOS}),
    "b.inativo": (1, {**REAL, "status": "inactive", "brand": "Marca", "tags": ["Azul"]}),
    "c.excluido": (2, {**REAL, "status": "deleted", "net_weight_kg": "1.000", "volumes": 1}),
    "d.metro": (1, {**REAL, **ANTIGOS, "dimension_unit": "m"}),
    "e.sem.bruto": (1, {**REAL, "gross_weight_kg": None, "net_weight_kg": "0.500"}),
    "f.bruto.zero": (1, {**REAL, "gross_weight_kg": "0.000", "net_weight_kg": "0"}),
    "g.ja.limpo": (4, dict(REAL)),
    "h.mm.sem.bruto": (
        1,
        {**REAL, "dimension_unit": "mm", "gross_weight_kg": "", "net_weight_kg": "2"},
    ),
}
LIMPOS = {"a.ativo", "b.inativo", "c.excluido"}
EXCECOES = {"d.metro", "e.sem.bruto", "f.bruto.zero", "h.mm.sem.bruto"}


@pytest.fixture
def cena(erp):
    for sku in CENA:
        run(erp, "product.create", {"sku": sku, "name": "Produto " + sku})
    with erp.connection() as db:
        for sku, (version, data) in CENA.items():
            db.execute(
                "INSERT OR REPLACE INTO product_details VALUES (?,?,?,?)",
                (sku, version, dumps(data), "2026-11-05T00:00:00Z"),
            )
            db.execute(
                "INSERT INTO product_details_history VALUES (?,?,?,?,?)",
                (sku, version, dumps(data), "carga antiga", "2026-11-05T00:00:00Z"),
            )
    return erp


def gravado(erp):
    with erp.connection() as db:
        return {
            r["sku"]: (r["version"], json.loads(r["data"]), r["updated_at"])
            for r in db.execute("SELECT * FROM product_details")
        }


def tabelas(erp):
    with erp.connection() as db:
        return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def historico(erp):
    with erp.connection() as db:
        return [tuple(r) for r in db.execute("SELECT * FROM product_details_history ORDER BY 1,2")]


def copia(erp):
    with erp.connection() as db:
        return {
            r["sku"]: (r["version"], json.loads(r["data"]), r["copied_at"])
            for r in db.execute(f"SELECT * FROM {limpeza.COPIA}")  # noqa: S608
        }


def test_simular_so_le_e_mostra_as_contas_e_as_excecoes(cena, capsys):
    antes, hist = gravado(cena), historico(cena)
    assert limpeza.main(["--database", str(cena.database)]) == 0
    saida = capsys.readouterr().out
    assert gravado(cena) == antes and historico(cena) == hist
    assert limpeza.COPIA not in tabelas(cena)
    linhas = {line.split()[0]: line.split()[1:] for line in saida.splitlines() if line.strip()}
    # chave: ativos | inativos | excluídos | com valor
    assert linhas["net_weight_kg"] == ["5", "0", "1", "6"]
    assert linhas["brand"] == ["2", "1", "0", "1"]
    assert linhas["dimension_unit"] == ["3", "0", "0", "3"]
    assert linhas["stock_max"] == ["2", "0", "0", "0"]
    assert linhas["tags"] == ["2", "1", "0", "1"]
    assert "d.metro (ativo): unidade=m comprimento=17.000 largura=9.500 altura=5.000" in saida
    assert "h.mm.sem.bruto (ativo): unidade=mm" in saida
    assert "e.sem.bruto (ativo): peso bruto=(vazio) peso líquido=0.500" in saida
    assert "f.bruto.zero (ativo): peso bruto=0.000 peso líquido=0" in saida
    assert "h.mm.sem.bruto (ativo): peso bruto=(vazio) peso líquido=2" in saida
    assert "Exceção (i) — unidade das medidas diferente de cm (2 produtos" in saida
    assert "Exceção (ii) — peso bruto vazio ou zero com peso líquido (3 produtos" in saida
    assert "Seriam limpos: 3 produtos (1 ativos, 1 inativos, 1 excluídos)." in saida
    assert "SIMULAÇÃO: nada foi gravado." in saida
    assert "g.ja.limpo" not in saida


def test_gravar_guarda_a_copia_limpa_so_as_23_chaves_e_pula_as_excecoes(cena, capsys):
    """(f) Nenhum produto limpo tem as chaves; as medidas Real (e o resto) ficam iguais."""
    antes, hist = gravado(cena), historico(cena)
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 0
    saida = capsys.readouterr().out
    assert "GRAVADO: 3 produtos limpos" in saida and limpeza.COPIA in saida
    depois = gravado(cena)
    for sku in LIMPOS:
        version, data, updated_at = depois[sku]
        assert not set(data) & product_details.REMOVED_FIELDS, sku
        assert data == {k: v for k, v in antes[sku][1].items() if k in REAL}, sku
        assert (version, updated_at) == (antes[sku][0], antes[sku][2]), sku
        assert {k: data[k] for k in ("length_cm", "width_cm", "height_cm", "gross_weight_kg")} == {
            k: CENA[sku][1][k] for k in ("length_cm", "width_cm", "height_cm", "gross_weight_kg")
        }
    for sku in EXCECOES | {"g.ja.limpo"}:
        assert depois[sku] == antes[sku], sku
    # A cópia de antes, inteira, só dos que foram limpos; o histórico não muda.
    guardado = copia(cena)
    assert set(guardado) == LIMPOS
    for sku in LIMPOS:
        assert guardado[sku][:2] == (antes[sku][0], antes[sku][1])
    assert historico(cena) == hist
    # O ERP lê o produto limpo como sempre.
    with cena.connection() as db:
        assert product_details.details(db, "a.ativo") == {"version": 3, **REAL}


def test_rodar_de_novo_nao_estraga_nada(cena, capsys):
    limpeza.main(["--database", str(cena.database), "--gravar"])
    primeira, guardado = gravado(cena), copia(cena)
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 0
    saida = capsys.readouterr().out
    assert "GRAVADO: 0 produtos limpos" in saida
    assert "d.metro" in saida and "e.sem.bruto" in saida  # as exceções continuam listadas
    assert gravado(cena) == primeira and copia(cena) == guardado
    limpeza.main(["--database", str(cena.database)])
    assert "Seriam limpos: 0 produtos" in capsys.readouterr().out


def test_salvar_depois_e_desfazer_devolve_so_as_chaves(cena, capsys):
    antes = gravado(cena)
    limpeza.main(["--database", str(cena.database), "--gravar"])
    # Depois da limpeza alguém salva o a.ativo pela ficha (peso novo).
    run(cena, "product.update", {"sku": "a.ativo", "version": 3, "data": {"gross_weight_kg": "1"}})
    assert limpeza.main(["--database", str(cena.database), "--desfazer"]) == 0
    assert "Desfeito: 3 produtos" in capsys.readouterr().out
    depois = gravado(cena)
    assert depois["a.ativo"][1] == {**antes["a.ativo"][1], "gross_weight_kg": "1.000"}
    for sku in ("b.inativo", "c.excluido"):
        assert depois[sku][1] == antes[sku][1]
    for sku in EXCECOES:
        assert depois[sku] == antes[sku]
    # Desfazer duas vezes = uma.
    limpeza.main(["--database", str(cena.database), "--desfazer"])
    assert gravado(cena) == depois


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


def test_salvar_antes_da_limpeza_nao_tira_as_chaves_nem_as_excecoes(cena, capsys):
    """Revisão da M-488: entre publicar e rodar o --gravar, salvar na ficha ou a situação vinda do
    Bling não tira as 23 chaves (nem muda): a limpeza ainda guarda a cópia e lista as exceções, e
    as exceções continuam com as chaves depois de salvas de novo."""
    antes = gravado(cena)
    run(cena, "product.update", {"sku": "a.ativo", "version": 3, "data": {"name": "Outro"}})
    run(cena, "product.update", {"sku": "d.metro", "version": 1, "data": {"brand": "Nova"}})
    run(
        cena,
        "catalog.follow.status",
        {"sku": "e.sem.bruto", "status": "inactive", "source_status": "I"},
    )
    depois = gravado(cena)
    for sku in ("a.ativo", "d.metro", "e.sem.bruto"):
        assert depois[sku][0] == antes[sku][0] + 1, sku
        removidas = {k: v for k, v in antes[sku][1].items() if k in product_details.REMOVED_FIELDS}
        assert {k: v for k, v in depois[sku][1].items() if k in removidas} == removidas, sku
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 0
    saida = capsys.readouterr().out
    assert "GRAVADO: 3 produtos limpos" in saida
    assert "d.metro (ativo): unidade=m" in saida
    assert "e.sem.bruto (inativo): peso bruto=(vazio) peso líquido=0.500" in saida
    guardado = copia(cena)
    assert guardado["a.ativo"][0] == 4
    assert {k: guardado["a.ativo"][1][k] for k in ANTIGOS} == ANTIGOS
    # A exceção salva de novo depois da limpeza continua como estava.
    run(cena, "product.update", {"sku": "d.metro", "version": 2, "data": {"name": "De novo"}})
    metro = gravado(cena)["d.metro"][1]
    assert {k: metro[k] for k in ANTIGOS} == {**ANTIGOS, "dimension_unit": "m"}


def test_troca_de_codigo_leva_a_copia_e_o_desfazer_devolve_no_codigo_novo(cena):
    """A troca de código (catalog_follow.move_code, do product.rename e do robô do Bling) leva a
    linha da cópia junto: o --desfazer devolve as chaves ao produto já com o código novo."""
    from app.erp_local import catalog_follow

    antes = gravado(cena)
    limpeza.main(["--database", str(cena.database), "--gravar"])
    with cena.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        moved = catalog_follow.move_code(db, "a.ativo", "a.novo")
        db.commit()
    assert moved["tables"][limpeza.COPIA] == 1
    assert "a.novo" in copia(cena) and "a.ativo" not in copia(cena)
    assert limpeza.main(["--database", str(cena.database), "--desfazer"]) == 0
    assert gravado(cena)["a.novo"][1] == antes["a.ativo"][1]
