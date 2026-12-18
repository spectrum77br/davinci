"""Físico pelos pedidos (07/12/2026): a Saída do Estoque do ERP feita pelos pedidos do DaVinci.

Pedido do dono (07/12): "quando um pedido cair no DaVinci contar estoque tudo corretamente, avisar
a movimentação certinho", "tem que ser automático", "agora está por armazém também, o .cd .ci".

Desde 03/12 (ponte do Estoque com o Bling cortada) o Físico do ERP só anda à mão. A reserva voltou
a andar pelos pedidos em 07/12 (M-540, reserva_pedidos.py), que deixou o Físico de fora: "Estornar
estoque e Lançar estoque continuam cadastro, para o estoque físico em outro pedido". É este.

- A regra é o quadro de Cadastros › Pedidos transições, pela cópia das caixinhas que o DaVinci
  grava com cada troca de situação (pedido_situacao_historico.acoes_previstas, M-173): Lançar
  estoque baixa o Físico das peças do pedido (uma vez: pedido já baixado não baixa de novo);
  Estornar estoque devolve o que o pedido baixou (pedido que não baixou não devolve nada). Troca
  sem linha no quadro (sem cópia) não mexe no estoque.
- Lançar seguido de Estornar do mesmo pedido em até 5 min, na mesma leitura (o caminho Aguardando
  Cancelamento → Atendido → Em aberto, que só reabre o pedido), não lança nada: o pedido não saiu.
  Item com quantidade negativa (pedido de troca) entra em vez de sair, como no Bling.
- Armazém: o item do pedido traz o código com a Tag de envio (dg117.ci+a003.ci); a saída é nesse
  código, peça a peça (kit Composto pela estrutura de agora), nunca no número do produto nem em
  outra tag. O item que chega sem o armazém (10/12/2026: dg019+a001, que o Estoque não tem) sai do
  registro do armazém em que a reserva do pedido ficou; sem reserva, do de maior Disponível, com o
  Flex da conta, o celular fora de .cd e .dv e, desde 18/12/2026, o .cd só como último recurso de
  quem não é celular (reserva_pedidos._sem_armazem).
- O livro (`baixa_pedidos`) guarda o que cada pedido baixou; a volta devolve exatamente isso.
  Pedido que já tinha saído antes do corte (`desde`) não tem linha: o Físico copiado do Bling já
  veio sem ele; se for estornado depois, devolve as peças dos itens de agora.
- Cada troca é um comando `stock.baixa.pedido` (lançamento, vínculo e livro na mesma transação,
  uma vez por linha do histórico). O lançamento leva a hora da troca (created_at), para a
  Movimentação pôr a peça no dia em que saiu; o vínculo é o mesmo "envio" do espelho (a Saída
  mostra o pedido e ele entra em Pedidos enviados); a volta é um vínculo "estorno".
- O Físico nunca fica negativo: a troca que não cabe (sem saldo, código que o ERP não tem, produto
  em conferência) segura o pedido (`baixa_pedidos_pendentes`); a rodada tenta de novo, na ordem
  das trocas dele, e os outros pedidos seguem.
- Produto do pedido alterado depois da saída (11/12/2026, o Marco: o Alterar, o Incluir e o Tirar
  do pedido valem "em qualquer etapa sem travas"): o Físico acompanha. A cada rodada o motor lê os
  pedidos com alteração de produto gravada depois do último Lançar estoque deles
  (`pedido_alteracoes` do DaVinci, `sql_alterados`) e, no que está baixado no livro com itens
  diferentes dos de agora, devolve as peças do que saiu do pedido e baixa as do que entrou, num
  comando só (`stock.baixa.acerto`, na hora da alteração); o livro passa a guardar os itens e as
  peças de agora. As linhas que ficaram no pedido não se mexem. Sem saldo, ou com código que o
  Estoque não tem, nada é gravado e a rodada seguinte tenta de novo (`acertos_segurados` no
  resumo). Pedido que saiu antes do corte (sem linha no livro) não é acertado. Uma falha nesta
  leitura não para a rodada (`acertos_erro`).
- O motor (`rodada`) roda a cada 60 s numa thread do erp_worker (service_loop.baixa_loop), numa
  leitura só do DaVinci (READ ONLY), e só age com a chave ligada e a ponte do Estoque cortada.
  Nasce desligado. `simular` faz a mesma conta sem gravar nada (base aberta só para leitura).

Nada é escrito no Bling nem no DaVinci. Não mexe no Reservado (M-540).

Uso (no servidor, dentro do erp_worker; --simular e --estado só leem):
  python -m app.erp_local.baixa_pedidos --database BASE --simular --desde 2026-12-03T13:26:23Z
  python -m app.erp_local.baixa_pedidos --database BASE --ligar --desde ... --quem NOME
  python -m app.erp_local.baixa_pedidos --database BASE --desligar --quem NOME
  python -m app.erp_local.baixa_pedidos --database BASE --desfazer [--gravar] --quem NOME
"""

# ruff: noqa: S608 — o SQL montado aqui só leva nomes fixos de tabela, o schema e o instante
# conferidos por regex e números inteiros nossos.

from __future__ import annotations

import argparse
import json
import logging
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha1
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.erp_local import armazem
from app.erp_local.core import ERPError, dumps

log = logging.getLogger("erp.baixa")

DEPOT = "geral"
ESTADOS = ("desligada", "ligada")
COMMANDS = ("stock.baixa.pedido", "stock.baixa.desfazer", "stock.baixa.acerto")
# core.execute_in: como a reserva (M-540), estes comandos não gravam a prévia dos anúncios
# (stock_intents) enquanto os canais estão em modo sombra. No dia em que saírem dele, a prévia tem
# de ser calculada de novo ou esta exceção tirada.
SEM_PREVIA = frozenset(COMMANDS)
ATOR = "físico pelos pedidos"
QUEM = "pedidos"
VENDA, ESTORNO = "envio", "estorno"  # movement_orders.source (VENDA = movement_report.SALE)
LIMITE_LEITURA = 5000
LISTA_MAXIMA = 200
LIMITE_ALTERADOS = 500  # pedidos alterados depois da saída lidos por rodada (os mais antigos)
SEM_REGISTRO_DIAS = 15
BRASILIA = ZoneInfo("America/Sao_Paulo")
ANULA = timedelta(minutes=5)  # Lançar e Estornar do mesmo pedido que se anulam (ver o texto)
# Onde o pedido ainda não saiu (bling_mirror.NOT_SHIPPED): pedido sem troca com efeito antes do
# corte e que entrou no histórico já fora delas tinha saído antes.
NAO_SAIU = frozenset({"6", "12", "21", "83955", "83962", "83965"})
MOTIVO_BAIXA = "Pedido {numero}"
MOTIVO_VOLTA = "Pedido {numero} estornado"
MOTIVO_ACERTO = "Pedido {numero}: produto alterado"
# pedido_alteracoes.tipo (models/pedido_situacao) das alterações que mudam os itens do pedido.
TIPOS_DE_PRODUTO = ("produto_trocado", "produto_incluido", "produto_removido")
MOTIVO_DESFAZ = "Físico pelos pedidos desfeito ({gravacao})"
PONTE_LIGADA = "ponte do Estoque com o Bling ligada: o Físico ainda é a cópia do Bling"
MARCA = "/* físico pelos pedidos"
# Por que um item segura o pedido (reserva_pedidos.RESULTADOS; "servico" não tem estoque).
ITEM_SEGURA = {
    "nao_encontrado": "código que o Estoque não tem",
    "quantidade": "quantidade inválida",
    "estrutura": "kit sem composição",
    "conferencia": "produto em conferência no Estoque",
    "sem_codigo": "item sem código",
}

