"""M-490 (05/12/2026) — limpeza do dado gravado: apaga o preço próprio do produto (a coluna price
de product_pricing) em TODOS os produtos (ativos, inativos e excluídos), sem exceção. Nada entra no
lugar: o preço fica vazio (a coluna aceita vazio, então não se grava 0). O custo (cost_price, o
"Custo (R$)" da ficha) não muda. Preço de item de pedido, de venda ou de nota, e a cópia do produto
que eles guardam, não mudam (ficam em outras tabelas). O histórico de preço (product_price_history)
fica como era. Até a limpeza, nenhum salvar tira ou muda o preço gravado (product_details.apply só
grava o custo); só esta limpeza o apaga.

SIMULA POR PADRÃO: abre o banco só para leitura (o próprio banco recusa escrita) e imprime quantos
produtos têm preço (ativos, inativos e excluídos), quantos não têm, quantos estão com R$ 1,00 ou
menos (o valor que veio do Bling) e quantos seriam limpos.

--gravar: numa transação só, (1) guarda a cópia do código e do preço de TODOS os produtos (com
preço ou sem) na tabela product_pricing_copia_m490, NO MESMO BANCO (com a hora); (2) grava o preço
vazio em todos que têm; (3) confere que nenhum ficou com preço, que o custo de todos os produtos
ficou igual ao de antes e que todo produto está na cópia. Qualquer diferença desfaz tudo.
Rodar de novo: não sobra nada a limpar e a cópia guardada continua a primeira (a de antes da
limpeza).

--desfazer (só com o OK do dono): devolve o preço guardado na cópia aos produtos que estão sem
preço, sem mexer no custo nem no resto.

Rodar DEPOIS de publicar a M-490 (com o contêiner do ERP refeito): antes, o Configuração em massa e
o tradutor ainda gravariam preço. Uso, no servidor (alguns segundos para ~2.800 produtos):
    docker exec -w /app davinci-erp_worker-1 uv run python -m app.erp_local.limpar_preco_m490 \\
        --database /var/lib/davinci-erp/erp.sqlite3
    docker exec -w /app davinci-erp_worker-1 uv run python -m app.erp_local.limpar_preco_m490 \\
        --database /var/lib/davinci-erp/erp.sqlite3 --gravar
"""

# ruff: noqa: T201

import argparse
import sqlite3
import sys
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.erp_local import product_details, release

COPIA = "product_pricing_copia_m490"
# Uma linha por produto (com preço ou sem). Sem chave estrangeira para products: a troca de código
# (catalog_follow.move_code: product.rename e o robô do Bling) leva a linha desta tabela junto, pela
# coluna sku, e o --desfazer devolve o preço ao produto já com o código novo.
SCHEMA = (
    f"CREATE TABLE IF NOT EXISTS {COPIA} ("
    "sku TEXT PRIMARY KEY, price TEXT, copied_at TEXT NOT NULL)"
)
SITUACOES = ("active", "inactive", "deleted")
NOME_SITUACAO = {"active": "ativos", "inactive": "inativos", "deleted": "excluídos"}


class LimpezaError(RuntimeError):
    pass


def _ate_um_real(value):
    try:
        return Decimal(str(value)) <= 1
    except (InvalidOperation, ValueError):
        return False


def plano(db):
    """Lê o preço e o custo de todos os produtos e diz o que a limpeza faria."""
    com_preco, sem_preco, um_real = Counter(), Counter(), Counter()
    produtos, limpar = [], []
    for row in db.execute(
        "SELECT p.sku,pp.price,pp.cost_price FROM products p "
        "LEFT JOIN product_pricing pp ON pp.sku=p.sku ORDER BY p.sku"
    ).fetchall():
        situacao = product_details.details(db, row["sku"])["status"]
        linha = {
            "sku": row["sku"],
            "price": row["price"],
            "cost_price": row["cost_price"],
            "situacao": situacao,
        }
        produtos.append(linha)
        if row["price"] in (None, ""):
            sem_preco[situacao] += 1
        else:
            com_preco[situacao] += 1
            um_real[situacao] += _ate_um_real(row["price"])
        if row["price"] is not None:
            limpar.append(linha)
    return {
        "com_preco": com_preco,
        "sem_preco": sem_preco,
        "um_real": um_real,
        "produtos": produtos,
        "limpar": limpar,
    }


