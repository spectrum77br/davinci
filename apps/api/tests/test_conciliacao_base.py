"""Conciliação, fase 2a: leitura do extrato e da fatura, recálculo e etapas.

Dados de exemplo copiados do que a sondagem de 14/10/2026 trouxe da jlas2
(`docs/conciliacao-avaliacao.md` §13): uma venda liberada em 10 parcelas, uma
mediação perdida com a devolução das tarifas, as reservas por reclamação e um
saque; cobranças CVVML/CVVPRC/CVVFN/CDSB e as bonificações de cancelamento.
"""

from __future__ import annotations

import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
import respx
from httpx import Response

from app.models import (
    BlingOrder,
    ConciliacaoLoja,
    ConciliacaoMovimento,
    ConciliacaoPedido,
    ConciliacaoSync,
    Devolution,
    Integration,
    IntegrationPlatform,
    MarketplaceOrderFinancial,
    Refund,
    StoreInfo,
)
from app.security.cipher import encrypt_json
from app.services import conciliacao_calculo as calc
from app.services import conciliacao_extrato as ext
from app.services import conciliacao_fatura as fat

MP = "https://api.mercadopago.com"
ML = "https://api.mercadolibre.com"
SEM_BLING = "2000018499999999"  # venda do ML que não existe no Bling

CSV_JLAS2 = "\n".join(
    [
        "DATE,SOURCE_ID,EXTERNAL_REFERENCE,RECORD_TYPE,DESCRIPTION,NET_CREDIT_AMOUNT,NET_DEBIT_AMOUNT,"
        "GROSS_AMOUNT,SELLER_AMOUNT,MP_FEE_AMOUNT,FINANCING_FEE_AMOUNT,SHIPPING_FEE_AMOUNT,TAXES_AMOUNT,"
        "COUPON_AMOUNT,INSTALLMENTS,"
        "PAYMENT_METHOD,TAX_DETAIL,TRANSACTION_APPROVAL_DATE,CURRENCY,SHIPPING_ID,SHIPMENT_MODE,ORDER_ID,PACK_ID,"
        "METADATA,EFFECTIVE_COUPON_AMOUNT,OPERATION_TAGS,ITEM_ID,BALANCE_AMOUNT,PAYOUT_BANK_ACCOUNT_NUMBER,PRODUCT_SKU,"
        "SALE_DETAIL,PAYMENT_METHOD_TYPE,ORDER_MP,PURCHASE_ID,SHIPPING_ORDER_ID,TRANSACTION_DATE",
        "2026-10-01T00:00:00.000-03:00,,,initial_available_balance,,9147.81,0.00,9147.81,0.00,0.00,0.00,0.00,0.00,0.00,1,"
        ",,,,,,,,,,,,9147.81,,,,,,,,",
        "2026-10-01T06:57:55.000-03:00,181760519746,,release,reserve_for_payout,0.00,9147.00,-9147.00,0.00,0.00,0.00,"
        '0.00,0.00,0.00,1,available_money,,2026-10-01T06:57:55.000-03:00,BRL,,,,,"{}",0,,,0.81,,,,,,,,'
        "2026-10-01T06:57:55.000-03:00",
        "2026-10-01T06:57:57.000-03:00,181760519746,,release,payout,0.00,9147.00,-9147.00,0.00,0.00,0.00,0.00,0.00,"
        '0.00,1,available_money,,2026-10-01T06:57:57.000-03:00,BRL,,,,,"{}",0,,,0.81,,,,,,,,2026-10-01T06:57:57.000-03:00',
        "2026-10-01T08:11:09.000-03:00,177489533941,2000018405611066,release,payment,610.65,0.00,880.98,0.00,-92.36,"
        "-115.64,-62.33,0.00,0.00,10,master,,2026-09-11T10:32:45.000-03:00,BRL,47989874154,me2,2000018405611066,,"
        '"{"fee_discount": "2.85", "payments_group_uuid": "d76a453e"}",0.00,'
        '"[{"logistic_type":"drop_off"}]",MLB4708662793,611.46,,dg057.ci+a001.ci,'
        '"""Caap uranyx""",credit_card,,,,2026-09-11T10:32:33.000-03:00',
        "2026-10-01T23:00:44.000-03:00,180879957389,2000018737867860,release,mediation,0.00,732.35,-732.35,0.00,0.00,"
        '0.00,0.00,0.00,0.00,1,pix,,2026-09-25T10:00:00.000-03:00,BRL,48145485009,me2,2000018737867860,,"{}",0.00,,'
        "MLB1,0.00,,sku-x,,account_money,,,,2026-09-25T10:00:00.000-03:00",
        "2026-10-01T23:00:49.000-03:00,180879957389,2000018737867860,release,refund,116.81,0.00,0.00,0.00,92.36,0.00,"
        '24.45,0.00,0.00,1,pix,,2026-09-25T10:00:00.000-03:00,BRL,48145485009,me2,2000018737867860,,"{}",0.00,,MLB1,'
        "116.81,,sku-x,,account_money,,,,2026-09-25T10:00:00.000-03:00",
        "2026-10-02T11:16:33.000-03:00,176527200959,2000018302114106,release,reserve_for_dispute,0.00,611.46,-611.46,"
        '0.00,0.00,0.00,0.00,0.00,0.00,1,pix,,2026-09-20T10:00:00.000-03:00,BRL,47942391760,me2,2000018302114106,,"{}",'
        "0.00,,MLB5151221221,0.00,,sku-y,,account_money,,,,2026-09-20T10:00:00.000-03:00",
        ",,,total,,2591.22,0.00,11113.46,0.00,-4704.07,-1769.96,-1616.21,0.00,3949.68,1,,,,,,,,,,,,,0.00,,,,,,,,",
    ]
)


async def _loja(
    db, make_user, *, inicio: date = date(2026, 10, 1)
) -> tuple[ConciliacaoLoja, Integration]:
    dono = await make_user()
    integ = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform.ML,
        name="jlas2",
        status="active",
        credentials=encrypt_json(
            {"access_token": "tok", "refresh_token": "rt", "expires_at": int(time.time()) + 3600}
        ),
    )
    db.add(integ)
    await db.flush()
    db.add(
        StoreInfo(user_id=dono.id, platform="ml", account_name="jlas2", bling_store_id="204000001")
    )
    loja = ConciliacaoLoja(
        integration_id=integ.id, platform=IntegrationPlatform.ML, conta="jlas2", inicio=inicio
    )
    db.add(loja)
    await db.commit()
    return loja, integ


def _pedido_bling(
    numero: str, numeroloja: str, data: datetime, total: str, custo: float, loja="204000001"
) -> BlingOrder:
    return BlingOrder(
        bling_id=int(numero) * 10,
        numero=numero,
        numeroloja=numeroloja,
        data=data,
        total=Decimal(total),
        totalprodutos=Decimal(total),
        situacao="Atendido",
        loja=loja,
        item_index=0,
        preco_custo=custo,
        item_quantidade=1,
        item_codigo="dg057.ci",
    )


class _ClienteFalso:
    """Cliente ML/MP de mentira: só o que a conciliação usa."""

    access_token = "tok"  # noqa: S105 — chave de mentira do teste

    def __init__(
        self,
        paginas: dict[tuple[str, str, int], dict] | None = None,
        resumo: dict | None = None,
        *,
        periodos: list[dict] | None = None,
        periodos_http: int = 200,
        resumo_http: int = 200,
    ):
        self.paginas = paginas or {}
        self.resumo = resumo or {"bill_includes": {"total_amount": 1}}
        # `monthly/periods` (16/10): sem lista, a leitura cai no mês do calendário
        self.periodos = periodos or []
        self.periodos_http = periodos_http
        self.resumo_http = resumo_http  # 400 = período aberto ainda sem resumo (forpaper)
        self.chamadas: list[tuple[str, dict | None]] = []

    def _expired(self) -> bool:
        return False

    async def refresh(self) -> None:  # pragma: no cover
        raise AssertionError("a conciliação nunca renova token na mão")

    async def _request(self, method: str, path: str, *, params=None, json=None):
        self.chamadas.append((path, params))
        if path.endswith("/monthly/periods"):
            return Response(self.periodos_http, json={"results": self.periodos})
        if path.endswith("/summary/details"):
            if self.resumo_http != 200:
                return Response(self.resumo_http, json={"status": self.resumo_http})
            return Response(200, json=self.resumo)
        chave = path.split("/key/")[1].split("/")[0]
        pagina = self.paginas.get(
            (chave, params["detail_type"], params["from_id"]), {"results": [], "last_id": 0}
        )
        return Response(200, json=pagina)


# --- extrato -----------------------------------------------------------------


def test_linha_para_movimento_normaliza_tipos_e_valores():
    _cab, rows, _sep = ext.ler_csv_mp(CSV_JLAS2)
    assert ext.linha_para_movimento(rows[0]) is None  # saldo inicial não é movimento
    assert ext.linha_para_movimento(rows[-1]) is None  # total também não
    venda = ext.linha_para_movimento(rows[3])
    assert venda["tipo"] == "venda_liberada"
    assert venda["pedido_marketplace"] == "2000018405611066"
    assert venda["pagamento_id"] == "177489533941"
    assert venda["credito"] == Decimal("610.65") and venda["debito"] == Decimal("0.00")
    assert venda["bruto"] == Decimal("880.98") and venda["tarifa"] == Decimal("-92.36")
    assert venda["parcelamento"] == Decimal("-115.64") and venda["frete"] == Decimal("-62.33")
    assert venda["saldo_apos"] == Decimal("611.46") and venda["sku"] == "dg057.ci+a001.ci"
    assert venda["data_aprovacao"].date() == date(2026, 9, 11)
    saque = ext.linha_para_movimento(rows[2])
    assert (
        saque["tipo"] == "saque"
        and saque["classificacao"] == "saque"
        and saque["pedido_marketplace"] is None
    )
    assert ext.linha_para_movimento(rows[4])["tipo"] == "mediacao"
    assert ext.linha_para_movimento(rows[5])["tipo"] == "estorno"
    assert ext.linha_para_movimento(rows[6])["tipo"] == "reserva_disputa"
    # identidade estável e diferente por linha
    ids = {ext.linha_para_movimento(r)["id_externo"] for r in rows[1:-1]}
    assert len(ids) == 6


def test_janela_utc_cobre_o_dia_inteiro_em_brt():
    assert ext.janela_utc(date(2026, 10, 1), date(2026, 10, 14)) == {
        "begin_date": "2026-10-01T03:00:00Z",
        "end_date": "2026-10-15T02:59:59Z",
    }


async def test_ingerir_csv_resolve_pedido_bling_e_nao_duplica(db, make_user):
    loja, _integ = await _loja(db, make_user)
    db.add(
        _pedido_bling(
            "301102", "2000018405611066", datetime(2026, 9, 11, 13, tzinfo=UTC), "880.98", 500.0
        )
    )
    await db.commit()
    stats = await ext.ingerir_csv(db, loja, CSV_JLAS2)
    assert stats["movimentos"] == 6 and stats["inseridos"] == 6
    assert stats["saldo_inicial"] == "9147.81" and stats["saldo_final"] == "2591.22"
    assert stats["pedido_bling_resolvido"] == 1
    de_novo = await ext.ingerir_csv(db, loja, CSV_JLAS2)
    assert de_novo["inseridos"] == 0 and de_novo["ja_existiam"] == 6
    venda = (
        await db.execute(
            __import__("sqlalchemy")
            .select(ConciliacaoMovimento)
            .where(ConciliacaoMovimento.tipo == "venda_liberada")
        )
    ).scalar_one()
    assert venda.pedido_bling == "301102" and venda.bling_id == 3011020


async def test_run_extrato_sync_pede_janela_e_depois_le_o_arquivo(db, make_user):
    loja, integ = await _loja(db, make_user)
    cliente = _ClienteFalso()
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{MP}/v1/account/release_report/config").mock(
            return_value=Response(404, json={})
        )
        router.post(f"{MP}/v1/account/release_report/config").mock(
            return_value=Response(201, json={})
        )
        router.post(f"{MP}/v1/account/release_report").mock(
            return_value=Response(202, json={"status": "pending"})
        )
        router.get(f"{MP}/v1/account/release_report/list").mock(return_value=Response(200, json=[]))
        r1 = await ext.run_extrato_sync(db, loja, cliente, hoje=date(2026, 10, 15))
    assert r1["pedido"] == {"janela": "2026-10-01..2026-10-14", "http": 202}
    assert r1["config"]["status"] == "criada" and loja.extrato_config_em is not None
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{MP}/v1/account/release_report/list").mock(
            return_value=Response(
                200,
                json=[
                    {
                        "id": 1,
                        "begin_date": "2026-10-01T03:00:00Z",
                        "end_date": "2026-10-15T02:59:59Z",
                        "file_name": "davinci-liberacoes-1.csv",
                        "status": "enabled",
                    }
                ],
            )
        )
        router.get(f"{MP}/v1/account/release_report/davinci-liberacoes-1.csv").mock(
            return_value=Response(200, headers={"content-type": "text/csv"}, text=CSV_JLAS2)
        )
        router.post(f"{MP}/v1/account/release_report").mock(return_value=Response(202, json={}))
        r2 = await ext.run_extrato_sync(db, loja, cliente, hoje=date(2026, 10, 15))
    assert len(r2["lidos"]) == 1 and r2["lidos"][0]["inseridos"] == 6
    assert r2["pedido"] is None  # ontem (14/10) já está coberto: nada novo a pedir
    syncs = (await db.execute(__import__("sqlalchemy").select(ConciliacaoSync))).scalars().all()
    assert [(s.chave, s.status, s.linhas) for s in syncs] == [("2026-10-01..2026-10-14", "lido", 8)]
    # dia seguinte: pede só o dia 15 (e confere a config de novo, 1×/dia: completa, nada a mudar)
    # 19/10: data fixa — com o relógio real o teste quebrava a partir de 17/10 (a última
    # conferência "ontem" já não era anterior ao `hoje` fixo do teste)
    loja.extrato_config_em = datetime(2026, 10, 15, 12, tzinfo=UTC)
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{MP}/v1/account/release_report/config").mock(
            return_value=Response(200, json=CONFIG_COMPLETA)
        )
        router.get(f"{MP}/v1/account/release_report/list").mock(return_value=Response(200, json=[]))
        router.post(f"{MP}/v1/account/release_report").mock(return_value=Response(202, json={}))
        r3 = await ext.run_extrato_sync(db, loja, cliente, hoje=date(2026, 10, 16))
    # folga de um dia: pede de novo o último dia lido (14) junto com o 15; repetido é ignorado
    assert r3["pedido"]["janela"] == "2026-10-14..2026-10-15"
    assert r3["config"]["status"] == "existia"


def test_acha_relatorio_ignora_o_relatorio_criado_antes_do_pedido():
    """16/10 (revisão): na releitura da mesma janela a lista traz o relatório velho (o
    pobre); só vale o criado depois do pedido. Item sem data de criação passa."""
    janela = ext.janela_utc(date(2026, 10, 1), date(2026, 10, 14))
    velho = {**janela, "id": 1, "file_name": "velho.csv", "date_created": "2026-10-15T08:00:00Z"}
    novo = {**janela, "id": 2, "file_name": "novo.csv", "date_created": "2026-10-16T09:01:00Z"}
    sem_data = {**janela, "id": 3, "file_name": "sem-data.csv"}
    pedido_em = datetime(2026, 10, 16, 9, 0, tzinfo=UTC)
    assert ext._acha_relatorio([velho, novo], janela)["file_name"] == "novo.csv"
    assert ext._acha_relatorio([velho, novo], janela, desde=pedido_em)["file_name"] == "novo.csv"
    assert ext._acha_relatorio([velho], janela, desde=pedido_em) is None
    assert ext._acha_relatorio([velho, sem_data], janela, desde=pedido_em)["id"] == 3
    # 5 min de folga pro relógio
    quase = {**velho, "id": 4, "date_created": "2026-10-16T08:56:00Z"}
    assert ext._acha_relatorio([quase], janela, desde=pedido_em)["id"] == 4


async def test_run_extrato_sync_repede_a_janela_vencida_e_ignora_o_relatorio_velho(db, make_user):
    """16/10 (revisão): janela "pedido" não tinha prazo — se o Mercado Pago nunca gera o
    arquivo, a loja ficava parada pra sempre. Passadas 6 h: erro na janela e na loja, e
    a mesma janela é pedida de novo."""
    loja, _integ = await _loja(db, make_user)
    loja.extrato_config_em = datetime.now(UTC)
    pedido_em = datetime.now(UTC) - timedelta(hours=7)
    janela = ext.janela_utc(date(2026, 10, 1), date(2026, 10, 14))
    db.add(
        ConciliacaoSync(
            integration_id=loja.integration_id,
            origem="mp_extrato",
            chave="2026-10-01..2026-10-14",
            status="pedido",
            pedido_em=pedido_em,
            detalhe={"janela": janela},
        )
    )
    await db.commit()
    cliente = _ClienteFalso()
    velho = {
        **janela,
        "id": 1,
        "file_name": "velho.csv",
        "date_created": (pedido_em - timedelta(days=1)).isoformat(),
    }
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{MP}/v1/account/release_report/list").mock(
            return_value=Response(200, json=[velho])
        )
        baixa = router.get(f"{MP}/v1/account/release_report/velho.csv").mock(
            return_value=Response(200, headers={"content-type": "text/csv"}, text=CSV_JLAS2)
        )
        pede = router.post(f"{MP}/v1/account/release_report").mock(
            return_value=Response(202, json={"status": "pending"})
        )
        r = await ext.run_extrato_sync(db, loja, cliente, hoje=date(2026, 10, 15))
    assert baixa.call_count == 0  # o relatório velho (de antes do pedido) não vale
    assert pede.call_count == 1 and r["pedido"] is None  # pediu a MESMA janela de novo
    assert r["repedidos"] == [{"janela": "2026-10-01..2026-10-14", "http": 202, "pedidos": 2}]
    assert r["erros"] == [
        {
            "janela": "2026-10-01..2026-10-14",
            "erro": "relatório não veio em 6 h; pedido de novo (2º pedido)",
        }
    ]
    sync = (await db.execute(__import__("sqlalchemy").select(ConciliacaoSync))).scalar_one()
    assert sync.status == "pedido" and sync.pedido_em > pedido_em
    assert sync.erro == "relatório não veio em 6 h; pedido de novo (2º pedido)"
    assert sync.detalhe["pedidos"] == 2 and sync.detalhe["repedido_em"]
    assert loja.ultimo_erro == (
        "extrato 2026-10-01..2026-10-14: relatório não veio em 6 h; pedido de novo (2º pedido)"
    )
    # dentro do prazo: nada acontece; o relatório novo (depois do pedido) é lido
    novo = {
        **janela,
        "id": 2,
        "file_name": "novo.csv",
        "date_created": (datetime.now(UTC) + timedelta(minutes=1)).isoformat(),
    }
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{MP}/v1/account/release_report/list").mock(
            return_value=Response(200, json=[velho, novo])
        )
        router.get(f"{MP}/v1/account/release_report/novo.csv").mock(
            return_value=Response(200, headers={"content-type": "text/csv"}, text=CSV_JLAS2)
        )
        router.post(f"{MP}/v1/account/release_report").mock(return_value=Response(202, json={}))
        r2 = await ext.run_extrato_sync(db, loja, cliente, hoje=date(2026, 10, 15))
    assert len(r2["lidos"]) == 1 and r2["repedidos"] == [] and r2["erros"] == []
    assert sync.status == "lido" and sync.arquivo == "novo.csv" and sync.erro is None


CONFIG_COMPLETA = {"columns": [{"key": c} for c in ext.COLUNAS]}
# 16/10: a aguiar tinha uma config antiga de 11 colunas (sem ORDER_ID) — 14 pagamentos
# "sem dono" porque o relatório não dizia de que venda eram.
CONFIG_POBRE = {
    "columns": [
        {"key": c}
        for c in (
            "DATE",
            "SOURCE_ID",
            "RECORD_TYPE",
            "DESCRIPTION",
            "NET_CREDIT_AMOUNT",
            "NET_DEBIT_AMOUNT",
            "GROSS_AMOUNT",
            "BALANCE_AMOUNT",
            "PAYMENT_METHOD",
            "BUSINESS_UNIT",
        )
    ]
}
# Como o da aguiar: sem RECORD_TYPE, sem ORDER_ID, sem tarifas.
CSV_POBRE = "\n".join(
    [
        "DATE,SOURCE_ID,DESCRIPTION,NET_CREDIT_AMOUNT,NET_DEBIT_AMOUNT,GROSS_AMOUNT,"
        "BALANCE_AMOUNT,PAYMENT_METHOD,BUSINESS_UNIT",
        "2026-10-01T06:57:55.000-03:00,181760519746,reserve_for_payout,0.00,9147.00,-9147.00,"
        "0.81,available_money,Mercado Libre",
        "2026-10-01T06:57:57.000-03:00,181760519746,payout,0.00,9147.00,-9147.00,0.81,"
        "available_money,Mercado Libre",
        "2026-10-01T08:11:09.000-03:00,177489533941,payment,610.65,0.00,880.98,611.46,"
        "master,Mercado Libre",
        "2026-10-01T23:00:44.000-03:00,180879957389,mediation,0.00,732.35,-732.35,0.00,"
        "pix,Mercado Libre",
        "2026-10-01T23:00:49.000-03:00,180879957389,refund,116.81,0.00,0.00,116.81,"
        "pix,Mercado Libre",
        "2026-10-02T11:16:33.000-03:00,176527200959,reserve_for_dispute,0.00,611.46,"
        "-611.46,0.00,pix,Mercado Libre",
    ]
)


async def test_garantir_config_completa_as_colunas_e_rele_desde_o_inicio(db, make_user):
    loja, _integ = await _loja(db, make_user)
    loja.extrato_config_em = datetime(2026, 10, 2, tzinfo=UTC)
    db.add(
        ConciliacaoSync(
            integration_id=loja.integration_id,
            origem="mp_extrato",
            chave="2026-10-01..2026-10-13",
            status="lido",
            linhas=10,
        )
    )
    await db.flush()
    cliente = _ClienteFalso()
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{MP}/v1/account/release_report/config").mock(
            return_value=Response(200, json=CONFIG_POBRE)
        )
        put = router.put(f"{MP}/v1/account/release_report/config").mock(
            return_value=Response(200, json={})
        )
        router.get(f"{MP}/v1/account/release_report/list").mock(return_value=Response(200, json=[]))
        router.post(f"{MP}/v1/account/release_report").mock(return_value=Response(202, json={}))
        r = await ext.run_extrato_sync(db, loja, cliente, hoje=date(2026, 10, 15))
    assert r["config"]["status"] == "atualizada" and "ORDER_ID" in r["config"]["faltavam"]
    enviado = __import__("json").loads(put.calls[0].request.content)
    assert [c["key"] for c in enviado["columns"]] == ext.COLUNAS
    # os relatórios lidos com a config capenga são esquecidos: pede tudo desde o início
    assert r["reler_desde"] == "2026-10-01"
    assert r["pedido"]["janela"] == "2026-10-01..2026-10-14"
    syncs = (await db.execute(__import__("sqlalchemy").select(ConciliacaoSync))).scalars().all()
    assert [(s.chave, s.status) for s in syncs] == [("2026-10-01..2026-10-14", "pedido")]


async def test_garantir_config_nao_mexe_quando_a_conta_so_aceita_o_minimo(db, make_user):
    cliente = _ClienteFalso()
    minima = {"columns": [{"key": c} for c in ext.COLUNAS_MINIMO]}
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{MP}/v1/account/release_report/config").mock(
            return_value=Response(200, json=minima)
        )
        router.put(f"{MP}/v1/account/release_report/config").mock(
            return_value=Response(400, json={"message": "invalid columns"})
        )
        r = await ext.garantir_config(cliente)
    assert r["status"] == "existia_minima"


async def test_ingerir_csv_completa_as_linhas_de_um_relatorio_pobre(db, make_user):
    loja, _integ = await _loja(db, make_user)
    db.add(
        _pedido_bling(
            "301102", "2000018405611066", datetime(2026, 9, 11, 13, tzinfo=UTC), "880.98", 500.0
        )
    )
    await db.commit()
    pobre = await ext.ingerir_csv(db, loja, CSV_POBRE)
    assert pobre["inseridos"] == 6 and pobre["sem_pedido"] == 6
    completo = await ext.ingerir_csv(db, loja, CSV_JLAS2)
    # nenhuma linha nova: as 6 já existiam e foram completadas (todas trocaram de
    # identidade: o hash inclui RECORD_TYPE e ORDER_ID, que o pobre não tinha)
    assert completo["inseridos"] == 0 and completo["atualizados"] == 6
    assert completo["reidentificados"] == 6 and completo["duplicatas_apagadas"] == 0
    todas = (
        (await db.execute(__import__("sqlalchemy").select(ConciliacaoMovimento))).scalars().all()
    )
    assert len(todas) == 6
    venda = next(m for m in todas if m.tipo == "venda_liberada")
    assert venda.pedido_marketplace == "2000018405611066" and venda.pedido_bling == "301102"
    assert venda.tarifa == Decimal("-92.36") and venda.sku == "dg057.ci+a001.ci"
    assert venda.raw["BUSINESS_UNIT"] == "Mercado Libre" and venda.raw["ORDER_ID"]
    assert venda.sub_tipo == "release"  # o pobre não tinha RECORD_TYPE; o completo preenche
    saque = next(m for m in todas if m.tipo == "saque")
    assert saque.classificacao == "saque"


_LINHAS_JLAS2 = CSV_JLAS2.split("\n")
# a linha da venda (payment) duas vezes, idêntica, como o Mercado Pago faz
CSV_COM_REPETIDA = "\n".join(_LINHAS_JLAS2[:5] + [_LINHAS_JLAS2[4]] + _LINHAS_JLAS2[5:])


def test_numerar_repetidas_da_sufixo_pela_ordem_do_arquivo():
    movs = [{"id_externo": "a"}, {"id_externo": "b"}, {"id_externo": "a"}, {"id_externo": "a"}]
    assert ext.numerar_repetidas(movs) == 2
    assert [m["id_externo"] for m in movs] == ["a", "b", "a#2", "a#3"]


async def test_ingerir_csv_aceita_duas_linhas_identicas_no_mesmo_arquivo(db, make_user):
    """16/10 (revisão): duas linhas idênticas tinham a mesma identidade e o upsert em lote
    caía ("cannot affect row a second time") — a janela nunca era lida. A 2ª ganha #2,
    estável entre releituras."""
    loja, _integ = await _loja(db, make_user)
    db.add(
        _pedido_bling(
            "301102", "2000018405611066", datetime(2026, 9, 11, 13, tzinfo=UTC), "880.98", 500.0
        )
    )
    await db.commit()
    stats = await ext.ingerir_csv(db, loja, CSV_COM_REPETIDA)
    assert stats["movimentos"] == 7 and stats["inseridos"] == 7
    assert stats["repetidas_no_arquivo"] == 1 and stats["pedido_bling_resolvido"] == 2
    de_novo = await ext.ingerir_csv(db, loja, CSV_COM_REPETIDA)
    assert de_novo["inseridos"] == 0 and de_novo["ja_existiam"] == 7
    vendas = (
        (
            await db.execute(
                __import__("sqlalchemy")
                .select(ConciliacaoMovimento)
                .where(ConciliacaoMovimento.tipo == "venda_liberada")
                .order_by(ConciliacaoMovimento.id_externo)
            )
        )
        .scalars()
        .all()
    )
    assert len(vendas) == 2 and vendas[1].id_externo == f"{vendas[0].id_externo}#2"
    assert {v.pedido_bling for v in vendas} == {"301102"}


async def test_reidentificar_nao_colide_quando_a_gemea_completa_ja_existe(db, make_user):
    """16/10 (revisão): a pobre casava pela chave natural e trocava de identidade sem
    olhar se a identidade nova já estava gravada → UniqueViolation e a leitura inteira
    caía. Agora a pobre fica e some como duplicata."""
    loja, _integ = await _loja(db, make_user)
    await ext.ingerir_csv(db, loja, CSV_JLAS2)
    venda = (
        await db.execute(
            __import__("sqlalchemy")
            .select(ConciliacaoMovimento)
            .where(ConciliacaoMovimento.tipo == "venda_liberada")
        )
    ).scalar_one()
    pobre = ConciliacaoMovimento(
        integration_id=loja.integration_id,
        platform=loja.platform,
        origem="mp_extrato",
        id_externo="pobre-antiga",
        data=venda.data,
        tipo=venda.tipo,
        descricao=venda.descricao,
        pagamento_id=venda.pagamento_id,
        credito=venda.credito,
        debito=venda.debito,
        raw={},
    )
    db.add(pobre)
    await db.commit()
    stats = await ext.ingerir_csv(db, loja, CSV_JLAS2)  # antes: UniqueViolation aqui
    assert stats["reidentificados"] == 0 and stats["colisoes_de_identidade"] == 1
    assert stats["duplicatas_apagadas"] == 1 and stats["inseridos"] == 0
    todas = (
        (await db.execute(__import__("sqlalchemy").select(ConciliacaoMovimento))).scalars().all()
    )
    assert len(todas) == 6 and all(m.id_externo != "pobre-antiga" for m in todas)


def test_linha_para_movimento_reconhece_a_cobranca_da_fatura_e_a_divida():
    base = {
        "DATE": "2026-10-15T01:29:31.000-03:00",
        "SOURCE_ID": "000gs6qwm7",
        "RECORD_TYPE": "release",
        "NET_CREDIT_AMOUNT": "0.00",
        "NET_DEBIT_AMOUNT": "377.27",
        "GROSS_AMOUNT": "-377.27",
        "PAYMENT_METHOD": "available_money",
    }
    cobranca = ext.linha_para_movimento(
        {
            **base,
            "DESCRIPTION": "payment",
            "EXTERNAL_REFERENCE": "MELIPAYMENTS-COLLECTIONATTEMPT-3392363225-20261010T011705466",
        }
    )
    assert cobranca["tipo"] == "fatura_cobrada" and cobranca["classificacao"] == "fatura_ml"
    assert cobranca["pedido_marketplace"] is None and cobranca["debito"] == Decimal("377.27")
    divida = ext.linha_para_movimento({**base, "DESCRIPTION": "reserve_for_debt_payment"})
    assert divida["tipo"] == "cobranca_divida" and divida["classificacao"] == "fatura_ml"
    venda = ext.linha_para_movimento(
        {**base, "DESCRIPTION": "payment", "ORDER_ID": "2000018405611066"}
    )
    assert venda["tipo"] == "venda_liberada" and venda["classificacao"] is None


async def test_recalcular_loja_classifica_cobranca_da_fatura_antiga_e_venda_desfeita(db, make_user):
    loja, _integ = await _loja(db, make_user)
    agora = datetime(2026, 10, 15, 12, tzinfo=UTC)
    d = lambda dia, h=10: datetime(2026, 10, dia, h, tzinfo=UTC)  # noqa: E731
    # gravadas antes da regra: cobrança da fatura como "venda" com a referência no nº
    # da venda, e a reserva pra dívida como reserva_outra
    cobranca = _mov(
        loja, "venda_liberada", d(12), debito="1676.57", pagamento="000gpgtumv", sub="release"
    )
    cobranca.descricao = "payment"
    cobranca.pedido_marketplace = "MELIPAYMENTS-COLLECTIONATTEMPT-1423186352-20261005T001908682"
    divida = _mov(loja, "reserva_outra", d(12, 11), debito="354.31", pagamento="98664089")
    divida.descricao = "reserve_for_debt_payment"
    # venda sem pedido no Bling que entrou e saiu inteira (reclamação): venda desfeita
    grupo = [
        _mov(loja, "venda_liberada", d(2), credito="320.69", pedido_mkt=SEM_BLING, pagamento="P7"),
        _mov(loja, "mediacao", d(2, 11), debito="396.17", pedido_mkt=SEM_BLING, pagamento="P7"),
        _mov(loja, "estorno", d(2, 12), credito="75.48", pedido_mkt=SEM_BLING, pagamento="P7"),
    ]
    # venda sem pedido que só entrou: continua sem dono
    solta = _mov(loja, "venda_liberada", d(13), credito="232.10", pedido_mkt="2000018499999998")
    solta.pagamento_id = "P8"
    db.add_all([cobranca, divida, *grupo, solta])
    await db.commit()
    r = await calc.recalcular_loja(db, loja, agora=agora)
    assert r["cobranca_fatura"] == 2 and r["venda_desfeita"] == 3
    await db.refresh(cobranca)
    await db.refresh(divida)
    await db.refresh(solta)
    assert cobranca.tipo == "fatura_cobrada" and cobranca.pedido_marketplace is None
    assert cobranca.classificacao == "fatura_ml"
    assert divida.tipo == "cobranca_divida" and divida.classificacao == "fatura_ml"
    for m in grupo:
        await db.refresh(m)
        assert m.classificacao == "venda_desfeita" and m.pedido_bling is None
    assert solta.classificacao is None
    # o pedido aparece no Bling depois: a ligação desfaz a classificação do robô
    db.add(_pedido_bling("301202", SEM_BLING, d(1), "396.17", 100.0))
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=agora)
    for m in grupo:
        await db.refresh(m)
        assert m.pedido_bling == "301202" and m.classificacao is None


