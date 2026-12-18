"""Conciliação › rateio de despesa entre pedidos (tarefa 14, aprovada em 19/11/2026).

A despesa sem pedido (Product Ads do ML pela fatura, Ads da Amazon, ajustes) é dividida
entre pedidos da MESMA loja; a parte de cada um sai só do Sobrou e da margem (como o
ICMS DIFAL), fora do recebido e da situação. Casos (a)–(r) da especificação:

(a) iguais com o centavo no pedido de maior base; (b) proporcional e base zero;
(c) digitado; (d) pedidos que não recebem; (e) linhas que não podem ser rateadas;
(f) dia fechado continua fechado; (g) trava da loja; (h) recálculo idempotente;
(i) Cobranças, Sobrou e Resumo sem conta dupla; (j) desfazer devolve tudo igual;
(k) pedido cancelado depois; (l) finalizado não reabre; (m) PATCH e botões;
(n) robôs que apagam linha e rateio órfão; (o) permissões; (p) Pedidos, Raio-X e
Excel; (q) zerar custo; (r) pedido que saiu da loja.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, event, func, select, text, update

from app.models import (
    BlingOrder,
    ConciliacaoDia,
    ConciliacaoLoja,
    ConciliacaoMovimento,
    ConciliacaoPedido,
    ConciliacaoRateio,
    ConciliacaoRateioOrigem,
    ConciliacaoRateioParte,
    Integration,
    IntegrationPlatform,
    MarketplaceOrderFinancial,
    StoreInfo,
)
from app.models.enums import UserRole
from app.security.cipher import encrypt_json
from app.services import conciliacao_rateio as rat
from app.services.conciliacao_calculo import recalcular_loja, sobrou_e_margem

BRT = ZoneInfo("America/Sao_Paulo")
D = Decimal
_N = [0]


def _brt(dia: int, h: int = 10, mi: int = 0, mes: int = 10) -> datetime:
    return datetime(2026, mes, dia, h, mi, tzinfo=BRT)


def _mov(
    loja: ConciliacaoLoja,
    tipo: str,
    data: datetime,
    *,
    credito: str = "0",
    debito: str = "0",
    origem: str = "mp_extrato",
    classificacao: str | None = None,
    vinculado_por: str | None = None,
    pedido_mkt: str | None = None,
    pagamento: str | None = None,
    sub: str | None = None,
    descricao: str | None = None,
) -> ConciliacaoMovimento:
    _N[0] += 1
    return ConciliacaoMovimento(
        integration_id=loja.integration_id,
        platform=loja.platform,
        origem=origem,
        id_externo=f"r{_N[0]}",
        data=data,
        tipo=tipo,
        descricao=descricao or tipo,
        sub_tipo=sub,
        pagamento_id=pagamento,
        pedido_marketplace=pedido_mkt,
        credito=D(credito),
        debito=D(debito),
        classificacao=classificacao,
        vinculado_por=vinculado_por,
        vinculado_em=datetime(2026, 10, 20, 12, tzinfo=UTC) if vinculado_por else None,
        raw={},
    )


async def _loja(
    db,
    make_user,
    *,
    conta: str = "jlas2",
    loja_bling: str = "204000001",
    plataforma: IntegrationPlatform = IntegrationPlatform.ML,
    inicio: date = date(2026, 10, 1),
) -> tuple[ConciliacaoLoja, Integration]:
    dono = await make_user()
    integ = Integration(
        user_id=dono.id,
        platform=plataforma,
        name=conta,
        status="active",
        credentials=encrypt_json(
            {"access_token": "tok", "refresh_token": "rt", "expires_at": int(time.time()) + 3600}
        ),
    )
    db.add(integ)
    await db.flush()
    db.add(
        StoreInfo(
            user_id=dono.id,
            platform=plataforma.value,
            account_name=conta,
            bling_store_id=loja_bling,
        )
    )
    loja = ConciliacaoLoja(integration_id=integ.id, platform=plataforma, conta=conta, inicio=inicio)
    db.add(loja)
    await db.commit()
    return loja, integ


def _bling(
    numero: str,
    numeroloja: str,
    data: datetime,
    total: str,
    custo: float,
    *,
    loja: str = "204000001",
    situacao: str = "Atendido",
) -> BlingOrder:
    return BlingOrder(
        bling_id=int(numero) * 10,
        numero=numero,
        numeroloja=numeroloja,
        data=data,
        total=D(total),
        totalprodutos=D(total),
        situacao=situacao,
        loja=loja,
        item_index=0,
        preco_custo=custo,
        item_quantidade=1,
        item_codigo="dg057.ci",
    )


def _fin(integration_id, numeroloja, gross, fee, freight, net, *, status="posted", raw=None):
    return MarketplaceOrderFinancial(
        platform=IntegrationPlatform.ML,
        integration_id=integration_id,
        external_order_id=numeroloja,
        pedido_bling=None,
        status=status,
        gross_amount=D(gross),
        fee_amount=D(fee),
        freight_amount=D(freight),
        net_amount=D(net),
        raw=raw or {},
    )


async def _pedido(db, loja: ConciliacaoLoja, numero: str) -> ConciliacaoPedido:
    return (
        await db.execute(
            select(ConciliacaoPedido)
            .where(
                ConciliacaoPedido.integration_id == loja.integration_id,
                ConciliacaoPedido.pedido_bling == numero,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _linha(db, mov_id) -> ConciliacaoMovimento | None:
    return (
        await db.execute(
            select(ConciliacaoMovimento)
            .where(ConciliacaoMovimento.id == mov_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _recalcular(loja: ConciliacaoLoja) -> dict:
    """A rodada numa sessão NOVA, como o robô (a sessão do teste guarda as linhas como
    estavam antes do que a API gravou por outra sessão)."""
    import app.db as _db

    async with _db.SessionLocal() as s:
        fresca = (
            await s.execute(select(ConciliacaoLoja).where(ConciliacaoLoja.id == loja.id))
        ).scalar_one()
        res = await recalcular_loja(s, fresca)
        await s.commit()
    return res


async def _cenario(db, make_user) -> SimpleNamespace:
    """Loja ML jlas2 (início 01/10): A 301001 (Bling 200, liberou 170, custo 100),
    B 301002 (Bling 300, liberou 255, custo 150), C 301003 (Bling 500, aguardando — vendido
    anteontem: com mais de 45 dias vira "vencido") e as linhas de despesa de outubro.
    Recalculada uma vez (o "antes")."""
    loja, integ = await _loja(db, make_user)
    futuro = (datetime.now(UTC) + timedelta(days=60)).isoformat()
    venda_c = datetime.now(UTC) - timedelta(days=2)
    db.add_all(
        [
            _bling("301001", "2000010000001", _brt(2, 9), "200.00", 100.0),
            _bling("301002", "2000010000002", _brt(3, 9), "300.00", 150.0),
            _bling("301003", "2000010000003", venda_c, "500.00", 200.0),
            _fin(integ.id, "2000010000001", "200", "20", "10", "170"),
            _fin(integ.id, "2000010000002", "300", "30", "15", "255"),
            _fin(
                integ.id,
                "2000010000003",
                "500",
                "50",
                "25",
                "425",
                status="estimated",
                raw={"billing": {"results": [{"payment_info": [{"money_release_date": futuro}]}]}},
            ),
        ]
    )
    movs = {
        "lib1": _mov(
            loja, "venda_liberada", _brt(10, 10), credito="170.00", pedido_mkt="2000010000001"
        ),
        "lib2": _mov(
            loja, "venda_liberada", _brt(10, 11), credito="255.00", pedido_mkt="2000010000002"
        ),
        # Product Ads do ML (fatura): não faz parte de dia nenhum
        "ads_ml": _mov(
            loja,
            "fatura_publicidade",
            _brt(6, 12),
            debito="100.00",
            origem="ml_fatura",
            classificacao="publicidade",
            sub="PADS",
        ),
        "ads_ml_antes": _mov(
            loja,
            "fatura_publicidade",
            _brt(20, 12, mes=9),
            debito="12.00",
            origem="ml_fatura",
            classificacao="publicidade",
            sub="PADS",
        ),
        # Ads no extrato (o caso da Amazon: tipo publicidade), classificado por pessoa
        "ads_extrato": _mov(
            loja,
            "publicidade",
            _brt(12, 9),
            debito="60.00",
            classificacao="publicidade",
            vinculado_por="cairo sa",
        ),
        # débito sem dono (classificação vazia)
        "sem_dono": _mov(loja, "outro", _brt(13, 9), debito="30.00"),
        # ajuste que um crédito do mesmo valor anula no mesmo dia (os 9 da TikTok)
        "ajuste": _mov(loja, "ajuste_tiktok", _brt(14, 9), debito="9.99"),
        "ajuste_volta": _mov(loja, "ajuste_tiktok", _brt(14, 15), credito="9.99"),
        # o que nunca pode ser rateado
        "saque": _mov(loja, "saque", _brt(15, 9), debito="50.00", classificacao="saque"),
        "reserva": _mov(loja, "reserva_disputa", _brt(15, 10), debito="10.00", pagamento="P1"),
        "reserva_volta": _mov(
            loja, "reserva_disputa", _brt(15, 11), credito="10.00", pagamento="P1"
        ),
        "fatura_ml": _mov(
            loja, "fatura_cobrada", _brt(16, 9), debito="40.00", classificacao="fatura_ml"
        ),
        "divida": _mov(
            loja, "cobranca_divida", _brt(16, 10), debito="20.00", classificacao="fatura_ml"
        ),
        "credito": _mov(loja, "credito", _brt(17, 9), credito="15.00"),
        "tarifa_fatura": _mov(
            loja, "fatura_tarifa_venda", _brt(6, 13), debito="8.00", origem="ml_fatura", sub="CVV"
        ),
    }
    db.add_all(movs.values())
    await db.commit()
    await recalcular_loja(db, loja)
    await db.commit()
    pedidos = {n: await _pedido(db, loja, n) for n in ("301001", "301002", "301003")}
    for m in movs.values():
        await db.refresh(m)
    return SimpleNamespace(loja=loja, integ=integ, movs=movs, pedidos=pedidos, venda_c=venda_c)


async def _editor(make_user):
    return await make_user(permissions={"conciliacao": {"view": True, "edit": True}})


def _corpo(c, linhas, pedidos, criterio="iguais", **extra) -> dict:
    return {
        "loja": str(c.loja.integration_id),
        "movimento_ids": [str(c.movs[x].id) if isinstance(x, str) else str(x.id) for x in linhas],
        "pedido_ids": [str(c.pedidos[n].id) for n in pedidos],
        "criterio": criterio,
        **extra,
    }


async def _ratear(client, c, linhas, pedidos, criterio="iguais", **extra):
    return await client.post(
        "/api/conciliacao/rateios", json=_corpo(c, linhas, pedidos, criterio, **extra)
    )


def _sem_carimbo(p: dict) -> dict:
    return {k: v for k, v in p.items() if k != "recalculado_em"}


async def _retrato(client, conta: str = "jlas2") -> dict[str, dict]:
    r = await client.get("/api/conciliacao/pedidos", params={"loja": conta, "size": 500})
    assert r.status_code == 200, r.text
    return {p["pedido_bling"]: _sem_carimbo(p) for p in r.json()["itens"]}


# --- regras puras --------------------------------------------------------------------


def _alvos(*pares) -> list[rat.Alvo]:
    return [rat.Alvo(f"id{n}", n, D(b) if b is not None else None) for n, b in pares]


def test_iguais_o_centavo_vai_pro_pedido_de_maior_base():
    """(a) 100,00 em 3 = 33,34 + 33,33 + 33,33: o centavo no de MAIOR total do Bling."""
    alvos = _alvos(("301001", "200"), ("301002", "300"), ("301003", "500"))
    partes = rat.calcular_partes(D("100.00"), alvos, "iguais")
    assert [(a.pedido_bling, v) for a, v in partes] == [
        ("301001", D("33.33")),
        ("301002", D("33.33")),
        ("301003", D("33.34")),
    ]
    assert sum(v for _, v in partes) == D("100.00")
    # empate na base: o menor nº do Bling (como número: 9 antes de 10)
    empate = rat.calcular_partes(
        D("10.00"), _alvos(("10", "50"), ("9", "50"), ("11", "50")), "iguais"
    )
    assert {a.pedido_bling: v for a, v in empate} == {
        "10": D("3.33"),
        "9": D("3.34"),
        "11": D("3.33"),
    }
    # meio arredonda pra cima e a falta sai do de maior base: 0,05 em 2 = 0,03 + 0,02
    meio = rat.calcular_partes(D("0.05"), _alvos(("1", "10"), ("2", "20")), "iguais")
    assert {a.pedido_bling: v for a, v in meio} == {"1": D("0.03"), "2": D("0.02")}
    # pedido aguardando sem base (bling_total vazio) recebe no iguais
    sem_base = rat.calcular_partes(D("1.00"), _alvos(("1", None), ("2", "5")), "iguais")
    assert {a.pedido_bling: v for a, v in sem_base} == {"1": D("0.50"), "2": D("0.50")}


def test_proporcional_pelo_total_do_bling_e_base_zero_recusa():
    """(b) peso = bling_total; a sobra do arredondamento vai pro de maior base."""
    partes = rat.calcular_partes(
        D("100.00"), _alvos(("1", "200"), ("2", "300"), ("3", "500")), "proporcional"
    )
    assert [v for _, v in partes] == [D("20.00"), D("30.00"), D("50.00")]
    partes = rat.calcular_partes(
        D("10.00"), _alvos(("1", "100"), ("2", "100"), ("3", "100.01")), "proporcional"
    )
    assert [v for _, v in partes] == [D("3.33"), D("3.33"), D("3.34")]
    assert sum(v for _, v in partes) == D("10.00")
    for base in ("0", None, "-5"):
        with pytest.raises(rat.RateioInvalido) as e:
            rat.calcular_partes(D("10.00"), _alvos(("1", "100"), ("2", base)), "proporcional")
        assert e.value.code == "base_zero" and e.value.extra["pedidos"] == ["2"]


def test_digitado_soma_exata_e_parte_positiva():
    """(c) a soma tem de bater no centavo; nenhuma parte ≤ 0."""
    alvos = _alvos(("1", "10"), ("2", "20"))
    ok = rat.calcular_partes(D("10.00"), alvos, "digitado", {"id1": "3.50", "id2": 6.5})
    assert [v for _, v in ok] == [D("3.50"), D("6.50")]
    with pytest.raises(rat.RateioInvalido) as e:
        rat.calcular_partes(D("10.00"), alvos, "digitado", {"id1": "3.50", "id2": "6.49"})
    assert e.value.code == "soma_nao_bate" and e.value.extra["diferenca"] == -0.01
    with pytest.raises(rat.RateioInvalido) as e:
        rat.calcular_partes(D("10.00"), alvos, "digitado", {"id1": "10.00", "id2": "0"})
    assert e.value.code == "parte_invalida"
    with pytest.raises(rat.RateioInvalido) as e:
        rat.calcular_partes(D("10.00"), alvos, "digitado", {"id1": "10.00"})
    assert e.value.code == "partes_nao_batem" and e.value.extra["faltando"] == ["2"]
    with pytest.raises(rat.RateioInvalido) as e:
        rat.calcular_partes(D("10.00"), alvos, "digitado", None)
    assert e.value.code == "partes_obrigatorias"
    # muitos pedidos pra pouco dinheiro: parte zerada é recusada (CHECK valor > 0)
    with pytest.raises(rat.RateioInvalido) as e:
        rat.calcular_partes(
            D("0.02"), _alvos(("1", "1"), ("2", "1"), ("3", "1"), ("4", "1"), ("5", "9")), "iguais"
        )
    assert e.value.code == "parte_zerada"
    with pytest.raises(rat.RateioInvalido) as e:
        rat.calcular_partes(D("1.00"), alvos, "outro")
    assert e.value.code == "criterio_invalido"


def test_sobrou_e_margem_desconta_o_rateio_e_o_cancelado_tambem():
    """O rateio entra no "fora" como o frete pago e o DIFAL — inclusive no cancelado."""
    assert sobrou_e_margem(
        D("170"), D("100"), D("0"), None, cancelado=False, imposto=D("2"), rateio=D("50")
    ) == (D("18"), D("0.1800"))
    assert sobrou_e_margem(D("0"), D("0"), D("0"), None, cancelado=True, rateio=D("33.34")) == (
        D("-33.34"),
        None,
    )
    assert sobrou_e_margem(None, D("100"), D("0"), None, cancelado=False, rateio=D("5")) == (
        None,
        None,
    )
    # pedido fora da loja: troca só a parte na conta da última rodada
    assert rat.sobrou_com_rateio_novo(D("55"), D("150"), D("50"), None) == (D("105"), D("0.7000"))
    assert rat.sobrou_com_rateio_novo(None, D("150"), D("50"), None) == (None, None)


# --- listas da tela ------------------------------------------------------------------


async def test_despesas_sem_pedido_e_pedidos_elegiveis(db, make_user, auth_as, client):
    """Decisão 8: só débito sem pedido, da loja, depois do início, com classificação de
    despesa; aviso do crédito igual; dia fechado marcado (a fatura não tem dia)."""
    c = await _cenario(db, make_user)
    db.add(
        ConciliacaoDia(
            integration_id=c.loja.integration_id,
            dia=date(2026, 10, 12),
            fechado_em=datetime(2026, 10, 13, 9, tzinfo=UTC),
            fechado_por="robô",
        )
    )
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.get(
        "/api/conciliacao/despesas-sem-pedido",
        params={"loja": str(c.loja.integration_id), "de": "2026-09-01", "ate": "2026-10-31"},
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    por_id = {x["id"]: x for x in corpo["linhas"]}
    esperadas = {"ads_ml", "ads_extrato", "sem_dono", "ajuste"}
    assert set(por_id) == {str(c.movs[k].id) for k in esperadas}
    assert corpo["total"] == 4 and corpo["valor_total"] == 199.99
    ads = por_id[str(c.movs["ads_ml"].id)]
    assert ads["valor"] == 100.0 and ads["tipo_label"] == "Product Ads (fatura do ML)"
    assert ads["dia_fechado"] is False and ads["tem_credito_igual"] is False
    assert por_id[str(c.movs["ads_extrato"].id)]["dia_fechado"] is True
    assert por_id[str(c.movs["ajuste"].id)]["tem_credito_igual"] is True
    assert por_id[str(c.movs["sem_dono"].id)]["classificacao"] is None
    # pelo nome da conta também; o período corta
    r = await client.get(
        "/api/conciliacao/despesas-sem-pedido",
        params={"loja": "jlas2", "de": "2026-10-12", "ate": "2026-10-13"},
    )
    assert {x["id"] for x in r.json()["linhas"]} == {
        str(c.movs["ads_extrato"].id),
        str(c.movs["sem_dono"].id),
    }
    # pedidos que podem receber: os três (C aguardando também); cancelado/fora/sem venda não
    db.add(
        ConciliacaoPedido(
            integration_id=c.loja.integration_id,
            platform=c.loja.platform,
            pedido_bling="301009",
            data_pedido=_brt(5, 9),
            bling_total=D("99.00"),
            situacao="cancelado",
            etapa="finalizado",
        )
    )
    await db.commit()
    r = await client.get(
        "/api/conciliacao/rateios/pedidos-elegiveis",
        params={"loja": str(c.loja.integration_id), "de": "2026-10-01"},
    )
    assert r.status_code == 200, r.text
    peds = r.json()["pedidos"]
    assert [p["pedido_bling"] for p in peds] == ["301001", "301002", "301003"]
    assert r.json()["total"] == 3
    assert peds[2]["situacao"] == "aguardando" and peds[2]["sobrou"] is None
    assert peds[0]["bling_total"] == 200.0 and peds[0]["id"] == str(c.pedidos["301001"].id)
    r = await client.get(
        "/api/conciliacao/rateios/pedidos-elegiveis",
        params={"loja": "jlas2", "de": "2026-10-03", "ate": "2026-10-03"},
    )
    assert [p["pedido_bling"] for p in r.json()["pedidos"]] == ["301002"]
    r = await client.get(
        "/api/conciliacao/rateios/pedidos-elegiveis",
        params={"loja": "jlas2", "situacao": "aguardando"},
    )
    assert [p["pedido_bling"] for p in r.json()["pedidos"]] == ["301003"]
    r = await client.get("/api/conciliacao/despesas-sem-pedido", params={"loja": "nao-existe"})
    assert r.status_code == 404


async def test_ate_no_ultimo_dia_do_calendario_e_periodo_aberto(db, make_user, auth_as, client):
    """Revisão 2 de 19/11: ?ate=9999-12-31 (dá pra digitar no campo de data) somava um
    dia a date.max → OverflowError → 500. É o mesmo que não ter fim."""
    c = await _cenario(db, make_user)
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    loja = str(c.loja.integration_id)
    for rota, chave in (
        ("/api/conciliacao/despesas-sem-pedido", "linhas"),
        ("/api/conciliacao/rateios/pedidos-elegiveis", "pedidos"),
    ):
        aberto = await client.get(rota, params={"loja": loja})
        r = await client.get(rota, params={"loja": loja, "ate": "9999-12-31"})
        assert r.status_code == 200, (rota, r.text)
        assert [x["id"] for x in r.json()[chave]] == [x["id"] for x in aberto.json()[chave]]
        assert r.json()[chave], rota
    r = await client.get(
        "/api/conciliacao/despesas-sem-pedido", params={"loja": loja, "ate": "9999-12-31"}
    )
    assert r.json()["ate"] == "9999-12-31"


# --- (a)(b)(c) a prévia e a gravação --------------------------------------------------


async def test_a_iguais_grava_e_o_centavo_vai_pro_de_maior_base(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    quem = await _editor(make_user)
    auth_as(quem)
    previa = await client.post(
        "/api/conciliacao/rateios/previa",
        json=_corpo(c, ["ads_ml"], ["301001", "301002", "301003"], "iguais"),
    )
    assert previa.status_code == 200, previa.text
    p = previa.json()
    assert p["valor_total"] == 100.0 and p["soma"] == 100.0 and p["confere"] is True
    assert [(x["pedido_bling"], x["valor"]) for x in p["partes"]] == [
        ("301001", 33.33),
        ("301002", 33.33),
        ("301003", 33.34),
    ]
    assert p["partes"][2]["base"] == 500.0
    # a prévia não grava nada
    assert (await db.execute(select(ConciliacaoRateio))).first() is None
    r = await _ratear(
        client,
        c,
        ["ads_ml"],
        ["301001", "301002", "301003"],
        "iguais",
        descricao="Ads ML 01–07/10",
        periodo_de="2026-10-01",
        periodo_ate="2026-10-07",
        filtro={"situacao": None},
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["valor_total"] == 100.0 and corpo["criterio"] == "iguais"
    assert corpo["criado_por"] == "—" and corpo["ativo"] is True
    assert corpo["descricao"] == "Ads ML 01–07/10" and corpo["periodo_de"] == "2026-10-01"
    assert corpo["n_pedidos"] == 3 and corpo["n_linhas"] == 1
    assert {x["pedido_bling"]: x["valor"] for x in corpo["partes"]} == {
        "301001": 33.33,
        "301002": 33.33,
        "301003": 33.34,
    }
    assert corpo["avisos"] == {
        "tem_pedido_cancelado": False,
        "pedidos_cancelados": [],
        "pedidos_cancelados_plataforma": [],
        "orfao": False,
    }
    linha = await _linha(db, c.movs["ads_ml"].id)
    assert linha.classificacao == "rateado" and linha.vinculado_por == "—"
    assert linha.pedido_bling is None
    origem = (await db.execute(select(ConciliacaoRateioOrigem))).scalar_one()
    assert origem.classificacao_anterior == "publicidade" and origem.valor == D("100.00")
    assert (
        origem.movimento_id == c.movs["ads_ml"].id
        and origem.id_externo == c.movs["ads_ml"].id_externo
    )
    # a coluna dos pedidos (aguardando também, com o Sobrou vazio)
    a = await _pedido(db, c.loja, "301001")
    b = await _pedido(db, c.loja, "301002")
    cc = await _pedido(db, c.loja, "301003")
    assert (a.rateio, b.rateio, cc.rateio) == (D("33.33"), D("33.33"), D("33.34"))
    assert a.sobrou == D("36.67") and b.sobrou == D("71.67") and cc.sobrou is None
    # GET /rateios/{id} e a lista
    r2 = await client.get(f"/api/conciliacao/rateios/{corpo['id']}")
    assert r2.status_code == 200 and r2.json()["id"] == corpo["id"]
    r3 = await client.get("/api/conciliacao/rateios", params={"loja": "jlas2"})
    assert [x["id"] for x in r3.json()["rateios"]] == [corpo["id"]] and r3.json()["total"] == 1
    r4 = await client.get(
        "/api/conciliacao/rateios",
        params={"loja": "jlas2", "de": "2026-10-06", "ate": "2026-10-06"},
    )
    assert r4.json()["total"] == 1  # pela data da linha
    r5 = await client.get(
        "/api/conciliacao/rateios",
        params={"loja": "jlas2", "de": "2026-09-01", "ate": "2026-09-02"},
    )
    assert r5.json()["total"] == 0
    r6 = await client.get(
        "/api/conciliacao/rateios", params={"movimento_id": str(c.movs["ads_ml"].id)}
    )
    assert r6.json()["total"] == 1
    assert (await client.get(f"/api/conciliacao/rateios/{c.movs['ads_ml'].id}")).status_code == 404


async def test_b_proporcional_e_base_zero(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    r = await client.post(
        "/api/conciliacao/rateios/previa",
        json=_corpo(c, ["ads_ml"], ["301001", "301002", "301003"], "proporcional"),
    )
    assert r.status_code == 200, r.text
    assert [x["valor"] for x in r.json()["partes"]] == [20.0, 30.0, 50.0]
    # o padrão é o proporcional
    corpo = _corpo(c, ["ads_ml", "sem_dono"], ["301001", "301002", "301003"])
    corpo.pop("criterio")
    r = await client.post("/api/conciliacao/rateios/previa", json=corpo)
    assert r.json()["criterio"] == "proporcional" and r.json()["valor_total"] == 130.0
    assert [x["valor"] for x in r.json()["partes"]] == [26.0, 39.0, 65.0]
    await db.execute(
        update(ConciliacaoPedido)
        .where(ConciliacaoPedido.id == c.pedidos["301002"].id)
        .values(bling_total=D("0"))
    )
    await db.commit()
    r = await client.post(
        "/api/conciliacao/rateios/previa",
        json=_corpo(c, ["ads_ml"], ["301001", "301002"], "proporcional"),
    )
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "base_zero" and d["pedidos"] == ["301002"]
    assert "partes iguais" in d["mensagem"] and d["message"] == d["mensagem"]
    # 17/12 (M-1070): o nº na plataforma junto e "Bling" fora do texto
    assert d["pedidos_plataforma"] == ["2000010000002"] and "Bling" not in d["mensagem"]
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002"], "proporcional")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "base_zero"
    # com partes iguais passa
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002"], "iguais")
    assert r.status_code == 200, r.text


async def test_c_digitado(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    ida, idb = str(c.pedidos["301001"].id), str(c.pedidos["301002"].id)

    async def previa(partes):
        return await client.post(
            "/api/conciliacao/rateios/previa",
            json=_corpo(c, ["ads_ml"], ["301001", "301002"], "digitado", partes=partes),
        )

    r = await previa([{"pedido_id": ida, "valor": 70}, {"pedido_id": idb, "valor": "29.99"}])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "soma_nao_bate"
    assert r.json()["detail"]["diferenca"] == -0.01
    r = await previa([{"pedido_id": ida, "valor": 100}, {"pedido_id": idb, "valor": 0}])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "parte_invalida"
    r = await previa([{"pedido_id": ida, "valor": 110}, {"pedido_id": idb, "valor": -10}])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "parte_invalida"
    r = await previa([{"pedido_id": ida, "valor": 100}])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "partes_nao_batem"
    # 17/12 (M-1070): "faltando" também pelo nº na plataforma
    assert r.json()["detail"]["faltando"] == ["301002"]
    assert r.json()["detail"]["faltando_plataforma"] == ["2000010000002"]
    r = await previa(None)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "partes_obrigatorias"
    # NaN (texto ou o literal do JSON) e infinito: 422, nunca 500 — nem na gravação
    for ruim in ("NaN", "-NaN", "nan", "Infinity", "1e30"):
        r = await previa([{"pedido_id": ida, "valor": ruim}, {"pedido_id": idb, "valor": "100"}])
        assert r.status_code == 422 and r.json()["detail"]["code"] == "valor_invalido", ruim
    nan_json = json.dumps(  # o json do Python escreve o literal NaN (allow_nan)
        _corpo(
            c,
            ["ads_ml"],
            ["301001", "301002"],
            "digitado",
            partes=[{"pedido_id": ida, "valor": float("nan")}, {"pedido_id": idb, "valor": 100}],
        )
    )
    assert "NaN" in nan_json
    for url in ("/api/conciliacao/rateios/previa", "/api/conciliacao/rateios"):
        r = await client.post(url, content=nan_json, headers={"content-type": "application/json"})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "valor_invalido", url
    assert (await _linha(db, c.movs["ads_ml"].id)).classificacao == "publicidade"
    partes = [{"pedido_id": ida, "valor": 70.01}, {"pedido_id": idb, "valor": "29.99"}]
    r = await previa(partes)
    assert r.status_code == 200, r.text
    assert [x["valor"] for x in r.json()["partes"]] == [70.01, 29.99] and r.json()["confere"]
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002"], "digitado", partes=partes)
    assert r.status_code == 200, r.text
    assert (await _pedido(db, c.loja, "301001")).rateio == D("70.01")


# --- (d)(e) quem recebe e o que pode ser rateado -----------------------------------------


async def test_d_pedidos_que_nao_podem_receber(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    outra, _ = await _loja(db, make_user, conta="kia (ml)", loja_bling="204000002")
    extra = {}
    # o que deixou de ser venda (= o que faz o rateio avisar "pedido cancelado"): o
    # estornado_depois, o devolvido e o "bateu" sem nada recebido também (teste de 19/11:
    # o estornado era aceito e o rateio já nascia com o aviso)
    for numero, situacao, loja, custo_regra, recebido, *dev in (
        ("301010", "cancelado", c.loja, None, None),
        ("301011", "fora_da_loja", c.loja, None, None),
        ("301012", "sem_venda", c.loja, None, None),
        ("301013", "estornado_depois", c.loja, None, D("0")),
        ("301014", "bateu", c.loja, "devolvido", D("80")),
        ("301015", "bateu", c.loja, None, D("0")),
        ("301016", "bateu", c.loja, None, D("80")),  # este pode
        # estornado que ficou com parte do dinheiro (mediação com o produto entregue): venda
        ("301017", "estornado_depois", c.loja, None, D("50")),
        ("301018", "estornado_depois", c.loja, None, None),  # nada sabido: não recebe
        ("301001", "bateu", outra, None, None),  # o mesmo nº em outra conta
        # 30/11: devolvido antes de liquidar (TikTok, 529cba6d): aguardando com previsto
        # negativo e nada liberado não recebe; liberado, ou já "vencido", recebe
        ("301019", "aguardando", c.loja, None, None, D("-12.58"), None),
        ("301020", "vencido", c.loja, None, None, D("-12.58"), None),  # este pode
        ("301021", "aguardando", c.loja, None, None, D("-12.58"), _brt(6)),  # este pode
        ("301022", "aguardando", c.loja, None, None, D("30"), None),  # este pode
    ):
        liquido, liberado = dev if dev else (None, None)
        p = ConciliacaoPedido(
            integration_id=loja.integration_id,
            platform=loja.platform,
            pedido_bling=numero,
            data_pedido=_brt(5),
            bling_total=D("100"),
            situacao=situacao,
            custo_regra=custo_regra,
            recebido=recebido,
            venda_liquido=liquido,
            liberado_em=liberado,
        )
        db.add(p)
        extra[(numero, loja.conta)] = p
    await db.commit()
    auth_as(await _editor(make_user))

    async def previa(ids):
        corpo = _corpo(c, ["ads_ml"], [], "iguais")
        corpo["pedido_ids"] = [str(i) for i in ids]
        return await client.post("/api/conciliacao/rateios/previa", json=corpo)

    a = c.pedidos["301001"].id
    for numero, motivo in (
        ("301010", "cancelado"),
        ("301011", "saiu da conta"),
        ("301012", "venda não lida"),
        ("301013", "estornado depois"),
        ("301014", "devolvido"),
        ("301015", "nada recebido"),
        ("301018", "estornado depois"),
        ("301019", "devolvido antes de liquidar"),
    ):
        r = await previa([a, extra[(numero, "jlas2")].id])
        assert r.status_code == 422, r.text
        d = r.json()["detail"]
        assert d["code"] == "pedido_nao_pode_receber" and d["pedidos"] == [numero]
        assert d["detalhes"][0]["motivo"] == motivo
    for pode in ("301016", "301017", "301020", "301021", "301022"):
        r = await previa([a, extra[(pode, "jlas2")].id])
        assert r.status_code == 200, (pode, r.text)
    # a lista não oferece quem não pode receber (a mesma regra)
    r = await client.get("/api/conciliacao/rateios/pedidos-elegiveis", params={"loja": "jlas2"})
    nums = {p["pedido_bling"] for p in r.json()["pedidos"]}
    assert {"301016", "301017", "301001", "301020", "301021", "301022"} <= nums
    assert not nums & {
        "301010",
        "301011",
        "301012",
        "301013",
        "301014",
        "301015",
        "301018",
        "301019",
    }
    sb = {p["pedido_bling"]: p for p in r.json()["pedidos"]}
    assert "situacao_bling" in sb["301016"]
    r = await previa([a, extra[("301001", "kia (ml)")].id])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pedido_nao_encontrado"
    assert r.json()["detail"]["pedidos"] == ["301001"]
    inexistente = "00000000-0000-0000-0000-00000000abcd"
    r = await previa([a, inexistente])
    assert r.status_code == 422 and r.json()["detail"]["pedidos"] == [inexistente]
    # 17/12 (M-1070): id desconhecido segue o id também na lista nova
    assert r.json()["detail"]["pedidos_plataforma"] == [inexistente]
    r = await previa([a, a])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pedido_repetido"
    assert r.json()["detail"]["pedidos"] == ["301001"]
    assert r.json()["detail"]["pedidos_plataforma"] == ["2000010000001"]
    r = await previa([])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sem_pedidos"
    # gravação recusa igual (e não marca a linha)
    corpo = _corpo(c, ["ads_ml"], ["301001"], "iguais")
    corpo["pedido_ids"].append(str(extra[("301010", "jlas2")].id))
    r = await client.post("/api/conciliacao/rateios", json=corpo)
    assert r.status_code == 422
    assert (await _linha(db, c.movs["ads_ml"].id)).classificacao == "publicidade"


async def test_d_regra_de_quem_recebe_igual_em_sql_e_em_python(db, make_user):
    """pode_receber_parte (SQL: lista de elegíveis e conferência depois do recálculo) e
    motivo_pedido_sem_parte (Python: /previa, POST e o aviso do rateio feito) dão o MESMO
    resultado em toda combinação — e o NOT do SQL nunca vira NULL (o pedido não pode
    escapar das duas listas). Revisão de 20/11."""
    from app.routers.conciliacao import SITUACAO_LABELS

    c = await _cenario(db, make_user)
    combos = []
    n = 400000
    # 30/11: + previsto e liberação (devolvido antes de liquidar, 529cba6d)
    for situacao in [*SITUACAO_LABELS, "situacao_nova"]:
        for custo_regra in (None, "devolvido", "cheio", "manutencao"):
            for recebido in (None, D("-5"), D("0"), D("0.01"), D("10")):
                for liquido in (None, D("-12.58"), D("0"), D("5")):
                    for liberado in (None, _brt(6)):
                        n += 1
                        db.add(
                            ConciliacaoPedido(
                                integration_id=c.loja.integration_id,
                                platform=c.loja.platform,
                                pedido_bling=str(n),
                                data_pedido=_brt(5),
                                bling_total=D("100"),
                                situacao=situacao,
                                custo_regra=custo_regra,
                                recebido=recebido,
                                venda_liquido=liquido,
                                liberado_em=liberado,
                            )
                        )
                        combos.append((str(n), situacao, custo_regra, recebido, liquido, liberado))
    await db.commit()
    nums = [x[0] for x in combos]
    ped = ConciliacaoPedido
    sim = set(
        (
            await db.execute(
                select(ped.pedido_bling).where(
                    ped.pedido_bling.in_(nums), rat.pode_receber_parte(ped)
                )
            )
        )
        .scalars()
        .all()
    )
    nao = set(
        (
            await db.execute(
                select(ped.pedido_bling).where(
                    ped.pedido_bling.in_(nums), ~rat.pode_receber_parte(ped)
                )
            )
        )
        .scalars()
        .all()
    )
    assert sim | nao == set(nums) and not sim & nao  # nenhum NULL
    for numero, situacao, custo_regra, recebido, liquido, liberado in combos:
        pode = (
            rat.motivo_pedido_sem_parte(
                situacao, custo_regra, recebido, venda_liquido=liquido, liberado_em=liberado
            )
            is None
        )
        assert (numero in sim) == pode, (situacao, custo_regra, recebido, liquido, liberado)
    # devolvido antes de liquidar (TikTok, Poofy 307730): aguardando com previsto
    # negativo e nada liberado não recebe; liberado ou previsto ≥ 0, recebe
    assert (
        rat.motivo_pedido_sem_parte("aguardando", None, None, venda_liquido=D("-12.58"))
        == "devolvido antes de liquidar"
    )
    assert rat.motivo_pedido_sem_parte("aguardando", None, None, venda_liquido=D("5")) is None
    assert (
        rat.motivo_pedido_sem_parte(
            "aguardando", None, None, venda_liquido=D("-12.58"), liberado_em=_brt(6)
        )
        is None
    )
    # o "vencido" recebe (regra aprovada; o TikTok devolvido há mais de 30 dias volta a
    # "vencido" como anomalia e cai no aviso + Refazer se liquidar sem dinheiro)
    assert rat.motivo_pedido_sem_parte("vencido", None, None, venda_liquido=D("-1")) is None
    # o estornado que ficou com dinheiro recebe; o que não ficou, não
    assert rat.motivo_pedido_sem_parte("estornado_depois", "cheio", D("10")) is None
    assert rat.motivo_pedido_sem_parte("estornado_depois", "cheio", D("0")) == "estornado depois"


@pytest.mark.parametrize("como", ["cancelado", "fora_da_loja"])
async def test_d_pedido_que_mudou_no_bling_desde_a_ultima_rodada_nao_recebe(
    db, make_user, auth_as, client, como
):
    """Revisão 2 de 19/11: a situação conferida é a da última rodada (gravada); o
    recálculo do próprio POST lê o Bling de agora. Pedido cancelado (ou que saiu da loja)
    no Bling depois da rodada recebia a parte assim mesmo (decisão 2): agora 422 e nada
    fica gravado — nem o rateio, nem a linha "rateado", nem o recálculo."""
    c = await _cenario(db, make_user)
    s_a = (await _pedido(db, c.loja, "301001")).sobrou
    if como == "cancelado":
        await db.execute(
            update(BlingOrder).where(BlingOrder.numero == "301003").values(situacao="Cancelado")
        )
    else:
        await db.execute(delete(BlingOrder).where(BlingOrder.numero == "301003"))
    await db.commit()
    auth_as(await _editor(make_user))
    # a lista ainda mostra o C como aguardando (gravado na última rodada)
    r = await client.get("/api/conciliacao/rateios/pedidos-elegiveis", params={"loja": "jlas2"})
    assert "301003" in [p["pedido_bling"] for p in r.json()["pedidos"]]
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301003"])
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "pedido_nao_pode_receber" and d["pedidos"] == ["301003"]
    assert d["detalhes"][0]["situacao"] == como
    # 17/12 (M-1070): sem "Bling" no texto e o nº na plataforma junto
    assert "mudou desde a última rodada" in d["mensagem"] and d["mensagem"] == d["message"]
    assert "Bling" not in d["mensagem"] and "Bling" not in d["detalhes"][0]["motivo"]
    assert d["detalhes"][0]["motivo"].endswith("(mudou desde a última rodada)")
    assert d["pedidos_plataforma"] == ["2000010000003"]
    assert d["detalhes"][0]["numeroloja"] == "2000010000003"
    # nada gravado
    assert (await _linha(db, c.movs["ads_ml"].id)).classificacao == "publicidade"
    assert (await db.execute(select(ConciliacaoRateio))).first() is None
    assert (await db.execute(select(ConciliacaoRateioOrigem))).first() is None
    a = await _pedido(db, c.loja, "301001")
    assert (a.rateio, a.sobrou) == (None, s_a)
    # sem o C, grava
    r = await _ratear(client, c, ["ads_ml"], ["301001"])
    assert r.status_code == 200, r.text
    assert (await _pedido(db, c.loja, "301001")).rateio == D("100.00")
    cc = await _pedido(db, c.loja, "301003")
    assert cc.situacao == como and cc.rateio is None


async def test_e_linhas_que_nao_podem_ser_rateadas(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    outra, _ = await _loja(db, make_user, conta="kia (ml)", loja_bling="204000002")
    de_outra = _mov(outra, "outro", _brt(13), debito="5.00")
    db.add(de_outra)
    await db.commit()
    auth_as(await _editor(make_user))
    casos = {
        # 17/12 (M-1070): nome da plataforma + nº nela
        "lib1": "já está vinculada ao pedido Mercado Livre 2000010000001",
        "saque": "saque não é despesa",
        "reserva": "reserva vai e volta: não é despesa",
        "fatura_ml": "pagamento da fatura do ML (o Ads já entra pelas linhas da fatura)",
        "divida": "segurado pra pagar a fatura do ML",
        "credito": "é crédito (ou zero), não despesa",
        "ads_ml_antes": "é de antes do início da conta (01/10/2026)",
        "tarifa_fatura": "linha da fatura do ML que não é publicidade (Product Ads)",
    }
    for chave, motivo in casos.items():
        r = await client.post(
            "/api/conciliacao/rateios", json=_corpo(c, ["ads_ml", chave], ["301001", "301002"])
        )
        assert r.status_code == 422, (chave, r.text)
        d = r.json()["detail"]
        assert d["code"] == "linha_nao_rateavel", chave
        assert d["linhas"] == [
            {
                "id": str(c.movs[chave].id),
                "motivo": motivo,
                "tipo": c.movs[chave].tipo,
                "descricao": c.movs[chave].descricao,
                "valor": float(c.movs[chave].debito - c.movs[chave].credito),
            }
        ], chave
    r = await client.post(
        "/api/conciliacao/rateios", json=_corpo(c, ["ads_ml", de_outra], ["301001"])
    )
    assert r.status_code == 422 and r.json()["detail"]["linhas"] == [
        {"id": str(de_outra.id), "motivo": "é de outra conta"}
    ]
    r = await client.post(
        "/api/conciliacao/rateios", json=_corpo(c, ["ads_ml", "ads_ml"], ["301001"])
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "linha_repetida"
    r = await client.post("/api/conciliacao/rateios", json=_corpo(c, [], ["301001"]))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sem_linhas"
    # já rateada: 409
    assert (await _ratear(client, c, ["ads_ml"], ["301001"])).status_code == 200
    r = await _ratear(client, c, ["ads_ml", "sem_dono"], ["301002"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "linha_rateada"
    assert r.json()["detail"]["linhas"] == [str(c.movs["ads_ml"].id)]
    r = await client.post("/api/conciliacao/rateios/previa", json=_corpo(c, ["ads_ml"], ["301002"]))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "linha_rateada"
    # a linha rateada sai da lista de despesas
    r = await client.get("/api/conciliacao/despesas-sem-pedido", params={"loja": "jlas2"})
    assert str(c.movs["ads_ml"].id) not in {x["id"] for x in r.json()["linhas"]}


# --- (f)(g) dia fechado e trava -------------------------------------------------------


async def test_f_rateio_em_dia_fechado_nao_mexe_no_dia(db, make_user, auth_as, client):
    """Decisão 7: ratear em dia FECHADO vale sem reabrir — crédito, débito e saldo do dia
    não mudam (só o destino da linha, carimbado)."""
    c = await _cenario(db, make_user)
    fechado_em = datetime(2026, 10, 13, 9, 30, tzinfo=UTC)
    db.add(
        ConciliacaoDia(
            integration_id=c.loja.integration_id,
            dia=date(2026, 10, 12),
            fechado_em=fechado_em,
            fechado_por="robô",
        )
    )
    await db.commit()
    auth_as(await _editor(make_user))
    params = {"loja": "jlas2", "dia": "2026-10-12"}
    antes = (await client.get("/api/conciliacao/extrato", params=params)).json()
    assert antes["fechado"]["por"] == "robô"
    r = await _ratear(client, c, ["ads_extrato"], ["301001", "301002"])
    assert r.status_code == 200, r.text
    depois = (await client.get("/api/conciliacao/extrato", params=params)).json()
    assert depois["fechado"] == antes["fechado"]
    assert depois["totais"] == antes["totais"]
    assert depois["resolvidos"] == antes["resolvidos"]
    dia = (
        await db.execute(
            select(ConciliacaoDia)
            .where(ConciliacaoDia.integration_id == c.loja.integration_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert dia.fechado_em == fechado_em and dia.reaberto_em is None


async def test_g_trava_da_loja_ocupada_responde_409(db, make_user, auth_as, client, monkeypatch):
    from sqlalchemy import text

    import app.db as _db
    from app.services import conciliacao_jobs as jobs
    from app.services.advisory_lock import SYNC_NAMESPACE

    monkeypatch.setattr(jobs, "ESPERA_TRAVA_CLIQUE", "300ms")
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002"])
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    chave = {"ns": SYNC_NAMESPACE, "key": jobs._lock_key(c.loja.integration_id)}
    async with _db.SessionLocal() as rodada:
        got = (
            await rodada.execute(text("SELECT pg_try_advisory_xact_lock(:ns, :key)"), chave)
        ).scalar()
        assert got is True
        r = await _ratear(client, c, ["sem_dono"], ["301001"])
        assert r.status_code == 409 and r.json()["detail"]["code"] == "rodada_em_andamento"
        r = await client.post(f"/api/conciliacao/rateios/{rid}/desfazer", json={"motivo": "teste"})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "rodada_em_andamento"
        await rodada.rollback()
    assert (await _linha(db, c.movs["sem_dono"].id)).classificacao is None
    r = await client.post(f"/api/conciliacao/rateios/{rid}/desfazer", json={"motivo": "teste"})
    assert r.status_code == 200, r.text


async def test_g_sem_loja_do_bling_ligada_ratear_e_desfazer_respondem_409(
    db, make_user, auth_as, client
):
    """Revisão 2 de 19/11: sem loja do Bling ligada a rodada volta cedo sem mexer nos
    pedidos. Ratear gravava a linha "rateado" (fora das Cobranças) sem a parte em pedido
    nenhum; desfazer devolvia a linha às Cobranças com a parte ainda descontada (despesa
    em dobro). Agora os dois respondem 409 e nada muda."""

    async def ligar(sim: bool) -> None:
        await db.execute(
            update(StoreInfo)
            .where(StoreInfo.account_name == "jlas2")
            .values(archived_at=None if sim else datetime.now(UTC))
        )
        await db.commit()

    c = await _cenario(db, make_user)
    s_a = (await _pedido(db, c.loja, "301001")).sobrou
    auth_as(await _editor(make_user))
    await ligar(False)
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002"])
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["code"] == "sem_bling" and "sem loja do Bling" in d["mensagem"]
    assert d["mensagem"] == d["message"]
    assert (await _linha(db, c.movs["ads_ml"].id)).classificacao == "publicidade"
    assert (await db.execute(select(ConciliacaoRateio))).first() is None
    a = await _pedido(db, c.loja, "301001")
    assert (a.rateio, a.sobrou) == (None, s_a)
    # religada, rateia; desligada de novo, o desfazer também não passa
    await ligar(True)
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002"])
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    await ligar(False)
    r = await client.post(f"/api/conciliacao/rateios/{rid}/desfazer", json={"motivo": "teste"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "sem_bling", r.text
    assert (await _linha(db, c.movs["ads_ml"].id)).classificacao == "rateado"
    rat_ = (
        await db.execute(select(ConciliacaoRateio).execution_options(populate_existing=True))
    ).scalar_one()
    assert rat_.desfeito_em is None
    a = await _pedido(db, c.loja, "301001")
    assert (a.rateio, a.sobrou) == (D("50.00"), s_a - D("50.00"))
    await ligar(True)
    r = await client.post(f"/api/conciliacao/rateios/{rid}/desfazer", json={"motivo": "teste"})
    assert r.status_code == 200, r.text
    a = await _pedido(db, c.loja, "301001")
    assert (a.rateio, a.sobrou) == (None, s_a)


# --- (h)(i) o recálculo e as somas ----------------------------------------------------


async def test_h_recalculo_idempotente_sobrou_cai_a_parte_e_situacao_fica(
    db, make_user, auth_as, client
):
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    antes = await _retrato(client)
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002"], "proporcional")
    assert r.status_code == 200, r.text  # 100 × 200/500 = 40; × 300/500 = 60
    depois = await _retrato(client)
    for numero, parte in (("301001", 40.0), ("301002", 60.0)):
        a, d = antes[numero], depois[numero]
        assert d["rateio"] == parte and a["rateio"] is None
        assert d["sobrou"] == pytest.approx(a["sobrou"] - parte)
        assert d["margem"] == pytest.approx(round(d["sobrou"] / d["custo"], 4))
        mudou = {k for k in a if a[k] != d[k]}
        assert mudou == {"rateio", "sobrou", "margem"}, (numero, mudou)
    assert depois["301003"] == antes["301003"]  # sem parte, nada muda
    # recalcular 2 vezes dá o mesmo resultado
    await _recalcular(c.loja)
    await _recalcular(c.loja)
    assert await _retrato(client) == depois


async def test_i_cobrancas_e_sobrou_sem_conta_dupla(db, make_user, auth_as, client, monkeypatch):
    """A linha sai das Cobranças (fica a linha informativa) e entra no Sobrou dos
    pedidos — uma vez só, inclusive o Ads no extrato (tipo publicidade, o caso da
    Amazon) e o débito sem dono."""
    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 10, 31))
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))

    async def resumo() -> dict:
        r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-31"})
        assert r.status_code == 200, r.text
        return r.json()

    params = {"loja": "jlas2", "dia": "2026-10-13"}
    linha = next(
        x
        for x in (await client.get("/api/conciliacao/extrato", params=params)).json()["movimentos"]
        if x["id"] == str(c.movs["sem_dono"].id)
    )
    assert linha["status"] == "pendente"
    antes = await resumo()
    cob_a = antes["lojas"][0]["cobrancas"]
    rm_a = antes["lojas"][0]["resultado_mes"]
    r = await _ratear(
        client, c, ["ads_ml", "ads_extrato", "sem_dono"], ["301001", "301002", "301003"]
    )
    assert r.status_code == 200, r.text
    partes = {x["pedido_bling"]: x["valor"] for x in r.json()["partes"]}
    assert partes == {"301001": 63.33, "301002": 63.33, "301003": 63.34}
    linha = next(
        x
        for x in (await client.get("/api/conciliacao/extrato", params=params)).json()["movimentos"]
        if x["id"] == str(c.movs["sem_dono"].id)
    )
    assert (
        linha["status"] == "classificado"
        and linha["classificacao_label"] == "Rateada entre pedidos"
    )
    depois = await resumo()
    cob_d = depois["lojas"][0]["cobrancas"]
    rm_d = depois["lojas"][0]["resultado_mes"]
    total_a = cob_a["publicidade"] + cob_a["penalidades"]
    total_d = cob_d["publicidade"] + cob_d["penalidades"]
    assert total_d == pytest.approx(total_a - 190.0)
    assert cob_d["publicidade"] == pytest.approx(cob_a["publicidade"] - 160.0)
    assert cob_d["sem_dono"] == cob_a["sem_dono"] - 1
    assert (cob_d["rateado"], cob_d["rateado_linhas"]) == (190.0, 3)
    assert (cob_a["rateado"], cob_a["rateado_linhas"]) == (0.0, 0)
    assert depois["empresa"]["cobrancas"]["rateado"] == 190.0
    # Sobrou dos liberados no mês (A e B): cai exatamente a parte deles
    assert rm_d["liberados_sobrou"] == pytest.approx(rm_a["liberados_sobrou"] - 126.66)
    assert rm_d["liberados_rateio"] == 126.66 and rm_a["liberados_rateio"] == 0.0
    assert rm_d["liberados_recebido"] == rm_a["liberados_recebido"]
    # os cartões do mês (vendidos em outubro: A e B)
    assert depois["lojas"][0]["mes"]["rateio"] == 126.66
    assert depois["lojas"][0]["mes"]["sobrou"] == pytest.approx(
        antes["lojas"][0]["mes"]["sobrou"] - 126.66
    )
    # o dia de cada linha: pendente vira destino
    assert depois["lojas"][0]["rateio_orfao"] == 0
    assert not [x for x in depois["agir"] if x.get("acao") == "rateios"]


# --- (j)(k)(l) desfazer, cancelado depois, finalizado ----------------------------------


async def test_j_desfazer_devolve_tudo_igual(db, make_user, auth_as, client, monkeypatch):
    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 10, 31))
    c = await _cenario(db, make_user)
    quem = await _editor(make_user)
    auth_as(quem)

    async def resumo() -> dict:
        r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-31"})
        loja = r.json()["lojas"][0]
        return {k: loja[k] for k in ("cobrancas", "resultado_mes", "mes", "pedidos")}

    pedidos_antes = await _retrato(client)
    resumo_antes = await resumo()
    r = await _ratear(
        client, c, ["ads_ml", "ads_extrato", "sem_dono"], ["301001", "301002", "301003"]
    )
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    assert await _retrato(client) != pedidos_antes
    # depois de ratear, o dia da linha sem dono fecha (ela tem destino)
    db.add(
        ConciliacaoDia(
            integration_id=c.loja.integration_id,
            dia=date(2026, 10, 13),
            fechado_em=datetime(2026, 10, 21, 9, tzinfo=UTC),
            fechado_por="robô",
        )
    )
    await db.commit()
    url = f"/api/conciliacao/rateios/{rid}/desfazer"
    for corpo in ({}, {"motivo": "  "}, {"motivo": "ab"}):
        r = await client.post(url, json=corpo)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "motivo_obrigatorio", corpo
    r = await client.post(url, json={"motivo": "período errado"})
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True and r.json()["dias_reabertos"] == ["2026-10-13"]
    desfeito = r.json()["rateio"]
    assert desfeito["ativo"] is False and desfeito["desfeito_por"] == "—"
    assert desfeito["desfeito_motivo"] == "período errado"
    assert all(not o["ativa"] for o in desfeito["origens"])
    assert all(not p["ativa"] for p in desfeito["partes"])
    # as linhas voltam como estavam (classificação e quem/quando de antes)
    for chave in ("ads_ml", "ads_extrato", "sem_dono"):
        m = await _linha(db, c.movs[chave].id)
        o = c.movs[chave]
        assert (m.classificacao, m.vinculado_por, m.vinculado_em) == (
            o.classificacao,
            o.vinculado_por,
            o.vinculado_em,
        ), chave
    # os números voltam IGUAIS (o dicionário inteiro de cada pedido e o Resumo)
    assert await _retrato(client) == pedidos_antes
    assert await resumo() == resumo_antes
    dia = (
        await db.execute(
            select(ConciliacaoDia)
            .where(ConciliacaoDia.dia == date(2026, 10, 13))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert dia.fechado_em is None and dia.reaberto_por == "robô"
    assert "rateio desfeito" in dia.reaberto_motivo
    # desfazer 2 vezes: 409; nada foi apagado
    r = await client.post(url, json={"motivo": "de novo"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_desfeito"
    assert (await db.execute(select(ConciliacaoRateioParte))).scalars().all()
    r = await client.get("/api/conciliacao/rateios", params={"loja": "jlas2"})
    assert r.json()["total"] == 0
    r = await client.get(
        "/api/conciliacao/rateios", params={"loja": "jlas2", "incluir_desfeitos": "1"}
    )
    assert [x["id"] for x in r.json()["rateios"]] == [rid]
    # a linha pode ser rateada de novo
    assert (await _ratear(client, c, ["ads_ml"], ["301001"])).status_code == 200
    r = await client.post(
        "/api/conciliacao/rateios/00000000-0000-0000-0000-000000000001/desfazer",
        json={"motivo": "não existe"},
    )
    assert r.status_code == 404


async def test_desfazer_classificada_em_dia_fechado_nao_reabre(db, make_user, auth_as, client):
    """Só a linha que volta SEM destino reabre o dia; a que volta classificada, não."""
    c = await _cenario(db, make_user)
    db.add(
        ConciliacaoDia(
            integration_id=c.loja.integration_id,
            dia=date(2026, 10, 12),
            fechado_em=datetime(2026, 10, 13, 9, tzinfo=UTC),
            fechado_por="robô",
        )
    )
    await db.commit()
    auth_as(await _editor(make_user))
    rid = (await _ratear(client, c, ["ads_extrato"], ["301001"])).json()["id"]
    r = await client.post(f"/api/conciliacao/rateios/{rid}/desfazer", json={"motivo": "teste"})
    assert r.status_code == 200 and r.json()["dias_reabertos"] == []


async def test_k_devolvido_antes_de_liquidar_depois_avisa_e_mostra_o_rotulo(
    db, make_user, auth_as, client
):
    """30/11 (rebase sobre 529cba6d): o pedido aguardando que a TikTok devolveu antes de
    liquidar (previsto negativo, nada liberado) depois do rateio: a parte fica, o rateio
    avisa (Refazer) e a parte mostra o mesmo rótulo da aba Pedidos."""
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002", "301003"])
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    await db.execute(
        update(ConciliacaoPedido)
        .where(
            ConciliacaoPedido.integration_id == c.loja.integration_id,
            ConciliacaoPedido.pedido_bling == "301003",
        )
        .values(situacao="aguardando", venda_liquido=D("-12.58"), liberado_em=None)
    )
    await db.commit()
    corpo = (await client.get(f"/api/conciliacao/rateios/{rid}")).json()
    assert corpo["avisos"]["pedidos_cancelados"] == ["301003"]
    # 17/12 (M-1070): os mesmos pelo nº na plataforma
    assert corpo["avisos"]["pedidos_cancelados_plataforma"] == ["2000010000003"]
    parte_c = next(p for p in corpo["partes"] if p["pedido_bling"] == "301003")
    assert parte_c["cancelado"] is True and parte_c["ativa"]
    assert parte_c["numeroloja"] == "2000010000003"
    assert parte_c["situacao_label"] == "Devolvido, aguarda a liquidação"
    parte_a = next(p for p in corpo["partes"] if p["pedido_bling"] == "301001")
    assert parte_a["cancelado"] is False


async def test_k_pedido_cancelado_depois_fica_com_a_parte_e_avisa(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002", "301003"])
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    # o C (aguardando, nada entrou) é cancelado no Bling depois do rateio
    await db.execute(
        update(BlingOrder).where(BlingOrder.numero == "301003").values(situacao="Cancelado")
    )
    await db.commit()
    await _recalcular(c.loja)
    cc = await _pedido(db, c.loja, "301003")
    assert cc.situacao == "cancelado" and cc.rateio == D("33.34")
    assert cc.sobrou == D("-33.34")  # o cancelado continua descontando o "fora"
    r = await client.get(f"/api/conciliacao/rateios/{rid}")
    corpo = r.json()
    assert corpo["tem_pedido_cancelado"] is True
    assert corpo["avisos"]["pedidos_cancelados"] == ["301003"]
    assert corpo["avisos"]["pedidos_cancelados_plataforma"] == ["2000010000003"]
    parte_c = next(p for p in corpo["partes"] if p["pedido_bling"] == "301003")
    assert parte_c["cancelado"] is True and parte_c["situacao"] == "cancelado" and parte_c["ativa"]
    assert [p["numeroloja"] for p in corpo["partes"]] == [
        "2000010000001",
        "2000010000002",
        "2000010000003",
    ]
    # Raio-X do pedido cancelado avisa (a tela oferece Refazer)
    rx = (await client.get("/api/conciliacao/pedidos/301003", params={"loja": "jlas2"})).json()
    assert rx["rateios"][0]["este_cancelado"] is True
    assert rx["rateios"][0]["tem_pedido_cancelado"] is True
    assert rx["rateios"][0]["pedidos_cancelados"] == ["301003"]
    assert rx["rateios"][0]["pedidos_cancelados_plataforma"] == ["2000010000003"]
    # o Resultado do mês não perde a parte do cancelado (vai à parte)
    from app.routers.conciliacao import _resultado_mes

    venda = c.venda_c.astimezone(BRT).date()
    ini = venda.replace(day=1)
    fim = (ini + timedelta(days=32)).replace(day=1)
    rm = await _resultado_mes(db, c.loja, ini, fim)
    assert rm["cancelados_rateio"] == 33.34 and rm["cancelados_rateio_pedidos"] == 1
    rm_out = await _resultado_mes(db, c.loja, date(2026, 10, 1), date(2026, 11, 1))
    assert rm_out["liberados_rateio"] == 66.66
    # nada foi redistribuído sozinho
    assert (await _pedido(db, c.loja, "301001")).rateio == D("33.33")


async def test_k_pedido_que_sai_da_loja_antes_de_liberar_nao_perde_a_parte_no_mes(
    db, make_user, auth_as, client
):
    """Revisão de 19/11: o pedido aguardando que sai da loja (ou fica sem venda) nunca
    libera — a parte dele no rateio entra à parte no Resultado do mês, como a do
    cancelado (a despesa já saiu das Cobranças; sem isso sumia de todo mês)."""
    from app.routers.conciliacao import _resultado_mes

    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    assert (await _ratear(client, c, ["ads_ml"], ["301001", "301002", "301003"])).status_code == 200
    await db.execute(delete(BlingOrder).where(BlingOrder.numero == "301003"))
    await db.commit()
    await _recalcular(c.loja)
    cc = await _pedido(db, c.loja, "301003")
    assert (cc.situacao, cc.rateio, cc.liberado_em) == ("fora_da_loja", D("33.34"), None)
    venda = c.venda_c.astimezone(BRT).date()
    ini = venda.replace(day=1)
    rm = await _resultado_mes(db, c.loja, ini, (ini + timedelta(days=32)).replace(day=1))
    assert rm["cancelados_rateio"] == 33.34 and rm["cancelados_rateio_pedidos"] == 1
    # os liberados de outubro seguem com a parte deles (o 301003 não está entre eles)
    rm_out = await _resultado_mes(db, c.loja, date(2026, 10, 1), date(2026, 11, 1))
    assert (rm_out["liberados_rateio"], rm_out["liberados"]) == (66.66, 2)


async def _rateio_no_resultado(db, loja, ini: date, fim: date) -> tuple[float, float]:
    """O rateio que o Resultado do mês desconta de ini a fim: no período todo e somando
    mês a mês (os dois têm de bater — a parte não pode contar duas vezes)."""
    from app.routers.conciliacao import _resultado_mes

    rm = await _resultado_mes(db, loja, ini, fim)
    total = rm["liberados_rateio"] + rm["cancelados_rateio"]
    mes_a_mes = 0.0
    d = ini
    while d < fim:
        prox = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        x = await _resultado_mes(db, loja, d, prox)
        mes_a_mes += x["liberados_rateio"] + x["cancelados_rateio"]
        d = prox
    return round(total, 2), round(mes_a_mes, 2)


@pytest.mark.parametrize("quando", ["depois", "antes"])
async def test_k_pedido_que_termina_sem_liberar_nao_perde_a_parte_no_mes(
    db, make_user, auth_as, client, quando
):
    """Revisão 2 de 19/11: "nada liberou e saiu X" (estornado_depois sem liberação, estado
    final) também nunca entra nos liberados — a parte dele sumia de todo mês do Resultado
    (os 100,00 saíam das Cobranças e só 66,66 apareciam). Vale para o pedido que ficou
    assim depois do rateio; o que JÁ estava assim não recebe parte (422, decisão 2)."""
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    ini, fim = date(2026, 1, 1), date(2027, 12, 1)

    async def devolve_antes_de_liberar() -> None:
        db.add(
            _mov(
                c.loja,
                "mediacao",
                c.venda_c + timedelta(hours=5),
                debito="50.00",
                pedido_mkt="2000010000003",
            )
        )
        await db.commit()
        await _recalcular(c.loja)

    if quando == "antes":
        await devolve_antes_de_liberar()
        r = await _ratear(client, c, ["ads_ml"], ["301001", "301002", "301003"])
        assert r.status_code == 422, r.text
        d = r.json()["detail"]
        assert d["code"] == "pedido_nao_pode_receber" and d["pedidos"] == ["301003"]
        assert d["detalhes"][0]["motivo"] == "estornado depois"
        return
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002", "301003"])
    assert r.status_code == 200, r.text
    if quando == "depois":
        # o C ainda espera a liberação: a parte dele entra quando liberar
        assert await _rateio_no_resultado(db, c.loja, ini, fim) == (66.66, 66.66)
        await devolve_antes_de_liberar()
    cc = await _pedido(db, c.loja, "301003")
    assert (cc.situacao, cc.liberado_em, cc.rateio) == ("estornado_depois", None, D("33.34"))
    assert await _rateio_no_resultado(db, c.loja, ini, fim) == (100.0, 100.0)


async def test_l_pedido_finalizado_recebe_parte_e_nao_reabre(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    finalizado_em = datetime(2026, 10, 20, 12, tzinfo=UTC)
    await db.execute(
        update(ConciliacaoPedido)
        .where(ConciliacaoPedido.id == c.pedidos["301001"].id)
        .values(
            etapa="finalizado",
            etapa_por="cairo sa",
            etapa_em=finalizado_em,
            etapa_motivo="conferido",
        )
    )
    await db.commit()
    auth_as(await _editor(make_user))
    r = await _ratear(client, c, ["ads_ml"], ["301001", "301002"])
    assert r.status_code == 200, r.text
    a = await _pedido(db, c.loja, "301001")
    assert (a.etapa, a.etapa_por, a.etapa_em) == ("finalizado", "cairo sa", finalizado_em)
    assert a.rateio == D("50.00") and a.sobrou == D("20.00")


# --- (m) a linha rateada não se classifica por cima -----------------------------------


async def test_m_patch_em_linha_rateada_e_botoes(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    quem = await _editor(make_user)
    auth_as(quem)
    r = await _ratear(client, c, ["sem_dono"], ["301001", "301002"])
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    mid = c.movs["sem_dono"].id
    for corpo in ({"classificacao": "ajuste"}, {"desvincular": True}, {"pedido_bling": "301001"}):
        r = await client.patch(f"/api/conciliacao/movimentos/{mid}", json=corpo)
        assert r.status_code == 409, (corpo, r.text)
        d = r.json()["detail"]
        assert d["code"] == "linha_rateada" and "desfaça o rateio" in d["message"]
        assert d["mensagem"] == d["message"]
    # "rateado" não é botão nem classificação aceita pelo PATCH
    r = await client.get("/api/conciliacao/extrato", params={"loja": "jlas2", "dia": "2026-10-13"})
    assert "rateado" not in {x["key"] for x in r.json()["classificacoes"]}
    linha = next(x for x in r.json()["movimentos"] if x["id"] == str(mid))
    assert linha["classificacao"] == "rateado"
    assert linha["classificacao_label"] == "Rateada entre pedidos"
    assert linha["vinculado_por"] == "—"
    assert linha["rateio"]["id"] == rid and linha["rateio"]["n_pedidos"] == 2
    assert linha["rateio"]["criado_por"] == "—"
    outra = c.movs["ajuste"].id
    r = await client.patch(
        f"/api/conciliacao/movimentos/{outra}", json={"classificacao": "rateado"}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "classificacao_invalida"
    # desfeito, o PATCH volta a valer
    r = await client.post(f"/api/conciliacao/rateios/{rid}/desfazer", json={"motivo": "teste"})
    assert r.status_code == 200
    r = await client.patch(f"/api/conciliacao/movimentos/{mid}", json={"classificacao": "ajuste"})
    assert r.status_code == 200, r.text


# --- (n) robôs que apagam linha e o rateio órfão ---------------------------------------


async def _gemea_pobre(db, c, *, classificacao_cheia=None, pedido_cheia=None):
    """Linha pobre (sem RECORD_TYPE) e a gêmea completa do mesmo pagamento: o robô apaga
    a pobre (`apagar_duplicatas_pobres`)."""
    pobre = _mov(c.loja, "outro", _brt(18, 9), debito="25.00", pagamento="PG-1", descricao="tarifa")
    db.add(pobre)
    await db.commit()
    return pobre


async def test_n_duplicata_pobre_passa_o_rateio_pra_gemea(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    quem = await _editor(make_user)
    auth_as(quem)
    pobre = await _gemea_pobre(db, c)
    r = await _ratear(client, c, [pobre], ["301001", "301002"])
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    retrato = await _retrato(client)
    # a releitura grava a gêmea completa (com o RECORD_TYPE), que o robô já classificou
    cheia = _mov(
        c.loja,
        "outro",
        _brt(18, 9),
        debito="25.00",
        pagamento="PG-1",
        sub="release",
        descricao="tarifa",
        classificacao="outro",
    )
    db.add(cheia)
    await db.commit()
    res = await _recalcular(c.loja)
    assert res["duplicata_pobre_apagada"] == 1 and "rateio_orfao" not in res
    assert await _linha(db, pobre.id) is None
    cheia = await _linha(db, cheia.id)
    assert cheia.classificacao == "rateado" and cheia.vinculado_por == "—"
    origem = (
        await db.execute(select(ConciliacaoRateioOrigem).execution_options(populate_existing=True))
    ).scalar_one()
    assert origem.movimento_id == cheia.id and origem.id_externo == cheia.id_externo
    assert origem.classificacao_anterior == "outro" and origem.ativa
    assert await _retrato(client) == retrato  # as partes não mudam
    corpo = (await client.get(f"/api/conciliacao/rateios/{rid}")).json()
    assert corpo["orfao"] is False
    # desfazer devolve a gêmea à classificação que ELA tinha
    r = await client.post(f"/api/conciliacao/rateios/{rid}/desfazer", json={"motivo": "teste"})
    assert r.status_code == 200
    cheia = await _linha(db, cheia.id)
    assert (cheia.classificacao, cheia.vinculado_por) == ("outro", None)


async def test_n_origens_em_lotes_passam_o_rateio_pra_gemea(
    db, make_user, auth_as, client, monkeypatch
):
    """Revisão 2 de 19/11: `origens_ativas` consulta em lotes (o robô passa os ids de
    todos os pares). Com lote de 2, o rateio da pobre continua passando pra gêmea e as
    pobres de todos os pares saem, mesmo com os ids espalhados por vários lotes."""
    monkeypatch.setattr(rat, "LOTE_ORIGENS", 2)
    c = await _cenario(db, make_user)
    quem = await _editor(make_user)
    auth_as(quem)
    pobre = await _gemea_pobre(db, c)
    r = await _ratear(client, c, [pobre], ["301001", "301002"])
    assert r.status_code == 200, r.text
    cheias = []
    for i, pg in enumerate(("PG-1", "PG-2", "PG-3", "PG-4", "PG-5")):
        if pg != "PG-1":
            db.add(
                _mov(c.loja, "outro", _brt(18, 9), debito="25.00", pagamento=pg, descricao="tarifa")
            )
        cheias.append(
            _mov(
                c.loja,
                "outro",
                _brt(18, 9),
                debito="25.00",
                pagamento=pg,
                sub="release",
                descricao="tarifa",
                classificacao="outro" if i == 0 else None,
            )
        )
    db.add_all(cheias)
    await db.commit()
    # quantos parâmetros cada consulta das origens por linha levou
    import app.db as _db

    params_por_consulta: list[int] = []

    def _antes(_conn, _cur, sql, params, *_a) -> None:
        if "conciliacao_rateio_origens" in sql and "movimento_id IN" in sql:
            params_por_consulta.append(len(params or ()))

    motor = _db.engine.sync_engine
    event.listen(motor, "before_cursor_execute", _antes)
    try:
        res = await _recalcular(c.loja)
    finally:
        event.remove(motor, "before_cursor_execute", _antes)
    assert res["duplicata_pobre_apagada"] == 5 and "rateio_orfao" not in res
    # 5 pares = 10 ids → 5 consultas de até 2 (antes: uma só com os 10)
    assert params_por_consulta and max(params_por_consulta) <= 2
    assert sum(params_por_consulta) >= 10
    assert await _linha(db, pobre.id) is None
    origem = (
        await db.execute(select(ConciliacaoRateioOrigem).execution_options(populate_existing=True))
    ).scalar_one()
    assert origem.movimento_id == cheias[0].id and origem.ativa
    assert (await _linha(db, cheias[0].id)).classificacao == "rateado"


async def test_n_duplicatas_pobres_alem_do_limite_do_asyncpg(db, make_user):
    """Revisão 2 de 19/11: 16.400 pares pobre/cheia (2 ids por par) numa loja SEM rateio.
    Sem o lote, `origens_ativas` montava um IN de 32.800 parâmetros e o asyncpg recusava
    (máx. 32.767): o robô e o recálculo da loja inteira caíam no passo 0."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.services.conciliacao_extrato import apagar_duplicatas_pobres

    loja, _ = await _loja(db, make_user)
    n_pares = 16_400
    base = datetime(2026, 10, 2, 12, tzinfo=UTC)
    linhas = []
    for i in range(n_pares):
        comum = {
            "integration_id": loja.integration_id,
            "platform": loja.platform,
            "origem": "mp_extrato",
            "data": base + timedelta(seconds=i),
            "tipo": "venda_liberada",
            "descricao": "payment",
            "pagamento_id": f"P{i}",
            "credito": D("10.00"),
            "debito": D("0"),
            "raw": {},
        }
        # (o multi-VALUES usa as chaves do 1º dicionário: todos com as mesmas)
        linhas.append(
            {**comum, "id_externo": f"pobre{i}", "sub_tipo": None, "pedido_marketplace": None}
        )
        linhas.append(
            {
                **comum,
                "id_externo": f"cheia{i}",
                "sub_tipo": "release",
                "pedido_marketplace": f"2000{i}",
            }
        )
    for k in range(0, len(linhas), 2000):
        await db.execute(pg_insert(ConciliacaoMovimento).values(linhas[k : k + 2000]))
    # a tabela recém-enchida sem estatística leva o JOIN dos pares a um laço aninhado de
    # 32.800² (a produção tem estatística: o autovacuum já passou)
    await db.execute(text("ANALYZE conciliacao_movimentos"))
    await db.commit()
    assert await apagar_duplicatas_pobres(db, loja) == n_pares
    await db.commit()
    restam = (
        await db.execute(
            select(func.count()).where(ConciliacaoMovimento.integration_id == loja.integration_id)
        )
    ).scalar_one()
    assert restam == n_pares


