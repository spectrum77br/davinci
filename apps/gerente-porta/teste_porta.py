#!/usr/bin/env python3
"""Teste da porta dos gerentes, sem rede: um DaVinci de mentira nesta máquina e pastas temporárias.

    python3 teste_porta.py

Roda o `porta.py` como o agente roda (outro processo), para conferir o que sai na tela.
"""

from __future__ import annotations

import base64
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
from urllib.parse import parse_qs, unquote, urlsplit

PORTA = Path(__file__).resolve().parent / "porta.py"
SENHA = "senha-de-teste_que-nao-pode-aparecer"
ONDE = "Cadastros › Usuários › Tarefas › Gerentes do OpenBot"


class DaVinci(BaseHTTPRequestHandler):
    """Guarda cada pedido e devolve a resposta combinada."""

    pedidos: list[dict] = []
    status, corpo, cabecalhos = 200, "{}", {}

    def _responder(self) -> None:
        recebido = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        DaVinci.pedidos.append({"metodo": self.command, "url": self.path, "cabecalhos": dict(self.headers),
                                "corpo": recebido})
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
    DaVinci.cabecalhos = {"Content-Type": "application/json", **cabecalhos}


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
        (422, {"detail": f"veio {SENHA}"}, "o DaVinci respondeu: veio ***"),  # nem se a resposta repetir a senha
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


CODIGO = "1797339280." + "ab" * 16
AVISO = {"detail": {"code": "confirme_antes", "acao": "POST /api/exemplo", "cuidados": ["Confira a loja."],
                    "confirmacao": CODIGO, "vale_minutos": 10}}


def _cab(pedido: dict) -> dict[str, str]:
    return {k.lower(): v for k, v in pedido["cabecalhos"].items()}


def teste_gravar_avisa_e_so_vai_confirmado(url: str) -> None:
    with pasta(f"DAVINCI_URL={url}\nDAVINCI_GERENTE_TOKEN={SENHA}\n") as p:
        def porta(*args: str) -> subprocess.CompletedProcess:
            return rodar(*args, DAVINCI_GERENTE_DIR=str(p))

        responder(428, AVISO)
        chamada = ("api", "post", "/api/exemplo?a=1", "--filtro", "b=dois três", "--corpo", '{"nome": "Olá"}')
        r = porta(*chamada)
        assert r.returncode == 3 and "NADA FOI GRAVADO AINDA" in r.stdout and "Confira a loja." in r.stdout, r
        assert f"--confirmo {CODIGO}" in r.stdout and SENHA not in r.stdout + r.stderr, r
        x = DaVinci.pedidos[0]
        assert x["metodo"] == "POST" and parse_qs(urlsplit(x["url"]).query) == {"a": ["1"], "b": ["dois três"]}, x
        assert json.loads(x["corpo"]) == {"nome": "Olá"} and "x-gerente-confirma" not in _cab(x), x

        responder(201, {"id": 7})
        r = porta(*chamada, "--confirmo", CODIGO, "--motivo", "O Eduardo pediu às 10h")
        assert r.returncode == 0 and json.loads(r.stdout) == {"id": 7}, r
        y = DaVinci.pedidos[0]
        assert y["corpo"] == x["corpo"] and y["url"] == x["url"], "a mesma chamada, letra por letra"
        assert _cab(y)["x-gerente-confirma"] == CODIGO, y
        assert unquote(_cab(y)["x-gerente-motivo"]) == "O Eduardo pediu às 10h", y

        # o que nem chama
        DaVinci.pedidos = []
        for args, frase in (
            (("--confirmo", CODIGO), "vão juntos"),
            (("--motivo", "porque sim, ele pediu"), "vão juntos"),
            (("--confirmo", CODIGO, "--motivo", "curto"), "ao menos 10 letras"),
        ):
            r = porta(*chamada, *args)
            assert r.returncode != 0 and frase in r.stderr, r
        for caminho in ("exemplo", "https://outro.site/api/x", "/api/exemplo/{id}", "/outra"):
            r = porta("api", "GET", caminho)
            assert r.returncode != 0 and "começa com /api/" in r.stderr, r
        r = porta("api", "POST", "/api/exemplo", "--corpo", "{torto")
        assert r.returncode != 0 and "não é JSON válido" in r.stderr, r
        assert DaVinci.pedidos == []

        # erro depois de confirmar: manda conferir antes de repetir
        responder(502, "<html>")
        r = porta(*chamada, "--confirmo", CODIGO, "--motivo", "O Eduardo pediu às 10h")
        assert r.returncode == 1 and "Confira se gravou antes de repetir" in r.stderr, r
        # a mesma chave serve para repetir: a rota que reconhece repetição não grava em dobro
        chave = _cab(DaVinci.pedidos[0])["idempotency-key"]
        assert f"--chave {chave}" in r.stderr, r
        responder(201, {"id": 7})
        porta(*chamada, "--confirmo", CODIGO[:-1] + "c", "--motivo", "O Eduardo pediu às 10h", "--chave", chave)
        assert _cab(DaVinci.pedidos[0])["idempotency-key"] == chave

        # código copiado pela metade ou com reticências
        DaVinci.pedidos = []
        for torto in ("1797339280.ab…", "1797339280.abab", "01" + CODIGO):
            r = porta(*chamada, "--confirmo", torto, "--motivo", "O Eduardo pediu às 10h")
            assert r.returncode == 1 and "copie inteiro" in r.stderr and "Traceback" not in r.stderr, r
        assert DaVinci.pedidos == []


