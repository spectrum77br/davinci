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

ESTOQUE DE VENDA (M-705, 10/12/2026). A mesma linha vira a chave "Estoque de venda", com três
posições: Desligado (`desligada`, a de fábrica; vazio ou valor errado também), Observar
(`observar`) e Ligado (`ligada`). Não é por conta. Muda pela linha de comando do ERP:

    python -m app.erp_local.saldo_lojas --database /var/lib/davinci-erp/erp.sqlite3 \
        --estado | --desligar | --observar | --ligar  --quem "<nome>"

Observar e Ligado só valem com a reserva e o Físico pelos pedidos ligados; se um dos dois parar,
a leitura diz `efetivo` "desligada" (tudo o que lê a chave age como Desligado) e o DaVinci avisa
no sino. Em Observar e em Ligado a leitura traz, de cada código, também o número do produto
(`numero`, o código sem a tag), o armazém (`armazem`, estoque_venda.armazem_do_registro) e o
Estoque de venda (`venda`: o que o anúncio do código recebe — a soma do Disponível dos registros
do número, cada um com piso 0, também com o código inativo ou excluído aqui; no código do .cd ou
do .dv, o saldo do próprio código, como hoje nas lojas — e `soma`, a soma do número sem piso),
pela conta de erp_local/estoque_venda.py; a soma de cada número (`numeros`, sem piso), para o
DaVinci achar o número de um produto sem tag (dg054) que não é código aqui; a lista de Tag de
envio (`tags`) e quantos códigos vieram (`produtos`), para o DaVinci
perceber uma leitura incompleta. Regra nova (10/12): sem a lista de Tag de envio guardada
(tags_envio) a leitura vale do mesmo jeito, com cada código como o seu número.
"""

import argparse
import json
import sys
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path

from app.erp_local.core import ERPError

ESTADOS = ("desligada", "observar", "ligada")
NOMES = {"desligada": "Desligado", "observar": "Observar", "ligada": "Ligado"}
ATOR = "saldo das lojas"
SEM_MOTORES = (
    "O Estoque de venda só fica em Observar ou Ligado com a reserva pelos pedidos e o Físico"
    " pelos pedidos ligados"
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
    """A linha da chave, com o estado já lido como vale: vazio ou valor que não é de ESTADOS =
    "desligada" (M-705)."""
    linha = dict(db.execute("SELECT * FROM saldo_lojas_meta WHERE id=1").fetchone())
    linha["estado"] = estado_lido(linha.get("estado"))
    return linha


def estado_lido(valor) -> str:
    """O estado gravado como vale: só "observar" e "ligada" mudam alguma coisa."""
    texto = str(valor or "").strip().lower()
    return texto if texto in ESTADOS else "desligada"


def motores(db) -> dict:
    """A chave de cada motor que faz o Disponível acompanhar os pedidos."""
    from app.erp_local import baixa_pedidos, reserva_pedidos

    return {
        "reserva": reserva_pedidos.meta(db)["estado"],
        "fisico": baixa_pedidos.meta(db)["estado"],
    }


def motores_ligados(db) -> bool:
    return set(motores(db).values()) == {"ligada"}


def efetivo(db) -> str:
    """A posição que vale: a da chave com os dois motores ligados; senão "desligada"."""
    estado = meta(db)["estado"]
    return estado if estado != "desligada" and motores_ligados(db) else "desligada"


def valendo(db) -> bool:
    """Ligado E os dois motores ligados."""
    return efetivo(db) == "ligada"


def _inteiro(valor) -> int:
    return int(Decimal(valor).to_integral_value(rounding=ROUND_FLOOR))


def saldos(db, tags=None) -> dict:
    """{código em minúsculas: {"disponivel", "fisico", "reservado", "bling_id", "ativo"}} de cada
    produto e kit de que o ERP sabe o saldo. Kit não tem Físico nem Reservado próprios (None).
    "bling_id" é o id do produto na origem, quando veio de lá: o DaVinci casa primeiro por ele e
    depois pelo código, como a prévia. "ativo" é o cadastro daqui (inativo ou excluído: False, e o
    Disponível já sai 0). Dois códigos que só diferem pela caixa ficam os dois de fora: o DaVinci
    não saberia qual é qual.

    Com `tags` (M-705, a lista de Tag de envio; vazia vale): mais "numero", "armazem" e "venda"
    (o Estoque de venda do número deste código, a soma, também com este código inativo ou excluído:
    estoque_venda.calcular). Código cujo número tem saldo que o ERP não sabe fica de fora, como o
    código de saldo desconhecido."""
    from app.erp_local import deposits, estoque_venda, product_details, stock_publish_preview

    lidos = stock_publish_preview.erp_available(db)
    disponivel, tipos = lidos
    ativos = {sku: product_details.details(db, sku)["status"] == "active" for sku in disponivel}
    venda = None
    if tags is not None:
        venda = estoque_venda.calcular(db, tags, lidos=lidos, ativo=ativos)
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
    resultado, repetidos, vistos = {}, set(), set()
    for sku, valor in disponivel.items():
        if valor is None:
            continue
        chave = sku.lower()
        if chave in vistos:
            repetidos.add(chave)
            continue
        vistos.add(chave)
        ativo = ativos[sku]
        simples = tipos.get(sku) != "kit"
        item = {
            "disponivel": _inteiro(valor) if ativo else 0,
            "fisico": _inteiro(fisico.get(sku, 0)) if simples else None,
            "reservado": _inteiro(reservado.get(sku, 0)) if simples else None,
            "bling_id": origem.get(sku),
            "ativo": ativo,
        }
        if venda is not None:
            codigo = venda[sku]
            if codigo.venda is None:
                continue
            item.update(
                numero=codigo.numero,
                armazem=codigo.armazem,
                venda=codigo.venda,
                soma=codigo.total,
                kit=not simples,
            )
        resultado[chave] = item
    for chave in repetidos:
        resultado.pop(chave, None)
    return resultado


def leitura(erp) -> dict:
    """O que o DaVinci lê a cada minuto: a chave, a posição que vale (`efetivo`) e, em Observar ou
    Ligado, os saldos com o Estoque de venda de cada código e quantos vieram (`produtos`)."""
    from app.erp_local import tags_envio

    with erp.connection() as db:
        db.execute("BEGIN")
        m = meta(db)
        posicao = efetivo(db)
        corpo = {
            "chave": m["estado"],
            "efetivo": posicao,
            "valendo": posicao == "ligada",
            "motores": motores(db),
            "mudou_em": m["mudou_em"],
            "mudou_por": m["mudou_por"],
            "em": erp.now(),
            "saldos": {},
            "produtos": 0,
        }
        if posicao == "desligada":
            return corpo
        # Regra nova (10/12): produto sem tag funciona sozinho — a lista de Tag de envio vazia
        # ou sumida não é erro: nenhum fim é tag e cada código é o seu número.
        tags = tags_envio.lidas(db)
        numeros = saldos(db, tags)
        por_numero = {}
        for item in numeros.values():
            # A soma do número (sem piso), não a `venda` do código: a do código do .cd ou do
            # .dv é o saldo do próprio código (11/12), e não vale para o número.
            if "numero" in item and item.get("soma") is not None:
                por_numero[item["numero"]] = item["soma"]
        return {
            **corpo,
            "saldos": numeros,
            "produtos": len(numeros),
            "tags": list(tags),
            "numeros": por_numero,
        }


def _mudar(erp, estado, quem) -> dict:
    quem = str(quem or "").strip()[:80]
    if not quem:
        raise ERPError("saldo_lojas_quem", "Informe quem está mudando a chave.")
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if estado != "desligada" and not motores_ligados(db):
            db.rollback()
            raise ERPError("saldo_lojas_motores", SEM_MOTORES + ".", 409)
        db.execute(
            "UPDATE saldo_lojas_meta SET estado=?,mudou_em=?,mudou_por=? WHERE id=1",
            (estado, erp.now(), quem),
        )
        db.commit()
    return situacao(erp)


def ligar(erp, quem) -> dict:
    """Ligado. Recusa sem a reserva e o Físico pelos pedidos ligados."""
    return _mudar(erp, "ligada", quem)


def observar(erp, quem) -> dict:
    """Observar (M-705): tudo como em Desligado e o DaVinci só anota o que mandaria. Recusa sem a
    reserva e o Físico pelos pedidos ligados."""
    return _mudar(erp, "observar", quem)


def desligar(erp, quem) -> dict:
    """Desligado: na leitura seguinte o DaVinci volta ao número de hoje (e, saindo de Ligado,
    reenvia esse número a todos os anúncios)."""
    return _mudar(erp, "desligada", quem)


def situacao(erp) -> dict:
    """A chave, os motores e quantos códigos sairiam na leitura, para quem confere."""
    with erp.connection() as db:
        db.execute("BEGIN")
        numeros = saldos(db)
        m = meta(db)
        return {
            **m,
            "chave": NOMES[m["estado"]],
            "efetivo": NOMES[efetivo(db)],
            "valendo": valendo(db),
            "motores": motores(db),
            "codigos": len(numeros),
            "com_saldo": sum(1 for n in numeros.values() if n["disponivel"] > 0),
        }


def _argumentos(argv):
    parser = argparse.ArgumentParser(description="Estoque de venda (saldo das lojas): a chave.")
    parser.add_argument("--database", required=True, type=Path)
    modo = parser.add_mutually_exclusive_group(required=True)
    modo.add_argument("--estado", action="store_true")
    modo.add_argument("--ligar", action="store_true")
    modo.add_argument("--observar", action="store_true")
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
        elif args.observar:
            resultado = observar(erp, args.quem)
        else:
            resultado = desligar(erp, args.quem)
    except ERPError as erro:
        print(f"recusado ({erro.code}): {erro.message}", file=sys.stderr)  # noqa: T201
        return 2
    print(json.dumps(resultado, ensure_ascii=False, indent=1))  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
