#!/usr/bin/env python3
"""Cria a senha do gerente de chamados NESTE computador e mostra só a digital dela.

    python3 ferramentas/criar_senha.py

A senha é sorteada aqui, gravada em `.env` (DAVINCI_CEREBRO_TOKEN, arquivo só do
dono) e nunca aparece na tela. O que sai é a digital (sha256), que não permite
descobrir a senha: é ela que entra no cadastro do DaVinci (`chamados_cerebros`).
Se já existe senha no `.env`, não troca: mostra a digital da que está lá.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import stat
from pathlib import Path

PASTA = Path(os.environ.get("DAVINCI_CEREBRO_DIR") or Path(__file__).resolve().parents[1])
ENV = PASTA / ".env"
CHAVE = "DAVINCI_CEREBRO_TOKEN"


def main() -> None:
    linhas = ENV.read_text().splitlines() if ENV.exists() else []
    senha = next((l.split("=", 1)[1].strip() for l in linhas if l.startswith(f"{CHAVE}=")), "")
    nova = not senha
    if nova:
        senha = secrets.token_urlsafe(48)
        linhas += ["DAVINCI_URL=https://app.hadken.com", f"{CHAVE}={senha}"]
        PASTA.mkdir(parents=True, exist_ok=True)
        ENV.write_text("\n".join(linhas) + "\n")
    ENV.chmod(stat.S_IRUSR | stat.S_IWUSR)
    print(("senha criada" if nova else "senha já existia") + f" em {ENV}")
    print("digital (sha256): " + hashlib.sha256(senha.encode()).hexdigest())


if __name__ == "__main__":
    main()
