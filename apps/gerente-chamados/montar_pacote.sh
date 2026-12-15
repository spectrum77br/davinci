#!/bin/sh
# Monta o pacote que vai para ~/OpenBot/Shared/davinci/chamados/ no computador do OpenBot.
# Uso: sh montar_pacote.sh <pasta de saída>   → <saída>/chamados-pacote.zip (+ SHA256.txt dentro)
# Leva o conhecimento e as ferramentas do gerente, e de apps/ia-de-chamado só o que serve
# para OLHAR a tela (adspower.py e tela.mjs, sem mudança). A abertura de chamado novo é o
# abrir.py do gerente (fila e provas leem; pegar, print e resultado só com FASE.txt = agir).
# O davinci_chamados.py (decidir) e o shopee_evidencia.mjs (enviar prova) só entram na troca
# de guarda.
set -e
AQUI="$(cd "$(dirname "$0")" && pwd)"
SAIDA="${1:?diga a pasta de saída}"
P="$SAIDA/chamados"
rm -rf "$P" "$SAIDA/chamados-pacote.zip"
mkdir -p "$P/ferramentas"
cp "$AQUI"/conhecimento/*.md "$AQUI/FASE.txt" "$P/"
cp "$AQUI"/ferramentas/*.py "$AQUI/ferramentas/tela" "$AQUI/ferramentas/login.mjs" "$P/ferramentas/"
cp "$AQUI/../ia-de-chamado/ferramentas/adspower.py" "$AQUI/../ia-de-chamado/ferramentas/tela.mjs" "$P/ferramentas/"
(cd "$P" && find . -type f ! -name SHA256.txt | sort | xargs shasum -a 256 > SHA256.txt)
(cd "$P" && zip -qr ../chamados-pacote.zip .)
echo "$SAIDA/chamados-pacote.zip ($(find "$P" -type f | wc -l | tr -d ' ') arquivos)"
