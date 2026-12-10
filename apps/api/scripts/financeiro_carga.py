"""Carga inicial do Financeiro (M-726, Prévia 137). SÓ SIMULA por padrão.

Cria em Cadastros › Financeiro os Fornecedores pelos nomes curtos da coluna Serviço da Contas a
pagar
e os Clientes pela Contas a receber (regras em app/services/financeiro_carga.py). Só o nome: os
outros campos ficam vazios. Rodar de novo não cria nada (o nome que já existe fica como está).

Uso (no servidor, depois do deploy e do OK do Eduardo):
  docker exec davinci-api-1 python -m scripts.financeiro_carga                       # simula
  docker exec davinci-api-1 python -m scripts.financeiro_carga --gravar              # grava
  docker exec davinci-api-1 python -m scripts.financeiro_carga --desfazer            # mostra o que
                                                                                     # sairia
  docker exec davinci-api-1 python -m scripts.financeiro_carga --desfazer --gravar   # apaga

O desfazer só apaga o que a carga criou e ninguém mexeu (sem uso, nunca editado, só com o nome).
O que grava (ou apaga) entra no Histórico como "Sistema", numa transação só.
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
from uuid import uuid4

from app.db import session_scope
from app.historico import sistema as historico_sistema
from app.services import financeiro_carga as carga

ROTA = "/api/financeiro/agentes/fornecedor"


def _mostrar(plano: carga.PlanoAgentes) -> None:
    for papel in ("fornecedor", "cliente"):
        nomes = [n for n in plano.nomes if n.papel == papel]
        criar = [n for n in nomes if not n.ja_existe]
        print(f"{papel.capitalize()}: {len(criar)} a criar, {len(nomes) - len(criar)} já existem")
        for n in nomes:
            marca = "já existe" if n.ja_existe else "CRIAR"
            extra = f" (grafias: {', '.join(n.grafias)})" if len(n.grafias) > 1 else ""
            veio = "; ".join(f"“{o}”" for o in n.origens)
            print(f"  {marca:<9} {n.nome:<20} {n.linhas} linha(s){extra} ← {veio}")
    if plano.vazios:
        print(f"Vazios (não criam nada): {len(plano.vazios)}")
        for v in plano.vazios:
            print(f"  {v}")


def _mostrar_desfazer(plano: carga.PlanoDesfazer) -> None:
    print(f"Desfazer: {len(plano.sair)} sairiam; {len(plano.ficam)} ficam")
    for papel, nome in plano.sair:
        print(f"  SAI       {papel:<10} {nome}")
    for papel, nome, motivo in plano.ficam:
        print(f"  fica      {papel:<10} {nome} ({motivo})")


async def _rodar(gravar: bool, desfazer: bool) -> None:
    async with session_scope() as s:
        if desfazer:
            plano_d = await carga.planejar_desfazer(s)
            _mostrar_desfazer(plano_d)
        else:
            plano = await carga.ler_plano_agentes(s)
            _mostrar(plano)
        if not gravar:
            comando = "--desfazer --gravar" if desfazer else "--gravar"
            print(f"SIMULAÇÃO: nada foi gravado. Para gravar: {comando}")
            await s.rollback()
            return
        req = uuid4()
        await historico_sistema.marcar(s, req)
        if desfazer:
            n = await carga.desfazer_agentes(s, plano_d)
            acao = f"Carga M-726 desfeita: {n} cadastro(s) apagado(s)"
        else:
            n = await carga.gravar_agentes(s, plano)
            acao = f"Carga M-726: {n} cadastro(s) criado(s)"
        await historico_sistema.registrar(s, req, metodo="POST", rota=ROTA, acao=acao)
        await historico_sistema.desmarcar(s)
        print(f"GRAVADO: {acao}.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só simula)")
    p.add_argument(
        "--desfazer", action="store_true", help="apaga o que a carga criou e ninguém mexeu"
    )
    a = p.parse_args()
    asyncio.run(_rodar(a.gravar, a.desfazer))


if __name__ == "__main__":
    main()
