# ruff: noqa: S608 — só o schema das settings entra no texto da consulta
"""Financeiro › Valuation › aba Dashboard (M-1062 e M-1063, Prévia 156; o dono aprovou em 17/12).

GET /api/financeiro/valuation/dashboard (routers/financeiro): Faturamento, Rentabilidade, % vendido
do estoque e Meses para vender o estoque, por dia ou por mês, com filtro (Plataforma, Centro de
custo, Produto) e comparativo (até 5 séries de maior faturamento + "Outros").

A RÉGUA é a da Margem operacional do Resumo (routers/financeiro._agg_sql, que não muda): os pedidos
de `bling_orders` nas situações _VAL_SIT_MARGEM, sem as lojas _VAL_IGNORED_STORES, pela data do
pedido em São Paulo. Faturamento = COALESCE(NULLIF(valorbase, 0), total); Rentabilidade =
Faturamento − (preço de custo × quantidade + frete + comissão); % = Rentabilidade ÷ Faturamento. O
pedido de vários itens é rateado pelo peso itemvalor × quantidade (a regra da migration 0113); sem
itemvalor, partes iguais. Pedidos = bling_id distintos.

Cada item fica na plataforma do pedido (o código do cadastro, plataformas.codigo_da_plataforma), no
centro de custo do código (centro_custo_acesso.centros_em_lotes, a regra da M-982) e no PRODUTO: a
Descrição do Estoque (custo_do_estoque.nomes_dos_codigos; sem ela, a descrição do item) sem cor, kit
e salvado (`produto_base`). O pedido conta para o 1º item que não é Acessório.

O ESTOQUE QUE SOBROU é o do Estoque do DaVinci no fim do período (services/valuation_estoque_erp);
o desconhecido soma 0. Antes de 03/12/2026 (o Estoque copiava o Bling) ou com o ERP fora, null.
% vendido = custo vendido ÷ (custo vendido + estoque) × 100 (até 100%); Meses para vender = estoque
÷ (custo vendido ÷ meses), meses = dias ÷ 30,4 (no mínimo 1).

A soma das vendas por HORA do dia (M-1063, `horario`) lê as vendas que o ERP lê direto das contas
(POST /api/erp-local/store-sales/por-hora) e usa as MESMAS séries.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services import centro_custo_acesso, custo_do_estoque, pedidos_consulta
from app.services.plataformas import (
    codigo_da_plataforma,
    nome_da_plataforma,
    ordem_da_plataforma,
    plataformas_do_cadastro,
)
from app.services.valuation_estoque_erp import DESDE, valores_do_estoque

ZONA = ZoneInfo("America/Sao_Paulo")
AGRUPAR = ("dia", "mes")
DIMENSOES = ("plataforma", "centro", "produto")
SERIES_MAX = 5
DIAS_PADRAO = 30
DIAS_MAX = 731  # dois anos: o bastante para o Mês, sem ler a base inteira
DIAS_POR_MES = Decimal("30.4")
CHAVE_TOTAL = "total"
CHAVE_OUTROS = "outros"
SEM_PLATAFORMA = "Sem plataforma"
SEM_CENTRO = "Sem centro de custo"
SEM_PRODUTO = "Sem produto"
ROTA_POR_HORA = "/api/erp-local/store-sales/por-hora"


class FiltroInvalidoError(ValueError):
    """O que a tela mandou não serve (data fora do formato, período invertido ou longo demais)."""


class CentroIndisponivelError(Exception):
    """A leitura do centro de custo dos códigos falhou (a rota responde 503, nunca "sem centro")."""


@dataclass(frozen=True)
class Filtros:
    inicio: date
    fim: date
    agrupar: str = "dia"
    comparar: tuple[str, ...] = ()
    plataformas: frozenset[str] | None = None
    centros: frozenset[str] | None = None
    produtos: frozenset[str] | None = None

    @property
    def dias(self) -> int:
        return (self.fim - self.inicio).days + 1

    @property
    def meses(self) -> Decimal:
        return max(Decimal(1), Decimal(self.dias) / DIAS_POR_MES)


def hoje() -> date:
    return datetime.now(ZONA).date()


def _data(valor: str | None, nome: str) -> date | None:
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        raise FiltroInvalidoError(f"{nome}: use AAAA-MM-DD.") from None


def _lista(valores: Iterable[str] | None) -> frozenset[str] | None:
    if valores is None:
        return None
    saida = frozenset(str(v).strip() for v in valores if v is not None)
    return saida or None


def filtros(
    inicio: str | None = None,
    fim: str | None = None,
    agrupar: str | None = "dia",
    comparar: Sequence[str] | None = None,
    plataformas: Sequence[str] | None = None,
    centros: Sequence[str] | None = None,
    produtos: Sequence[str] | None = None,
    dia_de_hoje: date | None = None,
) -> Filtros:
    """Os parâmetros das duas rotas. Sem datas: os últimos 30 dias (até hoje, em São Paulo)."""
    fim_d = _data(fim, "fim") or (dia_de_hoje or hoje())
    inicio_d = _data(inicio, "inicio") or (fim_d - timedelta(days=DIAS_PADRAO - 1))
    if inicio_d > fim_d:
        raise FiltroInvalidoError("O início vem depois do fim.")
    if (fim_d - inicio_d).days + 1 > DIAS_MAX:
        raise FiltroInvalidoError(f"Escolha um período de até {DIAS_MAX} dias.")
    agrupar = agrupar or "dia"
    if agrupar not in AGRUPAR:
        raise FiltroInvalidoError("Agrupar: dia ou mes.")
    dims: list[str] = []
    for d in comparar or ():
        d = str(d).strip()
        if d not in DIMENSOES:
            raise FiltroInvalidoError("Comparar: plataforma, centro ou produto.")
        if d not in dims:
            dims.append(d)
    plats = _lista(plataformas)
    if plats is not None:
        plats = frozenset(codigo_da_plataforma(p) for p in plats)
    return Filtros(
        inicio=inicio_d,
        fim=fim_d,
        agrupar=agrupar,
        comparar=tuple(dims),
        plataformas=plats,
        centros=_lista(centros),
        produtos=_lista(produtos),
    )


# ------------------------------------------------------------- o produto sem cor, kit e salvado

_SALVADOS = re.compile(r"\b(?:AVULSO|SALVADO|SUCATA)\b", re.IGNORECASE)


def produto_base(nome: str | None) -> str:
    """O produto sem cor, kit e salvado: corta depois de " + " e de " - ", tira AVULSO, SALVADO e
    SUCATA e o "*" do fim. "Uranyx F109S 24.256 - Preto" → "Uranyx F109S 24.256"; "Uranyx A17 +
    Capa" → "Uranyx A17". Uma função só (o Dashboard e a soma por hora)."""
    texto = " ".join(str(nome or "").split())
    for corte in (" + ", " - "):
        i = texto.find(corte)
        if i >= 0:
            texto = texto[:i]
    texto = " ".join(_SALVADOS.sub(" ", texto).split())
    return texto.rstrip("*").strip()


