"""M-488 (05/12/2026) — limpeza do dado gravado: tira do cadastro gravado (product_details.data)
as 23 chaves que saíram do produto (product_details.REMOVED_FIELDS), em TODOS os produtos (ativos,
inativos e excluídos), menos as duas exceções que o dono vê antes:
  (i)  unidade das medidas (dimension_unit) preenchida e diferente de cm;
  (ii) peso bruto (gross_weight_kg) vazio ou zero com o peso líquido (net_weight_kg) preenchido
       (qualquer valor, até zero).
Esses ficam como estão e saem listados com o código e os valores. Salvar o produto (a ficha, o
lote, o Excluir/Restaurar, a situação que vem do Bling) não tira nem muda essas chaves: a ficha não
as mostra e o servidor as mantém como estão (product_details.store); só esta limpeza as tira.

SIMULA POR PADRÃO: abre o banco só para leitura (o próprio banco recusa escrita) e imprime quantos
produtos têm cada chave (ativos, inativos e excluídos; e quantos com valor), as exceções e quantos
seriam limpos.

--gravar: numa transação só, (1) guarda a cópia do product_details.data como está de cada produto
que vai ser limpo na tabela product_details_copia_m488, NO MESMO BANCO (sku, versão, dado inteiro,
hora); (2) tira só as 23 chaves desses produtos; (3) confere que nenhum limpo ficou com as chaves e
que o resto do dado (medidas Real, peso bruto, GTIN, situação…) ficou igual. Qualquer diferença
desfaz tudo. Não muda a versão do produto (quem está com a ficha aberta salva normalmente) nem o
histórico (product_details_history continua com as versões antigas como eram).
Rodar de novo: as exceções continuam de fora, não sobra nada a limpar e a cópia guardada continua
a primeira (a de antes da limpeza).

--desfazer (só com o OK do dono): devolve as chaves guardadas na cópia aos produtos dela, sem mexer
no resto do que foi gravado depois.

Rodar DEPOIS de publicar a M-488 (com o contêiner do ERP refeito): antes, a ficha antiga regravaria
as chaves. Uso, no servidor (alguns segundos para ~2.800 produtos):
    docker exec -w /app davinci-erp_worker-1 uv run python -m app.erp_local.limpar_campos_m488 \\
        --database /var/lib/davinci-erp/erp.sqlite3
    docker exec -w /app davinci-erp_worker-1 uv run python -m app.erp_local.limpar_campos_m488 \\
        --database /var/lib/davinci-erp/erp.sqlite3 --gravar
"""

# ruff: noqa: T201

import argparse
import json
import sqlite3
import sys
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.erp_local import release
from app.erp_local.core import dumps
from app.erp_local.product_details import REMOVED_FIELDS

COPIA = "product_details_copia_m488"
# Sem chave estrangeira para products. A troca de código (catalog_follow.move_code: product.rename
# e o robô do Bling) leva a linha desta tabela junto, pela coluna sku: o --desfazer devolve as
# chaves ao produto já com o código novo.
SCHEMA = (
    f"CREATE TABLE IF NOT EXISTS {COPIA} ("
    "sku TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL, copied_at TEXT NOT NULL)"
)
SITUACOES = ("active", "inactive", "deleted")
NOME_SITUACAO = {"active": "ativos", "inactive": "inativos", "deleted": "excluídos"}


class LimpezaError(RuntimeError):
    pass


def _vazio(value):
    return value in (None, "", [])


def _vazio_ou_zero(value):
    if _vazio(value):
        return True
    try:
        return Decimal(str(value)) == 0
    except (InvalidOperation, ValueError):
        return True  # o que nem é número não é peso: fica para o dono ver


def excecoes(data):
    """Os motivos ("i", "ii") de este produto ficar como está."""
    motivos = []
    if data.get("dimension_unit") not in (None, "", "cm"):
        motivos.append("i")
    if _vazio_ou_zero(data.get("gross_weight_kg")) and not _vazio(data.get("net_weight_kg")):
        motivos.append("ii")
    return motivos


def limpo(data):
    return {k: v for k, v in data.items() if k not in REMOVED_FIELDS}


def plano(db):
    """Lê todos os product_details e diz o que a limpeza faria."""
    chaves = {k: Counter() for k in sorted(REMOVED_FIELDS)}
    com_valor = Counter()
    lista_i, lista_ii, limpar = [], [], []
    for row in db.execute("SELECT sku,version,data FROM product_details ORDER BY sku"):
        data = json.loads(row["data"])
        situacao = data.get("status", "active")
        presentes = sorted(set(data) & REMOVED_FIELDS)
        for k in presentes:
            chaves[k][situacao] += 1
            com_valor[k] += not _vazio(data[k])
        if not presentes:
            continue
        motivos = excecoes(data)
        if motivos:
            linha = {"sku": row["sku"], "situacao": situacao, "data": data}
            if "i" in motivos:
                lista_i.append(linha)
            if "ii" in motivos:
                lista_ii.append(linha)
            continue
        limpar.append(
            {"sku": row["sku"], "version": row["version"], "data": data, "raw": row["data"]}
        )
    return {
        "chaves": chaves,
        "com_valor": com_valor,
        "excecao_i": lista_i,
        "excecao_ii": lista_ii,
        "limpar": limpar,
    }


def _situacao(situacao):
    return {"active": "ativo", "inactive": "inativo", "deleted": "excluído"}.get(situacao, situacao)


def _valor(value):
    return "(vazio)" if _vazio(value) else value


