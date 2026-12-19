#!/usr/bin/env python3
"""Olhar um vídeo antes de dizer que ele está bom: python3 ferramentas/olhar_video.py <vídeo>

Agente não assiste vídeo: ele lê imagem. Esta ferramenta transforma o vídeo em coisas
que dá para ler:

  ficha     duração, largura, altura, quadros por segundo, se tem áudio
  quadros   imagens paradas do começo ao fim, com os 3 primeiros segundos de perto
            (é ali que a pessoa decide se fica) e o último quadro
  folha     uma imagem só com todos os quadros lado a lado, na ordem
  alertas   os defeitos que o computador mede sozinho (lista abaixo)

O que ela NÃO faz: não ouve a fala (quem transcreve é a ouvir_video.py), não diz se a
história faz sentido e não reconhece rosto nem produto. Isso é de quem lê os quadros, um por um.

Para olhar, ela usa um de dois motores, e a resposta diz qual foi na chave "motor":

  ffmpeg        quando o computador tem o ffmpeg e o ffprobe. É o primeiro que ela tenta.
  avfoundation  num Mac sem ffmpeg. Usa o que já vem no macOS, pelo arquivo
                olhar_video_mac.swift (ao lado deste). Só precisa do "swift" das
                ferramentas de linha de comando da Apple: não baixa nem instala nada.
                Na primeira vez ela compila esse arquivo e guarda o resultado em
                <pacote>/estado/cache/ (alguns segundos, mais se o Mac nunca usou o
                swift); depois responde em 1 ou 2 segundos. Se não conseguir compilar,
                roda o arquivo direto com "swift", mais devagar.
                Só abre o que o macOS abre (mp4, mov, m4v). As medidas dos alertas são
                feitas com os mesmos limites do ffmpeg, mas os números podem diferir um pouco.

Sem nenhum dos dois ela para com "sem_ffmpeg" (código 3) e diz o que falta. Se o motor
existe mas quebrou no meio, para com "motor_falhou" (código 3). Nos dois casos vale o
mesmo: quem não viu o vídeo não diz que ele está bom.

Uso:
  python3 olhar_video.py <vídeo> [--saida <pasta>] [--quadros 12]
  (sem --saida: <pacote>/estado/olhar/<nome>-<digital>/)
  OLHAR_VIDEO_MOTOR=ffmpeg ou OLHAR_VIDEO_MOTOR=avfoundation na frente escolhe o motor
  à força (sem isso ela escolhe sozinha, na ordem acima).

Alertas:
  sem_audio        não há trilha de áudio
  audio_mudo       há trilha, mas quase tudo é silêncio
  silencio_longo   3 segundos ou mais de silêncio seguidos
  comeca_preto     tela preta no primeiro meio segundo
  termina_preto    tela preta no fim
  tela_preta       meio segundo ou mais de tela preta no meio
  imagem_parada    2,5 segundos ou mais com a imagem congelada
  faixas_pretas    a imagem ocupa menos de 70% da tela o vídeo quase todo (faixa preta
                   em cima e embaixo, ou dos lados: vídeo deitado dentro de um em pé)
  deitado          mais largo que alto
  nao_e_9x16       em pé, mas fora da proporção 9:16
  curto_demais     menos de 8 segundos
  longo_demais     mais de 60 segundos
  resolucao_baixa  lado menor com menos de 480 pontos
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # acha o fase.py mesmo com python3 -I

import fase as porteiro  # noqa: E402

MIN_S, MAX_S = 8.0, 60.0
LADO_MINIMO = 480
AREA_MINIMA = 0.70  # abaixo disto a imagem está espremida entre faixas pretas
QUADROS_DA_AREA = 30  # quantos quadros entram na medida da área útil
PERTO = (0.1, 1.0, 2.0, 3.0)  # os primeiros segundos, de perto
COLUNAS = 4
LARGURA_DO_QUADRO, LARGURA_NA_FOLHA = 540, 270  # o que o ffmpeg usa abaixo (scale=540 e scale=270), para o Mac gravar igual
MOTORES = ("ffmpeg", "avfoundation")
OLHO_DO_MAC = Path(__file__).resolve().parent / "olhar_video_mac.swift"
REGRA = "Sem assistir não se diz que o vídeo está bom. Avise o Marco."


class Falha(SystemExit):
    """Para com uma frase clara (e código 1)."""

    def __init__(self, frase: str, codigo: int = 1):
        print(frase, file=sys.stderr)
        super().__init__(codigo)


def _programa(nome: str) -> str:
    achado = shutil.which(nome)
    if not achado:
        print(json.dumps({"erro": "sem_ffmpeg", "falta": nome, "regra": REGRA},
                         ensure_ascii=False, indent=2))
        raise SystemExit(3)
    return achado


def _nao_deu_para_olhar(erro: str, **mais: object) -> None:
    """Para com código 3 e um JSON que diz por quê: sem motor, ou o motor quebrou."""
    print(json.dumps({"erro": erro, **mais, "regra": REGRA}, ensure_ascii=False, indent=2))
    raise SystemExit(3)


def _dentro_das_pastas(alvo: Path) -> Path:
    """Só grava dentro da pasta do pacote ou da pasta do agente."""
    alvo = alvo.expanduser().resolve()
    bases = [porteiro.pasta_pacote().resolve()]
    if os.environ.get("DAVINCI_GERENTE_DIR", "").strip():
        bases.append(porteiro.pasta_agente().resolve())
    if not any(alvo == b or b in alvo.parents for b in bases):
        raise Falha(f"Não gravo fora da pasta do pacote nem da pasta do agente: {alvo}")
    return alvo


def _roda(cmd: list[str], limite: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=limite, check=False)  # noqa: S603


def digital(arquivo: Path) -> str:
    h = hashlib.sha256()
    with arquivo.open("rb") as f:
        while pedaco := f.read(1024 * 1024):
            h.update(pedaco)
    return h.hexdigest()


def _fracao(texto: str | None) -> float | None:
    try:
        cima, _, baixo = (texto or "").partition("/")
        valor = float(cima) / float(baixo or 1)
        return round(valor, 2) if valor > 0 else None
    except (ValueError, ZeroDivisionError):
        return None


def ficha_de(arquivo: Path) -> dict:
    r = _roda([_programa("ffprobe"), "-v", "error", "-print_format", "json",
               "-show_format", "-show_streams", str(arquivo)])
    try:
        dados = json.loads(r.stdout or "{}")
    except ValueError:
        dados = {}
    faixas = dados.get("streams") or []
    video = next((s for s in faixas if s.get("codec_type") == "video"), None)
    audio = next((s for s in faixas if s.get("codec_type") == "audio"), None)
    if video is None:
        raise Falha(f"Não é um vídeo que eu consiga abrir: {arquivo.name}", 2)
    largura, altura = int(video.get("width") or 0), int(video.get("height") or 0)
    giro = str((video.get("tags") or {}).get("rotate") or "")
    for lado in video.get("side_data_list") or []:
        if "rotation" in lado:
            giro = str(lado["rotation"])
    if giro.lstrip("-") in ("90", "270"):
        largura, altura = altura, largura
    try:
        duracao = float((dados.get("format") or {}).get("duration") or video.get("duration") or 0)
    except ValueError:
        duracao = 0.0
    return {
        "duracao_s": round(duracao, 2),
        "largura": largura,
        "altura": altura,
        "quadros_por_segundo": _fracao(video.get("avg_frame_rate")),
        "codec": video.get("codec_name"),
        "tem_audio": audio is not None,
        "tamanho_bytes": arquivo.stat().st_size,
    }


def momentos(duracao: float, quantos: int) -> list[float]:
    """Os instantes dos quadros: de perto no começo, espalhados no resto, e o fim."""
    fim = max(0.0, duracao - 0.15)
    pontos = {t for t in PERTO if t < fim}
    resto = max(2, quantos - len(pontos) - 1)
    de = max(pontos) if pontos else 0.0  # o resto se espalha depois dos primeiros segundos
    passo = (fim - de) / (resto + 1) if fim > de else 0
    pontos.update(round(de + passo * i, 2) for i in range(1, resto + 1))
    pontos.add(round(fim, 2))
    return sorted(p for p in pontos if 0 <= p <= max(fim, 0.0))


def tirar_quadros(arquivo: Path, pasta: Path, tempos: list[float]) -> list[dict]:
    ffmpeg = _programa("ffmpeg")
    feitos = []
    for i, t in enumerate(tempos, start=1):
        alvo = pasta / f"q-{i:02d}.jpg"
        _roda([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(arquivo),
               "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "4", str(alvo)])
        if alvo.is_file() and alvo.stat().st_size > 0:
            feitos.append({"segundo": t, "arquivo": str(alvo)})
    return feitos


def folha_de(pasta: Path, quantos: int) -> str | None:
    if quantos < 2:
        return None
    alvo = pasta / "folha.jpg"
    linhas = math.ceil(quantos / COLUNAS)
    _roda([_programa("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-framerate", "1",
           "-i", str(pasta / "q-%02d.jpg"), "-vf", f"scale=270:-2,tile={COLUNAS}x{linhas}",
           "-frames:v", "1", "-q:v", "4", str(alvo)])
    return str(alvo) if alvo.is_file() and alvo.stat().st_size > 0 else None


def _pares(texto: str, inicio: str, duracao: str, fim: float = 0.0) -> list[tuple[float, float]]:
    comecos = [float(x) for x in re.findall(rf"{inicio}:\s*(-?[0-9.]+)", texto)]
    tamanhos = [float(x) for x in re.findall(rf"{duracao}:\s*(-?[0-9.]+)", texto)]
    # O trecho que vai até o fim do vídeo não tem a linha da duração: ele dura até o fim.
    tamanhos += [max(0.0, round(fim - c, 2)) for c in comecos[len(tamanhos):]]
    return list(zip(comecos, tamanhos))


def area_util_de(texto: str, largura: int, altura: int) -> dict:
    """Quanto da tela a imagem ocupa, pelo que o cropdetect viu em cada quadro.

    Junta a parte acesa de todos os quadros medidos, menos a décima parte deles com a
    maior área (uma cartela de tela cheia no fim não esconde a faixa preta do resto).
    Cena escura de verdade não engana: basta a luz chegar à borda em parte dos quadros.
    Quadro todo preto não entra na conta; sem nenhum quadro útil, a área fica vazia.
    """
    achadas = re.findall(r"x1:(-?\d+) x2:(-?\d+) y1:(-?\d+) y2:(-?\d+)", texto)
    return _area_das_caixas([(int(x1), int(x2), int(y1), int(y2)) for x1, x2, y1, y2 in achadas], largura, altura)


def _area_das_caixas(medidas: list[tuple[int, int, int, int]], largura: int, altura: int) -> dict:
    """A conta da área útil, com a caixa (x1, x2, y1, y2) da parte acesa de cada quadro medido."""
    caixas = [(a, b, c, d) for a, b, c, d in medidas if 0 <= a < b and 0 <= c < d]
    if not caixas or largura <= 0 or altura <= 0:
        return {"area_util": None, "recorte": None, "quadros_medidos": len(caixas)}
    caixas.sort(key=lambda k: (k[1] - k[0]) * (k[3] - k[2]))
    usadas = caixas[: len(caixas) - len(caixas) // 10]
    esq, dire = min(k[0] for k in usadas), max(k[1] for k in usadas)
    topo, base = min(k[2] for k in usadas), max(k[3] for k in usadas)
    larg, alt = min(largura, dire - esq + 1), min(altura, base - topo + 1)
    return {
        "area_util": round(min(1.0, larg * alt / (largura * altura)), 3),
        "recorte": {"largura": larg, "altura": alt, "x": esq, "y": topo},
        "quadros_medidos": len(caixas),
    }


def _ritmo_da_area(duracao: float) -> float:
    """Quantas medidas de área útil por segundo, para dar uns 30 quadros no vídeo todo."""
    return max(0.2, min(4.0, QUADROS_DA_AREA / duracao)) if duracao > 0 else 1.0


def medir(arquivo: Path, tem_audio: bool, duracao: float = 0.0, largura: int = 0, altura: int = 0) -> dict:
    """Uma passada só: preto, congelado, área útil, silêncio e volume.

    Os limites daqui (preto, parado, silêncio, recorte) estão repetidos no olhar_video_mac.swift
    (enum Limite), que faz as mesmas medidas sem ffmpeg. Se mudar um aqui, mude lá também.
    """
    ritmo = _ritmo_da_area(duracao)
    cmd = [_programa("ffmpeg"), "-hide_banner", "-nostats", "-i", str(arquivo),
           "-vf", "blackdetect=d=0.4:pix_th=0.10,freezedetect=n=0.003:d=1.5,"
                  f"fps={ritmo:.3f},cropdetect=limit=24:round=2:reset=1"]
    if tem_audio:
        cmd += ["-af", "silencedetect=n=-45dB:d=1.5,volumedetect"]
    saida = _roda([*cmd, "-f", "null", "-"]).stderr or ""
    volume = re.search(r"mean_volume:\s*(-?[0-9.]+|-inf)", saida)
    return {
        "preto": _pares(saida, "black_start", "black_duration", duracao),
        "parado": _pares(saida, "freeze_start", "freeze_duration", duracao),
        "silencio": _pares(saida, "silence_start", "silence_duration", duracao),
        "volume_medio_db": None if not volume else (-99.0 if volume.group(1) == "-inf" else float(volume.group(1))),
        **area_util_de(saida, largura, altura),
    }


# ── o segundo motor: um Mac sem ffmpeg (AVFoundation, pelo olhar_video_mac.swift) ──


def _swift() -> tuple[str | None, str]:
    """O "swift" que roda o olhar_video_mac.swift, ou None e a frase que diz o que falta."""
    if sys.platform != "darwin":
        return None, "este computador não é um Mac"
    if not OLHO_DO_MAC.is_file():
        return None, f"falta o arquivo {OLHO_DO_MAC.name} ao lado do olhar_video.py"
    achado = shutil.which("swift")
    if not achado:
        return None, 'não achei o "swift" (ferramentas de linha de comando da Apple)'
    if achado == "/usr/bin/swift":
        # Este é só um atalho da Apple. Sem as ferramentas instaladas, chamá-lo abre uma janela
        # pedindo para instalar; o xcode-select diz se elas estão lá sem abrir nada.
        try:
            r = _roda(["/usr/bin/xcode-select", "-p"], 20)
        except (OSError, subprocess.SubprocessError):
            r = None
        if r is None or r.returncode != 0 or not Path(r.stdout.strip() or "/nao-existe").is_dir():
            return None, "as ferramentas de linha de comando da Apple (onde vem o swift) não estão instaladas"
    return achado, ""


def escolher_motor() -> str:
    """ffmpeg se houver; senão o do Mac; senão para com "sem_ffmpeg" dizendo o que falta."""
    pedido = os.environ.get("OLHAR_VIDEO_MOTOR", "").strip().lower()
    if pedido not in ("", "auto", *MOTORES):
        raise Falha(f"OLHAR_VIDEO_MOTOR só aceita ffmpeg ou avfoundation (veio: {pedido})")
    falta = next((nome for nome in ("ffmpeg", "ffprobe") if not shutil.which(nome)), None)
    if pedido != "avfoundation" and falta is None:
        return "ffmpeg"
    if pedido == "ffmpeg":
        _nao_deu_para_olhar("sem_ffmpeg", falta=falta,
                            mensagem=f"Pediram o motor ffmpeg (OLHAR_VIDEO_MOTOR) e este computador não tem o {falta}.")
    swift, falta_no_mac = _swift()
    if swift:
        return "avfoundation"
    if pedido == "avfoundation":
        _nao_deu_para_olhar("sem_ffmpeg", falta="swift",
                            mensagem=f"Pediram o motor avfoundation (OLHAR_VIDEO_MOTOR), mas {falta_no_mac}.")
    _nao_deu_para_olhar("sem_ffmpeg", falta=falta,
                        mensagem=f"Este computador não tem o {falta}, e o motor do Mac também não serve: {falta_no_mac}.")
    raise AssertionError("não chega aqui")


def _olho_compilado() -> Path | None:
    """O olhar_video_mac.swift compilado (ver compilar)."""
    return compilar(OLHO_DO_MAC)


def compilar(fonte: Path) -> Path | None:
    """Um .swift do pacote compilado, guardado em <pacote>/estado/cache/ (o ouvir_video.py também usa).

    Compila na primeira vez (e de novo quando o .swift ou o macOS mudam). Compilado ele responde
    em 1 segundo; rodado direto com "swift" leva vários. Se não der para compilar ou guardar,
    devolve None e quem chamou roda direto. OLHAR_VIDEO_SWIFT=interpretado pula a compilação.
    """
    if os.environ.get("OLHAR_VIDEO_SWIFT", "").strip().lower() == "interpretado":
        return None
    swiftc = shutil.which("swiftc")
    if not swiftc:
        return None
    try:
        marca = hashlib.sha256(fonte.read_bytes()).hexdigest()[:12]
        pasta = porteiro.pasta_pacote() / "estado" / "cache"
        deste_mac = f"{fonte.stem}-{platform.machine()}-"
        pronto = pasta / f"{deste_mac}{platform.mac_ver()[0]}-{marca}"
        if pronto.is_file() and os.access(pronto, os.X_OK):
            return pronto
        pasta.mkdir(parents=True, exist_ok=True)
        provisorio = pasta / f".{pronto.name}.{os.getpid()}"
        r = _roda([swiftc, "-O", "-o", str(provisorio), str(fonte)], 900)
        if r.returncode != 0 or not provisorio.is_file():
            if provisorio.exists():
                provisorio.unlink()
            return None
        os.replace(provisorio, pronto)
        for velho in pasta.glob(deste_mac + "*"):
            if velho != pronto:
                velho.unlink()
        return pronto
    except (OSError, subprocess.SubprocessError):
        return None


def _chama_o_mac(argumentos: list[str]) -> dict:
    """Roda o olhar_video_mac.swift (compilado; se não der, direto com "swift") e devolve o JSON dele."""
    swift, falta = _swift()
    if not swift:
        _nao_deu_para_olhar("sem_ffmpeg", falta="swift", mensagem=f"O motor do Mac não serve aqui: {falta}.")
    tentativas = [[str(swift), str(OLHO_DO_MAC)]]
    compilado = _olho_compilado()
    if compilado:
        tentativas.insert(0, [str(compilado)])
    detalhe = ""
    for comando in tentativas:
        try:
            r = subprocess.run([*comando, *argumentos], capture_output=True, timeout=900, check=False)  # noqa: S603
        except (OSError, subprocess.SubprocessError) as e:
            detalhe = f"{Path(comando[0]).name}: {e}"
            continue
        try:
            resposta = json.loads(r.stdout.decode("utf-8", "replace"))
        except ValueError:
            resposta = None
        if isinstance(resposta, dict) and (r.returncode == 0 or resposta.get("erro")):
            return resposta
        detalhe = f"{Path(comando[0]).name} saiu com {r.returncode}: " + (r.stderr or r.stdout).decode("utf-8", "replace")[-600:]
    _nao_deu_para_olhar("motor_falhou", motor="avfoundation", detalhe=detalhe.strip())
    raise AssertionError("não chega aqui")


def _resposta_do_mac(arquivo: Path, argumentos: list[str]) -> dict:
    resposta = _chama_o_mac(argumentos)
    if resposta.get("erro") == "nao_e_video":
        raise Falha(f"Não é um vídeo que eu consiga abrir: {arquivo.name}", 2)
    if resposta.get("erro"):
        _nao_deu_para_olhar("motor_falhou", motor="avfoundation",
                            detalhe=f"{resposta['erro']}: {resposta.get('detalhe') or ''}".strip())
    return resposta


def ficha_do_mac(arquivo: Path) -> dict:
    """A mesma ficha do ficha_de, lida pelo macOS."""
    lida = _resposta_do_mac(arquivo, ["ficha", str(arquivo)]).get("ficha") or {}
    ritmo = float(lida.get("quadros_por_segundo") or 0)
    return {
        "duracao_s": round(float(lida.get("duracao_s") or 0), 2),
        "largura": int(lida.get("largura") or 0),
        "altura": int(lida.get("altura") or 0),
        "quadros_por_segundo": round(ritmo, 2) if ritmo > 0 else None,
        "codec": lida.get("codec"),
        "tem_audio": bool(lida.get("tem_audio")),
        "tamanho_bytes": arquivo.stat().st_size,
    }


def _trechos(lista: list | None, fim: float) -> list[tuple[float, float]]:
    """Pares (começo, duração). Trecho sem duração vai até o fim do vídeo, como no _pares."""
    feitos = []
    for comeco, tamanho in lista or []:
        comeco = float(comeco)
        feitos.append((comeco, max(0.0, round(fim - comeco, 2)) if tamanho is None else float(tamanho)))
    return feitos


def olhar_no_mac(arquivo: Path, pasta: Path, tempos: list[float], ficha: dict) -> tuple[list[dict], str | None, dict]:
    """Quadros, folha e medidas pelo macOS: o que tirar_quadros, folha_de e medir fazem com o ffmpeg."""
    folha = pasta / "folha.jpg"
    if folha.exists():
        folha.unlink()  # a folha de uma rodada antiga não passa por nova
    resposta = _resposta_do_mac(arquivo, [
        "olhar", str(arquivo), "--pasta", str(pasta),
        "--tempos", ",".join(f"{t:.2f}" for t in tempos),
        "--ritmo", f"{_ritmo_da_area(ficha['duracao_s']):.3f}",
        "--largura-quadro", str(LARGURA_DO_QUADRO), "--largura-folha", str(LARGURA_NA_FOLHA),
        "--colunas", str(COLUNAS),
    ])
    quadros = []
    for i, t in enumerate(tempos, start=1):
        alvo = pasta / f"q-{i:02d}.jpg"
        if alvo.is_file() and alvo.stat().st_size > 0:
            quadros.append({"segundo": t, "arquivo": str(alvo)})
    tem_folha = len(quadros) >= 2 and folha.is_file() and folha.stat().st_size > 0
    lidas = resposta.get("medidas") or {}
    volume = lidas.get("volume_medio_db")
    caixas = [(int(c[0]), int(c[1]), int(c[2]), int(c[3])) for c in lidas.get("caixas") or [] if len(c) == 4]
    medidas = {
        "preto": _trechos(lidas.get("preto"), ficha["duracao_s"]),
        "parado": _trechos(lidas.get("parado"), ficha["duracao_s"]),
        "silencio": _trechos(lidas.get("silencio"), ficha["duracao_s"]),
        "volume_medio_db": None if volume is None else float(volume),
        **_area_das_caixas(caixas, ficha["largura"], ficha["altura"]),
    }
    return quadros, (str(folha) if tem_folha else None), medidas


def alertas_de(ficha: dict, medidas: dict) -> list[str]:
    a: list[str] = []
    dur, larg, alt = ficha["duracao_s"], ficha["largura"], ficha["altura"]
    if not ficha["tem_audio"]:
        a.append("sem_audio")
    else:
        mudo = sum(d for _, d in medidas["silencio"])
        vol = medidas["volume_medio_db"]
        if (vol is not None and vol < -50) or (dur > 0 and mudo >= 0.9 * dur):
            a.append("audio_mudo")
        elif any(d >= 3 for _, d in medidas["silencio"]):
            a.append("silencio_longo")
    for comeco, tamanho in medidas["preto"]:
        if comeco < 0.5:
            a.append("comeca_preto")
        elif dur > 0 and comeco + tamanho >= dur - 0.5:
            a.append("termina_preto")
        elif tamanho >= 0.5:
            a.append("tela_preta")
    if sum(d for _, d in medidas["parado"]) >= 2.5:
        a.append("imagem_parada")
    area = medidas.get("area_util")
    if area is not None and area < AREA_MINIMA:
        a.append("faixas_pretas")
    if larg and alt:
        if larg > alt:
            a.append("deitado")
        elif not 0.5 <= larg / alt <= 0.6:
            a.append("nao_e_9x16")
        if min(larg, alt) < LADO_MINIMO:
            a.append("resolucao_baixa")
    if dur and dur < MIN_S:
        a.append("curto_demais")
    if dur > MAX_S:
        a.append("longo_demais")
    return list(dict.fromkeys(a))


def olhar(arquivo: Path, saida: Path | None, quantos: int) -> dict:
    if not arquivo.is_file() or arquivo.stat().st_size == 0:
        raise Falha(f"Não achei o vídeo, ou ele está vazio: {arquivo}")
    motor = escolher_motor()
    ficha = ficha_de(arquivo) if motor == "ffmpeg" else ficha_do_mac(arquivo)
    marca = digital(arquivo)
    nome = re.sub(r"[^A-Za-z0-9._-]+", "-", arquivo.stem)[:40] or "video"
    pasta = _dentro_das_pastas(saida or porteiro.pasta_pacote() / "estado" / "olhar" / f"{nome}-{marca[:12]}")
    pasta.mkdir(parents=True, exist_ok=True)
    for velho in pasta.glob("q-*.jpg"):
        velho.unlink()
    tempos = momentos(ficha["duracao_s"], quantos)
    if motor == "ffmpeg":
        quadros = tirar_quadros(arquivo, pasta, tempos)
        medidas = medir(arquivo, ficha["tem_audio"], ficha["duracao_s"], ficha["largura"], ficha["altura"])
        folha = folha_de(pasta, len(quadros))
    else:
        quadros, folha, medidas = olhar_no_mac(arquivo, pasta, tempos, ficha)
    resultado = {
        "video": str(arquivo),
        "sha256": marca,
        "motor": motor,
        "ficha": ficha,
        "alertas": alertas_de(ficha, medidas),
        "medidas": {
            "tela_preta": [{"comeca_s": c, "dura_s": d} for c, d in medidas["preto"]],
            "imagem_parada": [{"comeca_s": c, "dura_s": d} for c, d in medidas["parado"]],
            "silencio": [{"comeca_s": c, "dura_s": d} for c, d in medidas["silencio"]],
            "volume_medio_db": medidas["volume_medio_db"],
            "area_util": medidas["area_util"],
            "recorte": medidas["recorte"],
            "quadros_medidos": medidas["quadros_medidos"],
        },
        "quadros": quadros,
        "folha": folha,
        "falta_voce": "Ler cada quadro e a folha. Esta ferramenta não julga a história nem ouve a fala: para a fala, rode a ouvir_video.py.",
    }
    if not quadros:
        resultado["alertas"].append("nao_consegui_tirar_quadros")
    (pasta / "olhar.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    return resultado


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Transforma um vídeo em ficha, quadros e alertas.")
    p.add_argument("video")
    p.add_argument("--saida", help="pasta dos quadros (dentro do pacote ou da pasta do agente)")
    p.add_argument("--quadros", type=int, default=12, help="quantos quadros, de 6 a 24 (padrão 12)")
    a = p.parse_args(argv)
    quantos = max(6, min(24, a.quadros))
    resultado = olhar(Path(a.video).expanduser(), Path(a.saida) if a.saida else None, quantos)
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
