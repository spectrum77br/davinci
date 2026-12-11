"""Migração da tela antiga Reembolso para a tabela nova (M-749, Prévia 142, Parte D).
SÓ SIMULA por padrão.

O que faz (regras: app/services/reembolsos.py):
- cada linha da tabela antiga (`refunds`) vira uma ou duas linhas ANTIGAS na tabela nova
  (`reembolsos`, origem "migrado"): só Prejuízo → Valor = −Prejuízo; só Reembolso → Valor =
  Reembolso; os dois → duas linhas ("Prejuízo" e "Reembolso da plataforma");
- o custo da Manutenção de cada lançamento da Devolução é ligado à linha antiga de mesmo valor do
  pedido; o que faltar entra (sem repetir);
- grava a VIRADA: a partir dela a tela antiga fica só de leitura e os lançamentos automáticos
  (frete, extravio, sucata, reembolso ao cliente, garantia, manutenção) entram na tabela nova como
  NOVOS.
A tabela antiga não muda. Rodar de novo não repete nada. Nenhum dado de comprador é mostrado: só
contagens.

Uso (no servidor, depois do deploy, da migration 0615 e do OK do Eduardo/Marco):
  docker exec davinci-api-1 python -m scripts.reembolsos_migrar                      # simula
  docker exec davinci-api-1 python -m scripts.reembolsos_migrar --gravar             # grava
  docker exec davinci-api-1 python -m scripts.reembolsos_migrar --desfazer           # mostra
  docker exec davinci-api-1 python -m scripts.reembolsos_migrar --desfazer --gravar  # apaga as
        # linhas migradas e a virada (as novas, incluídas na tela ou automáticas, ficam)
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
from collections import Counter

from sqlalchemy import delete, func, select

from app.db import session_scope
from app.models import Refund
from app.models.reembolso import ORIGEM_MIGRADO, Reembolso, ReembolsoVirada
from app.services import reembolsos as regras

QUEM = "scripts.reembolsos_migrar"


async def _resumo(s) -> None:
    antigas = (await s.execute(select(func.count()).select_from(Refund))).scalar_one()
    pedidos = (await s.execute(select(func.count(func.distinct(Refund.pedido_bling))))).scalar_one()
    linhas = (
        (await s.execute(select(Reembolso).where(Reembolso.origem == ORIGEM_MIGRADO)))
        .scalars()
        .all()
    )
    vivas = [r for r in linhas if r.excluido_em is None]
    estados = Counter(regras.estado(r) for r in vivas)
    abertos = [r for r in vivas if regras.estado(r) == "antigo"]
    divididas = sum(1 for r in linhas if (r.origem_ref or "").endswith(":reembolso")) + sum(
        1 for r in linhas if (r.origem_ref or "").endswith(":prejuizo")
    )
    refs = Counter((r.origem_ref or "").rsplit(":", 1)[0] for r in linhas)
    print(f"Tabela antiga: {antigas} linhas, {pedidos} pedidos")
    print(f"Tabela nova (migradas): {len(linhas)} linhas")
    print(f"  linhas antigas que viraram duas: {sum(1 for n in refs.values() if n == 2)}")
    print(f"  com valor: {divididas}")
    print(f'  Contas "Finalizado": {estados["finalizado"]}')
    print(
        f'  Contas "—" (antiga não finalizada): {estados["antigo"]}'
        f" ({sum(1 for r in abertos if r.valor < 0)} a pagar,"
        f" {sum(1 for r in abertos if r.valor > 0)} a receber)"
    )
    print(f'  Contas "—" (sem valor): {estados["sem_valor"]}')
    print(f"  Pedido vazio (pedido interno): {sum(1 for r in vivas if not r.pedido)}")
    print(f"  Sem tipo: {sum(1 for r in vivas if r.tipo_id is None)}")
    print(f"  Sem centro de custo: {sum(1 for r in vivas if r.centro_custo_id is None)}")
    print(f"  com Chamado: {sum(1 for r in vivas if r.chamado)}")
    print(f"  ligadas a lançamento da Manutenção: {sum(1 for r in linhas if r.lancamento_id)}")


async def _migrar(s) -> None:
    antigos = (await s.execute(select(Refund).order_by(Refund.created_at))).scalars().all()
    n = await regras.espelhar_antigos(s, antigos, migracao=True)
    m = await regras.espelhar_lancamentos(s, migracao=True)
    print(f"Linhas antigas → novas: {n.criadas} a criar, {n.mudadas} a mudar, {n.tiradas} a tirar")
    print(f"Custos da Manutenção: {m.ligadas} já estavam (ligados), {m.criadas} a incluir")
    await _resumo(s)


async def _desfazer(s) -> None:
    migradas = (
        await s.execute(
            select(func.count()).select_from(Reembolso).where(Reembolso.origem == ORIGEM_MIGRADO)
        )
    ).scalar_one()
    outras = (
        await s.execute(
            select(func.count()).select_from(Reembolso).where(Reembolso.origem != ORIGEM_MIGRADO)
        )
    ).scalar_one()
    print(f"Desfazer: {migradas} linhas migradas sairiam; {outras} novas ficam; a virada sai")
    await s.execute(delete(Reembolso).where(Reembolso.origem == ORIGEM_MIGRADO))
    await s.execute(delete(ReembolsoVirada))


async def _rodar(gravar: bool, desfazer: bool) -> None:
    async with session_scope() as s:
        virada = await regras.virada(s)
        print(f"Virada: {'gravada em ' + str(virada.migrado_em) if virada else 'ainda não'}")
        if desfazer:
            await _desfazer(s)
        else:
            await _migrar(s)
            if virada is None:
                s.add(ReembolsoVirada(id=1, por=QUEM))
        if not gravar:
            print(
                "SIMULAÇÃO: nada foi gravado. Para gravar:"
                f" {'--desfazer --gravar' if desfazer else '--gravar'}"
            )
            await s.rollback()
            return
        await s.flush()
        print("GRAVADO.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só simula)")
    p.add_argument("--desfazer", action="store_true", help="tira as linhas migradas e a virada")
    a = p.parse_args()
    asyncio.run(_rodar(a.gravar, a.desfazer))