def imprimir(p, out=None):
    print("M-488 — as 23 chaves no cadastro gravado (product_details.data)", file=out)
    print(
        f"{'chave':<19} {'ativos':>7} {'inativos':>9} {'excluídos':>10} {'com valor':>10}", file=out
    )
    for chave, conta in p["chaves"].items():
        print(
            f"{chave:<19} {conta['active']:>7} {conta['inactive']:>9} {conta['deleted']:>10} "
            f"{p['com_valor'][chave]:>10}",
            file=out,
        )
    print("", file=out)
    print(
        f"Exceção (i) — unidade das medidas diferente de cm ({len(p['excecao_i'])} produtos, "
        "NÃO serão limpos):",
        file=out,
    )
    for linha in p["excecao_i"]:
        d = {k: _valor(linha["data"].get(k)) for k in ("length_cm", "width_cm", "height_cm")}
        print(
            f"  {linha['sku']} ({_situacao(linha['situacao'])}): "
            f"unidade={linha['data']['dimension_unit']} comprimento={d['length_cm']} "
            f"largura={d['width_cm']} altura={d['height_cm']}",
            file=out,
        )
    print(
        f"Exceção (ii) — peso bruto vazio ou zero com peso líquido ({len(p['excecao_ii'])} "
        "produtos, NÃO serão limpos):",
        file=out,
    )
    for linha in p["excecao_ii"]:
        d = linha["data"]
        print(
            f"  {linha['sku']} ({_situacao(linha['situacao'])}): "
            f"peso bruto={_valor(d.get('gross_weight_kg'))} peso líquido={d['net_weight_kg']}",
            file=out,
        )
    por_situacao = Counter(linha["data"].get("status", "active") for linha in p["limpar"])
    partes = ", ".join(f"{por_situacao[s]} {NOME_SITUACAO[s]}" for s in SITUACOES)
    print("", file=out)
    print(f"Seriam limpos: {len(p['limpar'])} produtos ({partes}).", file=out)


def _abrir_para_gravar(path):
    path = Path(path).resolve(strict=True)  # nunca cria um banco novo
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    tabelas = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"erp_local_meta", "product_details"} <= tabelas:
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
        for linha in p["limpar"]:
            db.execute(
                f"INSERT OR IGNORE INTO {COPIA} VALUES (?,?,?,?)",  # noqa: S608
                (linha["sku"], linha["version"], linha["raw"], agora),
            )
            db.execute(
                "UPDATE product_details SET data=? WHERE sku=?",
                (dumps(limpo(linha["data"])), linha["sku"]),
            )
        _conferir(db, p)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return p


def _conferir(db, p):
    feitos = {linha["sku"]: linha for linha in p["limpar"]}
    if feitos:
        marcas = ",".join("?" * len(feitos))
        depois = {
            r["sku"]: (r["version"], json.loads(r["data"]))
            for r in db.execute(
                f"SELECT sku,version,data FROM product_details WHERE sku IN ({marcas})",  # noqa: S608
                tuple(feitos),
            )
        }
        copias = {
            r[0]
            for r in db.execute(
                f"SELECT sku FROM {COPIA} WHERE sku IN ({marcas})",  # noqa: S608
                tuple(feitos),
            )
        }
        for sku, linha in feitos.items():
            version, data = depois[sku]
            if set(data) & REMOVED_FIELDS:
                raise LimpezaError(f"{sku} ficou com chave a limpar. Nada foi gravado.")
            if data != limpo(linha["data"]) or version != linha["version"]:
                raise LimpezaError(f"{sku}: o resto do cadastro mudaria. Nada foi gravado.")
            if sku not in copias:
                raise LimpezaError(f"{sku} sem cópia guardada. Nada foi gravado.")
    if plano(db)["limpar"]:
        raise LimpezaError("Sobrou produto a limpar. Nada foi gravado.")


def desfazer(db):
    """Põe de volta as chaves guardadas na cópia; o resto do dado de hoje fica como está."""
    db.execute("BEGIN IMMEDIATE")
    try:
        tabelas = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if COPIA not in tabelas:
            raise LimpezaError("Não há cópia guardada da M-488: nada a desfazer.")
        voltaram = 0
        copias = db.execute(f"SELECT sku,data FROM {COPIA} ORDER BY sku").fetchall()  # noqa: S608
        for sku, guardado in copias:
            row = db.execute("SELECT data FROM product_details WHERE sku=?", (sku,)).fetchone()
            if not row:
                continue  # sem cadastro gravado com esse código: fica só na cópia
            hoje, antes = json.loads(row[0]), json.loads(guardado)
            volta = {k: v for k, v in antes.items() if k in REMOVED_FIELDS and k not in hoje}
            if volta:
                db.execute(
                    "UPDATE product_details SET data=? WHERE sku=?", (dumps({**hoje, **volta}), sku)
                )
                voltaram += 1
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return voltaram


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="M-488: limpa as 23 chaves que saíram do cadastro (simula por padrão)"
    )
    parser.add_argument("--database", required=True, type=Path)
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--gravar", action="store_true", help="limpa de fato (guarda a cópia antes)")
    modo.add_argument("--desfazer", action="store_true", help="devolve as chaves da cópia")
    args = parser.parse_args(argv)
    try:
        if args.desfazer:
            db = _abrir_para_gravar(args.database)
            try:
                voltaram = desfazer(db)
            finally:
                db.close()
            print(f"Desfeito: {voltaram} produtos voltaram a ter as chaves guardadas na cópia.")
            return 0
        if args.gravar:
            db = _abrir_para_gravar(args.database)
            try:
                p = gravar(db)
            finally:
                db.close()
            imprimir(p)
            print(
                f"GRAVADO: {len(p['limpar'])} produtos limpos. A cópia de antes está na tabela "
                f"{COPIA} do mesmo banco."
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
