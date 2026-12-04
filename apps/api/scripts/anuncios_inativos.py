"""Anúncios inativos: a prévia do que sairia da base e a rodada de verdade (M-465, 04/12/2026).

    python -m scripts.anuncios_inativos                              # prévia: só leitura
    python -m scripts.anuncios_inativos --planilha /tmp/inativos.xlsx
    python -m scripts.anuncios_inativos --planilha - | tail -1 | base64 -d > inativos.xlsx
    python -m scripts.anuncios_inativos --apagar                     # apaga de verdade

A prévia roda antes da migration 0568 e com a transação só de leitura. `--planilha` grava as abas
"Sairiam" e "Ficam"; com `-`, a planilha sai em base64 na última linha, para trazer o arquivo de um
contêiner avulso. `--apagar` não depende de ANUNCIOS_INATIVOS_APAGAR (a chave é da rodada diária).
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import base64
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from sqlalchemy import text

from app.db import session_scope
from app.services import anuncios_inativos as ai

COLUNAS = {
    "Loja": 12,
    "Conta": 18,
    "Anúncio": 24,
    "SKU": 28,
    "Título": 60,
    "Situação": 10,
    "Lido em": 12,
    "Variações": 10,
    "Vínculos": 10,
    "Por que fica": 64,
}


def planilha(avaliados: list[ai.Avaliado]) -> bytes:
    livro = Workbook(write_only=True)
    for nome, fica in (("Sairiam", False), ("Ficam", True)):
        colunas = [c for c in COLUNAS if fica or c != "Por que fica"]
        aba = livro.create_sheet(nome)
        aba.freeze_panes = "A2"
        for n, coluna in enumerate(colunas):
            aba.column_dimensions[chr(ord("A") + n)].width = COLUNAS[coluna]
        titulos = [WriteOnlyCell(aba, value=c) for c in colunas]
        for celula in titulos:
            celula.font = Font(bold=True)
        aba.append(titulos)
        linhas = [a for a in avaliados if bool(a.motivo) is fica]
        for a in sorted(linhas, key=lambda a: (a.listing.platform.value, a.conta, a.chave)):
            x = a.listing
            valores: list[Any] = [
                x.platform.value,
                a.conta,
                x.external_id,
                x.sku,
                x.title,
                x.status.value,
                x.imported_at.date(),
                len(a.variacoes),
                len(a.vinculos),
                a.motivo,
            ]
            aba.append(valores[: len(colunas)])
    saida = BytesIO()
    livro.save(saida)
    return saida.getvalue()


def imprimir(resumo: dict[str, Any], *, apagou: bool) -> None:
    saem = "apagados" if apagou else "sairiam"
    total = resumo["apagados"] + resumo["ficaram"]
    print(f"{total} anúncios inativos: {resumo['apagados']} {saem}, {resumo['ficaram']} ficam\n")
    for c in resumo["por_conta"]:
        conta = f"{c['loja']:<10} {c['conta']:<20}"
        print(f"  {conta} {c['apagados']:>4} {saem} {c['ficaram']:>4} ficam")
    print("\nPor que ficam:")
    for motivo, n in resumo["por_motivo"].items():
        print(f"  {n:>4}  {motivo}")
    if resumo.get("falhas"):
        print(f"\n{resumo['falhas']} não foram conferidos por erro (veja o log): rode de novo.")


async def rodar(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="anuncios_inativos")
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--planilha", metavar="CAMINHO", help="grava a lista completa (- = base64)")
    modo.add_argument("--apagar", action="store_true", help="apaga de verdade")
    args = p.parse_args(argv)
    if args.apagar:
        imprimir(await ai.apagar(), apagou=True)
        return
    async with session_scope() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        avaliados = await ai.avaliar(session)
        so_variacoes = await ai.so_nas_variacoes(session)
    imprimir(ai.resumir(avaliados), apagou=False)
    print(f"\nFora da conta: {so_variacoes} inativos que só existem na lista de variações.")
    print("Prévia: nada foi apagado.")
    if args.planilha == "-":
        print(base64.b64encode(planilha(avaliados)).decode())
    elif args.planilha:
        with open(args.planilha, "wb") as arquivo:
            arquivo.write(planilha(avaliados))
        print(f"Planilha: {args.planilha}")


if __name__ == "__main__":
    asyncio.run(rodar())
