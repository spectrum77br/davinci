"""M-646: plano auditável por padrão; gravação/volta pelo comando versionado do ERP.

Simular: --snapshot produtos.json --metadata cadastros.json --output plano.json
Gravar: --database erp.sqlite3 --plan plano.json --gravar
Voltar: --database erp.sqlite3 --plan plano.json --desfazer

O snapshot inclui TODOS os produtos. O plano usa o JS real (Node) e confere o Python.
Excluídos ficam no backup, sem restauração artificial. A escrita exige metadados locais
M645 frescos, nomes/versões ainda iguais e não altera o agrupamento M584. Um erro em
qualquer lote desfaz a transação inteira. Eventos, histórico, cópia e versões são atômicos.
"""

# SQL usa somente nomes constantes; Node executa o arquivo versionado, dados via stdin.
# ruff: noqa: T201, S603, S607, S608
import argparse
import csv
import hashlib
import json
import re
import subprocess
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from app.erp_local import product_details, product_title, product_title_metadata, release
from app.erp_local.core import LocalERP, dumps

RULE = Path(__file__).with_name("static") / "product-title.js"
TABLE = "product_names_backup_m646"
SCHEMA = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
 run TEXT NOT NULL, sku TEXT NOT NULL, data TEXT NOT NULL, copied_at TEXT NOT NULL,
 written_version INTEGER, undone_version INTEGER, PRIMARY KEY(run,sku))"""


class MigrationError(RuntimeError):
    pass


def digest(value):
    return hashlib.sha256(dumps(value).encode()).hexdigest()


def metadata(c):
    return {
        "cor": c.get("cor"),
        "modelo": c.get("produto_modelo", c.get("modelo")),
        "condicoes": c.get("condicoes", []),
        "china": c.get("china"),
        "centro": c.get("centro"),
    }


def title(name, c, kind):
    return product_title.titulo_limpo(
        name,
        c["cor"],
        c["condicoes"],
        c["china"],
        {"modelo": c["modelo"], "centro": c["centro"], "composto": kind == "kit"},
    )


def snapshot(database):
    """Não instancia LocalERP (o construtor cria tabelas). Banco realmente somente leitura."""
    with closing(release.connect(database)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        products = []
        for row in db.execute("SELECT * FROM products ORDER BY sku"):
            p = dict(row)
            d = product_details.details(db, p["sku"])
            p.update(
                id=p["sku"],
                version=d["version"],
                status=d["status"],
                details=d,
                own_name=bool(
                    db.execute(
                        "SELECT 1 FROM catalog_own_fields WHERE sku=? AND field='name'", (p["sku"],)
                    ).fetchone()
                ),
            )
            products.append(p)
        return {"products": products, "counts": stock_state(db)}


def stock_state(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    result = {}
    for table in sorted(
        tables & {"movements", "stock_movements", "stock_ledger", "movement_orders"}
    ):
        result[table] = db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]  # noqa: S608
    for table in sorted(tables & {"balances", "bling_mirror_stock"}):
        rows = [list(r) for r in db.execute(f'SELECT * FROM "{table}" ORDER BY 1,2')]  # noqa: S608
        result[table] = digest(rows)
    return result


def lost_words(before, after, c):
    """Destaque de informação removida, não uma nova regra de descrição."""
    words = lambda s: re.findall(r"\w+", product_title.titulo_norm(s))  # noqa: E731
    old, new = Counter(words(before)), Counter(words(after))
    kept = words(
        " ".join(
            str(v or "")
            for v in [
                c.get("cor"),
                c.get("produto_modelo"),
                c.get("produto_modelo_fabricante"),
                *c.get("condicoes", []),
            ]
        )
    )
    china = c.get("china") or {}
    manufacturer = words(
        " ".join(str(v or "") for v in china.values())
        + " "
        + str(c.get("produto_modelo_fabricante") or "")
    )
    lost = []
    for word in old - new:
        if word in kept or word.endswith("a") and word[:-1] + "o" in kept:
            continue
        if any(w.startswith(word) for w in manufacturer):
            continue
        if word == "mala" and "kit" in new and "malas" in new:
            continue
        lost.append(word)
    return lost


def plan_snapshot(source, cadastros):
    products = source["products"]
    if len({p["sku"] for p in products}) != len(products):
        raise MigrationError("Snapshot com SKU repetido")
    if set(cadastros) != {p["sku"] for p in products}:
        raise MigrationError("Metadados incompletos")
    js = (
        RULE.read_text()
        + """