async def test_recalcular_loja_apaga_a_gemea_pobre_que_sobrou(db, make_user):
    """A releitura de 16/10 na aguiar não casou a linha antiga (sub_tipo vazio) e a regra
    da irmã do pagamento ligou as duas ao pedido: recebido em dobro. A gêmea pobre some."""
    loja, _integ = await _loja(db, make_user)
    agora = datetime(2026, 10, 15, 12, tzinfo=UTC)
    d = lambda dia, h=10: datetime(2026, 10, dia, h, tzinfo=UTC)  # noqa: E731
    db.add(_pedido_bling("301300", "2000018400000002", d(2), "100.00", 40.0))
    cheia = _mov(
        loja, "venda_liberada", d(5), credito="80", pedido_mkt="2000018400000002", pagamento="P2"
    )
    pobre = _mov(loja, "venda_liberada", d(5), credito="80", pagamento="P2")
    manual = _mov(loja, "venda_liberada", d(6), credito="80", pagamento="P2")
    manual.vinculado_por = "cairo"  # uma pessoa vinculou: fica
    # saque: nenhum dos dois tem nº da venda; o pobre não tem RECORD_TYPE (sub_tipo)
    saque_cheio = _mov(loja, "saque", d(7), debito="500", pagamento="S1", sub="release")
    saque_pobre = _mov(loja, "saque", d(7), debito="500", pagamento="S1")
    saque_cheio.classificacao = saque_pobre.classificacao = "saque"
    db.add_all([cheia, pobre, manual, saque_cheio, saque_pobre])
    await db.commit()
    r = await calc.recalcular_loja(db, loja, agora=agora)
    assert r["duplicata_pobre_apagada"] == 2
    movs = (await db.execute(__import__("sqlalchemy").select(ConciliacaoMovimento))).scalars().all()
    assert {m.id for m in movs} == {cheia.id, manual.id, saque_cheio.id}
    pedido = (await db.execute(__import__("sqlalchemy").select(ConciliacaoPedido))).scalar_one()
    assert pedido.recebido == Decimal("80")


async def test_apagar_duplicatas_pobres_passa_o_vinculo_manual_pra_gemea(db, make_user):
    """16/10 (revisão): a pobre vinculada à mão ficava junto com a gêmea completa →
    recebido em dobro. A pobre some e o vínculo vai pra completa quando ela não tem."""
    loja, _integ = await _loja(db, make_user)
    d = lambda dia, h=10: datetime(2026, 10, dia, h, tzinfo=UTC)  # noqa: E731
    quando = datetime(2026, 10, 16, 15, tzinfo=UTC)
    pobre1 = _mov(loja, "venda_liberada", d(5), credito="80", pagamento="P2")
    pobre1.vinculado_por, pobre1.vinculado_em = "cairo", quando
    pobre1.pedido_bling, pobre1.bling_id = "301300", 3013000
    cheia1 = _mov(
        loja,
        "venda_liberada",
        d(5),
        credito="80",
        pedido_mkt="2000018400000002",
        pagamento="P2",
        sub="release",
    )
    # a completa já tem pedido (resolvido pelo nº da venda): fica o dela, sem "vinculado por"
    pobre2 = _mov(loja, "venda_liberada", d(6), credito="90", pagamento="P3")
    pobre2.vinculado_por, pobre2.vinculado_em = "cairo", quando
    pobre2.pedido_bling, pobre2.bling_id = "301301", 3013010
    cheia2 = _mov(
        loja,
        "venda_liberada",
        d(6),
        credito="90",
        pedido_mkt="2000018400000003",
        pedido_bling="301999",
        pagamento="P3",
        sub="release",
    )
    cheia2.bling_id = 3019990
    db.add_all([pobre1, cheia1, pobre2, cheia2])
    await db.commit()
    assert await ext.apagar_duplicatas_pobres(db, loja) == 2
    await db.commit()
    movs = (await db.execute(__import__("sqlalchemy").select(ConciliacaoMovimento))).scalars().all()
    assert {m.id for m in movs} == {cheia1.id, cheia2.id}
    assert (cheia1.pedido_bling, cheia1.bling_id) == ("301300", 3013000)
    assert (cheia1.vinculado_por, cheia1.vinculado_em) == ("cairo", quando)
    assert (cheia2.pedido_bling, cheia2.bling_id) == ("301999", 3019990)
    assert cheia2.vinculado_por is None and cheia2.vinculado_em is None


# --- fatura ------------------------------------------------------------------


def _det(
    detail_id: int,
    sub: str,
    valor: float,
    *,
    tipo="CHARGE",
    debited="YES",
    order=2000018600988674,
    data="2026-09-23T00:56:49",
):
    return {
        "charge_info": {
            "detail_id": detail_id,
            "transaction_detail": "x",
            "debited_from_operation": debited,
            "detail_amount": valor,
            "detail_type": tipo,
            "detail_sub_type": sub,
            "creation_date_time": data,
            "charge_bonified_id": 1 if tipo == "BONUS" else None,
        },
        "sales_info": [
            {
                "order_id": order,
                "operation_id": 180437868186,
                "sale_date_time": "2026-09-22T23:56:34",
                "transaction_amount": 1054.39,
            }
        ]
        if order
        else None,
        "shipping_info": {"shipping_id": "48081225586", "pack_id": None} if order else None,
        "items_info": [{"item_id": "MLB6836732464", "order_id": order}] if order else None,
    }


def test_detalhe_para_movimento_mapeia_subtipos():
    tarifa = fat.detalhe_para_movimento(_det(1, "CVVML", 82.77))
    assert (
        tarifa["tipo"] == "fatura_tarifa_venda"
        and tarifa["debito"] == Decimal("82.77")
        and tarifa["credito"] == Decimal("0.00")
    )
    assert (
        tarifa["descontado_da_venda"] is True and tarifa["pedido_marketplace"] == "2000018600988674"
    )
    assert tarifa["pagamento_id"] == "180437868186" and tarifa["shipping_id"] == "48081225586"
    frete = fat.detalhe_para_movimento(_det(2, "CDSB", 27.9, debited="NO"))
    assert (
        frete["tipo"] == "fatura_frete"
        and frete["frete"] == Decimal("27.90")
        and frete["descontado_da_venda"] is False
    )
    assert fat.detalhe_para_movimento(_det(3, "CVVFN", 72.69))["tipo"] == "fatura_parcelamento"
    ads = fat.detalhe_para_movimento(_det(4, "PADS", 11.39, debited="NO", order=None))
    assert (
        ads["tipo"] == "fatura_publicidade"
        and ads["pedido_marketplace"] is None
        and ads["classificacao"] == "publicidade"
    )
    bonus = fat.detalhe_para_movimento(
        _det(5, "BVVML", 158.41, tipo="BONUS", debited="INAPPLICABLE")
    )
    assert (
        bonus["tipo"] == "fatura_bonificacao"
        and bonus["credito"] == Decimal("158.41")
        and bonus["debito"] == Decimal("0.00")
    )
    assert (
        fat.chave_periodo(date(2026, 10, 14)) == "2026-10-01"
        and fat.periodo_anterior("2026-01-01") == "2025-12-01"
    )
    # sub-tipos vistos na jlas2 em 14/10 (18 diferentes): os desconhecidos vão pelo prefixo
    assert fat.tipo_do_detalhe("CHARGE", "CFONPN") == "fatura_parcelamento_comprador"
    assert fat.tipo_do_detalhe("CHARGE", "CVVFNU") == "fatura_parcelamento"
    assert fat.tipo_do_detalhe("CHARGE", "CDSDB") == "fatura_frete"
    assert fat.tipo_do_detalhe("CHARGE", "CXDED") == "fatura_frete"
    # 09/11: ICMS DIFAL começa com "CD" mas não é frete
    assert fat.tipo_do_detalhe("CHARGE", "CDIFAL") == "fatura_imposto"
    assert fat.tipo_do_detalhe("BONUS", "BFONPN") == "fatura_bonificacao"
    assert fat.tipo_do_detalhe("CHARGE", "ZZZ") == "fatura_outro"


async def test_run_fatura_sync_le_incremental_e_respeita_a_pausa(db, make_user):
    loja, _integ = await _loja(db, make_user)
    paginas = {
        ("2026-10-01", "CHARGE", 0): {
            "results": [_det(10, "CVVML", 82.77), _det(11, "CVVPRC", 27.59)],
            "last_id": 11,
        },
        ("2026-10-01", "BONUS", 0): {"results": [], "last_id": 0},
        ("2026-09-01", "CHARGE", 0): {
            "results": [_det(5, "CDSB", 27.9, debited="NO", data="2026-08-23T05:33:33")],
            "last_id": 5,
        },
        ("2026-09-01", "BONUS", 0): {
            "results": [_det(6, "BVVML", 158.41, tipo="BONUS", data="2026-08-25T11:25:49")],
            "last_id": 6,
        },
    }
    cliente = _ClienteFalso(paginas)
    pausas: list[float] = []

    async def dormir(s: float) -> None:
        pausas.append(s)

    db.add(
        _pedido_bling(
            "301500", "2000018600988674", datetime(2026, 9, 23, 3, tzinfo=UTC), "1054.39", 600.0
        )
    )
    await db.commit()
    r = await fat.run_fatura_sync(
        db, loja, cliente, hoje=date(2026, 10, 14), pausa=13.0, dormir=dormir
    )
    # 6 chamadas: períodos (lista vazia → mês do calendário) + 4 páginas + resumo
    assert r["inseridos"] == 4 and r["chamadas"] == 6 and not r["erros"]
    assert r["periodo_aberto"] == {"chave": "2026-10-01", "pela_api": False}
    # a cobrança já nasce com o pedido do Bling resolvido pelo nº da venda
    com_pedido = (
        (
            await db.execute(
                __import__("sqlalchemy")
                .select(ConciliacaoMovimento.pedido_bling)
                .where(ConciliacaoMovimento.origem == "ml_fatura")
            )
        )
        .scalars()
        .all()
    )
    assert com_pedido == ["301500"] * 4
    assert pausas == [13.0] * 5  # dorme entre as chamadas, nunca antes da primeira
    assert r["periodos"]["2026-10-01|CHARGE"] == {"lidos": 2, "inseridos": 2, "last_id": 11}
    # segunda rodada: começa do last_id (nada novo) e não insere de novo
    cliente2 = _ClienteFalso(paginas)
    r2 = await fat.run_fatura_sync(
        db, loja, cliente2, hoje=date(2026, 10, 14), pausa=0, dormir=dormir
    )
    assert r2["inseridos"] == 0
    assert any(
        p == ("2026-10-01", "CHARGE", 11)
        for p in [
            (c[0].split("/key/")[1].split("/")[0], c[1]["detail_type"], c[1]["from_id"])
            for c in cliente2.chamadas
            if c[1] and "detail_type" in c[1]
        ]
    )


# Como a jlas2 (sondagem de 14/10): o período de cobrança vai do dia 23 ao 22 e a chave
# é o mês em que ele termina.
PERIODOS_JLAS2 = [
    {
        "key": "2026-11-01",
        "period": {
            "date_from": "2026-10-23T00:00:00.000-03:00",
            "date_to": "2026-11-22",
            "expiration_date": "2026-11-30",
        },
        "period_status": "OPEN",
    },
    {"key": "2026-10-01", "period": {"date_from": "2026-09-23", "date_to": "2026-10-22"}},
    {"key": "2026-09-01", "period": {"date_from": "2026-08-23", "date_to": "2026-09-22"}},
    {"key": "quebrado", "period": {"date_from": None, "date_to": "x"}},
]


def test_periodo_que_contem_usa_as_datas_reais_da_api():
    assert fat.periodo_que_contem(PERIODOS_JLAS2, date(2026, 10, 25)) == (
        "2026-11-01",
        "2026-10-01",
    )
    assert fat.periodo_que_contem(PERIODOS_JLAS2, date(2026, 10, 10)) == (
        "2026-10-01",
        "2026-09-01",
    )
    # só o mais antigo da lista: o anterior vai pelo calendário
    assert fat.periodo_que_contem(PERIODOS_JLAS2, date(2026, 9, 1)) == ("2026-09-01", "2026-08-01")
    assert fat.periodo_que_contem(PERIODOS_JLAS2, date(2026, 8, 1)) is None
    assert fat.periodo_que_contem([], date(2026, 10, 25)) is None


async def test_run_fatura_sync_le_o_periodo_real_e_cai_no_calendario_sem_a_lista(db, make_user):
    """16/10 (revisão): do dia 23 ao 31 o período aberto da jlas2 é o do mês seguinte;
    pelo calendário as cobranças desses dias só entravam no dia 1º."""
    loja, _integ = await _loja(db, make_user)
    paginas = {
        ("2026-11-01", "CHARGE", 0): {"results": [_det(20, "CVVML", 10.0)], "last_id": 20},
        ("2026-10-01", "CHARGE", 0): {"results": [_det(21, "CVVML", 11.0)], "last_id": 21},
    }

    async def dormir(_s: float) -> None:
        return None

    cliente = _ClienteFalso(paginas, periodos=PERIODOS_JLAS2)
    r = await fat.run_fatura_sync(db, loja, cliente, hoje=date(2026, 10, 25), dormir=dormir)
    assert r["periodo_aberto"] == {"chave": "2026-11-01", "pela_api": True}
    assert {k.split("|")[0] for k in r["periodos"]} == {"2026-11-01", "2026-10-01"}
    assert r["inseridos"] == 2 and not r["erros"]
    chaves = {
        s.chave
        for s in (await db.execute(__import__("sqlalchemy").select(ConciliacaoSync))).scalars()
    }
    assert "2026-11-01|resumo" in chaves and "2026-10-01|CHARGE" in chaves
    # a lista de períodos falhou: calendário (e não é erro da fatura)
    cliente2 = _ClienteFalso(paginas, periodos_http=500)
    r2 = await fat.run_fatura_sync(db, loja, cliente2, hoje=date(2026, 10, 25), dormir=dormir)
    assert r2["periodo_aberto"] == {"chave": "2026-10-01", "pela_api": False}
    assert "HTTP 500" in r2["periodos_api"]["erro"] and not r2["erros"]
    assert {k.split("|")[0] for k in r2["periodos"]} == {"2026-10-01", "2026-09-01"}
    # 16/10 (forpaper): o período aberto recém começado ainda não tem resumo (HTTP 400)
    # — as cobranças leem; o resumo fica "ainda sem" e NÃO é erro (não pinta a loja)
    cliente3 = _ClienteFalso(paginas, periodos=PERIODOS_JLAS2, resumo_http=400)
    r3 = await fat.run_fatura_sync(db, loja, cliente3, hoje=date(2026, 10, 25), dormir=dormir)
    assert not r3["erros"]
    assert r3["periodos"]["2026-11-01|resumo"]["ok"] is False
    assert "HTTP 400" in r3["periodos"]["2026-11-01|resumo"]["motivo"]
    # qualquer outro status continua sendo erro
    cliente4 = _ClienteFalso(paginas, periodos=PERIODOS_JLAS2, resumo_http=500)
    r4 = await fat.run_fatura_sync(db, loja, cliente4, hoje=date(2026, 10, 25), dormir=dormir)
    assert r4["erros"] and r4["erros"][0]["tipo"] == "resumo"


async def test_job_da_fatura_tenta_de_novo_quando_a_trava_da_loja_esta_ocupada(monkeypatch):
    """16/10 (revisão): fatura e extrato usam a mesma trava por loja; no mesmo minuto a
    fatura era pulada e só voltava no dia seguinte. Agora o job retenta em 3 min."""
    from arq import Retry

    from app import worker
    from app.services import conciliacao_jobs as jobs

    chamadas: list[tuple[bool, bool]] = []

    async def _travada(integration_id, *, fatura, extrato, recalculo):
        chamadas.append((fatura, extrato))
        return {"skipped": "rodada_em_andamento", "integration_id": str(integration_id)}

    monkeypatch.setattr(jobs, "sincronizar_loja", _travada)
    uid = str(uuid4())
    with pytest.raises(Retry) as exc:
        await worker.conciliacao_sincronizar_loja({"job_try": 1}, uid, True, False, True)
    assert exc.value.defer_score == 3 * 60 * 1000
    with pytest.raises(Retry):
        await worker.conciliacao_sincronizar_loja({"job_try": 2}, uid, True, False, True)
    # 3ª tentativa: desiste sem estourar
    r = await worker.conciliacao_sincronizar_loja({"job_try": 3}, uid, True, False, True)
    assert r["skipped"] == "rodada_em_andamento"
    # só extrato: o tick repete a cada 10 min, não retenta
    r = await worker.conciliacao_sincronizar_loja({"job_try": 1}, uid, False, True, True)
    assert r["skipped"] == "rodada_em_andamento"
    assert chamadas == [(True, False)] * 3 + [(False, True)]


# --- recálculo ---------------------------------------------------------------


def _fin(
    integration_id,
    numeroloja: str,
    *,
    gross="880.98",
    fee="92.36",
    freight="62.33",
    net="610.65",
    refund=None,
    status="posted",
    raw=None,
):
    return MarketplaceOrderFinancial(
        platform=IntegrationPlatform.ML,
        integration_id=integration_id,
        external_order_id=numeroloja,
        pedido_bling=None,
        status=status,
        gross_amount=Decimal(gross),
        fee_amount=Decimal(fee),
        freight_amount=Decimal(freight),
        net_amount=Decimal(net),
        refund_amount=Decimal(refund) if refund else None,
        raw=raw or {},
    )


_CONTADOR = [0]


def _mov(
    loja,
    tipo,
    data,
    *,
    credito="0",
    debito="0",
    pedido_mkt=None,
    pedido_bling=None,
    origem="mp_extrato",
    frete=None,
    parcelamento=None,
    tarifa=None,
    sub=None,
    pagamento=None,
):
    _CONTADOR[0] += 1
    return ConciliacaoMovimento(
        integration_id=loja.integration_id,
        platform=loja.platform,
        origem=origem,
        id_externo=f"m{_CONTADOR[0]}",
        data=data,
        tipo=tipo,
        descricao=tipo,
        sub_tipo=sub,
        pagamento_id=pagamento,
        pedido_marketplace=pedido_mkt,
        pedido_bling=pedido_bling,
        credito=Decimal(credito),
        debito=Decimal(debito),
        frete=Decimal(frete) if frete is not None else None,
        parcelamento=Decimal(parcelamento) if parcelamento is not None else None,
        tarifa=Decimal(tarifa) if tarifa is not None else None,
        raw={},
    )


async def test_recalcular_loja_classifica_as_situacoes(db, make_user):
    loja, integ = await _loja(db, make_user)
    agora = datetime(2026, 10, 15, 12, tzinfo=UTC)
    d = lambda dia, h=10: datetime(2026, 10, dia, h, tzinfo=UTC)  # noqa: E731
    db.add_all(
        [
            # bateu: 610,65 previsto, 610,65 liberado
            _pedido_bling("301102", "2000018405611066", d(1), "880.98", 500.0),
            # recebido a menos: frete cobrado 63,40 × previsto 35,65
            _pedido_bling("300991", "2000018600988674", d(2), "349.90", 150.0),
            # aguardando (sem liberação, previsão à frente)
            _pedido_bling("299012", "2000018999", d(3), "129.90", 62.0),
            # estornado depois: liberou 361,38 e saiu mediação 459,00
            _pedido_bling("299520", "2000018737867860", d(4), "459.00", 210.0),
            # Bling diferente: dinheiro bate, mas o Bling diz 1.299 e a venda 1.199
            _pedido_bling("299377", "2000018888", d(5), "1299.00", 690.0),
            # anterior ao início: não entra (setembro)
            _pedido_bling(
                "290000", "2000017000", datetime(2026, 9, 20, tzinfo=UTC), "100.00", 50.0
            ),
        ]
    )
    db.add_all(
        [
            _fin(integ.id, "2000018405611066"),
            _fin(
                integ.id,
                "2000018600988674",
                gross="349.90",
                fee="46.13",
                freight="35.65",
                net="268.12",
            ),
            _fin(
                integ.id,
                "2000018999",
                gross="129.90",
                fee="17.14",
                freight="11.54",
                net="101.22",
                status="estimated",
                raw={
                    "billing": {
                        "results": [
                            {"payment_info": [{"money_release_date": "2026-10-25T10:00:00"}]}
                        ]
                    }
                },
            ),
            _fin(
                integ.id,
                "2000018737867860",
                gross="459.00",
                fee="60.59",
                freight="37.03",
                net="361.38",
            ),
            _fin(integ.id, "2000018888", gross="1199.00", fee="158.27", freight="0", net="1040.73"),
        ]
    )
    db.add_all(
        [
            _mov(
                loja,
                "venda_liberada",
                d(10),
                credito="610.65",
                pedido_mkt="2000018405611066",
                frete="-62.33",
                tarifa="-92.36",
                parcelamento="-115.64",
            ),
            _mov(
                loja,
                "venda_liberada",
                d(11),
                credito="240.37",
                pedido_mkt="2000018600988674",
                frete="-63.40",
                tarifa="-46.13",
            ),
            _mov(
                loja, "reserva_disputa", d(11, 11), debito="240.37", pedido_mkt="2000018600988674"
            ),
            _mov(
                loja,
                "venda_liberada",
                d(8),
                credito="361.38",
                pedido_mkt="2000018737867860",
                frete="-37.03",
                tarifa="-60.59",
            ),
            _mov(loja, "mediacao", d(12), debito="459.00", pedido_mkt="2000018737867860"),
            _mov(loja, "estorno", d(12, 11), credito="97.62", pedido_mkt="2000018737867860"),
            # 10/11 (307414): tarifa devolvida antes de liberar não tira do aguardando
            _mov(
                loja,
                "estorno",
                d(13, 9),
                credito="2.50",
                pedido_mkt="2000018999",
                tarifa="1.10",
                parcelamento="1.40",
            ),
            _mov(
                loja,
                "venda_liberada",
                d(9),
                credito="1040.73",
                pedido_mkt="2000018888",
                tarifa="-158.27",
            ),
            _mov(
                loja,
                "fatura_frete",
                d(2),
                debito="63.40",
                pedido_mkt="2000018600988674",
                origem="ml_fatura",
                sub="CDSB",
            ),
            # pedido de setembro: linha sem pedido_bling vira "anterior ao início"
            _mov(
                loja,
                "mediacao",
                d(13),
                debito="100.00",
                pedido_mkt="2000017000",
                pedido_bling="290000",
            ),
        ]
    )
    # reembolso ao cliente é gravado negativo (sinal da Margem); aqui vira 20,00 que SAIU
    db.add(Refund(pedido_bling="299377", conta="jlas2", tipo="Cliente", reembolso=-20.0))
    await db.commit()

    r = await calc.recalcular_loja(db, loja, agora=agora)
    await db.commit()
    assert r["pedidos"] == 5
    pedidos = {
        p.pedido_bling: p
        for p in (await db.execute(__import__("sqlalchemy").select(ConciliacaoPedido))).scalars()
    }
    assert set(pedidos) == {"301102", "300991", "299012", "299520", "299377"}

    bateu = pedidos["301102"]
    assert bateu.situacao == "bateu" and bateu.etapa == "conciliado" and bateu.bateu_em == agora
    assert bateu.recebido == Decimal("610.65") and bateu.liberado_em == d(10)
    assert (
        bateu.custo == Decimal("500.00")
        and bateu.sobrou == Decimal("110.65")
        and bateu.margem == Decimal("0.2213")
    )

    menos = pedidos["300991"]
    assert menos.situacao == "recebido_a_menos" and menos.etapa == "pendencia"
    assert menos.dif_previsto_recebido == Decimal("-27.75")
    assert "frete cobrado 63.40 × previsto 35.65" in (menos.motivo or "")
    assert menos.fatura_frete == Decimal("63.40")
    assert menos.recebido == Decimal("240.37")  # a reserva não conta como saída

    esperando = pedidos["299012"]
    assert esperando.situacao == "aguardando" and esperando.etapa == "aguardando"
    assert esperando.previsao_liberacao is not None and "libera em 25/10" in esperando.motivo
    assert esperando.sobrou is None and esperando.margem is None  # só com dinheiro que entrou
    assert "o ML já devolveu 2.50 de tarifa" in esperando.motivo
    assert esperando.recebido == Decimal("2.50") and esperando.dif_previsto_recebido is None

    estornado = pedidos["299520"]
    assert estornado.situacao == "estornado_depois" and estornado.etapa == "pendencia"
    assert estornado.recebido == Decimal("0.00") and estornado.saidas_depois == Decimal("459.00")
    assert estornado.sobrou == Decimal("-210.00")

    bling = pedidos["299377"]
    # Bling diferente da venda não é mais situação (15/10): fica só gravado
    assert bling.situacao == "bateu" and bling.dif_bling_venda == Decimal("100.00")
    assert bling.reembolso == Decimal("20.00") and bling.sobrou == Decimal("330.73")

    antigo = (
        await db.execute(
            __import__("sqlalchemy")
            .select(ConciliacaoMovimento)
            .where(ConciliacaoMovimento.pedido_bling == "290000")
        )
    ).scalar_one()
    assert antigo.classificacao == "anterior_ao_inicio"


def test_etapa_finaliza_sozinha_em_7_dias_e_reabre_com_movimento_novo():
    agora = datetime(2026, 10, 15, 12, tzinfo=UTC)
    # bateu há 8 dias, nada depois → finaliza sozinho
    atual = ConciliacaoPedido(
        etapa="conciliado", bateu_em=agora - timedelta(days=8), etapa_em=agora - timedelta(days=8)
    )
    e = calc.etapa_do_pedido(
        agora=agora, atual=atual, situacao="bateu", ultimo_movimento_em=agora - timedelta(days=8)
    )
    assert e["etapa"] == "finalizado" and e["etapa_por"] == "robô" and "7 dias" in e["etapa_motivo"]
    # bateu há 3 dias → continua conciliado
    atual = ConciliacaoPedido(
        etapa="conciliado", bateu_em=agora - timedelta(days=3), etapa_em=agora - timedelta(days=3)
    )
    assert (
        calc.etapa_do_pedido(agora=agora, atual=atual, situacao="bateu", ultimo_movimento_em=None)[
            "etapa"
        ]
        == "conciliado"
    )
    # finalizado e chegou movimento depois → reaberto
    atual = ConciliacaoPedido(
        etapa="finalizado", bateu_em=agora - timedelta(days=20), etapa_em=agora - timedelta(days=10)
    )
    e = calc.etapa_do_pedido(
        agora=agora,
        atual=atual,
        situacao="estornado_depois",
        ultimo_movimento_em=agora - timedelta(days=1),
    )
    assert e["etapa"] == "reaberto" and "movimento novo" in e["etapa_motivo"]
    # finalizado sem novidade fica finalizado mesmo que a situação mude de nome
    atual = ConciliacaoPedido(
        etapa="finalizado", bateu_em=agora - timedelta(days=20), etapa_em=agora - timedelta(days=10)
    )
    assert (
        calc.etapa_do_pedido(
            agora=agora,
            atual=atual,
            situacao="bateu",
            ultimo_movimento_em=agora - timedelta(days=15),
        )["etapa"]
        == "finalizado"
    )
    # pendência com reaberto continua reaberto até bater
    atual = ConciliacaoPedido(
        etapa="reaberto", bateu_em=agora - timedelta(days=20), etapa_em=agora - timedelta(days=1)
    )
    assert (
        calc.etapa_do_pedido(
            agora=agora, atual=atual, situacao="recebido_a_menos", ultimo_movimento_em=agora
        )["etapa"]
        == "reaberto"
    )
    # novo pedido aguardando
    assert (
        calc.etapa_do_pedido(
            agora=agora, atual=None, situacao="aguardando", ultimo_movimento_em=None
        )["etapa"]
        == "aguardando"
    )


# --- status ------------------------------------------------------------------


async def test_recalcular_loja_herda_o_pedido_da_irma_e_classifica_reserva_solta(db, make_user):
    loja, _integ = await _loja(db, make_user)
    agora = datetime(2026, 10, 15, 12, tzinfo=UTC)
    d = lambda dia, h=10: datetime(2026, 10, dia, h, tzinfo=UTC)  # noqa: E731
    db.add(_pedido_bling("301200", "2000018400000001", d(2), "100.00", 40.0))
    # a venda liberada veio com ORDER_ID; a reserva do mesmo pagamento veio sem (relatório
    # antigo) — herda o pedido pela irmã
    db.add_all(
        [
            _mov(
                loja,
                "venda_liberada",
                d(5),
                credito="80",
                pedido_mkt="2000018400000001",
                pagamento="P1",
            ),
            _mov(loja, "reserva_disputa", d(6), debito="80", pagamento="P1"),
            _mov(loja, "reserva_disputa", d(6, 11), credito="80", pagamento="P1"),
            # reserva de uma venda que não existe no Bling: vai e volta, soma zero → "reserva"
            _mov(
                loja,
                "reserva_estorno",
                d(7),
                debito="50",
                pedido_mkt="2000018499999999",
                pagamento="P9",
            ),
            _mov(
                loja,
                "reserva_estorno",
                d(7, 11),
                credito="50",
                pedido_mkt="2000018499999999",
                pagamento="P9",
            ),
            # estorno de verdade sem pedido: continua sem dono (saiu dinheiro)
            _mov(
                loja,
                "estorno",
                d(7, 12),
                debito="50",
                pedido_mkt="2000018499999999",
                pagamento="P9",
            ),
        ]
    )
    await db.commit()
    r = await calc.recalcular_loja(db, loja, agora=agora)
    assert r["irma_do_pagamento"] == 2 and r["reserva_sem_pedido"] == 2
    movs = (await db.execute(__import__("sqlalchemy").select(ConciliacaoMovimento))).scalars().all()
    por_pag = {}
    for m in movs:
        por_pag.setdefault(m.pagamento_id, []).append(m)
    assert all(m.pedido_bling == "301200" for m in por_pag["P1"])
    p9 = {m.tipo: m for m in por_pag["P9"] if m.tipo != "estorno"}
    assert all(m.classificacao == "reserva" and m.pedido_bling is None for m in p9.values())
    estorno = next(m for m in por_pag["P9"] if m.tipo == "estorno")
    assert estorno.classificacao is None and estorno.pedido_bling is None
    # o pedido do Bling aparece depois: a ligação desfaz a classificação do robô
    db.add(_pedido_bling("301201", "2000018499999999", d(3), "50.00", 20.0))
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=agora)
    movs = (await db.execute(__import__("sqlalchemy").select(ConciliacaoMovimento))).scalars().all()
    for m in movs:
        if m.pagamento_id == "P9":
            assert m.pedido_bling == "301201" and m.classificacao is None


async def test_saldo_anterior_resolve_o_empate_do_ultimo_segundo(db, make_user):
    """kia (ml) 10/10: +7,04 / −7,04 / +7,04 no mesmo segundo; o saldo depois do grupo é o
    de antes + a soma, não o da linha que a cadeia escolher por último."""
    from app.routers.conciliacao import _saldo_anterior

    loja, _integ = await _loja(db, make_user)
    d = lambda dia, h, mi=0, s=0: datetime(2026, 10, dia, h, mi, s, tzinfo=UTC)  # noqa: E731
    antes = _mov(loja, "venda_liberada", d(10, 12), credito="100")
    antes.saldo_apos = Decimal("-7.04")
    a = _mov(loja, "venda_liberada", d(10, 13, 45, 48), credito="7.04")
    a.saldo_apos = Decimal("0")
    b = _mov(loja, "reserva_disputa", d(10, 13, 45, 48), debito="7.04")
    b.saldo_apos = Decimal("-7.04")
    c = _mov(loja, "reserva_disputa", d(10, 13, 45, 48), credito="7.04")
    c.saldo_apos = Decimal("0")
    db.add_all([antes, a, b, c])
    await db.commit()
    assert await _saldo_anterior(db, loja, date(2026, 10, 11)) == Decimal("0")


