#!/usr/bin/env python3
"""Entra na conta da loja pelo AdsPower e diz se dá para trabalhar nela.

O login da loja mora no perfil do AdsPower (o navegador guarda a sessão). Este
script acha o perfil da loja, abre, vai à página de chamados da plataforma e
responde em uma linha de JSON o que achou.

    python3 ferramentas/entrar.py --conta "Shopee Vita" --plataforma shopee
    python3 ferramentas/entrar.py --conta "ML Marquezini" --plataforma ml --url "https://…"
    python3 ferramentas/entrar.py --conta "Temu Barbosa" --plataforma temu --logar
    python3 ferramentas/entrar.py --sair <perfil>        # fecha o perfil que ELE abriu

`--logar` (Marco, 15/12/2026): se a sessão caiu, refaz o login com o usuário e a senha
da tela Lojas do DaVinci (`login_loja.py`; só nas plataformas liberadas lá, uma tentativa
por loja por dia). A senha nunca aparece na saída. O resultado vem em `login`. CAPTCHA,
quebra-cabeça e código de verificação continuam sendo de uma pessoa. Sem `--logar` este
script não digita nada.

Respostas (`situacao`):
  entrou          logado: seguir com `ferramentas/tela <perfil> …`
  login_caiu      a loja pediu usuário/senha/código. Sem `--logar`: pular a loja e avisar.
                  Com `--logar`: veja `login.resultado` e `login.falta` (o que a pessoa faz).
  captcha         desafio na tela: seguir a regra de CAPTCHA do manual (não insistir).
  perfil_em_uso   outra pessoa ou robô está com o perfil aberto: pular, tentar na próxima.
  perfil_incerto  mais de um perfil serve ou nenhum achado: avisar pessoa, não adivinhar.
  nao_mexer       o perfil está na lista dos que o Eduardo mandou não abrir.
  erro            AdsPower fora do ar ou outro erro (vem em `detalhe`).

Reaproveita as ferramentas da IA de Chamado (não copia): `adspower.py` (achar o
perfil, trava de PERFIL EM USO, lista dos perfis que ele mesmo abriu) e `tela`
(navegador do perfil por CDP). Onde elas estão: variável CHAMADOS_FERRAMENTAS,
senão `apps/ia-de-chamado` ao lado desta pasta, senão `~/DaVinci/ia-de-chamado`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# Página de chamados de cada plataforma (só leitura: lista do que já existe).
# Endereços tirados do código do DaVinci e do manual da IA de Chamado.
INICIO = {
    "ml": "https://www.mercadolivre.com.br/minhas-consultas",
    "shopee": "https://seller.shopee.com.br/portal/sale/returnrefundcancel",
    "tiktok": "https://seller-br.tiktok.com/",  # a página de devoluções entra pelo menu
    "amazon": "https://sellercentral.amazon.com.br/safet-claims",
    "temu": "https://br.seller.temu.com/return-refund-list.html",
}
# Endereço em que a loja cai quando a sessão morreu.
LOGIN = re.compile(
    r"/login|/signin|/sign-in|/ap/signin|/account/login|/jms/[^/]+/lgz|accounts\.shopee|"
    r"/authentication|/passport|/verify|/2fa|/otp|/challenge",
    re.I,
)
# Perfis que o Eduardo mandou não abrir (Instruções do Gerentão, 13/12/2026: 44,
# 124, 135 e 150). O 135 (KFA Amazon) o Marco liberou para chamados em 14/12/2026.
# Conferir com o MANUAL-DO-GERENTE.md antes de ligar: a lista de lá é a que vale.
NAO_MEXER = {"44", "124", "150"}


def _base() -> Path:
    cand = [
        os.environ.get("CHAMADOS_FERRAMENTAS"),
        Path(__file__).resolve().parents[1],  # computador do OpenBot: tudo na mesma pasta
        Path(__file__).resolve().parents[2] / "ia-de-chamado",
        Path.home() / "DaVinci" / "ia-de-chamado",
    ]
    for c in cand:
        if c and (Path(c) / "ferramentas" / "adspower.py").exists():
            return Path(c)
    sys.exit(json.dumps({"situacao": "erro", "detalhe": "não achei as ferramentas da IA de Chamado"}))


def _roda(base: Path, *cmd: str, limite: int = 120) -> tuple[int, str]:
    r = subprocess.run(  # noqa: S603
        list(cmd), cwd=base, capture_output=True, text=True, timeout=limite, check=False
    )
    return r.returncode, (r.stdout + r.stderr).strip()


def _fim(**campos: object) -> None:
    print(json.dumps(campos, ensure_ascii=False))
    sys.exit(0 if campos.get("situacao") == "entrou" else 2)


def classificar(saida: str) -> str:
    """Lê o que o `tela … ir` devolveu (endereço final + avisos) e diz a situação."""
    if "FORA DA FASE" in saida:
        return "fora_da_fase"
    if "PERFIL EM USO" in saida:
        return "perfil_em_uso"
    if "CAPTCHA NA TELA" in saida:
        return "captcha"
    primeira = saida.splitlines()[0] if saida else ""
    if not primeira.startswith("http"):
        return "erro"
    return "login_caiu" if LOGIN.search(primeira) else "entrou"


def depois_do_login(login: dict, ir_de_novo, saida_antes: str) -> tuple[str, str]:
    """(situação, saída do `tela`) depois da tentativa de login. Só quando a loja deixou entrar
    é que a página de chamados é aberta de novo; em qualquer parada a tela fica como está,
    para a pessoa ver (código, quebra-cabeça, recusa)."""
    resultado = login.get("resultado")
    if resultado == "entrou":
        try:
            saida = ir_de_novo()
        except subprocess.TimeoutExpired:
            return "erro", "a página não respondeu em 150 s depois do login"
        return classificar(saida), saida
    return ("captcha" if resultado == "captcha" else "login_caiu"), saida_antes


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--conta")
    p.add_argument("--plataforma")
    p.add_argument("--url", help="página para abrir (padrão: a de chamados da plataforma)")
    p.add_argument("--sair", metavar="PERFIL", help="fecha o perfil (só se foi este robô que abriu)")
    p.add_argument("--logar", action="store_true",
                   help="sessão caída: refaz o login com os dados da loja no DaVinci (1 vez por dia)")
    a = p.parse_args()
    base = _base()

    if a.sair:
        _, out = _roda(base, sys.executable, "ferramentas/adspower.py", "fechar", a.sair)
        print(out)
        return
    if not a.conta or not a.plataforma:
        p.error("--conta e --plataforma são obrigatórios")

    cod, out = _roda(base, sys.executable, "ferramentas/adspower.py", "achar",
                     "--conta", a.conta, "--plataforma", a.plataforma)
    if cod != 0:
        _fim(situacao="erro", detalhe=out[-300:])
    achado = json.loads(out)
    perfil = achado.get("perfil") or {}
    if not achado.get("ok") or achado.get("confianca") != "alta":
        _fim(situacao="perfil_incerto", motivo=achado.get("motivo"),
             candidatos=[f"{c.get('numero')} {c.get('nome')}" for c in [perfil, *achado.get("alternativas", [])] if c])
    if str(perfil.get("numero")) in NAO_MEXER:
        _fim(situacao="nao_mexer", perfil=perfil.get("numero"), nome=perfil.get("nome"))

    url = a.url or INICIO.get(achado.get("plataforma") or "")
    if not url:
        _fim(situacao="erro", detalhe=f"sem página inicial para a plataforma {achado.get('plataforma')}: passe --url")
    try:
        _, out = _roda(base, "sh", "ferramentas/tela", perfil["id"], "ir", url, limite=150)
    except subprocess.TimeoutExpired:
        _fim(situacao="erro", perfil=perfil["id"], detalhe="a página não respondeu em 150 s")
    situacao = classificar(out)
    login = None
    tela = None
    if situacao == "login_caiu":
        import login_loja  # olhar a página de login não digita nada e não pede senha

        plataforma, numero = achado.get("plataforma") or "", str(perfil.get("numero") or "")
        # Toda sessão caída, de qualquer plataforma: guarda como a página de login está
        # (Marco, 15/12/2026: "tem q checar shopee tiktok ML pra ver o login em cada lugar").
        tela = login_loja.tela_de_login(perfil["id"], plataforma, numero)
        if a.logar:  # só com `--logar` este script chega perto de senha
            login = login_loja.logar(perfil["id"], numero, plataforma, tela)
            situacao, out = depois_do_login(login, lambda: _roda(base, "sh", "ferramentas/tela", perfil["id"], "ir", url, limite=150)[1], out)
    _fim(situacao=situacao, perfil=perfil["id"], numero=perfil.get("numero"), nome=perfil.get("nome"),
         endereco=(out.splitlines() or [""])[0][:200],
         **({"tela_de_login": tela} if tela else {}),
         **({"login": login} if login else {}),
         **({"detalhe": out[-300:]} if situacao in {"erro", "fora_da_fase"} else {}))


if __name__ == "__main__":
    main()
