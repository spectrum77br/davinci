"""Os itens que o DaVinci pôs no pedido sem passar pela conta de origem (11/12/2026, o Marco:
"alterar tem que alterar no DaVinci e mostrar que alterou, não tem mais Bling").

O espelho do pedido (`bling_orders`) é reescrito a cada leitura da conta de origem: o item que só
existe aqui sumiria na leitura seguinte. `bling_orders.upsert_order` chama este módulo toda vez:

  * `do_pedido`: os itens vivos do pedido em `pedido_item_local`;
  * `com_os_itens` (PURA): o pedido lido da conta com esses itens no fim e o valor deles somado
    aos Produtos. O `total` não muda (o comprador pagou o que pagou);
  * `aplicar_pinos`: a linha que o espelho acabou de criar para o item nasce com a decisão da
    Margem que o item traz (o brinde a R$ 0,01 nasce "Aprovado": é a decisão do dono, e sem ela o
    robô da Margem reprovaria o pedido pela linha).

Pelo espelho o item vale em todo lugar: o Estoque reserva e dá baixa pelos itens do espelho, a
planilha da NF e a separação leem as linhas dele. Nada aqui escreve na conta de origem.

Primeiro uso: o brinde do pedido não pago (services/atendimento/brinde).
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import BlingOrder, PedidoItemLocal

logger = structlog.get_logger()

# A marca do item local dentro de `itens` (o id da linha em `pedido_item_local`): por ela o item
# não entra duas vezes e a linha do espelho acha a decisão da Margem.
MARCA = "local"


def chave(codigo: str | None) -> str:
    """O código como a tabela guarda: sem espaços em volta, em minúsculas."""
    return (codigo or "").strip().lower()


def como_item(local: PedidoItemLocal) -> dict[str, Any]:
    """A linha de `pedido_item_local` no formato de um item do pedido lido da conta. PURA."""
    item: dict[str, Any] = {
        "codigo": local.item_codigo,
        "descricao": local.descricao or local.item_codigo,
        "unidade": local.unidade or "UN",
        "quantidade": int(local.quantidade or 1),
        "valor": float(local.valor),
        "desconto": 0,
        MARCA: str(local.id),
        "origem": local.origem,
    }
    if local.produto_id:
        item["produto"] = {"id": int(local.produto_id)}
    return item


def _dec(valor: Any) -> Decimal | None:
    try:
        return Decimal(str(valor)) if valor is not None else None
    except InvalidOperation:
        return None


def com_os_itens(
    raw_order: Mapping[str, Any], itens: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """O pedido lido da conta com os itens locais no fim. PURA: devolve outro dicionário.

    O item que já está lá (a mesma `MARCA`) não entra de novo. O valor dos que entram soma aos
    Produtos; o `total` fica como veio.
    """
    atuais = raw_order.get("itens")
    atuais = list(atuais) if isinstance(atuais, list) else []
    ja = {str(i.get(MARCA)) for i in atuais if isinstance(i, Mapping) and i.get(MARCA)}
    novos = [dict(i) for i in itens if i.get(MARCA) and str(i.get(MARCA)) not in ja]
    saida = dict(raw_order)
    if not novos:
        return saida
    saida["itens"] = [*atuais, *novos]
    chave_dos_produtos = "totalprodutos" if "totalprodutos" in raw_order else "totalProdutos"
    produtos = _dec(raw_order.get(chave_dos_produtos))
    if produtos is not None:
        soma = sum(
            ((_dec(i.get("valor")) or Decimal(0)) * (_dec(i.get("quantidade")) or Decimal(1)))
            for i in novos
        )
        saida[chave_dos_produtos] = float((produtos + soma).quantize(Decimal("0.01")))
    return saida


# A tabela existe? Entre o código novo subir e a migration rodar (o deploy sobe os containers e só
# depois roda o `alembic upgrade`), não: nesse intervalo o espelho segue sem itens locais. Visto
# que existe, não pergunta mais; enquanto não, pergunta de novo a cada `_REVER_S`.
_REVER_S = 30.0
_tabela = {"existe": False, "vista_em": 0.0}


async def _tabela_existe(session: AsyncSession) -> bool:
    if _tabela["existe"]:
        return True
    agora = time.monotonic()
    if _tabela["vista_em"] and agora - _tabela["vista_em"] < _REVER_S:
        return False
    _tabela["vista_em"] = agora
    nome = f"{get_settings().database_schema}.{PedidoItemLocal.__tablename__}"
    _tabela["existe"] = bool(
        await session.scalar(text("SELECT to_regclass(:nome) IS NOT NULL"), {"nome": nome})
    )
    return _tabela["existe"]


async def do_pedido(session: AsyncSession, bling_id: int | None) -> list[PedidoItemLocal]:
    """Os itens vivos do pedido, na ordem em que entraram. O espelho de TODO pedido passa por
    aqui: uma leitura pela chave do pedido, e nenhuma enquanto a tabela não existir."""
    if bling_id is None or not await _tabela_existe(session):
        return []
    linhas = await session.execute(
        select(PedidoItemLocal)
        .where(
            PedidoItemLocal.bling_id == int(bling_id),
            PedidoItemLocal.removido_em.is_(None),
        )
        .order_by(PedidoItemLocal.criado_em, PedidoItemLocal.id)
    )
    return list(linhas.scalars().all())


async def do_pedido_por_origem(
    session: AsyncSession, bling_id: int | None, origem: str
) -> list[PedidoItemLocal]:
    """Os itens vivos do pedido postos por esta origem."""
    if bling_id is None:
        return []
    linhas = await session.execute(
        select(PedidoItemLocal)
        .where(
            PedidoItemLocal.bling_id == int(bling_id),
            PedidoItemLocal.origem == origem,
            PedidoItemLocal.removido_em.is_(None),
        )
        .order_by(PedidoItemLocal.criado_em, PedidoItemLocal.id)
    )
    return list(linhas.scalars().all())


async def incluir(
    session: AsyncSession,
    *,
    bling_id: int,
    numero: str | None,
    codigo: str,
    descricao: str | None,
    valor: Decimal | float | str,
    origem: str,
    quantidade: int = 1,
    unidade: str | None = None,
    produto_id: int | None = None,
    pino: str | None = None,
    pino_por: UUID | None = None,
    por: UUID | None = None,
) -> PedidoItemLocal:
    """Guarda o item (ou devolve o que já está lá: um código por origem em cada pedido). Só o
    `flush`: o commit é de quem chamou, junto do espelho."""
    alvo = chave(codigo)
    for existente in await do_pedido_por_origem(session, bling_id, origem):
        if existente.item_codigo == alvo:
            return existente
    local = PedidoItemLocal(
        bling_id=int(bling_id),
        numero=str(numero) if numero is not None else None,
        item_codigo=alvo,
        descricao=(descricao or "").strip() or None,
        unidade=(unidade or "").strip() or None,
        quantidade=int(quantidade),
        valor=Decimal(str(valor)),
        produto_id=int(produto_id) if produto_id else None,
        origem=origem,
        pino=pino,
        pino_por=pino_por,
        criado_por=por,
    )
    session.add(local)
    await session.flush()
    return local


async def remover(session: AsyncSession, local: PedidoItemLocal) -> None:
    """O item sai do pedido: a gravação seguinte do espelho já não o leva. Só o `flush`."""
    local.removido_em = datetime.now(UTC)
    await session.flush()


def pinos_de(locais: Sequence[PedidoItemLocal]) -> dict[str, tuple[str, UUID | None]]:
    """{a `MARCA` do item: (a decisão da Margem com que a linha dele nasce, quem assina)}. PURA."""
    return {str(x.id): (x.pino, x.pino_por) for x in locais if x.pino}


async def aplicar_pinos(
    session: AsyncSession,
    bling_id: int,
    itens: Sequence[Any],
    pinos: Mapping[str, tuple[str, UUID | None]],
) -> None:
    """Depois de o espelho gravar as linhas: a do item local que está sem decisão da Margem recebe
    a do item. `itens` é a lista que virou as linhas (a posição é o `item_index`).

    Num SAVEPOINT e sem nunca derrubar a gravação do espelho: com erro, a linha fica sem a
    decisão (o brinde a aplica de novo em `_aprovar_na_margem`) e o log avisa.
    """
    if not pinos:
        return
    try:
        async with session.begin_nested():
            for posicao, item in enumerate(itens):
                achado = pinos.get(str(item.get(MARCA))) if isinstance(item, Mapping) else None
                if achado is None:
                    continue
                pino, por = achado
                await session.execute(
                    update(BlingOrder)
                    .where(
                        BlingOrder.bling_id == int(bling_id),
                        BlingOrder.item_index == posicao,
                        BlingOrder.status.is_(None),
                    )
                    .values(status=pino, aprovado_por=por, verificado=True)
                    .execution_options(synchronize_session=False)
                )
    except Exception as exc:  # noqa: BLE001 — só o tipo: nada do pedido no log
        logger.warning("pedido_itens_locais_pino_falhou", bling_id=bling_id, err=type(exc).__name__)