def acessorio(categoria: str | None) -> bool:
    """Categoria que começa por "Acessório" (o pedido não conta para ela)."""
    return str(categoria or "").strip().lower().startswith(("acessório", "acessorio"))


# ------------------------------------------------------------------ os itens do período


@dataclass
class Dimensoes:
    plataforma: str
    plataforma_nome: str
    centro: str
    centro_nome: str
    produto: str

    def valor(self, dim: str) -> tuple[str, str]:
        """(chave, nome) de uma dimensão."""
        if dim == "plataforma":
            return self.plataforma, self.plataforma_nome
        if dim == "centro":
            return self.centro, self.centro_nome
        return self.produto, self.produto


@dataclass
class Item:
    bling_id: int | None
    dia: date
    dims: Dimensoes
    faturamento: Decimal
    rentabilidade: Decimal
    custo_vendido: Decimal
    principal: bool = False  # o item para quem o pedido conta


def passa(f: Filtros, d: Dimensoes) -> bool:
    return (
        (f.plataformas is None or d.plataforma in f.plataformas)
        and (f.centros is None or d.centro in f.centros)
        and (f.produtos is None or d.produto in f.produtos)
    )


def chave_e_nome(f: Filtros, d: Dimensoes) -> tuple[str, str]:
    """A série de um item: "total" sem Comparar; senão as dimensões na ordem escolhida (chave
    "produto=…|plataforma=…", nome "Uranyx A17 Pro Max 12.128 · Shopee")."""
    if not f.comparar:
        return CHAVE_TOTAL, "Total"
    partes = [(dim, *d.valor(dim)) for dim in f.comparar]
    return (
        "|".join(f"{dim}={chave}" for dim, chave, _ in partes),
        " · ".join(nome for _, _, nome in partes),
    )


