"""M-1008 (Prévia 177, Fase 1, item 4): the invoice reads the buyer and the delivery address kept
here by the number the store sells under (Bling's numeroloja), to compare with Bling until the
switch. Read only: no store is read, nothing is written, and the route answers in consulta.
Names, documents and addresses below are invented."""

import json

import pytest
from fastapi.testclient import TestClient
from test_store_sales_lista import LOCAL, account, buyer, sale

from app.erp_local import consulta, recipient_capture, store_sales_docs
from app.erp_local.api import create_app
from app.erp_local.core import ERPError

ROTA = "/api/erp-local/store-sales/comprador-por-numero"
LOJA_A, LOJA_B = "conta-a", "conta-b"


def ler(erp, numbers):
    with erp.connection() as db:
        before = db.total_changes
        reply = store_sales_docs.buyers_by_number(db, numbers)
        assert db.total_changes == before, "só lê"
    return reply["sales"]


def test_a_venda_achada_traz_o_comprador_e_o_endereco_como_a_janela(erp):
    account(erp, "shopee", LOJA_A, "loja a")
    sale(erp, "shopee", LOJA_A, "S100", "READY_TO_SHIP", [("demo.aparelho", 1)])
    buyer(erp, "shopee", LOJA_A, "S100", "Comprador Inventado", "01310100")
    (venda,) = ler(erp, ["S100"]).values()
    assert venda["state"] == "found" and venda["ready"] is True and venda["manual"] is False
    assert venda["channel"] == "shopee" and venda["store"] == LOJA_A
    assert venda["orders"] == ["S100"] and venda["missing"] == []
    assert venda["buyer"] == {"name": "Comprador Inventado", "document": "12345678909"}
    assert venda["recipient"]["postal_code"] == "01310100"
    assert venda["recipient"]["street"] == "Rua Augusta"
    with erp.connection() as db:
        janela = store_sales_docs.detail(db, "shopee", LOJA_A, "S100")
    assert (janela["buyer"], janela["recipient"]) == (venda["buyer"], venda["recipient"])


def test_o_carrinho_do_ml_e_achado_pelo_numero_do_pacote(erp):
    """O número da venda é o pack_id (native_ingest.sale_number); o pedido de dentro não é a venda."""
    account(erp, "ml", LOJA_A, "ml a")
    sale(erp, "ml", LOJA_A, "O1", "paid", [("demo.aparelho", 1)], pack="2000999")
    sale(erp, "ml", LOJA_A, "O2", "paid", [("demo.aparelho", 1)], pack="2000999")
    buyer(erp, "ml", LOJA_A, "O2", "Comprador do Pacote", "01001000")
    vendas = ler(erp, ["2000999", "O1"])
    assert vendas["2000999"]["state"] == "found"
    assert vendas["2000999"]["orders"] == ["O1", "O2"]
    assert vendas["2000999"]["buyer"]["name"] == "Comprador do Pacote"
    assert vendas["O1"] == {"state": "not_found"}


def test_o_pacote_numerico_do_json_casa_com_o_numero_em_texto(erp):
    account(erp, "ml", LOJA_A, "ml a")
    sale(erp, "ml", LOJA_A, "O3", "paid", [("demo.aparelho", 1)], pack=2000000012345678)
    buyer(erp, "ml", LOJA_A, "O3", "Comprador Numerico", "01001000")
    assert ler(erp, ["2000000012345678"])["2000000012345678"]["state"] == "found"


def test_nao_achada_e_ambigua_nao_trazem_dado(erp):
    account(erp, "shopee", LOJA_A, "loja a")
    account(erp, "shopee", LOJA_B, "loja b")
    sale(erp, "shopee", LOJA_A, "DUP1", "READY_TO_SHIP", [("demo.aparelho", 1)])
    sale(erp, "shopee", LOJA_B, "DUP1", "READY_TO_SHIP", [("demo.aparelho", 1)], version=1)
    buyer(erp, "shopee", LOJA_A, "DUP1", "Comprador A", "01001000")
    vendas = ler(erp, ["DUP1", "NAO-EXISTE"])
    assert vendas["DUP1"] == {"state": "ambiguous", "accounts": 2}
    assert vendas["NAO-EXISTE"] == {"state": "not_found"}