let input='';process.stdin.on('data',x=>input+=x);process.stdin.on('end',()=>{
 const rows=JSON.parse(input); console.log(JSON.stringify(rows.map(r=>{
  const c=r.meta,p={modelo:c.modelo,centro:c.centro,composto:r.kind==='kit'};
  const novo=tituloLimpo(r.name,c.cor,c.condicoes,c.china,p).texto;
  return [novo,tituloLimpo(novo,c.cor,c.condicoes,c.china,p).texto];
 })));});
"""
    )
    args = [{**p, "meta": metadata(cadastros[p["sku"]])} for p in products]
    proc = subprocess.run(
        ["node", "-e", js],
        input=json.dumps(args),
        text=True,
        capture_output=True,
        check=True,
        timeout=60,
    )
    calculated = json.loads(proc.stdout)
    rows, counts, groups = [], defaultdict(Counter), defaultdict(list)
    for p, (new, second) in zip(products, calculated, strict=True):
        c = cadastros[p["sku"]]
        m = metadata(c)
        py = title(p["name"], m, p["kind"])
        errors = []
        if not new.strip():
            errors.append("vazio")
        if len(new) > 120:
            errors.append("mais_de_120")
        if new != second or new != title(new, m, p["kind"]):
            errors.append("segunda_passada")
        if new != py:
            errors.append("python_diferente")
        if p["status"] == "deleted":
            errors.append("excluido_comando_recusa")
        row = {
            **p,
            "id": p.get("id", p["sku"]),
            "name_after": new,
            "metadata": c,
            "errors": errors,
            "lost_words": lost_words(p["name"], new, c),
        }
        rows.append(row)
        counts[p["status"]]["total"] += 1
        counts[p["status"]]["muda" if new != p["name"] and not errors else "fica"] += 1
        counts[p["status"]].update(errors)
        if p["status"] == "active":
            groups[new].append(p["sku"])
    result = {
        "schema": 1,
        "rule_sha256": hashlib.sha256(RULE.read_bytes()).hexdigest(),
        "created_at": datetime.now(UTC).isoformat(),
        "rows": rows,
        "counts": dict(counts),
        "source_counts": source.get("counts", {}),
        "same_description_groups": sum(len(v) > 1 for v in groups.values()),
        "products_in_groups": sum(len(v) for v in groups.values() if len(v) > 1),
        # O agrupador M584 recebe a descrição limpa; idempotência preserva este input.
        "group_description_changes": sum("segunda_passada" in r["errors"] for r in rows),
    }
    result["run"] = digest(result)
    return result


def validate_plan(plan, *, undo=False):
    if plan.get("run") != digest({k: v for k, v in plan.items() if k != "run"}):
        raise MigrationError("Plano mudou depois da simulação")
    if not undo and plan.get("rule_sha256") != hashlib.sha256(RULE.read_bytes()).hexdigest():
        raise MigrationError("Regra JS mudou: simule novamente")
    if not undo and plan.get("group_description_changes"):
        raise MigrationError("Agrupamento pode mudar: não gravar sem tratar a chave M584")


def save_report(plan, path):
    path = Path(path)
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2))
    fields = [
        "id",
        "sku",
        "version",
        "status",
        "name",
        "name_after",
        "own_name",
        "cor",
        "produto_modelo",
        "produto_modelo_fabricante",
        "condicoes",
        "centro",
        "errors",
        "lost_words",
    ]
    with path.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        for row in plan["rows"]:
            values = {**row, **row["metadata"]}
            writer.writerow(
                {
                    k: json.dumps(values[k], ensure_ascii=False)
                    if isinstance(values.get(k), (dict, list))
                    else values.get(k)
                    for k in fields
                }
            )


def apply_plan(erp, plan, *, undo=False):
    validate_plan(plan, undo=undo)
    result = {"written": [], "skipped": [], "undo": undo}
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute(SCHEMA)
            existing = {
                r["sku"]: dict(r)
                for r in db.execute(f"SELECT * FROM {TABLE} WHERE run=?", (plan["run"],))
            }
            if undo and not existing:
                raise MigrationError("Cópia desta gravação não encontrada")
            before_stock = stock_state(db)
            # Backup de todos primeiro: o plano inteiro fica na mesma transação dos comandos.
            for row in plan["rows"]:
                sku = row["sku"]
                if not undo:
                    db.execute(
                        f"INSERT OR IGNORE INTO {TABLE} VALUES (?,?,?,?,NULL,NULL)",
                        (plan["run"], sku, dumps(row), erp.now()),
                    )
                saved = existing.get(sku)
                if row["errors"] or row["name"] == row["name_after"]:
                    continue
                if not undo and saved and saved["written_version"] is not None:
                    result["skipped"].append({"sku": sku, "reason": "ja_gravado"})
                    continue
                if undo and (
                    not saved
                    or saved["written_version"] is None
                    or saved["undone_version"] is not None
                ):
                    continue
                current = db.execute(
                    "SELECT name,kind FROM products WHERE sku=?", (sku,)
                ).fetchone()
                d = product_details.details(db, sku) if current else None
                expected_name = row["name_after"] if undo else row["name"]
                expected_version = saved["written_version"] if undo else row["version"]
                if (
                    not current
                    or current["name"] != expected_name
                    or d["version"] != expected_version
                ):
                    result["skipped"].append({"sku": sku, "reason": "editado_depois"})
                    continue
                if current["kind"] != row["kind"] or d["status"] != row["status"]:
                    raise MigrationError(f"Cadastro mudou: {sku}")
                if not undo:
                    own_now = bool(
                        db.execute(
                            "SELECT 1 FROM catalog_own_fields WHERE sku=? AND field='name'", (sku,)
                        ).fetchone()
                    )
                    if own_now != row["own_name"]:
                        result["skipped"].append({"sku": sku, "reason": "propriedade_mudou"})
                        continue
                    c = product_title_metadata.copia(db, sku)
                    if c is None or c != metadata(row["metadata"]):
                        raise MigrationError(f"Metadados mudaram: {sku}; simule novamente")
                    if title(current["name"], c, row["kind"]) != row["name_after"]:
                        raise MigrationError(f"Python divergiu: {sku}")
                target = row["name"] if undo else row["name_after"]
                key = f"m646:{plan['run']}:{'undo' if undo else 'write'}:{sku}"
                answer = erp.execute_in(
                    db,
                    key,
                    "product.update",
                    {"sku": sku, "version": d["version"], "data": {"name": target}},
                    actor="M646: descrições aprovadas pelo dono",
                )
                updated = product_details.details(db, sku)
                if {k: v for k, v in d.items() if k != "version"} != {
                    k: v for k, v in updated.items() if k != "version"
                }:
                    raise MigrationError(f"Outro campo do produto mudou: {sku}; tudo desfeito")
                column = "undone_version" if undo else "written_version"
                db.execute(
                    f"UPDATE {TABLE} SET {column}=? WHERE run=? AND sku=?",
                    (answer["version"], plan["run"], sku),
                )
                if undo and not row["own_name"]:
                    db.execute(
                        "DELETE FROM catalog_own_fields WHERE sku=? AND field='name'", (sku,)
                    )
                if (
                    db.execute("SELECT name FROM products WHERE sku=?", (sku,)).fetchone()[0]
                    != target
                ):
                    raise MigrationError(f"Releitura divergiu: {sku}")
                result["written"].append(sku)
                # Lotes auditados de 50, numa única transação para não deixar migração parcial.
                if len(result["written"]) % 50 == 0 and stock_state(db) != before_stock:
                    raise MigrationError("Gravação gerou alteração de estoque; tudo desfeito")
            if stock_state(db) != before_stock:
                raise MigrationError("Gravação gerou alteração de estoque; tudo desfeito")
            result["stock_before"] = result["stock_after"] = before_stock
            db.commit()
        except Exception:
            db.rollback()
            raise
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database")
    parser.add_argument("--snapshot")
    parser.add_argument("--metadata")
    parser.add_argument("--plan")
    parser.add_argument("--output", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--gravar", action="store_true")
    mode.add_argument("--desfazer", action="store_true")
    args = parser.parse_args()
    if args.gravar or args.desfazer:
        if not args.database or not args.plan:
            parser.error("--database e --plan são obrigatórios para gravar/desfazer")
        plan = json.loads(Path(args.plan).read_text())
        erp = LocalERP.__new__(LocalERP)
        erp.database = Path(args.database).resolve(strict=True)
        result = apply_plan(erp, plan, undo=args.desfazer)
        Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2))
        print(json.dumps({"written": len(result["written"]), "skipped": result["skipped"]}))
    else:
        if not args.metadata or not (args.snapshot or args.database):
            parser.error("Simular exige --metadata e --snapshot ou --database")
        source = (
            json.loads(Path(args.snapshot).read_text())
            if args.snapshot
            else snapshot(args.database)
        )
        plan = plan_snapshot(source, json.loads(Path(args.metadata).read_text()))
        save_report(plan, args.output)
        print(json.dumps({"counts": plan["counts"], "run": plan["run"]}))


if __name__ == "__main__":
    main()
