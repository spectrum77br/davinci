#!/usr/bin/env python3
"""Teste da porta dos gerentes, sem rede: um DaVinci de mentira nesta máquina e pastas temporárias.

    python3 teste_porta.py

Roda o `porta.py` como o agente roda (outro processo), para conferir o que sai na tela.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PORTA = Path(__file__).resolve().parent / "porta.py"
SENHA = "senha-de-teste_que-nao-pode-aparecer"
ONDE = "Cadastros › Usuários › Tarefas › Gerentes do OpenBot"


class DaVinci(BaseHTTPRequestHandler):
    """Guarda cada pedido e devolve a resposta combinada."""

    pedidos: list[dict] = []
    status, corpo, cabecalhos = 200, "{}", {}

    def _responder(self) -> None:
        DaVinci.pedidos.append({"metodo": self.command, "url": self.path, "cabecalhos": dict(self.headers)})
        self.send_response(self.status)
        for k, v in self.cabecalhos.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(self.corpo.encode())

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _responder

    def log_message(self, *_a: object) -> None:
        pass


def responder(status: int = 200, corpo: object = None, **cabecalhos: str) -> None:
    DaVinci.status, DaVinci.cabecalhos, DaVinci.pedidos = status, cabecalhos, []
    DaVinci.corpo = corpo if isinstance(corpo, str) else json.dumps({} if corpo is None else corpo)


def rodar(*args: str, porta: Path = PORTA, **env: str) -> subprocess.CompletedProcess:
    """O porta.py num ambiente limpo: as variáveis desta máquina não entram."""
    limpo = {"PATH": os.environ.get("PATH", ""), "HOME": tempfile.gettempdir(), "no_proxy": "*",
             "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1", **env}
    return subprocess.run([sys.executable, str(porta), *args], env=limpo, text=True, encoding="utf-8",
                          capture_output=True, timeout=30)


@contextmanager
def pasta(conteudo: str | None = None):  # noqa: ANN201
    """Uma pasta de agente temporária, com o `.env` dito (ou sem nenhum)."""
    with tempfile.TemporaryDirectory() as d:
        if conteudo is not None:
            (Path(d) / ".env").write_text(conteudo, encoding="utf-8")
        yield Path(d)


def senha_do(env: Path) -> str:
    achadas = [l.split("=", 1)[1] for l in env.read_text().splitlines() if l.startswith("DAVINCI_GERENTE_TOKEN=")]
    assert len(achadas) == 1, achadas
    return achadas[0]


def teste_senha_nova() -> None:
    with pasta() as p:
        r = rodar("senha", DAVINCI_GERENTE_DIR=str(p))
        env = p / ".env"
        senha = senha_do(env)
        assert r.returncode == 0 and len(senha) >= 60, r
        assert stat.S_IMODE(env.stat().st_mode) == 0o600, oct(env.stat().st_mode)
        assert "DAVINCI_URL=https://app.hadken.com" in env.read_text().splitlines()
        assert hashlib.sha256(senha.encode()).hexdigest() in r.stdout and ONDE in r.stdout, r.stdout
        assert senha not in r.stdout + r.stderr


def teste_senha_nova_guarda_o_resto_do_env() -> None:
    # O gerente de chamados já tem `.env` com a outra senha dele, e a pasta vem de DAVINCI_CEREBRO_DIR.
    antes = "DAVINCI_URL=https://davinci.teste\nDAVINCI_CEREBRO_TOKEN=outra"  # sem quebra no fim
    with pasta(antes) as p:
        (p / ".env").chmod(0o644)
        r = rodar("senha", DAVINCI_CEREBRO_DIR=str(p))
        linhas = (p / ".env").read_text().splitlines()
        assert r.returncode == 0 and linhas[:2] == antes.splitlines() and len(linhas) == 3, r
        assert stat.S_IMODE((p / ".env").stat().st_mode) == 0o600
        assert hashlib.sha256(senha_do(p / ".env").encode()).hexdigest() in r.stdout


def teste_senha_que_existe_nao_troca() -> None:
    conteudo = f"DAVINCI_GERENTE_TOKEN={SENHA}\n"
    with pasta(conteudo) as p:
        r = rodar("senha", DAVINCI_GERENTE_DIR=str(p))
        assert r.returncode == 0 and (p / ".env").read_text() == conteudo, r
        assert "não troquei" in r.stdout and "Para trocar" in r.stdout
        assert hashlib.sha256(SENHA.encode()).hexdigest() in r.stdout and SENHA not in r.stdout + r.stderr


def teste_recusa_sem_a_pasta_do_agente() -> None:
    with pasta() as comum:
        copia = comum / "porta.py"
        shutil.copy(PORTA, copia)
        for cmd in ("senha", "eu"):
            sem = rodar(cmd, porta=copia)
            assert sem.returncode != 0 and "DAVINCI_GERENTE_DIR" in sem.stderr, sem
            outra_caixa = comum.with_name(comum.name.swapcase())  # no disco do Mac, a mesma pasta
            for dita in (comum, *([outra_caixa] if outra_caixa.is_dir() else [])):
                na_comum = rodar(cmd, porta=copia, DAVINCI_GERENTE_DIR=str(dita))
                assert na_comum.returncode != 0 and "SUA pasta" in na_comum.stderr, na_comum
            errada = rodar(cmd, porta=copia, DAVINCI_GERENTE_DIR=str(comum / "nao-existe"))
            assert errada.returncode != 0 and "não existe" in errada.stderr, errada
        assert sorted(x.name for x in comum.iterdir()) == ["porta.py"], "criou arquivo na pasta de todos"


def teste_cabecalho_e_so_get(url: str) -> None:
    responder(corpo={"nome": "Gerente de Pedidos", "areas": [{"chave": "conciliacao", "rotulo": "Conciliação"}]})
    with pasta(f'# do agente\nDAVINCI_URL={url}/\nDAVINCI_GERENTE_TOKEN="{SENHA}"\n') as p:
        for args in (["eu"], ["ocorrencias"], ["robos"], ["robo", "vigia_importacao"], ["jobs"], ["alertas"],
                     ["tarefas"], ["resumo"]):
            r = rodar(*args, DAVINCI_GERENTE_DIR=str(p))
            assert r.returncode == 0 and json.loads(r.stdout)["nome"] == "Gerente de Pedidos", r
            assert "Conciliação" in r.stdout and "\n " in r.stdout, "acento e indentação"
            assert SENHA not in r.stdout + r.stderr
        for x in DaVinci.pedidos:
            cab = {k.lower(): v for k, v in x["cabecalhos"].items()}
            assert x["metodo"] == "GET" and SENHA not in x["url"], x
            assert cab["x-gerente-token"] == SENHA and cab["user-agent"] == "davinci-gerente-porta/1", x
            assert "x-agent-token" not in cab, x
        assert [x["url"] for x in DaVinci.pedidos] == ["/api/gerente-agente/" + rota for rota in (
            "eu", "ocorrencias", "robos", "robos/vigia_importacao", "jobs-falhos", "alertas", "tarefas", "resumo")]
        # A variável de ambiente vale por cima do .env.
        DaVinci.pedidos = []
        rodar("eu", DAVINCI_GERENTE_DIR=str(p), DAVINCI_GERENTE_TOKEN="a-do-ambiente")
        assert {k.lower(): v for k, v in DaVinci.pedidos[0]["cabecalhos"].items()}["x-gerente-token"] == "a-do-ambiente"


def teste_filtros_na_url(url: str) -> None:
    responder()
    casos = (
        ("ocorrencias --status fechadas --robo nf_travada --pessoa --dias 30 --limite 500 --area pedidos", "ocorrencias",
         {"status": "fechadas", "robo": "nf_travada", "precisa_pessoa": "true", "dias": "30", "limit": "500",
          "area": "pedidos"}),
        ("robos --area estoque", "robos", {"area": "estoque"}),
        ("jobs --horas 168 --limite 200 --area sistema", "jobs-falhos",
         {"horas": "168", "limit": "200", "area": "sistema"}),
        ("alertas --dias 60 --todos --limite 300 --area vendas", "alertas",
         {"dias": "60", "so_nao_lidos": "false", "limit": "300", "area": "vendas"}),
        ("tarefas --inativas --area chamados", "tarefas", {"inativas": "true", "area": "chamados"}),
        ("resumo --dias 30 --so-erro --limite 1000 --area vendas", "resumo",
         {"dias": "30", "so_erro": "true", "limit": "1000", "area": "vendas"}),
    )
    with pasta(f"DAVINCI_URL={url}\nDAVINCI_GERENTE_TOKEN={SENHA}\n") as p:
        for linha, rota, esperado in casos:
            DaVinci.pedidos = []
            r = rodar(*linha.split(), DAVINCI_GERENTE_DIR=str(p))
            assert r.returncode == 0, r
            u = urlsplit(DaVinci.pedidos[0]["url"])
            assert u.path == f"/api/gerente-agente/{rota}", u
            assert {k: v[0] for k, v in parse_qs(u.query).items()} == esperado, u
        # Texto do agente não vira outro filtro nem outro endereço.
        DaVinci.pedidos = []
        rodar("robos", "--area", "a&limit=9", DAVINCI_GERENTE_DIR=str(p))
        rodar("robo", "x/../../eu?y", DAVINCI_GERENTE_DIR=str(p))
        assert [x["url"] for x in DaVinci.pedidos] == ["/api/gerente-agente/robos?area=a%26limit%3D9",
                                                      "/api/gerente-agente/robos/x%2F..%2F..%2Feu%3Fy"]
        # Fora do que a API aceita, nem chama.
        DaVinci.pedidos = []
        for linha in ("ocorrencias --dias 61", "jobs --horas 0", "resumo --limite 1001", "alertas --dias sete"):
            r = rodar(*linha.split(), DAVINCI_GERENTE_DIR=str(p))
            assert r.returncode != 0 and "use um número de 1 a" in r.stderr, r
        assert DaVinci.pedidos == []


def teste_erros_em_portugues_e_sem_a_senha(url: str) -> None:
    def codigo(c: str) -> dict:
        return {"detail": {"code": c}}

    casos = (
        (401, codigo("gerente_agente_unauthorized"), "a senha não vale (errada ou revogada)"),
        (403, codigo("area_nao_permitida"), "essa área não é sua"),
        (404, codigo("robo_nao_encontrado"), "esse robô não existe"),
        (404, {"detail": "Not Found"}, "a porta ainda não foi publicada"),
        (429, codigo("muitas_chamadas"), "muitas chamadas, espere um minuto"),
        (502, "<html>Bad Gateway</html>", "fora do ar ou em publicação"),
        (422, {"detail": f"veio {SENHA}"}, "o DaVinci respondeu 422"),  # nem se a resposta repetir a senha
        (200, "<html>tela</html>", "não veio em JSON"),
    )
    with pasta(f"DAVINCI_URL={url}\nDAVINCI_GERENTE_TOKEN={SENHA}\n") as p:
        for status, corpo, frase in casos:
            responder(status, corpo)
            r = rodar("eu", DAVINCI_GERENTE_DIR=str(p))
            assert r.returncode != 0 and frase in r.stderr and r.stdout == "", (status, r)
            assert SENHA not in r.stderr and "Traceback" not in r.stderr, (status, r)
        # Redirecionamento: a senha não vai para o endereço novo.
        responder(302, "", Location=f"{url}/outro-lugar")
        r = rodar("eu", DAVINCI_GERENTE_DIR=str(p))
        assert r.returncode != 0 and "outro endereço" in r.stderr and len(DaVinci.pedidos) == 1, r
        # Sem rede: uma porta que ninguém atende.
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            fechada = f"http://127.0.0.1:{s.getsockname()[1]}"
        r = rodar("eu", DAVINCI_GERENTE_DIR=str(p), DAVINCI_URL=fechada)
        assert r.returncode != 0 and "não alcancei o DaVinci" in r.stderr and "Traceback" not in r.stderr, r
        # http:// para fora desta máquina e senha com letra que não pode: para antes de chamar.
        DaVinci.pedidos = []
        r = rodar("eu", DAVINCI_GERENTE_DIR=str(p), DAVINCI_URL="http://davinci.invalid")
        assert r.returncode != 0 and "https://" in r.stderr, r
        r = rodar("eu", DAVINCI_GERENTE_DIR=str(p), DAVINCI_GERENTE_TOKEN=f"{SENHA}\nX-Outro: 1")
        assert r.returncode != 0 and "espaço ou letra que não pode" in r.stderr and SENHA not in r.stderr, r
        assert DaVinci.pedidos == []
    with pasta("") as p:
        r = rodar("eu", DAVINCI_GERENTE_DIR=str(p))
        assert r.returncode != 0 and "porta.py senha" in r.stderr, r


def main() -> None:
    servidor = HTTPServer(("127.0.0.1", 0), DaVinci)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{servidor.server_port}"
    sem_rede = (teste_senha_nova, teste_senha_nova_guarda_o_resto_do_env, teste_senha_que_existe_nao_troca,
                teste_recusa_sem_a_pasta_do_agente)
    com_davinci = (teste_cabecalho_e_so_get, teste_filtros_na_url, teste_erros_em_portugues_e_sem_a_senha)
    for t in sem_rede:
        t()
    for t in com_davinci:
        t(url)
    servidor.shutdown()
    print(f"ok: {len(sem_rede) + len(com_davinci)} testes da porta dos gerentes")


if __name__ == "__main__":
    main()
