"""M-1019 (Prévia 178, 17/12/2026): o quadro do produto recebe, no campo `pedidos` de
GET /api/erp-local/stock-movements, a plataforma e o número do pedido NA PLATAFORMA de cada pedido
que a resposta leva (as vendas do histórico, as linhas da reserva e o Reservado em)."""

import json
import sqlite3

from fastapi.testclient import TestClient

from app.erp_local import bling_mirror, bling_objects, pedido_plataforma
from app.erp_local.api import create_app

OBSERVACOES = (
    "CREATE TABLE native_order_observations (id TEXT PRIMARY KEY, read_digest TEXT,"
    " channel TEXT NOT NULL, store TEXT NOT NULL, external_id TEXT NOT NULL,"
    " updated_at TEXT NOT NULL, captured_at TEXT NOT NULL, data TEXT NOT NULL)"
)


def _espelho(db, *linhas):
    db.executescript(bling_mirror.SCHEMA)
    db.executemany("INSERT INTO bling_mirror_orders VALUES (?,?,'9')", linhas)


def _objetos(db, *linhas):
    db.executescript(bling_objects.SCHEMA)
    db.executemany(
        "INSERT INTO bling_object_orders(order_id,number,store,store_number,channel,objects,"
        "read_at) VALUES (?,?,?,?,?,'[]','x')",
        [
            (f"b{numero}-{i}", numero, loja, None, canal)
            for i, (numero, canal, loja) in enumerate(linhas)
        ],
    )


def _observacoes(db, *linhas):
    db.execute(OBSERVACOES)
    db.executemany(
        "INSERT INTO native_order_observations VALUES (?,NULL,?,?,?,'x','x','{}')",
        [(f"o{i}", canal, "loja", externo) for i, (externo, canal) in enumerate(linhas)],
    )


def _banco():
    db = sqlite3.connect(":memory:")
    _espelho(
        db,
        ("PO-029-00323067044470795", "314893"),  # Temu, pela cópia dos Objetos
        ("2612162AWPSD54", "314711"),  # Shopee, só na leitura das contas
        ("2000016107271005", "309407"),  # ML de carrinho: o pack
        ("PO-211-0001", "330300"),  # sem canal: "PO-" é Temu
        ("330400", "330400"),  # número igual ao do Bling
        ("ABC-1", "330600"),  # canal que não se sabe
        ("TT-1", "330800"),  # Objetos sem canal; a conta diz TikTok
    )
    _objetos(
        db,
        ("314893", "temu", "206288707"),
        ("309407", "ML", "1"),
        ("330400", "shopee", "2"),
        ("330800", None, "3"),
    )
    _observacoes(db, ("2612162AWPSD54", "shopee"), ("TT-1", "tiktok"))
    return db


def test_dos_pedidos_canal_nome_e_numero_na_plataforma():
    db = _banco()
    numeros = ["314893", "314711", "309407", "330300", "330400", "330600", "330700", "330800"]
    assert pedido_plataforma.dos_pedidos(db, [*numeros, None, "", "314893"]) == {
        "314893": {
            "canal": "temu",
            "plataforma": "Temu",
            "numero_loja": "PO-029-00323067044470795",
        },
        "314711": {"canal": "shopee", "plataforma": "Shopee", "numero_loja": "2612162AWPSD54"},
        "309407": {"canal": "ml", "plataforma": "ML", "numero_loja": "2000016107271005"},
        "330300": {"canal": "temu", "plataforma": "Temu", "numero_loja": "PO-211-0001"},
        "330800": {"canal": "tiktok", "plataforma": "TikTok", "numero_loja": "TT-1"},
    }
    assert pedido_plataforma.dos_pedidos(db, []) == {}


def test_o_nome_e_o_do_cadastro_plataforma():
    db = _banco()
    db.execute("CREATE TABLE reference_rows (kind TEXT, key TEXT, data TEXT)")
    db.execute(
        "INSERT INTO reference_rows VALUES ('plataformas','temu',?)",
        (json.dumps({"codigo": "temu", "nome": "Temu Brasil", "ordem": 1}),),
    )
    assert pedido_plataforma.dos_pedidos(db, ["314893"])["314893"]["plataforma"] == "Temu Brasil"


def test_leitura_leve_em_pedacos_e_as_contas_so_para_o_que_falta(monkeypatch):
    db = _banco()
    lidas = []
    db.set_trace_callback(lidas.append)
    monkeypatch.setattr(pedido_plataforma, "PEDACO", 3)
    pedido_plataforma.dos_pedidos(db, ["314893", "314711", "309407", "330300", "330800"])
    espelho = [s for s in lidas if "bling_mirror_orders" in s]
    objetos = [s for s in lidas if "bling_object_orders" in s]
    contas = [s for s in lidas if "native_order_observations" in s]
    assert (len(espelho), len(objetos)) == (2, 2), lidas  # 5 números em pedaços de 3
    # A mesma ordem sempre (dois Objetos do mesmo número: o 1º com canal vale).
    assert all("ORDER BY number, order_id" in s for s in objetos), objetos
    # A leitura das contas (que varre o índice) só para os 2 sem canal nos Objetos; o "PO-" sem
    # canal (330300) é Temu sem ler nada (revisão, 17/12/2026).
    assert len(contas) == 1 and contas[0].count("'") == 4, contas
    assert "PO-211-0001" not in contas[0]
    lidas.clear()
    pedido_plataforma.dos_pedidos(db, ["314893", "309407"])
    assert not [s for s in lidas if "native_order_observations" in s], "os Objetos bastaram"