def test_leitura_incompleta_vem_com_ready_falso_e_sem_leitura_diz_que_falta(erp):
    account(erp, "shopee", LOJA_A, "loja a")
    sale(erp, "shopee", LOJA_A, "S200", "READY_TO_SHIP", [("demo.aparelho", 1)])
    sale(erp, "shopee", LOJA_A, "S201", "READY_TO_SHIP", [("demo.aparelho", 1)])
    buyer(erp, "shopee", LOJA_A, "S200", "Comprador Incompleto", "", ready=0)
    vendas = ler(erp, ["S200", "S201"])
    assert vendas["S200"]["state"] == "found" and vendas["S200"]["ready"] is False
    assert vendas["S201"]["ready"] is False and vendas["S201"]["buyer"] == {}
    assert vendas["S201"]["missing"] == ["comprador não guardado"]


def test_a_correcao_feita_na_janela_e_a_que_vem(erp):
    account(erp, "shopee", LOJA_A, "loja a")
    sale(erp, "shopee", LOJA_A, "S300", "READY_TO_SHIP", [("demo.aparelho", 1)])
    buyer(erp, "shopee", LOJA_A, "S300", "Comprador Errado", "01310100")
    recipient_capture.correct(
        erp, "shopee", LOJA_A, "S300", {"buyer": {"name": "Comprador Certo"}}, "Marco"
    )
    (venda,) = ler(erp, ["S300"]).values()
    assert venda["manual"] is True and venda["buyer"]["name"] == "Comprador Certo"


@pytest.mark.parametrize(
    "numbers", [None, "S1", [], [""], [{"n": 1}], ["x" * 121], [str(n) for n in range(201)]]
)
def test_recusa_o_que_nao_e_lista_de_ate_200_numeros(erp, numbers):
    with erp.connection() as db, pytest.raises(ERPError) as recusa:
        store_sales_docs.buyers_by_number(db, numbers)
    assert recusa.value.code == "numbers_invalid" and recusa.value.status == 422


def test_200_numeros_passam_e_o_repetido_conta_uma_vez(erp):
    vendas = ler(erp, [str(n) for n in range(200)])
    assert len(vendas) == 200
    assert list(ler(erp, ["7", "7", 7])) == ["7"]


def test_a_rota_responde_no_modo_consulta_e_nao_grava(tmp_path, monkeypatch):
    monkeypatch.setenv(consulta.ENV, "1")
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        account(erp, "shopee", LOJA_A, "loja a")
        sale(erp, "shopee", LOJA_A, "S400", "READY_TO_SHIP", [("demo.aparelho", 1)])
        buyer(erp, "shopee", LOJA_A, "S400", "Comprador Inventado", "01310100")
        with erp.connection() as db:
            eventos = db.execute("SELECT count(*) FROM events").fetchone()[0]
        reply = c.post(ROTA, json={"numbers": ["S400", "S999"]}, headers=LOCAL)
        assert reply.status_code == 200, reply.text
        vendas = reply.json()["sales"]
        assert vendas["S400"]["buyer"]["name"] == "Comprador Inventado"
        assert vendas["S999"] == {"state": "not_found"}
        muitos = c.post(ROTA, json={"numbers": [str(n) for n in range(201)]}, headers=LOCAL)
        assert muitos.status_code == 422 and muitos.json()["code"] == "numbers_invalid"
        # Sem o cabeçalho da página local, como todo POST do ERP.
        assert c.post(ROTA, json={"numbers": ["S400"]}).status_code == 403
        with erp.connection() as db:
            assert db.execute("SELECT count(*) FROM events").fetchone()[0] == eventos
    assert ROTA in consulta.READ_POSTS and not consulta.refuses("POST", ROTA)


def test_quem_so_acompanha_pode_ler_e_a_correcao_segue_fechada(tmp_path, monkeypatch):
    """Atrás do portão (ERP_TRUST_PROXY): a nota chama como uma pessoa comum, igual à lista."""
    from app.erp_local import access

    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    assert access.follows(ROTA) and not access.follows("/api/erp-local/store-sales/comprador")
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        quem = {**LOCAL, "X-ERP-Actor": "davinci-api/pedidos-consulta", "X-ERP-Role": "user"}
        reply = c.post(ROTA, json={"numbers": ["S1"]}, headers=quem)
        assert reply.status_code == 200, reply.text
        assert json.dumps(reply.json()) == json.dumps({"sales": {"S1": {"state": "not_found"}}})
