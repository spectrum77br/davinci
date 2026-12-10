"""M-708 (10/12/2026): o que o livro da reserva tem de cada pedido, para a trava da NF em Ligado
(reserva_conferencia + GET /api/erp-local/estoque/reserva-pedidos/conferencia). Só lê.

A reserva de verdade (reserva_pedidos.rodada) roda sobre o DaVinci de mentira dos testes dela."""

import test_reserva_pedidos as tr
from fastapi.testclient import TestClient
from test_pedido_sem_armazem import armazens
from test_sem_armazem_base import migrar

from app.erp_local import reserva_conferencia as rc
from app.erp_local.api import create_app


def conferir(erp, *ids):
    with erp.connection() as db:
        return rc.conferencia(db, ids)


def test_reservado_naoreservado_e_sem_peca(erp):
    tr.produto(erp, "a1", 1)
    tr.ligar(erp)
    dv = tr.Davinci()
    dv.pedido(1001, "6", numero="501", itens=(("a1", 1),))
    dv.pedido(1002, "6", numero="502", itens=(("a1", 1),))
    dv.pedido(1003, "6", numero="503", itens=(("zz9", 1),))  # o Estoque não tem
    tr.rodar(erp, dv)
    r = conferir(erp, 1001, 1002, 1003, 1004)
    assert r["reserva"] == "ligada"
    p1, p3, p4 = r["pedidos"]["1001"], r["pedidos"]["1003"], r["pedidos"]["1004"]
    assert (p1["estado"], p1["numero"], p1["pecas"]) == ("viva", "501", {"a1": "1"})
    assert [(i["codigo"], i["quantidade"], i["resultado"], i["saida"]) for i in p1["itens"]] == [
        ("a1", "1", "pecas", None)
    ]
    # 1 peça, 2 pedidos: o Disponível −1 e os dois donos, para o FIFO.
    assert r["pecas"]["a1"]["codigo"] == "a1"
    assert r["pecas"]["a1"]["disponivel"] == "-1"
    assert [d["bling_id"] for d in r["pecas"]["a1"]["donos"]] == [1001, 1002]
    # O motor tentou e não achou a peça: o item diz qual e por quê; nada reservado.
    assert p3["estado"] == "viva" and p3["pecas"] == {}
    assert [(i["codigo"], i["resultado"]) for i in p3["itens"]] == [("zz9", "nao_encontrado")]
    # O pedido que o motor ainda não viu.
    assert (p4["estado"], p4["itens"], p4["pecas"]) == (None, [], {})


def test_com_saldo_nao_tem_donos(erp):
    tr.produto(erp, "a1", 5)
    tr.ligar(erp)
    dv = tr.Davinci()
    dv.pedido(1001, "6", itens=(("a1", 2),))
    tr.rodar(erp, dv)
    peca = conferir(erp, 1001)["pecas"]["a1"]
    assert peca == {"codigo": "a1", "disponivel": "3"}


def test_reserva_desligada_diz_a_posicao(erp):
    tr.produto(erp, "a1", 1)
    r = conferir(erp, 1001)
    assert r["reserva"] == "desligada"
    assert r["pedidos"]["1001"]["estado"] is None


def test_na_base_sem_o_armazem_a_peca_e_a_do_armazem_da_reserva(erp):
    # dg9: .ra 3 e .sp 8. O item sem o armazém (dg9) reserva no de maior Disponível (.sp).
    for sku, fisico in (("dg9.ra", 3), ("dg9.sp", 8)):
        tr.produto(erp, sku, fisico)
    armazens(erp)
    tr.ligar(erp)
    migrar(erp)
    dv = tr.Davinci()
    dv.pedido(2001, "6", itens=(("dg9", 2),))
    tr.rodar(erp, dv)
    r = conferir(erp, 2001)
    assert r["pedidos"]["2001"]["pecas"] == {"dg9@.sp": "2"}
    # O item aberto sem o armazém guarda de onde o pedido dizia sair (sem Flex: ""), para o
    # DaVinci ver quando o Flex muda (reserva_pedidos._mudou_saida).
    assert r["pedidos"]["2001"]["itens"][0]["saida"] == ""
    assert r["pecas"]["dg9@.sp"] == {"codigo": "dg9.sp", "disponivel": "6"}


def test_a_rota_so_le_e_recusa_o_que_nao_e_numero(erp):
    tr.produto(erp, "a1", 1)
    tr.ligar(erp)
    dv = tr.Davinci()
    dv.pedido(1001, "6", itens=(("a1", 1),))
    tr.rodar(erp, dv)
    url = "/api/erp-local/estoque/reserva-pedidos/conferencia"
    with TestClient(create_app(erp.database), base_url="http://127.0.0.1:8765") as c:
        ok = c.get(url, params={"bling_ids": "1001, 1002"})
        assert ok.status_code == 200
        assert ok.json()["pedidos"]["1001"]["estado"] == "viva"
        assert c.get(url, params={"bling_ids": "1001,x"}).status_code == 422


def test_atras_do_portao_so_o_liberado_le_e_nada_e_gravado(erp, monkeypatch):
    """Produção (ERP_TRUST_PROXY=1): quem chega sem quem é (X-ERP-Actor) ou com o papel da tela
    da Movimentação (o pessoal de estoque, M-258: a página do ERP sim, os dados não) leva 403; o
    que o portão do Caddy deixa passar (/api/erp-gate/authorize: X-ERP-Role admin) e o DaVinci
    pela rede interna (routers/nf._erp_estoque, os mesmos cabeçalhos) leem. Nada muda no banco."""
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    tr.produto(erp, "a1", 1)
    tr.ligar(erp)
    dv = tr.Davinci()
    dv.pedido(1001, "6", itens=(("a1", 1),))
    tr.rodar(erp, dv)

    def retrato():
        with erp.connection() as db:
            return [
                db.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()  # noqa: S608
                for t in ("reserva_pedidos", "reserva_pedidos_pecas", "balances", "movements")
            ]

    antes = retrato()
    url = "/api/erp-local/estoque/reserva-pedidos/conferencia"
    q = {"bling_ids": "1001"}
    with TestClient(create_app(erp.database), base_url="http://127.0.0.1:8765") as c:
        assert c.get(url, params=q).status_code == 403
        tela = {"X-ERP-Actor": "estoque@x", "X-ERP-Role": "movimentacao"}
        assert c.get(url, params=q, headers=tela).status_code == 403
        davinci = {"X-ERP-Local": "1", "X-ERP-Role": "admin", "X-ERP-Actor": "trava da nf"}
        ok = c.get(url, params=q, headers=davinci)
        assert ok.status_code == 200 and ok.json()["pedidos"]["1001"]["estado"] == "viva"
        assert c.post(url, params=q, headers=davinci).status_code == 405
    assert retrato() == antes
