"""M-277 — conferência "hoje × depois" da DUIMP da nota, pela linha de comando. SÓ LÊ.

O mesmo Excel de GET /api/nf-cadastro/duimp/conferencia.xlsx (services/nf_duimp_conferencia), com
as cinco abas. A conexão abre com `default_transaction_read_only=on` (o banco recusa qualquer
escrita) e nada é gravado. Imprime a regra em vigor, o alto de cada aba, o tempo da conta e as
linhas (separadas por TAB); com `--resumo`, sem as linhas.

Uso (dentro do container da API):
    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T api \\
        python -m scripts.nf_duimp_conferencia --saida /tmp/nf_duimp_conferencia.xlsx
    (... --resumo: só os números do alto de cada aba, sem o Excel)
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import get_settings
from app.services import nf_duimp_conferencia as conf


def _engine_so_leitura():
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m277-conferencia",
                "default_transaction_read_only": "on",
            }
        },
    )


def imprimir(
    abas: list[conf.AbaConferencia | conf.AbaSoProduto],
    saida: Callable[[str], None] = print,
    *,
    so_resumo: bool = False,
) -> None:
    saida(conf.frase_da_regra())
    for aba in abas:
        saida(f"\n{aba.titulo}: {aba.resumo}")
        if so_resumo or not aba.linhas:
            continue
        saida("\t".join(aba.colunas))
        for linha, vermelha in zip(aba.linhas, aba.vermelhas, strict=True):
            # M-284: a linha que não cabe na observação da nota (no Excel, em vermelho)
            marca = "\t(não cabe na observação da nota)" if vermelha else ""
            saida("\t".join(linha) + marca)


async def _rodar(args: argparse.Namespace) -> int:
    engine = _engine_so_leitura()
    inicio = time.monotonic()
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            abas = await conf.conferir(session)
            await session.rollback()
    finally:
        await engine.dispose()
    segundos = time.monotonic() - inicio
    imprimir(abas, so_resumo=args.resumo)
    print(f"\nTempo da conta: {segundos:.1f} s")
    if args.saida:
        Path(args.saida).write_bytes(conf.planilha(abas).getvalue())
        print(f"\nExcel: {args.saida}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="nf_duimp_conferencia",
        description='M-277: DUIMP da nota "hoje × depois" (só lê).',
    )
    p.add_argument("--saida", help="onde gravar o Excel (ex.: /tmp/nf_duimp_conferencia.xlsx)")
    p.add_argument("--resumo", action="store_true", help="só os números do alto de cada aba")
    return asyncio.run(_rodar(p.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
