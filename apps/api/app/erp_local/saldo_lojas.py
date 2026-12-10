"""Saldo das lojas pelo ERP (07/12/2026, Marco: "constrói a chave então pra sinalizarmos o saldo
corretamente… se chega pedido a partir de agora já desconta no estoque").

Quem manda o número a cada anúncio é o DaVinci (sync_product_run → update_stock de cada loja). Até
aqui o número vinha do Bling (saldoVirtualTotal, no aviso de estoque e na leitura do produto). Com
esta chave ligada o DaVinci passa a usar o Disponível daqui:

  * produto simples: Físico − Reservado dos depósitos que contam no total;
  * kit: o que a peça mais curta monta (por depósito, como a prévia);
  * produto inativo ou excluído aqui: 0;
  * saldo que o ERP ainda não sabe: o código fica de fora, e o DaVinci segue para ele com o
    número que já usava.

É a mesma conta da prévia (stock_publish_preview.erp_available) e do saldoVirtualTotal da API
compatível (bling_compat._available): o que a prévia promete é o que sai daqui.

A chave mora aqui, como a da reserva (M-540) e a do Físico pelos pedidos (baixa_pedidos): nasce
desligada e liga ou desliga na hora, sem deploy. Ela só VALE com os dois motores ligados: sem a
reserva e sem a baixa pelos pedidos o Disponível daqui não acompanha os pedidos, e o DaVinci volta
sozinho ao número do Bling (o mesmo se a reserva for pausada).

Junto do número vai o que o envio às lojas precisa saber do cadastro: se o produto está ativo
aqui ("ativo"). Com a chave valendo o DaVinci manda o número sem consultar o produto no Bling
(sync_orchestrator._ler_erp): inativo aqui é 0 nas lojas, sem depender de o Bling responder.

Este módulo não grava em loja, no DaVinci nem no Bling: só responde
GET /api/erp-local/estoque/saldo-lojas, que o worker do DaVinci lê a cada minuto
(services/saldo_lojas_erp.py).
"""

import argparse
import json
import sys
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path

from app.erp_local.core import ERPError