def imprimir(p, out=None):
    print("M-490 — o preço próprio do produto (product_pricing.price)", file=out)
    print(f"{'chave':<34} {'ativos':>7} {'inativos':>9} {'excluídos':>10} {'total':>7}", file=out)
    for nome, conta in (
        ("price com preço", p["com_preco"]),
        ("  dos quais R$ 1,00 ou menos", p["um_real"]),
        ("price sem preço", p["sem_preco"]),
    ):
        total = sum(conta[s] for s in SITUACOES)
        print(
            f"{nome:<34} {conta['active']:>7} {conta['inactive']:>9} {conta['deleted']:>10} "
            f"{total:>7}",
            file=out,
        )
    por_situacao = Counter(linha["situacao"] for linha in p["limpar"])
    partes = ", ".join(f"{por_situacao[s]} {NOME_SITUACAO[s]}" for s in SITUACOES)
    print("", file=out)
    print(
        f"Cópia (código e preço) de todos os {len(p['produtos'])} produtos antes de limpar.",
        file=out,
    )
    print(f"Seriam limpos: {len(p['limpar'])} produtos ({partes}). O custo não muda.", file=out)


def _abrir_para_gravar(path):
    path = Path(path).resolve(strict=True)  # nunca cria um banco novo
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    tabelas = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"erp_local_meta", "products", "product_pricing"} <= tabelas:
        db.close()
        raise LimpezaError("Este arquivo não é o banco do ERP.")
    return db


def gravar(db):
    """Guarda a cópia, limpa e confere, tudo ou nada. Devolve o plano feito."""
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute(SCHEMA)
        p = plano(db)
        agora = datetime.now(UTC).isoformat()
        for linha in p["produtos"]:
            db.execute(
                f"INSERT OR IGNORE INTO {COPIA} VALUES (?,?,?)",  # noqa: S608
                (linha["sku"], linha["price"], agora),
            )
        db.execute("UPDATE product_pricing SET price=NULL WHERE price IS NOT NULL")
        _conferir(db, p)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return p


def _conferir(db, p):
    if db.execute("SELECT count(*) FROM product_pricing WHERE price IS NOT NULL").fetchone()[0]:
        raise LimpezaError("Sobrou produto com preço. Nada foi gravado.")
    custo_antes = {linha["sku"]: linha["cost_price"] for linha in p["produtos"]}
    custo_depois = {
        r["sku"]: r["cost_price"]
        for r in db.execute(
            "SELECT p.sku,pp.cost_price FROM products p "
            "LEFT JOIN product_pricing pp ON pp.sku=p.sku"
        )
    }
    if custo_depois != custo_antes:
        raise LimpezaError("O custo de algum produto mudaria. Nada foi gravado.")
    copiados = {r[0] for r in db.execute(f"SELECT sku FROM {COPIA}")}  # noqa: S608
    faltam = sorted(set(custo_antes) - copiados)
    if faltam:
        raise LimpezaError(f"{faltam[0]} sem cópia guardada. Nada foi gravado.")


def desfazer(db):
    """Põe de volta o preço guardado na cópia em quem está sem preço; o custo fica como está."""
    db.execute("BEGIN IMMEDIATE")
    try:
        tabelas = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if COPIA not in tabelas:
            raise LimpezaError("Não há cópia guardada da M-490: nada a desfazer.")
        voltaram = 0
        for sku, price in db.execute(
            f"SELECT sku,price FROM {COPIA} WHERE price IS NOT NULL ORDER BY sku"  # noqa: S608
        ).fetchall():
            voltaram += db.execute(
                "UPDATE product_pricing SET price=? WHERE sku=? AND price IS NULL", (price, sku)
            ).rowcount
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return voltaram


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="M-490: apaga o preço próprio de todos os produtos (simula por padrão)"
    )
    parser.add_argument("--database", required=True, type=Path)
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--gravar", action="store_true", help="limpa de fato (guarda a cópia antes)")
    modo.add_argument("--desfazer", action="store_true", help="devolve o preço da cópia")
    args = parser.parse_args(argv)
    try:
        if args.desfazer:
            db = _abrir_para_gravar(args.database)
            try:
                voltaram = desfazer(db)
            finally:
                db.close()
            print(f"Desfeito: {voltaram} produtos voltaram a ter o preço guardado na cópia.")
            return 0
        if args.gravar:
            db = _abrir_para_gravar(args.database)
            try:
                p = gravar(db)
            finally:
                db.close()
            imprimir(p)
            print(
                f"GRAVADO: {len(p['limpar'])} produtos ficaram sem preço próprio; o custo de todos "
                f"ficou igual. A cópia (código e preço de todos os {len(p['produtos'])} produtos) "
                f"está na tabela {COPIA} do mesmo banco ({args.database})."
            )
            return 0
        db = release.connect(args.database)
        try:
            db.execute("BEGIN")
            p = plano(db)
        finally:
            db.close()
        imprimir(p)
        print("SIMULAÇÃO: nada foi gravado. Para limpar, rode de novo com --gravar.")
        return 0
    except (LimpezaError, FileNotFoundError, sqlite3.Error) as error:
        print(f"Parei: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
