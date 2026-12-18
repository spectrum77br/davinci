#!/usr/bin/env python3
"""Teste do plantão e da segunda senha, sem rede de verdade: python3 ferramentas/teste_plantao.py

Sobe um DaVinci de mentira (127.0.0.1) e confere: a senha da porta dos gerentes, as leituras do
plantão, o download do vídeo e o aprovar (só com o veredito do juiz, só com PLANTAO.txt real, e as
recusas do DaVinci viram frase).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

CASOS = 0
PEDIDOS: list[dict] = []
ACEITA = {"gerente": "", "portal": ""}
RESPOSTA_DO_APROVAR: dict = {"status": 200, "corpo": {}}
CID, FID = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"


def confere(cond: bool, o_que: str) -> None:
    global CASOS
    if not cond:
        raise AssertionError(o_que)
    CASOS += 1


ESTADO = {
    "agora": "2026-12-18T18:46:00-03:00",
    "gerente": "Gerente de Marketing",
    "aprova": True,
    "marcas": [
        {"marca": "Uranyx", "slug": "uranyx", "pode": False, "motivo": "fila_tem_video", "frase": "já há vídeo"},
        {"marca": "Charlots", "slug": "poofy", "pode": True, "motivo": "falta_video", "frase": "vaga vazia"},
    ],
}


class DaVinciDeMentira(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _responde(self, status: int, corpo: dict, cab: dict | None = None, bruto: bytes | None = None):
        dados = bruto if bruto is not None else json.dumps(corpo).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json" if bruto is None else "video/mp4")
        for k, v in (cab or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def _trata(self, metodo: str):
        tamanho = int(self.headers.get("Content-Length") or 0)
        corpo = self.rfile.read(tamanho) if tamanho else b""
        PEDIDOS.append(
            {
                "metodo": metodo,
                "caminho": self.path,
                "corpo": corpo,
                "portal": self.headers.get("X-Portal-Token"),
                "gerente": self.headers.get("X-Gerente-Token"),
            }
        )
        if not self.path.startswith("/api/marketing/plantao"):
            return self._responde(404, {"detail": {"code": "nao_encontrado"}})
        if not ACEITA["gerente"] or self.headers.get("X-Gerente-Token") != ACEITA["gerente"]:
            return self._responde(401, {"detail": {"code": "gerente_agente_unauthorized"}})
        caminho = self.path.split("?")[0]
        if metodo == "GET" and caminho.endswith("/estado"):
            return self._responde(200, ESTADO)
        if metodo == "GET" and caminho.endswith("/pendentes"):
            return self._responde(200, {"agora": ESTADO["agora"], "aprova": True, "marcas": [
                {"marca": "Charlots", "slug": "poofy", "pendentes": 3, "offset": 0, "plantao": ESTADO["marcas"][1],
                 "itens": [{"id": CID, "titulo": "Bando", "videos": [{"id": FID, "baixar": f"/pendentes/{CID}/arquivo/{FID}"}]}]}]})
        if metodo == "GET" and "/arquivo/" in caminho:
            return self._responde(200, {}, {"Content-Disposition": 'attachment; filename="../../bando final.mp4"'}, bruto=b"MP4!")
        if metodo == "GET" and caminho.endswith("/desempenho"):
            return self._responde(200, {"agora": ESTADO["agora"], "marcas": [{"marca": "Charlots", "slug": "poofy", "dias": 30, "postagens": [{"views": 10}, {"views": None}]}]})
        if metodo == "POST" and caminho.endswith("/aprovar"):
            return self._responde(RESPOSTA_DO_APROVAR["status"], RESPOSTA_DO_APROVAR["corpo"])
        return self._responde(404, {"detail": {"code": "nao_encontrado"}})

    def do_GET(self):
        self._trata("GET")

    def do_POST(self):
        self._trata("POST")


def rodar(modulo, argv: list[str]) -> tuple[int, str, str]:
    fora, erro = io.StringIO(), io.StringIO()
    codigo = 0
    with contextlib.redirect_stdout(fora), contextlib.redirect_stderr(erro):
        try:
            codigo = modulo.main(argv) or 0
        except SystemExit as e:
            codigo = e.code if isinstance(e.code, int) else 1
            if isinstance(e.code, str):
                print(e.code, file=erro)
    return codigo, fora.getvalue(), erro.getvalue()


def main() -> int:
    servidor = HTTPServer(("127.0.0.1", 0), DaVinciDeMentira)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as tmp:
        pacote, agente = Path(tmp) / "pacote", Path(tmp) / "agente"
        pacote.mkdir()
        agente.mkdir()
        os.environ["MARKETING_PACOTE_DIR"] = str(pacote)
        os.environ["DAVINCI_GERENTE_DIR"] = str(agente)
        import criar_senha
        import fase
        import portal

        # ── a chave do plantão ──
        confere(fase.plantao() == "ensaio", "sem arquivo o plantão é ensaio")
        (pacote / "PLANTAO.txt").write_text("# ordem do Marco\nReal\n")
        confere(fase.plantao() == "real", "real, com qualquer caixa")
        (pacote / "PLANTAO.txt").write_text("real\nde verdade\n")
        confere(fase.plantao() == "ensaio", "linha torta vale ensaio")
        (pacote / "PLANTAO.txt").unlink()

        # ── as duas senhas ──
        confere(rodar(portal, ["plantao", "estado"])[0] != 0 and not PEDIDOS, "sem a senha dos gerentes nem chama o DaVinci")
        rodar(criar_senha, [])
        codigo, fora, _ = rodar(criar_senha, ["--gerente"])
        env = criar_senha.ler_env(agente / ".env")
        do_portal, do_gerente = env["DAVINCI_PORTAL_TOKEN"], env["DAVINCI_GERENTE_TOKEN"]
        confere(codigo == 0 and len(do_gerente) == 64 and do_gerente != do_portal, "duas senhas diferentes")
        confere(do_gerente not in fora and do_portal not in fora and criar_senha.digital(do_gerente) in fora, "só a digital aparece")
        confere(stat.S_IMODE((agente / ".env").stat().st_mode) == 0o600, ".env só do dono")
        rodar(criar_senha, ["--gerente"])
        confere(criar_senha.ler_env(agente / ".env") == env, "rodar de novo não troca nenhuma das duas")
        confere(rodar(criar_senha, ["--outra"])[0] == 2, "opção estranha é recusada")
        (agente / ".env").write_text(
            f"DAVINCI_URL=http://127.0.0.1:{servidor.server_port}\nDAVINCI_PORTAL_TOKEN={do_portal}\nDAVINCI_GERENTE_TOKEN={do_gerente}\n"
        )

        # ── senha não cadastrada ──
        codigo, fora, erro = rodar(portal, ["plantao", "estado"])
        confere(codigo != 0 and "porta dos gerentes" in erro and do_gerente not in fora + erro, "401 vira frase, sem senha")
        confere(PEDIDOS[-1]["gerente"] == do_gerente and PEDIDOS[-1]["portal"] is None, "a senha do portal não vai para a porta dos gerentes")

        # ── leituras ──
        ACEITA["gerente"] = do_gerente
        codigo, fora, _ = rodar(portal, ["plantao", "estado"])
        visto = json.loads(fora)
        confere(codigo == 0 and visto["pode_agora"] == ["poofy"] and visto["plantao_nesta_pasta"] == "ensaio" and visto["aprova"] is True, "estado")
        confere(PEDIDOS[-1]["caminho"] == "/api/marketing/plantao/estado", "endereço do estado")
        codigo, fora, _ = rodar(portal, ["plantao", "pendentes", "--marca", "charlots", "--ordem", "antigos", "--limite", "5"])
        visto = json.loads(fora)
        confere(codigo == 0 and visto["pendentes"] == {"poofy": 3} and visto["vieram"] == {"poofy": 1}, "pendentes")
        ultimo = PEDIDOS[-1]["caminho"]
        confere("marca=charlots" in ultimo and "ordem=antigos" in ultimo and "limite=5" in ultimo, "filtros na chamada")
        confere(rodar(portal, ["plantao", "pendentes", "--limite", "41"])[0] != 0, "limite acima de 40 recusado antes da rede")
        codigo, fora, _ = rodar(portal, ["plantao", "desempenho", "--dias", "7", "--guardar", str(pacote / "dados" / "desempenho.json")])
        confere(codigo == 0 and json.loads(fora)["postagens"] == {"poofy": 2} and (pacote / "dados" / "desempenho.json").is_file(), "desempenho guardado")
        confere("dias=7" in PEDIDOS[-1]["caminho"], "dias na chamada")

        # ── baixar o vídeo ──
        confere(rodar(portal, ["plantao", "baixar", "nao-e-id", FID])[0] != 0, "id torto recusado antes da rede")
        codigo, fora, _ = rodar(portal, ["plantao", "baixar", CID, FID])
        baixado = Path(json.loads(fora)["guardado_em"])
        confere(codigo == 0 and baixado.read_bytes() == b"MP4!" and baixado.name == "bando final.mp4", "vídeo baixado com nome limpo")
        confere(baixado.parent == (pacote / "plantao" / "candidatos" / CID[:8]).resolve(), "fica na pasta dos candidatos")
        confere(rodar(portal, ["plantao", "baixar", CID, FID, "--saida", str(Path(tmp) / "fora")])[0] != 0, "não grava fora das pastas")

        # ── aprovar ──
        juiz = pacote / "plantao" / "2026-12-18-1845.md"
        juiz.write_text(f"charlots\nAprovaria: {CID} \"Bando\"\nVeredito: APROVAR, 17 de 20\n")
        motivo = "Gancho no primeiro segundo e a mala decide a cena."
        base = ["plantao", "aprovar", "--criativo", CID, "--nota", "17", "--veredito", str(juiz), "--motivo", motivo]
        antes = len(PEDIDOS)
        codigo, fora, _ = rodar(portal, base)
        visto = json.loads(fora)
        confere(codigo == 0 and visto["ensaio"] is True and "PLANTAO.txt" in visto["por_que"] and len(PEDIDOS) == antes, "sem PLANTAO.txt real é ensaio e não chama o DaVinci")
        confere(visto["enviaria"] == {"creative_id": CID, "motivo": motivo, "nota": 17}, "o ensaio mostra o que enviaria")
        (pacote / "PLANTAO.txt").write_text("real\n")
        confere(json.loads(rodar(portal, [*base, "--ensaio"])[1])["ensaio"] is True and len(PEDIDOS) == antes, "--ensaio vale mesmo com real")
        sem = [x for x in base if x not in ("--motivo", motivo)]
        confere(rodar(portal, [*sem, "--motivo", "curto"])[0] != 0, "motivo curto demais")
        confere(rodar(portal, [*sem, "--motivo", "x" * 501])[0] != 0, "motivo longo demais")
        nota = lambda n: [n if base[i - 1] == "--nota" else x for i, x in enumerate(base)]  # noqa: E731
        confere(rodar(portal, nota("14"))[0] != 0 and rodar(portal, nota("21"))[0] != 0, "nota abaixo de 15 ou acima de 20")
        outro = pacote / "plantao" / "outro.md"
        outro.write_text("Aprovaria: nenhum\nVeredito: APROVAR de outro vídeo\n")
        veredito = lambda arq: [str(arq) if base[i - 1] == "--veredito" else x for i, x in enumerate(base)]  # noqa: E731
        confere(rodar(portal, veredito(outro))[0] != 0, "veredito que não cita o id")
        outro.write_text(f"{CID}\nVeredito: nenhum\n")
        confere(rodar(portal, veredito(outro))[0] != 0, "veredito sem a palavra do juiz")
        fora_da_pasta = Path(tmp) / "veredito.md"
        fora_da_pasta.write_text(f"{CID} APROVAR")
        confere(rodar(portal, veredito(fora_da_pasta))[0] != 0, "veredito de fora das pastas")
        confere(rodar(portal, veredito(pacote / "plantao" / "nao-existe.md"))[0] != 0 and len(PEDIDOS) == antes, "nada disso chamou o DaVinci")

        RESPOSTA_DO_APROVAR.update(status=409, corpo={"detail": {"code": "fila_tem_video", "frase": "A Charlots já tem vídeo para as 18:40.", "marca": "Charlots"}})
        codigo, fora, erro = rodar(portal, base)
        confere(codigo != 0 and "vaga já está preenchida" in erro and "18:40" in erro and do_gerente not in fora + erro, "recusa do DaVinci vira frase")
        confere(not (pacote / "estado" / "plantao.jsonl").exists(), "recusa não entra no caderno")
        RESPOSTA_DO_APROVAR.update(status=409, corpo={"detail": {"code": "com_impedimento", "impedimentos": ["sem_legenda", "sem_sku"]}})
        confere("sem_legenda, sem_sku" in rodar(portal, base)[2], "os impedimentos aparecem")
        RESPOSTA_DO_APROVAR.update(status=403, corpo={"detail": {"code": "plantao_desligado"}})
        confere("ainda não deixa este gerente aprovar" in rodar(portal, base)[2], "plantão desligado no servidor")
        RESPOSTA_DO_APROVAR.update(status=502, corpo={"detail": {"code": "mega_error"}})
        confere("nada foi gravado" in rodar(portal, base)[2], "falha do MEGA")

        RESPOSTA_DO_APROVAR.update(status=200, corpo={"aprovado": True, "id": CID, "marca": "Charlots", "horario": "2026-12-18T18:40:00-03:00", "rodada_do_robo": "2026-12-18T19:02:00-03:00", "nota": 17})
        codigo, fora, _ = rodar(portal, base)
        p = PEDIDOS[-1]
        confere(codigo == 0 and json.loads(fora)["aprovado"] is True and p["metodo"] == "POST" and p["caminho"] == "/api/marketing/plantao/aprovar", "aprovado")
        confere(json.loads(p["corpo"]) == {"creative_id": CID, "motivo": motivo, "nota": 17} and p["gerente"] == do_gerente and p["portal"] is None, "corpo e senha certos")
        anotado = json.loads((pacote / "estado" / "plantao.jsonl").read_text().splitlines()[-1])
        confere(anotado["criativo_id"] == CID and anotado["nota"] == 17 and anotado["marca"] == "Charlots" and do_gerente not in json.dumps(anotado), "aprovação no caderno, sem senha")
        arq_motivo = agente / "motivo.txt"
        arq_motivo.write_text("  Gancho forte\n e produto fiel do começo ao fim.  ")
        codigo, _, _ = rodar(portal, [*sem, "--motivo-arquivo", str(arq_motivo)])
        confere(codigo == 0 and json.loads(PEDIDOS[-1]["corpo"])["motivo"] == "Gancho forte e produto fiel do começo ao fim.", "motivo de arquivo, em uma linha")
        confere(rodar(portal, [*base, "--motivo-arquivo", str(arq_motivo)])[0] != 0, "motivo dos dois jeitos é recusado")
    servidor.shutdown()
    print(f"ok: {CASOS} casos do plantão do gerente de marketing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