async def test_saldo_anterior_nao_conta_duas_vezes_a_fatura_paga_com_o_segurado(db, make_user):
    """28/10 (kia (ml) 27/10, "saldo inicial −362,32"): 16/10 terminou com venda,
    segurado pra dívida e fatura no mesmo segundo — o saldo continuou 0, mas a soma das
    linhas depois da âncora contava o débito da fatura inteiro. O dia seguinte começava
    devendo 362,32 e o dia 27 (venda 302141 pagando a fatura, tudo certo) não fechava."""
    from app.routers.conciliacao import _movimentos_do_dia, _saldo_anterior, _totais_do_dia

    loja, _integ = await _loja(db, make_user)
    hora = lambda dia, h, mi, s: datetime(2026, 10, dia, h, mi, s, tzinfo=UTC)  # noqa: E731
    ancora = _mov(loja, "cobranca_divida", hora(16, 18, 21, 36), credito="200")
    ancora.saldo_apos = Decimal("0")
    venda = _mov(loja, "venda_liberada", hora(16, 21, 52, 18), credito="362.32")
    venda.saldo_apos = Decimal("362.32")
    segurado = _mov(loja, "cobranca_divida", hora(16, 21, 52, 18), debito="362.32")
    segurado.saldo_apos = Decimal("0")
    fatura = _mov(loja, "fatura_cobrada", hora(16, 21, 52, 18), debito="362.32")
    fatura.saldo_apos = Decimal("0")
    # 27/10 15:58:07: a venda 302141 libera e paga a fatura seguinte
    venda27 = _mov(loja, "venda_liberada", hora(27, 18, 58, 7), credito="362.32")
    venda27.saldo_apos = Decimal("362.32")
    fatura27 = _mov(loja, "fatura_cobrada", hora(27, 18, 58, 7), debito="362.32")
    fatura27.saldo_apos = Decimal("0")
    db.add_all([ancora, venda, segurado, fatura, venda27, fatura27])
    await db.commit()
    saldo_ant = await _saldo_anterior(db, loja, date(2026, 10, 27))
    assert saldo_ant == Decimal("0")
    t = _totais_do_dia(await _movimentos_do_dia(db, loja, date(2026, 10, 27), saldo_ant), saldo_ant)
    assert t["saldo_inicial"] == 0.0 and t["diferenca"] == 0.0
    # fatura paga do disponível (sem segurado no grupo): soma simples, como antes
    await db.delete(segurado)
    await db.commit()
    assert await _saldo_anterior(db, loja, date(2026, 10, 27)) == Decimal(
        "0"
    )  # 0 + 362,32 − 362,32


async def test_saldo_anterior_segue_o_relatorio_depois_de_salto_sem_linha(db, make_user):
    """16/11 (barbosa (ml), 14/11 "saldo não bate +764,64" sem linha errada): a fatura de
    12/11 deixou o saldo do MP em −764,64; o MP cobriu o negativo com o segurado sem
    linha, e o 13/11 já começa em 0. Toda linha depois vem em par no mesmo segundo
    (venda + segurado), a âncora ficava na fatura de 12/11 e o −764,64 ia pra todo dia
    seguinte. O salto aparece só no dia dele (13/11)."""
    from app.routers.conciliacao import _movimentos_do_dia, _saldo_anterior, _totais_do_dia

    loja, _integ = await _loja(db, make_user)
    h = lambda dia, hh, mi, s: datetime(2026, 11, dia, hh, mi, s, tzinfo=UTC)  # noqa: E731

    def linha(tipo, quando, saldo, *, credito="0", debito="0"):
        m = _mov(loja, tipo, quando, credito=credito, debito=debito)
        m.saldo_apos = Decimal(saldo)
        return m

    db.add_all(
        [
            # 12/11: venda + segurado, a fatura leva o saldo a −764,64, mais dois pares
            linha("venda_liberada", h(12, 13, 33, 15), "1322.12", credito="1322.12"),
            linha("cobranca_divida", h(12, 13, 33, 15), "397.84", debito="924.28"),
            linha("fatura_cobrada", h(12, 13, 34, 18), "-764.64", debito="1162.48"),
            linha("venda_liberada", h(12, 17, 11, 23), "82.53", credito="847.17"),
            linha("cobranca_divida", h(12, 17, 11, 23), "-764.64", debito="847.17"),
            linha("venda_liberada", h(12, 17, 36, 31), "0", credito="764.64"),
            linha("cobranca_divida", h(12, 17, 36, 31), "-764.64", debito="764.64"),
            # 13/11: o saldo já começa em 0 (o MP cobriu o negativo sem linha)
            linha("cobranca_divida", h(13, 12, 43, 22), "0", debito="1073.23"),
            linha("venda_liberada", h(13, 12, 43, 22), "1073.23", credito="1073.23"),
            linha("venda_liberada", h(13, 16, 12, 10), "1697.55", credito="1697.55"),
            linha("cobranca_divida", h(13, 16, 12, 10), "0", debito="1697.55"),
            # 14/11: mais um par, tudo certo
            linha("venda_liberada", h(14, 13, 30, 5), "1073.23", credito="1073.23"),
            linha("cobranca_divida", h(14, 13, 30, 5), "0", debito="1073.23"),
        ]
    )
    await db.commit()

    async def totais(dia):
        ant = await _saldo_anterior(db, loja, dia)
        return ant, _totais_do_dia(await _movimentos_do_dia(db, loja, dia, ant), ant)

    ant13, t13 = await totais(date(2026, 11, 13))
    assert ant13 == Decimal("-764.64")
    assert t13["diferenca"] == 764.64  # o salto aparece no dia dele
    ant14, t14 = await totais(date(2026, 11, 14))
    assert ant14 == Decimal("0")
    assert t14["saldo_inicial"] == 0.0 and t14["diferenca"] == 0.0  # e não se repete


async def test_status_lista_a_loja_ligada(db, make_user, auth_as, client):
    loja, _integ = await _loja(db, make_user)
    db.add(_mov(loja, "saque", datetime(2026, 10, 1, tzinfo=UTC), debito="9147.00"))
    await db.commit()
    auth_as(await make_user(permissions={"margem": {"view": True}}))
    r = await client.get("/api/conciliacao/status")
    assert r.status_code == 200, r.text
    lojas = r.json()["lojas"]
    assert lojas[0]["conta"] == "jlas2" and lojas[0]["inicio"] == "2026-10-01"
    assert lojas[0]["movimentos"] == [
        {"origem": "mp_extrato", "tipo": "saque", "linhas": 1, "credito": "0", "debito": "9147.00"}
    ]


async def test_ler_pagina_espera_um_minuto_no_429_e_tenta_de_novo():
    class _Cliente429(_ClienteFalso):
        def __init__(self):
            super().__init__({("2026-10-01", "CHARGE", 0): {"results": [], "last_id": 0}})
            self.vezes = 0

        async def _request(self, method, path, *, params=None, json=None):
            self.vezes += 1
            if self.vezes <= 2:
                return Response(429, json={"message": "Rate limit exceeded: 5 requests per minute"})
            return await super()._request(method, path, params=params, json=json)

    esperas: list[float] = []

    async def dormir(s: float) -> None:
        esperas.append(s)

    cliente = _Cliente429()
    pagina = await fat.ler_pagina(cliente, "2026-10-01", "CHARGE", 0, dormir=dormir)
    assert pagina == {"results": [], "last_id": 0}
    assert esperas == [fat.ESPERA_429, fat.ESPERA_429] and cliente.vezes == 3


# --- painel (2b): lista, Raio-X, marcações e Excel ---------------------------


async def _pedido_conciliado(loja, **kw) -> ConciliacaoPedido:
    base: dict = {}
    base.update(
        integration_id=loja.integration_id,
        platform=loja.platform,
        pedido_bling="301102",
        numeroloja="2000018405611066",
        conta="jlas2",
        data_pedido=datetime(2026, 10, 1, 12, tzinfo=UTC),
        bling_total=Decimal("880.98"),
        bling_valorbase=Decimal("880.98"),
        bling_custofrete=Decimal("62.33"),
        bling_taxacomissao=Decimal("92.36"),
        venda_valor=Decimal("880.98"),
        venda_tarifa=Decimal("92.36"),
        venda_frete=Decimal("62.33"),
        venda_liquido=Decimal("610.65"),
        venda_status="posted",
        liberado_em=datetime(2026, 10, 10, 9, tzinfo=UTC),
        liberado_valor=Decimal("610.65"),
        recebido=Decimal("610.65"),
        custo=Decimal("500.00"),
        reembolso=Decimal("0.00"),
        sobrou=Decimal("110.65"),
        margem=Decimal("0.2213"),
        dif_previsto_recebido=Decimal("0.00"),
        situacao="bateu",
        etapa="conciliado",
        bateu_em=datetime(2026, 10, 10, 9, tzinfo=UTC),
    )
    base.update(kw)
    return ConciliacaoPedido(**base)


async def test_painel_lista_pedidos_com_totais_e_filtros(db, make_user, auth_as, client):
    loja, _integ = await _loja(db, make_user)
    db.add_all(
        [
            await _pedido_conciliado(loja),
            await _pedido_conciliado(
                loja,
                pedido_bling="300991",
                numeroloja="2000018600988674",
                data_pedido=datetime(2026, 10, 2, 12, tzinfo=UTC),
                venda_liquido=Decimal("268.12"),
                recebido=Decimal("240.37"),
                liberado_valor=Decimal("240.37"),
                custo=Decimal("150.00"),
                sobrou=Decimal("90.37"),
                dif_previsto_recebido=Decimal("-27.75"),
                situacao="recebido_a_menos",
                etapa="pendencia",
                motivo="frete cobrado 63.40 × previsto 35.65",
            ),
            await _pedido_conciliado(
                loja,
                pedido_bling="299012",
                numeroloja="2000018999",
                data_pedido=datetime(2026, 10, 3, 12, tzinfo=UTC),
                liberado_em=None,
                liberado_valor=None,
                recebido=None,
                sobrou=Decimal("39.22"),
                custo=Decimal("62.00"),
                dif_previsto_recebido=None,
                situacao="aguardando",
                etapa="aguardando",
                bateu_em=None,
            ),
        ]
    )
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))

    r = await client.get("/api/conciliacao/pedidos", params={"loja": "jlas2"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["total"] == 3 and [i["pedido_bling"] for i in corpo["itens"]] == [
        "299012",
        "300991",
        "301102",
    ]
    assert (
        corpo["itens"][2]["situacao_label"] == "Bateu"
        and corpo["itens"][2]["etapa_label"] == "conciliado"
    )
    resumo = corpo["resumo"]
    assert resumo["pedidos"] == 3 and resumo["liberados"] == 2
    assert resumo["recebido"] == 851.02 and resumo["sobrou"] == 240.24
    assert resumo["por_situacao"] == {"bateu": 1, "recebido_a_menos": 1, "aguardando": 1}

    r2 = await client.get(
        "/api/conciliacao/pedidos", params={"loja": "jlas2", "situacao": "recebido_a_menos,bateu"}
    )
    assert r2.json()["total"] == 2
    r3 = await client.get("/api/conciliacao/pedidos", params={"loja": "jlas2", "q": "2000018999"})
    assert [i["pedido_bling"] for i in r3.json()["itens"]] == ["299012"]
    r4 = await client.get(
        "/api/conciliacao/pedidos",
        params={"loja": "jlas2", "data": "liberacao", "de": "2026-10-10", "ate": "2026-10-10"},
    )
    assert r4.json()["total"] == 2
    r5 = await client.get("/api/conciliacao/lojas")
    assert r5.json()["lojas"][0]["conta"] == "jlas2"


async def test_painel_raio_x_junta_as_quatro_versoes_e_os_movimentos(
    db, make_user, auth_as, client
):
    loja, _integ = await _loja(db, make_user)
    db.add(await _pedido_conciliado(loja))
    db.add_all(
        [
            _mov(
                loja,
                "venda_liberada",
                datetime(2026, 10, 10, 9, tzinfo=UTC),
                credito="610.65",
                pedido_mkt="2000018405611066",
                pedido_bling="301102",
                frete="-62.33",
                tarifa="-92.36",
                parcelamento="-115.64",
            ),
            _mov(
                loja,
                "fatura_tarifa_venda",
                datetime(2026, 10, 2, 1, tzinfo=UTC),
                debito="82.77",
                pedido_mkt="2000018405611066",
                origem="ml_fatura",
                sub="CVVML",
            ),
        ]
    )
    await db.commit()
    auth_as(await make_user(permissions={"margem": {"view": True}}))
    r = await client.get("/api/conciliacao/pedidos/301102", params={"loja": "jlas2"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["pedido"]["pedido_bling"] == "301102"
    assert corpo["versoes"]["extrato"] == {
        "valor": None,
        "tarifa": 92.36,
        "parcelamento": 115.64,
        # 19/10: a tarifa do ML inclui a taxa de parcelamento; sem bruto no teste não há
        # como medir "outros descontos"
        "tarifa_total": 208.0,
        "outros_descontos": None,
        "frete": 62.33,
        "cupom": None,
        "liquido": 610.65,
        "saidas_depois": None,
        "recebido": 610.65,
        # 15/10: frete do comprador (bruto − valor da venda; sem bruto no teste = None)
        "frete_comprador": None,
        "juros_comprador": None,
        "produtos": None,
        "frete_liquido": 62.33,
    }
    assert corpo["versoes"]["bling"]["liquido"] == 726.29
    # Previsto × Real × Dif.: o líquido bate (610,65 dos dois lados) e a linha de
    # frete compara o frete inteiro (sem frete do comprador no teste = o próprio frete)
    comp = {x["chave"]: x for x in corpo["comparativo"]["linhas"]}
    assert comp["liquido"] == {
        "chave": "liquido",
        "rotulo": "= Líquido",
        "previsto": 610.65,
        "real": 610.65,
        "dif": 0.0,
        "estilo": "bold",
    }
    assert comp["frete"]["previsto"] == 62.33 and comp["frete"]["real"] == 62.33
    assert "frete_comprador" not in comp and corpo["comparativo"]["comparar"] is True
    assert corpo["pedido"]["venda_extras"] == 115.64
    assert [m["origem"] for m in corpo["movimentos"]] == ["ml_fatura", "mp_extrato"]
    assert (
        client
        and (await client.get("/api/conciliacao/pedidos/999", params={"loja": "jlas2"})).status_code
        == 404
    )


async def test_painel_marca_conferido_finaliza_e_exige_motivo_na_pendencia(
    db, make_user, auth_as, client
):
    loja, _integ = await _loja(db, make_user)
    db.add(await _pedido_conciliado(loja))
    db.add(
        await _pedido_conciliado(
            loja,
            pedido_bling="300991",
            numeroloja="2000018600988674",
            situacao="recebido_a_menos",
            etapa="pendencia",
        )
    )
    await db.commit()
    quem = await make_user(permissions={"conciliacao": {"view": True, "edit": True}})
    auth_as(quem)
    r = await client.patch(
        "/api/conciliacao/pedidos/301102",
        json={"loja": "jlas2", "conferido": True, "observacao": " ok "},
    )
    assert r.status_code == 200, r.text
    p = r.json()["pedido"]
    assert p["conferido"] is True and p["conferido_por"] == "—" and p["observacao"] == "ok"
    # pendência sem motivo não finaliza
    r2 = await client.patch(
        "/api/conciliacao/pedidos/300991", json={"loja": "jlas2", "etapa": "finalizado"}
    )
    assert r2.status_code == 422 and r2.json()["detail"]["code"] == "motivo_obrigatorio"
    r3 = await client.patch(
        "/api/conciliacao/pedidos/300991",
        json={"loja": "jlas2", "etapa": "finalizado", "etapa_motivo": "frete a mais, chamado 4471"},
    )
    assert (
        r3.json()["pedido"]["etapa"] == "finalizado"
        and r3.json()["pedido"]["etapa_por"] == "—"
    )
    # quem só vê não marca
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r4 = await client.patch(
        "/api/conciliacao/pedidos/301102", json={"loja": "jlas2", "conferido": False}
    )
    assert r4.status_code == 403


async def test_painel_exporta_excel(db, make_user, auth_as, client):
    loja, _integ = await _loja(db, make_user)
    # 16/10, revisão: observação que parece fórmula e com caractere de controle
    db.add(await _pedido_conciliado(loja, observacao='=HYPERLINK("http://x")\x07 conferir'))
    # 17/12 (M-1069): pedido sem nº na plataforma (balcão) sai com o nº que já tem
    db.add(
        await _pedido_conciliado(
            loja,
            pedido_bling="313800",
            numeroloja=None,
            data_pedido=datetime(2026, 9, 30, 12, tzinfo=UTC),
        )
    )
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.post("/api/conciliacao/export.xlsx", params={"loja": "jlas2"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    from io import BytesIO

    from openpyxl import load_workbook

    ws = load_workbook(BytesIO(r.content)).active
    linhas = list(ws.iter_rows(values_only=True))
    assert (
        linhas[0][1] == "Pedido na plataforma"
        and linhas[1][1] == "2000018405611066"
        and linhas[1][linhas[0].index("Liberado em")] == "10/10/2026 06:00"
    )
    # 17/12 (M-1069): sem "Pedido Bling" e sem "Status Bling"; o balcão sai com o nº dele
    assert "Pedido Bling" not in linhas[0] and "Status Bling" not in linhas[0]
    assert linhas[2][1] == "313800"
    assert (
        linhas[0][linhas[0].index("Extras (cupom, parcelamento, outros)")]
        and linhas[1][linhas[0].index("Extras (cupom, parcelamento, outros)")] == 115.64
    )
    # texto vai como texto (nunca fórmula) e sem o caractere de controle
    obs = ws.cell(row=2, column=linhas[0].index("Observação") + 1)
    assert obs.value == '=HYPERLINK("http://x") conferir' and obs.data_type == "s"


async def _loja_extra(db, make_user, conta: str, platform: IntegrationPlatform) -> ConciliacaoLoja:
    dono = await make_user()
    integ = Integration(
        user_id=dono.id,
        platform=platform,
        name=conta,
        status="active",
        credentials=encrypt_json(
            {"access_token": "tok", "refresh_token": "rt", "expires_at": int(time.time()) + 3600}
        ),
    )
    db.add(integ)
    await db.flush()
    loja = ConciliacaoLoja(
        integration_id=integ.id, platform=platform, conta=conta, inicio=date(2026, 10, 1)
    )
    db.add(loja)
    await db.commit()
    return loja


async def test_painel_lista_todas_as_lojas_da_plataforma(db, make_user, auth_as, client):
    """19/10 (Vinicius): "quero selecionar e verificar todas as lojas" — `loja=todas` +
    `plataforma` lista os pedidos de todas as lojas da aba de uma vez (a loja de outra
    plataforma fica fora); sem `plataforma` é todas mesmo; o Excel sai como "todas-ml"."""
    loja, _integ = await _loja(db, make_user)
    outra = await _loja_extra(db, make_user, "kia (ml)", IntegrationPlatform.ML)
    shopee = await _loja_extra(db, make_user, "Jlas", IntegrationPlatform.SHOPEE)
    db.add_all(
        [
            await _pedido_conciliado(loja),
            await _pedido_conciliado(
                outra,
                pedido_bling="300500",
                numeroloja="2000018600500",
                conta="kia (ml)",
                data_pedido=datetime(2026, 10, 5, 12, tzinfo=UTC),
            ),
            await _pedido_conciliado(
                shopee,
                pedido_bling="300600",
                numeroloja="2510050ABC",
                conta="Jlas",
                data_pedido=datetime(2026, 10, 6, 12, tzinfo=UTC),
            ),
        ]
    )
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))

    r = await client.get("/api/conciliacao/pedidos", params={"loja": "todas", "plataforma": "ml"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert [(i["pedido_bling"], i["conta"]) for i in corpo["itens"]] == [
        ("300500", "kia (ml)"),
        ("301102", "jlas2"),
    ]
    assert corpo["lojas"] == ["jlas2", "kia (ml)"] and corpo["loja"] == "todas (ml, 2 contas)"
    assert corpo["resumo"]["pedidos"] == 2
    # sem plataforma: todas mesmo (a Shopee entra)
    r2 = await client.get("/api/conciliacao/pedidos", params={"loja": "todas"})
    assert r2.json()["total"] == 3 and len(r2.json()["lojas"]) == 3
    # plataforma sem loja ligada
    r3 = await client.get(
        "/api/conciliacao/pedidos", params={"loja": "todas", "plataforma": "amazon"}
    )
    assert r3.status_code == 404 and r3.json()["detail"]["code"] == "nenhuma_loja_ligada"
    # uma loja só continua como era
    r4 = await client.get("/api/conciliacao/pedidos", params={"loja": "jlas2"})
    assert r4.json()["lojas"] == ["jlas2"] and r4.json()["loja"] == "jlas2"
    # Excel de todas: uma linha por pedido, com a coluna Loja dizendo de quem é
    r5 = await client.post(
        "/api/conciliacao/export.xlsx", params={"loja": "todas", "plataforma": "ml"}
    )
    assert r5.status_code == 200 and "conciliacao_todas-ml_" in r5.headers["content-disposition"]
    from io import BytesIO

    from openpyxl import load_workbook

    ws = load_workbook(BytesIO(r5.content)).active
    linhas = list(ws.iter_rows(values_only=True))
    col = linhas[0].index("Conta")
    assert sorted(linha[col] for linha in linhas[1:]) == ["jlas2", "kia (ml)"]


# --- Extrato do dia (2c) ---------------------------------------------------------


def _d13(h: int, mi: int = 0) -> datetime:
    # 13/10/2026 em BRT (UTC-3) = +3h em UTC
    return datetime(2026, 10, 13, h + 3, mi, tzinfo=UTC)


async def _dia_de_exemplo(db, loja) -> dict[str, ConciliacaoMovimento]:
    movs = {
        "reserva": _mov(loja, "reserva_saque", _d13(6, 57), debito="9147.00"),
        "saque": _mov(loja, "saque", _d13(6, 57) + timedelta(seconds=2), debito="9147.00"),
        "venda": _mov(
            loja,
            "venda_liberada",
            _d13(8, 11),
            credito="610.65",
            pedido_mkt="2000018405611066",
            pedido_bling="301102",
            frete="-62.33",
            tarifa="-92.36",
        ),
        "pendente": _mov(loja, "credito", _d13(9, 2), credito="48.00"),
        "mediacao": _mov(
            loja,
            "mediacao",
            _d13(14, 10),
            debito="459.00",
            pedido_mkt="2000018737867860",
            pedido_bling="299520",
        ),
    }
    # saldos encadeados (BALANCE_AMOUNT): 9147.81 → 0.81 → 611.46 → 659.46 → 200.46
    movs["reserva"].saldo_apos = Decimal("0.81")
    movs["saque"].saldo_apos = Decimal(
        "0.81"
    )  # reserva + saque: 9147.81 − 9147 (reserva) ... o saque devolve a reserva
    movs["reserva"].credito = Decimal("9147.00")
    movs["reserva"].debito = Decimal("0.00")
    movs["reserva"].saldo_apos = Decimal("9147.81")
    movs["saque"].saldo_apos = Decimal("0.81")
    movs["venda"].saldo_apos = Decimal("611.46")
    movs["pendente"].saldo_apos = Decimal("659.46")
    movs["mediacao"].saldo_apos = Decimal("200.46")
    movs["saque"].classificacao = "saque"
    movs["reserva"].classificacao = "saque"
    db.add_all(movs.values())
    db.add(await _pedido_conciliado(loja))  # 301102 bateu
    db.add(
        await _pedido_conciliado(
            loja,
            pedido_bling="299520",
            numeroloja="2000018737867860",
            situacao="estornado_depois",
            etapa="pendencia",
            recebido=Decimal("0.00"),
            saidas_depois=Decimal("459.00"),
        )
    )
    await db.commit()
    return movs


async def test_extrato_do_dia_lista_ordena_e_fecha_a_conta(db, make_user, auth_as, client):
    loja, _integ = await _loja(db, make_user)
    await _dia_de_exemplo(db, loja)
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.get("/api/conciliacao/extrato", params={"loja": "jlas2", "dia": "2026-10-13"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["dia"] == "2026-10-13" and corpo["fechado"] is None
    tipos = [m["tipo"] for m in corpo["movimentos"]]
    # empate de horário (reserva e saque às 06:57): a ordem é a que encadeia o saldo
    assert tipos == ["reserva_saque", "saque", "venda_liberada", "credito", "mediacao"]
    assert [m["status"] for m in corpo["movimentos"]] == [
        "classificado",
        "classificado",
        "automatico",
        "pendente",
        "automatico",
    ]
    assert corpo["contagem"] == {
        "automatico": 2,
        "manual": 0,
        "classificado": 2,
        "anterior": 0,
        "pendente": 1,
        "divergente": 0,
    }
    assert corpo["resolvidos"] == 4
    t = corpo["totais"]
    assert t["linhas"] == 5 and t["saldo_inicial"] == 0.81 and t["saldo_informado"] == 200.46
    assert (
        t["creditos"] == 9805.65
        and t["debitos"] == 9606.0
        and t["saldo_final"] == 200.46
        and t["diferenca"] == 0.0
    )
    r2 = await client.get(
        "/api/conciliacao/extrato",
        params={"loja": "jlas2", "dia": "2026-10-13", "mostrar": "pendentes"},
    )
    assert [m["tipo"] for m in r2.json()["movimentos"]] == ["credito"]
    r3 = await client.get(
        "/api/conciliacao/dias", params={"loja": "jlas2", "de": "2026-10-13", "ate": "2026-10-13"}
    )
    assert r3.json()["dias"] == [
        {
            "dia": "2026-10-13",
            "linhas": 5,
            "pendentes": 1,
            "creditos": 9805.65,
            "debitos": 9606.0,
            "fechado_em": None,
            "fechado_por": None,
        }
    ]


async def test_extrato_vincular_classificar_e_fechar_o_dia(db, make_user, auth_as, client):
    loja, _integ = await _loja(db, make_user)
    movs = await _dia_de_exemplo(db, loja)
    db.add(
        _pedido_bling(
            "301500", "2000018600988674", datetime(2026, 10, 2, 12, tzinfo=UTC), "48.00", 20.0
        )
    )
    # os pedidos das linhas do dia existem no Bling da loja (16/10: pedido que saiu da
    # loja vira "fora da loja" e solta as linhas — não é o caso aqui)
    db.add(
        _pedido_bling(
            "301102", "2000018405611066", datetime(2026, 10, 1, 12, tzinfo=UTC), "880.98", 500.0
        )
    )
    db.add(
        _pedido_bling(
            "299520", "2000018737867860", datetime(2026, 9, 28, 12, tzinfo=UTC), "459.00", 210.0
        )
    )
    await db.commit()
    quem = await make_user(permissions={"conciliacao": {"view": True, "edit": True}})
    auth_as(quem)
    pend = movs["pendente"]
    # o dia não fecha com pendência
    r = await client.post("/api/conciliacao/dias/2026-10-13/fechar", params={"loja": "jlas2"})
    assert r.status_code == 409 and r.json()["detail"]["pendentes"] == 1
    # sugestões: mesmo valor (48,00) acha o 301500
    r = await client.get(f"/api/conciliacao/movimentos/{pend.id}/sugestoes")
    assert r.status_code == 200, r.text
    assert [s["pedido_bling"] for s in r.json()["sugestoes"]] == ["301500"]
    assert r.json()["sugestoes"][0]["motivo"] == "mesmo valor"
    # vincula a um pedido que não é da loja → 404
    r = await client.patch(
        f"/api/conciliacao/movimentos/{pend.id}", json={"pedido_bling": "999999"}
    )
    assert r.status_code == 404
    # vincula
    r = await client.patch(
        f"/api/conciliacao/movimentos/{pend.id}", json={"pedido_bling": "301500"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["movimento"]["pedido_bling"] == "301500" and r.json()["status"] == "manual"
    # agora fecha
    r = await client.post("/api/conciliacao/dias/2026-10-13/fechar", params={"loja": "jlas2"})
    assert r.status_code == 200, r.text
    assert r.json()["fechado"]["por"] == "—" and r.json()["totais"]["diferenca"] == 0.0
    r = await client.get("/api/conciliacao/extrato", params={"loja": "jlas2", "dia": "2026-10-13"})
    assert r.json()["fechado"]["por"] == "—"
    # dia fechado não se mexe (15/10): vincular, classificar e desvincular dão 409
    for body in ({"classificacao": "ajuste"}, {"desvincular": True}, {"pedido_bling": "301500"}):
        r = await client.patch(f"/api/conciliacao/movimentos/{pend.id}", json=body)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "dia_fechado", body
        assert r.json()["detail"]["por"] == "—"
    r = await client.post("/api/conciliacao/dias/2026-10-13/reabrir", params={"loja": "jlas2"})
    assert r.status_code == 200
    # desvincular uma linha que o robô casou pelo nº da venda: fica desvinculada (o
    # recálculo não religa o que uma pessoa desfez) até alguém vincular ou classificar
    venda = movs["venda"]
    r = await client.patch(f"/api/conciliacao/movimentos/{venda.id}", json={"desvincular": True})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pendente" and r.json()["movimento"]["pedido_bling"] is None
    r = await client.get("/api/conciliacao/extrato", params={"loja": "jlas2", "dia": "2026-10-13"})
    linha = next(x for x in r.json()["movimentos"] if x["id"] == str(venda.id))
    assert linha["status"] == "pendente" and linha["vinculado_por"] == "—"
    r = await client.patch(
        f"/api/conciliacao/movimentos/{venda.id}", json={"pedido_bling": "301102"}
    )
    assert r.json()["status"] == "manual" and r.json()["movimento"]["pedido_bling"] == "301102"
    # fecha de novo pra seguir o teste como antes
    r = await client.post("/api/conciliacao/dias/2026-10-13/fechar", params={"loja": "jlas2"})
    assert r.status_code == 200, r.text
    r = await client.post("/api/conciliacao/dias/2026-10-13/reabrir", params={"loja": "jlas2"})
    assert r.status_code == 200
    # classifica (vira sem pedido) e desvincula
    r = await client.patch(
        f"/api/conciliacao/movimentos/{pend.id}", json={"classificacao": "ajuste"}
    )
    assert (
        r.json()["movimento"]["pedido_bling"] is None
        and r.json()["movimento"]["classificacao"] == "ajuste"
    )
    r = await client.patch(
        f"/api/conciliacao/movimentos/{pend.id}", json={"classificacao": "nao_existe"}
    )
    assert r.status_code == 422
    r = await client.patch(f"/api/conciliacao/movimentos/{pend.id}", json={"desvincular": True})
    assert r.json()["status"] == "pendente"
    # reabrir um dia já aberto não quebra
    r = await client.post("/api/conciliacao/dias/2026-10-13/reabrir", params={"loja": "jlas2"})
    assert r.status_code == 200 and r.json()["fechado"] is None
    # quem só vê não mexe
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.patch(
        f"/api/conciliacao/movimentos/{pend.id}", json={"classificacao": "ajuste"}
    )
    assert r.status_code == 403


async def test_vincular_pelo_numero_da_plataforma(db, make_user, auth_as, client):
    """17/12 (M-1069): o Vincular aceita o nº do pedido na plataforma (o nº de hoje segue
    valendo). Pack com 2 pedidos → 409 sem gravar; nº de outra conta → 404. O Extrato
    traz o nº na plataforma do pedido ligado e a busca por ele acha a linha."""
    loja, _integ = await _loja(db, make_user)
    movs = await _dia_de_exemplo(db, loja)
    db.add_all(
        [
            _pedido_bling(
                "301500", "2000018600988674", datetime(2026, 10, 2, 12, tzinfo=UTC), "48.00", 20.0
            ),
            _pedido_bling(
                "301102", "2000018405611066", datetime(2026, 10, 1, 12, tzinfo=UTC), "880.98", 1.0
            ),
            _pedido_bling(
                "299520", "2000018737867860", datetime(2026, 9, 28, 12, tzinfo=UTC), "459.00", 1.0
            ),
            # pack do ML: dois pedidos com o mesmo nº na plataforma
            _pedido_bling(
                "301600", "2000099999999999", datetime(2026, 10, 2, 12, tzinfo=UTC), "10.00", 1.0
            ),
            _pedido_bling(
                "301601", "2000099999999999", datetime(2026, 10, 2, 12, tzinfo=UTC), "20.00", 1.0
            ),
            # outra conta (outra loja do Bling)
            _pedido_bling(
                "301700",
                "2000077777777777",
                datetime(2026, 10, 2, 12, tzinfo=UTC),
                "48.00",
                1.0,
                loja="204000999",
            ),
        ]
    )
    # segunda linha do mesmo pedido (um item a mais): continua UM pedido
    segundo_item = _pedido_bling(
        "301500", "2000018600988674", datetime(2026, 10, 2, 12, tzinfo=UTC), "48.00", 20.0
    )
    segundo_item.item_index = 1
    # revisão (18/12): linha de item velha, sem bling_id, também não vira "outro pedido"
    segundo_item.bling_id = None
    db.add(segundo_item)
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True, "edit": True}}))
    pend = movs["pendente"]
    url = f"/api/conciliacao/movimentos/{pend.id}"
    # pack: 409 com as opções e sem gravar
    r = await client.patch(url, json={"pedido_bling": " 2000099999999999 "})
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["code"] == "pedido_ambiguo" and d["pedido"] == "2000099999999999"
    assert d["opcoes"] == [
        {"pedido_bling": "301600", "numeroloja": "2000099999999999"},
        {"pedido_bling": "301601", "numeroloja": "2000099999999999"},
    ]
    assert "Bling" not in d["mensagem"] and "301600, 301601" in d["mensagem"]
    await db.refresh(pend)
    assert pend.pedido_bling is None
    # nº de outra conta: 404 como hoje
    r = await client.patch(url, json={"pedido_bling": "2000077777777777"})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "pedido_bling_nao_encontrado"
    # pelo nº na plataforma (com duas linhas de item): grava o nº de hoje
    r = await client.patch(url, json={"pedido_bling": "2000018600988674"})
    assert r.status_code == 200, r.text
    assert r.json()["movimento"]["pedido_bling"] == "301500" and r.json()["status"] == "manual"
    assert r.json()["pedido_numeroloja"] == "2000018600988674"
    await db.refresh(pend)
    assert pend.bling_id == 3015000  # o bling_id do pedido, não o vazio da linha velha
    # o nº de hoje continua valendo e devolve o nº na plataforma também
    r = await client.patch(url, json={"pedido_bling": "301500"})
    assert r.status_code == 200 and r.json()["pedido_numeroloja"] == "2000018600988674"
    # Extrato: o nº na plataforma do pedido ligado (a rodada já pôs o 301500 na
    # Conciliação) e a busca por ele
    r = await client.get(
        "/api/conciliacao/extrato",
        params={"loja": "jlas2", "dia": "2026-10-13", "q": "2000018600988674"},
    )
    assert r.status_code == 200, r.text
    linha = next(x for x in r.json()["movimentos"] if x["id"] == str(pend.id))
    assert linha["pedido_bling"] == "301500"
    assert linha["pedido_numeroloja"] == "2000018600988674"
    # desvincular: sem nº
    r = await client.patch(url, json={"desvincular": True})
    assert r.status_code == 200 and r.json()["pedido_numeroloja"] is None


# --- resumo (tela de entrada) e fechamento do mês (passo 2d) -----------------


async def test_resumo_le_o_dia_de_ontem_e_monta_onde_agir(
    db, make_user, auth_as, client, monkeypatch
):
    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 10, 15))
    loja, _integ = await _loja(db, make_user)
    await _dia_de_exemplo(db, loja)
    loja.ultimo_extrato_em = datetime.now(UTC)
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-13"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["dia"] == "2026-10-13" and corpo["mes"] == "2026-10"
    (linha,) = corpo["lojas"]
    assert linha["conta"] == "jlas2" and linha["platform"] == "ml"
    # o dia: 5 linhas, 1 sem dono, saldo bate — mas não fechou
    assert linha["dia"]["status"] == "aberto"
    assert linha["dia"]["linhas"] == 5 and linha["dia"]["pendentes"] == 1
    assert linha["dia"]["saldo_bate"] is True and linha["dia"]["diferenca"] == 0.0
    # os pedidos: um conciliado, um com pendência (estornado depois)
    assert linha["pedidos"]["pendencia"] == 1 and linha["pedidos"]["conciliados"] == 1
    assert linha["pedidos"]["estornados"] == 1 and linha["pedidos"]["reabertos"] == 0
    assert linha["leituras"]["extrato_atrasado"] is False
    assert linha["gravidade"] == "bad"
    assert "1 linha(s) sem dono" in linha["situacao"] and "estornado" in linha["situacao"]
    # só o dia (16/10): o que trava o dia e o que aconteceu nele (o estornado não tem
    # data de movimento no exemplo → não é "do dia")
    assert linha["problemas_dia"] == ["1 linha(s) sem dono"] and linha["obs_dia"] == []
    assert linha["eventos_dia"]["estornados"] == 0
    # bloco Dias: do início da loja (01/10) até ontem (15/10), não no dia pedido; 13/10
    # com a jlas2 pendente
    dias = corpo["dias"]
    assert len(dias) == 15 and dias[0]["dia"] == "2026-10-15" and dias[-1]["dia"] == "2026-10-01"
    d13 = dias[2]
    assert d13["dia"] == "2026-10-13" and d13["com_pendencia"] == 1 and d13["fechados"] == 0
    assert d13["pendentes"] == [{"conta": "jlas2", "motivo": "1 linha(s) sem dono"}]
    assert dias[3]["dia"] == "2026-10-12" and dias[3]["sem_movimento"] == 1
    # sem movimento (extrato lido) conta como fechado; só o 13 (pendente) fica fora
    assert dias[3]["fechados"] == 1 and d13["fechados"] == 0
    # o mês até ontem (os dois pedidos são de 01/10)
    assert linha["mes"]["pedidos"] == 2 and linha["mes"]["vendido"] == 1761.96
    assert linha["mes"]["por_etapa"] == {"conciliado": 1, "pendencia": 1}
    assert linha["mes"]["ajustes_meses_anteriores"] == 0.0 and linha["mes"]["ajustes_qtd"] == 0
    # onde agir: a linha sem dono (bad) vem antes do estornado (warn)
    assert [a["acao"] for a in corpo["agir"]] == ["extrato", "pedidos"]
    assert corpo["agir"][0]["gravidade"] == "bad" and corpo["agir"][0]["dia"] == "2026-10-13"
    assert corpo["agir"][1]["filtro"] == {
        "situacao": "estornado_depois",
        "etapa": "pendencia,reaberto",
    }
    assert corpo["cartoes"]["pendentes"] == 1 and corpo["cartoes"]["dias_fechados"] == 0
    assert corpo["cartoes"]["saldo_bate"] == 1 and corpo["cartoes"]["extrato_atrasado"] == 0
    assert corpo["por_plataforma"]["ml"]["pedidos"] == 2 and corpo["empresa"]["lojas"] == 1
    # dinheiro nas plataformas: saldo da última linha do extrato, nada a liberar no exemplo
    assert linha["dinheiro"]["na_conta"] == 200.46 and linha["dinheiro"]["saldo_em"]
    assert linha["dinheiro"]["a_liberar"] == 0.0 and linha["dinheiro"]["a_liberar_pedidos"] == 0
    assert linha["dinheiro"]["reservado"] == 0.0
    assert corpo["empresa"]["dinheiro"]["na_conta"] == 200.46
    # 09/11: o segurado pra dívida marcado "Reserva" à mão (conta do ML bloqueada) entra
    # no reservado; o mesmo segurado como "Fatura do ML" não
    segurado = _mov(
        loja, "cobranca_divida", datetime(2026, 10, 12, 15, tzinfo=UTC), debito="350.00"
    )
    segurado.classificacao, segurado.vinculado_por = "reserva", "cairo sa"
    da_fatura = _mov(
        loja, "cobranca_divida", datetime(2026, 10, 12, 16, tzinfo=UTC), debito="80.00"
    )
    da_fatura.classificacao = "fatura_ml"
    db.add_all([segurado, da_fatura])
    await db.commit()
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-13"})
    assert r.json()["lojas"][0]["dinheiro"]["reservado"] == 350.0
    # o resto do teste olha o dia 12/10 sem movimento: as duas linhas saem
    await db.delete(segurado)
    await db.delete(da_fatura)
    await db.commit()

    # extrato parado há mais de 36 h: vira "extrato não lido" e pede pra sincronizar
    # (11/11: só no dia que a última leitura não cobriu — a de 12/10 não cobre o 13/10)
    loja.ultimo_extrato_em = datetime(2026, 10, 12, 12, tzinfo=UTC)
    await db.commit()
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-13"})
    linha = r.json()["lojas"][0]
    assert linha["leituras"]["extrato_atrasado"] is True
    assert "extrato não lido" in linha["situacao"]
    assert [a["acao"] for a in r.json()["agir"]] == ["extrato", "sincronizar", "pedidos"]

    # fatura do ML com erro (16/10, lucas mei 403): não fica verde — "fatura não lida"
    loja.ultimo_extrato_em = datetime.now(UTC)
    loja.ultimo_erro = "fatura: HTTP 403 PolicyAgent"
    await db.commit()
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-12"})
    linha = r.json()["lojas"][0]
    assert linha["dia"]["status"] == "fatura_nao_lida"
    assert linha["problemas_dia"] == ["fatura não lida · HTTP 403 PolicyAgent"]
    assert any("fatura do ML não lida" in a["titulo"] for a in r.json()["agir"])
    assert r.json()["dias"][3]["pendentes"] == [{"conta": "jlas2", "motivo": "fatura não lida"}]
    # erro de leitura vai inteiro (26/10: cortado em 80 sumia o dia e o valor do extrato)
    erro_extrato = (
        "extrato: 7699692125977315090: RuntimeError: transações incompletas no extrato "
        "de 25/10 (123.45): 0 linha(s) somam 0.00"
    )
    loja.ultimo_erro = erro_extrato
    await db.commit()
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-12"})
    assert f"erro: {erro_extrato}" in r.json()["lojas"][0]["problemas_dia"]
    loja.ultimo_erro = None
    loja.ultimo_extrato_em = datetime(2026, 10, 11, 12, tzinfo=UTC)
    await db.commit()
    # um dia sem movimento e sem leitura: "extrato não lido"; com leitura: "sem movimento"
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-12"})
    assert r.json()["lojas"][0]["dia"]["status"] == "extrato_nao_lido"
    loja.ultimo_extrato_em = datetime.now(UTC)
    await db.commit()
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-12"})
    assert r.json()["lojas"][0]["dia"]["status"] == "sem_movimento"
    assert r.json()["lojas"][0]["dia"]["saldo_bate"] is None


async def test_resumo_dia_pronto_e_dia_fechado(db, make_user, auth_as, client, monkeypatch):
    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 10, 15))
    loja, _integ = await _loja(db, make_user)
    movs = await _dia_de_exemplo(db, loja)
    movs["pendente"].classificacao = "ajuste"
    loja.ultimo_extrato_em = datetime.now(UTC)
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True, "edit": True}}))
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-13"})
    linha = r.json()["lojas"][0]
    assert linha["dia"]["status"] == "pronto" and linha["dia"]["pendentes"] == 0
    assert [a["acao"] for a in r.json()["agir"]] == ["pedidos", "extrato"]
    assert r.json()["agir"][-1]["gravidade"] == "ok"
    assert r.json()["cartoes"]["dias_prontos"] == 1
    r = await client.post("/api/conciliacao/dias/2026-10-13/fechar", params={"loja": "jlas2"})
    assert r.status_code == 200, r.text
    # o estornado aconteceu nesse dia (data do último movimento): vira obs do dia
    estornado = (
        await db.execute(
            __import__("sqlalchemy")
            .select(ConciliacaoPedido)
            .where(ConciliacaoPedido.pedido_bling == "299520")
        )
    ).scalar_one()
    estornado.ultimo_movimento_em = datetime(2026, 10, 13, 15, tzinfo=UTC)
    await db.commit()
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-13"})
    linha = r.json()["lojas"][0]
    assert linha["dia"]["status"] == "fechado" and linha["dia"]["fechado_por"]
    assert linha["gravidade"] == "warn"  # ainda tem o estornado depois
    assert linha["problemas_dia"] == [] and linha["obs_dia"] == ["1 estornado(s) depois"]
    assert r.json()["cartoes"]["dias_fechados"] == 1
    dia13 = r.json()["dias"][2]
    assert dia13["fechados"] == 1 and dia13["com_pendencia"] == 0 and dia13["pendentes"] == []
    assert dia13["obs"] == ["1 estornado(s) depois (jlas2)"]