async def test_n_gemea_com_pedido_apaga_a_pobre_e_o_rateio_fica_orfao(
    db, make_user, auth_as, client, monkeypatch
):
    """Revisão de 19/11: a gêmea com pedido não recebe o rateio (contaria duas vezes),
    mas a pobre SAI do mesmo jeito (ficar com as duas era a mesma despesa em dobro, sem
    aviso nenhum): o rateio fica órfão — na rodada, no Resumo ("Onde agir hoje") e no
    GET /rateios — e desfazer deixa a despesa contada uma vez só (no pedido da gêmea)."""
    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 10, 31))
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    pobre = await _gemea_pobre(db, c)
    r = await _ratear(client, c, [pobre], ["301001"])
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    cheia = _mov(
        c.loja,
        "outro",
        _brt(18, 9),
        debito="25.00",
        pagamento="PG-1",
        sub="release",
        descricao="tarifa",
        pedido_mkt="2000010000002",
    )
    db.add(cheia)
    await db.commit()
    res = await _recalcular(c.loja)
    assert res["rateio_gemea_com_pedido"] == 1 and res["duplicata_pobre_apagada"] == 1
    assert res["rateio_orfao"] == 1
    assert await _linha(db, pobre.id) is None
    cheia = await _linha(db, cheia.id)
    assert (cheia.pedido_bling, cheia.classificacao) == ("301002", None)
    corpo = (await client.get(f"/api/conciliacao/rateios/{rid}")).json()
    assert corpo["orfao"] is True and corpo["origens"][0]["movimento_id"] is None
    resumo = (await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-31"})).json()
    assert resumo["lojas"][0]["rateio_orfao"] == 1
    item = next(x for x in resumo["agir"] if x.get("acao") == "rateios")
    assert item["titulo"] == "jlas2 · 1 rateio(s) com linha de despesa sumida"
    # desfeito: o 301001 volta sem a parte e a despesa fica só no 301002 (uma vez)
    r = await client.post(f"/api/conciliacao/rateios/{rid}/desfazer", json={"motivo": "gêmea"})
    assert r.status_code == 200, r.text
    a, b = await _pedido(db, c.loja, "301001"), await _pedido(db, c.loja, "301002")
    assert (a.rateio, a.sobrou) == (None, D("70.00"))
    assert b.recebido == D("230.00")
    resumo = (await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-31"})).json()
    assert resumo["lojas"][0]["rateio_orfao"] == 0


async def test_n_id_externo_trocado_e_linha_sumida(db, make_user, auth_as, client, monkeypatch):
    """A ligação é o movimento_id: id externo reescrito não quebra. Linha apagada = rateio
    órfão: contado, no "Onde agir hoje", e a rodada segue; a linha relida com o mesmo id
    externo e o mesmo valor é religada."""
    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 10, 31))
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    rid = (await _ratear(client, c, ["ads_ml", "sem_dono"], ["301001", "301002"])).json()["id"]
    retrato = await _retrato(client)
    # 1. o id externo muda (identidade nova do relatório)
    await db.execute(
        update(ConciliacaoMovimento)
        .where(ConciliacaoMovimento.id == c.movs["sem_dono"].id)
        .values(id_externo="identidade-nova")
    )
    await db.commit()
    res = await _recalcular(c.loja)
    assert "rateio_orfao" not in res and "rateio_religado" not in res
    assert (await client.get(f"/api/conciliacao/rateios/{rid}")).json()["orfao"] is False
    # 2. a linha some (apagada por fora): FK SET NULL, a rodada não quebra
    id_antigo = c.movs["ads_ml"].id_externo
    await db.execute(
        delete(ConciliacaoMovimento).where(ConciliacaoMovimento.id == c.movs["ads_ml"].id)
    )
    await db.commit()
    res = await _recalcular(c.loja)
    assert res["rateio_orfao"] == 1 and res["pedidos"] == 3
    assert await _retrato(client) == retrato  # a parte continua nos pedidos
    corpo = (await client.get(f"/api/conciliacao/rateios/{rid}")).json()
    assert corpo["orfao"] is True and corpo["avisos"]["orfao"] is True
    orfa = next(o for o in corpo["origens"] if o["id_externo"] == id_antigo)
    assert orfa["orfa"] is True and orfa["movimento_id"] is None
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-31"})
    assert r.json()["lojas"][0]["rateio_orfao"] == 1
    item = next(x for x in r.json()["agir"] if x.get("acao") == "rateios")
    assert item["titulo"] == "jlas2 · 1 rateio(s) com linha de despesa sumida"
    # 3. a fatura é relida e a linha volta com o mesmo id externo: religa
    volta = _mov(
        c.loja,
        "fatura_publicidade",
        _brt(6, 12),
        debito="100.00",
        origem="ml_fatura",
        classificacao="publicidade",
        sub="PADS",
    )
    volta.id_externo = id_antigo
    db.add(volta)
    await db.commit()
    res = await _recalcular(c.loja)
    assert res["rateio_religado"] == 1 and "rateio_orfao" not in res
    volta = await _linha(db, volta.id)
    assert volta.classificacao == "rateado" and volta.vinculado_por == corpo["criado_por"]
    assert (await client.get(f"/api/conciliacao/rateios/{rid}")).json()["orfao"] is False
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-31"})
    assert r.json()["lojas"][0]["rateio_orfao"] == 0


