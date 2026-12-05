"""M-491 (05/12/2026) — as imagens do produto saíram do ERP (images.rows; as fotos que valem são as
do DaVinci) e a limpeza do dado gravado (limpar_imagens_m491): simula por padrão; com --gravar
guarda a cópia (código → conteúdo) dos que têm imagem e grava a lista vazia em todos numa versão
nova com a linha no histórico; rodar de novo não estraga nada; --desfazer devolve. Testes do pedido:
Salvar, Clonar e Novo produto sem erro (com "images" chegando, ignorado), o produto lido sem
images (state, /full, lista de fora), nenhum produto com images.rows depois da limpeza e a
biblioteca de arquivos igual. Só SQLite temporário, sem rede."""

import hashlib
import json

import pytest
from test_api import client
from test_core import run

from app.erp_local import limpar_imagens_m491 as limpeza
from app.erp_local import release
from app.erp_local.core import ERPError, dumps

ANTES = "2026-11-05T00:00:00Z"
# id → nome do arquivo (a biblioteca, que fica)
ARQUIVOS = {
    "11111111-1111-4111-8111-111111111111": "frente.png",
    "22222222-2222-4222-8222-222222222222": "costas.png",
    "33333333-3333-4333-8333-333333333333": "lado.png",
}
FRENTE, COSTAS, LADO = ARQUIVOS
# código → (situação, versão das imagens, lista gravada); None = sem a linha em product_images
CENA = {
    "a.ativo": ("active", 2, [{"id": FRENTE, "alt": "Frente"}, {"id": COSTAS, "alt": ""}]),
    "b.inativo": ("inactive", 1, [{"id": LADO, "alt": "Lado"}]),
    "c.excluido": ("deleted", 3, [{"id": FRENTE, "alt": ""}]),
    "d.vazio": ("active", 4, []),
    "e.sem.linha": ("active", None, None),
}
LIMPOS = {"a.ativo", "b.inativo", "c.excluido"}


def biblioteca(db):
    for identifier, nome in ARQUIVOS.items():
        corpo = nome.encode()
        db.execute(
            "INSERT OR IGNORE INTO catalog_image_assets VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                identifier,
                hashlib.sha256(corpo).hexdigest(),
                "PNG",
                8,
                6,
                len(corpo),
                nome,
                corpo,
                ANTES,
                None,
            ),
        )


def imagens_antigas(db, sku, version, lista):
    """Imagens gravadas antes da M-491 (como o product.images.save gravava), com o histórico."""
    for v in range(1, version + 1):
        dado = dumps(lista if v == version else [{"id": LADO, "alt": "velha"}])
        db.execute(
            "INSERT INTO product_image_history VALUES (?,?,?,?,?,?)",
            (sku, v, dado, "Foto", None, ANTES),
        )
    db.execute("INSERT INTO product_images VALUES (?,?,?,?)", (sku, version, dumps(lista), ANTES))


@pytest.fixture
def cena(erp):
    for sku in CENA:
        run(erp, "product.create", {"sku": sku, "name": "Produto " + sku})
    with erp.connection() as db:
        biblioteca(db)
        for sku, (situacao, version, lista) in CENA.items():
            db.execute(
                "INSERT OR REPLACE INTO product_details VALUES (?,?,?,?)",
                (sku, 1, dumps({"status": situacao}), ANTES),
            )
            if lista is not None:
                imagens_antigas(db, sku, version, lista)
    return erp


def gravado(erp):
    with erp.connection() as db:
        return {
            r["sku"]: (r["version"], json.loads(r["data"]))
            for r in db.execute("SELECT * FROM product_images")
        }


def historico(erp):
    with erp.connection() as db:
        return [
            (r["sku"], r["version"], json.loads(r["data"]), r["reason"])
            for r in db.execute("SELECT * FROM product_image_history ORDER BY sku,version")
        ]


def arquivos(erp):
    with erp.connection() as db:
        return [tuple(r) for r in db.execute("SELECT * FROM catalog_image_assets ORDER BY id")]