def teste_o_que_ja_foi_feito_nao_parece_erro(url: str) -> None:
    sim = ("--confirmo", CODIGO, "--motivo", "O Eduardo pediu às 10h")
    with pasta(f"DAVINCI_URL={url}\nDAVINCI_GERENTE_TOKEN={SENHA}\n") as p:
        def porta(*args: str) -> subprocess.CompletedProcess:
            return rodar("api", *args, DAVINCI_GERENTE_DIR=str(p))

        responder(204, "")  # o DaVinci responde vazio ao apagar
        r = porta("DELETE", "/api/exemplo/7", *sim)
        assert r.returncode == 0 and "feito" in r.stdout, r
        responder(200, "<html>")
        r = porta("POST", "/api/exemplo", *sim)
        assert r.returncode == 1 and "pode ter sido feita" in r.stderr, r
        # gravou e devolveu arquivo: ele fica guardado, porque pedir de novo gravaria outra vez
        responder(200, "etiqueta", **{"Content-Type": "application/pdf"})
        r = porta("GET", "/api/exemplo", *sim)
        guardado = next((p / "davinci-baixados").iterdir())
        assert r.returncode == 0 and guardado.read_text() == "etiqueta" and str(guardado.resolve()) in r.stdout, r
        assert guardado.suffix == ".pdf"
        # a planilha e a resposta enorme também ficam guardadas, e o que ficou de fora aparece
        fora = base64.b64encode(json.dumps([{"numero": "321", "motivo": "sem NCM"}]).encode()).decode()
        responder(200, "numero;nome\n1;Maria", **{"Content-Type": "text/csv", "X-Pedidos-Ok": "1",
                                                  "X-Pedidos-Pulados": "1", "X-Pedidos-Pulados-Detalhe": fora})
        r = porta("POST", "/api/exemplo", *sim)
        assert r.returncode == 0 and "Pedidos-Pulados: 1" in r.stdout and "sem NCM" in r.stdout, r
        assert "Maria" not in r.stdout and len(list((p / "davinci-baixados").glob("*.csv"))) == 1, r
        responder(200, {"itens": ["x" * 70_000]})
        r = porta("POST", "/api/exemplo", *sim)
        assert r.returncode == 0 and "salvo em" in r.stdout and len(r.stdout) < 1000, r
        # código já usado: a chave da primeira chamada aparece, para a repetição não gravar em dobro
        responder(409, {"detail": {"code": "confirmacao_usada"}})
        r = porta("POST", "/api/exemplo", *sim)
        chave = _cab(DaVinci.pedidos[0])["idempotency-key"]
        assert r.returncode == 1 and "já foi usado" in r.stderr and f"--chave {chave}" in r.stderr, r
        # o destino que não serve se descobre antes de gravar
        DaVinci.pedidos = []
        for destino, frase in ((p / "nao-existe" / "x.json", "a pasta não existe"), (p / ".env", "já existe")):
            r = porta("POST", "/api/exemplo", "--salvar", str(destino), *sim)
            assert r.returncode == 1 and frase in r.stderr, r
        assert DaVinci.pedidos == [] and SENHA in (p / ".env").read_text()


