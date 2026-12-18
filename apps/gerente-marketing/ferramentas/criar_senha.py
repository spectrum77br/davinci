#!/usr/bin/env python3
"""Sorteia a senha do Gerente de Marketing no portal dos criativos do DaVinci.

A senha nasce NESTE computador, vai para o .env da pasta do agente (só o dono
lê) e nunca aparece na tela, no chat nem em relatório. O que aparece é a
DIGITAL dela (sha256), que não permite descobrir a senha: é a digital que uma
pessoa leva para o DaVinci.

  DAVINCI_GERENTE_DIR="<pasta do agente>" python3 criar_senha.py
  DAVINCI_GERENTE_DIR="<pasta do agente>" python3 criar_senha.py --gerente

São DUAS senhas, uma para cada porta do DaVinci:
- sem nada: a do portal dos criativos (DAVINCI_PORTAL_TOKEN), para ler roteiros e entregar vídeo.
  A digital dela vai para o servidor, na lista das equipes, com o nome OpenBot.
- com --gerente: a da porta dos gerentes (DAVINCI_GERENTE_TOKEN), que o plantão usa para ver a
  vaga, os pendentes e aprovar. A digital dela é colada em Cadastros › Usuários › Tarefas ›
  Gerentes do OpenBot, com a área Marketing.

Se a senha já existe, nada é trocado: o programa só mostra a digital de novo.
Para trocar: uma pessoa revoga a digital antiga no DaVinci, apaga a linha da senha
no .env e roda de novo.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fase as porteiro  # noqa: E402

CHAVE = "DAVINCI_PORTAL_TOKEN"
CHAVE_GERENTE = "DAVINCI_GERENTE_TOKEN"  # o mesmo nome que a porta dos gerentes (porta.py) usa
URL_PADRAO = "https://app.hadken.com"


def ler_env(arquivo: Path) -> dict[str, str]:
    dados: dict[str, str] = {}
    try:
        linhas = arquivo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return dados
    for linha in linhas:
        chave, sep, valor = linha.partition("=")
        if sep and chave.strip() and not chave.strip().startswith("#"):
            dados[chave.strip()] = valor.strip().strip('"').strip("'")
    return dados


def digital(senha: str) -> str:
    return hashlib.sha256(senha.encode("utf-8")).hexdigest()


def main(argv: list[str] | None = None) -> int:
    pedidos = sys.argv[1:] if argv is None else argv
    estranhos = [x for x in pedidos if x != "--gerente"]
    if estranhos:
        print(f"Não conheço: {' '.join(estranhos)}. Use sem nada (portal) ou com --gerente.", file=sys.stderr)
        return 2
    gerente = "--gerente" in pedidos
    chave = CHAVE_GERENTE if gerente else CHAVE
    qual = "da porta dos gerentes" if gerente else "do portal dos criativos"
    arquivo = porteiro.pasta_agente() / ".env"
    dados = ler_env(arquivo)
    nova = chave not in dados or not dados[chave]
    if nova:
        senha = secrets.token_hex(32)
        acrescimo = ""
        if "DAVINCI_URL" not in dados:
            acrescimo += f"DAVINCI_URL={URL_PADRAO}\n"
        acrescimo += f"{chave}={senha}\n"
        antigo = arquivo.read_text(encoding="utf-8") if arquivo.exists() else ""
        if antigo and not antigo.endswith("\n"):
            antigo += "\n"
        # Cria já fechado (600): o arquivo nunca existe aberto, nem por um instante.
        fd = os.open(arquivo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as arq:
            arq.write(antigo + acrescimo)
        os.chmod(arquivo, 0o600)
    else:
        senha = dados[chave]
    print(f"Senha {qual} criada agora." if nova else f"A senha {qual} já existia; nada foi trocado.")
    print("Ela está no .env da pasta do agente e não aparece aqui.")
    print(f"digital (sha256): {digital(senha)}")
    if gerente:
        print("Leve SÓ a digital: ela é colada em Cadastros › Usuários › Tarefas › Gerentes do OpenBot, com a área Marketing.")
    else:
        print("Leve SÓ a digital para o Marco. Nunca copie a senha.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
