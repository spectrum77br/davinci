"""Estoque de venda (M-705): a soma do Disponível de todos os armazéns do número do produto e a
chave Desligado / Observar / Ligado na leitura que o DaVinci faz a cada minuto."""

import json

import pytest

from app.erp_local import estoque_venda as ev
from app.erp_local import saldo_lojas as sl
from app.erp_local.core import ERPError
from app.erp_local.numero import tags_da_lista

TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")


def motores(erp, reserva="ligada", fisico="ligada"):
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado=? WHERE id=1", (reserva,))
        db.execute("UPDATE baixa_pedidos_meta SET estado=? WHERE id=1", (fisico,))


def guardar_tags(erp, nomes=TAGS):
    from app.erp_local import tags_envio

    with erp.connection() as db:
        db.execute(tags_envio.TABLE)
        db.execute(
            "INSERT OR REPLACE INTO envio_tags VALUES (1,?,?)", (json.dumps(list(nomes)), erp.now())
        )


def produto(erp, sku, fisico=0, reservado=0, *, ativo=True, conhecido=True):
    with erp.connection() as db:
        db.execute("INSERT INTO products VALUES (?,?,?,?)", (sku, sku, "simple", "[]"))
        db.execute(
            "INSERT INTO balances VALUES (?,?,?,?)", (sku, "geral", str(fisico), str(reservado))
        )
        if not ativo or not conhecido:
            dados = {"sellable": ativo, "stock_state": "known" if conhecido else "pending"}
            db.execute("INSERT INTO catalog_origin VALUES (?,?)", (sku, json.dumps(dados)))


def kit(erp, sku, *pecas):
    componentes = [{"sku": p, "quantity": "1"} for p in pecas]
    with erp.connection() as db:
        db.execute(
            "INSERT INTO products VALUES (?,?,?,?)", (sku, sku, "kit", json.dumps(componentes))
        )


def conta(erp):
    with erp.connection() as db:
        return ev.calcular(db, tags_da_lista(",".join(TAGS)))


def test_soma_de_todos_os_armazens_sem_piso_por_armazem(erp):
    # .ci −1 + .sp 5 = 4 (hoje 5): o piso 0 é só do total, na hora de mandar.
    produto(erp, "dg054.ci", 0, 1)
    produto(erp, "dg054.sp", 5)
    feito = conta(erp)
    assert (feito["dg054.ci"].numero, feito["dg054.ci"].armazem) == ("dg054", ".ci")
    assert (feito["dg054.ci"].venda, feito["dg054.sp"].venda) == (4, 4)
    assert feito["dg054.ci"].disponivel == -1


def test_total_negativo_vem_como_e_o_piso_e_de_quem_manda(erp):
    produto(erp, "dg056.ci", 0, 1)
    produto(erp, "dg056.sp", 0)
    assert conta(erp)["dg056.sp"].venda == -1


def test_cd_e_dv_somam_junto_com_os_outros(erp):
    # A lista de Tag de envio, não a família de lotes: .cd e .dv entram.
    produto(erp, "a001.cd", 3)
    produto(erp, "a001.dv", 2)
    produto(erp, "a001.ci", 1)
    feito = conta(erp)
    assert {feito[s].venda for s in ("a001.cd", "a001.dv", "a001.ci")} == {6}


def test_armazem_inativo_nao_soma_e_o_anuncio_dele_recebe_zero(erp):
    produto(erp, "dg055.ci", 4, ativo=False)
    produto(erp, "dg055.sp", 5)
    feito = conta(erp)
    assert (feito["dg055.sp"].venda, feito["dg055.sp"].total) == (5, 5)
    assert (feito["dg055.ci"].venda, feito["dg055.ci"].ativo) == (0, False)


def test_kit_menor_peca_de_cada_armazem_e_depois_soma(erp):
    produto(erp, "dg054.ci", 3)
    produto(erp, "a001.ci", 10)
    produto(erp, "dg054.sp", 5)
    produto(erp, "a001.sp", 1)
    kit(erp, "dg054.ci+a001.ci", "dg054.ci", "a001.ci")
    kit(erp, "dg054.sp+a001.sp", "dg054.sp", "a001.sp")
    feito = conta(erp)
    assert feito["dg054.ci+a001.ci"].numero == "dg054+a001"
    assert (feito["dg054.ci+a001.ci"].armazem, feito["dg054.ci+a001.ci"].kit) == (".ci", True)
    assert feito["dg054.ci+a001.ci"].venda == 3 + 1
    assert feito["dg054.sp+a001.sp"].venda == 4
    # As peças seguem o número delas: o kit não tira nada da soma da peça.
    assert feito["dg054.ci"].venda == 8 and feito["a001.ci"].venda == 11