def _sql_itens() -> str:
    schema = get_settings().database_schema
    bo, stores = f'"{schema}".bling_orders', f'"{schema}".stores'
    # Só o schema das settings entra no texto; o resto vai como parâmetro.
    return f"""
WITH bo_base AS (
    SELECT bo.bling_id, bo.numero, bo.item_index, bo.itemvalor, bo.item_quantidade,
           bo.preco_custo, bo.custofrete, bo.taxacomissao, bo.item_codigo, bo.item_descricao,
           bo.categoria_nome, bo.loja,
           (bo.data AT TIME ZONE 'America/Sao_Paulo')::date AS dia,
           COALESCE(NULLIF(bo.valorbase, 0), bo.total) AS valorbase_eff
    FROM {bo} bo
    WHERE (bo.data AT TIME ZONE 'America/Sao_Paulo')::date >= :inicio
      AND (bo.data AT TIME ZONE 'America/Sao_Paulo')::date <= :fim
      AND COALESCE(bo.loja, '') <> ALL(:ignored_stores)
      AND bo.situacao = ANY(:sit_margem)
),
order_totals AS (
    SELECT numero,
           COUNT(*) AS n_itens,
           SUM(COALESCE(itemvalor, 0) * COALESCE(item_quantidade, 1)) AS peso_total
    FROM bo_base
    WHERE (item_index > 0 OR (item_index = 0 AND itemvalor IS NOT NULL))
      AND valorbase_eff > 0
    GROUP BY numero
)
SELECT b.bling_id, b.item_index, b.dia, b.item_codigo, b.item_descricao, b.categoria_nome,
       NULLIF(TRIM(l.marketplace::text), '') AS marketplace,
       b.valorbase_eff, b.custofrete, b.taxacomissao,
       COALESCE(b.preco_custo, 0)::numeric * COALESCE(b.item_quantidade, 0) AS custo_vendido,
       CASE
           WHEN COALESCE(ot.n_itens, 1) = 1 THEN 1::numeric
           WHEN ot.peso_total > 0 AND b.itemvalor IS NOT NULL
               THEN (b.itemvalor * COALESCE(b.item_quantidade, 1)) / ot.peso_total
           ELSE 1::numeric / COALESCE(ot.n_itens, 1)
       END AS fator
FROM bo_base b
LEFT JOIN order_totals ot ON ot.numero = b.numero
LEFT JOIN {stores} l ON l.bling_store_id::text = b.loja
WHERE b.valorbase_eff > 0
ORDER BY b.bling_id, b.item_index
"""


def _dec(v: Any) -> Decimal:
    return Decimal(str(v)) if v is not None else Decimal(0)


async def _centros(session: AsyncSession, codigos: Iterable[str]) -> dict[str, tuple[str, str]]:
    """{código: (id, nome) do centro de custo}; sem centro fica de fora."""
    try:
        achados = await centro_custo_acesso.centros_em_lotes(session, codigos)
    except Exception as e:  # noqa: BLE001 — num savepoint: a sessão de quem chamou segue boa
        raise CentroIndisponivelError(type(e).__name__) from e
    return {c: (str(cc.id), cc.nome) for c, cc in achados.items() if cc is not None}


async def dimensoes_dos_codigos(
    session: AsyncSession, codigos: Iterable[str]
) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """(nome do Estoque por código, centro por código), uma leitura para a lista toda."""
    lista = sorted({c.strip() for c in codigos if isinstance(c, str) and c.strip()})
    if not lista:
        return {}, {}
    nomes = await custo_do_estoque.nomes_dos_codigos(session, lista)
    return nomes, await _centros(session, lista)


