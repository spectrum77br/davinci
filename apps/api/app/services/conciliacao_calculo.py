"""Conciliação — o recálculo: uma linha por pedido do Bling com as quatro
versões do dinheiro, o resultado, a situação e a etapa.

Regras (decididas com o Vinicius em 14/10/2026, `docs/conciliacao-avaliacao.md`):

* Entram os pedidos da loja vendidos a partir de `conciliacao_lojas.inicio`.
  Movimento de pedido anterior ganha a classificação `anterior_ao_inicio`.
* Recebido = créditos − débitos dos movimentos de dinheiro do extrato (as
  reservas são dinheiro travado e ficam de fora). Líquido previsto = o da
  Margem (`marketplace_order_financials.net_amount`).
* Situação: bateu / recebido a menos / a mais / aguardando / vencido /
  estornado depois / cancelado / Bling ≠ venda / sem venda. Tolerância R$ 0,05.
* Etapa: aguardando → conciliado ou pendência → finalizado (sozinho, 7 dias
  depois de bater sem novidade ou quando a diferença é só afiliado da Shopee;
  à mão quando teve pendência) → reaberto (chegou movimento depois de
  finalizado) → finalizado de novo.
* Sobrou = recebido (ou previsto, enquanto não liberou) − custo − reembolso;
  margem = sobrou ÷ custo, a mesma conta da Margem.
* Rateio de despesa (tarefa 14, 19/11): a parte do pedido nos rateios ativos sai do
  Sobrou como o ICMS DIFAL — fora do recebido e da situação (`conciliacao_rateio`).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import (
    BlingOrder,
    ConciliacaoLoja,
    ConciliacaoMovimento,
    ConciliacaoPedido,
    Devolution,
    Integration,
    Logistica,
    MarketplaceOrderFinancial,
    SituacaoBling,
)
from app.models.conciliacao import (
    ETAPA_PELO_ROBO,
    ORIGEM_CARTEIRA,
    ORIGEM_EXTRATO,
    ORIGEM_FATURA,
    ORIGEM_TEMU,
    ORIGEM_TIKTOK,
    ORIGENS_EXTRATO,
)
from app.services.conciliacao_dias import reabrir_dias
from app.services.conciliacao_extrato import (
    CHAVE_GEMEAS_APAGADAS,
    TIPOS_RESERVA,
    apagar_duplicatas_pobres,
    bling_store_ids_da_loja,
    classificar_cobrancas_da_fatura,
    classificar_vendas_desfeitas,
    resolver_pedidos_bling,
)
from app.services.conciliacao_fatura import tipo_do_detalhe
from app.services.conciliacao_rateio import rateio_por_pedido, vigiar_rateios
from app.services.devolution_stock_return import ESTOQUE_OK, status_estoque
from app.services.reembolso_sync import reembolsos_que_contam

logger = structlog.get_logger()
BRT = ZoneInfo("America/Sao_Paulo")

TOLERANCIA = Decimal("0.05")
CENTAVO = Decimal("0.01")
# o que a Shopee cobra em cima da comissão de afiliados (27 de 27 pedidos de 04/11)
TAXA_SOBRE_AFILIADOS = Decimal("0.14")
DIAS_FINALIZAR = 7
DIAS_VENCIDO_SEM_PREVISAO = 45
FOLGA_PREVISAO = timedelta(days=2)
# TikTok que devolveu o dinheiro ao comprador antes de liquidar (estimativa negativa):
# espera a liquidação descontar até N dias depois da previsão; depois volta a vencido
DIAS_DEVOLVIDO_SEM_LIQUIDAR = 30
# Shopee e TikTok não dizem quando liberam (16/10, revisão): 2.230 pedidos "aguardando"
# sem data e o "vencido" nunca disparava. Previsão = entrega confirmada (Logística) +
# N dias; sem entrega lida, data do pedido + M dias. (plataforma: (N, M) — ajustar aqui.)
PRAZO_LIBERACAO: dict[str, tuple[int, int]] = {"shopee": (9, 22), "tiktok": (9, 22)}
# Situação do Bling que quer dizer "não vai receber": cancelado ou excluído (16/10,
# revisão: 13 pedidos excluídos no Bling ficavam "aguardando" pra sempre)
BLING_DESFEITO = ("cancelado", "excluido", "excluído")
MARGEM_MAXIMA = Decimal("999999")  # Numeric(10,4) da coluna margem
ZERO = Decimal("0.00")


def _d(v: Any) -> Decimal | None:
    if v is None:
        return None
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"))
    except Exception:  # noqa: BLE001
        return None


def _soma(valores: list[Decimal | None]) -> Decimal:
    return sum((v for v in valores if v is not None), ZERO)


def _previsao_do_billing(raw: Any) -> datetime | None:
    """`raw.billing.results[].payment_info[].money_release_date` da Margem."""
    if not isinstance(raw, dict):
        return None
    billing = raw.get("billing")
    if not isinstance(billing, dict):
        return None
    for res in billing.get("results") or []:
        if not isinstance(res, dict):
            continue
        for p in res.get("payment_info") or []:
            if isinstance(p, dict) and p.get("money_release_date"):
                try:
                    d = datetime.fromisoformat(str(p["money_release_date"]))
                except ValueError:
                    continue
                return d if d.tzinfo else d.replace(tzinfo=BRT)
    return None


def e_difal_do_pedido(m: Any) -> bool:
    """Linha de ICMS DIFAL da carteira da Shopee (09/11): vai pro Sobrou do pedido."""
    return m.origem == ORIGEM_CARTEIRA and m.tipo == "imposto"


def _venda_cancelada(fin: MarketplaceOrderFinancial | None) -> bool:
    if fin is None:
        return False
    liquido = _d(fin.net_amount)
    estorno = _d(fin.refund_amount)
    if liquido is not None and liquido == ZERO and estorno and estorno > ZERO:
        return True
    raw = fin.raw if isinstance(fin.raw, dict) else {}
    order = raw.get("order") if isinstance(raw.get("order"), dict) else {}
    return str(order.get("status") or "").lower() == "cancelled"


def conta_ml_desfeita(venda: MarketplaceOrderFinancial | None) -> dict[str, Decimal | None] | None:
    """A conta que a venda do ML tinha antes de ser desfeita (a Margem zera a venda
    desfeita e guarda a conta em `raw`). 04/11 (Vinicius, 305862: "não existe pedido ML
    sem tarifa"): o previsto é o que a venda prometeu; o estorno aparece depois, à parte."""
    raw = venda.raw if (venda is not None and isinstance(venda.raw, dict)) else None
    conta = raw.get("conta_antes_de_desfazer") if raw else None
    if not isinstance(conta, dict):
        return None
    return {k: _d(conta.get(k)) for k in ("tarifa", "frete", "cupom", "liquido")}


def _teve_troca(venda: MarketplaceOrderFinancial | None) -> bool:
    raw = venda.raw if (venda is not None and isinstance(venda.raw, dict)) else None
    troca = raw.get("ml_troca") if raw else None
    return isinstance(troca, dict) and bool(troca.get("novos_pedidos"))


def _escrow_income(venda: MarketplaceOrderFinancial | None) -> dict[str, Any] | None:
    raw = venda.raw if (venda is not None and isinstance(venda.raw, dict)) else None
    escrow = raw.get("escrow") if raw else None
    income = escrow.get("order_income") if isinstance(escrow, dict) else None
    return income if isinstance(income, dict) and income.get("escrow_amount") is not None else None


def conta_shopee(venda: MarketplaceOrderFinancial | None) -> dict[str, Decimal] | None:
    """A conta da venda do jeito que a tela da Shopee mostra em "Detalhes de Renda"
    (15/10, pedido 301438): preço de venda − subsídio da Shopee no produto = subtotal
    dos produtos; ± frete da loja; − cupons da loja; − taxas e encargos (líquidas do
    subsídio) = renda do pedido. A Margem guarda as taxas BRUTAS (722,36) e o desconto
    de tabela (5.078); aqui é o líquido (354,85) e só o que sai do bolso da loja."""
    inc = _escrow_income(venda)
    if inc is None:
        return None

    def d(k: str) -> Decimal:
        v = inc.get(k)
        try:
            return Decimal(str(v)) if v not in (None, "") else ZERO
        except Exception:  # noqa: BLE001
            return ZERO

    rebate = inc.get("seller_product_rebate")
    rebate_valor = Decimal(str(rebate.get("amount") or 0)) if isinstance(rebate, dict) else ZERO
    preco = d("order_selling_price") or d("cost_of_goods_sold")
    # 27/10 (303469 ATV, tela "Detalhes de Renda"): Preço do Produto 627 − Cupom 25 =
    # Subtotal 602 = cost_of_goods_sold 681 − rebate 79. Quase sempre o preço de venda
    # é igual ao cost_of_goods_sold e o "subsídio" é o rebate; quando difere (3 em 227
    # pedidos lidos), só cost_of_goods_sold − rebate fecha a renda do pedido
    subtotal_produtos = (d("cost_of_goods_sold") or preco) - rebate_valor
    subsidio = preco - subtotal_produtos
    # 15/10, Vinicius: afiliados não é "a porcentagem sempre igual" — sai da tarifa
    # e vai pra Extras; a tarifa fica com comissão, serviço, transação e encargos
    afiliados = d("order_ams_commission_fee")
    taxas = (
        d("net_commission_fee")
        + d("net_service_fee")
        + d("shipping_seller_protection_fee_amount")
        + d("seller_transaction_fee")
        + d("campaign_fee")
    )
    frete_loja = (
        d("actual_shipping_fee") - d("buyer_paid_shipping_fee") - d("shopee_shipping_rebate")
    )
    cupons = d("voucher_from_seller") + d("seller_coin_cash_back")
    return {
        "preco": preco,
        "subsidio": subsidio,
        "subtotal_produtos": subtotal_produtos,
        "frete_loja": frete_loja,
        "cupons": cupons,
        "taxas": taxas,
        "afiliados": afiliados,
        "renda": d("escrow_amount"),
    }


def conta_em_texto(conta: dict[str, Decimal]) -> dict[str, str]:
    """A conta da Shopee como vai pro JSON de `conta_na_venda`."""
    return {k: str(v) for k, v in conta.items()}


def conta_de_texto(guardada: Any) -> dict[str, Decimal] | None:
    """`conta_na_venda` de volta em Decimal (None se não tem ou está estragada)."""
    if not isinstance(guardada, dict) or guardada.get("renda") is None:
        return None
    try:
        return {k: Decimal(str(v)) for k, v in guardada.items() if v is not None}
    except InvalidOperation:
        return None


_LINHAS_DA_CONTA = (
    ("preco", "preço"),
    ("subsidio", "subsídio"),
    ("frete_loja", "frete"),
    ("cupons", "cupons"),
    ("taxas", "taxas"),
    ("afiliados", "afiliados"),
)


def mudancas_da_conta(antes: dict[str, Decimal], depois: dict[str, Decimal]) -> str | None:
    """O que a Shopee mudou na conta entre a venda e a liberação (03/11, vortan 306115:
    "afiliados 0.00 → 10.32, taxas 124.90 → 126.34")."""
    partes = [
        f"{rotulo} {antes.get(k, ZERO):.2f} → {depois.get(k, ZERO):.2f}"
        for k, rotulo in _LINHAS_DA_CONTA
        if abs(depois.get(k, ZERO) - antes.get(k, ZERO)) > TOLERANCIA
    ]
    return "na liberação a Shopee mudou " + ", ".join(partes) if partes else None


def so_cobrancas_mudaram(antes: dict[str, Decimal], depois: dict[str, Decimal]) -> bool:
    """Entre a venda e a liberação só mudou o que a Shopee cobra (taxas, afiliados,
    cupons): mesmo preço, subsídio e frete, e a renda mudou exatamente isso. Devolução
    ou reembolso antes de liberar mexe em outra coisa — aí o previsto continua sendo a
    conta da liberação, como antes de 03/11."""

    def dif(k: str) -> Decimal:
        return depois.get(k, ZERO) - antes.get(k, ZERO)

    if any(abs(dif(k)) > TOLERANCIA for k in ("preco", "subsidio", "frete_loja")):
        return False
    cobrado = dif("taxas") + dif("afiliados") + dif("cupons")
    return abs(dif("renda") + cobrado) <= TOLERANCIA


def previsto_que_zerou(
    venda: MarketplaceOrderFinancial | None, anterior: ConciliacaoPedido | None
) -> Decimal | None:
    """O previsto que a TikTok apagou (05/11, Poofy 306443: "não entendo como pode ter um
    pedido sem valor previsto"). Enquanto não liquida só existe a estimativa dela, e o
    reembolso leva a estimativa a zero: o painel gravava o zero por cima do que a venda
    prometeu. Devolve o último previsto guardado, ou None se não há o que manter."""
    if venda is None or anterior is None or venda.status != "estimated":
        return None
    if _d(venda.net_amount) != ZERO or _venda_cancelada(venda):
        return None
    guardado = anterior.venda_liquido
    return guardado if guardado is not None and guardado > ZERO else None


def baixa_de_afiliados(
    antes: dict[str, Decimal], depois: dict[str, Decimal], diferenca: Decimal | None
) -> str | None:
    """O motivo pra finalizar sozinho o "recebido a menos" que é só afiliado (05/11,
    Vinicius: "não gostaria que ficasse esses amarelo para sempre"). Vale quando a
    diferença inteira é a comissão de afiliados mais os 14% que a Shopee cobra em cima
    dela, ao centavo. Cupom, frete, taxa fora dos 14% ou um centavo sobrando devolvem
    None: o pedido continua pendência pra alguém olhar."""

    def dif(k: str) -> Decimal:
        return depois.get(k, ZERO) - antes.get(k, ZERO)

    afiliados, taxa = dif("afiliados"), dif("taxas")
    if diferenca is None or afiliados <= ZERO:
        return None
    if any(abs(dif(k)) >= CENTAVO for k in ("preco", "subsidio", "frete_loja", "cupons")):
        return None
    if abs(taxa - afiliados * TAXA_SOBRE_AFILIADOS) > CENTAVO / 2:  # só o arredondamento
        return None
    if abs(diferenca + afiliados + taxa) >= CENTAVO:
        return None
    return f"só afiliados: {afiliados:.2f} + {taxa:.2f} de taxa em cima deles = toda a diferença"


_TAXAS_TIKTOK_CONHECIDAS = (
    "platform_commission_amount",
    "transaction_fee_amount",
    "referral_fee_amount",
    "affiliate_commission_amount",
    "affiliate_ads_commission_amount",
    "affiliate_partner_commission_amount",
)


def conta_tiktok_de_transacoes(txs: list[Any]) -> dict[str, Decimal] | None:
    """A conta de um pedido como a TikTok fecha no extrato diário (15/10, Mini):
    soma as transações do pedido (estorno liquidado depois vem como outra transação).
    Os campos vêm COM sinal (taxa, frete e reembolso negativos; receita positiva), e
    a identidade que a Margem conferiu em pedidos reais é
    liquidação = receita + taxas + frete (+ ajustes). O que sobrar vai pra "outros",
    pra tabela sempre fechar."""
    txs = [t for t in txs if isinstance(t, dict)]
    if not txs:
        return None

    def soma(*chaves: str) -> Decimal:
        total = ZERO
        for t in txs:
            for k in chaves:
                v = t.get(k)
                if v in (None, ""):
                    continue
                try:
                    total += Decimal(str(v))
                except (InvalidOperation, ValueError):
                    continue
        return total.quantize(Decimal("0.01"))

    apos = soma("after_seller_discounts_subtotal_amount")
    receita = soma("revenue_amount")
    comissao = soma("platform_commission_amount")
    taxa_transacao = soma("transaction_fee_amount", "referral_fee_amount")
    afiliados = soma(
        "affiliate_commission_amount",
        "affiliate_ads_commission_amount",
        "affiliate_partner_commission_amount",
    )
    taxas = soma("fee_amount")
    frete = soma("shipping_cost_amount")
    ajustes = soma("adjustment_amount")
    liquido = soma("settlement_amount")
    return {
        "vendas_brutas": soma("gross_sales_amount"),
        "desconto_loja": soma("seller_discount_amount"),  # negativo
        "apos_desconto": apos,
        # subsídio da TikTok no produto, reembolsos ao cliente e o mais que entra na receita
        "outros_receita": receita - apos,
        "receita": receita,
        "comissao": comissao,
        "taxa_transacao": taxa_transacao,
        "afiliados": afiliados,
        "outras_taxas": taxas - (comissao + taxa_transacao + afiliados),
        "taxas": taxas,  # negativo
        "frete": frete,  # negativo = a loja pagou; positivo = sobrou do que o cliente pagou
        "frete_real": soma("actual_shipping_fee_amount"),
        "frete_cliente": soma("customer_paid_shipping_fee_amount"),
        "ajustes": ajustes,
        "outros": liquido - (receita + taxas + frete + ajustes),
        "liquido": liquido,
    }


def conta_tiktok(venda: MarketplaceOrderFinancial | None) -> dict[str, Decimal] | None:
    """A conta do pedido a partir do que a Margem guardou (`raw.settlements` = a
    resposta de `orders/{id}/statement_transactions`). Pedido só estimado (unsettled)
    não tem transação ainda → None."""
    raw = venda.raw if (venda is not None and isinstance(venda.raw, dict)) else None
    body = raw.get("settlements") if raw else None
    data = body.get("data") if isinstance(body, dict) else None
    txs = data.get("statement_transactions") if isinstance(data, dict) else None
    return conta_tiktok_de_transacoes(txs if isinstance(txs, list) else [])


def conta_amazon_de_transacoes(txs: list[Any]) -> dict[str, Decimal] | None:
    """A conta de um pedido na Amazon somando as quebras de todas as transações dele
    (Shipment + ServiceFee + Refund…), como a tela Transações (15/10, seção 24)."""
    from collections import defaultdict

    from app.services.conciliacao_amazon import conta_amazon_de_quebras, somar_quebras

    # só a venda e as tarifas dela (Shipment + ServiceFee): estorno é "depois", não
    # faz parte do que a venda prometeu (15/10, Amazon 302142)
    txs = [
        t
        for t in txs
        if isinstance(t, dict)
        and str(t.get("transactionType") or "Shipment") in ("Shipment", "ServiceFee")
    ]
    # 19/10 (revisão): depois que a reserva libera, a API devolve o lançamento DUAS vezes
    # (o original vira DEFERRED_RELEASED e aparece outro RELEASED, mesmo valor) — a
    # Margem soma os dois no líquido (kia 301678: 446,20 → 892,40). Aqui a repetição sai.
    originais = Counter(
        (str(t.get("transactionType")), str((t.get("totalAmount") or {}).get("currencyAmount")))
        for t in txs
        if str(t.get("transactionStatus") or "") == "DEFERRED_RELEASED"
    )
    sem_repeticao: list[dict[str, Any]] = []
    for t in sorted(txs, key=lambda x: str(x.get("postedDate") or "")):
        k = (
            str(t.get("transactionType")),
            str((t.get("totalAmount") or {}).get("currencyAmount")),
        )
        if str(t.get("transactionStatus") or "") == "RELEASED" and originais.get(k, 0) > 0:
            originais[k] -= 1
            continue
        sem_repeticao.append(t)
    txs = sem_repeticao
    if not txs:
        return None
    acc: dict[str, Decimal] = defaultdict(Decimal)
    total = ZERO
    for t in txs:
        somar_quebras(t.get("breakdowns"), acc)
        for it in t.get("items") or []:
            if isinstance(it, dict):
                somar_quebras(it.get("breakdowns"), acc)
        amt = (t.get("totalAmount") or {}).get("currencyAmount")
        try:
            total += Decimal(str(amt)) if amt not in (None, "") else ZERO
        except InvalidOperation:
            pass
    conta = conta_amazon_de_quebras(dict(acc))
    conta["liquido"] = total.quantize(Decimal("0.01"))
    conta["outros"] = conta["liquido"] - (
        conta["produto"] + conta["frete_cliente"] + conta["promocao"] + conta["tarifas"]
    )
    return conta


def _am_proprio(venda: MarketplaceOrderFinancial | None) -> bool:
    """Envio próprio da Amazon pela conta do pedido: frete cobrado do cliente e nenhuma
    etiqueta Easy Ship (quando a Logística ainda não classificou o canal)."""
    c = conta_amazon(venda)
    return bool(c and c["frete_cliente"] > ZERO and not c["etiqueta"])


def motivo_amazon(movs: list[ConciliacaoMovimento]) -> str | None:
    """Em que momento o dinheiro do pedido está na Amazon (15/10, Vinicius): "preso na
    reserva" enquanto algum lançamento é DEFERRED; senão "liberado em dd/mm"."""
    lancamentos = [m for m in movs if m.tipo == "venda_liberada"]
    if not lancamentos:
        return None
    if any(m.sub_tipo == "DEFERRED" for m in lancamentos):
        return "preso na reserva"
    datas = []
    for m in lancamentos:
        raw = m.raw if isinstance(m.raw, dict) else {}
        quando = raw.get("_liberado_em")
        try:
            datas.append(datetime.fromisoformat(str(quando)) if quando else m.data)
        except ValueError:
            datas.append(m.data)
    ultima = max(datas)
    return f"liberado em {ultima.astimezone(BRT):%d/%m}"


def conta_amazon(venda: MarketplaceOrderFinancial | None) -> dict[str, Decimal] | None:
    """A partir do que a Margem guardou (`raw.transactions` = resposta da Finances API
    por pedido). Pedido ainda não lançado (pending) → None."""
    raw = venda.raw if (venda is not None and isinstance(venda.raw, dict)) else None
    body = raw.get("transactions") if raw else None
    payload = (
        body.get("payload")
        if isinstance(body, dict) and isinstance(body.get("payload"), dict)
        else body
    )
    txs = payload.get("transactions") if isinstance(payload, dict) else None
    return conta_amazon_de_transacoes(txs if isinstance(txs, list) else [])


def _previsao_do_unsettled(raw: Any) -> datetime | None:
    """TikTok: a varredura do unsettled da Margem guarda `raw.unsettled_estimate`
    (est_settlement_amount + estimated_settlement). Quando vier uma data/epoch,
    vira a previsão de liquidação; forma desconhecida → sem previsão."""
    est = raw.get("unsettled_estimate") if isinstance(raw, dict) else None
    if not isinstance(est, dict):
        return None
    v: Any = est.get("estimated_settlement") or est.get("estimated_settlement_time")
    if isinstance(v, dict):
        v = next((x for k, x in v.items() if "time" in str(k).lower()), None)
    if v in (None, ""):
        return None
    try:
        n = int(str(v))
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(str(v))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=BRT)
    if n > 10**12:
        n //= 1000
    return datetime.fromtimestamp(n, tz=UTC) if n > 10**9 else None