async def test_n_orfao_conta_rateios_nao_linhas(db, make_user, auth_as, client, monkeypatch):
    """Revisão de 19/11: um rateio com 2 linhas que somem é 1 rateio órfão — na rodada,
    no Resumo (o título diz "N rateio(s)") e na lista do "Ver rateios"."""
    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 10, 31))
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    rid = (await _ratear(client, c, ["ads_ml", "sem_dono"], ["301001", "301002"])).json()["id"]
    await db.execute(
        delete(ConciliacaoMovimento).where(
            ConciliacaoMovimento.id.in_([c.movs["ads_ml"].id, c.movs["sem_dono"].id])
        )
    )
    await db.commit()
    res = await _recalcular(c.loja)
    assert res["rateio_orfao"] == 1
    assert await rat.contar_orfaos(db, [c.loja.integration_id]) == {c.loja.integration_id: 1}
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-31"})
    assert r.json()["lojas"][0]["rateio_orfao"] == 1
    item = next(x for x in r.json()["agir"] if x.get("acao") == "rateios")
    assert item["titulo"] == "jlas2 · 1 rateio(s) com linha de despesa sumida"
    assert item["rateio_orfao"] == 1
    lista = (await client.get("/api/conciliacao/rateios", params={"loja": "jlas2"})).json()
    assert [x["id"] for x in lista["rateios"] if x["orfao"]] == [rid]