def dimensoes(
    plataforma: Any,
    codigo: str | None,
    descricao: str | None,
    nomes: dict[str, str],
    centros: dict[str, tuple[str, str]],
    plataformas: list[dict[str, Any]],
) -> Dimensoes:
    plat = codigo_da_plataforma(plataforma)
    cod = (codigo or "").strip()
    centro = centros.get(cod)
    produto = produto_base(nomes.get(cod) or descricao) or SEM_PRODUTO
    return Dimensoes(
        plataforma=plat,
        plataforma_nome=nome_da_plataforma(plat, plataformas) if plat else SEM_PLATAFORMA,
        centro=centro[0] if centro else "",
        centro_nome=centro[1] if centro else SEM_CENTRO,
        produto=produto,
    )


async def itens_do_periodo(
    session: AsyncSession, f: Filtros, plataformas: list[dict[str, Any]]
) -> list[Item]:
    """Os itens dos pedidos do período (sem filtro), com as dimensões e o valor rateado."""
    from app.routers.financeiro import _VAL_IGNORED_STORES, _VAL_SIT_MARGEM

    linhas = (
        (
            await session.execute(
                text(_sql_itens()),
                {
                    "inicio": f.inicio,
                    "fim": f.fim,
                    "ignored_stores": _VAL_IGNORED_STORES,
                    "sit_margem": _VAL_SIT_MARGEM,
                },
            )
        )
        .mappings()
        .all()
    )
    nomes, centros = await dimensoes_dos_codigos(session, (r["item_codigo"] for r in linhas))
    itens: list[Item] = []
    por_pedido: dict[Any, list[tuple[Item, bool]]] = defaultdict(list)
    for r in linhas:
        fator = _dec(r["fator"])
        fat = _dec(r["valorbase_eff"]) * fator
        custo_vendido = _dec(r["custo_vendido"])
        custo = custo_vendido + _dec(r["custofrete"]) * fator + _dec(r["taxacomissao"]) * fator
        item = Item(
            bling_id=r["bling_id"],
            dia=r["dia"],
            dims=dimensoes(
                r["marketplace"], r["item_codigo"], r["item_descricao"], nomes, centros, plataformas
            ),
            faturamento=fat,
            rentabilidade=fat - custo,
            custo_vendido=custo_vendido,
        )
        itens.append(item)
        por_pedido[r["bling_id"]].append((item, acessorio(r["categoria_nome"])))
    # O pedido conta para o 1º item (item_index) que não é Acessório; todos Acessório: o 1º.
    for lista in por_pedido.values():
        escolhido = next((i for i, ac in lista if not ac), lista[0][0])
        escolhido.principal = True
    return itens


# ------------------------------------------------------------------ as séries


@dataclass
class Serie:
    chave: str
    nome: str
    faturamento: Decimal = Decimal(0)
    rentabilidade: Decimal = Decimal(0)
    custo_vendido: Decimal = Decimal(0)
    pedidos: int = 0
    # A parte do estoque: (produto, centro) da série (None = qualquer um).
    produto: str | None = None
    centro: str | None = None
    pontos: dict[date, list] = field(default_factory=dict)


def series_do_periodo(itens: Sequence[Item], f: Filtros) -> list[tuple[str, str]]:
    """As séries do período, filtros e Comparar: [(chave, nome)], as 5 de maior faturamento e,
    havendo mais, ("outros", "Outros"). Sem Comparar, só ("total", "Total"). A rota /horario usa
    esta mesma lista (a mesma chave e o mesmo nome)."""
    if not f.comparar:
        return [(CHAVE_TOTAL, "Total")]
    soma: dict[str, Decimal] = defaultdict(Decimal)
    nomes: dict[str, str] = {}
    for it in itens:
        if not passa(f, it.dims):
            continue
        chave, nome = chave_e_nome(f, it.dims)
        soma[chave] += it.faturamento
        nomes[chave] = nome
    ordem = sorted(soma, key=lambda c: (-soma[c], nomes[c].casefold(), c))
    saida = [(c, nomes[c]) for c in ordem[:SERIES_MAX]]
    if len(ordem) > SERIES_MAX:
        saida.append((CHAVE_OUTROS, "Outros"))
    return saida


def _balde(f: Filtros, dia: date) -> date:
    return dia.replace(day=1) if f.agrupar == "mes" else dia


