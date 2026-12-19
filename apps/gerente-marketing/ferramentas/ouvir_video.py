#!/usr/bin/env python3
"""Ler a fala de um vídeo antes de aprovar: python3 ferramentas/ouvir_video.py <vídeo>

Agente não ouve. Esta ferramenta transcreve a fala no próprio Mac, com o que já vem no
macOS 26 (pelo ouvir_video_mac.swift, ao lado deste). Não baixa nada, não gasta crédito e
não manda o vídeo para lugar nenhum. Leva uns 3 segundos por vídeo.

Uso:
  python3 ouvir_video.py <vídeo> --roteiro "a fala que está no roteiro, inteira"
  python3 ouvir_video.py <vídeo> --sem-fala      o roteiro diz que ninguém fala
  python3 ouvir_video.py <vídeo>                 só transcreve, sem comparar
  python3 ouvir_video.py --checar                diz se este computador consegue ouvir

O que volta:
  fala          o que se entendeu, em ordem
  trechos       cada pedaço com o segundo em que começa e a certeza, de 0 a 1
  ruido         o que pode ser som e não fala (certeza abaixo de 0,5): suspiro, ronco, batida
  comparacao    com o --roteiro: "parecido" de 0 a 1, o que faltou e o que sobrou
  alertas       a lista abaixo. É aviso para o juiz ler, nunca recusa sozinha

Alertas:
  sem_audio         não há trilha de som
  fala_sumiu        o roteiro tem fala e não se entendeu nenhuma
  fala_diferente    a fala não bate com a do roteiro
  fala_fora_do_roteiro  alguém fala num vídeo que devia ser sem fala
  fala_incerta      um trecho saiu com certeza baixa: pode ser voz ruim ou som por cima

O que ela erra: nome da marca e número saem de outro jeito ("Uranix", "109" no lugar de
"cento e nove"), e palavra solta gritada pode virar outra parecida. Isso não é defeito do
vídeo. Ela também não diz se a voz é bonita nem se a boca acompanha.

Se este computador não consegue ouvir, ela para com "sem_ouvido" (código 3) e diz por quê.
Isso NÃO segura o vídeo: escreva "fala não conferida" e siga como antes.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import subprocess
import sys
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # acha os vizinhos mesmo com python3 -I

import olhar_video as olho  # noqa: E402

OUVIDO = Path(__file__).resolve().parent / "ouvir_video_mac.swift"
IDIOMA = "pt-BR"
MACOS_MINIMO = 26
CERTEZA_MINIMA = 0.5  # abaixo disto é som, não fala: ronco, suspiro e batida deram de 0,19 a 0,38
CERTEZA_BOA = 0.7  # as falas limpas dos vídeos da casa deram de 0,82 a 0,99
PARECIDO_MINIMO = 0.6  # com o roteiro
MESMA_PALAVRA = 0.75  # "uranix" e "uranyx" são a mesma
REGRA = 'Isto não segura o vídeo: escreva "fala não conferida" e siga como antes.'


def _nao_ouco(motivo: str, mensagem: str) -> None:
    """Para com código 3: este computador não consegue ouvir."""
    print(json.dumps({"erro": "sem_ouvido", "motivo": motivo, "mensagem": mensagem, "regra": REGRA},
                     ensure_ascii=False, indent=2))
    raise SystemExit(3)


def _versao_do_macos() -> str:
    return platform.mac_ver()[0] if sys.platform == "darwin" else ""


def por_que_nao_ouve() -> tuple[str, str] | None:
    """(motivo, frase) quando nem adianta tentar; None quando dá para tentar."""
    versao = _versao_do_macos()
    if not versao:
        return "nao_e_mac", "este computador não é um Mac"
    if int(versao.split(".")[0] or 0) < MACOS_MINIMO:
        return "macos_antigo", f"o macOS daqui é o {versao} e a transcrição só existe do {MACOS_MINIMO} em diante"
    if not OUVIDO.is_file():
        return "falta_arquivo", f"falta o arquivo {OUVIDO.name} ao lado do ouvir_video.py"
    swift, falta = olho._swift()
    if not swift:
        return "sem_swift", falta
    return None


def _chama(argumentos: list[str]) -> dict:
    """Roda o ouvir_video_mac.swift (compilado; se não der, direto com "swift") e devolve o JSON dele."""
    impede = por_que_nao_ouve()
    if impede:
        _nao_ouco(*impede)
    swift, _ = olho._swift()
    tentativas = [[str(swift), str(OUVIDO)]]
    compilado = olho.compilar(OUVIDO)
    if compilado:
        tentativas.insert(0, [str(compilado)])
    detalhe = ""
    for comando in tentativas:
        try:
            r = subprocess.run([*comando, *argumentos], capture_output=True, timeout=600, check=False)  # noqa: S603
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
    _nao_ouco("motor_falhou", detalhe.strip())
    raise AssertionError("não chega aqui")


def palavras(texto: str) -> list[str]:
    """As palavras em minúsculas, sem acento e sem pontuação."""
    solto = unicodedata.normalize("NFD", (texto or "").lower())
    return re.findall(r"[a-z0-9]+", "".join(c for c in solto if unicodedata.category(c) != "Mn"))


def _mesma(a: str, b: str) -> bool:
    return a == b or SequenceMatcher(None, a, b).ratio() >= MESMA_PALAVRA


def comparar(roteiro: str, ouvido: str) -> dict:
    """Quanto a fala ouvida se parece com a do roteiro, palavra por palavra e na ordem.

    Palavra quase igual conta como a mesma (a transcrição escreve "Uranix"). O número vai de 0
    a 1 e é pela lista mais comprida das duas: fala a mais também afasta.
    """
    quer, veio = palavras(roteiro), palavras(ouvido)
    if not quer and not veio:
        return {"parecido": 1.0, "faltou": [], "sobrou": []}
    # A maior sequência em ordem (programação dinâmica): as listas têm poucas dezenas de palavras.
    tabela = [[0] * (len(veio) + 1) for _ in range(len(quer) + 1)]
    for i in range(len(quer) - 1, -1, -1):
        for j in range(len(veio) - 1, -1, -1):
            tabela[i][j] = (1 + tabela[i + 1][j + 1]) if _mesma(quer[i], veio[j]) else max(tabela[i + 1][j], tabela[i][j + 1])
    faltou, sobrou, i, j = [], [], 0, 0
    while i < len(quer) and j < len(veio):
        if _mesma(quer[i], veio[j]):
            i, j = i + 1, j + 1
        elif tabela[i + 1][j] >= tabela[i][j + 1]:
            faltou.append(quer[i])
            i += 1
        else:
            sobrou.append(veio[j])
            j += 1
    return {
        "parecido": round(tabela[0][0] / max(len(quer), len(veio)), 2),
        "faltou": faltou + quer[i:],
        "sobrou": sobrou + veio[j:],
    }


def separar(trechos: list[dict]) -> tuple[list[dict], list[dict]]:
    """(fala, ruído): trecho com certeza baixa ou sem letra nenhuma é som, não fala."""
    fala, ruido = [], []
    for t in trechos:
        limpo = {**t, "comeca_s": round(float(t["comeca_s"]), 2), "termina_s": round(float(t["termina_s"]), 2),
                 "certeza": round(float(t["certeza"]), 2)}
        if not palavras(limpo["texto"]):
            continue
        (fala if limpo["certeza"] >= CERTEZA_MINIMA else ruido).append(limpo)
    return fala, ruido


def montar(resposta: dict, roteiro: str | None) -> dict:
    """O resultado, a partir do que o Mac ouviu. `roteiro`: None não compara; "" é sem fala."""
    fala, ruido = separar(resposta.get("trechos") or [])
    texto = " ".join(t["texto"] for t in fala)
    alertas: list[str] = []
    if not resposta.get("tem_audio"):
        alertas.append("sem_audio")
    comparacao = None
    if roteiro is not None:
        comparacao = {"roteiro": roteiro, **comparar(roteiro, texto)}
        if palavras(roteiro) and not fala:
            alertas.append("fala_sumiu")
        elif palavras(roteiro) and comparacao["parecido"] < PARECIDO_MINIMO:
            alertas.append("fala_diferente")
        elif not palavras(roteiro) and fala:
            alertas.append("fala_fora_do_roteiro")
    if any(t["certeza"] < CERTEZA_BOA for t in fala):
        alertas.append("fala_incerta")
    return {"fala": texto, "trechos": fala, "ruido": ruido, "comparacao": comparacao, "alertas": alertas}


def ouvir(arquivo: Path, roteiro: str | None, idioma: str) -> dict:
    if not arquivo.is_file() or arquivo.stat().st_size == 0:
        raise olho.Falha(f"Não achei o vídeo, ou ele está vazio: {arquivo}")
    resposta = _chama(["ouvir", str(arquivo), idioma])
    erro = resposta.get("erro")
    if erro == "nao_e_video":
        raise olho.Falha(f"Não é um vídeo que eu consiga abrir: {arquivo.name}", 2)
    if erro == "idioma_nao_instalado":
        tem = ", ".join(resposta.get("instalados") or []) or "nenhum"
        _nao_ouco(erro, f"o Mac não tem o idioma {idioma} para transcrever (tem: {tem}). Quem instala é pessoa, "
                        "em Ajustes do Sistema, Teclado, Ditado, idioma Português (Brasil).")
    if erro:
        _nao_ouco(erro, str(resposta.get("detalhe") or "o transcritor do Mac não respondeu"))
    return {
        "video": str(arquivo),
        "sha256": olho.digital(arquivo),
        "idioma": idioma,
        **montar(resposta, roteiro),
        "falta_voce": "Ler a fala: está em português, faz sentido, bate com o roteiro e não promete o que a página "
                      "do produto não diz? Nome da marca e número escritos de outro jeito não são defeito.",
    }


def checar(idioma: str) -> dict:
    """Este computador consegue ouvir? Não abre vídeo nenhum."""
    impede = por_que_nao_ouve()
    if impede:
        return {"ouve": False, "motivo": impede[0], "mensagem": impede[1], "macos": _versao_do_macos(), "regra": REGRA}
    resposta = _chama(["idiomas"])
    instalados = resposta.get("instalados") or []
    ouve = bool(resposta.get("disponivel")) and idioma in instalados
    return {"ouve": ouve, "macos": _versao_do_macos(), "idiomas": instalados,
            **({} if ouve else {"motivo": "idioma_nao_instalado", "regra": REGRA})}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Transcreve a fala de um vídeo e compara com o roteiro.")
    p.add_argument("video", nargs="?")
    p.add_argument("--roteiro", help="a fala que está no roteiro, inteira, na ordem")
    p.add_argument("--sem-fala", action="store_true", help="o roteiro diz que ninguém fala")
    p.add_argument("--idioma", default=IDIOMA)
    p.add_argument("--checar", action="store_true", help="só diz se este computador consegue ouvir")
    a = p.parse_args(argv)
    if a.checar:
        resultado = checar(a.idioma)
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
        return 0 if resultado["ouve"] else 3
    if not a.video:
        raise olho.Falha("Diga o vídeo: ouvir_video.py <vídeo> [--roteiro \"...\" | --sem-fala]")
    if a.roteiro and a.sem_fala:
        raise olho.Falha("Ou --roteiro, ou --sem-fala: os dois juntos não combinam.")
    roteiro = "" if a.sem_fala else a.roteiro
    print(json.dumps(ouvir(Path(a.video).expanduser(), roteiro, a.idioma), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
