"""14/12/2026 (Marco: "quando o pedido entra mas está em aguardando pagamento está caindo a reserva
já"; "Sim, segura"): o pedido da AliExpress ou da Shein que entra no sistema com a loja ainda
esperando o pagamento não reserva (reserva_pedidos.pagamento).

Quem diz que a loja não recebeu é a planilha do UpSeller (aqui a de verdade, pelo import_sheet, com
uma venda inventada); o DaVinci é o de mentira dos testes do motor (test_reserva_pedidos.Davinci),
com o número do pedido na loja (`numero_loja`) que a leitura passou a trazer. O caso real: o pedido
314432 da AliExpress reservou 25 min em 14/12 com a planilha dizendo "Não Pago"."""

import base64
import os
from datetime import timedelta

import pytest
import test_reserva_pedidos as tr
from test_upseller_import import sale, sheet

from app.erp_local import cep_bairros, upseller_import
from app.erp_local import reserva_conferencia as rc
from app.erp_local import reserva_pedidos as rp

ALI = "8216538971088220"
SHEIN = "GSH1AA58000MMT4"
T0 = tr.T0


@pytest.fixture(autouse=True)
def planilha_de_verdade(monkeypatch, tmp_path):
    """A planilha só guarda o estado da venda com a chave dos dados pessoais (como na produção)."""
    monkeypatch.setenv("ERP_PII_KEY", base64.urlsafe_b64encode(os.urandom(32)).decode())
    monkeypatch.setattr(cep_bairros, "PATH", tmp_path / "sem-tabela.tsv.gz")


@pytest.fixture
def cena(erp):
    tr.produto(erp, "a1", 5)
    tr.ligar(erp)
    return tr.Davinci()


def planilha(erp, estado, quando, numero=ALI, plataforma="AliExpress", loja="Shopee VIta"):
    """O robô do UpSeller manda a planilha com a venda neste estado."""
    venda = sale(numero, platform=plataforma, store=loja, sku="a1", state=estado)
    return upseller_import.import_sheet(erp, sheet([venda]), plataforma.lower(), now=quando)


def pedido(dv, bid, numero_loja, situacao="6", numero=None):
    dv.pedido(bid, situacao, numero=numero)
    dv.pedidos[bid]["numero_loja"] = numero_loja
    return bid


def segurado(erp, bid):
    with erp.connection() as db:
        row = db.execute(
            "SELECT * FROM reserva_pedidos_nao_pagos WHERE bling_id=?", (bid,)
        ).fetchone()
    return dict(row) if row else None


def minutos(n):
    return T0 + timedelta(minutes=n)


def test_nao_pago_nao_reserva_e_reserva_quando_a_loja_recebe(erp, cena):
    dv = cena
    planilha(erp, "Não Pago", T0)
    pedido(dv, 1001, ALI, numero="314432")
    r = tr.rodar(erp, dv, minutos(1))
    # Entrou em Em aberto, mas a loja não recebeu: nada reservado, nada no livro, nada falhou.
    assert tr.reservado(erp, "a1") == 0 and tr.livro(erp, 1001) is None
    assert tr.pendente(erp, 1001) is None and tr.eventos(erp, 1001) == []
    assert (r["novos"], r["segurados"], r["nao_pagos"]) == (0, 0, ["314432"])
    guardado = segurado(erp, 1001)
    assert (guardado["numero"], guardado["numero_loja"], guardado["canal"]) == (
        "314432",
        ALI,
        "aliexpress",
    )
    # A trava da NF (M-708) vê o pedido sem reserva e o porquê.
    with erp.connection() as db:
        visto = rc.conferencia(db, [1001])["pedidos"]["1001"]
    assert visto["estado"] is None
    assert visto["pendente"] == "a loja (aliexpress) ainda não recebeu o pagamento"
    # A planilha seguinte repete: continua sem reservar (e não grava nada de novo).
    planilha(erp, "Não Pago", minutos(10))
    r = tr.rodar(erp, dv, minutos(11))
    assert tr.reservado(erp, "a1") == 0 and r["nao_pagos"] == ["314432"] and "pagos" not in r
    assert segurado(erp, 1001)["desde"] == guardado["desde"]
    # A loja recebeu: a rodada seguinte reserva, pelo histórico do pedido (aqui, nenhuma linha).
    planilha(erp, "Pronto", minutos(20))
    r = tr.rodar(erp, dv, minutos(21))
    assert tr.reservado(erp, "a1") == 1 and tr.reservas(erp, "a1") == [(1, "Reserva pedido 314432")]
    assert (r["pagos"], r["refeitos"]) == (1, 1) and "nao_pagos" not in r
    assert tr.livro(erp, 1001)["estado"] == "viva" and segurado(erp, 1001) is None
    # E as rodadas de depois não mexem mais.
    r = tr.rodar(erp, dv, minutos(22))
    assert r["comandos"] == 0 and tr.reservado(erp, "a1") == 1