def _baldes(f: Filtros) -> list[date]:
    saida, dia = [], f.inicio
    while dia <= f.fim:
        b = _balde(f, dia)
        if not saida or saida[-1] != b:
            saida.append(b)
        dia += timedelta(days=1)
    return saida


def _r2(v: Decimal | float | None) -> float | None:
    return None if v is None else round(float(v), 2)


def indicadores(
    faturamento: Decimal,
    rentabilidade: Decimal,
    custo_vendido: Decimal,
    estoque: Decimal | None,
    pedidos: int,
    meses: Decimal,
) -> dict[str, Any]:
    pct_vendido = meses_vender = None
    if estoque is not None and custo_vendido > 0:
        pct_vendido = min(Decimal(100), custo_vendido / (custo_vendido + estoque) * 100)
        meses_vender = estoque / (custo_vendido / meses)
    return {
        "faturamento": _r2(faturamento),
        "rentabilidade": _r2(rentabilidade),
        "rentabilidade_pct": _r2(rentabilidade / faturamento * 100) if faturamento else None,
        "custo_vendido": _r2(custo_vendido),
        "estoque_fim": _r2(estoque),
        "pct_vendido": _r2(pct_vendido),
        "meses_para_vender": _r2(meses_vender),
        "pedidos": pedidos,
    }


# ------------------------------------------------------------------ o estoque que sobrou


@dataclass
class Estoque:
    """O estoque do fim do período por número, já com o produto e o centro de cada um."""

    valores: dict[str, Decimal]  # o desconhecido já como 0
    produto: dict[str, str]
    centro: dict[str, str]

    def soma(self, f: Filtros, produto: str | None = None, centro: str | None = None) -> Decimal:
        total = Decimal(0)
        for n, v in self.valores.items():
            p, c = self.produto.get(n, SEM_PRODUTO), self.centro.get(n, "")
            if f.produtos is not None and p not in f.produtos:
                continue
            if f.centros is not None and c not in f.centros:
                continue
            if produto is not None and p != produto:
                continue
            if centro is not None and c != centro:
                continue
            total += v
        return total


async def estoque_do_fim(session: AsyncSession, f: Filtros) -> Estoque | None:
    """None: o fim é de antes de 03/12/2026 ou o ERP não respondeu."""
    if f.fim < DESDE:
        return None
    lidos = await valores_do_estoque(f.fim)
    if lidos is None:
        return None
    nomes, centros = await dimensoes_dos_codigos(session, lidos.keys())
    produto = {n: produto_base(nomes.get(n)) or SEM_PRODUTO for n in lidos}
    centro = {n: centros[n][0] for n in lidos if n in centros}
    return Estoque({n: v or Decimal(0) for n, v in lidos.items()}, produto, centro)


# ------------------------------------------------------------------ o Dashboard


def _opcoes(itens: Sequence[Item], plataformas: list[dict[str, Any]]) -> dict[str, Any]:
    plats = {it.dims.plataforma: it.dims.plataforma_nome for it in itens}
    centros = {it.dims.centro: it.dims.centro_nome for it in itens}
    produtos = {it.dims.produto for it in itens}
    return {
        "plataformas": [
            {"codigo": c, "nome": plats[c]}
            for c in sorted(
                plats,
                key=lambda c: (c == "", ordem_da_plataforma(c, plataformas), plats[c].casefold()),
            )
        ],
        "centros": [
            {"id": c, "nome": centros[c]}
            for c in sorted(centros, key=lambda c: (c == "", centros[c].casefold()))
        ],
        "produtos": sorted(produtos, key=lambda p: (p == SEM_PRODUTO, p.casefold())),
    }