def teste_a_senha_nao_vai_no_pedido(url: str) -> None:
    with pasta(f"DAVINCI_URL={url}\nDAVINCI_GERENTE_TOKEN={SENHA}\n") as p:
        (p / "copia.txt").write_text(f"x {SENHA} y")
        (p / "atalho.txt").symlink_to(p / ".env")
        (p / "latim.json").write_bytes('{"nome": "Olá"}'.encode("latin-1"))
        responder(200, {})
        for args, frase in (
            (("--anexo", f"file={p / '.env'}"), "guarda senhas"),
            (("--anexo", f"file={p / 'atalho.txt'}"), "guarda senhas"),
            (("--anexo", f"file={p / 'copia.txt'}"), "a sua senha está"),
            (("--corpo", f"@{p / '.env'}"), "guarda senhas"),
            (("--corpo", json.dumps({"nota": SENHA})), "a sua senha está"),
            (("--filtro", f"q={SENHA}"), "a sua senha está"),
            (("--corpo", f"@{p / 'latim.json'}"), "UTF-8"),
            (("--corpo", f"@{p / 'nao-existe.json'}"), "não existe"),
        ):
            r = rodar("api", "POST", "/api/exemplo", *args, DAVINCI_GERENTE_DIR=str(p))
            assert r.returncode == 1 and frase in r.stderr and SENHA not in r.stderr, r
            assert "Traceback" not in r.stderr, r
        assert DaVinci.pedidos == []


def teste_recusas_da_api(url: str) -> None:
    casos = (
        (403, {"code": "so_o_eduardo", "porque": "Essa rota gasta dinheiro."}, "Essa rota gasta dinheiro. Isso é só do Eduardo"),
        (403, {"code": "so_leitura_das_areas"}, "só lê as suas áreas"),
        (409, {"code": "confirmacao_usada"}, "já foi usado"),
        (404, {"code": "pedido_nao_encontrado"}, "pedido_nao_encontrado"),  # o erro da própria rota aparece
        (404, "Conta não encontrada", "o DaVinci respondeu: Conta não encontrada (404)"),
        (404, "Not Found", "esse endereço não existe no DaVinci"),
        (401, {"code": "nfse_locked"}, "segunda senha"),
        (401, {"code": "gerente_agente_unauthorized"}, "a senha não vale"),
        # rota de robô: a senha continua boa, e o agente não pode largar o trabalho por isso
        (401, {"code": "chamados_agent_unauthorized"}, "a senha continua valendo"),
        (429, {"code": "muitas_chamadas"}, "espere um minuto"),
        (429, {"code": "teto_agente"}, "teto_agente"),
        (503, {"code": "sem_conferencia_agora"}, "nada foi gravado"),
        (502, {"code": "bling_erro", "erro": "transição não permitida"}, "transição não permitida"),
        (502, "Bling fora do ar", "o DaVinci respondeu: Bling fora do ar (502)"),
    )
    with pasta(f"DAVINCI_URL={url}\nDAVINCI_GERENTE_TOKEN={SENHA}\n") as p:
        for status, detalhe, frase in casos:
            responder(status, {"detail": detalhe})
            r = rodar("api", "GET", "/api/exemplo", DAVINCI_GERENTE_DIR=str(p))
            assert r.returncode == 1 and frase in r.stderr, r
        # o motivo fora do `detail`, o erro do próprio DaVinci e a barra do fim
        for status, corpo, frase in (
            (502, '{"code": "x", "erro": "Bling: de 24 para 15"}', "de 24 para 15"),
            (500, "Internal Server Error", "repetir igual não resolve"),
        ):
            responder(status, corpo)
            r = rodar("api", "GET", "/api/exemplo", DAVINCI_GERENTE_DIR=str(p))
            assert r.returncode == 1 and frase in r.stderr, r
        responder(307, "", Location=f"{url}/api/exemplo")
        r = rodar("api", "GET", "/api/exemplo/", DAVINCI_GERENTE_DIR=str(p))
        assert r.returncode == 1 and "o endereço certo é /api/exemplo" in r.stderr, r