def test_robo_parado_ou_planilha_velha_reserva_como_antes(erp, cena):
    dv = cena
    planilha(erp, "Não Pago", T0)
    pedido(dv, 1001, ALI, numero="501")
    tr.rodar(erp, dv, minutos(1))
    assert tr.reservado(erp, "a1") == 0 and segurado(erp, 1001)
    # Dentro dos 30 min da última planilha ainda vale.
    tr.rodar(erp, dv, minutos(30))
    assert tr.reservado(erp, "a1") == 0
    # O robô parou (nenhuma planilha há mais de 30 min): o pedido reserva, para não vender o que
    # talvez já esteja pago.
    r = tr.rodar(erp, dv, minutos(31))
    assert tr.reservado(erp, "a1") == 1 and r["pagos"] == 1 and segurado(erp, 1001) is None
    # O robô volta e ainda diz Não Pago: a reserva viva não sai (não fica entrando e saindo).
    planilha(erp, "Não Pago", minutos(40))
    r = tr.rodar(erp, dv, minutos(41))
    assert tr.reservado(erp, "a1") == 1 and "nao_pagos" not in r and segurado(erp, 1001) is None
    # O pedido que chega com a planilha já velha nem chega a ser segurado.
    planilha(erp, "Não Pago", minutos(40), numero=SHEIN, plataforma="Shein", loja="KFA")
    pedido(dv, 1002, SHEIN, numero="502")
    tr.rodar(erp, dv, minutos(75))
    assert tr.reservado(erp, "a1") == 2 and segurado(erp, 1002) is None
    assert tr.livro(erp, 1002)["nasceu_origem"] == "novo"


def test_as_trocas_de_quem_nao_pagou_esperam_e_sao_refeitas_pelo_historico(erp, cena):
    dv = cena
    planilha(erp, "Não Pago", T0)
    pedido(dv, 1001, ALI, numero="314432")
    tr.rodar(erp, dv, minutos(1))
    # O Robô da Margem leva a Aguardando Cancelamento e alguém devolve a Em aberto (por Atendido):
    # a última troca tem Lançar reserva, mas a loja continua sem receber.
    dv.troca(1001, 6, 83955)
    dv.troca(1001, 83955, 9)
    dv.troca(1001, 9, 6)
    planilha(erp, "Não Pago", minutos(10))
    r = tr.rodar(erp, dv, minutos(11))
    assert tr.reservado(erp, "a1") == 0 and tr.livro(erp, 1001) is None
    assert (r["seguradas_puladas"], r["comandos"]) == (3, 0)
    # Nem os 15 min do acerto pela situação do DaVinci reservam por conta própria.
    planilha(erp, "Não Pago", minutos(30))
    tr.rodar(erp, dv, minutos(31))
    assert tr.reservado(erp, "a1") == 0 and tr.livro(erp, 1001) is None
    # A loja recebeu: o pedido é refeito pelo histórico inteiro (as três trocas) e fica vivo.
    planilha(erp, "Para Emitir", minutos(40))
    r = tr.rodar(erp, dv, minutos(41))
    assert tr.reservado(erp, "a1") == 1 and (r["pagos"], r["refeitos"]) == (1, 1)
    feito = tr.livro(erp, 1001)
    assert (feito["estado"], feito["situacao"]) == ("viva", "6")
    assert sorted(e["hist_id"] for e in tr.eventos(erp, 1001) if e["efeito"] == "replay") == [
        1,
        2,
        3,
    ]
    # As mesmas linhas, lidas de novo na sobreposição, não aplicam outra vez.
    r = tr.rodar(erp, dv, minutos(42))
    assert r["comandos"] == 0 and tr.reservado(erp, "a1") == 1
    assert tr.reservas(erp, "a1") == [(1, "Reserva pedido 314432")]


