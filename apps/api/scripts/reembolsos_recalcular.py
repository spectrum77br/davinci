"""Acerta os pedidos que já tinham reembolso na tela nova antes de ele descontar (15/12/2026).
SÓ SIMULA por padrão.

Os pedidos são os que têm reembolso lançado em Pedidos › Reembolsos e os que tiveram a linha antiga
excluída por lá. Para cada um: refaz `bling_orders.reembolso` e relê a cópia da tela Margem. A
Conciliação não precisa: lê os reembolsos na rodada dela. Rodar de novo não muda nada. Nenhum dado
de comprador é mostrado: só o número do pedido e o valor.

Uso (no servidor, depois do deploy, da migration 0654 e do OK do Eduardo):
  docker exec davinci-api-1 python -m scripts.reembolsos_recalcular            # simula
  docker exec davinci-api-1 python -m scripts.reembolsos_recalcular --gravar   # grava
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import func, select

from app.db import session_scope
from app.models import BlingOrder
from app.models.reembolso import Reembolso
from app.services import verificar_margem
from app.services.reembolso_sync import (
    muda_a_conta,
    reembolsos_que_contam,
    sync_reembolso_for_pedido,
)


async def pedidos_a_acertar(s) -> list[str]:
    linhas = await s.execute(
        select(Reembolso).where(
            (Reembolso.origem == "tela") | Reembolso.excluido_em.is_not(None),
            Reembolso.pedido_interno.is_not(None),
        )
    )
    return sorted({r.pedido_interno for r in linhas.scalars() if muda_a_conta(r)})


async def main(gravar: bool) -> None:
    async with session_scope() as s:
        pedidos = await pedidos_a_acertar(s)
        for numero in pedidos:
            contam = reembolsos_que_contam([numero]).subquery()
            total = await s.scalar(select(func.coalesce(func.sum(contam.c.valor), 0)))
            antes = await s.scalar(
                select(func.max(BlingOrder.reembolso)).where(BlingOrder.numero == numero)
            )
            print(f"{numero}: no pedido {antes or 0:.2f} · reembolsos que contam {total:.2f}")
            if gravar:
                await sync_reembolso_for_pedido(s, numero)
                await s.commit()
                await verificar_margem.refresh_silent(s, pedido_bling=numero)
    print(f"{len(pedidos)} pedido(s) {'acertado(s)' if gravar else 'a acertar (simulação)'}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só simula)")
    asyncio.run(main(p.parse_args().gravar))