ESTADOS = ("desligada", "ligada")
ATOR = "saldo das lojas"
SEM_MOTORES = (
    "O saldo das lojas só liga com a reserva pelos pedidos e o Físico pelos pedidos ligados"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS saldo_lojas_meta (
    id INTEGER PRIMARY KEY CHECK (id=1),
    estado TEXT NOT NULL DEFAULT 'desligada',
    mudou_em TEXT,
    mudou_por TEXT
);
INSERT OR IGNORE INTO saldo_lojas_meta(id) VALUES (1);
"""


def meta(db) -> dict:
    return dict(db.execute("SELECT * FROM saldo_lojas_meta WHERE id=1").fetchone())


def motores(db) -> dict:
    """A chave de cada motor que faz o Disponível acompanhar os pedidos."""
    from app.erp_local import baixa_pedidos, reserva_pedidos

    return {
        "reserva": reserva_pedidos.meta(db)["estado"],
        "fisico": baixa_pedidos.meta(db)["estado"],
    }


def valendo(db) -> bool:
    """A chave ligada E os dois motores ligados."""
    return meta(db)["estado"] == "ligada" and set(motores(db).values()) == {"ligada"}


def _inteiro(valor) -> int:
    return int(Decimal(valor).to_integral_value(rounding=ROUND_FLOOR))


def saldos(db) -> dict:
    """{código em minúsculas: {"disponivel", "fisico", "reservado", "bling_id", "ativo"}} de cada
    produto e kit de que o ERP sabe o saldo. Kit não tem Físico nem Reservado próprios (None).
    "bling_id" é o id do produto na origem, quando veio de lá: o DaVinci casa primeiro por ele e
    depois pelo código, como a prévia. "ativo" é o cadastro daqui (inativo ou excluído: False, e o
    Disponível já sai 0). Dois códigos que só diferem pela caixa ficam os dois de fora: o DaVinci
    não saberia qual é qual."""
    from app.erp_local import deposits, product_details, stock_publish_preview

    disponivel, tipos = stock_publish_preview.erp_available(db)
    origem = {}
    for r in db.execute("SELECT sku,data FROM r_catalog_origin"):
        bling = json.loads(r["data"]).get("bling_product_id")
        if bling:
            origem[r["sku"]] = str(bling)
    contam = {d["id"] for d in deposits.snapshot(db) if not d["exclude_from_total"]}
    fisico, reservado = {}, {}
    for r in db.execute("SELECT sku,depot,physical,reserved FROM r_balances"):
        if r["depot"] in contam:
            fisico[r["sku"]] = fisico.get(r["sku"], Decimal(0)) + Decimal(r["physical"])
            reservado[r["sku"]] = reservado.get(r["sku"], Decimal(0)) + Decimal(r["reserved"])
    resultado, repetidos = {}, set()
    for sku, valor in disponivel.items():
        if valor is None:
            continue
        chave = sku.lower()
        if chave in resultado:
            repetidos.add(chave)
            continue
        ativo = product_details.details(db, sku)["status"] == "active"
        simples = tipos.get(sku) != "kit"
        resultado[chave] = {
            "disponivel": _inteiro(valor) if ativo else 0,
            "fisico": _inteiro(fisico.get(sku, 0)) if simples else None,
            "reservado": _inteiro(reservado.get(sku, 0)) if simples else None,
            "bling_id": origem.get(sku),
            "ativo": ativo,
        }
    for chave in repetidos:
        del resultado[chave]
    return resultado


def leitura(erp) -> dict:
    """O que o DaVinci lê a cada minuto: a chave e, quando ela vale, os saldos."""
    with erp.connection() as db:
        db.execute("BEGIN")
        m = meta(db)
        vale = valendo(db)
        return {
            "chave": m["estado"],
            "valendo": vale,
            "motores": motores(db),
            "mudou_em": m["mudou_em"],
            "mudou_por": m["mudou_por"],
            "em": erp.now(),
            "saldos": saldos(db) if vale else {},
        }


def _mudar(erp, estado, quem) -> dict:
    quem = str(quem or "").strip()[:80]
    if not quem:
        raise ERPError("saldo_lojas_quem", "Informe quem está mudando a chave.")
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if estado == "ligada" and set(motores(db).values()) != {"ligada"}:
            db.rollback()
            raise ERPError("saldo_lojas_motores", SEM_MOTORES + ".", 409)
        db.execute(
            "UPDATE saldo_lojas_meta SET estado=?,mudou_em=?,mudou_por=? WHERE id=1",
            (estado, erp.now(), quem),
        )
        db.commit()
    return situacao(erp)


def ligar(erp, quem) -> dict:
    """Liga a chave. Recusa sem a reserva e o Físico pelos pedidos ligados."""
    return _mudar(erp, "ligada", quem)


def desligar(erp, quem) -> dict:
    """Desliga a chave: na leitura seguinte o DaVinci volta ao número do Bling."""
    return _mudar(erp, "desligada", quem)


def situacao(erp) -> dict:
    """A chave, os motores e quantos códigos sairiam na leitura, para quem confere."""
    with erp.connection() as db:
        db.execute("BEGIN")
        numeros = saldos(db)
        return {
            **meta(db),
            "valendo": valendo(db),
            "motores": motores(db),
            "codigos": len(numeros),
            "com_saldo": sum(1 for n in numeros.values() if n["disponivel"] > 0),
        }


def _argumentos(argv):
    parser = argparse.ArgumentParser(description="Saldo das lojas pelo ERP: a chave.")
    parser.add_argument("--database", required=True, type=Path)
    modo = parser.add_mutually_exclusive_group(required=True)
    modo.add_argument("--estado", action="store_true")
    modo.add_argument("--ligar", action="store_true")
    modo.add_argument("--desligar", action="store_true")
    parser.add_argument("--quem", default="")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _argumentos(argv)
    from app.erp_local.core import LocalERP

    erp = LocalERP(args.database)
    try:
        if args.estado:
            resultado = situacao(erp)
        elif args.ligar:
            resultado = ligar(erp, args.quem)
        else:
            resultado = desligar(erp, args.quem)
    except ERPError as erro:
        print(f"recusado ({erro.code}): {erro.message}", file=sys.stderr)  # noqa: T201
        return 2
    print(json.dumps(resultado, ensure_ascii=False, indent=1))  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