def teste_anexo_e_arquivo(url: str) -> None:
    with pasta(f"DAVINCI_URL={url}\nDAVINCI_GERENTE_TOKEN={SENHA}\n") as p:
        (p / "foto.png").write_bytes(b"\x89PNG\r\n\x00")
        corpos = []
        for _ in range(2):
            responder(428, AVISO)
            rodar("api", "POST", "/api/exemplo", "--corpo", '{"sku": "dg061", "n": 2}', "--anexo",
                  f"arquivo={p / 'foto.png'}", DAVINCI_GERENTE_DIR=str(p))
            corpos.append((DaVinci.pedidos[0]["corpo"], _cab(DaVinci.pedidos[0])["content-type"]))
        assert corpos[0] == corpos[1], "a mesma chamada tem que dar o mesmo corpo"
        corpo, tipo = corpos[0]
        assert tipo.startswith("multipart/form-data; boundary=") and b"\x89PNG\r\n\x00" in corpo, tipo
        assert b'name="sku"\r\n\r\ndg061\r\n' in corpo and b'filename="foto.png"' in corpo, corpo

        # lista é o campo repetido, e o nulo não vai
        responder(428, AVISO)
        rodar("api", "POST", "/api/exemplo", "--corpo", '{"lojas": ["A", "B"], "obs": null}', "--anexo",
              f"arquivo={p / 'foto.png'}", DAVINCI_GERENTE_DIR=str(p))
        corpo = DaVinci.pedidos[0]["corpo"]
        assert corpo.count(b'name="lojas"') == 2 and b"\r\n\r\nB\r\n" in corpo and b"obs" not in corpo, corpo

        # formulário sem arquivo: a resposta de um chamado só com texto
        responder(428, AVISO)
        rodar("api", "POST", "/api/exemplo", "--formulario", "--corpo", '{"texto": "Olá"}', DAVINCI_GERENTE_DIR=str(p))
        assert _cab(DaVinci.pedidos[0])["content-type"].startswith("multipart/form-data"), DaVinci.pedidos
        assert 'name="texto"\r\n\r\nOlá\r\n'.encode() in DaVinci.pedidos[0]["corpo"], DaVinci.pedidos

        # texto comprido diz que foi cortado
        responder(200, "sku;saldo\n" * 9000, **{"Content-Type": "text/csv"})
        r = rodar("api", "GET", "/api/exemplo", DAVINCI_GERENTE_DIR=str(p))
        assert r.returncode == 0 and "(cortado: são 90000 letras" in r.stdout, r.stdout[-200:]

        responder(200, "a;b", **{"Content-Type": "application/pdf"})
        r = rodar("api", "GET", "/api/exemplo", DAVINCI_GERENTE_DIR=str(p))
        assert r.returncode == 1 and "repita a leitura com --salvar" in r.stderr, r
        r = rodar("api", "GET", "/api/exemplo", "--salvar", str(p / "x.pdf"), DAVINCI_GERENTE_DIR=str(p))
        assert r.returncode == 0 and (p / "x.pdf").read_bytes() == b"a;b", r


def teste_rotas_e_regras(url: str) -> None:
    indice = {
        "paths": {
            "/api/estoque/saldo": {"get": {"summary": "Saldo", "description": "O saldo de cada armazém."}},
            "/api/estoque/lancar": {"post": {"summary": "Lancar", "requestBody": {"content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Lancar"}}}}}},
        },
        "components": {"schemas": {"Lancar": {"title": "Lancar", "properties": {
            "qtd": {"type": "integer"}, "pai": {"$ref": "#/components/schemas/Lancar"}}}}},
    }
    with pasta(f"DAVINCI_URL={url}\nDAVINCI_GERENTE_TOKEN={SENHA}\n") as p:
        responder(200, indice)
        r = rodar("rotas", "ARMAZEM", DAVINCI_GERENTE_DIR=str(p))
        assert r.stdout.split() [:2] == ["GET", "/api/estoque/saldo"] and "lancar" not in r.stdout, r
        r = rodar("rota", "post", "/api/estoque/lancar", DAVINCI_GERENTE_DIR=str(p))
        campos = json.loads(r.stdout)["corpo"]["application/json"]["schema"]["properties"]
        assert campos["qtd"] == {"type": "integer"} and "$ref" not in r.stdout, r
        responder(200, {"gerais": ["Não apague."], "so_o_eduardo": [{"rota": "POST /api/x/senha", "porque": "senha"}],
                        "cuidados": [{"rota": "POST /api/estoque/lancar", "cuidado": "Confira."}]})
        r = rodar("regras", "estoque", DAVINCI_GERENTE_DIR=str(p))
        assert "Não apague." in r.stdout and "/api/estoque/lancar" in r.stdout and "/api/x/senha" not in r.stdout, r


def main() -> None:
    servidor = HTTPServer(("127.0.0.1", 0), DaVinci)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{servidor.server_port}"
    sem_rede = (teste_senha_nova, teste_senha_nova_guarda_o_resto_do_env, teste_senha_que_existe_nao_troca,
                teste_recusa_sem_a_pasta_do_agente)
    com_davinci = (teste_cabecalho_e_so_get, teste_filtros_na_url, teste_erros_em_portugues_e_sem_a_senha,
                   teste_gravar_avisa_e_so_vai_confirmado, teste_o_que_ja_foi_feito_nao_parece_erro,
                   teste_a_senha_nao_vai_no_pedido, teste_recusas_da_api, teste_anexo_e_arquivo,
                   teste_rotas_e_regras)
    for t in sem_rede:
        t()
    for t in com_davinci:
        t(url)
    servidor.shutdown()
    print(f"ok: {len(sem_rede) + len(com_davinci)} testes da porta dos gerentes")


if __name__ == "__main__":
    main()
