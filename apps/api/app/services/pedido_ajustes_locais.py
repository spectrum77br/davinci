"""O Alterar e a lixeira do painel do pedido, guardados só no DaVinci (11/12/2026, o Marco:
"alterar tem que alterar no DaVinci e mostrar que alterou, não tem mais Bling").

A conta de origem continua com o item como foi vendido, e o espelho do pedido (`bling_orders`) é
reescrito a cada leitura dela: a mudança feita aqui sumiria na leitura seguinte.
`bling_orders.upsert_order` chama este módulo toda vez:

  * `do_pedido`: as mudanças vivas do pedido em `pedido_ajuste_local`, na ordem em que foram
    feitas;
  * `aplicar` (PURA): o pedido lido da conta com as mudanças refeitas, uma depois da outra.
    `trocar` = o item passa a ter o código novo (o número do produto, sem o armazém);
    `tirar` = o item sai e o valor dele vai para o que fica (a mesma conta de
    `pedido_alteracoes.corpo_para_tirar`: o total da venda não muda).
    `tirar` SEM quem receba (o pedido fake, 17/12/2026) = o item sai e o valor dele sai do
    pedido: sem produto nenhum, os Produtos ficam 0, o desconto 0 e o total da venda cai para o
    frete (a mesma conta de `pedido_alteracoes.corpo_para_tirar_o_unico`). Refeita a cada
    gravação do espelho, como as outras: o aviso do pedido não traz o total da conta de volta.

Pelo espelho a mudança vale em todo lugar: o Estoque reserva e dá baixa pelos itens do espelho, a
planilha da NF e a separação leem as linhas dele. Nada aqui escreve na conta de origem.

O item que o próprio DaVinci pôs no pedido (`pedido_itens_locais`, com a `MARCA` dele) não é
tocado por estas mudanças: ele tem a tabela dele.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import PedidoAjusteLocal
from app.services import pedido_itens_locais

logger = structlog.get_logger()

TROCAR, TIRAR = "trocar", "tirar"

# A marca no pedido já mudado: os ids das mudanças que ele já leva. Com ela o mesmo pedido pode
# passar por `aplicar` de novo (o espelho o recebe já pronto) sem nada ser feito duas vezes.
MARCA = "ajustes_locais"


def chave(codigo: str | None) -> str:
    """O código como a tabela guarda: sem espaços em volta, em minúsculas."""
    return (codigo or "").strip().lower()


def _dec(valor: Any) -> Decimal | None:
    try:
        return Decimal(str(valor)) if valor is not None else None
    except InvalidOperation:
        return None


def _inteiro(valor: Any) -> int | None:
    d = _dec(valor)
    if d is None or d != d.to_integral_value() or d < 1:
        return None
    return int(d)


def _da_conta(item: Any, codigo: str) -> bool:
    """O item veio da conta de origem (não tem a marca do item local) e tem este código."""
    return (
        isinstance(item, Mapping)
        and not item.get(pedido_itens_locais.MARCA)
        and chave(str(item.get("codigo") or "")) == codigo
    )


def _trocar(itens: list[Any], ajuste: Any) -> list[Any]:
    """Cada linha do código antigo passa a ter o novo. O id da linha fica (é o mesmo item do
    pedido); o `produto` sai: o id que estava ali é o do produto antigo."""
    antigo, novo = chave(ajuste.codigo), chave(ajuste.codigo_novo)
    if not antigo or not novo:
        return itens
    saida: list[Any] = []
    for item in itens:
        if not _da_conta(item, antigo):
            saida.append(item)
            continue
        trocado = {k: v for k, v in item.items() if k != "produto"}
        trocado["codigo"] = novo
        if (ajuste.descricao_nova or "").strip():
            trocado["descricao"] = ajuste.descricao_nova.strip()
        saida.append(trocado)
    return saida


def _tirar(itens: list[Any], ajuste: Any) -> list[Any]:
    """As linhas do código saem e o valor delas vai para a PRIMEIRA linha do que recebe: preço
    unitário = (valor total dela + valor tirado) ÷ quantidade dela. A divisão que não fecha no
    centavo (Qtd > 1) vira uma linha nova do mesmo produto, no fim, com as unidades que levam
    1 centavo a mais (`pedido_alteracoes.corpo_para_tirar`). Sem ter como fazer a conta, nada
    muda. Sem quem receba (o pedido fake): as linhas saem e o valor sai junto (`_sem_o_valor`)."""
    sai, recebe = chave(ajuste.codigo), chave(ajuste.codigo_recebe)
    saem = [i for i in itens if _da_conta(i, sai)]
    if not sai or not saem:
        return itens
    ficam = [i for i in itens if not _da_conta(i, sai)]
    if not recebe:
        return ficam
    da_conta = [i for i in ficam if isinstance(i, Mapping) and not i.get(pedido_itens_locais.MARCA)]
    # Quem recebe saiu do pedido na conta: o valor vai para o primeiro que fica.
    alvo = next((i for i in da_conta if _da_conta(i, recebe)), None) or next(iter(da_conta), None)
    if alvo is None:
        return itens
    tirado = Decimal(0)
    for i in saem:
        q, v = _inteiro(i.get("quantidade")), _dec(i.get("valor"))
        if q is None or v is None:
            return itens
        tirado += q * v
    q, v = _inteiro(alvo.get("quantidade")), _dec(alvo.get("valor"))
    if q is None or v is None:
        return itens
    centavos = ((q * v + tirado) * 100).quantize(Decimal(1))
    u, r = divmod(int(centavos), q)
    novo = dict(alvo)
    novo["valor"] = float(Decimal(u) / 100)
    extra: dict[str, Any] | None = None
    if r:
        novo["quantidade"] = q - r
        extra = {k: val for k, val in novo.items() if k != "id"}
        extra["quantidade"] = r
        extra["valor"] = float(Decimal(u + 1) / 100)
    saida = [novo if i is alvo else i for i in ficam]
    return [*saida, *([extra] if extra else [])]


def _soma(itens: Sequence[Any]) -> Decimal | None:
    """Quantidade × valor das linhas; None se alguma não dá para ler."""
    soma = Decimal(0)
    for item in itens:
        if not isinstance(item, Mapping):
            continue
        q, v = _dec(item.get("quantidade")), _dec(item.get("valor"))
        if q is None or v is None:
            return None
        soma += q * v
    return soma


def _reais(valor: Decimal) -> float:
    return float(valor.quantize(Decimal("0.01")))


def _sem_o_valor(saida: dict[str, Any], saem: Sequence[Any], itens: Sequence[Any]) -> None:
    """O valor das linhas que saíram sem ninguém receber (o pedido fake) sai dos totais do pedido.

    Sem produto da conta no pedido (o caso da lixeira: o único produto saiu), como o corpo do
    `pedido_alteracoes.corpo_para_tirar_o_unico`: os Produtos são os itens que ficaram (os que o
    DaVinci pôs, normalmente nenhum), o desconto 0 e o total da venda = frete + outras despesas.
    É este total que o Faturamento soma (`bling_orders.total`). Com produto da conta ainda no
    pedido (a conta mudou depois), só o valor que saiu deixa os Produtos e o total."""
    produtos = "totalprodutos" if "totalprodutos" in saida else "totalProdutos"
    sobra = [i for i in itens if isinstance(i, Mapping) and not i.get(pedido_itens_locais.MARCA)]
    if not sobra:
        transporte = saida.get("transporte")
        frete = _dec(transporte.get("frete")) if isinstance(transporte, Mapping) else None
        outras = _dec(saida.get("outrasDespesas"))
        saida[produtos] = _reais(_soma(itens) or Decimal(0))
        if isinstance(saida.get("desconto"), Mapping):
            saida["desconto"] = {"valor": 0, "unidade": "REAL"}
        elif "desconto" in saida:
            saida["desconto"] = 0
        saida["total"] = _reais((frete or Decimal(0)) + (outras or Decimal(0)))
        return
    tirado = _soma(saem)
    if tirado is None:
        logger.warning("pedido_ajuste_local_valor_sem_conta", bling_id=saida.get("id"))
        return
    for campo in (produtos, "total"):
        atual = _dec(saida.get(campo))
        if atual is not None:
            saida[campo] = _reais(atual - tirado)


def aplicar(raw_order: Mapping[str, Any], ajustes: Sequence[Any]) -> dict[str, Any]:
    """O pedido lido da conta com as mudanças refeitas, na ordem. PURA: devolve outro dicionário.

    A mudança que o pedido já leva (o id dela na `MARCA`) não é feita de novo. A que não acha o
    item (a conta já não o tem) não faz nada. Erro numa mudança nunca derruba a gravação do
    espelho: ela fica de fora e o log avisa. O `tirar` sem quem receba leva o valor junto: os
    totais do pedido mudam (`_sem_o_valor`); nas outras mudanças eles ficam como vieram.
    """
    saida = dict(raw_order)
    itens = raw_order.get("itens")
    if not ajustes or not isinstance(itens, list):
        return saida
    feitos = [str(x) for x in (raw_order.get(MARCA) or [])]
    atuais = list(itens)
    mudou = False
    sem_valor: list[Any] = []  # as linhas que saíram sem ninguém receber o valor
    for ajuste in ajustes:
        if str(ajuste.id) in feitos:
            continue
        try:
            if ajuste.tipo == TROCAR:
                atuais = _trocar(atuais, ajuste)
            elif ajuste.tipo == TIRAR and not chave(ajuste.codigo_recebe):
                saem = [i for i in atuais if _da_conta(i, chave(ajuste.codigo))]
                atuais = _tirar(atuais, ajuste)
                sem_valor.extend(saem)
            elif ajuste.tipo == TIRAR:
                atuais = _tirar(atuais, ajuste)
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "pedido_ajuste_local_falhou",
                ajuste=ajuste.id,
                tipo=ajuste.tipo,
                err=type(e).__name__,
            )
            continue
        feitos.append(str(ajuste.id))
        mudou = True
    if mudou:
        saida["itens"] = atuais
        saida[MARCA] = feitos
        if sem_valor:
            _sem_o_valor(saida, sem_valor, atuais)
    return saida


# A tabela existe? Entre o código novo subir e a migration rodar (o deploy sobe os containers e só
# depois roda o `alembic upgrade`), não: nesse intervalo o espelho segue sem as mudanças. Visto que
# existe, não pergunta mais; enquanto não, pergunta de novo a cada `_REVER_S`.
_REVER_S = 30.0
_tabela = {"existe": False, "vista_em": 0.0}


async def _tabela_existe(session: AsyncSession) -> bool:
    if _tabela["existe"]:
        return True
    agora = time.monotonic()
    if _tabela["vista_em"] and agora - _tabela["vista_em"] < _REVER_S:
        return False
    _tabela["vista_em"] = agora
    nome = f"{get_settings().database_schema}.{PedidoAjusteLocal.__tablename__}"
    _tabela["existe"] = bool(
        await session.scalar(text("SELECT to_regclass(:nome) IS NOT NULL"), {"nome": nome})
    )
    return _tabela["existe"]


async def do_pedido(session: AsyncSession, bling_id: int | None) -> list[PedidoAjusteLocal]:
    """As mudanças vivas do pedido, na ordem em que foram feitas. O espelho de TODO pedido passa
    por aqui: uma leitura pela chave do pedido, e nenhuma enquanto a tabela não existir."""
    if bling_id is None or not await _tabela_existe(session):
        return []
    linhas = await session.execute(
        select(PedidoAjusteLocal)
        .where(
            PedidoAjusteLocal.bling_id == int(bling_id),
            PedidoAjusteLocal.desfeito_em.is_(None),
        )
        .order_by(PedidoAjusteLocal.id)
    )
    return list(linhas.scalars().all())


async def _guardar(session: AsyncSession, ajuste: PedidoAjusteLocal) -> PedidoAjusteLocal:
    session.add(ajuste)
    await session.flush()
    return ajuste


async def trocar(
    session: AsyncSession,
    *,
    bling_id: int,
    numero: str | None,
    codigo: str,
    codigo_novo: str,
    descricao_nova: str | None,
    por: UUID | None = None,
) -> PedidoAjusteLocal:
    """Guarda a troca do item. Só o `flush`: o commit é de quem chamou, junto do espelho."""
    return await _guardar(
        session,
        PedidoAjusteLocal(
            bling_id=int(bling_id),
            numero=str(numero) if numero is not None else None,
            tipo=TROCAR,
            codigo=chave(codigo),
            codigo_novo=chave(codigo_novo),
            descricao_nova=(descricao_nova or "").strip() or None,
            criado_por=por,
        ),
    )


async def tirar(
    session: AsyncSession,
    *,
    bling_id: int,
    numero: str | None,
    codigo: str,
    codigo_recebe: str,
    por: UUID | None = None,
) -> PedidoAjusteLocal:
    """Guarda a retirada do item. Só o `flush`: o commit é de quem chamou, junto do espelho."""
    return await _guardar(
        session,
        PedidoAjusteLocal(
            bling_id=int(bling_id),
            numero=str(numero) if numero is not None else None,
            tipo=TIRAR,
            codigo=chave(codigo),
            codigo_recebe=chave(codigo_recebe),
            criado_por=por,
        ),
    )