async def test_lista_de_rateios_com_33_mil_partes_nao_quebra(db, make_user, auth_as, client):
    """Revisão de 19/11: os pedidos das partes iam todos num IN só — passou de 32.767
    nºs (vários rateios grandes na loja), o GET /rateios dava 500 (asyncpg)."""
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    rid = (await _ratear(client, c, ["ads_ml"], ["301001", "301002"])).json()["id"]
    await db.execute(
        text(
            "INSERT INTO conciliacao_rateio_partes (rateio_id, integration_id, pedido_bling,"
            " valor, ativa) SELECT CAST(:r AS uuid), CAST(:i AS uuid), (900000 + g)::text,"
            " 0.01, true FROM generate_series(1, 33000) g"
        ),
        {"r": rid, "i": str(c.loja.integration_id)},
    )
    await db.commit()
    r = await client.get("/api/conciliacao/rateios", params={"loja": str(c.loja.integration_id)})
    assert r.status_code == 200
    partes = r.json()["rateios"][0]["partes"]
    assert len(partes) == 33002
    a = next(p for p in partes if p["pedido_bling"] == "301001")
    assert (a["situacao"], a["sobrou"]) == ("bateu", 20.0)  # o pedido ainda é achado
    assert next(p for p in partes if p["pedido_bling"] == "933000")["situacao"] is None


