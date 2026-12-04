"""Ads do Mercado Livre por dia: a carga do que já passou (M-426, 04/12/2026). SÓ SIMULA por padrão.

A coleta de 30 em 30 min cuida dos últimos 7 dias. Este script completa os dias de antes, até os 90
que o Mercado Livre guarda, nas contas marcadas na Conferência: a venda, as impressões, os cliques e
as unidades do dia e, na conta de mais de um centro de custo, a divisão entre os centros
(services/conferencia_shopee/ads_ml.py).

Só muda essas colunas, nos dias que já têm linha em `marketing_gasto_dia`: o `gasto_ads` (o
Investimento do Faturamento) não é tocado. A migration 0564 vem antes.

A simulação lê o Mercado Livre e não grava nada nem renova token (conta de token vencido aparece com
erro: rode de novo depois que o worker renovar). Rodar de novo só divide o que falta.

Uso (contêiner avulso: a leitura é longa e o `exec` morre se alguém publicar no meio):
  docker compose -f docker-compose.yml -f docker-compose.prod.yml run -T --rm --no-deps api \\
    python -m scripts.ads_ml_dia_carga
  docker compose ... run -T --rm --no-deps api python -m scripts.ads_ml_dia_carga --gravar
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import sys

from app.services.conferencia_shopee import ads_ml
from app.services.ml_ads import ML_ADS_MAX_DIAS


def _linha(r: dict) -> str:
    if r.get("sem_ads"):
        return f"  {r['conta']:<14} sem Mercado Ads"
    if "erro" in r:
        return f"  {r['conta']:<14} ERRO: {r['erro']}"
    return (
        f"  {r['conta']:<14} dias={r['dias']} faltava dividir={r['faltavam']} "
        f"divididos={r['divididos']} chamadas={r['chamadas']} "
        f"gasto dividido=R$ {r['gasto_dividido']:.2f}, só da conta=R$ {r['so_da_conta']:.2f}"
    )


async def main(dias: int, gravar: bool) -> int:
    contas = await ads_ml.atualizar(dias, reler=True, gravar=gravar)
    print("GRAVADO" if gravar else "SIMULAÇÃO: nada gravado (--gravar para gravar)")
    for r in contas:
        print(_linha(r))
    return 1 if any("erro" in r for r in contas) else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    p.add_argument("--dias", type=int, default=ML_ADS_MAX_DIAS, help="quantos dias para trás")
    p.add_argument("--gravar", action="store_true", help="grava (sem isto só simula)")
    a = p.parse_args()
    sys.exit(asyncio.run(main(a.dias, a.gravar)))
