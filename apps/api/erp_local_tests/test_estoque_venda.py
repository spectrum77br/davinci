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


TAGS_LIDAS = tags_da_lista(",".join(TAGS))


def conta(erp):
    with erp.connection() as db:
        return ev.calcular(db, tags_da_lista(",".join(TAGS)))


def test_soma_de_todos_os_armazens_o_anuncio_com_piso_por_armazem(erp):
    # Marco (11/12): o anúncio bate com a regra de hoje das lojas — cada armazém entra com piso 0
    # (.ci −1 + .sp 5 = 5, o que o anúncio mostra hoje). A soma do número segue sem piso: 4.
    produto(erp, "dg054.ci", 0, 1)
    produto(erp, "dg054.sp", 5)
    feito = conta(erp)
    assert (feito["dg054.ci"].numero, feito["dg054.ci"].armazem) == ("dg054", ".ci")
    assert (feito["dg054.ci"].venda, feito["dg054.sp"].venda) == (5, 5)
    assert (feito["dg054.ci"].total, feito["dg054.sp"].total) == (4, 4)
    assert ev.por_numero(feito)["dg054"] == 4
    assert feito["dg054.ci"].disponivel == -1


def test_total_negativo_vem_na_soma_e_o_anuncio_recebe_zero(erp):
    produto(erp, "dg056.ci", 0, 1)
    produto(erp, "dg056.sp", 0)
    feito = conta(erp)
    assert (feito["dg056.sp"].total, feito["dg056.sp"].venda) == (-1, 0)


def test_cd_e_dv_nao_entram_no_numero_nem_de_acessorio(erp):
    # Decisão do dono (10/12, 13:40): o .cd e o .dv não entram no número dos anúncios, de nenhum
    # produto (a001 é acessório). Marco (11/12): o anúncio ligado ao código do .cd ou do .dv
    # recebe o saldo do PRÓPRIO código, como hoje nas lojas; a soma do número segue sem eles.
    produto(erp, "a001.cd", 3)
    produto(erp, "a001.dv", 2)
    produto(erp, "a001.ci", 1)
    produto(erp, "dg054.cd", 40)
    produto(erp, "dg054.sp", 5)
    feito = conta(erp)
    assert (feito["a001.ci"].venda, feito["dg054.sp"].venda) == (1, 5)
    assert (feito["a001.cd"].venda, feito["a001.dv"].venda, feito["dg054.cd"].venda) == (3, 2, 40)
    assert {feito[s].total for s in ("a001.cd", "a001.dv", "a001.ci")} == {1}
    assert (feito["dg054.cd"].total, ev.por_numero(feito)["a001"]) == (5, 1)
    assert (feito["a001.cd"].armazem, feito["a001.dv"].armazem) == (".cd", ".dv")


def test_numero_so_no_cd_e_no_dv_vale_zero(erp):
    produto(erp, "a002.cd", 7)
    produto(erp, "a002.dv", 1)
    feito = conta(erp)
    assert ev.por_numero(feito)["a002"] == 0
    # A soma do número é 0; o anúncio ligado ao código do .cd ou do .dv recebe o saldo do próprio
    # código, como hoje nas lojas (11/12: o a018.cd, que só existe no .cd, não zera).
    assert (feito["a002.cd"].venda, feito["a002.dv"].venda) == (7, 1)


def test_fora_da_venda_e_o_mesmo_par_da_reserva_do_marco():
    from app.erp_local.reserva_pedidos import FORA_DO_CELULAR

    assert ev.FORA_DA_VENDA == FORA_DO_CELULAR == {".cd", ".dv"}


def test_codigo_sem_tag_com_tag_de_envio_cd_no_cadastro_entra_como_hoje(erp):
    # A mala (b061.20) mora no .cd pelo cadastro (M-463), mas o código não tem a tag: entra.
    produto(erp, "b061.20", 48)
    assert conta(erp)["b061.20"].venda == 48


def test_codigo_com_tag_excluido_nao_soma_e_nao_zera_o_anuncio(erp):
    # Regra nova (10/12): o anúncio de dg055.ci (excluído no Estoque) recebe a soma do número.
    produto(erp, "dg055.ci", 4, ativo=False)
    produto(erp, "dg055.sp", 5)
    feito = conta(erp)
    assert (feito["dg055.sp"].venda, feito["dg055.sp"].total) == (5, 5)
    assert (feito["dg055.ci"].venda, feito["dg055.ci"].ativo) == (5, False)
    assert ev.por_numero(feito)["dg055"] == 5


