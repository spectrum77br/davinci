"""M-708 (10/12/2026, decisão do dono): a trava da NF em Ligado confere pela RESERVA do ERP.

A reserva pelos pedidos (reserva_pedidos, o motor a cada 60 s) chega de 2 a 55 s depois do pedido,
e o robô da NF roda a cada 2 min: contar o Disponível pelo número deixava 2 pedidos saírem para 1
peça. Agora o DaVinci pergunta aqui, para os pedidos da volta (`bling_id`), o que o livro tem:

  * `reserva`: a posição do motor (desligada, ligada, pausada) — fora de "ligada", ninguém passa;
  * por pedido: `estado` do livro (viva, saiu, desfeita; None = o motor ainda não o viu), os
    `itens` como o livro guardou (código, quantidade, `saida` do Flex, `resultado`: "pecas"
    reservou, "servico" não tem peça; os outros — nao_encontrado, estrutura, conferencia, sem_codigo, quantidade — o
    motor tentou e não achou a peça, com o `motivo`), as `pecas` vivas (a chave dos livros →
    unidades) e `pendente` (a última falha do motor com o pedido, quando ele o segura; desde
    14/12/2026 também o pedido que não reserva porque a loja ainda não recebeu o pagamento);
  * por peça reservada: o `codigo` como as telas o conhecem (dg019.sp), o `disponivel` (Físico −
    Reservado do depósito em que a reserva a segura: o Reservado já desconta o próprio pedido) e,
    quando ele é negativo, os `donos` (todo pedido vivo que segura a peça, com as unidades), para o
    FIFO do DaVinci (estoque_fifo.negativos_fifo) escolher quem fica sem.

Vale nas duas formas da base (armazem.onde: dg019.sp no "geral" hoje; dg019@.sp no ".sp" depois do
migrar_sem_armazem). Só lê; nada é gravado.
"""

import json
import sqlite3
from decimal import Decimal

from app.erp_local import armazem
from app.erp_local import reserva_pedidos as rp

LIMITE = 500  # pedidos por pergunta (a volta da NF tem dezenas)
REUSA_PECA = ("pecas", "servico")  # o que não segura o pedido


def _motivo(item) -> str | None:
    erro = item.get("erro") or item.get("motivo")
    if erro:
        return str(erro)[:200]
    pendentes = item.get("pendentes")
    if pendentes:
        return "em conferência: " + ", ".join(str(p) for p in pendentes)[:200]
    dica = item.get("dica")
    return f"o Estoque tem {dica}" if dica else None


def _disponivel(db, chave) -> tuple[str, Decimal]:
    """(código como as telas o conhecem, Físico − Reservado) da peça dos livros."""
    sku, depot = armazem.onde(db, chave)
    row = db.execute(
        "SELECT physical,reserved FROM balances WHERE sku=? AND depot=?", (sku, depot)
    ).fetchone()
    fisico, reservado = (Decimal(str(row[0])), Decimal(str(row[1]))) if row else (0, 0)
    return armazem.para_fora(sku, depot)[0], Decimal(fisico) - Decimal(reservado)


def conferencia(db, bling_ids) -> dict:
    """O que o livro da reserva tem de cada pedido pedido (ver o módulo). Só leitura."""
    m = rp.meta(db)
    out = {"reserva": m["estado"], "pedidos": {}, "pecas": {}}
    ids = sorted({int(i) for i in bling_ids})[:LIMITE]
    if not ids:
        return out
    marcas = ",".join("?" * len(ids))
    try:
        livro = {
            r[0]: r
            for r in db.execute(
                f"SELECT bling_id,numero,estado,itens FROM reserva_pedidos WHERE bling_id IN ({marcas})",  # noqa: S608, E501
                ids,
            )
        }
        pecas = db.execute(
            f"SELECT bling_id,sku,quantidade FROM reserva_pedidos_pecas WHERE bling_id IN ({marcas})",  # noqa: S608, E501
            ids,
        ).fetchall()
        pendentes = {}
        if m.get("gravacao"):
            pendentes = {
                r[0]: r[1]
                for r in db.execute(
                    "SELECT bling_id,coalesce(ultimo_erro,passo) FROM reserva_pedidos_pendentes "  # noqa: S608
                    f"WHERE gravacao=? AND bling_id IN ({marcas})",
                    (m["gravacao"], *ids),
                )
            }
    except sqlite3.OperationalError:  # a reserva pelos pedidos nunca rodou nesta base
        livro, pecas, pendentes = {}, [], {}
    try:
        # 14/12/2026: o pedido que a loja ainda não recebeu não reserva (reserva_pedidos.pagamento).
        for bling_id, canal in db.execute(
            f"SELECT bling_id,canal FROM reserva_pedidos_nao_pagos WHERE bling_id IN ({marcas})",  # noqa: S608, E501
            ids,
        ):
            pendentes.setdefault(bling_id, f"a loja ({canal}) ainda não recebeu o pagamento")
    except sqlite3.OperationalError:  # base de antes de 14/12/2026
        pass
    vivas: dict[int, dict[str, str]] = {}
    for bling_id, chave, quantidade in pecas:
        vivas.setdefault(bling_id, {})[chave] = str(quantidade)
    for i in ids:
        row = livro.get(i)
        itens = json.loads(row[3] or "[]") if row else []
        out["pedidos"][str(i)] = {
            "estado": row[2] if row else None,
            "numero": row[1] if row else None,
            "itens": [
                {
                    "codigo": str(it.get("codigo") or ""),
                    "quantidade": str(it.get("quantidade") or ""),
                    "resultado": it.get("resultado"),
                    "motivo": None if it.get("resultado") in REUSA_PECA else _motivo(it),
                    # De onde o item aberto sem o armazém no código sai pelo pedido (o Flex), como o
                    # livro guardou ao nascer (reserva_pedidos._mudou_saida); None = não guardou.
                    "saida": (
                        str((it.get("saida") or {}).get("pedido") or "")
                        if isinstance(it.get("saida"), dict)
                        else None
                    ),
                    "pecas": {
                        str(p.get("sku")): str(p.get("quantidade")) for p in it.get("pecas") or []
                    },
                }
                for it in itens
            ],
            "pecas": vivas.get(i, {}) if row and row[2] == "viva" else {},
            "pendente": str(pendentes[i])[:200] if i in pendentes else None,
        }
    for chave in sorted({c for p in out["pedidos"].values() for c in p["pecas"]}):
        codigo, disponivel = _disponivel(db, chave)
        info = {"codigo": codigo, "disponivel": format(disponivel.normalize(), "f")}
        if disponivel < 0:
            info["donos"] = [
                {"bling_id": r[0], "numero": r[1], "quantidade": str(r[2])}
                for r in db.execute(
                    "SELECT p.bling_id,r.numero,p.quantidade FROM reserva_pedidos_pecas p "
                    "JOIN reserva_pedidos r ON r.bling_id=p.bling_id "
                    "WHERE p.sku=? AND r.estado='viva' ORDER BY p.bling_id",
                    (chave,),
                )
            ]
        out["pecas"][chave] = info
    return out