async def test_lista_de_rateios_filtra_antes_do_corte_dos_500(db, make_user, auth_as, client):
    """Revisão de 19/11: o de/ate e o órfão vão no SQL antes do corte dos 500 mais
    novos — o rateio de janeiro aparece no filtro de janeiro e o órfão aparece no "Ver
    rateios" (orfao=1) mesmo com 500 rateios mais novos na loja."""
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    rid = (await _ratear(client, c, ["ads_ml"], ["301001", "301002"])).json()["id"]
    await db.execute(
        update(ConciliacaoRateio)
        .where(ConciliacaoRateio.id == rid)
        .values(criado_em=datetime(2026, 1, 15, 15, tzinfo=UTC))
    )
    # a linha deixa de ser "rateado": o rateio fica órfão
    await db.execute(
        update(ConciliacaoMovimento)
        .where(ConciliacaoMovimento.id == c.movs["ads_ml"].id)
        .values(classificacao="publicidade")
    )
    await db.execute(
        text(
            "INSERT INTO conciliacao_rateios (integration_id, valor_total, criterio, criado_por,"
            " criado_em) SELECT CAST(:i AS uuid), 1, 'iguais', 'x',"
            " now() - (g || ' seconds')::interval FROM generate_series(1, 500) g"
        ),
        {"i": str(c.loja.integration_id)},
    )
    await db.commit()
    url, loja = "/api/conciliacao/rateios", {"loja": "jlas2"}
    r = await client.get(url, params={**loja, "de": "2026-01-01", "ate": "2026-01-31"})
    assert [x["id"] for x in r.json()["rateios"]] == [rid]
    # o período/linhas de outubro também acham (só "de", só "ate")
    r = await client.get(url, params={**loja, "de": "2026-10-06", "ate": "2026-10-06"})
    assert [x["id"] for x in r.json()["rateios"]] == [rid]
    r = await client.get(url, params={**loja, "ate": "2026-01-14"})
    assert r.json()["total"] == 0
    assert await rat.contar_orfaos(db, [c.loja.integration_id]) == {c.loja.integration_id: 1}
    r = await client.get(url, params={**loja, "orfao": "1"})
    assert [x["id"] for x in r.json()["rateios"]] == [rid] and r.json()["rateios"][0]["orfao"]
    assert len((await client.get(url, params=loja)).json()["rateios"]) == 500


