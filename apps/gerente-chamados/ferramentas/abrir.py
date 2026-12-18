#!/usr/bin/env python3
"""Abertura de chamado novo nas lojas: a fila do DaVinci, as provas e o resultado.

Marco, 15/12/2026 ("qnd tirarmos a ia de chamado esse agente vai conseguir abrir o chamado por
ele mesmo" / "Prepara"). O DaVinci cria o chamado (devolução, margem, logística ou lançado por
uma pessoa) e põe a ABERTURA numa fila; quem abre na loja pega a tarefa, abre na tela e devolve
o protocolo. Hoje quem pega é a IA de Chamado. Este script é a parte do gerente:

    python3 ferramentas/abrir.py fila                      # o que espera abertura. Só lê.
    python3 ferramentas/abrir.py provas --id <chamado_id>  # fotos e vídeos da abertura → tmp/. Só lê.
    python3 ferramentas/abrir.py pegar --mensagem <id>     # FASE agir: reserva a abertura (30 min)
    python3 ferramentas/abrir.py resultado --json '{…}'    # FASE agir: abriu (protocolo) ou não (erro)
    python3 ferramentas/abrir.py print --mensagem <id> --arquivo tmp/x.png   # FASE agir: guarda o print
    python3 ferramentas/abrir.py achados                   # o que devia ter chamado e não tem. Só lê.
    python3 ferramentas/abrir.py novo --json '{…}'         # FASE agir: CRIA o chamado no DaVinci
    python3 ferramentas/abrir.py novo --ensaio --json '{…}'  # confere o pedido de criação; não cria
    python3 ferramentas/abrir.py visto --id <id> --nota "…"  # anota o que concluiu de um achado

Procurar e criar (Marco, 15/12/2026: "procurar problemas no davinci pra abrir os chamados por ele
mesmo… ou se pedirem direto no chat"). `achados` junta quatro fontes do DaVinci: linha do painel
Reembolso com prejuízo cujo pedido não tem chamado nenhum; abertura parada há mais de um dia sem
protocolo; ocorrência aberta na Ouvidoria (robôs de chamados, margem e logística); avaliação de
1 a 3 estrelas com texto, dos últimos 30 dias, de pedido sem chamado de `vendas`. São candidatos:
quem decide se vira chamado é você, pelo playbook. O que você já concluiu (`visto`) não volta
na lista: fica em `estado/achados-vistos.json`, só nesta pasta. `novo` cria a linha e a abertura; o DaVinci só
aceita do cérebro que está com a guarda e ligado, de pedido que ele conhece, um por pedido e
origem (nem aberto, nem criado nos últimos 30 dias) e no máximo 6 por hora.
  novo --json: {"pedido": "<nº Bling ou da loja>", "origem": "margem" | "logistica" | "devolucao" |
        "vendas", "motivo": "<5 a 160 letras: por que este chamado existe>", "texto": "<a abertura,
        30 a 4000 letras>", "refund_id": "<da linha do Reembolso, se veio de lá>",
        "a_pedido_de": "Marco" | "Eduardo" (só quando um deles pediu no chat)}
  resposta: "fila": "ml" → já está na fila, siga com `pegar`; "fila": "tela" → abra na tela da loja
        e grave o protocolo com `trabalho.py decidir` (campos `protocolo` e `conversa`).

Duas filas no DaVinci; `fila` junta as duas e diz de qual cada tarefa veio:
  ml    consulta pelo Fale conosco do Mercado Livre (não há reclamação pela API, ou ela falhou).
        Para `pegar`, o cadastro do gerente precisa da chave "abre no ML" (quem liga é o Marco).
  loja  devolução "só reembolso" da Shopee e do TikTok Shop, aberta na tela do Seller Center.
Amazon, Temu e Melhor Envio não têm fila: a abertura vem por instrução de pessoa no caso.

Enquanto o `FASE.txt` não disser `agir`, `pegar`, `resultado` e `print` RECUSAM antes de falar
com o DaVinci: pegar tira a tarefa da fila da IA de Chamado por 30 minutos. `fila` e `provas`
só leem e valem em qualquer fase.

`resultado --json` (uma linha), campos por fila:
  ml    {"mensagem_id", "ok": true, "consulta": "<nº, só dígitos>", "conversa": [...]}
  loja  {"mensagem_id", "ok": true, "protocolo": "<o que a tela mostrou>", "resumo": "<até 600
        letras: o que foi feito>", "portal": false, "conversa": [...]}
  não abriu (as duas): {"mensagem_id", "ok": false, "erro": "humano: <o que viu>"} ou
        {"mensagem_id", "ok": false, "erro": "...", "parado": "captcha" | "login"}
  conversa = até 60 falas {"quem": "nos" | "plataforma", "texto", "quando": "2026-12-15T10:05",
        "autor"}: o que foi dito na tela antes do protocolo.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import tela_fase
from ler_casos import PASTA, _cfg, _post

PEGAS = PASTA / "estado" / "aberturas-pegas.json"
FEITAS = PASTA / "estado" / "aberturas-feitas.jsonl"
VISTOS = PASTA / "estado" / "achados-vistos.json"
CHAVES_ACHADO = {"reembolso": "refund_id", "aberturas_paradas": "chamado_id", "avaliacoes": "avaliacao_id"}
MEXEM = {"pegar", "resultado", "print", "novo"}
ORIGENS = ("margem", "logistica", "devolucao", "vendas")
QUEM_PEDE = ("Marco", "Eduardo")
CAMPOS_NOVO = {"pedido", "origem", "motivo", "texto", "refund_id", "a_pedido_de"}
CAMPOS = ("mensagem_id", "chamado_id", "pedido_bling", "pedido_marketplace", "plataforma", "conta",
          "chamado", "texto", "criada_em")
PERMITIDOS = {
    "ml": {"mensagem_id", "ok", "consulta", "erro", "parado", "conversa"},
    "loja": {"mensagem_id", "ok", "protocolo", "resumo", "portal", "erro", "parado", "conversa"},
}
PROTOCOLO_TELA = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{3,39}$")
# 18/11/2026 (304380): o atendente humano da Shopee só atende de segunda a sexta, das 8h às 22h.
# Fora disso a abertura gasta as 3 tentativas do DaVinci e cai para pessoa: espera na fila.
BRASILIA = timezone(timedelta(hours=-3))
ESPERA_SHOPEE = "o atendente da Shopee só atende de segunda a sexta, das 8h às 21h30: fica na fila"
_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif",
        "video/mp4": ".mp4", "video/quicktime": ".mov"}


def fora_da_fase(fase: str, cmd: str, ensaio: bool = False) -> str | None:
    """O que mexe (no DaVinci e, logo depois, na loja) só na fase `agir`."""
    if cmd == "novo" and ensaio:
        return None  # o ensaio confere o pedido e para antes do DaVinci
    if cmd in MEXEM and fase != "agir":
        return (f"FORA DA FASE ({fase}): `{cmd}` é de quem vai abrir o chamado na loja, e pegar tira a "
                "tarefa da fila da IA de Chamado. Só na fase `agir`, com a ordem do Marco ou do Eduardo. "
                "Nada foi feito.")
    return None


def shopee_atendendo(agora: datetime | None = None) -> bool:
    a = (agora or datetime.now(timezone.utc)).astimezone(BRASILIA)
    return a.weekday() < 5 and (8, 0) <= (a.hour, a.minute) < (21, 30)


def juntar(ml: list[dict], loja: list[dict], agora: datetime | None = None) -> list[dict]:
    """As duas filas numa lista só, cada tarefa com a fila de onde veio, quantas provas tem e,
    se não é hora de abrir, o motivo em `espera`."""
    fora = not shopee_atendendo(agora)
    return [{"fila": nome, **{k: t.get(k) for k in CAMPOS}, "provas": len(t.get("anexos") or []),
             "espera": ESPERA_SHOPEE if fora and (t.get("plataforma") or "").strip().lower() == "shopee" else None}
            for nome, tarefas in (("ml", ml), ("loja", loja)) for t in tarefas]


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


def validar_resultado(fila: str, d: object) -> str | None:
    """Recusa AQUI o que o DaVinci recusaria depois de a abertura já estar feita na tela (a
    tarefa voltaria para a fila em 30 minutos e seria aberta de novo)."""
    if not isinstance(d, dict) or not d.get("mensagem_id") or not isinstance(d.get("ok"), bool):
        return "o JSON precisa de mensagem_id e de ok (true ou false)"
    extras = set(d) - PERMITIDOS[fila]
    if extras:
        return f"campos que a fila `{fila}` não conhece: {sorted(extras)}"
    if d["ok"]:
        if d.get("parado") or d.get("erro"):
            return "ok=true não leva erro nem parado"
        if fila == "ml" and not re.fullmatch(r"\d{6,12}", str(d.get("consulta") or "")):
            return "ok=true no ML precisa do nº da consulta (só dígitos, 6 a 12)"
        if fila == "loja":
            if not (d.get("protocolo") and (d.get("resumo") or "").strip()):
                return "ok=true na loja precisa de protocolo e resumo"
            if not PROTOCOLO_TELA.match(str(d["protocolo"]).strip()):
                return "protocolo: só letras, números, . _ / - (4 a 40), sem espaço"
            if len(d["resumo"]) > 600:
                return "resumo passa de 600 letras"
    else:
        if not (d.get("erro") or "").strip():
            return 'ok=false precisa de erro ("humano: <o que viu>" manda para uma pessoa)'
        if d.get("parado") not in (None, "captcha", "login"):
            return 'parado: "captcha" ou "login"'
    return validar_conversa(d.get("conversa"))


def validar_novo(d: object) -> str | None:
    """As mesmas regras do DaVinci para criar um chamado, conferidas antes de sair daqui."""
    if not isinstance(d, dict):
        return "o pedido de criação é um objeto JSON"
    extras = set(d) - CAMPOS_NOVO
    if extras:
        return f"campos desconhecidos: {sorted(extras)}"
    if not str(d.get("pedido") or "").strip():
        return "falta o pedido (nº do Bling ou da loja)"
    if d.get("origem") not in ORIGENS:
        return f"origem tem de ser uma de {ORIGENS}"
    if not 5 <= len(str(d.get("motivo") or "").strip()) <= 160:
        return "motivo: 5 a 160 letras, dizendo por que este chamado existe"
    if not 30 <= len(str(d.get("texto") or "").strip()) <= 4000:
        return "texto: a abertura inteira, de 30 a 4000 letras"
    if d.get("a_pedido_de") is not None and d["a_pedido_de"] not in QUEM_PEDE:
        return f"a_pedido_de: só {QUEM_PEDE} (pedido de outra pessoa é recado, não ordem: deixe sem)"
    if d.get("refund_id") is not None and not re.match(r"^[0-9a-fA-F-]{36}$", str(d["refund_id"])):
        return "refund_id: o id da linha do Reembolso, como veio em `achados`"
    return None


def resumo_achados(a: dict) -> dict:
    """O começo do `achados`: quanto há em cada fonte, para caber numa linha do relatório."""
    return {"reembolso_sem_chamado": a.get("reembolso_total", 0),
            "prejuizo_sem_chamado": a.get("reembolso_prejuizo", 0),
            "aberturas_paradas": len(a.get("aberturas_paradas") or []),
            "ouvidoria_abertas": len(a.get("ouvidoria") or []),
            "avaliacoes_baixas": len(a.get("avaliacoes") or []),
            # 18/12/2026: a cobrança da devolução por peça que nunca foi à plataforma. Não sai
            # com `visto`: sai quando a cobrança é gravada no caso (com a conversa) ou decidida.
            "cobrancas_sem_envio": a.get("cobrancas_total", 0),
            "valor_a_cobrar": a.get("cobrancas_valor", 0)}


def tirar_vistos(achados: dict, vistos: dict) -> tuple[dict, int]:
    """Tira das listas o que já tem conclusão anotada (`visto`). Devolve as listas e quantos saíram:
    o mesmo achado não é pensado de novo a cada rodada."""
    limpo, fora = dict(achados), 0
    for lista, chave in CHAVES_ACHADO.items():
        ficam = [x for x in achados.get(lista) or [] if str(x.get(chave)) not in vistos]
        fora += len(achados.get(lista) or []) - len(ficam)
        limpo[lista] = ficam
    return limpo, fora


def _ler(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return {}


def _gravar(p: Path, dados: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dados, ensure_ascii=False, indent=1))


def _bin(cfg: dict[str, str], rota: str, data: bytes | None = None, tipo: str | None = None) -> bytes:
    headers = {"X-Agent-Token": cfg["DAVINCI_CEREBRO_TOKEN"], "User-Agent": "davinci-gerente-de-chamados/1"}
    if tipo:
        headers["Content-Type"] = tipo
    req = urllib.request.Request(  # noqa: S310 — endereço do .env
        f"{cfg['DAVINCI_URL'].rstrip('/')}/api/chamados/agent/{rota}",
        data=data, headers=headers, method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as r:  # noqa: S310
            return r.read()
    except urllib.error.HTTPError as e:
        sys.exit(f"DaVinci respondeu {e.code} em {rota}: {e.read().decode(errors='replace')[:300]}")
    except urllib.error.URLError as e:
        sys.exit(f"não alcancei o DaVinci: {e.reason}")


def _filas(cfg: dict[str, str]) -> list[dict]:
    return juntar(_post(cfg, "abrir-ml/fila", {}).get("tarefas") or [],
                  _post(cfg, "abrir-loja/fila", {}).get("tarefas") or [])


def cmd_fila(cfg: dict[str, str], _a: argparse.Namespace) -> None:
    print(json.dumps(_filas(cfg), ensure_ascii=False, indent=1))


def cmd_achados(cfg: dict[str, str], a: argparse.Namespace) -> None:
    achados = _post(cfg, "achados", {"dias": a.dias, "limite": a.limite})
    if not a.todos:
        achados, fora = tirar_vistos(achados, _ler(VISTOS))
    else:
        fora = 0
    print(json.dumps({"resumo": {**resumo_achados(achados), "ja_concluidos_fora_da_lista": fora}, **achados},
                     ensure_ascii=False, indent=1))


def cmd_visto(_cfg_: dict[str, str], a: argparse.Namespace) -> None:
    nota = a.nota.strip()
    if len(nota) < 10:
        sys.exit("a nota diz o que você concluiu e por quê (10 letras ou mais). Nada foi anotado.")
    vistos = _ler(VISTOS)
    vistos[a.id.strip()] = {"quando": datetime.now(BRASILIA).isoformat(timespec="seconds"), "nota": nota[:300]}
    VISTOS.parent.mkdir(parents=True, exist_ok=True)
    VISTOS.write_text(json.dumps(vistos, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"anotado": a.id.strip(), "nota": nota[:300]}, ensure_ascii=False))


def cmd_novo(cfg: dict[str, str], a: argparse.Namespace) -> None:
    try:
        d = json.loads(a.json)
    except ValueError as e:
        sys.exit(f"JSON inválido: {e}")
    erro = validar_novo(d)
    if erro:
        sys.exit(f"recusado: {erro}. Nada foi criado.")
    if a.ensaio:
        print(json.dumps({"ensaio": True, "passaria_aqui": True, "criaria": d,
                          "falta": "o DaVinci ainda confere o pedido, a guarda, o chamado repetido e o teto"},
                         ensure_ascii=False))
        return
    novo = _post(cfg, "novo", {k: v for k, v in d.items() if v is not None})
    FEITAS.parent.mkdir(parents=True, exist_ok=True)
    with FEITAS.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"quando": datetime.now(BRASILIA).isoformat(timespec="seconds"), "criado": novo,
                            "motivo": d["motivo"]}, ensure_ascii=False) + "\n")
    passo = ("já está na fila do ML: `abrir.py fila` e `pegar --mensagem`" if novo.get("fila") == "ml"
             else "abra na tela da loja e grave o protocolo com `trabalho.py decidir` (protocolo e conversa)")
    print(json.dumps({**novo, "proximo_passo": passo}, ensure_ascii=False))


def cmd_provas(cfg: dict[str, str], a: argparse.Namespace) -> None:
    casos = _post(cfg, "caso", {"chamado_id": a.id}).get("chamados") or []
    if not casos:
        sys.exit("chamado não encontrado")
    caso = casos[0]
    pasta = PASTA / "tmp" / re.sub(r"[^0-9A-Za-z_-]", "", str(caso.get("pedido_bling") or a.id))[:40]
    pasta.mkdir(parents=True, exist_ok=True)
    abertura = {str(x) for x in caso.get("anexos_abertura") or []}
    baixados = []
    for n, an in enumerate(caso.get("anexos") or [], 1):
        tipo = (an.get("content_type") or "").lower()
        da_abertura = str(an["id"]) in abertura
        if not tipo.startswith(("image/", "video/")) or not (da_abertura or a.todas):
            continue
        conteudo = _bin(cfg, f"anexos/{an['id']}")
        arq = pasta / f"{n:02d}{_EXT.get(tipo, '')}"
        arq.write_bytes(conteudo)
        baixados.append({"arquivo": str(arq), "tipo": tipo, "bytes": len(conteudo), "da_abertura": da_abertura,
                         "quando": an.get("created_at")})
    print(json.dumps(baixados, ensure_ascii=False, indent=1))


def cmd_pegar(cfg: dict[str, str], a: argparse.Namespace) -> None:
    tarefa = next((t for t in _filas(cfg) if str(t["mensagem_id"]) == a.mensagem), None)
    if tarefa is None:
        sys.exit("esta abertura não está na fila (alguém já pegou ou já foi aberta): pule. Nada foi feito.")
    if tarefa["espera"]:
        sys.exit(f"agora não: {tarefa['espera']}. Nada foi feito.")
    fila = tarefa["fila"]
    try:
        pega = _post(cfg, f"abrir-{fila}/pegar", {"mensagem_id": a.mensagem})
    except SystemExit as e:
        if "ia_nao_abre_ml" in str(e):
            sys.exit("o cadastro do gerente não tem a chave \"abre no ML\" ligada: quem liga é o Marco ou o "
                     "Eduardo. Avise e pule esta abertura. Nada foi feito.")
        if "abertura_fora_da_fila" in str(e):
            sys.exit("alguém pegou esta abertura agora há pouco: pule. Nada foi feito.")
        raise
    pegas = _ler(PEGAS)
    pegas[a.mensagem] = {"fila": fila, "chamado_id": str(pega.get("chamado_id") or tarefa["chamado_id"]),
                         "pedido_bling": pega.get("pedido_bling"), "quando": time.time()}
    _gravar(PEGAS, pegas)
    print(json.dumps({"fila": fila, **pega}, ensure_ascii=False, indent=1, default=str))


def cmd_resultado(cfg: dict[str, str], a: argparse.Namespace) -> None:
    try:
        d = json.loads(a.json or "")
    except ValueError as e:
        sys.exit(f"JSON inválido: {e}")
    pegas = _ler(PEGAS)
    minha = pegas.get(str(d.get("mensagem_id"))) if isinstance(d, dict) else None
    if not minha:
        sys.exit("esta abertura não foi pega por mim (`abrir.py pegar` primeiro). Nada foi gravado.")
    erro = validar_resultado(minha["fila"], d)
    if erro:
        sys.exit(f"resultado recusado: {erro}. Corrija e mande de novo (nada foi gravado).")
    resposta = _post(cfg, f"abrir-{minha['fila']}/resultado", d)
    FEITAS.parent.mkdir(parents=True, exist_ok=True)
    with FEITAS.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"quando": datetime.now().astimezone().isoformat(timespec="seconds"),
                            "fila": minha["fila"], "resultado": d}, ensure_ascii=False) + "\n")
    pegas.pop(str(d["mensagem_id"]), None)
    _gravar(PEGAS, pegas)
    print(json.dumps({"ok": True, "resposta": resposta}, ensure_ascii=False, default=str))


def cmd_print(cfg: dict[str, str], a: argparse.Namespace) -> None:
    minha = _ler(PEGAS).get(a.mensagem)
    chamado_id = a.id or (minha or {}).get("chamado_id")
    if not chamado_id:
        sys.exit("diga o --id do chamado (esta abertura não está entre as que eu peguei)")
    arq = Path(a.arquivo).expanduser()
    if not arq.is_file():
        sys.exit(f"print não encontrado: {arq}")
    fronteira = f"----davinci{int(time.time() * 1000)}"
    partes = [f'--{fronteira}\r\nContent-Disposition: form-data; name="{nome}"\r\n\r\n{valor}\r\n'.encode()
              for nome, valor in (("chamado_id", chamado_id), ("mensagem_id", a.mensagem))]
    tipo = "image/png" if arq.suffix.lower() == ".png" else "image/jpeg"
    partes.append(f'--{fronteira}\r\nContent-Disposition: form-data; name="file"; filename="{arq.name}"\r\n'
                  f"Content-Type: {tipo}\r\n\r\n".encode())
    partes.append(arq.read_bytes())
    partes.append(f"\r\n--{fronteira}--\r\n".encode())
    print(_bin(cfg, "anexo", b"".join(partes), f"multipart/form-data; boundary={fronteira}").decode(errors="replace"))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fila", help="aberturas esperando (ML e Shopee/TikTok). Só lê")
    pv = sub.add_parser("provas", help="baixa as fotos e vídeos da abertura para tmp/<pedido>/. Só lê")
    pv.add_argument("--id", required=True, help="chamado_id (vem na fila)")
    pv.add_argument("--todas", action="store_true", help="todas as provas do caso, não só as da abertura")
    pg = sub.add_parser("pegar", help="FASE agir: reserva a abertura por 30 minutos")
    pg.add_argument("--mensagem", required=True, help="mensagem_id (vem na fila)")
    rs = sub.add_parser("resultado", help="FASE agir: abriu (protocolo) ou não abriu (erro)")
    rs.add_argument("--json", required=True, help="o resultado em JSON, numa linha")
    pr = sub.add_parser("print", help="FASE agir: guarda no caso o print da confirmação")
    pr.add_argument("--mensagem", required=True)
    pr.add_argument("--arquivo", required=True)
    pr.add_argument("--id", help="chamado_id, se a abertura não foi pega por este script")
    ac = sub.add_parser("achados", help="o que devia ter chamado e não tem, e o que travou. Só lê")
    ac.add_argument("--dias", type=int, default=45, help="até quantos dias atrás olhar o Reembolso (1 a 120)")
    ac.add_argument("--limite", type=int, default=60, help="quantos de cada fonte (1 a 200)")
    ac.add_argument("--todos", action="store_true", help="inclui o que você já concluiu com `visto`")
    vs = sub.add_parser("visto", help="anota o que concluiu de um achado; ele sai da lista. Só nesta pasta")
    vs.add_argument("--id", required=True, help="refund_id, chamado_id ou avaliacao_id, como veio em `achados`")
    vs.add_argument("--nota", required=True, help="o que concluiu e por quê")
    nv = sub.add_parser("novo", help="FASE agir: cria o chamado no DaVinci (só com a guarda e ligado)")
    nv.add_argument("--json", required=True, help="o pedido de criação em JSON, numa linha")
    nv.add_argument("--ensaio", action="store_true", help="confere e para antes do DaVinci (qualquer fase)")
    a = p.parse_args()
    recusa = fora_da_fase(tela_fase.fase(), a.cmd, getattr(a, "ensaio", False))
    if recusa:
        sys.exit(recusa)
    {"fila": cmd_fila, "provas": cmd_provas, "pegar": cmd_pegar, "resultado": cmd_resultado,
     "print": cmd_print, "achados": cmd_achados, "novo": cmd_novo, "visto": cmd_visto}[a.cmd](_cfg(), a)


if __name__ == "__main__":
    main()
