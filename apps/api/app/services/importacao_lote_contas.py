"""Contas do lote de importação (Suprimentos › Importação, lotes de Celular, Eletro e Mala).

M-270 item 8 (02/12/2026), pedido do dono: "Calcular o saldo somente quando tiver o valor
realizado. Se não tiver o valor realizado, considere saldo como 0."

`saldo_do_lote` é a ÚNICA conta do saldo: toda resposta de lote (GET /lotes, lote ativo, criar,
alterar, DI, pagamento da DI — routers/importacao._enrich_lote), a linha nova do Resumo no Fechar
(que grava o saldo do lote) e o resumo dos lotes (M-272) usam esta mesma função; nenhuma copia a
fórmula. As linhas já gravadas no Resumo não mudam (são valores gravados, não recalculados).

M-272 (02/12/2026): a conta do lote separada da leitura. `contas_do_lote` faz, sem ir ao banco,
as contas de hoje do lote (previsto, realizado, saldo, prazo e os contadores da entrada de
estoque no Bling) a partir dos itens lidos por `ler_itens_dos_lotes`. O `_enrich_lote` (um lote
por vez) e o GET /lotes/resumo (todos os lotes de uma vez, com número fixo de consultas) chamam
a mesma função — a fórmula não é copiada.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ImportCotacaoParams, ImportLoteDivisao, ImportLoteItem, ImportProduct
from app.services.produto_composicao import ordem_natural

SALDO_SEM_REALIZADO = Decimal("0.00")
_ZERO = Decimal("0")
_UM = Decimal("1")
_CENTAVO = Decimal("0.01")
# Categorias que lançam a entrada de estoque no Bling ao fechar (celular; mala desde 03/08/2026):
# só nelas os contadores do selo "Bling stock" contam. Eletro fica zerado.
_COM_ENTRADA_NO_BLING = ("celular", "mala")


def saldo_do_lote(previsto: Decimal | None, realizado: Decimal | None) -> Decimal:
    """previsto − realizado, só quando há realizado; realizado vazio ou 0 → 0,00.

    EL04 (previsto 1.034.000,00, realizado 0) → 0,00 (antes 1.034.000,00); AG299 (390.480,00 e
    372.393,60) → 18.086,40; realizado maior que o previsto → negativo, como sempre foi."""
    if realizado is None or Decimal(realizado) == 0:
        return SALDO_SEM_REALIZADO
    return Decimal(previsto or 0) - Decimal(realizado)


# --------------------------------------------------------------- a conta (sem banco)


class LoteComContas(Protocol):
    """O que a conta lê do lote (um `ImportLote`; os PDFs não entram)."""

    categoria: str | None
    abertura: date
    fechamento: date | None
    realizado: Decimal | None
    previsto_manual: Decimal | None
    taxa: Decimal | None
    frete_pct: Decimal | None
    adicional: Decimal | None


@dataclass(frozen=True)
class ItemDoLote:
    """Um item do lote com o que as contas usam do produto da Importação."""

    lote_id: UUID
    sku: str | None
    quantidade: int | None
    custo_bling: Decimal | None  # do produto (import_products)
    valor_usd: Decimal | None  # do item (por lote)
    valor_usd_produto: Decimal | None  # do produto (o da Cotação), quando o item não tem
    custo_manual: Decimal | None
    bling_stock_status: str | None


@dataclass(frozen=True)
class ContasDoLote:
    previsto: Decimal
    realizado: Decimal
    saldo: Decimal
    prazo: int | None
    bling_stock_total: int = 0
    bling_stock_sent: int = 0
    bling_stock_skipped: int = 0
    bling_stock_errors: int = 0


def precisa_do_adicional_padrao(lote: LoteComContas) -> bool:
    """O lote de Celular com Taxa e Frete e sem Adicional usa o da aba Cotação (do Celular)."""
    return (
        (lote.categoria or "").lower() == "celular"
        and lote.taxa is not None
        and lote.frete_pct is not None
        and lote.adicional is None
    )


def contas_do_lote(
    lote: LoteComContas,
    itens: Sequence[ItemDoLote],
    adicional_padrao: Decimal | None = None,
    partes: Sequence[tuple[int, str]] | None = None,
) -> ContasDoLote:
    """As contas do lote, como sempre foram (ao centavo):

    `previsto`: o digitado (`previsto_manual`), se houver; senão Σ quantidade × custo_bling do
    produto. `realizado`: no Celular, calculado — com Taxa e Frete do lote, Σ quantidade ×
    (valor_usd do item, ou o do produto, × taxa × (1 + frete) + adicional), só os itens com valor
    e quantidade maiores que 0; sem Taxa ou Frete, Σ quantidade × custo digitado (custo_manual) —
    arredondado ao centavo; em Eletro e Mala, o gravado no lote. `saldo`: `saldo_do_lote`.
    `prazo`: fechamento − abertura em dias (aberto = None). Contadores da entrada de estoque no
    Bling: só em Celular e Mala, todos os itens do lote.

    `adicional_padrao`: o Adicional da aba Cotação do Celular (só usado quando o lote não tem o
    dele; sem ele, 0)."""
    categoria = (lote.categoria or "").lower()

    if lote.previsto_manual is not None:
        previsto = Decimal(lote.previsto_manual)
    else:
        previsto = _ZERO
        for item in itens:
            if item.quantidade is None or item.custo_bling is None:
                continue
            previsto += Decimal(item.quantidade) * Decimal(item.custo_bling)

    if categoria == "celular":
        realizado = _ZERO
        if lote.taxa is not None and lote.frete_pct is not None:
            cambio = Decimal(lote.taxa)
            frete = Decimal(lote.frete_pct)
            if lote.adicional is not None:
                adicional = Decimal(lote.adicional)
            elif adicional_padrao is not None:
                adicional = Decimal(adicional_padrao)
            else:
                adicional = _ZERO
            for item in itens:
                usd = item.valor_usd if item.valor_usd is not None else item.valor_usd_produto
                qtd = item.quantidade
                if usd is None or qtd is None or Decimal(usd) <= 0 or int(qtd) <= 0:
                    continue
                custo_unit = Decimal(usd) * cambio * (_UM + frete) + adicional
                realizado += custo_unit * Decimal(int(qtd))
        else:
            # Lote sem Taxa/Frete (i48 e parecidos): custo BRL digitado por linha.
            for item in itens:
                qtd = item.quantidade
                if item.custo_manual is None or qtd is None or int(qtd) <= 0:
                    continue
                realizado += Decimal(item.custo_manual) * Decimal(int(qtd))
        realizado = realizado.quantize(_CENTAVO)
    else:
        realizado = Decimal(lote.realizado or 0)

    total = enviados = pulados = erros = 0
    if partes:
        # M-739 (10/12/2026): lote fechado pela janela Fechar lote — a contagem é por produto e
        # armazém (as partes > 0 da divisão gravada), em todo departamento.
        for quantidade, situacao in partes:
            if quantidade <= 0:
                continue
            total += 1
            if situacao == "lancada":
                enviados += 1
            elif situacao == "erro":
                erros += 1
    elif categoria in _COM_ENTRADA_NO_BLING:
        # Lote fechado antes da M-739: a contagem que o lançamento de antes deixou nos itens. O
        # item sem marca não conta (aquele lançamento não roda mais; lote aberto = tudo 0).
        for item in itens:
            if item.bling_stock_status is None:
                continue
            total += 1
            if item.bling_stock_status == "sent":
                enviados += 1
            elif item.bling_stock_status == "skipped":
                pulados += 1
            elif item.bling_stock_status == "error":
                erros += 1

    return ContasDoLote(
        previsto=previsto,
        realizado=realizado,
        saldo=saldo_do_lote(previsto, realizado),
        prazo=(lote.fechamento - lote.abertura).days if lote.fechamento else None,
        bling_stock_total=total,
        bling_stock_sent=enviados,
        bling_stock_skipped=pulados,
        bling_stock_errors=erros,
    )


# --------------------------------------------------------------- a leitura


async def ler_itens_dos_lotes(
    session: AsyncSession, lote_ids: Iterable[UUID] | None = None
) -> dict[UUID, list[ItemDoLote]]:
    """Os itens dos lotes com o produto da Importação, numa consulta só ({lote_id: itens}).
    `lote_ids` None = os de todos os lotes (o resumo dos lotes)."""
    consulta = select(
        ImportLoteItem.lote_id,
        ImportProduct.sku,
        ImportLoteItem.quantidade,
        ImportProduct.custo_bling,
        ImportLoteItem.valor_usd,
        ImportProduct.valor_usd,
        ImportLoteItem.custo_manual,
        ImportLoteItem.bling_stock_status,
    ).join(ImportProduct, ImportProduct.id == ImportLoteItem.product_id)
    if lote_ids is not None:
        consulta = consulta.where(ImportLoteItem.lote_id.in_(list(lote_ids)))
    # Ordem fixa: a soma sai igual a cada leitura.
    consulta = consulta.order_by(ImportLoteItem.lote_id, ImportLoteItem.id)
    por_lote: dict[UUID, list[ItemDoLote]] = {}
    for r in (await session.execute(consulta)).all():
        por_lote.setdefault(r[0], []).append(ItemDoLote(*r))
    return por_lote


async def ler_partes_dos_lotes(
    session: AsyncSession, lote_ids: Iterable[UUID] | None = None
) -> dict[UUID, list[tuple[int, str]]]:
    """M-739: a divisão gravada dos lotes ({lote_id: [(quantidade, situação)]}), numa consulta só.
    Lote fechado antes do pedido não tem divisão (fica fora do dicionário)."""
    consulta = select(
        ImportLoteDivisao.lote_id, ImportLoteDivisao.quantidade, ImportLoteDivisao.situacao
    )
    if lote_ids is not None:
        consulta = consulta.where(ImportLoteDivisao.lote_id.in_(list(lote_ids)))
    por_lote: dict[UUID, list[tuple[int, str]]] = {}
    for lote_id, quantidade, situacao in (await session.execute(consulta)).all():
        por_lote.setdefault(lote_id, []).append((int(quantidade or 0), situacao))
    return por_lote


async def adicional_padrao_celular(session: AsyncSession) -> Decimal | None:
    """O Adicional da aba Cotação do Celular (None = sem a linha de parâmetros)."""
    return (
        await session.execute(
            select(ImportCotacaoParams.adicional).where(ImportCotacaoParams.categoria == "celular")
        )
    ).scalar_one_or_none()


# --------------------------------------------------------------- o resumo dos lotes (M-272)


def com_quantidade(itens: Iterable[ItemDoLote]) -> list[ItemDoLote]:
    """Os itens com quantidade maior que 0 (os "produtos" do lote no resumo)."""
    return [i for i in itens if i.quantidade is not None and int(i.quantidade) > 0]


def nomes_a_z(nomes: Iterable[str | None]) -> list[str]:
    """Nomes A–Z (sem acento e sem maiúscula, número na ordem), sem repetir nem vazios."""
    unicos: dict[tuple, str] = {}
    for nome in nomes:
        texto = (nome or "").strip()
        if texto:
            unicos.setdefault(ordem_natural(texto)[0], texto)
    return [unicos[k] for k in sorted(unicos)]


def ordem_do_resumo(centros: Sequence[str], nome: str | None, desempate: str = "") -> tuple:
    """Ordem do resumo dos lotes: Centro de custo A–Z (a lista do lote, como aparece: "Celular"
    antes de "Celular, Mala" antes de "Eletro"), depois o nome em ordem numérica, sem diferenciar
    maiúscula (AG299 antes de AG1000; ml25 antes de ML27); sem centro de custo, por último."""
    return (
        not centros,
        tuple(ordem_natural(c)[0] for c in centros),
        ordem_natural(nome),
        desempate,
    )