async def test_n_vigia_nunca_derruba_a_rodada(db, make_user, auth_as, client, monkeypatch):
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    assert (await _ratear(client, c, ["ads_ml"], ["301001"])).status_code == 200

    async def quebra(*_a, **_k):
        raise RuntimeError("vigia quebrou")

    monkeypatch.setattr("app.services.conciliacao_calculo.vigiar_rateios", quebra)
    res = await _recalcular(c.loja)
    assert res["pedidos"] == 3 and (await _pedido(db, c.loja, "301001")).rateio == D("100.00")


# --- KFA (CSV da Amazon): a presa rateada passa o rateio pra liberada ------------------

_CAB_KFA = (
    '"Data","Status da transação","Grupo de Pagamento","Tipo de transação","ID do pedido",'
    '"Detalhes do produto","Custo total do produto","Total de descontos promocionais",'
    '"Tarifas da Amazon","Outros","(total) (BRL)"'
)
_TARIFA_KFA = (
    '"15/10/2026","Liberado","Crédito Mastercard e outros","Tarifas de serviço",'
    '"702-7077353-9607430","Delivery by Amazon Charges, Estorno do f...","0","0","-13","0","-13"'
)


async def _kfa_presa_e_liberada(db, make_user, *, pedido_liberada=None, rateada=True):
    """Loja por arquivo: a linha liberada (que o arquivo traz) e a presa da identidade
    antiga (que o arquivo não traz mais) — a presa sai e o que era dela passa pra liberada."""
    from app.services.conciliacao_amazon import transacao_para_movimento
    from app.services.conciliacao_amazon_csv import ler_csv_amazon, transacoes_do_csv
    from app.services.conciliacao_shopee import inserir_movimentos

    loja, _integ = await _loja(
        db, make_user, conta="kfa", loja_bling="204000009", plataforma=IntegrationPlatform.AMAZON
    )
    loja.modo_extrato = "upload"
    await db.commit()
    texto = "\n".join([_CAB_KFA, _TARIFA_KFA])
    _cab, rows = ler_csv_amazon(texto)
    txs = transacoes_do_csv(rows)
    for t in txs:
        t.pop("_idLegado", None)
    liberada = transacao_para_movimento(txs[0])
    assert liberada["sub_tipo"] == "RELEASED" and liberada["debito"] == D("13")
    presa = {**liberada, "id_externo": "upload:presa-antiga", "sub_tipo": "DEFERRED"}
    assert await inserir_movimentos(db, loja, [liberada, presa]) == 2
    await db.commit()
    movs = {
        m.sub_tipo: m
        for m in (
            await db.execute(
                select(ConciliacaoMovimento).where(
                    ConciliacaoMovimento.integration_id == loja.integration_id
                )
            )
        ).scalars()
    }
    p, g = movs["DEFERRED"], movs["RELEASED"]
    g.pedido_bling = pedido_liberada
    g.classificacao = None if pedido_liberada else "outro"
    p.pedido_bling = None
    p.vinculado_por, p.vinculado_em = "cairo sa", datetime(2026, 10, 20, tzinfo=UTC)
    p.classificacao = "rateado" if rateada else "outro"
    origem = None
    if rateada:
        r = ConciliacaoRateio(
            integration_id=loja.integration_id,
            valor_total=D("13"),
            criterio="iguais",
            criado_por="cairo sa",
        )
        db.add(r)
        await db.flush()
        origem = ConciliacaoRateioOrigem(
            rateio_id=r.id,
            integration_id=loja.integration_id,
            movimento_id=p.id,
            origem=p.origem,
            id_externo=p.id_externo,
            data=p.data,
            tipo=p.tipo,
            valor=D("13"),
        )
        db.add(origem)
    await db.commit()
    return SimpleNamespace(loja=loja, texto=texto, presa=p, liberada=g, origem=origem)