def _entrou_em(m: Any) -> datetime:
    """Quando a linha chegou ao painel (16/10, revisão): o relatório do dia é lido de
    madrugada, então um movimento de ontem às 10h só existe aqui hoje — comparando pela
    data da plataforma, o pedido finalizado ontem às 15h não reabria."""
    criado = getattr(m, "created_at", None)
    return max(m.data, criado) if criado else m.data


def situacao_do_pedido(
    *,
    agora: datetime,
    data_pedido: datetime | None,
    bling_total: Decimal | None,
    venda: MarketplaceOrderFinancial | None,
    previsao: datetime | None,
    movs_extrato: list[ConciliacaoMovimento],
    fatura: dict[str, Decimal],
    bling_cancelado: bool = False,
    liquido_previsto: Decimal | None = None,
    plataforma: str | None = None,
    entregue_em: datetime | None = None,
    bling_situacao: str | None = None,
    sem_margem: bool = False,
) -> dict[str, Any]:
    """A parte pura do recálculo: devolve os números do extrato, a situação e o motivo.
    `liquido_previsto` substitui o líquido da venda da Margem (Amazon por arquivo, 16/10:
    a venda vem das próprias transações do CSV; pack do ML com vários pedidos idem)."""
    previsao_estimada = False
    if previsao is None and plataforma in PRAZO_LIBERACAO:
        previsao = _previsao_por_prazo(plataforma, data_pedido, entregue_em)
        previsao_estimada = previsao is not None
    # Amazon: lançamento ainda DEFERRED é dinheiro PRESO na reserva — não liberou
    # (16/10, Vinicius: "bateu" só quando a Amazon liberar, igual ML/Shopee/TikTok)
    presas = [m for m in movs_extrato if _presa_na_reserva(m)]
    dinheiro = [m for m in movs_extrato if m.tipo not in TIPOS_RESERVA and not _presa_na_reserva(m)]
    liberacoes = [m for m in dinheiro if m.tipo == "venda_liberada"]
    # 22/10: a liberação pode ser NEGATIVA (Shopee/TikTok: pedido reembolsado, a loja paga
    # a taxa ou o frete) — o valor liberado é crédito − débito da própria linha
    liberado_valor = (
        (_soma([m.credito for m in liberacoes]) - _soma([m.debito for m in liberacoes]))
        if liberacoes
        else None
    )
    liberado_em = max((_quando_liberou(m) for m in liberacoes), default=None)
    # o que entrou/saiu fora das linhas de liberação (compensação, ajuste, estorno), sem
    # o frete (a etiqueta faz parte da liquidação)
    fora = [m for m in dinheiro if m.tipo not in ("venda_liberada", "frete")]
    entrou_fora = _soma([m.credito for m in fora])
    recebido = (
        (_soma([m.credito for m in dinheiro]) - _soma([m.debito for m in dinheiro]))
        if dinheiro
        else None
    )
    if presas and not liberacoes:
        # Amazon preso na reserva: a etiqueta Easy Ship já debitou, mas a venda não
        # liberou — nada "entrou" ainda (16/10, revisão: 93 pedidos viravam "estornado")
        recebido = None
    # o que mexeu sem nenhuma liberação, fora o frete (a etiqueta faz parte da
    # liquidação, não é dinheiro que saiu)
    mexeu_sem_liberar = (
        _soma([m.credito for m in dinheiro if not m.tipo.startswith("frete")])
        - _soma([m.debito for m in dinheiro if not m.tipo.startswith("frete")])
        if dinheiro
        else ZERO
    )
    # frete cobrado depois do lançamento (etiqueta Easy Ship da Amazon, Mercado Envios à
    # parte) é custo da venda, não "saiu depois". 19/10 (revisão): estorno lançado
    # ENQUANTO o dinheiro estava preso (Amazon devolve ao cliente antes de liberar — kia
    # 302142: devolveu 759,53 em 08/10, liberou em 15/10) também é dinheiro que saiu —
    # a data do débito não precisa ser depois da liberação
    saidas_depois = _soma([m.debito for m in fora]) if liberado_em else None
    ultimo_mov = max((_entrou_em(m) for m in movs_extrato), default=None)
    cancelada = _venda_cancelada(venda)
    # 10/11 (jlas2 307414, Vinicius: "era pra receber 628 e tá recebido a mais"): o ML
    # devolveu parte da tarifa ANTES de liberar a venda (mediação fechou com reembolso
    # parcial ao comprador). Não é "recebido a mais": a venda ainda libera na data dela,
    # com o reembolso descontado — segue aguardando, e o motivo conta o que já entrou.
    tarifa_devolvida = (
        plataforma == "ml"
        and not liberacoes
        and not cancelada
        and not bling_cancelado
        and mexeu_sem_liberar > TOLERANCIA
        and all(_e_tarifa_devolvida(m) for m in dinheiro if not m.tipo.startswith("frete"))
    )
    venda_valor = _d(venda.gross_amount) if venda else None
    venda_liquido = _d(venda.net_amount) if venda else None
    if liquido_previsto is not None:
        venda_liquido = liquido_previsto
    dif_bling = (
        (bling_total - venda_valor)
        if (bling_total is not None and venda_valor is not None)
        else None
    )
    # 25/11 (Vinicius, Poofy (tiktok) 307730: "esse pedido tá estranho"): a TikTok fez o
    # reembolso rápido ao comprador antes de liquidar e a estimativa dela ficou NEGATIVA
    # (−12,58 = o frete que fica com a loja). Não há repasse a cobrar: a liquidação vai
    # DESCONTAR esse valor. Fica aguardando com o motivo dito, e não "vencido · abrir
    # chamado de repasse"; se não liquidar em DIAS_DEVOLVIDO_SEM_LIQUIDAR dias depois da
    # previsão, volta a vencido (nada fica escondido).
    devolvido_antes_de_liquidar = (
        plataforma == "tiktok"
        and not liberacoes
        and not dinheiro
        and not presas
        and venda_liquido is not None
        and venda_liquido < ZERO
    )
    base_devolvido = previsao or data_pedido
    devolvido_esperando = devolvido_antes_de_liquidar and (
        base_devolvido is None
        or agora <= base_devolvido + timedelta(days=DIAS_DEVOLVIDO_SEM_LIQUIDAR)
    )
    motivo: str | None = None
    dif: Decimal | None = None

    venda_vazia = (
        venda is not None
        and not cancelada
        and (venda_liquido is None or venda_liquido == ZERO)
        and not (_d(venda.fee_amount) or ZERO)
        and (venda_valor or ZERO) > ZERO
    )
    if bling_cancelado and not dinheiro and not liberacoes:
        # Shopee (15/10): venda cancelada não ganha escrow, então a plataforma nunca
        # "lê" a venda — o sinal é o Bling, e nada entrou. Zero a zero. 16/10 (revisão):
        # vale pra toda plataforma e pra "excluído" — kia/poofy (Amazon) ficavam
        # "aguardando" porque a venda da Margem não estava "vazia".
        situacao = "cancelado"
        motivo = f"{bling_situacao or 'cancelado'} no Bling, nada entrou"
    elif (venda is None or venda_vazia) and not dinheiro and not presas and not sem_margem:
        situacao = "sem_venda"
        motivo = (
            "a plataforma ainda não calculou a venda (pedido novo ou cancelado)"
            if venda_vazia
            else "venda ainda não lida pela Margem"
        )
    elif not liberacoes:
        if presas:
            situacao = "aguardando"
            preso = _soma([m.credito for m in presas]) - _soma([m.debito for m in presas])
            motivo = f"preso na reserva da Amazon: {preso:.2f}"
        elif dinheiro and abs(mexeu_sem_liberar) > TOLERANCIA and not tarifa_devolvida:
            # 16/10 (revisão, aprovado): nada liberou e mesmo assim saiu (ou entrou)
            # dinheiro — devolvido antes de liquidar na TikTok, frete de devolução… Não é
            # "aguardando" (ia pro A liberar negativo) nem "zero a zero".
            situacao = "estornado_depois" if mexeu_sem_liberar < ZERO else "recebido_a_mais"
            verbo = "saiu" if mexeu_sem_liberar < ZERO else "entrou"
            motivo = f"nada liberou e {verbo} {abs(mexeu_sem_liberar):.2f}" + (
                " (venda desfeita)" if cancelada or bling_cancelado else ""
            )
            compensacao = _soma(
                [m.credito for m in dinheiro if m.sub_tipo == "LOGISTICS_REIMBURSEMENT"]
            )
            if compensacao > ZERO and mexeu_sem_liberar > ZERO:
                # 05/11 (Poofy 306443): cliente reembolsado e a TikTok paga a loja no lugar
                # da venda, que não liquida. Compara com o previsto como qualquer dinheiro.
                if mexeu_sem_liberar < (venda_liquido or ZERO):
                    situacao = "recebido_a_menos"
                motivo = (
                    f"compensação da TikTok de {compensacao:.2f} (reembolso de logística): "
                    "a venda não liquidou"
                )
        elif cancelada:
            situacao = "cancelado"
            motivo = "venda desfeita no ML"
        elif devolvido_esperando:
            assert venda_liquido is not None
            situacao = "aguardando"
            motivo = (
                "a TikTok devolveu o dinheiro ao comprador antes de liquidar: "
                f"a liquidação vai descontar {-venda_liquido:.2f}"
            )
        elif previsao and agora > previsao + FOLGA_PREVISAO:
            situacao = "vencido"
            estimada = " (estimada)" if previsao_estimada else ""
            motivo = f"previsão de liberação era {previsao.astimezone(BRT):%d/%m}{estimada}"
        elif data_pedido and agora - data_pedido > timedelta(days=DIAS_VENCIDO_SEM_PREVISAO):
            situacao = "vencido"
            motivo = f"vendido há mais de {DIAS_VENCIDO_SEM_PREVISAO} dias sem liberação"
        else:
            situacao = "aguardando"
            estimada = " (estimativa)" if previsao_estimada else ""
            motivo = f"libera em {previsao.astimezone(BRT):%d/%m}{estimada}" if previsao else None
            if sem_margem and venda is None and not dinheiro and not presas:
                if plataforma == "temu":
                    # com o previsto lido fica o "libera em dd/mm"; sem data, a regra dela
                    if liquido_previsto is None:
                        motivo = "a Temu ainda não mostrou o previsto deste pedido"
                    elif motivo is None:
                        motivo = "a Temu paga 7 dias depois da entrega"
                else:
                    motivo = "sem lançamento no arquivo da Amazon ainda"
        if devolvido_antes_de_liquidar and situacao == "vencido":
            assert venda_liquido is not None
            extra = (
                "a TikTok devolveu o dinheiro ao comprador e não liquidou "
                f"(deve descontar {-venda_liquido:.2f})"
            )
            motivo = f"{motivo} · {extra}" if motivo else extra
        if tarifa_devolvida:
            extra = f"o ML já devolveu {mexeu_sem_liberar:.2f} de tarifa (reembolso ao comprador)"
            motivo = f"{motivo} · {extra}" if motivo else extra
    else:
        assert recebido is not None and liberado_valor is not None
        if cancelada and abs(recebido) <= TOLERANCIA:
            situacao = "cancelado"
            motivo = "venda desfeita: liberou e devolveu"
            # Tudo voltou: não existe "saiu depois" (a mediação pode cair segundos
            # depois da última liberação e parecer saída tardia — 15/10, 301418).
            saidas_depois = None
        elif bling_cancelado and recebido <= TOLERANCIA:
            # Amazon 302142 (15/10): pedido cancelado no Bling, a Amazon devolveu tudo ao
            # cliente e ficou com 10,00 de tarifa — é cancelado, não "estornado depois"
            situacao = "cancelado"
            ficou = -recebido
            motivo = "cancelado no Bling: devolveu tudo" + (
                f", a plataforma ficou com {ficou:.2f}" if ficou > TOLERANCIA else ""
            )
            saidas_depois = None
        elif (
            saidas_depois and saidas_depois > TOLERANCIA and recebido < liberado_valor - TOLERANCIA
        ):
            situacao = "estornado_depois"
            ultimo_debito = max(
                (m for m in fora if m.debito and m.debito > ZERO), key=lambda m: m.data
            )
            quando = ultimo_debito.data.astimezone(BRT)
            motivo = f"{ultimo_debito.tipo} de {ultimo_debito.debito} em {quando:%d/%m}"
            if cancelada:
                # 04/11 (305862): "mediação de 632,34" não dizia que a venda foi desfeita
                # nem quanto sobrou; a soma das saídas foi 805,97
                origem = "troca no ML" if _teve_troca(venda) else "venda desfeita"
                motivo = f"{origem}: ficou {recebido:.2f} com a loja"
        elif (
            saidas_depois
            and saidas_depois > TOLERANCIA
            and entrou_fora > TOLERANCIA
            and venda_liquido is not None
            and abs(liberado_valor - venda_liquido) <= TOLERANCIA
            and abs(recebido - liberado_valor) > TOLERANCIA
        ):
            # 22/10 (kfa 300588): a liberação bateu (−0,49 × −0,49) e depois a plataforma
            # pôs E tirou dinheiro (compensação +33,04, "pagamento duplicado" −32,55). Não é
            # "a mais" nem "a menos" — uma pessoa olha (Vinicius)
            situacao = "estornado_depois"
            motivo = f"fora da liberação entrou {entrou_fora:.2f} e saiu {saidas_depois:.2f}"
        else:
            if venda_liquido is None:
                # 16/10 (Vinicius: "como pode estar bateu se nem valor tem?"): entrou
                # dinheiro mas ninguém leu a venda — não dá pra dizer que bateu
                situacao = "sem_venda"
                motivo = (
                    "a Temu pagou antes de o robô ler o previsto deste pedido"
                    if plataforma == "temu"
                    else "entrou dinheiro, mas a venda ainda não foi lida pela Margem"
                )
            else:
                dif = recebido - venda_liquido
                if abs(dif) <= TOLERANCIA:
                    situacao = "bateu"
                elif dif < ZERO:
                    situacao = "recebido_a_menos"
                else:
                    situacao = "recebido_a_mais"
                if situacao != "bateu":
                    motivo = _motivo_da_diferenca(venda, fatura, liberacoes)
                    if plataforma == "temu":
                        # a Temu dá um número só por pedido (sem tarifa nem frete na
                        # linha): o motivo são os dois valores, ou a etiqueta à parte
                        etiqueta = _soma([m.debito for m in dinheiro if m.tipo == "frete"])
                        if abs(liberado_valor - venda_liquido) > TOLERANCIA:
                            motivo = (
                                f"a Temu estimou {venda_liquido:.2f} e pagou {liberado_valor:.2f}"
                            )
                        elif etiqueta > TOLERANCIA:
                            motivo = (
                                f"a Temu cobrou {etiqueta:.2f} de etiqueta à parte do pagamento"
                            )
                        else:
                            motivo = f"recebido {recebido:.2f} × estimado {venda_liquido:.2f}"
                    if abs(liberado_valor - venda_liquido) <= TOLERANCIA and fora:
                        # 22/10 (Barbosa 301789): a liberação bateu; a diferença é o que
                        # veio à parte (compensação da Shopee pela devolução)
                        partes = [f"entrou {entrou_fora:.2f}"] if entrou_fora else []
                        if saidas_depois:
                            partes.append(f"saiu {saidas_depois:.2f}")
                        motivo = "a liberação bateu; fora dela " + " e ".join(partes)
            # 15/10: o Bling "nunca bate" (Vinicius) — a diferença Bling × venda continua
            # gravada (dif_bling_venda), mas não vira situação nem aparece na tela.
    # 19/10 (revisão): a coluna "Dif." ficava vazia justo quando o dinheiro saiu depois
    # (estornado depois, "nada liberou e saiu X", recebido a mais sem liberação) — quem
    # ordena pela coluna ou soma no Excel não via a diferença. Venda desfeita (cancelado)
    # continua sem Dif.: não há previsto a cobrar. 10/11: aguardando também — a venda
    # ainda não liberou (tarifa devolvida antes, 307414), comparar seria −613 de mentira.
    if (
        dif is None
        and recebido is not None
        and venda_liquido is not None
        and situacao not in ("cancelado", "sem_venda", "aguardando")
    ):
        dif = recebido - venda_liquido
    # 19/10 (revisão): reserva por reclamação/estorno que saiu e não voltou é dinheiro
    # RETIDO deste pedido — não pode ser "bateu" (Poofy (ml) 301722: liberou 182,15 e no
    # mesmo segundo o MP reteve 182,15; vita (ml) 300522 idem, 354,05). A reserva pro
    # saque fica de fora (é o saque em andamento, sem pedido).
    reservas = [m for m in movs_extrato if m.tipo in TIPOS_RESERVA and m.tipo != "reserva_saque"]
    retido = _soma([m.debito for m in reservas]) - _soma([m.credito for m in reservas])
    if retido > TOLERANCIA:
        texto_retido = f"{retido:.2f} retido em reserva por reclamação/estorno"
        if situacao == "bateu":
            situacao = "em_disputa"
            motivo = texto_retido
        else:
            motivo = f"{motivo} · {texto_retido}" if motivo else texto_retido
    else:
        retido = ZERO
    return {
        "liberado_valor": liberado_valor,
        "liberado_em": liberado_em,
        "recebido": recebido,
        "saidas_depois": saidas_depois,
        "ultimo_movimento_em": ultimo_mov,
        "dif_bling_venda": dif_bling,
        "dif_previsto_recebido": dif,
        "situacao": situacao,
        "motivo": motivo,
        # dinheiro deste pedido preso em reserva (reclamação/estorno) que ainda não voltou
        "retido": retido,
        # cancelado de verdade (nada ficou na conta): só esse finaliza sozinho
        "zero_a_zero": situacao == "cancelado"
        and (recebido is None or abs(recebido) <= TOLERANCIA),
        # nada liberou: o produto não saiu (ou voltou) — custo zero no Sobrou
        "nada_liberou": not liberacoes,
        # previsão usada (a da plataforma ou a estimada) — vai pra previsao_liberacao
        "previsao": previsao,
    }


