"""M-277 — conferência "hoje × depois" da DUIMP da nota, pela linha de comando. SÓ LÊ.

O mesmo Excel de GET /api/nf-cadastro/duimp/conferencia.xlsx (services/nf_duimp_conferencia):
abas "Produto primeiro" e "Kit pelas peças", a regra em vigor × cada chave ligada, só os produtos
que mudam. A conexão abre com `default_transaction_read_only=on` (o banco recusa qualquer escrita)
e nada é gravado. Imprime o resumo de cada aba e as linhas diferentes (separadas por TAB).

Uso (dentro do container da API):
    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T api \\
        python -m scripts.nf_duimp_conferencia --saida /tmp/nf_duimp_conferencia.xlsx
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import get_settings
from app.services import nf_duimp_conferencia as conf
from app.services import nf_emissao_gerar as nf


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


def imprimir(abas: list[conf.AbaConferencia], saida: Callable[[str], None] = print) -> None:
    regra = nf.regra_duimp_em_vigor()
    saida(
        "Regra em vigor: "
        f"Produto primeiro {'LIGADA' if regra.produto_primeiro else 'desligada'}, "
        f"Kit pelas peças {'LIGADA' if regra.kit_pelas_pecas else 'desligada'}."
    )
    for aba in abas:
        saida(f"\n{aba.titulo}: {aba.resumo}")
        if aba.diferentes:
            saida("\t".join(conf.COLUNAS))
        for linha in aba.diferentes:
            # M-284: a linha que não cabe na observação da nota (no Excel, em vermelho)
            marca = "\t(não cabe na observação da nota)" if linha.passa_do_limite else ""
            saida("\t".join(linha.valores()) + marca)


async def _rodar(args: argparse.Namespace) -> int:
    engine = _engine_so_leitura()
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            abas = await conf.conferir(session)
            await session.rollback()
    finally:
        await engine.dispose()
    imprimir(abas)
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
    return asyncio.run(_rodar(p.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