LINKS = (
    "CREATE TABLE IF NOT EXISTS movement_orders (movement_id INTEGER NOT NULL,"
    " number TEXT NOT NULL, quantity TEXT NOT NULL, source TEXT NOT NULL, shipped_at TEXT,"
    " note TEXT, who TEXT, PRIMARY KEY (movement_id, number))"
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS baixa_pedidos_meta (
 id INTEGER PRIMARY KEY CHECK (id=1),
 estado TEXT NOT NULL DEFAULT 'desligada' CHECK (estado IN ('desligada','ligada')),
 mudou_em TEXT, mudou_por TEXT, gravacao TEXT, desde TEXT,
 inicio INTEGER NOT NULL DEFAULT 0, cursor INTEGER NOT NULL DEFAULT 0,
 ultima_rodada_em TEXT, ultima_rodada TEXT);
INSERT OR IGNORE INTO baixa_pedidos_meta(id) VALUES (1);
CREATE TABLE IF NOT EXISTS baixa_pedidos (
 bling_id INTEGER PRIMARY KEY, numero TEXT NOT NULL, gravacao TEXT NOT NULL,
 estado TEXT NOT NULL CHECK (estado IN ('baixada','voltou')),
 pecas TEXT NOT NULL, itens TEXT NOT NULL,
 baixada_em TEXT, baixada_hist INTEGER, voltou_em TEXT, voltou_hist INTEGER,
 gravado_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS baixa_pedidos_pendentes (
 bling_id INTEGER PRIMARY KEY, numero TEXT NOT NULL, hist_id INTEGER NOT NULL,
 erro TEXT NOT NULL, mensagem TEXT NOT NULL, tentativas INTEGER NOT NULL DEFAULT 1,
 desde TEXT NOT NULL, ultima_em TEXT NOT NULL);
"""


def _instante(valor) -> datetime | None:
    if isinstance(valor, datetime):
        momento = valor
    else:
        try:
            momento = datetime.fromisoformat(str(valor).strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return momento.astimezone(UTC) if momento.tzinfo else None


def _iso(momento: datetime) -> str:
    return momento.astimezone(UTC).isoformat()


def _schema() -> str:
    try:
        from app.config import get_settings

        return get_settings().database_schema
    except Exception:  # noqa: BLE001 - sem settings (testes): o schema da produção
        return "davinci"


def _ident(schema) -> str:
    if not isinstance(schema, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", schema):
        raise ERPError("baixa_schema", "Schema do DaVinci inválido.")
    return f'"{schema}"'


def meta(db) -> dict:
    return dict(db.execute("SELECT * FROM baixa_pedidos_meta WHERE id=1").fetchone())


def ligada(db) -> bool:
    return meta(db)["estado"] == "ligada"


def _livro(db, bling_id) -> dict | None:
    row = db.execute("SELECT * FROM baixa_pedidos WHERE bling_id=?", (int(bling_id),)).fetchone()
    return dict(row) if row else None


def nova_gravacao(agora=None) -> str:
    momento = agora or datetime.now(UTC)
    return f"{momento.astimezone(UTC):%Y%m%dT%H%M%S}-{uuid4().hex[:6]}"


# ---------------------------------------------------------------------------- a regra (pura)


def antes_do_corte(pedido) -> bool:
    """Se o pedido já tinha saído (estoque lançado) antes do corte: a última troca com efeito antes
    dele (Lançar = sim, Estornar = não); sem nenhuma, pela situação em que entrou no histórico
    (fora das de NAO_SAIU = já tinha saído). Pedido sem histórico de antes: não."""
    efeito = (pedido or {}).get("antes_efeito")
    if efeito is not None:
        return bool(efeito)
    primeiro = (pedido or {}).get("primeiro_de")
    return primeiro is not None and str(primeiro) not in NAO_SAIU


def _pecas(db, itens, bling_id=None) -> dict[str, Decimal]:
    """As peças Simples dos itens, somadas, no código que o pedido traz (com a Tag de envio); o
    item que veio sem o armazém sai do armazém em que a reserva do pedido ficou (`bling_id`,
    reserva_pedidos.saidas_do_livro) e, sem reserva, do que a mesma regra escolhe agora (o de
    maior Disponível, o .cd só como último recurso fora do celular, e os outros itens no armazém do
    produto principal). Item com quantidade negativa (pedido de troca) fica negativo: entra em vez
    de sair; quantidade zero não conta. Item que não dá para baixar segura o pedido inteiro
    (ERPError), salvo serviço, que não tem estoque. O código que só muda nas maiúsculas é o do ERP
    (como movement_report.code)."""
    from app.erp_local import reserva_pedidos

    reservadas = reserva_pedidos.saidas_do_livro(db, bling_id) if bling_id is not None else {}
    lidos = []
    for item in itens or []:
        item, sinal = dict(item or {}), 1
        ficou = reservadas.get(reserva_pedidos._chave_item(item))
        if ficou:
            item = {**item, "armazem": ficou.pop(0), "regra": reserva_pedidos.REGRA_RESERVA}
        try:
            quantidade = Decimal(str(item.get("quantidade")).strip())
        except (InvalidOperation, ValueError):
            quantidade = None
        if quantidade is not None and quantidade.is_finite():
            if quantidade == 0:
                continue
            if quantidade < 0:
                item, sinal = {**item, "quantidade": str(-quantidade)}, -1
        lido = reserva_pedidos.pecas_do_item(db, item)
        dica = lido.get("dica")
        if (
            lido["resultado"] == "nao_encontrado"
            and dica
            and dica.lower() == lido["codigo"].lower()
        ):
            lido = reserva_pedidos.pecas_do_item(db, {**item, "codigo": dica})
        lidos.append((sinal, lido))
    # 11/12/2026: sem reserva, o item sem o armazém no código segue o armazém do produto
    # principal, como a reserva faria (com reserva, cada item já repete o armazém dela).
    seguidos, _mudaram = reserva_pedidos.seguir_principal(db, [lido for _sinal, lido in lidos])
    lidos = [(sinal, lido) for (sinal, _antes), lido in zip(lidos, seguidos, strict=True)]
    ruins = [lido for _sinal, lido in lidos if lido["resultado"] not in ("pecas", "servico")]
    if ruins:
        texto = "; ".join(
            f"{i['codigo'] or '(sem código)'}: {ITEM_SEGURA.get(i['resultado'], i['resultado'])}"
            for i in ruins
        )
        raise ERPError("baixa_item", texto[:400], 409)
    total = defaultdict(Decimal)
    for sinal, lido in lidos:
        if lido["resultado"] == "pecas":
            for peca in lido["pecas"]:
                total[peca["sku"]] += sinal * Decimal(peca["quantidade"])
    return {sku: quantidade for sku, quantidade in sorted(total.items()) if quantidade}


def planejar(db, livro, antes, acao, itens, bling_id=None) -> tuple[str, dict[str, Decimal]]:
    """O que a troca faz no Físico: ("baixa" | "volta" | "nada", peças). `livro` é a linha do
    pedido no livro (ou None: vale `antes`, se já tinha saído antes do corte)."""
    lancado = livro["estado"] == "baixada" if livro else bool(antes)
    if acao == "baixa":
        if lancado:
            return "nada", {}
        pecas = _pecas(db, itens, bling_id)
        return ("baixa", pecas) if pecas else ("nada", {})
    if not lancado:
        return "nada", {}
    if livro:
        pecas = {sku: Decimal(q) for sku, q in json.loads(livro["pecas"]).items()}
    else:
        pecas = _pecas(db, itens, bling_id)
    return ("volta", pecas) if pecas else ("nada", {})


def _itens_iguais(itens, do_livro) -> bool:
    """O mesmo multiconjunto (código, quantidade): o armazém do Flex que muda depois não conta, a
    peça já saiu de onde saiu."""
    from app.erp_local import reserva_pedidos

    chave = reserva_pedidos._chave_item
    return Counter(chave(i) for i in itens or []) == Counter(chave(i) for i in do_livro or [])


def planejar_acerto(db, livro, itens, bling_id=None) -> dict[str, Decimal] | None:
    """As peças que o pedido baixado passa a ter fora do Físico, pelos itens de agora; None se os
    itens são os do livro. As linhas que ficaram seguem com o que o livro baixou: só o que saiu do
    pedido volta e o que entrou sai, pela regra de agora (a mesma da baixa, `_pecas`). Quando a
    conta das linhas de antes não fecha mais com o livro (código que o Estoque não tem mais, kit
    ou armazém que mudou desde a saída e devolveria mais do que saiu), vale a conta inteira dos
    itens de agora. Item novo que não dá para baixar sobe (ERPError): nada é acertado."""
    antigos = json.loads(livro["itens"] or "[]")
    if _itens_iguais(itens, antigos):
        return None
    novas = _pecas(db, itens, bling_id)
    try:
        velhas = _pecas(db, antigos, bling_id)
    except ERPError:
        return novas
    ficam = defaultdict(Decimal)
    for sku, quantidade in json.loads(livro["pecas"]).items():
        ficam[sku] += Decimal(quantidade)
    for sku, quantidade in novas.items():
        ficam[sku] += quantidade
    for sku, quantidade in velhas.items():
        ficam[sku] -= quantidade
    ficam = {sku: quantidade for sku, quantidade in sorted(ficam.items()) if quantidade}
    if any(q < 0 and novas.get(sku, Decimal(0)) >= 0 for sku, q in ficam.items()):
        return novas
    return ficam


# ---------------------------------------------------------------------------- os comandos

CAMPOS = frozenset(
    {"gravacao", "bling_id", "numero", "acao", "hist_id", "quando", "texto", "itens", "antes"}
)


def apply(erp, db, key, kind, p):
    if kind == "stock.baixa.pedido":
        return _comando_pedido(erp, db, key, p)
    if kind == "stock.baixa.desfazer":
        return _comando_desfazer(erp, db, key, p)
    if kind == "stock.baixa.acerto":
        return _comando_acerto(erp, db, key, p)
    raise ERPError("unsupported_command", "Essa operação não está disponível no ERP local.")


def _comando_pedido(erp, db, key, p):
    if not isinstance(p, dict) or set(p) - CAMPOS:
        raise ERPError("baixa_campos", "Campos da baixa do pedido inválidos.")
    m = meta(db)
    if m["estado"] != "ligada" or not m["gravacao"] or p.get("gravacao") != m["gravacao"]:
        raise ERPError("baixa_desligada", "O Físico pelos pedidos está desligado.", 409)
    acao, quando = p.get("acao"), _instante(p.get("quando"))
    numero = str(p.get("numero") or "").strip()[:40]
    if acao not in ("baixa", "volta") or quando is None or not numero:
        raise ERPError("baixa_campos", "Campos da baixa do pedido inválidos.")
    try:
        bling_id, hist_id = int(p["bling_id"]), int(p["hist_id"])
    except (KeyError, TypeError, ValueError):
        raise ERPError("baixa_campos", "Campos da baixa do pedido inválidos.") from None
    livro = _livro(db, bling_id)
    feito, pecas = planejar(db, livro, p.get("antes"), acao, p.get("itens"), bling_id)
    if feito == "nada":
        return {"feito": "nada", "bling_id": bling_id, "numero": numero}
    agora = erp.now()
    momento = _iso(min(quando, _instante(agora)))
    texto = str(p.get("texto") or "")[:200]
    sinal, motivo, origem = (
        (-1, MOTIVO_BAIXA, VENDA) if feito == "baixa" else (1, MOTIVO_VOLTA, ESTORNO)
    )
    db.execute(LINKS)
    for peca, quantidade in pecas.items():
        sku, depot = armazem.onde(db, peca)
        erp.move(
            db,
            key,
            sku,
            depot,
            sinal * quantidade,
            Decimal(0),
            motivo.format(numero=numero),
            livre_negativo=True,
        )
        movimento = db.execute(
            "SELECT max(id) FROM movements WHERE operation_key=? AND sku=? AND depot=?",
            (key, sku, depot),
        ).fetchone()[0]
        db.execute(
            "INSERT INTO movement_orders(movement_id,number,quantity,source,shipped_at,note,who) "
            "VALUES (?,?,?,?,?,?,?)",
            (movimento, numero, str(abs(quantidade)), origem, momento, texto, QUEM),
        )
    # A hora da troca, não a da gravação: a Movimentação põe a peça no dia em que ela saiu.
    db.execute("UPDATE movements SET created_at=? WHERE operation_key=?", (momento, key))
    guardadas = dumps({sku: str(q) for sku, q in pecas.items()})
    if feito == "baixa":
        db.execute(
            "INSERT INTO baixa_pedidos(bling_id,numero,gravacao,estado,pecas,itens,baixada_em,"
            "baixada_hist,gravado_em) VALUES (?,?,?,'baixada',?,?,?,?,?) "
            "ON CONFLICT(bling_id) DO UPDATE SET numero=excluded.numero,"
            "gravacao=excluded.gravacao,estado='baixada',pecas=excluded.pecas,"
            "itens=excluded.itens,baixada_em=excluded.baixada_em,"
            "baixada_hist=excluded.baixada_hist,voltou_em=NULL,voltou_hist=NULL,"
            "gravado_em=excluded.gravado_em",
            (bling_id, numero, m["gravacao"], guardadas, dumps(p.get("itens") or []), momento,
             hist_id, agora),
        )  # fmt: skip
    else:
        db.execute(
            "INSERT INTO baixa_pedidos(bling_id,numero,gravacao,estado,pecas,itens,voltou_em,"
            "voltou_hist,gravado_em) VALUES (?,?,?,'voltou',?,?,?,?,?) "
            "ON CONFLICT(bling_id) DO UPDATE SET estado='voltou',voltou_em=excluded.voltou_em,"
            "voltou_hist=excluded.voltou_hist,gravado_em=excluded.gravado_em",
            (bling_id, numero, m["gravacao"], guardadas, dumps(p.get("itens") or []), momento,
             hist_id, agora),
        )  # fmt: skip
    return {
        "feito": feito,
        "bling_id": bling_id,
        "numero": numero,
        "pecas": {sku: str(q) for sku, q in pecas.items()},
    }


CAMPOS_ACERTO = frozenset({"gravacao", "bling_id", "numero", "alt_id", "quando", "texto", "itens"})


def _comando_acerto(erp, db, key, p):
    """O produto do pedido mudou depois da saída: o que saiu do pedido volta ao Físico e o que
    entrou sai, com o vínculo do pedido (estorno e envio), e o livro guarda os itens de agora."""
    if not isinstance(p, dict) or set(p) - CAMPOS_ACERTO:
        raise ERPError("baixa_campos", "Campos do acerto do pedido inválidos.")
    m = meta(db)
    if m["estado"] != "ligada" or not m["gravacao"] or p.get("gravacao") != m["gravacao"]:
        raise ERPError("baixa_desligada", "O Físico pelos pedidos está desligado.", 409)
    quando = _instante(p.get("quando"))
    numero = str(p.get("numero") or "").strip()[:40]
    try:
        bling_id = int(p["bling_id"])
    except (KeyError, TypeError, ValueError):
        raise ERPError("baixa_campos", "Campos do acerto do pedido inválidos.") from None
    if quando is None or not numero:
        raise ERPError("baixa_campos", "Campos do acerto do pedido inválidos.")
    nada = {"feito": "nada", "bling_id": bling_id, "numero": numero}
    livro = _livro(db, bling_id)
    if not livro or livro["estado"] != "baixada":
        return nada
    itens = p.get("itens") or []
    ficam = planejar_acerto(db, livro, itens, bling_id)
    if ficam is None:
        return nada
    guardadas = {sku: Decimal(q) for sku, q in json.loads(livro["pecas"]).items()}
    mudam = {
        sku: ficam.get(sku, Decimal(0)) - guardadas.get(sku, Decimal(0))
        for sku in set(ficam) | set(guardadas)
    }
    agora = erp.now()
    momento = _iso(min(quando, _instante(agora)))
    texto = str(p.get("texto") or "")[:200]
    db.execute(LINKS)
    # O que volta primeiro: a troca que devolve e tira a mesma peça não pede saldo.
    for peca in sorted(mudam, key=lambda x: (mudam[x] > 0, x)):
        quantidade = mudam[peca]
        if not quantidade:
            continue
        sku, depot = armazem.onde(db, peca)
        erp.move(
            db,
            key,
            sku,
            depot,
            -quantidade,
            Decimal(0),
            MOTIVO_ACERTO.format(numero=numero),
            livre_negativo=True,
        )
        movimento = db.execute(
            "SELECT max(id) FROM movements WHERE operation_key=? AND sku=? AND depot=?",
            (key, sku, depot),
        ).fetchone()[0]
        db.execute(
            "INSERT INTO movement_orders(movement_id,number,quantity,source,shipped_at,note,who) "
            "VALUES (?,?,?,?,?,?,?)",
            (movimento, numero, str(abs(quantidade)), VENDA if quantidade > 0 else ESTORNO,
             momento, texto, QUEM),
        )  # fmt: skip
    db.execute("UPDATE movements SET created_at=? WHERE operation_key=?", (momento, key))
    db.execute(
        "UPDATE baixa_pedidos SET pecas=?,itens=?,gravado_em=? WHERE bling_id=?",
        (dumps({sku: str(q) for sku, q in ficam.items()}), dumps(itens), agora, bling_id),
    )
    return {
        "feito": "acerto",
        "bling_id": bling_id,
        "numero": numero,
        "voltam": {sku: str(-q) for sku, q in sorted(mudam.items()) if q < 0},
        "saem": {sku: str(q) for sku, q in sorted(mudam.items()) if q > 0},
    }


def _prefixo(gravacao) -> str:
    return f"baixa:{gravacao}:"


def _chave_acerto(gravacao, bling_id, alt_id, itens) -> str:
    """Uma chave por pedido, alteração e itens de chegada: a mesma leitura repetida não grava duas
    vezes, e a tentativa que falhou (nada gravado) repete na rodada seguinte."""
    from app.erp_local import reserva_pedidos

    marca = sha1(  # noqa: S324 - só a marca dos itens na chave do comando
        dumps(sorted(reserva_pedidos._chave_item(i) for i in itens or [])).encode()
    ).hexdigest()[:10]
    return f"{_prefixo(gravacao)}{int(bling_id)}:a{int(alt_id or 0)}:{marca}"


def _chave(gravacao, bling_id, hist_id) -> str:
    return f"{_prefixo(gravacao)}{int(bling_id)}:{int(hist_id)}"


def soma_da_gravacao(db, gravacao) -> dict[str, Decimal]:
    """O que a gravação tirou (negativo) ou devolveu a mais (positivo) do Físico, por código."""
    total = defaultdict(Decimal)
    for row in db.execute(
        "SELECT sku,depot,physical_delta FROM movements WHERE operation_key LIKE ?",
        (_prefixo(gravacao) + "%",),
    ):
        total[armazem.chave(row["sku"], row["depot"])] += Decimal(row["physical_delta"])
    return {sku: q for sku, q in sorted(total.items()) if q}


def _comando_desfazer(erp, db, key, p):
    m = meta(db)
    gravacao = (p or {}).get("gravacao")
    if m["estado"] != "desligada" or not gravacao or gravacao != m["gravacao"]:
        raise ERPError("baixa_desfazer", "Desligue antes de desfazer a gravação atual.", 409)
    somas = soma_da_gravacao(db, gravacao)
    for peca, quantidade in somas.items():
        sku, depot = armazem.onde(db, peca)
        erp.move(
            db,
            key,
            sku,
            depot,
            -quantidade,
            Decimal(0),
            MOTIVO_DESFAZ.format(gravacao=gravacao),
            livre_negativo=True,
        )
    db.execute(LINKS)
    db.execute(
        "DELETE FROM movement_orders WHERE who=? AND movement_id IN "
        "(SELECT id FROM movements WHERE operation_key LIKE ?)",
        (QUEM, _prefixo(gravacao) + "%"),
    )
    pedidos = db.execute("SELECT count(*) FROM baixa_pedidos").fetchone()[0]
    db.execute("DELETE FROM baixa_pedidos")
    db.execute("DELETE FROM baixa_pedidos_pendentes")
    db.execute(
        "UPDATE baixa_pedidos_meta SET gravacao=NULL,desde=NULL,inicio=0,cursor=0,mudou_em=?,"
        "mudou_por=?,ultima_rodada=NULL,ultima_rodada_em=NULL WHERE id=1",
        (erp.now(), str((p or {}).get("quem") or ATOR)[:80]),
    )
    return {
        "gravacao": gravacao,
        "pedidos": pedidos,
        "codigos": len(somas),
        "devolvido": str(sum((-q for q in somas.values()), Decimal(0))),
    }


# ---------------------------------------------------------------------------- a leitura

_EFEITO = (
    "((x.acoes_previstas->>'lancar_estoque')='true'"
    " OR (x.acoes_previstas->>'estornar_estoque')='true')"
)


def _momento_sql(desde) -> str:
    momento = _instante(desde)
    if momento is None:
        raise ERPError(
            "baixa_desde", "Informe desde quando as trocas contam (data e hora com fuso)."
        )
    return f"'{_iso(momento)}'::timestamptz"


def sql_inicio(schema, desde) -> str:
    """A última linha do histórico antes do corte: dali para trás nada é lançado pelo motor."""
    s = _ident(schema)
    return (
        f"{MARCA} inicio */ SELECT json_build_object('agora', statement_timestamp(),"
        f"'inicio', (SELECT coalesce(max(id),0) FROM {s}.pedido_situacao_historico"
        f" WHERE quando < {_momento_sql(desde)}),"
        f"'maior_id', (SELECT coalesce(max(id),0) FROM {s}.pedido_situacao_historico))"
    )


def sql_rodada(schema, cursor, inicio, desde, pendentes=()) -> str:
    """A leitura de uma rodada, numa consulta (um retrato): o lote do histórico depois do `cursor`
    (até 5000 linhas), dele só as trocas com Lançar ou Estornar estoque na cópia das caixinhas,
    mais as dos pedidos segurados a partir da linha em que pararam; os pedidos dessas trocas (itens
    pelas colunas de item, a última troca com efeito antes do corte e a situação em que entraram
    no histórico); e os pedidos que saíram depois do corte sem troca que lance estoque
    (`sem_registro`, só para avisar: os que o DaVinci viu ir para Em andamento e os criados já num
    destino de Lançar estoque). Só números nossos no texto."""
    from app.erp_local import reserva_pedidos

    s = _ident(schema)
    cursor, inicio = int(cursor), int(inicio)
    pares = sorted({(int(b), int(h)) for b, h in pendentes or ()})
    valores = ",".join(f"({b},{h})" for b, h in pares) or "(NULL::bigint,NULL::bigint)"
    efeito_y = _EFEITO.replace("x.", "y.")
    # Os avisos olham só os últimos SEM_REGISTRO_DIAS dias (e nunca antes do corte).
    recente = f"greatest({_momento_sql(desde)}, now() - interval '{SEM_REGISTRO_DIAS} days')"
    return (
        f"{MARCA} rodada cursor={cursor} inicio={inicio}"
        f" pend={';'.join(f'{b}:{h}' for b, h in pares)} */"
        f" WITH lote AS (SELECT x.id FROM {s}.pedido_situacao_historico x WHERE x.id > {cursor}"
        f" ORDER BY x.id LIMIT {LIMITE_LEITURA}),"
        f" pend(bling_id, desde) AS (VALUES {valores}),"
        " h AS (SELECT x.id,x.bling_id,x.numero,x.de_id,x.para_id,x.quando,"
        " (x.acoes_previstas->>'lancar_estoque')='true' AS lancar,"
        " (x.acoes_previstas->>'estornar_estoque')='true' AS estornar"
        f" FROM {s}.pedido_situacao_historico x WHERE {_EFEITO}"
        " AND (x.id IN (SELECT id FROM lote) OR EXISTS (SELECT 1 FROM pend p"
        f" WHERE p.bling_id=x.bling_id AND x.id >= p.desde AND x.id <= {cursor})))"
        " SELECT json_build_object("
        "'agora', statement_timestamp(),"
        f"'maior_id', (SELECT coalesce(max(id),0) FROM {s}.pedido_situacao_historico),"
        f"'ate', (SELECT coalesce(max(id),{cursor}) FROM lote),"
        "'lidas', (SELECT count(*) FROM lote),"
        "'historico', (SELECT coalesce(json_agg(h ORDER BY id),'[]') FROM h),"
        f"'nomes', (SELECT json_object_agg(id,nome) FROM {s}.situacao_bling),"
        "'pedidos', (SELECT coalesce(json_agg(p),'[]') FROM ("
        "SELECT o.bling_id, min(o.numero) numero, min(o.situacao) situacao,"
        " json_agg("
        f"{reserva_pedidos.ITEM_SQL}"
        " ORDER BY o.item_index) FILTER (WHERE o.item_codigo IS NOT NULL) itens,"
        " (SELECT (y.acoes_previstas->>'lancar_estoque')='true'"
        f" FROM {s}.pedido_situacao_historico y WHERE y.bling_id=o.bling_id AND y.id <= {inicio}"
        f" AND {efeito_y} ORDER BY y.quando DESC,y.id DESC LIMIT 1) antes_efeito,"
        f" (SELECT y.de_id FROM {s}.pedido_situacao_historico y WHERE y.bling_id=o.bling_id"
        " ORDER BY y.quando,y.id LIMIT 1) primeiro_de"
        f" FROM {s}.bling_orders o{reserva_pedidos.flex_sql(s)}"
        " WHERE o.bling_id IN (SELECT bling_id FROM h)"
        " GROUP BY o.bling_id) p),"
        "'sem_registro', (SELECT coalesce(json_agg(t),'[]') FROM ("
        "SELECT min(c.numero) numero, min(c.quando) quando FROM ("
        "SELECT e.bling_id, e.numero::text numero, e.occurred_at quando"
        f" FROM {s}.bling_envio_evento e WHERE e.occurred_at >= {recente}"
        " UNION ALL SELECT o.bling_id, o.numero::text, o.created_at"
        f" FROM {s}.bling_orders o WHERE o.created_at >= {recente}"
        " AND o.situacao::text IN (SELECT t.destino_situacao_id::text"
        f" FROM {s}.pedido_transicoes t WHERE t.lancar_estoque)) c"
        f" WHERE NOT EXISTS (SELECT 1 FROM {s}.pedido_situacao_historico y"
        f" WHERE y.bling_id=c.bling_id AND y.id > {inicio}"
        " AND (y.acoes_previstas->>'lancar_estoque')='true')"
        f" GROUP BY c.bling_id ORDER BY 2 LIMIT {LISTA_MAXIMA}) t))"
    )


def sql_alterados(schema, desde) -> str:
    """Os pedidos com alteração de produto (Alterar, Incluir ou Tirar: `pedido_alteracoes`) gravada
    depois do corte e depois do último Lançar estoque deles, com os itens de agora, a última
    alteração e a hora dela. É pouco pedido: a alteração feita antes da saída não entra (a baixa
    já sai com os itens de agora)."""
    from app.erp_local import reserva_pedidos

    s = _ident(schema)
    tipos = ",".join(f"'{t}'" for t in TIPOS_DE_PRODUTO)
    return (
        f"{MARCA} alterados */ SELECT json_build_object("
        "'alterados', (SELECT coalesce(json_agg(t),'[]') FROM ("
        "SELECT o.bling_id, min(o.numero) numero, min(o.situacao) situacao,"
        " json_agg("
        f"{reserva_pedidos.ITEM_SQL}"
        " ORDER BY o.item_index) FILTER (WHERE o.item_codigo IS NOT NULL) itens,"
        " min(a.alt_id) alt_id, min(a.quando) quando"
        " FROM (SELECT x.bling_id, max(x.id) alt_id, max(x.quando) quando"
        f" FROM {s}.pedido_alteracoes x WHERE x.tipo IN ({tipos}) AND x.bling_id IS NOT NULL"
        f" AND x.quando >= {_momento_sql(desde)}"
        f" AND x.quando > (SELECT max(y.quando) FROM {s}.pedido_situacao_historico y"
        " WHERE y.bling_id=x.bling_id AND (y.acoes_previstas->>'lancar_estoque')='true')"
        " GROUP BY x.bling_id) a"
        f" JOIN {s}.bling_orders o ON o.bling_id=a.bling_id{reserva_pedidos.flex_sql(s)}"
        f" GROUP BY o.bling_id ORDER BY 6 LIMIT {LIMITE_ALTERADOS}) t))"
    )


def _ler(reader, sql) -> dict:
    dados = reader(sql)
    if not isinstance(dados, dict):
        raise ERPError("baixa_leitura", "A leitura do DaVinci não veio como esperado.", 502)
    return dados


# ---------------------------------------------------------------------------- o motor


def _seta(linha, nomes) -> str:
    def nome(sit):
        return (nomes or {}).get(str(sit)) or str(sit)

    return f"{nome(linha.get('de_id'))} → {nome(linha.get('para_id'))}"


def _lanca(linha) -> bool:
    return bool(linha.get("lancar"))


def _anulam(linha, proxima) -> bool:
    """Lançar e, logo depois (até ANULA), Estornar: juntas não mexem no estoque."""
    if proxima is None or not _lanca(linha) or _lanca(proxima):
        return False
    antes, depois = _instante(linha.get("quando")), _instante(proxima.get("quando"))
    return antes is not None and depois is not None and timedelta(0) <= depois - antes <= ANULA


def _percorrer(leitura, pendentes, alvo) -> Counter:
    """As trocas com efeito, pedido a pedido, cada um na ordem das suas linhas. A troca que falha
    (ERPError) segura o pedido ali: as seguintes dele esperam, os outros seguem. Um Lançar com o
    Estornar logo atrás, num pedido que não estava baixado, não lança nada (`anuladas`).
    `pendentes` é {bling_id: linha em que parou}; `alvo` grava de verdade (_Real) ou faz a conta
    (_Virtual)."""
    pedidos = {int(p["bling_id"]): p for p in leitura.get("pedidos") or []}
    nomes = leitura.get("nomes") or {}
    por_pedido = defaultdict(list)
    for linha in sorted(leitura.get("historico") or [], key=lambda x: int(x["id"])):
        por_pedido[int(linha["bling_id"])].append(linha)
    conta = Counter()
    for bling_id, todas in por_pedido.items():
        pedido, parou = pedidos.get(bling_id), False
        linhas = [x for x in todas if not alvo.feito(bling_id, int(x["id"]))]
        baixado = alvo.baixado(bling_id, pedido) if linhas and pedido is not None else False
        posicao = 0
        while posicao < len(linhas):
            linha = linhas[posicao]
            proxima = linhas[posicao + 1] if posicao + 1 < len(linhas) else None
            hist_id = int(linha["id"])
            numero = str((pedido or {}).get("numero") or linha.get("numero") or bling_id)
            if pedido is not None and not baixado and _anulam(linha, proxima):
                conta["anuladas"] += 1
                posicao += 2
                continue
            acao = "baixa" if _lanca(linha) else "volta"
            try:
                if pedido is None:
                    raise ERPError("baixa_pedido", "Pedido não encontrado no DaVinci.", 409)
                feito = alvo.aplicar(pedido, linha, acao, numero, _seta(linha, nomes))
            except ERPError as erro:
                alvo.segurar(bling_id, numero, hist_id, erro)
                conta["segurados"] += 1
                parou = True
                break
            conta[feito] += 1
            if feito != "nada":
                baixado = feito == "baixa"
            posicao += 1
        if not parou and bling_id in pendentes:
            alvo.soltar(bling_id)
            conta["soltos"] += 1
    return conta


class _Real:
    """Grava: um comando por troca (lançamento, vínculo e livro na mesma transação)."""

    def __init__(self, erp, gravacao):
        self.erp, self.gravacao = erp, gravacao

    def feito(self, bling_id, hist_id) -> bool:
        with self.erp.connection() as db:
            return bool(
                db.execute(
                    "SELECT 1 FROM events WHERE operation_key=?",
                    (_chave(self.gravacao, bling_id, hist_id),),
                ).fetchone()
            )

    def baixado(self, bling_id, pedido) -> bool:
        with self.erp.connection() as db:
            livro = _livro(db, bling_id)
        return livro["estado"] == "baixada" if livro else antes_do_corte(pedido)

    def aplicar(self, pedido, linha, acao, numero, texto) -> str:
        bling_id, hist_id = int(pedido["bling_id"]), int(linha["id"])
        resultado = self.erp.command(
            _chave(self.gravacao, bling_id, hist_id),
            "stock.baixa.pedido",
            {
                "gravacao": self.gravacao,
                "bling_id": bling_id,
                "numero": numero,
                "acao": acao,
                "hist_id": hist_id,
                "quando": str(linha.get("quando") or ""),
                "texto": texto,
                "itens": pedido.get("itens") or [],
                "antes": antes_do_corte(pedido),
            },
            ATOR,
        )
        return resultado["feito"]

    def segurar(self, bling_id, numero, hist_id, erro) -> None:
        agora = self.erp.now()
        with self.erp.connection() as db:
            db.execute(
                "INSERT INTO baixa_pedidos_pendentes(bling_id,numero,hist_id,erro,mensagem,"
                "desde,ultima_em) VALUES (?,?,?,?,?,?,?) ON CONFLICT(bling_id) DO UPDATE SET "
                "numero=excluded.numero,hist_id=excluded.hist_id,erro=excluded.erro,"
                "mensagem=excluded.mensagem,tentativas=tentativas+1,ultima_em=excluded.ultima_em",
                (bling_id, numero, hist_id, erro.code, erro.message[:400], agora, agora),
            )

    def soltar(self, bling_id) -> None:
        with self.erp.connection() as db:
            db.execute("DELETE FROM baixa_pedidos_pendentes WHERE bling_id=?", (bling_id,))


def _acertar(erp, gravacao, alterados) -> tuple[int, list[str]]:
    """Os pedidos baixados cujo produto mudou depois da saída (`sql_alterados`): um comando por
    pedido. O que não coube (sem saldo, código que o Estoque não tem) não grava nada e volta na
    rodada seguinte; pedido segurado na fila das trocas espera a vez dele. Devolve (acertados,
    ["número: porquê", …] dos que não couberam)."""
    feitos, presos = 0, []
    for pedido in alterados or []:
        try:
            bling_id = int(pedido["bling_id"])
        except (KeyError, TypeError, ValueError):
            continue
        itens = pedido.get("itens") or []
        numero = str(pedido.get("numero") or bling_id)
        with erp.connection() as db:
            livro = _livro(db, bling_id)
            na_fila = db.execute(
                "SELECT 1 FROM baixa_pedidos_pendentes WHERE bling_id=?", (bling_id,)
            ).fetchone()
        if na_fila or not livro or livro["estado"] != "baixada":
            continue
        if _itens_iguais(itens, json.loads(livro["itens"] or "[]")):
            continue
        try:
            resultado = erp.command(
                _chave_acerto(gravacao, bling_id, pedido.get("alt_id"), itens),
                "stock.baixa.acerto",
                {
                    "gravacao": gravacao,
                    "bling_id": bling_id,
                    "numero": numero,
                    "alt_id": pedido.get("alt_id"),
                    "quando": str(pedido.get("quando") or ""),
                    "texto": "produto alterado no pedido",
                    "itens": itens,
                },
                ATOR,
            )
        except ERPError as erro:
            presos.append(f"{numero}: {erro.message[:120]}")
            continue
        feitos += resultado.get("feito") == "acerto"
    return feitos, presos


def rodada(erp, reader, *, schema=None) -> dict:
    """Uma rodada do motor. Desligada, ou com a ponte do Estoque ligada, não lê nem grava nada.
    Uma falha fora da regra (base ocupada, leitura que não veio) sobe: a rodada seguinte recomeça
    do mesmo cursor e o que já foi gravado não é gravado de novo (a chave do comando é a linha)."""
    from app.erp_local import estoque_proprio

    with erp.connection() as db:
        m = meta(db)
        pendentes = {
            row["bling_id"]: row["hist_id"]
            for row in db.execute("SELECT bling_id,hist_id FROM baixa_pedidos_pendentes")
        }
    if m["estado"] != "ligada":
        return {"estado": m["estado"]}
    if not estoque_proprio.cut():
        return {"estado": "ligada", "parada": PONTE_LIGADA}
    leitura = _ler(
        reader,
        sql_rodada(schema or _schema(), m["cursor"], m["inicio"], m["desde"], pendentes.items()),
    )
    conta = _percorrer(leitura, pendentes, _Real(erp, m["gravacao"]))
    # 11/12/2026: o produto alterado depois da saída. Leitura à parte: se ela falhar, as trocas
    # da rodada já foram feitas e o acerto fica para a seguinte.
    acertos, acertos_presos, acertos_erro = 0, [], None
    try:
        alterados = _ler(reader, sql_alterados(schema or _schema(), m["desde"])).get("alterados")
        acertos, acertos_presos = _acertar(erp, m["gravacao"], alterados)
    except Exception as erro:  # noqa: BLE001 - o acerto não pode parar a rodada das trocas
        acertos_erro = type(erro).__name__
    with erp.connection() as db:
        segurados = db.execute("SELECT count(*) FROM baixa_pedidos_pendentes").fetchone()[0]
        resumo = {
            "estado": "ligada",
            "lidas": int(leitura.get("lidas") or 0),
            "baixas": conta["baixa"],
            "voltas": conta["volta"],
            "sem_efeito": conta["nada"],
            "anuladas": conta["anuladas"],
            "segurados": segurados,
            "soltos": conta["soltos"],
            "cursor": max(int(m["cursor"]), int(leitura.get("ate") or 0)),
            "maior_id": int(leitura.get("maior_id") or 0),
            "sem_registro": len(leitura.get("sem_registro") or []),
            "sem_registro_pedidos": [
                str(x.get("numero")) for x in (leitura.get("sem_registro") or [])[:20]
            ],
            "acertos": acertos,
            "acertos_segurados": acertos_presos[:20],
        }
        if acertos_erro:
            resumo["acertos_erro"] = acertos_erro
        db.execute(
            "UPDATE baixa_pedidos_meta SET cursor=max(cursor,?),ultima_rodada_em=?,"
            "ultima_rodada=? WHERE id=1 AND gravacao=?",
            (resumo["cursor"], erp.now(), dumps(resumo), m["gravacao"]),
        )
    return resumo


# ---------------------------------------------------------------------------- a simulação


class _Virtual:
    """Faz a conta sem gravar: o livro e os saldos ficam na memória, a base só é lida."""

    def __init__(self, db):
        self.db = db
        self.livro, self.saldos, self.feitos = {}, {}, set()
        self.pendentes, self.lancamentos, self.motivos = {}, [], {}

    def _saldo(self, sku) -> Decimal:
        if sku not in self.saldos:
            row = self.db.execute(
                "SELECT physical FROM balances WHERE sku=? AND depot=?",
                armazem.onde(self.db, sku),
            ).fetchone()
            self.saldos[sku] = Decimal(row[0]) if row else Decimal(0)
        return self.saldos[sku]

    def feito(self, bling_id, hist_id) -> bool:
        return (bling_id, hist_id) in self.feitos

    def baixado(self, bling_id, pedido) -> bool:
        livro = self.livro.get(bling_id)
        return livro["estado"] == "baixada" if livro else antes_do_corte(pedido)

    def aplicar(self, pedido, linha, acao, numero, texto) -> str:
        bling_id, hist_id = int(pedido["bling_id"]), int(linha["id"])
        feito, pecas = planejar(
            self.db,
            self.livro.get(bling_id),
            antes_do_corte(pedido),
            acao,
            pedido.get("itens"),
            bling_id,
        )
        if feito != "nada":
            sinal = -1 if feito == "baixa" else 1
            novos = {}
            for sku, quantidade in pecas.items():
                fisico, muda = self._saldo(sku), sinal * quantidade
                if fisico + muda < min(Decimal(0), fisico):
                    raise ERPError(
                        "insufficient_stock",
                        f"Saldo insuficiente para {sku}: tem {_inteiro(fisico)},"
                        f" o pedido leva {_inteiro(-muda)}.",
                        409,
                    )
                novos[sku] = fisico + muda
            self.saldos.update(novos)
            self.livro[bling_id] = {
                "estado": "baixada" if feito == "baixa" else "voltou",
                "pecas": dumps({sku: str(q) for sku, q in pecas.items()}),
            }
            self.lancamentos.append(
                {
                    "numero": numero,
                    "hist_id": hist_id,
                    "quando": str(linha.get("quando") or ""),
                    "feito": feito,
                    "troca": texto,
                    "pecas": {sku: str(q) for sku, q in pecas.items()},
                }
            )
        self.feitos.add((bling_id, hist_id))
        return feito

    def segurar(self, bling_id, numero, hist_id, erro) -> None:
        self.pendentes[bling_id] = hist_id
        self.motivos[bling_id] = {
            "numero": numero,
            "hist_id": hist_id,
            "erro": erro.code,
            "mensagem": erro.message[:400],
        }

    def soltar(self, bling_id) -> None:
        self.pendentes.pop(bling_id, None)
        self.motivos.pop(bling_id, None)


def _dia(quando) -> str:
    momento = _instante(quando)
    return momento.astimezone(BRASILIA).date().isoformat() if momento else "?"


def _tag(sku, tags) -> str:
    """A Tag de envio do código (a mais longa de Cadastros › Tag de envio com que ele termina)."""
    codigo, depot = armazem.de_chave(sku)
    if armazem.e_armazem(depot):  # a peça já diz o armazém (base sem o armazém no código)
        return depot
    codigo = codigo.lower()
    achadas = [t for t in tags if t and codigo.endswith(str(t).lower())]
    return max(achadas, key=len) if achadas else "(sem tag de envio)"


def _inteiro(valor: Decimal) -> str:
    return format(valor.normalize(), "f")


def resumo_da_simulacao(alvo: _Virtual, leitura, desde, inicio, lidas, conta) -> dict:
    """O que a ligação lançaria: por dia (Brasília), por Tag de envio e por código, com o que saiu
    e o que entrou (estorno, ou item negativo de troca), os segurados e os lançamentos um a um."""
    from app.erp_local import tags_envio

    tags = tags_envio.lidas(alvo.db)
    por_dia = defaultdict(Counter)
    por_tag = defaultdict(Counter)
    por_sku = defaultdict(lambda: defaultdict(Decimal))
    pedidos = {"baixa": set(), "volta": set()}
    total = defaultdict(Decimal)
    for lanc in alvo.lancamentos:
        feito = lanc["feito"]
        pedidos[feito].add(lanc["numero"])
        dia = por_dia[_dia(lanc["quando"])]
        dia["pedidos_" + feito] += 1
        for sku, bruto in lanc["pecas"].items():
            muda = Decimal(bruto) * (-1 if feito == "baixa" else 1)
            lado = "saida" if muda < 0 else "entrada"
            total[lado] += abs(muda)
            dia["unidades_" + lado] += int(abs(muda))
            por_tag[_tag(sku, tags)]["unidades_" + lado] += int(abs(muda))
            por_sku[sku][lado] += abs(muda)
    zerados = sorted(
        sku for sku, saldo in alvo.saldos.items() if saldo == 0 and por_sku[sku]["saida"]
    )
    return {
        "desde": _iso(_instante(desde)),
        "inicio": inicio,
        "ate": int(leitura.get("ate") or 0),
        "maior_id": int(leitura.get("maior_id") or 0),
        "linhas_lidas": lidas,
        "baixas": conta["baixa"],
        "voltas": conta["volta"],
        "sem_efeito": conta["nada"],
        "anuladas": conta["anuladas"],
        "pedidos_baixados": len(pedidos["baixa"]),
        "pedidos_estornados": len(pedidos["volta"]),
        "unidades_que_saem": _inteiro(total["saida"]),
        "unidades_que_entram": _inteiro(total["entrada"]),
        "por_dia": {dia: dict(c) for dia, c in sorted(por_dia.items())},
        "por_tag": {tag: dict(c) for tag, c in sorted(por_tag.items())},
        "codigos": len(por_sku),
        "codigos_que_zeram": zerados[:LISTA_MAXIMA],
        "segurados": sorted(alvo.motivos.values(), key=lambda x: x["hist_id"]),
        "sem_registro": leitura.get("sem_registro") or [],
        "por_codigo": {
            sku: {
                "saida": _inteiro(v["saida"]),
                "entrada": _inteiro(v["entrada"]),
                "fisico_depois": _inteiro(alvo.saldos[sku]),
            }
            for sku, v in sorted(por_sku.items())
        },
        "lancamentos": alvo.lancamentos,
    }


def simular(database, reader, desde, *, schema=None) -> dict:
    """O que ligar com `desde` faria até agora, sem gravar: a base é aberta só para leitura e o
    livro começa vazio (é a simulação da ligação, não da rodada seguinte de quem já está ligado)."""
    schema = schema or _schema()
    db = sqlite3.connect(f"file:{Path(database)}?mode=ro", uri=True, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        inicio = int(_ler(reader, sql_inicio(schema, desde)).get("inicio") or 0)
        alvo, cursor, lidas, leitura, conta = _Virtual(db), inicio, 0, {}, Counter()
        for _volta in range(1000):
            leitura = _ler(
                reader, sql_rodada(schema, cursor, inicio, desde, alvo.pendentes.items())
            )
            conta += _percorrer(leitura, dict(alvo.pendentes), alvo)
            lidas += int(leitura.get("lidas") or 0)
            ate = int(leitura.get("ate") or 0)
            if ate <= cursor:
                break
            cursor = ate
        return resumo_da_simulacao(alvo, leitura, desde, inicio, lidas, conta)
    finally:
        db.close()


# ---------------------------------------------------------------------------- a chave


def ligar(erp, reader, quem, *, desde=None, schema=None) -> dict:
    """Liga a chave. A 1ª vez pede `desde` (o corte: as trocas dali em diante são lançadas, a
    começar pelas que ficaram para trás); depois de desligar, sem `desde`, retoma do cursor."""
    from app.erp_local import estoque_proprio

    if not estoque_proprio.cut():
        raise ERPError("baixa_ponte", PONTE_LIGADA.capitalize() + ".", 409)
    quem = str(quem or "").strip()[:80]
    if not quem:
        raise ERPError("baixa_quem", "Informe quem está ligando.")
    with erp.connection() as db:
        m = meta(db)
    if m["estado"] == "ligada":
        raise ERPError("baixa_ligada", "O Físico pelos pedidos já está ligado.", 409)
    if m["gravacao"]:
        if desde is not None:
            raise ERPError(
                "baixa_gravacao",
                "Já existe uma gravação: retome sem --desde ou desfaça antes.",
                409,
            )
        with erp.connection() as db:
            db.execute(
                "UPDATE baixa_pedidos_meta SET estado='ligada',mudou_em=?,mudou_por=? WHERE id=1",
                (erp.now(), quem),
            )
            return meta(db)
    momento = _instante(desde)
    if momento is None or momento > datetime.now(UTC):
        raise ERPError(
            "baixa_desde", "Informe desde quando as trocas contam (data e hora com fuso)."
        )
    inicio = int(_ler(reader, sql_inicio(schema or _schema(), momento)).get("inicio") or 0)
    with erp.connection() as db:
        db.execute(
            "UPDATE baixa_pedidos_meta SET estado='ligada',gravacao=?,desde=?,inicio=?,cursor=?,"
            "mudou_em=?,mudou_por=?,ultima_rodada=NULL,ultima_rodada_em=NULL "
            "WHERE id=1 AND estado='desligada' AND gravacao IS NULL",
            (nova_gravacao(), _iso(momento), inicio, inicio, erp.now(), quem),
        )
        return meta(db)


def desligar(erp, quem) -> dict:
    """Desliga a chave: o motor para de lançar; o livro, o cursor e o que foi lançado ficam."""
    with erp.connection() as db:
        db.execute(
            "UPDATE baixa_pedidos_meta SET estado='desligada',mudou_em=?,mudou_por=? WHERE id=1",
            (erp.now(), str(quem or ATOR).strip()[:80]),
        )
        return meta(db)


def desfazer(erp, quem, *, gravar=False) -> dict:
    """Devolve ao Físico tudo o que a gravação atual tirou (e tira o que devolveu), apaga o livro
    e os vínculos dela e zera a chave. Sem `gravar`, só mostra o plano. Pede a chave desligada."""
    with erp.connection() as db:
        m = meta(db)
        if not m["gravacao"]:
            raise ERPError("baixa_desfazer", "Não há gravação para desfazer.", 409)
        somas = soma_da_gravacao(db, m["gravacao"])
        pedidos = db.execute("SELECT count(*) FROM baixa_pedidos").fetchone()[0]
    plano = {
        "gravacao": m["gravacao"],
        "estado": m["estado"],
        "pedidos": pedidos,
        "codigos": len(somas),
        "devolve": _inteiro(sum((-q for q in somas.values() if q < 0), Decimal(0))),
        "tira": _inteiro(sum((q for q in somas.values() if q > 0), Decimal(0))),
        "gravado": False,
    }
    if not gravar:
        return plano
    if m["estado"] != "desligada":
        raise ERPError("baixa_desfazer", "Desligue antes de desfazer.", 409)
    erp.command(
        f"baixa-desfazer:{m['gravacao']}",
        "stock.baixa.desfazer",
        {"gravacao": m["gravacao"], "quem": str(quem or ATOR).strip()[:80]},
        ATOR,
    )
    return {**plano, "gravado": True}


def situacao(erp) -> dict:
    """A chave, a última rodada e os pedidos segurados, para quem confere."""
    with erp.connection() as db:
        m = meta(db)
        ultima = json.loads(m.pop("ultima_rodada") or "null")
        return {
            **m,
            "ultima_rodada": ultima,
            "pedidos_no_livro": {
                row[0]: row[1]
                for row in db.execute("SELECT estado,count(*) FROM baixa_pedidos GROUP BY 1")
            },
            "segurados": [
                dict(row)
                for row in db.execute(
                    "SELECT numero,hist_id,erro,mensagem,tentativas,desde,ultima_em "
                    "FROM baixa_pedidos_pendentes ORDER BY hist_id LIMIT ?",
                    (LISTA_MAXIMA,),
                )
            ],
        }


# ---------------------------------------------------------------------------- linha de comando


def _argumentos(argv=None):
    parser = argparse.ArgumentParser(description="Físico pelos pedidos: simular, ligar, desfazer")
    parser.add_argument("--database", required=True, type=Path)
    modo = parser.add_mutually_exclusive_group(required=True)
    modo.add_argument("--simular", action="store_true", help="faz a conta sem gravar nada")
    modo.add_argument("--estado", action="store_true", help="a chave, a última rodada, segurados")
    modo.add_argument("--ligar", action="store_true")
    modo.add_argument("--desligar", action="store_true")
    modo.add_argument("--desfazer", action="store_true", help="sem --gravar, só mostra o plano")
    parser.add_argument("--desde", help="o corte, com fuso (2026-12-03T13:26:23Z)")
    parser.add_argument("--quem", default="")
    parser.add_argument("--gravar", action="store_true")
    parser.add_argument("--saida", type=Path, help="arquivo JSON com o resultado inteiro")
    return parser.parse_args(argv)


def main(argv=None, reader=None) -> int:
    args = _argumentos(argv)
    if reader is None:
        from app.erp_local.bling_mirror import read_local as reader
    try:
        if args.simular:
            if not args.desde:
                raise ERPError("baixa_desde", "Informe --desde.")
            resultado = simular(args.database, reader, args.desde)
        else:
            from app.erp_local.core import LocalERP

            erp = LocalERP(args.database)
            if args.estado:
                resultado = situacao(erp)
            elif args.ligar:
                resultado = ligar(erp, reader, args.quem, desde=args.desde)
            elif args.desligar:
                resultado = desligar(erp, args.quem)
            else:
                resultado = desfazer(erp, args.quem, gravar=args.gravar)
    except ERPError as erro:
        print(f"recusado ({erro.code}): {erro.message}", file=sys.stderr)  # noqa: T201
        return 2
    if args.saida:
        args.saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1))
    curto = {k: v for k, v in resultado.items() if k not in ("lancamentos", "por_codigo")}
    print(json.dumps(curto, ensure_ascii=False, indent=1))  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
