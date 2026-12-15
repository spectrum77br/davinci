#!/usr/bin/env python3
"""Lê os chamados do DaVinci para o gerente de chamados. Só leitura.

    python3 ferramentas/ler_casos.py recentes [--desde 2026-12-14] [--plataforma shopee] [--limite 30]
    python3 ferramentas/ler_casos.py caso --pedido 303842        # ou --id <chamado_id> / --chamado <protocolo>
    python3 ferramentas/ler_casos.py manual                       # regras da equipe e correções ✗ das SUAS decisões
    python3 ferramentas/ler_casos.py parecidos --pedido 303842 [--termo "extravio"] [--limite 5]
    python3 ferramentas/ler_casos.py parecidos --plataforma shopee [--origem devolucao]

`recentes` traz os casos pela análise mais nova primeiro: é o que a IA de Chamado
acabou de olhar, com a conversa inteira e as análises dela. Com `--abertos` saem
só os não resolvidos. A saída é o JSON que o `ficha_caso.py` lê.

`parecidos` traz o que já fechou COM VALOR na mesma plataforma e origem do caso:
`placar` (quantos ganhos e perdas no grupo inteiro e quanto), `ganhos` e `perdas`
(o fechamento mais novo primeiro), cada um com a jogada resumida: o que mandamos
(`nos`: as 2 primeiras falas e as 4 últimas), o que a plataforma respondeu logo
depois de cada uma, e o que uma pessoa da equipe mandou fazer (`equipe`).
`--termo` estreita por uma palavra da conversa, do produto ou da observação
("vazio", "extravio", "SAFE-T"). Fala cortada termina em "[…]"; `cortada: true`
diz que a conversa tem mais falas: o caso inteiro sai com `caso --pedido`.

`manual` traz as regras "QUANDO → FAÇA" da equipe inteiras e, do ✓/✗, só o que avalia decisão
assinada pelo gerente (`correcoes` e `placar`): começa do zero na troca de guarda. O ✓/✗ que a IA
antiga recebeu fica de fora (`da_ia_antiga_fora` diz quantos); `--antigo` mostra as correções dela,
como registro. Em `recentes` e `caso`, a análise que não é do gerente sai com `vale_como`: é o
registro do que foi feito e dito, não decisão para seguir (Marco, 15/12/2026).

Usa só as rotas de leitura do cérebro (`exemplos`, `caso`, `parecidos`, `cerebro` sem corpo).
Não existe aqui comando que decida, responda ou abra chamado. A senha fica em
`.env` (DAVINCI_CEREBRO_TOKEN), na pasta de DAVINCI_CEREBRO_DIR ou ao lado da
pasta `ferramentas/`; este script nunca a imprime.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

PASTA = Path(os.environ.get("DAVINCI_CEREBRO_DIR") or Path(__file__).resolve().parents[1])
ENV = PASTA / ".env"


def _cfg() -> dict[str, str]:
    cfg: dict[str, str] = {}
    if ENV.exists():
        for linha in ENV.read_text().splitlines():
            if "=" in linha and not linha.lstrip().startswith("#"):
                k, v = linha.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("DAVINCI_URL", "DAVINCI_CEREBRO_TOKEN"):
        if os.environ.get(k):
            cfg[k] = os.environ[k]
    if not cfg.get("DAVINCI_CEREBRO_TOKEN"):
        sys.exit(f"sem DAVINCI_CEREBRO_TOKEN em {ENV} (rode ferramentas/criar_senha.py)")
    cfg.setdefault("DAVINCI_URL", "https://app.hadken.com")
    return cfg


def _post(cfg: dict[str, str], rota: str, corpo: dict) -> dict:
    req = urllib.request.Request(  # noqa: S310 — endereço do .env
        f"{cfg['DAVINCI_URL'].rstrip('/')}/api/chamados/agent/{rota}",
        data=json.dumps(corpo).encode(),
        headers={
            "Content-Type": "application/json",
            "X-Agent-Token": cfg["DAVINCI_CEREBRO_TOKEN"],
            "User-Agent": "davinci-gerente-de-chamados/1",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as r:  # noqa: S310
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"DaVinci respondeu {e.code} em {rota}: {e.read().decode(errors='replace')[:300]}")
    except urllib.error.URLError as e:
        sys.exit(f"não alcancei o DaVinci: {e.reason}")


# O que é da IA antiga não é exemplo (Marco, 15/12/2026: "essa parte de o que ela decidiu é pro antigo
# que não queremos replicar, então ele não pode considerar isso"). A análise dela continua na conversa
# como REGISTRO do que foi feito e dito na loja; o ✓/✗ que ela recebeu não ensina o gerente.
ANTIGA = "registro da IA antiga: fato para conferir, não decisão para seguir nem jeito de escrever"
_ASSINA = re.compile(r"^An[aá]lise d[ao] ([^\[\]:\n]{1,60}?)\s*(?:\[[^\]]*\])?:", re.I)


def quem_assinou(texto: object) -> str:
    """Quem assina a análise ("Análise da IA de Chamado [classe]: …"), em minúsculas; "" se não der."""
    m = _ASSINA.match(str(texto or "").strip())
    return m.group(1).strip().casefold() if m else ""


def marcar_antigas(caso: dict, eu: object) -> dict:
    """O caso com cada análise que NÃO é do gerente marcada como registro da IA antiga."""
    eu = str(eu or "").strip().casefold()
    msgs = []
    for m in caso.get("mensagens") or []:
        if m.get("tipo") == "analise" and not (eu and quem_assinou(m.get("texto")) == eu):
            m = {**m, "vale_como": ANTIGA}
        msgs.append(m)
    return {**caso, "mensagens": msgs}


def _placar(avaliadas: list[dict]) -> dict[str, int]:
    certas = sum(1 for x in avaliadas if x.get("certo"))
    return {"acertou": certas, "errou": len(avaliadas) - certas}


def manual_do_gerente(cerebro: dict, com_antigo: bool = False) -> dict:
    """O manual como o gerente lê: as regras da equipe inteiras e, do ✓/✗, só o que avalia decisão
    assinada por ele. O que a IA antiga recebeu fica de fora: 77% dos ✓ dela em 30 dias foram em
    "sem novidade, aguardar", e é isso que não se quer repetir."""
    eu = str(cerebro.get("nome") or "").strip().casefold()
    meus: list[dict] = []
    dela: list[dict] = []
    for x in cerebro.get("aprendizado") or []:
        (meus if eu and quem_assinou(x.get("decisao")) == eu else dela).append(x)
    out = {k: v for k, v in cerebro.items() if k != "aprendizado"}
    out["correcoes"] = [x for x in meus if not x.get("certo")]
    out["placar"] = _placar(meus)
    out["da_ia_antiga_fora"] = _placar(dela)
    if com_antigo:
        out["correcoes_da_ia_antiga"] = [{**x, "vale_como": ANTIGA} for x in dela if not x.get("certo")]
    return out


def corpo_parecidos(a: argparse.Namespace) -> dict:
    """O pedido de casos parecidos: o caso (pedido, id ou protocolo) ou a plataforma à mão."""
    corpo = {
        "pedido_bling": a.pedido,
        "chamado_id": a.id,
        "chamado": a.chamado,
        "plataforma": a.plataforma,
        "origem": a.origem,
        "termo": a.termo,
    }
    corpo = {k: v for k, v in corpo.items() if v}
    if not corpo.keys() & {"pedido_bling", "chamado_id", "chamado", "plataforma"}:
        sys.exit("diga o caso (--pedido, --id ou --chamado) ou a --plataforma")
    if not 1 <= a.limite <= 12:
        sys.exit("--limite vai de 1 a 12")
    return {**corpo, "limite": a.limite}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("recentes")
    r.add_argument("--desde", help="data ou data e hora (ISO) da análise mais nova")
    r.add_argument("--plataforma")
    r.add_argument("--limite", type=int, default=30)
    r.add_argument("--offset", type=int, default=0)
    r.add_argument("--abertos", action="store_true", help="só os não resolvidos")
    c = sub.add_parser("caso")
    c.add_argument("--pedido")
    c.add_argument("--id")
    c.add_argument("--chamado")
    m = sub.add_parser("manual")
    m.add_argument("--antigo", action="store_true", help="mostra também as correções que a IA antiga recebeu")
    s = sub.add_parser("parecidos")
    s.add_argument("--pedido")
    s.add_argument("--id")
    s.add_argument("--chamado")
    s.add_argument("--plataforma")
    s.add_argument("--origem")
    s.add_argument("--termo")
    s.add_argument("--limite", type=int, default=5)
    a = p.parse_args()
    cfg = _cfg()

    if a.cmd == "recentes":
        corpo = {"limite": a.limite, "offset": a.offset, "plataforma": a.plataforma, "desde": a.desde}
        out = _post(cfg, "exemplos", {k: v for k, v in corpo.items() if v is not None})
        casos = out.get("chamados") or []
        if a.abertos:
            casos = [x for x in casos if not x.get("resolvido")]
        eu = _post(cfg, "cerebro", {}).get("nome")
        casos = [marcar_antigas(x, eu) for x in casos]
        print(json.dumps({"total": out.get("total"), "chamados": casos}, ensure_ascii=False, indent=1))
    elif a.cmd == "caso":
        corpo = {"pedido_bling": a.pedido, "chamado_id": a.id, "chamado": a.chamado}
        corpo = {k: v for k, v in corpo.items() if v}
        if not corpo:
            sys.exit("diga --pedido, --id ou --chamado")
        out = _post(cfg, "caso", corpo)
        eu = _post(cfg, "cerebro", {}).get("nome")
        out["chamados"] = [marcar_antigas(x, eu) for x in out.get("chamados") or []]
        print(json.dumps(out, ensure_ascii=False, indent=1))
    elif a.cmd == "parecidos":
        out = _post(cfg, "parecidos", corpo_parecidos(a))
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print(json.dumps(manual_do_gerente(_post(cfg, "cerebro", {}), a.antigo), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
