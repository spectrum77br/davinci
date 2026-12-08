"""Soltar à mão a reserva de pedidos que não seguram mais estoque na origem (07/12/2026, Marco:
"corrige as reservas").

O motor da reserva (reserva_pedidos.py) segue o espelho de pedidos do DaVinci. Quando o espelho
fica parado numa situação viva (Em aberto, Em digitação) de um pedido que no Bling foi cancelado ou
excluído, a reserva daqui fica presa e o Disponível sai abaixo do Bling. Na conferência de
07/12/2026 eram 15 pedidos (8 de set–out/2025 que não existem mais no Bling e 7 de maio/2026
cancelados lá) segurando 31 peças.

`soltar` tira a reserva viva dos pedidos informados, um por um, pelo mesmo comando do motor
(stock.reserva.pedido, ação "sai"), com a trava da rodada tomada. O livro guarda o motivo e quem
soltou (`saiu_troca`) e a situação conhecida do pedido fica como está: enquanto o espelho do
DaVinci não mudar, a conferência do motor não mexe nele; se o pedido voltar a ter troca no
histórico, o motor segue a troca. O Histórico do produto mostra "Reserva pedido N saiu: motivo".

Não confere a origem: quem chama confere antes (o pedido não existe mais no Bling, ou está
cancelado lá). Sem --gravar só mostra o que sairia. Nada é escrito no Bling nem no DaVinci.

    python -m app.erp_local.reserva_pedidos_soltar --database BANCO --pedidos 214902,215327 \\
        --motivo "não existe mais no Bling (conferido em 07/12/2026)" --quem NOME [--gravar]

07/12/2026 (M-592): com --nao-existe (sem --motivo) o script CONFERE no Bling, pela mesma leitura
do motor (reserva_pedidos.ler_no_bling: só GET, com a contraprova de um pedido que o Bling tem), e
só solta o pedido que deu 404. A linha do Histórico do produto é a da regra automática ("Reserva
solta: pedido N não existe mais"). 200 (o Bling tem o pedido), rede, 401, 429 ou 5xx: não solta e
diz o porquê. A leitura do Bling só roda no contêiner do erp_worker (ERP_READ_TRANSPORT=local,
onde o motor roda); `--pedidos` leva o NÚMERO do pedido (o 216692 é o número; o bling_id dele é
23848208371):

    docker exec -i davinci-erp_worker-1 uv run python -m app.erp_local.reserva_pedidos_soltar \\
        --database /var/lib/davinci-erp/erp.sqlite3 --pedidos 216692 --nao-existe --quem NOME \\
        [--gravar]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from app.erp_local import reserva_pedidos as rp
from app.erp_local.core import ERPError, LocalERP

ORIGEM = "conferencia"
LIMITE = 200


def _numeros(pedidos) -> list[str]:
    if isinstance(pedidos, str):
        pedidos = pedidos.replace(";", ",").split(",")
    out = []
    for p in pedidos or []:
        numero = str(p).strip()
        if numero and numero not in out:
            out.append(numero)
    if not out or len(out) > LIMITE:
        raise ERPError("reserva_soltar_pedidos", f"Informe de 1 a {LIMITE} pedidos.")
    return out


def _texto(valor, nome, limite) -> str:
    valor = " ".join(str(valor or "").split())
    if not valor or len(valor) > limite:
        raise ERPError("reserva_soltar_campos", f"Informe {nome} (até {limite} letras).")
    return valor


def plano(db, pedidos) -> list[dict]:
    """O que cada pedido informado tem no livro: as peças vivas de quem solta e o porquê de quem
    não solta (sem livro, sem reserva viva, ou número repetido no livro)."""
    out = []
    for numero in _numeros(pedidos):
        linhas = [
            dict(r)
            for r in db.execute(
                "SELECT bling_id,estado,situacao,versao FROM reserva_pedidos WHERE numero=?",
                (numero,),
            )
        ]
        item = {"numero": numero, "solta": False, "pecas": {}}
        if not linhas:
            item["porque"] = "não está no livro da reserva"
        elif len(linhas) > 1:
            item["porque"] = "mais de um pedido com esse número no livro"
        else:
            linha = linhas[0]
            item.update(bling_id=linha["bling_id"], situacao=linha["situacao"])
            if linha["estado"] != "viva":
                item["porque"] = f"sem reserva viva ({linha['estado']})"
            else:
                vivas = rp._pecas_vivas(db, linha["bling_id"])
                item.update(solta=True, pecas={sku: rp._qtd(q) for sku, q in vivas.items()})
        out.append(item)
    return out


def _soma(itens) -> str:
    total = sum((Decimal(q) for i in itens if i["solta"] for q in i["pecas"].values()), Decimal(0))
    return rp._qtd(total)


def _controle(db, fora) -> int | None:
    """A contraprova da leitura no Bling: o pedido vivo mais novo do livro (bling_id maior), fora
    dos que vão ser lidos e dos pedidos próprios do ERP."""
    for row in db.execute(
        "SELECT bling_id FROM reserva_pedidos WHERE estado='viva' ORDER BY bling_id DESC LIMIT 50"
    ):
        if row[0] not in fora:
            return row[0]
    return None


def _confirmar(itens, bling, agora, proprios, controle, quem) -> dict:
    """M-592: lê no Bling os pedidos que soltariam e deixa soltando só os que deram 404, com o
    porquê da regra automática. Devolve as respostas ({bling_id: resposta}) para gravar em
    reserva_pedidos_bling."""
    alvo = {i["bling_id"]: i for i in itens if i["solta"]}
    for bid in [b for b in alvo if b in proprios]:
        alvo.pop(bid).update(
            solta=False, pecas={}, porque="pedido próprio do ERP: o Bling não o tem"
        )
    respostas = {}
    ids = sorted(alvo)
    for comeco in range(0, len(ids), rp.BLING_LOTE):
        respostas.update(rp.ler_no_bling(bling, ids[comeco : comeco + rp.BLING_LOTE], controle))
    porque = rp.PORQUE_404.format(quando=rp._hora(agora))
    for bid, item in alvo.items():
        resposta = respostas.get(bid) or "falhou: sem leitura"
        item["bling"] = resposta
        if resposta == "404":
            item["texto"] = f"não existe mais: {porque} (solta à mão por {quem})"
        elif resposta == "200":
            item.update(solta=False, pecas={}, porque="o Bling tem o pedido (200): não solta")
        else:
            item.update(solta=False, pecas={}, porque=f"sem confirmação do Bling ({resposta})")
    return respostas


def soltar(
    erp,
    pedidos,
    motivo,
    quem,
    *,
    gravar=False,
    esperar=rp.TRAVA_ESPERA,
    nao_existe=False,
    bling=None,
) -> dict:
    """Solta a reserva viva dos pedidos informados. Sem `gravar`, só o plano. Cada pedido numa
    transação própria; o que o motor recusar (chave fora de ligada, livro em outra versão) volta em
    `recusados` e os outros seguem. `nao_existe` (M-592): o motivo é o da regra automática e só
    solta o pedido que o Bling (`bling`, padrão reserva_pedidos.leitor_bling) respondeu 404."""
    quem = _texto(quem, "quem está soltando", 80)
    if nao_existe:
        texto = None
    else:
        motivo = _texto(motivo, "o motivo", 200)
        texto = f"{motivo} (solta à mão por {quem})"
    agora = datetime.now(UTC)
    respostas = {}
    with erp.connection() as db:
        db.execute("BEGIN")
        itens = plano(db, pedidos)
        m = rp.meta(db)
        if nao_existe:
            proprios = rp.pedidos_proprios(db)
            lidos = {i["bling_id"] for i in itens if i["solta"]}
            controle = _controle(db, lidos | proprios)
    if nao_existe:  # a leitura do Bling fora da transação do banco
        respostas = _confirmar(itens, bling or rp.leitor_bling, agora, proprios, controle, quem)
    resultado = {
        "gravado": False,
        "estado": m["estado"],
        "motivo": texto or rp.MOTIVO_SOLTA.format(numero="N"),
        "pedidos": itens,
        "soltam": sum(1 for i in itens if i["solta"]),
        "pecas": _soma(itens),
        "recusados": [],
    }
    if not gravar:
        return resultado
    if m["estado"] != "ligada" or not m["gravacao"]:
        raise ERPError(
            "reserva_desligada", "A reserva pelos pedidos não está ligada: nada a soltar.", 409
        )
    from app.erp_local.bling_mirror import stock_lock

    if respostas:
        numeros = {i["bling_id"]: i["numero"] for i in itens if i.get("bling_id")}
        with erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            rp.gravar_leituras(db, respostas, numeros, agora)
            db.commit()
    marca = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    with rp.trava_da_rodada(erp, esperar=esperar):
        for item in itens:
            if not item["solta"]:
                continue
            bid = item["bling_id"]
            try:
                with stock_lock(erp), erp.connection() as db:
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        livro = rp._livro(db, bid)
                        if livro is None or livro["estado"] != "viva":
                            db.rollback()
                            item.update(solta=False, porque="saiu antes de soltar", pecas={})
                            continue
                        troca = {
                            "origem": ORIGEM,
                            "hist_id": None,
                            "de": livro["situacao"],
                            "para": livro["situacao"],
                            "quando": None,
                            "texto": item.get("texto") or texto,
                            "efeito": "sai",
                        }
                        if nao_existe:
                            troca["fonte"] = rp.FONTE_AUSENTE
                        payload = rp._payload(
                            m["gravacao"], bid, livro["numero"], "sai", livro["versao"], [], troca
                        )
                        chave = rp._chave(
                            m["gravacao"], bid, livro["versao"], "sai", f"manual:{marca}"
                        )
                        feito = erp.execute_in(db, chave, "stock.reserva.pedido", payload, quem)
                        db.commit()
                    except BaseException:
                        db.rollback()
                        raise
                item["efeito"] = feito.get("efeito")
                if feito.get("faltou"):
                    item["faltou"] = feito["faltou"]
            except ERPError as erro:
                item.update(solta=False, porque=f"{erro.code}: {erro.message}", pecas={})
                resultado["recusados"].append(item["numero"])
        with erp.connection() as db:
            db.execute("BEGIN")
            resultado["invariante"] = rp.invariante(db)
    resultado.update(gravado=True, soltam=sum(1 for i in itens if i["solta"]), pecas=_soma(itens))
    return resultado


def _argumentos(argv):
    parser = argparse.ArgumentParser(
        description="Solta à mão a reserva de pedidos que não seguram mais estoque na origem."
    )
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--pedidos", required=True, help="números dos pedidos, com vírgula")
    parser.add_argument("--motivo", help="obrigatório sem --nao-existe")
    parser.add_argument("--quem", required=True)
    parser.add_argument(
        "--nao-existe",
        action="store_true",
        help="M-592: confere no Bling e só solta o pedido que deu 404",
    )
    parser.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    return parser.parse_args(argv)


def main(argv=None, *, bling=None) -> int:
    args = _argumentos(argv)
    erp = LocalERP(args.database)
    try:
        resultado = soltar(
            erp,
            args.pedidos,
            args.motivo,
            args.quem,
            gravar=args.gravar,
            nao_existe=args.nao_existe,
            bling=bling,
        )
    except ERPError as erro:
        print(f"recusado ({erro.code}): {erro.message}", file=sys.stderr)  # noqa: T201
        return 2
    print(json.dumps(resultado, ensure_ascii=False, indent=1))  # noqa: T201
    return 1 if resultado["recusados"] or resultado.get("invariante") else 0


if __name__ == "__main__":
    raise SystemExit(main())
