#!/bin/sh
# Monta o pacote que vai para ~/OpenBot/Shared/davinci/marketing/ no computador do OpenBot.
# Uso: sh montar_pacote.sh <pasta de saída>   → <saída>/marketing-pacote.zip (+ SHA256.txt dentro)
# Leva o conhecimento (manual, linha criativa, juiz de vídeo, primeiro dia, retrato, os sete papéis (com o juiz),
# Higgsfield, relatório), a pasta base/ (estudo de 16/12, títulos, roteiros de referência, elenco)
# e as ferramentas. NÃO leva validacao/: o kit é de quem valida, não da equipe.
# NÃO leva FASE.txt nem TETO.txt: as duas chaves são viradas no lugar, por ordem do Marco ou do
# Eduardo, e um pacote novo não pode desfazer isso. Sem os arquivos vale planejar e teto zero.
# NÃO leva AGENTS.md nem DESCRICAO.txt: esses são colados nos campos de cada agente no OpenBot.
# NÃO leva senha nenhuma: as duas senhas nascem no computador do OpenBot (criar_senha.py e criar_senha.py --gerente).
# NÃO leva PLANTAO.txt: a chave do plantão de verdade é escrita no lugar, por ordem do Marco ou do Eduardo.
set -e
AQUI="$(cd "$(dirname "$0")" && pwd)"
SAIDA="${1:?diga a pasta de saída}"
P="$SAIDA/marketing"
rm -rf "$P" "$SAIDA/marketing-pacote.zip"
mkdir -p "$P/ferramentas" "$P/base"
cp "$AQUI"/conhecimento/*.md "$P/"
cp "$AQUI"/conhecimento/base/* "$P/base/"
cp "$AQUI"/ferramentas/*.py "$AQUI"/ferramentas/*.swift "$P/ferramentas/"
for f in MANUAL-DO-GERENTE-DE-MARKETING.md LINHA-CRIATIVA.md JUIZ-DE-VIDEO.md PRIMEIRO-DIA.md \
         PAPEL-RADAR.md PAPEL-ROTEIRO.md PAPEL-IMAGEM.md PAPEL-VIDEO.md PAPEL-PUBLICACAO.md \
         PAPEL-METRICAS.md PAPEL-JUIZ.md base/titulos.txt base/ESTUDO-2026-12-16.md base/roteiros-que-renderam.txt \
         ferramentas/portal.py ferramentas/fase.py ferramentas/creditos.py ferramentas/criar_senha.py \
         ferramentas/olhar_video.py ferramentas/olhar_video_mac.swift ferramentas/teste_plantao.py \
         ferramentas/ouvir_video.py ferramentas/ouvir_video_mac.swift ferramentas/teste_ouvir.py; do
  [ -s "$P/$f" ] || { echo "faltou $f no pacote" >&2; exit 1; }
done
python3 "$P/ferramentas/teste_ferramentas.py" >/dev/null || { echo "o teste das ferramentas falhou" >&2; exit 1; }
python3 "$P/ferramentas/teste_plantao.py" >/dev/null || { echo "o teste do plantão falhou" >&2; exit 1; }
python3 "$P/ferramentas/teste_ouvir.py" >/dev/null || { echo "o teste da transcrição da fala falhou" >&2; exit 1; }
rm -rf "$P/estado" "$P/plantao" "$P/dados"   # o que os testes possam ter deixado; o pacote não leva estado
find "$P" -name "__pycache__" -type d -prune -exec rm -rf {} +
(cd "$P" && find . -type f ! -name SHA256.txt | sort | xargs shasum -a 256 > SHA256.txt)
(cd "$P" && zip -qr ../marketing-pacote.zip .)
echo "$SAIDA/marketing-pacote.zip ($(find "$P" -type f | wc -l | tr -d ' ') arquivos)"
