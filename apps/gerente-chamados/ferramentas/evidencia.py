#!/usr/bin/env python3
"""Porteiro do `shopee_evidencia.mjs` (Upload Evidence da Shopee), que é o da IA de Chamado, sem
mudança. Marco, 15/12/2026: "veja oq falta pra estar 100% igual ao robo de chamado de hj".

    python3 ferramentas/evidencia.py conferir --ws WS --pedido X               # olha. Fase olhar ou agir
    python3 ferramentas/evidencia.py fotos    --ws WS --pedido X --pasta DIR   # olha. Fase olhar ou agir
    python3 ferramentas/evidencia.py enviar   --ws WS --pedido X --arquivos a.jpg,b.jpg [--print P.png] [--de-verdade]

`enviar` abre a janela "Enviar Prova" e anexa: só na fase `agir`, mesmo no ensaio (sem
`--de-verdade` ele anexa, confere e sai por "Voltar", sem enviar). O `WS` vem de
`ferramentas/tela <perfil> ws`. Passo a passo: `ABRIR-CHAMADOS.md`, "Evidência pedida".
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import tela_fase

OLHAM = {"conferir", "fotos"}


def permitido(fase: str, cmd: str) -> tuple[bool, str]:
    if cmd in OLHAM:
        return (fase in {"olhar", "agir"}, "olhar a tela da loja só nas fases `olhar` e `agir`")
    if cmd == "enviar":
        return (fase == "agir", "`enviar` anexa prova na disputa da Shopee: só na fase `agir`, "
                                "com a ordem do Marco ou do Eduardo")
    return False, "comandos: conferir, fotos, enviar"


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    fase = tela_fase.fase()
    pode, motivo = permitido(fase, cmd)
    if not pode:
        sys.exit(f"FORA DA FASE ({fase}): {motivo}. Nada foi feito na tela.")
    pasta = os.environ.get("DAVINCI_CEREBRO_DIR")
    if not pasta:
        sys.exit("defina DAVINCI_CEREBRO_DIR com a SUA pasta (a do `.env`). Nada foi feito na tela.")
    env = dict(os.environ, DAVINCI_CEREBRO_DIR=str(Path(pasta).expanduser()))
    base = tela_fase.BASE
    if not env.get("PUPPETEER_DIR") and (base / "node_modules" / "puppeteer-core").exists():
        env["PUPPETEER_DIR"] = str(base / "node_modules")
    env["PATH"] = env.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin"
    node = shutil.which("node", path=env["PATH"])
    if not node:
        sys.exit("ERRO: não achei o `node` neste computador.")
    os.chdir(env["DAVINCI_CEREBRO_DIR"])
    os.execve(node, [node, str(base / "ferramentas" / "shopee_evidencia.mjs"), *sys.argv[1:]], env)


if __name__ == "__main__":
    main()
