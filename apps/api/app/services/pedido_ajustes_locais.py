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
from sqlalchemy import bindparam, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import BlingOrder, MargemAudit, PedidoAjusteLocal
from app.services import pedido_itens_locais
from app.services.margem_audit import record_margem_audit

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
    pedido (a conta mudou depois), só o valor que saiu deixa os Produtos e o total.

    Sem produto, a base da comissão (`taxas.valorBase`, a "Base" da Margem e da Rentabilidade)
    vai a 0: o espelho cai para o total (`bling_orders._row_from_item`), e o pedido fake aparece
    com a comissão e o frete que a plataforma cobrou (custo de verdade) e sem a venda do produto
    que voltou ao estoque. A comissão e o frete ficam como vieram."""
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
        taxas = saida.get("taxas")
        saida["taxas"] = {**(taxas if isinstance(taxas, Mapping) else {}), "valorBase": 0}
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


def esvaziou(ajustes: Sequence[Any]) -> Any | None:
    """A retirada sem quem receba mais nova do pedido (a lixeira do pedido fake), ou None. PURA."""
    return next(
        (a for a in reversed(ajustes) if a.tipo == TIRAR and not chave(a.codigo_recebe)), None
    )


# Origem do pino `Aprovado` na linha do pedido que a lixeira deixou sem produto (a trilha da
# Margem, `margem_audit.origem`).
ORIGEM_MARGEM_SEM_PRODUTO = "pedidos2_sem_produto"


async def aplicar_pino_sem_produto(
    session: AsyncSession, bling_id: int, numero: str | None, ajustes: Sequence[Any]
) -> bool:
    """O pedido que a lixeira deixou sem produto (o pedido fake) fica no espelho só com a linha do
    pedido, sem código nem categoria. Sem decisão, a Margem a toma por "sem categoria de venda"
    (margem baixa com qualquer margem, M-506): o robô seguraria o pedido em Em aberto (o PUT das
    Observações e a situação 83955 na conta de origem, a pergunta no Threema) e a linha cairia em
    Margem › Pendentes. Não há produto para a Margem decidir: a linha nasce `Aprovado`, no nome de
    quem usou a lixeira, como a linha de 0,01 do Incluir. Só onde ainda não há decisão (a de
    alguém fica). Chamada por `bling_orders.upsert_order` a cada gravação do pedido sem item: vale
    também quando o aviso do pedido ou a sincronização regravam a linha. Num SAVEPOINT e sem
    nunca derrubar a gravação do espelho. Devolve se gravou o pino."""
    ajuste = esvaziou(ajustes)
    if ajuste is None:
        return False
    return await fixar_pino_sem_produto(
        session, bling_id, numero or ajuste.numero, ajuste.criado_por
    )


async def fixar_pino_sem_produto(
    session: AsyncSession, bling_id: int, numero: str | None, por: UUID | None
) -> bool:
    """O pino de `aplicar_pino_sem_produto` na linha sem código do pedido, no nome de `por` (e a
    trilha da Margem), onde ainda não há decisão. Também para a lixeira que tirou o único produto
    pelo PUT na conta (os pedidos no ERP próprio), que não guarda a retirada aqui."""
    try:
        async with session.begin_nested():
            r = await session.execute(
                update(BlingOrder)
                .where(
                    BlingOrder.bling_id == int(bling_id),
                    BlingOrder.item_codigo.is_(None),
                    BlingOrder.status.is_(None),
                )
                .values(status="Aprovado", aprovado_por=por, verificado=True)
                .execution_options(synchronize_session=False)
            )
            if not r.rowcount:
                return False
            await record_margem_audit(
                session,
                acao="status",
                pedido_bling=str(numero or ""),
                bling_id=int(bling_id),
                sku=None,
                valor_antigo=None,
                valor_novo="Aprovado",
                origem=ORIGEM_MARGEM_SEM_PRODUTO,
                mudado_por=por,
            )
            await session.flush()
        return True
    except Exception as exc:  # noqa: BLE001 — só o tipo: nada do pedido no log
        logger.warning("pedido_ajuste_local_pino_falhou", bling_id=bling_id, err=type(exc).__name__)
        return False


async def soltar_pino_sem_produto(
    session: AsyncSession, bling_id: int, numero: str | None, posicoes: Sequence[int]
) -> int:
    """O pino de `fixar_pino_sem_produto` é do pedido SEM produto. Um produto volta a ocupar a
    linha (a conta de origem ganhou outro produto depois da lixeira, o código do item mudou nela):
    o `upsert_order` mantém o `status` da linha, e o produto de verdade ficaria `Aprovado` no nome
    de quem usou a lixeira, sem ninguém decidir, fora do robô da Margem, com o retrato da Margem
    congelado nos números do pedido vazio (linha decidida não é relida). Aqui a linha sai do pino.

    Chamada por `bling_orders.upsert_order` depois de gravar as linhas COM item, com as posições
    (`posicoes`) que antes eram a linha sem código decidida `Aprovado`. Só sai o pino (o último
    `Aprovado` da trilha com a origem dele, no nome de quem ele traz): a decisão de outra pessoa
    fica. O retrato da Margem dessas linhas sai junto, para a leitura seguinte trazer o produto
    (sem isso o retrato seguiria com os números do pedido vazio e já sem decisão). A trilha diz
    que o pino saiu. Num SAVEPOINT e sem nunca derrubar a gravação do espelho. Devolve quantas
    linhas saíram do pino."""
    if not posicoes:
        return 0
    from app.services import verificar_margem

    try:
        async with session.begin_nested():
            pino = (
                await session.execute(
                    select(MargemAudit.mudado_por)
                    .where(
                        MargemAudit.bling_id == str(int(bling_id)),
                        MargemAudit.acao == "status",
                        MargemAudit.origem == ORIGEM_MARGEM_SEM_PRODUTO,
                        MargemAudit.valor_novo == "Aprovado",
                    )
                    .order_by(MargemAudit.created_at.desc())
                    .limit(1)
                )
            ).first()
            if pino is None:
                return 0
            soltas = list(
                (
                    await session.execute(
                        update(BlingOrder)
                        .where(
                            BlingOrder.bling_id == int(bling_id),
                            BlingOrder.item_index.in_([int(p) for p in posicoes]),
                            BlingOrder.status == "Aprovado",
                            BlingOrder.aprovado_por.is_not_distinct_from(pino.mudado_por),
                        )
                        .values(status=None, aprovado_por=None, verificado=False)
                        .returning(BlingOrder.id)
                        .execution_options(synchronize_session=False)
                    )
                ).scalars()
            )
            if not soltas:
                return 0
            await session.execute(
                text(
                    f"DELETE FROM {verificar_margem.SNAPSHOT_TABLE} "  # noqa: S608 — constante
                    "WHERE bling_order_item_id IN :ids"
                ).bindparams(bindparam("ids", expanding=True)),
                {"ids": soltas},
            )
            await record_margem_audit(
                session,
                acao="status",
                pedido_bling=str(numero or ""),
                bling_id=int(bling_id),
                sku=None,
                valor_antigo="Aprovado",
                valor_novo=None,
                origem=ORIGEM_MARGEM_SEM_PRODUTO,
                mudado_por=None,
            )
            await session.flush()
        return len(soltas)
    except Exception as exc:  # noqa: BLE001 — só o tipo: nada do pedido no log
        logger.warning(
            "pedido_ajuste_local_soltar_pino_falhou", bling_id=bling_id, err=type(exc).__name__
        )
        return 0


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