async def test_n_kfa_presa_rateada_passa_pra_liberada(db, make_user):
    from app.services.conciliacao_amazon_csv import ingerir_csv_amazon

    k = await _kfa_presa_e_liberada(db, make_user)
    stats = await ingerir_csv_amazon(db, k.loja, k.texto, agora=datetime(2026, 10, 21, tzinfo=UTC))
    await db.commit()
    assert stats["duplicatas_apagadas"] == 1 and "rateio_gemea_com_pedido" not in stats
    assert await _linha(db, k.presa.id) is None
    g = await _linha(db, k.liberada.id)
    assert (g.classificacao, g.vinculado_por) == ("rateado", "cairo sa")
    await db.refresh(k.origem)
    assert k.origem.movimento_id == g.id and k.origem.classificacao_anterior == "outro"


async def test_n_kfa_liberada_com_pedido_apaga_a_presa_e_o_rateio_fica_orfao(db, make_user):
    """Liberada com pedido: o rateio não passa, mas a presa sai (senão a despesa ficava
    em dobro); a origem fica sem linha (órfã) e o Resumo manda desfazer."""
    from app.services.conciliacao_amazon_csv import ingerir_csv_amazon

    k = await _kfa_presa_e_liberada(db, make_user, pedido_liberada="301700")
    stats = await ingerir_csv_amazon(db, k.loja, k.texto, agora=datetime(2026, 10, 21, tzinfo=UTC))
    await db.commit()
    assert stats["rateio_gemea_com_pedido"] == 1 and stats["duplicatas_apagadas"] == 1
    assert await _linha(db, k.presa.id) is None
    g = await _linha(db, k.liberada.id)
    assert (g.pedido_bling, g.classificacao) == ("301700", None)
    await db.refresh(k.origem)
    assert k.origem.movimento_id is None and k.origem.ativa
    assert await rat.contar_orfaos(db, [k.loja.integration_id]) == {k.loja.integration_id: 1}


