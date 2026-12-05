"""M-489 (05/12/2026) — limpeza do dado gravado: tira do cadastro fiscal gravado (product_tax.data)
as 12 chaves que saíram do produto (product_tax.REMOVED_FIELDS: CEST, tributo aproximado, tipo do
item, código de serviço, exceção TIPI, grupo, valores de ST e ICMS substituto, PIS e COFINS fixos e
informações adicionais), em TODOS os produtos (ativos, inativos e excluídos), sem exceção. O NCM e
a origem (ncm, origin) ficam como estão. Pedidos e notas antigos (a cópia do produto guardada no
pedido) não mudam. Até a limpeza, salvar o fiscal (ficha antiga, Clonar, robô) não tira nem muda
essas chaves (product_tax.apply); só esta limpeza as tira.

SIMULA POR PADRÃO: abre o banco só para leitura (o próprio banco recusa escrita) e imprime, por
chave, quantos produtos têm valor nela (ativos, inativos e excluídos) e quantos têm a chave (mesmo
vazia), a lista (código, chave, valor) do que tem valor e quantos seriam limpos.

--gravar: numa transação só, (1) guarda a cópia (código, chave, valor) de cada chave COM VALOR na
tabela product_tax_copia_m489, NO MESMO BANCO (com a versão de antes e a hora); (2) tira as 12
chaves de cada cadastro fiscal que tem alguma. Diferente da M-488, isso vira uma versão nova do
cadastro fiscal com a sua linha no histórico (motivo "M-489: limpeza..."): o ERP confere que a
última versão do histórico é igual ao cadastro (verificação do banco e cópia de segurança,
release.py), e mexer só no cadastro faria essa conferência acusar diferença. As versões antigas do
histórico ficam como eram, com as chaves. Nenhuma tela manda a versão do cadastro fiscal, então
ninguém com a ficha aberta é atrapalhado. (3) Confere que nenhum ficou com as chaves, que NCM e
origem ficaram iguais, que todo valor está na cópia e que a última versão do histórico bate com o
cadastro. Qualquer diferença desfaz tudo.
Rodar de novo: não sobra nada a limpar e a cópia guardada continua a primeira.

--desfazer (só com o OK do dono): devolve os valores guardados na cópia aos produtos dela (numa
versão nova, com a linha no histórico), sem mexer no resto. Chave que estava vazia não volta (vazia
e sem a chave são lidas igual por todo o ERP).

Rodar DEPOIS de publicar a M-489 (com o contêiner do ERP refeito): antes, um salvar pelo código
antigo poderia gravar as chaves de novo. Uso, no servidor (alguns segundos para ~2.800 produtos):
    docker exec -w /app davinci-erp_worker-1 uv run python -m app.erp_local.limpar_campos_m489 \\
        --database /var/lib/davinci-erp/erp.sqlite3
    docker exec -w /app davinci-erp_worker-1 uv run python -m app.erp_local.limpar_campos_m489 \\
        --database /var/lib/davinci-erp/erp.sqlite3 --gravar
"""

# ruff: noqa: T201

import argparse
import json
import sqlite3
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from app.erp_local import product_details, release
from app.erp_local.core import dumps
from app.erp_local.product_tax import REMOVED_FIELDS, without_removed

COPIA = "product_tax_copia_m489"
# Uma linha por chave com valor. Sem chave estrangeira para products: a troca de código
# (catalog_follow.move_code: product.rename e o robô do Bling) leva as linhas desta tabela junto,
# pela coluna sku, e o --desfazer devolve os valores ao produto já com o código novo.
SCHEMA = (
    f"CREATE TABLE IF NOT EXISTS {COPIA} ("
    "sku TEXT NOT NULL, chave TEXT NOT NULL, valor TEXT NOT NULL, version INTEGER NOT NULL, "
    "copied_at TEXT NOT NULL, PRIMARY KEY (sku, chave))"
)
MOTIVO = f"M-489: limpeza dos 12 campos fiscais sem uso (cópia em {COPIA})"
MOTIVO_DESFAZER = f"M-489: desfeito, valores da cópia {COPIA} de volta"
SITUACOES = ("active", "inactive", "deleted")
NOME_SITUACAO = {"active": "ativos", "inactive": "inativos", "deleted": "excluídos"}
LISTA_MAX = 200