# Situação do Bling em que o produto ainda é nosso e o custo não entra no Sobrou
# (22/10, Vinicius). "Manutenção - Sucata" (545901) não entra: é perda.
_BLING_CUSTO_ZERO = ("manutenção", "manutencao")
# regras em que o custo vem da situação do Bling — troca entre elas reabre o finalizado
_REGRAS_PELO_BLING = ("cheio", "manutencao")


def custo_dos_itens(itens: list[BlingOrder]) -> Decimal:
    """Custo do pedido = Σ preço de custo × quantidade das linhas do Bling."""
    return _soma(
        [(_d(i.preco_custo) or ZERO) * Decimal(int(i.item_quantidade or 1)) for i in itens]
    )


def regra_do_custo(
    *,
    situacao: str,
    estado_bling: str | None,
    zerado_a_mao: bool,
    voltou_ao_estoque: bool = False,
) -> str:
    """De onde vem o custo do pedido no Sobrou (22/10, Vinicius): a pessoa que zerou ao
    finalizar manda; venda desfeita (cancelado) e Manutenção no Bling zeram; o resto —
    Resolvido inclusive ("no resolvido acontece de tudo"), Perdimento, Extraviado,
    Aguardando Devolução — conta o custo cheio. 10/11 (Vinicius, "Sim, faz"): venda
    devolvida cujo produto voltou todo, novo, ao estoque pelo painel Devoluções também
    zera (`voltou_ao_estoque`, ver `voltou_tudo_ao_estoque`). 23/11 (Vinicius: "daí o
    custo sai dobrado, não vai?" → "Sim, faz isso"): vale em qualquer situação do
    dinheiro e também no pedido já finalizado — o produto de volta vai ser vendido de
    novo e o custo dele entra na venda nova."""
    if zerado_a_mao:
        return "manual"
    if situacao == "cancelado":
        return "cancelado"
    if (estado_bling or "").strip().lower() in _BLING_CUSTO_ZERO:
        return "manutencao"
    if voltou_ao_estoque:
        return "devolvido"
    return "cheio"


def _de_volta_novo(d: Devolution) -> bool:
    """A linha de Devoluções pôs o produto de volta no estoque do Bling como novo: a
    entrada confirmada (ok) e não estornada depois. "Trocado" (linha antiga: voltou outro
    produto; a troca acabou na M-1040) conta quando entrou Novo (19/11, kfa 306795: "Sim,
    aplica"); Usado e danificado ficam com a pessoa."""
    condicao = (d.condicao_produto or "").strip().lower()
    novo = condicao == "novo" or (
        condicao == "trocado" and (d.troca_condicao or "").strip().lower() == "novo"
    )
    return (
        bool(d.devolver_estoque)
        and novo
        and status_estoque(d) == ESTOQUE_OK
        and d.estoque_mov_revertido_at is None
    )


def voltou_tudo_ao_estoque(itens: list[BlingOrder], devolucoes: list[Devolution]) -> bool:
    """10/11 (Inova 306421/306331, kfa 305961): o comprador mudou de ideia, a Shopee
    devolveu o dinheiro (a loja ficou com −0,49) e as malas voltaram novas ao estoque.
    O custo não é perda. Vale só quando TODA linha de Devoluções do pedido voltou nova
    ao estoque e as unidades cobrem as do pedido; uma unidade danificada, ou faltando,
    deixa a decisão com a pessoa. Casa pelo nº da venda, porque o nº do Bling se repete
    entre contas."""
    numeroloja = next((str(i.numeroloja).strip() for i in itens if i.numeroloja), None)
    if not numeroloja:
        return False
    do_pedido = [d for d in devolucoes if (d.pedido_marketplace or "").strip() == numeroloja]
    if not do_pedido or not all(_de_volta_novo(d) for d in do_pedido):
        return False
    vendidas = sum(int(i.item_quantidade or 1) for i in itens)
    voltaram = sum(int(d.quantidade or 1) for d in do_pedido)
    return voltaram >= vendidas


def sobrou_e_margem(
    base: Decimal | None,
    custo: Decimal,
    reembolso: Decimal,
    frete_pago: Decimal | None,
    *,
    cancelado: bool,
    imposto: Decimal | None = None,
    rateio: Decimal | None = None,
) -> tuple[Decimal | None, Decimal | None]:
    """Sobrou = recebido − custo − reembolso − frete pago fora − ICMS DIFAL cobrado à
    parte (09/11) − parte nos rateios de despesa (19/11, tarefa 14); margem = sobrou ÷
    custo."""
    fora = (frete_pago or ZERO) + (imposto or ZERO) + (rateio or ZERO)
    if cancelado:
        return (base or ZERO) - reembolso - fora, None
    sobrou = (base - custo - reembolso - fora) if base is not None else None
    margem = (
        (sobrou / custo).quantize(Decimal("0.0001"))
        if (sobrou is not None and custo > ZERO)
        else None
    )
    if margem is not None and abs(margem) >= MARGEM_MAXIMA:
        # custo de 0,01 dava margem de 6 dígitos e estourava Numeric(10,4),
        # derrubando o recálculo da loja inteira (16/10, revisão)
        margem = None
    return sobrou, margem


def liquidacao_negativa_tiktok(extrato: list[ConciliacaoMovimento]) -> bool:
    """TikTok (22/10, Mini 301698): pedido devolvido antes de liquidar liquida NEGATIVO
    (só o frete da loja, −31,89). A linha chega como "estorno" (ORDER negativo), mas é a
    liquidação do pedido — sem isso ficava "nada liberou e saiu 31,89" com o previsto
    −31,89 batendo. Só quando o pedido não tem liquidação positiva: aí o ORDER negativo é
    estorno de verdade (o pedido de setembro estornado no extrato de 15/10)."""
    if any(m.tipo == "venda_liberada" for m in extrato):
        return False
    negativas = sorted(
        (
            m
            for m in extrato
            if m.origem == ORIGEM_TIKTOK and m.tipo == "estorno" and (m.sub_tipo or "") == "ORDER"
        ),
        key=lambda m: m.data,
    )
    if not negativas:
        return False
    m = negativas[0]
    m.tipo = "venda_liberada"
    m.descricao = (m.descricao or "").replace(
        "Estorno do pedido", "Liquidação negativa do pedido", 1
    )
    return True


def _presa_na_reserva(m: ConciliacaoMovimento) -> bool:
    return m.tipo == "venda_liberada" and (m.sub_tipo or "") == "DEFERRED"


