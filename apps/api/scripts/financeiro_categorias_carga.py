"""Categorias financeiras: a carga única do Financeiro fase 2 (M-1093, 17/12/2026); simula antes.

Depois da migration 0699 (que cria a tabela vazia): as 64 categorias do Bling com o mesmo nome e o
mesmo grupo (o código do Bling em `bling_id`), 12 delas como "fora do resultado" e 52 como despesa,
mais "Vendas em marketplace" (receita, sem grupo). O que vai entrar sai na tela antes
(services/financeiro_categorias_carga.py); rodar de novo não repete nada.

Uso (contêiner avulso):
  docker compose -f docker-compose.yml -f docker-compose.prod.yml run -T --rm --no-deps api \\
    python -m scripts.financeiro_categorias_carga
  docker compose ... run -T --rm --no-deps api \\
    python -m scripts.financeiro_categorias_carga --gravar
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import sys

from app.db import SessionLocal
from app.services.financeiro_categorias_carga import carga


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
