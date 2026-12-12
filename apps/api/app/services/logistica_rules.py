"""Referência de classificação Meli -> Status Bling (Pós-venda / Chamados).

Gerado da aba "Status Meli" de atualização2.xlsx (curadoria manual). NÃO é um
classificador determinístico: a mesma assinatura de status do Meli pode mapear
para vários Status Bling. `sugerir()` devolve os candidatos que a planilha já
viu pra os campos preenchidos, ordenados por frequência — é só uma dica pro
operador, nunca decide sozinho.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

import structlog

logger = structlog.get_logger()

# Ordem dos 8 campos de status do Meli que compõem a assinatura.
FIELD_ORDER: list[str] = [
    "order_status",
    "ship_status",
    "ship_substatus",
    "cancel_group",
    "return_status",
    "claim_stage",
    "claim_status",
    "benefited",
]

# Chave EXTRA do `meli_status` (fora da assinatura, como o `return_type` do
# TikTok): pra onde vai a perna atual da devolução do ML —
# `shipments[].destination.name`: "warehouse" (galpão do ML, revisão em
# Cajamar) ou "seller_address" (loja). Com "warehouse", `return_status =
# delivered` é o pacote NO MERCADO LIVRE, não na loja.
RETURN_DESTINO_KEY = "return_destino"
RETURN_DESTINO_GALPAO = "warehouse"
RETURN_DESTINO_LOJA = "seller_address"

FIELD_LABELS: dict[str, str] = {
    "order_status": "Status do pedido",
    "ship_status": "Status do envio",
    "ship_substatus": "Substatus do envio",
    "cancel_group": "Quem cancelou",
    "return_status": "Status da devolução",
    "claim_stage": "Estágio da disputa",
    "claim_status": "Status da mediação",
    "benefited": "Beneficiado",
}

# Valores distintos vistos por campo (pra popular os selects do formulário).
FIELD_OPTIONS: dict[str, list[str]] = {
    "order_status": [
        "cancelled",
        "paid",
        "partially_refunded",
        "partially_refunded (reembolso) colocar na planilha",
    ],
    "ship_status": [
        "cancelled",
        "cancelled (erro de envio)",
        "delivered",
        "not_delivered",
        "pending",
        "ready_to_ship",
        "shipped",
    ],
    "ship_substatus": [
        "at_the_door rota de entrega",
        "bad_address end incorreto",
        "buffered ag lib etiqueta, com data programada",
        "claimed_me reclamaçao",
        "confiscated",
        "delayed atrasado",
        "dropped_off",
        "fraudulent",
        "in_hub",
        "in_hub centro distribuiçao",
        "in_packing_list",
        "in_packing_list (",
        "invoice_pending",
        "invoice_pending ag lib etiqueta",
        "lost",
        "lost perdido",
        "no_action_taken sem açao",
        "not_localized problema endereço",
        "not_picked_up_at_hub",
        "not_visited não entregue",
        "out_for_delivery",
        "out_for_delivery sai entrega",
        "picked_up",
        "printed",
        "ready_to_print etiqueta impressa",
        "receiver_absent destinataro ausente",
        "refused_delivery",
        "retained retido",
        "returned devoluçao",
        "returned_to_hub",
        "returned_to_hub devoluçao c vistoria",
        "returning_to_hub devoluçao c vistoria",
        "returning_to_sender",
        "returning_to_sender devoluçao",
        "soon_deliver enviado",
        "soon_to_be_returned devolvendo",
        "stale",
        "stale parado",
        "waiting_authority retido",
        "waiting_for_withdrawal ag retirada cliente",
    ],
    "cancel_group": [
        "buyer",
        "delivery",
        "fraud",
        "internal",
        "item",
        "mediations",
        "seller",
        "shipment",
    ],
    "return_status": [
        "cancelled",
        "delivered",
        "ready_to_ship",
        "shipped",
    ],
    "claim_stage": [
        "claim",
        "dispute",
        "none",
        "recontact",
    ],
    "claim_status": [
        "closed",
        "opened",
    ],
    "benefited": [
        "complainant",
        "complainant reembolsa cliente",
        "respondent",
        "respondent reembolsa vendedor",
    ],
}

# Tradução PT dos valores crus que a API do Meli devolve (tokens em inglês).
# Chaveado por campo → {token: rótulo}. `traduzir_valor` cai no token cru
# quando não há tradução (ex.: substatus novo que o Meli passe a emitir).
VALUE_LABELS_PT: dict[str, dict[str, str]] = {
    "order_status": {
        "paid": "Pago",
        "cancelled": "Cancelado",
        "confirmed": "Confirmado",
        "payment_required": "Aguardando pagamento",
        "payment_in_process": "Pagamento em processo",
        "partially_paid": "Parcialmente pago",
        "partially_refunded": "Reembolso parcial",
        "invalid": "Inválido",
    },
    "ship_status": {
        "pending": "Pendente",
        "handling": "Em preparação",
        "ready_to_ship": "Pronto p/ envio",
        "shipped": "Enviado",
        "delivered": "Entregue",
        "not_delivered": "Não entregue",
        "cancelled": "Cancelado",
        "to_be_agreed": "A combinar",
        "active": "Ativo",
    },
    "ship_substatus": {
        "ready_to_print": "Etiqueta pronta p/ imprimir",
        "printed": "Etiqueta impressa",
        "in_packing_list": "Na lista de coleta",
        "invoice_pending": "Aguardando NF",
        "picked_up": "Coletado",
        "in_hub": "No centro de distribuição",
        "dropped_off": "Entregue à agência",
        "first_mile": "Primeira milha",
        "buffered": "Programado",
        "out_for_delivery": "Saiu p/ entrega",
        "at_the_door": "Na porta / rota de entrega",
        "delivered": "Entregue",
        "receiver_absent": "Destinatário ausente",
        "not_visited": "Não visitado",
        "delayed": "Atrasado",
        "stale": "Parado",
        "lost": "Perdido",
        "bad_address": "Endereço incorreto",
        "not_localized": "Endereço não localizado",
        "refused_delivery": "Entrega recusada",
        "confiscated": "Confiscado",
        "fraudulent": "Fraude",
        "retained": "Retido",
        "waiting_authority": "Retido na alfândega",
        "waiting_for_withdrawal": "Aguardando retirada",
        "no_action_taken": "Sem ação",
        "not_picked_up_at_hub": "Não coletado no hub",
        "claimed_me": "Reclamação aberta",
        "returned": "Devolvido",
        "returned_to_hub": "Devolvido ao hub",
        "returning_to_hub": "Retornando ao hub",
        "returning_to_sender": "Retornando ao remetente",
        "soon_to_be_returned": "Em devolução",
        "soon_deliver": "A caminho",
        # Substatus próprios do Flex (doc ML "Estados e subestados Flex",
        # 02/10/2026) que ainda não tinham tradução: apareciam em inglês e
        # pintavam a linha de vermelho como chave sem regra. Os outros do
        # Flex (out_for_delivery, soon_deliver, receiver_absent, bad_address,
        # refused_delivery) já estavam aqui — não mudam, senão as chaves já
        # cadastradas na aba Status deixariam de casar.
        "buyer_rescheduled": "Comprador reagendou",
        "delivery_blocked": "Entregue longe do endereço (aguarda confirmação)",
        "waiting_for_confirmation": "Marcado entregue após o prazo (aguarda confirmação)",
    },
    "cancel_group": {
        "buyer": "Comprador",
        "seller": "Vendedor",
        "mediations": "Mediação",
        "delivery": "Entrega",
        "fraud": "Fraude",
        "internal": "Interno",
        "item": "Item",
        "shipment": "Envio",
        "respondent": "Vendedor",
        "complainant": "Comprador",
    },
    "return_status": {
        "pending": "Pendente",
        "ready_to_ship": "Pronto p/ envio",
        "shipped": "Enviado",
        "delivered": "Entregue",
        "cancelled": "Cancelado",
    },
    "claim_stage": {
        "claim": "Reclamação",
        "dispute": "Mediação",
        "recontact": "Recontato",
        "none": "Nenhum",
    },
    "claim_status": {
        "opened": "Aberta",
        "closed": "Fechada",
    },
    "benefited": {
        "complainant": "Comprador",
        "respondent": "Vendedor",
    },
}


def traduzir_valor(field: str, value: str | None) -> str:
    """Rótulo PT de um valor cru do Meli; cai no próprio token quando não há
    tradução cadastrada."""
    v = (value or "").strip()
    if not v:
        return ""
    return VALUE_LABELS_PT.get(field, {}).get(v, v)


def assinatura_pt(meli_status: dict[str, str] | None) -> str:
    """Assinatura em PT p/ exibir na coluna "Status Plataforma": os valores
    não-vazios dos 8 campos (na ORDEM fixa), traduzidos, juntados por " | "."""
    if not meli_status:
        return ""
    partes = [
        traduzir_valor(f, meli_status.get(f))
        for f in FIELD_ORDER
        if (meli_status.get(f) or "").strip()
    ]
    return " | ".join(p for p in partes if p)


# --- Shopee ---------------------------------------------------------------
# A assinatura da Shopee é o `order_status` do pedido (a API v2 já entrega isso
# em lote via get_order_status_map). É um vocabulário PRÓPRIO — nada a ver com
# os 8 campos do Meli — então a chave que o usuário cadastra na aba Status pra
# Shopee é só esse rótulo (ex. "Devolução solicitada"). Camadas futuras
# (rastreio/devolução detalhada) podem enriquecer, mas o order_status já casa a
# maioria dos casos de pós-venda (cancelamento, devolução, concluído).
SHOPEE_STATUS_LABELS_PT: dict[str, str] = {
    "UNPAID": "Não pago",
    "READY_TO_SHIP": "Pronto p/ envio",
    "PROCESSED": "Processado",
    "RETRY_SHIP": "Reenvio",
    "SHIPPED": "Enviado",
    "TO_CONFIRM_RECEIVE": "Aguardando confirmação",
    "IN_CANCEL": "Cancelamento em andamento",
    "CANCELLED": "Cancelado",
    "TO_RETURN": "Devolução solicitada",
    "COMPLETED": "Concluído",
    "INVOICE_PENDING": "Nota pendente",
}

# Rótulos de `Logistica.plataforma` que representam cada marketplace.
_ML_PLATAFORMAS = {"mercado livre", "mercadolivre", "ml"}
_SHOPEE_PLATAFORMAS = {"shopee"}
_TIKTOK_PLATAFORMAS = {"tiktok", "tik tok", "tiktok shop"}
_AMAZON_PLATAFORMAS = {"amazon"}
_TEMU_PLATAFORMAS = {"temu"}

# M-766 (11/12/2026): as 5 plataformas que a Logística lê (cada uma tem aba) e os
# apelidos com que cada uma aparece gravada em `logistica.plataforma`. O texto
# gravado NÃO muda ("Mercado Livre", "Shopee"...): o código é só a chave.
APELIDOS_POR_CODIGO: dict[str, frozenset[str]] = {
    "ml": frozenset(_ML_PLATAFORMAS),
    "shopee": frozenset(_SHOPEE_PLATAFORMAS),
    "amazon": frozenset(_AMAZON_PLATAFORMAS),
    "tiktok": frozenset(_TIKTOK_PLATAFORMAS),
    "temu": frozenset(_TEMU_PLATAFORMAS),
}


def _texto_plataforma(texto: object) -> str:
    """Minúsculo, sem acento e sem espaço sobrando ("  Mercado  Livre " → "mercado livre")."""
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.lower().split())


def codigo_da_plataforma(
    texto: object, plataformas: Iterable[tuple[str, str]] = ()
) -> str | None:
    """O código (ml, shopee, amazon, tiktok, temu ou outro do cadastro) do texto de
    plataforma gravado; None quando não reconhece. Reconhece o código, os apelidos
    de hoje (APELIDOS_POR_CODIGO, inclusive "mercadolivre") e o Nome do cadastro,
    sem diferenciar maiúscula, acento ou espaço sobrando. `plataformas` são os
    pares (código, nome) do cadastro (Cadastros › Contas › Plataforma), lidos
    UMA vez por quem chama."""
    t = _texto_plataforma(texto)
    if not t:
        return None
    cadastro = [(str(c or "").strip().lower(), str(n or "")) for c, n in plataformas]
    codigos = {c for c, _ in cadastro if c} | set(APELIDOS_POR_CODIGO)
    if t in codigos:
        return t
    for codigo, apelidos in APELIDOS_POR_CODIGO.items():
        if t in apelidos:
            return codigo
    for codigo, nome in cadastro:
        if codigo and _texto_plataforma(nome) == t:
            return codigo
    return None


def textos_da_plataforma(codigo: str, plataformas: Iterable[tuple[str, str]] = ()) -> set[str]:
    """Os textos (minúsculos) com que a plataforma pode estar gravada em
    `logistica.plataforma`: o código, os apelidos e o Nome do cadastro. É o que o
    filtro da aba compara com lower(trim(plataforma))."""
    codigo = (codigo or "").strip().lower()
    textos = {codigo, *APELIDOS_POR_CODIGO.get(codigo, ())}
    for c, nome in plataformas:
        if str(c or "").strip().lower() == codigo and str(nome or "").strip():
            textos.add(str(nome).strip().lower())
    return {t for t in textos if t}


# --- Temu -----------------------------------------------------------------
# Piloto da Barbosa (26/11/2026, Open API do app "Stock Sync Hub"): o
# `logistica_temu` grava no `meli_status`
#   - `order_status`: o `parentOrderStatus` do pedido (bg.order.detail.v2.get)
#     traduzido pra palavra (TEMU_ORDER_STATUS);
#   - `logistics_status`: o `logisticsStatus` do ÚLTIMO evento do rastreio
#     (temu.track.trackinginfo.get), normalizado pra MAIÚSCULAS_COM_TRAÇO.
# A assinatura junta os dois ("Enviado | Em trânsito") — é o texto que se
# cadastra na aba Status. Caso de pós-venda (devolução/só reembolso) entra na
# etapa das Devoluções.
TEMU_ORDER_STATUS: dict[int, str] = {
    1: "PENDING",
    2: "UN_SHIPPING",
    3: "CANCELED",
    4: "SHIPPED",
    5: "RECEIPTED",
    41: "PARTIALLY_SHIPPED",
    51: "PARTIALLY_RECEIPTED",
}
TEMU_ORDER_LABELS_PT: dict[str, str] = {
    "PENDING": "Pendente",
    "UN_SHIPPING": "Aguardando envio",
    "CANCELED": "Cancelado",
    "SHIPPED": "Enviado",
    "RECEIPTED": "Entregue",
    "PARTIALLY_SHIPPED": "Enviado em parte",
    "PARTIALLY_RECEIPTED": "Entregue em parte",
}
# `logisticsStatus` do rastreio da Temu (vistos na sonda de 26/11: os três
# primeiros; os demais são o vocabulário padrão de rastreio). Status que não
# está aqui aparece como veio — nunca some da assinatura.
TEMU_LOGISTICS_LABELS_PT: dict[str, str] = {
    "LAST_MILE_CARRIER_PICKED_UP": "Coletado",
    "IN_TRANSIT": "Em trânsito",
    "ARRIVED_AT_POST_OFFICE": "Chegou ao ponto de entrega",
    "OUT_FOR_DELIVERY": "Saiu para entrega",
    "AVAILABLE_FOR_PICKUP": "Aguardando retirada",
    "DELIVERED": "Entregue",
    "DELIVERY_FAILED": "Falha na entrega",
    "FAILED_ATTEMPT": "Falha na entrega",
    "EXCEPTION": "Problema no envio",
    "RETURNING": "Voltando ao vendedor",
    "RETURN_TO_SENDER": "Voltando ao vendedor",
    "RETURNED": "Devolvido ao vendedor",
    "RETURNED_TO_SENDER": "Devolvido ao vendedor",
    "LOST": "Extraviado",
}
_TEMU_LOGISTICS_ENTREGUE = frozenset({"DELIVERED"})
_TEMU_LOGISTICS_FALHOU = frozenset(
    {
        "DELIVERY_FAILED", "FAILED_ATTEMPT", "EXCEPTION", "RETURNING", "RETURN_TO_SENDER",
        "RETURNED", "RETURNED_TO_SENDER", "LOST",
    }
)
# Status do rastreio que PROVAM que a transportadora já pegou o pacote. Lista
# POSITIVA de propósito (revisão de 26/11, a lição dos 335 falsos "enviado" do
# ML — `_ML_CONFIRMED_SHIPPED_SUBSTATUS`): status desconhecido ("Shipping label
# created", "Awaiting pickup"…) NÃO conta como saída.
TEMU_LOGISTICS_COLETADO = frozenset(
    {
        "LAST_MILE_CARRIER_PICKED_UP", "IN_TRANSIT", "ARRIVED_AT_POST_OFFICE",
        "OUT_FOR_DELIVERY", "AVAILABLE_FOR_PICKUP", "DELIVERED",
    }
    | _TEMU_LOGISTICS_FALHOU
)
# Ordem de avanço do pacote, pra escolher o pacote MENOS adiantado de um pedido
# com vários (o status da linha é o dele). Falha vem antes de tudo: é o que
# precisa de gente.
TEMU_LOGISTICS_ORDEM: dict[str, int] = {
    **dict.fromkeys(_TEMU_LOGISTICS_FALHOU, -1),
    "LAST_MILE_CARRIER_PICKED_UP": 1,
    "IN_TRANSIT": 2,
    "ARRIVED_AT_POST_OFFICE": 3,
    "OUT_FOR_DELIVERY": 4,
    "AVAILABLE_FOR_PICKUP": 4,
    "DELIVERED": 9,
}


def temu_status_logistico(texto: str | None) -> str:
    """"Last Mile Carrier Picked up" → "LAST_MILE_CARRIER_PICKED_UP"."""
    return "_".join((texto or "").replace("-", " ").upper().split())


def temu_saiu(status: dict[str, str] | None) -> bool:
    """A transportadora já pegou o pacote? Um status do rastreio que prova a
    coleta (TEMU_LOGISTICS_COLETADO), ou o pedido já entregue."""
    m = status or {}
    log = str(m.get("logistics_status") or "").strip().upper()
    if log in TEMU_LOGISTICS_COLETADO:
        return True
    return str(m.get("order_status") or "").strip().upper() in {"RECEIPTED", "PARTIALLY_RECEIPTED"}


# Caso de pós-venda da Temu (26/11/2026), gravado pelo `logistica_temu` a partir
# da lista + detalhe do pós-venda. Tipo: REFUND (reembolso sem devolução — o
# cliente fica com o produto: painel Fraude), RETURN_AND_REFUND (vem pacote),
# PRICE_ADJUST (ajuste de preço: reembolso parcial quando o preço cai — NÃO é
# devolução), TEMU_TIPO_n (código que ainda não vimos). `return_pending` = a
# Temu espera uma ação da loja (pode recusar dentro do prazo).
TEMU_RETURN_TYPE_LABELS_PT: dict[str, str] = {
    "REFUND": "Reembolso sem devolução (produto fica com o cliente)",
    "RETURN_AND_REFUND": "Devolução + reembolso",
    "PRICE_ADJUST": "Ajuste de preço (reembolso parcial)",
}
# Situação do caso (o código da Temu não é documentado; 5 = reembolsado, visto
# no 306833). Código desconhecido aparece como veio ("TEMU_7").
TEMU_RETURN_STATUS_LABELS_PT: dict[str, str] = {
    "TEMU_5": "Reembolsado",
}


def caso_temu(status: dict[str, str] | None) -> str:
    """3ª parte da assinatura da Temu — o texto que se cadastra na aba Status:
    "Reembolso solicitado" / "Reembolso sem devolução" (só reembolso, a loja
    ainda pode agir / já pago), "Devolução solicitada" / "Devolução",
    "Ajuste de preço" ou "Pós-venda <código>"."""
    m = status or {}
    tipo = str(m.get("return_type") or "").strip().upper()
    if not tipo:
        return ""
    pendente = bool(str(m.get("return_pending") or "").strip())
    if tipo == "PRICE_ADJUST":
        return "Ajuste de preço"
    if tipo == "REFUND":
        return "Reembolso solicitado" if pendente else "Reembolso sem devolução"
    if tipo == "RETURN_AND_REFUND":
        return "Devolução solicitada" if pendente else "Devolução"
    return f"Pós-venda {tipo}"


def assinatura_temu(status: dict[str, str] | None) -> str:
    """Assinatura em PT da Temu = status do pedido + status do envio (último
    evento do rastreio), juntados por " | " (omite os ausentes).

    Com caso de pós-venda de reembolso/devolução, a assinatura vira SÓ o caso
    ("Reembolso sem devolução", "Reembolso solicitado", "Devolução solicitada",
    "Devolução"), como no TikTok: uma regra só na aba Status manda pras
    Devoluções, qualquer que seja o status do pedido/envio. Ajuste de preço não
    mexe na assinatura (não é devolução)."""
    m = status or {}
    caso = caso_temu(m)
    if caso and caso != "Ajuste de preço":
        return caso
    partes = [
        _amz_label(TEMU_ORDER_LABELS_PT, m.get("order_status")),
        _amz_label(TEMU_LOGISTICS_LABELS_PT, m.get("logistics_status")),
    ]
    return " | ".join(p for p in partes if p)



# Situações da returns API em que o caso de devolução está ENCERRADO (desistido
# ou fechado). Qualquer outra (REQUESTED/PROCESSING/ACCEPTED/JUDGING/
# REFUND_PAID/SELLER_DISPUTE) conta como devolução VIVA.
_SHOPEE_RETURN_ENCERRADO = {"CANCELLED", "CLOSED"}


def shopee_volta_manda_na_localizacao(meli_status: dict[str, str] | None) -> bool:
    """Linha Shopee cuja Localização descreve o pacote de VOLTA, não a ida:
    devolução viva com a ida já ENTREGUE ao comprador — a ida não tem mais o
    que contar e a volta (devolucao_rastreio_sync) escreve ali. É a Localização
    que as regras "Localização contém" da aba Status leem (Vinicius 20/10,
    293379: "as regras eu crio pela localização — se não aparecer preso, não
    consigo criar regra"). Ida que FALHOU fica de fora: aí o pacote volta pelo
    próprio rastreio da ida, que o enrich segue lendo."""
    m = meli_status or {}
    ret = (m.get("return_status") or "").strip().upper()
    ida = (m.get("logistics_status") or "").strip().upper()
    return bool(ret) and ret not in _SHOPEE_RETURN_ENCERRADO and ida == "LOGISTICS_DELIVERY_DONE"


def assinatura_shopee(status: dict[str, str] | None) -> str:
    """Assinatura em PT da Shopee = o `order_status` traduzido. Vazio se não
    houver status.

    Exceção: devolução aberta DEPOIS da entrega não aparece no order_status —
    o pedido segue COMPLETED enquanto a returns API mostra o caso vivo (real:
    pedido 290580, 27/08). O sweep de pós-venda grava esse sinal em
    `return_status`; havendo um vivo, a assinatura vira "Devolução solicitada"
    pra regra da aba Status disparar igual ao TO_RETURN clássico."""
    ret = ((status or {}).get("return_status") or "").strip().upper()
    if ret and ret not in _SHOPEE_RETURN_ENCERRADO:
        return SHOPEE_STATUS_LABELS_PT["TO_RETURN"]
    v = ((status or {}).get("order_status") or "").strip().upper()
    if not v:
        return ""
    return SHOPEE_STATUS_LABELS_PT.get(v, v.replace("_", " ").title())


# --- TikTok ---------------------------------------------------------------
# A assinatura do TikTok é o `status` do pedido (Order API 202309): um único
# campo com vocabulário PRÓPRIO. O rastreio físico vem dos eventos de tracking
# (descrição em inglês, traduzida por `tiktok_localizacao_pt`) e alimenta a
# localização — não entra na assinatura.
TIKTOK_STATUS_LABELS_PT: dict[str, str] = {
    "UNPAID": "Não pago",
    "ON_HOLD": "Em espera",
    "AWAITING_SHIPMENT": "Aguardando envio",
    "AWAITING_COLLECTION": "Aguardando coleta",
    "PARTIALLY_SHIPPING": "Envio parcial",
    "IN_TRANSIT": "Em trânsito",
    "DELIVERED": "Entregue",
    "COMPLETED": "Concluído",
    "CANCELLED": "Cancelado",
}

# Localização das linhas TikTok = `description` do último evento de tracking
# (Fulfillment API 202309). A API só fala inglês — testado com locale e
# Accept-Language, não existe versão em PT — e o painel mostrava "Package has
# been delivered!" pra 95% das linhas. Vinicius, 21/09/2026: sempre em
# português. Levantamento em produção (2000 linhas, 30 textos distintos): os
# textos são frases fixas com cidade/destino variáveis, então a tradução é por
# regex; os específicos vêm ANTES dos genéricos (fullmatch sobre o texto com
# espaços colapsados e sem pontuação final). Vocabulário alinhado ao da Shopee
# (`SHOPEE_LOG_LABELS_PT`): "Entregue", "Falha na entrega", "Falha na coleta".
# `{cidade}`/`{destino}` saem como a TikTok escreveu; `{motivo}` fica em inglês
# (só cai aí um motivo de falha que ainda não vimos).
_CARRIER = r"carrier['’]s facility"
_HUB = r"shipping partner['’]s facility"
TIKTOK_TRACKING_PT: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(padrao, re.IGNORECASE), pt)
    for padrao, pt in (
        (r"order placed", "Pedido realizado"),
        (r"order packed and ready for pickup", "Embalado, aguardando coleta"),
        (
            rf"order packed and ready for dropoff at {_CARRIER}",
            "Embalado, aguardando postagem",
        ),
        (r"package dropped off with carrier", "Postado na transportadora"),
        (r"package dropped off at (?P<cidade>.+)", "Postado em {cidade}"),
        (r"package picked up and currently at (?P<cidade>.+)", "Coletado em {cidade}"),
        (rf"arrived at the {_CARRIER}", "Chegou na transportadora"),
        (rf"arrived at the (?P<cidade>.+) {_CARRIER}", "Chegou na transportadora em {cidade}"),
        (rf"departed the {_CARRIER}", "Saiu da transportadora"),
        (
            rf"departed the (?P<cidade>.+) {_CARRIER} and in transit to (?P<destino>.+)",
            "Saiu de {cidade}, a caminho de {destino}",
        ),
        (rf"departed the (?P<cidade>.+) {_CARRIER}", "Saiu da transportadora em {cidade}"),
        (rf"arrived at the (?P<cidade>.+) {_HUB}", "Chegou no hub de {cidade}"),
        (
            rf"departed the (?P<cidade>.+) {_HUB} and in transit to (?P<destino>.+)",
            "Saiu do hub de {cidade}, a caminho de {destino}",
        ),
        (rf"departed the (?P<cidade>.+) {_HUB}", "Saiu do hub de {cidade}"),
        (rf"processed at the {_CARRIER}", "Processado na transportadora"),
        (
            r"arrived at the (?P<cidade>.+) destination facility",
            "Chegou na base de entrega de {cidade}",
        ),
        (
            r"departed the (?P<cidade>.+) destination facility and in transit to (?P<destino>.+)",
            "Saiu da base de entrega de {cidade}, a caminho de {destino}",
        ),
        (r"out for delivery", "Saiu para entrega"),
        (r"out for redelivery", "Saiu para nova tentativa de entrega"),
        (r"out for final redelivery", "Saiu para última tentativa de entrega"),
        (r"package has been delivered", "Entregue"),
        (r"your package has been delayed while in transit.*", "Atrasado em trânsito"),
        (
            r"package was unable to be delivered due to unavailable recipient\."
            r" delivery will be rescheduled.*",
            "Falha na entrega: destinatário ausente — nova tentativa",
        ),
        (
            r"package was unable to be delivered due to it has an invalid shipping address\."
            r" delivery will be rescheduled.*",
            "Falha na entrega: endereço inválido — nova tentativa",
        ),
        (
            r"package was unable to be delivered due to (?P<motivo>.+?)\."
            r" delivery will be rescheduled.*",
            "Falha na entrega: {motivo} — nova tentativa",
        ),
        # action 60101: a mesma frase SEM a cauda de reagendamento.
        (
            r"package was unable to be delivered due to unavailable recipient",
            "Falha na entrega: destinatário ausente",
        ),
        (
            r"package was unable to be delivered due to (?P<motivo>[^.]+)",
            "Falha na entrega: {motivo}",
        ),
        (
            r"package was unable to be delivered\. delivery will be rescheduled.*",
            "Falha na entrega — nova tentativa",
        ),
        (
            r"package was unable to be delivered and is being returned to (?:the )?sender.*",
            "Falha na entrega — retornando ao remetente",
        ),
        (r"package was unable to be delivered", "Falha na entrega"),
        (
            r"package was unable to be picked up\. a redelivery will be scheduled.*",
            "Falha na coleta — será reagendada",
        ),
        (
            r"package was unable (?:to )?be picked up because it is still being prepared.*",
            "Falha na coleta: pacote ainda em preparação",
        ),
        (r"package lost in transit", "Extraviado em trânsito"),
        (r"package damaged in transit", "Danificado em trânsito"),
        # action 80101 (23/10/2026, pedido 299162): o pacote voltou pra nós.
        # "Devolvido" é prefixo de problema em `detectar_divergencia_tiktok`.
        (
            r"package was returned to the sender by the shipping carrier at (?P<cidade>.+)",
            "Devolvido ao remetente em {cidade}",
        ),
        (r"package was returned to the sender.*", "Devolvido ao remetente"),
    )
)
# Fallback quando o texto não casa com nada acima: o rótulo GENÉRICO da
# família do `action_code`. O código NÃO é unívoco (20101 sai como "ready for
# pickup" e como "ready for dropoff"; 31301 com e sem cidade), por isso é só
# rede de segurança, sem a parte variável.
TIKTOK_ACTION_CODE_PT: dict[int, str] = {
    10101: "Pedido realizado",
    20101: "Embalado, aguardando coleta",
    20201: "Embalado, aguardando coleta",
    20301: "Falha na coleta",
    40801: "Falha na coleta",
    30901: "Coletado",
    36201: "Postado",
    31001: "Chegou no hub",
    32601: "Chegou no hub",
    31101: "Saiu do hub",
    32401: "Saiu do hub",
    31301: "Chegou na transportadora",
    39901: "Chegou na transportadora",
    31401: "Saiu da transportadora",
    3010001: "Saiu da transportadora",
    32701: "Processado na transportadora",
    32101: "Atrasado em trânsito",
    40101: "Chegou na base de entrega",
    40201: "Saiu da base de entrega",
    40501: "Saiu para entrega",
    41001: "Saiu para nova tentativa de entrega",
    41101: "Saiu para nova tentativa de entrega",
    40601: "Falha na entrega",
    60101: "Falha na entrega",
    50101: "Entregue",
    50102: "Entregue",
    80101: "Devolvido ao remetente",
    90101: "Danificado em trânsito",
    100101: "Extraviado em trânsito",
}


def _normaliza_tracking(description: str) -> str:
    """Espaços colapsados (a TikTok manda ".  Delivery" com dois espaços) e sem
    pontuação final — o que os regex de `TIKTOK_TRACKING_PT` esperam."""
    return re.sub(r"[\s.!]+$", "", re.sub(r"\s+", " ", description)).strip()


def tiktok_localizacao_pt(description: str | None, action_code: int | None = None) -> str | None:
    """Texto em PT pra coluna Localização a partir do evento de tracking do
    TikTok. Ordem: regex de `TIKTOK_TRACKING_PT` (com cidade/destino) → rótulo
    da família do `action_code` → o próprio texto (strip), com aviso no log
    pra entrar na tabela. Sem texto: rótulo do código se houver, senão None."""
    texto = (description or "").strip()
    generico = TIKTOK_ACTION_CODE_PT.get(action_code) if action_code is not None else None
    if not texto:
        return generico
    norm = _normaliza_tracking(texto)
    for padrao, pt in TIKTOK_TRACKING_PT:
        m = padrao.fullmatch(norm)
        if m:
            return pt.format_map({k: (v or "").strip() for k, v in m.groupdict().items()})
    logger.warning(
        "tiktok_localizacao_sem_traducao",
        action_code=action_code, description=texto[:200], fallback=generico,
    )
    return generico or texto


# Situações da returns API do TikTok em que o caso de devolução está ENCERRADO
# (desistido ou recusado). Qualquer outra (REQUEST_PENDING, AWAITING_BUYER_SHIP,
# BUYER_SHIPPED_ITEM, ..._COMPLETE, ...) conta como devolução VIVA. As duas
# grafias de REJECT por segurança (a doc da TikTok oscila).
_TIKTOK_RETURN_ENCERRADO = {
    "RETURN_OR_REFUND_REQUEST_CANCEL",
    "RETURN_OR_REFUND_REQUEST_REJECT",
    "REFUND_OR_RETURN_REQUEST_REJECT",
}
# Caso que TERMINOU com o dinheiro devolvido ao cliente (a TikTok usa as duas
# grafias). Com devolução, significa que o pacote voltou e foi aceito; só
# reembolso, que o cliente ficou com o produto E com o dinheiro.
_TIKTOK_RETURN_CONCLUIDO = {
    "RETURN_OR_REFUND_REQUEST_SUCCESS",
    "RETURN_OR_REFUND_REQUEST_COMPLETE",
}
# `return_type` do returns/search: o que o cliente PEDIU. O vocabulário de
# `return_status` é o mesmo pros três, então sem o tipo "reembolso sem
# devolver" parecia devolução (real: 294865, 10/09 — o cliente cancelou a
# devolução e um minuto depois abriu SÓ reembolso alegando pacote incompleto;
# o painel mostrou "Devolução solicitada", o Bling foi pra Aguardando
# Devolução, ninguém respondeu no TikTok e em 5 dias a plataforma aprovou por
# prazo: R$ 744 devolvidos, produto com o cliente).
TIKTOK_RETURN_TYPE_LABELS_PT: dict[str, str] = {
    "RETURN_AND_REFUND": "Devolução + reembolso",
    "REFUND": "Só reembolso (produto fica com o cliente)",
    "REPLACEMENT": "Troca",
}
_TIKTOK_TIPO_SO_REEMBOLSO = "REFUND"


def _tiktok_so_reembolso(status: dict[str, str] | None) -> bool:
    """True quando o caso vivo do TikTok é SÓ reembolso — não vem pacote."""
    tipo = ((status or {}).get("return_type") or "").strip().upper()
    return tipo == _TIKTOK_TIPO_SO_REEMBOLSO


def assinatura_tiktok(status: dict[str, str] | None) -> str:
    """Assinatura em PT do TikTok = o `order_status` traduzido. Vazio se não
    houver status.

    Exceção: o vocabulário de order_status do TikTok NEM TEM devolução — o
    pedido segue DELIVERED/COMPLETED enquanto a returns API mostra o caso vivo
    (real: 585411441781475242 e cia., 28/08). O sweep de pós-venda grava esse
    sinal em `return_status` (+ `return_type`); havendo um vivo, a assinatura
    vira uma das quatro chaves abaixo, pra regra da aba Status disparar:

      - "Devolução solicitada"        devolução em andamento (pacote vai voltar)
      - "Devolução concluída"         pacote voltou, reembolso pago
      - "Reembolso solicitado"        SÓ reembolso, esperando a loja responder
      - "Reembolso pago sem devolução" SÓ reembolso, pago — produto ficou com
                                       o cliente

    "Devolução solicitada" é o mesmo rótulo da Shopee. As chaves são o texto
    que se cadastra na aba Status — sem data/valor, senão a regra não casa."""
    ret = ((status or {}).get("return_status") or "").strip().upper()
    if ret and ret not in _TIKTOK_RETURN_ENCERRADO:
        so_reembolso = _tiktok_so_reembolso(status)
        if ret in _TIKTOK_RETURN_CONCLUIDO:
            return "Reembolso pago sem devolução" if so_reembolso else "Devolução concluída"
        return "Reembolso solicitado" if so_reembolso else "Devolução solicitada"
    v = ((status or {}).get("order_status") or "").strip().upper()
    if not v:
        return ""
    return TIKTOK_STATUS_LABELS_PT.get(v, v.replace("_", " ").title())


# --- Devolução (Shopee/TikTok) em PT, pra aba Acompanhamento -----------------
# Eduardo 03/09: "tem mais um monte de pedido entregue e só vem em
# acompanhamentos" — a coluna "Última localização" mostrava a ENTREGA original
# ("Pedido entregue") enquanto a devolução, aberta depois, seguia viva. Aqui o
# status da devolução vira texto de gente, e a aba o mostra no lugar da entrega
# quando o caso está vivo (a entrega vai pro tooltip).
_SHOPEE_RETURN_LABELS_PT = {
    "REQUESTED": "Devolução solicitada pelo cliente — aguardando análise",
    "PROCESSING": "Devolução em processamento (Shopee)",
    "JUDGING": "Devolução em análise pela Shopee",
    "ACCEPTED": "Devolução aceita",
    "SELLER_DISPUTE": "Devolução contestada pelo vendedor",
    "REFUND_PAID": "Reembolso pago pela Shopee",
    # Status SINTÉTICO (logistica_shopee.STATUS_RTS): a entrega falhou, não há
    # caso de devolução na Shopee e o pacote volta pro vendedor pelo rastreio
    # da ida (SPX). O evento da SPX vai ao lado ("· Pedido devolvido").
    "RTS": "Entrega falhou — pacote de volta pela Shopee Xpress",
}
# Shopee SÓ REEMBOLSO (`return_type` REFUND: `needs_logistics` false): a Shopee
# chama tudo de "return", mas aqui não vem pacote nenhum — o produto fica com o
# cliente. Vinicius, 16/11/2026: "fica assim devolução solicitada pelo cliente…
# vai ter devolução ou não?".
_SHOPEE_REEMBOLSO_LABELS_PT = {
    "REQUESTED": "Só reembolso (sem devolução) — responder na Shopee",
    "PROCESSING": "Só reembolso (sem devolução) — em processamento",
    "JUDGING": "Só reembolso (sem devolução) — em análise pela Shopee",
    "ACCEPTED": "Só reembolso aceito — o produto fica com o cliente",
    "SELLER_DISPUTE": "Só reembolso contestado pela loja",
    "REFUND_PAID": "Só reembolso pago — o produto fica com o cliente",
}
_TIKTOK_RETURN_LABELS_PT = {
    "RETURN_OR_REFUND_REQUEST_PENDING": "Devolução solicitada — aguardando resposta",
    "AWAITING_BUYER_SHIP": "Devolução aprovada — aguardando o cliente enviar",
    "BUYER_SHIPPED_ITEM": "Cliente enviou o item de volta",
    "AWAITING_BUYER_RESPONSE": "Devolução — aguardando resposta do cliente",
    "REJECT_RECEIVE_PACKAGE": "Loja recusou o pacote recebido — em análise",
    "RETURN_OR_REFUND_REQUEST_SUCCESS": "Devolução concluída (TikTok)",
    "RETURN_OR_REFUND_REQUEST_COMPLETE": "Devolução concluída (TikTok)",
}
# Mesmo caso, quando é SÓ reembolso (não vem pacote): o que a loja tem a fazer
# é responder dentro do prazo do TikTok — senão a plataforma aprova sozinha.
_TIKTOK_REEMBOLSO_LABELS_PT = {
    "RETURN_OR_REFUND_REQUEST_PENDING": "Reembolso solicitado — responder no TikTok",
    "AWAITING_BUYER_RESPONSE": "Reembolso — aguardando resposta do cliente",
    "RETURN_OR_REFUND_REQUEST_SUCCESS": "Reembolso pago sem devolução (TikTok)",
    "RETURN_OR_REFUND_REQUEST_COMPLETE": "Reembolso pago sem devolução (TikTok)",
}
# O que a plataforma espera da LOJA num caso vivo (TikTok
# `seller_next_action_response.action`), em texto de gente. Vai na coluna
# "Prazo p/ responder" da aba Acompanhamento e no aviso Threema. Ação sem
# tradução aparece crua (nunca esconde um prazo).
TIKTOK_ACAO_LABELS_PT: dict[str, str] = {
    "SELLER_RESPOND_RECEIVE_PACKAGE": "Confirmar ou recusar o pacote recebido no TikTok",
    "SELLER_RESPOND_REFUND": "Responder ao pedido de reembolso no TikTok",
    "SELLER_RESPOND_RETURN": "Responder à solicitação de devolução no TikTok",
    "SELLER_RESPOND_REPLACEMENT": "Responder ao pedido de troca no TikTok",
    "SELLER_RESPOND_CANCEL": "Responder ao pedido de cancelamento no TikTok",
}


# Idem pra Shopee — chaves sintéticas de `logistica_shopee._acao_pendente_shopee`
# (a Shopee não nomeia ações; cada prazo mora num campo do detalhe).
SHOPEE_ACAO_LABELS_PT: dict[str, str] = {
    "SHOPEE_RESPONDER_SOLICITACAO": "Responder à solicitação de devolução na Shopee",
    "SHOPEE_ENVIAR_EVIDENCIAS": "Enviar as evidências pedidas pela Shopee",
    "SHOPEE_RESPONDER_PROPOSTA": "Responder à proposta do cliente na Shopee",
    "SHOPEE_CONFERIR_PACOTE": "Conferir o pacote recebido e responder na Shopee",
    "SHOPEE_PEDIR_COMPENSACAO": "Solicitar a compensação na Shopee",
}


# Idem pro Mercado Livre — "ML_<ACTION>" das `available_actions` do vendedor
# no claim, mais a janela de revisão calculada (`logistica_meli._acao_pendente_ml`).
ML_ACAO_LABELS_PT: dict[str, str] = {
    "ML_REVISAR_DEVOLUCAO": (
        "Revisar a devolução recebida no Mercado Livre e reportar se veio errado "
        "(prazo calculado: entrega + 3 dias)"
    ),
    "ML_SEND_MESSAGE_TO_COMPLAINANT": "Responder ao comprador na reclamação do Mercado Livre",
    "ML_SEND_MESSAGE_TO_MEDIATOR": "Responder ao mediador do Mercado Livre",
    "ML_REFUND": "Decidir o reembolso na reclamação do Mercado Livre",
    "ML_ALLOW_RETURN": "Aceitar a devolução no Mercado Livre",
    "ML_ALLOW_PARTIAL_REFUND": "Responder à proposta de reembolso parcial no Mercado Livre",
    "ML_OPEN_DISPUTE": "Abrir mediação no Mercado Livre",
    "ML_SEND_ATTACHMENTS": "Enviar os anexos pedidos na reclamação do Mercado Livre",
    "ML_ADD_SHIPPING_EVIDENCE": "Enviar a comprovação de envio no Mercado Livre",
}


def acao_plataforma_pt(fonte: str | None, acao: str | None) -> str | None:
    """Texto em PT da ação pendente da loja; None sem ação. `fonte` é a do
    ReturnInfo ("tiktok" | "shopee" | "ml") ou o rótulo da plataforma."""
    a = (acao or "").strip().upper()
    if not a:
        return None
    f = (fonte or "").strip().lower()
    if f == "tiktok" or f in _TIKTOK_PLATAFORMAS:
        return TIKTOK_ACAO_LABELS_PT.get(a, f"Ação pendente: {a}")
    if f == "shopee" or f in _SHOPEE_PLATAFORMAS:
        return SHOPEE_ACAO_LABELS_PT.get(a, f"Ação pendente: {a}")
    if f == "ml" or f in _ML_PLATAFORMAS:
        return ML_ACAO_LABELS_PT.get(a, f"Ação pendente: {a}")
    return f"Ação pendente: {a}"


# Balãozinho da coluna "Status Plataforma" (detalhe_para): o status CRU do caso
# em PT, neutro quanto ao tipo — o tipo vai na linha ao lado ("Tipo do caso").
TIKTOK_RETURN_STATUS_LABELS_PT: dict[str, str] = {
    "RETURN_OR_REFUND_REQUEST_PENDING": "Aberto — aguardando resposta da loja",
    "AWAITING_BUYER_RESPONSE": "Aguardando resposta do cliente",
    "AWAITING_BUYER_SHIP": "Aprovado — aguardando o cliente enviar",
    "BUYER_SHIPPED_ITEM": "Cliente enviou o item de volta",
    "REJECT_RECEIVE_PACKAGE": "Loja recusou o pacote recebido",
    "RETURN_OR_REFUND_REQUEST_SUCCESS": "Concluído — reembolso pago",
    "RETURN_OR_REFUND_REQUEST_COMPLETE": "Concluído — reembolso pago",
    "RETURN_OR_REFUND_REQUEST_CANCEL": "Cancelado pelo cliente",
    "RETURN_OR_REFUND_REQUEST_REJECT": "Recusado pela loja",
    "REFUND_OR_RETURN_REQUEST_REJECT": "Recusado pela loja",
}
# ML: `return_status` = status do ENVIO da devolução (shipment do return do
# claim — logistica_meli.returns_por_pedido / build_enrichment).
_ML_RETURN_LABELS_PT = {
    "PENDING": "Devolução pendente (Mercado Livre)",
    "READY_TO_SHIP": "Devolução aprovada — aguardando o cliente postar",
    "HANDLING": "Devolução em preparação (Mercado Livre)",
    "SHIPPED": "Devolução a caminho (Mercado Envios)",
    "DELIVERED": "Devolução entregue ao vendedor",
    "NOT_DELIVERED": "Devolução não entregue — verificar com o Mercado Livre",
}
# Mesmos status quando a perna atual vai pro GALPÃO do ML (revisão): o pacote
# a caminho/entregue ali ainda não é o pacote na loja.
_ML_RETURN_LABELS_GALPAO_PT = {
    "SHIPPED": "Devolução a caminho do galpão do ML (revisão)",
    "DELIVERED": "Devolução no galpão do ML — em revisão, ainda não chegou na loja",
}
_ML_RETURN_ENCERRADO = {"CANCELLED", "CANCELED", "CLOSED", "EXPIRED", "REJECTED"}

# `return_status` que significa "esse caso de devolução NÃO precisa mais de
# ninguém" em QUALQUER plataforma (união dos três vocabulários; no TikTok o
# concluído-com-reembolso também terminou). Quem só tem a linha e não quer
# saber a plataforma — a faxina da Logística, que segura Entregue velho com
# devolução viva — testa contra isto. Vazio = sem caso conhecido.
RETURN_ENCERRADO = frozenset(
    _SHOPEE_RETURN_ENCERRADO
    | _TIKTOK_RETURN_ENCERRADO
    | _TIKTOK_RETURN_CONCLUIDO
    | _ML_RETURN_ENCERRADO
)


# Substatus do ML em que o pacote está VOLTANDO pro vendedor. Enquanto o envio
# estiver aqui a linha não pode "descansar": a regra da aba Status já levou o
# pedido pra "Aguardando Devolução" e o painel a esconde como resolvida, mas o
# ML ainda vai mudar pra `returned` (chegou) — e é essa data que a tela
# Devoluções ("lançar") precisa. Caso real: 290327 parado em "Devolvido ao hub"
# de 16/08 enquanto o ML mostrava "Devolvido no dia 9 de setembro" (Eduardo, 09/09).
RETORNO_EM_TRANSITO = frozenset(
    {"returned_to_hub", "returning_to_hub", "returning_to_sender", "soon_to_be_returned"}
)


def retorno_em_transito(plataforma: str | None, status: dict[str, str] | None) -> bool:
    """True quando é linha do ML e o envio está voltando (ainda não `returned`)."""
    p = (plataforma or "").strip().lower()
    if p not in _ML_PLATAFORMAS:
        return False
    sub = str((status or {}).get("ship_substatus") or "").strip().lower()
    return sub in RETORNO_EM_TRANSITO


# Sinais de que o pacote JÁ CHEGOU de volta no vendedor (Eduardo 10/09: o
# 290327 voltou dia 09/09 e a aba continuava contando "25d" como se estivesse
# na rua). Dois caminhos, porque a devolução do ML tem dois formatos: o envio
# ORIGINAL que volta (`ship_substatus = returned`, caso do 290327) e o envio da
# DEVOLUÇÃO do claim (`return_status = DELIVERED`). Shopee e TikTok ficam DE
# FORA de propósito: o vocabulário deles fala do CASO, não do pacote — melhor a
# coluna vazia que uma data inventada. No TikTok, caso concluído quer dizer
# reembolso pago, e a plataforma paga sozinha com o pacote na rua (301193,
# 05/11: tela "Reembolso concluído" + logística "Em trânsito"; 300899, Correios
# "Objeto em transferência"). A chegada deles vem de `pacote_entregue_em`.
_SHIP_SUBSTATUS_CHEGOU = frozenset({"returned"})
_RETURN_STATUS_CHEGOU: dict[str, frozenset[str]] = {
    "ml": frozenset({"DELIVERED"}),
    "amazon": frozenset({"DELIVERED"}),  # relatório de devoluções / 17track da volta
}


# A IDA (o envio original até o cliente), pro painel Fraude saber se o cliente
# pediu reembolso SEM ter recebido (16/11/2026: na Fraude havia pedido ainda a
# caminho de Manaus, outro com "houve um imprevisto na entrega").
IDA_ENTREGUE = "entregue"
IDA_A_CAMINHO = "a_caminho"
IDA_FALHOU = "falhou"
_SHOPEE_IDA_FALHOU = frozenset(
    {"LOGISTICS_DELIVERY_FAILED", "LOGISTICS_LOST", "LOGISTICS_PICKUP_FAILED", "LOGISTICS_RETURNED"}
)
_TIKTOK_IDA_ENTREGUE = frozenset({"DELIVERED", "COMPLETED"})
_TIKTOK_IDA_A_CAMINHO = frozenset({"AWAITING_SHIPMENT", "AWAITING_COLLECTION", "PARTIALLY_SHIPPING", "IN_TRANSIT"})
_ML_IDA_A_CAMINHO = frozenset({"pending", "handling", "ready_to_ship", "shipped"})


def situacao_da_ida(plataforma: str | None, status: dict[str, str] | None) -> str | None:
    """A ida chegou ao cliente? "entregue" | "a_caminho" | "falhou" | None (não se
    sabe). Lê o status do envio original que a Logística guarda (Shopee:
    `logistics_status` da SPX; TikTok: `order_status`; ML: `ship_status`). PURA."""
    m = status or {}
    p = (plataforma or "").strip().lower()
    if p in _SHOPEE_PLATAFORMAS:
        log = str(m.get("logistics_status") or "").strip().upper()
        if not log:
            return None
        if log == "LOGISTICS_DELIVERY_DONE":
            return IDA_ENTREGUE
        if log in _SHOPEE_IDA_FALHOU:
            return IDA_FALHOU
        return IDA_A_CAMINHO
    if p in _TIKTOK_PLATAFORMAS:
        o = str(m.get("order_status") or "").strip().upper()
        if o in _TIKTOK_IDA_ENTREGUE:
            return IDA_ENTREGUE
        if o in _TIKTOK_IDA_A_CAMINHO:
            return IDA_A_CAMINHO
        return None
    if p in _ML_PLATAFORMAS:
        sh = str(m.get("ship_status") or "").strip().lower()
        sub = str(m.get("ship_substatus") or "").strip().lower()
        if sh == "delivered":
            return IDA_ENTREGUE
        if sh == "not_delivered" or sub in RETORNO_EM_TRANSITO:
            return IDA_FALHOU
        if sh in _ML_IDA_A_CAMINHO:
            return IDA_A_CAMINHO
        return None
    if p in _TEMU_PLATAFORMAS:
        log = str(m.get("logistics_status") or "").strip().upper()
        ordem = str(m.get("order_status") or "").strip().upper()
        if log in _TEMU_LOGISTICS_ENTREGUE or ordem in {"RECEIPTED", "PARTIALLY_RECEIPTED"}:
            return IDA_ENTREGUE
        if log in _TEMU_LOGISTICS_FALHOU:
            return IDA_FALHOU
        if log in TEMU_LOGISTICS_COLETADO:
            return IDA_A_CAMINHO
        return None
    return None


def pacote_volta_pelo_envio(plataforma: str | None, status: dict[str, str] | None) -> bool:
    """True quando o envio ORIGINAL do ML está voltando ou já voltou pro
    vendedor (`returning_to_sender`… ou `returned`): há pacote de volta mesmo
    sem claim/return no ML — caso do cancelamento por não entrega (287876,
    18/09: cancelado com estorno em 02/08, pacote de volta em 17/09)."""
    p = (plataforma or "").strip().lower()
    if p not in _ML_PLATAFORMAS:
        return False
    sub = str((status or {}).get("ship_substatus") or "").strip().lower()
    return sub in RETORNO_EM_TRANSITO or sub in _SHIP_SUBSTATUS_CHEGOU


def data_retorno_concluido(
    plataforma: str | None,
    status: dict[str, str] | None,
    status_datas: dict[str, dict[str, str]] | None,
) -> str | None:
    """ISO do dia em que o pacote de volta CHEGOU no vendedor, ou None enquanto
    o marketplace não confirmar (ver _SHIP_SUBSTATUS_CHEGOU/_RETURN_STATUS_CHEGOU).
    A data é o carimbo do campo que sinalizou — pro ML é o `date_returned` do
    shipment, que o enriquecimento grava em `status_datas`."""
    p = (plataforma or "").strip().lower()
    if p in _ML_PLATAFORMAS:
        chave = "ml"
    elif p in _AMAZON_PLATAFORMAS:
        chave = "amazon"
    else:
        return None
    ms = status or {}
    sd = status_datas or {}

    def _carimbo(campo: str) -> str | None:
        em = sd.get(campo)
        return str(em.get("em")) if isinstance(em, dict) and em.get("em") else None

    if chave == "ml":
        sub = str(ms.get("ship_substatus") or "").strip().lower()
        if sub in _SHIP_SUBSTATUS_CHEGOU:
            return _carimbo("ship_substatus")
    # ML com revisão (`intermediate_check`): a perna atual vai pro galpão do
    # ML e "delivered" ali é o pacote em Cajamar — a loja só recebe na perna
    # seguinte (`return_from_triage` → seller_address), que troca o
    # `return_destino`. Sem a chave (linha antiga / payload sem pernas) segue
    # valendo o status, como antes.
    if chave == "ml" and devolucao_no_galpao(ms):
        return None
    ret = str(ms.get("return_status") or "").strip().upper()
    if ret and ret in _RETURN_STATUS_CHEGOU[chave]:
        return _carimbo("return_status")
    return None


def devolucao_no_galpao(status: dict[str, str] | None) -> bool:
    """True quando a perna atual da devolução do ML vai pro GALPÃO do ML
    (`return_destino = warehouse`): o que os Correios/17track/status
    disserem sobre esse rastreio é sobre Cajamar, não sobre a loja."""
    dest = str((status or {}).get(RETURN_DESTINO_KEY) or "").strip().lower()
    return dest == RETURN_DESTINO_GALPAO


def devolucao_status_pt(plataforma: str | None, status: dict[str, str] | None) -> str | None:
    """Texto em PT do caso VIVO de pós-venda de Shopee/TikTok/ML/Amazon, ou None
    quando não há caso aberto (sem `return_status`, ou encerrado — cancelado/
    recusado). Status vivo sem tradução vira "Devolução: <STATUS>" (nunca
    esconde). No TikTok, caso só-reembolso (`return_type` REFUND) tem texto
    próprio — não vem pacote, o que há pra fazer é responder no prazo."""
    ret = ((status or {}).get("return_status") or "").strip().upper()
    if not ret:
        return None
    p = (plataforma or "").strip().lower()
    if p in _SHOPEE_PLATAFORMAS:
        if ret in _SHOPEE_RETURN_ENCERRADO:
            return None
        if str((status or {}).get("return_type") or "").strip().upper() == "REFUND":
            return _SHOPEE_REEMBOLSO_LABELS_PT.get(ret, f"Só reembolso: {ret}")
        return _SHOPEE_RETURN_LABELS_PT.get(ret, f"Devolução: {ret}")
    if p in _TIKTOK_PLATAFORMAS:
        if ret in _TIKTOK_RETURN_ENCERRADO:
            return None
        if _tiktok_so_reembolso(status):
            return _TIKTOK_REEMBOLSO_LABELS_PT.get(ret, f"Reembolso: {ret}")
        return _TIKTOK_RETURN_LABELS_PT.get(ret, f"Devolução: {ret}")
    if p in _ML_PLATAFORMAS:
        if ret in _ML_RETURN_ENCERRADO:
            return None
        if devolucao_no_galpao(status) and ret in _ML_RETURN_LABELS_GALPAO_PT:
            return _ML_RETURN_LABELS_GALPAO_PT[ret]
        return _ML_RETURN_LABELS_PT.get(ret, f"Devolução: {ret}")
    if p in _AMAZON_PLATAFORMAS:
        return AMAZON_DEVOLUCAO_LABELS_PT.get(ret, f"Devolução: {ret}")
    if p in _TEMU_PLATAFORMAS:
        caso = caso_temu(status)
        return None if caso in ("", "Ajuste de preço") else caso
    return None


# Valores dos campos do Status Plataforma que dizem "o pacote está voltando /
# a venda caiu" — o carimbo (status_datas) desses campos é a melhor estimativa
# de QUANDO o pedido entrou em devolução quando não há caso de devolução no
# marketplace (recusa/não entrega) e o Bling não expõe o histórico pela API.
_SINAL_DEVOLUCAO = {
    "ml": {
        "ship_substatus": {
            "returning_to_sender", "returned_to_hub", "refused_delivery", "refused",
            "returned_to_sender", "returned", "receiver_absent", "not_delivered",
        },
        "order_status": {"cancelled"},
        "return_status": None,  # qualquer valor
    },
    "shopee": {
        "order_status": {"CANCELLED", "TO_RETURN", "IN_CANCEL"},
        "logistics_status": {"LOGISTICS_DELIVERY_FAILED", "LOGISTICS_LOST", "LOGISTICS_RETURNED"},
        "return_status": None,
    },
    "tiktok": {
        "order_status": {"CANCELLED"},
        "return_status": None,
    },
    "amazon": {
        "easyship_status": {
            "RETURNINGTOSELLER", "RETURNEDTOSELLER", "REJECTEDBYBUYER", "UNDELIVERABLE",
            "RETURNING", "RETURNED",
        },
        "order_status": {"CANCELED", "CANCELLED"},
        "return_status": None,  # devolução do cliente (relatório, 02/10)
    },
    "temu": {
        "order_status": {"CANCELED"},
        "logistics_status": _TEMU_LOGISTICS_FALHOU,
        # Ajuste de preço não é devolução.
        "return_type": {"REFUND", "RETURN_AND_REFUND"},
    },
}


def data_entrada_devolucao_estimada(
    plataforma: str | None,
    meli_status: dict[str, str] | None,
    status_datas: dict[str, dict[str, str]] | None,
) -> str | None:
    """ISO do carimbo mais ANTIGO entre os campos do Status Plataforma cujo
    valor atual sinaliza devolução/queda da venda (ver _SINAL_DEVOLUCAO). None
    quando nada sinaliza ou não há carimbo. Usado pelo Acompanhamento como
    "Em devolução desde" quando o marketplace não tem caso de devolução."""
    p = (plataforma or "").strip().lower()
    if p in _ML_PLATAFORMAS:
        key = "ml"
    elif p in _SHOPEE_PLATAFORMAS:
        key = "shopee"
    elif p in _TIKTOK_PLATAFORMAS:
        key = "tiktok"
    elif p in _AMAZON_PLATAFORMAS:
        key = "amazon"
    elif p in _TEMU_PLATAFORMAS:
        key = "temu"
    else:
        return None
    ms = meli_status or {}
    sd = status_datas or {}
    candidatos: list[str] = []
    for campo, valores in _SINAL_DEVOLUCAO[key].items():
        atual = str(ms.get(campo) or "").strip()
        if not atual:
            continue
        if valores is not None and atual.upper() not in {v.upper() for v in valores}:
            continue
        em = (sd.get(campo) or {}).get("em") if isinstance(sd.get(campo), dict) else None
        if em:
            candidatos.append(str(em))
    if candidatos:
        return min(candidatos)
    # Amazon não expõe devolução nenhuma pela API (Eduardo 03/09: "deixa
    # outros pra trás que é Amazon"): sem sinal claro, vale o último movimento
    # do envio (LastUpdateDate — PickedUp/Delivered) como estimativa fraca.
    # Melhor do que "1 dia": esses pedidos estão parados há semanas.
    if key == "amazon":
        easy = sd.get("easyship_status")
        em = easy.get("em") if isinstance(easy, dict) else None
        if em and str(ms.get("easyship_status") or "").strip():
            return str(em)
    return None


# --- Amazon ---------------------------------------------------------------
# A Amazon NÃO expõe número de rastreio pelo Orders API (o /shipment dá 403 sem
# escopo), então a assinatura combina o `order_status` (OrderStatus) com o
# `easyship_status` (EasyShipShipmentStatus) — os dois sinais que a API dá.
AMAZON_ORDER_LABELS_PT: dict[str, str] = {
    "PENDING": "Pendente",
    "UNSHIPPED": "Não enviado",
    "PARTIALLYSHIPPED": "Parcialmente enviado",
    "SHIPPED": "Enviado",
    "CANCELED": "Cancelado",
    "CANCELLED": "Cancelado",
    "UNFULFILLABLE": "Não atendível",
    "INVOICEUNCONFIRMED": "Nota não confirmada",
    "PENDINGAVAILABILITY": "Aguardando disponibilidade",
}
AMAZON_EASYSHIP_LABELS_PT: dict[str, str] = {
    "PENDINGPICKUP": "Aguardando coleta",
    "LABELCANCELED": "Etiqueta cancelada",
    "PICKEDUP": "Coletado",
    "OUTFORDELIVERY": "Saiu p/ entrega",
    "DAMAGED": "Avariado",
    "DELIVERED": "Entregue",
    "REJECTEDBYBUYER": "Recusado pelo comprador",
    "UNDELIVERABLE": "Não entregável",
    "RETURNEDTOSELLER": "Devolvido ao vendedor",
    "RETURNINGTOSELLER": "Retornando ao vendedor",
    "LOST": "Extraviado",
    "OUTFORRETURN": "Saiu p/ devolução",
    "RETURNED": "Devolvido",
}
# Pedido de cancelamento do COMPRADOR (Vinicius, 23/09/2026). O OrderStatus
# não muda quando o cliente pede — só o `BuyerRequestedCancel` dos itens (ver
# `AmazonClient.get_buyer_cancel`). Vira a 3ª parte da assinatura pra a aba
# Status ter regra própria: "Não enviado | Cliente pediu cancelamento" (ainda
# dá pra cancelar sem afetar a métrica) × "Enviado | Cliente pediu
# cancelamento" (já saiu: suspender a entrega ou esperar voltar).
AMAZON_CANCELAMENTO_PEDIDO = "Requested"
AMAZON_CANCELAMENTO_LABELS_PT: dict[str, str] = {
    "REQUESTED": "Cliente pediu cancelamento",
}
# DEVOLUÇÃO pedida pelo cliente (Vinicius, 02/10/2026 — 701-7824777-7251447:
# "Entregue ao cliente" no Seller Central e a mala de volta no galpão). A API de
# pedidos não mostra devolução; quem mostra é o relatório de devoluções
# (`services/amazon_devolucoes`), que grava `return_status` com estes códigos
# (os mesmos do retorno do ML: pending/shipped/delivered) e os detalhes
# `return_*` abaixo. Vira a 4ª parte da assinatura — "Enviado | Devolução
# solicitada" — e a troca no Bling fica pela regra da aba Status (escolha dele).
AMAZON_DEVOLUCAO_PEDIDA = "PENDING"
AMAZON_DEVOLUCAO_A_CAMINHO = "SHIPPED"
AMAZON_DEVOLUCAO_RECEBIDA = "DELIVERED"
AMAZON_DEVOLUCAO_SEM_PACOTE = "REFUND_ONLY"
AMAZON_DEVOLUCAO_LABELS_PT: dict[str, str] = {
    AMAZON_DEVOLUCAO_PEDIDA: "Devolução solicitada",
    AMAZON_DEVOLUCAO_A_CAMINHO: "Devolução a caminho",
    AMAZON_DEVOLUCAO_RECEBIDA: "Devolução recebida",
    # Reembolso sem devolução (`Returnless`): o cliente fica com o produto.
    AMAZON_DEVOLUCAO_SEM_PACOTE: "Reembolso sem devolução",
}
# Detalhes da devolução no `meli_status` (fora da assinatura, só no balão). O
# enrich da SP-API troca o `meli_status` inteiro e não os conhece — tem que
# trazê-los da leitura anterior (logistica_amazon.enrich_row).
AMAZON_DEVOLUCAO_CAMPOS = (
    "return_status",
    "return_reason",
    "return_resolution",
    "return_tracking",
    "return_carrier",
    "return_label_payer",
    "return_refunded",
    "return_requested_at",
    "return_delivered_at",
)


def _amz_label(mapping: dict[str, str], value: str | None) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    return mapping.get(v.upper(), v)


def assinatura_amazon(status: dict[str, str] | None) -> str:
    """Assinatura em PT da Amazon = OrderStatus + EasyShipShipmentStatus +
    pedido de cancelamento + devolução do cliente, traduzidos e juntados por
    " | " (omite os ausentes)."""
    m = status or {}
    partes = [
        _amz_label(AMAZON_ORDER_LABELS_PT, m.get("order_status")),
        _amz_label(AMAZON_EASYSHIP_LABELS_PT, m.get("easyship_status")),
        _amz_label(AMAZON_CANCELAMENTO_LABELS_PT, m.get("buyer_cancel")),
        _amz_label(AMAZON_DEVOLUCAO_LABELS_PT, m.get("return_status")),
    ]
    return " | ".join(p for p in partes if p)


# Campos que compõem a assinatura de CADA plataforma, na ordem de exibição, com
# o rótulo PT de cada um. O Meli usa os 8 de FIELD_ORDER/FIELD_LABELS; as outras
# têm vocabulário próprio e bem mais curto.
SHOPEE_LOG_LABELS_PT: dict[str, str] = {
    "LOGISTICS_REQUEST_CREATED": "Coleta solicitada",
    "LOGISTICS_PICKUP_DONE": "Coletado",
    "LOGISTICS_PICKUP_RETRY": "Nova tentativa de coleta",
    "LOGISTICS_PICKUP_FAILED": "Falha na coleta",
    "LOGISTICS_DELIVERY_DONE": "Entregue",
    "LOGISTICS_DELIVERY_FAILED": "Falha na entrega",
    "LOGISTICS_REQUEST_CANCELED": "Coleta cancelada",
    "LOGISTICS_COD_REJECTED": "Pagamento na entrega recusado",
    "LOGISTICS_READY": "Pronto p/ envio",
    "LOGISTICS_INVALID": "Envio inválido",
    "LOGISTICS_LOST": "Extraviado",
    "LOGISTICS_PENDING_ARRANGE": "Aguardando postagem",
}

_CAMPOS_POR_PLATAFORMA: dict[str, tuple[list[str], dict[str, str], dict[str, dict[str, str]]]] = {
    "shopee": (
        # `return_type`: gravado pelo sweep de pós-venda (13/11/2026), mesmo
        # vocabulário do TikTok — "Só reembolso" = a aba Fraude.
        ["order_status", "logistics_status", "return_type"],
        {
            "order_status": "Status do pedido",
            "logistics_status": "Status do envio",
            "return_type": "Tipo do caso",
        },
        {
            "order_status": SHOPEE_STATUS_LABELS_PT,
            "logistics_status": SHOPEE_LOG_LABELS_PT,
            "return_type": TIKTOK_RETURN_TYPE_LABELS_PT,
        },
    ),
    "tiktok": (
        ["order_status", "return_type", "return_status"],
        {
            "order_status": "Status do pedido",
            "return_type": "Tipo do caso",
            "return_status": "Status do caso",
        },
        {
            "order_status": TIKTOK_STATUS_LABELS_PT,
            "return_type": TIKTOK_RETURN_TYPE_LABELS_PT,
            "return_status": TIKTOK_RETURN_STATUS_LABELS_PT,
        },
    ),
    "amazon": (
        [
            "order_status", "easyship_status", "buyer_cancel", "buyer_cancel_reason",
            *AMAZON_DEVOLUCAO_CAMPOS,
        ],
        {
            "order_status": "Status do pedido",
            "easyship_status": "Status do envio",
            "buyer_cancel": "Cancelamento",
            "buyer_cancel_reason": "Motivo do cliente",
            "return_status": "Devolução",
            "return_reason": "Motivo da devolução",
            "return_resolution": "Reembolso",
            "return_tracking": "Rastreio da volta",
            "return_carrier": "Transportadora da volta",
            "return_label_payer": "Etiqueta da volta paga por",
            "return_refunded": "Valor reembolsado",
            "return_requested_at": "Devolução pedida em",
            "return_delivered_at": "Devolução entregue em",
        },
        {
            "order_status": AMAZON_ORDER_LABELS_PT,
            "easyship_status": AMAZON_EASYSHIP_LABELS_PT,
            "buyer_cancel": AMAZON_CANCELAMENTO_LABELS_PT,
            "return_status": AMAZON_DEVOLUCAO_LABELS_PT,
        },
    ),
    "temu": (
        [
            "order_status", "logistics_status", "return_type", "return_status",
            "return_reason", "return_refunded",
        ],
        {
            "order_status": "Status do pedido",
            "logistics_status": "Status do envio",
            "return_type": "Tipo do caso",
            "return_status": "Situação do caso",
            "return_reason": "Motivo do cliente",
            "return_refunded": "Valor reembolsado ao cliente",
            "return_pending": "A Temu espera ação da loja",
        },
        {
            "order_status": TEMU_ORDER_LABELS_PT,
            "logistics_status": TEMU_LOGISTICS_LABELS_PT,
            "return_type": TEMU_RETURN_TYPE_LABELS_PT,
            "return_status": TEMU_RETURN_STATUS_LABELS_PT,
            "return_pending": {"1": "sim"},
        },
    ),
}


def _config_campos(
    plataforma: str | None,
) -> tuple[list[str], dict[str, str], dict[str, dict[str, str]]]:
    p = (plataforma or "").strip().lower()
    if p in _SHOPEE_PLATAFORMAS:
        return _CAMPOS_POR_PLATAFORMA["shopee"]
    if p in _TIKTOK_PLATAFORMAS:
        return _CAMPOS_POR_PLATAFORMA["tiktok"]
    if p in _AMAZON_PLATAFORMAS:
        return _CAMPOS_POR_PLATAFORMA["amazon"]
    if p in _TEMU_PLATAFORMAS:
        return _CAMPOS_POR_PLATAFORMA["temu"]
    return FIELD_ORDER, FIELD_LABELS, VALUE_LABELS_PT


def detalhe_para(
    plataforma: str | None, status: dict[str, str] | None
) -> list[dict[str, str]]:
    """A assinatura ABERTA em linhas: `[{"campo","rotulo","valor"}]`, uma por
    campo preenchido, na ordem da plataforma e já traduzida pra PT.

    É a mesma informação de `assinatura_para` (que junta tudo num texto só),
    mas com o campo identificado — é o que o balãozinho da coluna "Status
    Plataforma" mostra pra poder pendurar a data de cada linha ao lado."""
    m = status or {}
    ordem, rotulos, valores = _config_campos(plataforma)
    fora_da_ordem = [k for k in m if k not in ordem]
    linhas: list[dict[str, str]] = []
    for campo in [*ordem, *fora_da_ordem]:
        bruto = str(m.get(campo) or "").strip()
        if not bruto:
            continue
        mapa = valores.get(campo, {})
        pt = mapa.get(bruto) or mapa.get(bruto.upper()) or bruto
        linhas.append(
            {
                "campo": campo,
                "rotulo": rotulos.get(campo) or campo,
                "valor": pt,
            }
        )
    return linhas


def assinatura_para(plataforma: str | None, status: dict[str, str] | None) -> str:
    """Assinatura de "Status Plataforma" da linha, despachando pela plataforma:
    Shopee usa `assinatura_shopee` (order_status), TikTok `assinatura_tiktok`
    (status), Amazon `assinatura_amazon` (OrderStatus + EasyShip + pedido de
    cancelamento do cliente); as demais
    usam a assinatura de 8 campos do Meli (`assinatura_pt`)."""
    p = (plataforma or "").strip().lower()
    if p in _SHOPEE_PLATAFORMAS:
        return assinatura_shopee(status)
    if p in _TIKTOK_PLATAFORMAS:
        return assinatura_tiktok(status)
    if p in _AMAZON_PLATAFORMAS:
        return assinatura_amazon(status)
    if p in _TEMU_PLATAFORMAS:
        return assinatura_temu(status)
    return assinatura_pt(status)


def localizacao_pt(meli_status: dict[str, str] | None) -> str:
    """Proxy do "último local" a partir do envio do Meli: substatus do envio
    traduzido (mais específico) ou, na falta, o status do envio. O ML NÃO expõe
    o local físico — isto é a situação do envio na plataforma (opção 3)."""
    m = meli_status or {}
    sub = traduzir_valor("ship_substatus", m.get("ship_substatus"))
    if sub:
        return sub
    return traduzir_valor("ship_status", m.get("ship_status"))


def localizacao_completa(
    status_pt: str, *, destino: str | None = None, previsao: str | None = None
) -> str:
    """Compõe a localização proxy da rede própria do ML (Flex/Coletas/Full, que
    não tem local ao vivo): o status do envio em PT + destino (cidade/UF) +
    previsão de entrega, quando houver — `Saiu p/ entrega → São Paulo/SP ·
    previsão 16/07`. Partes ausentes são omitidas."""
    out = (status_pt or "").strip()
    d = (destino or "").strip()
    if d:
        out = f"{out} → {d}" if out else d
    p = (previsao or "").strip()
    if p:
        pv = f"previsão {p}"
        out = f"{out} · {pv}" if out else pv
    return out


# Localização quando o pedido tem DEVOLUÇÃO: a coluna passa a descrever a VOLTA
# do produto, não a ida. Antes ela ficava congelada na última cena do envio de
# ida ("Entregue → Jaraguá do Sul/SC") mesmo com a devolução já entregue na
# loja — parecia que o produto seguia com o comprador (Vinicius, 15/09, Air
# Fryer 293220/293519). Chaveado pelo `return_status` cru do ML.
RETURN_LOCALIZACAO_PT: dict[str, str] = {
    "pending": "Devolução aguardando envio",
    "ready_to_ship": "Devolução aguardando envio",
    "shipped": "Devolução a caminho",
    "delivered": "Devolvido",
    "not_delivered": "Devolução não entregue",
}
# Devolução cancelada = o produto ficou com o comprador; volta a valer a ida.
_RETURN_SEM_LOCALIZACAO = frozenset({"cancelled"})
# `destination.name` do envio de devolução (v2): o ML manda primeiro pro
# galpão dele (triagem) e só depois pra loja — importa dizer ONDE chegou.
RETURN_DESTINO_PT: dict[str, str] = {
    "seller_address": "loja",
    "warehouse": "galpão do ML",
}


def localizacao_devolucao(
    return_status: str | None,
    *,
    destino_tipo: str | None = None,
    destino: str | None = None,
) -> str:
    """Localização proxy da DEVOLUÇÃO: status da volta em PT + pra onde
    (`loja`/`galpão do ML`) + cidade/UF — `Devolvido → loja (Piracicaba/SP)`,
    `Devolução a caminho → galpão do ML (Cajamar/SP)`. Partes ausentes são
    omitidas. Vazio quando não há devolução em curso (sem status ou cancelada):
    aí a localização do envio de ida continua valendo."""
    rs = (return_status or "").strip()
    if not rs or rs in _RETURN_SEM_LOCALIZACAO:
        return ""
    out = RETURN_LOCALIZACAO_PT.get(rs) or f"Devolução {rs}"
    tipo = RETURN_DESTINO_PT.get((destino_tipo or "").strip(), (destino_tipo or "").strip())
    d = (destino or "").strip()
    if tipo and d:
        alvo = f"{tipo} ({d})"
    else:
        alvo = tipo or d
    return f"{out} → {alvo}" if alvo else out


def devolucao_manda_localizacao(meli_status: dict[str, str] | None) -> bool:
    """True quando a linha tem devolução em curso/finalizada — a Localização
    descreve a volta e a leitura física dos Correios (do envio de ida) não
    deve sobrescrevê-la."""
    m = meli_status or {}
    return bool(localizacao_devolucao(m.get("return_status")))


# Trechos da descrição dos Correios (17track) que indicam ENTREGA ao
# destinatário — o sinal físico de que o cliente recebeu o pacote.
_CORREIOS_ENTREGUE = ("entregue ao destinat",)
# Trechos que indicam um PROBLEMA definitivo no envio físico (não é mero
# "em trânsito", que não vale divergência pra não virar ruído).
_CORREIOS_PROBLEMA = (
    "devolv",
    "extravi",
    "roubo",
    "avaria",
    "recusad",
    "endereço incorreto",
    "endereco incorreto",
    "aguardando retirada",
    "não retirado",
    "nao retirado",
    "objeto não localizado",
    "objeto nao localizado",
)


def detectar_divergencia(
    meli_status: dict[str, str] | None, localizacao: str | None
) -> str | None:
    """Explica, em texto, a divergência entre o status do Mercado Livre e o
    rastreio físico dos Correios (`localizacao` vinda do 17track). Retorna None
    quando batem ou não há sinal físico claro (mero "em trânsito").

    Casos sinalizados (conservador — só entrega, nos dois sentidos):
      * Correios consta ENTREGUE ao destinatário mas o ML NÃO consta entrega
        (cancelado/retido/não entregue) — o mais perigoso: cliente recebeu.
      * ML consta ENTREGUE mas o físico mostra PROBLEMA (devolvido/extraviado).
    """
    loc = (localizacao or "").strip()
    if not loc:
        return None
    low = loc.lower()
    m = meli_status or {}
    ml_entregue = (m.get("ship_status") or "").strip().lower() == "delivered"
    fisico_entregue = any(k in low for k in _CORREIOS_ENTREGUE)
    fisico_problema = any(k in low for k in _CORREIOS_PROBLEMA)
    ml_txt = assinatura_pt(m) or "sem status"
    if fisico_entregue and not ml_entregue:
        return (
            f"Correios: entregue ao destinatário. Mercado Livre: {ml_txt}. "
            "Cliente recebeu, mas o ML não consta a entrega."
        )
    if ml_entregue and fisico_problema:
        return f"Mercado Livre: entregue. Correios: {loc}. O físico mostra problema."
    return None


# logistics_status FÍSICO da SPX (get_tracking_info) que importa pro cruzamento
# com o order_status COMERCIAL da Shopee.
_SHOPEE_LOG_ENTREGUE = {"LOGISTICS_DELIVERY_DONE"}
_SHOPEE_LOG_PROBLEMA = {
    "LOGISTICS_DELIVERY_FAILED",
    "LOGISTICS_LOST",
    "LOGISTICS_PICKUP_FAILED",
}
# order_status em que o pedido NÃO deveria ter chegado ao cliente.
_SHOPEE_ORDER_ABERTO = {"CANCELLED", "IN_CANCEL", "TO_RETURN"}


def detectar_divergencia_shopee(
    meli_status: dict[str, str] | None, localizacao: str | None = None
) -> str | None:
    """Divergência da Shopee: cruza o `order_status` COMERCIAL com o
    `logistics_status` FÍSICO da SPX (ambos vêm da Shopee, mas são sinais
    distintos que podem discordar). Conservador — só os dois sentidos perigosos
    de entrega; retorna None se não há sinal físico ou se batem."""
    m = meli_status or {}
    order = (m.get("order_status") or "").strip().upper()
    log = (m.get("logistics_status") or "").strip().upper()
    if not log:
        return None
    if log in _SHOPEE_LOG_ENTREGUE and order in _SHOPEE_ORDER_ABERTO:
        return (
            f"SPX: entregue ao destinatário. Pedido: {assinatura_shopee(m)}. "
            "Cliente recebeu, mas o pedido consta cancelamento/devolução."
        )
    if order == "COMPLETED" and log in _SHOPEE_LOG_PROBLEMA:
        loc = (localizacao or log).strip()
        return f"Pedido: concluído. SPX: {loc}. O físico mostra problema."
    return None


# --- TikTok divergência ---------------------------------------------------
# order_status COMERCIAL × último evento de rastreio FÍSICO (`localizacao`, o
# texto PT de `tiktok_localizacao_pt`). Conservador — só os dois sentidos de
# entrega.
_TIKTOK_ORDER_ABERTO = {"CANCELLED"}
# Entregue = IGUALDADE com o rótulo (não substring: "Falha na entrega",
# "Devolução não entregue" e "Pacote entregue ao vendedor" contêm a palavra e
# não são entrega ao cliente). O inglês fica só até a migração 0298 reescrever
# o legado; `_CORREIOS_ENTREGUE` é o texto dos Correios (envio TikTok por
# Correios com evento real do 17track).
_TIKTOK_FISICO_ENTREGUE = ("entregue", "package has been delivered")
# Problema = PREFIXO do rótulo PT. As palavras em inglês são compatibilidade
# com linhas ainda não migradas.
_TIKTOK_FISICO_PROBLEMA_PREFIXO = (
    "extraviado",
    "danificado",
    "falha na entrega",
    "devolvido",
    "devolução",
)
_TIKTOK_FISICO_PROBLEMA = (
    "returned",
    "return to",
    "failed",
    "lost",
    "undeliverable",
    "rejected",
)


def detectar_divergencia_tiktok(
    meli_status: dict[str, str] | None, localizacao: str | None = None
) -> str | None:
    """Divergência do TikTok: cruza o `order_status` COMERCIAL com o último
    evento de rastreio FÍSICO (texto PT em `localizacao`). Conservador — só os
    dois sentidos de entrega; None se não há sinal físico."""
    loc = (localizacao or "").strip()
    if not loc:
        return None
    low = _normaliza_tracking(loc).lower()
    m = meli_status or {}
    order = (m.get("order_status") or "").strip().upper()
    fisico_entregue = low in _TIKTOK_FISICO_ENTREGUE or any(
        k in low for k in _CORREIOS_ENTREGUE
    )
    fisico_problema = low.startswith(_TIKTOK_FISICO_PROBLEMA_PREFIXO) or any(
        k in low for k in _TIKTOK_FISICO_PROBLEMA
    )
    if fisico_entregue and order in _TIKTOK_ORDER_ABERTO:
        return (
            f"Rastreio: entregue ao destinatário. Pedido: {assinatura_tiktok(m)}. "
            "Cliente recebeu, mas o pedido consta cancelamento."
        )
    if order in {"COMPLETED", "DELIVERED"} and fisico_problema:
        return f"Pedido: {assinatura_tiktok(m)}. Rastreio: {loc}. O físico mostra problema."
    return None


# --- Amazon divergência ---------------------------------------------------
# OrderStatus COMERCIAL × EasyShipShipmentStatus FÍSICO (ambos da Amazon, mas
# sinais distintos que podem discordar).
_AMZ_ORDER_ABERTO = {"CANCELED", "CANCELLED"}
_AMZ_EASYSHIP_ENTREGUE = {"DELIVERED"}
_AMZ_EASYSHIP_PROBLEMA = {
    "LOST",
    "UNDELIVERABLE",
    "RETURNEDTOSELLER",
    "DAMAGED",
    "REJECTEDBYBUYER",
}


def detectar_divergencia_amazon(
    meli_status: dict[str, str] | None, localizacao: str | None = None
) -> str | None:
    """Divergência da Amazon: cruza o `order_status` (OrderStatus) COMERCIAL com
    o `easyship_status` (EasyShipShipmentStatus) FÍSICO. None se não há sinal
    físico (easyship vazio) ou se batem."""
    m = meli_status or {}
    order = (m.get("order_status") or "").strip().upper()
    easy = (m.get("easyship_status") or "").strip().upper()
    if not easy:
        return None
    if easy in _AMZ_EASYSHIP_ENTREGUE and order in _AMZ_ORDER_ABERTO:
        return (
            f"Entrega: concluída. Pedido: {assinatura_amazon(m)}. "
            "Cliente recebeu, mas o pedido consta cancelamento."
        )
    if order == "SHIPPED" and easy in _AMZ_EASYSHIP_PROBLEMA:
        return (
            f"Pedido: enviado. Entrega: "
            f"{_amz_label(AMAZON_EASYSHIP_LABELS_PT, easy)}. O físico mostra problema."
        )
    return None


def detectar_divergencia_por_plataforma(
    plataforma: str | None,
    meli_status: dict[str, str] | None,
    localizacao: str | None = None,
) -> str | None:
    """Divergência calculada com a regra da PLATAFORMA DA LINHA.

    Cada marketplace tem vocabulário próprio: `detectar_divergencia` (a do ML)
    lê `ship_status`, chave que só o ML tem — rodá-la numa linha Shopee/TikTok/
    Amazon marca alarme falso em pedido normal ("Mercado Livre: COMPLETED") e
    ainda apaga a divergência correta que o ingest da plataforma calculou.
    Quem escreve localização de fora do ingest (17track: push do webhook e o
    logistica_track_sync) usa isto. Plataforma desconhecida não inventa nada.
    """
    p = (plataforma or "").strip().lower()
    if p in _SHOPEE_PLATAFORMAS:
        return detectar_divergencia_shopee(meli_status, localizacao)
    if p in _TIKTOK_PLATAFORMAS:
        return detectar_divergencia_tiktok(meli_status, localizacao)
    if p in _AMAZON_PLATAFORMAS:
        return detectar_divergencia_amazon(meli_status, localizacao)
    if p in _ML_PLATAFORMAS:
        return detectar_divergencia(meli_status, localizacao)
    return None


# 223 linhas curadas (campos + status_bling resultante). "Em digitação" (21,
# nativa do Bling) é o estado "etiqueta enviada" canônico desde 03/09/2026 —
# a planilha original dizia "Enviado Etiqueta" (83965, hoje legado).
RULES: list[dict[str, str]] = [
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "internal", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "claim", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "claim", "claim_status": "closed", "benefited": "complainant", "status_bling": "Manutenção"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Manutenção"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "recontact", "claim_status": "closed", "benefited": "complainant", "status_bling": "Manutenção"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Perdimento"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "claim", "claim_status": "closed", "benefited": "complainant", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "recontact", "claim_status": "closed", "benefited": "complainant", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "recontact", "claim_status": "opened", "benefited": "complainant", "status_bling": "Resolvido"},
    {"order_status": "partially_refunded (reembolso) colocar na planilha", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Em aberto"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Manutenção"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Problemas"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "internal", "return_status": "ready_to_ship", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "ready_to_ship", "claim_stage": "claim", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "ready_to_ship", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "ready_to_ship", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "ready_to_ship", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "ready_to_ship", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "internal", "return_status": "shipped", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "shipped", "claim_stage": "claim", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "shipped", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "shipped", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "claim", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "claim", "claim_status": "closed", "benefited": "complainant", "status_bling": "Manutenção"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Manutenção"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "claim", "claim_status": "closed", "benefited": "complainant", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "recontact", "claim_status": "closed", "benefited": "complainant", "status_bling": "Resolvido"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Aguardando Devolução"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Em andamento"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "claim", "claim_status": "closed", "benefited": "complainant", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "recontact", "claim_status": "closed", "benefited": "complainant", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "recontact", "claim_status": "opened", "benefited": "complainant", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant", "status_bling": "Manutenção"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "cancelled", "claim_stage": "dispute", "claim_status": "closed", "benefited": "complainant reembolsa cliente", "status_bling": "Problemas"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "cancelled", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "cancelled", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Resolvido"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "claim", "claim_status": "closed", "benefited": "respondent", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "claim", "claim_status": "closed", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Resolvido"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "ready_to_ship", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "mediations", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Manutenção"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Resolvido"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "claim", "claim_status": "closed", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "recontact", "claim_status": "closed", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "recontact", "claim_status": "opened", "benefited": "respondent", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "cancelled", "claim_stage": "dispute", "claim_status": "closed", "benefited": "respondent reembolsa vendedor", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "cancelled", "claim_stage": "dispute", "claim_status": "closed", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "cancelled", "claim_stage": "claim", "claim_status": "closed", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "cancelled", "claim_stage": "dispute", "claim_status": "closed", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "cancelled", "claim_stage": "dispute", "claim_status": "closed", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "cancelled", "claim_stage": "claim", "claim_status": "closed", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "cancelled", "claim_stage": "dispute", "claim_status": "closed", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "cancelled", "claim_stage": "dispute", "claim_status": "closed", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "claim", "claim_status": "opened", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "opened", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "opened", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "claim", "claim_status": "opened", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "delivered", "claim_stage": "dispute", "claim_status": "opened", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "ready_to_ship", "claim_stage": "claim", "claim_status": "opened", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "ready_to_ship", "claim_stage": "dispute", "claim_status": "opened", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "ready_to_ship", "claim_stage": "claim", "claim_status": "opened", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "ready_to_ship", "claim_stage": "dispute", "claim_status": "opened", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "ready_to_ship", "claim_stage": "claim", "claim_status": "opened", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "ready_to_ship", "claim_stage": "dispute", "claim_status": "opened", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "shipped", "claim_stage": "claim", "claim_status": "opened", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "shipped", "claim_stage": "dispute", "claim_status": "opened", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "buyer", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Cancelamento"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "buyer", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "buyer", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em aberto"},
    {"order_status": "cancelled", "ship_status": "cancelled (erro de envio)", "ship_substatus": "", "cancel_group": "buyer", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em digitação"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "buyer", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "buyer", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Verificar Cancelamento"},
    {"order_status": "cancelled", "ship_status": "", "ship_substatus": "", "cancel_group": "buyer", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "delivery", "return_status": "", "claim_stage": "none", "claim_status": "closed", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "fraudulent", "cancel_group": "fraud", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "fraudulent", "cancel_group": "fraud", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Verificar Cancelamento"},
    {"order_status": "cancelled", "ship_status": "pending", "ship_substatus": "fraudulent", "cancel_group": "fraud", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "fraud", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "fraud", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned_to_hub devoluçao c vistoria", "cancel_group": "fraud", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned_to_hub", "cancel_group": "fraud", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "confiscated", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Erro no Envio"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned_to_hub", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned_to_hub", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned_to_hub", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Erro no Envio"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_hub devoluçao c vistoria", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender devoluçao", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Erro no Envio"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "soon_to_be_returned devolvendo", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "waiting_authority retido", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "waiting_authority retido", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em digitação"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "waiting_authority retido", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Erro no Envio"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "waiting_authority retido", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "", "ship_substatus": "", "cancel_group": "internal", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "item", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "item", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Verificar Cancelamento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "claimed_me reclamaçao", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "lost perdido", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned_to_hub", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned_to_hub", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "waiting_authority retido", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "waiting_authority retido", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "claim", "claim_status": "closed", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Manutenção"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "mediations", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Verificar Cancelamento"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "seller", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "seller", "return_status": "", "claim_stage": "none", "claim_status": "closed", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "fraudulent", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "lost", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "lost", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "retained retido", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Perdimento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "retained retido", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned devoluçao", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned_to_hub", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returned_to_hub", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "returning_to_sender", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "waiting_authority retido", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "waiting_authority retido", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Erro no Envio"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "waiting_authority retido", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "cancelled", "ship_status": "not_delivered", "ship_substatus": "waiting_authority retido", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Cancelamento"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "cancelled", "ship_substatus": "", "cancel_group": "shipment", "return_status": "", "claim_stage": "none", "claim_status": "closed", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "cancelled", "ship_status": "", "ship_substatus": "", "cancel_group": "shipment", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Cancelado"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "at_the_door rota de entrega", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "bad_address end incorreto", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "pending", "ship_substatus": "buffered ag lib etiqueta, com data programada", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Cancelamento"},
    {"order_status": "paid", "ship_status": "pending", "ship_substatus": "buffered ag lib etiqueta, com data programada", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em aberto"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "delayed atrasado", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "dropped_off", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "dropped_off", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em digitação"},
    {"order_status": "paid", "ship_status": "not_delivered", "ship_substatus": "fraudulent", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "in_hub centro distribuiçao", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "in_hub", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em digitação"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "in_packing_list (", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "in_packing_list", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em digitação"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "invoice_pending ag lib etiqueta", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Cancelamento"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "invoice_pending", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Atendido"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "invoice_pending", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em aberto"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "no_action_taken sem açao", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "not_localized problema endereço", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "not_picked_up_at_hub", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "not_visited não entregue", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "out_for_delivery sai entrega", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "out_for_delivery", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "out_for_delivery", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em digitação"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "picked_up", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "picked_up", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em digitação"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "printed", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Cancelamento"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "printed", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em aberto"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "printed", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em digitação"},
    {"order_status": "paid", "ship_status": "ready_to_ship", "ship_substatus": "ready_to_print etiqueta impressa", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em aberto"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "receiver_absent destinataro ausente", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "refused_delivery", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "refused_delivery", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "not_delivered", "ship_substatus": "retained retido", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "soon_deliver enviado", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "stale parado", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "stale", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "waiting_for_withdrawal ag retirada cliente", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "claim", "claim_status": "closed", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "claim", "claim_status": "opened", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "opened", "benefited": "", "status_bling": "Aguardando Devolução"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "claim", "claim_status": "opened", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "opened", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "claim", "claim_status": "closed", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "claim", "claim_status": "opened", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "closed", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "dispute", "claim_status": "opened", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em digitação"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Manutenção"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Problemas"},
    {"order_status": "paid", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "partially_refunded", "ship_status": "delivered", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Resolvido"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em andamento"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
    {"order_status": "paid", "ship_status": "shipped", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Em digitação"},
    {"order_status": "paid", "ship_status": "", "ship_substatus": "", "cancel_group": "", "return_status": "", "claim_stage": "", "claim_status": "", "benefited": "", "status_bling": "Entregue"},
]


def sugerir(selection: dict[str, str | None]) -> list[dict[str, object]]:
    """Dado um dict parcial dos 8 campos, casa as regras cujos campos PREENCHIDOS
    batem exatamente (campos vazios do operador são ignorados = curinga) e
    devolve os Status Bling candidatos ordenados por frequência decrescente.
    """
    sel = {f: (str(selection.get(f) or "").strip()) for f in FIELD_ORDER}
    active = {f: v for f, v in sel.items() if v}
    if not active:
        # Sem nenhum campo preenchido não faz sentido sugerir tudo.
        return []
    counts: dict[str, int] = {}
    for rule in RULES:
        if all(rule[f] == v for f, v in active.items()):
            counts[rule["status_bling"]] = counts.get(rule["status_bling"], 0) + 1
    out = [{"status_bling": k, "matches": v} for k, v in counts.items()]
    out.sort(key=lambda x: (-x["matches"], x["status_bling"]))
    return out
