#!/usr/bin/env python3
"""Porta de leitura dos gerentes do OpenBot no DaVinci (Eduardo, 14/12/2026). Só leitura.

    python3 porta.py senha                                # sorteia a senha e mostra só a digital
    python3 porta.py eu                                   # quem sou, minhas áreas e meus robôs
    python3 porta.py ocorrencias [--status abertas|fechadas|todas] [--robo CHAVE] [--pessoa] [--dias 7]
    python3 porta.py robos                                # os robôs das minhas áreas e a saúde deles
    python3 porta.py robo vigia_importacao                # um robô e as últimas rodadas dele
    python3 porta.py jobs [--horas 24]                    # trabalhos do sistema que falharam
    python3 porta.py alertas [--dias 7] [--todos]         # avisos do sino (sem --todos, só os não lidos)
    python3 porta.py tarefas [--inativas]                 # as tarefas do Gerente
    python3 porta.py resumo [--dias 3] [--so-erro]        # o Resumo do Gerente

As listas aceitam `--area` (uma das suas) e, menos `robos` e `tarefas`, `--limite`. A saída é o
JSON do DaVinci; `cortado: true` quer dizer que há mais do que veio.

Este arquivo é um só para todos os gerentes, mas a senha é de cada um: ela fica no `.env`
(DAVINCI_GERENTE_TOKEN) da pasta do agente, que vem de DAVINCI_GERENTE_DIR (ou de
DAVINCI_CEREBRO_DIR, que o gerente de chamados já usa). Sem a pasta ele não roda: cair na pasta
deste arquivo faria todos dividirem uma senha. A senha nunca aparece na tela, nem em erro.

Só faz GET em /api/gerente-agente. Não existe aqui comando que grave, responda ou decida.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import secrets
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CHAVE = "DAVINCI_GERENTE_TOKEN"
URL_PADRAO = "https://app.hadken.com"
ONDE_CADASTRA = "Cadastros › Usuários › Tarefas › Gerentes do OpenBot"

# O que a API explica por código (o resto sai com o corpo da resposta).
ERROS_POR_CODIGO = {
    "area_nao_permitida": "essa área não é sua. As suas estão em `porta.py eu`",
    "robo_nao_encontrado": "esse robô não existe ou não é das suas áreas. A lista está em `porta.py robos`",
}
ERROS_POR_STATUS = {
    401: (f"a senha não vale (errada ou revogada). Confira se a digital de `porta.py senha` está em "
          f"{ONDE_CADASTRA}"),
    403: "o DaVinci não deixou (sem permissão)",
    404: "o DaVinci não conhece esse endereço (a porta ainda não foi publicada, ou DAVINCI_URL está errada)",
    429: "muitas chamadas, espere um minuto",
}


class _SemRedirecionar(urllib.request.HTTPRedirectHandler):
    """O urllib repete os cabeçalhos no endereço novo: a senha iria junto para outro lugar."""

    def redirect_request(self, *_a, **_k):  # noqa: ANN002, ANN003, ANN201
        return None


def _pasta() -> Path:
    """A pasta DO AGENTE. Nunca a deste arquivo, que é a mesma para todos."""
    dita = (os.environ.get("DAVINCI_GERENTE_DIR") or os.environ.get("DAVINCI_CEREBRO_DIR") or "").strip()
    if not dita:
        sys.exit("defina DAVINCI_GERENTE_DIR com a SUA pasta (a do seu `.env`). "
                 "A pasta deste programa é de todos os gerentes e não serve.")
    pasta = Path(dita).expanduser().resolve()
    if not pasta.is_dir():
        sys.exit(f"a pasta do agente não existe: {pasta}")
    # Pela pasta de verdade, não pelo texto: no Mac, "Porta" e "porta" são a mesma.
    if pasta.samefile(Path(__file__).resolve().parent):
        sys.exit("DAVINCI_GERENTE_DIR está na pasta deste programa, que é de todos os gerentes: use a SUA pasta.")
    return pasta


def _cfg(env: Path) -> dict[str, str]:
    """O `.env` da pasta do agente, com a variável de ambiente valendo por cima."""
    cfg: dict[str, str] = {}
    if env.exists():
        for linha in env.read_text(encoding="utf-8").splitlines():
            if "=" in linha and not linha.lstrip().startswith("#"):
                k, v = linha.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("DAVINCI_URL", CHAVE):
        if os.environ.get(k, "").strip():
            cfg[k] = os.environ[k].strip()
    return cfg


def criar_senha(env: Path) -> None:
    """Sorteia a senha no computador do agente e mostra só a digital dela (sha256)."""
    if env.exists():
        env.chmod(stat.S_IRUSR | stat.S_IWUSR)
    cfg = _cfg(env)
    senha = cfg.get(CHAVE, "")
    if senha:
        do_ambiente = os.environ.get(CHAVE, "").strip()
        onde = f"a variável de ambiente {CHAVE}" if do_ambiente else f"a linha {CHAVE} de {env}"
        print(f"a senha já existe ({onde}): não troquei.")
        print(f"Para trocar: revogue a antiga em {ONDE_CADASTRA}, apague {onde} e rode `porta.py senha` de novo.")
    else:
        senha = secrets.token_urlsafe(48)
        novas = [f"{CHAVE}={senha}"]
        if not cfg.get("DAVINCI_URL"):
            novas.insert(0, f"DAVINCI_URL={URL_PADRAO}")
        antes = env.read_text(encoding="utf-8") if env.exists() else ""
        # Só acrescenta (o `.env` pode ter outras senhas) e já nasce fechado para o dono.
        with open(os.open(env, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
            f.write(("\n" if antes and not antes.endswith("\n") else "") + "\n".join(novas) + "\n")
        print(f"senha criada em {env}")
    print("digital (sha256): " + hashlib.sha256(senha.encode()).hexdigest())
    print(f"Cole a digital em {ONDE_CADASTRA}, com o nome e as áreas do agente. "
          "Ela não permite descobrir a senha; a senha não se copia nem se manda a ninguém.")


def _explicar(e: urllib.error.HTTPError) -> str:
    """A resposta de erro do DaVinci numa frase."""
    if 300 <= e.code < 400:
        return f"o DaVinci mandou para outro endereço ({e.code}) e a senha não vai junto: confira DAVINCI_URL"
    if e.code >= 500:
        return f"o DaVinci está fora do ar ou em publicação ({e.code}): tente de novo em alguns minutos"
    corpo = e.read().decode(errors="replace")
    try:
        detalhe = json.loads(corpo).get("detail")
    except (ValueError, AttributeError):
        detalhe = None
    codigo = detalhe.get("code") if isinstance(detalhe, dict) else None
    frase = ERROS_POR_CODIGO.get(codigo or "") or ERROS_POR_STATUS.get(e.code)
    return f"{frase} ({e.code})" if frase else f"o DaVinci respondeu {e.code}: {corpo[:300]}"


def ler(env: Path, rota: str, filtros: dict[str, object]) -> object:
    """GET em /api/gerente-agente/<rota>. Qualquer erro sai em português, sem a senha."""
    cfg = _cfg(env)
    senha = cfg.get(CHAVE, "")
    if not senha:
        sys.exit(f"sem {CHAVE} em {env} (rode `porta.py senha`)")
    if not re.fullmatch(r"[\x21-\x7e]+", senha):  # não cabe no cabeçalho, e o erro do Python a mostraria
        sys.exit(f"{CHAVE} tem espaço ou letra que não pode: apague a linha do .env e rode `porta.py senha`")
    base = (cfg.get("DAVINCI_URL") or URL_PADRAO).rstrip("/")
    partes = urllib.parse.urlsplit(base)
    if partes.scheme != "https" and not (partes.scheme == "http" and partes.hostname in ("127.0.0.1", "localhost")):
        sys.exit("DAVINCI_URL tem que começar com https:// (sem isso a senha iria aberta pela rede)")
    # Booleano vira true/false; filtro não dito não vai, e vale o padrão da API.
    consulta = urllib.parse.urlencode(
        {k: str(v).lower() if isinstance(v, bool) else v for k, v in filtros.items() if v is not None})
    req = urllib.request.Request(  # noqa: S310 — endereço do .env
        f"{base}/api/gerente-agente/{rota}" + (f"?{consulta}" if consulta else ""),
        headers={"Accept": "application/json", "X-Gerente-Token": senha, "User-Agent": "davinci-gerente-porta/1"},
        method="GET",
    )
    try:
        with urllib.request.build_opener(_SemRedirecionar).open(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(_explicar(e).replace(senha, "***"))
    except ValueError:
        sys.exit("a resposta não veio em JSON: confira DAVINCI_URL")
    except (OSError, http.client.HTTPException) as e:  # sem rede, demorou demais, caiu no meio
        motivo = getattr(e, "reason", None) or e
        sys.exit(f"não alcancei o DaVinci: {motivo}".replace(senha, "***"))


def _entre(minimo: int, maximo: int):  # noqa: ANN202
    """Número dentro do que a API aceita; fora disso nem chama."""
    def numero(texto: str) -> int:
        if not texto.isdecimal() or not minimo <= int(texto) <= maximo:
            raise argparse.ArgumentTypeError(f"use um número de {minimo} a {maximo}")
        return int(texto)
    return numero


def _comandos() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True, metavar="comando")

    def lista(nome: str, ajuda: str, limite: int | None = None) -> argparse.ArgumentParser:
        c = sub.add_parser(nome, help=ajuda)
        c.add_argument("--area", help="só uma das suas áreas")
        if limite:
            c.add_argument("--limite", dest="limit", type=_entre(1, limite), help=f"até {limite}")
        return c

    sub.add_parser("senha", help="cria a senha deste agente e mostra só a digital")
    sub.add_parser("eu", help="nome, áreas e robôs deste agente")
    o = lista("ocorrencias", "ocorrências da Ouvidoria", 500)
    o.add_argument("--status", choices=("abertas", "fechadas", "todas"))
    o.add_argument("--robo", help="a chave do robô")
    o.add_argument("--pessoa", dest="precisa_pessoa", action="store_const", const=True,
                   help="só as que precisam de pessoa")
    o.add_argument("--dias", type=_entre(1, 60), help="só para as fechadas")
    lista("robos", "robôs das suas áreas")
    r = sub.add_parser("robo", help="um robô e as últimas rodadas")
    r.add_argument("chave")
    j = lista("jobs", "trabalhos do sistema que falharam", 200)
    j.add_argument("--horas", type=_entre(1, 168))
    a = lista("alertas", "avisos do sino", 300)
    a.add_argument("--dias", type=_entre(1, 60))
    a.add_argument("--todos", dest="so_nao_lidos", action="store_const", const=False, help="também os já lidos")
    t = lista("tarefas", "tarefas do Gerente")
    t.add_argument("--inativas", action="store_const", const=True, help="também as desligadas")
    s = lista("resumo", "o Resumo do Gerente", 1000)
    s.add_argument("--dias", type=_entre(1, 30))
    s.add_argument("--so-erro", dest="so_erro", action="store_const", const=True)
    return p


def main() -> None:
    filtros = vars(_comandos().parse_args())
    cmd = filtros.pop("cmd")
    env = _pasta() / ".env"
    if cmd == "senha":
        criar_senha(env)
        return
    rota = {"jobs": "jobs-falhos"}.get(cmd, cmd)
    if cmd == "robo":
        rota = "robos/" + urllib.parse.quote(filtros.pop("chave"), safe="")
    print(json.dumps(ler(env, rota, filtros), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
