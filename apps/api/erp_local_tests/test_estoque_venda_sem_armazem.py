"""Estoque de venda (M-705/M-709) na base sem o armazém no código (Marco, 10/12/2026): a leitura
tem de dar o MESMO antes e depois do `migrar_sem_armazem --gravar` — o número de cada código, a
soma de cada número e as peças de cada kit (Estoque › Anúncios, armazém do Flex).

Depois da migração `products` tem um produto por número (dg9, kit dg9+a7 com as peças sem a tag);
quem lista os registros como antes lê as vistas `r_*` (armazem.VISTAS). Com as decisões do dono de
10/12 (13:40): o .cd e o .dv fora do número, e o kit pelo melhor armazém.
"""

import pytest
import test_reserva_pedidos as tr
from test_pedido_sem_armazem import armazens
from test_sem_armazem_base import migrar

from app.erp_local import estoque_venda, listings, saldo_lojas, tags_envio


@pytest.fixture
def cena(erp):
    """dg9: .ra 3, .sp 8, .cd 40 (fora do número); a7: .ra 10, .sp 1; o kit dg9+a7 no .ra (monta
    3) e no .sp (monta 1); a mala z1 sem armazém (5); o kit sem armazém bp1+a7 (peça a7 do .ra)."""
    for sku, fisico in (
        ("dg9.ra", 3),
        ("dg9.sp", 8),
        ("dg9.cd", 40),
        ("a7.ra", 10),
        ("a7.sp", 1),
        ("z1", 5),
        ("bp1", 4),
    ):
        tr.produto(erp, sku, fisico)
    tr.kit(erp, "dg9.ra+a7.ra", ("dg9.ra", 1), ("a7.ra", 1))
    tr.kit(erp, "dg9.sp+a7.sp", ("dg9.sp", 1), ("a7.sp", 1))
    tr.kit(erp, "bp1+a7", ("bp1", 1), ("a7.ra", 2))
    armazens(erp)
    tr.ligar(erp)
    return erp


def leitura(erp):
    with erp.connection() as db:
        tags = tags_envio.lidas(db)
        codigos = estoque_venda.calcular(db, tags)
        venda = listings._venda(db, listings._catalog(db), tags)
        lojas = saldo_lojas.saldos(db, tags)
    return {
        "numeros": estoque_venda.por_numero(codigos),
        "codigos": {s: (c.numero, c.armazem, c.kit, c.venda) for s, c in codigos.items()},
        "partes": venda["partes"],
        "lojas": {s: (v.get("numero"), v.get("venda")) for s, v in lojas.items()},
    }


def test_a_leitura_e_a_mesma_antes_e_depois_da_migracao(cena):
    antes = leitura(cena)
    # dg9 = .ra 3 + .sp 8 (o .cd fora, decisão de 10/12); o kit, a soma do kit de cada armazém
    # (Marco, 11/12: a regra de hoje das lojas): 4.
    assert antes["numeros"]["dg9"] == 11
    assert antes["numeros"]["dg9+a7"] == 4
    assert antes["numeros"]["z1"] == 5
    assert sorted(antes["partes"]["dg9.sp+a7.sp"]) == ["a7.sp", "dg9.sp"]
    migrar(cena)
    depois = leitura(cena)
    assert depois == antes


def test_depois_da_migracao_o_cadastro_e_um_produto_por_numero(cena):
    # O que a leitura evita: `products` já não tem dg9.sp+a7.sp depois do --gravar.
    migrar(cena)
    with cena.connection() as db:
        kits = {r[0] for r in db.execute("SELECT sku FROM products WHERE kind='kit'")}
        vistos = {r[0] for r in db.execute("SELECT sku FROM r_products WHERE kind='kit'")}
    assert "dg9.sp+a7.sp" not in kits and "dg9+a7" in kits
    assert {"dg9.ra+a7.ra", "dg9.sp+a7.sp"} <= vistos