def _e_tarifa_devolvida(m: ConciliacaoMovimento) -> bool:
    """Linha "refund" do Mercado Pago que só devolve tarifa (10/11, jlas2 307414): bruto
    zero, nenhum débito, e o crédito é a tarifa + parcelamento (+ frete) da própria
    linha — 15,00 = 6,62 + 8,38. Estorno com bruto é dinheiro de venda, não tarifa."""
    credito = m.credito or ZERO
    # o sinal das colunas de tarifa muda com o tipo da linha no relatório do MP
    devolvida = abs(m.tarifa or ZERO) + abs(m.parcelamento or ZERO) + abs(m.frete or ZERO)
    return (
        m.tipo == "estorno"
        and not (m.bruto or ZERO)
        and not (m.debito or ZERO)
        and credito > ZERO
        and abs(credito - devolvida) <= TOLERANCIA
    )


def _quando_liberou(m: ConciliacaoMovimento) -> datetime:
    """Data da liberação de verdade: a Amazon mantém a linha na data do lançamento e
    guarda a liberação em raw._liberado_em; o resto libera na data da linha."""
    raw = m.raw if isinstance(m.raw, dict) else {}
    quando = raw.get("_liberado_em")
    if quando:
        try:
            return datetime.fromisoformat(str(quando))
        except ValueError:
            pass
    return m.data


def _previsao_por_prazo(
    plataforma: str, data_pedido: datetime | None, entregue_em: datetime | None
) -> datetime | None:
    apos_entrega, apos_pedido = PRAZO_LIBERACAO[plataforma]
    if entregue_em is not None:
        return entregue_em + timedelta(days=apos_entrega)
    if data_pedido is not None:
        return data_pedido + timedelta(days=apos_pedido)
    return None


def juros_do_comprador(
    valor: Decimal | None,
    tarifa_venda: Decimal | None,
    liberacoes: list[ConciliacaoMovimento],
) -> Decimal:
    """Juros do parcelamento pagos pelo comprador: entram no bruto do pagamento e saem
    no FINANCING_FEE, sem mexer no que a loja recebe (305862: 880,09 = 799,28 + 80,81).
    Eram lidos como frete do comprador, e tarifa e frete ficavam vermelhos com o líquido
    certo. Parcelamento bancado pela LOJA é outra coisa: fica fora do bruto e a tarifa da
    venda já o inclui (301744: 156,56 = 98,88 + 57,68). O que o bruto traz a menos que o
    parcelamento também é da loja — o que passou do preço aí é o frete do comprador."""
    parcelamento = _soma([m.parcelamento for m in liberacoes]).copy_abs()
    if valor is None or parcelamento <= TOLERANCIA:
        return ZERO
    excedente = _soma([m.bruto for m in liberacoes if m.bruto is not None]) - valor
    tarifa = _soma([m.tarifa for m in liberacoes]).copy_abs()
    pago_pela_loja = bool(tarifa_venda) and abs(tarifa_venda - tarifa - parcelamento) <= TOLERANCIA
    if pago_pela_loja or excedente < parcelamento - TOLERANCIA:
        return ZERO
    return parcelamento


def frete_do_comprador(
    venda: MarketplaceOrderFinancial | None, liberacoes: list[ConciliacaoMovimento]
) -> Decimal:
    """Quanto o comprador pagou de frete = bruto do extrato − valor da venda − juros do
    parcelamento (ML põe os dois dentro do GROSS_AMOUNT do pagamento). Zero quando não dá
    pra saber."""
    if venda is None or venda.gross_amount is None or not liberacoes:
        return ZERO
    bruto = _soma([m.bruto for m in liberacoes if m.bruto is not None])
    valor = _d(venda.gross_amount)
    dif = bruto - valor - juros_do_comprador(valor, _d(venda.fee_amount), liberacoes)
    return dif if dif > TOLERANCIA else ZERO


CARTEIRA_SO_LIQUIDO = "a carteira só traz o líquido: abertura no detalhe da venda"


def _motivo_da_diferenca(
    venda: MarketplaceOrderFinancial | None,
    fatura: dict[str, Decimal],
    liberacoes: list[ConciliacaoMovimento],
) -> str | None:
    partes: list[str] = []
    # Liberação com uma descrição fora do comum (19/10, marquezini 301744:
    # `fee_for_divergence_in_package_dimensions`): a descrição do ML é parte do motivo
    for m in liberacoes:
        d = (m.descricao or "").strip().lower()
        if d and d != "payment" and m.origem == ORIGEM_EXTRATO:
            partes.append(f"liberada pelo ML como «{d}»")
            break
    # A carteira da Shopee só traz o líquido (sem tarifa/frete na linha): não dá pra
    # dizer "cobrado 0,00". Fica só a diferença, e a abertura está no detalhe da venda.
    if liberacoes and all(m.tarifa is None and m.frete is None for m in liberacoes):
        return " · ".join([*partes, CARTEIRA_SO_LIQUIDO])
    frete_previsto = _d(venda.freight_amount) if venda else None
    frete_cobrado = _soma([m.frete for m in liberacoes]).copy_abs() if liberacoes else None
    # O extrato cobra o frete INTEIRO (SHIPPING_FEE) e o bruto traz o que o comprador
    # pagou de frete; a venda guarda só a parte da loja. Compara líquido com líquido.
    frete_comprador = frete_do_comprador(venda, liberacoes)
    if (
        frete_previsto is not None
        and frete_cobrado is not None
        and abs((frete_cobrado - frete_comprador) - frete_previsto) > TOLERANCIA
    ):
        detalhe = f" ({frete_comprador} pago pelo comprador)" if frete_comprador else ""
        partes.append(f"frete cobrado {frete_cobrado}{detalhe} × previsto {frete_previsto}")
    # 19/10 (Vinicius, marquezini 301744): a tarifa de venda do ML (156,56) é a SOMA de duas
    # colunas do extrato — MP_FEE (98,88) e FINANCING_FEE (57,68, a taxa de parcelamento);
    # comparar só a primeira dizia "cobrou a menos" num pedido recebido a menos
    parcelamento = _soma([m.parcelamento for m in liberacoes]).copy_abs() if liberacoes else ZERO
    tarifa_prevista = _d(venda.fee_amount) if venda else None
    # os juros pagos pelo comprador entram e saem: não são tarifa da loja
    if venda is not None:
        parcelamento -= juros_do_comprador(_d(venda.gross_amount), tarifa_prevista, liberacoes)
    tarifa_cobrada = (
        (_soma([m.tarifa for m in liberacoes]).copy_abs() + parcelamento) if liberacoes else None
    )
    if (
        tarifa_prevista is not None
        and tarifa_cobrada is not None
        and abs(tarifa_cobrada - tarifa_prevista) > TOLERANCIA
    ):
        detalhe = f" (com {parcelamento} de parcelamento)" if parcelamento > TOLERANCIA else ""
        partes.append(f"tarifa cobrada {tarifa_cobrada}{detalhe} × prevista {tarifa_prevista}")
    cupom_previsto = _d(venda.discount_amount) if venda else None
    cupom_cobrado = _soma([m.cupom for m in liberacoes]).copy_abs() if liberacoes else None
    if (
        cupom_previsto is not None
        and cupom_cobrado is not None
        and abs(cupom_cobrado - cupom_previsto) > TOLERANCIA
    ):
        partes.append(f"cupom cobrado {cupom_cobrado} × previsto {cupom_previsto}")
    # o que a linha do MP tirou ALÉM de tarifa, parcelamento, frete e cupom (impostos,
    # taxa por divergência de dimensões…): bruto + tarifa + parcelamento + frete − cupom
    # tem que dar o crédito; o que sobra é "outros descontos"
    outros = outros_descontos_do_extrato(liberacoes)
    if abs(outros) > TOLERANCIA:
        partes.append(f"outros descontos no extrato {outros:+.2f}")
    return " · ".join(partes) or None


def outros_descontos_do_extrato(liberacoes: list[ConciliacaoMovimento]) -> Decimal:
    """Soma, nas liberações do Mercado Pago, do que saiu além das colunas conhecidas
    (negativo = a plataforma tirou mais; positivo = creditou mais). Linha sem bruto
    (carteira da Shopee, testes) não entra."""
    total = ZERO
    for m in liberacoes:
        if m.origem != ORIGEM_EXTRATO or m.bruto is None:
            continue
        esperado = (
            (m.bruto or ZERO)
            + (m.tarifa or ZERO)
            + (m.parcelamento or ZERO)
            + (m.frete or ZERO)
            - (m.cupom or ZERO)
        )
        total += (m.credito or ZERO) - esperado
    return total.quantize(Decimal("0.01"))


def etapa_do_pedido(
    *,
    agora: datetime,
    atual: ConciliacaoPedido | None,
    situacao: str,
    ultimo_movimento_em: datetime | None,
    zero_a_zero: bool = True,
    com_dinheiro: bool = False,
    devolvido: bool = False,
) -> dict[str, Any]:
    """Transições da etapa. Respeita o que a pessoa marcou (finalizado à mão, reaberto
    à mão). `zero_a_zero`: cancelado em que nada ficou na conta (16/10, revisão,
    aprovado: cancelado com dinheiro ≠ 0 é pendência, não "venda desfeita")."""
    etapa_anterior = atual.etapa if atual else None
    bateu_em = atual.bateu_em if atual else None
    out: dict[str, Any] = {"bateu_em": bateu_em}
    fechou = situacao == "bateu" or (situacao == "cancelado" and zero_a_zero)
    if fechou and not bateu_em:
        out["bateu_em"] = agora
    if not fechou and bateu_em:
        # 16/10 (revisão): deixou de bater (reserva, estorno) — a marca sai, senão a
        # finalização sozinha contava os 7 dias de um "bateu" que não existe mais
        out["bateu_em"] = None
    if etapa_anterior == "finalizado":
        # o robô finalizou como "venda desfeita" e o pedido deixou de ser cancelado
        # (mudou o status no Bling — 302142, 15/10): volta pra fila como reaberto
        if (
            atual.etapa_por == ETAPA_PELO_ROBO
            and "venda desfeita" in (atual.etapa_motivo or "")
            and situacao != "cancelado"
        ):
            out.update(
                etapa="reaberto",
                etapa_em=agora,
                etapa_por=ETAPA_PELO_ROBO,
                etapa_motivo=f"deixou de ser cancelado ({situacao})",
            )
            return out
        # 16/10 (revisão): movimento novo só reabre se o pedido DEIXOU de fechar — 47
        # cancelados "zero a zero" reabriam por linha atrasada que não mudava nada
        if (
            ultimo_movimento_em
            and atual.etapa_em
            and ultimo_movimento_em > atual.etapa_em
            and not fechou
        ):
            quando = ultimo_movimento_em.astimezone(BRT)
            out.update(
                etapa="reaberto",
                etapa_em=agora,
                etapa_por=ETAPA_PELO_ROBO,
                etapa_motivo=f"movimento novo em {quando:%d/%m %H:%M} ({situacao})",
            )
        else:
            out["etapa"] = "finalizado"
        return out
    if (
        etapa_anterior == "reaberto"
        and atual is not None
        and (
            atual.etapa_por != ETAPA_PELO_ROBO
            # 22/10: reaberto porque o custo mudou com o Bling — o dinheiro pode continuar
            # batendo, então só a pessoa fecha (manter ou zerar o custo); 09/11: idem o
            # ICMS DIFAL cobrado depois de finalizado
            or (atual.etapa_motivo or "").startswith(("custo ", "ICMS DIFAL"))
        )
    ):
        # 16/10 (revisão, aprovado): o que a pessoa reabriu só a pessoa fecha — o robô
        # não refinaliza nem apaga o motivo dela
        out["etapa"] = "reaberto"
        return out
    if situacao == "aguardando" or (situacao == "sem_venda" and not com_dinheiro):
        nova = "aguardando"
    elif situacao == "sem_venda":
        nova = "pendencia"  # entrou dinheiro sem venda lida: alguém olha (2ª rodada)
    elif fechou:
        nova = "conciliado"
    else:
        nova = "pendencia"
    motivo_robo = None
    if nova == "conciliado" and devolvido and situacao != "cancelado":
        # 22/10 (Vinicius): bateu, mas recebeu zero ou menos — venda devolvida. O robô
        # não finaliza: a pessoa decide o custo do produto (manter ou zerar) ao finalizar
        nova = "pendencia"
        motivo_robo = "venda devolvida (recebeu zero ou menos): decida o custo ao finalizar"
    if etapa_anterior == "reaberto" and nova != "conciliado":
        nova = "reaberto"
    if nova == "conciliado" and situacao == "cancelado":
        # Venda desfeita é zero a zero: finaliza de cara (15/10, Vinicius). Se cair
        # algo depois, o "movimento novo reabre" cuida.
        out.update(
            etapa="finalizado",
            etapa_em=agora,
            etapa_por=ETAPA_PELO_ROBO,
            etapa_motivo="venda desfeita, zero a zero",
        )
        return out
    if nova == "conciliado":
        base = out["bateu_em"] or agora
        sem_novidade = ultimo_movimento_em is None or ultimo_movimento_em <= base + timedelta(
            hours=1
        )
        if agora - base >= timedelta(days=DIAS_FINALIZAR) and sem_novidade:
            out.update(
                etapa="finalizado",
                etapa_em=agora,
                etapa_por=ETAPA_PELO_ROBO,
                etapa_motivo=f"bateu, {DIAS_FINALIZAR} dias sem novidade",
            )
            return out
    if nova != etapa_anterior:
        out.update(etapa=nova, etapa_em=agora, etapa_por=ETAPA_PELO_ROBO, etapa_motivo=motivo_robo)
    else:
        out["etapa"] = nova
    return out


async def _reservas_vai_e_volta(session: AsyncSession, loja: ConciliacaoLoja) -> tuple[int, int]:
    """Reserva sem pedido no Bling: o par −X/+X do mesmo pagamento (soma zero) vira
    "reserva"; reserva sozinha (dinheiro retido) fica sem dono — e a que o robô tinha
    classificado antes volta a sem dono, reabrindo o dia. Na Temu o "pagamento" do par é
    o nº do saque que o deixou."""
    linhas = (
        (
            await session.execute(
                select(ConciliacaoMovimento)
                .where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    # Mercado Pago e Temu (18/11: o par de reserva que o saque da Temu deixa)
                    ConciliacaoMovimento.origem.in_((ORIGEM_EXTRATO, ORIGEM_TEMU)),
                    ConciliacaoMovimento.tipo.in_(tuple(TIPOS_RESERVA)),
                    ConciliacaoMovimento.pedido_bling.is_(None),
                    ConciliacaoMovimento.vinculado_por.is_(None),
                    or_(
                        ConciliacaoMovimento.classificacao.is_(None),
                        ConciliacaoMovimento.classificacao == "reserva",
                    ),
                )
                .limit(5000)
            )
        )
        .scalars()
        .all()
    )
    grupos: dict[str, list[ConciliacaoMovimento]] = defaultdict(list)
    for m in linhas:
        grupos[m.pagamento_id or f"sem-pagamento:{m.id}"].append(m)
    classificadas = retidas = 0
    dias: set[date] = set()
    for grupo in grupos.values():
        saldo = _soma([m.credito for m in grupo]) - _soma([m.debito for m in grupo])
        fechou = len(grupo) >= 2 and abs(saldo) <= TOLERANCIA
        for m in grupo:
            if fechou and m.classificacao is None:
                m.classificacao = "reserva"
                classificadas += 1
            elif not fechou and m.classificacao == "reserva":
                m.classificacao = None
                retidas += 1
                dias.add(m.data.astimezone(BRT).date())
    if dias:
        await reabrir_dias(session, loja, dias, motivo="reserva retida sem dono")
    return classificadas, retidas


