#!/bin/bash
# baixar_apks.sh — baixa os APKs oficiais de apks.manifesto e confere sha256 + assinatura.
#
# Uso:  infra/celulares-prontidao/celular/baixar_apks.sh [pasta]
#       (padrão: ~/.davinci-celulares/apks; ~190 MB no total)
#
# Arquivo que já está lá e confere não é baixado de novo. Arquivo que não confere é
# apagado e o script para: NÃO instale nada que não bata com o manifesto.
set -euo pipefail
umask 077

AQUI=$(cd "$(dirname "$0")" && pwd)
BASE=${DAVINCI_CELULARES_DIR:-$HOME/.davinci-celulares}
DEST=${1:-$BASE/apks}
MANIFESTO=$AQUI/apks.manifesto

mkdir -p "$DEST"
chmod 700 "$DEST"

livre_kb=$(df -Pk "$DEST" | awk 'NR==2 {print $4}')
if [ "${livre_kb:-0}" -lt 409600 ]; then
    echo "PAROU: menos de 400 MB livres no disco de $DEST" >&2
    exit 1
fi

conferir() { /usr/bin/env python3 -I "$AQUI/ajuda_preparo.py" conferir-apk --apk "$1" --sha256 "$2" --cert "$3" </dev/null; }

while IFS='|' read -r pacote arquivo versao sha cert fonte; do
    case $pacote in '' | '#'*) continue ;; esac
    case $fonte in https://f-droid.org/* | https://github.com/*) ;; *)
        echo "PAROU: fonte fora das oficiais para $pacote: $fonte" >&2
        exit 1
        ;;
    esac
    alvo=$DEST/$arquivo
    if [ -f "$alvo" ] && [ "$(conferir "$alvo" "$sha" "$cert" || true)" = ok ]; then
        echo "$pacote $versao: já baixado e conferido"
        continue
    fi
    echo "$pacote $versao: baixando $fonte"
    rm -f "$alvo" "$alvo.part"
    curl -fL --proto '=https' --tlsv1.2 --retry 2 --max-time 900 -o "$alvo.part" "$fonte" </dev/null
    mv -f "$alvo.part" "$alvo"
    resultado=$(conferir "$alvo" "$sha" "$cert" || true)
    if [ "$resultado" != ok ]; then
        rm -f "$alvo"
        echo "PAROU: $arquivo não confere: $resultado" >&2
        exit 1
    fi
    echo "  conferido (sha256 e assinatura)"
done <"$MANIFESTO"
echo "APKs prontos em $DEST"
