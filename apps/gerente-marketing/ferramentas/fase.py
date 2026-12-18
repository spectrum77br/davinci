#!/usr/bin/env python3
"""Fase e teto do Gerente de Marketing: o porteiro de tudo que gasta ou sai.

Duas chaves, em dois arquivos de texto na pasta do pacote
(~/OpenBot/Shared/davinci/marketing/), viradas NO LUGAR e só por ordem do Marco
ou do Eduardo. Nenhuma das duas vai no pacote: pacote novo não desfaz ordem.

  FASE.txt   planejar | gerar | publicar   (sem o arquivo, ou linha torta: planejar)
  TETO.txt   créditos do Higgsfield por dia (sem o arquivo, ou linha torta: 0)

  planejar  lê o DaVinci, pensa, escreve roteiro e prompt na pasta. Não gasta
            crédito, não cria ideia no DaVinci, não entrega vídeo.
  gerar     também gera imagem e vídeo (até o teto do dia), cria ideia e entrega
            o vídeo no DaVinci como PENDENTE. Quem aprova é uma pessoa.
  publicar  reservada: mexer na fila e na agenda de postagem. Ainda não existe
            rota no DaVinci para isso; a fase só é aceita para não travar o dia
            em que existir.

Uso:  python3 fase.py            mostra a fase, o teto e as pastas
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

FASES = ("planejar", "gerar", "publicar")


def pasta_pacote() -> Path:
    """Onde ficam o manual, as ferramentas, a fase e o caderno de créditos."""
    fixa = os.environ.get("MARKETING_PACOTE_DIR", "").strip()
    return Path(fixa).expanduser() if fixa else Path(__file__).resolve().parent.parent


def pasta_agente() -> Path:
    """A pasta do agente (a do AGENTS.md). Obrigatória: é onde mora a senha."""
    fixa = os.environ.get("DAVINCI_GERENTE_DIR", "").strip()
    if not fixa:
        raise SystemExit(
            "Falta dizer a pasta do agente: rode com DAVINCI_GERENTE_DIR=\"<pasta do agente>\" na frente."
        )
    pasta = Path(fixa).expanduser()
    if not pasta.is_dir():
        raise SystemExit(f"A pasta do agente não existe: {pasta}")
    return pasta


def _ultima_linha(arquivo: Path) -> str:
    try:
        linhas = arquivo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    uteis = [x.strip() for x in linhas if x.strip() and not x.strip().startswith("#")]
    return uteis[-1] if uteis else ""


def fase() -> str:
    valor = _ultima_linha(pasta_pacote() / "FASE.txt").lower()
    return valor if valor in FASES else "planejar"


def teto() -> int:
    valor = _ultima_linha(pasta_pacote() / "TETO.txt")
    return int(valor) if valor.isdigit() else 0


def plantao() -> str:
    """O plantão das 11:45 e das 18:45: "real" só com a última linha útil de PLANTAO.txt
    dizendo real (ordem do Marco ou do Eduardo); sem o arquivo, ou com outra coisa, "ensaio"."""
    return "real" if _ultima_linha(pasta_pacote() / "PLANTAO.txt").lower() == "real" else "ensaio"


def chegou_em(minima: str) -> bool:
    return FASES.index(fase()) >= FASES.index(minima)


def exige(minima: str, o_que: str) -> None:
    """Para tudo, com uma frase, se a fase ainda não permite `o_que`."""
    if not chegou_em(minima):
        raise SystemExit(
            f"Não feito: {o_que} só na fase {minima}; a fase agora é {fase()}. "
            "Quem muda a fase é o Marco ou o Eduardo. Com --ensaio dá para conferir sem enviar."
        )


def main() -> int:
    agente = os.environ.get("DAVINCI_GERENTE_DIR", "").strip() or None
    print(
        json.dumps(
            {
                "fase": fase(),
                "teto_creditos_dia": teto(),
                "plantao": plantao(),
                "pasta_pacote": str(pasta_pacote()),
                "pasta_agente": agente,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
