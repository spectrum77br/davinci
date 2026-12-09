#!/bin/sh
# Vigia do túnel (09/12/2026). A cada VIGIA_INTERVALO (5 s) compara o
# authorized_keys com a última versão vista. Linha que SAIU (celular desativado
# ou com a chave trocada na tela Celulares) → derruba a conexão SSH que segura
# as portas daquele celular. Sem isto ele continuaria conectado até a conexão
# cair sozinha ("se o celular sumir, apagamos a chave e ele para na hora").
#
# Roda como "tunel", o mesmo usuário das conexões do sshd: acha o processo
# dono da porta pelo /proc (porta em escuta → inode → fd do processo).
# Sem `set -e`: um erro numa volta não pode matar a vigia.

ARQ=/etc/celulares-tunel/chaves/authorized_keys
ANTES=/tmp/vigia.antes
AGORA=/tmp/vigia.agora
INTERVALO="${VIGIA_INTERVALO:-5}"

ler() {
  if [ -r "$ARQ" ]; then grep -v '^#' "$ARQ" 2>/dev/null; fi
  return 0
}

# PIDs que escutam na porta TCP $1 (IPv4) dentro do contêiner.
pids_da_porta() {
  hex=$(printf '%04X' "$1")
  inodes=$(awk -v h=":$hex" '$4 == "0A" && substr($2, length($2) - 4) == h { print $10 }' /proc/net/tcp 2>/dev/null)
  [ -n "$inodes" ] || return 0
  for fd in /proc/[0-9]*/fd/*; do
    alvo=$(readlink "$fd" 2>/dev/null) || continue
    for i in $inodes; do
      if [ "$alvo" = "socket:[$i]" ]; then
        p=${fd#/proc/}
        echo "${p%%/*}"
      fi
    done
  done | sort -u
}

escutando() {
  hex=$(printf '%04X' "$1")
  awk -v h=":$hex" '$4 == "0A" && substr($2, length($2) - 4) == h { achou = 1 } END { exit !achou }' /proc/net/tcp 2>/dev/null
}

derrubar_linha() {
  for porta in $(printf '%s\n' "$1" | grep -o 'permitlisten="0\.0\.0\.0:[0-9]*"' | sed 's/.*:\([0-9]*\)"$/\1/'); do
    pids=$(pids_da_porta "$porta")
    for pid in $pids; do
      echo "celulares_tunel vigia: a porta $porta saiu do authorized_keys; derrubando a conexão (pid $pid)" >&2
      kill "$pid" 2>/dev/null
    done
    if [ -z "$pids" ] && escutando "$porta"; then
      # Sem acesso ao processo (não deveria acontecer: tudo roda como "tunel").
      # A chave já não entra; a conexão velha cai na próxima queda de rede.
      echo "celulares_tunel vigia: a porta $porta saiu do authorized_keys, mas não achei o processo" >&2
    fi
  done
}

ler > "$ANTES"
while :; do
  sleep "$INTERVALO"
  ler > "$AGORA"
  if ! cmp -s "$ANTES" "$AGORA"; then
    # Arquivo novo vazio (ou sumiu): todas as linhas de antes saíram.
    if [ -s "$AGORA" ]; then grep -vxF -f "$AGORA" "$ANTES"; else cat "$ANTES"; fi | while IFS= read -r linha; do
      [ -n "$linha" ] && derrubar_linha "$linha"
    done
    mv -f "$AGORA" "$ANTES"
  fi
done
