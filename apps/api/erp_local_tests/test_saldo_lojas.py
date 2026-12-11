"""Saldo das lojas pelo ERP: a chave e o número que o DaVinci lê."""

import json

import pytest

from app.erp_local import saldo_lojas as sl
from app.erp_local.core import ERPError


def motores(erp, reserva="ligada", fisico="ligada"):
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado=? WHERE id=1", (reserva,))
        db.execute("UPDATE baixa_pedidos_meta SET estado=? WHERE id=1", (fisico,))


def tags(erp, *nomes):
    """A lista de Tag de envio que o robô guarda (tags_envio, M-355)."""
    from app.erp_local import tags_envio

    with erp.connection() as db:
        db.execute(tags_envio.TABLE)
        db.execute(
            "INSERT OR REPLACE INTO envio_tags VALUES (1,?,?)",
            (json.dumps(list(nomes or (".cd", ".ci", ".dv", ".pi", ".ra", ".sp"))), erp.now()),
        )


def reservar(erp, sku, quantidade):
    with erp.connection() as db:
        db.execute(
            "UPDATE balances SET reserved=? WHERE sku=? AND depot='geral'", (str(quantidade), sku)
        )


def test_nasce_desligada_e_sem_saldos(erp):
    lido = sl.leitura(erp)
    assert (lido["chave"], lido["valendo"], lido["saldos"]) == ("desligada", False, {})
    assert lido["motores"] == {"reserva": "desligada", "fisico": "desligada"}


@pytest.mark.parametrize(
    ("reserva", "fisico"),
    [("desligada", "desligada"), ("ligada", "desligada"), ("desligada", "ligada")],
)
def test_nao_liga_sem_os_dois_motores(erp, reserva, fisico):
    motores(erp, reserva, fisico)
    with pytest.raises(ERPError) as erro:
        sl.ligar(erp, "Marco")
    assert (erro.value.code, erro.value.status) == ("saldo_lojas_motores", 409)
    assert sl.leitura(erp)["chave"] == "desligada"


def test_pede_quem_mudou(erp):
    motores(erp)
    with pytest.raises(ERPError) as erro:
        sl.ligar(erp, "  ")
    assert erro.value.code == "saldo_lojas_quem"


def test_ligada_traz_o_disponivel_de_simples_e_de_kit(erp):
    # demo.aparelho 8, demo.fone 5, demo.kit = a peça mais curta.
    motores(erp)
    tags(erp)
    reservar(erp, "demo.fone", 2)
    feito = sl.ligar(erp, "Marco")
    assert (feito["estado"], feito["valendo"], feito["mudou_por"]) == ("ligada", True, "Marco")
    lido = sl.leitura(erp)
    assert lido["valendo"] is True and lido["efetivo"] == "ligada" and lido["produtos"] == 3
    # M-705: mais o número do produto, o armazém (a tag do fim; aqui nenhuma) e o Estoque de venda.
    assert lido["saldos"]["demo.aparelho"] == {
        "disponivel": 8,
        "fisico": 8,
        "reservado": 0,
        "bling_id": None,
        "ativo": True,
        "numero": "demo.aparelho",
        "armazem": None,
        "venda": 8,
        "soma": 8,
        "kit": False,
    }
    assert lido["saldos"]["demo.fone"] == {
        "disponivel": 3,
        "fisico": 5,
        "reservado": 2,
        "bling_id": None,
        "ativo": True,
        "numero": "demo.fone",
        "armazem": None,
        "venda": 3,
        "soma": 3,
        "kit": False,
    }
    assert lido["saldos"]["demo.kit"] == {
        "disponivel": 3,
        "fisico": None,
        "reservado": None,
        "bling_id": None,
        "ativo": True,
        "numero": "demo.kit",
        "armazem": None,
        "venda": 3,
        "soma": 3,
        "kit": True,
    }


