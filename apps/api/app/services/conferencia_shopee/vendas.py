"""As vendas do Mercado Livre, da Amazon e do TikTok = o valor do pedido (M-423, 04/12/2026).

Decisão do dono (04/12/2026): "Vendas no período" = o que o cliente pagou (o total do pedido), com
os mesmos pedidos da aba Faturamento (faturamento_pedidos.filtros_faturaveis: situação e data) — não
mais o preço de tabela dos itens.

  • O total do pedido se divide entre os itens na proporção do preço deles (valor × quantidade; tudo
    sem preço, em partes iguais). As partes somam o total ao centavo: a sobra vai no maior item.
  • Centro de custo: conta de um centro só, tudo nele. Nas outras, item a item pela classificação da
    Conferência (classificacao: o eletro pelo SKU; sem SKU, pelo título); a mala, pela família do
    SKU; o resto é Celular. Pedido de um centro só cai inteiro nele.
  • A Shopee não sai daqui: a venda dela é a que o robô do Mac lê no painel.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, StoreInfo
from app.services.conferencia_shopee import classificacao
from app.services.conferencia_shopee.contas_tabela import ContaTabela
from app.services.conferencia_shopee.periodos import FUSO
from app.services.departamento import departamento_do_centro, departamento_do_sku
from app.services.faturamento_pedidos import filtros_faturaveis
from app.services.sku_tags import z_do_centro

_CENTAVO = Decimal("0.01")


@dataclass(frozen=True)
class ItemVendido:
    """Uma linha de item e a parte dela no total do pedido. `total` None = o pedido veio sem valor
    (conta R$ 0,00, como no Faturamento)."""

    loja: str
    dia: date
    pedido: str
    sku: str | None
    nome: str | None
    unidades: int
    valor: Decimal
    total: Decimal | None


def partes_do_pedido(total: Decimal, precos: Sequence[Decimal]) -> list[Decimal]:
    """O total do pedido dividido entre os itens na proporção dos preços, somando o total ao
    centavo (a sobra do arredondamento vai no maior item). PURA."""
    total = total.quantize(_CENTAVO, ROUND_HALF_UP)
    soma = sum(precos, Decimal(0))
    pesos = list(precos) if soma else [Decimal(1)] * len(precos)
    soma = soma or Decimal(len(precos))
    partes = [(total * p / soma).quantize(_CENTAVO, ROUND_HALF_UP) for p in pesos]
    partes[pesos.index(max(pesos))] += total - sum(partes, Decimal(0))
    return partes


async def itens_vendidos(
    session: AsyncSession, lojas: Collection[str], de: date, ate: date
) -> list[ItemVendido]:
    """Os itens dos pedidos das lojas do Bling nos dias [de, ate] (São Paulo, os dois incluídos),
    cada um com a sua parte do total do pedido."""
    inicio = datetime.combine(de, time(0), tzinfo=FUSO)
    fim = datetime.combine(ate + timedelta(days=1), time(0), tzinfo=FUSO)
    linhas = (
        await session.execute(
            select(
                BlingOrder.loja,
                BlingOrder.bling_id,
                BlingOrder.data,
                BlingOrder.total,
                BlingOrder.item_codigo,
                BlingOrder.item_descricao,
                func.coalesce(BlingOrder.item_quantidade, 1).label("unidades"),
                (
                    func.coalesce(BlingOrder.itemvalor, 0)
                    * func.coalesce(BlingOrder.item_quantidade, 1)
                ).label("preco"),
            )
            .where(BlingOrder.loja.in_(lojas), *filtros_faturaveis(inicio, fim))
            .order_by(BlingOrder.bling_id, BlingOrder.item_index, BlingOrder.id)
        )
    ).all()
    # Uma linha por item, com o total repetido: o pedido é bling_id + loja (o dedup do Faturamento).
    por_pedido = defaultdict(list)
    for linha in linhas:
        por_pedido[(linha.loja, linha.bling_id)].append(linha)
    saida = []
    for (loja, bling_id), itens in por_pedido.items():
        total = max((i.total for i in itens if i.total is not None), default=None)
        partes = partes_do_pedido(total or Decimal(0), [i.preco for i in itens])
        saida += [
            ItemVendido(
                loja=loja,
                dia=i.data.astimezone(FUSO).date(),
                pedido=str(bling_id),
                sku=(i.item_codigo or "").strip() or None,
                nome=(i.item_descricao or "").strip() or None,
                unidades=i.unidades,
                valor=valor,
                total=total,
            )
            for i, valor in zip(itens, partes, strict=True)
        ]
    return saida


def _centro_do_item(
    conta: ContaTabela, sku: str | None, eletro: bool, z: Mapping[str, str] | None = None
) -> UUID:
    """O centro de custo do item entre os da conta (regra no topo do módulo); `z` = `z_do_centro`,
    os códigos que não dizem a família. PURA."""
    if len(conta.centros) == 1:
        return conta.centros[0].id
    centros = {departamento_do_centro(c.nome): c.id for c in conta.centros}
    mala = "mala" in (departamento_do_sku(sku), (z or {}).get((sku or "").lower()))
    classe = "eletro" if eletro else "mala" if mala else "celular"
    # Item de um centro que a conta não tem: Celular (como a conta de Celular de hoje), senão o
    # primeiro dela.
    return centros.get(classe) or centros.get("celular") or conta.centros[0].id


async def vendas_por_centro(
    session: AsyncSession,
    plataforma: str,
    contas: Sequence[ContaTabela],
    de: date,
    ate: date,
) -> dict[UUID, Decimal]:
    """Quanto as contas venderam em cada centro de custo (raiz de `segments`) nos dias [de, ate].

    Só as contas marcadas em "Conferência". Centro com conta e sem pedido = 0; centro sem conta
    nenhuma não vem no resultado (a tela mostra "—"). Conta nunca lida: quem chama deixa de fora."""
    if plataforma == "shopee":
        raise ValueError(
            "a venda da Shopee vem do robô do Mac (relatório da Conferência), não dos pedidos"
        )
    marcadas = [c for c in contas if c.marcada]
    saida = {centro.id: Decimal(0) for c in marcadas for centro in c.centros}
    por_loja = {c.store_info_id: c for c in marcadas if c.store_info_id is not None}
    conta_da_loja = {
        bling: por_loja[loja]
        for loja, bling in (
            await session.execute(
                select(StoreInfo.id, StoreInfo.bling_store_id).where(
                    StoreInfo.id.in_(por_loja), StoreInfo.bling_store_id.is_not(None)
                )
            )
        ).all()
    }
    itens = await itens_vendidos(session, list(conta_da_loja), de, ate)
    eletro = await classificacao.eletro_por_sku(
        session, {i.sku for i in itens if len(conta_da_loja[i.loja].centros) > 1}
    )
    z = await z_do_centro(session)
    for i in itens:
        # Sem SKU: pelo título. O id vai preenchido porque item sem id é anúncio de Ads (M-422).
        e_eletro = (
            eletro.get(i.sku.lower(), False)
            if i.sku
            else classificacao.classificar("(sem SKU)", i.nome, {}, {})[0]
        )
        saida[_centro_do_item(conta_da_loja[i.loja], i.sku, e_eletro, z)] += i.valor
    return saida
