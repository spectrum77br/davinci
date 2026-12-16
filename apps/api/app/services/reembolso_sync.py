"""O que os reembolsos descontam: a regra ÚNICA da Conciliação e do `bling_orders.reembolso`.

Desde a virada (11/12/2026) há duas tabelas: a antiga (`refunds`), que os lançamentos automáticos e
o Atendimento seguem gravando, e a nova (`reembolsos`, Pedidos › Reembolsos), que tem as CÓPIAS da
antiga e o que a pessoa lança pela tela. Até 15/12/2026 as contas liam só a antiga, e o reembolso
lançado pela tela nova não descontava de nada. `reembolsos_que_contam` junta as duas sem contar
duas vezes. Por origem, na tabela nova:

- `tela` (o + Reembolso): CONTA, só o negativo (o que saiu para o cliente), a partir do lançamento.
  Não espera um "conferido" (a tela nova não tem esse passo) nem o Pago de Contas a Pagar.
  O positivo é a receber da PLATAFORMA: quando ela paga, o crédito chega no extrato e já entra no
  recebido do pedido; somar aqui contaria o mesmo dinheiro duas vezes.
- `migrado`, `automatico` e `garantia`: cópias da tabela antiga. Não contam aqui: contam por ela.
- `manutencao`: o custo do lançamento da Devolução, que já está no reembolso da linha antiga de
  Manutenção (routers/devolutions._sync_manutencao_to_refund). Não conta.
- `chamado`: o que a plataforma pagou no chamado. Como o positivo da tela, chega pelo extrato.

A linha antiga cuja cópia a pessoa EXCLUIU na tela nova deixa de contar (a antiga fica de só
leitura, ninguém mais a apaga por lá): é o que permite excluir a antiga e lançar de novo pela tela
nova sem descontar em dobro. A linha nova excluída é apagada e some sozinha.

A tela Margem lê a mesma regra no banco (`vw_reembolsos_que_contam`, migration 0657): mudou aqui,
muda lá (test_reembolso_novo_desconta confere que as duas dão o mesmo).
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import (
    CompoundSelect,
    Numeric,
    Text,
    cast,
    exists,
    func,
    literal,
    select,
    true,
    union_all,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, Refund
from app.models.reembolso import Reembolso

ORIGEM_TELA = "tela"


def reembolsos_que_contam(numeros: Collection[str]) -> CompoundSelect:
    """As linhas (pedido, valor, conferido) que descontam dos pedidos `numeros` (o número do
    sistema). `valor` com o sinal das duas tabelas: negativo = saiu para o cliente. `conferido` só
    separa as linhas antigas (o check da tela antiga); as da tela nova vêm sempre conferidas."""
    copia_excluida = exists().where(
        Reembolso.origem_ref
        == literal("refund:", Text) + cast(Refund.id, Text) + literal(":reembolso", Text),
        Reembolso.excluido_em.is_not(None),
    )
    antigos = select(
        Refund.pedido_bling.label("pedido"),
        cast(Refund.reembolso, Numeric(14, 2)).label("valor"),
        Refund.conferido.label("conferido"),
    ).where(Refund.pedido_bling.in_(numeros), ~copia_excluida)
    da_tela = select(Reembolso.pedido_interno, Reembolso.valor, true()).where(
        Reembolso.pedido_interno.in_(numeros),
        Reembolso.origem == ORIGEM_TELA,
        Reembolso.excluido_em.is_(None),
        Reembolso.valor < 0,
    )
    return union_all(antigos, da_tela)


def muda_a_conta(r: Reembolso) -> bool:
    """Incluir ou excluir esta linha da tabela nova muda o que desconta do pedido? (A cópia do
    prejuízo e a sem valor não: só a parte "reembolso" da linha antiga desconta.)"""
    if r.origem == ORIGEM_TELA:
        return r.valor is not None and r.valor < 0
    return (r.origem_ref or "").startswith("refund:") and r.origem_ref.endswith(":reembolso")


async def sync_reembolso_for_pedido(session: AsyncSession, pedido_bling: str | None) -> None:
    """Grava em `bling_orders.reembolso` a soma (com sinal) dos reembolsos do pedido: das linhas
    antigas, só as CONFERIDAS; as da tela nova, todas. Casa por `numero` (== refunds.pedido_bling)
    e grava o MESMO total em todas as linhas (itens) do pedido — a vw_bling_pedidos rateia por
    item_proportion, então o valor cheio em cada linha não duplica.

    Usada por quem grava reembolso (a tela antiga, o Atendimento, Pedidos › Reembolsos) e pelo
    ingest de pedidos (bling_orders.upsert_order): o re-ingest insere linhas novas com reembolso=0
    (server_default), e o pedido NOVO que já tinha reembolso lançado nasceria com 0.

    Recompute-from-scratch: idempotente. NÃO faz commit — o caller controla a transação."""
    pedido = (pedido_bling or "").strip()
    if not pedido:
        return
    # Trava o pedido antes de somar: dois reembolsos gravados juntos, o segundo soma com o primeiro.
    await session.execute(
        select(BlingOrder.id)
        .where(BlingOrder.numero == pedido)
        .order_by(BlingOrder.id)
        .with_for_update()
    )
    contam = reembolsos_que_contam([pedido]).subquery()
    total = (
        await session.execute(
            select(func.coalesce(func.sum(contam.c.valor), 0)).where(contam.c.conferido.is_(True))
        )
    ).scalar_one()
    await session.execute(
        update(BlingOrder)
        .where(
            BlingOrder.bling_id.in_(
                select(BlingOrder.bling_id).where(
                    BlingOrder.numero == pedido,
                    BlingOrder.bling_id.is_not(None),
                )
            )
        )
        .values(reembolso=float(total or 0))
    )