async def _renomear_liberacoes_sem_nome(session: AsyncSession, loja: ConciliacaoLoja) -> int:
    """Linha do extrato do MP gravada como "outro" que é liberação de venda com descrição
    desconhecida (ver `liberacao_sem_nome`): vira `venda_liberada`. A descrição original
    continua na coluna `descricao` (e no motivo da diferença do pedido)."""
    from app.services.conciliacao_extrato import liberacao_sem_nome

    linhas = (
        (
            await session.execute(
                select(ConciliacaoMovimento).where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.origem == ORIGEM_EXTRATO,
                    ConciliacaoMovimento.tipo == "outro",
                    ConciliacaoMovimento.credito > 0,
                    ConciliacaoMovimento.pedido_marketplace.isnot(None),
                )
            )
        )
        .scalars()
        .all()
    )
    n = 0
    for m in linhas:
        if liberacao_sem_nome("outro", m.sub_tipo, m.credito, m.bruto, m.pedido_marketplace):
            m.tipo = "venda_liberada"
            n += 1
    if n:
        await session.flush()
    return n


async def _gravar_pago_com_reserva(session: AsyncSession, loja: ConciliacaoLoja) -> int:
    """Grava em cada fatura cobrada do saldo (`fatura_cobrada`) quanto foi pago com o
    segurado pra dívida (`raw._pago_com_reserva`, ver `_encadeia` no router): a conta é a
    mesma do Extrato do dia, feita só nos dias que têm fatura. Devolve quantas mudaram."""
    from app.routers.conciliacao import _movimentos_do_dia, _saldo_anterior

    dias = {
        m.astimezone(BRT).date()
        for m in (
            await session.execute(
                select(ConciliacaoMovimento.data).where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.origem == ORIGEM_EXTRATO,
                    ConciliacaoMovimento.tipo == "fatura_cobrada",
                )
            )
        ).scalars()
        if m is not None
    }
    n = 0
    for dia in sorted(dias):
        saldo_ant = await _saldo_anterior(session, loja, dia)
        for m in await _movimentos_do_dia(session, loja, dia, saldo_ant):
            if m.tipo != "fatura_cobrada":
                continue
            valor = str(getattr(m, "pago_com_reserva", None) or ZERO)
            raw = m.raw if isinstance(m.raw, dict) else {}
            if raw.get("_pago_com_reserva") != valor:
                m.raw = {**raw, "_pago_com_reserva": valor}
                n += 1
    if n:
        await session.flush()
    return n


_TIPOS_COBRANCA_PLATAFORMA = ("ajuste_shopee", "ajuste_amazon", "ajuste_tiktok")


async def _soltar_cobrancas_da_plataforma(session: AsyncSession, loja: ConciliacaoLoja) -> int:
    """Linha de cobrança/ajuste da plataforma sem pedido que o robô classificou sozinho
    ("ajuste"/"outro") e tem dinheiro: volta a sem dono e o dia reabre."""
    linhas = (
        (
            await session.execute(
                select(ConciliacaoMovimento).where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.tipo.in_(_TIPOS_COBRANCA_PLATAFORMA),
                    ConciliacaoMovimento.pedido_bling.is_(None),
                    ConciliacaoMovimento.vinculado_por.is_(None),
                    ConciliacaoMovimento.classificacao.in_(("ajuste", "outro")),
                    or_(ConciliacaoMovimento.credito != 0, ConciliacaoMovimento.debito != 0),
                )
            )
        )
        .scalars()
        .all()
    )
    for m in linhas:
        m.classificacao = None
    if linhas:
        await reabrir_dias(
            session,
            loja,
            {m.data.astimezone(BRT).date() for m in linhas},
            motivo="cobrança da plataforma sem dono",
        )
    return len(linhas)


def _devido_da_fatura(resumo: dict[str, Any]) -> tuple[date, date, Decimal] | None:
    """Período da fatura do ML e o que ela cobrou do saldo (pago + em aberto): o que não
    saiu das vendas. Sem período legível, None."""
    periodo = resumo.get("period") or {}
    try:
        de = date.fromisoformat(str(periodo.get("date_from") or "")[:10])
        ate = date.fromisoformat(str(periodo.get("date_to") or "")[:10])
    except ValueError:
        return None
    pago = resumo.get("payment_collected") or {}
    devido = abs(_d(pago.get("total_payment")) or ZERO) + abs(_d(pago.get("total_debt")) or ZERO)
    return de, ate, devido


# a gêmea só some em dia "assentado": a leitura relê a véspera (linha atrasada chega no
# relatório seguinte) e uma linha que falta faz o dia parecer ter uma a mais
GEMEA_DIAS_ASSENTAR = 2
# marca da linha de segurado que o robô passou pra "Reserva" por causa da conta bloqueada
# (o robô desfaz sozinho se o marco sumir)
CHAVE_RESERVA_POR_BLOQUEIO = "_reserva_por_bloqueio"


def _ids_guardados(lista: Any) -> list[dict[str, Any]]:
    """Itens de `CHAVE_GEMEAS_APAGADAS` como dicionários (aceita só a identidade)."""
    out: list[dict[str, Any]] = []
    for x in lista or []:
        if isinstance(x, dict) and x.get("id_externo"):
            out.append(x)
        elif isinstance(x, str) and x:
            out.append({"id_externo": x})
    return out


def _qual_gemea_fica(
    x: ConciliacaoMovimento, y: ConciliacaoMovimento
) -> tuple[ConciliacaoMovimento, ConciliacaoMovimento]:
    """(fica, sai): fica a que uma pessoa mexeu, senão a que já guarda outra gêmea apagada,
    senão a que tem pedido, senão a gravada primeiro."""

    def guarda(m: ConciliacaoMovimento) -> bool:
        return isinstance(m.raw, dict) and bool(m.raw.get(CHAVE_GEMEAS_APAGADAS))

    for criterio in (
        lambda m: bool(m.vinculado_por),
        guarda,
        lambda m: bool(m.pedido_bling),
    ):
        for a, b in ((x, y), (y, x)):
            if criterio(a) and not criterio(b):
                return a, b
    antes = datetime.min.replace(tzinfo=UTC)
    ordem = sorted((x, y), key=lambda m: (m.created_at or antes, str(m.id)))
    return ordem[0], ordem[1]


async def _apagar_gemeas_de_outro_codigo(
    session: AsyncSession, loja: ConciliacaoLoja, agora: datetime
) -> int:
    """A mesma linha do Mercado Pago gravada duas vezes com SOURCE_ID diferente (23/11,
    jlas2 20/11 21:51: o segurado pra dívida de −76.388,33 veio como 190821608938/
    available_money e como 2363933120/visa — mesmo segundo, mesmo valor e o mesmo saldo
    depois, 8.631,16). A identidade da linha inclui o SOURCE_ID, então a leitura guardou
    as duas e o saldo do dia ficou +76.388,33 errado.

    Só no segurado pra dívida (o único caso visto) e só em dia assentado: duas linhas com
    hora, descrição e valores iguais, de códigos diferentes (o saldo depois pode vir
    diferente: a cópia chega noutra ordem no relatório seguinte), e uma some só
    quando o saldo do dia NÃO bate com as duas e, refeita a conta sem ela, bate (o valor
    acha o erro, como manda o painel; segura/solta/segura o mesmo valor no mesmo segundo
    são linhas de verdade e o saldo bate com elas). Fica a que uma pessoa mexeu, senão a
    que já guarda outra gêmea, senão a que tem pedido, senão a gravada primeiro; linha com
    pedido nunca sai, e as duas mexidas por pessoa ficam. A que saiu fica guardada inteira
    na que ficou (`CHAVE_GEMEAS_APAGADAS`: identidade, código e a linha do relatório) — a
    releitura não grava de novo e dá pra devolver. Dia fechado reabre (revisão cética 23/11)."""
    from app.routers.conciliacao import (
        _movimentos_do_dia,
        _ordena_dia,
        _saldo_anterior,
        _totais_do_dia,
    )

    a = aliased(ConciliacaoMovimento)
    b = aliased(ConciliacaoMovimento)
    assentado = agora.astimezone(BRT).date() - timedelta(days=GEMEA_DIAS_ASSENTAR)
    pares = (
        await session.execute(
            select(a, b)
            .join(
                b,
                and_(
                    b.integration_id == a.integration_id,
                    b.origem == ORIGEM_EXTRATO,
                    b.tipo == "cobranca_divida",
                    b.id > a.id,
                    b.data == a.data,
                    func.coalesce(b.descricao, "") == func.coalesce(a.descricao, ""),
                    b.credito == a.credito,
                    b.debito == a.debito,
                    # o saldo depois NÃO precisa bater (23/11, jlas2 21/11 22:20): no
                    # relatório novo a cópia veio noutra ordem, com outro saldo depois
                    # (−60.092,45 × 14.431,24) — quem prova é a conta do dia refeita
                    func.coalesce(b.pagamento_id, "") != func.coalesce(a.pagamento_id, ""),
                ),
            )
            .where(
                a.integration_id == loja.integration_id,
                a.origem == ORIGEM_EXTRATO,
                a.tipo == "cobranca_divida",
                a.saldo_apos.isnot(None),
                (a.credito + a.debito) > 0,
                a.data < datetime.combine(assentado + timedelta(days=1), datetime.min.time(), BRT),
            )
            .order_by(a.data, a.id, b.id)
        )
    ).all()
    apagadas: set[Any] = set()
    dias: set[date] = set()
    # o dia é lido uma vez; dia que já bate não tem gêmea a tirar
    lidos: dict[date, tuple[Decimal | None, list[ConciliacaoMovimento], Decimal | None]] = {}
    for x, y in pares:
        if x.id in apagadas or y.id in apagadas:
            continue
        if x.vinculado_por and y.vinculado_por:
            continue
        fica, sai = _qual_gemea_fica(x, y)
        if sai.pedido_bling:
            continue
        dia = sai.data.astimezone(BRT).date()
        if dia not in lidos:
            saldo_ant = await _saldo_anterior(session, loja, dia)
            movs = await _movimentos_do_dia(session, loja, dia, saldo_ant)
            dif = _totais_do_dia(movs, saldo_ant).get("diferenca")
            lidos[dia] = (saldo_ant, movs, None if dif is None else Decimal(str(dif)))
        saldo_ant, movs, dif = lidos[dia]
        if dif is None or abs(dif) <= TOLERANCIA:
            continue
        sem = _totais_do_dia(_ordena_dia([m for m in movs if m.id != sai.id], saldo_ant), saldo_ant)
        if sem.get("diferenca") is None or abs(Decimal(str(sem["diferenca"]))) > TOLERANCIA:
            continue
        raw = fica.raw if isinstance(fica.raw, dict) else {}
        guardadas = _ids_guardados(raw.get(CHAVE_GEMEAS_APAGADAS))
        guardadas += _ids_guardados((sai.raw or {}).get(CHAVE_GEMEAS_APAGADAS))
        guardadas.append(
            {
                "id_externo": sai.id_externo,
                "pagamento_id": sai.pagamento_id,
                "apagada_em": agora.isoformat(),
                "linha": {k: v for k, v in (sai.raw or {}).items() if not k.startswith("_")},
            }
        )
        fica.raw = {**raw, CHAVE_GEMEAS_APAGADAS: guardadas}
        logger.warning(
            "conciliacao_gemea_de_outro_codigo_apagada",
            loja=loja.conta,
            dia=dia.isoformat(),
            valor=str((sai.credito or ZERO) - (sai.debito or ZERO)),
            fica=fica.pagamento_id,
            sai=sai.pagamento_id,
        )
        await session.delete(sai)
        await session.flush()
        apagadas.add(sai.id)
        dias.add(dia)
        lidos.pop(dia, None)  # a conta do dia mudou
    if dias:
        await reabrir_dias(
            session, loja, dias, motivo="linha repetida do Mercado Pago (outro código) apagada"
        )
    return len(apagadas)


async def _reserva_da_conta_bloqueada(session: AsyncSession, loja: ConciliacaoLoja) -> int:
    """Conta do ML bloqueada: o segurado pra dívida é dinheiro retido, segurado e solto
    (23/11, Vinicius: "Sim, corrige"). Em 08/11 o MP segurou o saldo inteiro de 11 contas
    e a pessoa classificou "Reserva"; dali em diante o robô seguia dando "Fatura do ML" a
    cada venda segurada e a cada soltura — e o que passava da fatura voltava a sem dono.
    Desde 20/11 o MP solta o segurado inteiro e segura de novo quase tudo, várias vezes
    por dia (jlas2: ~R$ 80 mil a cada vez): cada "segura de novo" virava linha sem dono
    e o quadro de cobranças somava o mesmo dinheiro 16 vezes (−1,17 milhão), enquanto o
    "reservado" mostrava 19.883,12 de 71.024,22 de verdade.

    Marco = a 1ª linha de segurado pra dívida que uma PESSOA classificou "Reserva". Dali
    em diante, toda linha de segurado (segura e solta) que o robô classificou ou deixou
    sem dono vira "Reserva" — a soma delas é o que o MP ainda segura. O que uma pessoa
    mexeu fica como ela deixou. Antes do marco, nada muda. A linha que o robô passou
    leva a marca `CHAVE_RESERVA_POR_BLOQUEIO`: se a pessoa tirar o "Reserva" do marco (ou
    ele mudar de dia), o robô devolve as dele pra "Fatura do ML". Devolve quantas mudaram."""
    mov = ConciliacaoMovimento
    marco = (
        await session.execute(
            select(func.min(mov.data)).where(
                mov.integration_id == loja.integration_id,
                mov.origem.in_(ORIGENS_EXTRATO),
                mov.tipo == "cobranca_divida",
                mov.classificacao == "reserva",
                mov.vinculado_por.isnot(None),
            )
        )
    ).scalar_one_or_none()
    # as que o robô passou e o marco não cobre mais voltam pra "Fatura do ML"
    desfazer = (
        (
            await session.execute(
                select(mov).where(
                    mov.integration_id == loja.integration_id,
                    mov.origem.in_(ORIGENS_EXTRATO),
                    mov.tipo == "cobranca_divida",
                    mov.vinculado_por.is_(None),
                    mov.classificacao == "reserva",
                    mov.raw.has_key(CHAVE_RESERVA_POR_BLOQUEIO),
                    *([mov.data < marco] if marco is not None else []),
                )
            )
        )
        .scalars()
        .all()
    )
    for m in desfazer:
        m.classificacao = "fatura_ml"
        m.raw = {k: v for k, v in (m.raw or {}).items() if k != CHAVE_RESERVA_POR_BLOQUEIO}
    linhas: list[ConciliacaoMovimento] = []
    if marco is not None:
        linhas = list(
            (
                await session.execute(
                    select(mov).where(
                        mov.integration_id == loja.integration_id,
                        mov.origem.in_(ORIGENS_EXTRATO),
                        mov.tipo == "cobranca_divida",
                        mov.data >= marco,
                        mov.vinculado_por.is_(None),
                        mov.pedido_bling.is_(None),
                        or_(mov.classificacao.is_(None), mov.classificacao == "fatura_ml"),
                    )
                )
            )
            .scalars()
            .all()
        )
    for m in linhas:
        m.classificacao = "reserva"
        m.raw = {**(m.raw or {}), CHAVE_RESERVA_POR_BLOQUEIO: True}
    if linhas or desfazer:
        await session.flush()
    return len(linhas) + len(desfazer)