async def test_fechamento_do_mes_soma_vendas_caixa_e_fatura(db, make_user, auth_as, client):
    loja, _integ = await _loja(db, make_user)
    await _dia_de_exemplo(db, loja)
    # uma mediação de setembro caindo em outubro: "ajuste de mês anterior"
    db.add(
        await _pedido_conciliado(
            loja,
            pedido_bling="298000",
            numeroloja="2000018000000001",
            data_pedido=datetime(2026, 9, 20, 12, tzinfo=UTC),
            situacao="estornado_depois",
            etapa="pendencia",
        )
    )
    antiga = _mov(
        loja,
        "mediacao",
        _d13(15, 0),
        debito="100.00",
        pedido_mkt="2000018000000001",
        pedido_bling="298000",
    )
    antiga.saldo_apos = Decimal("100.46")
    db.add(antiga)
    # a fatura do ML: resumo do período + dois detalhes lidos (CV 92,36 e CXD 62,33)
    db.add(
        ConciliacaoSync(
            integration_id=loja.integration_id,
            origem="ml_fatura",
            chave="2026-10-01|resumo",
            status="lido",
            lido_em=datetime(2026, 10, 14, 9, tzinfo=UTC),
            detalhe={
                "resumo": {
                    "period": {
                        "key": "2026-10-01",
                        "date_from": "2026-09-23",
                        "date_to": "2026-10-22",
                        "expiration_date": "2026-10-28",
                    },
                    "bill_includes": {
                        "total_amount": 154.69,
                        "charges": [
                            {"type": "CV", "label": "Cargo por venda", "amount": 92.36},
                            {"type": "CXD", "label": "Cargo por Mercado Envios", "amount": 62.33},
                        ],
                        "bonuses": [{"type": "BVVML", "label": "BVVML", "amount": -10.0}],
                    },
                    "payment_collected": {"total_collected": 154.69, "total_debt": 0.0},
                }
            },
        )
    )
    # um cancelado por reclamação: o ML liberou (+500) e tirou (−500) no mesmo dia
    db.add(
        await _pedido_conciliado(
            loja,
            pedido_bling="303700",
            numeroloja="2000018000000002",
            situacao="cancelado",
            etapa="conciliado",
            recebido=Decimal("0.00"),
            sobrou=Decimal("0.00"),
            custo=Decimal("0.00"),
        )
    )
    db.add(
        _mov(
            loja,
            "venda_liberada",
            _d13(16, 0),
            credito="500.00",
            pedido_mkt="2000018000000002",
            pedido_bling="303700",
        )
    )
    db.add(
        _mov(
            loja,
            "mediacao",
            _d13(16, 5),
            debito="500.00",
            pedido_mkt="2000018000000002",
            pedido_bling="303700",
        )
    )
    cobrancas = {}
    for sub, tipo, valor in (("CVVML", "fatura_tarifa", "92.36"), ("CXD", "fatura_frete", "62.33")):
        cobrancas[sub] = _mov(
            loja,
            tipo,
            _d13(10, 0),
            debito=valor,
            pedido_bling="301102",
            origem="ml_fatura",
            sub=sub,
        )
        db.add(cobrancas[sub])
    # duas bonificações: uma devolve a cobrança CVVML desta fatura (entra no resumo do
    # ML), outra devolve uma cobrança de fatura anterior (crédito real, fora do resumo)
    b1 = _mov(
        loja, "fatura_bonificacao", _d13(11, 0), credito="10.00", origem="ml_fatura", sub="BVVML"
    )
    b1.raw = {"charge_info": {"charge_bonified_id": cobrancas["CVVML"].id_externo}}
    b2 = _mov(
        loja, "fatura_bonificacao", _d13(11, 5), credito="5.00", origem="ml_fatura", sub="BDSB"
    )
    b2.raw = {"charge_info": {"charge_bonified_id": 999999}}
    db.add_all([b1, b2])
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.get("/api/conciliacao/fechamento", params={"loja": "jlas2", "mes": "2026-10"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (
        corpo["mes"] == "2026-10" and corpo["de"] == "2026-10-01" and corpo["ate"] == "2026-10-31"
    )
    # vendas pela data do pedido: os dois de outubro + o cancelado
    assert corpo["vendas"]["pedidos"] == 3 and corpo["vendas"]["vendido"] == 2642.94
    assert corpo["vendas"]["tarifa"] == 277.08
    # "liberado" = liberou e ficou; o cancelado por reclamação fica à parte
    assert corpo["vendas"]["liberados"] == 2 and corpo["vendas"]["liberados_cancelados"] == 1
    # caixa pela data do movimento
    caixa = corpo["caixa"]
    assert caixa["linhas"] == 8
    assert caixa["cancelados_entrou"] == 500.0 and caixa["cancelados_saiu"] == 500.0
    assert caixa["cancelados_liquido"] == 0.0 and caixa["cancelados_linhas"] == 2
    assert caixa["liberado"] == 610.65 and caixa["mediacoes"] == -459.0
    assert caixa["outros"] == 48.0 and caixa["saques"] == -9147.0
    assert caixa["reservas_liquido"] == 9147.0
    assert caixa["ajustes_meses_anteriores"] == -100.0 and caixa["ajustes_qtd"] == 1
    assert caixa["resultado_caixa"] == 99.65
    assert caixa["movimento_liquido"] == 99.65
    assert caixa["saldo_inicial"] == 0.81 and caixa["saldo_final"] == 100.46
    assert caixa["bate"] is True
    # dias: um dia com movimento, não fechado
    assert len(corpo["dias"]) == 1 and corpo["dias_fechados"] == 0
    # fatura do ML: resumo × detalhes
    fat = corpo["fatura"]
    assert fat["periodo"] == {
        "chave": "2026-10-01",
        "de": "2026-09-23",
        "ate": "2026-10-22",
        "expira": "2026-10-28",
    }
    assert [c["tipo"] for c in fat["resumo_cobrancas"]] == ["CV", "CXD"]
    assert fat["resumo_total"] == 154.69
    assert fat["detalhes_cobrancas"] == 154.69 and fat["detalhes_bonificacoes"] == 15.0
    assert {d["sub_tipo"] for d in fat["detalhes_por_sub_tipo"]} == {
        "CVVML",
        "CXD",
        "BVVML",
        "BDSB",
    }
    assert fat["bate"] is True and fat["pago"]["total_collected"] == 154.69
    # resumo do ML (10,00) = bonificações desta fatura (10,00); a de fatura anterior à parte
    assert fat["bonificacoes_mesma_fatura"] == 10.0
    assert fat["bonificacoes_de_faturas_anteriores"] == 5.0
    assert fat["bonificacoes_anteriores_linhas"] == 1 and fat["bate_bonificacoes"] is True
    # o Excel traz as quatro abas
    r = await client.post(
        "/api/conciliacao/fechamento.xlsx", params={"loja": "jlas2", "mes": "2026-10"}
    )
    assert r.status_code == 200, r.text
    assert "spreadsheetml" in r.headers["content-type"]
    from io import BytesIO

    from openpyxl import load_workbook

    wb = load_workbook(BytesIO(r.content))
    assert wb.sheetnames == ["Vendas", "Caixa", "Fatura ML", "Dias"]
    assert wb["Vendas"]["A2"].value == "Pedidos" and wb["Vendas"]["B2"].value == 3
    assert wb["Dias"]["A2"].value == "2026-10-13"
    # mês sem nada: tudo zerado, fatura sem resumo
    r = await client.get("/api/conciliacao/fechamento", params={"loja": "jlas2", "mes": "2026-08"})
    assert r.status_code == 200
    assert r.json()["vendas"]["pedidos"] == 0 and r.json()["caixa"]["linhas"] == 0
    assert r.json()["caixa"]["bate"] is None and r.json()["fatura"]["bate"] is None
    r = await client.get("/api/conciliacao/fechamento", params={"loja": "jlas2", "mes": "2026-13"})
    assert r.status_code == 422


def test_cancelado_finaliza_de_cara():
    """Venda desfeita é zero a zero: nem espera os 7 dias (15/10)."""
    from app.services.conciliacao_calculo import etapa_do_pedido

    out = etapa_do_pedido(
        agora=datetime(2026, 10, 15, 12, tzinfo=UTC),
        atual=None,
        situacao="cancelado",
        ultimo_movimento_em=datetime(2026, 10, 15, 11, tzinfo=UTC),
    )
    assert out["etapa"] == "finalizado" and out["etapa_por"] == "robô"
    assert out["etapa_motivo"] == "venda desfeita, zero a zero"


# --- 15/10: fechar o dia sozinho, vigia de conciliação, cancelado pelo Bling -------


async def test_fechar_dias_prontos_so_fecha_dia_100_por_cento(db, make_user):
    from sqlalchemy import select

    from app.models import ConciliacaoDia
    from app.services.conciliacao_jobs import fechar_dias_prontos

    loja, _integ = await _loja(db, make_user)
    movs = await _dia_de_exemplo(db, loja)
    # 13/10 tem uma linha sem dono: fica aberto
    r = await fechar_dias_prontos(db, loja, maximo_dias=3650)
    assert r["fechados"] == [] and "2026-10-13" in r["abertos"]
    # deu destino à linha: o robô fecha
    movs["pendente"].classificacao = "ajuste"
    await db.commit()
    r = await fechar_dias_prontos(db, loja, maximo_dias=3650)
    assert r["fechados"] == ["2026-10-13"]
    dia = (await db.execute(select(ConciliacaoDia))).scalar_one()
    assert dia.fechado_por == "robô" and dia.pendentes == 0 and dia.linhas == 5
    assert dia.saldo_informado == Decimal("200.46")
    # já fechado: não mexe de novo
    r = await fechar_dias_prontos(db, loja, maximo_dias=3650)
    assert r["fechados"] == [] and "2026-10-13" not in r["abertos"]


async def _limpar_ouvidoria(db) -> None:
    # as tabelas da Ouvidoria não estão no `_CLEANUP_TABLES` do conftest: a ocorrência
    # do teste anterior (mesma chave) faria o vigia contar "persistem" em vez de "novas"
    from sqlalchemy import text

    for tbl in ("ouvidoria_ocorrencias", "ouvidoria_rodadas"):
        await db.execute(text(f"DELETE FROM {tbl}"))  # noqa: S608
    await db.commit()


async def test_vigia_conciliacao_registra_o_onde_agir(db, make_user, monkeypatch):
    from sqlalchemy import select

    from app.models import OuvidoriaOcorrencia
    from app.services import ouvidoria as ouv
    from app.services.vigia_conciliacao import ROBO, vigia_conciliacao_run

    # 16/10, revisão: o aviso é carimbado com a hora do COMEÇO da rodada
    visto: dict = {}
    original_avisar = ouv.avisar_pendentes

    async def espiao(session, robo, *, agora=None):
        visto["agora"] = agora
        return await original_avisar(session, robo, agora=agora)

    monkeypatch.setattr(ouv, "avisar_pendentes", espiao)
    quando = datetime(2026, 10, 14, 10, 0, tzinfo=UTC)
    await _limpar_ouvidoria(db)
    loja, _integ = await _loja(db, make_user)
    await _dia_de_exemplo(db, loja)  # 13/10: 1 linha sem dono + 1 estornado depois
    loja.ultimo_extrato_em = datetime.now(UTC)
    await db.commit()
    # o vigia olha "ontem": no teste o dia de exemplo é 13/10, então olha com esse dia
    import app.routers.conciliacao as rc

    original = rc.montar_resumo

    async def ontem_13(session, dia=None):
        return await original(session, date(2026, 10, 13))

    rc.montar_resumo = ontem_13
    try:
        r = await vigia_conciliacao_run(db, agora=quando)
    finally:
        rc.montar_resumo = original
    assert visto["agora"] == quando
    assert r["lojas"] == 1 and r["itens"] == 2 and r["novas"] == 2
    ocorrencias = (
        (
            await db.execute(
                select(OuvidoriaOcorrencia).where(OuvidoriaOcorrencia.robo_chave == ROBO)
            )
        )
        .scalars()
        .all()
    )
    chaves = {o.chave for o in ocorrencias}
    # a chave do extrato leva o dia (16/10): cada dia aberto é uma ocorrência
    assert chaves == {
        "jlas2:extrato:dia=2026-10-13",
        "jlas2:pedidos:etapa=pendencia,reaberto,situacao=estornado_depois",
    }
    extrato = next(o for o in ocorrencias if o.chave == "jlas2:extrato:dia=2026-10-13")
    assert extrato.link == "/conciliacao?loja=jlas2&visao=extrato&dia=2026-10-13"
    # M-765 (11/12/2026): grava o CÓDIGO da loja, como os outros robôs (antes "Mercado Livre")
    assert extrato.conta == "jlas2" and extrato.plataforma == "ml"
    assert {o.plataforma for o in ocorrencias} == {"ml"}
    assert "pra agir" in r["resumo"]

    # As abertas gravadas antes com o nome trocam para o código na próxima rodada: a mesma
    # ocorrência (a chave não muda), sem nova, sem duplicada e sem aviso a mais.
    for o in ocorrencias:
        o.plataforma = "Mercado Livre"
    await db.commit()
    ids = {o.id for o in ocorrencias}
    rc.montar_resumo = ontem_13
    try:
        r2 = await vigia_conciliacao_run(db, agora=quando + timedelta(hours=1))
    finally:
        rc.montar_resumo = original
    assert r2["itens"] == 2 and r2["novas"] == 0 and r2["persistem"] == 2 and r2["sumiram"] == 0
    assert r2["avisadas"] == 0
    depois = (
        (
            await db.execute(
                select(OuvidoriaOcorrencia).where(OuvidoriaOcorrencia.robo_chave == ROBO)
            )
        )
        .scalars()
        .all()
    )
    for o in depois:
        await db.refresh(o)
    assert {o.id for o in depois} == ids
    assert {o.plataforma for o in depois} == {"ml"}
    assert all(o.fechada_em is None for o in depois)


def test_cancelado_no_bling_sem_dinheiro_e_cancelado():
    from app.services.conciliacao_calculo import situacao_do_pedido

    agora = datetime(2026, 10, 15, 12, tzinfo=UTC)
    out = situacao_do_pedido(
        agora=agora,
        data_pedido=datetime(2026, 10, 13, 12, tzinfo=UTC),
        bling_total=Decimal("1803.20"),
        venda=None,
        previsao=None,
        movs_extrato=[],
        fatura={},
        bling_cancelado=True,
    )
    assert out["situacao"] == "cancelado" and "Bling" in out["motivo"]
    out = situacao_do_pedido(
        agora=agora,
        data_pedido=datetime(2026, 10, 13, 12, tzinfo=UTC),
        bling_total=Decimal("1803.20"),
        venda=None,
        previsao=None,
        movs_extrato=[],
        fatura={},
    )
    assert out["situacao"] == "sem_venda"


def test_ordem_do_dia_com_ancora_resolve_ciclo_no_mesmo_segundo():
    """injox 15/10 (16/10): pagamento (+362,15 → 362,15) e reserva (−362,15 → 0) no mesmo
    segundo formam um ciclo; sem âncora a ordem saía trocada e o saldo inicial do dia
    virava 362,15. Com o fechamento do dia anterior (0) a ordem e a prova dos nove fecham."""
    from decimal import Decimal
    from uuid import uuid4

    from app.models import ConciliacaoMovimento
    from app.routers.conciliacao import _ordena_dia, _totais_do_dia

    quando = datetime(2026, 10, 15, 17, 21, 6, tzinfo=UTC)
    reserva = ConciliacaoMovimento(
        id=uuid4(),
        origem="mp_extrato",
        id_externo="r",
        data=quando,
        tipo="reserva_disputa",
        credito=Decimal("0"),
        debito=Decimal("362.15"),
        saldo_apos=Decimal("0"),
    )
    pagamento = ConciliacaoMovimento(
        id=uuid4(),
        origem="mp_extrato",
        id_externo="p",
        data=quando,
        tipo="venda_liberada",
        credito=Decimal("362.15"),
        debito=Decimal("0"),
        saldo_apos=Decimal("362.15"),
    )
    ordem = _ordena_dia([reserva, pagamento], saldo_anterior=Decimal("0"))
    assert [m.tipo for m in ordem] == ["venda_liberada", "reserva_disputa"]
    t = _totais_do_dia(ordem, saldo_anterior=Decimal("0"))
    assert t["saldo_inicial"] == 0.0 and t["saldo_final"] == 0.0 and t["diferenca"] == 0.0
    # sem âncora a prova dos nove parte da primeira linha (comportamento antigo)
    t2 = _totais_do_dia(_ordena_dia([reserva, pagamento]))
    assert t2["diferenca"] in (0.0, -362.15)


def test_erro_da_leitura_le_erro_e_lista_de_erros():
    """16/10 (revisão): os leitores devolvem `erros` (lista) e a rodada só olhava `erro`,
    zerando o aviso da loja na mesma rodada."""
    from app.services.conciliacao_jobs import _erro_da_leitura

    assert _erro_da_leitura(None) is None
    assert _erro_da_leitura({"inseridos": 2, "erros": []}) is None
    assert _erro_da_leitura({"erro": "x"}) == "x"
    assert (
        _erro_da_leitura({"erros": [{"janela": "2026-10-01..2026-10-02", "erro": "HTTP 500"}]})
        == "2026-10-01..2026-10-02: HTTP 500"
    )
    assert _erro_da_leitura({"erros": [{"extrato": "77", "erro": "timeout"}]}) == "77: timeout"
    assert _erro_da_leitura({"erros": ["boom"]}) == "boom"


def test_reabertura_olha_a_hora_em_que_a_linha_entrou_no_painel():
    """16/10 (revisão): o relatório de ontem é lido hoje de madrugada — uma mediação de
    ontem 10h não reabria o pedido finalizado ontem 15h (comparava a data da plataforma)."""
    from types import SimpleNamespace

    d = datetime(2026, 10, 15, 13, tzinfo=UTC)
    assert calc._entrou_em(SimpleNamespace(data=d, created_at=None)) == d
    assert calc._entrou_em(
        SimpleNamespace(data=d, created_at=d + timedelta(days=1))
    ) == d + timedelta(days=1)
    assert calc._entrou_em(SimpleNamespace(data=d, created_at=d - timedelta(days=1))) == d


# --- revisão de 16/10, lote 2 (regras aprovadas pelo Vinicius) ---------------------


def test_situacao_nada_liberou_mas_mexeu_dinheiro_e_bling_excluido_e_previsao_estimada():
    agora = datetime(2026, 10, 15, 12, tzinfo=UTC)
    loja = ConciliacaoLoja(platform=IntegrationPlatform.ML, conta="x", inicio=date(2026, 10, 1))
    loja.integration_id = None
    base = {
        "agora": agora,
        "data_pedido": datetime(2026, 10, 10, 12, tzinfo=UTC),
        "bling_total": Decimal("100.00"),
        "venda": None,
        "previsao": None,
        "fatura": {},
    }
    # TikTok devolvido antes de liquidar / frete de devolução: saiu 30 sem nada liberar
    saida = _mov(loja, "estorno", datetime(2026, 10, 12, 12, tzinfo=UTC), debito="30.00")
    out = calc.situacao_do_pedido(movs_extrato=[saida], **base)
    assert out["situacao"] == "estornado_depois" and out["zero_a_zero"] is False
    assert out["motivo"] == "nada liberou e saiu 30.00"
    # excluído no Bling, nada entrou: cancelado (zero a zero)
    out = calc.situacao_do_pedido(
        movs_extrato=[], bling_cancelado=True, bling_situacao="excluido", **base
    )
    assert out["situacao"] == "cancelado" and out["zero_a_zero"] is True
    assert out["motivo"] == "excluido no Bling, nada entrou"
    # Shopee sem previsão da plataforma (venda lida, nada liberado): entregue + 7 dias
    # (estimativa); passou → vencido
    venda = MarketplaceOrderFinancial(
        gross_amount=Decimal("100"), net_amount=Decimal("90"), fee_amount=Decimal("10"), raw={}
    )
    com_venda = {**base, "venda": venda}
    entregue = datetime(2026, 10, 11, 15, tzinfo=UTC)
    out = calc.situacao_do_pedido(
        movs_extrato=[], plataforma="shopee", entregue_em=entregue, **com_venda
    )
    assert out["situacao"] == "aguardando" and out["motivo"] == "libera em 20/10 (estimativa)"
    out = calc.situacao_do_pedido(
        movs_extrato=[],
        plataforma="shopee",
        entregue_em=entregue,
        **{**com_venda, "agora": datetime(2026, 10, 24, 12, tzinfo=UTC)},
    )
    assert out["situacao"] == "vencido" and "20/10 (estimada)" in out["motivo"]
    # sem entrega lida: pedido + 20 dias
    out = calc.situacao_do_pedido(movs_extrato=[], plataforma="tiktok", **com_venda)
    assert out["motivo"] == "libera em 01/11 (estimativa)"
    # ML não ganha estimativa (a plataforma diz a data)
    out = calc.situacao_do_pedido(movs_extrato=[], plataforma="ml", **com_venda)
    assert out["situacao"] == "aguardando" and out["motivo"] is None


def test_tiktok_devolvido_antes_de_liquidar_nao_e_vencido():
    """Poofy (tiktok) 307730 (25/11, Vinicius: "esse pedido tá estranho"): a TikTok fez o
    reembolso rápido ao comprador em 18/11, antes de liquidar, e a estimativa dela ficou
    −12,58 (o frete que fica com a loja). Não há repasse a cobrar: é aguardando, com o
    motivo dito, até 30 dias depois da previsão; depois volta a vencido."""
    from app.routers.conciliacao import (
        ROTULO_DEVOLVIDO_ANTES,
        devolvido_antes_de_liquidar,
        rotulo_situacao,
    )

    loja = ConciliacaoLoja(
        platform=IntegrationPlatform.TIKTOK, conta="x", inicio=date(2026, 10, 24)
    )
    loja.integration_id = None
    venda = MarketplaceOrderFinancial(net_amount=Decimal("-12.58"), status="estimated", raw={})
    base = {
        "agora": datetime(2026, 11, 25, 12, tzinfo=UTC),
        "data_pedido": datetime(2026, 11, 6, 15, tzinfo=UTC),
        "bling_total": Decimal("158.60"),
        "venda": venda,
        "previsao": datetime(2026, 11, 17, 16, 52, tzinfo=UTC),
        "fatura": {},
        "plataforma": "tiktok",
    }
    out = calc.situacao_do_pedido(movs_extrato=[], **base)
    assert out["situacao"] == "aguardando"
    assert out["motivo"] == (
        "a TikTok devolveu o dinheiro ao comprador antes de liquidar: "
        "a liquidação vai descontar 12.58"
    )
    assert out["dif_previsto_recebido"] is None

    # 30 dias depois da previsão sem liquidar: vencido, e o motivo conta o porquê
    tarde = {**base, "agora": datetime(2026, 12, 20, 12, tzinfo=UTC)}
    out = calc.situacao_do_pedido(movs_extrato=[], **tarde)
    assert out["situacao"] == "vencido"
    assert out["motivo"] == (
        "previsão de liberação era 17/11 · a TikTok devolveu o dinheiro ao comprador e "
        "não liquidou (deve descontar 12.58)"
    )

    # a liquidação negativa chegou: bateu (e a etapa pede a decisão do custo)
    liquidou = _mov(
        loja, "venda_liberada", datetime(2026, 11, 28, 12, tzinfo=UTC), debito="12.58"
    )
    out = calc.situacao_do_pedido(movs_extrato=[liquidou], **base)
    assert out["situacao"] == "bateu" and out["recebido"] == Decimal("-12.58")

    # estimativa positiva continua vencendo como antes
    positiva = MarketplaceOrderFinancial(net_amount=Decimal("128.50"), raw={})
    out = calc.situacao_do_pedido(movs_extrato=[], **{**base, "venda": positiva})
    assert out["situacao"] == "vencido"
    assert out["motivo"] == "previsão de liberação era 17/11"

    # Shopee com escrow negativo fica como estava (só a TikTok mudou)
    out = calc.situacao_do_pedido(movs_extrato=[], **{**base, "plataforma": "shopee"})
    assert out["situacao"] == "vencido"

    # rótulo da tela
    p = ConciliacaoPedido(
        situacao="aguardando", venda_liquido=Decimal("-12.58"), liberado_em=None
    )
    assert devolvido_antes_de_liquidar(p) is True
    assert rotulo_situacao(p) == ROTULO_DEVOLVIDO_ANTES
    p2 = ConciliacaoPedido(situacao="aguardando", venda_liquido=Decimal("90"), liberado_em=None)
    assert devolvido_antes_de_liquidar(p2) is False
    assert rotulo_situacao(p2) == "Aguardando liberação"


def test_ml_tarifa_devolvida_antes_de_liberar_segue_aguardando():
    """jlas2 307414 (10/11): a mediação fechou com reembolso parcial ao comprador e o ML
    devolveu 15,00 de tarifa (6,62 + 8,38) antes de liberar os 628,06. É aguardando
    (libera em 02/12), não "recebido a mais", e sem Dif. até liberar."""
    loja = ConciliacaoLoja(platform=IntegrationPlatform.ML, conta="x", inicio=date(2026, 10, 24))
    loja.integration_id = None
    venda = MarketplaceOrderFinancial(
        gross_amount=Decimal("745.93"),
        net_amount=Decimal("628.06"),
        fee_amount=Decimal("94.62"),
        raw={},
    )
    base = {
        "agora": datetime(2026, 11, 10, 12, tzinfo=UTC),
        "data_pedido": datetime(2026, 11, 4, 3, tzinfo=UTC),
        "bling_total": Decimal("745.93"),
        "venda": venda,
        "previsao": datetime(2026, 12, 2, 21, 34, tzinfo=UTC),
        "fatura": {},
        "plataforma": "ml",
    }
    refund = _mov(
        loja,
        "estorno",
        datetime(2026, 11, 10, 0, 32, tzinfo=UTC),
        credito="15.00",
        tarifa="6.62",
        parcelamento="8.38",
        frete="0",
    )
    refund.bruto = Decimal("0")
    out = calc.situacao_do_pedido(movs_extrato=[refund], **base)
    assert out["situacao"] == "aguardando"
    assert out["motivo"] == (
        "libera em 02/12 · o ML já devolveu 15.00 de tarifa (reembolso ao comprador)"
    )
    assert out["recebido"] == Decimal("15.00")
    assert out["dif_previsto_recebido"] is None
    assert out["nada_liberou"] is True

    # a previsão passou e não liberou: vencido (a tarifa continua no motivo)
    depois = {**base, "agora": datetime(2026, 12, 6, 12, tzinfo=UTC)}
    out = calc.situacao_do_pedido(movs_extrato=[refund], **depois)
    assert out["situacao"] == "vencido"
    assert out["motivo"] == (
        "previsão de liberação era 02/12 · o ML já devolveu 15.00 de tarifa "
        "(reembolso ao comprador)"
    )

    # estorno com bruto é dinheiro de venda, não tarifa: regra antiga
    venda_estorno = _mov(
        loja, "estorno", datetime(2026, 11, 10, 0, 32, tzinfo=UTC), credito="40.00"
    )
    venda_estorno.bruto = Decimal("40.00")
    out = calc.situacao_do_pedido(movs_extrato=[venda_estorno], **base)
    assert out["situacao"] == "recebido_a_mais"
    assert out["motivo"] == "nada liberou e entrou 40.00"

    # venda desfeita no Bling continua como era (não é "aguardando")
    out = calc.situacao_do_pedido(
        movs_extrato=[refund], bling_cancelado=True, bling_situacao="cancelado", **base
    )
    assert out["situacao"] == "recebido_a_mais"

    # a regra é só do ML
    out = calc.situacao_do_pedido(movs_extrato=[refund], **{**base, "plataforma": "shopee"})
    assert out["situacao"] == "recebido_a_mais"


def test_etapa_reaberto_pela_pessoa_fica_e_bateu_em_zera():
    agora = datetime(2026, 10, 15, 12, tzinfo=UTC)
    # a pessoa reabriu e o pedido bateu: continua reaberto (só ela fecha), motivo intacto
    atual = ConciliacaoPedido(
        etapa="reaberto",
        etapa_por="cairo@x",
        etapa_motivo="conferir o frete",
        bateu_em=agora - timedelta(days=9),
        etapa_em=agora - timedelta(days=8),
    )
    e = calc.etapa_do_pedido(agora=agora, atual=atual, situacao="bateu", ultimo_movimento_em=None)
    assert e == {"bateu_em": agora - timedelta(days=9), "etapa": "reaberto"}
    # reaberto pelo robô (movimento novo) e bateu de novo: vira conciliado como antes
    atual.etapa_por = "robô"
    atual.bateu_em = agora - timedelta(days=2)
    e = calc.etapa_do_pedido(agora=agora, atual=atual, situacao="bateu", ultimo_movimento_em=None)
    assert e["etapa"] == "conciliado"
    # deixou de bater: a marca do bateu sai
    atual = ConciliacaoPedido(etapa="conciliado", bateu_em=agora - timedelta(days=2))
    e = calc.etapa_do_pedido(
        agora=agora, atual=atual, situacao="recebido_a_menos", ultimo_movimento_em=None
    )
    assert e["bateu_em"] is None and e["etapa"] == "pendencia"
    # cancelado com dinheiro ≠ 0 não é zero a zero: pendência, não finaliza sozinho
    e = calc.etapa_do_pedido(
        agora=agora, atual=None, situacao="cancelado", ultimo_movimento_em=None, zero_a_zero=False
    )
    assert e["etapa"] == "pendencia" and e["bateu_em"] is None


async def test_reserva_sem_pedido_so_e_vai_e_volta_com_o_par_inteiro(db, make_user):
    """16/10 à noite (Vinicius): reserva do Mercado Pago sem pedido no Bling só é "vai e
    volta" quando a saída e a volta (mesmo pagamento) somam zero; a que só saiu é
    dinheiro retido — fica sem dono, e a que o robô tinha classificado volta a sem dono
    reabrindo o dia."""
    from sqlalchemy import select

    from app.models import ConciliacaoDia

    loja, _integ = await _loja(db, make_user)
    d13 = datetime(2026, 10, 13, 12, tzinfo=UTC)
    saiu = _mov(loja, "reserva_disputa", d13, debito="100.00", pagamento="P1")
    voltou = _mov(
        loja, "reserva_disputa", d13 + timedelta(hours=1), credito="100.00", pagamento="P1"
    )
    so_saiu = _mov(loja, "reserva_disputa", d13, debito="50.00", pagamento="P2")
    so_saiu.classificacao = "reserva"  # o robô de antes classificou sozinho
    db.add_all([saiu, voltou, so_saiu])
    db.add(
        ConciliacaoDia(
            integration_id=loja.integration_id,
            dia=date(2026, 10, 13),
            fechado_em=datetime(2026, 10, 14, 9, tzinfo=UTC),
            fechado_por="robô",
        )
    )
    await db.commit()
    out = await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 15, 12, tzinfo=UTC))
    await db.commit()
    assert out["reserva_sem_pedido"] == 2 and out["reserva_retida"] == 1
    for m in (saiu, voltou, so_saiu):
        await db.refresh(m)
    assert saiu.classificacao == "reserva" and voltou.classificacao == "reserva"
    assert so_saiu.classificacao is None  # sem dono: alguém precisa olhar
    dia = (await db.execute(select(ConciliacaoDia))).scalar_one()
    assert dia.fechado_em is None and dia.reaberto_por == "robô"
    assert dia.reaberto_motivo == "reserva retida sem dono"


