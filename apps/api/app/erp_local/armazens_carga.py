"""Carga da equipe: todo produto e todo kit em todos os armazéns (M-688 carga 1/2, M-689 carga 2/2;
10/12/2026). PARTE DA EQUIPE: o robô escreveu; uma pessoa roda o --gravar, só com o OK do dono.

    python -m app.erp_local.armazens_carga --db /var/lib/davinci-erp/erp.sqlite3 \\
        [--simular | --gravar | --desfazer] [--csv saida.csv] [--campos campos.json]

--simular (o padrão): abre o banco SÓ PARA LEITURA e não grava nada. Monta o plano como o --gravar
  faria — os Simples A–Z, depois os kits A–Z, contando como existentes as peças que os Simples vão
  criar — e escreve o CSV (número | departamento | simples ou kit | origem | registro | armazém |
  resultado | motivo) e as contagens (por resultado, armazém, departamento e motivo do pulo).
--gravar: um comando por número (Simples) e depois um por kit, cada um tudo ou nada, pela função
  única do servidor (armazens.gravar_item: saldo 0 em cada depósito do total, sem lançamento;
  position abaixo de todos; Categoria, Custo, Descrição, medidas e peso do principal; o excluído
  com o mesmo nome volta). Histórico "Sistema: Prévia 127, todos os armazéns". Rodar de novo não
  cria nada (o plano já está vazio). No fim, o stock-changes responde recarregar:true.
--desfazer: os kits antes das peças. O criado sem lançamento, reserva, anúncio nem kit que o use é
  apagado de vez; o reaproveitado volta a excluído; o resto fica e é listado.

Os armazéns: os de Cadastros › Tag de envio que o robô do ERP guardou (sem a lista, para tudo).
O campo Tag de envio de cada produto: o que o robô guardou; na simulação antes de publicar, o
mapa lido do DaVinci (armazens.CAMPOS_SQL) num arquivo JSON (--campos).
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from datetime import UTC, datetime
from decimal import Decimal

from app.erp_local import armazens

COLUNAS = (
    "número",
    "departamento",
    "simples ou kit",
    "origem",
    "registro",
    "armazém",
    "resultado",
    "motivo",
)


def _ler(db, campos_arquivo=None):
    campos_ = None
    if campos_arquivo:
        with open(campos_arquivo, encoding="utf-8") as f:
            campos_ = {str(k).lower(): str(v).lower() for k, v in json.load(f).items()}
    return armazens.Catalogo(db, campos_=campos_)


def simular(db, *, campos_arquivo=None):
    """(itens, contagens) sem gravar nada."""
    cat = _ler(db, campos_arquivo)
    simples, kits = armazens.plano_completo(cat)
    itens = simples + kits
    return itens, {
        "armazens": list(cat.tags),
        "simples": armazens.contagens(simples),
        "kits": armazens.contagens(kits),
        "total": armazens.contagens(itens),
        "numeros_simples": len({i.numero for i in simples}),
        "kits_existentes": sum(1 for (k, _g) in cat.grupos if k),
    }


def escrever_csv(itens, caminho):
    with open(caminho, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(COLUNAS)
        for i in itens:
            linha = i.linha()
            w.writerow(
                [
                    linha["numero"],
                    linha["departamento"],
                    linha["tipo"],
                    linha["origem"],
                    linha["registro"],
                    linha["armazem"],
                    linha["resultado"],
                    linha["motivo"],
                ]
            )


def gravar(erp, *, aviso=None):
    """Simples e depois kits, um comando por número/kit (armazens.armazem_novo com todos)."""
    with erp.connection() as db:
        tags = armazens.lista(db)
    prefixo = "carga127:" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    return armazens.armazem_novo(
        erp, list(tags), quem=armazens.ATOR_CARGA, prefixo=prefixo, carga=True, aviso=aviso
    )


def _usado(db, sku):
    """Por que o registro criado pela carga não pode ser apagado de vez (ou None)."""
    if db.execute("SELECT 1 FROM movements WHERE sku=? LIMIT 1", (sku,)).fetchone():
        return "tem lançamento"
    for physical, reserved in db.execute(
        "SELECT physical,reserved FROM balances WHERE sku=?", (sku,)
    ):
        if Decimal(physical) or Decimal(reserved):
            return "tem saldo ou reserva"
    if armazens._vinculos(db, [sku]):
        return "tem anúncio vinculado"
    chave = sku.lower()
    for dono, comps in db.execute(
        "SELECT sku,components FROM products WHERE kind='kit' AND sku<>?", (sku,)
    ):
        if any(str(c.get("sku", "")).lower() == chave for c in json.loads(comps or "[]")):
            return f"é peça do kit {dono}"
    for dono, data in db.execute("SELECT sku,data FROM product_structures WHERE sku<>?", (sku,)):
        comps = (json.loads(data) or {}).get("components") or []
        if any(str(c.get("sku", "")).lower() == chave for c in comps):
            return f"é peça do kit {dono}"
    for tabela, motivo in _MEXIDO:
        try:
            if db.execute(f"SELECT 1 FROM {tabela} WHERE sku=? LIMIT 1", (sku,)).fetchone():  # noqa: S608
                return motivo
        except sqlite3.OperationalError:
            pass
    return None


# Alguém mexeu no registro depois da carga: fica (e é listado).
_MEXIDO = (
    ("stock_routes", "tem rota de estoque"),
    ("inventory_lines", "está num inventário"),
    ("inventory_values", "está num inventário"),
    ("product_images", "tem imagem"),
    ("product_suppliers", "tem fornecedor"),
    ("product_tax", "tem dados fiscais"),
    ("product_price_history", "teve preço trocado"),
)
# O que a carga gravou para o registro criado (com o histórico dela), apagado de vez.
_APAGAR = (
    "product_structure_history",
    "product_details_history",
    "own_product_category_history",
    "product_structures",
    "own_product_categories",
    "product_pricing",
    "balances",
    "product_details",
    "catalog_origin",
    "products",
)


def desfazer(erp):
    """Kits antes das peças. Devolve {apagados, excluidos_de_novo, ficaram: [{sku, motivo}]}."""
    from app.erp_local import catalog_follow, product_details

    out = {"apagados": [], "excluidos_de_novo": [], "ficaram": []}
    with erp.connection() as db:
        try:
            linhas = db.execute(
                "SELECT sku,tipo,resultado FROM armazens_carga WHERE desfeito IS NULL"
                " ORDER BY CASE tipo WHEN 'kit' THEN 0 ELSE 1 END, sku"
            ).fetchall()
        except sqlite3.OperationalError:
            return out
    for sku, _tipo, resultado in [tuple(r) for r in linhas]:
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if not db.execute("SELECT 1 FROM products WHERE sku=?", (sku,)).fetchone():
                    motivo = "não existe mais"
                elif resultado == "criado":
                    motivo = _usado(db, sku)
                    if motivo is None:
                        for tabela in _APAGAR:
                            try:
                                db.execute(f"DELETE FROM {tabela} WHERE sku=?", (sku,))  # noqa: S608
                            except sqlite3.OperationalError:
                                pass
                        out["apagados"].append(sku)
                else:  # reaproveitado: volta a excluído (sem a recusa do produto inteiro)
                    motivo = None
                    atual = product_details.details(db, sku)
                    if atual["status"] != "deleted":
                        dados = {k: v for k, v in atual.items() if k != "version"}
                        dados["status"] = "deleted"
                        chave = f"carga127:desfazer:{sku}"
                        product_details.store(erp, db, chave, sku, atual, dados)
                        catalog_follow.keep(erp, db, sku, "status")
                    out["excluidos_de_novo"].append(sku)
                if motivo:
                    out["ficaram"].append({"sku": sku, "motivo": motivo})
                else:
                    db.execute("UPDATE armazens_carga SET desfeito=? WHERE sku=?", (erp.now(), sku))
                db.commit()
            except Exception:
                db.rollback()
                raise
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        armazens.pedir_recarregar(db)
        db.commit()
    return out


def _abrir_leitura(caminho):
    db = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    modo = ap.add_mutually_exclusive_group()
    modo.add_argument("--simular", action="store_true", help="o padrão: só lê")
    modo.add_argument("--gravar", action="store_true")
    modo.add_argument("--desfazer", action="store_true")
    ap.add_argument("--db", required=True)
    ap.add_argument("--csv", default="armazens_carga.csv")
    ap.add_argument("--campos", help="JSON {número: tag} do campo Tag de envio (simulação)")
    args = ap.parse_args(argv)
    if args.gravar or args.desfazer:
        from app.erp_local.core import LocalERP

        erp = LocalERP(args.db)
        if args.gravar:
            r = gravar(erp, aviso=lambda f, n, x: print(f"{f} {n}: {len(x.get('criados', []))}"))
            r = {k: len(v) for k, v in r.items()} | {"pulados_lista": r["pulados"][:50]}
        else:
            r = desfazer(erp)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0
    db = _abrir_leitura(args.db)
    try:
        itens, cont = simular(db, campos_arquivo=args.campos)
    finally:
        db.close()
    escrever_csv(itens, args.csv)
    print(json.dumps(cont, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