async def test_n_kfa_leva_a_classificacao_da_presa(db, make_user):
    """Sem rateio: a classificação da pessoa vai junto pra liberada (antes ia só o
    vinculado_por e a linha voltava sem dono — conta dupla nas Cobranças)."""
    from app.services.conciliacao_amazon_csv import ingerir_csv_amazon

    k = await _kfa_presa_e_liberada(db, make_user, rateada=False)
    k.liberada.classificacao = None
    await db.commit()
    stats = await ingerir_csv_amazon(db, k.loja, k.texto, agora=datetime(2026, 10, 21, tzinfo=UTC))
    await db.commit()
    assert stats["duplicatas_apagadas"] == 1
    g = await _linha(db, k.liberada.id)
    assert (g.classificacao, g.vinculado_por) == ("outro", "cairo sa")


# --- (o) permissões --------------------------------------------------------------------


async def test_o_so_conciliacao_em_editar_rateia(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    ver = await make_user(permissions={"conciliacao": {"view": True}})
    margem = await make_user(
        permissions={"conciliacao": {"view": True}, "margem": {"view": True, "edit": True}}
    )
    for u in (ver, margem):
        auth_as(u)
        r = await _ratear(client, c, ["ads_ml"], ["301001"])
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["resource"] == "conciliacao"
        r = await client.post(
            "/api/conciliacao/rateios/00000000-0000-0000-0000-000000000001/desfazer",
            json={"motivo": "teste"},
        )
        assert r.status_code == 403
        # ver pode: as listas e a prévia
        r = await client.get("/api/conciliacao/despesas-sem-pedido", params={"loja": "jlas2"})
        assert r.status_code == 200
        r = await client.post(
            "/api/conciliacao/rateios/previa", json=_corpo(c, ["ads_ml"], ["301001"])
        )
        assert r.status_code == 200, r.text
    auth_as(await make_user(permissions={"logistica": {"view": True, "edit": True}}))
    assert (await client.get("/api/conciliacao/rateios")).status_code == 403
    auth_as(await _editor(make_user))
    r = await _ratear(client, c, ["ads_ml"], ["301001"])
    assert r.status_code == 200, r.text
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await _ratear(client, c, ["sem_dono"], ["301002"])
    assert r.status_code == 200, r.text
    r = await client.post(
        f"/api/conciliacao/rateios/{r.json()['id']}/desfazer", json={"motivo": "ok!"}
    )
    assert r.status_code == 200


# --- (p)(q)(r) Pedidos, Raio-X, Excel, zerar custo, saiu da loja ------------------------


async def test_p_pedidos_raio_x_e_excel_mostram_o_rateio(db, make_user, auth_as, client):
    from openpyxl import load_workbook

    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    rid = (
        await _ratear(client, c, ["ads_ml", "sem_dono"], ["301001", "301002"], descricao="Ads out")
    ).json()["id"]
    r = await client.get("/api/conciliacao/pedidos", params={"loja": "jlas2"})
    corpo = r.json()
    assert corpo["resumo"]["rateio"] == 130.0 and corpo["resumo"]["com_rateio"] == 2
    assert {i["pedido_bling"]: i["rateio"] for i in corpo["itens"]} == {
        "301001": 65.0,
        "301002": 65.0,
        "301003": None,
    }
    # o rodapé fecha: sobrou já descontado
    assert corpo["resumo"]["sobrou"] == pytest.approx((70 - 65) + (105 - 65))
    rx = (await client.get("/api/conciliacao/pedidos/301001", params={"loja": "jlas2"})).json()
    assert rx["pedido"]["rateio"] == 65.0
    bloco = rx["rateios"]
    assert len(bloco) == 1 and bloco[0]["rateio_id"] == rid and bloco[0]["valor"] == 65.0
    assert bloco[0]["descricao"] == "Ads out" and bloco[0]["valor_total"] == 130.0
    assert bloco[0]["n_pedidos"] == 2 and bloco[0]["este_cancelado"] is False
    assert sorted(o["valor"] for o in bloco[0]["origens"]) == [30.0, 100.0]
    rx3 = (await client.get("/api/conciliacao/pedidos/301003", params={"loja": "jlas2"})).json()
    assert rx3["rateios"] == [] and rx3["pedido"]["rateio"] is None
    r = await client.post("/api/conciliacao/export.xlsx", params={"loja": "jlas2"})
    assert r.status_code == 200
    linhas = list(load_workbook(BytesIO(r.content)).active.iter_rows(values_only=True))
    # 17/12 (M-1069): o pedido sai pelo nº na plataforma
    col, col_ped = linhas[0].index("Rateio"), linhas[0].index("Pedido na plataforma")
    assert linhas[0][col + 1] == "Sobrou"
    assert {x[col_ped]: x[col] for x in linhas[1:]} == {
        "2000010000001": 65.0,
        "2000010000002": 65.0,
        "2000010000003": None,
    }


async def test_q_zerar_custo_respeita_o_rateio(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    assert (await _ratear(client, c, ["ads_ml"], ["301001", "301002"])).status_code == 200
    r = await client.patch(
        "/api/conciliacao/pedidos/301001",
        json={"loja": "jlas2", "zerar_custo": True, "custo_motivo": "voltou pro estoque"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["pedido"]["sobrou"] == 120.0  # 170 − 0 − 50
    await _recalcular(c.loja)
    assert (await _pedido(db, c.loja, "301001")).sobrou == D("120.00")
    r = await client.patch(
        "/api/conciliacao/pedidos/301001", json={"loja": "jlas2", "zerar_custo": False}
    )
    assert r.json()["pedido"]["sobrou"] == 20.0  # 170 − 100 − 50


async def test_q_zerar_custo_entra_na_trava_e_o_desfazer_no_meio_espera(
    db, make_user, auth_as, client, monkeypatch
):
    """Revisão 2 de 19/11: o PATCH que zera o custo lia o pedido fora da trava e gravava o
    Sobrou com a parte lida ANTES. Um desfazer no meio (que tira a parte do pedido que
    saiu da loja) era sobrescrito: ficava 205,00 em vez de 255,00, para sempre (a rodada
    não recalcula quem saiu da loja). Agora o PATCH entra na trava: o desfazer espera."""
    import asyncio

    import app.routers.conciliacao as rc

    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    rid = (await _ratear(client, c, ["ads_ml"], ["301001", "301002"])).json()["id"]
    await db.execute(delete(BlingOrder).where(BlingOrder.numero == "301002"))
    await db.commit()
    await _recalcular(c.loja)
    b = await _pedido(db, c.loja, "301002")
    assert (b.situacao, b.sobrou, b.rateio) == ("fora_da_loja", D("55.00"), D("50.00"))
    original = rc._zerar_custo
    desfazer: list[asyncio.Task] = []

    async def no_meio(session, loja, p, body, quem, agora):
        desfazer.append(
            asyncio.create_task(
                client.post(f"/api/conciliacao/rateios/{rid}/desfazer", json={"motivo": "refazer"})
            )
        )
        # sem a trava o desfazer termina aqui dentro; com ela, fica esperando o PATCH
        await asyncio.wait(desfazer, timeout=2)
        return await original(session, loja, p, body, quem, agora)

    monkeypatch.setattr(rc, "_zerar_custo", no_meio)
    r = await client.patch(
        "/api/conciliacao/pedidos/301002",
        json={"loja": "jlas2", "zerar_custo": True, "custo_motivo": "voltou pro estoque"},
    )
    assert r.status_code == 200, r.text
    rd = await desfazer[0]
    assert rd.status_code == 200, rd.text
    b = await _pedido(db, c.loja, "301002")
    assert (b.custo, b.rateio, b.sobrou) == (D("0"), None, D("255.00"))
    await _recalcular(c.loja)
    assert (await _pedido(db, c.loja, "301002")).sobrou == D("255.00")
    # observação/conferido não entram na trava (não mexem no Sobrou)
    r = await client.patch(
        "/api/conciliacao/pedidos/301001", json={"loja": "jlas2", "observacao": "ok"}
    )
    assert r.status_code == 200, r.text


async def test_r_pedido_que_saiu_da_loja_tem_o_sobrou_refeito_no_desfazer(
    db, make_user, auth_as, client
):
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    rid = (await _ratear(client, c, ["ads_ml"], ["301001", "301002"])).json()["id"]
    assert (await _pedido(db, c.loja, "301002")).sobrou == D("55.00")
    # o 301002 sai da loja no Bling: a rodada não o recalcula mais
    await db.execute(delete(BlingOrder).where(BlingOrder.numero == "301002"))
    await db.commit()
    await _recalcular(c.loja)
    b = await _pedido(db, c.loja, "301002")
    assert b.situacao == "fora_da_loja" and b.sobrou == D("55.00") and b.rateio == D("50.00")
    r = await client.post(f"/api/conciliacao/rateios/{rid}/desfazer", json={"motivo": "refazer"})
    assert r.status_code == 200, r.text
    b = await _pedido(db, c.loja, "301002")
    assert b.rateio is None and b.sobrou == D("105.00") and b.margem == D("0.7000")
    assert (await _pedido(db, c.loja, "301001")).sobrou == D("70.00")
    # o aviso de "saiu da loja" aparece no rateio desfeito? não: só nos ativos
    assert r.json()["rateio"]["tem_pedido_cancelado"] is False


async def test_r_fora_da_loja_nao_recebe_parte_e_rateio_ativo_avisa(db, make_user, auth_as, client):
    c = await _cenario(db, make_user)
    auth_as(await _editor(make_user))
    rid = (await _ratear(client, c, ["ads_ml"], ["301001", "301002"])).json()["id"]
    await db.execute(delete(BlingOrder).where(BlingOrder.numero == "301002"))
    await db.commit()
    await _recalcular(c.loja)
    corpo = (await client.get(f"/api/conciliacao/rateios/{rid}")).json()
    assert corpo["tem_pedido_cancelado"] is True and corpo["avisos"]["pedidos_cancelados"] == [
        "301002"
    ]
    r = await client.post(
        "/api/conciliacao/rateios/previa", json=_corpo(c, ["sem_dono"], ["301002"])
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pedido_nao_pode_receber"


def test_historico_fica_de_fora_e_a_acao_tem_rotulo():
    """Decisão 13: as 3 tabelas do rateio ficam fora do gatilho do Histórico (o cabeçalho
    é a trilha, como o Organizar); ratear e desfazer aparecem pelo rótulo da ação, e a
    prévia (só calcula) não marca o banco."""
    from app.historico import nomes
    from app.historico import sql as hsql

    tabelas = ["conciliacao_rateios", "conciliacao_rateio_origens", "conciliacao_rateio_partes"]
    assert hsql.a_cobrir([*tabelas, "conciliacao_pedidos", "conciliacao_movimentos"]) == [
        "conciliacao_pedidos",
        "conciliacao_movimentos",
    ]
    assert ("POST", "/api/conciliacao/rateios") in nomes.ACOES
    assert ("POST", "/api/conciliacao/rateios/{rateio_id}/desfazer") in nomes.ACOES
    assert ("POST", "/api/conciliacao/rateios/previa") in nomes.ROTAS_DE_ROBO


async def test_historico_tira_o_gatilho_que_um_worker_velho_pos(db):
    """Revisão de 19/11: um worker com o código de antes da 0534 (sem a exclusão) põe o
    gatilho nas tabelas do rateio ao subir; o `garantir_gatilhos` de agora tira (e não
    mexe no gatilho das tabelas cobertas)."""
    import app.db as _db
    from app.historico import sql as hsql
    from app.historico.banco import garantir_gatilhos
    from tests.conftest import TEST_SCHEMA

    def com_gatilho() -> str:
        return (
            "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = :s AND t.tgname = :g"
        )

    params = {"s": TEST_SCHEMA, "g": hsql.NOME_GATILHO}
    async with _db.engine.connect() as conn:
        conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text(hsql.criar_gatilho(TEST_SCHEMA, "conciliacao_rateio_partes")))
        try:
            assert "conciliacao_rateio_partes" in {
                r[0] for r in await conn.execute(text(com_gatilho()), params)
            }
            await garantir_gatilhos(conn, TEST_SCHEMA)
            com = {r[0] for r in await conn.execute(text(com_gatilho()), params)}
        finally:
            await conn.execute(text(hsql.remover_gatilho(TEST_SCHEMA, "conciliacao_rateio_partes")))
    assert "conciliacao_rateio_partes" not in com
    assert {"conciliacao_pedidos", "conciliacao_movimentos"} <= com
    assert not (com & {"conciliacao_rateios", "conciliacao_rateio_origens"})


def test_historico_so_tira_o_gatilho_das_tabelas_do_rateio():
    """Tirar o gatilho de outra tabela da EXCLUIDAS (mail bridge) muda o Histórico de outra
    tela: fica para o dono decidir. Só as 3 do rateio saem sozinhas. (As do Organizar saíram
    na 0693, M-1037.)"""
    from app.historico import sql as hsql

    com = [
        "conciliacao_rateios",
        "conciliacao_rateio_origens",
        "conciliacao_rateio_partes",
        "mail_bridge_identities",
        "conciliacao_pedidos",
    ]
    assert hsql.a_descobrir(com) == com[:3]
