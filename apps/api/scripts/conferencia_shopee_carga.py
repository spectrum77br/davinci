"""Carga do passado da Shopee no histórico da Conferência (M-434, 04/12/2026).

    python -m scripts.conferencia_shopee_carga            # mostra quantas partes e desfaz
    python -m scripts.conferencia_shopee_carga --gravar   # põe na fila do robô do Mac

Só das 22:30 às 05:00 (de Brasília) e com CONFERENCIA_SHOPEE_DIARIA=true. Rodar de novo pede só os
dias que o histórico ainda não tem (por_dia.abrir_carga).
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime

from app.config import get_settings
from app.db import session_scope
from app.services.conferencia_shopee import fila, por_dia


async def rodar(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="conferencia_shopee_carga")
    p.add_argument("--gravar", action="store_true")
    gravar = p.parse_args(argv).gravar
    if not get_settings().conferencia_shopee_diaria:
        print("A leitura por dia está desligada (CONFERENCIA_SHOPEE_DIARIA).")
        return
    async with session_scope() as session:
        try:
            partes = await por_dia.abrir_carga(session, datetime.now(UTC))
        except fila.FilaError as e:
            await session.rollback()
            print(f"Nada foi para a fila: {e.code}")
            return
        print(f"{partes} parte(s) para ler.")
        if not (gravar and partes):
            await session.rollback()
            print("Nada foi gravado. Para pôr na fila: --gravar")


if __name__ == "__main__":
    asyncio.run(rodar())
