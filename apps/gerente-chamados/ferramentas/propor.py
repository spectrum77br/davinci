#!/usr/bin/env python3
"""Grava no DaVinci o que o gerente de chamados RESPONDERIA num chamado. Não envia nada.

    python3 ferramentas/propor.py --pedido 303842 --ficha PARE \\
        --trava "aprovação interna parada" --faria "Em 15/12 só olhar Finanças e o tíquete." \\
        --texto "Tíquete …: precisamos de um dado, o ID do ajuste…" --prova "print de Finanças" \\
        --por-onde "Central de ajuda › Registro de tíquetes › responder" \\
        --diferente "pede um dado, não um prazo" --se-nao "esperar até 22/12" --proxima 2026-12-15
    python3 ferramentas/propor.py --arquivo tmp/propostas.json    # um objeto ou uma lista deles

Campos do arquivo: `pedido_bling` (ou `chamado_id` / `chamado`), `ficha` (PARE, ESPERE, MUDE,
LIVRE), `trava`, `faria` (obrigatório), `texto`, `prova`, `por_onde`, `diferente`, `se_nao`,
`proxima_olhada` (AAAA-MM-DD).

A proposta aparece em Pós-venda › Chamados › Gerente › Casos. Uma por chamado: a nova troca a
anterior. Não é mensagem nem decisão: o chamado não muda e a loja não recebe nada. Sem nome,
CPF, endereço ou telefone de comprador no texto (o `texto` é o que iria para a plataforma).

Ficha MUDE ou PARE: o campo `diferente` é obrigatório e diz O QUE MUDA em relação ao que vinha
sendo feito no caso (parar de escrever, fechar ou trocar de canal também é mudança). "Nada a
mudar" nessas fichas é recusado: a ficha diz que o caminho antigo não serve mais.
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path

from ler_casos import _cfg, _post

CAMPOS = ("pedido_bling", "chamado_id", "chamado", "ficha", "trava", "faria", "texto", "prova",
          "por_onde", "diferente", "se_nao", "proxima_olhada")


SEM_MUDANCA = ("nada a mudar", "nada para mudar", "nada pra mudar", "nada muda", "nada mudou",
               "sem mudanca", "nenhuma mudanca", "nao muda", "igual ao que")


def _chao(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "")
    return "".join(c for c in t if not unicodedata.combining(c)).lower().strip()


def limpar(p: dict) -> dict:
    """Só os campos da rota, sem vazios. Recusa campo desconhecido, proposta sem `faria` e
    ficha MUDE ou PARE que não diz o que muda."""
    fora = sorted(set(p) - set(CAMPOS))
    if fora:
        raise ValueError(f"campo desconhecido: {', '.join(fora)}")
    limpo = {k: str(v).strip() for k, v in p.items() if v is not None and str(v).strip()}
    if not (limpo.get("pedido_bling") or limpo.get("chamado_id") or limpo.get("chamado")):
        raise ValueError("diga o pedido, o id ou o protocolo do chamado")
    if len(limpo.get("faria", "")) < 3:
        raise ValueError("falta `faria` (o que você faria neste caso)")
    ficha = limpo.get("ficha", "").upper()
    if ficha in ("MUDE", "PARE"):
        dif = _chao(limpo.get("diferente", ""))
        if len(dif) < 8 or dif.startswith(SEM_MUDANCA):
            caso = limpo.get("pedido_bling") or limpo.get("chamado_id") or limpo.get("chamado")
            raise ValueError(
                f"caso {caso}: ficha {ficha} pede em `diferente` o que muda em relação ao que "
                "vinha sendo feito (parar de escrever, fechar ou trocar de canal também é mudança)"
            )
    return limpo


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--arquivo", help="JSON com uma proposta ou uma lista delas")
    p.add_argument("--pedido", dest="pedido_bling")
    p.add_argument("--id", dest="chamado_id")
    p.add_argument("--chamado")
    for campo in ("ficha", "trava", "faria", "texto", "prova", "diferente"):
        p.add_argument(f"--{campo}")
    p.add_argument("--por-onde", dest="por_onde")
    p.add_argument("--se-nao", dest="se_nao")
    p.add_argument("--proxima", dest="proxima_olhada", help="AAAA-MM-DD")
    a = p.parse_args()
    if a.arquivo:
        lido = json.loads(Path(a.arquivo).expanduser().read_text())
        propostas = lido if isinstance(lido, list) else [lido]
    else:
        propostas = [{k: getattr(a, k) for k in CAMPOS}]
    try:
        limpas = [limpar(x) for x in propostas]
    except ValueError as e:
        sys.exit(f"proposta recusada antes de gravar: {e}")
    cfg = _cfg()
    for x in limpas:
        r = _post(cfg, "proposta", x)
        print(json.dumps({"gravada": r.get("pedido_bling") or r.get("chamado_id")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
