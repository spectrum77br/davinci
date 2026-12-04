"""Vendas da Conferência no Mercado Livre e na Amazon: os pedidos do Bling.

Decisão do dono (04/12/2026, M-423): "Vendas" do ML e da Amazon = o valor do
PEDIDO, um a um, igual à aba Faturamento — os pedidos da loja na semana que o
DaVinci já espelha em `davinci.bling_orders` (uma linha por item). Até então era
o preço de tabela dos itens, sem os descontos (07/10/2026). Nenhuma chamada a
API: só leitura do banco.

  • Loja: `bling_orders.loja` = o `bling_loja_id` da conta (lista de contas da
    Conferência).
  • Semana: o dia do pedido no fuso de Brasília (`bling_orders.data`), a
    mesma data que a aba Faturamento usa.
  • Pedidos e valor: vendas.itens_vendidos — só as situações que contam no
    Faturamento na hora da coleta (por isso refazer uma semana antiga pode dar
    outro número: o pedido cancelado depois sai); o total do pedido, dividido
    entre os itens na proporção do preço deles. Pedido sem valor conta R$ 0,00
    e a semana ganha um aviso.
  • Itens: agrupados pelo SKU da linha (`item_codigo`), que é o SKU do
    DaVinci; `item_id` = o SKU. Linha sem SKU vira "(sem SKU) <descrição>" —
    o eletro dela sai pelo nome (classificacao.TITULO_ELETRO).
  • Eletro: a marca `eletro` de cada item é a lista do DaVinci pelo SKU
    (classificacao.eletro_por_sku: SKU `u…`, categoria do Bling "Eletro…" ou
    segmento Eletro). O cálculo refaz pelo SKU a cada "Recalcular"; a marca
    fica nos dados para conferência.

Zero só quando dá para confiar nele (o "—" quer dizer "não veio"; falha do
Bling nunca vira R$ 0,00):

  • Espelho parado: semana que termina DEPOIS do último pedido do espelho
    inteiro (de qualquer loja — o DaVinci recebe centenas por dia) fica SEM
    Vendas ("—", a coleta vira `parcial`) com aviso: o webhook/token do Bling
    parou e somar daria menos que o real.
  • Loja que o espelho não conhece (nenhum pedido dela, nunca — loja errada
    ou digitada errado em Contas): nenhuma semana tem Vendas ("—") e a loja
    ganha o aviso para conferir a loja ligada.
  • Loja conhecida sem pedido nas semanas da rodada: R$ 0,00 (pode ser loja
    parada), mas com aviso dizendo a data do último pedido dela.
  • Semana do relatório (S1) zerada com pedido nas anteriores: R$ 0,00 com
    aviso para conferir o espelho.
Fora isso, semana sem pedido = R$ 0,00 de verdade. Erro de banco sobe (a
coleta da loja vira `erro`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder
from app.services.conferencia_shopee import classificacao, vendas
from app.services.conferencia_shopee.coletores import Semana
from app.services.conferencia_shopee.periodos import FUSO

# O pedido cancelado não conta como "o último da loja" no aviso de loja sem
# venda. "excluido" é a marca do DaVinci para o pedido apagado no Bling.
SITUACOES_FORA = ("12", "excluido")
SEM_SKU = "(sem SKU)"
_CENTAVO = Decimal("0.01")


def _dinheiro(v: Decimal) -> float:
    return float(v.quantize(_CENTAVO))


def _semana_do_dia(dia: date, semanas: Sequence[Semana]) -> Semana | None:
    for s in semanas:
        if s.inicio <= dia <= s.fim:
            return s
    return None


def _plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def _dia_brt(quando: datetime | None) -> date | None:
    return None if quando is None else quando.astimezone(FUSO).date()


def _ddmmaaaa(dia: date) -> str:
    return dia.strftime("%d/%m/%Y")


def _nao_cancelado() -> Any:
    return func.coalesce(BlingOrder.situacao, "").not_in(SITUACOES_FORA)


async def ultimo_dia_do_espelho(session: AsyncSession) -> date | None:
    """O dia (Brasília) do pedido mais novo do espelho do Bling, de QUALQUER
    loja (índice em `data`). None = espelho vazio."""
    return _dia_brt((await session.execute(select(func.max(BlingOrder.data)))).scalar())


async def _ultimo_da_loja(session: AsyncSession, loja: str) -> tuple[bool, date | None]:
    """(a loja tem alguma linha no espelho?, dia do último pedido NÃO cancelado)."""
    linhas, ultimo = (
        await session.execute(
            select(
                func.count(),
                func.max(case((_nao_cancelado(), BlingOrder.data))),
            ).where(BlingOrder.loja == loja)
        )
    ).one()
    return bool(linhas), _dia_brt(ultimo)


async def vendas_por_semana(
    session: AsyncSession,
    loja: str,
    semanas: Sequence[Semana],
    *,
    marcar_eletro: bool = True,
    avisos_loja: list[str] | None = None,
) -> dict[Semana, dict[str, Any]]:
    """{semana: {"vendas": {"valor", "pedidos"}, "vendas_itens": [...],
    "avisos": [...]}} de cada semana pedida. Semana em que não dá para confiar
    no zero (espelho parado, loja que o espelho não conhece) vem SEM "vendas" e
    "vendas_itens" — só os avisos (o relatório mostra "—").
    `marcar_eletro=False` (conta de Mala) não consulta a lista de eletro.
    Os avisos da LOJA (não de uma semana) vão para `avisos_loja`; sem a lista,
    entram nos da primeira semana."""
    if not semanas:
        return {}
    loja = str(loja).strip()
    da_loja: list[str] = [] if avisos_loja is None else avisos_loja
    linhas = await vendas.itens_vendidos(
        session, [loja], min(s.inicio for s in semanas), max(s.fim for s in semanas)
    )

    valor: dict[Semana, Decimal] = defaultdict(Decimal)
    pedidos: dict[Semana, set[str]] = defaultdict(set)
    sem_valor: dict[Semana, set[str]] = defaultdict(set)
    sem_sku: dict[Semana, int] = defaultdict(int)
    # (semana, item_id) → agregados do item.
    itens: dict[Semana, dict[str, dict[str, Any]]] = defaultdict(dict)
    for linha in linhas:
        semana = _semana_do_dia(linha.dia, semanas)
        if semana is None:
            continue  # dia fora das semanas (parcial de quarta: qua–sáb de cada semana)
        if linha.total is None:
            sem_valor[semana].add(linha.pedido)
        if linha.sku:
            item_id = linha.sku
        else:
            sem_sku[semana] += 1
            item_id = f"{SEM_SKU} {linha.nome or ''}".strip()[:120]
        item = itens[semana].get(item_id)
        if item is None:
            item = {"item_id": item_id, "sku": linha.sku, "nome": linha.nome,
                    "valor": Decimal(0), "pedidos": set(), "unidades": 0}
            itens[semana][item_id] = item
        elif not item["nome"] and linha.nome:
            item["nome"] = linha.nome
        item["valor"] += linha.valor
        item["pedidos"].add(linha.pedido)
        item["unidades"] += linha.unidades
        valor[semana] += linha.valor
        pedidos[semana].add(linha.pedido)

    eletro: dict[str, bool] = {}
    if marcar_eletro:
        eletro = await classificacao.eletro_por_sku(
            session, (it["sku"] for por_item in itens.values() for it in por_item.values())
        )

    # Semana em que o zero não é confiável → sem Vendas, com o porquê ("" = o
    # porquê vai nos avisos da loja).
    sem_numero: dict[Semana, str] = {}
    ultimo_espelho = await ultimo_dia_do_espelho(session)
    for s in semanas:
        if ultimo_espelho is None:
            sem_numero[s] = "Vendas: o espelho do Bling no DaVinci está vazio — semana sem Vendas"
        elif s.fim > ultimo_espelho:
            sem_numero[s] = (
                "Vendas: o espelho do Bling no DaVinci não tem pedido nenhum (de loja nenhuma) "
                f"depois de {_ddmmaaaa(ultimo_espelho)} — semana sem Vendas (conferir a "
                "sincronização do Bling)"
            )
    confiaveis = [s for s in semanas if s not in sem_numero]
    s1_zerada: str | None = None
    if confiaveis and not any(pedidos[s] for s in confiaveis):
        conhecida, ultimo_loja = await _ultimo_da_loja(session, loja)
        if not conhecida:
            sem_numero.update(dict.fromkeys(confiaveis, ""))
            da_loja.append(
                f"Vendas: a loja do Bling {loja} não tem nenhum pedido no DaVinci — confira a "
                "loja ligada em Contas (Vendas não coletadas)"
            )
        else:
            ultimo = (
                f"o último é de {_ddmmaaaa(ultimo_loja)}"
                if ultimo_loja
                else "a loja só tem pedidos cancelados"
            )
            da_loja.append(
                f"Vendas: nenhum pedido da loja do Bling {loja} nas semanas da conferência "
                f"({ultimo}) — confira a loja ligada em Contas e o espelho do Bling"
            )
    elif semanas[0] in confiaveis and not pedidos[semanas[0]]:
        s1_zerada = (
            "Vendas: nenhum pedido desta loja do Bling na semana, mas houve nas anteriores — "
            "confira o espelho do Bling"
        )

    saida: dict[Semana, dict[str, Any]] = {}
    for s in semanas:
        if s in sem_numero:
            saida[s] = {"avisos": [sem_numero[s]] if sem_numero[s] else []}
            continue
        lista = []
        for it in sorted(itens[s].values(), key=lambda x: (-x["valor"], x["item_id"])):
            item = {
                "item_id": it["item_id"],
                "nome": it["nome"],
                "valor": _dinheiro(it["valor"]),
                "pedidos": len(it["pedidos"]),
                "unidades": it["unidades"],
            }
            if it["sku"]:
                item["sku"] = it["sku"]
                chave = it["sku"].strip().lower()
                if chave in eletro:
                    item["eletro"] = eletro[chave]
            lista.append(item)
        avisos = []
        if sem_valor[s]:
            avisos.append(
                f"Vendas: {_plural(len(sem_valor[s]), 'pedido', 'pedidos')} sem valor "
                "(contados como R$ 0,00)"
            )
        if sem_sku[s]:
            avisos.append(
                f"Vendas: {_plural(sem_sku[s], 'linha', 'linhas')} sem SKU no Bling — o eletro "
                "dessas sai pelo nome do produto"
            )
        if s1_zerada and s == semanas[0]:
            avisos.append(s1_zerada)
        saida[s] = {
            "vendas": {"valor": _dinheiro(valor[s]), "pedidos": len(pedidos[s])},
            "vendas_itens": lista,
            "avisos": avisos,
        }
    if avisos_loja is None and da_loja:
        saida[semanas[0]]["avisos"][:0] = da_loja
    return saida