def test_cancelado_sem_pagar_nunca_reserva(erp, cena):
    dv = cena
    planilha(erp, "Não Pago", T0)
    pedido(dv, 1001, ALI, numero="503")
    tr.rodar(erp, dv, minutos(1))
    dv.troca(1001, 6, 83955)
    dv.troca(1001, 83955, 12)
    planilha(erp, "Cancelado", minutos(10))
    r = tr.rodar(erp, dv, minutos(11))
    assert tr.reservado(erp, "a1") == 0 and tr.reservas(erp, "a1") == []
    assert r["pagos"] == 1 and segurado(erp, 1001) is None
    assert tr.livro(erp, 1001) is None or tr.livro(erp, 1001)["estado"] != "viva"
    assert tr.rodar(erp, dv, minutos(12))["comandos"] == 0


def test_reserva_viva_e_outras_lojas_nao_seguram(erp, cena):
    dv = cena
    # Já reservado antes de a planilha dizer qualquer coisa: a reserva viva não sai.
    pedido(dv, 1001, ALI, numero="504")
    tr.rodar(erp, dv, T0)
    assert tr.reservado(erp, "a1") == 1
    planilha(erp, "Não Pago", minutos(1))
    r = tr.rodar(erp, dv, minutos(2))
    assert tr.reservado(erp, "a1") == 1 and "nao_pagos" not in r and segurado(erp, 1001) is None
    # A Temu (e as outras lojas da planilha) ficam de fora da regra: só AliExpress e Shein.
    planilha(erp, "Não Pago", minutos(3), numero=tr_po(), plataforma="Temu", loja="Temu Barbosa")
    pedido(dv, 1002, tr_po(), numero="505")
    # Sem o número da loja (pedido digitado) não há o que perguntar.
    pedido(dv, 1003, None, numero="506")
    tr.rodar(erp, dv, minutos(4))
    assert tr.reservado(erp, "a1") == 3
    assert segurado(erp, 1002) is None and segurado(erp, 1003) is None
    # A Shein segura como a AliExpress.
    planilha(erp, "Não Pago", minutos(5), numero=SHEIN, plataforma="Shein", loja="KFA")
    pedido(dv, 1004, SHEIN, numero="507")
    r = tr.rodar(erp, dv, minutos(6))
    assert tr.reservado(erp, "a1") == 3 and r["nao_pagos"] == ["507"]
    assert segurado(erp, 1004)["canal"] == "shein"


def tr_po():
    from test_upseller_import import PO

    return PO


def test_o_que_a_planilha_diz(erp):
    """`nao_pago_na_loja`: só "Não Pago" (com ou sem acento e maiúsculas), só das duas lojas e só
    com a planilha de menos de 30 min; base sem planilha nenhuma não segura nada."""
    with erp.connection() as db:
        assert rp.nao_pago_na_loja(db, ALI, T0) is None  # a tabela ainda não existe
    planilha(erp, "Não Pago", T0)
    with erp.connection() as db:
        assert rp.nao_pago_na_loja(db, ALI, T0) == "aliexpress"
        assert rp.nao_pago_na_loja(db, f" {ALI} ", minutos(30)) == "aliexpress"
        assert rp.nao_pago_na_loja(db, ALI, minutos(31)) is None
        assert rp.nao_pago_na_loja(db, "8216538971088221", T0) is None
        assert rp.nao_pago_na_loja(db, None, T0) is None and rp.nao_pago_na_loja(db, "", T0) is None
        db.execute("UPDATE upseller_orders SET state='NAO PAGO'")
        assert rp.nao_pago_na_loja(db, ALI, T0) == "aliexpress"
        for estado in ("Pronto", "Para Emitir", "Enviado", "Cancelado", "Outras", "", None):
            db.execute("UPDATE upseller_orders SET state=?", (estado,))
            assert rp.nao_pago_na_loja(db, ALI, T0) is None, estado
        db.rollback()
