"""M-660 (08/12/2026, regra do dono): as 4 medidas reais do kit (Composto) vêm das peças finais.

- Comprimento, largura e altura = os da peça de MAIOR volume; empate: a primeira pelo código.
- Peso bruto = soma de peso × quantidade, 3 casas.
- Calculado em todo product.update de kit (as medidas que chegam são ignoradas), na estrutura
  gravada (product.structure.save, Simples→Composto) e quando uma peça muda uma das 4.
- product.create e Copiar produto de kit: sem "O produto mudou", uma versão só, já calculado.
- Peça sem um dos 4 valores (ou zero): o kit fica como está, o Salvar não falha e o registro avisa.
Só o ERP local, num arquivo temporário; nenhuma rede.
"""

import json
import logging
from uuid import uuid4

import pytest

from app.erp_local import product_details, product_structures
from app.erp_local.core import LocalERP

MALA = "b001.20+a075+bp003+a076"
MOCHILA = "bp001+a019.pi+a020.pi"


def cmd(erp, kind, payload):
    return erp.command(f"m660:{uuid4().hex}", kind, payload)


def ficha(erp, sku):
    with erp.connection() as db:
        return product_details.details(db, sku)


def medidas(erp, sku):
    atual = ficha(erp, sku)
    return tuple(atual[campo] for campo in product_details.MEDIDAS)


def historico(erp, sku):
    with erp.connection() as db:
        return db.execute(
            "SELECT count(*) FROM product_details_history WHERE sku=?", (sku,)
        ).fetchone()[0]


def versao_estrutura(erp, sku):
    with erp.connection() as db:
        return product_structures.details(db, erp.product(db, sku))["version"]


def peca(erp, sku, comprimento, largura, altura, peso):
    cmd(
        erp,
        "product.create",
        {
            "sku": sku,
            "name": "Peça " + sku,
            "length_cm": comprimento,
            "width_cm": largura,
            "height_cm": altura,
            "gross_weight_kg": peso,
        },
    )


def kit(erp, sku, pecas, **campos):
    cmd(
        erp,
        "product.create",
        {
            "sku": sku,
            "name": "Kit " + sku,
            "kind": "kit",
            "components": [{"sku": s, "quantity": q} for s, q in pecas],
            **campos,
        },
    )


def salvar(erp, sku, data, **extra):
    return cmd(
        erp,
        "product.update",
        {"sku": sku, "version": ficha(erp, sku)["version"], "data": data, **extra},
    )


@pytest.fixture
def erp(tmp_path):
    base = LocalERP(tmp_path / "m660.sqlite3")
    peca(base, "b001.20", "29", "40", "59", "2.405")
    peca(base, "a075", "10", "10", "10", "0.1")
    peca(base, "bp003", "5", "35", "45", "0.5")
    peca(base, "a076", "20", "20", "20", "0.2")
    peca(base, "bp001", "5", "35", "45", "0.5")
    peca(base, "a019.pi", "20", "15", "8", "0.5")
    peca(base, "a020.pi", "20", "15", "8", "0.5")
    kit(base, MALA, [("b001.20", "1"), ("a075", "1"), ("bp003", "1"), ("a076", "1")])
    kit(base, MOCHILA, [("bp001", "1"), ("a019.pi", "1"), ("a020.pi", "1")])
    return base


def test_mala_e_mochila_nascem_calculadas_pela_maior_peca_e_pela_soma_do_peso(erp):
    assert medidas(erp, MALA) == ("29.000", "40.000", "59.000", "3.205")
    assert medidas(erp, MOCHILA) == ("5.000", "35.000", "45.000", "1.500")
    assert ficha(erp, MALA)["version"] == 1 and historico(erp, MALA) == 1


def test_peso_da_peca_muda_so_o_kit_que_tem_a_peca(erp):
    mala, mochila = ficha(erp, MALA), ficha(erp, MOCHILA)
    salvar(erp, "bp003", {"gross_weight_kg": "0.6"})
    assert medidas(erp, MALA) == ("29.000", "40.000", "59.000", "3.305")
    assert ficha(erp, MALA)["version"] == mala["version"] + 1
    assert ficha(erp, MOCHILA) == mochila
    # Peça que muda outro campo (não uma das 4): nenhum kit ganha versão.
    salvar(erp, "bp003", {"unit": "UN"})
    assert ficha(erp, MALA)["version"] == mala["version"] + 1


def test_update_do_kit_recalcula_e_ignora_as_medidas_que_chegam(erp):
    with erp.connection() as db:
        atual = product_details.details(db, MALA)
        dados = {k: v for k, v in atual.items() if k != "version"}
        velho = {**dados, "length_cm": "1.000", "gross_weight_kg": "9.000"}
        db.execute("UPDATE product_details SET data=? WHERE sku=?", (json.dumps(velho), MALA))
    salvar(erp, MALA, {"length_cm": "50", "gross_weight_kg": "1", "unit": "CX"})
    assert medidas(erp, MALA) == ("29.000", "40.000", "59.000", "3.205")
    assert ficha(erp, MALA)["unit"] == "CX"
    # Sem as 4 no pedido, também recalcula; e uma medida inválida que chega não recusa o Salvar.
    salvar(erp, MALA, {"width_cm": "-1"})
    assert medidas(erp, MALA) == ("29.000", "40.000", "59.000", "3.205")


