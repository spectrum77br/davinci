"""M-491 (05/12/2026) — limpeza do dado gravado: tira as imagens do produto (images.rows, a lista
gravada em product_images.data) de TODOS os produtos (ativos, inativos e excluídos), sem exceção.
As fotos que valem são as do DaVinci: Fotos, Embalagem, Fotos salvado e Fotos medidas da aba
Especificações e a foto que as telas do DaVinci mostram não estão aqui e não mudam. Os arquivos da
biblioteca (catalog_image_assets) ficam. Pedidos e notas antigos não guardam imagem do produto e não
mudam. Até a limpeza, nenhum salvar tira ou muda o que está gravado (o "images" que chega no
product.update ou no product.create é ignorado); só esta limpeza tira.

SIMULA POR PADRÃO: abre o banco só para leitura (o próprio banco recusa escrita) e imprime quantos
produtos têm images.rows preenchido e quantas fotos (ativos, inativos e excluídos), a lista
(código → fotos) do que vai para a cópia e quantos seriam limpos.

--gravar: numa transação só, (1) guarda a cópia (código → conteúdo: a lista como está gravada, com a
versão de antes e a hora) de cada produto com imagem na tabela product_images_copia_m491, NO MESMO
BANCO; (2) grava a lista vazia nesses produtos. Como na M-489, isso vira uma versão nova com a sua
linha no histórico (motivo "M-491: limpeza..."): o ERP confere que a última versão do histórico é
igual ao gravado (verificação do banco e cópia de segurança, release.py). As versões antigas do
histórico ficam como eram. (3) Confere que nenhum ficou com imagem, que o histórico bate e que
todos estão na cópia. Qualquer diferença desfaz tudo.
Rodar de novo: não sobra nada a limpar e a cópia guardada continua a primeira.

--desfazer (só com o OK do dono): devolve a lista guardada na cópia aos produtos que estão sem
imagem (numa versão nova, com a linha no histórico). O ERP desta versão não lê mais essas imagens:
o desfazer só devolve o dado.

Rodar DEPOIS de publicar a M-491 (com o contêiner do ERP refeito). Uso, no servidor (alguns
segundos para ~2.800 produtos):
    docker exec -w /app davinci-erp_worker-1 uv run python -m app.erp_local.limpar_imagens_m491 \\
        --database /var/lib/davinci-erp/erp.sqlite3
    docker exec -w /app davinci-erp_worker-1 uv run python -m app.erp_local.limpar_imagens_m491 \\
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

COPIA = "product_images_copia_m491"
# Uma linha por produto com imagem. Sem chave estrangeira para products: a troca de código
# (catalog_follow.move_code: product.rename e o robô do Bling) leva a linha desta tabela junto,
# pela coluna sku, e o --desfazer devolve as imagens ao produto já com o código novo.
SCHEMA = (
    f"CREATE TABLE IF NOT EXISTS {COPIA} ("
    "sku TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL, copied_at TEXT NOT NULL)"
)
MOTIVO = f"M-491: limpeza das imagens do produto (cópia em {COPIA})"
MOTIVO_DESFAZER = f"M-491: desfeito, imagens da cópia {COPIA} de volta"
SITUACOES = ("active", "inactive", "deleted")
NOME_SITUACAO = {"active": "ativos", "inactive": "inativos", "deleted": "excluídos"}
LISTA_MAX = 200


class LimpezaError(RuntimeError):
    pass


def plano(db):
    """Lê as imagens gravadas de todos os produtos e diz o que a limpeza faria."""
    produtos, fotos = Counter(), Counter()
    limpar = []
    for row in db.execute("SELECT sku,version,data FROM product_images ORDER BY sku").fetchall():
        lista = json.loads(row["data"] or "[]")
        if not lista:
            continue
        situacao = product_details.details(db, row["sku"])["status"]
        produtos[situacao] += 1
        fotos[situacao] += len(lista)
        limpar.append(
            {
                "sku": row["sku"],
                "version": row["version"],
                "data": row["data"],
                "lista": lista,
                "situacao": situacao,
            }
        )
    return {"produtos": produtos, "fotos": fotos, "limpar": limpar}


def _situacao(situacao):
    return {"active": "ativo", "inactive": "inativo", "deleted": "excluído"}.get(situacao, situacao)


def imprimir(p, db=None, out=None):
    print("M-491 — as imagens do produto (images.rows, gravadas em product_images)", file=out)
    print(f"{'chave':<34} {'ativos':>7} {'inativos':>9} {'excluídos':>10} {'total':>7}", file=out)
    for nome, conta in (
        ("images.rows preenchido (produtos)", p["produtos"]),
        ("  fotos nesses produtos", p["fotos"]),
    ):
        total = sum(conta[s] for s in SITUACOES)
        print(
            f"{nome:<34} {conta['active']:>7} {conta['inactive']:>9} {conta['deleted']:>10} "
            f"{total:>7}",
            file=out,
        )
    nomes = {}
    if db is not None and p["limpar"]:
        nomes = {r[0]: r[1] for r in db.execute("SELECT id,filename FROM catalog_image_assets")}
    print("", file=out)
    print(
        f"Cópia (código → conteúdo) que vai para {COPIA}: {len(p['limpar'])} produtos",
        file=out,
    )
    for linha in p["limpar"][:LISTA_MAX]:
        arquivos = ", ".join(nomes.get(i.get("id"), i.get("id")) for i in linha["lista"])
        print(f"  {linha['sku']} ({_situacao(linha['situacao'])}): {arquivos}", file=out)
    if len(p["limpar"]) > LISTA_MAX:
        print(f"  … e mais {len(p['limpar']) - LISTA_MAX} (todos vão na cópia).", file=out)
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
    if not {"erp_local_meta", "product_images", "product_image_history"} <= tabelas:
        db.close()
        raise LimpezaError("Este arquivo não é o banco do ERP.")
    return db


def _nova_versao(db, sku, version, data, motivo, agora):
    """Uma versão nova das imagens, com a linha no histórico, como o salvar das imagens fazia."""
    mudou = db.execute(
        "UPDATE product_images SET version=?,data=?,updated_at=? WHERE sku=? AND version=?",
        (version + 1, data, agora, sku, version),
    ).rowcount
    if mudou != 1:
        raise LimpezaError(f"{sku}: as imagens mudaram no meio. Nada foi gravado.")
    db.execute(
        "INSERT INTO product_image_history VALUES (?,?,?,?,?,?)",
        (sku, version + 1, data, motivo, None, agora),
    )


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
                (linha["sku"], linha["version"], linha["data"], agora),
            )
            _nova_versao(db, linha["sku"], linha["version"], dumps([]), MOTIVO, agora)
        _conferir(db, p)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return p


def _conferir(db, p):
    for linha in p["limpar"]:
        sku = linha["sku"]
        row = db.execute("SELECT version,data FROM product_images WHERE sku=?", (sku,)).fetchone()
        if json.loads(row["data"]) or row["version"] != linha["version"] + 1:
            raise LimpezaError(f"{sku} ficou com imagem. Nada foi gravado.")
        ultima = db.execute(
            "SELECT version,data FROM product_image_history WHERE sku=? ORDER BY version DESC "
            "LIMIT 1",
            (sku,),
        ).fetchone()
        if not ultima or ultima["version"] != row["version"] or ultima["data"] != row["data"]:
            raise LimpezaError(f"{sku}: o histórico não bate com o gravado. Nada foi gravado.")
        guardado = db.execute(
            f"SELECT data FROM {COPIA} WHERE sku=?",  # noqa: S608
            (sku,),
        ).fetchone()
        if not guardado or json.loads(guardado[0]) != linha["lista"]:
            raise LimpezaError(f"{sku} sem cópia guardada. Nada foi gravado.")
    if plano(db)["limpar"]:
        raise LimpezaError("Sobrou produto com imagem. Nada foi gravado.")


def desfazer(db):
    """Põe de volta a lista guardada na cópia em quem está sem imagem; o resto fica como está."""
    db.execute("BEGIN IMMEDIATE")
    try:
        tabelas = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if COPIA not in tabelas:
            raise LimpezaError("Não há cópia guardada da M-491: nada a desfazer.")
        agora = datetime.now(UTC).isoformat()
        voltaram = 0
        copias = db.execute(f"SELECT sku,data FROM {COPIA} ORDER BY sku").fetchall()  # noqa: S608
        for sku, guardado in copias:
            row = db.execute(
                "SELECT version,data FROM product_images WHERE sku=?", (sku,)
            ).fetchone()
            if not row or json.loads(row["data"] or "[]"):
                continue  # sem a linha com esse código, ou já com imagem: fica só na cópia
            _nova_versao(db, sku, row["version"], guardado, MOTIVO_DESFAZER, agora)
            voltaram += 1
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return voltaram


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="M-491: tira as imagens do produto de todos os produtos (simula por padrão)"
    )
    parser.add_argument("--database", required=True, type=Path)
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--gravar", action="store_true", help="limpa de fato (guarda a cópia antes)")
    modo.add_argument("--desfazer", action="store_true", help="devolve as imagens da cópia")
    args = parser.parse_args(argv)
    try:
        if args.desfazer:
            db = _abrir_para_gravar(args.database)
            try:
                voltaram = desfazer(db)
            finally:
                db.close()
            print(f"Desfeito: {voltaram} produtos voltaram a ter as imagens guardadas na cópia.")
            return 0
        if args.gravar:
            db = _abrir_para_gravar(args.database)
            try:
                p = gravar(db)
                imprimir(p, db)
            finally:
                db.close()
            print(
                f"GRAVADO: {len(p['limpar'])} produtos ficaram sem imagem. A cópia (código → "
                f"conteúdo) está na tabela {COPIA} do mesmo banco ({args.database})."
            )
            return 0
        db = release.connect(args.database)
        try:
            db.execute("BEGIN")
            p = plano(db)
            imprimir(p, db)
        finally:
            db.close()
        print("SIMULAÇÃO: nada foi gravado. Para limpar, rode de novo com --gravar.")
        return 0
    except (LimpezaError, FileNotFoundError, sqlite3.Error) as error:
        print(f"Parei: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
