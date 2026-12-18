#!/usr/bin/env python3
"""Caderno de créditos do Higgsfield, com o teto do dia.

O gerador cobra crédito a cada imagem e a cada vídeo. Quem gera (os subagentes
de imagem e de vídeo) pergunta AQUI antes e anota AQUI depois. O caderno é um
só, na pasta do pacote (estado/creditos.jsonl), para os dois somarem na mesma
conta. O dia é o dia civil de São Paulo.

  python3 creditos.py hoje                       quanto já foi, o teto e a sobra
  python3 creditos.py pode 66                    0 = pode gastar 66; 1 = não pode (diz por quê)
  python3 creditos.py gastei 66 --quem video --modelo "Wan 3.0" --o-que "cena 2" [--producao PASTA]
  python3 creditos.py semana                     os últimos 7 dias, por dia e por modelo

`pode` e `gastei` só na fase gerar. O número de `pode` é o da ESTIMATIVA que o
Higgsfield dá antes de gerar; o de `gastei` é o que ele cobrou de fato.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fase as porteiro  # noqa: E402

SP = ZoneInfo("America/Sao_Paulo")
QUEM = ("imagem", "video", "gerente")


def _caderno() -> Path:
    pasta = porteiro.pasta_pacote() / "estado"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta / "creditos.jsonl"


def _linhas() -> list[dict]:
    try:
        bruto = _caderno().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    saida = []
    for linha in bruto:
        try:
            item = json.loads(linha)
        except ValueError:
            continue  # linha torta não derruba a conta; fica de fora
        if isinstance(item, dict) and isinstance(item.get("creditos"), (int, float)):
            saida.append(item)
    return saida


def _hoje() -> str:
    return datetime.now(SP).strftime("%Y-%m-%d")


def gasto_do_dia(dia: str | None = None) -> float:
    dia = dia or _hoje()
    return round(sum(x["creditos"] for x in _linhas() if x.get("dia") == dia), 2)


def situacao() -> dict:
    gasto, limite = gasto_do_dia(), porteiro.teto()
    return {
        "dia": _hoje(),
        "fase": porteiro.fase(),
        "gasto": gasto,
        "teto": limite,
        "sobra": round(max(limite - gasto, 0), 2),
    }


def pode(creditos: float) -> tuple[bool, str]:
    if creditos <= 0:
        return False, "O número de créditos tem de ser maior que zero (use a estimativa do Higgsfield)."
    if not porteiro.chegou_em("gerar"):
        return False, f"Não pode: gerar só na fase gerar; a fase agora é {porteiro.fase()}."
    s = situacao()
    if s["teto"] <= 0:
        return False, "Não pode: o teto do dia está em zero (TETO.txt). Quem põe o número é o Marco ou o Eduardo."
    if s["gasto"] + creditos > s["teto"]:
        return False, (
            f"Não pode: hoje já foram {s['gasto']} de {s['teto']} créditos; "
            f"com mais {creditos} passaria do teto. Sobra {s['sobra']}."
        )
    return True, f"Pode: hoje foram {s['gasto']} de {s['teto']}; depois deste ficam {round(s['gasto'] + creditos, 2)}."


def anotar(creditos: float, quem: str, modelo: str, o_que: str, producao: str | None) -> dict:
    porteiro.exige("gerar", "anotar crédito gasto")
    linha = {
        "dia": _hoje(),
        "hora": datetime.now(SP).strftime("%H:%M:%S"),
        "creditos": round(float(creditos), 2),
        "quem": quem,
        "modelo": modelo.strip()[:64],
        "o_que": o_que.strip()[:200],
        "producao": (producao or "").strip()[:200] or None,
    }
    with _caderno().open("a", encoding="utf-8") as arq:
        fcntl.flock(arq, fcntl.LOCK_EX)
        arq.write(json.dumps(linha, ensure_ascii=False) + "\n")
        fcntl.flock(arq, fcntl.LOCK_UN)
    return {"anotado": linha, **situacao()}


def semana() -> dict:
    desde = (datetime.now(SP) - timedelta(days=6)).strftime("%Y-%m-%d")
    por_dia: dict[str, float] = defaultdict(float)
    por_modelo: dict[str, float] = defaultdict(float)
    for x in _linhas():
        if str(x.get("dia", "")) >= desde:
            por_dia[x["dia"]] += x["creditos"]
            por_modelo[x.get("modelo") or "(sem modelo)"] += x["creditos"]
    return {
        "desde": desde,
        "por_dia": {d: round(v, 2) for d, v in sorted(por_dia.items())},
        "por_modelo": {m: round(v, 2) for m, v in sorted(por_modelo.items(), key=lambda p: -p[1])},
        "total": round(sum(por_dia.values()), 2),
        "teto_do_dia": porteiro.teto(),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Caderno de créditos do Higgsfield, com o teto do dia.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("hoje")
    sub.add_parser("semana")
    q = sub.add_parser("pode")
    q.add_argument("creditos", type=float)
    g = sub.add_parser("gastei")
    g.add_argument("creditos", type=float)
    g.add_argument("--quem", choices=QUEM, required=True)
    g.add_argument("--modelo", required=True)
    g.add_argument("--o-que", dest="o_que", required=True)
    g.add_argument("--producao")
    a = p.parse_args(argv)

    if a.cmd == "hoje":
        print(json.dumps(situacao(), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "semana":
        print(json.dumps(semana(), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "pode":
        ok, frase = pode(a.creditos)
        print(frase)
        return 0 if ok else 1
    if a.creditos <= 0:
        print("O número de créditos tem de ser maior que zero.")
        return 2
    print(json.dumps(anotar(a.creditos, a.quem, a.modelo, a.o_que, a.producao), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