async def test_cobranca_da_plataforma_classificada_pelo_robo_volta_a_sem_dono(db, make_user):
    """16/10 à noite (Vinicius: "isso mesmo, fica sem dono"): penalidade/ajuste da
    plataforma sem pedido que o robô marcou "ajuste" sozinho volta a sem dono e o dia
    reabre; a que uma pessoa classificou fica."""
    from sqlalchemy import select

    from app.models import ConciliacaoDia

    loja, _integ = await _loja(db, make_user)
    d13 = datetime(2026, 10, 13, 12, tzinfo=UTC)
    robo = _mov(loja, "ajuste_shopee", d13, debito="250.00")
    robo.classificacao = "ajuste"
    pessoa = _mov(loja, "ajuste_shopee", d13 + timedelta(hours=1), debito="30.00")
    pessoa.classificacao = "ajuste"
    pessoa.vinculado_por = "cairo"
    zerada = _mov(loja, "ajuste_tiktok", d13 + timedelta(hours=2))
    zerada.classificacao = "outro"  # 0,00: não é dinheiro, pode ficar
    db.add_all([robo, pessoa, zerada])
    db.add(
        ConciliacaoDia(
            integration_id=loja.integration_id,
            dia=date(2026, 10, 13),
            fechado_em=datetime(2026, 10, 14, 9, tzinfo=UTC),
            fechado_por="robô",
        )
    )
    await db.commit()
    out = await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 15, 12, tzinfo=UTC))
    await db.commit()
    assert out["cobrancas_soltas"] == 1
    for m in (robo, pessoa, zerada):
        await db.refresh(m)
    assert robo.classificacao is None
    assert pessoa.classificacao == "ajuste" and zerada.classificacao == "outro"
    dia = (await db.execute(select(ConciliacaoDia))).scalar_one()
    assert dia.fechado_em is None and dia.reaberto_motivo == "cobrança da plataforma sem dono"
    # rodada seguinte: nada a soltar, nada a reabrir
    out2 = await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 15, 13, tzinfo=UTC))
    assert "cobrancas_soltas" not in out2


async def test_linha_zerada_sem_pedido_o_robo_classifica_outro(db, make_user):
    """03/11 (poofy 02/11, "Tarifa da Amazon · Subscription" R$ 0,00 travava o dia;
    Vinicius: "Sim, pode fazer"): linha do extrato de R$ 0,00 sem pedido vira "outro"
    pelo robô. Com dinheiro, desvinculada por pessoa ou fora do extrato: fica."""
    loja, _integ = await _loja(db, make_user)
    d = datetime(2026, 11, 2, 15, tzinfo=UTC)
    zerada = _mov(loja, "ajuste_amazon", d)
    com_dinheiro = _mov(loja, "ajuste_amazon", d + timedelta(hours=1), credito="353.91")
    desvinculada = _mov(loja, "outro", d + timedelta(hours=2))
    desvinculada.vinculado_por = "cairo"
    fatura = _mov(loja, "fatura_tarifa_venda", d + timedelta(hours=3), origem="ml_fatura")
    db.add_all([zerada, com_dinheiro, desvinculada, fatura])
    await db.commit()
    out = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 3, 12, tzinfo=UTC))
    await db.commit()
    assert out["zeradas"] == 1
    for m in (zerada, com_dinheiro, desvinculada, fatura):
        await db.refresh(m)
    assert zerada.classificacao == "outro" and zerada.vinculado_por is None
    assert com_dinheiro.classificacao is None  # dinheiro: alguém tem que ver
    assert desvinculada.classificacao is None  # a pessoa deixou assim
    assert fatura.classificacao is None  # não é linha do extrato
    out2 = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 3, 13, tzinfo=UTC))
    assert "zeradas" not in out2