def test_numero_sem_nenhum_registro_ativo_vale_zero(erp):
    produto(erp, "dg058.ci", 4, ativo=False)
    produto(erp, "dg058", 3, ativo=False)
    feito = conta(erp)
    assert (feito["dg058.ci"].venda, feito["dg058"].venda) == (0, 0)


def test_produto_sem_tag_dg054_puro_soma_com_os_que_ainda_tem_tag(erp):
    produto(erp, "dg054", 2)
    produto(erp, "dg054.ci", 0, 1)
    produto(erp, "dg054.sp", 5)
    feito = conta(erp)
    assert {feito[s].numero for s in ("dg054", "dg054.ci", "dg054.sp")} == {"dg054"}
    # dg054 2 + .ci −1 + .sp 5: a soma 6; o anúncio, com o .ci no piso 0, 7.
    assert (feito["dg054"].venda, feito["dg054"].armazem) == (7, None)
    assert ev.por_numero(feito)["dg054"] == 6


def test_produto_sem_tag_sozinho_e_a_mala_b030_18(erp):
    produto(erp, "dg060", 3)
    produto(erp, "b030.18", 4)
    feito = conta(erp)
    assert (feito["dg060"].numero, feito["dg060"].venda) == ("dg060", 3)
    # ".18" é tamanho da mala, não Tag de envio: o código inteiro é o número.
    assert (feito["b030.18"].numero, feito["b030.18"].venda) == ("b030.18", 4)


def test_lista_de_tags_vazia_cada_codigo_e_o_seu_numero(erp):
    produto(erp, "dg054", 2)
    produto(erp, "dg054.ci", 3)
    with erp.connection() as db:
        feito = ev.calcular(db, ())
    assert (feito["dg054"].numero, feito["dg054"].venda) == ("dg054", 2)
    assert (feito["dg054.ci"].numero, feito["dg054.ci"].venda) == ("dg054.ci", 3)


def test_kit_soma_o_kit_de_cada_armazem(erp):
    # Marco (11/12): "kit mantém a mesma regra que é hoje também, pra gente bater os mesmos números
    # no saldo das lojas" — o kit de cada armazém (a menor peça) e depois a soma: .ci monta 3,
    # .sp monta 1 → 4 (o "melhor armazém" de 10/12 daria 3).
    produto(erp, "dg054.ci", 3)
    produto(erp, "a001.ci", 10)
    produto(erp, "dg054.sp", 5)
    produto(erp, "a001.sp", 1)
    kit(erp, "dg054.ci+a001.ci", "dg054.ci", "a001.ci")
    kit(erp, "dg054.sp+a001.sp", "dg054.sp", "a001.sp")
    feito = conta(erp)
    assert feito["dg054.ci+a001.ci"].numero == "dg054+a001"
    assert (feito["dg054.ci+a001.ci"].armazem, feito["dg054.ci+a001.ci"].kit) == (".ci", True)
    assert feito["dg054.ci+a001.ci"].venda == 4
    assert feito["dg054.sp+a001.sp"].venda == 4
    # As peças seguem o número delas: o kit não tira nada da soma da peça.
    assert feito["dg054.ci"].venda == 8 and feito["a001.ci"].venda == 11


def test_kit_nao_soma_pecas_de_armazens_diferentes(erp):
    # Peças em armazéns diferentes nunca somam: 1 dg054 no .ci e 1 a001 no .sp não montam kit, e o
    # registro de kit misturado (dg054.ci+a001.sp) não conta.
    produto(erp, "dg054.ci", 1)
    produto(erp, "a001.sp", 1)
    kit(erp, "dg054.ci+a001.ci", "dg054.ci", "a001.ci")
    kit(erp, "dg054.sp+a001.sp", "dg054.sp", "a001.sp")
    kit(erp, "dg054.ci+a001.sp", "dg054.ci", "a001.sp")
    feito = conta(erp)
    assert feito["dg054.ci+a001.sp"].numero == "dg054+a001"
    assert {feito[k].venda for k in feito if feito[k].numero == "dg054+a001"} == {0}
    assert ev.varios_armazens("dg054.ci+a001.sp", TAGS_LIDAS)
    assert not ev.varios_armazens("b002.12.18", TAGS_LIDAS)


