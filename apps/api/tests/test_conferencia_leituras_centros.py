"""A divisão da leitura do robô do Mac por centro de custo (M-435 a M-437, 04/12/2026).

Os números da Amazon são os do EXEMPLO do pedido (Kia, 22 a 28/11/2026, conferidos no console)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from app.services.conferencia_shopee import historico
from app.services.conferencia_shopee import leituras_centros as lc
from app.services.conferencia_shopee.contas_tabela import Centro, ContaTabela

ADS, AFILIADOS = historico.ADS, historico.AFILIADOS
NUMEROS = ("vendas", "impressoes", "cliques", "pedidos", "unidades", "investimento")


def conta(plataforma: str, *centros: str) -> ContaTabela:
    return ContaTabela(
        plataforma=plataforma,
        store_info_id=None,
        nome="X",
        integration_id=None,
        centros=tuple(Centro(uuid4(), c) for c in centros),
        conta=None,
    )


def item(chave, titulo=None, **numeros) -> dict:
    return {"chave": chave, "titulo": titulo, **dict.fromkeys(NUMEROS), **numeros}


def dividir(c: ContaTabela, canal: str, total: dict, itens, eletro=()):
    """{nome do centro: números}, motivo."""
    bloco = {"total": {**dict.fromkeys(NUMEROS), **total}, "itens": itens}
    saida, motivo = lc.dividir(c, canal, bloco, dict.fromkeys(eletro, True))
    nomes = {str(x.id): x.nome for x in c.centros} | {"0": "conta", "-1": "fora"}
    return {nomes[k]: v for k, v in saida.items()}, motivo


def test_um_centro_so_leva_tudo():
    saida, motivo = dividir(conta("amazon", "Mala"), ADS, {"impressoes": 60846, "vendas": 0}, None)
    assert motivo is None
    assert saida == {
        "Mala": {"impressoes": 60846, "vendas": 0},
        "conta": {"impressoes": 0, "vendas": 0},
    }


def test_amazon_pelo_sku_com_os_numeros_do_exemplo():
    itens = [
        item("dg053", investimento=421.22, vendas=2995),
        item("DG007 ", investimento=124.09, vendas=0),
        item("uaf001m1.110", investimento=60.9, vendas=3785),
        item("usl001m1.110", investimento=20, vendas=0),
        item(None, investimento=5, vendas=0),  # anúncio de marca, sem SKU
    ]
    saida, motivo = dividir(
        conta("amazon", "Celular", "Eletro"),
        ADS,
        {"investimento": 631.21, "vendas": 6780, "pedidos": None},
        itens,
        eletro=("uaf001m1.110", "usl001m1.110"),
    )
    assert motivo is None
    assert saida == {
        "Celular": {"investimento": Decimal("545.31"), "vendas": 2995},
        "Eletro": {"investimento": Decimal("80.90"), "vendas": 3785},
        "conta": {"investimento": 5, "vendas": 0},
    }


def test_amazon_o_que_sobra_do_total_fica_so_na_conta():
    saida, _ = dividir(
        conta("amazon", "Celular", "Eletro"),
        ADS,
        {"investimento": 10, "impressoes": 7},
        [item("dg053", investimento=4, impressoes=5)],
    )
    assert saida["Celular"] == {"investimento": 4, "impressoes": 5}
    assert saida["Eletro"] == {"investimento": 0, "impressoes": 0}
    assert saida["conta"] == {"investimento": 6, "impressoes": 2}


def test_amazon_sobra_do_arredondamento_nao_e_numero_so_da_conta():
    itens = [item("dg053", investimento=60), item("uaf001", investimento=40)]
    c = conta("amazon", "Celular", "Eletro")
    for total, celular, so_da_conta in (
        (100.01, "60.01", 0), (100.02, "60.01", 0), (100.03, "60", "0.03")
    ):
        saida, motivo = dividir(c, ADS, {"investimento": total}, itens, eletro=("uaf001",))
        assert motivo is None
        assert saida["Celular"]["investimento"] == Decimal(celular)
        assert saida["conta"]["investimento"] == Decimal(so_da_conta)
    # Sem anúncio com gasto, o centavo é só da conta.
    saida, motivo = dividir(c, ADS, {"investimento": 0.01}, [item("dg053", cliques=1)])
    assert (saida["conta"]["investimento"], motivo) == (Decimal("0.01"), None)


@pytest.mark.parametrize(
    ("anuncio", "titulo", "centro"),
    [
        # O produto vinculado ao anúncio vale mais que o título.
        ("MLB1", "Pote de vidro 6L", "Eletro"),
        ("MLB2", "Celular com capa de panela", "Celular"),
        ("MLB3", "Fritadeira Air Fryer 6L", "Eletro"),
        ("MLB3", "Cesto de vidro 4L", "Eletro"),
        ("MLB3", "Oukitel WP60", "Celular"),
        ("MLB3", None, "Celular"),
    ],
)
def test_ml_eletro_pelo_vinculo_e_sem_ele_pelo_titulo(anuncio, titulo, centro):
    c = conta("ml", "Celular", "Eletro")
    bloco = {"total": {"vendas": 10}, "itens": [item(anuncio, titulo, vendas=10)]}
    saida, _ = lc.dividir(c, AFILIADOS, bloco, {"MLB1": True, "MLB2": False})
    assert {x.nome: saida[str(x.id)]["vendas"] for x in c.centros} == {
        "Celular": 0, "Eletro": 0, centro: 10,
    }


def test_ml_vale_o_resumo_na_proporcao_dos_produtos():
    """Produtos somam 400; o resumo do dia diz 300."""
    itens = [
        item("MLB1", "Air fryer", vendas=100, pedidos=1),
        item("MLB2", "Celular", vendas=300, pedidos=2),
    ]
    saida, motivo = dividir(
        conta("ml", "Celular", "Eletro"), AFILIADOS, {"vendas": 300, "pedidos": 3}, itens
    )
    assert motivo is None
    assert saida == {
        "Celular": {"vendas": 225, "pedidos": 2},
        "Eletro": {"vendas": 75, "pedidos": 1},
        "conta": {"vendas": 0, "pedidos": 0},
    }


def test_ml_resumo_com_numero_e_lista_vazia_fica_so_na_conta():
    saida, motivo = dividir(
        conta("ml", "Celular", "Eletro"), AFILIADOS, {"vendas": 300, "investimento": 0}, []
    )
    assert motivo == lc.SEM_PRODUTOS
    assert saida == {
        "Celular": {"investimento": 0},
        "Eletro": {"investimento": 0},
        "conta": {"vendas": 300, "investimento": 0},
    }


def test_tiktok_afiliados_pela_categoria_e_o_resto_fora():
    itens = [
        item("601739", "Celulares", vendas=800),
        item("600942", "Eletro", vendas=100),
        item("824584", "Malas", vendas=50),  # a conta não tem Mala
    ]
    saida, motivo = dividir(
        conta("tiktok", "Celular", "Eletro"),
        AFILIADOS,
        {"vendas": 1000, "investimento": 100, "impressoes": 900, "pedidos": 12},
        itens,
    )
    assert motivo is None
    assert saida == {
        "Celular": {"vendas": 800, "investimento": 80},
        "Eletro": {"vendas": 100, "investimento": 10},
        "conta": {"vendas": 0, "investimento": 0, "impressoes": 900, "pedidos": 12},
        "fora": {"vendas": 100, "investimento": 10},
    }


def test_tiktok_ads_so_existe_para_a_conta():
    saida, motivo = dividir(
        conta("tiktok", "Celular", "Eletro"), ADS, {"vendas": 10, "investimento": 2}, None
    )
    assert motivo is None
    assert saida["conta"] == {"vendas": 10, "investimento": 2}
    assert not saida["Celular"] and not saida["Eletro"]


def test_sem_os_itens_nao_grava_o_dia():
    for plataforma, canal in (("amazon", ADS), ("ml", AFILIADOS), ("tiktok", AFILIADOS)):
        c = conta(plataforma, "Celular", "Eletro")
        assert dividir(c, canal, {"vendas": 1}, None) == ({}, lc.SEM_ITENS)


def test_as_partes_somam_o_total_ao_centavo_e_a_contagem_inteira():
    itens = [item("dg1", vendas=1, cliques=1), item("uaf1", vendas=2, cliques=2)]
    total = {"vendas": 0.01, "cliques": 1}
    for plataforma in ("amazon", "ml"):
        saida, _ = dividir(
            conta(plataforma, "Celular", "Eletro"), AFILIADOS, total, itens, eletro=("uaf1",)
        )
        for metrica, valor in total.items():
            partes = [numeros[metrica] for numeros in saida.values()]
            assert sum(partes) == Decimal(str(valor))
            casas = -2 if metrica == "vendas" else 0
            assert all(p == p.quantize(Decimal(1).scaleb(casas)) for p in partes)