async def test_fechar_dia_so_ate_ontem_saldo_diferente_exige_motivo_e_reaberto_a_mao_fica(
    db, make_user, auth_as, client
):
    from zoneinfo import ZoneInfo

    from app.models import ConciliacaoDia
    from app.services.conciliacao_jobs import fechar_dias_prontos

    loja, _integ = await _loja(db, make_user)
    movs = await _dia_de_exemplo(db, loja)
    for numero, numeroloja, total, custo in (
        ("301500", "2000018600988674", "48.00", 20.0),
        ("301102", "2000018405611066", "880.98", 500.0),
        ("299520", "2000018737867860", "459.00", 210.0),
    ):
        db.add(
            _pedido_bling(numero, numeroloja, datetime(2026, 10, 1, 12, tzinfo=UTC), total, custo)
        )
    await db.commit()
    quem = await make_user(permissions={"conciliacao": {"view": True, "edit": True}})
    auth_as(quem)
    # hoje (e o futuro) não fecha
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    r = await client.post(f"/api/conciliacao/dias/{hoje}/fechar", params={"loja": "jlas2"})
    assert r.status_code == 422
    # a pendência ganha dono
    r = await client.patch(
        f"/api/conciliacao/movimentos/{movs['pendente'].id}", json={"pedido_bling": "301500"}
    )
    assert r.status_code == 200, r.text
    # saldo informado diferente do calculado (+1,00 na última linha): exige motivo
    r = await client.get("/api/conciliacao/extrato", params={"loja": "jlas2", "dia": "2026-10-13"})
    ultima_id = r.json()["movimentos"][-1]["id"]
    saldo_final = Decimal(str(r.json()["totais"]["saldo_final"]))
    ultima = next(m for m in movs.values() if str(m.id) == ultima_id)
    ultima.saldo_apos = saldo_final + Decimal("1.00")
    await db.commit()
    r = await client.post("/api/conciliacao/dias/2026-10-13/fechar", params={"loja": "jlas2"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "saldo_nao_bate"
    assert abs(r.json()["detail"]["diferenca"]) == 1.0
    r = await client.post(
        "/api/conciliacao/dias/2026-10-13/fechar",
        params={"loja": "jlas2", "motivo": "ajuste da plataforma sem lançamento"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["fechado"]["motivo"] == "ajuste da plataforma sem lançamento"
    # reabrir à mão fica gravado…
    r = await client.post(
        "/api/conciliacao/dias/2026-10-13/reabrir",
        params={"loja": "jlas2", "motivo": "conferir de novo"},
    )
    assert r.status_code == 200 and r.json()["reaberto"]["por"] == "—"
    # …e o robô não refecha, mesmo com tudo casado e batendo
    ultima.saldo_apos = saldo_final
    await db.commit()
    saida = await fechar_dias_prontos(db, loja, maximo_dias=3650)
    assert "2026-10-13" in saida["reabertos_a_mao"] and "2026-10-13" not in saida["fechados"]
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-13"})
    linha = r.json()["lojas"][0]
    assert "dia reaberto por —: conferir de novo" in linha["problemas_dia"]
    # a pessoa fecha: o rastro sai e o robô volta a cuidar do dia
    r = await client.post("/api/conciliacao/dias/2026-10-13/fechar", params={"loja": "jlas2"})
    assert r.status_code == 200 and r.json()["fechado"]["motivo"] is None
    dia = (await db.execute(__import__("sqlalchemy").select(ConciliacaoDia))).scalar_one()
    await db.refresh(dia)
    assert dia.reaberto_por is None and dia.fechado_motivo is None


async def test_linha_nova_em_dia_fechado_reabre_o_dia_pelo_robo(db, make_user):
    from app.models import ConciliacaoDia
    from app.services.conciliacao_shopee import inserir_movimentos

    loja, _integ = await _loja(db, make_user)
    db.add(
        ConciliacaoDia(
            integration_id=loja.integration_id,
            dia=date(2026, 10, 13),
            fechado_em=datetime(2026, 10, 14, 9, tzinfo=UTC),
            fechado_por="cairo@x",
        )
    )
    await db.commit()
    nova = {
        "origem": "mp_extrato",
        "id_externo": "atrasada-1",
        "data": _d13(15),
        "tipo": "credito",
        "descricao": "linha que o relatório trouxe depois",
        "sub_tipo": None,
        "pagamento_id": None,
        "pedido_marketplace": None,
        "pack_id": None,
        "shipping_id": None,
        "pedido_bling": None,
        "bling_id": None,
        "bruto": None,
        "tarifa": None,
        "parcelamento": None,
        "frete": None,
        "cupom": None,
        "credito": Decimal("10.00"),
        "debito": Decimal("0"),
        "saldo_apos": None,
        "descontado_da_venda": None,
        "sku": None,
        "item_id": None,
        "data_aprovacao": None,
        "classificacao": None,
        "vinculado_por": None,
        "vinculado_em": None,
        "raw": {},
    }
    assert await inserir_movimentos(db, loja, [nova]) == 1
    dia = (await db.execute(__import__("sqlalchemy").select(ConciliacaoDia))).scalar_one()
    assert dia.fechado_em is None and dia.reaberto_por == "robô"
    assert dia.reaberto_motivo == "linha nova no extrato"
    # a mesma linha de novo (identidade): nada muda
    dia.reaberto_motivo = None
    await db.commit()
    assert await inserir_movimentos(db, loja, [dict(nova)]) == 0
    assert dia.reaberto_motivo is None


async def test_onde_agir_ignora_finalizado_e_lista_recebido_a_mais_e_fora_da_loja(
    db, make_user, auth_as, client
):
    loja, _integ = await _loja(db, make_user)
    agora = datetime.now(UTC)
    for numero, situacao, etapa in (
        ("1", "estornado_depois", "finalizado"),
        ("2", "recebido_a_mais", "pendencia"),
        ("3", "fora_da_loja", "pendencia"),
        ("4", "sem_venda", "aguardando"),
        ("5", "sem_venda", "pendencia"),
    ):
        db.add(
            ConciliacaoPedido(
                integration_id=loja.integration_id,
                pedido_bling=numero,
                platform=IntegrationPlatform.ML,
                conta="jlas2",
                situacao=situacao,
                etapa=etapa,
                etapa_em=agora,
                ultimo_movimento_em=agora,
                liberado_em=agora,
            )
        )
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-13"})
    assert r.status_code == 200, r.text
    titulos = [a["titulo"] for a in r.json()["agir"]]
    assert "jlas2 · 1 recebido(s) a mais" in titulos
    assert "jlas2 · 1 venda(s) não lida(s) com dinheiro" in titulos
    assert "jlas2 · 1 pedido(s) que saíram da conta" in titulos
    assert not any("estornado" in t for t in titulos)  # finalizado com motivo não cobra
    ped = r.json()["lojas"][0]["pedidos"]
    assert ped["estornados"] == 0 and ped["recebido_a_mais"] == 1 and ped["fora_da_loja"] == 1


async def test_vigia_conciliacao_segura_dia_antigo_aberto(db, make_user, monkeypatch):
    """O vigia olhava só "ontem": dia mais antigo ainda aberto fechava como "sumiu".
    Agora os dias antigos pendentes do bloco "Dias" viram ocorrência e só fecham quando
    o dia deixa de estar pendente."""
    from sqlalchemy import select

    from app.models import OuvidoriaOcorrencia
    from app.services.vigia_conciliacao import ROBO, vigia_conciliacao_run

    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 10, 15))
    await _limpar_ouvidoria(db)
    loja, _integ = await _loja(db, make_user)
    movs = await _dia_de_exemplo(db, loja)  # 13/10 com 1 linha sem dono; 15/10 sem movimento
    loja.ultimo_extrato_em = datetime.now(UTC)
    await db.commit()
    r = await vigia_conciliacao_run(db)
    assert r["itens"] == 2 and r["novas"] == 2 and r["sumiram"] == 0

    async def abertas() -> dict[str, OuvidoriaOcorrencia]:
        rows = (
            (
                await db.execute(
                    select(OuvidoriaOcorrencia).where(
                        OuvidoriaOcorrencia.robo_chave == ROBO,
                        OuvidoriaOcorrencia.fechada_em.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        return {o.chave: o for o in rows}

    ab = await abertas()
    assert set(ab) == {
        "jlas2:extrato:dia=2026-10-13",
        "jlas2:pedidos:etapa=pendencia,reaberto,situacao=estornado_depois",
    }
    antigo = ab["jlas2:extrato:dia=2026-10-13"]
    assert "dia 13/10 ainda aberto" in antigo.titulo and "1 linha(s) sem dono" in antigo.titulo
    assert antigo.link == "/conciliacao?loja=jlas2&visao=extrato&dia=2026-10-13"
    # rodada seguinte: o dia continua aberto → persiste, não "sumiu"
    r = await vigia_conciliacao_run(db)
    assert r["persistem"] == 2 and r["sumiram"] == 0
    # deu destino à linha: o dia some do bloco e a ocorrência fecha como "sumiu"
    movs["pendente"].classificacao = "ajuste"
    await db.commit()
    r = await vigia_conciliacao_run(db)
    assert r["sumiram"] == 1 and set(await abertas()) == {
        "jlas2:pedidos:etapa=pendencia,reaberto,situacao=estornado_depois"
    }
    fechada = (
        await db.execute(
            select(OuvidoriaOcorrencia).where(
                OuvidoriaOcorrencia.chave == "jlas2:extrato:dia=2026-10-13"
            )
        )
    ).scalar_one()
    assert fechada.fechamento == "sumiu"


async def test_rotas_de_escrita_exigem_a_loja(db, make_user, auth_as, client):
    """Sem `loja`, a leitura cai na primeira loja (padrão da tela); a escrita responde 422
    em vez de mexer na primeira loja da lista (16/10, revisão)."""
    loja, _integ = await _loja(db, make_user)
    await _dia_de_exemplo(db, loja)
    auth_as(await make_user(permissions={"conciliacao": {"view": True, "edit": True}}))
    r = await client.get("/api/conciliacao/extrato", params={"dia": "2026-10-13"})
    assert r.status_code == 200 and r.json()["loja"] == "jlas2"
    for metodo, rota, kw in (
        ("POST", "/api/conciliacao/dias/2026-10-13/fechar", {}),
        ("POST", "/api/conciliacao/dias/2026-10-13/reabrir", {}),
        ("POST", "/api/conciliacao/dias/2026-10-13/reabrir", {"params": {"loja": " "}}),
        ("PATCH", "/api/conciliacao/pedidos/301102", {"json": {"conferido": True}}),
    ):
        r = await client.request(metodo, rota, **kw)
        assert r.status_code == 422, (rota, r.text)
        assert r.json()["detail"]["code"] == "informe_a_loja"
    r = await client.patch(
        "/api/conciliacao/pedidos/301102", json={"loja": "jlas2", "conferido": True}
    )
    assert r.status_code == 200, r.text


async def test_sincronizar_e_permissao_de_conciliacao(db, make_user, auth_as, client, monkeypatch):
    """ "Sincronizar" exigia Margem ou Logística em editar: quem só tem Conciliação tomava
    403 e quem só tem Logística enfileirava a rodada (16/10, revisão)."""
    import app.routers.conciliacao as rc

    class _Job:
        job_id = "j1"

    class _Pool:
        async def enqueue_job(self, *_a, **_k):
            return _Job()

    async def pool_falso():
        return _Pool()

    monkeypatch.setattr(rc, "get_arq_pool", pool_falso)
    await _loja(db, make_user)
    auth_as(await make_user(permissions={"logistica": {"view": True, "edit": True}}))
    r = await client.post("/api/conciliacao/lojas/jlas2/sincronizar")
    assert r.status_code == 403
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.post("/api/conciliacao/lojas/jlas2/sincronizar")
    assert r.status_code == 403
    auth_as(await make_user(permissions={"conciliacao": {"view": True, "edit": True}}))
    r = await client.post("/api/conciliacao/lojas/jlas2/sincronizar")
    assert r.status_code == 200, r.text
    assert r.json() == {"conta": "jlas2", "job_id": "j1", "enfileirado": True}


async def test_carga_inicial_intervalo_invalido_da_422(db, make_user, auth_as, client):
    auth_as(await make_user(permissions={"conciliacao": {"view": True, "edit": True}}))
    for corpo in ({"intervalo_min": "abc"}, {"intervalo_outras_seg": -5}, {"intervalo_min": "nan"}):
        r = await client.post("/api/conciliacao/carga-inicial", json=corpo)
        assert r.status_code == 422, (corpo, r.text)
        assert r.json()["detail"]["code"] == "parametro_invalido"


async def test_recalculo_do_clique_entra_na_trava_da_loja(
    db, make_user, auth_as, client, monkeypatch
):
    """Vincular/classificar recalculava fora da trava da rodada (16/10, revisão): com a
    rodada no meio do caminho o clique responde 409; e enquanto o clique segura a trava,
    o `pg_try_advisory_xact_lock` da rodada falha (ela pula a loja)."""
    from sqlalchemy import text

    import app.db as _db
    from app.services import conciliacao_jobs as jobs
    from app.services.advisory_lock import SYNC_NAMESPACE

    monkeypatch.setattr(jobs, "ESPERA_TRAVA_CLIQUE", "300ms")
    loja, _integ = await _loja(db, make_user)
    movs = await _dia_de_exemplo(db, loja)
    auth_as(await make_user(permissions={"conciliacao": {"view": True, "edit": True}}))
    pend = movs["pendente"]
    chave = {"ns": SYNC_NAMESPACE, "key": jobs._lock_key(loja.integration_id)}
    async with _db.SessionLocal() as rodada:
        got = (
            await rodada.execute(text("SELECT pg_try_advisory_xact_lock(:ns, :key)"), chave)
        ).scalar()
        assert got is True
        r = await client.patch(
            f"/api/conciliacao/movimentos/{pend.id}", json={"classificacao": "ajuste"}
        )
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["code"] == "rodada_em_andamento"
        await rodada.rollback()
    r = await client.patch(
        f"/api/conciliacao/movimentos/{pend.id}", json={"classificacao": "ajuste"}
    )
    assert r.status_code == 200, r.text
    # o helper direto: com a trava do clique aberta, a rodada não entra
    await jobs.trava_da_loja(db, loja.integration_id)
    async with _db.SessionLocal() as rodada:
        got = (
            await rodada.execute(text("SELECT pg_try_advisory_xact_lock(:ns, :key)"), chave)
        ).scalar()
        assert got is False
    await db.commit()


async def test_fechamento_do_mes_corrente_corta_em_ontem(
    db, make_user, auth_as, client, monkeypatch
):
    """O mês corrente somava até hoje contra o saldo final de ontem (16/10, revisão):
    agora vendas, caixa e dias param no mesmo dia (ontem)."""
    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 10, 13))
    loja, _integ = await _loja(db, make_user)
    await _dia_de_exemplo(db, loja)  # 13/10 fecha em 200,46
    hoje = _mov(loja, "credito", datetime(2026, 10, 14, 12, tzinfo=UTC), credito="50.00")
    hoje.saldo_apos = Decimal("250.46")
    hoje.classificacao = "ajuste"
    db.add(hoje)
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.get("/api/conciliacao/fechamento", params={"loja": "jlas2", "mes": "2026-10"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["ate"] == "2026-10-31" and corpo["ate_corte"] == "2026-10-13"
    assert corpo["caixa"]["linhas"] == 5 and [d["dia"] for d in corpo["dias"]] == ["2026-10-13"]
    assert corpo["caixa"]["saldo_inicial"] == 0.81 and corpo["caixa"]["saldo_final"] == 200.46
    assert corpo["caixa"]["movimento_liquido"] == 199.65 and corpo["caixa"]["bate"] is True


async def test_fechamento_excel_texto_nao_vira_formula(db, make_user, auth_as, client):
    from io import BytesIO

    from openpyxl import load_workbook

    from app.models import ConciliacaoDia

    loja, _integ = await _loja(db, make_user)
    await _dia_de_exemplo(db, loja)
    db.add(
        ConciliacaoDia(
            integration_id=loja.integration_id,
            dia=date(2026, 10, 13),
            fechado_em=datetime.now(UTC),
            fechado_por="=cmd|' /C calc'!A0\x01",
        )
    )
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.post(
        "/api/conciliacao/fechamento.xlsx", params={"loja": "jlas2", "mes": "2026-10"}
    )
    assert r.status_code == 200, r.text
    por = load_workbook(BytesIO(r.content))["Dias"]["G2"]
    assert por.value == "=cmd|' /C calc'!A0" and por.data_type == "s"


async def test_dinheiro_na_conta_usa_a_ancora_do_dia_anterior(db, make_user):
    """kia (ml) 10/10: reserva e pagamento no mesmo segundo; sem a âncora do fechamento da
    véspera a última linha saía trocada e "na conta" mostrava 0 em vez de 100 (16/10)."""
    from uuid import UUID

    from app.routers.conciliacao import _dinheiro_da_loja

    loja, _integ = await _loja(db, make_user)
    vespera = _mov(loja, "credito", datetime(2026, 10, 12, 15, tzinfo=UTC), credito="100.00")
    vespera.saldo_apos = Decimal("100.00")
    vespera.classificacao = "ajuste"
    quando = datetime(2026, 10, 13, 17, 21, 6, tzinfo=UTC)
    reserva = _mov(loja, "reserva_disputa", quando, debito="100.00")
    reserva.saldo_apos = Decimal("0.00")
    reserva.classificacao = "ajuste"
    reserva.id = UUID("00000000-0000-0000-0000-000000000002")
    pagamento = _mov(loja, "venda_liberada", quando, credito="100.00")
    pagamento.saldo_apos = Decimal("100.00")
    pagamento.classificacao = "ajuste"
    pagamento.id = UUID("00000000-0000-0000-0000-000000000001")
    db.add_all([vespera, reserva, pagamento])
    await db.commit()
    dinheiro = await _dinheiro_da_loja(db, loja)
    # âncora 100 → reserva (100 − 100 = 0) e depois o pagamento (0 + 100 = 100): na conta 100
    assert dinheiro["na_conta"] == 100.0


def test_centavos_sem_liberacao_sao_pendencia_e_frete_cancelado_nao_e_alarme():
    """16/10 à noite (Vinicius: "se a Shopee cobrou não pode finalizar"): −0,49 sem nada
    liberado é diferença — pendência, não "venda desfeita"; frete + frete cancelado
    (líquido 0) não é "entrou X"; "nada liberou e saiu X" marca nada_liberou (sem zerar custo)."""
    loja = ConciliacaoLoja(platform=IntegrationPlatform.ML, conta="x", inicio=date(2026, 10, 1))
    loja.integration_id = None
    base = {
        "agora": datetime(2026, 10, 15, 12, tzinfo=UTC),
        "data_pedido": datetime(2026, 10, 10, 12, tzinfo=UTC),
        "bling_total": Decimal("100.00"),
        "venda": None,
        "previsao": None,
        "fatura": {},
    }
    d = datetime(2026, 10, 12, 12, tzinfo=UTC)
    centavos = _mov(loja, "estorno", d, debito="0.49")
    out = calc.situacao_do_pedido(movs_extrato=[centavos], **base)
    assert out["situacao"] == "estornado_depois" and out["motivo"] == "nada liberou e saiu 0.49"
    assert out["zero_a_zero"] is False and out["nada_liberou"] is True
    frete = _mov(loja, "frete", d, debito="10.00")
    frete_volta = _mov(loja, "frete_cancelado", d, credito="10.00")
    out = calc.situacao_do_pedido(movs_extrato=[frete, frete_volta], **base)
    assert out["situacao"] == "aguardando"  # só frete mexeu: nem alarme, nem "desfeita"


_LINHA_SEM_NOME = {
    # marquezini 301744 (19/10, revisão): o ML liberou a venda com essa descrição
    "DATE": "2026-10-18T10:11:49.000-03:00",
    "SOURCE_ID": "181990011223",
    "RECORD_TYPE": "release",
    "DESCRIPTION": "fee_for_divergence_in_package_dimensions",
    "NET_CREDIT_AMOUNT": "563.41",
    "NET_DEBIT_AMOUNT": "0.00",
    "GROSS_AMOUNT": "830.00",
    "MP_FEE_AMOUNT": "-98.88",
    "FINANCING_FEE_AMOUNT": "0.00",
    "SHIPPING_FEE_AMOUNT": "-67.88",
    "ORDER_ID": "2000018829258112",
    "BALANCE_AMOUNT": "11016.89",
}


def test_liberacao_com_descricao_desconhecida_e_venda_liberada_e_dif_aparece():
    """19/10 (revisão): linha `release` com crédito, bruto e nº da venda é liberação mesmo
    com descrição que o painel não conhece — o pedido compara o valor ("a menos 36,15",
    com a descrição no motivo) em vez de "nada liberou e entrou 563,41 (a mais)". E a
    coluna Dif. passa a existir também em estornado depois / nada liberou e mexeu."""
    m = ext.linha_para_movimento(_LINHA_SEM_NOME)
    assert m["tipo"] == "venda_liberada"
    assert m["descricao"] == "fee_for_divergence_in_package_dimensions"
    assert m["bruto"] == Decimal("830.00") and m["credito"] == Decimal("563.41")
    # débito desconhecido, ou crédito sem nº da venda / sem bruto, continua "outro"
    debito = {**_LINHA_SEM_NOME, "NET_CREDIT_AMOUNT": "0.00", "NET_DEBIT_AMOUNT": "5.00"}
    assert ext.linha_para_movimento(debito)["tipo"] == "outro"
    assert ext.linha_para_movimento({**_LINHA_SEM_NOME, "ORDER_ID": ""})["tipo"] == "outro"
    assert ext.linha_para_movimento({**_LINHA_SEM_NOME, "GROSS_AMOUNT": "0.00"})["tipo"] == "outro"

    loja = ConciliacaoLoja(platform=IntegrationPlatform.ML, conta="x", inicio=date(2026, 10, 1))
    loja.integration_id = None
    base = {
        "agora": datetime(2026, 10, 19, 12, tzinfo=UTC),
        "data_pedido": datetime(2026, 10, 6, 12, tzinfo=UTC),
        "bling_total": Decimal("830.00"),
        "previsao": None,
        "fatura": {},
    }
    # a venda como a Margem guarda: tarifa 156,56 (= MP_FEE 98,88 + parcelamento 57,68),
    # frete 67,88, cupom 6,00 → 599,56; o MP liberou 563,41: tirou 42,15 "a mais"
    # (divergência de dimensões) e não cobrou o cupom de 6,00 → a menos 36,15
    venda = MarketplaceOrderFinancial(
        gross_amount=Decimal("830.00"),
        net_amount=Decimal("599.56"),
        fee_amount=Decimal("156.56"),
        freight_amount=Decimal("67.88"),
        discount_amount=Decimal("6.00"),
        raw={},
    )
    lib = _mov(
        loja,
        "venda_liberada",
        datetime(2026, 10, 18, 13, 11, tzinfo=UTC),
        credito="563.41",
        tarifa="-98.88",
        parcelamento="-57.68",
        frete="-67.88",
        pedido_mkt="2000018829258112",
    )
    lib.descricao = "fee_for_divergence_in_package_dimensions"
    lib.bruto = Decimal("830.00")
    lib.cupom = Decimal("0.00")
    out = calc.situacao_do_pedido(movs_extrato=[lib], venda=venda, **base)
    assert out["situacao"] == "recebido_a_menos"
    assert out["dif_previsto_recebido"] == Decimal("-36.15")
    assert out["liberado_valor"] == Decimal("563.41")
    # 19/10 (Vinicius): tarifa 156,56 = 98,88 + 57,68 — não é "cobrou a menos"; o motivo
    # diz de onde veio a diferença de verdade
    assert out["motivo"] == (
        "liberada pelo ML como «fee_for_divergence_in_package_dimensions» · "
        "cupom cobrado 0.00 × previsto 6.00 · outros descontos no extrato -42.15"
    )
    assert calc.outros_descontos_do_extrato([lib]) == Decimal("-42.15")

    # Dif. em "estornado depois": liberou 100, mediação de 100 no dia seguinte → −100,00
    d = datetime(2026, 10, 12, 12, tzinfo=UTC)
    venda100 = MarketplaceOrderFinancial(
        gross_amount=Decimal("120"), net_amount=Decimal("100"), fee_amount=Decimal("20"), raw={}
    )
    lib2 = _mov(loja, "venda_liberada", d, credito="100.00", pedido_mkt="2000018")
    med = _mov(loja, "mediacao", d + timedelta(days=1), debito="100.00", pedido_mkt="2000018")
    out = calc.situacao_do_pedido(movs_extrato=[lib2, med], venda=venda100, **base)
    assert out["situacao"] == "estornado_depois"
    assert out["dif_previsto_recebido"] == Decimal("-100.00")
    # Dif. em "nada liberou e entrou X" (compensação da Shopee de 773,47 × previsto 769,98)
    comp = _mov(loja, "outro", d, credito="773.47")
    venda_sh = MarketplaceOrderFinancial(
        gross_amount=Decimal("929.61"),
        net_amount=Decimal("769.98"),
        fee_amount=Decimal("59.74"),
        raw={},
    )
    out = calc.situacao_do_pedido(movs_extrato=[comp], venda=venda_sh, **base)
    assert out["situacao"] == "recebido_a_mais"
    assert out["dif_previsto_recebido"] == Decimal("3.49")
    # venda desfeita continua sem Dif. (não há previsto a cobrar)
    out = calc.situacao_do_pedido(
        movs_extrato=[lib2, med],
        venda=MarketplaceOrderFinancial(
            gross_amount=Decimal("120"),
            net_amount=Decimal("0"),
            fee_amount=Decimal("20"),
            refund_amount=Decimal("120"),
            raw={},
        ),
        **base,
    )
    assert out["situacao"] == "cancelado" and out["dif_previsto_recebido"] is None


def test_reserva_retida_no_pedido_e_em_disputa_e_o_par_fechado_e_bateu():
    """19/10 (revisão): Poofy (ml) 301722 liberou 182,15 e no mesmo segundo o MP reteve
    182,15 por reclamação — não é "bateu": é "em disputa" (pendência, sem finalizar
    sozinho). Reserva que volta = bateu; reserva que volta e vira mediação = estornado."""
    loja = ConciliacaoLoja(platform=IntegrationPlatform.ML, conta="x", inicio=date(2026, 10, 1))
    loja.integration_id = None
    agora = datetime(2026, 10, 19, 12, tzinfo=UTC)
    base = {
        "agora": agora,
        "data_pedido": datetime(2026, 10, 13, 12, tzinfo=UTC),
        "bling_total": Decimal("346.00"),
        "previsao": None,
        "fatura": {},
    }
    venda = MarketplaceOrderFinancial(
        gross_amount=Decimal("346.00"),
        net_amount=Decimal("182.15"),
        fee_amount=Decimal("51.90"),
        freight_amount=Decimal("111.95"),
        raw={},
    )
    d = datetime(2026, 10, 16, 20, 22, tzinfo=UTC)
    lib = _mov(
        loja, "venda_liberada", d, credito="182.15", pedido_mkt="2000018828084180", pagamento="181"
    )
    res = _mov(
        loja, "reserva_disputa", d, debito="182.15", pedido_mkt="2000018828084180", pagamento="181"
    )
    out = calc.situacao_do_pedido(movs_extrato=[lib, res], venda=venda, **base)
    assert out["situacao"] == "em_disputa" and out["retido"] == Decimal("182.15")
    assert out["motivo"] == "182.15 retido em reserva por reclamação/estorno"
    assert out["recebido"] == Decimal("182.15") and out["dif_previsto_recebido"] == Decimal("0.00")
    etapa = calc.etapa_do_pedido(
        agora=agora,
        atual=None,
        situacao="em_disputa",
        ultimo_movimento_em=d,
        zero_a_zero=False,
        com_dinheiro=True,
    )
    assert etapa["etapa"] == "pendencia" and etapa["bateu_em"] is None
    # a reserva voltou: bateu, nada retido
    volta = _mov(loja, "reserva_disputa", d + timedelta(days=2), credito="182.15", pagamento="181")
    out = calc.situacao_do_pedido(movs_extrato=[lib, res, volta], venda=venda, **base)
    assert out["situacao"] == "bateu" and out["retido"] == Decimal("0.00")
    # reclamação perdida: a reserva volta e a mediação tira → estornado depois, Dif. −182,15
    med = _mov(loja, "mediacao", d + timedelta(days=2), debito="182.15", pagamento="181")
    out = calc.situacao_do_pedido(movs_extrato=[lib, res, volta, med], venda=venda, **base)
    assert out["situacao"] == "estornado_depois" and out["retido"] == Decimal("0.00")
    assert out["dif_previsto_recebido"] == Decimal("-182.15")
    # recebido a menos COM reserva aberta: a situação pior fica, o retido vai pro motivo
    menos = _mov(
        loja, "venda_liberada", d, credito="150.00", pedido_mkt="2000018828084180", pagamento="181"
    )
    out = calc.situacao_do_pedido(movs_extrato=[menos, res], venda=venda, **base)
    assert out["situacao"] == "recebido_a_menos" and out["retido"] == Decimal("182.15")
    assert out["motivo"].endswith("182.15 retido em reserva por reclamação/estorno")
    # reserva pro saque não é dinheiro retido do pedido
    saque = _mov(loja, "reserva_saque", d, debito="9147.00", pagamento="999")
    out = calc.situacao_do_pedido(movs_extrato=[lib, saque], venda=venda, **base)
    assert out["situacao"] == "bateu" and out["retido"] == Decimal("0.00")


async def test_extrato_e_raio_x_mostram_a_reserva_retida_e_escondem_so_o_par(
    db, make_user, auth_as, client
):
    """19/10 (revisão): injox (ml) 15/10 — a única linha pendente do dia (reserva sem dono)
    estava escondida como "vão e voltam, somam zero". `reserva_aberta` diz à tela o que
    pode esconder (par fechado) e o que tem que aparecer (retida ou sem dono)."""
    loja, _integ = await _loja(db, make_user)
    d = _d13(10)
    par_saida = _mov(
        loja,
        "reserva_disputa",
        d,
        debito="100.00",
        pagamento="p1",
        pedido_mkt="2000018405611066",
        pedido_bling="301102",
    )
    par_volta = _mov(
        loja,
        "reserva_disputa",
        d + timedelta(hours=1),
        credito="100.00",
        pagamento="p1",
        pedido_mkt="2000018405611066",
        pedido_bling="301102",
    )
    retida = _mov(loja, "reserva_disputa", d + timedelta(hours=2), debito="367.48", pagamento="p2")
    # mesmo pagamento com DUAS reclamações: a primeira voltou (ontem), a segunda ficou —
    # só a segunda é retida (a soma do grupo marcaria as três)
    antiga_saida = _mov(
        loja, "reserva_disputa", d - timedelta(days=1), debito="50.00", pagamento="p4"
    )
    antiga_volta = _mov(
        loja, "reserva_disputa", d - timedelta(hours=20), credito="50.00", pagamento="p4"
    )
    segunda = _mov(loja, "reserva_disputa", d + timedelta(hours=4), debito="50.00", pagamento="p4")
    # saída e volta no MESMO segundo (kia (ml) 16/10 12:21): par fechado, nada retido
    mesmo_seg_volta = _mov(
        loja, "reserva_disputa", d + timedelta(hours=5), credito="55.54", pagamento="p5"
    )
    mesmo_seg_saida = _mov(
        loja, "reserva_disputa", d + timedelta(hours=5), debito="55.54", pagamento="p5"
    )
    # retida de um pedido "em disputa" (a volta, se vier, cai noutro dia)
    presa = _mov(
        loja,
        "reserva_disputa",
        d + timedelta(hours=3),
        debito="182.15",
        pagamento="p3",
        pedido_mkt="2000018828084180",
        pedido_bling="301722",
    )
    db.add_all(
        [
            par_saida,
            par_volta,
            retida,
            presa,
            antiga_saida,
            antiga_volta,
            segunda,
            mesmo_seg_volta,
            mesmo_seg_saida,
        ]
    )
    db.add(await _pedido_conciliado(loja))  # 301102 bateu
    db.add(
        await _pedido_conciliado(
            loja,
            pedido_bling="301722",
            numeroloja="2000018828084180",
            situacao="em_disputa",
            etapa="pendencia",
            recebido=Decimal("182.15"),
        )
    )
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.get("/api/conciliacao/extrato", params={"loja": "jlas2", "dia": "2026-10-13"})
    assert r.status_code == 200, r.text
    por_id = {m["id"]: m for m in r.json()["movimentos"]}
    assert por_id[str(par_saida.id)]["reserva_aberta"] is False
    assert por_id[str(par_volta.id)]["reserva_aberta"] is False
    assert por_id[str(retida.id)]["reserva_aberta"] is True
    assert por_id[str(retida.id)]["status"] == "pendente"
    assert por_id[str(presa.id)]["reserva_aberta"] is True
    assert por_id[str(presa.id)]["status"] == "divergente"  # a linha que prende o dinheiro
    assert por_id[str(segunda.id)]["reserva_aberta"] is True  # a 2ª reclamação ficou
    assert por_id[str(mesmo_seg_saida.id)]["reserva_aberta"] is False
    assert por_id[str(mesmo_seg_volta.id)]["reserva_aberta"] is False
    r_ontem = await client.get(
        "/api/conciliacao/extrato", params={"loja": "jlas2", "dia": "2026-10-12"}
    )
    ontem = {m["id"]: m for m in r_ontem.json()["movimentos"]}
    assert ontem[str(antiga_saida.id)]["reserva_aberta"] is False  # a 1ª voltou
    assert ontem[str(antiga_volta.id)]["reserva_aberta"] is False
    rx = await client.get("/api/conciliacao/pedidos/301722", params={"loja": "jlas2"})
    assert rx.status_code == 200, rx.text
    flags = {m["id"]: m["reserva_aberta"] for m in rx.json()["movimentos"]}
    assert flags[str(presa.id)] is True
    rx2 = await client.get("/api/conciliacao/pedidos/301102", params={"loja": "jlas2"})
    flags2 = {m["id"]: m["reserva_aberta"] for m in rx2.json()["movimentos"]}
    assert flags2[str(par_saida.id)] is False and flags2[str(par_volta.id)] is False


def _linha_mp(loja, hora: str, tipo: str, credito: str, debito: str, saldo: str, **kw):
    m = _mov(
        loja,
        tipo,
        datetime.fromisoformat(f"2026-10-16T{hora}-03:00"),
        credito=credito,
        debito=debito,
        **kw,
    )
    m.saldo_apos = Decimal(saldo)
    return m


def test_fatura_paga_com_o_segurado_nao_desconta_duas_vezes_e_linha_faltando_continua_aparecendo():
    """19/10 (revisão): kia (ml) 16/10 e aguiar2 16/10 — a fatura do ML cobrada do saldo
    vem com o valor inteiro mesmo quando foi paga com o "segurado pra dívida"; o saldo
    só cai pela parte que saiu do disponível. O dia acusava "saldo não bate" sem
    nenhuma linha pra classificar. A parte paga com o segurado é aceita só até o que
    foi segurado no dia: linha faltando continua aparecendo como diferença."""
    from app.routers.conciliacao import _ordena_dia, _totais_do_dia

    loja = ConciliacaoLoja(platform=IntegrationPlatform.ML, conta="x", inicio=date(2026, 10, 1))
    loja.integration_id = None
    # kia (ml) 16/10 18:52:18 — três linhas no mesmo segundo
    venda = _linha_mp(
        loja, "18:52:18", "venda_liberada", "362.32", "0", "362.32", pagamento="21519"
    )
    segurado = _linha_mp(loja, "18:52:18", "cobranca_divida", "0", "362.32", "0", pagamento="39498")
    fatura = _linha_mp(loja, "18:52:18", "fatura_cobrada", "0", "362.32", "0", pagamento="vp41w")
    ordem = _ordena_dia([fatura, segurado, venda], Decimal("0"))
    assert [m.tipo for m in ordem] == ["venda_liberada", "cobranca_divida", "fatura_cobrada"]
    assert [m.pago_com_reserva for m in ordem] == [Decimal("0"), Decimal("0"), Decimal("362.32")]
    t = _totais_do_dia(ordem, Decimal("0"))
    assert t["debitos"] == 724.64 and t["fatura_paga_com_reserva"] == 362.32
    assert t["saldo_final"] == 0.0 and t["saldo_informado"] == 0.0 and t["diferenca"] == 0.0
    # aguiar2 16/10 12:51:04 — fatura 731,76: 360,54 com o segurado, 371,22 do disponível
    venda2 = _linha_mp(
        loja, "12:51:04", "venda_liberada", "360.54", "0", "360.54", pagamento="93082"
    )
    segurado2 = _linha_mp(
        loja, "12:51:04", "cobranca_divida", "0", "360.54", "0", pagamento="94717"
    )
    fatura2 = _linha_mp(
        loja, "12:51:04", "fatura_cobrada", "0", "731.76", "-371.22", pagamento="0qak1"
    )
    # 14:42:53 — o débito é coberto pela venda; o segurado vai e volta
    seg3 = _linha_mp(
        loja, "14:42:53", "cobranca_divida", "0", "371.22", "-371.22", pagamento="94717"
    )
    venda3 = _linha_mp(loja, "14:42:53", "venda_liberada", "371.22", "0", "0", pagamento="98419")
    seg4 = _linha_mp(loja, "14:42:55", "cobranca_divida", "371.22", "0", "0", pagamento="94717")
    ordem = _ordena_dia([fatura2, seg3, segurado2, venda3, venda2, seg4], Decimal("0"))
    assert [m.tipo for m in ordem[:3]] == ["venda_liberada", "cobranca_divida", "fatura_cobrada"]
    assert ordem[2].pago_com_reserva == Decimal("360.54")
    assert [m.saldo_apos for m in ordem[3:5]] == [
        Decimal("0"),
        Decimal("-371.22"),
    ]  # venda antes do segurado
    t = _totais_do_dia(ordem, Decimal("0"))
    assert t["fatura_paga_com_reserva"] == 360.54 and t["diferenca"] == 0.0
    assert t["saldo_final"] == 0.0 and t["saldo_informado"] == 0.0
    # linha faltando (a venda de 362,32 não veio): a fatura NÃO "explica" o buraco — a
    # diferença continua aparecendo
    ordem = _ordena_dia([fatura, segurado], Decimal("0"))
    t = _totais_do_dia(ordem, Decimal("0"))
    assert t["fatura_paga_com_reserva"] == 0.0 and t["diferenca"] == 724.64
    # fatura sem segurado no dia e saldo que não cai: diferença (nada a consumir)
    so_fatura = _linha_mp(loja, "04:29:31", "fatura_cobrada", "0", "377.27", "377.27")
    t = _totais_do_dia(_ordena_dia([so_fatura], Decimal("377.27")), Decimal("377.27"))
    assert t["diferenca"] == 377.27 and t["fatura_paga_com_reserva"] == 0.0
    # fatura cobrada direto (mega 15/10): saldo cai inteiro, nada com o segurado
    direta = _linha_mp(loja, "04:29:31", "fatura_cobrada", "0", "377.27", "0")
    t = _totais_do_dia(_ordena_dia([direta], Decimal("377.27")), Decimal("377.27"))
    assert t["diferenca"] == 0.0 and t["fatura_paga_com_reserva"] == 0.0


async def test_previsto_de_antes_da_liberacao_fica_guardado_e_a_mudanca_aparece(db, make_user):
    """19/10 (revisão): Jlas 301039 — a Margem dizia 1.604,51, a Shopee liberou 1.583,99
    e releu a conta (afiliados 18,00 + serviço 2,52 só na liberação): o previsto virava
    1.583,99, "bateu", e os 20,52 sumiam. Agora o previsto de antes fica guardado e a
    mudança aparece no motivo e no Raio-X; o pedido continua "bateu"."""
    loja, integ = await _loja(db, make_user)
    agora = datetime(2026, 10, 15, 12, tzinfo=UTC)
    db.add(
        _pedido_bling(
            "301039", "2000019000000001", datetime(2026, 10, 2, 12, tzinfo=UTC), "1900.00", 900.0
        )
    )
    fin = _fin(
        integ.id, "2000019000000001", gross="1900.00", fee="295.49", freight="0", net="1604.51"
    )
    db.add(fin)
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=agora)
    await db.commit()
    p = (
        await db.execute(
            __import__("sqlalchemy")
            .select(ConciliacaoPedido)
            .where(ConciliacaoPedido.pedido_bling == "301039")
        )
    ).scalar_one()
    assert p.situacao == "aguardando" and p.venda_liquido == Decimal("1604.51")
    assert p.previsto_na_venda is None
    # liberou 1.583,99 e a Margem releu a conta: líquido 1.583,99
    db.add(
        _mov(
            loja,
            "venda_liberada",
            datetime(2026, 10, 14, 12, tzinfo=UTC),
            credito="1583.99",
            pedido_mkt="2000019000000001",
        )
    )
    fin.net_amount = Decimal("1583.99")
    fin.fee_amount = Decimal("316.01")
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=agora)
    await db.commit()
    await db.refresh(p)
    assert p.situacao == "bateu" and p.venda_liquido == Decimal("1583.99")
    assert p.previsto_na_venda == Decimal("1604.51")
    assert (
        p.motivo == "a plataforma mudou a conta em -20.52 na liberação (previsto na venda 1604.51)"
    )
    # rodada seguinte: o previsto de antes não é sobrescrito
    await calc.recalcular_loja(db, loja, agora=agora + timedelta(days=1))
    await db.commit()
    await db.refresh(p)
    assert p.previsto_na_venda == Decimal("1604.51") and "-20.52" in p.motivo


async def test_resumo_quadro_cobrancas_da_plataforma_sem_pedido(
    db, make_user, auth_as, client, monkeypatch
):
    """19/10 (Vinicius): o que a plataforma tira SEM pedido (imposto, Ads, penalidade,
    fatura do ML) não entra no resultado dos pedidos e tinha que aparecer em algum lugar
    — quadro no Resumo, pela data do movimento, com o que ainda está sem dono à parte."""
    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 10, 15))
    loja, _integ = await _loja(db, make_user)
    d = datetime(2026, 10, 10, 15, tzinfo=UTC)
    imposto = _mov(loja, "imposto", d, debito="2.57")
    imposto.classificacao = "imposto"
    ads = _mov(loja, "publicidade", d, debito="2000.00")
    ads.classificacao = "publicidade"
    penalidade = _mov(loja, "ajuste_shopee", d, debito="250.00")  # sem dono
    devolvido = _mov(loja, "ajuste_shopee", d, credito="100.00")  # pessoa classificou
    devolvido.classificacao, devolvido.vinculado_por = "ajuste", "cairo"
    fatura = _mov(loja, "fatura_cobrada", d, debito="362.32")
    fatura.classificacao = "fatura_ml"
    fatura.raw = {"_pago_com_reserva": "362.32"}
    segurado = _mov(loja, "cobranca_divida", d, debito="362.32")
    segurado.classificacao = "fatura_ml"
    fatura_direta = _mov(loja, "fatura_cobrada", d + timedelta(days=1), debito="377.27")
    fatura_direta.classificacao = "fatura_ml"
    # 09/11: o Product Ads do ML vem das linhas da fatura, pela data da cobrança
    ads_ml = _mov(loja, "fatura_publicidade", d, debito="45.10", origem="ml_fatura")
    ads_ml.classificacao = "publicidade"
    # cobrança da fatura (não Ads) não entra: já saiu da venda
    tarifa_ml = _mov(loja, "fatura_tarifa_venda", d, debito="80.00", origem="ml_fatura")
    # segurado pra dívida que o robô soltou (maior que a fatura): sem dono
    segurado_solto = _mov(loja, "cobranca_divida", d + timedelta(days=1), debito="1000.00")
    antes_entrou = _mov(loja, "venda_liberada", d, credito="500.00", pedido_bling="290000")
    antes_entrou.classificacao = "anterior_ao_inicio"
    antes_saiu = _mov(loja, "mediacao", d, debito="200.00", pedido_bling="290000")
    antes_saiu.classificacao = "anterior_ao_inicio"
    # fora do quadro: saque, reserva vai-e-volta, venda com pedido do painel
    saque = _mov(loja, "saque", d, debito="5000.00")
    saque.classificacao = "saque"
    reserva = _mov(loja, "reserva_disputa", d, debito="80.00")
    reserva.classificacao = "reserva"
    venda = _mov(loja, "venda_liberada", d, credito="610.65", pedido_bling="301102")
    db.add_all(
        [
            imposto,
            ads,
            penalidade,
            devolvido,
            fatura,
            segurado,
            fatura_direta,
            ads_ml,
            tarifa_ml,
            segurado_solto,
            antes_entrou,
            antes_saiu,
            saque,
            reserva,
            venda,
        ]
    )
    db.add(await _pedido_conciliado(loja))
    loja.ultimo_extrato_em = datetime.now(UTC)
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-15"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    esperado = {
        "publicidade": 2045.1,  # recarga 2.000 + Product Ads do ML 45,10 (da fatura)
        # 250 tirados − 100 devolvidos + 1.000 segurado sem dono + 2,57 classificado
        # "imposto" à mão antes de a opção sair (09/11); o pagamento da fatura do ML
        # (362,32 + 377,27) não entra: é o Ads já contado (09/11)
        "penalidades": 1152.57,
        "penalidades_linhas": 4,
        "sem_dono": 2,
        "sem_dono_valor": 1250.0,
        "anteriores_entrou": 500.0,
        "anteriores_saiu": 200.0,
        "anteriores_linhas": 2,
        # 19/11 (tarefa 14): a linha informativa do rateio de despesa (fora do total)
        "rateado": 0.0,
        "rateado_linhas": 0,
    }
    assert corpo["lojas"][0]["cobrancas"] == esperado
    assert corpo["por_plataforma"]["ml"]["cobrancas"] == esperado
    assert corpo["empresa"]["cobrancas"] == esperado
    # bloco Dias: a coluna "Cobranças extras (sem pedido)" do dia 10 e do dia 11
    por_dia = {x["dia"]: x["cobrancas_extras"] for x in corpo["dias"]}
    assert por_dia["2026-10-10"] == {
        "total": 2197.67,  # 2.045,10 + 150 + 2,57
        "sem_dono": 1,
        "publicidade": 2045.1,
        "penalidades": 152.57,
    }
    assert por_dia["2026-10-11"]["total"] == 1000.0 and por_dia["2026-10-11"]["sem_dono"] == 1
    assert por_dia["2026-10-12"]["total"] == 0.0
    # bloco "Resultado do mês" (ainda escondido na tela): o pedido 301102 liberou em 10/10
    rm = corpo["lojas"][0]["resultado_mes"]
    assert rm == {
        "entrou_pedidos_mes": 610.65,
        "saques": 5000.0,
        "liberados": 1,
        "liberados_recebido": 610.65,
        "liberados_custo": 500.0,
        "liberados_reembolso": 0.0,
        "liberados_frete_pago": 0.0,
        "liberados_sobrou": 110.65,
        # 19/11 (tarefa 14): o rateio de despesa dos liberados e o dos cancelados, à parte
        "liberados_rateio": 0.0,
        "cancelados_rateio": 0.0,
        "cancelados_rateio_pedidos": 0,
    }
    assert (
        corpo["empresa"]["resultado_mes"] == rm
        and corpo["por_plataforma"]["ml"]["resultado_mes"] == rm
    )


async def test_recalculo_grava_quanto_da_fatura_foi_pago_com_o_segurado(db, make_user):
    """A conta do Extrato do dia (kia (ml) 16/10 18:52) fica gravada na linha da fatura
    (raw._pago_com_reserva) pra o quadro do Resumo não contar duas vezes."""
    loja, _integ = await _loja(db, make_user)
    venda = _linha_mp(
        loja, "18:52:18", "venda_liberada", "362.32", "0", "362.32", pagamento="21519"
    )
    segurado = _linha_mp(loja, "18:52:18", "cobranca_divida", "0", "362.32", "0", pagamento="39498")
    segurado.classificacao = "fatura_ml"
    fatura = _linha_mp(loja, "18:52:18", "fatura_cobrada", "0", "362.32", "0", pagamento="vp41w")
    fatura.classificacao = "fatura_ml"
    direta = _linha_mp(loja, "04:29:31", "fatura_cobrada", "0", "377.27", "0")
    direta.classificacao = "fatura_ml"
    db.add_all([venda, segurado, fatura, direta])
    db.add(
        _pedido_bling(
            "301102", "2000018405611066", datetime(2026, 10, 1, 12, tzinfo=UTC), "880.98", 500.0
        )
    )
    await db.commit()
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 19, 12, tzinfo=UTC))
    await db.commit()
    assert res["pago_com_reserva_gravado"] == 2
    await db.refresh(fatura)
    await db.refresh(direta)
    assert fatura.raw["_pago_com_reserva"] == "362.32"
    assert direta.raw["_pago_com_reserva"] == "0.00"
    # rodada seguinte: nada muda
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 19, 13, tzinfo=UTC))
    assert "pago_com_reserva_gravado" not in res


