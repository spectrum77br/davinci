"""Contas financeiras: a carga única do Financeiro fase 1 (M-1067, 17/12/2026); simula antes.

Depois da migration 0698 (que dá o tipo 'banco' e o nome "empresa · banco" às linhas de hoje):
BMP inativa, a linha MP da Barbosa como carteira Mercado Pago e uma carteira para cada conta de
marketplace (ML/mercadolivre, Shopee, Amazon, Temu e TikTok) de Cadastros › Contas. O que vai mudar
sai na tela antes (services/contas_financeiras_carga.py); rodar de novo não repete nada.

Uso (contêiner avulso):
  docker compose -f docker-compose.yml -f docker-compose.prod.yml run -T --rm --no-deps api \\
    python -m scripts.contas_financeiras_carga
  docker compose ... run -T --rm --no-deps api python -m scripts.contas_financeiras_carga --gravar
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import sys

from app.db import SessionLocal
from app.services.contas_financeiras_carga import carga


async def main(gravar: bool) -> int:
    async with SessionLocal() as session:
        r = await carga(session, gravar=gravar)
    for linha in r.linhas():
        print(linha)
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    p.add_argument("--gravar", action="store_true", help="grava (sem isto só simula)")
    a = p.parse_args()
    sys.exit(asyncio.run(main(a.gravar)))