async def dashboard(session: AsyncSession, f: Filtros) -> dict[str, Any]:
    plataformas = await plataformas_do_cadastro(session)
    itens = await itens_do_periodo(session, f, plataformas)
    estoque = await estoque_do_fim(session, f)
    escolhidas = series_do_periodo(itens, f)
    chaves = {c for c, _ in escolhidas}
    baldes = _baldes(f)
    series: dict[str, Serie] = {}
    for chave, nome in escolhidas:
        s = Serie(chave, nome)
        s.pontos = {b: [Decimal(0), Decimal(0), Decimal(0), 0] for b in baldes}
        series[chave] = s
    total = Serie(CHAVE_TOTAL, "Total")
    for it in itens:
        if not passa(f, it.dims):
            continue
        chave, _ = chave_e_nome(f, it.dims)
        if chave not in chaves:
            chave = CHAVE_OUTROS
        s = series[chave]
        if chave not in (CHAVE_TOTAL, CHAVE_OUTROS):
            # A parte do estoque da série: o produto e o centro dela (só de plataforma, nenhum: o
            # conjunto). Todos os itens da série têm os mesmos (estão na chave).
            s.produto = it.dims.produto if "produto" in f.comparar else None
            s.centro = it.dims.centro if "centro" in f.comparar else None
        conta = 1 if it.principal else 0
        for alvo in (s, total):
            alvo.faturamento += it.faturamento
            alvo.rentabilidade += it.rentabilidade
            alvo.custo_vendido += it.custo_vendido
            alvo.pedidos += conta
        ponto = s.pontos[_balde(f, it.dia)]
        ponto[0] += it.faturamento
        ponto[1] += it.rentabilidade
        ponto[2] += it.custo_vendido
        ponto[3] += conta
    conjunto = estoque.soma(f) if estoque is not None else None

    def estoque_da(s: Serie) -> Decimal | None:
        if estoque is None:
            return None
        if s.produto is None and s.centro is None:
            return conjunto
        return estoque.soma(f, s.produto, s.centro)

    estoques = {c: estoque_da(s) for c, s in series.items() if c != CHAVE_OUTROS}
    if CHAVE_OUTROS in series and conjunto is not None:
        # "Outros" = o conjunto − o estoque das 5 (cada parte uma vez; série só de plataforma usa o
        # conjunto inteiro, então os "Outros" também).
        partes = {
            (s.produto, s.centro): estoques[c]
            for c, s in series.items()
            if c != CHAVE_OUTROS and (s.produto is not None or s.centro is not None)
        }
        if partes:
            usado = sum((v for v in partes.values() if v is not None), Decimal(0))
            estoques[CHAVE_OUTROS] = max(Decimal(0), conjunto - usado)
        else:
            estoques[CHAVE_OUTROS] = conjunto
    elif CHAVE_OUTROS in series:
        estoques[CHAVE_OUTROS] = None
    saida_series = []
    for chave, s in series.items():
        saida_series.append(
            {
                "chave": chave,
                "nome": s.nome,
                **indicadores(
                    s.faturamento,
                    s.rentabilidade,
                    s.custo_vendido,
                    estoques[chave],
                    s.pedidos,
                    f.meses,
                ),
                "pontos": [
                    {
                        "data": b,
                        "faturamento": _r2(p[0]),
                        "rentabilidade": _r2(p[1]),
                        "base": _r2(p[0]),
                        "custo_vendido": _r2(p[2]),
                        "pedidos": p[3],
                    }
                    for b, p in s.pontos.items()
                ],
            }
        )
    return {
        "inicio": f.inicio,
        "fim": f.fim,
        "agrupar": f.agrupar,
        "comparar": list(f.comparar),
        "opcoes": _opcoes(itens, plataformas),
        "totais": indicadores(
            total.faturamento,
            total.rentabilidade,
            total.custo_vendido,
            conjunto,
            total.pedidos,
            f.meses,
        ),
        "series": saida_series,
    }


# ------------------------------------------------------------------ M-1063: as vendas por hora


class ErpForaError(Exception):
    """O ERP não respondeu a soma por hora: a rota responde 503, nunca zeros."""


HORAS = range(24)
FORTES = 6
FRACAS = 5
MELHORES = 3


def _horas(valor: dict[int, Decimal], pedidos: dict[int, int]) -> list[dict[str, Any]]:
    total = sum(valor.values(), Decimal(0))
    return [
        {
            "hora": h,
            "valor": _r2(valor.get(h, Decimal(0))),
            "pedidos": pedidos.get(h, 0),
            "pct": _r2(valor.get(h, Decimal(0)) / total * 100) if total else 0.0,
        }
        for h in HORAS
    ]


