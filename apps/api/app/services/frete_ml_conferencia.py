"""Confere o frete que o Mercado Livre cobrou: bate com a tabela dele no dia da venda?

A diferença de frete do Reembolso é o frete COBRADO (fixado na venda) menos a cotação do
anúncio. Só que a cotação guardada é a da ÚLTIMA leitura do pedido
(`marketplace_financials._persist_snapshot` regrava a linha a cada releitura): quando ela cai
depois da venda, sobra uma diferença que o ML não deve. Em 18/12/2026 eram 33 das 36 aberturas
de frete paradas na fila. Por unidade, o ML cobra:

    frete = tabela (peso do pacote e preço do produto) menos o desconto (categoria do
            anúncio e reputação da conta), os dois como estavam no dia da venda

Por que a cotação relida fica menor que a cobrança:
- o ML trocou a tabela (18/12/2026, 13h: pacote de 8 a 9 kg de R$ 101,50 para R$ 88,90);
- o desconto da conta subiu com a reputação: de 15% para 25% nas malas (categoria MLB3128, que
  nunca passou disso em 5 contas e 3,4 mil vendas), de 40% para 50% no resto;
- a medida do anúncio foi corrigida (dezembro/2026: de 16,943 kg para 8,979 kg).

Nos dois primeiros a venda foi cobrada como as outras da época: não cabe um chamado por venda. Se
o desconto que o ML dá à categoria está certo é outra pergunta, uma só para todas as vendas, que
esta conferência não responde. No terceiro cabe: em setembro o ML devolveu parte dessas
diferenças, e a causa é uma por anúncio (quem junta as vendas é o `chamado_frete_ml`).

`Conferidor.conferir` só diz que a cobrança bate quando há PROVA; sem prova ou sem dado, o
chamado abre como sempre. As provas, medidas em 10 mil envios de junho a dezembro de 2026:

1. unidade abaixo de R$ 79: o ML cobra mais que a cotação e nega (`refunds_freight_sync`);
2. a cotação do próprio anúncio, na leitura mais perto da venda, já era o valor cobrado;
3. as vendas da época: outro anúncio com pacote igual ou mais leve e preço igual ou menor pagou
   a mesma tabela, e outra venda da conta teve o mesmo desconto. A vizinha de antes ou de
   depois tem de confirmar (cobrança errada é caso isolado: as duas vizinhas a desmentem) e
   pelo menos uma tem de ter sido cobrada igual à própria cotação.

Se o ML passar a cobrar de todo mundo acima da cotação, a última prova some em poucos dias
(`EPOCA`) e os chamados voltam a abrir, com `Conferencia.conta_inteira`: a causa não é do
anúncio, e um chamado da conta basta.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import IntegrationPlatform
from app.models.marketplace_financial import (
    MarketplaceOrderFinancial,
    MarketplaceOrderFreightReconciliation,
)
from app.services.refunds_freight_sync import ML_VENDA_MINIMA

SP = ZoneInfo("America/Sao_Paulo")
# A leitura da cotação que ainda fala do dia da venda.
PERTO = timedelta(days=3)
# As vendas em volta que contam como "da época". Com 5, 7, 10 ou 15 dias o resultado das 36
# aberturas de 18/12/2026 é o mesmo.
EPOCA = timedelta(days=10)
VENDA_MINIMA = Decimal(str(ML_VENDA_MINIMA))
_CENTAVO = Decimal("0.01")
_FOLGA = Decimal("0.05")  # arredondamento entre o cobrado e o cotado
_FOLGA_TAXA = Decimal("0.005")  # 15% x 25%: qualquer coisa menor que isto é arredondamento
_GRAMA = Decimal(1)
# Envio cobrado na modalidade barata (R$ 8,99 a R$ 11,99, com a cotação em R$ 80 ou mais) não
# diz nada da tabela: fica fora das vizinhas.
_MODALIDADE_BARATA = Decimal("0.6")


@dataclass(frozen=True)
class Cotacao:
    """A cotação do anúncio (`/shipping_options/free`) como estava em `lida_em`, por unidade."""

    lida_em: datetime
    tabela: Decimal
    desconto: Decimal  # 0.25 = 25%
    frete: Decimal  # tabela menos desconto
    peso: Decimal  # gramas que o anúncio declara (o cubado, se for maior)


@dataclass(frozen=True)
class Cobranca:
    """O que o ML cobrou num envio de um anúncio só (`/shipments/{id}/costs`), por unidade."""

    envio: str
    conta: str
    anuncio: str
    vendida_em: datetime
    preco: Decimal
    tabela: Decimal
    desconto: Decimal
    frete: Decimal
    peso: Decimal
    cotacao: Cotacao


@dataclass(frozen=True)
class Conferencia:
    bate: bool
    porque: str
    conta_inteira: bool = False  # as outras vendas foram cobradas igual: não é do anúncio


_Teste = Callable[[Cobranca], bool]


class Conferidor:
    """As cobranças e as cotações de frete do ML do período, prontas para conferir."""

    def __init__(self, cobrancas: Iterable[Cobranca], cotacoes: dict[str, list[Cotacao]]):
        self._cotacoes = cotacoes
        self._por_envio = {c.envio: c for c in cobrancas}
        self._vizinhas = [
            c
            for c in self._por_envio.values()
            if c.preco >= VENDA_MINIMA and c.tabela >= _MODALIDADE_BARATA * c.cotacao.tabela
        ]

    def conferir(self, envio: str | None) -> Conferencia:
        c = self._por_envio.get(envio or "")
        if c is None:
            return Conferencia(False, "sem os dados do envio no ML para conferir")
        if c.preco < VENDA_MINIMA:
            return Conferencia(
                True,
                f"unidade de {_reais(c.preco)}; abaixo de {_reais(VENDA_MINIMA)} o ML cobra mais "
                "que a cotação do anúncio e nega a diferença",
            )
        medida_antiga = None
        lida = self._cotacao_da_venda(c)
        if lida is not None and c.frete <= lida.frete + _FOLGA:
            if lida.peso <= c.cotacao.peso + _GRAMA:
                return Conferencia(
                    True,
                    f"em {_dia(lida.lida_em)} a cotação do anúncio já era {_reais(lida.frete)} por "
                    "unidade, o valor cobrado",
                )
            medida_antiga = lida

        bate, falta, conta_inteira = [], [], True
        if c.tabela > c.cotacao.tabela + _FOLGA:
            vizinha, cotada = self._era_a_tabela(c)
            if vizinha and cotada:
                bate.append(
                    f"a tabela do ML para esse pacote era {_reais(c.tabela)} (a cotação de hoje "
                    f"usa {_reais(c.cotacao.tabela)})"
                )
            else:
                conta_inteira &= vizinha
                falta.append(
                    f"o ML cobrou a tabela de {_reais(c.tabela)} (pacote de {_kg(c.peso)}) e a "
                    f"cotação do anúncio usa {_reais(c.cotacao.tabela)} ({_kg(c.cotacao.peso)})"
                )
        if c.desconto < c.cotacao.desconto - _FOLGA_TAXA:
            vizinha, cotada = self._era_o_desconto(c)
            if vizinha and cotada:
                bate.append(
                    f"o desconto da conta era {_por_cento(c.desconto)} (hoje é "
                    f"{_por_cento(c.cotacao.desconto)})"
                )
            else:
                conta_inteira &= vizinha
                falta.append(
                    f"o ML deu {_por_cento(c.desconto)} de desconto e a cotação do anúncio dá "
                    f"{_por_cento(c.cotacao.desconto)}"
                )
        if not falta:
            return Conferencia(
                True,
                "na data da venda " + " e ".join(bate)
                if bate
                else "por unidade, o cobrado não passa da cotação do anúncio",
            )
        if conta_inteira:
            falta.append("as outras vendas da época foram cobradas do mesmo jeito")
        elif medida_antiga is not None:
            falta.append(
                f"o anúncio declarava {_kg(medida_antiga.peso)} em {_dia(medida_antiga.lida_em)} "
                f"e hoje declara {_kg(c.cotacao.peso)}: a cobrança seguiu a medida antiga"
            )
        else:
            falta.append("nenhuma cotação nem outra venda da época explica")
        return Conferencia(False, "; ".join(falta), conta_inteira)

    def _cotacao_da_venda(self, c: Cobranca) -> Cotacao | None:
        """A leitura da cotação do anúncio mais perto da venda (de qualquer pedido dele)."""
        perto = [
            q for q in self._cotacoes.get(c.anuncio, ()) if abs(q.lida_em - c.vendida_em) <= PERTO
        ]
        return min(perto, key=lambda q: abs(q.lida_em - c.vendida_em), default=None)

    def _da_epoca(self, c: Cobranca) -> list[Cobranca]:
        return [
            v
            for v in self._vizinhas
            if v.envio != c.envio and abs(v.vendida_em - c.vendida_em) <= EPOCA
        ]

    def _era_a_tabela(self, c: Cobranca) -> tuple[bool, bool]:
        """(a venda vizinha pagou a mesma tabela, alguma cotação da época tinha essa tabela).
        A tabela só sobe com o peso e com o preço: se um pacote mais leve e mais barato pagou o
        mesmo, este não foi cobrado a mais. O peso é o menor entre o cobrado e o que o anúncio
        declara hoje, para a medida errada não provar a si mesma."""
        peso = min(c.peso, c.cotacao.peso)

        def prova(v: Cobranca) -> bool:
            return (
                v.anuncio != c.anuncio
                and v.peso <= peso + _GRAMA
                and v.preco <= c.preco
                and v.tabela >= c.tabela - _FOLGA
            )

        def desmente(v: Cobranca) -> bool:
            return v.peso >= peso - _GRAMA and v.preco >= c.preco and v.tabela < c.tabela - _FOLGA

        epoca = self._da_epoca(c)
        cotada = any(prova(v) and abs(v.tabela - v.cotacao.tabela) <= _FOLGA for v in epoca)
        # A tabela nova chega conta por conta: valem as vendas da própria conta, se houver.
        da_conta = [v for v in epoca if c.conta and v.conta == c.conta]
        if not any(prova(v) or desmente(v) for v in da_conta):
            da_conta = epoca
        return _vizinha_confirma(c, da_conta, prova, desmente), cotada

    def _era_o_desconto(self, c: Cobranca) -> tuple[bool, bool]:
        """(a venda vizinha teve o mesmo desconto, alguma cotação da época tinha esse desconto),
        só nas vendas da conta: ele muda com a reputação dela. Não separa por categoria: a mala
        (25%) prova a frasqueira (50%) cobrada a 25%. Em novembro/2026 quatro dessas viraram
        chamado, e o ML não devolveu nenhuma."""

        def prova(v: Cobranca) -> bool:
            return v.anuncio != c.anuncio and abs(v.desconto - c.desconto) < _FOLGA_TAXA

        def desmente(v: Cobranca) -> bool:
            return abs(v.desconto - c.cotacao.desconto) < _FOLGA_TAXA

        da_conta = [v for v in self._da_epoca(c) if c.conta and v.conta == c.conta]
        cotada = any(
            prova(v) and abs(v.desconto - v.cotacao.desconto) < _FOLGA_TAXA for v in da_conta
        )
        return _vizinha_confirma(c, da_conta, prova, desmente), cotada


def _vizinha_confirma(c: Cobranca, vendas: list[Cobranca], prova: _Teste, desmente: _Teste) -> bool:
    """Das vendas que dizem alguma coisa, a última antes desta ou a primeira depois prova."""
    dizem = [v for v in vendas if prova(v) or desmente(v)]
    antes = [v for v in dizem if v.vendida_em <= c.vendida_em]
    depois = [v for v in dizem if v.vendida_em > c.vendida_em]
    return bool(
        (antes and prova(max(antes, key=lambda v: v.vendida_em)))
        or (depois and prova(min(depois, key=lambda v: v.vendida_em)))
    )


# ─── leitura do que o DaVinci já guarda ────────────────────────────────────


async def carregar(session: AsyncSession, *, vendas_desde: datetime) -> Conferidor:
    """O que confere as vendas a partir de `vendas_desde` (lê a `EPOCA` antes delas também).
    `created_at` da linha é a hora da última leitura, sempre depois da venda."""
    fr, fin = MarketplaceOrderFreightReconciliation, MarketplaceOrderFinancial
    linhas = (
        await session.execute(
            select(
                fr.shipping_id,
                fr.seller_id,
                fr.marketplace_item_id,
                fr.fetched_at,
                fr.raw[("shipment_costs", "senders", "0")].label("custo"),
                fr.raw["shipment_items"].label("itens"),
                fr.raw[("shipping_options_free", "coverage", "all_country")].label("cotacao"),
                fin.raw[("order", "date_created")].astext.label("vendida_em"),
                fin.raw[("order", "order_items", "0", "unit_price")].astext.label("preco"),
            )
            .join(fin, fin.id == fr.order_financial_id)
            .where(fr.platform == IntegrationPlatform.ML, fr.created_at >= vendas_desde - EPOCA)
            .order_by(fr.fetched_at.asc().nulls_first())  # envio lido duas vezes: vale a última
        )
    ).all()
    cotacoes: dict[str, list[Cotacao]] = defaultdict(list)
    cobrancas: list[Cobranca] = []
    for linha in linhas:
        cotacao = _cotacao(linha.cotacao, linha.fetched_at)
        if cotacao is None or not linha.marketplace_item_id:
            continue
        cotacoes[linha.marketplace_item_id].append(cotacao)
        cobranca = _cobranca(linha, cotacao)
        if cobranca is not None:
            cobrancas.append(cobranca)
    return Conferidor(cobrancas, cotacoes)


def _cotacao(raw: Any, lida_em: datetime | None) -> Cotacao | None:
    if not isinstance(raw, dict) or lida_em is None:
        return None
    frete, peso = _dec(raw.get("list_cost")), _dec(raw.get("billable_weight"))
    if not frete or frete < 0 or not peso:
        return None
    desconto = raw.get("discount")
    desconto = desconto if isinstance(desconto, dict) else {}
    # `promoted_amount` é a tabela cheia; sem desconto o ML manda 0.
    tabela = _dec(desconto.get("promoted_amount"))
    if not tabela or tabela < frete:
        taxa = _dec(desconto.get("rate")) or Decimal(0)
        tabela = frete / (1 - taxa) if 0 < taxa < 1 else frete
    return Cotacao(
        lida_em=lida_em,
        tabela=tabela.quantize(_CENTAVO),
        desconto=(1 - frete / tabela).quantize(_CENTAVO),
        frete=frete,
        peso=peso,
    )


def _cobranca(linha: Any, cotacao: Cotacao) -> Cobranca | None:
    """None = não dá para conferir: carrinho com mais de um anúncio (o custo é do envio
    inteiro), envio sem custo lido, venda sem data ou sem preço."""
    custo = linha.custo if isinstance(linha.custo, dict) else {}
    itens = [i for i in linha.itens if isinstance(i, dict)] if isinstance(linha.itens, list) else []
    if not linha.shipping_id or {i.get("item_id") for i in itens} != {linha.marketplace_item_id}:
        return None
    cobrado, desconto = _dec(custo.get("cost")), _dec(custo.get("save"))
    preco, vendida_em = _dec(linha.preco), _quando(linha.vendida_em)
    peso = max(_peso(i.get("dimensions")) for i in itens)
    if not cobrado or cobrado < 0 or desconto is None or preco is None or vendida_em is None:
        return None
    if not peso:
        return None
    unidades = sum((_dec(i.get("quantity")) or Decimal(1) for i in itens), Decimal(0))
    cheio = cobrado + desconto
    return Cobranca(
        envio=linha.shipping_id,
        conta=linha.seller_id or "",
        anuncio=linha.marketplace_item_id,
        vendida_em=vendida_em,
        preco=preco,
        tabela=(cheio / unidades).quantize(_CENTAVO),
        desconto=(desconto / cheio).quantize(_CENTAVO),
        frete=(cobrado / unidades).quantize(_CENTAVO),
        peso=peso,
        cotacao=cotacao,
    )


def _peso(medidas: Any) -> Decimal:
    """Gramas que o ML cobra: o maior entre o peso e o cubado (cm³ ÷ 6)."""
    m = medidas if isinstance(medidas, dict) else {}
    lados = [_dec(m.get(k)) or Decimal(0) for k in ("length", "width", "height")]
    return max(_dec(m.get("weight")) or Decimal(0), lados[0] * lados[1] * lados[2] / 6)


def _dec(v: Any) -> Decimal | None:
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def _quando(v: str | None) -> datetime | None:
    try:
        d = datetime.fromisoformat(v or "")
    except ValueError:
        return None
    return d if d.tzinfo is not None else None


# ─── texto ─────────────────────────────────────────────────────────────────


def _reais(v: Decimal) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _kg(gramas: Decimal) -> str:
    """8979 → "8,979 kg"; 7000 → "7 kg"."""
    return f"{(gramas / 1000).quantize(Decimal('0.001')).normalize():f} kg".replace(".", ",")


def _por_cento(taxa: Decimal) -> str:
    return f"{int(taxa * 100)}%"


def _dia(d: datetime) -> str:
    return d.astimezone(SP).strftime("%d/%m")