class LimpezaError(RuntimeError):
    pass


def _vazio(value):
    return value in (None, "", [])


def plano(db):
    """Lê todos os product_tax e diz o que a limpeza faria."""
    com_valor = {k: Counter() for k in sorted(REMOVED_FIELDS)}
    com_chave = Counter()
    valores, limpar = [], []
    for row in db.execute("SELECT sku,version,data FROM product_tax ORDER BY sku").fetchall():
        data = json.loads(row["data"])
        presentes = sorted(set(data) & REMOVED_FIELDS)
        if not presentes:
            continue
        situacao = product_details.details(db, row["sku"])["status"]
        for chave in presentes:
            com_chave[chave] += 1
            if not _vazio(data[chave]):
                com_valor[chave][situacao] += 1
                valores.append(
                    {
                        "sku": row["sku"],
                        "situacao": situacao,
                        "chave": chave,
                        "valor": data[chave],
                        "version": row["version"],
                    }
                )
        limpar.append(
            {"sku": row["sku"], "version": row["version"], "data": data, "situacao": situacao}
        )
    return {"com_valor": com_valor, "com_chave": com_chave, "valores": valores, "limpar": limpar}


def _situacao(situacao):
    return {"active": "ativo", "inactive": "inativo", "deleted": "excluído"}.get(situacao, situacao)


def imprimir(p, out=None):
    print("M-489 — as 12 chaves fiscais no cadastro gravado (product_tax.data)", file=out)
    print("Produtos COM VALOR em cada chave, e quantos têm a chave (mesmo vazia):", file=out)
    print(
        f"{'chave':<24} {'ativos':>7} {'inativos':>9} {'excluídos':>10} {'com a chave':>12}",
        file=out,
    )
    for chave, conta in p["com_valor"].items():
        print(
            f"{chave:<24} {conta['active']:>7} {conta['inactive']:>9} {conta['deleted']:>10} "
            f"{p['com_chave'][chave]:>12}",
            file=out,
        )
    print("", file=out)
    produtos = len({v["sku"] for v in p["valores"]})
    print(
        f"Valores que vão para a cópia (código, chave, valor): {len(p['valores'])} "
        f"de {produtos} produtos",
        file=out,
    )
    for v in p["valores"][:LISTA_MAX]:
        print(f"  {v['sku']} ({_situacao(v['situacao'])}): {v['chave']}={v['valor']}", file=out)
    if len(p["valores"]) > LISTA_MAX:
        print(f"  … e mais {len(p['valores']) - LISTA_MAX} (todos vão na cópia).", file=out)
    por_situacao = Counter(linha["situacao"] for linha in p["limpar"])
    partes = ", ".join(f"{por_situacao[s]} {NOME_SITUACAO[s]}" for s in SITUACOES)
    print("", file=out)
    print(f"Seriam limpos: {len(p['limpar'])} produtos ({partes}).", file=out)


def _abrir_para_gravar(path):
    path = Path(path).resolve(strict=True)  # nunca cria um banco novo
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    tabelas = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"erp_local_meta", "product_tax", "product_tax_history"} <= tabelas:
        db.close()
        raise LimpezaError("Este arquivo não é o banco do ERP.")
    return db


def _nova_versao(db, sku, version, data, motivo, agora):
    """Uma versão nova do cadastro fiscal, com a linha no histórico, como todo salvar do ERP."""
    mudou = db.execute(
        "UPDATE product_tax SET version=?,data=?,updated_at=? WHERE sku=? AND version=?",
        (version + 1, dumps(data), agora, sku, version),
    ).rowcount
    if mudou != 1:
        raise LimpezaError(f"{sku}: o cadastro fiscal mudou no meio. Nada foi gravado.")
    db.execute(
        "INSERT INTO product_tax_history VALUES (?,?,?,?,?,?)",
        (sku, version + 1, dumps(data), motivo, None, agora),
    )