def test_sem_as_tabelas_ou_com_erro_nada_cai():
    sem_nada = sqlite3.connect(":memory:")
    assert pedido_plataforma.dos_pedidos(sem_nada, ["314893"]) == {}
    so_espelho = sqlite3.connect(":memory:")
    _espelho(so_espelho, ("PO-1", "1"), ("X-2", "2"))
    # Sem os Objetos e sem a leitura das contas: só o "PO-".
    assert pedido_plataforma.dos_pedidos(so_espelho, ["1", "2"]) == {
        "1": {"canal": "temu", "plataforma": "Temu", "numero_loja": "PO-1"}
    }


def test_a_rota_manda_os_pedidos_so_dos_numeros_da_resposta(tmp_path, monkeypatch):
    """O histórico (vendas e linhas da reserva) e o Reservado em; os campos de hoje iguais."""
    from test_reserva_pedidos import Davinci, ligar, produto, rodar

    monkeypatch.delenv("ERP_ESTOQUE_PONTE", raising=False)
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    produto(erp, "a1", 5)
    ligar(erp)
    dv = Davinci()
    for n in range(1, 106):
        dv.pedido(n, "6", numero=str(312000 + n))
    rodar(erp, dv)
    dv.troca(1, 6, 15)  # 312001 sai da reserva
    rodar(erp, dv)
    with erp.connection() as db:
        _espelho(db, ("2612162AWPSD54", "312001"), ("PO-029-1", "312105"), ("ML-9", "312104"))
        _objetos(db, ("312001", "shopee", "1"), ("312104", "ml", "2"))
        db.commit()
    pedidos = []
    original = pedido_plataforma.dos_pedidos

    def anotar(db, numeros):
        pedidos.append(set(numeros))
        return original(db, numeros)

    monkeypatch.setattr(pedido_plataforma, "dos_pedidos", anotar)
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    data = c.get("/api/erp-local/stock-movements", params={"sku": "a1"}).json()
    assert data["pedidos"] == {
        "312001": {"canal": "shopee", "plataforma": "Shopee", "numero_loja": "2612162AWPSD54"},
        "312104": {"canal": "ml", "plataforma": "ML", "numero_loja": "ML-9"},
        "312105": {"canal": "temu", "plataforma": "Temu", "numero_loja": "PO-029-1"},
    }
    # Só os números que vão na resposta, uma leitura por abertura.
    na_resposta = (
        {o["number"] for i in data["items"] for o in i["orders"]}
        | {i["pedido"] for i in data["items"] if i.get("pedido")}
        | {h["number"] for h in data["reserving"]}
    )
    assert pedidos == [na_resposta]
    assert "312001" in {i.get("pedido") for i in data["items"]}
    assert "312001" not in {h["number"] for h in data["reserving"]}
    # Os campos de hoje continuam (o texto gravado da reserva não muda).
    assert set(data) == {
        "items",
        "total",
        "bling",
        "reserving",
        "entries",
        "exits",
        "sku",
        "depot",
        "pedidos",
    }
    assert data["items"][0]["reason"] == "Reserva pedido 312001 saiu: Em aberto → Em andamento"


def test_a_leitura_quebrada_devolve_vazio_e_a_rota_sem_pedidos_tambem(tmp_path, monkeypatch):
    def quebra(*_a):
        raise sqlite3.OperationalError("disk I/O error")

    db = _banco()
    monkeypatch.setattr(pedido_plataforma, "_ler", quebra)
    assert pedido_plataforma.dos_pedidos(db, ["314893"]) == {}
    app = create_app(tmp_path / "erp.sqlite3")
    app.state.erp.command("seed", "demo.seed", {})
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    reply = c.get("/api/erp-local/stock-movements", params={"sku": "demo.aparelho"})
    assert reply.status_code == 200 and reply.json()["pedidos"] == {}
    assert reply.json()["items"], "o histórico vem igual"
    # Revisão (17/12/2026): nem a conexão nova presa ("database is locked") derruba a rota.

    def presa(*_a):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(pedido_plataforma, "dos_pedidos", presa)
    reply = c.get("/api/erp-local/stock-movements", params={"sku": "demo.aparelho"})
    assert reply.status_code == 200 and reply.json()["pedidos"] == {}
    assert reply.json()["items"]
