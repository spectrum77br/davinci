#!/usr/bin/env python3
"""O trabalho do gerente no DaVinci: a fila da rodada, as consultas e a decisão de cada caso.

Marco, 15/12/2026: "veja oq falta pra estar 100% igual ao robo de chamado de hj tirando q o
agente claro TEM Q SER mais inteligente resolver os casos corretamente ser autonomo". É o que a
IA de Chamado faz com o `davinci_chamados.py` dela, para o gerente, com duas travas a mais: a
fase (`FASE.txt`) e a ficha anti-loop.

    python3 ferramentas/trabalho.py precheck
        uma linha, barata, para começar a rodada: quantos casos e aberturas esperam, e o que
        ainda falta para o gerente poder agir (fase, ligado, guarda, chave do ML). Só lê.
    python3 ferramentas/trabalho.py pendentes [--limite 10] [--plataforma shopee]
        casos que esperam decisão (resposta nova da plataforma, envio travado, pedido de
        pessoa), cada um com a ficha anti-loop. Só lê. Vem vazia enquanto o gerente estiver
        desligado no DaVinci (quem liga é o Marco ou o Eduardo).
    python3 ferramentas/trabalho.py caso --pedido N | --chamado PROTOCOLO | --id UUID
        um caso qualquer, com a ficha; quem leu por aqui pode decidir por 2 horas. Só lê.
    python3 ferramentas/trabalho.py exemplos [--plataforma ml] [--limite 10] [--desde 2026-09-01]
    python3 ferramentas/trabalho.py pagamento PEDIDO...     fatos do pagamento no ML. Só lê.
    python3 ferramentas/trabalho.py prova-shopee --id UUID  o que a API diz da prova pedida. Só lê.
    python3 ferramentas/trabalho.py prova-shopee --id UUID --enviar --texto "…"   FASE agir
    python3 ferramentas/trabalho.py decidir --json '{…}'                           FASE agir
    python3 ferramentas/trabalho.py decidir --json '{…}' --ensaio
        passa a decisão por TODAS as travas daqui (campos, caso lido e sem mudança, ficha) e
        para antes do DaVinci: nada é gravado, nada sai. Vale em qualquer fase; fica em
        `estado/ensaios.jsonl`. É o treino da rodada enquanto a fase não é `agir`.
    python3 ferramentas/trabalho.py guardar-print --id UUID --mensagem ANALISE_ID --arquivo tmp/x.png
        FASE agir: prende à sua análise o print que prova o que foi feito na tela (o
        `analise_id` vem na resposta do `decidir`).

`decidir` (uma linha de JSON): chamado_id, acao (esperar | responder | resolver | humano),
classe (rótulo curto), resumo (até 600 letras) e, quando couber: texto_replica (só em responder),
reanexar_abertura, valor_recuperado, observacao, reabrir, parado ("captcha" | "login", só com
humano), conversa (o que foi dito na tela) e protocolo. Antes de mandar, o script:
  - recusa se o `FASE.txt` não diz `agir` (nada sai, nada é gravado);
  - busca o caso de novo: se ele mudou desde que você leu, manda ler de novo;
  - em `responder`, passa o texto pela ficha: PARE sem ordem do Marco ou do Eduardo não escreve, e texto
    igual a um que já mandamos não sai.
`responder` vira mensagem para a loja: só com a ordem do Marco ou do Eduardo para a fase `agir`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import datetime

import ficha_caso
import tela_fase
from ler_casos import PASTA, _cfg, _post, marcar_antigas

SERVIDOS = PASTA / "estado" / "servidos.json"
DECIDIDOS = PASTA / "estado" / "decididos.json"
DECISOES = PASTA / "estado" / "decisoes.jsonl"
ENSAIOS = PASTA / "estado" / "ensaios.jsonl"
SERVIDO_VALE_S = 2 * 3600
TEXTO_MAX = 4000
ACOES = ("esperar", "responder", "resolver", "humano")
CAMPOS = {"chamado_id", "classe", "resumo", "acao", "texto_replica", "reanexar_abertura", "valor_recuperado",
          "observacao", "reabrir", "parado", "conversa", "protocolo"}
MEXEM = {"decidir", "guardar-print"}  # e `prova-shopee --enviar`


def fora_da_fase(fase: str, cmd: str, enviar: bool = False, ensaio: bool = False) -> str | None:
    if cmd == "decidir" and ensaio:
        return None  # o ensaio para antes do DaVinci: não grava nem manda nada
    if (cmd in MEXEM or (cmd == "prova-shopee" and enviar)) and fase != "agir":
        return (f"FORA DA FASE ({fase}): `{cmd}{' --enviar' if enviar else ''}` grava decisão ou manda algo à loja. "
                "Só na fase `agir`, com a ordem do Marco ou do Eduardo. Nada foi feito.")
    return None


def digital(caso: dict) -> str:
    """Muda quando o caso muda: fala nova, pedido de pessoa novo, bloqueio novo."""
    msgs = caso.get("mensagens") or []
    partes = [str(msgs[-1].get("id") or "") if msgs else "", str(len(msgs)),
              (caso.get("instrucao") or {}).get("quando") or "", (caso.get("bloqueio") or {}).get("desde") or ""]
    return hashlib.sha256("|".join(partes).encode()).hexdigest()[:16]


def validar_conversa(conversa: object) -> str | None:
    if conversa is None:
        return None
    if not isinstance(conversa, list) or len(conversa) > 60:
        return "conversa: lista de até 60 falas"
    for i, f in enumerate(conversa, 1):
        if not isinstance(f, dict) or set(f) - {"quem", "texto", "quando", "autor"}:
            return f"conversa[{i}]: só quem, texto, quando e autor"
        if f.get("quem") not in ("nos", "plataforma"):
            return f'conversa[{i}]: quem tem de ser "nos" ou "plataforma"'
        if not (f.get("texto") or "").strip():
            return f"conversa[{i}]: texto vazio"
        if not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", f.get("quando") or ""):
            return f'conversa[{i}]: quando no formato "2026-12-15T10:05" (a hora da tela)'
    return None


def validar(d: object) -> str | None:
    """As mesmas regras do DaVinci, conferidas antes de a decisão sair daqui."""
    if not isinstance(d, dict):
        return "a decisão é um objeto JSON"
    extras = set(d) - CAMPOS
    if extras:
        return f"campos desconhecidos: {sorted(extras)}"
    if not d.get("chamado_id"):
        return "falta chamado_id"
    if d.get("acao") not in ACOES:
        return f"acao tem de ser uma de {ACOES}"
    if not 1 <= len(d.get("classe") or "") <= 60:
        return "classe: 1 a 60 caracteres"
    if not 1 <= len(d.get("resumo") or "") <= 600:
        return "resumo: 1 a 600 caracteres"
    if d["acao"] == "responder" and not (d.get("texto_replica") or "").strip():
        return "responder exige texto_replica"
    if d["acao"] != "responder" and d.get("texto_replica"):
        return "texto_replica só com acao=responder"
    if d.get("parado") is not None and (d["parado"] not in ("captcha", "login") or d["acao"] != "humano"):
        return 'parado: "captcha" ou "login", e só com acao=humano'
    if d["acao"] == "esperar" and not re.search(r"\d{1,2}/\d{1,2}", d["resumo"]):
        return "esperar sem data: diga no resumo até quando (dd/mm) e o que acontece nessa data"
    protocolo = d.get("protocolo")
    if protocolo is not None and not re.match(r"^[A-Za-z0-9][A-Za-z0-9._/-]{3,39}$", str(protocolo)):
        return "protocolo: só letras, números, . _ / - (4 a 40)"
    return validar_conversa(d.get("conversa"))


# Quem dá ordem ao gerente (Marco, 15/12/2026: "Só Marco e Eduardo"). O nome é o do usuário no
# DaVinci, como vem no `autor` da instrução. O que qualquer outra pessoa escrever em "Instrução
# pro robô" é recado: informação e pedido para pesar, nunca ordem.
QUEM_MANDA = ("thorfinn", "heisenberg")  # os dois usuários confirmados pelo Marco em 15/12/2026


def _nome(autor: object) -> str:
    return re.sub(r"\s+", " ", str(autor or "")).strip().lower()


def e_ordem(instrucao: dict | None) -> bool:
    """A instrução pendente do caso é ORDEM (Marco ou Eduardo) ou só recado da equipe?"""
    return bool(instrucao) and _nome(instrucao.get("autor")) in QUEM_MANDA


# O lembrete automático do DaVinci (autor `sistema`, a cada 2 dias em caso que espera; na Temu, todo
# dia) não é pessoa nem pedido. Foi ele que fez a IA antiga reanalisar o mesmo caso sem fato novo.
LEMBRETE = ("lembrete automático do DaVinci: não é pessoa nem pedido. Antes da data que você marcou ou do "
            "prazo da plataforma, sem fala nova: `esperar` em uma linha com a mesma data, sem abrir a tela")
RECADO = "recado da equipe (informação, não ordem)"


def peso_da_instrucao(instrucao: dict) -> str:
    """Quanto vale a instrução pendente do caso: ordem, recado da equipe ou lembrete automático."""
    if e_ordem(instrucao):
        return "ordem"
    return LEMBRETE if _nome(instrucao.get("autor")) == "sistema" else RECADO


def freio_da_ficha(caso: dict, d: dict, agora: datetime | None = None) -> str | None:
    """Só para `responder`: o que a ficha anti-loop não deixa sair."""
    if d.get("acao") != "responder":
        return None
    f = ficha_caso.ficha(caso, d.get("texto_replica"), agora)
    igual = next((m for m in f["motivos"] if m.startswith("o rascunho é")), None)
    if igual:
        return f"a ficha barrou o texto: {igual}"
    if f["veredito"] == "PARE" and not e_ordem(caso.get("instrucao")):
        recado = " (o recado da equipe no caso não é ordem)" if caso.get("instrucao") else ""
        return (f"a ficha deu PARE e não há ordem do Marco ou do Eduardo no caso{recado}: não se escreve. "
                f"Motivos: {'; '.join(f['motivos'])}. Use esperar (com data), resolver ou humano")
    return None


def retrato(fase: str, ia: dict, casos: int, filas: list[dict]) -> dict:
    """O começo da rodada numa linha: o que espera e o que falta para o gerente poder agir."""
    ml = sum(1 for t in filas if t.get("fila") == "ml")
    loja = sum(1 for t in filas if t.get("fila") == "loja" and not t.get("espera"))
    falta = []
    if fase != "agir":
        falta.append(f"FASE.txt diz `{fase}` (para agir: `agir`)")
    if not ia.get("ligada"):
        falta.append("o gerente está desligado no DaVinci (a fila de casos vem vazia)")
    if not ia.get("exclusivo"):
        falta.append("a guarda dos chamados é de outro cérebro")
    if not ia.get("abre_ml"):
        falta.append('sem a chave "abre no ML" (não pega abertura do Mercado Livre)')
    return {"fase": fase, "ligado": bool(ia.get("ligada")), "guarda": bool(ia.get("exclusivo")),
            "abre_ml": bool(ia.get("abre_ml")), "casos": casos, "aberturas_ml": ml, "aberturas_loja": loja,
            "trabalho": bool(casos or ml or loja), "falta_para_agir": falta}


def _ler(p) -> dict:
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return {}


def _gravar(p, dados: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dados, ensure_ascii=False, indent=1))


def _servir(casos: list[dict]) -> None:
    agora = time.time()
    servidos = {k: v for k, v in _ler(SERVIDOS).items() if isinstance(v, dict) and agora - v.get("t", 0) < SERVIDO_VALE_S}
    servidos.update({c["chamado_id"]: {"d": digital(c), "t": agora} for c in casos})
    _gravar(SERVIDOS, servidos)


def _para_ler(caso: dict, eu: object = "") -> dict:
    """O caso como o gerente lê: textos cortados em 4000 letras, a ficha anti-loop junto e cada coisa
    com o peso que tem (ordem, recado, lembrete automático, registro da IA antiga). `eu` é o nome
    do gerente no DaVinci: análise assinada por outro nome é da IA antiga."""
    marcado = marcar_antigas(caso, eu)
    f = ficha_caso.ficha(marcado)  # a ficha conta só as análises do gerente
    c = dict(marcado, ficha={"veredito": f["veredito"], "motivos": f["motivos"], "prazo_ate": f["prazo_ate"]})
    c["mensagens"] = [{**m, "texto": (m.get("texto") or "")[:TEXTO_MAX]} for m in c["mensagens"]]
    if caso.get("instrucao"):
        c["instrucao"] = dict(caso["instrucao"], vale_como=peso_da_instrucao(caso["instrucao"]))
    return c


def cmd_precheck(cfg: dict[str, str], _a: argparse.Namespace) -> None:
    import abrir

    ia = _post(cfg, "cerebro", {})
    casos = _post(cfg, "analisar", {"limite": 100, "plataforma": None, "canais": ["robo", "api", "manual"]})
    decididos = _ler(DECIDIDOS)
    novos = [c for c in casos.get("chamados") or [] if decididos.get(c["chamado_id"]) != digital(c)]
    print(json.dumps(retrato(tela_fase.fase(), ia, len(novos), abrir._filas(cfg)), ensure_ascii=False))


def cmd_pendentes(cfg: dict[str, str], a: argparse.Namespace) -> None:
    corpo = {"limite": a.limite, "plataforma": a.plataforma or None, "canais": ["robo", "api", "manual"]}
    casos = _post(cfg, "analisar", corpo).get("chamados") or []
    decididos = _ler(DECIDIDOS)
    novos = [c for c in casos if decididos.get(c["chamado_id"]) != digital(c)]
    _servir(novos)
    eu = _post(cfg, "cerebro", {}).get("nome") if novos else ""
    print(json.dumps([_para_ler(c, eu) for c in novos], ensure_ascii=False, indent=1, default=str))


def cmd_caso(cfg: dict[str, str], a: argparse.Namespace) -> None:
    corpo = {k: v for k, v in {"pedido_bling": a.pedido, "chamado": a.chamado, "chamado_id": a.id}.items() if v}
    if not corpo:
        sys.exit("diga o caso: --pedido, --chamado ou --id")
    casos = _post(cfg, "caso", corpo).get("chamados") or []
    _servir(casos)
    eu = _post(cfg, "cerebro", {}).get("nome") if casos else ""
    print(json.dumps([_para_ler(c, eu) for c in casos], ensure_ascii=False, indent=1, default=str))


def cmd_exemplos(cfg: dict[str, str], a: argparse.Namespace) -> None:
    corpo = {"limite": a.limite, "offset": a.offset, "plataforma": a.plataforma, "desde": a.desde}
    out = _post(cfg, "exemplos", {k: v for k, v in corpo.items() if v is not None})
    for c in out.get("chamados") or []:
        c["mensagens"] = [{**m, "texto": (m.get("texto") or "")[:TEXTO_MAX]} for m in c.get("mensagens") or []]
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))


def cmd_pagamento(cfg: dict[str, str], a: argparse.Namespace) -> None:
    print(json.dumps(_post(cfg, "pagamento-ml", {"pedidos_bling": a.pedidos}), ensure_ascii=False, indent=1))


def cmd_prova_shopee(cfg: dict[str, str], a: argparse.Namespace) -> None:
    corpo: dict = {"chamado_id": a.id, "acao": "enviar" if a.enviar else "consultar"}
    if a.enviar:
        corpo["texto"] = (a.texto or "").strip()
        if not corpo["texto"]:
            sys.exit("--enviar precisa do --texto da prova")
    print(json.dumps(_post(cfg, "shopee-prova", corpo), ensure_ascii=False, indent=1))


def cmd_decidir(cfg: dict[str, str], a: argparse.Namespace) -> None:
    try:
        d = json.loads(a.json)
    except ValueError as e:
        sys.exit(f"JSON inválido: {e}")
    erro = validar(d)
    if erro:
        sys.exit(f"decisão recusada: {erro}. Nada foi gravado.")
    servido = _ler(SERVIDOS).get(d["chamado_id"])
    if not isinstance(servido, dict) or time.time() - servido.get("t", 0) >= SERVIDO_VALE_S:
        sys.exit("este chamado não está entre os casos que você leu nas últimas 2 horas: leia com "
                 "`trabalho.py pendentes` ou `trabalho.py caso --id …` antes de decidir. Nada foi gravado.")
    casos = _post(cfg, "caso", {"chamado_id": d["chamado_id"]}).get("chamados") or []
    if not casos:
        sys.exit("chamado não encontrado no DaVinci. Nada foi gravado.")
    if digital(casos[0]) != servido.get("d"):
        _servir(casos)
        sys.exit("o caso mudou desde que você leu (fala nova, pedido de pessoa ou bloqueio): leia de novo com "
                 "`trabalho.py caso --id …` e decida em cima do que está lá. Nada foi gravado.")
    erro = freio_da_ficha(casos[0], d)
    if erro:
        sys.exit(f"decisão recusada: {erro}. Nada foi gravado.")
    if a.ensaio:
        ENSAIOS.parent.mkdir(parents=True, exist_ok=True)
        with ENSAIOS.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"quando": datetime.now().astimezone().isoformat(timespec="seconds"),
                                **{k: v for k, v in d.items() if k != "conversa"}}, ensure_ascii=False, default=str) + "\n")
        print(json.dumps({"ok": True, "ensaio": True, "aviso": "passou nas travas daqui; NADA foi gravado no "
                          "DaVinci e nada saiu. Com a fase `agir`, o mesmo comando sem --ensaio grava."},
                         ensure_ascii=False))
        return
    resposta = _post(cfg, "analise", d)
    DECISOES.parent.mkdir(parents=True, exist_ok=True)
    with DECISOES.open("a", encoding="utf-8") as f:
        registro = {k: v for k, v in d.items() if k not in ("conversa",)}  # a conversa já está no DaVinci
        f.write(json.dumps({"quando": datetime.now().astimezone().isoformat(timespec="seconds"), **registro},
                           ensure_ascii=False, default=str) + "\n")
    decididos = _ler(DECIDIDOS)
    decididos[d["chamado_id"]] = servido["d"]
    _gravar(DECIDIDOS, decididos)
    print(json.dumps({"ok": True, "resposta": resposta}, ensure_ascii=False, default=str))


def cmd_guardar_print(cfg: dict[str, str], a: argparse.Namespace) -> None:
    import abrir

    abrir.cmd_print(cfg, a)  # o mesmo envio do print da abertura: chamado + mensagem + arquivo


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("precheck", help="uma linha: o que espera e o que falta para agir. Só lê")
    pe = sub.add_parser("pendentes", help="casos que esperam decisão, com a ficha. Só lê")
    pe.add_argument("--limite", type=int, default=10)
    pe.add_argument("--plataforma", help="filtra só a resposta nova (pedido de pessoa e bloqueio vêm sempre)")
    c = sub.add_parser("caso", help="um caso, com a ficha. Só lê")
    c.add_argument("--pedido")
    c.add_argument("--chamado")
    c.add_argument("--id")
    e = sub.add_parser("exemplos", help="casos que já passaram pelo cérebro, com o desfecho. Só lê")
    e.add_argument("--plataforma")
    e.add_argument("--limite", type=int, default=10)
    e.add_argument("--offset", type=int, default=0)
    e.add_argument("--desde")
    pg = sub.add_parser("pagamento", help="fatos do pagamento no ML. Só lê")
    pg.add_argument("pedidos", nargs="+")
    ps = sub.add_parser("prova-shopee", help="disputa Shopee: consulta a prova pedida; --enviar manda (FASE agir)")
    ps.add_argument("--id", required=True)
    ps.add_argument("--enviar", action="store_true")
    ps.add_argument("--texto")
    dc = sub.add_parser("decidir", help="FASE agir: grava a decisão do caso")
    dc.add_argument("--json", required=True, help="a decisão em JSON, numa linha")
    dc.add_argument("--ensaio", action="store_true", help="passa pelas travas e para: nada é gravado (qualquer fase)")
    gp = sub.add_parser("guardar-print", help="FASE agir: prende o print da tela à sua análise")
    gp.add_argument("--id", required=True, help="chamado_id")
    gp.add_argument("--mensagem", required=True, help="analise_id que o decidir devolveu")
    gp.add_argument("--arquivo", required=True)
    a = p.parse_args()
    recusa = fora_da_fase(tela_fase.fase(), a.cmd, bool(getattr(a, "enviar", False)), bool(getattr(a, "ensaio", False)))
    if recusa:
        sys.exit(recusa)
    {"precheck": cmd_precheck, "pendentes": cmd_pendentes, "caso": cmd_caso, "exemplos": cmd_exemplos,
     "pagamento": cmd_pagamento, "prova-shopee": cmd_prova_shopee, "decidir": cmd_decidir,
     "guardar-print": cmd_guardar_print}[a.cmd](_cfg(), a)


if __name__ == "__main__":
    main()
