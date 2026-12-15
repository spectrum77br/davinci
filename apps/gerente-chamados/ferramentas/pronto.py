#!/usr/bin/env python3
"""Está tudo pronto para o gerente assumir os chamados? Uma conferência que só lê.

Marco, 15/12/2026: "vai fazendo td q dar pra gente so ativar e o agente nosso comecara a criar
os chamados trabalhar nos chamados". Este script separa o que é FERRAMENTA (tem de estar ok
antes da ordem) do que é CHAVE (só o Marco ou o Eduardo viram, no dia):

    python3 ferramentas/pronto.py            # a lista inteira, em JSON
    python3 ferramentas/pronto.py --curto    # só o veredito e o que falta

Ferramenta: a senha do DaVinci responde, o AdsPower responde, o Node e o puppeteer-core estão
aqui, os manuais e as ferramentas do pacote estão na pasta, a pasta de entrada das provas existe.
Aviso (não impede ativar, mas limita): os dois programas do vídeo, MEGAcmd para baixar o link do
chamado e avconvert para encolher. Sem eles, vídeo só o que a pessoa deixar na pasta de entrada.
Também é aviso a busca de problemas (`abrir.py achados`): se o DaVinci ainda não a publicou, o
gerente trabalha os chamados que já existem, mas não acha nem cria os que faltam.
Chave: `FASE.txt = agir`, gerente ligado no DaVinci, a guarda dos chamados e a chave "abre no ML".

Não muda nada: não cria pasta, não liga chave, não abre perfil.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import tela_fase
from ler_casos import PASTA, _cfg, _post, manual_do_gerente

BASE = Path(__file__).resolve().parents[1]
ENTRADA = "fotos e videos subir chamado"  # o mesmo nome que o tela.mjs usa
MANUAIS = ("MANUAL-DO-GERENTE-DE-CHAMADOS.md", "TELAS-DAS-LOJAS.md", "ABRIR-CHAMADOS.md", "ANTI-LOOP.md",
           "LOGIN-ADSPOWER.md", "PLAYBOOK-MERCADO-LIVRE.md", "PLAYBOOK-SHOPEE.md", "PLAYBOOK-TIKTOK.md",
           "PLAYBOOK-AMAZON-TEMU-MELHOR-ENVIO.md")
FERRAMENTAS = ("trabalho.py", "abrir.py", "entrar.py", "login_loja.py", "login.mjs", "tela", "tela_fase.py",
               "tela.mjs", "adspower.py", "evidencia.py", "shopee_evidencia.mjs", "ficha_caso.py", "ler_casos.py")
MEGA_GET = "/Applications/MEGAcmd.app/Contents/MacOS/mega-get"
AVCONVERT = "/usr/bin/avconvert"


def item(tipo: str, nome: str, ok: bool, detalhe: str = "") -> dict:
    return {"tipo": tipo, "item": nome, "ok": bool(ok), "detalhe": detalhe}


def veredito(itens: list[dict]) -> dict:
    """`pronto` = nenhuma ferramenta faltando. As chaves ficam à parte: são a ordem de ativar."""
    falta = [f"{i['item']}: {i['detalhe']}".rstrip(": ") for i in itens if i["tipo"] == "ferramenta" and not i["ok"]]
    chaves = [f"{i['item']}: {i['detalhe']}".rstrip(": ") for i in itens if i["tipo"] == "chave" and not i["ok"]]
    if falta:
        frase = "NÃO está pronto: falta ferramenta. Resolver antes de ativar."
    elif chaves:
        frase = "Pronto para ativar: as ferramentas estão ok; faltam só as chaves, que são do Marco ou do Eduardo."
    else:
        frase = "Ativo: ferramentas ok e todas as chaves viradas."
    avisos = [f"{i['item']}: {i['detalhe']}".rstrip(": ") for i in itens if i["tipo"] == "aviso" and not i["ok"]]
    return {"pronto": not falta, "ativo": not falta and not chaves, "falta_ferramenta": falta,
            "falta_chave": chaves, "avisos": avisos, "frase": frase}


def _locais(base: Path = BASE, pasta: Path = PASTA) -> list[dict]:
    itens = []
    faltam = [m for m in MANUAIS if not (base / m).exists()]
    itens.append(item("ferramenta", "manuais na pasta", not faltam, "faltam: " + ", ".join(faltam) if faltam else ""))
    faltam = [f for f in FERRAMENTAS if not (base / "ferramentas" / f).exists()]
    itens.append(item("ferramenta", "ferramentas na pasta", not faltam,
                      "faltam: " + ", ".join(faltam) if faltam else ""))
    caminho = os.environ.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin"
    node = shutil.which("node", path=caminho)
    versao = ""
    if node:
        try:
            versao = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()  # noqa: S603
        except (OSError, subprocess.SubprocessError):
            versao = ""
    maior = int(versao.lstrip("v").split(".")[0]) if versao.lstrip("v").split(".")[0].isdigit() else 0
    itens.append(item("ferramenta", "Node 18 ou mais novo", maior >= 18, versao or "não achei o node"))
    pup = Path(os.environ.get("PUPPETEER_DIR") or base / "node_modules") / "puppeteer-core"
    itens.append(item("ferramenta", "puppeteer-core", pup.exists(), "" if pup.exists() else f"não está em {pup.parent}"))
    entrada = pasta / ENTRADA
    itens.append(item("ferramenta", "pasta de entrada das provas", entrada.is_dir(),
                      str(entrada) if entrada.is_dir() else f'criar a pasta "{ENTRADA}" em {pasta}'))
    itens.append(item("aviso", "MEGAcmd (baixar o vídeo do link do chamado)", Path(MEGA_GET).exists(),
                      "" if Path(MEGA_GET).exists() else "não instalado: sem ele, vídeo só o que a pessoa deixar na "
                      "pasta de entrada"))
    itens.append(item("aviso", "avconvert (encolher vídeo grande)", Path(AVCONVERT).exists(),
                      "" if Path(AVCONVERT).exists() else "não achei: vídeo acima do limite da loja não entra"))
    f = tela_fase.fase(base)
    itens.append(item("chave", "FASE.txt = agir", f == "agir", f"está `{f}`"))
    return itens


def _adspower() -> dict:
    url = os.environ.get("ADSPOWER_API_BASE", "http://local.adspower.net:50325").rstrip("/") + "/status"
    try:
        with urllib.request.urlopen(url, timeout=10) as r:  # noqa: S310 — endereço local do AdsPower
            ok = json.loads(r.read() or b"{}").get("code") == 0
        return item("ferramenta", "AdsPower responde", ok, "" if ok else "respondeu, mas sem code 0")
    except (OSError, ValueError, urllib.error.URLError) as e:
        return item("ferramenta", "AdsPower responde", False, f"não respondeu ({e})"[:160])


def _achados(cfg: dict[str, str]) -> dict:
    nome = "busca de problemas no DaVinci (abrir.py achados)"
    try:
        _post(cfg, "achados", {"dias": 1, "limite": 1})
    except SystemExit as e:
        falta = "o DaVinci ainda não publicou a busca" if " 404 " in f" {e} " else str(e)
        return item("aviso", nome, False, falta[:200])
    return item("aviso", nome, True)


def _davinci(cfg: dict[str, str]) -> list[dict]:
    try:
        ia = _post(cfg, "cerebro", {})
    except SystemExit as e:  # o _post sai com a mensagem do erro
        return [item("ferramenta", "senha do DaVinci responde", False, str(e)[:200])]
    return [
        _achados(cfg),
        item("ferramenta", "senha do DaVinci responde", True,
             f"{ia.get('nome')}: {len(ia.get('regras') or [])} regra(s) do manual, "
             f"{len(manual_do_gerente(ia)['correcoes'])} correção(ões) da equipe nas suas decisões"),
        item("chave", "gerente ligado no DaVinci", bool(ia.get("ligada")), "" if ia.get("ligada") else "desligado"),
        item("chave", "guarda dos chamados", bool(ia.get("exclusivo")),
             "" if ia.get("exclusivo") else "é de outro cérebro (a IA de Chamado)"),
        item("chave", 'chave "abre no ML"', bool(ia.get("abre_ml")), "" if ia.get("abre_ml") else "sem a chave"),
    ]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--curto", action="store_true", help="só o veredito e o que falta")
    a = p.parse_args()
    itens = _locais() + [_adspower()] + _davinci(_cfg())
    v = veredito(itens)
    print(json.dumps(v if a.curto else {**v, "itens": itens}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