def test_kit_sem_peca_num_armazem_nao_soma_nada_ali(erp):
    produto(erp, "dg054.ci", 3)
    produto(erp, "a001.ci", 10)
    produto(erp, "a001.cd", 100)  # peça solta no .cd: sem o kit .cd, não monta kit
    kit(erp, "dg054.ci+a001.ci", "dg054.ci", "a001.ci")
    assert conta(erp)["dg054.ci+a001.ci"].venda == 3


def test_saldo_desconhecido_num_armazem_deixa_o_numero_desconhecido(erp):
    produto(erp, "dg057.ci", 2, conhecido=False)
    produto(erp, "dg057.sp", 5)
    feito = conta(erp)
    assert feito["dg057.sp"].venda is None and feito["dg057.ci"].venda is None


def test_codigo_sem_tag_e_o_proprio_numero(erp):
    produto(erp, "b061.20", 7)
    assert (conta(erp)["b061.20"].numero, conta(erp)["b061.20"].armazem) == ("b061.20", None)
    assert conta(erp)["b061.20"].venda == 7


def test_armazem_de_peca_com_tags_misturadas_e_nenhum():
    tags = tags_da_lista(",".join(TAGS))
    assert ev.armazem_de("dg054.ci+a001.sp", tags) is None
    assert ev.armazem_de("dg054.sp+a001.sp", tags) == ".sp"


# --------------------------------------------------------------------------- a chave


@pytest.mark.parametrize("gravado", ["", "LIGADO?", "ligado", None, "Observando"])
def test_vazio_ou_errado_vale_desligado(erp, gravado):
    motores(erp)
    guardar_tags(erp)
    with erp.connection() as db:
        db.execute("UPDATE saldo_lojas_meta SET estado=? WHERE id=1", (gravado or "",))
    lido = sl.leitura(erp)
    assert (lido["chave"], lido["efetivo"], lido["valendo"], lido["saldos"]) == (
        "desligada",
        "desligada",
        False,
        {},
    )


def test_observar_traz_a_soma_mas_nao_vale(erp):
    motores(erp)
    guardar_tags(erp)
    produto(erp, "dg054.ci", 0, 1)
    produto(erp, "dg054.sp", 5)
    feito = sl.observar(erp, "Marco")
    assert (feito["estado"], feito["valendo"]) == ("observar", False)
    lido = sl.leitura(erp)
    assert (lido["chave"], lido["efetivo"], lido["valendo"]) == ("observar", "observar", False)
    assert lido["saldos"]["dg054.ci"]["venda"] == 4
    assert lido["saldos"]["dg054.ci"]["disponivel"] == -1
    assert lido["produtos"] == len(lido["saldos"])


def test_observar_e_ligado_recusam_sem_os_motores(erp):
    for mudar in (sl.observar, sl.ligar):
        with pytest.raises(ERPError) as erro:
            mudar(erp, "Marco")
        assert erro.value.code == "saldo_lojas_motores"


def test_motor_parado_em_observar_vale_desligado(erp):
    motores(erp)
    guardar_tags(erp)
    sl.observar(erp, "Marco")
    motores(erp, fisico="desligada")
    lido = sl.leitura(erp)
    assert (lido["chave"], lido["efetivo"], lido["saldos"]) == ("observar", "desligada", {})


def test_sem_a_lista_de_tags_a_leitura_vem_sem_saldos_e_com_erro(erp):
    motores(erp)
    sl.ligar(erp, "Marco")
    lido = sl.leitura(erp)
    assert (lido["erro"], lido["saldos"], lido["produtos"]) == ("tags", {}, 0)


def test_codigo_de_numero_desconhecido_fica_fora_da_leitura(erp):
    motores(erp)
    guardar_tags(erp)
    produto(erp, "dg057.ci", 2, conhecido=False)
    produto(erp, "dg057.sp", 5)
    sl.ligar(erp, "Marco")
    saldos = sl.leitura(erp)["saldos"]
    assert "dg057.sp" not in saldos and "dg057.ci" not in saldos


def test_situacao_diz_a_chave_pelo_nome(erp):
    motores(erp)
    sl.observar(erp, "Marco")
    feito = sl.situacao(erp)
    assert (feito["chave"], feito["efetivo"]) == ("Observar", "Observar")


def test_cli_observar(erp, capsys):
    base = str(erp.database)
    motores(erp)
    assert sl.main(["--database", base, "--observar", "--quem", "Marco"]) == 0
    assert json.loads(capsys.readouterr().out)["estado"] == "observar"
    assert sl.main(["--database", base, "--estado"]) == 0
    assert json.loads(capsys.readouterr().out)["chave"] == "Observar"
