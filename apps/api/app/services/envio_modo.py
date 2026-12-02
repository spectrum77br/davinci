"""Modo de envio de um pedido, para a coluna "Envio" do Pedidos 2 (02/12/2026).

Pedido do dono: "terá uma nova coluna envio e nela estará se é flex ou se é agência ou envio
próprio ou correios, para todos esses tipos de pedidos". Os quatro modos são os da operação: os
três do cadastro da Impressão (NF › Cadastros › Impressão: agencia, correios, proprio) mais o Flex.

De onde vem (conferido em produção, 30 dias de casos da Logística, 02/12/2026):

  • Mercado Livre — o tipo de logística do ENVIO, já gravado em `logistica.envio_tipo`:
      self_service  → Flex            (18 pedidos)
      xd_drop_off   → Agência         (877)
      drop_off      → Correios        (66)
      cross_docking → Coleta, fulfillment → Full (nenhum hoje; ditos como são, não forçados
                      num dos quatro)
  • Shopee — "canal · transportadora" do pedido (`logistica.envio_tipo`):
      90022 · Entrega Direta → Flex (`envio_flex`, decidido por `flex_envio`)   (12)
      90006 · Correios       → Correios                                         (8)
      o resto (91003 Shopee Xpress 2.402, 91006 Expresso Aéreo 3, 90024 Retirada pelo
      Comprador 34) → Agência: a loja entrega o pacote na agência do mesmo jeito.
  • Amazon — o canal do pedido (`logistica_amazon_canal`): DBA → Agência (347), envio próprio
      (SEDEX pelo Melhor Envio) → Próprio (45), FBA → Full.
  • TikTok, Temu e as demais não dizem o tipo: vale o cadastro da conta (Impressão), e a tela
      diz que veio do cadastro.

"Não sei" nunca vira um modo: sem sinal da plataforma e sem cadastro, o pedido fica sem modo.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services import flex_envio, logistica_amazon_canal, logistica_rules

FLEX = "flex"
AGENCIA = "agencia"
CORREIOS = "correios"
PROPRIO = "proprio"
COLETA = "coleta"
FULL = "full"

ROTULOS = {
    FLEX: "Flex",
    AGENCIA: "Agência",
    CORREIOS: "Correios",
    PROPRIO: "Envio próprio",
    COLETA: "Coleta",
    FULL: "Full",
}
# Os modos que o cadastro da Impressão conhece (o tipo da linha de `nf_impressao`).
DO_CADASTRO = frozenset({AGENCIA, CORREIOS, PROPRIO})

FONTE_PLATAFORMA = "plataforma"
FONTE_CADASTRO = "cadastro"

_ML = {
    flex_envio.ML_TIPO_FLEX: FLEX,
    "xd_drop_off": AGENCIA,
    "drop_off": CORREIOS,
    "cross_docking": COLETA,
    "fulfillment": FULL,
}
_AMAZON = {
    logistica_amazon_canal.CANAL_DBA: AGENCIA,
    logistica_amazon_canal.CANAL_PROPRIO: PROPRIO,
    logistica_amazon_canal.CANAL_FBA: FULL,
}


def _texto(valor: Any) -> str:
    return " ".join(str(valor or "").split())


def modo_da_plataforma(
    plataforma: Any,
    *,
    envio_tipo: str | None = None,
    envio_flex: bool | None = None,
    amazon_canal: str | None = None,
    meli_status: Mapping[str, Any] | None = None,
    servico_envio: str | None = None,
) -> tuple[str | None, str | None]:
    """(modo, detalhe) quando a plataforma disse como o pedido sai; (None, None) quando não.

    `detalhe` é o dado cru, para a tela mostrar de onde veio ("xd_drop_off", "91003 · Shopee
    Xpress", "SEDEX")."""
    tipo = _texto(envio_tipo)
    if envio_flex is True:
        return FLEX, tipo or None
    rotulo = _texto(getattr(plataforma, "value", plataforma)).lower()
    p = flex_envio.plataforma_flex(plataforma)
    if p == flex_envio.PLATAFORMA_ML:
        modo = _ML.get(tipo.lower())
        return (modo, tipo) if modo else (None, None)
    if p == flex_envio.PLATAFORMA_SHOPEE:
        if not tipo:
            return None, None
        return (CORREIOS if "correios" in tipo.lower() else AGENCIA), tipo
    if rotulo in logistica_rules._AMAZON_PLATAFORMAS:
        canal = amazon_canal or logistica_amazon_canal.classificar(
            dict(meli_status or {}), servico_envio
        )
        modo = _AMAZON.get(_texto(canal).lower())
        return (modo, _texto(servico_envio) or None) if modo else (None, None)
    return None, None


def modo_do_cadastro(tipo_impressao: str | None) -> str | None:
    """O tipo da Impressão cadastrada na conta, quando é um dos modos."""
    tipo = _texto(tipo_impressao).lower()
    return tipo if tipo in DO_CADASTRO else None


def envio_out(modo: str, detalhe: str | None, fonte: str) -> dict[str, Any]:
    return {"modo": modo, "nome": ROTULOS[modo], "detalhe": detalhe, "fonte": fonte}