def _maiores(valor: dict[int, Decimal], n: int) -> list[int]:
    """As `n` horas de maior valor (empate: a mais cedo), em ordem de hora; só as que venderam."""
    com_venda = [h for h in HORAS if valor.get(h, Decimal(0)) > 0]
    return sorted(sorted(com_venda, key=lambda h: (-valor[h], h))[:n])


def _menores(valor: dict[int, Decimal], n: int) -> list[int]:
    """As `n` horas de menor valor (empate: a mais cedo), em ordem de hora."""
    return sorted(sorted(HORAS, key=lambda h: (valor.get(h, Decimal(0)), h))[:n])


async def horario(session: AsyncSession, f: Filtros) -> dict[str, Any]:
    """A soma das vendas por hora do dia (M-1063), com as MESMAS séries do Dashboard (a mesma
    chave e o mesmo nome, de `series_do_periodo`; a venda de série fora das 5 vai para "Outros").
    Só as vendas que o ERP lê direto das contas têm a hora (desde 09/11/2026)."""
    try:
        dados = await pedidos_consulta._postar(
            ROTA_POR_HORA, {"data_de": f.inicio.isoformat(), "data_ate": f.fim.isoformat()}
        )
    except (pedidos_consulta.ErpForaError, pedidos_consulta.FiltroInvalidoError):
        raise ErpForaError from None
    vendas = dados.get("vendas")
    if not isinstance(vendas, list):
        raise ErpForaError
    plataformas = await plataformas_do_cadastro(session)
    itens = await itens_do_periodo(session, f, plataformas)
    escolhidas = series_do_periodo(itens, f)
    nomes_series = dict(escolhidas)
    codigos = (
        str(i.get("sku") or "")
        for v in vendas
        if isinstance(v, dict)
        for i in (v.get("itens") or [])
        if isinstance(i, dict)
    )
    nomes, centros = await dimensoes_dos_codigos(session, codigos)
    por_serie: dict[str, tuple[dict[int, Decimal], dict[int, int]]] = {}
    geral_valor: dict[int, Decimal] = defaultdict(Decimal)
    geral_pedidos: dict[int, int] = defaultdict(int)
    for v in vendas:
        if not isinstance(v, dict):
            continue
        try:
            hora = int(v.get("hora"))
            valor = Decimal(str(v.get("valor") or 0))
        except (TypeError, ValueError, ArithmeticError):
            continue
        if hora not in HORAS:
            continue
        lista = [i for i in v.get("itens") or [] if isinstance(i, dict)]
        principal = next((i for i in lista if not acessorio(i.get("categoria"))), None)
        principal = principal or (lista[0] if lista else {})
        dims = dimensoes(
            v.get("channel"),
            principal.get("sku"),
            principal.get("descricao"),
            nomes,
            centros,
            plataformas,
        )
        if not passa(f, dims):
            continue
        chave, _ = chave_e_nome(f, dims)
        if chave not in nomes_series:
            chave = CHAVE_OUTROS
            nomes_series.setdefault(CHAVE_OUTROS, "Outros")
        valores_s, pedidos_s = por_serie.setdefault(chave, (defaultdict(Decimal), defaultdict(int)))
        valores_s[hora] += valor
        pedidos_s[hora] += 1
        geral_valor[hora] += valor
        geral_pedidos[hora] += 1
    ordem = [c for c, _ in escolhidas]
    if CHAVE_OUTROS in nomes_series and CHAVE_OUTROS not in ordem:
        ordem.append(CHAVE_OUTROS)
    series = []
    for chave in ordem:
        valores_s, pedidos_s = por_serie.get(chave, ({}, {}))
        series.append(
            {
                "chave": chave,
                "nome": nomes_series[chave],
                "horas": _horas(valores_s, pedidos_s),
                "melhores": _maiores(valores_s, MELHORES),
            }
        )
    total = sum(geral_valor.values(), Decimal(0))
    com_venda = sum(geral_pedidos.values())
    fortes = _maiores(geral_valor, FORTES)
    return {
        "series": series,
        "pedidos": com_venda,
        "horas": _horas(geral_valor, geral_pedidos),
        "fortes": fortes,
        "pct_fortes": _r2(sum((geral_valor[h] for h in fortes), Decimal(0)) / total * 100)
        if total
        else 0.0,
        "fracas": _menores(geral_valor, FRACAS) if com_venda else [],
    }
