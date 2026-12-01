"""Preenche `nf_etiqueta_arquivo.rastreio_impresso` das etiquetas que JÁ estavam no banco.

01/12/2026.

A migration 0538 criou a coluna vazia; dali em diante a subida da etiqueta
(`/agent/etiqueta`, `/agent/etiqueta-lote`) grava o código impresso (Anjun da Temu
`AJ` + 15, Shein `GC` + 16 — services/nf_etiqueta_codigo). As etiquetas que subiram
ANTES ficam vazias até este script, que lê o código no PDF guardado (o transform da
etiqueta não apaga o código de rastreio: é o mesmo PDF de onde o `temu_rastreio` já
lê o AJ).

SECO POR PADRÃO: sem `--gravar` só conta. Com `--gravar`, grava o código e o
`updated_at` (a câmera da bancada busca de novo o pedido que mudou), um lote por
transação. Retomável: só mexe em etiqueta com a coluna vazia. Só lê o banco do
DaVinci: nada vai para loja, Bling ou comprador.

Uso (no servidor, em /opt/davinci, dentro do container da API, DEPOIS do
`alembic upgrade head`):
    # seco (só conta):
    docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
      exec -T api python -m scripts.etiqueta_rastreio_backfill
    # grava:
    docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
      exec -T api python -m scripts.etiqueta_rastreio_backfill --gravar
    docker compose ... exec -T api python -m scripts.etiqueta_rastreio_backfill --gravar --dias 10

  --gravar      grava (sem ele, só conta).
  --dias N      só etiquetas que subiram/mudaram nos últimos N dias (padrão 7; a
                câmera olha hoje + 3 dias).
  --todas       todas as lojas (padrão: só pedidos de loja Temu e Shein).
  --lote N      etiquetas por transação (padrão 100).

A saída é o resumo em JSON: só contagens (nenhum código, nenhum dado de comprador).
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, NfEtiquetaArquivo, StoreInfo
from app.services import nf_etiqueta_codigo

PLATAFORMAS = ("temu", "shein")


async def preencher(
    session: AsyncSession,
    *,
    gravar: bool = False,
    dias: int = 7,
    todas: bool = False,
    lote: int = 100,
) -> dict[str, int]:
    """Lê o código das etiquetas com `rastreio_impresso` vazio e (com `gravar`)
    grava. Devolve só contagens."""
    corte = datetime.now(UTC) - timedelta(days=dias)
    q = select(NfEtiquetaArquivo.id).where(
        NfEtiquetaArquivo.rastreio_impresso.is_(None),
        NfEtiquetaArquivo.size_bytes > 0,
        func.greatest(NfEtiquetaArquivo.created_at, NfEtiquetaArquivo.updated_at) >= corte,
    )
    if not todas:
        q = q.where(
            exists()
            .where(BlingOrder.numero == NfEtiquetaArquivo.pedido_bling)
            .where(StoreInfo.bling_store_id == BlingOrder.loja)
            .where(func.lower(StoreInfo.platform).in_(PLATAFORMAS))
        )
    ids = list((await session.execute(q.order_by(NfEtiquetaArquivo.created_at))).scalars())
    resumo = {
        "etiquetas_lidas": 0,
        "com_codigo": 0,
        "anjun": 0,
        "shein": 0,
        "sem_codigo": 0,
        "gravadas": 0,
    }
    for i in range(0, len(ids), max(1, lote)):
        for id_ in ids[i : i + lote]:
            blob = (
                await session.execute(
                    select(NfEtiquetaArquivo.blob).where(NfEtiquetaArquivo.id == id_)
                )
            ).scalar_one_or_none()
            resumo["etiquetas_lidas"] += 1
            codigo = nf_etiqueta_codigo.codigo_no_pdf(blob)
            if codigo is None:
                resumo["sem_codigo"] += 1
                continue
            resumo["com_codigo"] += 1
            resumo["anjun" if codigo.startswith("AJ") else "shein"] += 1
            if gravar:
                r = await session.execute(
                    update(NfEtiquetaArquivo)
                    .where(
                        NfEtiquetaArquivo.id == id_, NfEtiquetaArquivo.rastreio_impresso.is_(None)
                    )
                    .values(rastreio_impresso=codigo, updated_at=func.now())
                )
                resumo["gravadas"] += r.rowcount or 0
        if gravar:
            await session.commit()
        else:
            await session.rollback()
    return resumo


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="etiqueta_rastreio_backfill",
        description="Preenche o código impresso (Anjun/Shein) das etiquetas já guardadas"
        " (seco por padrão).",
    )
    p.add_argument("--gravar", action="store_true", help="grava (sem ele, só conta)")
    p.add_argument("--dias", type=int, default=7, help="etiquetas dos últimos N dias")
    p.add_argument("--todas", action="store_true", help="todas as lojas, não só Temu e Shein")
    p.add_argument("--lote", type=int, default=100, help="etiquetas por transação")
    args = p.parse_args(argv)
    if args.dias < 1 or args.lote < 1:
        p.error("--dias e --lote precisam ser maiores que zero")
    return args


async def _rodar(args: argparse.Namespace) -> int:
    from app.db import session_scope

    async with session_scope() as session:
        resumo = await preencher(
            session, gravar=args.gravar, dias=args.dias, todas=args.todas, lote=args.lote
        )
    print(
        json.dumps(
            {"modo": "gravar" if args.gravar else "seco", **resumo}, ensure_ascii=False, indent=2
        )
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
