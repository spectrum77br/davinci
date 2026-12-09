#!/data/data/com.termux/files/usr/bin/bash
# Controle da tela do celular de prontidão.
#
# O socat (supervisor.sh) escuta SÓ em 127.0.0.1:5901 e roda este script a cada conexão,
# com a conexão no stdin/stdout. O servidor do DaVinci chega aqui pelo túnel SSH
# (porta 16900 + id do celular).
#
# Protocolo (ASCII, uma linha de cada lado, depois a conexão fecha):
#   pedido:   start | stop | status        (+ "\n"; "\r\n" também vale)
#   resposta: ok ligado | ok desligado
#             erro comando_invalido | erro tempo (nenhum pedido em 5 s) | erro config
#             erro sem_chave
#             erro ocupado | erro nao_ligou | erro nao_desligou | erro exposto
# Demora máxima: status ~1 s (até 2 s), start ~21 s, stop ~9 s (a api espera 3/25/10 s).
#
# Nunca executa nada além dos dois pedidos fixos ao droidVNC-NG (ligar/parar a tela).
# Qualquer outra coisa é recusada sem olhar o conteúdo.
set -u
umask 077

AQUI=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=comum.sh
. "$AQUI/comum.sh"
mkdir -p "$DV_RUN" "$DV_LOG" 2>/dev/null

DV_TEMPO_LEITURA=${DV_TEMPO_LEITURA:-5}

responder() { printf '%s\n' "$1"; }

pedido=""
IFS= read -r -t "$DV_TEMPO_LEITURA" -n 16 pedido
rc=$?
# nada chegou: tempo esgotado (bash 5 devolve >128; o 3.2 do Mac devolve 1) ou conexão
# fechada sem pedido
if [ "$rc" -gt 128 ] || { [ "$rc" != 0 ] && [ -z "$pedido" ]; }; then
    responder "erro tempo"
    exit 0
fi
pedido=${pedido%$'\r'}

case $pedido in
start | stop | status) ;;
*)
    registrar controle.log "pedido recusado (${#pedido} caracteres)"
    responder "erro comando_invalido"
    exit 0
    ;;
esac

if ! carregar_config; then
    registrar controle.log "celular.conf inválido"
    responder "erro config"
    exit 0
fi
if ! carregar_segredos; then
    registrar controle.log "segredos ausentes ou inválidos"
    responder "erro sem_chave"
    exit 0
fi

case $pedido in
status) resposta=$(acao_status) ;;
start) resposta=$(acao_ligar) ;;
stop) resposta=$(acao_parar) ;;
esac
[ "$pedido" = status ] || registrar controle.log "$pedido -> $resposta"
responder "$resposta"
exit 0
