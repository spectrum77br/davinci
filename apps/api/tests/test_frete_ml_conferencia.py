"""Conferência do frete do ML (18/12/2026): o cobrado bate com a tabela e o desconto do dia da
venda? Só com prova; sem prova, o chamado abre como sempre. Ver services/frete_ml_conferencia.

Os números são os do lote de 18/12/2026: pacote de 8 a 9 kg por R$ 101,50 na tabela antiga e
R$ 88,90 na nova; desconto de 15% (reputação amarela), 25% ou 50%."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest
from sqlalchemy import text

from app.models.enums import IntegrationPlatform
from app.models.marketplace_financial import (
    MarketplaceOrderFinancial,
    MarketplaceOrderFreightReconciliation,
)
from app.services.frete_ml_conferencia import Cobranca, Conferidor, Cotacao, carregar

VENDA = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
MALA, OUTRA = "MLB5001", "MLB5002"


def _d(v) -> Decimal:
    return Decimal(str(v))


def _frete(tabela, desconto) -> Decimal:
    return (_d(tabela) * (1 - _d(desconto))).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _cotacao(tabela, desconto, peso, *, lida_dias=3.5) -> Cotacao:
    return Cotacao(
        lida_em=VENDA + timedelta(days=lida_dias),
        tabela=_d(tabela),
        desconto=_d(desconto),
        frete=_frete(tabela, desconto),
        peso=_d(peso),
    )


def _cobranca(
    envio,
    *,
    anuncio=MALA,
    conta="marquezini",
    dias=0.0,
    preco=518,
    tabela="101.50",
    desconto="0.25",
    peso=8979,
    cotada=None,
    desconto_hoje=None,
    peso_hoje=None,
) -> Cobranca:
    """O que o ML cobrou; a cotação relida é igual, salvo no que for dito."""
    return Cobranca(
        envio=envio,
        conta=conta,
        anuncio=anuncio,
        vendida_em=VENDA + timedelta(days=dias),
        preco=_d(preco),
        tabela=_d(tabela),
        desconto=_d(desconto),
        frete=_frete(tabela, desconto),
        peso=_d(peso),
        cotacao=_cotacao(cotada or tabela, desconto_hoje or desconto, peso_hoje or peso),
    )


def _confere(*cobrancas: Cobranca, cotacoes: dict | None = None):
    """Confere a primeira."""
    return Conferidor(cobrancas, cotacoes or {}).conferir(cobrancas[0].envio)


# ─── bate ──────────────────────────────────────────────────────────────────


def test_tabela_trocada_depois_da_venda():
    r = _confere(
        _cobranca("1", cotada="88.90"),
        _cobranca("2", anuncio=OUTRA, dias=-2),
    )
    assert r.bate is True
    assert r.porque == (
        "na data da venda a tabela do ML para esse pacote era R$ 101,50 "
        "(a cotação de hoje usa R$ 88,90)"
    )


def test_desconto_da_reputacao_do_dia_da_venda():
    r = _confere(
        _cobranca("1", desconto="0.15", desconto_hoje="0.25"),
        _cobranca("2", anuncio=OUTRA, dias=1, desconto="0.15"),
    )
    assert r.bate is True
    assert r.porque == "na data da venda o desconto da conta era 15% (hoje é 25%)"


def test_tabela_e_desconto_mudaram_juntos():
    r = _confere(
        _cobranca("1", desconto="0.40", desconto_hoje="0.50", cotada="88.90"),
        _cobranca("2", anuncio=OUTRA, dias=-1, desconto="0.40"),
    )
    assert r.bate is True
    assert "R$ 101,50" in r.porque
    assert "40% (hoje é 50%)" in r.porque


def test_cotacao_do_proprio_anuncio_na_epoca_ja_era_o_cobrado():
    venda = _cobranca("1", cotada="88.90")
    antiga = _cotacao("101.50", "0.25", 8979, lida_dias=-2)
    r = _confere(venda, cotacoes={MALA: [venda.cotacao, antiga]})
    assert r.bate is True
    assert r.porque == (
        "em 13/12 a cotação do anúncio já era R$ 76,13 por unidade, o valor cobrado"
    )
    # lida longe da venda (mais de 3 dias), já não fala do dia dela
    longe = _cotacao("101.50", "0.25", 8979, lida_dias=-4)
    assert _confere(venda, cotacoes={MALA: [venda.cotacao, longe]}).bate is False


def test_vale_a_leitura_mais_perto_da_venda():
    """A cotação já tinha caído na hora da venda: a leitura de dois dias antes não prova."""
    venda = _cobranca("1", cotada="88.90")
    antes = _cotacao("101.50", "0.25", 8979, lida_dias=-2)
    na_hora = _cotacao("88.90", "0.25", 8979, lida_dias=0.1)
    assert _confere(venda, cotacoes={MALA: [antes, na_hora]}).bate is False


def test_unidade_abaixo_de_79():
    """2 × R$ 51: a venda passa de R$ 79, mas o ML cobra pela unidade, e nega."""
    r = _confere(_cobranca("1", preco=51, tabela="29.50", cotada="17.30", desconto="0.5"))
    assert r.bate is True
    assert r.porque.startswith("unidade de R$ 51,00; abaixo de R$ 79,00")


# ─── não bate ──────────────────────────────────────────────────────────────


def test_sem_os_dados_do_envio_nao_da_para_conferir():
    conferidor = Conferidor([], {})
    assert conferidor.conferir("999").bate is False
    assert conferidor.conferir(None).bate is False


def test_cobranca_isolada_em_dobro():
    """297127: R$ 163,40 num pacote que todo mundo pagou R$ 81,70."""
    r = _confere(
        _cobranca("1", tabela="163.40", cotada="81.70", peso=5888),
        _cobranca("2", anuncio=OUTRA, dias=-1, tabela="81.70", peso=5888),
        _cobranca("3", anuncio=OUTRA, dias=1, tabela="81.70", peso=5888),
    )
    assert r.bate is False
    assert r.conta_inteira is False
    assert "o ML cobrou a tabela de R$ 163,40 (pacote de 5,888 kg)" in r.porque
    assert "nenhuma cotação nem outra venda da época explica" in r.porque


def test_uma_cobranca_errada_parecida_nao_prova_se_as_vizinhas_desmentem():
    r = _confere(
        _cobranca("1", tabela="163.40", cotada="81.70", peso=5888),
        _cobranca("2", anuncio=OUTRA, dias=-5, tabela="163.40", peso=5888),
        _cobranca("3", anuncio=OUTRA, dias=-1, tabela="81.70", peso=5888),
        _cobranca("4", anuncio=OUTRA, dias=1, tabela="81.70", peso=5888),
    )
    assert r.bate is False


def test_desconto_menor_que_o_das_outras_vendas_da_conta():
    r = _confere(
        _cobranca("1", desconto="0.15", desconto_hoje="0.25"),
        _cobranca("2", anuncio=OUTRA, dias=-1),
        _cobranca("3", anuncio=OUTRA, dias=1),
        # o desconto é de cada conta: o 15% de outra não explica
        _cobranca("4", anuncio="MLB5003", conta="kfa", dias=0.1, desconto="0.15"),
    )
    assert r.bate is False
    assert r.conta_inteira is False
    assert "o ML deu 15% de desconto e a cotação do anúncio dá 25%" in r.porque


def test_o_proprio_anuncio_nao_prova_a_si_mesmo():
    """A medida errada do anúncio se repete em todas as vendas dele."""
    r = _confere(
        _cobranca("1", cotada="88.90"),
        _cobranca("2", dias=-1),
        _cobranca("3", dias=1),
    )
    assert r.bate is False


def test_pacote_cobrado_mais_pesado_que_o_anuncio():
    """313647: cobrado como 8,979 kg num anúncio de 7 kg. Os outros de 8,979 kg pagaram o
    mesmo, o que não explica o pacote de 7 kg."""
    r = _confere(
        _cobranca("1", cotada="88.90", peso_hoje=7000),
        _cobranca("2", anuncio=OUTRA, dias=-1),
    )
    assert r.bate is False
    assert "(pacote de 8,979 kg)" in r.porque
    assert "usa R$ 88,90 (7 kg)" in r.porque


def test_medida_corrigida_depois_da_venda_segue_para_chamado():
    """A cotação da época explica a cobrança, mas a medida do anúncio estava errada: em
    setembro o ML devolveu parte dessas."""
    venda = _cobranca("1", tabela="158.70", cotada="101.50", peso=16943, peso_hoje=8979)
    antiga = _cotacao("158.70", "0.25", 16943, lida_dias=-1)
    r = _confere(venda, cotacoes={MALA: [venda.cotacao, antiga]})
    assert r.bate is False
    assert r.conta_inteira is False
    assert (
        "o anúncio declarava 16,943 kg em 14/12 e hoje declara 8,979 kg: "
        "a cobrança seguiu a medida antiga"
    ) in r.porque


def test_todo_mundo_cobrado_acima_da_cotacao_e_causa_da_conta():
    """Nenhuma venda da época foi cobrada pela cotação: o ML está cobrando a mais da conta."""
    r = _confere(
        _cobranca("1", cotada="88.90"),
        _cobranca("2", anuncio=OUTRA, dias=-1, cotada="88.90"),
        _cobranca("3", anuncio="MLB5003", dias=1, cotada="88.90"),
    )
    assert r.bate is False
    assert r.conta_inteira is True
    assert "as outras vendas da época foram cobradas do mesmo jeito" in r.porque


def test_prova_vencida_nao_vale():
    """A venda cobrada igual à cotação ficou mais de 10 dias para trás."""
    r = _confere(
        _cobranca("1", cotada="88.90"),
        _cobranca("2", anuncio=OUTRA, dias=-11),
    )
    assert r.bate is False


def test_vale_a_tabela_da_propria_conta():
    """As vendas em volta, na mesma conta, já pagavam a tabela nova: a antiga, que outra
    conta ainda pagava, não explica."""
    r = _confere(
        _cobranca("1", cotada="88.90"),
        _cobranca("2", anuncio=OUTRA, dias=-1, tabela="88.90"),
        _cobranca("3", anuncio=OUTRA, dias=1, tabela="88.90"),
        _cobranca("4", anuncio="MLB5003", conta="kfa", dias=0.1),
    )
    assert r.bate is False


def test_pacote_mais_caro_ou_mais_pesado_nao_prova():
    for outra in ({"peso": 9500}, {"preco": 600}):
        r = _confere(
            _cobranca("1", cotada="88.90"),
            _cobranca("2", anuncio=OUTRA, dias=-1, **outra),
        )
        assert r.bate is False, outra


def test_envio_na_modalidade_barata_nao_desmente_a_tabela():
    """R$ 11,99 num pacote cotado a R$ 101,50 é outra modalidade de envio, não a tabela."""
    r = _confere(
        _cobranca("1", cotada="88.90"),
        _cobranca("2", anuncio=OUTRA, dias=-2),
        _cobranca("3", anuncio="MLB5003", dias=-1, tabela="11.99", cotada="101.50"),
        _cobranca("4", anuncio="MLB5003", dias=1, tabela="11.99", cotada="101.50"),
    )
    assert r.bate is True


# ─── leitura do banco ──────────────────────────────────────────────────────


@pytest.fixture
async def _limpa(db):
    for t in ("marketplace_order_freight_reconciliations", "marketplace_order_financials"):
        await db.execute(text(f"DELETE FROM {t}"))  # noqa: S608
    await db.commit()


async def _envio(
    db,
    envio,
    *,
    itens=None,
    cost=76.13,
    save=25.37,
    cotacao=None,
    vendida_em="2026-12-15T14:00:00.000-04:00",
    preco=518,
    anuncio=MALA,
    lido_dias=3,
) -> None:
    fin = MarketplaceOrderFinancial(
        platform=IntegrationPlatform.ML,
        external_order_id=f"v{envio}",
        raw={"order": {"date_created": vendida_em, "order_items": [{"unit_price": preco}]}},
    )
    db.add(fin)
    await db.flush()
    lido = VENDA + timedelta(days=lido_dias)
    medidas = {"length": 52, "width": 37, "height": 28, "weight": 4140}
    fr = MarketplaceOrderFreightReconciliation(
        order_financial_id=fin.id,
        platform=IntegrationPlatform.ML,
        external_order_id=f"v{envio}",
        item_index=0,
        seller_id="1593540211",
        shipping_id=envio,
        marketplace_item_id=anuncio,
        fetched_at=lido,
        raw={
            "shipment_costs": {"senders": [{"cost": cost, "save": save}]},
            "shipment_items": itens or [{"item_id": anuncio, "quantity": 1, "dimensions": medidas}],
            "shipping_options_free": {"coverage": {"all_country": cotacao or _NOVA}},
        },
    )
    db.add(fr)
    await db.flush()
    fr.created_at = lido
    await db.commit()


_NOVA = {
    "list_cost": 66.67,
    "billable_weight": 8979,
    "discount": {"rate": 0.25, "promoted_amount": 88.9},
}
_ANTIGA = {
    "list_cost": 76.13,
    "billable_weight": 8979,
    "discount": {"rate": 0.25, "promoted_amount": 101.5},
}


@pytest.mark.usefixtures("_limpa")
async def test_carrega_do_que_o_davinci_ja_guarda(db):
    await _envio(db, "1")
    await _envio(db, "2", anuncio=OUTRA, cotacao=_ANTIGA)

    r = (await carregar(db, vendas_desde=VENDA)).conferir("1")

    assert r.bate is True
    assert "a tabela do ML para esse pacote era R$ 101,50" in r.porque


@pytest.mark.usefixtures("_limpa")
async def test_conta_por_unidade(db):
    """Duas malas no envio: R$ 203,00 de tabela são R$ 101,50 por mala."""
    medidas = {"length": 52, "width": 37, "height": 28, "weight": 4140}
    await _envio(
        db,
        "1",
        cost=152.26,
        save=50.74,
        itens=[{"item_id": MALA, "quantity": 2, "dimensions": medidas}],
    )
    await _envio(db, "2", anuncio=OUTRA, cotacao=_ANTIGA)
    assert (await carregar(db, vendas_desde=VENDA)).conferir("1").bate is True


@pytest.mark.usefixtures("_limpa")
async def test_sem_desconto_a_cotacao_vem_com_promoted_zero(db):
    """Sem desconto o ML manda `promoted_amount` 0: a tabela é o próprio frete."""
    cheia = {"billable_weight": 8979, "discount": {"rate": 0, "promoted_amount": 0}}
    await _envio(db, "1", cost=101.5, save=0, cotacao={**cheia, "list_cost": 88.9})
    await _envio(db, "2", anuncio=OUTRA, cost=101.5, save=0, cotacao={**cheia, "list_cost": 101.5})
    r = (await carregar(db, vendas_desde=VENDA)).conferir("1")
    assert r.bate is True
    assert "desconto" not in r.porque


@pytest.mark.usefixtures("_limpa")
@pytest.mark.parametrize(
    "falta",
    [
        {"cost": None},
        {"cost": 0, "save": 0},
        {"preco": None},
        {"vendida_em": None},
        {"vendida_em": "ontem"},
        {"cotacao": {"billable_weight": 8979}},
        {"cotacao": {**_NOVA, "list_cost": "x"}},
        {"itens": [{"item_id": MALA, "quantity": 1, "dimensions": None}]},
        # dois anúncios no mesmo envio: o custo é dos dois juntos
        {
            "itens": [
                {"item_id": MALA, "quantity": 1, "dimensions": {"weight": 4000}},
                {"item_id": OUTRA, "quantity": 1, "dimensions": {"weight": 4000}},
            ]
        },
    ],
)
async def test_dado_que_falta_ou_vem_torto_nao_confere_nem_derruba(db, falta):
    await _envio(db, "1", **falta)
    await _envio(db, "2", anuncio=OUTRA, cotacao=_ANTIGA)
    r = (await carregar(db, vendas_desde=VENDA)).conferir("1")
    assert r.bate is False
    assert r.porque == "sem os dados do envio no ML para conferir"