async def test_recalculo_solta_segurado_maior_que_a_fatura(db, make_user):
    """09/11 (jlas2 08/11 07:32): o MP segurou o saldo inteiro (17.353,77) pra dívida com a
    fatura do ML devendo 1.136,40 — não é a fatura: volta a sem dono e o dia reabre. O
    segurado que cabe na fatura segue "Fatura do ML"; o que uma pessoa classificou fica."""
    from app.models import ConciliacaoDia

    loja, _integ = await _loja(db, make_user)

    def resumo(chave: str, de: str, ate: str, pago: float, divida: float) -> ConciliacaoSync:
        return ConciliacaoSync(
            integration_id=loja.integration_id,
            origem="ml_fatura",
            chave=f"{chave}|resumo",
            status="lido",
            lido_em=datetime(2026, 11, 9, 9, tzinfo=UTC),
            detalhe={
                "resumo": {
                    "period": {"key": chave, "date_from": de, "date_to": ate},
                    "payment_collected": {"total_payment": -pago, "total_debt": divida},
                }
            },
        )

    quando = datetime(2026, 11, 8, 10, 32, tzinfo=UTC)
    grande = _mov(loja, "cobranca_divida", quando, debito="17353.77")
    grande.classificacao = "fatura_ml"
    cabe = _mov(loja, "cobranca_divida", quando, debito="900.00")
    cabe.classificacao = "fatura_ml"
    da_pessoa = _mov(loja, "cobranca_divida", quando, debito="20000.00")
    da_pessoa.classificacao, da_pessoa.vinculado_por = "fatura_ml", "cairo sa"
    # no 1º período lido não há fatura anterior pra comparar: não mexe
    sem_anterior = _mov(
        loja, "cobranca_divida", datetime(2026, 9, 25, 12, tzinfo=UTC), debito="5000.00"
    )
    sem_anterior.classificacao = "fatura_ml"
    db.add_all(
        [
            resumo("2026-10-01", "2026-09-23", "2026-10-22", 1800.43, 0.0),
            resumo("2026-11-01", "2026-10-23", "2026-11-22", 0.0, 1136.40),
            grande,
            cabe,
            da_pessoa,
            sem_anterior,
            ConciliacaoDia(
                integration_id=loja.integration_id,
                dia=date(2026, 11, 8),
                fechado_em=datetime(2026, 11, 9, 9, tzinfo=UTC),
                fechado_por="robô",
            ),
        ]
    )
    await db.commit()
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 9, 12, tzinfo=UTC))
    await db.commit()
    assert res["reserva_maior_que_a_fatura"] == 1
    for m in (grande, cabe, da_pessoa, sem_anterior):
        await db.refresh(m)
    assert grande.classificacao is None
    assert cabe.classificacao == "fatura_ml" and da_pessoa.classificacao == "fatura_ml"
    assert sem_anterior.classificacao == "fatura_ml"
    dia = (
        await db.execute(
            __import__("sqlalchemy")
            .select(ConciliacaoDia)
            .where(ConciliacaoDia.integration_id == loja.integration_id)
        )
    ).scalar_one()
    assert dia.fechado_em is None and "maior que a fatura" in (dia.reaberto_motivo or "")
    # rodada seguinte: nada muda
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 9, 13, tzinfo=UTC))
    assert "reserva_maior_que_a_fatura" not in res


async def test_recalcular_loja_renomeia_liberacao_gravada_como_outro(db, make_user):
    """A linha da marquezini já estava no banco como "outro": o recálculo renomeia e o
    pedido passa de "recebido a mais" pra "recebido a menos 36,15"."""
    loja, integ = await _loja(db, make_user)
    d = datetime(2026, 10, 6, 12, tzinfo=UTC)
    db.add(_pedido_bling("301744", "2000018829258112", d, "830.00", 400.0))
    db.add(
        _fin(
            integ.id,
            "2000018829258112",
            gross="830.00",
            fee="98.88",
            freight="67.88",
            net="599.56",
        )
    )
    outro = _mov(
        loja,
        "outro",
        datetime(2026, 10, 18, 13, 11, tzinfo=UTC),
        credito="563.41",
        pedido_mkt="2000018829258112",
        sub="release",
        tarifa="-98.88",
        frete="-67.88",
    )
    outro.descricao = "fee_for_divergence_in_package_dimensions"
    outro.bruto = Decimal("830.00")
    db.add(outro)
    await db.commit()
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 19, 12, tzinfo=UTC))
    await db.commit()
    assert res["liberacao_renomeada"] == 1
    await db.refresh(outro)
    assert outro.tipo == "venda_liberada" and outro.pedido_bling == "301744"
    p = (
        await db.execute(
            __import__("sqlalchemy")
            .select(ConciliacaoPedido)
            .where(ConciliacaoPedido.pedido_bling == "301744")
        )
    ).scalar_one()
    assert p.situacao == "recebido_a_menos"
    assert p.dif_previsto_recebido == Decimal("-36.15")
    assert p.liberado_valor == Decimal("563.41") and p.liberado_em is not None
    assert "fee_for_divergence_in_package_dimensions" in (p.motivo or "")


# --- 22/10: liberação negativa (Shopee/TikTok) e o que entra/sai fora dela ------------


def _base_negativa(net: str) -> dict:
    return {
        "agora": datetime(2026, 10, 22, 12, tzinfo=UTC),
        "data_pedido": datetime(2026, 10, 1, 12, tzinfo=UTC),
        "bling_total": Decimal("0"),
        "venda": MarketplaceOrderFinancial(
            gross_amount=Decimal("0"),
            net_amount=Decimal(net),
            fee_amount=Decimal("0.49"),
            status="posted",
            raw={},
        ),
        "previsao": None,
        "fatura": {},
        "plataforma": "shopee",
    }


def test_liberacao_negativa_que_bate_com_o_previsto_e_bateu():
    """ATV 302216: pedido reembolsado, a Shopee liberou −0,49 (a taxa). Era "nada liberou
    e saiu 0,49" — a linha é a liberação e bate com o previsto."""
    loja = ConciliacaoLoja(platform=IntegrationPlatform.SHOPEE, conta="x", inicio=date(2026, 10, 1))
    loja.integration_id = None
    lib = _mov(
        loja,
        "venda_liberada",
        datetime(2026, 10, 14, 16, tzinfo=UTC),
        debito="0.49",
        origem="shopee_carteira",
    )
    out = calc.situacao_do_pedido(movs_extrato=[lib], **_base_negativa("-0.49"))
    assert out["situacao"] == "bateu"
    assert out["liberado_valor"] == Decimal("-0.49") and out["recebido"] == Decimal("-0.49")
    assert out["saidas_depois"] == Decimal("0") and out["nada_liberou"] is False


def test_liberacao_bateu_e_depois_entrou_e_saiu_nao_e_a_mais():
    """kfa 300588 (22/10, Vinicius): liberou −0,49 (= previsto), a Shopee deu 33,04 de
    compensação e tirou 32,55 ("pagamento duplicado"). Ficou 0,00 — não é "a mais" nem
    "a menos": estornado depois, com o que entrou e saiu no motivo."""
    loja = ConciliacaoLoja(platform=IntegrationPlatform.SHOPEE, conta="x", inicio=date(2026, 10, 1))
    loja.integration_id = None
    movs = [
        _mov(
            loja,
            "venda_liberada",
            datetime(2026, 10, 14, 16, tzinfo=UTC),
            debito="0.49",
            origem="shopee_carteira",
        ),
        _mov(
            loja,
            "compensacao_shopee",
            datetime(2026, 10, 16, 9, tzinfo=UTC),
            credito="33.04",
            origem="shopee_carteira",
        ),
        _mov(
            loja,
            "ajuste_shopee",
            datetime(2026, 10, 21, 18, tzinfo=UTC),
            debito="32.55",
            origem="shopee_carteira",
        ),
    ]
    out = calc.situacao_do_pedido(movs_extrato=movs, **_base_negativa("-0.49"))
    assert out["situacao"] == "estornado_depois"
    assert out["motivo"] == "fora da liberação entrou 33.04 e saiu 32.55"
    assert out["liberado_valor"] == Decimal("-0.49") and out["recebido"] == Decimal("0.00")
    assert out["saidas_depois"] == Decimal("32.55")
    assert out["dif_previsto_recebido"] == Decimal("0.49")


def test_liberacao_bateu_e_a_compensacao_e_o_que_veio_a_mais():
    """Barbosa 301789: liberou −0,49 e a Shopee deu 128,23 pela devolução (produto
    bloqueado com senha) — recebido a mais, e o motivo diz de onde veio."""
    loja = ConciliacaoLoja(platform=IntegrationPlatform.SHOPEE, conta="x", inicio=date(2026, 10, 1))
    loja.integration_id = None
    quando = datetime(2026, 10, 19, 19, 47, tzinfo=UTC)
    movs = [
        _mov(loja, "compensacao_shopee", quando, credito="128.23", origem="shopee_carteira"),
        _mov(loja, "venda_liberada", quando, debito="0.49", origem="shopee_carteira"),
    ]
    out = calc.situacao_do_pedido(movs_extrato=movs, **_base_negativa("-0.49"))
    assert out["situacao"] == "recebido_a_mais"
    assert out["motivo"] == "a liberação bateu; fora dela entrou 128.23"
    assert out["dif_previsto_recebido"] == Decimal("128.23")


def test_liquidacao_negativa_da_tiktok_vira_a_liquidacao_so_sem_a_positiva():
    """Mini 301698: devolvido antes de liquidar, a TikTok liquidou −31,89 (o frete). A
    linha chega como estorno (ORDER negativo) — é a liquidação. Com liquidação positiva
    no pedido, o ORDER negativo continua estorno."""
    loja = ConciliacaoLoja(platform=IntegrationPlatform.TIKTOK, conta="x", inicio=date(2026, 10, 1))
    loja.integration_id = None
    neg = _mov(
        loja,
        "estorno",
        datetime(2026, 10, 22, 3, tzinfo=UTC),
        debito="31.89",
        origem="tiktok_extrato",
        sub="ORDER",
    )
    neg.descricao = "Estorno do pedido 586446459275740841"
    assert calc.liquidacao_negativa_tiktok([neg]) is True
    assert neg.tipo == "venda_liberada"
    assert neg.descricao == "Liquidação negativa do pedido 586446459275740841"
    out = calc.situacao_do_pedido(
        movs_extrato=[neg], **{**_base_negativa("-31.89"), "plataforma": "tiktok"}
    )
    assert out["situacao"] == "bateu" and out["liberado_valor"] == Decimal("-31.89")
    # com a liquidação positiva, o negativo é estorno de verdade
    pos = _mov(
        loja,
        "venda_liberada",
        datetime(2026, 10, 12, 3, tzinfo=UTC),
        credito="100.00",
        origem="tiktok_extrato",
        sub="ORDER",
    )
    est = _mov(
        loja,
        "estorno",
        datetime(2026, 10, 20, 3, tzinfo=UTC),
        debito="100.00",
        origem="tiktok_extrato",
        sub="ORDER",
    )
    assert calc.liquidacao_negativa_tiktok([pos, est]) is False and est.tipo == "estorno"
    # ajuste da TikTok (tipo ≠ ORDER) não vira liquidação
    aj = _mov(
        loja,
        "estorno",
        datetime(2026, 10, 20, 3, tzinfo=UTC),
        debito="5.00",
        origem="tiktok_extrato",
        sub="LOGISTICS_REIMBURSEMENT",
    )
    assert calc.liquidacao_negativa_tiktok([aj]) is False


def test_raio_x_dif_e_real_menos_previsto():
    """22/10 (Vinicius): no Raio-X a Dif. tinha o sinal trocado — kfa (ml) 302140 ficou
    com −8,99 e aparecia "8,99 ✖" (parecia a mais). Agora é real − previsto, como a grade."""
    from app.models import ConciliacaoPedido
    from app.routers.conciliacao import _comparativo

    p = ConciliacaoPedido(
        platform=IntegrationPlatform.ML,
        pedido_bling="302140",
        situacao="estornado_depois",
        venda_liquido=Decimal("0"),
        recebido=Decimal("-8.99"),
    )
    versoes = {"venda": {"valor": 0.0, "tarifa": 0.0, "frete": 0.0, "liquido": 0.0}, "extrato": {}}
    c = _comparativo(p, versoes, [])
    (liq,) = [x for x in c["linhas"] if x["chave"] == "liquido"]
    assert liq["previsto"] == 0.0 and liq["real"] == -8.99 and liq["dif"] == -8.99


# --- 22/10: custo pela situação do Bling + zerar à mão ao finalizar --------------------


def test_regra_do_custo():
    r = calc.regra_do_custo
    assert r(situacao="bateu", estado_bling="manutenção", zerado_a_mao=False) == "manutencao"
    assert r(situacao="bateu", estado_bling="Manutenção ", zerado_a_mao=False) == "manutencao"
    # "Manutenção - Sucata" é perda: conta
    assert r(situacao="bateu", estado_bling="manutenção - sucata", zerado_a_mao=False) == "cheio"
    # "no resolvido acontece de tudo" (Vinicius): conta
    for estado in ("resolvido", "perdimento", "extraviado", "aguardando devolução", None):
        assert r(situacao="bateu", estado_bling=estado, zerado_a_mao=False) == "cheio"
    assert r(situacao="cancelado", estado_bling="cancelado", zerado_a_mao=False) == "cancelado"
    assert r(situacao="bateu", estado_bling="perdimento", zerado_a_mao=True) == "manual"


async def _conciliado(db, numero: str) -> ConciliacaoPedido:
    from sqlalchemy import select

    return (
        await db.execute(select(ConciliacaoPedido).where(ConciliacaoPedido.pedido_bling == numero))
    ).scalar_one()


async def test_custo_segue_o_bling_e_reabre_o_finalizado(db, make_user):
    """22/10 (Vinicius): Manutenção no Bling zera o custo; o pedido foi finalizado e o
    Bling foi pra Perdimento → o custo volta e o pedido reabre, como faz com dinheiro
    novo. E fica reaberto até a pessoa fechar, mesmo com o dinheiro batendo."""
    loja, _ = await _loja(db, make_user)
    d = lambda dia: datetime(2026, 10, dia, 12, tzinfo=UTC)  # noqa: E731
    bo = _pedido_bling("301789", "2000017890000001", d(6), "500.00", 360.0)
    bo.situacao = "Manutenção"
    db.add(bo)
    db.add(
        _fin(
            loja.integration_id,
            "2000017890000001",
            gross="500.00",
            fee="50.00",
            freight="0",
            net="450.00",
        )
    )
    db.add(_mov(loja, "venda_liberada", d(10), credito="450.00", pedido_mkt="2000017890000001"))
    await db.commit()
    agora = datetime(2026, 10, 22, 12, tzinfo=UTC)
    r = await calc.recalcular_loja(db, loja, agora=agora)
    await db.commit()
    p = await _conciliado(db, "301789")
    assert p.situacao == "bateu" and p.custo == Decimal("0") and p.custo_regra == "manutencao"
    assert p.sobrou == Decimal("450.00") and p.margem is None
    assert r["custo_zero_manutencao"] == 1 and "reaberto_pelo_custo" not in r
    # a pessoa finaliza; dias depois o produto não tem conserto → Perdimento
    p.etapa, p.etapa_em, p.etapa_por = "finalizado", agora, "vinicius"
    bo.situacao = "Perdimento"
    await db.commit()
    r = await calc.recalcular_loja(db, loja, agora=agora + timedelta(days=1))
    await db.commit()
    p = await _conciliado(db, "301789")
    assert p.custo == Decimal("360.00") and p.custo_regra == "cheio"
    assert p.sobrou == Decimal("90.00")
    assert p.etapa == "reaberto" and p.etapa_por == "robô"
    assert p.etapa_motivo == "custo voltou: Bling em Perdimento (0.00 → 360.00)"
    assert r["reaberto_pelo_custo"] == 1
    # dia seguinte: o dinheiro bate, mas o pedido reaberto pelo custo espera a pessoa
    await calc.recalcular_loja(db, loja, agora=agora + timedelta(days=9))
    await db.commit()
    p = await _conciliado(db, "301789")
    assert p.etapa == "reaberto" and p.etapa_motivo.startswith("custo voltou")


async def test_primeira_rodada_so_preenche_a_regra_do_custo(db, make_user):
    """Linha de antes de 22/10 (regra vazia) finalizada com o Bling em Manutenção: a
    primeira rodada zera o custo mas não reabre."""
    loja, _ = await _loja(db, make_user)
    d = lambda dia: datetime(2026, 10, dia, 12, tzinfo=UTC)  # noqa: E731
    bo = _pedido_bling("301790", "2000017900000001", d(6), "500.00", 360.0)
    bo.situacao = "Manutenção"
    db.add(bo)
    db.add(
        _fin(
            loja.integration_id,
            "2000017900000001",
            gross="500.00",
            fee="50.00",
            freight="0",
            net="450.00",
        )
    )
    db.add(_mov(loja, "venda_liberada", d(10), credito="450.00", pedido_mkt="2000017900000001"))
    db.add(
        ConciliacaoPedido(
            integration_id=loja.integration_id,
            platform=loja.platform,
            pedido_bling="301790",
            situacao="bateu",
            etapa="finalizado",
            etapa_em=datetime(2026, 10, 21, 12, tzinfo=UTC),
            etapa_por="vinicius",
            custo=Decimal("360.00"),
        )
    )
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 22, 12, tzinfo=UTC))
    await db.commit()
    p = await _conciliado(db, "301790")
    assert p.custo == Decimal("0") and p.custo_regra == "manutencao"
    assert p.etapa == "finalizado"


async def test_finalizar_zerando_o_custo_e_desfazer(db, make_user, auth_as, client):
    """22/10 (Vinicius): ao finalizar, "manter ou zerar o custo?". Zerar pede motivo,
    vale na hora e o recálculo respeita; desfazer devolve o custo pela regra."""
    loja, _ = await _loja(db, make_user)
    d = lambda dia: datetime(2026, 10, dia, 12, tzinfo=UTC)  # noqa: E731
    db.add(_pedido_bling("301791", "2000017910000001", d(6), "500.00", 360.0))
    db.add(
        _fin(
            loja.integration_id,
            "2000017910000001",
            gross="500.00",
            fee="50.00",
            freight="0",
            net="450.00",
        )
    )
    db.add(_mov(loja, "venda_liberada", d(10), credito="450.00", pedido_mkt="2000017910000001"))
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 22, 12, tzinfo=UTC))
    await db.commit()
    quem = await make_user(permissions={"conciliacao": {"view": True, "edit": True}})
    auth_as(quem)
    sem_motivo = await client.patch(
        "/api/conciliacao/pedidos/301791",
        json={"loja": "jlas2", "etapa": "finalizado", "zerar_custo": True},
    )
    assert sem_motivo.status_code == 422
    assert sem_motivo.json()["detail"]["code"] == "motivo_custo_obrigatorio"
    r = await client.patch(
        "/api/conciliacao/pedidos/301791",
        json={
            "loja": "jlas2",
            "etapa": "finalizado",
            "zerar_custo": True,
            "custo_motivo": "voltou pro estoque",
        },
    )
    assert r.status_code == 200, r.text
    ped = r.json()["pedido"]
    assert ped["custo"] == 0 and ped["custo_regra"] == "manual" and ped["sobrou"] == 450.0
    assert (
        ped["custo_zerado_por"] == "—" and ped["custo_zerado_motivo"] == "voltou pro estoque"
    )
    assert ped["custo_zerado_em"] and ped["etapa"] == "finalizado"
    # o recálculo respeita, mesmo com o Bling dizendo outra coisa
    await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 23, 12, tzinfo=UTC))
    await db.commit()
    p = await _conciliado(db, "301791")
    await db.refresh(p)
    assert p.custo == Decimal("0") and p.custo_regra == "manual" and p.etapa == "finalizado"
    # desfazer: o custo volta pela regra (Bling Atendido = cheio)
    r = await client.patch(
        "/api/conciliacao/pedidos/301791", json={"loja": "jlas2", "zerar_custo": False}
    )
    ped = r.json()["pedido"]
    assert ped["custo"] == 360.0 and ped["custo_regra"] == "cheio" and ped["sobrou"] == 90.0
    assert ped["custo_zerado_em"] is None and ped["custo_zerado_motivo"] is None


async def test_venda_devolvida_que_bateu_nao_finaliza_sozinha(db, make_user, auth_as, client):
    """22/10 (Vinicius): bateu, mas recebeu zero ou menos (devolvida, a loja pagou a
    taxa) — o robô não finaliza depois de 7 dias: espera a pessoa decidir o custo."""
    loja, _ = await _loja(db, make_user)
    d = lambda dia: datetime(2026, 10, dia, 12, tzinfo=UTC)  # noqa: E731
    db.add(_pedido_bling("302216", "2000022160000001", d(6), "657.73", 300.0))
    db.add(
        _fin(
            loja.integration_id,
            "2000022160000001",
            gross="0",
            fee="0.49",
            freight="0",
            net="-0.49",
        )
    )
    db.add(_mov(loja, "venda_liberada", d(10), debito="0.49", pedido_mkt="2000022160000001"))
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 12, 12, tzinfo=UTC))
    await db.commit()
    p = await _conciliado(db, "302216")
    assert p.situacao == "bateu" and p.etapa == "pendencia" and p.etapa_por == "robô"
    assert p.etapa_motivo == (
        "venda devolvida (recebeu zero ou menos): decida o custo ao finalizar"
    )
    # 10 dias depois continua esperando a pessoa
    await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 22, 12, tzinfo=UTC))
    await db.commit()
    p = await _conciliado(db, "302216")
    assert p.etapa == "pendencia"
    # 05/11 (ATV 305950): a pendência aparece no "Onde agir", com o filtro certo
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))
    corpo = (await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-10"})).json()
    (item,) = [a for a in corpo["agir"] if "devolvida" in a["titulo"]]
    assert item["titulo"] == "jlas2 · 1 venda(s) devolvida(s)" and item["acao"] == "pedidos"
    assert item["filtro"] == {"situacao": "bateu", "etapa": "pendencia"}
    assert "1 venda(s) devolvida(s)" in corpo["lojas"][0]["situacao"]
    # finalizou: o cartão some
    p.etapa = "finalizado"
    await db.commit()
    corpo = (await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-10"})).json()
    assert not [a for a in corpo["agir"] if "devolvida" in a["titulo"]]


def _devolucao(pedido: str, venda: str, sku: str, **extra) -> Devolution:
    campos = {
        "pedido_bling": pedido,
        "pedido_marketplace": venda,
        "conta": "jlas2",
        "sku": sku,
        "condicao_produto": "Novo",
        "devolver_estoque": True,
        "estoque_status": "ok",
        "quantidade": 1,
        **extra,
    }
    return Devolution(**campos)


async def test_venda_devolvida_com_produto_de_volta_ao_estoque_zera_o_custo(db, make_user):
    """10/11 (Inova 306421, Vinicius: "Sim, faz"): o comprador mudou de ideia, a loja
    ficou com −0,49 e as duas malas voltaram novas ao estoque pelo painel Devoluções.
    Custo zero, sai da pendência e o robô finaliza como qualquer "bateu"."""
    loja, _ = await _loja(db, make_user)
    d = lambda dia: datetime(2026, 10, dia, 12, tzinfo=UTC)  # noqa: E731

    def pedido(numero: str, venda: str, itens: list[tuple[str, float]]) -> None:
        for i, (sku, custo) in enumerate(itens):
            linha = _pedido_bling(numero, venda, d(6), "216.00", custo)
            linha.bling_id = int(numero) * 10 + i
            linha.item_index = i
            linha.item_codigo = sku
            db.add(linha)
        db.add(
            _fin(loja.integration_id, venda, gross="0", fee="0.49", freight="0", net="-0.49")
        )
        liberou = _mov(loja, "venda_liberada", d(10), debito="0.49", pedido_mkt=venda)
        liberou.created_at = d(10)  # lido no dia (senão conta como "movimento novo")
        db.add(liberou)

    # as duas malas voltaram novas
    pedido("306421", "2000030642100001", [("b009.18", 100.0), ("b009.12", 31.0)])
    db.add(_devolucao("306421", "2000030642100001", "b009.18"))
    db.add(_devolucao("306421", "2000030642100001", "b009.12"))
    # só uma das duas voltou: a pessoa decide
    pedido("306422", "2000030642200001", [("b009.18", 100.0), ("b009.12", 31.0)])
    db.add(_devolucao("306422", "2000030642200001", "b009.18"))
    # voltou danificada: a pessoa decide
    pedido("306423", "2000030642300001", [("b108.20", 135.0)])
    db.add(_devolucao("306423", "2000030642300001", "b108.20", condicao_produto="Danificado"))
    # mesmo nº do Bling, mas devolução de OUTRA venda (outra conta): não conta
    pedido("306424", "2000030642400001", [("b108.20", 135.0)])
    db.add(_devolucao("306424", "2000099999999999", "x045.ra"))
    await db.commit()

    await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 12, 12, tzinfo=UTC))
    await db.commit()
    p = await _conciliado(db, "306421")
    assert p.situacao == "bateu" and p.etapa == "conciliado"
    assert p.custo == Decimal("0") and p.custo_regra == "devolvido"
    assert p.sobrou == Decimal("-0.49")
    assert "o produto voltou novo ao estoque (Devoluções): custo zero" in p.motivo
    for numero, custo in (("306422", "131.00"), ("306423", "135.00"), ("306424", "135.00")):
        outro = await _conciliado(db, numero)
        assert outro.etapa == "pendencia" and outro.custo_regra == "cheio", numero
        assert outro.custo == Decimal(custo), numero
        assert outro.etapa_motivo.startswith("venda devolvida"), numero

    # 7 dias sem novidade: finaliza sozinho, como qualquer "bateu"
    await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 20, 12, tzinfo=UTC))
    await db.commit()
    p = await _conciliado(db, "306421")
    assert p.etapa == "finalizado" and p.etapa_por == "robô" and p.custo == Decimal("0")

    # a entrada de uma mala foi estornada: o custo volta e uma pessoa olha
    from sqlalchemy import select

    mala = (
        await db.execute(select(Devolution).where(Devolution.sku == "b009.12"))
    ).scalars().first()
    mala.estoque_mov_revertido_at = datetime(2026, 10, 21, 9, tzinfo=UTC)
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 21, 12, tzinfo=UTC))
    await db.commit()
    p = await _conciliado(db, "306421")
    await db.refresh(p)
    assert p.etapa == "reaberto" and p.custo_regra == "cheio" and p.custo == Decimal("131.00")
    assert p.etapa_motivo == "custo voltou: a devolução não está mais no estoque (0.00 → 131.00)"


# --- 04/11: Raio-X do ML (troca 305862 → 306420, juros, linhas que somam) ---------------


def _lib(loja, data, pedido, *, credito, bruto, tarifa, frete, parcelamento=None, numero=None):
    m = _mov(
        loja,
        "venda_liberada",
        data,
        credito=credito,
        pedido_mkt=pedido,
        pedido_bling=numero,
        frete=frete,
        tarifa=tarifa,
        parcelamento=parcelamento,
    )
    m.bruto = Decimal(bruto)
    return m


def _por_chave(corpo: dict) -> dict[str, dict]:
    return {x["chave"]: x for x in corpo["comparativo"]["linhas"]}


@pytest.mark.parametrize(
    ("valor", "tarifa_venda", "bruto", "tarifa", "parcelamento", "juros", "frete"),
    [
        # 305862: o comprador parcelou com juros, sem pagar frete
        ("799.28", "99.06", "880.09", "-99.06", "-80.81", "80.81", "0"),
        # venda desfeita lida antes de 04/11: a tarifa da venda veio zerada
        ("799.28", "0", "880.09", "-99.06", "-80.81", "80.81", "0"),
        # 306528: juros e frete do comprador no mesmo pagamento
        ("1000.00", "120.00", "1114.28", "-120.00", "-86.29", "86.29", "27.99"),
        # 305861: frete do comprador, sem parcelamento
        ("500.00", "60.00", "530.99", "-60.00", None, "0", "30.99"),
        # 301744: parcelamento bancado pela loja, fora do bruto
        ("830.00", "156.56", "830.00", "-98.88", "-57.68", "0", "0"),
        # loja banca o parcelamento e o comprador paga um frete maior que ele
        ("850.00", "120.00", "880.99", "-100.00", "-20.00", "0", "30.99"),
        # loja banca o parcelamento, com a tarifa da venda zerada: o bruto não cabe nele
        ("850.00", "0", "880.99", "-100.00", "-60.00", "0", "30.99"),
    ],
)
def test_juros_do_comprador_nao_sao_frete(
    valor, tarifa_venda, bruto, tarifa, parcelamento, juros, frete
):
    lib = ConciliacaoMovimento(
        bruto=Decimal(bruto),
        tarifa=Decimal(tarifa),
        parcelamento=Decimal(parcelamento) if parcelamento else None,
    )
    venda = MarketplaceOrderFinancial(gross_amount=Decimal(valor), fee_amount=Decimal(tarifa_venda))
    assert calc.juros_do_comprador(Decimal(valor), Decimal(tarifa_venda), [lib]) == Decimal(juros)
    assert calc.frete_do_comprador(venda, [lib]) == Decimal(frete)


async def _troca_305862(db, loja, *, com_conta: bool = True) -> None:
    d = lambda h, mi: datetime(2026, 11, 3, h, mi, tzinfo=UTC)  # noqa: E731
    velho, novo = "2000015686572621", "2000015750280215"
    db.add(_pedido_bling("305862", velho, datetime(2026, 10, 24, 12, tzinfo=UTC), "799.28", 440.0))
    db.add(_pedido_bling("306420", novo, datetime(2026, 10, 28, 12, tzinfo=UTC), "799.28", 440.0))
    raw_velho: dict = {"order": {"id": 2000019150957778}}
    if com_conta:
        raw_velho |= {
            "conta_antes_de_desfazer": {
                "tarifa": "99.06",
                "frete": "67.88",
                "cupom": None,
                "liquido": "632.34",
            },
            "ml_troca": {"tipo": "change", "novos_pedidos": ["2000019217755594"]},
        }
    fin_velho = _fin(
        loja.integration_id,
        velho,
        gross="799.28",
        fee="0",
        freight="0",
        net="0",
        refund="799.28",
        raw=raw_velho,
    )
    fin_novo = _fin(
        loja.integration_id,
        novo,
        gross="799.28",
        fee="151.86",
        freight="0",
        net="647.42",
        raw={"order": {"id": 2000019217755594}},
    )
    fin_velho.pedido_bling, fin_novo.pedido_bling = "305862", "306420"
    db.add_all([fin_velho, fin_novo])
    db.add_all(
        [
            _mov(loja, "estorno", d(20, 12), credito="179.87", pedido_mkt=velho),
            _mov(loja, "mediacao", d(20, 12), debito="173.63", pedido_mkt=velho),
            _mov(loja, "mediacao", d(20, 13), debito="632.34", pedido_mkt=velho),
            _lib(
                loja,
                d(20, 13),
                velho,
                credito="632.34",
                bruto="880.09",
                tarifa="-99.06",
                frete="-67.88",
                parcelamento="-80.81",
            ),
        ]
    )
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 4, 12, tzinfo=UTC))
    await db.commit()