async def _soltar_reserva_maior_que_a_fatura(session: AsyncSession, loja: ConciliacaoLoja) -> int:
    """Dinheiro segurado pra dívida (`reserve_for_debt_payment`) maior do que a fatura do
    ML cobra do saldo não é a fatura: volta a sem dono e o dia reabre (09/11, jlas2
    08/11 07:32: o saldo inteiro, 17.353,77, segurado com a fatura devendo 1.136,40 —
    Vinicius: "temos que analisar esse"). O limite é o devido da fatura do período da
    linha mais o da anterior; sem as duas faturas lidas, não mexe. Só o que o robô
    classificou."""
    from app.models import ConciliacaoSync

    resumos = (
        (
            await session.execute(
                select(ConciliacaoSync).where(
                    ConciliacaoSync.integration_id == loja.integration_id,
                    ConciliacaoSync.origem == ORIGEM_FATURA,
                    ConciliacaoSync.chave.like("%|resumo"),
                )
            )
        )
        .scalars()
        .all()
    )
    periodos = sorted(
        p
        for p in (
            _devido_da_fatura((r.detalhe or {}).get("resumo") or {})
            for r in resumos
            if isinstance(r.detalhe, dict)
        )
        if p is not None
    )
    if not periodos:
        return 0
    mov = ConciliacaoMovimento
    linhas = (
        (
            await session.execute(
                select(mov).where(
                    mov.integration_id == loja.integration_id,
                    mov.origem.in_(ORIGENS_EXTRATO),
                    mov.tipo == "cobranca_divida",
                    mov.classificacao == "fatura_ml",
                    mov.vinculado_por.is_(None),
                    mov.pedido_bling.is_(None),
                    mov.debito > 0,
                )
            )
        )
        .scalars()
        .all()
    )
    soltas = []
    for m in linhas:
        dia = m.data.astimezone(BRT).date()
        ate_o_dia = [p for p in periodos if p[0] <= dia]
        if len(ate_o_dia) < 2:
            continue
        anterior, atual = ate_o_dia[-2], ate_o_dia[-1]
        if (atual[0] - anterior[1]).days > 3:
            # a fatura do período anterior não foi lida (inova/barbosa/kfa2 em 09/11): sem
            # ela não dá pra saber quanto a loja devia — não mexe
            continue
        limite = anterior[2] + atual[2] + Decimal("1.00")
        if m.debito > limite:
            m.classificacao = None
            soltas.append(m)
            logger.warning(
                "conciliacao_reserva_maior_que_a_fatura",
                loja=loja.conta,
                valor=str(m.debito),
                limite=str(limite),
                dia=dia.isoformat(),
            )
    if soltas:
        await reabrir_dias(
            session,
            loja,
            {m.data.astimezone(BRT).date() for m in soltas},
            motivo="segurado pra dívida maior que a fatura do ML",
        )
    return len(soltas)


async def _classificar_zeradas(session: AsyncSession, loja: ConciliacaoLoja) -> int:
    """Linha do extrato de R$ 0,00 sem pedido no Bling (03/11, poofy: "Tarifa da Amazon ·
    Subscription" zerada travava o 02/11): não é dinheiro, não pode travar o dia — o robô
    classifica "outro", como a liquidação zerada da TikTok (Vinicius: "Sim, pode fazer").
    A que uma pessoa desvinculou fica como ela deixou. A descrição não muda: a leitura da
    Amazon reescreveria a linha a cada rodada."""
    mov = ConciliacaoMovimento
    linhas = (
        (
            await session.execute(
                select(mov).where(
                    mov.integration_id == loja.integration_id,
                    mov.origem.in_(ORIGENS_EXTRATO),
                    mov.pedido_bling.is_(None),
                    mov.classificacao.is_(None),
                    mov.vinculado_por.is_(None),
                    func.coalesce(mov.credito, 0) == 0,
                    func.coalesce(mov.debito, 0) == 0,
                )
            )
        )
        .scalars()
        .all()
    )
    for m in linhas:
        m.classificacao = "outro"
    if linhas:
        await session.flush()
    return len(linhas)