def gravar(db):
    """Guarda a cópia, limpa e confere, tudo ou nada. Devolve o plano feito."""
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute(SCHEMA)
        p = plano(db)
        agora = datetime.now(UTC).isoformat()
        for v in p["valores"]:
            db.execute(
                f"INSERT OR IGNORE INTO {COPIA} VALUES (?,?,?,?,?)",  # noqa: S608
                (v["sku"], v["chave"], dumps(v["valor"]), v["version"], agora),
            )
        for linha in p["limpar"]:
            _nova_versao(
                db, linha["sku"], linha["version"], without_removed(linha["data"]), MOTIVO, agora
            )
        _conferir(db, p)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return p


def _conferir(db, p):
    for linha in p["limpar"]:
        sku = linha["sku"]
        row = db.execute("SELECT version,data FROM product_tax WHERE sku=?", (sku,)).fetchone()
        data = json.loads(row["data"])
        if set(data) & REMOVED_FIELDS:
            raise LimpezaError(f"{sku} ficou com chave a limpar. Nada foi gravado.")
        if data != without_removed(linha["data"]) or row["version"] != linha["version"] + 1:
            raise LimpezaError(f"{sku}: NCM ou origem mudaria. Nada foi gravado.")
        ultima = db.execute(
            "SELECT version,data FROM product_tax_history WHERE sku=? ORDER BY version DESC "
            "LIMIT 1",
            (sku,),
        ).fetchone()
        if not ultima or ultima["version"] != row["version"] or ultima["data"] != row["data"]:
            raise LimpezaError(f"{sku}: o histórico não bate com o cadastro. Nada foi gravado.")
    for v in p["valores"]:
        if not db.execute(
            f"SELECT 1 FROM {COPIA} WHERE sku=? AND chave=?",  # noqa: S608
            (v["sku"], v["chave"]),
        ).fetchone():
            raise LimpezaError(f"{v['sku']} {v['chave']} sem cópia guardada. Nada foi gravado.")
    if plano(db)["limpar"]:
        raise LimpezaError("Sobrou produto a limpar. Nada foi gravado.")


def desfazer(db):
    """Põe de volta os valores guardados na cópia; o resto do cadastro de hoje fica como está."""
    db.execute("BEGIN IMMEDIATE")
    try:
        tabelas = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if COPIA not in tabelas:
            raise LimpezaError("Não há cópia guardada da M-489: nada a desfazer.")
        guardado = {}
        for row in db.execute(f"SELECT sku,chave,valor FROM {COPIA} ORDER BY sku,chave"):  # noqa: S608
            guardado.setdefault(row["sku"], {})[row["chave"]] = json.loads(row["valor"])
        agora = datetime.now(UTC).isoformat()
        voltaram = 0
        for sku, valores in guardado.items():
            row = db.execute("SELECT version,data FROM product_tax WHERE sku=?", (sku,)).fetchone()
            if not row:
                continue  # sem cadastro fiscal com esse código: fica só na cópia
            hoje = json.loads(row["data"])
            volta = {k: v for k, v in valores.items() if k in REMOVED_FIELDS and k not in hoje}
            if volta:
                _nova_versao(db, sku, row["version"], {**hoje, **volta}, MOTIVO_DESFAZER, agora)
                voltaram += 1
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return voltaram


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="M-489: limpa as 12 chaves fiscais que saíram do cadastro (simula por padrão)"
    )
    parser.add_argument("--database", required=True, type=Path)
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--gravar", action="store_true", help="limpa de fato (guarda a cópia antes)")
    modo.add_argument("--desfazer", action="store_true", help="devolve os valores da cópia")
    args = parser.parse_args(argv)
    try:
        if args.desfazer:
            db = _abrir_para_gravar(args.database)
            try:
                voltaram = desfazer(db)
            finally:
                db.close()
            print(f"Desfeito: {voltaram} produtos voltaram a ter os valores guardados na cópia.")
            return 0
        if args.gravar:
            db = _abrir_para_gravar(args.database)
            try:
                p = gravar(db)
            finally:
                db.close()
            imprimir(p)
            print(
                f"GRAVADO: {len(p['limpar'])} produtos limpos. A cópia (código, chave, valor) "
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