def test_product_create_de_kit_com_ficha_nasce_calculado_numa_versao_so(erp):
    kit(erp, "kit.ficha", [("a075", "2")], unit="UN", length_cm="99", gross_weight_kg="9")
    assert medidas(erp, "kit.ficha") == ("10.000", "10.000", "10.000", "0.200")
    assert ficha(erp, "kit.ficha")["unit"] == "UN"
    assert ficha(erp, "kit.ficha")["version"] == 1 and historico(erp, "kit.ficha") == 1


def test_copiar_produto_de_kit_sem_o_produto_mudou_e_ja_calculado(erp):
    cmd(erp, "product.clone", {"sku": MALA, "new_sku": "mala.copia", "name": "Cópia"})
    assert medidas(erp, "mala.copia") == ("29.000", "40.000", "59.000", "3.205")
    assert ficha(erp, "mala.copia")["version"] == 1 and historico(erp, "mala.copia") == 1
    assert ficha(erp, "mala.copia")["status"] == "active"


def test_salvar_da_ficha_trocando_peca_grava_uma_versao_ja_com_as_pecas_novas(erp):
    antes, linhas = ficha(erp, MOCHILA)["version"], historico(erp, MOCHILA)
    salvar(
        erp,
        MOCHILA,
        {"name": "Mochila nova"},
        structure={
            "version": versao_estrutura(erp, MOCHILA),
            "components": [{"sku": "b001.20", "quantity": "1"}, {"sku": "a075", "quantity": "2"}],
            "reason": "troca de peça",
        },
    )
    assert ficha(erp, MOCHILA)["version"] == antes + 1
    assert historico(erp, MOCHILA) == linhas + 1
    assert medidas(erp, MOCHILA) == ("29.000", "40.000", "59.000", "2.605")


def test_simples_para_composto_e_estrutura_salva_saem_calculados(erp):
    cmd(erp, "product.create", {"sku": "kit.novo", "name": "Kit novo"})
    cmd(
        erp,
        "product.structure.replace",
        {
            "sku": "kit.novo",
            "version": 0,
            "components": [{"sku": "a076", "quantity": "3"}],
            "virtual": True,
            "reason": "teste",
        },
    )
    assert medidas(erp, "kit.novo") == ("20.000", "20.000", "20.000", "0.600")
    cmd(
        erp,
        "product.structure.save",
        {
            "sku": "kit.novo",
            "version": versao_estrutura(erp, "kit.novo"),
            "components": [{"sku": "a075", "quantity": "1"}],
            "reason": "teste",
        },
    )
    assert medidas(erp, "kit.novo") == ("10.000", "10.000", "10.000", "0.100")


def test_empate_de_volume_vale_a_primeira_peca_pelo_codigo(erp):
    peca(erp, "p.b", "10", "20", "5", "0.3")
    peca(erp, "p.a", "20", "5", "10", "0.1")
    kit(erp, "kit.empate", [("p.b", "1"), ("p.a", "2")])
    assert medidas(erp, "kit.empate") == ("20.000", "5.000", "10.000", "0.500")


def test_kit_inativo_recalcula_e_excluido_nao(erp):
    kit(erp, "k.inativo", [("a076", "1")])
    kit(erp, "k.excluido", [("a076", "1")])
    salvar(erp, "k.inativo", {"status": "inactive"})
    with erp.connection() as db:
        atual = product_details.details(db, "k.excluido")
        dados = {k: v for k, v in atual.items() if k != "version"}
        excluido = {**dados, "status": "deleted"}
        product_details.store(erp, db, "teste", "k.excluido", atual, excluido)
    excluido = ficha(erp, "k.excluido")
    salvar(erp, "a076", {"gross_weight_kg": "0.25"})
    assert medidas(erp, "k.inativo") == ("20.000", "20.000", "20.000", "0.250")
    assert ficha(erp, "k.excluido") == excluido


def test_peca_com_peso_zero_nao_falha_nao_muda_o_kit_e_avisa(erp, caplog, monkeypatch):
    monkeypatch.setattr(product_details.log, "disabled", False)
    caplog.set_level(logging.WARNING, logger="erp.kit_medidas")
    peca(erp, "a090", "10", "10", "10", "0")
    kit(erp, "bp001+a090", [("bp001", "1"), ("a090", "1")])
    assert medidas(erp, "bp001+a090") == (None, None, None, None)
    salvar(erp, "bp001+a090", {"name": "Kit renomeado", "length_cm": "7", "gross_weight_kg": "1"})
    assert medidas(erp, "bp001+a090") == (None, None, None, None)
    assert ficha(erp, "bp001+a090")["version"] == 1
    with erp.connection() as db:
        nome = db.execute("SELECT name FROM products WHERE sku='bp001+a090'").fetchone()[0]
    assert nome == "Kit renomeado"
    avisos = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert "kit_medidas_sem_calculo kit=bp001+a090 peca=a090 campo=gross_weight_kg" in avisos