def test_kit_do_cd_nao_conta_na_soma_e_o_anuncio_dele_recebe_o_proprio(erp):
    produto(erp, "dg054.cd", 50)
    produto(erp, "a001.cd", 50)
    produto(erp, "dg054.sp", 2)
    produto(erp, "a001.sp", 9)
    kit(erp, "dg054.cd+a001.cd", "dg054.cd", "a001.cd")
    kit(erp, "dg054.sp+a001.sp", "dg054.sp", "a001.sp")
    feito = conta(erp)
    assert (feito["dg054.sp+a001.sp"].venda, feito["dg054.cd+a001.cd"].total) == (2, 2)
    assert feito["dg054.cd+a001.cd"].venda == 50


def test_kit_negativo_soma_sem_piso_e_o_anuncio_recebe_zero(erp):
    # Todos os armazéns devendo: a soma do número é .ci −2 + .sp −1 = −3, sem piso; o anúncio,
    # com cada armazém no piso 0, recebe 0.
    produto(erp, "dg054.ci", 0, 2)
    produto(erp, "a001.ci", 5)
    produto(erp, "dg054.sp", 0, 1)
    produto(erp, "a001.sp", 5)
    kit(erp, "dg054.ci+a001.ci", "dg054.ci", "a001.ci")
    kit(erp, "dg054.sp+a001.sp", "dg054.sp", "a001.sp")
    feito = conta(erp)
    assert (feito["dg054.ci+a001.ci"].total, feito["dg054.ci+a001.ci"].venda) == (-3, 0)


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


def test_armazem_do_registro_de_peca_com_tags_misturadas_e_nenhum():
    tags = tags_da_lista(",".join(TAGS))
    assert ev.armazem_do_registro("dg054.ci+a001.sp", tags) is None
    assert ev.armazem_do_registro("dg054.sp+a001.sp", tags) == ".sp"
    assert ev.armazem_do_registro("dg054", tags) is None
    assert ev.armazem_do_registro("dg054.ci", ()) is None  # lista vazia: nenhum


def test_armazem_do_registro_sem_tag_pelo_cadastro_e_kit_pelas_partes():
    tags = tags_da_lista(",".join(TAGS))
    cadastro = {"b061.20": ".cd", "b002.12": ".cd", "b002.18": ".cd", "b030.18": ".us"}.get
    assert ev.armazem_do_registro("b061.20", tags, tag_do_cadastro=cadastro) == ".cd"
    # Tag do cadastro fora da lista: nenhum.
    assert ev.armazem_do_registro("b030.18", tags, tag_do_cadastro=cadastro) is None
    partes = ["b002.12", "b002.18"]
    assert (
        ev.armazem_do_registro("b002.12.18", tags, tag_do_cadastro=cadastro, partes=partes)
        == ".cd"
    )
    assert ev.armazem_do_registro("dg054.ci", tags, tag_do_cadastro=cadastro) == ".ci"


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
    assert (lido["saldos"]["dg054.ci"]["venda"], lido["saldos"]["dg054.ci"]["soma"]) == (5, 4)
    assert lido["numeros"]["dg054"] == 4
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


def test_sem_a_lista_de_tags_a_leitura_vale_e_o_produto_sem_tag_funciona(erp):
    # Regra nova (10/12): lista vazia ou sumida não é erro.
    motores(erp)
    produto(erp, "dg054", 2)
    produto(erp, "b030.18", 4)
    sl.ligar(erp, "Marco")
    lido = sl.leitura(erp)
    assert "erro" not in lido
    assert (lido["produtos"], lido["tags"]) == (len(lido["saldos"]), [])
    assert lido["saldos"]["dg054"]["venda"] == 2
    assert (lido["numeros"]["dg054"], lido["numeros"]["b030.18"]) == (2, 4)


def test_leitura_traz_a_soma_por_numero_e_as_tags(erp):
    motores(erp)
    guardar_tags(erp)
    produto(erp, "dg054", 2)
    produto(erp, "dg054.ci", 0, 1)
    produto(erp, "dg055.ci", 4, ativo=False)
    produto(erp, "dg055.sp", 5)
    sl.ligar(erp, "Marco")
    lido = sl.leitura(erp)
    assert (lido["numeros"]["dg054"], lido["numeros"]["dg055"]) == (1, 5)
    assert "dg054.ci" not in lido["numeros"] and "dg055.ci" not in lido["numeros"]
    assert sorted(lido["tags"]) == sorted(TAGS)
    assert lido["saldos"]["dg055.ci"]["venda"] == 5  # excluído com tag: não zera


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
