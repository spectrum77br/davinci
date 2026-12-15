#!/bin/sh
# Monta o pacote que vai para ~/OpenBot/Shared/davinci/chamados/ no computador do OpenBot.
# Uso: sh montar_pacote.sh <pasta de saída>   → <saída>/chamados-pacote.zip (+ SHA256.txt dentro)
# Leva o conhecimento e as ferramentas do gerente, e de apps/ia-de-chamado só o que serve
# para a tela (adspower.py, tela.mjs e shopee_evidencia.mjs, sem mudança; passam pelos porteiros
# tela_fase.py e evidencia.py). O davinci_chamados.py dela NÃO vai: o gerente tem o trabalho.py
# (fila, consultas e decisão) e o abrir.py (abertura), que leem em qualquer fase e só gravam,
# pegam ou enviam com FASE.txt = agir.
# O TELAS-DAS-LOJAS.md é montado aqui: o cabeçalho do gerente (TELAS-CABECALHO.md) + o manual da
# IA de Chamado da seção "As quatro ações" em diante (os caminhos de tela de cada loja).
# O FASE.txt NÃO vai no pacote: a fase é virada no lugar, por ordem do Marco ou do Eduardo, e um
# pacote novo não pode desfazer isso. Sem o arquivo, a fase vale `ler`.
set -e
AQUI="$(cd "$(dirname "$0")" && pwd)"
SAIDA="${1:?diga a pasta de saída}"
P="$SAIDA/chamados"
rm -rf "$P" "$SAIDA/chamados-pacote.zip"
mkdir -p "$P/ferramentas"
cp "$AQUI"/conhecimento/*.md "$P/"
{ cat "$AQUI/TELAS-CABECALHO.md"; awk '/^## As quatro ações/{f=1} f' "$AQUI/../ia-de-chamado/CLAUDE.md"; } \
  > "$P/TELAS-DAS-LOJAS.md"
grep -q '^## Tela da loja' "$P/TELAS-DAS-LOJAS.md" || { echo "TELAS-DAS-LOJAS.md saiu sem as telas" >&2; exit 1; }
cp "$AQUI"/ferramentas/*.py "$AQUI/ferramentas/tela" "$AQUI/ferramentas/login.mjs" "$P/ferramentas/"
cp "$AQUI/../ia-de-chamado/ferramentas/adspower.py" "$AQUI/../ia-de-chamado/ferramentas/tela.mjs" \
   "$AQUI/../ia-de-chamado/ferramentas/shopee_evidencia.mjs" "$P/ferramentas/"
(cd "$P" && find . -type f ! -name SHA256.txt | sort | xargs shasum -a 256 > SHA256.txt)
(cd "$P" && zip -qr ../chamados-pacote.zip .)
echo "$SAIDA/chamados-pacote.zip ($(find "$P" -type f | wc -l | tr -d ' ') arquivos)"
