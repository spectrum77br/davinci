"""M-518/M-525 (06/12/2026) — a lista de produtos do Produtos 2 para as cargas iniciais de Compras e
Vendas do DaVinci (scripts/produto_compras_carga_m518.py e scripts/produto_vendas_carga_m525.py).

O cadastro do Produtos 2 mora no ERP desde 03/12/2026; o contêiner da api do DaVinci não lê este
banco. Este roteiro SÓ LÊ (o banco é aberto só para leitura, release.connect) e escreve na saída uma
linha por produto, separada por tabulação:

    código, tipo (simple, kit ou service), situação (active, inactive ou deleted), categoria, nome

A situação é a da ficha (product_details.details: a gravada; sem ficha, a da origem), a mesma que a
lista do Produtos 2 mostra; a categoria é a do produto (a última da hierarquia, como o filtro
Categoria). A carga do DaVinci recebe a lista pela entrada (`--erp -`):

    docker exec -w /app davinci-erp_worker-1 uv run --no-sync python -m \\
        app.erp_local.produtos_numeros_m518 --database /var/lib/davinci-erp/erp.sqlite3 \\
      | docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --no-deps -T \\
        api python -m scripts.produto_compras_carga_m518 --erp -
"""

# ruff: noqa: T201

import argparse
import sqlite3
import sys
from pathlib import Path

from app.erp_local import categories, product_details, release


def _limpo(texto) -> str:
    return " ".join(str(texto or "").split())


def linhas(db):
    """(código, tipo, situação, categoria, nome) de todos os produtos, em ordem de código."""
    for row in db.execute("SELECT sku, kind, name FROM products ORDER BY sku").fetchall():
        sku = row["sku"]
        caminho = categories.document_snapshot(db, sku)["path"]
        categoria = caminho[-1]["name"] if caminho else ""
        situacao = product_details.details(db, sku)["status"]
        yield (sku, row["kind"] or "", situacao, _limpo(categoria), _limpo(row["name"]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="M-518/M-525: a lista de produtos para as cargas de Compras e Vendas (só lê)"
    )
    parser.add_argument("--database", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        db = release.connect(args.database)
        try:
            for linha in linhas(db):
                print("\t".join(linha))
        finally:
            db.close()
    except (FileNotFoundError, sqlite3.Error) as error:
        print(f"Parei: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