async def recalcular_loja(
    session: AsyncSession, loja: ConciliacaoLoja, *, agora: datetime | None = None
) -> dict[str, Any]:
    agora = agora or datetime.now(UTC)
    integration = await session.get(Integration, loja.integration_id)
    lojas_bling = await bling_store_ids_da_loja(session, integration) if integration else set()
    inicio_dt = datetime.combine(loja.inicio, datetime.min.time(), tzinfo=BRT)
    plataforma_loja = getattr(loja.platform, "value", str(loja.platform))
    if not lojas_bling:
        return {"loja": loja.conta, "erro": "sem loja do Bling ligada a esta conta", "pedidos": 0}
    # 0. Linha do relatório pobre que tem gêmea completa (16/10, aguiar): some antes de
    # qualquer conta, senão o pedido recebe em dobro. (19/11: a pobre rateada passa o
    # rateio pra gêmea; gêmea com pedido = a pobre sai do mesmo jeito, o rateio fica
    # órfão — o vigia abaixo conta — e o caso conta em `avisos_rateio`.)
    avisos_rateio: dict[str, int] = {}
    duplicatas_pobres = await apagar_duplicatas_pobres(session, loja, contagem=avisos_rateio)
    # 0a. (23/11) A mesma linha do MP com dois códigos (SOURCE_ID) — só some quando o
    # saldo do dia está errado exatamente pelo valor dela. Só mexe em `cobranca_divida`,
    # que nunca é rateada (TIPOS_NUNCA da tarefa 14) — não deixa rateio órfão.
    gemeas = await _apagar_gemeas_de_outro_codigo(session, loja, agora)
    # 0a2. Vigia do rateio de despesa (tarefa 14): origem ativa sem a linha (o robô
    # apagou, o id mudou) ou com a linha fora de "rateado" — religa ou conta como órfã.
    # Nunca derruba a rodada (SAVEPOINT: erro do banco aqui não envenena a transação).
    try:
        async with session.begin_nested():
            vigia = await vigiar_rateios(session, loja)
        if vigia["religados"]:
            avisos_rateio["rateio_religado"] = vigia["religados"]
        if vigia["orfaos"]:
            avisos_rateio["rateio_orfao"] = vigia["orfaos"]
    except Exception as e:  # noqa: BLE001 — o vigia nunca derruba a rodada
        logger.warning("conciliacao_rateio_vigia_falhou", loja=loja.conta, erro=str(e)[:300])
    # 0b. Liberação gravada como "outro" antes da regra (19/10, marquezini 301744):
    # linha `release` com crédito, bruto e nº da venda é liberação — renomeia pra que
    # o pedido compare o valor em vez de dizer "nada liberou e entrou X"
    liberacoes_renomeadas = await _renomear_liberacoes_sem_nome(session, loja)
    difal_ligado = 0
    ajustes_ligados = 0
    if plataforma_loja == "shopee":
        # 0c. Liberação negativa e compensação da Shopee gravadas como "outro" (22/10)
        from app.services.conciliacao_shopee import (
            ligar_ajustes_aos_pedidos,
            ligar_difal_aos_pedidos,
            renomear_tipos_novos,
        )

        liberacoes_renomeadas += await renomear_tipos_novos(session, loja)
        # 0d. ICMS DIFAL vai pro pedido do nº que vem no texto (09/11) — antes da conta
        # dos pedidos, pra entrar no Sobrou já nesta rodada
        difal_ligado = await ligar_difal_aos_pedidos(session, loja, lojas_bling, inicio_dt)
        # 0e. Crédito por item perdido/danificado (e o desconto de pagamento em dobro) vai
        # pro pedido do nº no fim do texto (12/11)
        ajustes_ligados = await ligar_ajustes_aos_pedidos(session, loja, lojas_bling, inicio_dt)

    # 1. Pedidos do Bling da loja desde o início (uma linha por item → agrupa por número).
    rows = (
        (
            await session.execute(
                select(BlingOrder).where(
                    BlingOrder.loja.in_(lojas_bling), BlingOrder.data >= inicio_dt
                )
            )
        )
        .scalars()
        .all()
    )
    por_numero: dict[str, list[BlingOrder]] = defaultdict(list)
    for r in rows:
        if r.numero:
            por_numero[str(r.numero)].append(r)
    numeros = set(por_numero)
    numerolojas = {str(r.numeroloja) for r in rows if r.numeroloja}

    # 2. Venda (Margem), movimentos e reembolsos.
    fins = (
        (
            await session.execute(
                select(MarketplaceOrderFinancial).where(
                    MarketplaceOrderFinancial.integration_id == loja.integration_id,
                    MarketplaceOrderFinancial.external_order_id.in_(numerolojas or {"-"}),
                )
            )
        )
        .scalars()
        .all()
    )
    fin_por_numeroloja = {f.external_order_id: f for f in fins}
    # Temu (17/11): a Margem não lê a venda; o previsto é o que a tela da Temu disse que
    # ia pagar, guardado pelo robô antes de pagar (conciliacao_previstos)
    previstos_temu: dict[str, Any] = {}
    if plataforma_loja == "temu":
        from app.services.conciliacao_temu import previstos_dos_pedidos

        previstos_temu = await previstos_dos_pedidos(session, loja, numerolojas)
    movs = (
        (
            await session.execute(
                select(ConciliacaoMovimento).where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    or_(
                        ConciliacaoMovimento.pedido_bling.in_(numeros or {"-"}),
                        ConciliacaoMovimento.pedido_marketplace.in_(numerolojas or {"-"}),
                        ConciliacaoMovimento.pack_id.in_(numerolojas or {"-"}),
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    numero_por_numeroloja = {
        str(r.numeroloja): str(r.numero) for r in rows if r.numeroloja and r.numero
    }
    # Entrega confirmada pela Logística (17track/EasyShip): base da previsão de liberação
    # da Shopee e da TikTok (16/10, revisão)
    entregue_por_numero: dict[str, datetime] = {}
    if plataforma_loja in PRAZO_LIBERACAO and numeros:
        entregue_por_numero = {
            str(n): e
            for n, e in (
                await session.execute(
                    select(Logistica.pedido_bling, func.max(Logistica.entregue_em))
                    .where(
                        Logistica.pedido_bling.in_(numeros),
                        Logistica.entregue_em.is_not(None),
                    )
                    .group_by(Logistica.pedido_bling)
                )
            ).all()
            if n and e
        }
    movs_por_numero: dict[str, list[ConciliacaoMovimento]] = defaultdict(list)
    for m in movs:
        if not m.pedido_bling and (m.vinculado_por or m.classificacao):
            # Uma pessoa desvinculou ou classificou sem pedido: não é deste pedido,
            # mesmo que o nº da venda aponte pra ele (15/10).
            continue
        numero = (
            m.pedido_bling
            or numero_por_numeroloja.get(m.pedido_marketplace or "")
            or numero_por_numeroloja.get(m.pack_id or "")
        )
        if numero:
            movs_por_numero[numero].append(m)
            if not m.pedido_bling:
                m.pedido_bling = numero
    # 15/12: as linhas da tabela antiga E as lançadas por Pedidos › Reembolsos, sem contar
    # duas vezes (services/reembolso_sync); conferido ou não, como sempre foi aqui
    reembolsos = (await session.execute(reembolsos_que_contam(numeros or {"-"}))).all()
    # O painel Reembolso grava com o sinal da Margem (ao cliente = negativo; "Saldo
    # Final = Saldo Efetivo + reembolso"). Aqui "reembolso" é o que SAIU: inverte o
    # sinal pra que Sobrou = recebido − custo − reembolso desconte de verdade
    # (16/10, revisão: Inova 300489 mostrava −7,38 em vez de −43,60).
    reembolso_por_numero: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for numero, valor, _conferido in reembolsos:
        if numero and valor:
            reembolso_por_numero[str(numero)] -= _d(valor) or ZERO
    # 19/11 (tarefa 14): a parte de cada pedido nos rateios de despesa ATIVOS — pela loja
    # E pelo nº (o nº do Bling se repete entre contas; o reembolso acima busca só pelo nº)
    rateio_por_numero = await rateio_por_pedido(session, loja.integration_id)
    # 10/11: produto da venda devolvida que voltou ao estoque pelo painel Devoluções
    devolucoes_por_numero: dict[str, list[Devolution]] = defaultdict(list)
    for dev in (
        await session.execute(
            select(Devolution).where(Devolution.pedido_bling.in_(numeros or {"-"}))
        )
    ).scalars():
        devolucoes_por_numero[str(dev.pedido_bling)].append(dev)
    nomes_situacao = {
        str(i): n
        for i, n in (await session.execute(select(SituacaoBling.id, SituacaoBling.nome))).all()
        if n
    }
    existentes = {
        p.pedido_bling: p
        for p in (
            await session.execute(
                select(ConciliacaoPedido).where(
                    ConciliacaoPedido.integration_id == loja.integration_id
                )
            )
        ).scalars()
    }
    # Amazon (15/10): frete pago fora (Melhor Envio) e o canal de envio de cada pedido
    fretes_pagos: dict[str, Decimal] = {}
    canal_por_numero: dict[str, str] = {}
    if plataforma_loja == "amazon":
        from app.services.conciliacao_melhor_envio import fretes_por_pedido

        fretes_pagos = await fretes_por_pedido(session, loja)
        if numeros:
            for num, canal in (
                await session.execute(
                    select(Logistica.pedido_bling, Logistica.amazon_canal).where(
                        Logistica.pedido_bling.in_(numeros)
                    )
                )
            ).all():
                if canal:
                    canal_por_numero[str(num)] = str(canal)

    # 3. Uma linha por pedido.
    contagem: dict[str, int] = defaultdict(int)
    if duplicatas_pobres:
        contagem["duplicata_pobre_apagada"] = duplicatas_pobres
    if gemeas:
        contagem["gemea_de_outro_codigo_apagada"] = gemeas
    if liberacoes_renomeadas:
        contagem["liberacao_renomeada"] = liberacoes_renomeadas
    contagem.update(avisos_rateio)
    for numero, itens in por_numero.items():
        cab = itens[0]
        numeroloja = str(cab.numeroloja) if cab.numeroloja else None
        venda = fin_por_numeroloja.get(numeroloja) if numeroloja else None
        meus = movs_por_numero.get(numero, [])
        extrato = [m for m in meus if m.origem in ORIGENS_EXTRATO]
        # ICMS DIFAL da Shopee ligado ao pedido (09/11): vai pro Sobrou, fora do recebido
        # e da situação — é imposto, não a Shopee tomando a venda de volta
        difal = [m for m in extrato if e_difal_do_pedido(m)]
        extrato = [m for m in extrato if not e_difal_do_pedido(m)]
        imposto = (
            _soma([m.debito for m in difal]) - _soma([m.credito for m in difal]) if difal else None
        )
        if plataforma_loja == "tiktok" and liquidacao_negativa_tiktok(extrato):
            contagem["liquidacao_negativa"] += 1
        fatura_movs = [m for m in meus if m.origem == ORIGEM_FATURA]
        fatura = {
            "tarifa": _soma(
                [
                    m.debito
                    for m in fatura_movs
                    if m.tipo in ("fatura_tarifa_venda", "fatura_tarifa_cobranca")
                ]
            ),
            "parcelamento": _soma(
                [m.debito for m in fatura_movs if m.tipo == "fatura_parcelamento"]
            ),
            "frete": _soma([m.debito for m in fatura_movs if m.tipo == "fatura_frete"]),
            "bonificacao": _soma(
                [m.credito for m in fatura_movs if m.tipo == "fatura_bonificacao"]
            ),
            "outros": _soma(
                [
                    m.debito
                    for m in fatura_movs
                    if m.tipo in ("fatura_outro", "fatura_publicidade", "fatura_imposto")
                ]
            ),
        }
        bling_total = _d(cab.total)
        # O total do Bling traz o frete que o cliente pagou; a venda do ML (total_amount)
        # é só produto. Compara produto com produto (14/10: "Bling +9,99" em tudo que
        # tinha frete de R$ 9,99 pago pelo comprador).
        bling_produtos = _d(cab.totalprodutos) if cab.totalprodutos is not None else bling_total
        custo = custo_dos_itens(itens)
        previsao = (
            (_previsao_do_billing(venda.raw) or _previsao_do_unsettled(venda.raw))
            if venda
            else None
        )
        nome_bling = str(nomes_situacao.get(str(cab.situacao or ""), cab.situacao) or "")
        # Amazon sem venda da Margem (KFA por arquivo, 16/10): a venda é a soma das
        # próprias transações do pedido (lançamento + tarifas), como a tela da Amazon
        # 16/10 à noite: só quando a Margem não tem a venda (KFA antes do arquivo entrar);
        # com venda da Margem, o esperado é dela — não as próprias linhas da conta
        amazon_linhas = (
            conta_amazon_de_transacoes([m.raw for m in extrato if isinstance(m.raw, dict)])
            if plataforma_loja == "amazon" and venda is None
            else None
        )
        # 16/10 à noite (Vinicius): o valor esperado do pedido é o da PLATAFORMA lido pela
        # MARGEM — pack do ML com vários pedidos compara com a venda da Margem; se ela só
        # leu um pedido do carrinho, aparece "recebido a mais" (sinal pra consertar a
        # leitura, não pra esconder)
        # 19/10 (revisão): na Amazon o `net_amount` da Margem soma TODAS as transações do
        # pedido (estorno e o lançamento repetido depois da liberação) — kia 302142 ficaria
        # "bateu" com −10,00 × −10,00 e 759,53 de estorno invisíveis. O previsto é a conta
        # da venda (Shipment + ServiceFee), a mesma que a grade mostra.
        amazon_venda = (
            conta_amazon(venda) if (plataforma_loja == "amazon" and venda is not None) else None
        )
        liquido_previsto = (
            amazon_linhas["liquido"]
            if amazon_linhas
            else (amazon_venda["liquido"] if amazon_venda else None)
        )
        # ML desfeito: o previsto segue a conta que a venda tinha (a Margem zera)
        conta_desfeita = conta_ml_desfeita(venda) if plataforma_loja == "ml" else None
        if conta_desfeita and conta_desfeita["liquido"] is not None:
            liquido_previsto = conta_desfeita["liquido"]
        temu_previsto = previstos_temu.get(numeroloja) if numeroloja else None
        if temu_previsto is not None:
            liquido_previsto = _d(temu_previsto.valor)
            previsao = previsao or temu_previsto.liquidacao_em
        estado_bling = nome_bling.strip().lower()
        args_situacao: dict[str, Any] = {
            "agora": agora,
            "data_pedido": cab.data,
            "bling_total": bling_produtos,
            "venda": venda,
            "previsao": previsao,
            "bling_cancelado": estado_bling in BLING_DESFEITO,
            "bling_situacao": estado_bling or None,
            "movs_extrato": extrato,
            "fatura": fatura,
            "liquido_previsto": liquido_previsto,
            "plataforma": plataforma_loja,
            "entregue_em": entregue_por_numero.get(numero),
            # loja por arquivo (KFA): a Margem não lê a venda — sem linha no CSV é
            # "aguardando" (e vence pelo prazo), não "venda não lida" pra sempre
            "sem_margem": loja.modo_extrato == "upload",
        }
        calc = situacao_do_pedido(**args_situacao)
        if (
            temu_previsto is not None
            and temu_previsto.primeiro_valor != temu_previsto.valor
            and calc["situacao"] != "cancelado"
        ):
            # o previsto acompanha a tela até a Temu pagar; se ela mudou a estimativa no
            # caminho, o pedido conta — não some atrás do "bateu"
            aviso = (
                f"a Temu mudou a estimativa de {temu_previsto.primeiro_valor:.2f} "
                f"para {temu_previsto.valor:.2f} antes de pagar"
            )
            calc["motivo"] = f"{calc['motivo']} · {aviso}" if calc["motivo"] else aviso
        # 03/11 (Vinicius, Shopee vortan 306115: "o previsto e o real não era pra ser
        # exatamente isso?"): o previsto é o que a venda prometeu — a conta guardada antes
        # de liberar —, não a que a Shopee fecha na liberação (afiliados, taxas). Recebeu
        # menos que isso: "recebido a menos" (escolha dele). Pedido liberado antes de
        # 03/11 não tem a conta guardada e fica como estava.
        anterior = existentes.get(numero)
        ja_liberou = calc["liberado_em"] is not None or (
            anterior is not None and anterior.liberado_em is not None
        )
        conta_venda = (
            conta_de_texto(anterior.conta_na_venda)
            if plataforma_loja == "shopee" and anterior is not None
            else None
        )
        conta_agora = conta_shopee(venda) if conta_venda is not None and ja_liberou else None
        vale_a_venda = conta_agora is not None and so_cobrancas_mudaram(conta_venda, conta_agora)
        if vale_a_venda:
            calc = situacao_do_pedido(**{**args_situacao, "liquido_previsto": conta_venda["renda"]})
        previsto_mantido = (
            previsto_que_zerou(venda, anterior)
            if plataforma_loja == "tiktok" and estado_bling not in BLING_DESFEITO
            else None
        )
        if previsto_mantido is not None:
            calc = situacao_do_pedido(**{**args_situacao, "liquido_previsto": previsto_mantido})
        if plataforma_loja == "amazon" and calc["situacao"] == "bateu":
            calc["motivo"] = motivo_amazon(extrato)
            # envio próprio sem o frete do Melhor Envio: "falta frete" (etapa = pendência)
            if fretes_pagos.get(numero) is None:
                proprio_linhas = bool(
                    amazon_linhas
                    and amazon_linhas["frete_cliente"] > ZERO
                    and not amazon_linhas["etiqueta"]
                )
                canal_am = canal_por_numero.get(numero) or (
                    "proprio" if (_am_proprio(venda) or proprio_linhas) else None
                )
                if canal_am == "proprio":
                    calc["situacao"] = "falta_frete"
                    calc["motivo"] = "sem o frete do Melhor Envio"
        atual = existentes.get(numero)
        devolvido = calc["recebido"] is not None and calc["recebido"] <= ZERO
        # 10/11 (Vinicius, "Sim, faz"): o produto voltou todo, novo, ao estoque pelo
        # painel Devoluções → custo zero. A venda devolvida que bateu segue como qualquer
        # "bateu" (o robô finaliza depois dos dias sem novidade). 23/11 ("daí o custo sai
        # dobrado, não vai?" → "Sim, faz isso"): em QUALQUER situação do dinheiro
        # (estornado depois, recebido a menos, em disputa…) e também no pedido já
        # finalizado — senão o custo do produto entrava aqui e de novo na venda seguinte
        # (Mini (tiktok) 305871 e poofy (amazon) 306219, finalizados antes de o produto
        # chegar). O finalizado continua finalizado: o motivo diz por que o custo zerou.
        voltou_ao_estoque = calc["situacao"] != "cancelado" and voltou_tudo_ao_estoque(
            itens, devolucoes_por_numero.get(numero, [])
        )
        if voltou_ao_estoque:
            aviso_estoque = "o produto voltou novo ao estoque (Devoluções): custo zero"
            calc["motivo"] = (
                f"{calc['motivo']} · {aviso_estoque}" if calc["motivo"] else aviso_estoque
            )
        etapa = etapa_do_pedido(
            agora=agora,
            atual=atual,
            situacao=calc["situacao"],
            ultimo_movimento_em=calc["ultimo_movimento_em"],
            zero_a_zero=calc["zero_a_zero"],
            com_dinheiro=calc["recebido"] is not None,
            devolvido=devolvido and not voltou_ao_estoque,
        )
        if difal and etapa.get("etapa") == "finalizado" and atual is not None and atual.etapa_em:
            # DIFAL cobrado depois de finalizado (a Shopee cobrou em 03–04/11 o de pedidos de
            # ago/set): o Sobrou muda — volta pra uma pessoa ver, como movimento novo
            chegou = max(_entrou_em(m) for m in difal)
            if chegou > atual.etapa_em:
                etapa.update(
                    etapa="reaberto",
                    etapa_em=agora,
                    etapa_por=ETAPA_PELO_ROBO,
                    etapa_motivo=(
                        f"ICMS DIFAL de {imposto or ZERO:.2f} cobrado em "
                        f"{chegou.astimezone(BRT):%d/%m}"
                    ),
                )
        reembolso = reembolso_por_numero.get(numero, ZERO)
        # Venda sem valor ainda (Shopee antes de calcular o escrow): não grava tarifa/líquido 0,00
        venda_ok = venda if calc["situacao"] != "sem_venda" else None
        # Shopee: a conta como a tela deles (preço de venda, subsídio, taxas líquidas)
        shopee = conta_shopee(venda_ok) if plataforma_loja == "shopee" else None
        # a conta da venda acompanha a Margem até liberar; na liberação congela
        if shopee is not None and not ja_liberou:
            conta_venda = shopee
        prometida = conta_venda if vale_a_venda else None
        if prometida is not None and shopee is not None and calc["situacao"] != "bateu":
            mudou = mudancas_da_conta(prometida, shopee)
            texto = calc["motivo"]
            if mudou and texto and CARTEIRA_SO_LIQUIDO in texto:
                calc["motivo"] = texto.replace(CARTEIRA_SO_LIQUIDO, mudou)
            elif mudou:
                calc["motivo"] = f"{mudou} · {texto}" if texto else mudou
            # 05/11: só pendência nova — finalizado e reaberto seguem o que já decidiram
            baixa = baixa_de_afiliados(prometida, shopee, calc["dif_previsto_recebido"])
            if baixa and calc["situacao"] == "recebido_a_menos" and etapa["etapa"] == "pendencia":
                etapa = {
                    **etapa,
                    "etapa": "finalizado",
                    "etapa_em": agora,
                    "etapa_por": ETAPA_PELO_ROBO,
                    "etapa_motivo": baixa,
                }
                contagem["finalizado_so_afiliados"] += 1
        # TikTok: a conta do extrato por pedido (valor = após desconto da loja,
        # tarifa = todas as taxas, frete = parte da loja)
        tiktok = conta_tiktok(venda_ok) if plataforma_loja == "tiktok" else None
        # Amazon: tarifa = comissão + Amazon for All + retenção sobre o frete (porcentagens);
        # frete = etiqueta Easy Ship (DBA) menos o frete cobrado do cliente (próprio);
        # extras = promoção da loja + outras tarifas
        amazon = conta_amazon(venda_ok) if plataforma_loja == "amazon" else None
        if amazon is None and amazon_linhas and calc["situacao"] != "sem_venda":
            amazon = amazon_linhas
        if amazon is not None:
            # 15/10, Vinicius: Valor = o que o cliente pagou à loja (produto + frete
            # cobrado no envio próprio); Frete = só o que a Amazon cobra (etiqueta DBA)
            shopee = {
                "preco": amazon["produto"] + amazon["frete_cliente"],
                "taxas": -(
                    amazon["comissao"] + amazon["amazon_for_all"] + amazon["retencao_frete"]
                ),
                "afiliados": ZERO,
                "frete_loja": -amazon["etiqueta"],
                "subsidio": ZERO,
                "cupons": -(amazon["promocao"] + amazon["outras_tarifas"] + amazon["outros"]),
            }
        if tiktok is not None:
            # valor = produtos após o desconto da loja; tarifa = todas as taxas; frete =
            # parte da loja; extras = o que a TikTok acrescentou (subsídio) entra negativo
            shopee = {
                "preco": tiktok["apos_desconto"] or tiktok["vendas_brutas"],
                # tarifa = comissão + taxa de transação; afiliados vai pra Extras (15/10)
                "taxas": -(tiktok["taxas"] - tiktok["afiliados"]),
                "afiliados": -tiktok["afiliados"],
                "frete_loja": -tiktok["frete"],
                "subsidio": ZERO,
                "cupons": -tiktok["outros_receita"],
            }
        # Resultado de VERDADE: só com o dinheiro que entrou. Enquanto não libera, sobrou
        # e margem ficam vazios (15/10, Vinicius: "não precisa aparecer previsto nem margem").
        # 10/11: aguardando com tarifa já devolvida (307414) tem "recebido" de 15,00 — o
        # Sobrou também fica vazio até liberar, senão mostrava −489,50 de mentira
        base_resultado = None if calc["situacao"] == "aguardando" else calc["recebido"]
        # Amazon: frete pago fora da plataforma (Melhor Envio) — entra no Sobrou, não
        # no Líquido; envio próprio sem ele não pode ser "bateu" (15/10, Vinicius)
        frete_pago = fretes_pagos.get(numero) if plataforma_loja == "amazon" else None
        # Venda desfeita: o produto não saiu (ou voltou) — custo zero (15/10, Vinicius).
        # 16/10 à noite (essência do painel): "nada liberou e saiu X" NÃO zera o custo —
        # é diferença pra alguém olhar, não suposição de que o produto voltou.
        # 22/10: Manutenção no Bling zera; quem finalizou zerando à mão manda.
        regra = regra_do_custo(
            situacao=calc["situacao"],
            estado_bling=estado_bling,
            zerado_a_mao=bool(atual is not None and atual.custo_zerado_em),
            voltou_ao_estoque=voltou_ao_estoque,
        )
        if regra != "cheio":
            custo = ZERO
        if regra == "manutencao":
            contagem["custo_zero_manutencao"] += 1
        if regra == "devolvido":
            contagem["custo_zero_devolvido"] += 1
        # 19/11 (tarefa 14): a parte nos rateios de despesa desconta do Sobrou como o
        # DIFAL; pedido finalizado NÃO reabre (o rateio é ação de pessoa, já registrada)
        rateio = rateio_por_numero.get(numero)
        sobrou, margem = sobrou_e_margem(
            base_resultado,
            custo,
            reembolso,
            frete_pago,
            cancelado=calc["situacao"] == "cancelado",
            imposto=imposto,
            rateio=rateio,
        )
        # 22/10 (Vinicius): o Bling mudou (Manutenção → Perdimento, por exemplo) e com ele
        # o custo de um pedido finalizado — reabre, como faz quando cai dinheiro novo.
        # Regra vazia (linha de antes de 22/10): a primeira rodada só preenche.
        if (
            atual is not None
            and atual.custo_regra in _REGRAS_PELO_BLING
            and regra in _REGRAS_PELO_BLING
            and atual.custo_regra != regra
            and etapa.get("etapa") == "finalizado"
        ):
            verbo = "zerou" if regra == "manutencao" else "voltou"
            etapa = {
                **etapa,
                "etapa": "reaberto",
                "etapa_em": agora,
                "etapa_por": ETAPA_PELO_ROBO,
                "etapa_motivo": (
                    f"custo {verbo}: Bling em {nome_bling or '—'} "
                    f"({atual.custo or ZERO:.2f} → {custo:.2f})"
                ),
            }
            contagem["reaberto_pelo_custo"] += 1
        elif (
            atual is not None
            and atual.custo_regra == "devolvido"
            and regra == "cheio"
            and etapa.get("etapa") == "finalizado"
        ):
            # 10/11: finalizou com custo zero porque o produto tinha voltado ao estoque e
            # a devolução saiu de lá (estornada, virou danificado) — uma pessoa olha
            etapa = {
                **etapa,
                "etapa": "reaberto",
                "etapa_em": agora,
                "etapa_por": ETAPA_PELO_ROBO,
                "etapa_motivo": (
                    "custo voltou: a devolução não está mais no estoque "
                    f"({atual.custo or ZERO:.2f} → {custo:.2f})"
                ),
            }
            contagem["reaberto_pelo_custo"] += 1
        liquido_gravado = (
            amazon["liquido"] if amazon else (_d(venda.net_amount) if venda_ok else None)
        )
        if conta_desfeita and conta_desfeita["liquido"] is not None:
            liquido_gravado = conta_desfeita["liquido"]
        if previsto_mantido is not None:
            liquido_gravado = previsto_mantido
        if temu_previsto is not None:
            liquido_gravado = _d(temu_previsto.valor)
        # 19/10 (revisão): o previsto de ANTES da liberação. A Shopee e a TikTok fecham a
        # conta na hora de liberar (afiliados, taxa de serviço) e a Margem relê o pedido —
        # o valor novo substituía o antigo e a diferença sumia atrás do "bateu" (Jlas
        # 301039: 1.604,51 na venda → 1.583,99 na liberação). Na primeira rodada em que o
        # pedido aparece liberado, guarda o que o painel tinha; depois compara e mostra.
        previsto_na_venda = atual.previsto_na_venda if atual is not None else None
        if (
            previsto_na_venda is None
            and atual is not None
            and atual.liberado_em is None
            and calc["liberado_em"] is not None
            and atual.venda_liquido is not None
        ):
            previsto_na_venda = atual.venda_liquido
        if conta_desfeita:
            # a conta original JÁ é o previsto; o zero guardado antes não é "mudou a conta"
            previsto_na_venda = None
        if (
            prometida is None
            and previsto_na_venda is not None
            and liquido_gravado is not None
            and abs(liquido_gravado - previsto_na_venda) > TOLERANCIA
            and calc["situacao"] not in ("cancelado", "sem_venda")
        ):
            aviso = (
                f"a plataforma mudou a conta em {liquido_gravado - previsto_na_venda:+.2f} na "
                f"liberação (previsto na venda {previsto_na_venda:.2f})"
            )
            calc["motivo"] = f"{calc['motivo']} · {aviso}" if calc["motivo"] else aviso
        # Shopee liberada com a conta da venda guardada: a grade mostra o que a venda
        # prometeu (o real fica no raio-x); o resto, a conta de agora
        grade = prometida if prometida is not None else shopee
        if temu_previsto is not None and grade is None:
            # a Temu paga o preço base do pedido: a conta da venda não tem tarifa, frete
            # nem cupom à parte (o que ela cobrar vem como linha do extrato)
            grade = {
                "preco": _d(temu_previsto.valor),
                "taxas": ZERO,
                "afiliados": ZERO,
                "frete_loja": ZERO,
                "subsidio": ZERO,
                "cupons": ZERO,
            }
        valores = {
            "platform": loja.platform,
            "bling_id": cab.bling_id,
            "numeroloja": numeroloja,
            "pack_id": next((m.pack_id for m in extrato if m.pack_id), None),
            "conta": loja.conta,
            "data_pedido": cab.data,
            "situacao_bling": nomes_situacao.get(str(cab.situacao or ""), cab.situacao),
            "bling_total": bling_total,
            "bling_produtos": _d(cab.totalprodutos),
            "bling_valorbase": _d(cab.valorbase),
            "bling_custofrete": _d(cab.custofrete),
            "bling_taxacomissao": _d(cab.taxacomissao),
            "venda_valor": (
                grade["preco"] if grade else (_d(venda.gross_amount) if venda else None)
            ),
            "venda_tarifa": (
                grade["taxas"]
                if grade
                else (
                    conta_desfeita["tarifa"]
                    if conta_desfeita
                    else (_d(venda.fee_amount) if venda_ok else None)
                )
            ),
            "venda_frete": (
                grade["frete_loja"]
                if grade
                else (
                    conta_desfeita["frete"]
                    if conta_desfeita
                    else (_d(venda.freight_amount) if venda_ok else None)
                )
            ),
            # Shopee: "extras" = subsídio no produto + cupons da loja (a tela deles)
            "venda_cupom": (
                grade["subsidio"] + grade["cupons"]
                if grade
                else (
                    conta_desfeita["cupom"]
                    if conta_desfeita
                    else (_d(venda.discount_amount) if venda_ok else None)
                )
            ),
            "venda_afiliados": grade.get("afiliados") if grade else None,
            "venda_frete_pago": frete_pago,
            "venda_estorno": _d(venda.refund_amount) if venda_ok else None,
            # Amazon: o líquido previsto é o da venda (Shipment + tarifas), sem estornos;
            # Shopee liberada: a renda que a venda prometeu (03/11)
            "venda_liquido": prometida["renda"] if prometida is not None else liquido_gravado,
            "previsto_na_venda": previsto_na_venda,
            "conta_na_venda": conta_em_texto(conta_venda) if conta_venda is not None else None,
            "venda_status": venda.status if venda_ok else None,
            "previsao_liberacao": calc["previsao"],
            "fatura_tarifa": fatura["tarifa"] if fatura_movs else None,
            "fatura_parcelamento": fatura["parcelamento"] if fatura_movs else None,
            "fatura_frete": fatura["frete"] if fatura_movs else None,
            "fatura_bonificacao": fatura["bonificacao"] if fatura_movs else None,
            "fatura_outros": fatura["outros"] if fatura_movs else None,
            "liberado_em": calc["liberado_em"],
            "liberado_valor": calc["liberado_valor"],
            "saidas_depois": calc["saidas_depois"],
            "recebido": calc["recebido"],
            "ultimo_movimento_em": calc["ultimo_movimento_em"],
            "custo": custo,
            "custo_regra": regra,
            "reembolso": reembolso,
            "imposto": imposto,
            # aguardando (Sobrou vazio) mantém a parte aqui, à mostra
            "rateio": rateio,
            "sobrou": sobrou,
            "margem": margem,
            "dif_bling_venda": calc["dif_bling_venda"],
            "dif_previsto_recebido": calc["dif_previsto_recebido"],
            "situacao": calc["situacao"],
            "motivo": calc["motivo"],
            "recalculado_em": agora,
            **etapa,
        }
        if atual is None:
            atual = ConciliacaoPedido(
                integration_id=loja.integration_id, pedido_bling=numero, **valores
            )
            session.add(atual)
        else:
            for k, v in valores.items():
                setattr(atual, k, v)
        contagem[calc["situacao"]] += 1
        contagem[f"etapa:{atual.etapa}"] += 1

    # 3b. Pedido que saiu do escopo da loja (loja do Bling desligada desta conta,
    # pedido apagado no Bling) — 15/10: os pedidos da Shopee "Mini" que tinham entrado
    # na TikTok Mini pelo nome igual. 16/10 (revisão, aprovado): não apaga mais (a
    # observação e a finalização sumiam e as linhas ficavam com dono fantasma): marca
    # "fora da loja", solta as linhas que o robô tinha casado e alguém decide.
    fora = [
        n for n in existentes if n not in por_numero and existentes[n].situacao != "fora_da_loja"
    ]
    if por_numero and fora:
        for n in fora:
            p = existentes[n]
            p.situacao = "fora_da_loja"
            p.motivo = "pedido saiu desta loja no Bling (apagado ou mudou de loja)"
            p.recalculado_em = agora
            if p.etapa != "finalizado":
                p.etapa = "pendencia"
                p.etapa_em = agora
                p.etapa_por = ETAPA_PELO_ROBO
                p.etapa_motivo = "saiu da loja"
        soltas = (
            await session.execute(
                select(ConciliacaoMovimento.data).where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.pedido_bling.in_(fora),
                    ConciliacaoMovimento.vinculado_por.is_(None),
                )
            )
        ).scalars()
        dias_soltas = {d.astimezone(BRT).date() for d in soltas if d}
        await session.execute(
            update(ConciliacaoMovimento)
            .where(
                ConciliacaoMovimento.integration_id == loja.integration_id,
                ConciliacaoMovimento.pedido_bling.in_(fora),
                ConciliacaoMovimento.vinculado_por.is_(None),
            )
            .values(pedido_bling=None, bling_id=None)
        )
        # linha que perdeu o dono num dia fechado: o dia reabre (2ª rodada)
        await reabrir_dias(session, loja, dias_soltas, motivo="pedido saiu da loja: linha sem dono")
        contagem["fora_da_loja"] = len(fora)

    # 4. Movimento de pedido anterior ao início: classifica, não cobra.
    antigos = (
        (
            await session.execute(
                select(ConciliacaoMovimento).where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.pedido_bling.isnot(None),
                    ConciliacaoMovimento.classificacao.is_(None),
                    ConciliacaoMovimento.pedido_bling.notin_(numeros or {"-"}),
                )
            )
        )
        .scalars()
        .all()
    )
    if antigos:
        datas = (
            await session.execute(
                select(BlingOrder.numero, BlingOrder.data).where(
                    BlingOrder.numero.in_({m.pedido_bling for m in antigos}),
                    BlingOrder.loja.in_(lojas_bling),
                )
            )
        ).all()
        data_por_numero = {str(n): d for n, d in datas if n}
        for m in antigos:
            d = data_por_numero.get(m.pedido_bling or "")
            if d is not None and d < inicio_dt:
                m.classificacao = "anterior_ao_inicio"
                contagem["anterior_ao_inicio"] += 1
    # Pedido do ML ainda sem pedido do Bling (extrato OU fatura, de qualquer data):
    # tenta resolver de novo — o Bling pode ter importado depois.
    soltos = (
        (
            await session.execute(
                select(ConciliacaoMovimento)
                .where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.pedido_bling.is_(None),
                    ConciliacaoMovimento.pedido_marketplace.isnot(None),
                    # linha que uma PESSOA desvinculou fica como ela deixou (15/10:
                    # o "Desvincular" era desfeito pelo recálculo no segundo seguinte)
                    ConciliacaoMovimento.vinculado_por.is_(None),
                )
                .limit(5000)
            )
        )
        .scalars()
        .all()
    )
    if soltos:
        ids = {m.pedido_marketplace for m in soltos if m.pedido_marketplace} | {
            m.pack_id for m in soltos if m.pack_id
        }
        mapa = await resolver_pedidos_bling(session, ids, lojas_bling)
        for m in soltos:
            achado = mapa.get(m.pedido_marketplace or "") or mapa.get(m.pack_id or "")
            if achado:
                m.pedido_bling, m.bling_id = achado
                contagem["resolvido_agora"] += 1
                if m.classificacao in ("reserva", "venda_desfeita"):
                    # classificação dada pelo robô (abaixo) enquanto não tinha dono
                    m.classificacao = None
    # Cobrança da fatura do ML no saldo do MP e dinheiro segurado pra pagar a dívida
    # (16/10, mega 377,27 e aguiar 12/10): não é venda, é "Fatura do ML".
    cobradas = await classificar_cobrancas_da_fatura(session, loja)
    if cobradas:
        contagem["cobranca_fatura"] = cobradas
    if plataforma_loja == "ml":
        # 19/10: quanto de cada fatura foi pago com o segurado pra dívida fica gravado na
        # linha (raw._pago_com_reserva) — o quadro "Cobranças da plataforma" do Resumo
        # soma fatura + segurado sem contar duas vezes
        gravadas = await _gravar_pago_com_reserva(session, loja)
        if gravadas:
            contagem["pago_com_reserva_gravado"] = gravadas
        # 23/11: conta bloqueada (pessoa classificou o segurado "Reserva") — segura e solta
        # viram "Reserva" ANTES da regra abaixo, senão cada "segura de novo" reabria o dia
        bloqueada = await _reserva_da_conta_bloqueada(session, loja)
        if bloqueada:
            contagem["reserva_conta_bloqueada"] = bloqueada
        soltas_reserva = await _soltar_reserva_maior_que_a_fatura(session, loja)
        if soltas_reserva:
            contagem["reserva_maior_que_a_fatura"] = soltas_reserva
    if difal_ligado:
        contagem["difal_ligado"] = difal_ligado
    if ajustes_ligados:
        contagem["ajuste_ligado"] = ajustes_ligados
    # Linha sem nº de venda mas do MESMO pagamento de uma linha já ligada a um pedido
    # (16/10: relatório antigo da aguiar sem ORDER_ID; reservas/estornos sem o nº):
    # herda o pedido da irmã.
    orfas = (
        (
            await session.execute(
                select(ConciliacaoMovimento)
                .where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.origem == ORIGEM_EXTRATO,
                    ConciliacaoMovimento.pedido_bling.is_(None),
                    ConciliacaoMovimento.pedido_marketplace.is_(None),
                    ConciliacaoMovimento.pagamento_id.isnot(None),
                    ConciliacaoMovimento.vinculado_por.is_(None),
                    ConciliacaoMovimento.classificacao.is_(None),
                )
                .limit(5000)
            )
        )
        .scalars()
        .all()
    )
    if orfas:
        irmas = (
            await session.execute(
                select(
                    ConciliacaoMovimento.pagamento_id,
                    ConciliacaoMovimento.pedido_bling,
                    ConciliacaoMovimento.bling_id,
                )
                .where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.origem == ORIGEM_EXTRATO,
                    ConciliacaoMovimento.pagamento_id.in_({m.pagamento_id for m in orfas}),
                    ConciliacaoMovimento.pedido_bling.isnot(None),
                )
                .distinct()
            )
        ).all()
        por_pagamento: dict[str, tuple[str, int | None]] = {}
        for pid, pb, bid in irmas:
            if pid and pb and pid not in por_pagamento:
                por_pagamento[str(pid)] = (str(pb), bid)
        for m in orfas:
            achado = por_pagamento.get(m.pagamento_id or "")
            if achado:
                m.pedido_bling, m.bling_id = achado
                contagem["irma_do_pagamento"] += 1
    # Reserva (vai e volta) de venda que não existe no Bling: só vira "reserva" quando o
    # PAR existe e soma zero (−X e +X do mesmo pagamento) — 16/10 à noite (Vinicius):
    # reserva que só saiu é dinheiro retido, fica sem dono até alguém ver.
    reservas, retidas = await _reservas_vai_e_volta(session, loja)
    contagem["reserva_sem_pedido"] += reservas
    if retidas:
        contagem["reserva_retida"] = retidas
    # Cobrança da plataforma sem pedido (penalidade da Shopee, ajuste da Amazon/TikTok):
    # fica SEM DONO até uma pessoa classificar — 16/10 à noite (Vinicius): "é dinheiro
    # que saiu, alguém tem que ver"; o robô não classifica mais sozinho.
    soltas = await _soltar_cobrancas_da_plataforma(session, loja)
    if soltas:
        contagem["cobrancas_soltas"] = soltas
    # Venda sem pedido no Bling cujo dinheiro entrou e saiu inteiro: venda desfeita.
    desfeitas = await classificar_vendas_desfeitas(session, loja)
    if desfeitas:
        contagem["venda_desfeita"] = desfeitas
    # Linha de R$ 0,00 sem pedido: nada entrou, nada saiu — o robô classifica "outro".
    zeradas = await _classificar_zeradas(session, loja)
    if zeradas:
        contagem["zeradas"] = zeradas
    # Cupom do extrato: só o que sai do bolso da loja (EFFECTIVE_COUPON_AMOUNT); as linhas
    # gravadas antes de 15/10 tinham o COUPON_AMOUNT (que soma o cupom bancado pelo ML).
    from app.services.conciliacao_extrato import cupom_da_linha

    extrato_gravado = (
        (
            await session.execute(
                select(ConciliacaoMovimento).where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.origem == ORIGEM_EXTRATO,
                    ConciliacaoMovimento.tipo == "venda_liberada",
                    ConciliacaoMovimento.cupom.isnot(None),
                    ConciliacaoMovimento.cupom != ZERO,
                )
            )
        )
        .scalars()
        .all()
    )
    for m in extrato_gravado:
        raw = m.raw if isinstance(m.raw, dict) else {}
        if "EFFECTIVE_COUPON_AMOUNT" not in raw:
            continue
        certo = cupom_da_linha(raw)
        if certo != m.cupom:
            m.cupom = certo
            contagem["cupom_corrigido"] += 1
    # Nome do tipo da cobrança: se o mapa de sub-tipos mudou, renomeia o que já está gravado.
    fatura_gravada = (
        (
            await session.execute(
                select(ConciliacaoMovimento)
                .where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.origem == ORIGEM_FATURA,
                )
                .limit(20000)
            )
        )
        .scalars()
        .all()
    )
    for m in fatura_gravada:
        esperado = tipo_do_detalhe(
            "BONUS" if m.credito and m.credito > ZERO else "CHARGE", m.sub_tipo
        )
        if esperado != m.tipo:
            m.tipo = esperado
            if (
                esperado in ("fatura_parcelamento", "fatura_parcelamento_comprador")
                and not m.parcelamento
            ):
                m.parcelamento = m.debito or m.credito
            contagem["tipo_renomeado"] += 1

    loja.ultimo_recalculo_em = agora
    await session.flush()
    return {"loja": loja.conta, "pedidos": len(por_numero), "movimentos": len(movs), **contagem}
