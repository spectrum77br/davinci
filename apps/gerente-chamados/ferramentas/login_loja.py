#!/usr/bin/env python3
"""Refaz o login da loja quando a sessão caiu, com o usuário e a senha da tela Lojas do DaVinci.

Marco, 15/12/2026 ("daria pra ele logar nas contas pegando os dados da loja no davinci" / "Sim,
faz"). Quem usa é o `entrar.py --logar`; sozinho, este script só OLHA a página de login:

    python3 ferramentas/login_loja.py --olhar <perfil>      # o que a página mostra; não digita

Como funciona o `--logar` do `entrar.py` (uma vez por loja por dia, o DaVinci recusa a 2ª):
  1. olha a página do perfil: tem de ser da plataforma (lista HOSTS), sem CAPTCHA, com caixa
     de usuário ou de senha. Se não for, para aqui e a tentativa do dia NÃO é gasta;
  2. pede o login daquela loja ao DaVinci (`/agent/login-loja`: plataforma + número do perfil
     + o que a caixa de usuário da tela aceita). O DaVinci registra o pedido e só entrega para
     loja com chamado aberto e com login que caiba na tela (senão `usuario_nao_cabe`, sem
     gastar a tentativa);
  3. o `login.mjs` digita usuário e senha e devolve o que a loja respondeu;
  4. o resultado volta para o registro do DaVinci.

A SENHA NUNCA APARECE: vem do DaVinci para a memória deste script, vai para o `login.mjs` pela
entrada padrão e é digitada na página. Não é impressa, não vai para arquivo nem para argumento
de comando. Não chame a rota `login-loja` por fora desta ferramenta: cada chamada gasta a
tentativa do dia e fica registrada com o seu nome.

`resultado`: entrou | pede_codigo | captcha | recusou | sem_campo | usuario_nao_cabe | host_fora |
nao_sei | erro | plataforma_fechada | fora_da_fase | ja_tentou_hoje | cadastro_incompleto |
recusado_pelo_davinci. O usuário chega do DaVinci já como e-mail (a tela Lojas guarda a parte
antes do @ e o DaVinci soma `@tuta.com`); telefone fica como está.
CAPTCHA, quebra-cabeça e código de verificação continuam sendo de uma pessoa: parar e avisar.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import tela_fase
from ler_casos import _cfg

BASE = Path(__file__).resolve().parents[1]
# Onde a senha pode ser digitada: o host da página tem de ser um destes ou terminar em
# ".<um destes>". Plataforma fora daqui não tem login automático (o DaVinci também recusa).
# Marco, 15/12/2026: Temu ("Sim, faz"); no mesmo dia Shopee, TikTok Shop e Mercado Livre ("e as
# outras contas q pedir ja vai chamar esse ngc pra logar" / "e ml tambem").
HOSTS: dict[str, tuple[str, ...]] = {
    "temu": ("temu.com",),
    "shopee": ("shopee.com.br",),
    "tiktok": ("tiktok.com",),
    "ml": ("mercadolivre.com.br", "mercadolibre.com", "mercadolivre.com"),
}
# O que a caixa de usuário da tela pode aceitar (`usuario_pede` do `login.mjs`); vai para o DaVinci.
TELA_PEDE = {"email", "telefone", "email_ou_telefone", "qualquer"}
# O que a pessoa precisa fazer em cada parada (vai no resumo da rodada, uma linha).
O_QUE_FALTA = {
    "pede_codigo": "a loja pediu código ou outra verificação (link, SMS, aplicativo): uma pessoa faz no perfil",
    "captcha": "apareceu CAPTCHA ou quebra-cabeça no login: uma pessoa resolve no perfil",
    "recusou": "a loja recusou a senha: conferir a senha na tela Lojas do DaVinci",
    "sem_campo": "não achei uma caixa de login em que eu possa digitar (ver `aviso`): uma pessoa faz o login; mostrar esta saída a quem cuida da ferramenta",
    "usuario_nao_cabe": "o login do cadastro da loja não é do tipo que a página pede (ver `usuario_pede` e `cadastro_tem`): conferir o campo de login na tela Lojas do DaVinci; uma pessoa faz o login",
    "host_fora": "a página de login está em um endereço fora da lista: mostrar o `host` a quem cuida da ferramenta",
    "nao_sei": "preenchi e não deu para ler se a loja entrou: olhar a foto e o endereço (fora do login = entrou)",
    "ja_tentou_hoje": "já houve uma tentativa hoje nesta loja: só amanhã, ou uma pessoa faz o login",
    "cadastro_incompleto": "o login da loja no cadastro é um e-mail sem o fim do domínio (sac@marca): completar o e-mail na tela Lojas do DaVinci; uma pessoa faz o login",
}


# O que o `login.mjs preencher` pode devolver (o DaVinci conhece os mesmos nomes).
RESULTADOS = {"entrou", "pede_codigo", "captcha", "recusou", "sem_campo", "host_fora", "erro", "nao_sei", "usuario_nao_cabe"}


def registrar_tela(pasta: Path, plataforma: str, numero: str, visto: dict, agora: str) -> dict:
    """Guarda como a página de login de uma loja estava (uma linha por vez em
    `estado/telas-de-login.jsonl`). É o que diz se a ferramenta se acha em cada plataforma
    ANTES de ela ser liberada para digitar. Nada daqui é segredo: não há usuário nem senha."""
    linha = {"quando": agora, "plataforma": plataforma, "perfil": numero,
             **{k: visto[k] for k in ("host", "endereco", "captcha", "tem_senha", "tem_usuario", "usuario_pede",
                                      "pede_codigo", "escolhe_senha", "aviso", "caixas", "detalhe") if k in visto}}
    try:
        pasta.mkdir(parents=True, exist_ok=True)
        with (pasta / "telas-de-login.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(linha, ensure_ascii=False) + "\n")
    except OSError:
        pass  # sem lugar para gravar: a tela ainda sai na resposta do `entrar.py`
    return linha


def host_permitido(plataforma: str, host: str) -> bool:
    host = (host or "").strip().lower()
    return any(host == s or host.endswith("." + s) for s in HOSTS.get(plataforma, ()))


def pode_pedir_senha(fase: str, plataforma: str, olhar: dict) -> tuple[bool, str]:
    """Depois de olhar a página e ANTES de pedir a senha: (pode?, resultado se não puder).
    Regra única, usada pelo teste. Nada aqui gasta a tentativa do dia."""
    if fase not in {"olhar", "agir"}:
        return False, "fora_da_fase"
    if plataforma not in HOSTS:
        return False, "plataforma_fechada"
    if not olhar.get("ok"):
        return False, "erro"
    if olhar.get("captcha"):
        return False, "captcha"
    if not host_permitido(plataforma, olhar.get("host", "")):
        return False, "host_fora"
    # `escolhe_senha`: a página abriu na escolha do método e tem a opção "Senha" (Mercado Livre
    # com a conta lembrada): o `login.mjs` clica só nela e a caixa de senha aparece.
    if not (olhar.get("tem_senha") or olhar.get("tem_usuario") or olhar.get("escolhe_senha")):
        return False, "pede_codigo" if olhar.get("pede_codigo") else "sem_campo"
    return True, ""


def sem_segredo(saida: dict, *segredos: str) -> dict:
    """Última barreira antes de imprimir: troca qualquer aparição do usuário ou da senha."""
    texto = json.dumps(saida, ensure_ascii=False)
    for s in segredos:
        if s and len(s) >= 3:
            texto = texto.replace(json.dumps(s, ensure_ascii=False)[1:-1], "•••")
    return json.loads(texto)


def _ambiente() -> tuple[str, dict[str, str], str]:
    pasta = os.environ.get("DAVINCI_CEREBRO_DIR")
    if not pasta:
        raise RuntimeError("defina DAVINCI_CEREBRO_DIR com a SUA pasta (a do `.env`)")
    pasta = str(Path(pasta).expanduser())
    env = dict(os.environ, DAVINCI_CEREBRO_DIR=pasta)
    if not env.get("PUPPETEER_DIR") and (BASE / "node_modules" / "puppeteer-core").exists():
        env["PUPPETEER_DIR"] = str(BASE / "node_modules")
    env["PATH"] = env.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin"
    node = shutil.which("node", path=env["PATH"])
    if not node:
        raise RuntimeError("não achei o `node` neste computador")
    return node, env, pasta


def _node(perfil: str, modo: str, entrada: str | None = None) -> dict:
    """Roda o `login.mjs` e devolve a linha de JSON dele. A entrada (com a senha) vai só pela
    entrada padrão; nenhum erro daqui carrega o que foi enviado."""
    try:
        node, env, pasta = _ambiente()
        r = subprocess.run(  # noqa: S603
            [node, str(BASE / "ferramentas" / "login.mjs"), perfil, modo],
            input=entrada, capture_output=True, text=True, timeout=120, check=False, env=env, cwd=pasta,
        )
    except subprocess.TimeoutExpired:
        return {"resultado": "erro", "ok": False, "detalhe": "o login.mjs não respondeu em 120 s"}
    except (RuntimeError, OSError) as e:
        return {"resultado": "erro", "ok": False, "detalhe": str(e)[:200]}
    for linha in reversed(r.stdout.strip().splitlines()):
        try:
            achado = json.loads(linha)
        except ValueError:
            continue
        if isinstance(achado, dict):
            return achado
    return {"resultado": "erro", "ok": False, "detalhe": "o login.mjs não devolveu JSON"}


def _davinci(cfg: dict[str, str], rota: str, corpo: dict) -> tuple[int, dict]:
    """POST que devolve (status, corpo) em vez de sair: a recusa do DaVinci é resposta, não erro."""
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
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, TimeoutError) as e:
        return 0, {"detail": {"code": "sem_rede", "message": str(e)[:120]}}


def olhar(perfil: str) -> dict:
    return _node(perfil, "olhar")


def tela_de_login(perfil: str, plataforma: str, numero: str) -> dict:
    """Olha a página de login do perfil (não digita, não pede senha), guarda em
    `estado/telas-de-login.jsonl` e devolve o que viu. Vale para QUALQUER plataforma."""
    from datetime import datetime

    visto = olhar(perfil)
    pasta = Path(os.environ.get("DAVINCI_CEREBRO_DIR") or BASE).expanduser() / "estado"
    registrar_tela(pasta, (plataforma or "").strip().lower(), str(numero), visto,
                   datetime.now().astimezone().isoformat(timespec="seconds"))
    return visto


def logar(perfil: str, numero: str, plataforma: str, visto: dict | None = None) -> dict:
    """Uma tentativa de login no perfil aberto. Devolve um dicionário SEM usuário e SEM senha.
    `visto` = o que o `tela_de_login` acabou de ver (para não olhar a página duas vezes)."""
    plataforma = (plataforma or "").strip().lower()
    if plataforma not in HOSTS:
        visto = {}
    elif visto is None:
        visto = olhar(perfil)
    pode, motivo = pode_pedir_senha(tela_fase.fase(), plataforma, visto)
    if not pode:
        return {"resultado": motivo, "tentativa_gasta": False,
                **{k: visto[k] for k in ("host", "endereco", "captcha", "aviso", "usuario_pede", "caixas", "detalhe") if visto.get(k)},
                **({"falta": O_QUE_FALTA[motivo]} if motivo in O_QUE_FALTA else {})}
    cfg = _cfg()
    pedido = {"plataforma": plataforma, "perfil": str(numero)}
    if visto.get("tem_usuario") and visto.get("usuario_pede") in TELA_PEDE:
        pedido["tela_pede"] = visto["usuario_pede"]  # sem caixa de usuário a loja só pede a senha
    status, corpo = _davinci(cfg, "login-loja", pedido)
    if status != 200:
        codigo = (corpo.get("detail") or {}).get("code") if isinstance(corpo.get("detail"), dict) else None
        if status == 429:
            return {"resultado": "ja_tentou_hoje", "tentativa_gasta": False, "falta": O_QUE_FALTA["ja_tentou_hoje"]}
        if codigo == "loja_login_incompleto":  # "sac@marca": o DaVinci não sabe o e-mail inteiro
            return {"resultado": "cadastro_incompleto", "tentativa_gasta": False, "falta": O_QUE_FALTA["cadastro_incompleto"]}
        if codigo == "login_nao_cabe":  # DaVinci de antes de 15/12 11h (hoje ele completa o e-mail)
            return {"resultado": "usuario_nao_cabe", "tentativa_gasta": False, "usuario_pede": pedido.get("tela_pede"),
                    "cadastro_tem": "usuario", "falta": O_QUE_FALTA["usuario_nao_cabe"]}
        return {"resultado": "recusado_pelo_davinci", "tentativa_gasta": False, "status": status, "motivo": codigo}
    usuario, senha = corpo.get("usuario", ""), corpo.get("senha", "")
    entrada = json.dumps({"usuario": usuario, "senha": senha, "hosts": list(HOSTS[plataforma])})
    feito = _node(perfil, "preencher", entrada)
    del entrada, corpo["senha"]
    resultado = feito.get("resultado") or "erro"
    if resultado not in RESULTADOS:
        resultado = "erro"
    _davinci(cfg, "login-loja/resultado", {"uso_id": corpo.get("uso_id"), "resultado": resultado})
    saida = {"resultado": resultado, "tentativa_gasta": True, "conta": corpo.get("conta"),
             **{k: feito[k] for k in ("host", "endereco", "captcha", "aviso", "usuario_pede", "cadastro_tem", "foto", "passo", "escolheu_senha",
                                        "caixas", "detalhe") if feito.get(k)},
             **({"falta": O_QUE_FALTA[resultado]} if resultado in O_QUE_FALTA else {})}
    return sem_segredo(saida, senha, usuario)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--olhar", metavar="PERFIL", required=True,
                   help="mostra o que a página de login do perfil tem (não digita, não pede senha)")
    a = p.parse_args()
    if tela_fase.fase() not in {"olhar", "agir"}:
        sys.exit("FORA DA FASE: o gerente ainda não abre loja. Nada foi feito na tela.")
    print(json.dumps(olhar(a.olhar), ensure_ascii=False))


if __name__ == "__main__":
    main()