async def test_venda_desfeita_do_ml_mantem_a_conta_que_tinha(db, make_user, auth_as, client):
    """04/11 (Vinicius, 305862): "não existe pedido ML sem tarifa". A Margem zera a venda
    desfeita; o previsto continua sendo a conta dela, e o estorno aparece à parte."""
    loja, _ = await _loja(db, make_user, inicio=date(2026, 10, 24))
    await _troca_305862(db, loja)
    p = await _conciliado(db, "305862")
    assert (p.venda_tarifa, p.venda_frete) == (Decimal("99.06"), Decimal("67.88"))
    assert p.venda_liquido == Decimal("632.34") and p.previsto_na_venda is None
    assert p.situacao == "estornado_depois" and p.recebido == Decimal("6.24")
    assert p.dif_previsto_recebido == Decimal("-626.10")
    assert p.motivo == "troca no ML: ficou 6.24 com a loja"

    auth_as(await make_user(permissions={"margem": {"view": True}}))
    r = await client.get("/api/conciliacao/pedidos/305862", params={"loja": "jlas2"})
    corpo = r.json()
    assert corpo["pedido"]["venda_extras"] == 0.0  # a grade mostrava Extras 799,28
    linhas = _por_chave(corpo)
    assert list(linhas) == [
        "produtos",
        "juros",
        "total",
        "tarifa",
        "juros_saida",
        "frete",
        "cupom",
        "a_parte",
        "liquido",
        "depois",
        "ficou",
    ]
    for chave, previsto in (
        ("produtos", 799.28),
        ("total", 880.09),
        ("tarifa", 99.06),
        ("frete", 67.88),
        ("liquido", 632.34),
    ):
        assert (linhas[chave]["previsto"], linhas[chave]["real"]) == (previsto, previsto)
        assert linhas[chave]["dif"] == 0.0
    # a coluna soma de cima a baixo
    assert linhas["juros"]["real"] == linhas["juros_saida"]["real"] == 80.81
    assert linhas["depois"]["real"] == -626.10 and linhas["ficou"]["real"] == 6.24
    assert corpo["comparativo"]["comparar"] is True
    assert "conta que ela tinha" in corpo["comparativo"]["nota"]
    # a linha mostra a conta, mas o ML devolveu tudo: nada disso entra nos totais
    resumo = (await client.get("/api/conciliacao/pedidos", params={"loja": "jlas2"})).json()[
        "resumo"
    ]
    assert resumo["tarifas_frete"] == 151.86 and resumo["previsto"] == 647.42
    fechamento = (
        await client.get("/api/conciliacao/fechamento", params={"loja": "jlas2", "mes": "2026-10"})
    ).json()
    assert fechamento["vendas"]["tarifa"] == 151.86 and fechamento["vendas"]["frete"] == 0.0
    assert fechamento["vendas"]["previsto"] == 647.42


async def test_troca_do_ml_liga_os_dois_pedidos(db, make_user, auth_as, client):
    """A tela do ML é uma só e mostra o pagamento novo; no Bling são dois pedidos."""
    loja, _ = await _loja(db, make_user, inicio=date(2026, 10, 24))
    await _troca_305862(db, loja)
    auth_as(await make_user(permissions={"margem": {"view": True}}))
    antigo = (
        await client.get("/api/conciliacao/pedidos/305862", params={"loja": "jlas2"})
    ).json()["troca"]
    assert antigo["papel"] == "antigo" and antigo["outro"]["pedido_bling"] == "306420"
    assert antigo["venda_inteira"] == 653.66 and antigo["falta_liberar"] is True
    novo = (
        await client.get("/api/conciliacao/pedidos/306420", params={"loja": "jlas2"})
    ).json()["troca"]
    assert novo["papel"] == "novo" and novo["outro"]["pedido_bling"] == "305862"
    assert novo["venda_inteira"] == 653.66


async def test_venda_desfeita_sem_a_conta_original_nao_compara(db, make_user, auth_as, client):
    """Leitura de antes de 04/11, até a varredura reler: sem conta, sem vermelho falso."""
    loja, _ = await _loja(db, make_user, inicio=date(2026, 10, 24))
    await _troca_305862(db, loja, com_conta=False)
    assert (await _conciliado(db, "305862")).motivo == "venda desfeita: ficou 6.24 com a loja"
    auth_as(await make_user(permissions={"margem": {"view": True}}))
    corpo = (
        await client.get("/api/conciliacao/pedidos/305862", params={"loja": "jlas2"})
    ).json()
    assert corpo["comparativo"]["comparar"] is False and corpo["troca"] is None
    assert "venda desfeita" in corpo["comparativo"]["nota"]


async def test_venda_normal_com_juros_nao_pinta_tarifa_nem_frete(db, make_user, auth_as, client):
    """Pedido de pé: antes a tarifa dava +80,81 e o frete −80,81 com o líquido certo."""
    loja, _ = await _loja(db, make_user, inicio=date(2026, 10, 24))
    numero = "2000015000000001"
    dia = datetime(2026, 11, 3, 12, tzinfo=UTC)
    db.add(_pedido_bling("305900", numero, dia - timedelta(days=9), "799.28", 440.0))
    db.add(
        _fin(
            loja.integration_id,
            numero,
            gross="799.28",
            fee="99.06",
            freight="67.88",
            net="632.34",
        )
    )
    db.add(
        _lib(
            loja,
            dia,
            numero,
            credito="632.34",
            bruto="880.09",
            tarifa="-99.06",
            frete="-67.88",
            parcelamento="-80.81",
        )
    )
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=dia + timedelta(hours=1))
    await db.commit()
    assert (await _conciliado(db, "305900")).situacao == "bateu"
    auth_as(await make_user(permissions={"margem": {"view": True}}))
    corpo = (
        await client.get("/api/conciliacao/pedidos/305900", params={"loja": "jlas2"})
    ).json()
    linhas = _por_chave(corpo)
    assert linhas["tarifa"]["dif"] == 0.0 and linhas["frete"]["dif"] == 0.0
    assert linhas["liquido"]["dif"] == 0.0 and "frete_comprador" not in linhas
    assert "ficou" not in linhas and corpo["troca"] is None


async def test_parcelamento_da_loja_continua_na_tarifa(db, make_user, auth_as, client):
    """301744 (19/10): a tarifa do ML é MP_FEE + FINANCING_FEE quando a loja banca."""
    loja, _ = await _loja(db, make_user, inicio=date(2026, 10, 24))
    numero = "2000015000000002"
    dia = datetime(2026, 11, 3, 12, tzinfo=UTC)
    db.add(_pedido_bling("305901", numero, dia - timedelta(days=9), "830.00", 400.0))
    db.add(
        _fin(
            loja.integration_id,
            numero,
            gross="830.00",
            fee="156.56",
            freight="30.00",
            net="643.44",
        )
    )
    db.add(
        _lib(
            loja,
            dia,
            numero,
            credito="643.44",
            bruto="830.00",
            tarifa="-98.88",
            frete="-30.00",
            parcelamento="-57.68",
        )
    )
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=dia + timedelta(hours=1))
    await db.commit()
    auth_as(await make_user(permissions={"margem": {"view": True}}))
    corpo = (
        await client.get("/api/conciliacao/pedidos/305901", params={"loja": "jlas2"})
    ).json()
    linhas = _por_chave(corpo)
    assert linhas["tarifa"]["real"] == 156.56 and linhas["tarifa"]["dif"] == 0.0
    assert linhas["parcelamento"]["real"] == 57.68
    assert "juros" not in linhas and "juros_saida" not in linhas


def test_raio_x_ml_soma_o_que_saiu_no_mesmo_minuto_da_liberacao():
    """306037 (04/11): só a mediação de −6,24 caía em "depois"; as do minuto da liberação
    e o estorno da tarifa ficavam escondidos e a coluna não somava (−0,71 × −6,95)."""
    from app.models import ConciliacaoPedido
    from app.routers.conciliacao import _comparativo

    d = datetime(2026, 11, 3, 15, tzinfo=UTC)
    loja = ConciliacaoLoja(integration_id=None, platform=IntegrationPlatform.ML, conta="kfa")
    movs = [
        _mov(loja, "venda_liberada", d, credito="11.53"),
        _mov(loja, "estorno", d, credito="2.52"),
        _mov(loja, "mediacao", d, debito="0.71"),
        _mov(loja, "mediacao", d, debito="2.52"),
        _mov(loja, "mediacao", d, debito="11.53"),
        _mov(loja, "mediacao", d + timedelta(hours=2), debito="6.24"),
    ]
    p = ConciliacaoPedido(
        platform=IntegrationPlatform.ML,
        pedido_bling="306037",
        situacao="estornado_depois",
        venda_liquido=Decimal("11.53"),
        liberado_valor=Decimal("11.53"),
        liberado_em=d,
        recebido=Decimal("-6.95"),
    )
    versoes = {
        "venda": {"valor": 21.0, "tarifa": 2.52, "frete": 6.95, "liquido": 11.53},
        "extrato": {"valor": 21.0, "liquido": 11.53},
    }
    linhas = {x["chave"]: x for x in _comparativo(p, versoes, movs)["linhas"]}
    assert linhas["liquido"]["real"] == 11.53 and linhas["liquido"]["dif"] == 0.0
    assert linhas["depois"]["real"] == -18.48 and linhas["ficou"]["real"] == -6.95


@pytest.mark.asyncio
async def test_resumo_cobrancas_por_mes(db, make_user, auth_as, client, monkeypatch):
    """Cairo 06/11/2026: "por mês igual no de cima". Cada mês com empresa, marketplace e
    loja, pelo mês de Brasília, até o mesmo fim do bloco de dias."""
    monkeypatch.setattr("app.routers.conciliacao._ontem", lambda: date(2026, 11, 2))
    loja, _integ = await _loja(db, make_user)
    shopee = await _loja_extra(db, make_user, "kfa", IntegrationPlatform.SHOPEE)

    def ads(de, quando, valor):
        m = _mov(de, "publicidade", quando, debito=valor)
        m.classificacao = "publicidade"
        return m

    db.add_all(
        [
            ads(shopee, datetime(2026, 10, 10, 15, tzinfo=UTC), "10.00"),
            # 01/11 às 01h em UTC ainda é 31/10 em Brasília
            ads(shopee, datetime(2026, 11, 1, 1, tzinfo=UTC), "5.00"),
            ads(shopee, datetime(2026, 11, 2, 15, tzinfo=UTC), "7.50"),
            # depois do fim do bloco de dias: não entra
            ads(shopee, datetime(2026, 11, 3, 15, tzinfo=UTC), "99.00"),
            _mov(loja, "ajuste_shopee", datetime(2026, 11, 2, 15, tzinfo=UTC), debito="20.00"),
            # venda com pedido não é cobrança
            _mov(
                loja,
                "venda_liberada",
                datetime(2026, 11, 2, 15, tzinfo=UTC),
                credito="100.00",
                pedido_bling="301102",
            ),
        ]
    )
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))

    # O dia escolhido não muda o quadro, igual ao bloco de dias.
    r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-20"})
    assert r.status_code == 200, r.text
    novembro, outubro = r.json()["cobrancas_meses"]

    assert novembro["mes"] == "2026-11"
    assert novembro["empresa"]["publicidade"] == 7.5
    assert novembro["empresa"]["penalidades"] == 20.0
    assert novembro["empresa"]["sem_dono"] == 1
    assert novembro["por_plataforma"]["shopee"]["publicidade"] == 7.5
    assert novembro["por_plataforma"]["ml"]["penalidades"] == 20.0
    assert novembro["lojas"]["kfa"]["publicidade"] == 7.5
    assert novembro["lojas"]["jlas2"]["sem_dono"] == 1

    assert outubro["mes"] == "2026-10"
    assert outubro["empresa"]["publicidade"] == 15.0
    assert list(outubro["por_plataforma"]) == ["shopee"]


# --- 23/11: segurado pra dívida de conta bloqueada e a gêmea de outro código -----------

_CAB_RELATORIO_MP = CSV_JLAS2.split("\n")[0].split(",")


def _linha_relatorio_mp(**campos: str) -> str:
    """Uma linha do relatório do MP com só os campos dados (o resto vazio)."""
    return ",".join(campos.get(c, "") for c in _CAB_RELATORIO_MP)


def _segurado_mp(
    hora: str, source: str, *, credito: str = "0.00", debito: str = "0.00", saldo: str
) -> str:
    bruto = f"-{debito}" if debito != "0.00" else credito
    return _linha_relatorio_mp(
        DATE=f"2026-11-{hora}.000-03:00",
        SOURCE_ID=source,
        RECORD_TYPE="release",
        DESCRIPTION="reserve_for_debt_payment",
        NET_CREDIT_AMOUNT=credito,
        NET_DEBIT_AMOUNT=debito,
        GROSS_AMOUNT=bruto,
        BALANCE_AMOUNT=saldo,
        PAYMENT_METHOD="available_money",
    )


# jlas2 20/11 21:51 BRT: o MP solta 77.354,06, segura de novo 76.388,33 + 965,73 e solta
# os 965,73 três minutos depois — mas o "segura de novo" veio DUAS vezes, com códigos
# diferentes e o mesmo saldo depois (8.631,16). A véspera ancora o saldo em 7.665,43.
CSV_GEMEAS = "\n".join(
    [
        ",".join(_CAB_RELATORIO_MP),
        _linha_relatorio_mp(
            DATE="2026-11-19T18:00:00.000-03:00",
            SOURCE_ID="186000000001",
            RECORD_TYPE="release",
            DESCRIPTION="payment",
            NET_CREDIT_AMOUNT="7665.43",
            NET_DEBIT_AMOUNT="0.00",
            GROSS_AMOUNT="7665.43",
            ORDER_ID=SEM_BLING,
            BALANCE_AMOUNT="7665.43",
        ),
        _segurado_mp("20T21:51:00", "2363933120", credito="77354.06", saldo="85019.49"),
        _segurado_mp("20T21:51:00", "190821608938", debito="76388.33", saldo="8631.16"),
        _segurado_mp("20T21:51:00", "2363933120", debito="965.73", saldo="7665.43"),
        _segurado_mp("20T21:51:00", "2363933120", debito="76388.33", saldo="8631.16"),
        _segurado_mp("20T21:53:48", "2363933120", credito="965.73", saldo="8631.16"),
    ]
)


async def _totais_dia(db, loja, dia):
    from app.routers.conciliacao import _movimentos_do_dia, _saldo_anterior, _totais_do_dia

    saldo_ant = await _saldo_anterior(db, loja, dia)
    return _totais_do_dia(await _movimentos_do_dia(db, loja, dia, saldo_ant), saldo_ant)


async def test_recalculo_apaga_gemea_de_outro_codigo_e_a_releitura_nao_grava_de_novo(db, make_user):
    """23/11 (jlas2 20/11): a mesma linha do MP com dois SOURCE_IDs deixava o saldo do
    dia +76.388,33 errado. O recálculo apaga uma (o saldo passa a bater), guarda a
    identidade dela na que ficou, e a releitura do mesmo arquivo não grava de novo."""
    from sqlalchemy import select

    from app.models import ConciliacaoDia

    loja, _integ = await _loja(db, make_user)
    stats = await ext.ingerir_csv(db, loja, CSV_GEMEAS)
    await db.commit()
    assert stats["inseridos"] == 6 and stats["gemeas_ja_apagadas"] == 0
    assert (await _totais_dia(db, loja, date(2026, 11, 20)))["diferenca"] == 76388.33
    # uma pessoa fechou o dia com o saldo errado, informando o motivo
    db.add(
        ConciliacaoDia(
            integration_id=loja.integration_id,
            dia=date(2026, 11, 20),
            fechado_em=datetime(2026, 11, 21, 12, tzinfo=UTC),
            fechado_por="cairo sa",
            fechado_motivo="linha duplicada no relatório do MP",
        )
    )
    await db.commit()

    # no dia seguinte a leitura ainda relê a janela (linha atrasada pode chegar): espera
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 21, 12, tzinfo=UTC))
    await db.commit()
    assert "gemea_de_outro_codigo_apagada" not in res

    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 23, 9, tzinfo=UTC))
    await db.commit()
    assert res["gemea_de_outro_codigo_apagada"] == 1
    gemeas = (
        (
            await db.execute(
                select(ConciliacaoMovimento).where(
                    ConciliacaoMovimento.debito == Decimal("76388.33")
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(gemeas) == 1
    (guardada,) = gemeas[0].raw[ext.CHAVE_GEMEAS_APAGADAS]
    # a que saiu fica guardada inteira (dá pra devolver), com o outro código
    assert guardada["linha"]["NET_DEBIT_AMOUNT"] == "76388.33"
    assert {guardada["pagamento_id"], gemeas[0].pagamento_id} == {"190821608938", "2363933120"}
    assert (await _totais_dia(db, loja, date(2026, 11, 20)))["diferenca"] == 0
    dia = (
        await db.execute(select(ConciliacaoDia).where(ConciliacaoDia.dia == date(2026, 11, 20)))
    ).scalar_one()
    assert dia.fechado_em is None and "outro código" in (dia.reaberto_motivo or "")

    # a releitura da janela traz as duas de novo: a apagada não volta
    de_novo = await ext.ingerir_csv(db, loja, CSV_GEMEAS)
    await db.commit()
    assert de_novo["gemeas_ja_apagadas"] == 1 and de_novo["inseridos"] == 0
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 23, 10, tzinfo=UTC))
    assert "gemea_de_outro_codigo_apagada" not in res
    assert (await _totais_dia(db, loja, date(2026, 11, 20)))["diferenca"] == 0


# jlas2 21/11 22:20: no relatório seguinte a cópia veio com OUTRO saldo depois (a ordem
# das linhas do mesmo segundo mudou): −60.092,45 na cópia × 14.431,24 na que já estava.
CSV_GEMEAS_SALDO_DIFERENTE = "\n".join(
    [
        ",".join(_CAB_RELATORIO_MP),
        _linha_relatorio_mp(
            DATE="2026-11-20T18:00:00.000-03:00",
            SOURCE_ID="186000000002",
            RECORD_TYPE="release",
            DESCRIPTION="payment",
            NET_CREDIT_AMOUNT="10931.77",
            NET_DEBIT_AMOUNT="0.00",
            GROSS_AMOUNT="10931.77",
            ORDER_ID=SEM_BLING,
            BALANCE_AMOUNT="10931.77",
        ),
        _segurado_mp("21T22:20:22", "2363933120", debito="71024.22", saldo="-60092.45"),
        _segurado_mp("21T22:20:22", "2363933120", credito="74523.69", saldo="14431.24"),
        _segurado_mp("21T22:20:22", "2363933120", debito="3499.47", saldo="10931.77"),
        _segurado_mp("21T22:20:22", "190998255960", debito="71024.22", saldo="14431.24"),
        _segurado_mp("21T22:23:10", "2363933120", credito="3499.47", saldo="14431.24"),
    ]
)


async def test_gemea_de_outro_codigo_com_outro_saldo_depois(db, make_user):
    """A cópia com outro saldo depois também sai — a conta refeita do dia é a prova."""
    loja, _integ = await _loja(db, make_user)
    await ext.ingerir_csv(db, loja, CSV_GEMEAS_SALDO_DIFERENTE)
    await db.commit()
    assert (await _totais_dia(db, loja, date(2026, 11, 21)))["diferenca"] == 71024.22
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 23, 12, tzinfo=UTC))
    await db.commit()
    assert res["gemea_de_outro_codigo_apagada"] == 1
    assert (await _totais_dia(db, loja, date(2026, 11, 21)))["diferenca"] == 0


async def test_gemea_de_outro_codigo_fica_quando_o_saldo_do_dia_bate(db, make_user):
    """Segura, solta e segura de novo o mesmo valor no mesmo segundo: as duas "seguras"
    têm o mesmo saldo depois, de códigos diferentes, e são linhas de verdade — o saldo do
    dia bate com as duas, então nenhuma some."""
    loja, _integ = await _loja(db, make_user)
    venda = _mov(loja, "venda_liberada", datetime(2026, 11, 21, 9, tzinfo=UTC), credito="100.00")
    venda.saldo_apos = Decimal("100.00")
    quando = datetime(2026, 11, 21, 12, tzinfo=UTC)
    segura = _mov(loja, "cobranca_divida", quando, debito="50.00", pagamento="C")
    segura.saldo_apos = Decimal("50.00")
    solta = _mov(loja, "cobranca_divida", quando, credito="50.00", pagamento="C")
    solta.saldo_apos = Decimal("100.00")
    de_novo = _mov(loja, "cobranca_divida", quando, debito="50.00", pagamento="D")
    de_novo.saldo_apos = Decimal("50.00")
    db.add_all([venda, segura, solta, de_novo])
    await db.commit()
    assert (await _totais_dia(db, loja, date(2026, 11, 21)))["diferenca"] == 0
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 22, 9, tzinfo=UTC))
    await db.commit()
    assert "gemea_de_outro_codigo_apagada" not in res
    for m in (segura, de_novo):
        await db.refresh(m)  # ainda existem


async def test_recalculo_marca_reserva_na_conta_bloqueada(db, make_user):
    """23/11 (jlas2): depois que uma pessoa classificou o segurado pra dívida "Reserva"
    (conta bloqueada, 08/11), todo segurado e soltura seguintes que o robô classificou
    "Fatura do ML" ou deixou sem dono viram "Reserva" — o "reservado" passa a ser o que o
    MP ainda segura. Antes do marco e o que a pessoa mexeu ficam como estão; e o "segura
    de novo" grande não volta a sem dono pela regra da fatura."""
    from app.routers.conciliacao import _dinheiro_da_loja

    loja, _integ = await _loja(db, make_user)

    def resumo(chave: str, de: str, ate: str, pago: float, divida: float) -> ConciliacaoSync:
        return ConciliacaoSync(
            integration_id=loja.integration_id,
            origem="ml_fatura",
            chave=f"{chave}|resumo",
            status="lido",
            lido_em=datetime(2026, 11, 9, 9, tzinfo=UTC),
            detalhe={
                "resumo": {
                    "period": {"key": chave, "date_from": de, "date_to": ate},
                    "payment_collected": {"total_payment": -pago, "total_debt": divida},
                }
            },
        )

    def segurado(quando, *, credito="0", debito="0", cls="fatura_ml", pessoa=None):
        m = _mov(loja, "cobranca_divida", quando, credito=credito, debito=debito)
        m.classificacao, m.vinculado_por = cls, pessoa
        return m

    antes = segurado(datetime(2026, 11, 5, 12, tzinfo=UTC), debito="100.00")
    marco = segurado(
        datetime(2026, 11, 8, 10, 32, tzinfo=UTC),
        debito="17353.77",
        cls="reserva",
        pessoa="cairo sa",
    )
    venda_segurada = segurado(datetime(2026, 11, 11, 12, tzinfo=UTC), debito="715.05")
    solta = segurado(datetime(2026, 11, 20, 19, tzinfo=UTC), credito="18068.82")
    segura_de_novo = segurado(datetime(2026, 11, 20, 19, tzinfo=UTC), debito="17500.00", cls=None)
    da_pessoa = segurado(datetime(2026, 11, 21, 12, tzinfo=UTC), debito="10.00", pessoa="cairo sa")
    db.add_all(
        [
            resumo("2026-11-01", "2026-10-23", "2026-11-22", 0.0, 1136.40),
            resumo("2026-12-01", "2026-11-23", "2026-12-22", 0.0, 0.0),
            resumo("2026-10-01", "2026-09-23", "2026-10-22", 1800.43, 0.0),
            antes,
            marco,
            venda_segurada,
            solta,
            segura_de_novo,
            da_pessoa,
        ]
    )
    await db.commit()
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 23, 9, tzinfo=UTC))
    await db.commit()
    assert res["reserva_conta_bloqueada"] == 3
    assert "reserva_maior_que_a_fatura" not in res
    for m in (antes, marco, venda_segurada, solta, segura_de_novo, da_pessoa):
        await db.refresh(m)
    assert antes.classificacao == "fatura_ml"
    assert da_pessoa.classificacao == "fatura_ml"
    assert {venda_segurada.classificacao, solta.classificacao, segura_de_novo.classificacao} == {
        "reserva"
    }
    # 17.353,77 + 715,05 − 18.068,82 + 17.500,00: o que o MP segura agora
    assert (await _dinheiro_da_loja(db, loja))["reservado"] == 17500.00
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 23, 10, tzinfo=UTC))
    assert "reserva_conta_bloqueada" not in res

    # a pessoa tira o "Reserva" do marco: o robô devolve as dele pra "Fatura do ML"
    marco.classificacao = "fatura_ml"
    await db.commit()
    res = await calc.recalcular_loja(db, loja, agora=datetime(2026, 11, 23, 11, tzinfo=UTC))
    await db.commit()
    assert res["reserva_conta_bloqueada"] == 3
    for m in (venda_segurada, solta, segura_de_novo):
        await db.refresh(m)
        assert calc.CHAVE_RESERVA_POR_BLOQUEIO not in m.raw
    assert venda_segurada.classificacao == "fatura_ml" and solta.classificacao == "fatura_ml"


async def test_conferido_tira_do_onde_agir_ate_mudar_algo(db, make_user, auth_as, client):
    """23/11 (Vinicius: "eu marco como conferido, não era pra sumir?"): conferido = "já vi,
    estou esperando". O pedido sai do cartão amarelo (e da contagem) e vai pra lista
    "esperando"; volta sozinho quando muda algo do que a pessoa viu (aqui: entra dinheiro)
    ou quando chega a data. Data de volta no passado é recusada."""
    from app.routers.conciliacao import _esperando

    loja, _integ = await _loja(db, make_user)
    sem_liberar = {
        "situacao": "vencido",
        "etapa": "pendencia",
        "recebido": None,
        "liberado_em": None,
        "liberado_valor": None,
        "bateu_em": None,
        "sobrou": None,
        "dif_previsto_recebido": None,
    }
    a = await _pedido_conciliado(loja, pedido_bling="306090", numeroloja="A1", **sem_liberar)
    b = await _pedido_conciliado(loja, pedido_bling="306028", numeroloja="A2", **sem_liberar)
    db.add_all([a, b])
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True, "edit": True}}))

    async def cartao_vencidos() -> str | None:
        r = await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-13"})
        assert r.status_code == 200, r.text
        titulos = [x["titulo"] for x in r.json()["agir"] if "sem liberação" in x["titulo"]]
        return titulos[0] if titulos else None

    assert await cartao_vencidos() == "jlas2 · 2 venda(s) sem liberação, prazo vencido"

    r = await client.patch(
        "/api/conciliacao/pedidos/306090",
        json={"loja": "jlas2", "conferido": True, "conferido_motivo": " celular voltando "},
    )
    assert r.status_code == 200, r.text
    p = r.json()["pedido"]
    assert p["esperando"] is True and p["conferido_motivo"] == "celular voltando"
    assert p["conferido_ate"] is not None  # padrão: daqui a 7 dias
    resumo = (await client.get("/api/conciliacao/resumo", params={"dia": "2026-10-13"})).json()
    assert await cartao_vencidos() == "jlas2 · 1 venda(s) sem liberação, prazo vencido"
    # o "Ver pedidos" do cartão lista os dois: o cartão avisa
    (cartao,) = [x for x in resumo["agir"] if "sem liberação" in x["titulo"]]
    assert cartao["detalhe"].endswith("+1 conferido(s) esperando, na lista também")
    assert [(e["pedido"], e["motivo"]) for e in resumo["esperando"]] == [
        ("306090", "celular voltando")
    ]
    # 17/12 (M-1069): o nº na plataforma vai junto ("pedido" continua a chave)
    assert resumo["esperando"][0]["numeroloja"] == "A1"
    assert resumo["cartoes"]["vencidos"] == 1

    # data de volta hoje (ou antes) não vale
    hoje = (await client.get("/api/conciliacao/pedidos/306090", params={"loja": "jlas2"})).json()
    r = await client.patch(
        "/api/conciliacao/pedidos/306028",
        json={"loja": "jlas2", "conferido": True, "conferido_ate": "2026-01-01"},
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "data_de_volta_no_passado"

    # entrou dinheiro no pedido: volta pro amarelo sozinho, o ✓ continua
    await db.refresh(a)
    a.recebido = Decimal("-0.49")
    await db.commit()
    assert await cartao_vencidos() == "jlas2 · 2 venda(s) sem liberação, prazo vencido"
    p = (await client.get("/api/conciliacao/pedidos/306090", params={"loja": "jlas2"})).json()
    assert p["pedido"]["conferido"] is True and p["pedido"]["esperando"] is False
    assert hoje["pedido"]["esperando"] is True
    # conferir de novo (sem desmarcar): foto nova, sai do amarelo outra vez
    r = await client.patch(
        "/api/conciliacao/pedidos/306090", json={"loja": "jlas2", "conferido": True}
    )
    assert r.json()["pedido"]["esperando"] is True
    assert await cartao_vencidos() == "jlas2 · 1 venda(s) sem liberação, prazo vencido"

    # chegou a data de olhar de novo: volta também
    await db.refresh(b)
    b.conferido_em = datetime(2026, 11, 23, 12, tzinfo=UTC)
    b.conferido_foto = {
        "situacao": "vencido",
        "etapa": "pendencia",
        "recebido": None,
        "custo": "500.00",
    }
    b.conferido_ate = date(2026, 11, 30)
    assert _esperando(b, date(2026, 11, 29)) is True
    assert _esperando(b, date(2026, 11, 30)) is False
    # desmarcar limpa tudo
    r = await client.patch(
        "/api/conciliacao/pedidos/306090", json={"loja": "jlas2", "conferido": False}
    )
    p = r.json()["pedido"]
    assert p["conferido"] is False and p["conferido_ate"] is None and p["conferido_motivo"] is None


async def test_produto_de_volta_ao_estoque_zera_o_custo_em_qualquer_situacao(db, make_user):
    """23/11 (Vinicius: "daí o custo sai dobrado, não vai? vendeu de novo…" → "Sim, faz
    isso"): o produto que voltou novo ao estoque vai ser vendido de novo e o custo dele
    entra na venda nova — então sai deste pedido em qualquer situação do dinheiro
    (estornado depois do dinheiro entrar) e também no pedido já finalizado com custo
    (poofy (amazon) 306219 e Mini (tiktok) 305871). "Trocado" que entrou Novo conta;
    Trocado que entrou Usado, e Usado, ficam com a pessoa."""
    loja, _ = await _loja(db, make_user)
    d = lambda dia: datetime(2026, 10, dia, 12, tzinfo=UTC)  # noqa: E731

    def pedido(numero: str, venda: str, custo: float) -> None:
        linha = _pedido_bling(numero, venda, d(6), "216.00", custo)
        linha.bling_id = int(numero) * 10
        linha.item_codigo = "b009.18"
        db.add(linha)
        db.add(_fin(loja.integration_id, venda, gross="216", fee="0", freight="0", net="216"))
        liberou = _mov(loja, "venda_liberada", d(10), credito="216.00", pedido_mkt=venda)
        liberou.created_at = d(10)
        estorno = _mov(loja, "mediacao", d(11), debito="242.92", pedido_mkt=venda)
        estorno.created_at = d(11)
        db.add_all([liberou, estorno])

    pedido("306219", "2000030621900001", 100.0)  # estornado depois, mala voltou Nova
    db.add(_devolucao("306219", "2000030621900001", "b009.18"))
    pedido("305871", "2000030587100001", 100.0)  # vai ser finalizado antes de voltar
    pedido("306301", "2000030630100001", 100.0)  # Trocado que entrou Novo
    db.add(
        _devolucao(
            "306301",
            "2000030630100001",
            "b009.18",
            condicao_produto="Trocado",
            troca_sku="b020.24",
            troca_condicao="Novo",
        )
    )
    pedido("306302", "2000030630200001", 100.0)  # Trocado que entrou Usado
    db.add(
        _devolucao(
            "306302",
            "2000030630200001",
            "b009.18",
            condicao_produto="Trocado",
            troca_sku="b020.24",
            troca_condicao="Usado",
        )
    )
    pedido("306303", "2000030630300001", 100.0)  # voltou Usado
    db.add(_devolucao("306303", "2000030630300001", "b009.18", condicao_produto="Usado"))
    await db.commit()

    await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 12, 12, tzinfo=UTC))
    await db.commit()
    p = await _conciliado(db, "306219")
    assert p.situacao == "estornado_depois"
    assert p.custo == Decimal("0") and p.custo_regra == "devolvido"
    assert p.sobrou == Decimal("-26.92")
    assert "o produto voltou novo ao estoque (Devoluções): custo zero" in p.motivo
    assert (await _conciliado(db, "306301")).custo_regra == "devolvido"
    for numero in ("306302", "306303", "305871"):
        outro = await _conciliado(db, numero)
        assert outro.custo_regra == "cheio" and outro.custo == Decimal("100.00"), numero

    # 305871: alguém finalizou com o custo; depois o produto voltou novo ao estoque
    fin = await _conciliado(db, "305871")
    fin.etapa, fin.etapa_em, fin.etapa_motivo = "finalizado", d(12), "custo mantido"
    db.add(_devolucao("305871", "2000030587100001", "b009.18"))
    await db.commit()
    await calc.recalcular_loja(db, loja, agora=datetime(2026, 10, 13, 12, tzinfo=UTC))
    await db.commit()
    fin = await _conciliado(db, "305871")
    assert fin.custo == Decimal("0") and fin.custo_regra == "devolvido"
    assert fin.etapa == "finalizado"  # continua finalizado; o motivo diz por que zerou
    assert "custo zero" in fin.motivo
