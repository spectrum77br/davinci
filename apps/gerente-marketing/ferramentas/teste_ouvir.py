#!/usr/bin/env python3
"""Teste da ferramenta que transcreve a fala: python3 ferramentas/teste_ouvir.py

Sem rede e sem vídeo de ninguém. A conta (comparar, separar fala de ruído, alertas) é testada em
qualquer computador. Num Mac que consegue ouvir, a voz do próprio macOS ("say") fala uma frase e a
ferramenta tem de entender; onde não dá para ouvir, essa parte é pulada e o resultado diz isso.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

CASOS = 0


def confere(cond: bool, o_que: str) -> None:
    global CASOS
    if not cond:
        raise AssertionError(o_que)
    CASOS += 1


def trecho(texto: str, certeza: float, comeca: float = 1.0) -> dict:
    return {"comeca_s": comeca, "termina_s": comeca + 1, "texto": texto, "certeza": certeza, "palavras_em_duvida": []}


def rodar(modulo, argv: list[str]) -> tuple[int, str, str]:
    fora, erro = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(fora), contextlib.redirect_stderr(erro):
        try:
            codigo = modulo.main(argv)
        except SystemExit as e:
            codigo = e.code if isinstance(e.code, int) else 1
    return codigo, fora.getvalue(), erro.getvalue()


def a_conta(o) -> None:
    confere(o.palavras("Éfe cento e nove, da URANYX!") == ["efe", "cento", "e", "nove", "da", "uranyx"], "sem acento e sem pontuação")
    igual = o.comparar("Ele tá escutando? Melhor falar lá fora.", "Ele tá escutando? Melhor falar lá fora.")
    confere(igual == {"parecido": 1.0, "faltou": [], "sobrou": []}, "a mesma fala")
    marca = o.comparar("Ficou perfeita no Uranyx.", "Ficou perfeita no Uranix.")
    confere(marca["parecido"] == 1.0, "o nome da marca escrito de outro jeito é a mesma palavra")
    numero = o.comparar("Nem arranhou. Éfe cento e nove, da Uranyx. O link tá aqui embaixo.",
                        "Nem arranhou. E fé 109, da Uranix. O link tá aqui embaixo.")
    confere(numero["parecido"] >= o.PARECIDO_MINIMO and "109" in numero["sobrou"], "número escrito em algarismo não derruba a comparação")
    falta = o.comparar("Vim despachar. Vai com o senhor.", "Vim despachar.")
    confere(falta["faltou"] == ["vai", "com", "o", "senhor"] and falta["sobrou"] == [], "diz a fala que faltou")
    sobra = o.comparar("Vim despachar.", "Vim despachar. Compre agora!")
    confere(sobra["sobrou"] == ["compre", "agora"] and sobra["faltou"] == [], "diz a fala que sobrou")
    confere(o.comparar("", "")["parecido"] == 1.0 and o.comparar("", "Oi")["parecido"] == 0.0, "roteiro sem fala")
    ordem = o.comparar("um dois três quatro", "quatro três dois um")
    confere(ordem["parecido"] <= 0.5, "fora de ordem não é a mesma fala")

    fala, ruido = o.separar([trecho("Tem alguém aí?", 0.98), trecho("Oh", 0.25), trecho(".", 0.9)])
    confere([t["texto"] for t in fala] == ["Tem alguém aí?"] and [t["texto"] for t in ruido] == ["Oh"], "certeza baixa é ruído, e pontuação sozinha não é nada")

    som = {"tem_audio": True}
    confere(o.montar({**som, "trechos": [trecho("Tem alguém aí?", 0.98)]}, "Tem alguém aí?")["alertas"] == [], "fala certa não tem alerta")
    confere(o.montar({**som, "trechos": [trecho("Tem alguém aí?", 0.98)]}, None)["comparacao"] is None, "sem roteiro não compara")
    confere(o.montar({**som, "trechos": [trecho("Oh", 0.2)]}, "Tem alguém aí?")["alertas"] == ["fala_sumiu"], "o roteiro tem fala e não se ouviu")
    confere(o.montar({**som, "trechos": [trecho("Compre já o seu", 0.9)]}, "Tem alguém aí?")["alertas"] == ["fala_diferente"], "falou outra coisa")
    confere(o.montar({**som, "trechos": [trecho("Compre já", 0.9)]}, "")["alertas"] == ["fala_fora_do_roteiro"], "fala em vídeo que devia ser sem fala")
    confere(o.montar({**som, "trechos": [trecho("Oh", 0.2)]}, "")["alertas"] == [], "ruído em vídeo sem fala não é fala")
    confere(o.montar({**som, "trechos": [trecho("Tem alguém aí?", 0.6)]}, "Tem alguém aí?")["alertas"] == ["fala_incerta"], "fala entendida com dúvida")
    confere(o.montar({"tem_audio": False, "trechos": []}, "")["alertas"] == ["sem_audio"], "vídeo sem trilha")
    confere(o.montar({"tem_audio": False, "trechos": []}, "Oi")["alertas"] == ["sem_audio", "fala_sumiu"], "vídeo sem trilha que devia ter fala")


def quando_nao_ouve(o, pacote: Path) -> None:
    de_verdade = o._versao_do_macos
    qualquer = pacote / "qualquer.mp4"
    qualquer.write_bytes(b"isto nao e um video")
    try:
        for versao, motivo in (("", "nao_e_mac"), ("15.6.1", "macos_antigo")):
            o._versao_do_macos = lambda v=versao: v
            codigo, fora, _ = rodar(o, [str(qualquer)])
            confere(codigo == 3 and json.loads(fora)["erro"] == "sem_ouvido" and json.loads(fora)["motivo"] == motivo, f"{motivo}: para e diz por quê")
            confere("não segura o vídeo" in json.loads(fora)["regra"], f"{motivo}: diz que o vídeo segue")
            codigo, fora, _ = rodar(o, ["--checar"])
            confere(codigo == 3 and json.loads(fora)["ouve"] is False and json.loads(fora)["motivo"] == motivo, f"{motivo}: --checar responde que não")
    finally:
        o._versao_do_macos = de_verdade
    confere(rodar(o, [])[0] == 1, "sem dizer o vídeo")
    confere(rodar(o, [str(qualquer), "--roteiro", "oi", "--sem-fala"])[0] == 1, "--roteiro e --sem-fala não combinam")
    confere(rodar(o, [str(pacote / "nao-existe.mp4")])[0] == 1, "arquivo que não existe")


def de_verdade(o, pacote: Path) -> str:
    """No Mac que ouve: a voz do macOS fala e a ferramenta entende. Devolve o motivo se pulou."""
    codigo, fora, _ = rodar(o, ["--checar"])
    visto = json.loads(fora)
    confere(visto["ouve"] is (codigo == 0), "--checar e o código de saída dizem o mesmo")
    if not visto["ouve"]:
        return visto.get("mensagem") or visto["motivo"]
    qualquer = pacote / "qualquer.mp4"
    codigo, _, erro = rodar(o, [str(qualquer)])
    confere(codigo == 2 and "Não é um vídeo" in erro, "arquivo que não é vídeo é recusado")
    codigo, fora, _ = rodar(o, [str(qualquer), "--idioma", "xx-XX"])
    confere(codigo == 3 and json.loads(fora)["motivo"] == "idioma_nao_instalado", "idioma que o Mac não tem")

    mudo = pacote / "silencio.wav"
    with wave.open(str(mudo), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000 * 4)
    codigo, fora, _ = rodar(o, [str(mudo), "--sem-fala"])
    confere(codigo == 0 and json.loads(fora)["fala"] == "" and json.loads(fora)["alertas"] == [], "silêncio não vira fala")

    vozes = subprocess.run(["/usr/bin/say", "-v", "?"], capture_output=True, text=True, check=False).stdout  # noqa: S603
    if not any(linha.startswith("Luciana ") for linha in vozes.splitlines()):
        return "este Mac não tem a voz Luciana para o teste falar"
    frase = "Bom dia. Esta mala é de bordo e vai com o senhor no avião."
    falado = pacote / "falado.aiff"
    subprocess.run(["/usr/bin/say", "-v", "Luciana", "-o", str(falado), frase], check=True)  # noqa: S603
    codigo, fora, _ = rodar(o, [str(falado), "--roteiro", frase])
    ouvido = json.loads(fora)
    confere(codigo == 0 and ouvido["comparacao"]["parecido"] >= 0.8 and ouvido["alertas"] == [], f"entende a frase falada: {ouvido['fala']}")
    confere(ouvido["trechos"][0]["certeza"] >= o.CERTEZA_BOA and ouvido["trechos"][0]["termina_s"] > ouvido["trechos"][0]["comeca_s"], "diz a certeza e quando foi")
    codigo, fora, _ = rodar(o, [str(falado), "--roteiro", "Ninguém atende o telefone nesta oficina."])
    confere(codigo == 0 and json.loads(fora)["alertas"] == ["fala_diferente"], "roteiro de outro vídeo dá fala_diferente")
    direto = subprocess.run([sys.executable, "-I", str(AQUI / "ouvir_video.py"), str(falado), "--sem-fala"], capture_output=True, text=True, check=False)  # noqa: S603
    confere(direto.returncode == 0 and json.loads(direto.stdout)["alertas"] == ["fala_fora_do_roteiro"], "roda com python3 -I direto no arquivo")
    if shutil.which("ffmpeg"):
        video = pacote / "falado.mp4"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=360x640:rate=24:duration=8",
                        "-i", str(falado), "-shortest", "-pix_fmt", "yuv420p", str(video)], check=True)  # noqa: S603, S607
        codigo, fora, _ = rodar(o, [str(video), "--roteiro", frase])
        confere(codigo == 0 and json.loads(fora)["comparacao"]["parecido"] >= 0.8, "ouve o som de dentro de um mp4")
        sem_trilha = pacote / "sem-trilha.mp4"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-an", "-c:v", "copy", str(sem_trilha)], check=True)  # noqa: S603, S607
        codigo, fora, _ = rodar(o, [str(sem_trilha), "--sem-fala"])
        confere(codigo == 0 and json.loads(fora)["alertas"] == ["sem_audio"], "mp4 sem trilha dá sem_audio")
    return ""


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        pacote = Path(tmp).resolve()
        os.environ["MARKETING_PACOTE_DIR"] = str(pacote)
        import ouvir_video as o

        a_conta(o)
        quando_nao_ouve(o, pacote)
        pulou = de_verdade(o, pacote)
    print(f"ok: {CASOS} casos da transcrição da fala" + (f" (a parte de ouvir de verdade foi pulada: {pulou})" if pulou else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
