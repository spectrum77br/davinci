#!/usr/bin/env python3
"""Teste sem rede de verdade e sem dado real: python3 ferramentas/teste_ferramentas.py

Sobe um DaVinci de mentira nesta máquina (127.0.0.1) e confere a fase, o teto de
créditos, a senha que não aparece e a porta do portal (ler, ensaio, travas e envio).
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
SENHA_ACEITA = {"valor": ""}


def confere(cond: bool, o_que: str) -> None:
    global CASOS
    if not cond:
        raise AssertionError(o_que)
    CASOS += 1


class DaVinciDeMentira(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silêncio
        pass

    def _responde(self, status: int, corpo: dict, cab: dict | None = None, bruto: bytes | None = None):
        dados = bruto if bruto is not None else json.dumps(corpo).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json" if bruto is None else "image/png")
        for k, v in (cab or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def _trata(self, metodo: str):
        tamanho = int(self.headers.get("Content-Length") or 0)
        corpo = self.rfile.read(tamanho) if tamanho else b""
        PEDIDOS.append({"metodo": metodo, "caminho": self.path, "corpo": corpo, "tipo": self.headers.get("Content-Type", "")})
        if self.headers.get("X-Portal-Token") != SENHA_ACEITA["valor"]:
            return self._responde(401, {"detail": {"code": "portal_nao_autorizado"}})
        if self.path.startswith("/api/portal/criativos") and metodo == "GET" and "/arquivo/" not in self.path:
            return self._responde(200, {"equipe": "OpenBot", "criativos": [{"aprovado": True}, {"aprovado": None}]})
        if self.path.startswith("/api/portal/roteiros") and metodo == "GET":
            return self._responde(200, {"equipe": "OpenBot", "roteiros": [{"id": "r1"}]}, {"X-Total-Count": "7"})
        if self.path.startswith("/api/portal/personagens/") and "/arquivo/" in self.path:
            return self._responde(200, {}, {"Content-Disposition": 'inline; filename="rosto ../../x.png"'}, bruto=b"PNG!")
        if self.path == "/api/portal/roteiros" and metodo == "POST":
            return self._responde(201, {"id": "ideia-1"})
        if metodo == "POST" and self.path.endswith("/entrega"):
            return self._responde(200, {"id": "criativo-1", "aprovado": None})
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


def tamanho_jpeg(arquivo: Path) -> tuple[int, int]:
    """Largura e altura de um JPEG, lidas do cabeçalho."""
    dados = arquivo.read_bytes()
    i = 2
    while i + 9 < len(dados):
        if dados[i] != 0xFF:
            i += 1
        elif dados[i + 1] in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(dados[i + 7:i + 9], "big"), int.from_bytes(dados[i + 5:i + 7], "big")
        elif dados[i + 1] in (0x00, 0x01, 0xFF) or 0xD0 <= dados[i + 1] <= 0xD8:
            i += 2
        else:
            i += 2 + int.from_bytes(dados[i + 2:i + 4], "big")
    return 0, 0


def main() -> int:
    servidor = HTTPServer(("127.0.0.1", 0), DaVinciDeMentira)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as tmp:
        pacote, agente = Path(tmp) / "pacote", Path(tmp) / "agente"
        pacote.mkdir()
        agente.mkdir()
        os.environ["MARKETING_PACOTE_DIR"] = str(pacote)
        os.environ["DAVINCI_GERENTE_DIR"] = str(agente)
        import creditos
        import criar_senha
        import fase
        import portal

        # ── fase e teto ──
        confere(fase.fase() == "planejar" and fase.teto() == 0, "sem arquivo: planejar e teto zero")
        (pacote / "FASE.txt").write_text("# comentário\nqualquer coisa\n")
        confere(fase.fase() == "planejar", "linha torta vale planejar")
        (pacote / "FASE.txt").write_text("# 1\ngerar\n# fim\n")
        confere(fase.fase() == "gerar" and fase.chegou_em("gerar") and not fase.chegou_em("publicar"), "gerar")
        (pacote / "TETO.txt").write_text("# créditos por dia\n100\n")
        confere(fase.teto() == 100, "teto lido")
        (pacote / "TETO.txt").write_text("cem\n")
        confere(fase.teto() == 0, "teto torto vale zero")

        # ── créditos ──
        (pacote / "FASE.txt").write_text("planejar\n")
        (pacote / "TETO.txt").write_text("100\n")
        confere(rodar(creditos, ["pode", "10"])[0] == 1, "planejar não gasta")
        confere(rodar(creditos, ["gastei", "10", "--quem", "video", "--modelo", "Wan", "--o-que", "x"])[0] != 0, "planejar não anota")
        (pacote / "FASE.txt").write_text("gerar\n")
        confere(rodar(creditos, ["pode", "60"])[0] == 0, "cabe no teto")
        confere(rodar(creditos, ["gastei", "60", "--quem", "video", "--modelo", "Wan 3.0", "--o-que", "cena 1"])[0] == 0, "anota")
        confere(rodar(creditos, ["pode", "50"])[0] == 1, "passaria do teto")
        confere(rodar(creditos, ["pode", "40"])[0] == 0, "exatamente o teto cabe")
        confere(json.loads(rodar(creditos, ["hoje"])[1])["sobra"] == 40, "sobra certa")
        (pacote / "estado" / "creditos.jsonl").open("a").write("linha torta\n")
        confere(json.loads(rodar(creditos, ["hoje"])[1])["gasto"] == 60, "linha torta não entra na conta")
        (pacote / "TETO.txt").write_text("0\n")
        confere(rodar(creditos, ["pode", "1"])[0] == 1, "teto zero não gasta")
        (pacote / "TETO.txt").write_text("100\n")

        # ── senha ──
        codigo, fora, _ = rodar(criar_senha, [])
        senha = criar_senha.ler_env(agente / ".env")["DAVINCI_PORTAL_TOKEN"]
        confere(codigo == 0 and len(senha) == 64 and senha not in fora, "a senha não aparece na tela")
        confere(criar_senha.digital(senha) in fora, "a digital aparece")
        confere(stat.S_IMODE((agente / ".env").stat().st_mode) == 0o600, ".env só do dono")
        rodar(criar_senha, [])
        confere(criar_senha.ler_env(agente / ".env")["DAVINCI_PORTAL_TOKEN"] == senha, "não troca a senha que existe")

        # aponta para o DaVinci de mentira (sem trocar a senha)
        (agente / ".env").write_text(f"DAVINCI_URL=http://127.0.0.1:{servidor.server_port}\nDAVINCI_PORTAL_TOKEN={senha}\n")

        # ── portal: senha não cadastrada ──
        codigo, fora, erro = rodar(portal, ["eu"])
        confere(codigo != 0 and "não reconheceu a senha" in erro and senha not in fora + erro, "401 vira frase, sem senha")

        # ── portal: leitura ──
        SENHA_ACEITA["valor"] = senha
        codigo, fora, _ = rodar(portal, ["eu"])
        eu = json.loads(fora)
        confere(codigo == 0 and eu["equipe"] == "OpenBot" and eu["aprovadas"] == 1 and eu["sem_decisao"] == 1, "eu")
        codigo, fora, _ = rodar(portal, ["roteiros", "--tipo", "produto", "--limite", "1"])
        lista = json.loads(fora)
        confere(lista["total"] == 7 and lista["cortado"] is True, "total e cortado")
        ultimo = PEDIDOS[-1]["caminho"]
        confere("situacao=a_fazer" in ultimo and "tipo_conteudo=produto" in ultimo and "resumo=true" in ultimo, "filtros na chamada")
        codigo, fora, _ = rodar(portal, ["roteiros", "--guardar", str(pacote / "dados" / "roteiros.json")])
        confere(codigo == 0 and (pacote / "dados" / "roteiros.json").is_file() and "roteiros" not in json.loads(fora), "guardar")
        confere(rodar(portal, ["roteiros", "--guardar", str(Path(tmp) / "fora.json")])[0] != 0, "não grava fora das pastas")
        confere(rodar(portal, ["roteiro", "nao-e-id"])[0] != 0, "id torto recusado antes da rede")
        pid, aid = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
        codigo, fora, _ = rodar(portal, ["baixar", "personagem", pid, aid])
        baixado = Path(json.loads(fora)["guardado_em"])
        confere(baixado.name == "x.png", "nome do arquivo sem caminho")
        confere(codigo == 0 and baixado.read_bytes() == b"PNG!" and baixado.parent == (pacote / "dados" / "baixados").resolve(), "baixar fica na pasta")

        # ── portal: ideia ──
        texto = agente / "ideia.txt"
        texto.write_text("A panela conta o próprio dia.")
        (pacote / "FASE.txt").write_text("planejar\n")
        antes = len(PEDIDOS)
        codigo, _, erro = rodar(portal, ["ideia", "--titulo", "Teste", "--texto-arquivo", str(texto)])
        confere(codigo != 0 and len(PEDIDOS) == antes and "fase gerar" in erro, "planejar não cria ideia (nem chama o DaVinci)")
        codigo, fora, _ = rodar(portal, ["ideia", "--titulo", "Teste", "--texto-arquivo", str(texto), "--ensaio"])
        confere(codigo == 0 and len(PEDIDOS) == antes and json.loads(fora)["ensaio"] is True, "ensaio não chama o DaVinci")
        (pacote / "FASE.txt").write_text("gerar\n")
        codigo, fora, _ = rodar(portal, ["ideia", "--titulo", "Teste", "--texto-arquivo", str(texto), "--tipo", "produto"])
        enviado = json.loads(PEDIDOS[-1]["corpo"])
        confere(codigo == 0 and enviado["para"] == "minha_equipe" and enviado["tipo_conteudo"] == "produto", "ideia só para a própria equipe")

        # ── portal: entrega ──
        video = agente / "video.mp4"
        video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"v" * 64)
        rid = "33333333-3333-4333-8333-333333333333"
        base = ["entregar", "--roteiro", rid, "--arquivo", str(video)]
        confere(rodar(portal, base)[0] != 0, "sem IA declarada não envia")
        confere(rodar(portal, [*base, "--ia-modelo", "Wan 3.0 (Higgsfield)", "--ia-creditos", "abc"])[0] != 0, "créditos tortos")
        completo = [*base, "--ia-modelo", "Wan 3.0 (Higgsfield)", "--ia-creditos", "66"]
        (pacote / "FASE.txt").write_text("planejar\n")
        antes = len(PEDIDOS)
        confere(rodar(portal, completo)[0] != 0 and len(PEDIDOS) == antes, "planejar não entrega")
        codigo, fora, _ = rodar(portal, [*completo, "--ensaio"])
        confere(codigo == 0 and len(PEDIDOS) == antes and json.loads(fora)["enviaria"]["campos"]["ia_creditos"] == "66.00", "ensaio da entrega")
        (pacote / "FASE.txt").write_text("gerar\n")
        codigo, fora, _ = rodar(portal, completo)
        p = PEDIDOS[-1]
        confere(codigo == 0 and p["caminho"] == f"/api/portal/roteiros/{rid}/entrega" and p["tipo"].startswith("multipart/form-data"), "entrega enviada")
        confere(b'name="files"; filename="video.mp4"' in p["corpo"] and b'name="ia_modelo"' in p["corpo"] and b"ftypmp42" in p["corpo"], "corpo com o vídeo e a IA")
        confere("pendente" in json.loads(fora)["nasce"], "avisa que nasce pendente")
        antes = len(PEDIDOS)
        codigo, _, erro = rodar(portal, completo)
        confere(codigo != 0 and len(PEDIDOS) == antes and "já foi entregue" in erro, "o mesmo arquivo não vai duas vezes")
        vazio = agente / "vazio.mp4"
        vazio.write_bytes(b"")
        confere(rodar(portal, ["entregar", "--roteiro", rid, "--arquivo", str(vazio), "--ia-modelo", "x", "--ia-creditos", "1"])[0] != 0, "arquivo vazio")
        tudo = "".join(json.dumps(str(x["corpo"][:0])) for x in PEDIDOS)
        confere(senha not in tudo, "a senha não vai no corpo")

        # ── olhar o vídeo (quadros, ficha e alertas) ──
        import shutil
        import subprocess

        import olhar_video

        def com_ambiente(argv: list[str], **ambiente: str) -> tuple[int, str, str]:
            """Roda o olhar_video com variáveis de ambiente trocadas e devolve tudo ao que era."""
            antes = {k: os.environ.get(k) for k in ambiente}
            os.environ.update(ambiente)
            try:
                return rodar(olhar_video, argv)
            finally:
                for k, v in antes.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

        os.environ.pop("OLHAR_VIDEO_MOTOR", None)
        os.environ.pop("OLHAR_VIDEO_SWIFT", None)
        # um computador sem ffmpeg e sem swift: o PATH só tem uma pasta sem programa nenhum
        codigo, fora, _ = com_ambiente([str(video)], PATH=str(pacote))
        confere(codigo == 3 and json.loads(fora)["erro"] == "sem_ffmpeg", "sem ffmpeg não diz que viu")
        confere(json.loads(fora)["falta"] == "ffmpeg" and "ffmpeg" in json.loads(fora)["mensagem"], "sem ffmpeg e sem swift: diz o que falta")
        codigo, fora, _ = com_ambiente([str(video)], PATH=str(pacote), OLHAR_VIDEO_MOTOR="avfoundation")
        confere(codigo == 3 and json.loads(fora)["erro"] == "sem_ffmpeg" and json.loads(fora)["falta"] == "swift", "motor do Mac pedido num computador sem swift também para")
        confere(com_ambiente([str(video)], OLHAR_VIDEO_MOTOR="outro")[0] == 1, "motor que não existe é recusado")
        confere(olhar_video.momentos(15.0, 12)[:4] == [0.1, 1.0, 2.0, 3.0] and olhar_video.momentos(15.0, 12)[-1] == 14.85, "quadros: começo de perto e o fim")
        base_ficha = {"duracao_s": 15.0, "largura": 720, "altura": 1280, "tem_audio": True}
        limpo = {"preto": [], "parado": [], "silencio": [], "volume_medio_db": -20.0}
        confere(olhar_video.alertas_de(base_ficha, limpo) == [], "vídeo certo não tem alerta")
        ruim = {"preto": [(0.0, 1.0), (14.2, 0.8)], "parado": [(5.0, 4.0)], "silencio": [(2.0, 4.0)], "volume_medio_db": -30.0}
        confere(olhar_video.alertas_de(base_ficha, ruim) == ["silencio_longo", "comeca_preto", "termina_preto", "imagem_parada"], "preto, parado e silêncio")
        confere(olhar_video.alertas_de({**base_ficha, "largura": 1280, "altura": 720, "tem_audio": False, "duracao_s": 4.0}, limpo) == ["sem_audio", "deitado", "curto_demais"], "deitado, mudo e curto")
        confere(olhar_video._pares("freeze_start: 10.0", "freeze_start", "freeze_duration", 15.0) == [(10.0, 5.0)], "congelado até o fim conta até o fim")
        # área útil: vídeo deitado dentro de um em pé (faixa preta em cima e embaixo)
        def quadro(x1, x2, y1, y2):
            return f"[Parsed_cropdetect_3 @ 0x1] x1:{x1} x2:{x2} y1:{y1} y2:{y2} w:0 h:0 x:0 y:0 pts:1 t:1.0 limit:24.000000 crop=0:0:0:0\n"

        espremido, cheio, apagado = quadro(0, 1079, 656, 1263), quadro(0, 1079, 0, 1919), quadro(1079, 0, 1919, 0)
        medida = olhar_video.area_util_de(espremido * 20, 1080, 1920)
        confere(medida["area_util"] == 0.317 and medida["recorte"] == {"largura": 1080, "altura": 608, "x": 0, "y": 656}, "área útil do vídeo espremido")
        confere(olhar_video.area_util_de(espremido * 19 + cheio, 1080, 1920)["area_util"] == 0.317, "uma cartela de tela cheia não esconde a faixa preta")
        confere(olhar_video.area_util_de(quadro(200, 700, 300, 900) * 12 + cheio * 6, 1080, 1920)["area_util"] == 1.0, "cena escura com luz na borda em parte dos quadros é tela cheia")
        confere(olhar_video.area_util_de(apagado * 5 + cheio * 5, 1080, 1920) == {"area_util": 1.0, "recorte": {"largura": 1080, "altura": 1920, "x": 0, "y": 0}, "quadros_medidos": 5}, "quadro todo preto não entra na conta")
        confere(olhar_video.area_util_de(apagado * 5, 1080, 1920)["area_util"] is None and olhar_video.area_util_de("", 1080, 1920)["area_util"] is None, "sem quadro útil a área fica vazia")
        confere(olhar_video.alertas_de(base_ficha, {**limpo, "area_util": 0.317}) == ["faixas_pretas"], "faixas pretas viram alerta")
        confere(olhar_video.alertas_de(base_ficha, {**limpo, "area_util": 0.95}) == [] and olhar_video.alertas_de(base_ficha, {**limpo, "area_util": None}) == [], "tela cheia ou sem medida não alerta")
        if shutil.which("ffmpeg") and shutil.which("ffprobe"):
            de_verdade = agente / "de-verdade.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=360x640:rate=24:duration=9",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=9", "-shortest", "-pix_fmt", "yuv420p", str(de_verdade)], check=True)  # noqa: S603, S607
            codigo, fora, _ = rodar(olhar_video, [str(de_verdade), "--quadros", "8"])
            visto = json.loads(fora)
            confere(codigo == 0 and visto["ficha"]["largura"] == 360 and visto["ficha"]["altura"] == 640 and visto["ficha"]["tem_audio"], "ficha do vídeo de verdade")
            confere(8.5 <= visto["ficha"]["duracao_s"] <= 9.5 and visto["alertas"] == ["resolucao_baixa"], "duração e alerta do vídeo de verdade")
            confere(len(visto["quadros"]) >= 6 and all(Path(q["arquivo"]).is_file() for q in visto["quadros"]) and Path(visto["folha"]).is_file(), "quadros e folha gravados")
            confere(str(pacote.resolve()) in visto["folha"] and (Path(visto["folha"]).parent / "olhar.json").is_file(), "tudo dentro do pacote")
            confere(rodar(olhar_video, [str(de_verdade), "--saida", "/tmp/fora-do-pacote"])[0] != 0, "não grava fora das pastas")
            confere(visto["medidas"]["area_util"] is not None and visto["medidas"]["area_util"] >= 0.95 and visto["medidas"]["quadros_medidos"] >= 10, "vídeo cheio: área útil inteira")
            com_faixas = agente / "com-faixas.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=720x404:rate=24:duration=9",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=9", "-vf", "pad=720:1280:0:438:black", "-shortest", "-pix_fmt", "yuv420p", str(com_faixas)], check=True)  # noqa: S603, S607
            codigo, fora, _ = rodar(olhar_video, [str(com_faixas), "--quadros", "6"])
            visto = json.loads(fora)
            confere(codigo == 0 and visto["alertas"] == ["faixas_pretas"] and 0.2 <= visto["medidas"]["area_util"] <= 0.4, "vídeo deitado dentro de um em pé dá faixas_pretas")
            confere(396 <= visto["medidas"]["recorte"]["altura"] <= 408 and 434 <= visto["medidas"]["recorte"]["y"] <= 442, "o recorte diz onde a imagem está")
            direto = subprocess.run([sys.executable, "-I", str(AQUI / "olhar_video.py"), str(com_faixas), "--quadros", "6"], capture_output=True, text=True, check=False)  # noqa: S603
            confere(direto.returncode == 0 and json.loads(direto.stdout)["alertas"] == ["faixas_pretas"], "roda com python3 -I direto no arquivo")
            confere(json.loads(direto.stdout)["motor"] == "ffmpeg", "com ffmpeg no computador, o motor é o ffmpeg")

        # ── olhar o vídeo num Mac sem ffmpeg: o motor avfoundation (olhar_video_mac.swift) ──
        # Só roda em macOS com o swift da Apple. O ffmpeg, se houver, só CRIA os vídeos de teste.
        if sys.platform == "darwin" and olhar_video._swift()[0]:
            def pelo_mac(argv: list[str], **ambiente: str) -> tuple[int, str, str]:
                return com_ambiente(argv, **{"OLHAR_VIDEO_MOTOR": "avfoundation", **ambiente})

            codigo, _, erro = pelo_mac([str(video)])
            confere(codigo == 2 and "Não é um vídeo" in erro, "motor do Mac: arquivo que não é vídeo é recusado")
            codigo, _, erro = pelo_mac([str(video)], OLHAR_VIDEO_SWIFT="interpretado")
            confere(codigo == 2 and "Não é um vídeo" in erro, "motor do Mac: roda também sem compilar (swift arquivo.swift)")
            if shutil.which("ffmpeg") and shutil.which("ffprobe"):
                def cria(alvo: Path, imagem: str, som: bool = True, filtro: str = "") -> Path:
                    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", imagem]
                    if som:
                        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=10", "-shortest"]
                    if filtro:
                        cmd += ["-vf", filtro]
                    subprocess.run([*cmd, "-pix_fmt", "yuv420p", str(alvo)], check=True)  # noqa: S603, S607
                    return alvo

                def os_dois(arquivo: Path, quadros: str = "8") -> tuple[dict, dict]:
                    """O mesmo vídeo pelos dois motores, cada um na sua pasta."""
                    vistos = []
                    for motor in ("ffmpeg", "avfoundation"):
                        saida = pacote / "estado" / f"olhar-{motor}" / arquivo.stem
                        codigo, fora, _ = pelo_mac([str(arquivo), "--quadros", quadros, "--saida", str(saida)], OLHAR_VIDEO_MOTOR=motor)
                        confere(codigo == 0, f"{motor} olhou {arquivo.name}")
                        vistos.append(json.loads(fora))
                    return vistos[0], vistos[1]

                de_imagem = {"comeca_preto", "termina_preto", "tela_preta", "imagem_parada", "faixas_pretas"}
                pelo_ffmpeg, visto = os_dois(agente / "de-verdade.mp4")
                confere(visto["motor"] == "avfoundation" and pelo_ffmpeg["motor"] == "ffmpeg", "a resposta diz qual motor olhou")
                confere(list(visto) == list(pelo_ffmpeg) and list(visto["ficha"]) == list(pelo_ffmpeg["ficha"]) and list(visto["medidas"]) == list(pelo_ffmpeg["medidas"]), "motor do Mac: as mesmas chaves do ffmpeg")
                ficha = visto["ficha"]
                confere(ficha["largura"] == 360 and ficha["altura"] == 640 and ficha["tem_audio"] and 8.5 <= ficha["duracao_s"] <= 9.5, "motor do Mac: ficha do vídeo de verdade")
                confere(ficha["quadros_por_segundo"] == 24.0 and ficha["codec"] == "h264" and ficha["tamanho_bytes"] == pelo_ffmpeg["ficha"]["tamanho_bytes"], "motor do Mac: quadros por segundo, codec e tamanho")
                confere([q["segundo"] for q in visto["quadros"]] == [q["segundo"] for q in pelo_ffmpeg["quadros"]] and len(visto["quadros"]) >= 6, "motor do Mac: os mesmos quadros, nos mesmos instantes")
                confere([Path(q["arquivo"]).name for q in visto["quadros"]] == [Path(q["arquivo"]).name for q in pelo_ffmpeg["quadros"]] and all(Path(q["arquivo"]).is_file() for q in visto["quadros"]), "motor do Mac: os mesmos nomes de arquivo")
                confere(tamanho_jpeg(Path(visto["quadros"][0]["arquivo"])) == tamanho_jpeg(Path(pelo_ffmpeg["quadros"][0]["arquivo"])) == (540, 960), "motor do Mac: quadro do mesmo tamanho")
                confere(Path(visto["folha"]).name == "folha.jpg" and tamanho_jpeg(Path(visto["folha"])) == tamanho_jpeg(Path(pelo_ffmpeg["folha"])) == (1080, 960), "motor do Mac: folha gravada, do mesmo tamanho")
                confere(str(pacote.resolve()) in visto["folha"] and (Path(visto["folha"]).parent / "olhar.json").is_file(), "motor do Mac: tudo dentro do pacote")
                confere(visto["alertas"] == pelo_ffmpeg["alertas"] == ["resolucao_baixa"] and not de_imagem & set(visto["alertas"]), "motor do Mac: vídeo normal não dispara alerta de imagem")
                confere(visto["medidas"]["area_util"] >= 0.95 and visto["medidas"]["quadros_medidos"] >= 10 and visto["medidas"]["volume_medio_db"] > -50, "motor do Mac: área útil inteira e som medido")
                confere(pelo_mac([str(agente / "de-verdade.mp4"), "--saida", "/tmp/fora-do-pacote"])[0] != 0, "motor do Mac: não grava fora das pastas")

                pelo_ffmpeg, visto = os_dois(cria(agente / "preto-no-meio.mp4", "testsrc=size=360x640:rate=24:duration=10", filtro="drawbox=enable='between(t,3,7)':x=0:y=0:w=iw:h=ih:color=black:t=fill"))
                confere("tela_preta" in visto["alertas"] and visto["alertas"] == pelo_ffmpeg["alertas"], "motor do Mac: 4 s de tela preta no meio dão tela_preta")
                preto = visto["medidas"]["tela_preta"]
                confere(len(preto) == 1 and 2.9 <= preto[0]["comeca_s"] <= 3.1 and 3.9 <= preto[0]["dura_s"] <= 4.2, "motor do Mac: diz onde a tela preta começa e quanto dura")

                pelo_ffmpeg, visto = os_dois(cria(agente / "sem-som.mp4", "testsrc=size=360x640:rate=24:duration=9", som=False))
                confere("sem_audio" in visto["alertas"] and visto["alertas"] == pelo_ffmpeg["alertas"] and not visto["ficha"]["tem_audio"], "motor do Mac: vídeo sem trilha de áudio dá sem_audio")
                confere(visto["medidas"]["volume_medio_db"] is None and visto["medidas"]["silencio"] == [], "motor do Mac: sem áudio não há volume nem silêncio")

                pelo_ffmpeg, visto = os_dois(cria(agente / "parado.mp4", "color=c=gray:size=360x640:rate=24:duration=10", filtro="drawbox=x=100:y=200:w=120:h=120:color=white:t=fill"), "6")
                confere(visto["alertas"] == pelo_ffmpeg["alertas"] and "imagem_parada" in visto["alertas"], "motor do Mac: imagem congelada dá imagem_parada")

                pelo_ffmpeg, visto = os_dois(agente / "com-faixas.mp4", "6")
                confere(visto["alertas"] == pelo_ffmpeg["alertas"] == ["faixas_pretas"] and visto["medidas"]["recorte"] == pelo_ffmpeg["medidas"]["recorte"], "motor do Mac: faixas pretas e o mesmo recorte do ffmpeg")

                so_do_sistema = "/usr/bin:/bin"  # um Mac sem Homebrew: sem ffmpeg, com o swift da Apple
                if not shutil.which("ffmpeg", path=so_do_sistema) and shutil.which("swift", path=so_do_sistema):
                    codigo, fora, _ = com_ambiente([str(agente / "de-verdade.mp4"), "--quadros", "6"], PATH=so_do_sistema)
                    confere(codigo == 0 and json.loads(fora)["motor"] == "avfoundation" and json.loads(fora)["alertas"] == ["resolucao_baixa"], "Mac sem ffmpeg escolhe sozinho o motor avfoundation")
    servidor.shutdown()
    print(f"ok: {CASOS} casos das ferramentas do gerente de marketing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
