#!/usr/bin/env python3
"""Porta dos gerentes do OpenBot no DaVinci (Eduardo, 14 e 15/12/2026).

    python3 porta.py senha                                # sorteia a senha e mostra só a digital
    python3 porta.py eu                                   # quem sou, minhas áreas e meus robôs
    python3 porta.py ocorrencias [--status abertas|fechadas|todas] [--robo CHAVE] [--pessoa] [--dias 7]
    python3 porta.py robos                                # os robôs das minhas áreas e a saúde deles
    python3 porta.py robo vigia_importacao                # um robô e as últimas rodadas dele
    python3 porta.py jobs [--horas 24]                    # trabalhos do sistema que falharam
    python3 porta.py alertas [--dias 7] [--todos]         # avisos do sino (sem --todos, só os não lidos)
    python3 porta.py tarefas [--inativas]                 # as tarefas do Gerente
    python3 porta.py resumo [--dias 3] [--so-erro]        # o Resumo do Gerente

Só para quem tem a API toda (o Gerentão):

    python3 porta.py regras [PALAVRA]                     # as regras do Eduardo e os cuidados de cada ação
    python3 porta.py rotas PALAVRA                        # procura na API: método, endereço e para que serve
    python3 porta.py rota POST /api/exemplo/{id}          # os filtros e os campos do corpo de uma rota
    python3 porta.py api GET /api/exemplo [--filtro nome=valor] [--salvar arquivo]
    python3 porta.py api POST /api/exemplo [--corpo '{...}' | --corpo @arquivo.json] [--anexo campo=arquivo]

PARA GRAVAR SÃO DUAS CHAMADAS. A primeira não muda nada: mostra os cuidados e um código. Leia. Se
ainda for o certo, repita a MESMA chamada com `--confirmo CODIGO --motivo "por quê, em uma frase"`.
O código vale 10 minutos, uma vez, e só para aquela ação. Deu erro depois de confirmar? Confira se
gravou antes de tentar de novo.

As listas aceitam `--area` (uma das suas) e, menos `robos` e `tarefas`, `--limite`. A saída é o
JSON do DaVinci; `cortado: true` quer dizer que há mais do que veio.

Este arquivo é um só para todos os gerentes, mas a senha é de cada um: ela fica no `.env`
(DAVINCI_GERENTE_TOKEN) da pasta do agente, que vem de DAVINCI_GERENTE_DIR (ou de
DAVINCI_CEREBRO_DIR, que o gerente de chamados já usa). Sem a pasta ele não roda: cair na pasta
deste arquivo faria todos dividirem uma senha. A senha nunca aparece na tela, nem em erro.

Senha, acesso de pessoa e pagamento são só do Eduardo: o DaVinci recusa, e não há volta por aqui.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import mimetypes
import os
import re
import secrets
import stat
import sys
import unicodedata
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
    "so_leitura_das_areas": "a sua senha só lê as suas áreas; a API toda é só do Gerentão",
    "so_o_eduardo": "isso é só do Eduardo. Não procure outro caminho: ponha em \"Preciso do seu OK\"",
    "campo_so_do_eduardo": "tire esse campo e mande o resto, ou ponha em \"Preciso do seu OK\"",
    "motivo_obrigatorio": "diga o motivo em uma frase: --motivo \"...\" (ao menos 10 letras). Nada foi gravado",
    "confirmacao_usada": "esse código já foi usado. Confira se a primeira chamada gravou antes de repetir",
    "sem_conferencia_agora": "o DaVinci não consegue conferir o código agora, e nada foi gravado. Tente em alguns minutos",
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
    if codigo in ("so_o_eduardo", "campo_so_do_eduardo") and detalhe.get("porque"):
        campo = f"campo {detalhe['campo']}: " if detalhe.get("campo") else ""
        frase = f"{campo}{detalhe['porque']} {frase}"
    elif codigo and codigo not in ERROS_POR_CODIGO and e.code in (403, 404):
        frase = None  # erro da própria rota: o que ela disse ajuda mais
    return f"{frase} ({e.code})" if frase else f"o DaVinci respondeu {e.code}: {corpo[:1500]}"


def _pedir(env: Path, metodo: str, caminho: str, filtros: list[tuple[str, object]] = [],  # noqa: B006
           corpo: bytes | None = None, cabecalhos: dict[str, str] | None = None,
           prazo: int = 60) -> tuple[bytes, str]:
    """Uma chamada ao DaVinci: (conteúdo, tipo). Qualquer erro sai em português, sem a senha."""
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
        [(k, str(v).lower() if isinstance(v, bool) else v) for k, v in filtros if v is not None])
    req = urllib.request.Request(  # noqa: S310 — endereço do .env
        base + caminho + (f"?{consulta}" if consulta else ""),
        data=corpo,
        headers={"Accept": "application/json", "X-Gerente-Token": senha, "User-Agent": "davinci-gerente-porta/1",
                 **(cabecalhos or {})},
        method=metodo,
    )
    gravou = " Confira se gravou antes de repetir." if (cabecalhos or {}).get("X-Gerente-Confirma") else ""
    try:
        with urllib.request.build_opener(_SemRedirecionar).open(req, timeout=prazo) as r:
            return r.read(), r.headers.get_content_type()
    except urllib.error.HTTPError as e:
        if e.code == 428:
            _avisar(e)
        sys.exit(_explicar(e).replace(senha, "***") + (gravou if e.code >= 500 else ""))
    except (OSError, http.client.HTTPException) as e:  # sem rede, demorou demais, caiu no meio
        motivo = getattr(e, "reason", None) or e
        sys.exit(f"não alcancei o DaVinci: {motivo}.{gravou}".replace(senha, "***"))


def _avisar(e: urllib.error.HTTPError) -> None:
    """O aviso antes de gravar: mostra os cuidados e o código, e para sem ter mudado nada (saída 3)."""
    d = json.loads(e.read())["detail"]
    if d["code"] == "confirmacao_nao_vale":
        print("O código não vale para esta chamada (passou dos 10 minutos ou algo mudou nela). O novo está abaixo.\n")
    print(f"NADA FOI GRAVADO AINDA. Você vai fazer: {d['acao']}\n\nLeia antes:")
    for c in d["cuidados"]:
        print(f"- {c}")
    print("\nSe ainda for o certo, repita a mesma chamada com:\n"
          f"  --confirmo {d['confirmacao']} --motivo \"por quê, em uma frase\"\n"
          f"O código vale {d['vale_minutos']} minutos. Em dúvida, não grave: ponha em \"Preciso do seu OK\".")
    sys.exit(3)


def ler(env: Path, rota: str, filtros: dict[str, object]) -> object:
    """GET em /api/gerente-agente/<rota>."""
    return _json(_pedir(env, "GET", f"/api/gerente-agente/{rota}", list(filtros.items()))[0])


def _json(conteudo: bytes) -> object:
    try:
        return json.loads(conteudo)
    except ValueError:
        sys.exit("a resposta não veio em JSON: confira DAVINCI_URL")


# ---------------------------------------------------------------- a API toda
MAXIMO_NA_TELA = 60_000  # letras; acima disso a resposta vai para um arquivo


def _par(texto: str) -> tuple[str, str]:
    nome, sep, valor = texto.partition("=")
    if not sep or not nome.strip():
        raise argparse.ArgumentTypeError("use nome=valor")
    return nome.strip(), valor


def _formulario(campos: object, anexos: list[tuple[str, str]]) -> tuple[bytes, str]:
    """O corpo com arquivo (multipart): os campos do --corpo e os arquivos do --anexo."""
    if campos is not None and not isinstance(campos, dict):
        sys.exit("com --anexo, o --corpo tem que ser um objeto: {\"campo\": \"valor\"}")
    # A divisa sai do conteúdo: a mesma chamada dá o mesmo corpo na hora de confirmar.
    partes: list[tuple[str, bytes]] = []
    for nome, valor in (campos or {}).items():
        texto = valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False)
        partes.append((f'name="{nome}"\r\n', texto.encode()))
    for nome, arquivo in anexos:
        caminho = Path(arquivo).expanduser()
        if not caminho.is_file():
            sys.exit(f"o anexo não existe: {caminho}")
        tipo = mimetypes.guess_type(caminho.name)[0] or "application/octet-stream"
        limpo = caminho.name.replace('"', "")
        partes.append((f'name="{nome}"; filename="{limpo}"\r\nContent-Type: {tipo}\r\n', caminho.read_bytes()))
    divisa = "porta-" + hashlib.sha256(b"".join(c.encode() + v for c, v in partes)).hexdigest()[:40]
    corpo = b"".join(
        f"--{divisa}\r\nContent-Disposition: form-data; {c}\r\n".encode() + v + b"\r\n" for c, v in partes)
    return corpo + f"--{divisa}--\r\n".encode(), f"multipart/form-data; boundary={divisa}"


def chamar(env: Path, a: argparse.Namespace) -> None:
    """Qualquer rota da API. Gravar pede a confirmação (ver o começo deste arquivo)."""
    caminho, _, consulta = a.caminho.partition("?")
    if not caminho.startswith("/api/") or re.search(r"[{}\s]", caminho):
        sys.exit("o endereço começa com /api/ e leva os valores no lugar de {nome}: /api/exemplo/123")
    if bool(a.confirmo) != bool(a.motivo):
        sys.exit("--confirmo e --motivo vão juntos: o código vem da primeira chamada, sem os dois")
    if a.motivo and len(a.motivo.strip()) < 10:
        sys.exit(ERROS_POR_CODIGO["motivo_obrigatorio"])
    dado = None
    if a.corpo is not None:
        texto = a.corpo
        if texto.startswith("@"):
            arquivo = Path(texto[1:]).expanduser()
            if not arquivo.is_file():
                sys.exit(f"o arquivo do --corpo não existe: {arquivo}")
            texto = arquivo.read_text(encoding="utf-8")
        try:
            dado = json.loads(texto)
        except ValueError as e:
            sys.exit(f"o --corpo não é JSON válido: {e}")
    cabecalhos: dict[str, str] = {}
    corpo = None
    if a.anexo:
        corpo, cabecalhos["Content-Type"] = _formulario(dado, a.anexo)
    elif a.corpo is not None:
        corpo = json.dumps(dado, ensure_ascii=False).encode()
        cabecalhos["Content-Type"] = "application/json"
    if a.confirmo:
        cabecalhos["X-Gerente-Confirma"] = a.confirmo
        cabecalhos["X-Gerente-Motivo"] = urllib.parse.quote(a.motivo.strip())
    filtros = [*urllib.parse.parse_qsl(consulta, keep_blank_values=True), *(a.filtro or [])]
    conteudo, tipo = _pedir(env, a.metodo, urllib.parse.quote(caminho, safe="/%:@,"), filtros, corpo, cabecalhos, 300)
    if a.salvar:
        destino = Path(a.salvar).expanduser()
        destino.write_bytes(conteudo)
        print(f"salvo em {destino} ({len(conteudo)} bytes, {tipo})")
    elif tipo != "application/json":
        print(conteudo.decode(errors="replace")[:MAXIMO_NA_TELA] if tipo.startswith("text/")
              else f"veio um arquivo ({tipo}, {len(conteudo)} bytes): repita a leitura com --salvar ARQUIVO")
    else:
        texto = json.dumps(_json(conteudo), ensure_ascii=False, indent=1)
        print(texto[:MAXIMO_NA_TELA])
        if len(texto) > MAXIMO_NA_TELA:
            print(f"\n(cortado: são {len(texto)} letras. Use os filtros da rota ou --salvar ARQUIVO)")


def _indice(env: Path) -> dict:
    return _json(_pedir(env, "GET", "/api/openapi.json", prazo=120)[0])  # type: ignore[return-value]


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))


def procurar_rotas(env: Path, palavras: list[str]) -> None:
    busca = [_sem_acento(p) for p in palavras]
    achadas = []
    for caminho, metodos in _indice(env)["paths"].items():
        for metodo, r in metodos.items():
            frase = " ".join((r.get("description") or r.get("summary") or "").split())
            if all(p in _sem_acento(f"{caminho} {frase} {r.get('summary', '')}") for p in busca):
                achadas.append(f"{metodo.upper():6} {caminho}  {frase[:140]}")
    print("\n".join(achadas[:80]) or "nenhuma rota com isso: tente outra palavra")
    if len(achadas) > 80:
        print(f"(mais {len(achadas) - 80}: junte outra palavra)")


def mostrar_rota(env: Path, metodo: str, caminho: str) -> None:
    """Uma rota do índice, com os modelos que ela usa no lugar das referências."""
    indice = _indice(env)
    r = indice["paths"].get(caminho, {}).get(metodo.lower())
    if r is None:
        sys.exit("essa rota não está no índice: copie o método e o endereço como saem em `porta.py rotas`")

    def abrir(no: object, dentro: tuple[str, ...] = ()) -> object:
        if isinstance(no, list):
            return [abrir(x, dentro) for x in no]
        if not isinstance(no, dict):
            return no
        ref = no.get("$ref")
        if ref:
            nome = ref.rsplit("/", 1)[-1]
            if nome in dentro:
                return {"repete": nome}
            return abrir(indice["components"]["schemas"][nome], (*dentro, nome))
        return {k: abrir(v, dentro) for k, v in no.items() if k != "title"}

    print(json.dumps({"para que serve": r.get("description") or r.get("summary"),
                      "filtros": abrir(r.get("parameters", [])),
                      "corpo": abrir(r.get("requestBody", {}).get("content", {}))}, ensure_ascii=False, indent=1))


def mostrar_regras(env: Path, palavras: list[str]) -> None:
    m = ler(env, "regras", {})
    busca = [_sem_acento(p) for p in palavras]

    def serve(texto: str) -> bool:
        return all(p in _sem_acento(texto) for p in busca)

    print("REGRAS DO EDUARDO (valem sempre)")
    for x in m["gerais"]:
        print(f"- {x}")
    print("\nSÓ O EDUARDO FAZ (o DaVinci recusa)")
    for x in m["so_o_eduardo"]:
        if serve(f"{x['rota']} {x['porque']}"):
            print(f"- {x['rota']}: {x['porque']}")
    print("\nCUIDADOS DE CADA AÇÃO")
    for x in m["cuidados"]:
        if serve(f"{x['rota']} {x['cuidado']}"):
            print(f"- {x['rota']}: {x['cuidado']}")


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

    g = sub.add_parser("regras", help="as regras do Eduardo e os cuidados de cada ação")
    g.add_argument("palavras", nargs="*")
    q = sub.add_parser("rotas", help="procura uma rota da API")
    q.add_argument("palavras", nargs="+")
    metodos = ("GET", "POST", "PUT", "PATCH", "DELETE")
    u = sub.add_parser("rota", help="os filtros e o corpo de uma rota")
    u.add_argument("metodo", type=str.upper, choices=metodos)
    u.add_argument("caminho")
    x = sub.add_parser("api", help="chama a API; gravar pede confirmação")
    x.add_argument("metodo", type=str.upper, choices=metodos)
    x.add_argument("caminho")
    x.add_argument("--filtro", type=_par, action="append", metavar="NOME=VALOR")
    x.add_argument("--corpo", help="JSON, ou @arquivo.json")
    x.add_argument("--anexo", type=_par, action="append", metavar="CAMPO=ARQUIVO")
    x.add_argument("--salvar", metavar="ARQUIVO", help="guarda a resposta num arquivo")
    x.add_argument("--confirmo", metavar="CODIGO", help="o código da primeira chamada")
    x.add_argument("--motivo", help="por que está gravando, em uma frase")
    return p


def main() -> None:
    args = _comandos().parse_args()
    filtros = vars(args)
    cmd = filtros.pop("cmd")
    env = _pasta() / ".env"
    if cmd == "senha":
        return criar_senha(env)
    if cmd == "regras":
        return mostrar_regras(env, args.palavras)
    if cmd == "rotas":
        return procurar_rotas(env, args.palavras)
    if cmd == "rota":
        return mostrar_rota(env, args.metodo, args.caminho)
    if cmd == "api":
        return chamar(env, args)
    rota = {"jobs": "jobs-falhos"}.get(cmd, cmd)
    if cmd == "robo":
        rota = "robos/" + urllib.parse.quote(filtros.pop("chave"), safe="")
    print(json.dumps(ler(env, rota, filtros), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