def tabelas(erp):
    with erp.connection() as db:
        return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def copia(erp):
    with erp.connection() as db:
        return {
            r["sku"]: (json.loads(r["data"]), r["version"])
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


def test_simular_so_le_e_mostra_as_contas_e_a_copia(cena, capsys):
    antes, hist = gravado(cena), historico(cena)
    assert limpeza.main(["--database", str(cena.database)]) == 0
    saida = capsys.readouterr().out
    assert gravado(cena) == antes and historico(cena) == hist
    assert limpeza.COPIA not in tabelas(cena)
    linhas = contas(saida)
    assert linhas["images.rows preenchido (produtos)"] == [1, 1, 1, 3]
    assert linhas["fotos nesses produtos"] == [2, 1, 1, 4]
    assert f"Cópia (código → conteúdo) que vai para {limpeza.COPIA}: 3 produtos" in saida
    assert "a.ativo (ativo): frente.png, costas.png" in saida
    assert "b.inativo (inativo): lado.png" in saida
    assert "c.excluido (excluído): frente.png" in saida
    assert "Seriam limpos: 3 produtos (1 ativos, 1 inativos, 1 excluídos)." in saida
    assert "SIMULAÇÃO: nada foi gravado." in saida
    assert "d.vazio" not in saida and "e.sem.linha" not in saida


def test_gravar_guarda_a_copia_e_nenhum_produto_fica_com_imagem(cena, capsys):
    antes, hist, biblioteca_antes = gravado(cena), historico(cena), arquivos(cena)
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 0
    saida = capsys.readouterr().out
    assert "GRAVADO: 3 produtos ficaram sem imagem." in saida and limpeza.COPIA in saida
    depois = gravado(cena)
    # Nenhum produto com images.rows (ativos, inativos e excluídos).
    assert {sku: lista for sku, (_, lista) in depois.items()} == dict.fromkeys(depois, [])
    for sku in LIMPOS:
        assert depois[sku][0] == antes[sku][0] + 1
    assert depois["d.vazio"] == antes["d.vazio"] and "e.sem.linha" not in depois
    # A cópia (código → conteúdo) só dos que tinham imagem, com a versão de antes.
    assert copia(cena) == {sku: (antes[sku][1], antes[sku][0]) for sku in LIMPOS}
    # O histórico: as versões antigas como eram e uma linha nova da limpeza em cada limpo.
    novo = historico(cena)
    assert [linha for linha in novo if linha[3] != limpeza.MOTIVO] == hist
    assert {(s, v, json.dumps(d)) for s, v, d, m in novo if m == limpeza.MOTIVO} == {
        (sku, antes[sku][0] + 1, "[]") for sku in LIMPOS
    }
    # A biblioteca de arquivos fica igual; a verificação do banco continua boa.
    assert arquivos(cena) == biblioteca_antes
    conferido = release.inspect_database(cena.database)
    assert conferido["ledger_ok"] and not conferido["issues"]


def test_rodar_de_novo_nao_estraga_nada(cena, capsys):
    limpeza.main(["--database", str(cena.database), "--gravar"])
    primeira, guardado, hist = gravado(cena), copia(cena), historico(cena)
    assert limpeza.main(["--database", str(cena.database), "--gravar"]) == 0
    assert "GRAVADO: 0 produtos ficaram sem imagem." in capsys.readouterr().out
    assert gravado(cena) == primeira and copia(cena) == guardado and historico(cena) == hist
    limpeza.main(["--database", str(cena.database)])
    saida = capsys.readouterr().out
    assert "Seriam limpos: 0 produtos" in saida
    assert contas(saida)["images.rows preenchido (produtos)"] == [0, 0, 0, 0]


def test_salvar_novo_e_clonar_aceitam_images_e_nao_gravam(cena):
    """Salvar (product.update), Novo produto (product.create) e Clonar sem erro: o "images" que
    ainda chegar, de qualquer jeito, é ignorado em silêncio; o que estava gravado fica como estava
    até a limpeza; o Clonar não leva imagem; o comando que gravava imagens saiu."""
    antes, hist = gravado(cena), historico(cena)
    run(
        cena,
        "product.update",
        {
            "sku": "a.ativo",
            "version": 1,
            "data": {"name": "Outro nome"},
            "images": {"version": 0, "rows": [{"id": LADO, "alt": ""}], "reason": "Ficha antiga"},
        },
    )
    run(cena, "product.update", {"sku": "b.inativo", "version": 1, "data": {}, "images": "x"})
    run(cena, "product.create", {"sku": "novo.m491", "name": "Novo", "images": {"rows": []}})
    run(cena, "product.clone", {"sku": "a.ativo", "new_sku": "a.clone", "name": "Clone"})
    assert gravado(cena) == antes and historico(cena) == hist
    produtos = {p["sku"]: p for p in cena.snapshot()["products"]}
    assert produtos["a.ativo"]["name"] == "Outro nome"
    assert {"novo.m491", "a.clone"} <= set(produtos)
    assert all("images" not in p for p in produtos.values())
    with pytest.raises(ERPError) as recusa:
        run(
            cena,
            "product.images.save",
            {"sku": "a.ativo", "version": 2, "rows": [], "reason": "Tirar"},
        )
    assert recusa.value.code == "unsupported_command"
    assert gravado(cena) == antes
    # Depois da limpeza, do mesmo jeito: nada volta.
    limpeza.main(["--database", str(cena.database), "--gravar"])
    run(
        cena,
        "product.update",
        {"sku": "a.ativo", "version": 2, "data": {}, "images": {"rows": [{"id": FRENTE}]}},
    )
    assert gravado(cena)["a.ativo"] == (antes["a.ativo"][0] + 1, [])


def test_o_produto_lido_nao_tem_images_em_nenhum_leitor(tmp_path):
    """O state (a lista leve), o /full e a lista de fora (products/list) não levam imagem, também
    de um produto ainda não limpo."""
    with client(tmp_path) as c:
        erp = c.app.state.erp
        run(erp, "demo.seed", {})
        with erp.connection() as db:
            biblioteca(db)
            imagens_antigas(db, "demo.aparelho", 1, [{"id": FRENTE, "alt": "Frente"}])
        state = c.get("/api/erp-local/state").json()
        leve = next(p for p in state["products"] if p["sku"] == "demo.aparelho")
        assert "images" not in leve and leve["light"]
        full = c.get("/api/erp-local/products/demo.aparelho/full").json()
        assert "images" not in full and full["sku"] == "demo.aparelho"
        listed = c.get("/api/erp-local/products/list?q=demo.aparelho").json()["items"]
        assert listed and all("image" not in item for item in listed)
        # O histórico das imagens não é mais lido por rota nenhuma; a biblioteca continua.
        assert c.get("/api/erp-local/products/demo.aparelho/images/history").status_code == 404
        assert c.get("/api/erp-local/catalog/images").json()["total"] == 3
        foto = c.get("/api/erp-local/catalog/images/" + FRENTE)
        assert foto.status_code == 200 and foto.content == b"frente.png"


def test_salvar_depois_e_desfazer_devolve_as_imagens(cena, capsys):
    antes = gravado(cena)
    limpeza.main(["--database", str(cena.database), "--gravar"])
    run(cena, "product.update", {"sku": "a.ativo", "version": 1, "data": {"name": "Novo nome"}})
    assert limpeza.main(["--database", str(cena.database), "--desfazer"]) == 0
    assert "Desfeito: 3 produtos voltaram a ter as imagens guardadas na cópia." in (
        capsys.readouterr().out
    )
    depois = gravado(cena)
    for sku in LIMPOS:
        assert depois[sku] == (antes[sku][0] + 2, antes[sku][1])
    assert depois["d.vazio"] == antes["d.vazio"]
    assert {r[3] for r in historico(cena) if r[0] == "a.ativo"} >= {
        limpeza.MOTIVO,
        limpeza.MOTIVO_DESFAZER,
    }
    assert release.inspect_database(cena.database)["ledger_ok"]
    # Desfazer duas vezes = uma.
    limpeza.main(["--database", str(cena.database), "--desfazer"])
    assert gravado(cena) == depois


def test_desfazer_sem_copia_para(cena, capsys):
    antes = gravado(cena)
    assert limpeza.main(["--database", str(cena.database), "--desfazer"]) == 1
    assert "Parei: Não há cópia guardada da M-491" in capsys.readouterr().err
    assert gravado(cena) == antes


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
    """A troca de código (catalog_follow.move_code, do product.rename e do robô do Bling) leva a
    linha da cópia junto: o --desfazer devolve as imagens ao produto já com o código novo."""
    from app.erp_local import catalog_follow

    antes = gravado(cena)
    limpeza.main(["--database", str(cena.database), "--gravar"])
    with cena.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        moved = catalog_follow.move_code(db, "a.ativo", "a.novo")
        db.commit()
    assert moved["tables"][limpeza.COPIA] == 1
    assert set(copia(cena)) == {"a.novo", "b.inativo", "c.excluido"}
    assert limpeza.main(["--database", str(cena.database), "--desfazer"]) == 0
    assert gravado(cena)["a.novo"][1] == antes["a.ativo"][1]
