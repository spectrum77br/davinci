#!/usr/bin/env python3
"""Porteiro do `tela` do gerente de chamados: o que pode na tela da loja em cada fase.

O `tela.mjs` é o da IA de Chamado, sem mudança: ele lê e também mexe (clica, escreve,
anexa). Enquanto o gerente só olha, este porteiro recusa o que mexe, antes de chegar
ao navegador.

`FASE.txt` (na pasta acima de `ferramentas/`), primeira linha que não é comentário:

  ler    não abre loja nenhuma (só o DaVinci)
  olhar  abre a loja e lê: estado, aba, ir, texto, foto, campos, captcha, vivo, e
         `clicar` em texto que não seja de ação (aba, filtro, "ver detalhes")
  agir   tudo (responder e abrir chamado): só com a ordem do Marco ou do Eduardo

Sem `FASE.txt` vale `ler`. Quem muda o `FASE.txt` é o Marco ou o Eduardo.

O computador do OpenBot não é o da IA de Chamado (Marco, 14/12/2026): `tmp/` e
`estado/` ficam em `DAVINCI_CEREBRO_DIR` (a pasta do agente), e o `puppeteer-core`
vem de `PUPPETEER_DIR` ou de `node_modules/` ao lado de `ferramentas/`.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import unicodedata
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
LER = {"estado", "aba", "ir", "texto", "foto", "campos", "captcha", "vivo"}
ARQUIVOS = {"entrada", "encolher"}  # perfil "-": lista e faz cópia menor em tmp/
ENTRADA = "fotos e videos subir chamado"  # o mesmo nome que o tela.mjs usa
# Texto de botão que é ação (envia, abre, aceita, paga…). Sem acento, minúsculo.
ACAO = re.compile(
    r"envi|send|submit|confirm|aceit|accept|recus|reject|rejeit|recorr|apel|appeal|contest|"
    r"reembolsar|devolver|refund\b|cancel|exclu|delet|apag|remov|salv|save|public|pagar|\bpay|"
    r"conclu|finaliz|encerr|aprov|approv|\babrir|\bopen\b|iniciar|\bstart|criar|create|"
    r"\bnov[oa]\b|\bnew\b|e-?mail|fale conosco|falar com|atendente|humano|\bchat|"
    r"preciso de ajuda|upload|anex|adicionar|\badd\b|respond|reply|resgat|reivindic|escal|"
    r"solicit|request|\bsim\b|\byes\b|\bok\b|continuar|proxim|\bnext\b"
)


def _plano(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def fase(base: Path = BASE) -> str:
    try:
        for linha in (base / "FASE.txt").read_text().splitlines():
            linha = linha.strip().lower()
            if linha and not linha.startswith("#"):
                return linha if linha in {"ler", "olhar", "agir"} else "ler"
    except OSError:
        pass
    return "ler"


def permitido(f: str, perfil: str, cmd: str, args: list[str]) -> tuple[bool, str]:
    """(pode?, motivo da recusa). Regra única, usada pelo teste."""
    if f == "agir":
        return True, ""
    if f != "olhar":
        return False, "fase `ler`: o gerente ainda não abre loja; trabalhe pelo DaVinci (`ler_casos.py`)"
    if perfil == "-":
        return (True, "") if cmd in ARQUIVOS else (False, f"`{cmd}` baixa ou apaga arquivo: só na fase `agir`")
    if cmd in LER:
        if cmd == "ir" and not re.match(r"https?://", (args or [""])[0]):
            return False, "`ir` só aceita endereço http(s)"
        return True, ""
    if cmd == "clicar":
        alvo = _plano(" ".join(args))
        achou = ACAO.search(alvo)
        if not achou:
            return True, ""
        return False, (f"o clique em \"{' '.join(args)[:60]}\" parece ação (\"{achou.group(0).strip()}\"). "
                       "Para navegar use `ir <endereço>`; para agir, só na fase `agir`")
    return False, f"`{cmd}` mexe na tela (escreve, anexa, tecla, ponto, js, ws): só na fase `agir`"


def main() -> None:
    perfil, cmd, *args = (sys.argv[1:] + ["", ""])[:2] + sys.argv[3:]
    f = fase()
    pode, motivo = permitido(f, perfil, cmd, args)
    if not pode:
        sys.exit(f"FORA DA FASE ({f}): {motivo}. Nada foi feito na tela.")
    pasta = os.environ.get("DAVINCI_CEREBRO_DIR")
    if not pasta:
        sys.exit("FORA DA FASE: defina DAVINCI_CEREBRO_DIR com a SUA pasta (a do `.env`), para que "
                 "`tmp/` e `estado/` não caiam na pasta compartilhada. Nada foi feito na tela.")
    pasta = str(Path(pasta).expanduser())
    env = dict(os.environ, DAVINCI_CEREBRO_DIR=pasta)
    if not env.get("PUPPETEER_DIR") and (BASE / "node_modules" / "puppeteer-core").exists():
        env["PUPPETEER_DIR"] = str(BASE / "node_modules")
    env["PATH"] = env.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin"
    node = shutil.which("node", path=env["PATH"])
    if not node:
        sys.exit("ERRO: não achei o `node` neste computador (o `tela` precisa do Node 18 ou mais novo).")
    os.makedirs(os.path.join(pasta, "tmp"), exist_ok=True)
    os.makedirs(os.path.join(pasta, ENTRADA), exist_ok=True)  # onde a pessoa deixa foto e vídeo (PROVAS.md)
    os.chdir(pasta)
    os.execve(node, [node, str(BASE / "ferramentas" / "tela.mjs"), *sys.argv[1:]], env)


if __name__ == "__main__":
    main()