def test_inativo_sai_zero_e_saldo_desconhecido_fica_de_fora(erp):
    from app.erp_local import catalog_follow

    motores(erp)
    with erp.connection() as db:
        db.execute(
            "INSERT INTO catalog_origin VALUES (?,?)",
            ("demo.fone", json.dumps({"bling_product_id": "55", "stock_state": "known"})),
        )
        db.execute(
            "INSERT INTO catalog_origin VALUES (?,?)",
            ("demo.aparelho", json.dumps({"bling_product_id": "56", "stock_state": "pending"})),
        )
    catalog_follow.follow_status(erp, [{"bling_product_id": "55", "situacao": "E"}])
    tags(erp)
    sl.ligar(erp, "Marco")
    saldos = sl.leitura(erp)["saldos"]
    assert (saldos["demo.fone"]["disponivel"], saldos["demo.fone"]["bling_id"]) == (0, "55")
    # O cadastro vai junto: o envio às lojas sabe que é 0 por estar inativo aqui, sem o Bling.
    assert saldos["demo.fone"]["ativo"] is False and saldos["demo.fone"]["fisico"] == 5
    assert saldos["demo.fone"]["venda"] == 0  # M-705: o anúncio do código inativo recebe 0
    # O kit depende de uma peça de saldo desconhecido: fica de fora junto com ela.
    assert "demo.aparelho" not in saldos and "demo.kit" not in saldos


def test_motor_pausado_ou_desligado_tira_a_chave_do_ar_sem_desligar(erp):
    motores(erp)
    tags(erp)
    sl.ligar(erp, "Marco")
    motores(erp, reserva="pausada")
    lido = sl.leitura(erp)
    assert (lido["chave"], lido["valendo"], lido["saldos"]) == ("ligada", False, {})
    motores(erp)
    assert sl.leitura(erp)["valendo"] is True
    motores(erp, fisico="desligada")
    assert sl.leitura(erp)["valendo"] is False


def test_desligar_volta_ao_numero_do_bling(erp):
    motores(erp)
    sl.ligar(erp, "Marco")
    feito = sl.desligar(erp, "Marco")
    assert (feito["estado"], feito["valendo"]) == ("desligada", False)
    assert sl.leitura(erp)["saldos"] == {}


def test_codigos_que_so_diferem_pela_caixa_ficam_de_fora(erp):
    motores(erp)
    # O cadastro recusa o repetido (M-130); a carga antiga do catálogo pode ter deixado um.
    with erp.connection() as db:
        db.execute("INSERT INTO products VALUES (?,?,?,?)", ("DEMO.FONE", "x", "simple", "[]"))
    tags(erp)
    sl.ligar(erp, "Marco")
    saldos = sl.leitura(erp)["saldos"]
    assert "demo.fone" not in saldos and "demo.aparelho" in saldos


def test_leitura_nao_grava_nada(erp):
    motores(erp)
    sl.ligar(erp, "Marco")
    with erp.connection() as db:
        antes = db.execute("SELECT count(*) FROM events").fetchone()[0]
        saldo = db.execute("SELECT sku,physical,reserved FROM balances ORDER BY 1").fetchall()
    sl.leitura(erp)
    sl.situacao(erp)
    with erp.connection() as db:
        assert db.execute("SELECT count(*) FROM events").fetchone()[0] == antes
        depois = db.execute("SELECT sku,physical,reserved FROM balances ORDER BY 1").fetchall()
    assert [tuple(r) for r in saldo] == [tuple(r) for r in depois]


def test_a_porta_so_le(tmp_path):
    from fastapi.testclient import TestClient

    from app.erp_local.api import create_app

    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        r = c.get("/api/erp-local/estoque/saldo-lojas", headers={"X-ERP-Local": "1"})
        assert r.status_code == 200
        assert (r.json()["chave"], r.json()["saldos"]) == ("desligada", {})
        for verbo in (c.post, c.put, c.delete):
            assert verbo(
                "/api/erp-local/estoque/saldo-lojas", headers={"X-ERP-Local": "1"}
            ).status_code in (403, 405)


def test_cli_mostra_liga_e_recusa(erp, capsys):
    base = str(erp.database)
    assert sl.main(["--database", base, "--estado"]) == 0
    assert json.loads(capsys.readouterr().out)["estado"] == "desligada"
    assert sl.main(["--database", base, "--ligar", "--quem", "Marco"]) == 2
    assert "saldo_lojas_motores" in capsys.readouterr().err
    motores(erp)
    assert sl.main(["--database", base, "--ligar", "--quem", "Marco"]) == 0
    assert json.loads(capsys.readouterr().out)["valendo"] is True
    assert sl.main(["--database", base, "--desligar", "--quem", "Marco"]) == 0
    assert json.loads(capsys.readouterr().out)["estado"] == "desligada"
